#!/usr/bin/env bash
set -euo pipefail

# Build a PGO-optimized Clang binary and optionally apply BOLT layout
# optimization using Linux LBR branch profiles.

usage() {
  cat <<'EOF'
Usage: optimize-pgo-bolt.sh (--workload <cmd> | -- <cmd> [args...]) [options]

Build clang-pgo-generate, collect .profraw profiles from the workload, merge
them into default.profdata, build clang-pgo-use, and optionally run BOLT.

Options:
  --workload <cmd>   Workload command string (split on spaces, no eval).
                     For complex quoting, pass the command after -- instead.
  --target <path>    Binary path relative to build/<preset>/
                     (default: benchmarks/bench_core).
  --out-dir <dir>    Output directory for reports and BOLT artifacts
                     (default: perf/pgo).
  --with-bolt        Record LBR profile and optimize the PGO binary with BOLT.
  -h, --help         Show this help message and exit.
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

print_lbr_hint() {
  local paranoid_file="/proc/sys/kernel/perf_event_paranoid"
  local level="unknown"
  if [[ -r $paranoid_file ]]; then
    level="$(<"$paranoid_file")"
  fi
  printf '[HINT] Current kernel.perf_event_paranoid=%s.\n' "$level" >&2
  printf '[HINT] BOLT requires LBR branch sampling (bare-metal CPU and perf permissions).\n' >&2
  printf '[HINT] Try: sudo sysctl -w kernel.perf_event_paranoid=1 (or run with sudo).\n' >&2
}

run_bolt_tool() {
  local tool="$1"
  shift
  if command -v "$tool" >/dev/null 2>&1; then
    "$tool" "$@"
  elif command -v nix >/dev/null 2>&1; then
    log_info "$tool not found in PATH. Using nix shell nixpkgs#llvmPackages_21.bolt."
    nix shell nixpkgs#llvmPackages_21.bolt --command "$tool" "$@"
  else
    die "$tool is not installed and nix is unavailable. Install LLVM BOLT first."
  fi
}

run_pgo_pipeline() {
  local target="$1"
  local out_dir="$2"
  shift 2
  local workload_cmd=("$@")

  local gen_preset="clang-pgo-generate"
  local use_preset="clang-pgo-use"
  local prof_dir="build/${gen_preset}/pgo-profiles"
  local profdata_file="build/${use_preset}/default.profdata"
  local pgo_bin="build/${use_preset}/${target}"

  require_tool "cmake" "Install CMake or enter the dev shell."
  require_tool "llvm-profdata" "Install LLVM tools (llvm-profdata) or enter the dev shell."

  log_info "Step 1/3: Configuring and building $gen_preset"
  cmake --preset "$gen_preset"
  cmake --build --preset "$gen_preset"

  mkdir -p "$prof_dir"
  log_info "Running workload to collect .profraw files in $prof_dir"
  env LLVM_PROFILE_FILE="$prof_dir/%p-%m.profraw" "${workload_cmd[@]}"

  local profraw_files=()
  shopt -s nullglob
  profraw_files=("$prof_dir"/*.profraw)
  shopt -u nullglob

  if ((${#profraw_files[@]} == 0)); then
    die "No .profraw files found in $prof_dir. Verify the workload ran the $gen_preset binary."
  fi

  log_info "Step 2/3: Merging ${#profraw_files[@]} profile file(s) -> $profdata_file"
  mkdir -p "build/${use_preset}"
  llvm-profdata merge -output="$profdata_file" "${profraw_files[@]}"

  log_info "Step 3/3: Configuring and building $use_preset"
  cmake --preset "$use_preset"
  cmake --build --preset "$use_preset"

  if [[ ! -x $pgo_bin ]]; then
    die "Expected PGO binary is missing or not executable: $pgo_bin"
  fi
  log_info "Built PGO binary: $pgo_bin"

  if command -v hyperfine >/dev/null 2>&1; then
    local baseline_bin="build/clang-benchmark/${target}"
    if [[ -x $baseline_bin ]]; then
      local compare_json="$out_dir/pgo-compare.json"
      log_info "Comparing baseline vs PGO binary with hyperfine -> $compare_json"
      hyperfine --warmup 3 --export-json "$compare_json" "$baseline_bin" "$pgo_bin"
    else
      log_info "Baseline binary $baseline_bin not found. Skipping hyperfine comparison."
    fi
  else
    log_info "hyperfine not found. Skipping baseline vs PGO comparison."
  fi
}

run_bolt_step() {
  local target="$1"
  local out_dir="$2"
  local pgo_bin="build/clang-pgo-use/${target}"
  local target_name
  target_name="$(basename "$target")"
  local perf_data="$out_dir/bolt-perf.data"
  local fdata_file="$out_dir/bolt-perf.fdata"
  local bolt_bin="$out_dir/${target_name}.bolt"
  local err_log="$out_dir/bolt-record.log"

  require_tool "perf" "Install linux-perf or run inside a profiling environment."

  log_info "Recording LBR branch profile with perf -> $perf_data"
  if ! perf record -e cycles:u -j any,u -o "$perf_data" -- "$pgo_bin" 2>"$err_log"; then
    cat "$err_log" >&2
    print_lbr_hint
    die "perf LBR recording failed for BOLT. See $err_log for details."
  fi

  log_info "Converting perf profile with perf2bolt -> $fdata_file"
  run_bolt_tool perf2bolt -p "$perf_data" -o "$fdata_file" "$pgo_bin"

  log_info "Optimizing binary with llvm-bolt -> $bolt_bin"
  run_bolt_tool llvm-bolt "$pgo_bin" \
    -o "$bolt_bin" \
    -data="$fdata_file" \
    -reorder-blocks=ext-tsp \
    -reorder-functions=cdsort \
    -split-functions \
    -dyno-stats

  log_info "Saved BOLT-optimized binary to $bolt_bin."
}

main() {
  local workload_str=""
  local workload_cmd=()
  local target="benchmarks/bench_core"
  local out_dir="perf/pgo"
  local with_bolt=0

  while (($# > 0)); do
    case "$1" in
    --workload)
      require_value "$1" "$#"
      workload_str="$2"
      shift 2
      ;;
    --target)
      require_value "$1" "$#"
      target="$2"
      shift 2
      ;;
    --out-dir)
      require_value "$1" "$#"
      out_dir="$2"
      shift 2
      ;;
    --with-bolt)
      with_bolt=1
      shift
      ;;
    -h | --help)
      usage
      exit 0
      ;;
    --)
      shift
      workload_cmd=("$@")
      break
      ;;
    *)
      die "Unknown option: $1. Use --help for usage."
      ;;
    esac
  done

  if [[ -n $workload_str ]] && ((${#workload_cmd[@]} > 0)); then
    die "Use either --workload or -- <cmd>, not both."
  fi
  if [[ -n $workload_str ]]; then
    read -r -a workload_cmd <<<"$workload_str"
  fi
  if ((${#workload_cmd[@]} == 0)); then
    die "Missing workload. Provide --workload <cmd> or -- <cmd> [args...]."
  fi
  if [[ -z $target ]]; then
    die "--target must not be empty."
  fi

  mkdir -p "$out_dir"
  run_pgo_pipeline "$target" "$out_dir" "${workload_cmd[@]}"

  if ((with_bolt == 1)); then
    run_bolt_step "$target" "$out_dir"
  fi
}

main "$@"
