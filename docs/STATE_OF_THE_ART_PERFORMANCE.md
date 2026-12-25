# C++ Performance Measurement State of the Art (2026)

> **Purpose**: Comprehensive technical reference (2026) on how to measure C++ code performance across static analysis, microbenchmarking, profiling, CI continuous benchmarking, and production observability.
>
> **Audience**: C++ engineers, library maintainers, systems architects, and CI/CD teams.
>
> **Writing standard**: ASD-STE100 Simplified Technical English.

## Executive Summary

The primary rule of performance engineering does not change: **measure before you optimize**. Without reliable measurements, teams often spend time accelerating code that uses less than 1% of total runtime. They can also introduce hidden regressions. Measuring C++ performance does not rely on one tool. It requires a **pyramid of complementary methods**: static analysis predicts loop throughput without execution; microbenchmarking isolates critical functions; dynamic profiling (CPU, memory, locks, GPU, energy) finds real bottlenecks; continuous benchmarking catches regressions before merge; continuous production profiling observes real behavior at scale.

In 2026, five major shifts shape the ecosystem. First, awareness of compiler, memory layout, and statistical bias drives stricter protocols (dead-code barriers, layout alignment or randomization, and non-parametric tests). Second, the **SFrame** format (`.sframe` in GNU Binutils 2.45+, glibc 2.42+, and the Linux kernel deferred unwinder) gradually resolves the old trade-off between frame pointers and DWARF unwinding. Third, hybrid profilers such as **Tracy** combine nanosecond instrumentation, kernel sampling, CPU chiplet topology views, and native flame graphs. Fourth, CI pipelines move away from naive comparisons on noisy virtualized runners toward deterministic simulation (**CodSpeed**) or change-point detection (**Apache Otava**, **Nyrkiö**, **Bencher**). Fifth, **OpenTelemetry Profiles** and the `opentelemetry-ebpf-profiler` kernel agent unify continuous production profiling with traces, metrics, and logs.

---

## Table of Contents

