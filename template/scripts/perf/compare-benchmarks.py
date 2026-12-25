#!/usr/bin/env python3
"""Compare benchmark results using non-parametric statistics."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import random
import re
import sys
from typing import Any

TIME_UNIT_TO_NS: dict[str, float] = {
    "ns": 1.0,
    "us": 1_000.0,
    "ms": 1_000_000.0,
    "s": 1_000_000_000.0,
}

LATENCY_KEYS: tuple[str, ...] = (
    "p50_ns",
    "p90_ns",
    "p95_ns",
    "p99_ns",
    "p999_ns",
    "max_ns",
)

REPEAT_SUFFIX_RE = re.compile(r"/repeats:\d+$")


def load_json(path: Path) -> Any:
  """Read and parse a JSON file."""
  with path.open("r", encoding="utf-8") as handle:
    return json.load(handle)


def write_text(path: Path, content: str) -> None:
  """Write UTF-8 text and create parent directories when needed."""
  path.parent.mkdir(parents=True, exist_ok=True)
  path.write_text(content, encoding="utf-8")


def extract_google_benchmarks(data: dict[str, Any]) -> dict[str, list[float]]:
  """Extract repeated real_time samples normalized to nanoseconds."""
  series: dict[str, list[float]] = {}
  for entry in data.get("benchmarks", []):
    if not isinstance(entry, dict):
      continue
    if entry.get("aggregate_name"):
      continue
    if entry.get("run_type") == "aggregate":
      continue
    raw_time = entry.get("real_time")
    if not isinstance(raw_time, (int, float)) or isinstance(raw_time, bool):
      continue
    unit = str(entry.get("time_unit", "ns"))
    scale = TIME_UNIT_TO_NS.get(unit, 1.0)
    value_ns = float(raw_time) * scale
    if not math.isfinite(value_ns):
      continue
    base_name = entry.get("run_name") or entry.get("name") or "unnamed"
    clean_name = REPEAT_SUFFIX_RE.sub("", str(base_name))
    series.setdefault(clean_name, []).append(value_ns)
  return series


def extract_nanobench(data: dict[str, Any]) -> dict[str, list[float]]:
  """Extract nanobench elapsed values normalized to nanoseconds."""
  series: dict[str, list[float]] = {}
  for entry in data.get("results", []):
    if not isinstance(entry, dict):
      continue
    name = str(entry.get("name") or entry.get("title") or "unnamed")
    samples: list[float] = []
    raw_elapsed = entry.get("elapsed")
    if isinstance(raw_elapsed, list):
      for item in raw_elapsed:
        if isinstance(item, (int, float)) and not isinstance(item, bool):
          samples.append(float(item) * 1_000_000_000.0)
    if not samples:
      raw_samples = entry.get("samples")
      if isinstance(raw_samples, list):
        for item in raw_samples:
          if isinstance(item, (int, float)) and not isinstance(item, bool):
            samples.append(float(item) * 1_000_000_000.0)
          elif isinstance(item, dict) and isinstance(item.get("elapsed"), (int, float)):
            samples.append(float(item["elapsed"]) * 1_000_000_000.0)
    if not samples:
      med = entry.get("median(elapsed)")
      if isinstance(med, (int, float)) and not isinstance(med, bool):
        samples.append(float(med) * 1_000_000_000.0)
    finite_samples = [val for val in samples if math.isfinite(val)]
    if finite_samples:
      series.setdefault(name, []).extend(finite_samples)
  return series


def extract_latency(data: dict[str, Any]) -> dict[str, list[float]]:
  """Extract latency percentile metrics in nanoseconds."""
  series: dict[str, list[float]] = {}
  for key in LATENCY_KEYS:
    value = data.get(key)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
      fval = float(value)
      if math.isfinite(fval):
        series[key] = [fval]
  return series


def detect_and_extract(data: Any) -> tuple[str, dict[str, list[float]]]:
  """Detect benchmark JSON format and return (format_name, metric_series)."""
  if not isinstance(data, dict):
    raise ValueError("Input JSON root must be an object.")
  if isinstance(data.get("benchmarks"), list):
    return "google_benchmark", extract_google_benchmarks(data)
  if isinstance(data.get("results"), list):
    return "nanobench", extract_nanobench(data)
  if data.get("benchmark") == "core_latency" or "p50_ns" in data:
    return "latency", extract_latency(data)
  raise ValueError("Unsupported benchmark JSON format.")


def compute_quantile(sorted_values: list[float], q: float) -> float:
  """Compute a linear-interpolated quantile from sorted values."""
  if not sorted_values:
    raise ValueError("Cannot compute quantile of empty sequence.")
  if len(sorted_values) == 1:
    return sorted_values[0]
  pos = q * (len(sorted_values) - 1)
  low = int(math.floor(pos))
  high = int(math.ceil(pos))
  if low == high:
    return sorted_values[low]
  weight = pos - low
  return sorted_values[low] * (1.0 - weight) + sorted_values[high] * weight


def compute_median(values: list[float]) -> float:
  """Compute the median of a non-empty list of floats."""
  return compute_quantile(sorted(values), 0.5)


def compute_trimmed_mean(values: list[float], trim_fraction: float = 0.10) -> float:
  """Compute the symmetric trimmed mean."""
  ordered = sorted(values)
  count = len(ordered)
  trim_count = int(math.floor(count * trim_fraction))
  if 2 * trim_count >= count:
    return sum(ordered) / count
  sliced = ordered[trim_count : count - trim_count]
  return sum(sliced) / len(sliced)


def compute_iqr(values: list[float]) -> float:
  """Compute the interquartile range (Q3 - Q1)."""
  ordered = sorted(values)
  return compute_quantile(ordered, 0.75) - compute_quantile(ordered, 0.25)


def compute_mad(values: list[float]) -> float:
  """Compute the median absolute deviation from the median."""
  med = compute_median(values)
  deviations = [abs(value - med) for value in values]
  return compute_median(deviations)


def assign_ranks(combined: list[tuple[float, int]]) -> tuple[list[float], list[int]]:
  """Assign average ranks with tie handling and return tie group sizes."""
  ordered = sorted(enumerate(combined), key=lambda pair: pair[1][0])
  ranks = [0.0] * len(combined)
  tie_counts: list[int] = []
  idx = 0
  total = len(ordered)
  while idx < total:
    end = idx + 1
    while end < total and ordered[end][1][0] == ordered[idx][1][0]:
      end += 1
    avg_rank = 0.5 * ((idx + 1) + end)
    group_size = end - idx
    if group_size > 1:
      tie_counts.append(group_size)
    for pos in range(idx, end):
      original_idx = ordered[pos][0]
      ranks[original_idx] = avg_rank
    idx = end
  return ranks, tie_counts


def exact_two_sided_rank_p(
    ranks: list[float],
    sample_a_size: int,
    sample_b_size: int,
) -> float:
  """Compute exact two-sided Mann-Whitney p-value using doubled rank DP."""
  doubled_ranks = [int(round(rank * 2.0)) for rank in ranks]
  total_n = sample_a_size + sample_b_size
  if sample_a_size <= sample_b_size:
    target_k = sample_a_size
    observed_sum = sum(doubled_ranks[:sample_a_size])
  else:
    target_k = sample_b_size
    observed_sum = sum(doubled_ranks[sample_a_size:])

  mean_doubled = target_k * (total_n + 1)
  observed_diff = abs(observed_sum - mean_doubled)

  dp: list[dict[int, int]] = [{} for _ in range(target_k + 1)]
  dp[0][0] = 1
  for rank_val in doubled_ranks:
    for count in range(target_k - 1, -1, -1):
      current = dp[count]
      if not current:
        continue
      nxt = dp[count + 1]
      for rsum, ways in current.items():
        new_sum = rsum + rank_val
        nxt[new_sum] = nxt.get(new_sum, 0) + ways

  distribution = dp[target_k]
  total_ways = sum(distribution.values())
  if total_ways == 0:
    return 1.0
  extreme_ways = sum(
      ways for rsum, ways in distribution.items() if abs(rsum - mean_doubled) >= observed_diff
  )
  return min(1.0, extreme_ways / total_ways)


def mann_whitney_u_test(
    baseline: list[float],
    candidate: list[float],
) -> tuple[float | None, float | None]:
  """Run a two-sided Mann-Whitney U test (exact small-n or tie-corrected normal)."""
  n1 = len(baseline)
  n2 = len(candidate)
  if n1 < 2 or n2 < 2:
    return None, None

  combined = [(val, 0) for val in baseline] + [(val, 1) for val in candidate]
  ranks, tie_counts = assign_ranks(combined)
  rank_sum_candidate = sum(ranks[n1:])
  u_candidate = rank_sum_candidate - (n2 * (n2 + 1)) / 2.0
  u_stat = min(u_candidate, (n1 * n2) - u_candidate)

  if n1 * n2 <= 100:
    return u_stat, exact_two_sided_rank_p(ranks, n1, n2)

  total_n = n1 + n2
  mu_u = (n1 * n2) / 2.0
  tie_correction = sum((t**3) - t for t in tie_counts) / (total_n * (total_n - 1))
  var_u = (n1 * n2 / 12.0) * ((total_n + 1) - tie_correction)
  if var_u <= 0.0:
    return u_stat, 1.0
  z_score = max(0.0, abs(u_candidate - mu_u) - 0.5) / math.sqrt(var_u)
  p_value = math.erfc(z_score / math.sqrt(2.0))
  return u_stat, min(1.0, max(0.0, p_value))


def cliffs_delta_and_a12(
    baseline: list[float],
    candidate: list[float],
) -> tuple[float, float]:
  """Compute Cliff's delta and Vargha-Delaney A12 (candidate vs baseline)."""
  greater = 0
  less = 0
  equal = 0
  for cand in candidate:
    for base in baseline:
      if cand > base:
        greater += 1
      elif cand < base:
        less += 1
      else:
        equal += 1
  denom = len(baseline) * len(candidate)
  delta = (greater - less) / denom
  a12 = (greater + 0.5 * equal) / denom
  return delta, a12


