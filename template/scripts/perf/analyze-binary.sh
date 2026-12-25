#!/usr/bin/env bash
# Analyze binary size, section layout, symbols, and struct padding.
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
Usage: analyze-binary.sh [--binary <path>] [--out-dir <dir>]

Options:
  --binary <path>   Path to the compiled binary or shared library.
  --out-dir <dir>   Output directory for reports (default: perf).
  -h, --help        Show this help message.
EOF
}

find_binary() {
  local candidate=""
  local entry

  if [[ -d "build/clang-benchmark" ]]; then
    while IFS= read -r -d '' entry; do
      if [[ -x $entry && ! -d $entry ]]; then
        candidate="$entry"
        break
      fi
    done < <(find build/clang-benchmark -maxdepth 1 -not -path '*/CMakeFiles/*' -type f -executable -print0 | sort -z)
  fi

  if [[ -z $candidate && -f "build/clang-benchmark/benchmarks/bench_core" && -x "build/clang-benchmark/benchmarks/bench_core" ]]; then
    candidate="build/clang-benchmark/benchmarks/bench_core"
  fi

  if [[ -z $candidate ]]; then
    local dir
    for dir in "build/clang-time-trace" "build/clang-debug"; do
      if [[ -d $dir ]]; then
        while IFS= read -r -d '' entry; do
          candidate="$entry"
          break
        done < <(find "$dir" -maxdepth 1 -type f -name '*.so*' -print0 | sort -z)
      fi
      if [[ -n $candidate ]]; then
        break
      fi
    done
  fi

  if [[ -z $candidate ]]; then
    for entry in \
      "build/clang-time-trace/tests/test_core" \
      "build/clang-debug/tests/test_core" \
      "build/clang-benchmark/benchmarks/bench_core"; do
      if [[ -f $entry && -x $entry ]]; then
        candidate="$entry"
        break
      fi
    done
  fi

  printf '%s\n' "$candidate"
}