1. [Scientific Foundations and Performance Metrics](#1-scientific-foundations-and-performance-metrics)
2. [Statistics, Pitfalls, and Experimental Bias Control](#2-statistics-pitfalls-and-experimental-bias-control)
3. [C++ Microbenchmarking and Static Loop Analysis](#3-c-microbenchmarking-and-static-loop-analysis)
4. [CPU Profiling: Sampling, Instrumentation, and Causal Analysis](#4-cpu-profiling-sampling-instrumentation-and-causal-analysis)
5. [Memory, Cache Hierarchy, Concurrency, and Off-CPU Analysis](#5-memory-cache-hierarchy-concurrency-and-off-cpu-analysis)
6. [SIMD Vectorization, GPU Profiling, and Energy Measurement](#6-simd-vectorization-gpu-profiling-and-energy-measurement)
7. [Compile Time, Binary Size, and PGO/BOLT Feedback Loops](#7-compile-time-binary-size-and-pgobolt-feedback-loops)
8. [Continuous Benchmarking in CI/CD and Production Profiling](#8-continuous-benchmarking-in-cicd-and-production-profiling)
9. [Global Comparison Matrix, Decision Tree, and Checklists](#9-global-comparison-matrix-decision-tree-and-checklists)
10. [Academic Papers, Books, and Official Documentation](#10-academic-papers-books-and-official-documentation)

---

## 1. Scientific Foundations and Performance Metrics

Before you run a tool, define **what you want to measure**. A wrong metric hides the real bottleneck and sends optimization effort in the wrong direction.

### 1.1 Latency, Throughput, and Tail Latency Complement Each Other

Three core time-based quantities describe a C++ program:

- **Wall-clock time**: the actual elapsed time between the start and the end of an operation, as the user perceives it. It includes waits on disk, network, locks, and the OS scheduler.
- **CPU time** (user time + system time): the time a core spends actively executing instructions in user mode or in kernel mode on behalf of the process. A multithreaded program can consume 4 s of CPU time in 1 s of wall-clock time. Conversely, a thread blocked on a mutex consumes 0 s of CPU time across several seconds of wall-clock time.
- **Throughput**: the volume of work completed per unit of time (requests/s, GB/s, million items/s). Optimizing throughput (for example with batching) can sometimes increase individual latency.

A single number cannot describe latency. Users feel **tail latency**, which is the slowest set of requests. Use **percentiles** to describe the full distribution:

| Metric | Definition | Primary Use |
| :--- | :--- | :--- |
| **p50** (median) | 50% of operations are faster | Typical behavior without extreme spikes |
| **p90 / p95** | 90% or 95% of operations are faster | Moderate degradation affecting a visible share of traffic |
| **p99** | 1 in 100 operations is slower | Standard service-level objective (SLO) |
| **p99.9 / p99.99** | 1 in 1,000 or 10,000 operations is slower | Finance, telecoms, online games, real-time systems |

#### The Coordinated Omission Pitfall and HdrHistogram

Gil Tene popularized the **Coordinated Omission** measurement bias. It occurs whenever a load generator runs in a **closed loop**: it sends a request, **waits for the response**, and only then sends the next request.

Suppose a system should respond in 1 ms at 1,000 requests per second. The system suddenly freezes for 100 ms (page fault, client-side garbage collection, kernel preemption, or lock contention). A closed-loop benchmark records only one 100 ms sample because it stopped sending requests during the freeze. In reality, 99 requests should have arrived during that window and experienced queueing waits of 99 ms, 98 ms, 97 ms, down to 1 ms. The benchmark erases the backlog and reports a falsely reassuring p99.

Two defenses remove this bias:

1. Use an **open-loop** load generator that sends requests on a fixed schedule, regardless of prior responses.
2. Record timings in an **HdrHistogram** (*High Dynamic Range Histogram*, [HdrHistogram_c](https://github.com/HdrHistogram/HdrHistogram_c)). This structure preserves configurable precision (often 3 significant digits) across many orders of magnitude (nanoseconds to hours) with constant memory usage and low overhead. It provides `hdr_record_corrected_value`, which injects missed interval samples when a latency exceeds the expected interval between requests.

```cpp
// Example: record nanosecond latencies with HdrHistogram_c
// Build: g++ -O3 -std=c++20 latency_demo.cpp -lhdr_histogram -o latency_demo
#include <hdr/hdr_histogram.h>

#include <chrono>
#include <cstdint>
#include <cstdio>

void handle_request(); // Workload function to measure

int main() {
    hdr_histogram* hist = nullptr;
    // Range: 1 ns to 10 s (10e9 ns), 3 significant digits
    if (hdr_init(1, 10'000'000'000LL, 3, &hist) != 0) {
        std::fprintf(stderr, "Failed to initialize HdrHistogram\n");
        return 1;
    }

    constexpr int64_t expected_interval_ns = 1'000'000; // 1 ms between requests (1,000 req/s)
    constexpr int iterations = 10'000;

    for (int i = 0; i < iterations; ++i) {
        const auto t0 = std::chrono::steady_clock::now();
        handle_request();
        const auto t1 = std::chrono::steady_clock::now();

        const int64_t latency_ns =
            std::chrono::duration_cast<std::chrono::nanoseconds>(t1 - t0).count();

        // Automatically corrects Coordinated Omission when latency_ns > expected_interval_ns
        hdr_record_corrected_value(hist, latency_ns > 0 ? latency_ns : 1, expected_interval_ns);
    }

    std::printf("p50   = %lld ns\n", static_cast<long long>(hdr_value_at_percentile(hist, 50.0)));
    std::printf("p99   = %lld ns\n", static_cast<long long>(hdr_value_at_percentile(hist, 99.0)));
    std::printf("p99.9 = %lld ns\n", static_cast<long long>(hdr_value_at_percentile(hist, 99.9)));
    std::printf("max   = %lld ns\n", static_cast<long long>(hdr_max(hist)));

    hdr_close(hist);
    return 0;
}
```

### 1.2 Hardware and Analytical Models Guide Diagnosis

Elapsed seconds tell you *whether* code is slow, never *why*. Analytical models connect runtime directly to CPU and system behavior.

#### Core Hardware Performance Counters (PMU)

Modern CPUs include a hardware Performance Monitoring Unit (PMU). It counts events with minimal perturbation:

- **IPC** (*Instructions Per Cycle*): average number of retired instructions per clock cycle. A modern superscalar core can exceed an IPC of 3 to 5 on well-fed compute loops. An IPC below 1 often points to memory stalls or branch mispredictions. Caution: a high IPC does not prove efficiency if the algorithm runs unnecessary instructions.
- **Cache miss rates**: misses in instruction and data caches (**L1i**, **L1d**, **L2**, and **LLC** for Last Level Cache). An L1d hit takes roughly 4 to 5 cycles; a DRAM access takes roughly 150 to 300 cycles.
- **Branch mispredictions**: each mispredicted branch flushes the pipeline and wastes roughly 15 to 20 cycles.
- **TLB misses** (**iTLB** / **dTLB**): virtual-to-physical address translation misses, common in random access over large arrays or bloated binaries.
- **Memory bandwidth** (GB/s): actual data rate transferred between CPU cores and DRAM controllers.

#### The Roofline Model Separates Memory Limits from Compute Limits

Introduced by Williams, Waterman, and Patterson (2009), the **Roofline model** plots achievable performance against **arithmetic intensity** (floating-point or integer operations per byte transferred from memory):

- **Memory-bound region** (left of the ridge point): arithmetic intensity is low. Memory bandwidth limits performance (`Bandwidth × Intensity`). Optimizing arithmetic yields little gain; reduce transfers, compress data, or improve cache reuse.
- **Compute-bound region** (right of the ridge point): arithmetic intensity is high. Peak compute throughput (SIMD units, FMA) limits performance. Vectorize the loop or reduce the total operation count.

Tools such as Intel Advisor and Nsight Compute plot multiple sloped roofs (L1, L2, LLC, DRAM). This variant is the *Cache-Aware Roofline Model*.

#### Top-Down Microarchitecture Analysis (TMA / TMAM)

Created by Ahmad Yasin (ISPASS 2014), the **Top-Down** method replaces ad-hoc inspection of hundreds of raw PMU counters with a structured decision tree. At Level 1, it assigns every **pipeline slot** (the maximum issue width per cycle) to four mutually exclusive buckets:

```mermaid
flowchart TD
    S["Pipeline Slots (100%)"] --> R["Retiring (useful work)"]
    S --> BS["Bad Speculation (wasted speculation)"]
    S --> FE["Frontend Bound (instruction starvation)"]
    S --> BE["Backend Bound (execution stalls)"]
    FE --> FL["Fetch Latency (L1i, iTLB, bubbles)"]
    FE --> FB["Fetch Bandwidth (decoder, uop cache)"]
    BS --> BM["Branch Mispredicts"]
    BS --> MC["Machine Clears"]
    BE --> MB["Memory Bound (L1/L2/L3/DRAM/Store)"]
    BE --> CB["Core Bound (ALU/SIMD ports, dependencies)"]
```

All three major CPU architectures now support this workflow:

- **Intel**: native hardware TMA metrics (Levels 1 to 4) and precise sampling via **PEBS** (*Processor Event-Based Sampling*).
- **AMD**: precise profiling via **IBS** (*Instruction-Based Sampling*) and Top-Down metrics in `perf` and **AMD uProf**.
- **ARM**: **SPE** (*Statistical Profiling Extension*) to sample memory latency and branches on ARMv8.2+ server CPUs (Neoverse, Graviton).

#### System Methods and Scalability Laws

Four conceptual tools link application code to infrastructure and multithreading behavior:

- **USE method** (Brendan Gregg): for every resource (CPU, memory, disk, network, locks), check **Utilization**, **Saturation** (queue length), and **Errors**.
- **RED method** (for services): track **Rate**, **Errors**, and **Duration**.
- **Amdahl's law**: if a sequential fraction `s` (between 0 and 1) cannot run in parallel, maximum speedup on `N` cores is `1 / (s + (1 - s) / N)`. Even 5% sequential code caps speedup at 20x with infinite cores. **Gustafson's law** relaxes this ceiling when problem size scales with core count.
- **Little's law**: `L = λ × W`. Average concurrency `L` equals arrival rate `λ` multiplied by average latency `W`. Use it to size thread pools and spot saturation.
- **Universal Scalability Law (USL)** (Neil Gunther): models effective capacity as `C(N) = N / (1 + α(N - 1) + β × N × (N - 1))`. The `α` term captures **contention** (lock queueing, asymptotic plateau). The `β` term captures **coherency** (cache-line invalidation, cross-socket NUMA traffic), which explains why adding threads can cause throughput to **drop**.

### 1.3 Memory, Concurrency, and Energy Complete the Time/CPU View

Modern performance engineering goes beyond runtime alone:

- **Memory footprint**: resident memory (**RSS**, Resident Set Size), peak heap usage, allocation count and rate per second, fragmentation, and short-lived temporary allocations.
- **Concurrency profile**: **On-CPU** time (actively executing) versus **Off-CPU** time (sleeping on a mutex, I/O, `futex`, or waiting in the scheduler run queue).
- **Energy efficiency**: energy measured in joules through **RAPL** (*Running Average Power Limit* on Intel and AMD) across `energy-pkg` (whole socket), `energy-cores` (cores only), `energy-dram` (memory), and `energy-psys` (platform). Use **EDP** (*Energy-Delay Product* = Energy × Time) to compare trade-offs between speed and power. An optimization that doubles power to halve runtime leaves EDP roughly unchanged; an optimization that eliminates DRAM traffic improves both.

---

## 2. Statistics, Pitfalls, and Experimental Bias Control

A poorly designed benchmark produces wrong numbers that look precise. This section covers the most common C++ measurement biases and proven ways to remove them.

### 2.1 Why the Arithmetic Mean Misleads in Benchmarks

Execution times almost never follow a normal (Gaussian) distribution. Benchmark distributions are **right-skewed** (interrupts and cache misses extend the upper tail, while physics sets a hard lower bound) and sometimes **multimodal** (CPU frequency shifts or core migrations).

As a result, the arithmetic mean and standard deviation distort easily in the presence of outliers. Prefer robust summary statistics:

| Statistic | What It Measures | When to Use It |
| :--- | :--- | :--- |
| **Median (p50)** | Central value resistant to extreme spikes | Routine comparison of two versions |
| **Minimum** | Least noisy lower bound | Single-threaded microbenchmark on a quiet host (never alone for SLOs) |
| **Trimmed mean** | Mean after removing the extreme X% tails | Stable compromise when spikes are rare but nonzero |
| **IQR / MAD** | Interquartile range / median absolute deviation | Spread measure resilient to outliers |
| **Non-parametric bootstrap** | Confidence interval via resampling | Uncertainty estimation for any metric without normality assumptions |

To decide whether candidate B is genuinely faster than baseline A, do not rely on raw mean differences:

- **Mann-Whitney U test** (Wilcoxon rank-sum): robust non-parametric test that compares sample ranks without assuming a Gaussian distribution. Google Benchmark's `compare.py` uses this test.
- **Welch's t-test**: acceptable for large, nearly symmetric samples without assuming equal variances.
- **Kolmogorov-Smirnov (KS) test**: detects changes in the overall distribution shape (for example a heavier tail even when the median stays flat).
- **Effect size**: a tiny difference (0.1%) can be statistically significant (low *p-value*) yet practically irrelevant. Always pair a *p-value* with an effect size such as **Cliff's delta** or **Vargha-Delaney `A12`** (probability that a random sample from B beats one from A).

#### The Kalibera and Jones Methodology (ISMM 2013)

In *Rigorous Benchmarking in Reasonable Time*, Tomáš Kalibera and Richard Jones showed that variance arises across **hierarchical levels**: across builds, across independent process executions, and across inner loop iterations within one execution.

Running 100,000 inner iterations never reduces noise caused by memory layout fixed at process startup. Their methodology models variance at each level to pick a minimal yet sufficient number of independent executions and inner iterations. It produces **confidence intervals on performance ratios** (for example, "B is 4.2% faster than A, 95% CI: [3.6%, 4.8%]"), which are far more honest than a single percentage.

### 2.2 Defeat Aggressive Compiler Optimizations

A modern C++ compiler (`-O2`, `-O3`, LTO) removes any computation with no observable side effect. Four optimizations frequently break microbenchmarks:

1. **Dead Code Elimination (DCE)**: if nothing reads a function's return value, the compiler deletes the entire call. Measured time drops to 0 ns.
2. **Constant folding**: if inputs are known at compile time, the compiler computes the answer once before execution.
3. **Loop-Invariant Code Motion (LICM)**: if a function returns the same result on identical inputs inside a loop, the compiler hoists it *outside* the loop.
4. **Opportunistic devirtualization and inlining**: in an isolated benchmark, the compiler sees the concrete type of a polymorphic object and eliminates a virtual call that remains in production.

Use dedicated barriers to block these optimizations with minimal overhead:

- `benchmark::DoNotOptimize(expr)` (Google Benchmark) or `ankerl::nanobench::doNotOptimizeAway(expr)`: forces the compiler to treat the result as read or modified in a register or memory. **Key rule**: pass a non-`const` *lvalue* when protecting an object's side effects. `DoNotOptimize` does not stop the compiler from simplifying `expr` *before* materializing its result.
- `benchmark::ClobberMemory()` (Google Benchmark): forces the compiler to flush all pending writes to global memory. For block-scope objects, you must first escape the object's backing pointer with `DoNotOptimize(data)`.
- In standalone C++ (no framework), use an empty inline assembly block (GCC/Clang) and `std::atomic_signal_fence(std::memory_order_acq_rel)` to block compiler reordering without emitting a heavy CPU fence instruction.

```cpp
// Before: compiler removes or hoists the entire computation out of the loop
static void BM_PushBack_BIASED(benchmark::State& state) {
    for (auto _ : state) {
        std::vector<int> v;
        v.reserve(1);
        v.push_back(42); // Unobservable effect: often eliminated at -O3
    }
}

// After: local backing storage is escaped, then writes are forced to memory
static void BM_PushBack_FIXED(benchmark::State& state) {
    for (auto _ : state) {
        std::vector<int> v;
        v.reserve(1);
        auto* data = v.data();          // Non-const lvalue
        benchmark::DoNotOptimize(data); // Escape local buffer
        v.push_back(42);
        benchmark::ClobberMemory();     // Force 42 to be written to memory
    }
}

// Standalone alternative without external dependencies (GCC / Clang)
template <typename T>
inline void do_not_optimize(T& value) {
    asm volatile("" : "+r,m"(value) : : "memory");
}
```

### 2.3 Control Code and Memory Layout Bias

In their landmark paper *Producing Wrong Data Without Doing Anything Obviously Wrong!* (ASPLOS 2009), Todd Mytkowicz, Amer Diwan, Matthias Hauswirth, and Peter F. Sweeney proved that seemingly harmless details radically skew results. Changing the **size of Unix environment variables** or changing **object file (`.o`) link order** shifts code and stack addresses. Those shifts alter cache-line alignment, TLB usage, and branch predictor tables. The authors observed swings large enough to **reverse the conclusion** on whether a compiler optimization helped or hurt.

Use these defenses against hidden layout bias:

- **Stabilizer** (Curtsinger and Berger, ASPLOS 2013): research tool that randomly relocates code, stack, and heap at load time and during execution. Averaging across randomized layouts measures *expected* performance rather than one lucky or unlucky layout.
- **Explicit alignment**: in lab comparisons, compile with `-falign-functions=64 -falign-loops=64` to reduce sensitivity to small address shifts near 64-byte cache-line boundaries.
- **Watch for 4K aliasing and cache-set conflicts**: on x86, two addresses separated by an exact multiple of 4,096 bytes can trigger false dependencies in store-to-load forwarding.
- **Prevent false sharing**: if two threads write to distinct variables on the same cache line, that line bounces between cores. In C++17+, separate them with `alignas(std::hardware_destructive_interference_size)` (note: some GCC/ABI combinations warn when this constant appears in public ABI headers).

### 2.4 Control Hardware and OS Environment on Linux

On a typical workstation, power saving, Turbo Boost, and background processes easily inject 10% to 30% noise. Apply these Linux controls for rigorous local measurements:

1. **Frequency governor**: lock the governor to `performance` (`cpupower frequency-set -g performance`).
2. **Disable Turbo Boost**: turbo frequencies vary with heat and sibling-core load. Disable turbo on Intel (`/sys/devices/system/cpu/intel_pstate/no_turbo` = `1`) or AMD (`/sys/devices/system/cpu/cpufreq/boost` = `0`).
3. **CPU pinning and NUMA locality**: pin the benchmark to a specific physical core (`taskset -c 2`) and bind memory to the local NUMA node (`numactl --cpunodebind=0 --membind=0`). Avoid sharing a physical core with its Hyper-Threading / SMT sibling.
4. **ASLR control**: `setarch $(uname -m) -R` disables address-space layout randomization across runs to reproduce a fixed profile. Conversely, keep ASLR enabled across many runs when you want to *sample* layout sensitivity (Mytkowicz-style).
5. **Kernel core isolation** (dedicated benchmark hosts): boot parameters `isolcpus=2,3 nohz_full=2,3 rcu_nocbs=2,3` remove scheduled tasks and periodic timer ticks from those cores.
6. **Warmup and thermal stability**: run unmeasured warmup iterations for a few seconds to populate caches, train branch predictors, warm the allocator, and stabilize silicon temperature.
7. **Interleaved A/B execution**: never run A 20 times and then B 20 times. Alternate `A, B, A, B, ...` so thermal drift or background activity affects both versions equally.

```bash
#!/usr/bin/env bash
# Prepare, run interleaved A/B benchmarks, and restore settings on Linux (requires root for sysfs)
set -euo pipefail

BIN_A="${1:?Path to binary A}"
BIN_B="${2:?Path to binary B}"
CPU_CORE=2
ARCH="$(uname -m)"

# Save minimal prior system state
OLD_GOV="$(cat /sys/devices/system/cpu/cpu${CPU_CORE}/cpufreq/scaling_governor)"
TURBO_FILE=""
OLD_TURBO=""
if [[ -w /sys/devices/system/cpu/intel_pstate/no_turbo ]]; then
    TURBO_FILE="/sys/devices/system/cpu/intel_pstate/no_turbo"
    OLD_TURBO="$(cat "$TURBO_FILE")"
    echo 1 > "$TURBO_FILE" # Disable Intel Turbo Boost
elif [[ -w /sys/devices/system/cpu/cpufreq/boost ]]; then
    TURBO_FILE="/sys/devices/system/cpu/cpufreq/boost"
    OLD_TURBO="$(cat "$TURBO_FILE")"
    echo 0 > "$TURBO_FILE" # Disable AMD Boost
fi

restore() {
    echo "$OLD_GOV" > "/sys/devices/system/cpu/cpu${CPU_CORE}/cpufreq/scaling_governor" || true
    [[ -n "$TURBO_FILE" ]] && echo "$OLD_TURBO" > "$TURBO_FILE" || true
}
trap restore EXIT

echo performance > "/sys/devices/system/cpu/cpu${CPU_CORE}/cpufreq/scaling_governor"

# Run 10 interleaved A/B pairs on a pinned core, ASLR disabled, local NUMA node 0
for run in $(seq 1 10); do
    setarch "$ARCH" -R numactl --membind=0 taskset -c "$CPU_CORE" "$BIN_A" \
        --benchmark_format=json --benchmark_out="res_a_${run}.json" >/dev/null
    setarch "$ARCH" -R numactl --membind=0 taskset -c "$CPU_CORE" "$BIN_B" \
        --benchmark_format=json --benchmark_out="res_b_${run}.json" >/dev/null
done
```

### 2.5 Choose the Right Clock: `std::chrono`, `RDTSCP`, and `CNTVCT_EL0`

Different timers measure different quantities and have different overhead.

#### Standard C++ Clocks

- **`std::chrono::steady_clock`**: **use by default**. It is monotonic and never jumps backward during NTP updates. On Linux, it calls `clock_gettime(CLOCK_MONOTONIC)` through the vDSO (no heavy syscall transition), with typical overhead of **15 to 30 ns**. Always time a 5 ns operation inside a loop of hundreds of iterations.
- **`std::chrono::system_clock`**: unsuitable for benchmarking because wall-clock adjustments affect it.
- **`std::chrono::high_resolution_clock`**: avoid in portable code because the standard does not guarantee monotonicity (it is typically an alias to `steady_clock` or `system_clock`).

#### Low-Level Hardware Counters and Out-of-Order Execution

On out-of-order CPUs, a timer read can execute *before* the measured block completes or *after* subsequent code begins. You must serialize the pipeline around the reads.

- **x86-64 (`RDTSC`, `RDTSCP`, `LFENCE`)**: modern guidance derived from Intel's technical note (*How to Benchmark Code Execution Times on Intel IA-32 and IA-64 Instruction Set Architectures*) replaces the heavy `CPUID` instruction with `LFENCE`. At the start, `LFENCE` followed by `RDTSC` keeps prior instructions from leaking into the region. At the end, `RDTSCP` waits for prior instructions to finish and returns the processor ID in `aux` (to detect core migration), followed by `LFENCE` to block later instructions from moving backward.
- **Critical `invariant TSC` trap**: on nearly all modern x86-64 CPUs, `invariant_tsc` means `RDTSC` ticks at a **fixed reference frequency** (near base clock), even when the core idles or boosts. `RDTSC` is therefore an excellent high-resolution wall timer, **not** a count of real CPU cycles under DVFS/Turbo. To measure actual CPU cycles (`cycles`), read PMU counters via `perf_event_open` (or `RDPMC` when permitted).
- **ARM64 (`CNTVCT_EL0` + `ISB`)**: on ARM64 (Apple Silicon, AWS Graviton), `CNTVCT_EL0` serves as the architectural counter, fenced with `ISB`. Its frequency (`CNTFRQ_EL0`) is often much lower than core clock (for example 24 MHz on Apple Silicon, or ~41.7 ns resolution; 1 GHz on newer ARMv8.6+ designs). For cycle-level precision, read `PMCCNTR_EL0` through `perf_event_open`.

```cpp
// Serialized low-level timestamp counter reads (x86-64 and ARM64)
#include <cstdint>

#if defined(__x86_64__) || defined(_M_X64)
  #include <x86intrin.h>

inline uint64_t bench_start() noexcept {
    _mm_lfence();
    const uint64_t tsc = __rdtsc();
    _mm_lfence();
    return tsc;
}

inline uint64_t bench_stop(unsigned int& core_id) noexcept {
    // RDTSCP waits for prior instructions and returns IA32_TSC_AUX (core_id)
    const uint64_t tsc = __rdtscp(&core_id);
    _mm_lfence(); // Prevent subsequent instructions from executing before RDTSCP
    return tsc;
}

#elif defined(__aarch64__)
inline uint64_t bench_start() noexcept {
    uint64_t val = 0;
    asm volatile("isb\n\tmrs %0, cntvct_el0\n\tisb" : "=r"(val) : : "memory");
    return val;
}

inline uint64_t bench_stop(unsigned int& core_id) noexcept {
    core_id = 0;
    uint64_t val = 0;
    asm volatile("isb\n\tmrs %0, cntvct_el0\n\tisb" : "=r"(val) : : "memory");
    return val;
}
#endif
```

---

## 3. C++ Microbenchmarking and Static Loop Analysis

A microbenchmark isolates a small code fragment (a function, container, parser, or SIMD kernel). Combined with static assembly analysis, it speeds up iteration on algorithms and data structures.

### 3.1 Know the Limits of Microbenchmarks (Microbenchmark Fallacy)

Microbenchmarks excel at comparing two algorithms, tuning a compute kernel, or checking asymptotic complexity. However, extrapolating micro numbers directly to a full application is risky:

- **Artificially hot caches**: looping over a small array keeps 100% of working data in L1/L2 cache, while production workloads often hit DRAM.
- **Overly optimistic branch prediction**: repetitive synthetic inputs make branches 99.9% predictable, hiding real branch misprediction costs on random inputs.
- **Missing contention**: a single-threaded microbenchmark never exposes cache-line bouncing or global allocator contention.

Always **validate micro gains with a realistic end-to-end macrobenchmark** before you ship added complexity.

### 3.2 Google Benchmark (v1.9+) Remains the Industry Standard

[Google Benchmark](https://github.com/google/benchmark) structures microbenchmarks like unit tests. Since **v1.9**, the library requires **C++17** to build and offers a full feature set: console/JSON/CSV reporters, custom counters, asymptotic complexity fitting, multithreading, PMU hardware counters via `libpfm`, and statistical comparison via `compare.py`.

#### CMake Integration (`CMakeLists.txt`)

```cmake
cmake_minimum_required(VERSION 3.20)
project(cpp_perf_benchmarks LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

include(FetchContent)
set(BENCHMARK_ENABLE_TESTING OFF CACHE BOOL "" FORCE)
FetchContent_Declare(
    google_benchmark
    GIT_REPOSITORY https://github.com/google/benchmark.git
    GIT_TAG        v1.9.4
)
FetchContent_MakeAvailable(google_benchmark)

add_executable(my_benchmarks bench_main.cpp)
target_link_libraries(my_benchmarks PRIVATE benchmark::benchmark_main)
target_compile_options(my_benchmarks PRIVATE -O3 -fno-omit-frame-pointer)
```

#### Full Example: `DoNotOptimize`, `ClobberMemory`, `UserCounters`, and Complexity

```cpp
#include <benchmark/benchmark.h>

#include <numeric>
#include <string>
#include <vector>

static void BM_VectorPushBack(benchmark::State& state) {
    for (auto _ : state) {
        std::vector<int> v;
        v.reserve(1);
        auto* data = v.data();
        benchmark::DoNotOptimize(data); // Escape local storage (non-const lvalue)
        v.push_back(42);
        benchmark::ClobberMemory();     // Force the write to land in memory
    }
}
BENCHMARK(BM_VectorPushBack);

static void BM_StringCompare(benchmark::State& state) {
    const std::size_t len = static_cast<std::size_t>(state.range(0));
    std::string s1(len, 'a');
    std::string s2(len, 'a');

    for (auto _ : state) {
        int cmp = s1.compare(s2);
        benchmark::DoNotOptimize(cmp);
    }

    // Automatic O(N) complexity estimate
    state.SetComplexityN(state.range(0));

    // Throughput in bytes/s (base-1024 scaling via OneK::kIs1024)
    state.counters["BytesPerSec"] = benchmark::Counter(
        static_cast<double>(len),
        benchmark::Counter::kIsIterationInvariantRate,
        benchmark::Counter::OneK::kIs1024);

    // Average time per item (inverted rate)
    state.counters["SecPerItem"] = benchmark::Counter(
        static_cast<double>(len),
        benchmark::Counter::kIsRate | benchmark::Counter::kInvert);
}
BENCHMARK(BM_StringCompare)
    ->RangeMultiplier(2)
    ->Range(1 << 10, 1 << 18)
    ->Complexity(benchmark::oN);

BENCHMARK_MAIN();
```

#### Statistical Execution, PMU Counters, and `compare.py`

```bash
# 15 aggregated repetitions with JSON output (filter with regex if needed)
./build/my_benchmarks \
    --benchmark_repetitions=15 \
    --benchmark_report_aggregates_only=true \
    --benchmark_format=json \
    --benchmark_out=baseline.json

# With hardware PMU counters (when Google Benchmark is built with libpfm)
./build/my_benchmarks \
    --benchmark_perf_counters=PERF_COUNT_HW_CPU_CYCLES,PERF_COUNT_HW_CACHE_MISSES,PERF_COUNT_HW_BRANCH_MISSES

# Statistical comparison between two captures (includes Mann-Whitney U test)
python3 build/_deps/google_benchmark-src/tools/compare.py benchmarks baseline.json candidate.json
```

### 3.3 `ankerl::nanobench` Focuses on Low Overhead and Built-In Counters

Created by Martin Ankerl, [`ankerl::nanobench`](https://github.com/martinus/nanobench) is an ultra-fast **header-only** library that auto-calibrates in milliseconds. On Linux, it reads five hardware counters directly through `perf_event_open` (instructions, cycles, IPC, branches, and branch misses) without needing `libpfm`. Call `performanceCounters(false)` to hide those columns and stop measuring them. Built-in **Mustache** templates export results to `json()`, `csv()`, and `htmlBoxplot()`.

```cpp
#define ANKERL_NANOBENCH_IMPLEMENT
#include <nanobench.h>

#include <cmath>
#include <fstream>
#include <random>

int main() {
    ankerl::nanobench::Bench bench;
    bench.title("Pseudo-random generators")
         .unit("number")
         .warmup(100)
         .minEpochIterations(10'000);

    std::mt19937_64 rng_mt{42};
    bench.run("std::mt19937_64", [&] {
        auto v = rng_mt();
        ankerl::nanobench::doNotOptimizeAway(v);
    });

    std::knuth_b rng_knuth{42};
    bench.run("std::knuth_b", [&] {
        auto v = rng_knuth();
        ankerl::nanobench::doNotOptimizeAway(v);
    });

    // Interactive HTML boxplot and CSV exports
    std::ofstream html("report.html");
    ankerl::nanobench::render(ankerl::nanobench::templates::htmlBoxplot(), bench, html);

    std::ofstream csv("report.csv");
    bench.render(ankerl::nanobench::templates::csv(), csv);
    return 0;
}
```

### 3.4 Catch2 v3 Combines Unit Tests and Benchmarks in One Binary

[Catch2 v3](https://github.com/catchorg/Catch2) is a modular **compiled library** (faster to compile than the legacy v2 single header). Link against the `Catch2::Catch2WithMain` CMake target. Its benchmark engine uses **bootstrap** resampling and automatically reports outlier-driven variance.

The basic `BENCHMARK` macro times its full body, including any setup placed inside. To **exclude setup from timing**, use `BENCHMARK_ADVANCED` with `meter.measure(...)` on `Catch::Benchmark::Chronometer` (and `meter.runs()` if you must allocate one mutated input per run).

```cmake
# CMakeLists.txt (Catch2 v3 excerpt)
include(FetchContent)
FetchContent_Declare(
    Catch2
    GIT_REPOSITORY https://github.com/catchorg/Catch2.git
    GIT_TAG        v3.8.1
)
FetchContent_MakeAvailable(Catch2)

add_executable(unit_and_bench bench_catch.cpp)
target_link_libraries(unit_and_bench PRIVATE Catch2::Catch2WithMain)
```

```cpp
#include <catch2/benchmark/catch_benchmark.hpp>
#include <catch2/catch_test_macros.hpp>

#include <cstdint>
#include <numeric>
#include <vector>

static std::uint64_t sum_vec(const std::vector<int>& data) {
    return std::accumulate(data.begin(), data.end(), std::uint64_t{0});
}

TEST_CASE("Sum a vector", "[benchmark]") {
    BENCHMARK_ADVANCED("std::accumulate over 4096 ints")(Catch::Benchmark::Chronometer meter) {
        // Setup phase: NOT included in measured time
        std::vector<int> data(4096);
        std::iota(data.begin(), data.end(), 1);

        // Measured phase: returning the value prevents dead-code elimination
        meter.measure([&data] {
            return sum_vec(data);
        });
    };
}
```

### 3.5 Complementary Tools and CLI Macrobenchmarking with Hyperfine

- **[Quick-Bench](https://quick-bench.com)**: web sandbox built on Google Benchmark to compare two C++ snippets with graphs and direct assembly inspection.
- **[Compiler Explorer](https://godbolt.org)**: essential web tool to inspect assembly output from GCC, Clang, or MSVC and run `llvm-mca` inline.
- **Other C++ libraries**: **Celero**, **Picobench** (minimalist), and **Nonius** (which pioneered the statistical design adopted by Catch2) still exist, but Google Benchmark, nanobench, and Catch2 v3 hold most adoption in 2026.
- **[Hyperfine](https://github.com/sharkdp/hyperfine)**: standard CLI tool for **macrobenchmarking** full executables (automatic warmup, outlier detection, JSON/CSV/Markdown exports, parameterized runs).

```bash
# Macro comparison of two binaries with automatic warmup and Markdown export
hyperfine \
    --warmup 5 \
    --runs 20 \
    --export-markdown macro_bench.md \
    --export-json macro_bench.json \
    './build_base/parser large_input.json' \
    './build_opt/parser large_input.json'
```

### 3.6 Static Microarchitectural Analysis Without Execution

Before you run a noisy hardware experiment, three tools predict loop throughput and execution port pressure directly from machine code:

- **[LLVM-MCA](https://llvm.org/docs/CommandGuide/llvm-mca.html)** (*LLVM Machine Code Analyzer*): simulates cycle-by-cycle execution using LLVM's internal scheduling models (x86-64, ARM64, RISC-V). It prints estimated IPC, resource bottlenecks, and per-port pressure.
- **[uiCA](https://uica.uops.info)** (*uops.info Code Analyzer*): built by **Andreas Abel and Jan Reineke (Saarland University)** and published at **ICS 2022**. Using a detailed parametric Intel Core pipeline model, uiCA achieves **less than 1% average error** on basic blocks, compared to 9%–36% for older static predictors (IACA, earlier LLVM-MCA models).
- **[OSACA](https://github.com/RRZE-HPC/OSACA)** (*Open Source Architecture Code Analyzer*, FAU Erlangen): open-source multi-architecture analyzer supporting x86-64 (Intel and AMD) and ARM64 for HPC loop kernels.

```cpp
// LLVM-MCA markers embedded inside a C++ loop
float dot_product(const float* __restrict a, const float* __restrict b, std::size_t n) {
    float acc = 0.0f;
    for (std::size_t i = 0; i < n; ++i) {
        asm volatile("# LLVM-MCA-BEGIN dot_loop");
        acc += a[i] * b[i];
        asm volatile("# LLVM-MCA-END dot_loop");
    }
    return acc;
}
```

```bash
# Direct static analysis of Clang assembly output targeting AMD Zen 4
clang++ -O3 -march=znver4 -S -o - dot.cpp | llvm-mca -mcpu=znver4 -iterations=100
```

### 3.7 Comparison of Microbenchmarking and Static Analysis Tools

| Tool | Category | Dependency / Integration | Strengths | Main Limits |
| :--- | :--- | :--- | :--- | :--- |
| **Google Benchmark v1.9+** | Microbenchmark | CMake / Bazel (C++17+) | Industry standard, JSON/CSV, `libpfm`, `compare.py`, complexity | Slightly verbose, heavier build |
| **`ankerl::nanobench`** | Microbenchmark | Header-only (C++11–23) | Very fast, 5 built-in Linux counters, Mustache exports | Fewer multithreaded helpers |
| **Catch2 v3** | Tests + Microbenchmark | Compiled library (`Catch2WithMain`) | Unifies tests and benchmarks, built-in bootstrap | Less suited to advanced PMU workflows |
| **Hyperfine** | CLI macrobenchmark | External binary (Rust) | Auto warmup, outlier warnings, zero code edits | Black-box process wall time only |
| **Quick-Bench** | Web sandbox | Browser | Instant comparison + assembly view | Shared, uncontrolled hardware |
| **LLVM-MCA** | Static analysis | LLVM suite | Multi-architecture, integrated in Compiler Explorer | Ignores real DRAM and branch misses |
| **uiCA** | Static analysis | Python / Web (`uica.uops.info`) | < 1% error on Intel Core (ICS 2022) | Focused on Intel microarchitectures |
| **OSACA** | Static analysis | Python (CLI) | x86-64 (Intel/AMD) and ARM64, strong for HPC | Local loop only, no memory context |

---

## 4. CPU Profiling: Sampling, Instrumentation, and Causal Analysis

When you do not know *where* a program spends time, profiling replaces microbenchmarking.

### 4.1 Four Mechanisms and Two Core Pitfalls: Skid and Stack Unwinding

| Approach | Mechanism | Typical Overhead | Recommended Use |
| :--- | :--- | :--- | :--- |
| **Sampling** | Interrupts the CPU at a fixed rate (e.g. 999 Hz) or on PMU counter overflow | < 1% to 5% | General profiling and production |
| **Manual / compiler instrumentation** | Records timestamps on function or scope entry/exit (`ZoneScoped`, `-finstrument-functions`) | Low (coarse scopes) to high (tiny functions) | Deterministic frame and pipeline timelines |
| **Binary instrumentation / simulation** | Rewrites or simulates every instruction (Valgrind, Intel Pin, DynamoRIO) | 10x to 50x | Deterministic CI counts, deep analysis |
| **Hardware tracing** | Logs every taken branch in silicon (**Intel PT**, **ARM CoreSight ETM**) | ~1% to 5% (+ trace volume) | Rare nanosecond-level latency spikes |

#### Skid (Misattributed Samples)

When a PMU counter overflows, an out-of-order core executes several additional instructions before handling the interrupt. The sample is therefore attributed a few instructions *after* the true culprit: this is **skid**. To remove it:

- **Intel**: enable **PEBS** by appending `:pp` or `:ppp` in `perf` (for example `cycles:pp`).
- **AMD**: use **IBS** (*Instruction-Based Sampling*).
- **ARM**: use **SPE** (*Statistical Profiling Extension*).

#### Stack Unwinding and the SFrame Breakthrough

Building a flame graph requires reconstructing the call stack for every sample. Four techniques coexist in 2026:

1. **Frame pointers**: compile with `-fno-omit-frame-pointer -mno-omit-leaf-frame-pointer`. Unwinding follows a simple linked list of registers in a few nanoseconds at low CPU cost (often < 1%–2%; modern Fedora and Ubuntu enable them by default).
2. **DWARF (`.eh_frame`)**: selected with `--call-graph dwarf` when binaries omit frame pointers. The kernel copies raw stack bytes (often 8–64 KB per sample) to user space, adding high CPU and I/O overhead.
3. **LBR (*Last Branch Record*)**: hardware buffer (`--call-graph lbr` on Intel) capturing the last 16 to 32 calls/returns with near-zero cost, but limited stack depth.
4. **SFrame (`.sframe`)**: compact, simple ELF format designed for fast stack unwinding without sacrificing the frame pointer register or interpreting complex DWARF bytecode. With user-space support in **GNU Binutils 2.45+** and **glibc 2.42+** plus the **deferred unwinder** merged into the Linux kernel, SFrame enables safe, low-overhead unwinding even in NMI interrupt contexts.

#### Compile for Profiling Without Distorting Measurements

**Never profile an `-O0` build**. Without optimizations, C++ abstractions (iterators, `std::unique_ptr`, views) dominate the profile even though they disappear in production. Always compile an enriched `RelWithDebInfo` build:

```cmake
# Recommended CMake preset flags for realistic C++ profiling
add_compile_options(
    $<$<CONFIG:RelWithDebInfo>:-O2 -g -fno-omit-frame-pointer -mno-omit-leaf-frame-pointer>
)
add_link_options(
    $<$<CONFIG:RelWithDebInfo>:-Wl,--build-id>
)
```

Note: `-Wl,--build-id` embeds a unique identifier so `perf`, `debuginfod`, Pyroscope, and Parca can match stripped binaries to separated debug symbols. Switch `-O2` to `-O3` if production compiles with `-O3`.

### 4.2 Linux Ecosystem: `perf`, Hotspot, `samply`, `gprofng`, VTune, uProf, and Valgrind

#### Linux `perf` and Flame Graphs

`perf` is the core Linux profiling suite (`perf_events`). Always sample at a prime frequency such as `-F 999` (instead of 1,000 Hz) to avoid lockstep resonance with periodic system timers.

```bash
# 1. Counter overview and Top-Down L1/L2 diagnosis
perf stat -d -d -d ./build/my_app arg1
sudo perf stat -M Topdown_L1 -a -- ./build/my_app arg1
sudo perf stat -M Topdown_L2 -a -- ./build/my_app arg1

# 2. Precise skid-free recording (Intel PEBS :pp) with frame pointers
perf record -e cycles:pp -F 999 -g --call-graph fp -o perf.data -- ./build/my_app arg1

# 3. Fallback when binaries lack frame pointers (DWARF, higher overhead)
perf record -F 999 --call-graph dwarf,16384 -o perf_dwarf.data -- ./build/my_app arg1

# 4. CLI exploration, assembly annotation, and differential comparison
perf report -i perf.data --stdio --sort=dso,symbol
perf annotate -i perf.data --symbol='my_function'
perf diff old_perf.data new_perf.data

# 5. Generate an SVG flame graph (Brendan Gregg FlameGraph scripts)
perf script -i perf.data \
    | ./FlameGraph/stackcollapse-perf.pl \
    | ./FlameGraph/flamegraph.pl --demangle > flamegraph.svg
```

*(Fast alternatives to `flamegraph.pl` include **Inferno** in Rust, **speedscope**, and **Firefox Profiler**.)*

#### KDAB Hotspot: Modern GUI for `perf.data`

Built by KDAB, [Hotspot](https://github.com/KDAB/hotspot) replaces the text UI of `perf report`. It opens `perf.data` directly (including offline symbol lookup), shows interactive flame graphs, top-down/bottom-up trees, per-thread timelines, and side-by-side source and assembly annotations.

#### `samply`: One-Command Developer Profiling

Written in Rust by Markus Stange, [`samply`](https://github.com/mstange/samply) runs on Linux and macOS (with Windows symbol workflows as well). It drives the OS native profiler and opens the trace straight in **Firefox Profiler** with smooth timeline zooming and accurate inline-frame display.

```bash
# Capture and open automatically in Firefox Profiler
samply record ./build/my_app arg1

# Headless / server capture: save JSON profile for later inspection
samply record --save-only -o profile.json.gz -- ./build/my_app arg1
```

#### `gprofng`: The Modern Successor to `gprof`

Originally developed at Oracle and merged into **GNU Binutils**, `gprofng` replaces legacy `gprof`. Unlike `gprof` (which needs `-pg`, fails on multithreading, and misses shared libraries), `gprofng` profiles multithreaded C++ binaries with no recompilation and collects hardware counters in production-like environments.

```bash
# Collect and print the most expensive functions
gprofng collect app -o test.er ./build/my_app arg1
gprofng display text -functions test.er
```

#### Vendor Suites: Intel VTune, `toplev`, and AMD uProf

- **Intel VTune Profiler**: full-featured suite for Intel CPUs (TMA Levels 1–4, Microarchitecture Exploration, memory/lock analysis, Intel GPUs).
- **[`toplev`](https://github.com/andikleen/pmu-tools)** (part of Andi Kleen's `pmu-tools`): lightweight Python tool that automates **Top-Down L1 to L4** metrics on top of `perf`.
- **AMD uProf**: official suite for AMD Ryzen and EPYC (Zen), supporting **IBS**, Top-Down metrics, and power monitoring.

#### Valgrind (Callgrind and Cachegrind)

`Callgrind` and `Cachegrind` run the binary in a virtual machine that models a simplified cache and counts exact instructions (`Ir`). Output is **fully deterministic** (great for CI comparisons) and opens in **KCachegrind**. However, **overhead is 20x to 50x**, threads serialize on one core, and out-of-order execution and true DRAM latency are not modeled. Do not use Valgrind to predict real multithreaded wall-clock speed.

```bash
# Capture Callgrind output and inspect hot functions
valgrind --tool=callgrind --callgrind-out-file=callgrind.out --cache-sim=yes ./build/my_app
callgrind_annotate --auto=yes callgrind.out
```

### 4.3 Hybrid Real-Time Profiling: Tracy Profiler, Perfetto SDK, and Superluminal

#### Tracy Profiler (v0.11 / v0.12+)

[Tracy](https://github.com/wolfpld/tracy) is a nanosecond-resolution **hybrid** profiler combining manual instrumentation and kernel sampling. It streams live telemetry to a remote GUI, even from servers or embedded targets. Recent releases (**v0.11 / v0.12+**) add **CPU die/chiplet topology views** (useful on Ryzen/EPYC), native **flame graph** aggregation, and accurate inline-frame unwinding.

`TRACY_ON_DEMAND` prevents buffering until the GUI connects, keeping idle overhead near zero. Setting `TRACY_ENABLE` to `OFF` compiles every macro out completely.

```cmake
# Modern CMake integration for Tracy
set(TRACY_ENABLE ON CACHE BOOL "Enable Tracy profiling" FORCE)
set(TRACY_ON_DEMAND ON CACHE BOOL "Capture only while viewer is connected" FORCE)

include(FetchContent)
FetchContent_Declare(
    tracy
    GIT_REPOSITORY https://github.com/wolfpld/tracy.git
    GIT_TAG        v0.11.1
    GIT_SHALLOW    TRUE
)
FetchContent_MakeAvailable(tracy)

add_executable(my_app main.cpp)
target_link_libraries(my_app PRIVATE Tracy::TracyClient)
```

```cpp
#include <tracy/Tracy.hpp>

#include <cstdint>

void process_batch(std::uint64_t batch_size) {
    ZoneScopedN("process_batch"); // Custom name (plain ZoneScoped uses function name)
    ZoneValue(batch_size);        // Attach a numeric value to this zone instance

    {
        ZoneScopedNC("Parse", 0x3399ff); // Custom timeline color
        // ... parsing ...
    }
}

int main() {
    while (running()) {
        process_batch(1024);
        FrameMark; // Marks the end of a frame or main processing loop
    }
}
```

#### Perfetto SDK

[Perfetto](https://perfetto.dev) is Google's open-source tracing stack (replacing `chrome://tracing`). Its C++ SDK emits low-overhead `TRACE_EVENT` slices that merge cleanly with kernel traces (ftrace) inside `ui.perfetto.dev`.

```cpp
#include <perfetto.h>

PERFETTO_DEFINE_CATEGORIES(
    perfetto::Category("compute").SetDescription("C++ compute workload"));
PERFETTO_TRACK_EVENT_STATIC_STORAGE();

void run_step(int step_id) {
    TRACE_EVENT("compute", "run_step", "step_id", step_id);
    // Code to trace...
}
```

#### Superluminal

**Superluminal** is a commercial profiler known in game engines and low-level C++ for a fast UI and very low sampling overhead. Originally focused on Windows and consoles, it now also supports **Linux** and CLI automation through `SuperluminalCmd`.

### 4.4 Windows and macOS (Apple Silicon) Ecosystems

#### Windows: ETW, WPR, and WPA

On Windows, the core kernel tracing framework is **ETW** (*Event Tracing for Windows*). Record `.etl` traces with **WPR** (*Windows Performance Recorder*) or **UIforETW**, then inspect them in **WPA** (*Windows Performance Analyzer*) or the **Visual Studio Performance Profiler**.

```powershell
# Capture CPU sampling and context switches with WPR (elevated shell)
wpr -start GeneralProfile -start CPU -filemode
.\build\Release\my_app.exe
wpr -stop trace_app.etl
# Open trace_app.etl in WPA (Windows Performance Analyzer)
```

#### macOS (Apple Silicon): Instruments and `xctrace`

On macOS (M1 through M5), **Instruments** and its CLI frontend **`xctrace`** access Apple Silicon ARM64 hardware counters directly. For cross-platform teams, extensions in the Microsoft Performance Toolkit allow **WPA to open Apple Instruments `.trace` files natively**, including symbol resolution and C++ demangling.

```bash
# CLI capture on macOS Apple Silicon (Time Profiler)
xctrace record --template 'Time Profiler' --output app.trace --launch -- ./build/my_app arg1

# Export schema data as XML for automated processing
xctrace export --input app.trace --xpath '/trace-toc/run[@number="1"]/data/table[@schema="time-profile"]'
```

### 4.5 Causal Profiling with Coz Answers a Different Question

In concurrent programs, traditional profilers ask: *"where does the CPU spend the most time?"* Optimizing the hottest function gives **zero speedup** if it sits off the critical path.

In *Coz: Finding Code that Counts with Causal Profiling* (SOSP 2015), Charlie Curtsinger and Emery Berger inverted the question: *"if I sped up this line by X%, how much faster would the whole program run?"* [Coz](https://github.com/plasma-umass/coz) runs **virtual speedups**: when a thread hits a target line, Coz briefly pauses *all other threads*. This creates the exact timing effect of accelerating that line, and measures the real throughput or latency impact between developer-placed markers.

```cpp
#include <coz.h>

void worker_loop() {
    while (has_work()) {
        process_one_item();
        COZ_PROGRESS; // Marks one completed unit of throughput
    }
}

void handle_transaction() {
    COZ_BEGIN("transaction"); // Measures latency across a specific span
    do_work();
    COZ_END("transaction");
}
```

```bash
# Compile with debug info (-g) and run under Coz
g++ -O3 -g -fno-omit-frame-pointer -pthread app.cpp -ldl -o app
coz run --- ./app
# Open the generated profile.coz file in the Coz web viewer
```

---

## 5. Memory, Cache Hierarchy, Concurrency, and Off-CPU Analysis

Slow C++ programs are often limited not by arithmetic, but by heap allocations, cache misses, false sharing between cores, or lock waits.

### 5.1 Profile the Heap Without Paying Valgrind Overhead

#### Heaptrack (KDAB / KDE): The Open-Source Linux Standard

[Heaptrack](https://github.com/KDE/heaptrack) intercepts allocations (`malloc`, `operator new`, `calloc`, `realloc`, `free`) and records full call stacks at much lower overhead than Valgrind Massif. It highlights:

- **Peak heap usage** and the functions responsible for maximum memory consumption;
- **Temporary allocations** (allocated and freed immediately, often removable with `reserve()`, `std::string_view`, or memory arenas);
- **Memory leaks** (blocks never freed before exit);
- **Allocation size distribution** (many tiny allocations wasting alignment padding).

```bash
# Capture a run (or attach to a running PID with -p <PID>)
heaptrack ./build/my_app arg1

# Interactive graphical analysis (KDE/KDAB)
heaptrack_gui heaptrack.my_app.12345.zst

# Text summary for SSH or CI environments
heaptrack_print --print-overall-allocated --print-peaks heaptrack.my_app.12345.zst
```

#### Bytehound: Fast Multithreaded Rust Heap Profiler

[Bytehound](https://github.com/koute/bytehound) is a Linux memory profiler written in Rust for large, heavily multithreaded C++ applications. It uses a specialized fast stack unwinder, streams data over the network (ideal for embedded targets), provides a web UI, and supports **Rhai** query scripts to isolate specific leak patterns.

#### Valgrind DHAT and Massif

- **DHAT** (*Dynamic Heap Analysis Tool*): shows *who* allocates memory and **whether allocated blocks are actually read and written**, their lifetime, and wasted bytes.
- **Massif**: tracks heap usage over time (and optionally stack usage with `--stacks=yes`) to visualize gradual growth or spikes.

#### Low-Overhead Production Heap Profiling via Allocators

Two allocators dominate statistical heap sampling in production:

- **jemalloc**: set `MALLOC_CONF="prof:true,prof_prefix:jeprof.out,lg_prof_interval:30"` and inspect dumps with `jeprof --pdf ./my_app jeprof.out.*`.
- **tcmalloc / gperftools**: set `HEAPPROFILE=/tmp/heap.prof` and inspect dumps with `pprof`.

#### Integrated Memory Profiling in Tracy Profiler

Tracy plots every allocation on the same timeline as CPU zones. **Mandatory official safeguard**: protect `malloc`/`TracyAlloc` and `TracyFree`/`free` with one shared mutex (and verify your mutex does not allocate recursively). Without serialization, one thread can free a pointer and a second thread can reuse it and emit `TracyAlloc` *before* the first thread emits `TracyFree`. Tracy treats that out-of-order pair as fatal and aborts the session.

```cpp
#include <tracy/Tracy.hpp>

#include <cstdlib>
#include <mutex>

namespace {
std::mutex g_tracy_mem_mutex;
}

void* operator new(std::size_t count) {
    std::lock_guard<std::mutex> lock(g_tracy_mem_mutex);
    void* ptr = std::malloc(count);
    if (!ptr) {
        throw std::bad_alloc{};
    }
    TracyAlloc(ptr, count);
    return ptr;
}

void operator delete(void* ptr) noexcept {
    if (!ptr) {
        return;
    }
    std::lock_guard<std::mutex> lock(g_tracy_mem_mutex);
    TracyFree(ptr);
    std::free(ptr);
}

void operator delete(void* ptr, std::size_t /*size*/) noexcept {
    ::operator delete(ptr);
}
```

### 5.2 Analyze Cache Hierarchy, False Sharing, and Struct Padding

#### `perf c2c` Pinpoints False Sharing at the Cache-Line Level

`perf c2c` (*Cache-to-Cache*) uses hardware memory-latency sampling (Intel Load Latency / Precise Stores, AMD IBS, ARM SPE). It identifies cache lines bouncing between cores or sockets via **HITM** (*Hit In Modified*: one core reads a line another core just modified). It points directly to the contended variable and source line.

```bash
# Record cache-to-cache contention (duration or target command)
sudo perf c2c record -F 60000 -a -- ./build/mt_app

# CLI report sorted by local and remote HITM counts
sudo perf c2c report --stdio --coalesce tid,pid,iaddr,dso
```

```cpp
#include <atomic>
#include <new>

// Bad: both counters share one 64-byte cache line (false sharing)
struct SharedBad {
    std::atomic<std::uint64_t> producer_count{0};
    std::atomic<std::uint64_t> consumer_count{0};
};

// Good: each counter lives on its own cache line
#ifdef __cpp_lib_hardware_interference_size
constexpr std::size_t kCacheLine = std::hardware_destructive_interference_size;
#else
constexpr std::size_t kCacheLine = 64;
#endif

struct SharedGood {
    alignas(kCacheLine) std::atomic<std::uint64_t> producer_count{0};
    alignas(kCacheLine) std::atomic<std::uint64_t> consumer_count{0};
};
```

#### `perf mem`, NUMA, and Memory Bandwidth

- **`perf mem record` / `perf mem report`**: breaks down costly memory accesses across L1, L2, L3, local DRAM, and remote DRAM.
- **NUMA locality**: on multi-socket servers, `numastat` and `perf stat -e node-loads,node-load-misses` expose remote memory accesses that incur steep latency penalties.
- **Intel Advisor**: generates a *Cache-Aware Roofline* chart showing real achieved bandwidth per cache level.

#### `pahole` Removes Wasted Padding in C++ Structs

`pahole` (from the `dwarves` package) reads DWARF debug info from a binary compiled with `-g` to print byte-by-byte layout, padding holes, and cache-line crossings for every `struct` and `class`.

```cpp
// Poorly ordered struct vs reordered struct
struct PacketBad {
    bool active;      // 1 byte + 7 bytes padding
    double timestamp; // 8 bytes
    bool valid;       // 1 byte + 3 bytes padding
    int id;           // 4 bytes
}; // Total: 24 bytes (10 bytes wasted)

struct PacketGood {
    double timestamp; // 8 bytes
    int id;           // 4 bytes
    bool active;      // 1 byte
    bool valid;       // 1 byte + 2 bytes trailing padding
}; // Total: 16 bytes (-33% cache footprint)
```

```bash
# Inspect struct layouts (requires compilation with -g)
pahole -C PacketBad ./build/my_app
pahole -C PacketGood ./build/my_app
```

#### LIKWID and PAPI for Fine-Grained Bandwidth and FLOPS

In high-performance computing (HPC), [LIKWID](https://github.com/RRZE-HPC/likwid) (`likwid-perfctr`) and [PAPI](https://icl.utk.edu/papi/) complement `perf` with curated counter groups (DRAM bandwidth, vector FLOPS, cache efficiency) scoped to code regions through a C/C++ Marker API.

### 5.3 Expose Lock Contention and Off-CPU Waits

An On-CPU profiler is **blind to wait time**: a thread blocked for 500 ms on a `std::mutex`, `futex`, socket, or disk runs zero instructions and disappears from CPU flame graphs.

#### `perf lock contention` (In-Kernel BPF Aggregation)

With `-b`, `perf lock contention` uses eBPF to aggregate contention counts, total wait time, average wait (`avg_wait`), and worst wait (`wait_max`) inside the kernel by lock or call stack, without needing `CONFIG_LOCKDEP`.

```bash
# Live lock contention analysis for 10 seconds (BPF mode)
sudo perf lock contention -b -a -- sleep 10

# Group by call stack (depth 8) for a specific binary
sudo perf lock contention -b -t -s 8 -- ./build/mt_app
```

#### `perf sched` and Off-CPU Profiling with eBPF / `bpftrace`

- **`perf sched record` / `perf sched latency`**: measures run-queue wait time when too many runnable threads compete for too few cores.
- **`bpftrace`**: traces outgoing context switches to build an **Off-CPU** profile showing exactly where threads sleep.

```bash
# Trace user stacks for threads leaving the CPU (Off-CPU time)
sudo bpftrace -e '
  tracepoint:sched:sched_switch /args->prev_pid != 0/ {
      @start[args->prev_pid] = nsecs;
  }
  tracepoint:sched:sched_switch /@start[args->next_pid]/ {
      $dur = nsecs - @start[args->next_pid];
      @offcpu_ns[ustack, comm] = sum($dur);
      delete(@start[args->next_pid]);
  }
'
```

#### Visualize Mutex Contention in Tracy

Replace `std::mutex` with `TracyLockable(std::mutex, m_lock)` (or `TracyLockableN` for a custom display name) to trace lock acquisitions, waits, and hold durations directly on the Tracy timeline. *(Timed mutexes are not supported by `TracyLockable`.)*

```cpp
#include <tracy/Tracy.hpp>

#include <mutex>

class WorkQueue {
public:
    void push(int item) {
        std::lock_guard<LockableBase(std::mutex)> lock(m_mutex);
        // ... push item ...
    }

private:
    TracyLockableN(std::mutex, m_mutex, "WorkQueue::m_mutex");
};
```

---

## 6. SIMD Vectorization, GPU Profiling, and Energy Measurement

### 6.1 Verify and Measure SIMD Vectorization

Auto-vectorization often fails because of potential pointer aliasing, inner branches, non-contiguous access, or non-associative floating-point reductions. Before writing manual intrinsics (AVX2, AVX-512, NEON), ask the compiler why it vectorized or skipped each loop:

```bash
# Clang: report vectorized loops, missed loops, and detailed reasons
clang++ -O3 -march=native \
    -Rpass=loop-vectorize \
    -Rpass-missed=loop-vectorize \
    -Rpass-analysis=loop-vectorize \
    -c kernel.cpp -o kernel.o

# GCC: equivalent auto-vectorization report
g++ -O3 -march=native \
    -fopt-info-vec-all \
    -fopt-info-vec-missed \
    -c kernel.cpp -o kernel.o
```

Then confirm execution on real hardware:

- Count scalar and vector retired instructions with `perf stat` (for example on Intel: `fp_arith_inst_retired.scalar_single`, `128b_packed_single`, `256b_packed_single`, `512b_packed_single`).
- Check the loop against the **Roofline** chart in **Intel Advisor**: if the loop is memory-bound, doubling SIMD width (AVX2 to AVX-512) adds little speed.
- Validate pipeline throughput statically with **`llvm-mca`** or **`uiCA`**.

### 6.2 Profile GPUs and Heterogeneous Compute (NVIDIA, AMD, and Tracy)

On GPUs, CPU-only profiling misses the full picture. You must inspect overlap between host execution, PCIe/NVLink/xGMI transfers, and kernel launches.

| Analysis Layer | NVIDIA Ecosystem (CUDA) | AMD ROCm Ecosystem (HIP) |
| :--- | :--- | :--- |
| **Low-level API** | CUDA Runtime / Driver API | `ROCprofiler-SDK` (C++) |
| **System timeline (CPU + transfers + GPU)** | **Nsight Systems (`nsys`)** | **`rocprofv3`** / **ROCm Systems Profiler (`rocprof-sys`)** |
| **Fine-grained kernel analysis (Roofline, registers, occupancy)** | **Nsight Compute (`ncu`)** | **ROCm Compute Profiler (`rocprof-compute`)** |
| **C++ phase annotations** | **NVTX3** (`nvtx3::scoped_range`) | **ROCTX** / built-in hooks (e.g. `--kokkos-trace`) |

#### C++ Annotation with NVTX3 and `nsys` / `ncu` / `rocprofv3` Commands

```cpp
#include <nvtx3/nvtx3.hpp>

void launch_simulation_step(int step) {
    nvtx3::scoped_range range{"simulation_step"};
    // Host-to-device transfers and CUDA kernel launches...
}
```

```bash
# NVIDIA: full system timeline (CUDA + NVTX + OS runtime)
nsys profile -t cuda,nvtx,osrt -o timeline_app ./build/cuda_app

# NVIDIA: deep microarchitectural analysis and Roofline for one target kernel
ncu --set full --kernel-name regex:"my_heavy_kernel" -o kernel_report ./build/cuda_app

# AMD ROCm: unified HIP/HSA trace and statistics with rocprofv3
rocprofv3 --hip-trace --kernel-trace --stats -o rocm_report -- ./build/hip_app
```

For graphics and real-time workloads (Vulkan, OpenGL, Direct3D 12, CUDA, OpenCL), **Tracy Profiler** also records **GPU zones** aligned with the CPU timeline using hardware timestamp queries.

### 6.3 Measure Energy Consumption with RAPL

On Intel (Sandy Bridge onward) and AMD (Zen) CPUs, **RAPL** (*Running Average Power Limit*) exposes model-specific registers (MSRs) reporting energy in joules across four main domains: `energy-pkg` (whole socket: cores, caches, uncore), `energy-cores` (cores only), `energy-dram` (memory controller/DIMMs), and `energy-psys` (whole platform on newer systems).

```bash
# Quick CLI measurement with Linux perf (may need root or adjusted perf_event_paranoid)
sudo perf stat -e power/energy-pkg/,power/energy-cores/ ./build/my_app arg1

# Region-level measurement with LIKWID (ENERGY group, binary built with -DLIKWID_PERFMON)
likwid-perfctr -C 0 -g ENERGY -m ./build/my_app_likwid
```

#### C++ Examples: LIKWID Marker API and Portable PAPI Reads

```cpp
// Option A: LIKWID Marker API (compile with -DLIKWID_PERFMON -llikwid)
#include <likwid.h>

void run_with_likwid() {
    LIKWID_MARKER_INIT;
    LIKWID_MARKER_REGISTER("kernel_energy");
    LIKWID_MARKER_START("kernel_energy");
    // ... workload to measure ...
    LIKWID_MARKER_STOP("kernel_energy");
    LIKWID_MARKER_CLOSE;
}
```

```cpp
// Option B: PAPI (compile with -lpapi, requires active RAPL component)
#include <papi.h>

#include <cstdio>

int run_with_papi() {
    if (PAPI_library_init(PAPI_VER_CURRENT) != PAPI_VER_CURRENT) {
        return 1;
    }
    int event_set = PAPI_NULL;
    if (PAPI_create_eventset(&event_set) != PAPI_OK) {
        return 1;
    }
    if (PAPI_add_named_event(event_set, "rapl:::PACKAGE_ENERGY:PACKAGE 0") != PAPI_OK) {
        return 1;
    }
    long long values[1] = {0};
    PAPI_start(event_set);
    // ... workload to measure (long enough, > tens of ms) ...
    PAPI_stop(event_set, values);

    // Check exact RAPL unit in your PAPI version (commonly nanojoules)
    std::printf("Package energy: %.3f J\n", static_cast<double>(values[0]) / 1e9);
    PAPI_cleanup_eventset(event_set);
    PAPI_destroy_eventset(event_set);
    return 0;
}
```

**RAPL limits to remember**: counter update granularity is typically near **1 ms** (do not measure an isolated 10 µs call); `energy-pkg` covers the **entire socket** (including other processes and static leakage); unprivileged access is restricted on modern Linux kernels as a mitigation against *PLATYPUS* side-channel attacks.

---

## 7. Compile Time, Binary Size, and PGO/BOLT Feedback Loops

C++ performance also covers **build time** (developer velocity) and **binary size** (L1i cache and iTLB pressure).

### 7.1 Find What Slows Down C++ Compilation

| Tool / Flag | Compiler / Build | Scope | What It Reveals |
| :--- | :--- | :--- | :--- |
| **`-ftime-trace`** | Clang / LLVM | Per file (`.cpp`) | Header parsing, template instantiations, backend optimization passes |
| **[`ClangBuildAnalyzer`](https://github.com/aras-p/ClangBuildAnalyzer)** | Clang / LLVM | Whole project (aggregated) | Most expensive headers globally, slowest templates and functions |
| **`ninjatracing`** | Ninja | Global schedule | Parallelism gaps, critical-path tasks (`-e` embeds `-ftime-trace`) |
| **`-ftime-report`** | GCC | Per file (`.cpp`) | Time spent in each compiler pass |
| **`vcperf` / C++ Build Insights** | MSVC (Windows) | Whole project (ETW) | `.etl` traces viewed in WPA (templates, headers, linker) |

```bash
# Enable -ftime-trace in CMake and aggregate project-wide with ClangBuildAnalyzer
cmake -B build -G Ninja \
    -DCMAKE_CXX_COMPILER=clang++ \
    -DCMAKE_CXX_FLAGS="-ftime-trace"

ClangBuildAnalyzer --start build
cmake --build build -j
ClangBuildAnalyzer --stop build capture.bin
ClangBuildAnalyzer --analyze capture.bin > build_report.txt

# Macro visualization of Ninja parallelism (embedding Clang traces)
python3 ninjatracing -e build/.ninja_log > ninja_trace.json
# Open ninja_trace.json in https://ui.perfetto.dev
```

### 7.2 Measure Binary Size to Protect the I-Cache

Template bloat, aggressive inlining, and embedded debug data enlarge C++ binaries, increasing L1i cache and iTLB misses. **[Bloaty McBloatface](https://github.com/google/bloaty)** (Google) breaks down ELF, Mach-O, and PE binaries by section, compile unit, or symbol, and offers a **diff mode** across builds.

```bash
# Break down by sections and top 20 symbols
bloaty ./build/my_app -d sections,symbols -n 20

# Differential comparison: what grew between old_app and new_app?
bloaty ./build_new/my_app -- ./build_old/my_app -d compileunits,symbols

# Lightweight standard alternatives (binutils)
size ./build/my_app
nm --size-sort --demangle --reverse-sort ./build/my_app | head -n 20
```

### 7.3 Close the Loop with PGO, AutoFDO, and LLVM BOLT

Measured profiles can feed directly back into the compiler and linker:

1. **Instrumented PGO** (*Profile-Guided Optimization*): build once with `-fprofile-generate`, run a representative workload, then rebuild with `-fprofile-use`. The compiler improves inlining, basic-block layout, and branch layout.
2. **AutoFDO / Sample PGO**: uses real hardware LBR profiles (`perf record -e BR_INST_RETIRED.NEAR_TAKEN:pp -j any,u`) via `-fprofile-sample-use` without deploying an instrumented binary to production.
3. **[LLVM BOLT](https://github.com/llvm/llvm-project/tree/main/bolt)** (*Binary Optimization and Layout Tool*): **post-link** optimizer that reorders basic blocks and splits hot/cold code directly in the final binary. On large, template-heavy C++ binaries (compilers, databases, browsers), BOLT commonly adds **5% to 20% speedup** *on top of* `-O3` and PGO.

```bash
# Full pipeline: Instrumented PGO (Clang) + post-link LLVM BOLT
# Step 1: instrumented PGO build
clang++ -O3 -fprofile-generate=pgo_data -Wl,--emit-relocs app.cpp -o app_gen
./app_gen < representative_workload.dat
llvm-profdata merge -output=app.profdata pgo_data/*.profraw

# Step 2: PGO rebuild keeping relocations (--emit-relocs) for BOLT
clang++ -O3 -fprofile-use=app.profdata -Wl,--emit-relocs app.cpp -o app_pgo

# Step 3: collect LBR hardware profile and rewrite layout with BOLT
perf record -e cycles:u -j any,u -o perf_bolt.data -- ./app_pgo < representative_workload.dat
perf2bolt -p perf_bolt.data -o perf.fdata ./app_pgo
llvm-bolt ./app_pgo -o ./app_bolt \
    -data=perf.fdata \
    -reorder-blocks=ext-tsp \
    -reorder-functions=cdsort \
    -split-functions \
    -dyno-stats
```

*(For fleet-wide link-time layout optimization, Google also maintains **Propeller**, which applies similar block reordering during linking.)*

---

## 8. Continuous Benchmarking in CI/CD and Production Profiling

A one-off measurement prevents a regression today; automation stops regressions from returning next month.

### 8.1 Why Wall-Clock Time on Shared CI Runners Creates False Positives

Microbenchmarks timed on shared cloud runners commonly suffer **10% to 40% noise**. Root causes include noisy neighbors on the same physical host, virtualization overhead, dynamic frequency scaling (DVFS/Turbo), thermal throttling, and vCPU migrations. Comparing raw means against a static 5% threshold floods teams with false alerts until engineers ignore the job.

### 8.2 Three Reliable Architectures for C++ Continuous Benchmarking

1. **Deterministic simulation / instruction counting**: replaces noisy wall-clock time with deterministic instruction counts and simulated cache accesses. **[CodSpeed](https://github.com/CodSpeedHQ/codspeed-cpp)** (`codspeed-cpp` + Google Benchmark) keeps variance **below 1%** and posts differential flame graphs on each pull/merge request. A standalone open-source option uses **Valgrind Callgrind / Cachegrind** (`Ir` and cache simulation). Shared limit: simulation does not model real microarchitecture or multithreaded contention faithfully.
2. **Dedicated bare-metal runners + interleaved A/B runs**: allocates a physical host with isolated cores, `performance` governor, and Turbo disabled. Every PR runs candidate and baseline binaries in alternating pairs (Section 2.4), then runs `compare.py` (Mann-Whitney U test) on Google Benchmark JSON files.
3. **Time-series storage and Change Point Detection**: accepts residual noise, records every commit's score, and detects *persistent structural shifts* instead of isolated spikes. **[Apache Otava](https://github.com/apache/otava)** (Incubating, formerly MongoDB's *Hunter*) applies the **E-Divisive Means** algorithm without manual static thresholds. **[Nyrkiö](https://nyrkio.com)** productizes that lineage into a tracking platform. **[Bencher](https://bencher.dev)** offers an open-source and cloud suite accepting Google Benchmark, Catch2, and Valgrind output formats natively.

| Platform / Tool | Core Mechanism | Hosting | C++ Integration | Key Advantage |
| :--- | :--- | :--- | :--- | :--- |
| **CodSpeed** | Simulation / instruction counts (`simulation` mode) | Managed cloud (local CLI available) | `codspeed-cpp` (Google Benchmark fork) | < 1% variance, differential PR flame graphs |
| **Bencher** | Statistical thresholds on time series | Cloud or self-hosted (Docker) | Native (Google Benchmark, Catch2, Valgrind JSON) | Multi-language, easy setup |
| **Apache Otava** | **E-Divisive Means** change-point detection | Open-source (CLI / Python) | CSV, Postgres, InfluxDB, converted JSON | Zero static thresholds, built for long histories |
| **Nyrkiö** | Change-point analysis (Otava lineage) | Cloud or open-source | CI runners + JSON/CSV | Clean dashboards and automated alerts |

#### CMake Integration with `codspeed-cpp` and CI Pipelines

```cmake
# benchmarks/CMakeLists.txt (CodSpeed-compatible Google Benchmark setup)
cmake_minimum_required(VERSION 3.20)
project(my_codspeed_benchmarks LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

include(FetchContent)
FetchContent_Declare(
    google_benchmark
    GIT_REPOSITORY https://github.com/CodSpeedHQ/codspeed-cpp.git
    SOURCE_SUBDIR  google_benchmark
    GIT_TAG        main
)
set(BENCHMARK_DOWNLOAD_DEPENDENCIES ON)
FetchContent_MakeAvailable(google_benchmark)

add_executable(bench_suite bench_main.cpp)
target_link_libraries(bench_suite PRIVATE benchmark::benchmark_main)
```

```yaml
# GitLab CI example (.gitlab-ci.yml): RelWithDebInfo build + Google Benchmark JSON + CodSpeed
benchmarks:
  stage: test
  image: gcc:14
  id_tokens:
    CODSPEED_TOKEN:
      aud: codspeed.io
  before_script:
    - apt-get update && apt-get install -y --no-install-recommends cmake ninja-build curl
    - curl -fsSL https://codspeed.io/install.sh | sh
    - export PATH="$HOME/.cargo/bin:$PATH"
  script:
    - cmake -B build -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo
    - cmake --build build --config RelWithDebInfo
    - ./build/bench_suite --benchmark_format=json --benchmark_out=bench_results.json
    - codspeed run --mode simulation -- ./build/bench_suite
  artifacts:
    when: always
    paths:
      - bench_results.json
    expire_in: 30 days
```

```yaml
# GitHub Actions example (.github/workflows/benchmarks.yml)
name: C++ Benchmarks
on:
  push:
    branches: ["main"]
  pull_request:

jobs:
  codspeed:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      id-token: write
    steps:
      - uses: actions/checkout@v4
      - name: Build benchmarks
        run: |
          cmake -B build -DCMAKE_BUILD_TYPE=RelWithDebInfo
          cmake --build build --config RelWithDebInfo
      - name: Run CodSpeed benchmarks
        uses: CodSpeedHQ/action@v5
        with:
          token: ${{ secrets.CODSPEED_TOKEN }}
          run: ./build/bench_suite
          mode: simulation
```

### 8.3 Continuous Production Profiling Unifies Observability with eBPF and OTel

Lab benchmarks never match every real production data distribution. **Continuous profiling** closes that gap by sampling live servers continuously with **less than 1% CPU overhead**.

In 2025–2026, the open-source ecosystem converges on three components:

- **[OpenTelemetry Profiles](https://opentelemetry.io)**: announced in *public Alpha* as the **fourth observability signal** (alongside traces, metrics, and logs). The OTLP Profiles format maps losslessly to `pprof` and compresses wire payloads via shared string dictionaries.
- **`opentelemetry-ebpf-profiler`**: node-level agent donated by Elastic to CNCF/OpenTelemetry. Deployed as a *DaemonSet* without modifying or recompiling C++ code, it uses **eBPF** and `perf_events` to unwind native C/C++ stacks from the kernel at very low overhead.
- **Storage and visualization backends**: **[Grafana Pyroscope](https://grafana.com/oss/pyroscope/)** (native OTel ingestion and correlation with traces, metrics, and logs inside Grafana) and **[Parca](https://www.parca.dev)** (CNCF Sandbox project focused on eBPF-first simplicity).

#### Production C++ Build Requirements

To resolve readable function names and line numbers in eBPF production profilers without shipping debug symbols inside runtime containers:

1. Compile with `-fno-omit-frame-pointer -mno-omit-leaf-frame-pointer` (or `.sframe` where kernel and toolchain support it fully).
2. Link with `-Wl,--build-id`.
3. Split and archive **separate debug symbols** (`objcopy --only-keep-debug` followed by `strip --strip-debug`) into a **`debuginfod`** server or upload them to Pyroscope/Parca.

---

## 9. Global Comparison Matrix, Decision Tree, and Checklists

### 9.1 Global Tool Comparison Matrix (2026)

| Tool | Category | Primary OS | Mechanism | Typical Overhead | Determinism | CI Ready | License | Ideal Use Case |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Google Benchmark v1.9+** | Microbenchmark | Linux, macOS, Windows | Adaptive loop + PMU (`libpfm`) | Low | Medium (good if isolated) | Yes (bare-metal / CodSpeed) | Apache-2.0 | Standard C++ library / engine suite |
| **`ankerl::nanobench`** | Microbenchmark | Linux, macOS, Windows | Loop + native `perf_event_open` | Very low | Medium | Yes | MIT | Fast header-only iteration |
| **Catch2 v3** | Tests + Microbenchmark | Cross-platform | Loop + bootstrap | Low | Medium | Yes | BSL-1.0 | Projects already using Catch2 |
| **Hyperfine** | CLI macrobenchmark | Linux, macOS, Windows | Repeated CLI runs | None (black box) | Medium | Yes | Apache-2.0 / MIT | Comparing complete executables |
| **LLVM-MCA** | Static analysis | Cross-platform | LLVM CPU scheduling model | None (offline) | Total | Yes | Apache-2.0 (LLVM) | Tuning inner assembly loops |
| **uiCA** | Static analysis | Linux, Web | Parametric Intel simulation | None (offline) | Total | Yes | Open-source | Precise (< 1%) Intel Core throughput |
| **OSACA** | Static analysis | Cross-platform | Dependency-graph analysis | None (offline) | Total | Yes | AGPL-3.0 | x86-64 and ARM64 HPC kernels |
| **Linux `perf`** | CPU / Cache / Lock / Energy | Linux | PMU, PEBS, IBS, SPE, eBPF | < 1% to 5% | Low (live) | Limited | GPL-2.0 | Full low-level diagnosis |
| **KDAB Hotspot** | `perf.data` GUI | Linux | `perf` viewer | None (post-mortem) | — | No | GPL-2.0+ | Fast exploration of `perf` traces |
| **`samply`** | CPU sampling | Linux, macOS | `perf` / native -> Firefox Profiler | < 2% | Low (live) | No | Apache-2.0 / MIT | Quick developer profiling |
| **`gprofng`** | CPU sampling | Linux | Multithreaded sampling | Low | Low | Limited | GPL-3.0 | Modern replacement for `gprof` |
| **Tracy Profiler** | Hybrid CPU/GPU/Mem/Lock | Cross-platform | Instrumentation + sampling | Low (*on-demand*) | High (zones) | No (interactive) | BSD-3 | Games, real-time, complex pipelines |
| **Perfetto SDK** | App/system tracing | Cross-platform | `TRACE_EVENT` instrumentation | Low | High (traces) | No | Apache-2.0 | Correlating threads and kernel events |
| **Superluminal** | CPU sampling | Windows, consoles, Linux | Low-overhead sampling | Very low | Low | Limited (CLI) | Commercial | High-speed interactive debugging |
| **Coz** | Causal profiling | Linux | Virtual speedups | Low to medium | Statistical | No | BSD-2 | Complex concurrent programs |
| **Valgrind (Callgrind/DHAT)** | CPU/Heap simulation | Linux | Dynamic instrumentation | 20x to 50x | Total | Yes (`Ir` in CI) | GPL-2.0 | Deterministic counts and deep heap audit |
| **KDE Heaptrack** | Heap profiler | Linux | `malloc`/`new` interception | Medium | High | Limited | LGPL-2.1+ | Leaks, peaks, temporary allocations |
| **Bytehound** | Heap profiler | Linux | Interception + fast unwind | Low to medium | High | No | MIT / Apache-2.0 | Large multithreaded C++ apps |
| **Nsight / `rocprofv3`** | GPU / Heterogeneous | Linux, Windows | GPU counters and traces | Low (`nsys`) to high (`ncu`) | Medium | Limited | Proprietary / MIT (ROCm) | CUDA / HIP / Kokkos kernels |
| **CodSpeed / Otava / Bencher / Nyrkiö** | Continuous benchmarking | CI / Cloud | Simulation or time series | Low | High (CodSpeed) | **Yes** | Mixed (OSS + SaaS) | Blocking regressions on PR/MR |
| **OTel eBPF / Pyroscope / Parca** | Continuous profiling | Linux (prod) | eBPF + `perf_events` | < 1% | Statistical | No (prod) | Apache-2.0 | Fleet-wide production observability |

### 9.2 Symptom-Based Decision Tree

| Observed Symptom | Primary Hypothesis | First Tool to Run | Key Metric to Check |
| :--- | :--- | :--- | :--- |
| High **p99** latency with fast median | Queueing, Coordinated Omission, lock, allocator spike | `HdrHistogram` + **Tracy** / **Perfetto** / `perf sched` | p50/p99/p99.9 spread, run-queue latency |
| CPU at **100%** with low throughput | Poor algorithm, DRAM cache misses, or branch mispredicts | `perf stat -M Topdown_L1/L2`, then `perf record -e cycles:pp` | **IPC**, Memory Bound, Bad Speculation |
| CPU under **30%** yet task is slow | Off-CPU waits (mutex, futex, I/O, network) | `perf lock contention -b` + `bpftrace` (Off-CPU) + Tracy Locks | `avg_wait`, `wait_max`, Off-CPU time |
| Adding threads **reduces** throughput | Lock contention or cache coherency cost (USL `β` term) | `perf lock contention -b` + **`perf c2c`** | Local/remote **HITM** counts |
| Independent atomics collapse in MT | **False sharing** on the same 64-byte cache line | **`perf c2c report`** | Shared address, cache-line offset |
| Microbenchmark drops to 0 ns or looks magic | Dead-code elimination (DCE), LICM, or constant folding | Assembly view (**Compiler Explorer**) + `DoNotOptimize` / `ClobberMemory` | Actual emitted machine instructions |
| CI benchmark swings by **15%** per run | Cloud noise, turbo, layout shift, or false positive | **CodSpeed** (simulation) or bare-metal A/B + **Apache Otava** | Variance, Mann-Whitney *p-value*, change point |
| Growing RAM or unexplained spikes | Leaks, temporary allocations, excessive struct padding | **Heaptrack** / **Bytehound** / **DHAT** + **`pahole`** | Peak heap, alloc/free rate, DWARF holes |
| Numeric loop slower than expected | Blocked auto-vectorization or port saturation | `-Rpass-missed=loop-vectorize` / `-fopt-info-vec-missed` + **`llvm-mca` / `uiCA`** | Vector width, estimated IPC, port pressure |
| C++ build takes several minutes | Heavy headers, template blowup, Ninja gaps | Clang **`-ftime-trace`** + **`ClangBuildAnalyzer`** + **`ninjatracing`** | Top headers/templates, critical build path |
| Binary bloat / rising L1i misses | Duplicate templates, aggressive inlining | **`Bloaty`** (diff mode) + **PGO / LLVM BOLT** | Size by section/symbol, iTLB / L1i misses |
| Slow GPU kernel despite high GPU load | Serialized PCIe transfers, low occupancy, bandwidth cap | **`nsys`** then **`ncu`** (or **`rocprofv3`** / `rocprof-compute`) | H2D/kernel overlap, GPU Roofline |

### 9.3 Operational Reproducibility Checklist

#### 1. Build and Binary
- [ ] Compiled with realistic optimizations (`Release` or `RelWithDebInfo` at `-O2` or `-O3`, never `-O0`).
- [ ] Symbols and unwinding data kept for profiling (`-g -fno-omit-frame-pointer -mno-omit-leaf-frame-pointer -Wl,--build-id`, or `.sframe`).
- [ ] Exact compiler version, flags (`-march=...`, LTO, PGO), and standard library recorded.

#### 2. Benchmark Code Design
- [ ] Representative inputs (realistic working-set size and branch-predictability distribution).
- [ ] Outputs and local storage protected against DCE/LICM (`DoNotOptimize` on non-`const` *lvalue* + `ClobberMemory` when required).
- [ ] Setup phase excluded from timing (`BENCHMARK_ADVANCED`, Google Benchmark setup outside the loop).
- [ ] Timings collected with `std::chrono::steady_clock` (or serialized `LFENCE`/`RDTSCP` with `invariant_tsc` caveats understood), free from Coordinated Omission (`HdrHistogram`).

#### 3. Host and OS Control
- [ ] CPU governor locked to `performance` and Turbo Boost disabled for fine-grained runs.
- [ ] Process pinned to one isolated physical core (`taskset`) and bound to local NUMA memory (`numactl`).
- [ ] ASLR policy explicitly controlled (`setarch -R` for repeatability, or enabled across many runs to measure layout sensitivity).
- [ ] Sufficient warmup executed and background noise (browsers, containers, indexers) removed.

#### 4. Statistical Analysis
- [ ] Candidate and baseline run in interleaved A/B pairs.
- [ ] Multiple independent process executions recorded (not only inner loop iterations), following Kalibera and Jones.
- [ ] Median, IQR/percentiles, and confidence interval reported (never the mean alone).
- [ ] Comparisons backed by a non-parametric test (Mann-Whitney U) and effect size (Cliff's delta or `A12`).

#### 5. Traceability and CI/CD
- [ ] JSON/CSV/trace artifacts archived with Git commit SHA, CPU model, kernel version, and date.
- [ ] Regressions guarded by deterministic simulation (CodSpeed / Valgrind `Ir`) or change-point detection (Otava / Bencher / Nyrkiö).
- [ ] Micro wins confirmed on a realistic macro benchmark before merge.

### 9.4 Conclusion

Reliable C++ performance measurement replaces intuition with a connected toolchain. No single tool answers every question. Deterministic simulation keeps pull requests free from false positives. Microbenchmarks with compiler barriers and non-parametric statistics validate algorithms. Static analyzers (`llvm-mca`, `uiCA`, `pahole`) explain silicon limits before execution. Hardware and hybrid profilers (`perf`, SFrame, `perf c2c`, Tracy, Heaptrack, `nsys`/`rocprofv3`) locate true bottlenecks across CPU, memory, concurrency, and energy. Finally, **OpenTelemetry Profiles** over eBPF anchors every decision in real production traffic. Together, these layers turn performance from guesswork into reproducible engineering.

---

## 10. Academic Papers, Books, and Official Documentation

### Foundational Academic Papers

1. **Todd Mytkowicz, Amer Diwan, Matthias Hauswirth & Peter F. Sweeney**, *Producing Wrong Data Without Doing Anything Obviously Wrong!*, ASPLOS 2009.
2. **Samuel Williams, Andrew Waterman & David Patterson**, *Roofline: An Insightful Visual Performance Model for Multicore Architectures*, Communications of the ACM, vol. 52, no. 4, 2009.
3. **Charlie Curtsinger & Emery D. Berger**, *STABILIZER: Statistically Sound Performance Evaluation*, ASPLOS 2013.
4. **Tomáš Kalibera & Richard Jones**, *Rigorous Benchmarking in Reasonable Time*, ISMM 2013.
5. **Ahmad Yasin**, *A Top-Down Method for Performance Analysis and Counters Architecture*, ISPASS 2014.
6. **Charlie Curtsinger & Emery D. Berger**, *Coz: Finding Code that Counts with Causal Profiling*, SOSP 2015.
7. **Andreas Abel & Jan Reineke**, *uiCA: Accurate Throughput Prediction of Basic Blocks on Recent Intel Microarchitectures*, ICS 2022.

### Reference Books and Technical Guides

- **Brendan Gregg**, *Systems Performance: Enterprise and the Cloud* (2nd ed., Addison-Wesley, 2020).
- **Denis Bakhvalov**, *Performance Analysis and Tuning on Modern CPUs* (2nd ed., 2024).
- **Fedor G. Pikus**, *The Art of Writing Efficient Programs* (Packt, 2021).
- **Agner Fog**, *Software Optimization Resources* — [https://www.agner.org/optimize/](https://www.agner.org/optimize/).
- **Gil Tene**, *How NOT to Measure Latency* (Coordinated Omission and HdrHistogram).
- **Intel Corporation**, *How to Benchmark Code Execution Times on Intel IA-32 and IA-64 Instruction Set Architectures* (technical note).

### Official Documentation and Repositories

- **Microbenchmarking and Static Analysis**:
  - Google Benchmark: [https://github.com/google/benchmark](https://github.com/google/benchmark)
  - `ankerl::nanobench`: [https://github.com/martinus/nanobench](https://github.com/martinus/nanobench)
  - Catch2: [https://github.com/catchorg/Catch2](https://github.com/catchorg/Catch2)
  - Quick-Bench: [https://quick-bench.com](https://quick-bench.com)
  - Compiler Explorer: [https://godbolt.org](https://godbolt.org)
  - Hyperfine: [https://github.com/sharkdp/hyperfine](https://github.com/sharkdp/hyperfine)
  - LLVM-MCA: [https://llvm.org/docs/CommandGuide/llvm-mca.html](https://llvm.org/docs/CommandGuide/llvm-mca.html)
  - uiCA: [https://uica.uops.info](https://uica.uops.info)
  - OSACA: [https://github.com/RRZE-HPC/OSACA](https://github.com/RRZE-HPC/OSACA)
- **CPU, Hybrid, Memory, and Latency Profiling**:
  - Tracy Profiler: [https://github.com/wolfpld/tracy](https://github.com/wolfpld/tracy)
  - Perfetto: [https://perfetto.dev](https://perfetto.dev)
  - KDAB Hotspot: [https://github.com/KDAB/hotspot](https://github.com/KDAB/hotspot)
  - `samply`: [https://github.com/mstange/samply](https://github.com/mstange/samply)
  - FlameGraph (Brendan Gregg): [https://github.com/brendangregg/FlameGraph](https://github.com/brendangregg/FlameGraph)
  - `pmu-tools` (`toplev`): [https://github.com/andikleen/pmu-tools](https://github.com/andikleen/pmu-tools)
  - Coz: [https://github.com/plasma-umass/coz](https://github.com/plasma-umass/coz)
  - KDE Heaptrack: [https://github.com/KDE/heaptrack](https://github.com/KDE/heaptrack)
  - Bytehound: [https://github.com/koute/bytehound](https://github.com/koute/bytehound)
  - `HdrHistogram_c`: [https://github.com/HdrHistogram/HdrHistogram_c](https://github.com/HdrHistogram/HdrHistogram_c)
  - LIKWID: [https://github.com/RRZE-HPC/likwid](https://github.com/RRZE-HPC/likwid)
  - PAPI: [https://icl.utk.edu/papi/](https://icl.utk.edu/papi/)
- **Compile Time, Binary Size, and Post-Link Optimization**:
  - Bloaty McBloatface: [https://github.com/google/bloaty](https://github.com/google/bloaty)
  - ClangBuildAnalyzer: [https://github.com/aras-p/ClangBuildAnalyzer](https://github.com/aras-p/ClangBuildAnalyzer)
  - LLVM BOLT: [https://github.com/llvm/llvm-project/tree/main/bolt](https://github.com/llvm/llvm-project/tree/main/bolt)
- **Continuous Benchmarking (CI) and Continuous Production Profiling**:
  - CodSpeed C++: [https://github.com/CodSpeedHQ/codspeed-cpp](https://github.com/CodSpeedHQ/codspeed-cpp)
  - Bencher: [https://bencher.dev](https://bencher.dev)
  - Apache Otava: [https://github.com/apache/otava](https://github.com/apache/otava)
  - Nyrkiö: [https://nyrkio.com](https://nyrkio.com)
  - OpenTelemetry: [https://opentelemetry.io](https://opentelemetry.io)
  - Grafana Pyroscope: [https://grafana.com/oss/pyroscope/](https://grafana.com/oss/pyroscope/)
  - Parca: [https://www.parca.dev](https://www.parca.dev)