def bootstrap_median_ratio_ci(
    baseline: list[float],
    candidate: list[float],
    resamples: int = 1000,
    seed: int = 42,
) -> list[float] | None:
  """Compute deterministic non-parametric bootstrap 95% CI for median ratio."""
  if len(baseline) < 2 or len(candidate) < 2:
    return None
  rng = random.Random(seed)
  n_base = len(baseline)
  n_cand = len(candidate)
  ratios: list[float] = []
  for _ in range(resamples):
    base_sample = [baseline[rng.randrange(n_base)] for _ in range(n_base)]
    cand_sample = [candidate[rng.randrange(n_cand)] for _ in range(n_cand)]
    base_med = compute_median(base_sample)
    if base_med == 0.0:
      continue
    ratios.append(compute_median(cand_sample) / base_med)
  if not ratios:
    return None
  ratios.sort()
  return [compute_quantile(ratios, 0.025), compute_quantile(ratios, 0.975)]


def classify_metric(
    pct_change: float | None,
    min_samples: int,
    p_value: float | None,
    cliff_delta: float,
    alpha: float,
    min_cliff: float,
    fail_threshold: float | None,
) -> tuple[str, bool]:
  """Return (status_label, is_regression) for a single metric comparison."""
  if pct_change is None:
    return "changed", False

  if min_samples < 3:
    if fail_threshold is not None:
      changed = abs(pct_change) > fail_threshold
      regressed = pct_change > fail_threshold
      return ("changed" if changed else "unchanged"), regressed
    return ("changed" if pct_change != 0.0 else "unchanged"), False

  significant = (
      p_value is not None and p_value < alpha and abs(cliff_delta) >= min_cliff
  )
  if not significant:
    return "unchanged", False

  if fail_threshold is not None:
    if pct_change > fail_threshold:
      return "regression", True
    if pct_change < -fail_threshold:
      return "improvement", False
    return "unchanged", False

  if pct_change > 0.0:
    return "regression", False
  if pct_change < 0.0:
    return "improvement", False
  return "unchanged", False