write_binary_json() {
  local bin_path="$1"
  local sections_csv="$2"
  local symbols_csv="$3"
  local size_txt="$4"
  local nm_txt="$5"
  local pahole_txt="$6"
  local json_out="$7"

  python3 - "$bin_path" "$sections_csv" "$symbols_csv" "$size_txt" "$nm_txt" "$pahole_txt" "$json_out" <<'PY'
import csv
import json
import os
import re
import sys


def parse_bloaty_csv(path: str, limit: int | None = None) -> list[dict[str, object]]:
    if not path or not os.path.isfile(path) or os.path.getsize(path) == 0:
        return []
    rows: list[dict[str, object]] = []
    with open(path, encoding="utf-8", errors="replace", newline="") as handle:
        reader = csv.reader(handle)
        next(reader, None)
        for row in reader:
            if len(row) < 3:
                continue
            name = row[0].strip()
            try:
                vm_size = int(row[1])
                file_size = int(row[2])
            except ValueError:
                continue
            rows.append({"name": name, "vm_size": vm_size, "file_size": file_size})
            if limit is not None and len(rows) >= limit:
                break
    return rows


def parse_size_fallback(path: str) -> list[dict[str, object]]:
    if not path or not os.path.isfile(path):
        return []
    sections: list[dict[str, object]] = []
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            parts = line.split()
            if len(parts) < 2 or not parts[0].startswith("."):
                continue
            try:
                sec_size = int(parts[1])
            except ValueError:
                continue
            sections.append({"name": parts[0], "vm_size": sec_size, "file_size": sec_size})
    sections.sort(key=lambda item: int(item["vm_size"]), reverse=True)
    return sections


def parse_nm_fallback(path: str) -> list[dict[str, object]]:
    if not path or not os.path.isfile(path):
        return []
    symbols: list[dict[str, object]] = []
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            parts = line.split(None, 2)
            if len(parts) < 3:
                continue
            try:
                sym_size = int(parts[0], 16)
            except ValueError:
                continue
            symbols.append({"name": parts[2].strip(), "vm_size": sym_size, "file_size": 0})
            if len(symbols) >= 20:
                break
    return symbols


def parse_pahole(path: str) -> tuple[int, int]:
    if not path or not os.path.isfile(path):
        return 0, 0
    struct_re = re.compile(r"^\s*(?:struct|class)\s+[^;{]+\{")
    hole_re = re.compile(r"/\*\s*XXX\s+(\d+)\s+bytes?\s+hole\b")
    padding_re = re.compile(r"/\*\s*padding:\s*(\d+)\b")
    structs_checked = 0
    total_padding = 0
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if struct_re.search(line):
                structs_checked += 1
            for match in hole_re.finditer(line):
                total_padding += int(match.group(1))
            for match in padding_re.finditer(line):
                total_padding += int(match.group(1))
    return structs_checked, total_padding


def main() -> None:
    bin_path, sections_csv, symbols_csv, size_txt, nm_txt, pahole_txt, json_out = sys.argv[1:8]
    file_size_bytes = os.path.getsize(bin_path)
    sections = parse_bloaty_csv(sections_csv)
    if not sections:
        sections = parse_size_fallback(size_txt)
    top_symbols = parse_bloaty_csv(symbols_csv, limit=20)
    if not top_symbols:
        top_symbols = parse_nm_fallback(nm_txt)
    vm_size_bytes = sum(int(item["vm_size"]) for item in sections)
    structs_checked, total_padding = parse_pahole(pahole_txt)

    payload = {
        "artifact": bin_path,
        "file_size_bytes": int(file_size_bytes),
        "vm_size_bytes": int(vm_size_bytes),
        "sections": sections,
        "top_symbols": top_symbols,
        "pahole_structs_checked": int(structs_checked),
        "pahole_total_padding_bytes": int(total_padding),
    }
    os.makedirs(os.path.dirname(os.path.abspath(json_out)), exist_ok=True)
    with open(json_out, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")


if __name__ == "__main__":
    main()
PY
}

main() {
  local binary=""
  local out_dir="perf"

  while [[ $# -gt 0 ]]; do
    case "$1" in
    --binary)
      if [[ $# -lt 2 ]]; then
        echo "Error: --binary requires a path." >&2
        return 1
      fi
      binary="$2"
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

  if [[ -z $binary ]]; then
    binary="$(find_binary)"
  fi

  if [[ -z $binary ]]; then
    echo "No compiled binary found to analyze."
    return 0
  fi

  if [[ ! -f $binary ]]; then
    echo "Error: binary not found: $binary" >&2
    return 1
  fi

  mkdir -p "$out_dir"

  TMP_DIR="$(mktemp -d)"

  local sections_csv="$TMP_DIR/sections.csv"
  local symbols_csv="$TMP_DIR/symbols.csv"
  local size_txt="$TMP_DIR/size.txt"
  local nm_txt="$TMP_DIR/nm.txt"
  local bloaty_report="$out_dir/bloaty-report.txt"
  local pahole_report="$out_dir/pahole-report.txt"
  local json_out="$out_dir/binary-size.json"

  if command -v bloaty >/dev/null 2>&1; then
    bloaty "$binary" -d sections,symbols -n 20 >"$bloaty_report" 2>&1 || true
    bloaty "$binary" -d sections --csv >"$sections_csv" 2>/dev/null || true
    bloaty "$binary" -d symbols --csv -n 20 >"$symbols_csv" 2>/dev/null || true
  else
    printf 'bloaty is not installed; see size and nm fallback data in %s.\n' "$json_out" >"$bloaty_report"
  fi

  if command -v size >/dev/null 2>&1; then
    size "$binary" || true
    size -A "$binary" >"$size_txt" 2>/dev/null || true
  else
    : >"$size_txt"
  fi

  if command -v nm >/dev/null 2>&1; then
    nm --size-sort --demangle --reverse-sort "$binary" 2>/dev/null | head -n 20 >"$nm_txt" || true
    cat "$nm_txt"
  else
    : >"$nm_txt"
  fi

  if command -v pahole >/dev/null 2>&1; then
    pahole "$binary" >"$pahole_report" 2>/dev/null || true
  else
    : >"$pahole_report"
  fi

  write_binary_json "$binary" "$sections_csv" "$symbols_csv" "$size_txt" "$nm_txt" "$pahole_report" "$json_out"
  echo "Wrote binary analysis to $json_out"
}

main "$@"
