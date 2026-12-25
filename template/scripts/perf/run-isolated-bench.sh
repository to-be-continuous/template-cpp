#!/usr/bin/env bash
set -euo pipefail

# Run isolated benchmark binaries with optional CPU pinning, NUMA binding,
# ASLR disable, and CPU frequency locking. Runs interleaved A/B pairs and
# invokes compare-benchmarks.py when two binaries are provided.

SAVED_GOV=""
SAVED_GOV_PATH=""
SAVED_NO_TURBO=""
SAVED_NO_TURBO_PATH="/sys/devices/system/cpu/intel_pstate/no_turbo"
SAVED_AMD_BOOST=""
SAVED_AMD_BOOST_PATH="/sys/devices/system/cpu/cpufreq/boost"
FREQ_TRAP_SET=0

usage() {
  cat <<'EOF'
Usage: run-isolated-bench.sh --bin-a <path> [options]

Run one or two Google Benchmark binaries in an isolated environment.
When --bin-b is set, run interleaved pairs (A1, B1, A2, B2, ...).

Options:
  --bin-a <path>      Path to baseline benchmark binary (required).
  --bin-b <path>      Path to candidate benchmark binary (optional).
  --pairs <N>         Number of runs or A/B pairs (default: 10).
  --core <N>          CPU core index for taskset pinning (default: 0).
  --out-dir <dir>     Output directory for JSON files (default: perf/isolated).
  --no-aslr           Disable ASLR with setarch -R.
  --lock-freq         Set performance governor and disable turbo (requires root).
  --bench-args <str>  Extra arguments passed to each benchmark binary.
  -h, --help          Show this help message and exit.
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

restore_cpu_state() {
  local restored=0

  if [[ -n $SAVED_GOV && -n $SAVED_GOV_PATH && -w $SAVED_GOV_PATH ]]; then
    if printf '%s\n' "$SAVED_GOV" >"$SAVED_GOV_PATH" 2>/dev/null; then
      restored=1
    else
      log_warn "Failed to restore CPU governor at $SAVED_GOV_PATH."
    fi
  fi

  if [[ -n $SAVED_NO_TURBO && -w $SAVED_NO_TURBO_PATH ]]; then
    if printf '%s\n' "$SAVED_NO_TURBO" >"$SAVED_NO_TURBO_PATH" 2>/dev/null; then
      restored=1
    else
      log_warn "Failed to restore Intel no_turbo at $SAVED_NO_TURBO_PATH."
    fi
  fi

  if [[ -n $SAVED_AMD_BOOST && -w $SAVED_AMD_BOOST_PATH ]]; then
    if printf '%s\n' "$SAVED_AMD_BOOST" >"$SAVED_AMD_BOOST_PATH" 2>/dev/null; then
      restored=1
    else
      log_warn "Failed to restore AMD boost at $SAVED_AMD_BOOST_PATH."
    fi
  fi

  if ((restored == 1)); then
    log_info "Restored previous CPU frequency and turbo settings."
  fi
}

lock_cpu_frequency() {
  local core="$1"
  local uid
  uid="$(id -u)"

  if ((uid != 0)); then
    log_warn "--lock-freq requires root. Continuing without frequency lock."
    return 0
  fi

  local gov_path="/sys/devices/system/cpu/cpu${core}/cpufreq/scaling_governor"
  local any_saved=0

  if [[ -r $gov_path && -w $gov_path ]]; then
    SAVED_GOV_PATH="$gov_path"
    SAVED_GOV="$(<"$gov_path")"
    any_saved=1
  fi

  if [[ -r $SAVED_NO_TURBO_PATH && -w $SAVED_NO_TURBO_PATH ]]; then
    SAVED_NO_TURBO="$(<"$SAVED_NO_TURBO_PATH")"
    any_saved=1
  fi

  if [[ -r $SAVED_AMD_BOOST_PATH && -w $SAVED_AMD_BOOST_PATH ]]; then
    SAVED_AMD_BOOST="$(<"$SAVED_AMD_BOOST_PATH")"
    any_saved=1
  fi

  if ((any_saved == 0)); then
    log_warn "No writable cpufreq or turbo sysfs files found. Continuing without frequency lock."
    return 0
  fi

  if ((FREQ_TRAP_SET == 0)); then
    trap restore_cpu_state EXIT
    FREQ_TRAP_SET=1
  fi

  if [[ -n $SAVED_GOV ]]; then
    if printf 'performance\n' >"$SAVED_GOV_PATH" 2>/dev/null; then
      log_info "Set CPU $core governor to performance (was: $SAVED_GOV)."
    else
      log_warn "Could not set CPU $core governor to performance."
      SAVED_GOV=""
    fi
  fi

  if [[ -n $SAVED_NO_TURBO ]]; then
    if printf '1\n' >"$SAVED_NO_TURBO_PATH" 2>/dev/null; then
      log_info "Disabled Intel turbo boost (no_turbo was: $SAVED_NO_TURBO)."
    else
      log_warn "Could not write Intel no_turbo."
      SAVED_NO_TURBO=""
    fi
  fi

  if [[ -n $SAVED_AMD_BOOST ]]; then
    if printf '0\n' >"$SAVED_AMD_BOOST_PATH" 2>/dev/null; then
      log_info "Disabled AMD boost (boost was: $SAVED_AMD_BOOST)."
    else
      log_warn "Could not write AMD boost."
      SAVED_AMD_BOOST=""
    fi
  fi
}

build_run_prefix() {
  local core="$1"
  local no_aslr="$2"
  local arch

  RUN_PREFIX=()

  if command -v taskset >/dev/null 2>&1; then
    RUN_PREFIX+=(taskset -c "$core")
  else
    log_warn "taskset not found. Running without CPU pinning."
  fi

  if command -v numactl >/dev/null 2>&1 && [[ -d /sys/devices/system/node/node0 ]]; then
    if numactl --membind=0 -- true >/dev/null 2>&1; then
      RUN_PREFIX+=(numactl --membind=0)
    else
      log_warn "numactl --membind=0 is not permitted here. Running without NUMA binding."
    fi
  fi

  if ((no_aslr == 1)); then
    if ! command -v setarch >/dev/null 2>&1; then
      die "setarch is not installed. Install util-linux or remove --no-aslr."
    fi
    arch="$(uname -m)"
    RUN_PREFIX+=(setarch "$arch" -R)
  fi
}

merge_benchmark_jsons() {
  local out_file="$1"
  shift
  python3 - "$out_file" "$@" <<'PY'
import json
import sys
from pathlib import Path

out_path = Path(sys.argv[1])
input_paths = [Path(p) for p in sys.argv[2:]]
merged = {"context": {}, "benchmarks": []}

for idx, path in enumerate(input_paths):
    data = json.loads(path.read_text(encoding="utf-8"))
    if idx == 0:
        merged["context"] = data.get("context", {})
    merged["benchmarks"].extend(data.get("benchmarks", []))

out_path.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
PY
}

find_compare_script() {
  local script_dir="$1"
  if [[ -f "$script_dir/compare-benchmarks.py" ]]; then
    printf '%s\n' "$script_dir/compare-benchmarks.py"
    return 0
  fi
  if [[ -f "scripts/perf/compare-benchmarks.py" ]]; then
    printf '%s\n' "scripts/perf/compare-benchmarks.py"
    return 0
  fi
  return 1
}

run_single() {
  local label="$1"
  local bin_path="$2"
  local out_json="$3"
  shift 3
  local extra_args=("$@")
  local cmd=()

  if ((${#RUN_PREFIX[@]} > 0)); then
    cmd+=("${RUN_PREFIX[@]}")
  fi
  cmd+=("$bin_path" "--benchmark_format=json" "--benchmark_out=$out_json")
  if ((${#extra_args[@]} > 0)); then
    cmd+=("${extra_args[@]}")
  fi

  log_info "Running $label -> $out_json"
  "${cmd[@]}"
}

main() {
  local bin_a=""
  local bin_b=""
  local pairs=10
  local core=0
  local out_dir="perf/isolated"
  local no_aslr=0
  local lock_freq=0
  local bench_args=""

  while (($# > 0)); do
    case "$1" in
    --bin-a)
      require_value "$1" "$#"
      bin_a="$2"
      shift 2
      ;;
    --bin-b)
      require_value "$1" "$#"
      bin_b="$2"
      shift 2
      ;;
    --pairs)
      require_value "$1" "$#"
      pairs="$2"
      shift 2
      ;;
    --core)
      require_value "$1" "$#"
      core="$2"
      shift 2
      ;;
    --out-dir)
      require_value "$1" "$#"
      out_dir="$2"
      shift 2
      ;;
    --no-aslr)
      no_aslr=1
      shift
      ;;
    --lock-freq)
      lock_freq=1
      shift
      ;;
    --bench-args)
      require_value "$1" "$#"
      bench_args="$2"
      shift 2
      ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      die "Unknown option: $1. Use --help for usage."
      ;;
    esac
  done

  if [[ -z $bin_a ]]; then
    die "--bin-a is required. Use --help for usage."
  fi
  if [[ ! -x $bin_a ]]; then
    die "Binary A is not executable: $bin_a"
  fi
  if [[ -n $bin_b && ! -x $bin_b ]]; then
    die "Binary B is not executable: $bin_b"
  fi
  if [[ ! $pairs =~ ^[1-9][0-9]*$ ]]; then
    die "--pairs must be a positive integer. Got: $pairs"
  fi
  if [[ ! $core =~ ^[0-9]+$ ]]; then
    die "--core must be a non-negative integer. Got: $core"
  fi

  local extra_args=()
  if [[ -n $bench_args ]]; then
    read -r -a extra_args <<<"$bench_args"
  fi

  mkdir -p "$out_dir"

  if ((lock_freq == 1)); then
    lock_cpu_frequency "$core"
  fi

  RUN_PREFIX=()
  build_run_prefix "$core" "$no_aslr"

  local a_files=()
  local b_files=()
  local i
  local out_a
  local out_b

  for ((i = 1; i <= pairs; i++)); do
    out_a="$out_dir/run-a-${i}.json"
    run_single "A${i}/${pairs}" "$bin_a" "$out_a" "${extra_args[@]}"
    a_files+=("$out_a")

    if [[ -n $bin_b ]]; then
      out_b="$out_dir/run-b-${i}.json"
      run_single "B${i}/${pairs}" "$bin_b" "$out_b" "${extra_args[@]}"
      b_files+=("$out_b")
    fi
  done

  log_info "Saved benchmark JSON results to $out_dir."

  if [[ -n $bin_b ]]; then
    local script_dir
    script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    local compare_script=""

    if compare_script="$(find_compare_script "$script_dir")"; then
      if ! command -v python3 >/dev/null 2>&1; then
        log_warn "python3 not found. Skipping statistical comparison."
        return 0
      fi
      local merged_a="$out_dir/merged-a.json"
      local merged_b="$out_dir/merged-b.json"
      merge_benchmark_jsons "$merged_a" "${a_files[@]}"
      merge_benchmark_jsons "$merged_b" "${b_files[@]}"
      log_info "Running statistical comparison with $compare_script"
      python3 "$compare_script" \
        --baseline "$merged_a" \
        --candidate "$merged_b" \
        --json-out "$out_dir/comparison.json" \
        --md-out "$out_dir/comparison.md"
      if [[ -f "$out_dir/comparison.md" ]]; then
        cat "$out_dir/comparison.md"
      fi
    else
      log_info "compare-benchmarks.py not found. Skipping statistical report."
    fi
  fi
}

main "$@"