def compare_series(
    name: str,
    baseline: list[float],
    candidate: list[float],
    alpha: float,
    min_cliff: float,
    fail_threshold: float | None,
) -> dict[str, Any]:
  """Compute full comparison statistics for one benchmark metric."""
  base_med = compute_median(baseline)
  cand_med = compute_median(candidate)
  if base_med == 0.0:
    ratio: float | None = 1.0 if cand_med == 0.0 else None
    pct_change: float | None = 0.0 if cand_med == 0.0 else None
  else:
    ratio = cand_med / base_med
    pct_change = (cand_med - base_med) / base_med * 100.0

  u_stat, p_value = mann_whitney_u_test(baseline, candidate)
  cliff_delta, a12 = cliffs_delta_and_a12(baseline, candidate)
  ci_95 = bootstrap_median_ratio_ci(baseline, candidate)
  min_samples = min(len(baseline), len(candidate))
  status, is_regression = classify_metric(
      pct_change=pct_change,
      min_samples=min_samples,
      p_value=p_value,
      cliff_delta=cliff_delta,
      alpha=alpha,
      min_cliff=min_cliff,
      fail_threshold=fail_threshold,
  )

  return {
      "name": name,
      "baseline_count": len(baseline),
      "candidate_count": len(candidate),
      "baseline_median": base_med,
      "candidate_median": cand_med,
      "ratio": ratio,
      "pct_change": pct_change,
      "min": min(candidate),
      "baseline_min": min(baseline),
      "trimmed_mean": compute_trimmed_mean(candidate, 0.10),
      "baseline_trimmed_mean": compute_trimmed_mean(baseline, 0.10),
      "iqr": compute_iqr(candidate),
      "baseline_iqr": compute_iqr(baseline),
      "mad": compute_mad(candidate),
      "baseline_mad": compute_mad(baseline),
      "mann_whitney_u": u_stat,
      "p_value": p_value,
      "cliff_delta": cliff_delta,
      "a12": a12,
      "median_ratio_ci_95": ci_95,
      "status": status,
      "regression": is_regression,
  }


