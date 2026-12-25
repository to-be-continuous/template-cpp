#!/usr/bin/env python3
"""Aggregate performance JSON artifacts into summary JSON, Markdown, and JSONL history."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
from typing import Any


def read_json(path: Path) -> Any | None:
    """Read and decode a JSON file if it exists and is valid."""
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"Warning: failed to read {path}: {exc}", file=sys.stderr)
        return None


def get_git_sha() -> str:
    """Return the short Git commit SHA, or 'unknown' when unavailable."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        return "unknown"
    sha = result.stdout.strip()
    if result.returncode == 0 and sha:
        return sha
    return "unknown"


def fmt_num(value: Any, decimals: int = 2) -> str:
    """Format a numeric value safely for Markdown tables."""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        return f"{value:,.{decimals}f}"
    if value is None:
        return "n/a"
    return str(value)


def render_google_benchmarks(data: Any) -> list[str]:
    """Render Google Benchmark results as Markdown."""
    lines = ["### Google Benchmark", ""]
    entries = data.get("benchmarks", []) if isinstance(data, dict) else []
    if not isinstance(entries, list) or not entries:
        return lines + ["No Google Benchmark entries.", ""]
    lines.extend([
        "| Benchmark | Real Time | CPU Time | Unit | Iterations |",
        "| --- | ---: | ---: | --- | ---: |",
    ])
    for item in entries:
        if not isinstance(item, dict):
            continue
        lines.append(
            f"| `{item.get('name', 'unknown')}` "
            f"| {fmt_num(item.get('real_time'))} "
            f"| {fmt_num(item.get('cpu_time'))} "
            f"| {item.get('time_unit', 'ns')} "
            f"| {fmt_num(item.get('iterations'))} |"
        )
    lines.append("")
    return lines


def render_nanobench(data: Any) -> list[str]:
    """Render nanobench results as Markdown."""
    lines = ["### nanobench", ""]
    if isinstance(data, dict):
        entries = data.get("results", [])
    elif isinstance(data, list):
        entries = data
    else:
        entries = []
    if not isinstance(entries, list) or not entries:
        return lines + ["No nanobench entries.", ""]
    lines.extend([
        "| Benchmark | Median (ns) | Instructions | Cycles |",
        "| --- | ---: | ---: | ---: |",
    ])
    for item in entries:
        if not isinstance(item, dict):
            continue
        elapsed = item.get("median(elapsed)")
        median_ns = elapsed * 1e9 if isinstance(elapsed, (int, float)) else item.get("median_ns")
        lines.append(
            f"| `{item.get('name', 'unknown')}` "
            f"| {fmt_num(median_ns)} "
            f"| {fmt_num(item.get('median(instructions)'))} "
            f"| {fmt_num(item.get('median(cycles)'))} |"
        )
    lines.append("")
    return lines


def render_latency(data: Any) -> list[str]:
    """Render HdrHistogram tail-latency metrics as Markdown."""
    lines = ["## Tail Latency (HdrHistogram)", ""]
    if not isinstance(data, dict) or not data:
        return lines + ["No latency metrics.", ""]
    source = data.get("percentiles") if isinstance(data.get("percentiles"), dict) else data
    unit = data.get("unit", "ns")
    lines.extend(["| Metric | Value |", "| --- | ---: |"])
    for key in ("min", "mean", "p50", "p90", "p95", "p99", "p999", "p9999", "max"):
        if key in source:
            lines.append(f"| `{key}` | {fmt_num(source[key])} {unit} |")
        elif key in data:
            lines.append(f"| `{key}` | {fmt_num(data[key])} {unit} |")
    lines.append("")
    return lines


def render_simulation(summary: dict[str, Any]) -> list[str]:
    """Render Callgrind and DHAT metrics as Markdown."""
    lines = ["## Deterministic Simulation", ""]
    callgrind = summary.get("callgrind")
    if isinstance(callgrind, dict):
        lines.extend(["### Callgrind", "", "| Metric | Value |", "| --- | ---: |"])
        for key, value in callgrind.items():
            if isinstance(value, (int, float, str)):
                lines.append(f"| `{key}` | {fmt_num(value, 0)} |")
        lines.append("")
    dhat = summary.get("dhat")
    if isinstance(dhat, dict):
        lines.extend(["### DHAT", "", "| Metric | Value |", "| --- | ---: |"])
        for key in (
            "total_bytes",
            "total_blocks",
            "peak_bytes",
            "max_bytes",
            "peak_blocks",
            "max_blocks",
            "at_end_bytes",
            "leaked_bytes",
        ):
            if key in dhat:
                lines.append(f"| `{key}` | {fmt_num(dhat[key], 0)} |")
        lines.append("")
    return lines


