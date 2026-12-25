#!/usr/bin/env python3
"""Analyze Clang -ftime-trace JSON files and Ninja build logs."""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys
from typing import Any

SKIP_DIR_PARTS = {
    "CMakeConfigureLog",
    "pkgRedirects",
    "ShowIncludes",
}


def should_skip_path(path: Path, build_dir: Path) -> bool:
    """Return True when a JSON file is build metadata instead of a trace."""
    if path.name == "compile_commands.json":
        return True
    try:
        rel = path.relative_to(build_dir)
    except ValueError:
        rel = path
    parts = rel.parts
    if ".cmake" in parts:
        return True
    for part in parts:
        if part in SKIP_DIR_PARTS or part.startswith("Find"):
            return True
    if "CMakeFiles" in parts:
        idx = parts.index("CMakeFiles")
        if idx + 1 < len(parts):
            next_part = parts[idx + 1]
            if next_part and next_part[0].isdigit():
                return True
    return False


def derive_tu_name(path: Path, build_dir: Path, events: list[dict[str, Any]]) -> str:
    """Extract a readable translation unit name for a trace file."""
    for event in events:
        if event.get("name") == "ExecuteCompiler":
            args = event.get("args")
            if isinstance(args, dict):
                detail = args.get("detail")
                if isinstance(detail, str) and detail.strip():
                    return detail.strip()
    try:
        rel = path.relative_to(build_dir).as_posix()
    except ValueError:
        rel = path.as_posix()
    if rel.endswith(".json"):
        rel = rel[:-5]
    if rel.startswith("CMakeFiles/"):
        marker = ".dir/"
        pos = rel.find(marker)
        if pos != -1:
            rel = rel[pos + len(marker) :]
    return rel


def update_stat(
    stats: dict[str, list[float]],
    name: str,
    dur_ms: float,
) -> None:
    """Add duration and occurrence count to an aggregation bucket."""
    entry = stats[name]
    if not entry:
        entry.extend([0.0, 0.0])
    entry[0] += dur_ms
    entry[1] += 1.0