def format_float(value: float | None, digits: int = 3) -> str:
  """Format a float value or return 'n/a' when absent."""
  if value is None:
    return "n/a"
  return f"{value:.{digits}f}"


def render_markdown(report: dict[str, Any]) -> str:
  """Render a Markdown comparison table."""
  lines = [
      "# Benchmark Comparison",
      "",
      (
          f"- Baseline format: `{report['baseline_format']}`"
          f" | Candidate format: `{report['candidate_format']}`"
      ),
      f"- Metrics compared: {report['metrics_compared']}",
      f"- Regressions: {report['regressions_count']}",
      "",
      (
          "| Metric | Baseline Median | Candidate Median | Change % | Ratio"
          " | p-value | Cliff's delta | A12 | 95% CI | Status |"
      ),
      "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | :---: |",
  ]
  for item in report["comparisons"]:
    ci = item["median_ratio_ci_95"]
    ci_str = f"[{ci[0]:.3f}, {ci[1]:.3f}]" if ci is not None else "n/a"
    pct_str = format_float(item["pct_change"], 2)
    if pct_str != "n/a":
      pct_str = f"{pct_str}%"
    lines.append(
        f"| `{item['name']}`"
        f" | {format_float(item['baseline_median'], 2)}"
        f" | {format_float(item['candidate_median'], 2)}"
        f" | {pct_str}"
        f" | {format_float(item['ratio'], 4)}"
        f" | {format_float(item['p_value'], 4)}"
        f" | {format_float(item['cliff_delta'], 3)}"
        f" | {format_float(item['a12'], 3)}"
        f" | {ci_str}"
        f" | {item['status']} |"
    )
  lines.append("")
  return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
  """Parse command-line arguments."""
  parser = argparse.ArgumentParser(
      description="Compare baseline and candidate benchmark JSON reports."
  )
  parser.add_argument("--baseline", required=True, type=Path, help="Baseline JSON file.")
  parser.add_argument("--candidate", required=True, type=Path, help="Candidate JSON file.")
  parser.add_argument("--json-out", type=Path, default=None, help="Output JSON report path.")
  parser.add_argument("--md-out", type=Path, default=None, help="Output Markdown report path.")
  parser.add_argument(
      "--fail-on-regression",
      type=float,
      default=None,
      metavar="PCT",
      help="Exit non-zero if a metric slows down by more than PCT percent.",
  )
  parser.add_argument(
      "--alpha",
      type=float,
      default=0.05,
      help="Significance level for the Mann-Whitney U test.",
  )
  parser.add_argument(
      "--min-cliff",
      type=float,
      default=0.33,
      help="Minimum absolute Cliff's delta required for significance.",
  )
  return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
  """Entry point."""
  args = parse_args(argv)
  try:
    base_fmt, base_series = detect_and_extract(load_json(args.baseline))
    cand_fmt, cand_series = detect_and_extract(load_json(args.candidate))
  except (OSError, json.JSONDecodeError, ValueError) as exc:
    print(f"Error: {exc}", file=sys.stderr)
    return 2

  common_names = sorted(set(base_series) & set(cand_series))
  comparisons = [
      compare_series(
          name=name,
          baseline=base_series[name],
          candidate=cand_series[name],
          alpha=args.alpha,
          min_cliff=args.min_cliff,
          fail_threshold=args.fail_on_regression,
      )
      for name in common_names
  ]
  regressions = [item for item in comparisons if item["regression"]]

  report: dict[str, Any] = {
      "baseline_format": base_fmt,
      "candidate_format": cand_fmt,
      "alpha": args.alpha,
      "min_cliff": args.min_cliff,
      "fail_on_regression_pct": args.fail_on_regression,
      "metrics_compared": len(comparisons),
      "regressions_count": len(regressions),
      "comparisons": comparisons,
  }

  if args.json_out is not None:
    write_text(args.json_out, json.dumps(report, indent=2) + "\n")
  if args.md_out is not None:
    write_text(args.md_out, render_markdown(report))
  if args.json_out is None and args.md_out is None:
    print(json.dumps(report, indent=2))

  if args.fail_on_regression is not None and regressions:
    names = ", ".join(item["name"] for item in regressions)
    print(
        f"Regression detected (>{args.fail_on_regression}%): {names}",
        file=sys.stderr,
    )
    return 1
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
