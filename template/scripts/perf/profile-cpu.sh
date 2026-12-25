#!/usr/bin/env bash
set -euo pipefail

# Run Linux CPU, cache-to-cache, lock contention, energy, and sampling profiles.
# Modes: stat, topdown, flamegraph, c2c, lock, energy, samply.

usage() {
  cat <<'EOF'
Usage: profile-cpu.sh <mode> [--out-dir <dir>] [--freq <Hz>] -- <cmd> [args...]

Modes:
  stat        Run perf stat with extended hardware counters (-d -d -d).
  topdown     Run perf stat with Topdown_L1,Topdown_L2 metrics.
  flamegraph  Record cycles:pp (fallback cycles) and generate an SVG flamegraph.
  c2c         Record and report cache-to-cache false sharing with perf c2c.
  lock        Record and report lock contention with perf lock contention.
  energy      Measure RAPL package and core energy counters with perf stat.
  samply      Record a samply profile (falls back to nix shell nixpkgs#samply).

Options:
  --out-dir <dir>  Output directory for reports (default: perf/cpu).
  --freq <Hz>      Sampling frequency for flamegraph mode (default: 997).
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

require_perf() {
  if ! command -v perf >/dev/null 2>&1; then
    die "perf is not installed. Install linux-perf or run inside a profiling environment."
  fi
}

read_paranoid() {
  local paranoid_file="/proc/sys/kernel/perf_event_paranoid"
  if [[ -r $paranoid_file ]]; then
    printf '%s\n' "$(<"$paranoid_file")"
  else
    printf 'unknown\n'
  fi
}

print_perf_hint() {
  local mode="$1"
  local level
  level="$(read_paranoid)"

  printf '[HINT] Current kernel.perf_event_paranoid=%s.\n' "$level" >&2
  printf '[HINT] For stat/flamegraph: sudo sysctl -w kernel.perf_event_paranoid=1\n' >&2
  if [[ $mode == "c2c" || $mode == "lock" || $mode == "energy" ]]; then
    printf '[HINT] For %s, root or kernel.perf_event_paranoid=-1 may be required.\n' "$mode" >&2
  fi
  printf '[HINT] Or run with sudo, or grant CAP_PERFMON in containers.\n' >&2
}

warn_if_paranoid() {
  local mode="$1"
  local max_level="$2"
  local uid
  local level

  uid="$(id -u)"
  if ((uid == 0)); then
    return 0
  fi

  level="$(read_paranoid)"
  if [[ $level =~ ^-?[0-9]+$ ]] && ((level > max_level)); then
    log_warn "perf_event_paranoid is $level (mode $mode usually needs <= $max_level)."
    print_perf_hint "$mode"
  fi
}

log_has_permission_error() {
  local log_file="$1"
  grep -qiE \
    'perf_event_paranoid|permission denied|operation not permitted|access to performance monitoring|cap_perfmon' \
    "$log_file"
}

run_stat() {
  local out_dir="$1"
  shift
  local report="$out_dir/perf-stat.txt"

  require_perf
  warn_if_paranoid "stat" 1
  log_info "Running perf stat -> $report"

  if ! perf stat -d -d -d -- "$@" 2>&1 | tee "$report"; then
    if log_has_permission_error "$report"; then
      print_perf_hint "stat"
    fi
    die "perf stat failed. See $report for details."
  fi
}

run_topdown() {
  local out_dir="$1"
  shift
  local report="$out_dir/perf-topdown.txt"

  require_perf
  warn_if_paranoid "topdown" 1
  log_info "Running perf topdown -> $report"

  if ! perf stat -M Topdown_L1,Topdown_L2 -- "$@" 2>&1 | tee "$report"; then
    if log_has_permission_error "$report"; then
      print_perf_hint "topdown"
    else
      log_warn "Topdown_L1,Topdown_L2 metrics may not be supported on this CPU or VM."
    fi
    die "perf topdown failed. See $report for details."
  fi
}

run_flamegraph() {
  local out_dir="$1"
  local freq="$2"
  shift 2
  local perf_data="$out_dir/perf.data"
  local svg_out="$out_dir/flamegraph-cpu.svg"
  local err_log="$out_dir/flamegraph-record.log"

  require_perf
  if ! command -v inferno-collapse-perf >/dev/null 2>&1 ||
    ! command -v inferno-flamegraph >/dev/null 2>&1; then
    die "inferno-collapse-perf and inferno-flamegraph are required. Install inferno or run: nix shell nixpkgs#inferno"
  fi

  warn_if_paranoid "flamegraph" 1
  log_info "Recording cycles:pp at ${freq} Hz -> $perf_data"

  if ! perf record -e cycles:pp -F "$freq" -g --call-graph fp -o "$perf_data" -- "$@" 2>"$err_log"; then
    if log_has_permission_error "$err_log"; then
      cat "$err_log" >&2
      print_perf_hint "flamegraph"
      die "perf record failed due to kernel permissions."
    fi
    log_warn "Event cycles:pp failed. Retrying with cycles."
    if ! perf record -e cycles -F "$freq" -g --call-graph fp -o "$perf_data" -- "$@" 2>"$err_log"; then
      cat "$err_log" >&2
      if log_has_permission_error "$err_log"; then
        print_perf_hint "flamegraph"
      fi
      die "perf record failed. See $err_log for details."
    fi
  fi

  log_info "Generating flamegraph SVG -> $svg_out"
  perf script -i "$perf_data" | inferno-collapse-perf | inferno-flamegraph >"$svg_out"
  log_info "Saved flamegraph to $svg_out."
}

run_c2c() {
  local out_dir="$1"
  shift
  local c2c_data="$out_dir/perf-c2c.data"
  local report="$out_dir/c2c-report.txt"
  local err_log="$out_dir/c2c-record.log"

  require_perf
  warn_if_paranoid "c2c" 0
  log_info "Recording perf c2c profile -> $c2c_data"

  if ! perf c2c record -F 60000 -o "$c2c_data" -- "$@" 2>"$err_log"; then
    cat "$err_log" >&2
    if log_has_permission_error "$err_log"; then
      print_perf_hint "c2c"
    else
      log_warn "perf c2c requires hardware PEBS/IBS memory load/store events."
    fi
    die "perf c2c record failed. See $err_log for details."
  fi

  log_info "Generating c2c report -> $report"
  perf c2c report -i "$c2c_data" --stdio >"$report"
  log_info "Saved c2c report to $report."
}

run_lock() {
  local out_dir="$1"
  shift
  local report="$out_dir/lock-contention.txt"

  require_perf
  warn_if_paranoid "lock" -1
  log_info "Running perf lock contention -> $report"

  if ! perf lock contention -b -- "$@" 2>&1 | tee "$report"; then
    if log_has_permission_error "$report"; then
      print_perf_hint "lock"
    else
      log_warn "perf lock contention -b requires BPF support and kernel lock tracepoints."
    fi
    die "perf lock contention failed. See $report for details."
  fi
}

run_energy() {
  local out_dir="$1"
  shift
  local report="$out_dir/energy-report.txt"

  require_perf
  log_info "Note: RAPL energy counters are restricted after PLATYPUS (CVE-2020-8694)."
  log_info "You may need root or CAP_PERFMON with kernel.perf_event_paranoid<=0."
  warn_if_paranoid "energy" 0
  log_info "Running perf energy measurement -> $report"

  if ! perf stat -e power/energy-pkg/,power/energy-cores/ -- "$@" 2>&1 | tee "$report"; then
    if log_has_permission_error "$report"; then
      print_perf_hint "energy"
    else
      log_warn "RAPL counters may be unavailable in virtual machines or on unsupported CPUs."
    fi
    die "perf energy measurement failed. See $report for details."
  fi
}

run_samply() {
  local out_dir="$1"
  shift
  local out_file="$out_dir/samply-profile.json.gz"

  if command -v samply >/dev/null 2>&1; then
    log_info "Running samply -> $out_file"
    samply record -o "$out_file" --save-only -- "$@"
  elif command -v nix >/dev/null 2>&1; then
    log_info "samply not found in PATH. Using nix shell nixpkgs#samply."
    nix shell nixpkgs#samply --command samply record -o "$out_file" --save-only -- "$@"
  else
    die "samply is not installed and nix is unavailable. Install samply first."
  fi

  log_info "Saved samply profile to $out_file."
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

  local out_dir="perf/cpu"
  local freq=997
  local cmd=()

  while (($# > 0)); do
    case "$1" in
    --out-dir)
      require_value "$1" "$#"
      out_dir="$2"
      shift 2
      ;;
    --freq)
      require_value "$1" "$#"
      freq="$2"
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
    die "Missing command after --. Use --help for usage."
  fi
  if [[ ! $freq =~ ^[1-9][0-9]*$ ]]; then
    die "--freq must be a positive integer. Got: $freq"
  fi

  mkdir -p "$out_dir"

  case "$mode" in
  stat)
    run_stat "$out_dir" "${cmd[@]}"
    ;;
  topdown)
    run_topdown "$out_dir" "${cmd[@]}"
    ;;
  flamegraph)
    run_flamegraph "$out_dir" "$freq" "${cmd[@]}"
    ;;
  c2c)
    run_c2c "$out_dir" "${cmd[@]}"
    ;;
  lock)
    run_lock "$out_dir" "${cmd[@]}"
    ;;
  energy)
    run_energy "$out_dir" "${cmd[@]}"
    ;;
  samply)
    run_samply "$out_dir" "${cmd[@]}"
    ;;
  *)
    die "Unknown mode: $mode. Use --help for supported modes."
    ;;
  esac
}

main "$@"