def render_compile_time(data: Any) -> list[str]:
    """Render compile-time metrics as Markdown."""
    lines = ["## Compile Time", ""]
    if not isinstance(data, dict):
        return lines + ["No compile-time metrics.", ""]
    lines.append(f"- Total compile time: `{fmt_num(data.get('total_compile_ms'), 3)} ms`")
    lines.append(f"- Translation units: `{fmt_num(data.get('translation_units'), 0)}`")
    if data.get("ninja_wall_ms") is not None:
        lines.append(f"- Ninja wall time: `{fmt_num(data.get('ninja_wall_ms'), 3)} ms`")
    lines.append("")
    for title, key, third_col in (
        ("Slowest Translation Units", "slowest_tus", None),
        ("Slowest Headers", "slowest_headers", "Count"),
        ("Slowest Templates", "slowest_templates", "Count"),
    ):
        entries = data.get(key)
        if not isinstance(entries, list) or not entries:
            continue
        if third_col:
            lines.extend([f"### {title}", "", f"| Name | ms | {third_col} |", "| --- | ---: | ---: |"])
            for item in entries:
                lines.append(
                    f"| `{item.get('name', 'unknown')}` | {fmt_num(item.get('ms'), 3)} "
                    f"| {fmt_num(item.get('count'), 0)} |"
                )
        else:
            lines.extend([f"### {title}", "", "| Name | ms |", "| --- | ---: |"])
            for item in entries:
                lines.append(f"| `{item.get('name', 'unknown')}` | {fmt_num(item.get('ms'), 3)} |")
        lines.append("")
    return lines


def render_binary_size(data: Any) -> list[str]:
    """Render binary size and struct-padding metrics as Markdown."""
    lines = ["## Binary Size and Struct Padding", ""]
    if not isinstance(data, dict):
        return lines + ["No binary size metrics.", ""]
    lines.append(f"- Artifact: `{data.get('artifact', 'unknown')}`")
    lines.append(f"- File size: `{fmt_num(data.get('file_size_bytes'), 0)} bytes`")
    lines.append(f"- VM size: `{fmt_num(data.get('vm_size_bytes'), 0)} bytes`")
    lines.append(f"- Structs checked (pahole): `{fmt_num(data.get('pahole_structs_checked'), 0)}`")
    lines.append(f"- Total padding (pahole): `{fmt_num(data.get('pahole_total_padding_bytes'), 0)} bytes`")
    lines.append("")
    for title, key in (("Sections", "sections"), ("Top Symbols", "top_symbols")):
        entries = data.get(key)
        if not isinstance(entries, list) or not entries:
            continue
        lines.extend([f"### {title}", "", "| Name | VM Size | File Size |", "| --- | ---: | ---: |"])
        for item in entries[:15]:
            lines.append(
                f"| `{item.get('name', 'unknown')}` "
                f"| {fmt_num(item.get('vm_size'), 0)} "
                f"| {fmt_num(item.get('file_size'), 0)} |"
            )
        lines.append("")
    return lines


def render_markdown(summary: dict[str, Any]) -> str:
    """Build the unified Markdown performance report."""
    lines = [
        "# Performance Report",
        "",
        f"- Schema version: `{summary['schema_version']}`",
        f"- Timestamp (UTC): `{summary['timestamp_utc']}`",
        f"- Git SHA: `{summary['git_sha']}`",
        "",
    ]
    benchmarks = summary.get("benchmarks")
    if isinstance(benchmarks, dict) and benchmarks:
        lines.extend(["## Microbenchmarks", ""])
        if "google" in benchmarks:
            lines.extend(render_google_benchmarks(benchmarks["google"]))
        if "nanobench" in benchmarks:
            lines.extend(render_nanobench(benchmarks["nanobench"]))
    if "latency" in summary:
        lines.extend(render_latency(summary["latency"]))
    if "callgrind" in summary or "dhat" in summary:
        lines.extend(render_simulation(summary))
    if "compile_time" in summary:
        lines.extend(render_compile_time(summary["compile_time"]))
    if "binary_size" in summary:
        lines.extend(render_binary_size(summary["binary_size"]))
    return "\n".join(lines)


