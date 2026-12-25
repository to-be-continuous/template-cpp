#!/usr/bin/env python3
"""Parse Valgrind Callgrind and DHAT outputs into structured JSON."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
import sys
from typing import Any

STANDARD_CALLGRIND_EVENTS: tuple[str, ...] = (
    "Ir",
    "Dr",
    "Dw",
    "I1mr",
    "D1mr",
    "DLmr",
)

COMPRESSED_FN_RE = re.compile(r"^\((\d+)\)(?:\s+(.*))?$")


def write_json(path: Path, data: dict[str, Any]) -> None:
  """Write formatted JSON and create parent directories when needed."""
  path.parent.mkdir(parents=True, exist_ok=True)
  path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def resolve_function_name(raw_name: str, fn_map: dict[int, str]) -> str:
  """Resolve Callgrind compressed function IDs such as '(12) foo' or '(12)'."""
  match = COMPRESSED_FN_RE.match(raw_name.strip())
  if not match:
    return raw_name.strip()
  fn_id = int(match.group(1))
  symbol = match.group(2)
  if symbol:
    clean_symbol = symbol.strip()
    fn_map[fn_id] = clean_symbol
    return clean_symbol
  return fn_map.get(fn_id, f"({fn_id})")


def is_cost_line(line: str) -> bool:
  """Return True when a Callgrind line starts with a position token."""
  first = line[0]
  return first.isdigit() or first in "+-*@"


def parse_cost_values(line: str, event_names: list[str], positions_count: int) -> dict[str, int]:
  """Extract integer event counts from a Callgrind position/cost line."""
  tokens = line.split()
  cost_tokens = tokens[positions_count:] if len(tokens) > positions_count else []
  parsed: dict[str, int] = {}
  for idx, token in enumerate(cost_tokens):
    if idx >= len(event_names):
      break
    try:
      parsed[event_names[idx]] = int(token)
    except ValueError:
      break
  return parsed


def parse_callgrind(path: Path) -> dict[str, Any]:
  """Parse a Callgrind profile text file into the repository JSON schema."""
  event_names: list[str] = []
  positions_count = 1
  summary_events: dict[str, int] = {}
  accumulated_events: dict[str, int] = {}
  fn_ir: dict[str, int] = {}
  fn_map: dict[int, str] = {}
  current_fn: str | None = None
  skip_inclusive_cost = False

  with path.open("r", encoding="utf-8") as handle:
    for raw_line in handle:
      line = raw_line.strip()
      if not line or line.startswith("#"):
        continue
      if line.startswith("positions:"):
        pos_tokens = line[len("positions:") :].split()
        if pos_tokens:
          positions_count = len(pos_tokens)
        continue
      if line.startswith("events:"):
        event_names = line[len("events:") :].split()
        continue
      if line.startswith("summary:") or line.startswith("totals:"):
        payload = line.split(":", 1)[1].split()
        for idx, token in enumerate(payload):
          if idx >= len(event_names):
            break
          try:
            summary_events[event_names[idx]] = int(token)
          except ValueError:
            pass
        continue
      if line.startswith("fn="):
        current_fn = resolve_function_name(line[3:], fn_map)
        skip_inclusive_cost = False
        continue
      if line.startswith("cfn="):
        resolve_function_name(line[4:], fn_map)
        skip_inclusive_cost = True
        continue
      if line.startswith("calls="):
        skip_inclusive_cost = True
        continue
      if not event_names or not is_cost_line(line):
        continue
      if skip_inclusive_cost:
        skip_inclusive_cost = False
        continue

      costs = parse_cost_values(line, event_names, positions_count)
      for name, count in costs.items():
        accumulated_events[name] = accumulated_events.get(name, 0) + count
      if current_fn is not None and "Ir" in costs:
        fn_ir[current_fn] = fn_ir.get(current_fn, 0) + costs["Ir"]

  events: dict[str, int] = {key: 0 for key in STANDARD_CALLGRIND_EVENTS}
  source_events = summary_events if summary_events else accumulated_events
  for key, value in source_events.items():
    events[key] = value

  top_functions = [
      {"name": name, "ir": ir_val}
      for name, ir_val in sorted(fn_ir.items(), key=lambda item: (-item[1], item[0]))[:15]
  ]

  return {
      "tool": "callgrind",
      "events": events,
      "top_functions": top_functions,
  }


def parse_dhat(path: Path) -> dict[str, Any]:
  """Parse a Valgrind DHAT JSON file into summary heap metrics.

  DHAT stores per-program-point statistics in ``pps``:
  - ``tb`` / ``tbk``: total bytes / blocks allocated over the run (summed).
  - ``gb``: bytes live at global peak ``t-gmax`` (summed for ``at_tgmax_bytes``).
  - ``eb``: bytes live at program end ``t-end`` (summed for ``at_tend_bytes``).
  - ``mb`` / ``mbk``: maximum live bytes / blocks for that individual point.
    ``max_bytes`` uses ``max(at_tgmax_bytes, max(mb))`` so it never overcounts
    non-simultaneous point peaks, and ``max_blocks`` uses ``max(gbk_sum, max(mbk))``.
  """
  with path.open("r", encoding="utf-8") as handle:
    data = json.load(handle)
  if not isinstance(data, dict):
    raise ValueError("DHAT JSON root must be an object.")
  if "dhatFileVersion" not in data or not isinstance(data.get("pps"), list):
    raise ValueError("Invalid DHAT JSON: missing dhatFileVersion or pps list.")

  total_bytes = 0
  total_blocks = 0
  at_tgmax_bytes = 0
  at_tgmax_blocks = 0
  at_tend_bytes = 0
  max_pp_bytes = 0
  max_pp_blocks = 0

  for pp in data["pps"]:
    if not isinstance(pp, dict):
      continue
    total_bytes += int(pp.get("tb", 0))
    total_blocks += int(pp.get("tbk", 0))
    at_tgmax_bytes += int(pp.get("gb", 0))
    at_tgmax_blocks += int(pp.get("gbk", 0))
    at_tend_bytes += int(pp.get("eb", 0))
    max_pp_bytes = max(max_pp_bytes, int(pp.get("mb", 0)))
    max_pp_blocks = max(max_pp_blocks, int(pp.get("mbk", 0)))

  return {
      "tool": "dhat",
      "total_bytes": total_bytes,
      "total_blocks": total_blocks,
      "max_bytes": max(at_tgmax_bytes, max_pp_bytes),
      "max_blocks": max(at_tgmax_blocks, max_pp_blocks),
      "at_tgmax_bytes": at_tgmax_bytes,
      "at_tend_bytes": at_tend_bytes,
  }


def check_ir_regression(
    result: dict[str, Any],
    baseline_path: Path,
    max_pct: float,
) -> int:
  """Compare callgrind Ir count against baseline JSON and return exit code."""
  with baseline_path.open("r", encoding="utf-8") as handle:
    baseline = json.load(handle)
  base_ir = int(baseline["events"]["Ir"])
  cand_ir = int(result["events"]["Ir"])
  if base_ir == 0:
    pct_change = 0.0 if cand_ir == 0 else math.inf
  else:
    pct_change = (cand_ir - base_ir) / base_ir * 100.0

  if pct_change > max_pct:
    print(
        f"Callgrind Ir regression: baseline={base_ir}, candidate={cand_ir},"
        f" change={pct_change:.2f}% (limit {max_pct:.2f}%)",
        file=sys.stderr,
    )
    return 1
  return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
  """Parse command-line arguments."""
  parser = argparse.ArgumentParser(
      description="Parse Valgrind Callgrind or DHAT output into JSON."
  )
  parser.add_argument(
      "--mode",
      required=True,
      choices=("callgrind", "dhat"),
      help="Parser mode.",
  )
  parser.add_argument("--input", required=True, type=Path, help="Input Callgrind or DHAT file.")
  parser.add_argument("--json-out", required=True, type=Path, help="Output JSON file path.")
  parser.add_argument(
      "--baseline",
      type=Path,
      default=None,
      help="Optional baseline Callgrind JSON for regression check.",
  )
  parser.add_argument(
      "--max-ir-regression-pct",
      type=float,
      default=None,
      help="Maximum allowed Ir increase in percent (callgrind mode).",
  )
  return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
  """Entry point."""
  args = parse_args(argv)
  try:
    if args.mode == "callgrind":
      result = parse_callgrind(args.input)
    else:
      result = parse_dhat(args.input)
    write_json(args.json_out, result)
  except (OSError, json.JSONDecodeError, ValueError, KeyError) as exc:
    print(f"Error: {exc}", file=sys.stderr)
    return 2

  if (
      args.mode == "callgrind"
      and args.baseline is not None
      and args.max_ir_regression_pct is not None
  ):
    try:
      return check_ir_regression(result, args.baseline, args.max_ir_regression_pct)
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
      print(f"Error checking baseline: {exc}", file=sys.stderr)
      return 2
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