def parse_trace_file(path: Path) -> list[dict[str, Any]] | None:
    """Load a traceEvents list from a Clang -ftime-trace JSON file."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    events = raw.get("traceEvents")
    if not isinstance(events, list):
        return None
    return [ev for ev in events if isinstance(ev, dict)]


def process_trace_events(
    events: list[dict[str, Any]],
    header_stats: dict[str, list[float]],
    template_stats: dict[str, list[float]],
) -> tuple[float, float, float]:
    """Aggregate one translation unit and return (tu_ms, opt_ms, codegen_ms)."""
    tu_ms = 0.0
    opt_ms = 0.0
    codegen_ms = 0.0
    for event in events:
        if event.get("ph") != "X":
            continue
        dur = event.get("dur")
        if not isinstance(dur, (int, float)):
            continue
        dur_ms = float(dur) / 1000.0
        name = event.get("name")
        args = event.get("args")
        detail = args.get("detail") if isinstance(args, dict) else None
        if name == "ExecuteCompiler":
            tu_ms += dur_ms
        elif name == "Source" and isinstance(detail, str) and detail:
            update_stat(header_stats, detail, dur_ms)
        elif name in {"InstantiateClass", "InstantiateFunction"}:
            if isinstance(detail, str) and detail:
                update_stat(template_stats, detail, dur_ms)
        elif name == "OptModule":
            opt_ms += dur_ms
        elif name == "CodeGen Function":
            codegen_ms += dur_ms
    return tu_ms, opt_ms, codegen_ms


def format_top_stats(
    stats: dict[str, list[float]],
    top_n: int,
) -> list[dict[str, Any]]:
    """Sort aggregated duration/count entries and return the top N."""
    ranked = sorted(stats.items(), key=lambda item: item[1][0], reverse=True)
    return [
        {"name": name, "ms": round(values[0], 3), "count": int(values[1])}
        for name, values in ranked[:top_n]
    ]


def parse_ninja_log(
    build_dir: Path,
    top_n: int,
) -> tuple[float | None, list[dict[str, Any]]]:
    """Parse .ninja_log and return latest build wall time and slowest edges."""
    log_path = build_dir / ".ninja_log"
    if not log_path.is_file():
        return None, []
    entries: list[tuple[int, int, str]] = []
    prev_end = -1
    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None, []
    for line in lines:
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 4:
            continue
        try:
            start_ms = int(parts[0])
            end_ms = int(parts[1])
        except ValueError:
            continue
        output = parts[3]
        if end_ms < prev_end:
            entries.clear()
        prev_end = end_ms
        entries.append((start_ms, end_ms, output))
    if not entries:
        return None, []
    min_start = min(item[0] for item in entries)
    max_end = max(item[1] for item in entries)
    wall_ms = round(float(max_end - min_start), 3)
    ranked = sorted(entries, key=lambda item: item[1] - item[0], reverse=True)
    critical = [
        {"output": output, "ms": round(float(end_ms - start_ms), 3)}
        for start_ms, end_ms, output in ranked[:top_n]
    ]
    return wall_ms, critical


def render_markdown(
    report: dict[str, Any],
    opt_module_ms: float,
    codegen_ms: float,
) -> str:
    """Format compile-time analysis results as Markdown."""
    lines = [
        "# Compile-Time Analysis",
        "",
        f"- Translation units: `{report['translation_units']}`",
        f"- Total compiler time: `{report['total_compile_ms']:.3f} ms`",
        f"- Total OptModule time: `{opt_module_ms:.3f} ms`",
        f"- Total CodeGen Function time: `{codegen_ms:.3f} ms`",
    ]
    ninja_wall = report["ninja_wall_ms"]
    if ninja_wall is not None:
        lines.append(f"- Ninja wall time: `{ninja_wall:.3f} ms`")
    lines.extend(["", "## Slowest Translation Units", "", "| Translation Unit | ms |", "| --- | ---: |"])
    for item in report["slowest_tus"]:
        lines.append(f"| `{item['name']}` | {item['ms']:.3f} |")
    lines.extend(["", "## Slowest Headers", "", "| Header | ms | Count |", "| --- | ---: | ---: |"])
    for item in report["slowest_headers"]:
        lines.append(f"| `{item['name']}` | {item['ms']:.3f} | {item['count']} |")
    lines.extend(["", "## Slowest Templates", "", "| Template | ms | Count |", "| --- | ---: | ---: |"])
    for item in report["slowest_templates"]:
        lines.append(f"| `{item['name']}` | {item['ms']:.3f} | {item['count']} |")
    if report["ninja_critical_path"]:
        lines.extend(["", "## Ninja Critical Path", "", "| Output | ms |", "| --- | ---: |"])
        for item in report["ninja_critical_path"]:
            lines.append(f"| `{item['output']}` | {item['ms']:.3f} |")
    lines.append("")
    return "\n".join(lines)


def write_output(path_str: str, content: str) -> None:
    """Write text to a file path, creating parent directories first."""
    out_path = Path(path_str)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(content, encoding="utf-8")


def analyze_build_dir(
    build_dir: Path,
    top_n: int,
    merge_traces: bool,
) -> tuple[dict[str, Any], list[dict[str, Any]], float, float]:
    """Scan build_dir for time-trace JSON files and aggregate metrics."""
    header_stats: dict[str, list[float]] = defaultdict(list)
    template_stats: dict[str, list[float]] = defaultdict(list)
    tu_durations: list[dict[str, Any]] = []
    merged_events: list[dict[str, Any]] = []
    total_ms = 0.0
    total_opt_ms = 0.0
    total_codegen_ms = 0.0
    tu_index = 0

    if build_dir.is_dir():
        for json_path in sorted(build_dir.rglob("*.json")):
            if not json_path.is_file() or should_skip_path(json_path, build_dir):
                continue
            events = parse_trace_file(json_path)
            if events is None:
                continue
            tu_index += 1
            tu_name = derive_tu_name(json_path, build_dir, events)
            tu_ms, opt_ms, codegen_ms = process_trace_events(
                events,
                header_stats,
                template_stats,
            )
            total_ms += tu_ms
            total_opt_ms += opt_ms
            total_codegen_ms += codegen_ms
            tu_durations.append({"name": tu_name, "ms": round(tu_ms, 3)})
            if merge_traces:
                for event in events:
                    copied = dict(event)
                    copied["pid"] = tu_index
                    merged_events.append(copied)
    else:
        print(f"Warning: build directory not found: {build_dir}", file=sys.stderr)

    tu_durations.sort(key=lambda item: item["ms"], reverse=True)
    ninja_wall_ms, ninja_critical_path = parse_ninja_log(build_dir, top_n)
    report: dict[str, Any] = {
        "total_compile_ms": round(total_ms, 3),
        "translation_units": len(tu_durations),
        "slowest_tus": tu_durations[:top_n],
        "slowest_headers": format_top_stats(header_stats, top_n),
        "slowest_templates": format_top_stats(template_stats, top_n),
        "ninja_wall_ms": ninja_wall_ms,
        "ninja_critical_path": ninja_critical_path,
    }
    return report, merged_events, total_opt_ms, total_codegen_ms


def build_parser() -> argparse.ArgumentParser:
    """Create the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description="Analyze Clang -ftime-trace files and Ninja logs.",
    )
    parser.add_argument(
        "--build-dir",
        default="build/clang-time-trace",
        help="Build directory to scan for trace JSON files.",
    )
    parser.add_argument("--json-out", help="Write JSON report to this path.")
    parser.add_argument("--md-out", help="Write Markdown report to this path.")
    parser.add_argument(
        "--trace-out",
        help="Write merged Chrome trace JSON to this path.",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=10,
        help="Number of top entries to keep per category.",
    )
    parser.add_argument(
        "--max-total-ms",
        type=float,
        help="Fail when total_compile_ms exceeds this threshold.",
    )
    return parser


def main() -> int:
    """Entry point for compile-time analysis."""
    args = build_parser().parse_args()
    top_n = max(1, args.top)
    report, merged_events, opt_ms, codegen_ms = analyze_build_dir(
        Path(args.build_dir),
        top_n,
        bool(args.trace_out),
    )

    if args.json_out:
        write_output(args.json_out, json.dumps(report, indent=2) + "\n")
    if args.md_out:
        write_output(args.md_out, render_markdown(report, opt_ms, codegen_ms))
    if args.trace_out:
        trace_payload = {"traceEvents": merged_events}
        write_output(args.trace_out, json.dumps(trace_payload) + "\n")

    print(
        f"Analyzed {report['translation_units']} translation units: "
        f"total={report['total_compile_ms']:.3f} ms, "
        f"opt_module={opt_ms:.3f} ms, codegen={codegen_ms:.3f} ms"
    )
    if args.max_total_ms is not None and report["total_compile_ms"] > args.max_total_ms:
        print(
            f"Error: total_compile_ms {report['total_compile_ms']:.3f} ms "
            f"exceeds limit {args.max_total_ms:.3f} ms.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