def build_history_record(summary: dict[str, Any]) -> dict[str, Any]:
    """Create a compact single-line history record from summary metrics."""
    record: dict[str, Any] = {
        "schema_version": summary["schema_version"],
        "timestamp_utc": summary["timestamp_utc"],
        "git_sha": summary["git_sha"],
    }
    compile_time = summary.get("compile_time")
    if isinstance(compile_time, dict):
        record["total_compile_ms"] = compile_time.get("total_compile_ms")
        record["ninja_wall_ms"] = compile_time.get("ninja_wall_ms")
    binary_size = summary.get("binary_size")
    if isinstance(binary_size, dict):
        record["file_size_bytes"] = binary_size.get("file_size_bytes")
        record["vm_size_bytes"] = binary_size.get("vm_size_bytes")
        record["pahole_total_padding_bytes"] = binary_size.get("pahole_total_padding_bytes")
    latency = summary.get("latency")
    if isinstance(latency, dict):
        pct = latency.get("percentiles") if isinstance(latency.get("percentiles"), dict) else latency
        if "p99" in pct:
            record["latency_p99"] = pct["p99"]
    callgrind = summary.get("callgrind")
    if isinstance(callgrind, dict):
        for key in ("ir", "total_ir", "instructions"):
            if key in callgrind:
                record["callgrind_ir"] = callgrind[key]
                break
    dhat = summary.get("dhat")
    if isinstance(dhat, dict) and "total_bytes" in dhat:
        record["dhat_total_bytes"] = dhat["total_bytes"]
    return record


def collect_summary(perf_dir: Path) -> dict[str, Any]:
    """Collect available performance JSON files into the unified summary schema."""
    summary: dict[str, Any] = {
        "schema_version": 1,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "git_sha": get_git_sha(),
    }

    benchmarks: dict[str, Any] = {}
    google_data = read_json(perf_dir / "bench_core.json")
    if google_data is not None:
        benchmarks["google"] = google_data
    nanobench_data = read_json(perf_dir / "bench_nanobench.json")
    if nanobench_data is not None:
        benchmarks["nanobench"] = nanobench_data
    if benchmarks:
        summary["benchmarks"] = benchmarks

    for section, filename in (
        ("latency", "latency.json"),
        ("callgrind", "callgrind.json"),
        ("dhat", "dhat.json"),
        ("compile_time", "compile-time.json"),
        ("binary_size", "binary-size.json"),
    ):
        payload = read_json(perf_dir / filename)
        if payload is not None:
            summary[section] = payload

    return summary


def build_parser() -> argparse.ArgumentParser:
    """Create the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description="Aggregate performance artifacts into summary JSON and Markdown.",
    )
    parser.add_argument(
        "--perf-dir",
        default="perf",
        help="Directory that contains performance JSON files.",
    )
    parser.add_argument(
        "--json-out",
        default="perf/summary.json",
        help="Output path for summary JSON.",
    )
    parser.add_argument(
        "--md-out",
        help="Optional output path for Markdown report.",
    )
    parser.add_argument(
        "--append-history",
        help="Optional JSONL file to append a compact history record.",
    )
    return parser


def main() -> int:
    """Entry point for metrics aggregation."""
    args = build_parser().parse_args()
    summary = collect_summary(Path(args.perf_dir))

    json_out = Path(args.json_out)
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    if args.md_out:
        md_out = Path(args.md_out)
        md_out.parent.mkdir(parents=True, exist_ok=True)
        md_out.write_text(render_markdown(summary), encoding="utf-8")

    if args.append_history:
        history_path = Path(args.append_history)
        history_path.parent.mkdir(parents=True, exist_ok=True)
        record = build_history_record(summary)
        with history_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, separators=(",", ":")) + "\n")

    print(f"Wrote performance summary to {json_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
