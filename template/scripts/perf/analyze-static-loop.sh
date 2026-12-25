#!/usr/bin/env bash
# Analyze loop vectorization remarks and LLVM-MCA static throughput.
set -euo pipefail

TMP_DIR=""

cleanup() {
  if [[ -n $TMP_DIR && -d $TMP_DIR ]]; then
    rm -rf "$TMP_DIR"
  fi
}

trap cleanup EXIT

usage() {
  cat <<'EOF'
Usage: analyze-static-loop.sh [--source <path>] [--out-dir <dir>] [--mcpu <cpu>] [--include-dir <dir>]

Options:
  --source <path>       C++ source file to analyze.
  --out-dir <dir>       Output directory for reports (default: perf).
  --mcpu <cpu>          Target CPU passed to llvm-mca.
  --include-dir <dir>   Primary include directory (default: include).
  -h, --help            Show this help message.
EOF
}

find_source() {
  local candidate
  for candidate in "src/core.cpp" "benchmarks/bench_core.cpp" "tests/test_core.cpp"; do
    if [[ -f $candidate ]]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  printf '\n'
}

detect_cxx_standard() {
  local std="23"
  if [[ -f "CMakeLists.txt" ]]; then
    local match
    match="$(grep -E 'set[[:space:]]*\([[:space:]]*CMAKE_CXX_STANDARD[[:space:]]+[0-9]+' CMakeLists.txt | head -n 1 || true)"
    if [[ -n $match ]]; then
      local parsed
      parsed="$(printf '%s\n' "$match" | sed -E 's/.*CMAKE_CXX_STANDARD[[:space:]]+([0-9]+).*/\1/')"
      if [[ $parsed =~ ^[0-9]+$ ]]; then
        std="$parsed"
      fi
    fi
  fi
  printf '%s\n' "$std"
}

extract_include_flags() {
  local source_file="$1"
  local compdb=""
  local candidate
  for candidate in \
    "build/clang-benchmark/compile_commands.json" \
    "build/clang-time-trace/compile_commands.json" \
    "build/clang-debug/compile_commands.json"; do
    if [[ -f $candidate ]]; then
      compdb="$candidate"
      break
    fi
  done

  if [[ -z $compdb ]]; then
    return 0
  fi

  local abs_source
  abs_source="$(realpath "$source_file" 2>/dev/null || printf '%s' "$source_file")"

  python3 - "$compdb" "$abs_source" "$source_file" <<'PY'
import json
import os
import shlex
import sys


def iter_tokens(entry: dict[str, object]) -> list[str]:
    arguments = entry.get("arguments")
    if isinstance(arguments, list):
        return [str(tok) for tok in arguments]
    command = entry.get("command")
    if isinstance(command, str):
        try:
            return shlex.split(command)
        except ValueError:
            return []
    return []


def collect_flags(entries: list[dict[str, object]]) -> list[str]:
    seen: set[tuple[str, str]] = set()
    flags: list[str] = []
    for entry in entries:
        tokens = iter_tokens(entry)
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if tok in ("-I", "-isystem") and i + 1 < len(tokens):
                pair = (tok, tokens[i + 1])
                if pair not in seen:
                    seen.add(pair)
                    flags.extend(pair)
                i += 2
                continue
            if tok.startswith("-I") and len(tok) > 2:
                pair = ("-I", tok[2:])
                if pair not in seen:
                    seen.add(pair)
                    flags.extend(pair)
            i += 1
    return flags


def main() -> None:
    compdb, abs_source, rel_source = sys.argv[1:4]
    try:
        with open(compdb, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(data, list):
        return
    exact = [
        entry
        for entry in data
        if isinstance(entry, dict)
        and (
            entry.get("file") == abs_source
            or str(entry.get("file", "")).endswith(os.sep + rel_source)
        )
    ]
    selected = exact if exact else [entry for entry in data if isinstance(entry, dict)]
    for flag in collect_flags(selected):
        sys.stdout.write(flag + "\0")


if __name__ == "__main__":
    main()
PY
}

detect_mcpu() {
  if ! command -v llvm-mca >/dev/null 2>&1; then
    printf '\n'
    return 0
  fi

  if printf 'nop\n' | llvm-mca -mcpu=native >/dev/null 2>&1; then
    printf 'native\n'
    return 0
  fi

  local arch
  arch="$(uname -m)"
  case "$arch" in
  x86_64 | amd64)
    printf 'x86-64-v3\n'
    ;;
  aarch64 | arm64)
    printf 'generic\n'
    ;;
  *)
    printf '\n'
    ;;
  esac
}

