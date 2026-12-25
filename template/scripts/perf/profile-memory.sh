#!/usr/bin/env bash
set -euo pipefail

# Run memory, cache simulation, heap allocation, and struct layout profiles.
# Modes: callgrind, dhat, massif, heaptrack, pahole.

usage() {
  cat <<'EOF'
Usage: profile-memory.sh <mode> [--out-dir <dir>] -- <cmd> [args...]

Modes:
  callgrind  Run valgrind callgrind with cache and branch simulation.
  dhat       Run valgrind DHAT heap allocation profiler.
  massif     Run valgrind massif and render report with ms_print.
  heaptrack  Run heaptrack (falls back to nix shell nixpkgs#heaptrack).
  pahole     Inspect struct layout and padding in the binary passed after --.

Options:
  --out-dir <dir>  Output directory for reports (default: perf/memory).
  -h, --help       Show this help message and exit.
EOF
}

log_info() {
  printf '[INFO] %s\n' "$*"
}

log_warn() {
  printf '[WARN] %s\n' "$*" >&2
}

die() {
  printf '[ERROR] %s\n' "$*" >&2
  exit 1
}

require_value() {
  local flag="$1"
  local remaining="$2"
  if ((remaining < 2)); then
    die "Option $flag requires a value."
  fi
}

require_tool() {
  local tool="$1"
  local hint="$2"
  if ! command -v "$tool" >/dev/null 2>&1; then
    die "$tool is not installed. $hint"
  fi
}

find_callgrind_parser() {
  local script_dir="$1"
  if [[ -f "$script_dir/parse-callgrind.py" ]]; then
    printf '%s\n' "$script_dir/parse-callgrind.py"
    return 0
  fi
  if [[ -f "scripts/perf/parse-callgrind.py" ]]; then
    printf '%s\n' "scripts/perf/parse-callgrind.py"
    return 0
  fi
  return 1
}

run_parser_if_present() {
  local script_dir="$1"
  local mode="$2"
  local input_file="$3"
  local output_file="$4"
  local parser=""

  if ! parser="$(find_callgrind_parser "$script_dir")"; then
    log_info "parse-callgrind.py not found. Skipping JSON conversion for $input_file."
    return 0
  fi
  if ! command -v python3 >/dev/null 2>&1; then
    log_warn "python3 not found. Skipping JSON conversion for $input_file."
    return 0
  fi

  log_info "Parsing $input_file ($mode) -> $output_file"
  python3 "$parser" \
    --mode "$mode" \
    --input "$input_file" \
    --json-out "$output_file"
}

run_callgrind() {
  local script_dir="$1"
  local out_dir="$2"
  shift 2
  local cg_out="$out_dir/callgrind.out"
  local json_out="$out_dir/callgrind.json"

  require_tool "valgrind" "Install valgrind or run inside the dev shell."
  log_info "Running valgrind callgrind -> $cg_out"

  if ! valgrind \
    --tool=callgrind \
    --cache-sim=yes \
    --branch-sim=yes \
    --callgrind-out-file="$cg_out" \
    -- "$@"; then
    log_warn "If running in a container, verify SYS_PTRACE permission."
    die "valgrind callgrind failed."
  fi

  run_parser_if_present "$script_dir" "callgrind" "$cg_out" "$json_out"
}

run_dhat() {
  local script_dir="$1"
  local out_dir="$2"
  shift 2
  local dhat_out="$out_dir/dhat.out"
  local json_out="$out_dir/dhat.json"

  require_tool "valgrind" "Install valgrind or run inside the dev shell."
  log_info "Running valgrind dhat -> $dhat_out"

  if ! valgrind \
    --tool=dhat \
    --dhat-out-file="$dhat_out" \
    -- "$@"; then
    log_warn "If running in a container, verify SYS_PTRACE permission."
    die "valgrind dhat failed."
  fi

  run_parser_if_present "$script_dir" "dhat" "$dhat_out" "$json_out"
}

run_massif() {
  local out_dir="$1"
  shift
  local massif_out="$out_dir/massif.out"
  local report="$out_dir/massif-report.txt"

  require_tool "valgrind" "Install valgrind or run inside the dev shell."
  require_tool "ms_print" "Install valgrind (ms_print is bundled with valgrind)."
  log_info "Running valgrind massif -> $massif_out"

  if ! valgrind \
    --tool=massif \
    --massif-out-file="$massif_out" \
    -- "$@"; then
    log_warn "If running in a container, verify SYS_PTRACE permission."
    die "valgrind massif failed."
  fi

  log_info "Rendering massif report -> $report"
  ms_print "$massif_out" >"$report"
  log_info "Saved massif report to $report."
}

run_heaptrack() {
  local out_dir="$1"
  shift
  local out_prefix="$out_dir/heaptrack"

  if command -v heaptrack >/dev/null 2>&1; then
    log_info "Running heaptrack -> ${out_prefix}.*"
    heaptrack -o "$out_prefix" -- "$@"
  elif command -v nix >/dev/null 2>&1; then
    log_info "heaptrack not found in PATH. Using nix shell nixpkgs#heaptrack."
    nix shell nixpkgs#heaptrack --command heaptrack -o "$out_prefix" -- "$@"
  else
    die "heaptrack is not installed and nix is unavailable. Install heaptrack first."
  fi
}

run_pahole() {
  local out_dir="$1"
  local binary="$2"
  local report="$out_dir/pahole-report.txt"

  require_tool "pahole" "Install dwarves (pahole) or run inside the dev shell."
  if [[ ! -f $binary ]]; then
    die "Binary not found for pahole: $binary"
  fi

  log_info "Inspecting struct layout with pahole -> $report"
  if ! pahole "$binary" >"$report"; then
    log_warn "Ensure the binary was compiled with DWARF debug info (-g)."
    die "pahole failed for $binary."
  fi
  log_info "Saved pahole report to $report."
}

main() {
  if (($# == 0)); then
    usage
    exit 1
  fi

  if [[ $1 == "-h" || $1 == "--help" ]]; then
    usage
    exit 0
  fi

  local mode="$1"
  shift

  local out_dir="perf/memory"
  local cmd=()

  while (($# > 0)); do
    case "$1" in
    --out-dir)
      require_value "$1" "$#"
      out_dir="$2"
      shift 2
      ;;
    -h | --help)
      usage
      exit 0
      ;;
    --)
      shift
      cmd=("$@")
      break
      ;;
    *)
      die "Unknown option: $1. Place target command after --."
      ;;
    esac
  done

  if ((${#cmd[@]} == 0)); then
    die "Missing command or binary after --. Use --help for usage."
  fi

  local script_dir
  script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

  mkdir -p "$out_dir"

  case "$mode" in
  callgrind)
    run_callgrind "$script_dir" "$out_dir" "${cmd[@]}"
    ;;
  dhat)
    run_dhat "$script_dir" "$out_dir" "${cmd[@]}"
    ;;
  massif)
    run_massif "$out_dir" "${cmd[@]}"
    ;;
  heaptrack)
    run_heaptrack "$out_dir" "${cmd[@]}"
    ;;
  pahole)
    run_pahole "$out_dir" "${cmd[0]}"
    ;;
  *)
    die "Unknown mode: $mode. Use --help for supported modes."
    ;;
  esac
}

main "$@"
