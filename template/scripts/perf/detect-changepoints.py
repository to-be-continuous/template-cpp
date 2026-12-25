#!/usr/bin/env python3
"""Detect performance change points in JSONL history using E-Divisive Means."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path
import random
import sys
from typing import Any

METADATA_KEYS: frozenset[str] = frozenset({
    "git_sha",
    "timestamp_utc",
    "timestamp",
    "commit",
    "sha",
    "ref",
    "branch",
    "pipeline_id",
    "job_id",
    "schema_version",
    "run_id",
    "tag",
    "author",
})


@dataclass(frozen=True)
class Observation:
  """Single numeric observation tied to a history record."""

  record_index: int
  value: float
  git_sha: str | None
  timestamp_utc: str | None


def write_text(path: Path, content: str) -> None:
  """Write UTF-8 text and create parent directories when needed."""
  path.parent.mkdir(parents=True, exist_ok=True)
  path.write_text(content, encoding="utf-8")


def flatten_numeric(obj: dict[str, Any], prefix: str = "") -> dict[str, float]:
  """Flatten nested dictionaries into dot-separated finite float metrics."""
  result: dict[str, float] = {}
  for key, value in obj.items():
    if not prefix and key in METADATA_KEYS:
      continue
    full_key = f"{prefix}.{key}" if prefix else str(key)
    if isinstance(value, dict):
      result.update(flatten_numeric(value, full_key))
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
      fval = float(value)
      if math.isfinite(fval):
        result[full_key] = fval
  return result


def load_history(path: Path) -> tuple[int, dict[str, list[Observation]]]:
  """Load a JSONL history file and group observations by metric name."""
  series: dict[str, list[Observation]] = {}
  record_count = 0
  with path.open("r", encoding="utf-8") as handle:
    for line_no, raw_line in enumerate(handle, start=1):
      line = raw_line.strip()
      if not line:
        continue
      try:
        record = json.loads(line)
      except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON on line {line_no}: {exc}") from exc
      if not isinstance(record, dict):
        raise ValueError(f"Line {line_no} must be a JSON object.")
      git_sha = record.get("git_sha")
      ts_utc = record.get("timestamp_utc")
      sha_str = str(git_sha) if git_sha is not None else None
      ts_str = str(ts_utc) if ts_utc is not None else None
      metrics = flatten_numeric(record)
      for name, val in metrics.items():
        series.setdefault(name, []).append(
            Observation(
                record_index=record_count,
                value=val,
                git_sha=sha_str,
                timestamp_utc=ts_str,
            )
        )
      record_count += 1
  return record_count, series


def build_distance_matrix(values: list[float]) -> list[list[float]]:
  """Build pairwise L1 Euclidean distance matrix for a 1D series."""
  size = len(values)
  matrix = [[0.0] * size for _ in range(size)]
  for i in range(size):
    vi = values[i]
    row_i = matrix[i]
    for j in range(i + 1, size):
      dist = abs(vi - values[j])
      row_i[j] = dist
      matrix[j][i] = dist
  return matrix


def max_energy_split(
    indices: list[int],
    dist: list[list[float]],
    min_size: int,
) -> tuple[int, float]:
  """Find the split offset maximizing the E-Divisive energy statistic."""
  length = len(indices)
  if length < 2 * min_size:
    return -1, 0.0

  n1 = min_size
  n2 = length - min_size

  sum_xx = 0.0
  for i in range(n1):
    row = dist[indices[i]]
    for j in range(i + 1, n1):
      sum_xx += row[indices[j]]
  sum_xx *= 2.0

  sum_yy = 0.0
  for i in range(n1, length):
    row = dist[indices[i]]
    for j in range(i + 1, length):
      sum_yy += row[indices[j]]
  sum_yy *= 2.0

  sum_xy = 0.0
  for i in range(n1):
    row = dist[indices[i]]
    for j in range(n1, length):
      sum_xy += row[indices[j]]

  best_tau = -1
  best_q = -1.0

  for tau in range(min_size, length - min_size + 1):
    cur_n1 = tau
    cur_n2 = length - tau
    mean_xy = sum_xy / (cur_n1 * cur_n2)
    mean_xx = sum_xx / (cur_n1 * cur_n1)
    mean_yy = sum_yy / (cur_n2 * cur_n2)
    energy = max(0.0, (2.0 * mean_xy) - mean_xx - mean_yy)
    q_stat = (cur_n1 * cur_n2 / length) * energy
    if q_stat > best_q:
      best_q = q_stat
      best_tau = tau

    if tau < length - min_size:
      moved = indices[tau]
      moved_row = dist[moved]
      to_x = 0.0
      for i in range(cur_n1):
        to_x += moved_row[indices[i]]
      to_y = 0.0
      for j in range(tau + 1, length):
        to_y += moved_row[indices[j]]
      sum_xx += 2.0 * to_x
      sum_yy -= 2.0 * to_y
      sum_xy += to_y - to_x

  return best_tau, best_q


def permutation_pvalue(
    indices: list[int],
    dist: list[list[float]],
    observed_q: float,
    min_size: int,
    permutations: int,
    rng: random.Random,
) -> float:
  """Estimate significance of the best split using random permutations."""
  if permutations <= 0:
    return 0.0
  work = list(indices)
  exceed = 0
  for _ in range(permutations):
    rng.shuffle(work)
    _, perm_q = max_energy_split(work, dist, min_size)
    if perm_q >= observed_q:
      exceed += 1
  return (exceed + 1.0) / (permutations + 1.0)


def recursive_segment(
    indices: list[int],
    dist: list[list[float]],
    min_size: int,
    permutations: int,
    pvalue_threshold: float,
    rng: random.Random,
    found: list[tuple[int, float]],
) -> None:
  """Recursively detect significant change points via binary segmentation."""
  if len(indices) < 2 * min_size:
    return
  split_offset, q_stat = max_energy_split(indices, dist, min_size)
  if split_offset < 0 or q_stat <= 0.0:
    return
  p_value = permutation_pvalue(
      indices=indices,
      dist=dist,
      observed_q=q_stat,
      min_size=min_size,
      permutations=permutations,
      rng=rng,
  )
  if p_value <= pvalue_threshold:
    found.append((indices[split_offset], p_value))
    recursive_segment(
        indices[:split_offset],
        dist,
        min_size,
        permutations,
        pvalue_threshold,
        rng,
        found,
    )
    recursive_segment(
        indices[split_offset:],
        dist,
        min_size,
        permutations,
        pvalue_threshold,
        rng,
        found,
    )


def analyze_metric(
    name: str,
    observations: list[Observation],
    min_size: int,
    permutations: int,
    pvalue_threshold: float,
    rng: random.Random,
) -> list[dict[str, Any]]:
  """Detect change points for one metric observation series."""
  if len(observations) < 2 * min_size:
    return []
  values = [obs.value for obs in observations]
  dist = build_distance_matrix(values)
  all_indices = list(range(len(observations)))
  found: list[tuple[int, float]] = []
  recursive_segment(
      indices=all_indices,
      dist=dist,
      min_size=min_size,
      permutations=permutations,
      pvalue_threshold=pvalue_threshold,
      rng=rng,
      found=found,
  )
  found.sort(key=lambda pair: pair[0])

  boundaries = [0] + [pos for pos, _ in found] + [len(observations)]
  events: list[dict[str, Any]] = []
  for idx, (pos, p_value) in enumerate(found):
    before_slice = values[boundaries[idx] : pos]
    after_slice = values[pos : boundaries[idx + 2]]
    before_mean = sum(before_slice) / len(before_slice)
    after_mean = sum(after_slice) / len(after_slice)
    if before_mean == 0.0:
      pct_change = 0.0 if after_mean == 0.0 else 100.0
    else:
      pct_change = (after_mean - before_mean) / before_mean * 100.0
    direction = "regression" if after_mean >= before_mean else "improvement"
    obs = observations[pos]
    events.append({
        "metric": name,
        "index": obs.record_index,
        "git_sha": obs.git_sha,
        "timestamp_utc": obs.timestamp_utc,
        "before_mean": before_mean,
        "after_mean": after_mean,
        "pct_change": pct_change,
        "p_value": p_value,
        "direction": direction,
    })
  return events


def render_markdown(report: dict[str, Any]) -> str:
  """Render detected change points as a Markdown report."""
  lines = [
      "# Change-Point Detection Report",
      "",
      f"- History records: {report['series_count']}",
      f"- Metrics analyzed: {report['metrics_analyzed']}",
      f"- Change points found: {len(report['changepoints'])}",
      "",
  ]
  if not report["changepoints"]:
    lines.append("No statistically significant change points were detected.")
    lines.append("")
    return "\n".join(lines)

  lines.extend([
      (
          "| Metric | Index | SHA | Timestamp | Before Mean | After Mean"
          " | Change % | p-value | Direction |"
      ),
      "| --- | ---: | :---: | :---: | ---: | ---: | ---: | ---: | :---: |",
  ])
  for cp in report["changepoints"]:
    sha = cp["git_sha"] or "n/a"
    ts = cp["timestamp_utc"] or "n/a"
    lines.append(
        f"| `{cp['metric']}`"
        f" | {cp['index']}"
        f" | `{sha}`"
        f" | {ts}"
        f" | {cp['before_mean']:.2f}"
        f" | {cp['after_mean']:.2f}"
        f" | {cp['pct_change']:.2f}%"
        f" | {cp['p_value']:.4f}"
        f" | {cp['direction']} |"
    )
  lines.append("")
  return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
  """Parse command-line arguments."""
  parser = argparse.ArgumentParser(
      description="Detect performance change points using E-Divisive Means."
  )
  parser.add_argument("--history", required=True, type=Path, help="Input JSONL history file.")
  parser.add_argument("--metric", default=None, help="Optional single metric name to analyze.")
  parser.add_argument("--json-out", type=Path, default=None, help="Output JSON report path.")
  parser.add_argument("--md-out", type=Path, default=None, help="Output Markdown report path.")
  parser.add_argument(
      "--permutations",
      type=int,
      default=200,
      help="Number of permutations per split test.",
  )
  parser.add_argument(
      "--pvalue",
      type=float,
      default=0.05,
      help="Maximum p-value threshold to accept a change point.",
  )
  parser.add_argument(
      "--min-size",
      type=int,
      default=3,
      help="Minimum segment size on each side of a change point.",
  )
  parser.add_argument(
      "--fail-on-regression",
      action="store_true",
      help="Exit non-zero if any regression change point is detected.",
  )
  return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
  """Entry point."""
  args = parse_args(argv)
  if args.min_size < 1:
    print("Error: --min-size must be at least 1.", file=sys.stderr)
    return 2
  try:
    series_count, series = load_history(args.history)
  except (OSError, ValueError) as exc:
    print(f"Error: {exc}", file=sys.stderr)
    return 2

  if args.metric is not None:
    metric_names = [args.metric] if args.metric in series else []
  else:
    metric_names = sorted(series)

  rng = random.Random(42)
  changepoints: list[dict[str, Any]] = []
  for name in metric_names:
    changepoints.extend(
        analyze_metric(
            name=name,
            observations=series[name],
            min_size=args.min_size,
            permutations=args.permutations,
            pvalue_threshold=args.pvalue,
            rng=rng,
        )
    )

  report: dict[str, Any] = {
      "series_count": series_count,
      "metrics_analyzed": len(metric_names),
      "changepoints": changepoints,
  }

  if args.json_out is not None:
    write_text(args.json_out, json.dumps(report, indent=2) + "\n")
  if args.md_out is not None:
    write_text(args.md_out, render_markdown(report))
  if args.json_out is None and args.md_out is None:
    print(json.dumps(report, indent=2))

  if args.fail_on_regression:
    regressions = [cp for cp in changepoints if cp["direction"] == "regression"]
    if regressions:
      metrics = ", ".join(sorted({cp["metric"] for cp in regressions}))
      print(f"Regression change points detected: {metrics}", file=sys.stderr)
      return 1
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