main() {
  local source_file=""
  local out_dir="perf"
  local mcpu=""
  local include_dir="include"

  while [[ $# -gt 0 ]]; do
    case "$1" in
    --source)
      if [[ $# -lt 2 ]]; then
        echo "Error: --source requires a path." >&2
        return 1
      fi
      source_file="$2"
      shift 2
      ;;
    --out-dir)
      if [[ $# -lt 2 ]]; then
        echo "Error: --out-dir requires a directory." >&2
        return 1
      fi
      out_dir="$2"
      shift 2
      ;;
    --mcpu)
      if [[ $# -lt 2 ]]; then
        echo "Error: --mcpu requires a CPU name." >&2
        return 1
      fi
      mcpu="$2"
      shift 2
      ;;
    --include-dir)
      if [[ $# -lt 2 ]]; then
        echo "Error: --include-dir requires a directory." >&2
        return 1
      fi
      include_dir="$2"
      shift 2
      ;;
    -h | --help)
      usage
      return 0
      ;;
    *)
      echo "Error: unknown argument: $1" >&2
      usage >&2
      return 1
      ;;
    esac
  done

  if [[ -z $source_file ]]; then
    source_file="$(find_source)"
  fi

  mkdir -p "$out_dir"
  local vec_report="$out_dir/vectorization-report.txt"
  local mca_report="$out_dir/llvm-mca-report.txt"

  if [[ -z $source_file || ! -f $source_file ]]; then
    printf 'No C++ source file found for static loop analysis.\n' >"$vec_report"
    printf 'No C++ source file found for LLVM-MCA analysis.\n' >"$mca_report"
    echo "No source file found to analyze."
    return 0
  fi

  if ! command -v clang++ >/dev/null 2>&1; then
    printf 'clang++ is not installed; skipped analysis for %s.\n' "$source_file" >"$vec_report"
    printf 'clang++ is not installed; skipped LLVM-MCA for %s.\n' "$source_file" >"$mca_report"
    echo "clang++ not found; wrote diagnostic notes."
    return 0
  fi

  local cxx_std
  cxx_std="$(detect_cxx_standard)"

  local -a include_flags=()
  if [[ -d $include_dir ]]; then
    include_flags+=("-I" "$include_dir")
  fi

  local -a extra_flags=()
  mapfile -d '' extra_flags < <(extract_include_flags "$source_file" || true)
  if [[ ${#extra_flags[@]} -gt 0 ]]; then
    include_flags+=("${extra_flags[@]}")
  fi

  TMP_DIR="$(mktemp -d)"
  local asm_file="$TMP_DIR/loop.s"

  local compile_ok=true
  if ! clang++ "-std=c++${cxx_std}" -O3 -S "${include_flags[@]}" \
    -Rpass=loop-vectorize \
    -Rpass-missed=loop-vectorize \
    -Rpass-analysis=loop-vectorize \
    -o "$asm_file" "$source_file" >"$vec_report" 2>&1; then
    compile_ok=false
  fi

  if [[ $compile_ok == "false" ]]; then
    printf '\n[note] Static compile failed for %s with -std=c++%s.\n' "$source_file" "$cxx_std" >>"$vec_report"
    printf 'Skipped LLVM-MCA because %s did not compile cleanly.\n' "$source_file" >"$mca_report"
    echo "Static compile failed for $source_file; wrote diagnostic report to $vec_report"
    return 0
  fi

  if [[ ! -s $vec_report ]]; then
    printf 'No loop vectorization remarks reported for %s.\n' "$source_file" >"$vec_report"
  fi

  if ! command -v llvm-mca >/dev/null 2>&1; then
    printf 'llvm-mca is not installed; skipped throughput analysis for %s.\n' "$source_file" >"$mca_report"
    echo "Wrote vectorization report to $vec_report (llvm-mca not installed)."
    return 0
  fi

  if [[ -z $mcpu ]]; then
    mcpu="$(detect_mcpu)"
  fi

  local -a mca_flags=()
  if [[ -n $mcpu ]]; then
    mca_flags+=("-mcpu=${mcpu}")
  fi

  if ! llvm-mca "${mca_flags[@]}" <"$asm_file" >"$mca_report" 2>&1; then
    printf '\n[note] llvm-mca returned a non-zero exit status for %s.\n' "$source_file" >>"$mca_report"
  fi

  if [[ ! -s $mca_report ]]; then
    printf 'No LLVM-MCA output produced for %s.\n' "$source_file" >"$mca_report"
  fi

  echo "Wrote static loop reports to $vec_report and $mca_report"
}

main "$@"
