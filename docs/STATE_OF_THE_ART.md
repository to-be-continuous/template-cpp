# C++ State of the Art (2025–2026) — Design of the `template-cpp` Copier Template

> **Purpose**: Technical reference (2025–2026) for the design of `template-cpp`. This strict, inheritable Copier template builds on `template-base` and supports child templates such as `template-qt-cpp`, `template-grpc-cpp`, or `template-embedded-cpp`. It targets AI-assisted software engineering (*Harness Engineering*) and Nix reproducibility.
>
> **Scope**: C++20, C++23, and C++26 applications and libraries on Linux (GCC 14–16 and Clang/LLVM 19–22 toolchains). Each tool entry states clearly whether the tool is *reproducible open-source CLI (Nixpkgs / standard builds)* or *commercial, enterprise, or academic research*.

---

## 1. Executive Summary

In 2025–2026, the C++ ecosystem goes through its largest shift since C++11. Government memory safety guidance (CISA/FBI), software supply chain rules (SBOM, CRA), and AI coding agents drive this change. C++ quality no longer depends only on developer discipline. It now depends on a layered toolchain: **strict compiler + hardened standard library + multi-engine static analysis + dynamic sanitizers + continuous fuzzing + executable policy**.

### Maturity by Discipline in 2026

| Discipline | Maturity Level | Reference Open-Source Base (2026) | Main Watchpoint |
| :--- | :--- | :--- | :--- |
| **Build, reproducibility & formatting** | **High** | CMake 3.31/4.x + `CMakePresets.json` + Ninja + Nix (`flake-parts`) + `clang-format` + `gersemi` | Nix `cc-wrapper` trap (`fortify` forces `-O2` in Debug/ASan); C++20 module support is still uneven |
| **Compilers & semantic linting** | **High** | Clang 20–22 / GCC 14–16 + `clang-tidy` (`misc-include-cleaner`, `cppcoreguidelines-*`, `bugprone-*`, `cert-*`) | High `clang-tidy` CPU cost on large repos; strictly needs an up-to-date `compile_commands.json` |
| **Advanced static analysis & ABI** | **Medium to High** | `cppcheck` 2.16–2.23 (native SARIF) + `CodeChecker` (CSA) + `lizard` + `libabigail` (`abidiff`) | GCC `-fanalyzer` for C++ only started in GCC 16; large gap with commercial tools on MISRA |
| **Hardening, SAST, Secrets & Supply Chain** | **Mixed** | OpenSSF flags + `_GLIBCXX_ASSERTIONS` / `_LIBCPP_HARDENING_MODE` + `checksec` + `conftest` + `betterleaks` + `Trivy`/`Syft` | Weak OSS C++ SAST (`Semgrep` CE is limited); C++ SBOM misses static or vendored libs outside Conan/vcpkg/Nix |
| **Dynamic analysis, tests & coverage** | **Very High** | `ASan` + `UBSan` + `LSan` + `TSan` + `GoogleTest`/`Catch2 v3` + `gcovr` 8 / `llvm-cov` (MC/DC) | `MSan` needs the full dependency stack and `libc++` instrumented (very costly in Nix) |
| **Fuzzing, PBT & mutation testing** | **High (fuzzing) / Medium (mutation)** | `libFuzzer` + Google `FuzzTest` + `AFL++`; `Mull` (LLVM 16–23) | `FuzzTest` and `Mull` are not standard standalone Nixpkgs packages; `dextool` and `RapidCheck` slowed down |
| **Formal verification, contracts & Safe C++** | **Emerging / Specialized** | `CBMC`, `ESBMC`, `KLEE`; C++26 Contracts (P2900); WG21 Profiles | Initial C++26 DIS ballot failed in late 2026; WG21 rejected Safe C++ (Circle/P3390); `CBMC`/`ESBMC` struggle on heavy STL |
| **Harness Engineering for AI agents** | **Maturing** | Silent-on-success gates (`verify.d/`), `compile_commands.json`, inherited `CMakePresets`, `.agents/stack-cpp.md` rules | LLMs easily produce silent UB or dangling views without compiler and ASan/UBSan guardrails |

### Major Shifts in 2025–2026

1. **C++23 is now the production baseline**: Clang 20–22 (released from March 2025 to February 2026) and GCC 14–16 give mature `-std=c++23` support. Key features include `std::expected`, `std::print`, `std::mdspan`, deducing `this`, and completed `std::ranges`. For `template-cpp`, **C++23** is the pragmatic default in 2026. It keeps C++20 as an option for constrained ecosystems and experimental C++26 as an opt-in.
2. **Turbulence around C++26 (P2900 Contracts, Profiles, and reflection)**: C++26 adds major features: compile-time reflection, `std::execution`, P2900 contracts, and standard STL hardening (P3471). In late 2026, the first ISO *Draft International Standard* (DIS) ballot for C++26 failed because of deep disagreements over P2900 contract maturity. At the WG21 meeting in Búzios (November 2026), the committee kept contracts and added `pre<enforced>(p)` to enforce critical preconditions, then restarted the ballot. At the same time, WG21 rejected the *Safe C++* dialect (Sean Baxter / Circle, P3390) and selected **C++ Safety Profiles**, which are still under specification.
3. **Hardened standard library is ready for production today**: You do not need to wait for C++26. STL hardening turns out-of-bounds access (`std::vector::operator[]`, `std::span`, `std::string_view`, empty `std::optional`) into controlled *fail-fast* stops. Measured production overhead is about **0.3%** (Google reports on `libc++` and `libstdc++` deployments). The macros `-D_GLIBCXX_ASSERTIONS` (GCC/`libstdc++`) and `-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_EXTENSIVE` (or `_FAST`, Clang/`libc++`) keep the ABI intact and give an immediate safety gain.
4. **C++20 modules compile, but the ecosystem is still uneven**: CMake (3.28 to 4.x) natively supports `FILE_SET TYPE CXX_MODULES` with Ninja, Clang 17–22 (`clang-scan-deps`, experimental `-fmodules-driver`), and GCC 14–16. Third-party interop, binary distribution, static analyzers (`cppcheck`, `IWYU`, some `clang-tidy` passes), and caches (`sccache`/`ccache`) still lag behind. `template-cpp` must **keep standard headers by default** while preparing the CMake 4 layout for a clean module opt-in.
5. **Convergence on SARIF and lifetime diagnostics**: GCC 15 deprecated its legacy JSON format. GCC 16 standardizes machine diagnostics on **SARIF 2.1.0** (with `sarif-replay`). `cppcheck` supports `--output-format=sarif` natively since version 2.16. `clang-tidy` adds native `--experimental-sarif-export`. Clang also improves intra-procedural `-Wlifetime-safety` analysis to detect dangling references statically through `[[clang::lifetimebound]]`, `gsl::Owner`, and `gsl::Pointer`.

---

## 2. Detailed Taxonomy (8 Categories)

### Category 1 — Build Systems, Dependency Management, Nix Reproducibility, and Formatting

#### Build Systems

- **CMake 3.31 / 4.x + Ninja + `CMakePresets.json`** *(Open-source CLI — Nixpkgs: `cmake`, `ninja`)*: Industry standard. **CMake 4.0** removes compatibility layers older than 3.5 and clarifies the C++20 module dependency graph (`FILE_SET TYPE CXX_MODULES`). `CMakePresets.json` schemas split configuration across files with `"include"` and `"inherits"`. Use version 6 for broad IDE/CI compatibility, or up to version 12 in CMake 4.4 (`--presets-file` and stable `${fileDir}` resolution). Setting `CMAKE_EXPORT_COMPILE_COMMANDS=ON` with **Ninja** creates `compile_commands.json`. `clangd`, `clang-tidy`, `cppcheck`, `CodeChecker`, `IWYU`, and AI agents all need this file.
- **Meson** *(Open-source CLI — Nixpkgs: `meson`, `ninja`)*: Readable, non-Turing-complete, fast build system. It has strong `pkg-config` support, builds `compile_commands.json` by default, and includes sanitizer options (`-Db_sanitize=address,undefined`). It is less universal than CMake for child ecosystems such as Qt or complex gRPC/Protobuf builds.
- **Bazel** *(Open-source CLI — Nixpkgs: `bazel`)*: Standard choice for very large polyglot monorepos with hermetic builds and remote caches (used by Abseil, GoogleTest, and FuzzTest). Adoption cost is high for a light Copier template. Generating `compile_commands.json` needs third-party tools (`hedron_compile_commands` or `refresh_compile_commands`).

#### Dependency Management: Conan 2, vcpkg vs Native Nixpkgs

- **Native Nixpkgs (`flake-parts` + `pkg-config` / CMake hooks)** *(Open-source CLI — Nixpkgs)*: In a Nix-driven workspace (`template-base`), Nixpkgs supplies compilers and libraries (`fmt`, `nlohmann_json`, `abseil-cpp`, `gtest`, `catch2_3`, `grpc`, `qt6`). It resolves full dependency graphs with no network access during compilation.
  - **Critical Nixpkgs `cc-wrapper` trap**: By default, the Nix compiler wrapper turns on hardening flags (`fortify`, `stackprotector`, and others). Specifically, `fortify` injects `-D_FORTIFY_SOURCE=2/3` and **silently forces `-O2`**. This breaks `-DCMAKE_BUILD_TYPE=Debug` (`-O0`) and can disrupt `ASan`/`UBSan`. **Mandatory fix**: in `devShell` (development, Debug, Sanitizers), set `hardeningDisable = [ "fortify" ];` explicitly (or `NIX_HARDENING_ENABLE = "";` if CMake controls all flags per preset). CMake presets then control optimization and hardening directly. Keep full hardening active in production packaging derivations (`packages.default`).
- **Conan 2** *(Open-source CLI — Nixpkgs: `conan`)*: Cross-platform standard outside Nix. The v2 design (`CMakeDeps`, `CMakeToolchain`, `conan.lock`) locks binary dependency graphs strictly and helps produce accurate SBOMs.
- **vcpkg (Manifest mode `vcpkg.json`)** *(Open-source CLI — Nixpkgs: `vcpkg`)*: Integrates well with CMake (`CMAKE_TOOLCHAIN_FILE`) and Windows/MSVC/Linux workflows. It fits less well in hermetic Nix builds because it downloads sources and ports during configuration.
- **Recommended strategy for `template-cpp`**: Use **native Nixpkgs by default** for full local and CI reproducibility. Use standard `find_package(... REQUIRED)` calls in `CMakeLists.txt` with no hardcoded paths. A downstream project can then switch to or combine with Conan 2 or vcpkg through a CMake toolchain file without rewriting the build.

#### Formatting, Build Cache, and Reproducible Builds

- **`clang-format`** *(Open-source CLI — Nixpkgs: `clang-tools`)*: Universal formatter for C/C++ (`.cpp`, `.hpp`, `.h`, `.cppm`). `treefmt-nix` integrates it natively through `programs.clang-format.enable = true`.
- **`gersemi` vs `cmake-format`**:
  - **`gersemi`** *(Open-source CLI, Python — Nixpkgs: `gersemi`)*: Actively maintained, inspired by `black`, opinionated, and supports modern CMake syntax (`block()`, `FILE_SET`). **Recommended choice** for `template-cpp`. Note: `treefmt-nix` exposes `programs.cmake-format` natively, so configure `gersemi` cleanly in `treefmt-nix` with a declarative `settings.formatter.gersemi` block.
  - **`cmake-format`** (`cheshirekow/cmake_format`, Nixpkgs: `cmake-format`): Mostly unmaintained for several years. It fails on or misformats modern CMake constructs. **Do not use** for new projects.
  - **`cmakefmt`** *(emerging, Rust)*: Fast alternative compatible with older `cmake-format` configs, still early in Nixpkgs.
- **`treefmt-nix`** *(Open-source — Flake input `numtide/treefmt-nix`)*: Runs `clang-format`, `gersemi`, and inherited `template-base` formatters (Nix, Markdown, YAML, Shell) behind one command (`nix fmt`) and one CI check (`nix flake check`).
- **Compilation cache (`ccache` / `sccache`)** *(Open-source CLI — Nixpkgs: `ccache`, `sccache`)*: Activate through `CMAKE_CXX_COMPILER_LAUNCHER`. `ccache` works best locally (fast disk cache, mature C/C++ support). `sccache` (Mozilla, Rust) fits CI best with remote backends (S3, GCS, Redis, GitHub Actions Cache).
- **Reproducible builds**: Add `-ffile-prefix-map=${CMAKE_SOURCE_DIR}=.` to remove absolute paths from binaries and DWARF symbols. Respect `SOURCE_DATE_EPOCH`, and do not use `__DATE__` or `__TIME__` macros (catch them with `-Werror=date-time`).

---

### Category 2 — Compilers, Strict Flags, and Semantic Linting

#### Compilers and Strict Warning Flags

In 2026, dual validation with **GCC (14–16)** and **Clang (20–22)** is still a low-cost quality multiplier. Each compiler catches bug classes that the other misses.

- **Shared GCC + Clang baseline (project-only `INTERFACE` target; never propagate to `SYSTEM` third-party headers)**:
  `-Wall -Wextra -Wpedantic -Wshadow -Wnon-virtual-dtor -Wold-style-cast -Wcast-align -Wunused -Woverloaded-virtual -Wconversion -Wsign-conversion -Wnull-dereference -Wdouble-promotion -Wformat=2 -Wimplicit-fallthrough -Werror=return-type -Werror=date-time` (add `-Werror` in CI/lint presets; allow turning it off locally during prototyping).
- **GCC additions**: `-Wmisleading-indentation -Wduplicated-cond -Wduplicated-branches -Wlogical-op -Wuseless-cast -Wsuggest-override`.
- **Clang additions (20–22)**: `-Wlifetime-safety` (or granular groups `-Wdangling`, `-Wdangling-gsl` based on the exact Clang version in Nixpkgs). These flags statically detect returned stack addresses and dangling references marked with `[[clang::lifetimebound]]`, `gsl::Owner`, and `gsl::Pointer`.
- **Native SARIF diagnostics**:
  - GCC 15/16: `-fdiagnostics-add-output=sarif` (or `-fdiagnostics-format=sarif-file` on GCC 14/15). GCC 16 removed the legacy JSON format.
  - Clang: `-fdiagnostics-format=sarif` (still evolving across LLVM releases).

#### Semantic Linting: `clang-tidy`, IWYU, and `cpplint`

- **`clang-tidy`** *(Open-source CLI — Nixpkgs: `clang-tools`)*: Core pillar of modern C++ linting. It analyzes the full AST through `compile_commands.json`, supports automatic fixes (`--fix`), and enforces `WarningsAsErrors` in CI gates.
  - **Key check groups to activate selectively**:
    - `bugprone-*`: subtle bugs (`use-after-move`, `unchecked-optional-access`, `narrowing-conversions`, `dangling-handle`, `suspicious-stringview-data-usage`).
    - `cppcoreguidelines-*`: practical C++ Core Guidelines checks (RAII ownership, no C-style casts, explicit initialization).
    - `cert-*`: SEI CERT C++ safety and security rules.
    - `clang-analyzer-*`: direct bridge to the Clang Static Analyzer symbolic engine (omit overly slow passes).
    - `modernize-*`: C++20/23 idioms (`use-override`, `use-nullptr`, `use-nodiscard`, `use-emplace`, `pass-by-value`). Disable opinionated style rules such as `modernize-use-trailing-return-type`.
    - `performance-*`: unnecessary copies, missing `const` references, and missed moves.
    - `concurrency-*`: non-thread-safe synchronization primitives.
    - `misc-*`: includes **`misc-include-cleaner`** (shares the `clang-include-cleaner` engine with `clangd`, mature in Clang 19–22). It finds unused or transitive `#include` lines without a separate build pass.
  - **SARIF**: Recent LLVM releases added native `--experimental-sarif-export=<file>`. On older LLVM versions in a stable Nix channel, use the Rust converter `clang-tidy-sarif` or `CodeChecker` for reliable SARIF 2.1.0 output.
- **`include-what-you-use` (IWYU)** *(Open-source CLI — Nixpkgs: `include-what-you-use`)*: Actively maintained in lockstep with each major Clang release (IWYU 0.26 for Clang 22 in March 2026; IWYU 0.27 for Clang 23 in October 2026). It beats `misc-include-cleaner` in two areas: `.imp` mapping files for complex third-party libraries (Qt, Boost) and automatic forward-declaration rewrites through `fix_includes.py`. It is heavier in CI because it needs its own compiler pass. **Verdict**: use `misc-include-cleaner` by default in `template-cpp`. Reserve IWYU for heavy child templates (`template-qt-cpp`) or compile-time hygiene audits.
- **`cpplint`** *(Open-source CLI — Nixpkgs: `cpplint`)*: Legacy regex-based linter from the Google Style Guide. It does not parse the AST, preprocessor, or types. `clang-format` and `clang-tidy` replace it completely. **Verdict: do not include** in `template-cpp`.

---

### Category 3 — Advanced Static Analysis, Bug Detection, and Metrics

#### Open-Source CLI Tools

- **`cppcheck` (2.16–2.23)** *(Open-source CLI, GPLv3 — Nixpkgs: `cppcheck`)*: Static analyzer complementary to Clang, built on its own *ValueFlow* symbolic engine. Very active in 2025–2026 (up to 2.23 in late 2026 with PCRE2 migration).
  - **Key strengths**: Reads `--project=build/<preset>/compile_commands.json` directly and outputs **native SARIF** since 2.16 (`--output-format=sarif`). It needs no specific compiler and finds value-flow defects that Clang misses.
  - **Limits**: Less accurate than Clang on advanced C++20/23 templates. Full MISRA C++ coverage needs the commercial *Cppcheck Premium* edition. On Nixpkgs, pass `--suppress=*:${NIX_STORE}/*` or `--suppress=missingIncludeSystem` to prevent noise from Nix store headers.
- **Clang Static Analyzer (CSA) & `CodeChecker` (Ericsson)** *(Open-source CLI, Apache 2.0 — Nixpkgs: `clang-tools`, `codechecker`)*:
  - CSA runs *path-sensitive* symbolic execution, including *Cross-Translation Unit* (CTU) analysis.
  - **`CodeChecker`** is a strong replacement for `scan-build`. One CLI runs CSA, `clang-tidy`, `cppcheck`, GCC analyzer, and Infer. It handles incremental analysis, suppression baselines, PR diffs, and **SARIF** export/import (`CodeChecker parse -e sarif` and SARIF ingestion). **Strong choice** for the deep analysis layer (`--security` gate or extended CI).
- **GCC `-fanalyzer`** *(Open-source CLI — Nixpkgs: `gcc`)*:
  - **Critical 2025–2026 status**: In **GCC 14 and GCC 15**, `-fanalyzer` is officially **limited to C**. GNU docs state clearly that C++ results are not reliable. **GCC 16** adds initial C++ support (rewritten supergraph and exception-path tracking), but it is still young compared to CSA. **Verdict**: never use it as the main C++ analyzer on GCC 14/15. Activate it only in advisory/opt-in mode on GCC 16+.
- **Facebook `Infer`** *(Open-source CLI, MIT — Not in standard Nixpkgs)*: Inter-procedural analyzer based on separation logic (null dereferences, leaks, *data races*). It supports C/C++ through Clang interception and integrates with `CodeChecker`. Reproducible deployment under Nix is complex (OCaml and specific Clang dependencies). **Verdict**: optional/advanced tool outside the core stack.

#### Commercial and Enterprise Tools (Comparison Reference)

- **`SonarQube` (CFamily)** *(Commercial — Developer / Enterprise Edition)*: Common trap: **SonarQube Community Edition does not support C/C++**. Paid editions (Developer/Enterprise) give a strong CFamily analyzer, SARIF export/import, and up to 100% coverage of the 179 MISRA C++:2023 rules.
- **`PVS-Studio`** *(Commercial; free license available for qualifying OSS projects)*: Known for a low false-positive rate on subtle C++ logic bugs, MISRA/CERT support, and SARIF export through `plog-converter`.
- **`Coverity` (Black Duck, formerly Synopsys)** *(Commercial; free Coverity Scan for public OSS projects)*: Large-scale inter-procedural industry reference with native MISRA C++:2023 support and SARIF export.

#### Complexity Metrics and ABI Compatibility

- **`lizard`** *(Open-source CLI, MIT — Nixpkgs: `python3Packages.lizard`)*: Measures cyclomatic complexity (CCN), function length (NLOC), and parameter count with no preprocessor or headers needed. Ideal as a light anti-bloat guardrail for AI agents (`lizard -C 15 -L 80 -a 6 src/`).
- **`libabigail` (`abidw` + `abidiff`)** *(Open-source CLI, Apache 2.0/LLVM — Nixpkgs: `libabigail`)*: Essential when `project_type == library`. `abidw` captures the DWARF binary signature of a `.so` into a version-controlled ABIXML file. `abidiff` compares the new library against the baseline and exits non-zero on ABI breaks (changed vtable, reordered fields, broken mangling).

---

### Category 4 — SAST Security, Binary & STL Hardening, Policy-as-Code, Secrets, and Supply Chain

#### Compiler, Linker, and STL Hardening (OpenSSF Guide 2025–2026)

The OpenSSF *Compiler Options Hardening Guide for C and C++* sets the production baseline:

1. **Standard library hardening (ABI-compatible, < 1% overhead)**:
   - **GCC / `libstdc++`**: `-D_GLIBCXX_ASSERTIONS`. Checks bounds on `std::vector`, `std::string`, `std::span`, and `std::array`, plus `std::optional` dereference. Unlike `-D_GLIBCXX_DEBUG`, it keeps the ABI unchanged.
   - **Clang / `libc++`**: `-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_EXTENSIVE` (or `_LIBCPP_HARDENING_MODE_FAST` for ultra-low-latency workloads; keep `_DEBUG` for tests only because it changes the ABI).
2. **Compiler and linker mitigations (`release-hardened` profiles)**:
   - `-D_FORTIFY_SOURCE=3` (with `-O2` or `-O3`; put `-U_FORTIFY_SOURCE` first to prevent redefinition warnings).
   - `-fstack-protector-strong` and `-fstack-clash-protection`.
   - `-ftrivial-auto-var-init=zero` (stops exploitable reads of uninitialized stack variables).
   - `-fstrict-flex-arrays=3` (makes object size checks accurate for `_FORTIFY_SOURCE`).
   - `-fcf-protection=full` (x86_64 Intel CET) or `-mbranch-protection=standard` (AArch64 PAC/BTI).
   - `-fPIE` at compile time plus `-pie -Wl,-z,relro,-z,now,-z,noexecstack` at link time (binary ASLR, Full RELRO, non-executable stack).
   - **GCC 14+ umbrella flag**: `-fhardened` activates a similar bundle in one flag on GCC. For multi-compiler builds (GCC + Clang), keep explicit flags in `cmake/Hardening.cmake` for transparent and verifiable parity.
3. **Control Flow Integrity (`-fsanitize=cfi`)**: On Clang with `-flto=thin` (or `-flto`) and `-fvisibility=hidden`, it protects against indirect-call and vtable hijacking. Useful as an optional `release-cfi` preset for network-facing services (such as `template-grpc-cpp`).
4. **Automated binary verification (`checksec`)** *(Open-source CLI, BSD-3 — Nixpkgs: `checksec`)*: Inspects output ELF binaries (`checksec --file=<bin> --format=json`). It proves that Full RELRO, Canary, NX, PIE, and Fortify exist in the final artifact and were not dropped by a build error.

#### SAST, Policy-as-Code, Secrets, and Supply Chain

- **`Semgrep`** *(Open-source CE LGPL / Commercial Pro — Nixpkgs: `semgrep`)*: **Critical C++ note**: the OSS engine (CE) is limited and experimental for C++. It only runs intra-file checks and misses complex macros and cross-file taint tracking (reserved for paid *Semgrep Pro Engine*). Use it in `template-cpp` for fast syntax rules (banning `strcpy`/`sprintf`, `system()`, `rand()`, forbidden keywords). Do not use it as the only C++ SAST tool.
- **`CodeQL`** *(Free for OSS & research; commercial GHAS license for proprietary code — GitHub CLI / Nix overlay)*: Gold-standard C++ SAST built on an AST, dataflow, and taint relational database (memory CWEs, injections, integer bugs). Native SARIF output. Run it in GitHub/GitLab CI workflows instead of the fast local agent loop.
- **`OPA / Conftest`** *(Open-source CLI, Apache 2.0 — Nixpkgs: `conftest`, `open-policy-agent`)*: Lets you write Rego guardrails on project JSON and YAML artifacts:
  - check that hardening flags exist in `checksec --format=json` and `compile_commands.json`;
  - stop an AI agent from weakening `.clang-tidy` (such as removing `WarningsAsErrors`) or `CMakePresets.json`;
  - check allowed licenses in the generated CycloneDX SBOM.
- **`betterleaks`** *(Open-source CLI — Nixpkgs: `betterleaks`)*: Active successor to `gitleaks` (now feature-frozen), developed by Zach Rice with Aikido Security. It adds BPE token-efficiency filtering to cut false positives compared to Shannon entropy, optional active secret validation, and compatibility with `gitleaks.toml`. It outputs JSON/JSONL for CI (SARIF through an action or converter).
- **`Trivy` & `Syft`** *(Open-source CLI, Apache 2.0 — Nixpkgs: `trivy`, `syft`)*:
  - `Trivy` scans vulnerabilities (CVEs) and misconfigurations and builds CycloneDX/SPDX SBOMs (native SARIF output).
  - `Syft` excels at deep SBOM inventory.
  - **Major C++ blind spot**: Unlike Rust (`Cargo.lock`) or Go (`go.sum`), statically linked C++ binaries and *header-only* or vendored libraries mostly escape binary scans by `Trivy` and `Syft`. Accurate SBOMs need locked manifests (`conan.lock`, `vcpkg.json`) or Nix derivation graph extraction (Nix store closure).

---

### Category 5 — Dynamic Analysis, Sanitizers, Unit Tests, Mocking, and Coverage

#### Sanitizers and Dynamic Analysis

| Tool | Compiler | Bug Classes Detected | Typical Overhead | Combinability & Constraints |
| :--- | :--- | :--- | :--- | :--- |
| **ASan + LSan** (`-fsanitize=address,leak`) | GCC, Clang | Stack/heap/global overflows, *use-after-free*, *use-after-return*, memory leaks | ~2x CPU, ~2–3x RAM | Compatible with UBSan. Disable `fortify` in Nix (`devShell`). |
| **UBSan** (`-fsanitize=undefined`) | GCC, Clang | Signed integer overflow, invalid shifts, null pointer, bad alignment, `vptr` | ~1.2–1.5x CPU | Always add `-fno-sanitize-recover=all` in CI to fail immediately. |
| **TSan** (`-fsanitize=thread`) | GCC, Clang | *Data races*, potential deadlocks (lock order) | ~5–15x CPU, ~5–10x RAM | **Mutually exclusive** with ASan and MSan. Needs a dedicated CMake preset (`tsan`). |
| **MSan** (`-fsanitize=memory`) | **Clang only** | Uninitialized memory reads (with `-fsanitize-memory-track-origins=2`) | ~3x CPU, ~2x RAM | **Mutually exclusive** with ASan/TSan. Needs **all** dependencies and `libc++`/`libc++abi` built with MSan (high cost on Nixpkgs). |
| **Valgrind** (`memcheck`, `helgrind`) | Independent (ELF binary) | Memory errors and leaks without rebuilding | ~10–30x CPU | Available in Nixpkgs (`valgrind`). Useful fallback when a third-party dependency cannot be rebuilt with ASan/MSan. |

#### Comparison of Unit Testing and Mocking Frameworks

| Framework | Nixpkgs | Compile Time | CMake/CTest Discovery | Built-in Mocking | Fuzzing/PBT Bridge | `template-cpp` Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **GoogleTest / GoogleMock** | `gtest` | Medium (compiled library) | Native `gtest_discover_tests` | **Yes (`GMock`)** | **Native with Google `FuzzTest`** | **Recommended primary choice** (default option 1) for versatility, GMock, and FuzzTest |
| **Catch2 v3** | `catch2_3` | Good (compiled library in v3; removes slow header-only v2 builds) | Native `catch_discover_tests` | No (pair with `trompeloeil`) | Through `RapidCheck` | **Strong alternative** (`test_framework` Copier option); readable `SECTION` syntax and built-in micro-benchmarks |
| **doctest** | `doctest` | **Very fast** (minimal header-only) | `doctest_discover_tests` | No | Limited | Good fit for `header-only` or constrained `template-embedded-cpp` |
| **Boost.UT** (`boost-ext/ut`) | Not standard top-level (`FetchContent`/derivation) | Very fast (macro-free C++20) | Manual / standard CTest | No | Limited | Modern C++20 niche; less universal for LLMs and child templates |

#### Code Coverage (Lines, Branches, and MC/DC)

- **`gcovr` 8** *(Open-source CLI — Nixpkgs: `gcovr`)*: Standard tool for GCC (`--coverage`). It tracks line coverage, **branch** coverage (`--branches`, `--fail-under-branch`), and GCC 14+ condition coverage (`-fcondition-coverage` with `--conditions`). It exports Cobertura XML, HTML, JSON, and SonarQube formats.
- **`llvm-cov` / `llvm-profdata`** *(Open-source CLI — Nixpkgs: `llvmPackages.llvm`)*: Clang *source-based* coverage (`-fprofile-instr-generate -fcoverage-mapping`), more accurate than `gcov` counters on C++ macros and templates. It natively supports **MC/DC** (*Modified Condition/Decision Coverage* with `-fcoverage-mcdc`). Safety-critical child templates such as `template-embedded-cpp` need MC/DC for ISO 26262 ASIL D and DO-178C.

---

### Category 6 — Fuzzing, Property-Based Testing (PBT), Mutation Testing, and Chaos

- **`libFuzzer`** *(Open-source, built into Clang — Nixpkgs: `clang`)*: Zero external dependencies (`-fsanitize=fuzzer,address,undefined`). Ideal for a ready-to-use `--fuzz` gate in `template-cpp`. Run bounded checks (`-max_total_time=30`) on a versioned corpus in CI, and run long campaigns nightly.
- **Google `FuzzTest`** *(Open-source, Apache 2.0 — CMake `FetchContent` or submodule; not a standard standalone Nixpkgs package)*: 2025–2026 state of the art combining **Property-Based Testing** and **coverage-guided fuzzing**. `FUZZ_TEST` lives beside GoogleTest `TEST` macros and uses typed *domains* without manual `LLVMFuzzerTestOneInput` byte decoders. It runs as a deterministic unit test in fast CI and switches to `libFuzzer` or **Centipede** (distributed successor to `libFuzzer`) for deep fuzzing.
- **`AFL++`** *(Open-source CLI, Apache 2.0 — Nixpkgs: `aflplusplus`)*: Reference *greybox* fuzzer (LLVM-LTO, persistent, Redqueen, and QEMU modes). Complements `libFuzzer`/`FuzzTest` for dedicated security campaigns on parsers, network protocols, and binary formats.
- **`RapidCheck`** *(Open-source, BSD-2 — Nixpkgs: `rapidcheck`)*: QuickCheck-style PBT with automatic *shrinking* that integrates with GTest and Catch2. Upstream maintenance is now sporadic. Use `FuzzTest` on new GoogleTest projects, and keep `RapidCheck` only if you choose Catch2 v3 without FuzzTest.
- **`Mull`** *(Open-source, Apache 2.0 — Not in standard Nixpkgs; official packages / overlay / custom derivation)*: C/C++ mutation testing tool operating on LLVM IR. It is very active in 2025–2026 and supports **LLVM 16 through LLVM 23** (versions 0.35–0.37). Its decoupled design splits `mull-runner`, `mull-reporter`, and the `mull-<N>` compiler plugin. It works well for periodic assertion audits (nightly gate), but is too slow for the fast agent loop.
- **`dextool mutate`** *(Open-source, BSL-1.0 — Not in standard Nixpkgs)*: Built on `libclang` and `compile_commands.json`. Upstream activity slowed down and stalled. Now mostly seen in academic studies and legacy setups.
- **Chaos and fault injection**: In native C++, fault injection is targeted and practical. Use test allocators that fail on the *N*-th call (`std::bad_alloc`), Linux syscall injection (`strace -e inject=...`), or `LD_PRELOAD` libraries (such as `libfiu`). These tools test error paths (`std::expected`, RAII).

---

### Category 7 — Formal Verification, Contracts, C++ Profiles & Safe C++ (2022–2026)

- **C++26 Contracts (P2900) and Safety Profiles**:
  - Contracts (`pre`, `post`, `contract_assert`) aim to replace `assert` macros with statically or dynamically checked rules. P2900 stabilized the syntax, and Búzios added `pre<enforced>` in late 2026. Standard STL hardening (P3471) builds on them. Production adoption waits on final C++26 DIS ratification and broad toolchain rollout (GCC 16+, Clang 22+/23).
  - **C++ Safety Profiles** (led by Herb Sutter and Bjarne Stroustrup) form the official WG21 roadmap. They define compile-time checked subsets (bounds, types, initialization, lifetimes) without splitting the ecosystem. In 2026, they are still a draft specification and do not replace current guardrails (`clang-tidy`, `-Wlifetime-safety`, sanitizers, hardened STL).
- **Safe dialect initiatives (2025–2026 status)**:
  - **Circle / Safe C++ (Sean Baxter, P3390)**: Showed that a Rust-style *borrow checker* can work in a C++ dialect. **WG21 did not adopt it** and chose Profiles instead; development paused. Not a production target for `template-cpp`.
  - **Cpp2 / `cppfront` (Herb Sutter)**: Experimental transpiler to standard C++ testing safer defaults. It is still a prototyping incubator, not a production base.
- **Formal verification (Model Checking and Symbolic Execution)** *(Open-source CLI / Research & Safety-Critical)*:
  - **`CBMC`** *(Nixpkgs: `cbmc`)* and **`ESBMC`** *(Nix overlay/derivation; SMT-based)*: *Bounded Model Checkers* that mathematically prove the absence of overflows, division by zero, and assertion failures up to given loop bounds. They support growing C++20/23 subsets, but cause state explosion on complex STL code (allocators, coroutines, ranges). Useful for isolated algorithm cores or `template-embedded-cpp`.
  - **`KLEE`** *(Nixpkgs: `klee`)*: Symbolic execution engine on LLVM bitcode that explores critical paths and generates test inputs automatically. Has the same scaling limit on high-level C++.
- **Safety coding standards**:
  - **`MISRA C++:2023`**: Published in late 2023, it **officially replaces `MISRA C++:2008` and `AUTOSAR C++14`** with 179 directives based on **C++17** (and progressive C++20 compatibility). Essential for automotive (ISO 26262), aerospace, and medical domains. Full automated compliance needs commercial analyzers (SonarQube Enterprise, Coverity, PVS-Studio, Cppcheck Premium, Axivion/LDRA).
  - **`C++ Core Guidelines`**: Open, practical reference for C++20/23. You can automate it directly with open-source `clang-tidy` (`cppcoreguidelines-*`) and GSL annotations.

---

### Category 8 — Harness Engineering for AI Agents & Inheritable Architecture (`template-cpp` → `template-<techno>-cpp`)

Designing `template-cpp` for AI agents needs two properties at once. First, it needs **deterministic, low-noise machine feedback** to protect the agent context window. Second, it needs **conflict-free extensibility** for child templates.

#### 1. Layered Verification Gates (*Silent-on-Success*)

One verification script (`scripts/verify.sh`, running modular hooks from `scripts/verify.d/`) exposes profiles in increasing cost order:

| Flag | Verified Checks | Target Time | Agent / CI Use |
| :--- | :--- | :--- | :--- |
| `--lint` | Formatting (`treefmt --fail-on-change`: `clang-format` + `gersemi`), CMake configure (`compile_commands.json`), strict compile `-Werror`, `clang-tidy`, `cppcheck`, `lizard` | 5–30 s | After each agent edit batch |
| `--unit` | Build `debug` preset (hardened STL active) + run `ctest --output-on-failure` | 5–20 s | Fast TDD loop |
| `--sanitizers` | `asan-ubsan` preset (`ASan` + `LSan` + `UBSan` with `-fno-sanitize-recover=all`) + `tsan` preset (if concurrent code exists) | 15–60 s | Before every commit / task end |
| `--security` | `release-hardened` build, `checksec` + `conftest` (OPA Rego policies on binaries, presets, `.clang-tidy`), `betterleaks`, `Semgrep` (org rules), `Trivy`/`Syft` (CycloneDX SBOM + CVEs), `CodeChecker` (CSA) | 30–120 s | Pre-PR check and CI pipeline |
| `--fuzz` | Build `fuzz` preset (`-fsanitize=fuzzer,address,undefined`) and run fuzz targets on corpus + 30 s per target | 30–180 s | Validate parsers / untrusted inputs / CI |
| `--abi` *(if `library`)* | Capture `abidw` + compare `abidiff` against versioned `abi/baseline.xml` | 5–15 s | Pre-release / PR on public libraries |
| `--all` | Full sequential chain (`--lint` → `--unit` → `--sanitizers` → `--security` → `--fuzz` [+ `--abi`]) | 1–5 min | Final gate before merge |

***Silent-on-Success* contract**: On success, each gate prints only one summary line (or nothing with `--quiet`). On failure, it prints only the gate name, the exact rerun command, and relevant diagnostics (capped at 80 lines) with `file:line:column` paths. This lets the agent fix errors autonomously.

#### 2. Common LLM Traps in C++ and `.agents/stack-cpp.md` Rules

Language models often reproduce unsafe C++98/14 idioms from training data. `.agents/stack-cpp.md` turns each recurring trap into a short rule that the harness checks automatically:

1. **Raw allocation (`new`/`delete`, `malloc`/`free`)** → Forbidden. Enforce RAII (`std::unique_ptr`, `std::make_unique`, STL containers). Checked by `cppcoreguidelines-owning-memory` and `cppcoreguidelines-no-malloc`.
2. **Dangling views (`std::string_view`, `std::span` on temporaries)** → Never return a view to a local variable or store a view from a temporary `std::string`. Checked by `bugprone-dangling-handle`, `-Wdangling` / `-Wlifetime-safety`, and `ASan`.
3. **ODR violations in headers** → Mark every free function or variable defined in a `.hpp` as `inline` or `constexpr`. Ban `using namespace` in headers. Checked by `misc-definitions-in-headers` and `google-build-using-namespace`.
4. **Missing `[[nodiscard]]`, `explicit`, and Rule of Zero** → Mark every function returning `std::expected`, `std::optional`, or an error code as `[[nodiscard]]`. Mark single-argument constructors `explicit`. Follow the *Rule of Zero* (or an explicit *Rule of Five*). Checked by `modernize-use-nodiscard`, `google-explicit-constructor`, and `cppcoreguidelines-special-member-functions`.
5. **Silent conversions and signed/unsigned mixing** → Use `std::ssize()`, matching index types, and explicit `static_cast` or range checks. Checked by `-Wconversion -Wsign-conversion -Werror` and `bugprone-narrowing-conversions`.
6. **Undefined behavior (UB)** → Initialize every variable at declaration. Never dereference `std::optional` or `std::expected` without checking first (`.has_value()` / `.and_then()`). Ban C-style casts `(T)x`. Checked by `bugprone-unchecked-optional-access`, `-Wold-style-cast`, `UBSan`, and the hardened STL.
7. **Stale `compile_commands.json` and generated artifacts** → Never edit files under `build/`. Re-run `cmake --preset <name>` after adding any source file to refresh `compile_commands.json` (symlinked at root or passed explicitly with `--build-dir`).
8. **Nix `cc-wrapper` trap** → Never bypass a `Debug`/`ASan` failure by removing sanitizers. Use the configured `devShell` where forced `fortify` is disabled.

#### 3. Exact Inheritance Mechanisms (`template-base` → `template-cpp` → `template-<techno>-cpp`)

The main goal of a Copier hierarchy is to prevent `template-cpp` updates from conflicting with files owned by `template-qt-cpp`, `template-grpc-cpp`, or `template-embedded-cpp`.

1. **Composable Nix module (`nix/parts/cpp.nix`)**:
   - `template-base` supplies the `flake.nix` skeleton using `flake-parts`. It automatically imports all modules in `nix/parts/*.nix`.
   - `template-cpp` adds `nix/parts/cpp.nix`. It exposes `flake-parts` options or extensible lists for compilers, core packages, `treefmt` (`clang-format` and `gersemi`), and `devShell` with `hardeningDisable = [ "fortify" ]`.
   - A child template adds its own `nix/parts/qt.nix`, `nix/parts/grpc.nix`, or `nix/parts/embedded.nix`. It **extends** `devShell` and `treefmt` without editing `nix/parts/cpp.nix`.
2. **Native CMake preset inheritance (`CMakePresets.base.json` → `CMakePresets.json`)**:
   - `template-cpp` owns `CMakePresets.base.json` (hidden presets with `"hidden": true`: `cpp-base`, `cpp-debug`, `cpp-release-hardened`, `cpp-asan-ubsan`, `cpp-tsan`, `cpp-coverage`, `cpp-fuzz`).
   - The project or child template owns `CMakePresets.json`, declares `"include": ["CMakePresets.base.json"]`, and inherits with `"inherits": ["cpp-asan-ubsan", "qt-common"]`. Copier updates to `CMakePresets.base.json` apply with zero conflicts.
3. **Drop-in gate architecture (`scripts/verify.d/`)**:
   - Each check is a standalone numbered script (`10-format.sh`, `20-cpp-lint.sh`, `30-cpp-unit.sh`, `40-cpp-sanitizers.sh`, `50-cpp-security.sh`, `60-cpp-fuzz.sh`, `70-cpp-abi.sh`) that declares its category (`lint`, `unit`, `security`, and so on).
   - A child template simply adds `25-qt-qmllint.sh`, `25-grpc-buf.sh`, or `45-embedded-size-budget.sh` into `scripts/verify.d/`.
4. **Layered OPA policies (`policy/`)**:
   - `conftest test -p policy/` loads `policy/base/`, `policy/cpp/`, and `policy/<child>/` recursively. A child template can add Rego rules (such as banning exceptions or RTTI in `template-embedded-cpp`, or checking TLS in `template-grpc-cpp`) without changing parent rules.
5. **Copier `project_type` parameter (`executable` | `library` | `header-only`)**:
   - **`executable`**: `add_executable` target plus an internal `OBJECT`/`STATIC` `core` library (so you can test and fuzz logic without `main()`). `checksec` checks PIE and Full RELRO hardening; no `--abi` gate.
   - **`library`**: `add_library` target (static/shared controlled by `BUILD_SHARED_LIBS`) with hidden visibility (`CMAKE_CXX_VISIBILITY_PRESET=hidden` + `generate_export_header`) and CMake export (`<Pkg>Config.cmake`). It activates the `--abi` gate (`abidw`/`abidiff`) and tunes `checksec` for shared libraries (no executable PIE needed).
   - **`header-only`**: `add_library(... INTERFACE)` target. Compiles each public header standalone (one minimal `.cpp` per header) to catch missing includes. Tests and sanitizers run on consumer test targets; no `checksec` or `abidiff` on a shipped binary.

---

## 3. Summary Comparative Matrix

> **Verdict Legend**: **Core** = included and active by default in `template-cpp`; **Optional** = activated by Copier answer or child template; **CI / Nightly** = run outside the fast agent loop; **Reference / Out of Scope** = commercial, redundant, or rejected tool.

| Tool | Category | Maturity (2026) | Auto-fix | SARIF | Nixpkgs | Cost / License | `template-cpp` Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **CMake (3.31/4.x) + Ninja** | 1. Build | Very High | No | N/A | Yes (`cmake`, `ninja`) | OSS (BSD-3 / Apache 2.0) | **Core** (`CMakePresets.base.json`) |
| **Meson** | 1. Build | High | No | N/A | Yes (`meson`) | OSS (Apache 2.0) | Reference (outside CMake base) |
| **Bazel** | 1. Build | High | No | N/A | Yes (`bazel`) | OSS (Apache 2.0) | Reference (large monorepos) |
| **Conan 2** | 1. Dependencies | High | No | N/A | Yes (`conan`) | OSS (MIT) | **Optional** (`find_package` compat) |
| **vcpkg** | 1. Dependencies | High | No | N/A | Yes (`vcpkg`) | OSS (MIT) | **Optional** (non-Nix toolchain) |
| **Nix (`flake-parts` + `treefmt-nix`)** | 1. Reproducibility | High | Yes (`nix fmt`) | N/A | Native | OSS (LGPL / MIT) | **Core** (`nix/parts/cpp.nix`) |
| **`clang-format`** | 1. Formatting | Very High | Yes (`-i`) | No | Yes (`clang-tools`) | OSS (Apache 2.0/LLVM) | **Core** (through `treefmt`) |
| **`gersemi`** | 1. CMake Formatting | High | Yes (`-i`) | No | Yes (`gersemi`) | OSS (MPL-2.0) | **Core** (through `treefmt`) |
| **`cmake-format`** | 1. CMake Formatting | Obsolete | Yes | No | Yes (`cmake-format`) | OSS (GPLv3) | **Out of Scope** (unmaintained) |
| **`ccache` / `sccache`** | 1. Build Cache | Very High | N/A | N/A | Yes (`ccache`, `sccache`) | OSS (GPLv3 / Apache 2.0) | **Core** (`ccache` local, `sccache` CI) |
| **GCC 14–16 / Clang 20–22** | 2. Compilers | Very High | Partial (Fix-Its) | Yes (native GCC 15/16, Clang) | Yes (`gcc`, `clang`) | OSS (GPLv3 / Apache 2.0) | **Core** (dual CI matrix) |
| **`clang-tidy`** (+ `misc-include-cleaner`) | 2. AST Linting | Very High | Yes (`--fix`) | Yes (`--experimental-sarif-export` / wrapper) | Yes (`clang-tools`) | OSS (Apache 2.0/LLVM) | **Core** (`--lint`) |
| **`include-what-you-use` (IWYU)** | 2. Header Hygiene | High (0.26/0.27) | Yes (`fix_includes.py`) | No | Yes (`include-what-you-use`) | OSS (NCSA) | **Optional** (heavy child templates / Qt) |
| **`cpplint`** | 2. Regex Style | Legacy / Limited | No | No | Yes (`cpplint`) | OSS (BSD-3) | **Out of Scope** (redundant) |
| **`cppcheck` (2.16–2.23)** | 3. Static Analysis | High | No | **Yes** (`--output-format=sarif`) | Yes (`cppcheck`) | OSS (GPLv3) / Paid Premium | **Core** (`--lint` / `--security`) |
| **`CodeChecker` + CSA** | 3. Path-Sensitive Analysis | High | No | **Yes** (`parse` / ingest) | Yes (`codechecker`, `clang-tools`) | OSS (Apache 2.0/LLVM) | **Core** (`--security` / CI) |
| **GCC `-fanalyzer`** | 3. Static Analysis | Low for C++ (early in GCC 16) | No | **Yes** (GCC SARIF) | Yes (`gcc`) | OSS (GPLv3) | **Optional** (advisory GCC 16+ only) |
| **Facebook `Infer`** | 3. Inter-Procedural Analysis | Medium (C++) | No | Yes | No (non-standard) | OSS (MIT) | Out of Scope (heavy setup) |
| **`lizard`** | 3. Complexity Metrics | High | No | No (XML/CSV) | Yes (`python3Packages.lizard`) | OSS (MIT) | **Core** (`--lint`) |
| **`libabigail` (`abidw`/`abidiff`)** | 3. ABI Compatibility | High | No | No | Yes (`libabigail`) | OSS (Apache 2.0/LLVM) | **Core if `library`** (`--abi`) |
| **`SonarQube` (CFamily)** | 3. Quality & MISRA | Very High | No | Yes | No (server/scanner) | **Commercial** (Dev/Enterprise) | Enterprise reference |
| **`PVS-Studio` / `Coverity`** | 3. SAST & MISRA | Very High | No | Yes | No | **Commercial** (free OSS under conditions) | Enterprise / safety reference |
| **OpenSSF Hardening + Hardened STL** | 4. Hardening | Very High | N/A | N/A | Native (compiler flags) | OSS (native GCC/Clang) | **Core** (`cmake/Hardening.cmake`) |
| **`checksec`** | 4. ELF Binary Audit | High | No | No (JSON -> OPA) | Yes (`checksec`) | OSS (BSD-3) | **Core** (`--security`) |
| **`Semgrep`** | 4. Pattern SAST | Medium/Low (C++ OSS) | Partial | **Yes** (`--sarif`) | Yes (`semgrep`) | OSS CE (LGPL) / Commercial Pro | **Optional** (targeted org rules) |
| **`CodeQL`** | 4. Taint/AST SAST | Very High | No | **Yes** (native) | Overlay / GitHub CLI | Free OSS / Commercial GHAS | **CI** (GitHub/GitLab Code Scanning) |
| **`OPA / Conftest`** | 4. Policy-as-Code | Very High | No | Yes (through output/plugin) | Yes (`conftest`) | OSS (Apache 2.0) | **Core** (`--security`, `policy/`) |
| **`betterleaks`** | 4. Secrets | High (Gitleaks successor) | No | Through wrapper/action (native JSONL) | Yes (`betterleaks`) | OSS | **Core** (`--security`) |
| **`Trivy` / `Syft`** | 4. Supply Chain / SBOM | High (static C++ limits) | No | **Yes** (`Trivy`) | Yes (`trivy`, `syft`) | OSS (Apache 2.0) | **Core** (`--security`, CycloneDX SBOM) |
| **`ASan` + `LSan` + `UBSan`** | 5. Sanitizers | Very High | No | No | Native (`clang`/`gcc`) | OSS | **Core** (`--sanitizers`) |
| **`TSan`** | 5. Concurrency | High | No | No | Native (`clang`/`gcc`) | OSS | **Core** (dedicated preset `--sanitizers`) |
| **`MSan`** | 5. Uninit. Memory | High (Clang only) | No | No | Complex (needs MSan `libc++`) | OSS | **CI / Nightly** (dedicated derivation) |
| **`Valgrind`** | 5. Dynamic Analysis | Very High | No | No (XML) | Yes (`valgrind`) | OSS (GPLv2) | **Optional** (fallback without rebuild) |
| **`GoogleTest` / `GoogleMock`** | 5. Tests & Mocking | Very High | No | No (JUnit/JSON) | Yes (`gtest`) | OSS (BSD-3) | **Core** (default #1, FuzzTest bridge) |
| **`Catch2 v3`** | 5. Tests & Benchmarks | Very High | No | No (JUnit/Sonar) | Yes (`catch2_3`) | OSS (BSL-1.0) | **Optional** (alternative Copier choice) |
| **`doctest`** | 5. Light Tests | High | No | No (JUnit) | Yes (`doctest`) | OSS (MIT) | **Optional** (`header-only`/embedded) |
| **`Boost.UT`** | 5. C++20 Tests | Medium | No | No | Non-standard (`FetchContent`) | OSS (BSL-1.0) | Out of Scope (C++20 niche) |
| **`gcovr` 8 / `llvm-cov`** | 5. Coverage (branches/MC/DC) | Very High | No | No (Cobertura/LCOV/JSON) | Yes (`gcovr`, `llvm`) | OSS (BSD-3 / Apache 2.0) | **Core** (`--coverage` / CI) |
| **`libFuzzer`** | 6. Fuzzing | Very High | No | No | Native (`clang`) | OSS (Apache 2.0/LLVM) | **Core** (`--fuzz`, zero deps) |
| **Google `FuzzTest`** | 6. Fuzzing + PBT | High | No | No | Not standalone (`FetchContent`) | OSS (Apache 2.0) | **Optional** (recommended with GTest) |
| **`AFL++`** | 6. Greybox Fuzzing | Very High | No | No | Yes (`aflplusplus`) | OSS (Apache 2.0) | **CI / Nightly** (security campaigns) |
| **`RapidCheck`** | 6. PBT | Medium (low maintenance) | No | No | Yes (`rapidcheck`) | OSS (BSD-2) | **Optional** (if Catch2 without FuzzTest) |
| **`Mull`** | 6. Mutation Testing | Medium-High (LLVM 16–23) | No | No (HTML/SQLite/JSON) | No (overlay / upstream packages) | OSS (Apache 2.0) | **CI / Nightly** (assertion audit) |
| **`dextool mutate`** | 6. Mutation Testing | Stagnant | No | No | No | OSS (BSL-1.0) | Out of Scope (replaced by Mull) |
| **`CBMC` / `ESBMC` / `KLEE`** | 7. Formal Verification | Specialized | No | No | Yes (`cbmc`, `klee`); `esbmc` overlay | OSS (BSD / Apache / NCSA) | **Optional** (`template-embedded-cpp`) |
| **C++26 Contracts / Profiles** | 7. Language Safety | In Progress (late-2026 DIS re-ballot) | N/A | N/A | Experimental (GCC 16+) | ISO Standard | Active watch (do not enforce in 2026) |
| **`Cpp2` / `Circle Safe C++`** | 7. Safe Dialects | Experimental / Paused | N/A | N/A | No | OSS / Proprietary | **Out of Scope** (not adopted by WG21) |

---

## 4. Major Blind Spots of the C++ Ecosystem in 2026

Even with the strictest harness, seven structural blind spots still exist in C++ in 2026. Teams and template authors must know them and compensate through architecture.

1. **No complete, standardized static check for temporal memory safety**: WG21 set aside *Safe C++* (P3390), and *C++ Safety Profiles* are still in specification. C++ has no full inter-procedural lifetime checker like Rust's *borrow checker*. Clang's `-Wlifetime-safety` improves, but is still intra-procedural and needs annotations (`[[clang::lifetimebound]]`). **Mandatory mitigation**: combine strict RAII, hardened STL in production, `ASan` + `UBSan` on every test suite, and continuous fuzzing.
2. **Ongoing fragmentation around C++20 modules**: CMake 4.x + Ninja + Clang 20–22 / GCC 14–16 compile named modules. Supporting tools still lag behind (`cppcheck`, `IWYU`, some `clang-tidy` passes, `ccache`/`sccache` BMI caching, and precompiled library distribution). Forcing modules by default in `template-cpp` would break child templates and analysis tools.
3. **Software supply chain opacity (C++ SBOM)**: Without a universal package manager, statically linked, *header-only*, or vendored libraries are invisible to `Trivy` and `Syft` binary scans. Without strict dependency hygiene (managing dependencies only through **Nixpkgs**, locked **Conan 2**, or **vcpkg** manifests), the generated SBOM gives a false sense of compliance.
4. **Preprocessor and template wall for SAST and formal verification**: Macros, late template instantiation, and coroutines sharply limit light pattern engines (`Semgrep` CE). They also cause state explosion in formal verifiers (`CBMC`, `ESBMC`, `KLEE`). Reliable C++ SAST needs a real compiler frontend (`CodeQL`, `CodeChecker`/CSA, `clang-tidy`).
5. **"All-or-nothing" barrier of MemorySanitizer (`MSan`)**: Unlike `ASan`/`UBSan`, `MSan` reports immediate false positives if even one third-party library or the standard library lacks instrumentation. Under Nixpkgs, you must rebuild `libc++`, `libc++abi`, and every C++ dependency with `MSan`. That makes `MSan` impractical in a fast local loop. `-ftrivial-auto-var-init=zero` and `Valgrind` partially cover this gap during daily work.
6. **Open-source vs commercial gap for standard compliance (MISRA C++:2023)**: No 100% open-source tool covers all 179 `MISRA C++:2023` rules today. Certified projects (automotive, aerospace, defense, medical) must plan an optional CI adapter for `SonarQube Enterprise`, `Coverity`, `PVS-Studio`, or `Cppcheck Premium`.
7. **Schedule uncertainty on C++26 contracts and ABI fragility**: The late-2026 C++26 DIS rejection and the ongoing `libstdc++` vs `libc++` split show that C++ binary portability is still fragile. Every `library` project must treat its ABI as an automatically tested contract (`libabigail` + hidden visibility by default), not as a compiler side effect.

---

## 5. Reference Architecture and Concrete Configuration Snippets

### Inheritable Directory Layout (`template-base` → `template-cpp` → `template-<techno>-cpp`)

```text
.
├── flake.nix                      # Owned by template-base (imports nix/parts/*.nix)
├── nix/
│   └── parts/
│       ├── base.nix               # Owned by template-base
│       ├── cpp.nix                # Owned by template-cpp (toolchain, treefmt, devShell)
│       └── qt.nix                 # Optional: owned by child template (for example, template-qt-cpp)
├── CMakeLists.txt                 # Project root CMake (includes cmake/*.cmake)
├── CMakePresets.base.json         # Owned by template-cpp (hidden reusable presets)
├── CMakePresets.json              # Owned by project/child ("include": ["CMakePresets.base.json"])
├── cmake/
│   ├── Hardening.cmake            # Owned by template-cpp (OpenSSF + STL hardening + warnings)
│   └── ProjectOptions.cmake       # Owned by template-cpp (executable | library | header-only)
├── .clang-format                  # Owned by template-cpp
├── .clang-tidy                    # Owned by template-cpp
├── policy/
│   ├── base/                      # Owned by template-base (OPA Rego)
│   └── cpp/                       # Owned by template-cpp (checksec, presets, clang-tidy guards)
├── scripts/
│   ├── verify.sh                  # Owned by template-base (runs scripts/verify.d/*)
│   └── verify.d/
│       ├── 10-format.sh           # treefmt --fail-on-change (clang-format + gersemi)
│       ├── 20-cpp-lint.sh         # compile_commands + -Werror + clang-tidy + cppcheck + lizard
│       ├── 30-cpp-unit.sh         # debug hardened build + ctest
│       ├── 40-cpp-sanitizers.sh   # asan-ubsan + tsan presets
│       ├── 50-cpp-security.sh     # release-hardened + checksec + conftest + betterleaks + trivy + CodeChecker
│       ├── 60-cpp-fuzz.sh         # libFuzzer bounded run
│       └── 70-cpp-abi.sh          # libabigail abidiff (active when project_type == library)
└── .agents/
    ├── stack-base.md              # Owned by template-base
    └── stack-cpp.md               # Owned by template-cpp
```

---

### 5.1 `.clang-tidy` (Strict, Curated, Ready for AI Agents)

```yaml
# Strict clang-tidy configuration for modern C++20/C++23 projects.
# Keep WarningsAsErrors set to '*' so CI and agent gates fail on any violation.
---
Checks: >
  -*,
  bugprone-*,
  -bugprone-easily-swappable-parameters,
  cert-*,
  clang-analyzer-*,
  -clang-analyzer-cplusplus.NewDeleteLeaks,
  concurrency-*,
  cppcoreguidelines-*,
  -cppcoreguidelines-avoid-magic-numbers,
  -cppcoreguidelines-pro-bounds-array-to-pointer-decay,
  google-explicit-constructor,
  google-build-using-namespace,
  misc-*,
  -misc-non-private-member-variables-in-classes,
  -misc-no-recursion,
  modernize-*,
  -modernize-use-trailing-return-type,
  performance-*,
  readability-*,
  -readability-magic-numbers,
  -readability-identifier-length,
  -readability-function-cognitive-complexity

WarningsAsErrors: '*'
HeaderFilterRegex: '^(include|src)/.*'
FormatStyle: file

CheckOptions:
  - key: misc-include-cleaner.IgnoreHeaders
    value: ''
  - key: readability-identifier-naming.NamespaceCase
    value: lower_case
  - key: readability-identifier-naming.ClassCase
    value: CamelCase
  - key: readability-identifier-naming.StructCase
    value: CamelCase
  - key: readability-identifier-naming.FunctionCase
    value: lower_case
  - key: readability-identifier-naming.MethodCase
    value: lower_case
  - key: readability-identifier-naming.VariableCase
    value: lower_case
  - key: readability-identifier-naming.PrivateMemberSuffix
    value: '_'
  - key: readability-identifier-naming.ConstexprVariableCase
    value: lower_case
  - key: readability-identifier-naming.ConstantPrefix
    value: 'k'
  - key: readability-identifier-naming.ConstantCase
    value: CamelCase
  - key: performance-move-const-arg.CheckTriviallyCopyableMove
    value: 'true'
  - key: bugprone-unchecked-optional-access.IgnoreSmartPointerDereference
    value: 'false'
...
```

---

### 5.2 `.clang-format` (Deterministic, C++23)

```yaml
# Deterministic clang-format style for modern C++20/C++23 code.
---
Language: Cpp
BasedOnStyle: LLVM
Standard: c++23
ColumnLimit: 100
IndentWidth: 2
UseTab: Never
PointerAlignment: Left
ReferenceAlignment: Left
NamespaceIndentation: None
FixNamespaceComments: true
SortIncludes: CaseSensitive
IncludeBlocks: Regroup
IncludeCategories:
  - Regex: '^<.*>'
    Priority: 1
  - Regex: '^".*"'
    Priority: 2
AllowShortFunctionsOnASingleLine: Empty
AllowShortIfStatementsOnASingleLine: Never
AllowShortLoopsOnASingleLine: false
AlwaysBreakTemplateDeclarations: Yes
BreakBeforeBraces: Attach
DerivePointerAlignment: false
InsertBraces: true
...
```

---

### 5.3 `CMakePresets.base.json` (Parent `template-cpp`) and `CMakePresets.json` (Child)

#### `CMakePresets.base.json` (Owned by `template-cpp`)

```json
{
  "version": 6,
  "cmakeMinimumRequired": {
    "major": 3,
    "minor": 28,
    "patch": 0
  },
  "configurePresets": [
    {
      "name": "cpp-base",
      "hidden": true,
      "generator": "Ninja",
      "binaryDir": "${sourceDir}/build/${presetName}",
      "cacheVariables": {
        "CMAKE_CXX_STANDARD": "23",
        "CMAKE_CXX_STANDARD_REQUIRED": "ON",
        "CMAKE_CXX_EXTENSIONS": "OFF",
        "CMAKE_EXPORT_COMPILE_COMMANDS": "ON",
        "PROJECT_ENABLE_WARNINGS": "ON",
        "PROJECT_WARNINGS_AS_ERRORS": "ON",
        "PROJECT_ENABLE_STL_HARDENING": "ON"
      }
    },
    {
      "name": "cpp-debug",
      "hidden": true,
      "inherits": "cpp-base",
      "cacheVariables": {
        "CMAKE_BUILD_TYPE": "Debug",
        "PROJECT_ENABLE_HARDENING": "OFF"
      }
    },
    {
      "name": "cpp-release-hardened",
      "hidden": true,
      "inherits": "cpp-base",
      "cacheVariables": {
        "CMAKE_BUILD_TYPE": "RelWithDebInfo",
        "PROJECT_ENABLE_HARDENING": "ON",
        "PROJECT_ENABLE_IPO": "ON"
      }
    },
    {
      "name": "cpp-asan-ubsan",
      "hidden": true,
      "inherits": "cpp-debug",
      "cacheVariables": {
        "PROJECT_SANITIZER_FLAGS": "-fsanitize=address,undefined,leak -fno-omit-frame-pointer -fno-sanitize-recover=all"
      }
    },
    {
      "name": "cpp-tsan",
      "hidden": true,
      "inherits": "cpp-debug",
      "cacheVariables": {
        "PROJECT_SANITIZER_FLAGS": "-fsanitize=thread -fno-omit-frame-pointer -fno-sanitize-recover=all"
      }
    },
    {
      "name": "cpp-coverage",
      "hidden": true,
      "inherits": "cpp-debug",
      "cacheVariables": {
        "PROJECT_ENABLE_COVERAGE": "ON"
      }
    },
    {
      "name": "cpp-fuzz",
      "hidden": true,
      "inherits": "cpp-debug",
      "cacheVariables": {
        "CMAKE_C_COMPILER": "clang",
        "CMAKE_CXX_COMPILER": "clang++",
        "PROJECT_ENABLE_FUZZING": "ON",
        "PROJECT_SANITIZER_FLAGS": "-fsanitize=fuzzer-no-link,address,undefined -fno-omit-frame-pointer -fno-sanitize-recover=all"
      }
    }
  ]
}
```

#### `CMakePresets.json` (Owned by Project or Child Template, such as `template-grpc-cpp`)

```json
{
  "version": 6,
  "cmakeMinimumRequired": {
    "major": 3,
    "minor": 28,
    "patch": 0
  },
  "include": [
    "CMakePresets.base.json"
  ],
  "configurePresets": [
    {
      "name": "project-common",
      "hidden": true,
      "cacheVariables": {
        "PROJECT_BUILD_TESTS": "ON"
      }
    },
    {
      "name": "debug",
      "displayName": "Debug (Hardened STL)",
      "inherits": ["project-common", "cpp-debug"]
    },
    {
      "name": "release-hardened",
      "displayName": "Release Hardened (OpenSSF)",
      "inherits": ["project-common", "cpp-release-hardened"]
    },
    {
      "name": "asan-ubsan",
      "displayName": "ASan + LSan + UBSan",
      "inherits": ["project-common", "cpp-asan-ubsan"]
    },
    {
      "name": "tsan",
      "displayName": "ThreadSanitizer",
      "inherits": ["project-common", "cpp-tsan"]
    },
    {
      "name": "coverage",
      "displayName": "Branch Coverage",
      "inherits": ["project-common", "cpp-coverage"]
    },
    {
      "name": "fuzz",
      "displayName": "libFuzzer + ASan + UBSan",
      "inherits": ["project-common", "cpp-fuzz"]
    }
  ],
  "buildPresets": [
    { "name": "debug", "configurePreset": "debug" },
    { "name": "release-hardened", "configurePreset": "release-hardened" },
    { "name": "asan-ubsan", "configurePreset": "asan-ubsan" },
    { "name": "tsan", "configurePreset": "tsan" },
    { "name": "coverage", "configurePreset": "coverage" },
    { "name": "fuzz", "configurePreset": "fuzz" }
  ],
  "testPresets": [
    {
      "name": "debug",
      "configurePreset": "debug",
      "output": { "outputOnFailure": true }
    },
    {
      "name": "asan-ubsan",
      "configurePreset": "asan-ubsan",
      "output": { "outputOnFailure": true },
      "environment": {
        "ASAN_OPTIONS": "detect_leaks=1:strict_string_checks=1:detect_stack_use_after_return=1:abort_on_error=1",
        "UBSAN_OPTIONS": "print_stacktrace=1:halt_on_error=1"
      }
    },
    {
      "name": "tsan",
      "configurePreset": "tsan",
      "output": { "outputOnFailure": true },
      "environment": {
        "TSAN_OPTIONS": "halt_on_error=1:second_deadlock_stack=1"
      }
    }
  ]
}
```

---

### 5.4 `cmake/Hardening.cmake` (Strict Warnings, OpenSSF Hardening, and Hardened STL)

```cmake
# Define strict warning, hardened STL, and OpenSSF binary hardening targets.
# Link these INTERFACE targets only to project targets, never to third-party targets.

include_guard(GLOBAL)

add_library(project_warnings INTERFACE)
add_library(project_options INTERFACE)

option(PROJECT_ENABLE_WARNINGS "Enable strict compiler warnings." ON)
option(PROJECT_WARNINGS_AS_ERRORS "Treat compiler warnings as errors." ON)
option(PROJECT_ENABLE_STL_HARDENING "Enable ABI-safe standard library assertions." ON)
option(PROJECT_ENABLE_HARDENING "Enable OpenSSF compiler and linker hardening." OFF)
option(PROJECT_ENABLE_COVERAGE "Enable code coverage instrumentation." OFF)
set(PROJECT_SANITIZER_FLAGS "" CACHE STRING "Sanitizer compiler and linker flags.")

if(PROJECT_ENABLE_WARNINGS)
  set(_common_warnings
    -Wall
    -Wextra
    -Wpedantic
    -Wshadow
    -Wnon-virtual-dtor
    -Wold-style-cast
    -Wcast-align
    -Wunused
    -Woverloaded-virtual
    -Wconversion
    -Wsign-conversion
    -Wnull-dereference
    -Wdouble-promotion
    -Wformat=2
    -Wimplicit-fallthrough
    -Werror=return-type
    -Werror=date-time
  )

  set(_gcc_warnings
    -Wmisleading-indentation
    -Wduplicated-cond
    -Wduplicated-branches
    -Wlogical-op
    -Wuseless-cast
    -Wsuggest-override
  )

  set(_clang_warnings
    -Wdangling
    -Wdangling-gsl
  )

  target_compile_options(project_warnings INTERFACE
    $<$<CXX_COMPILER_ID:GNU,Clang,AppleClang>:${_common_warnings}>
    $<$<CXX_COMPILER_ID:GNU>:${_gcc_warnings}>
    $<$<CXX_COMPILER_ID:Clang,AppleClang>:${_clang_warnings}>
  )

  if(PROJECT_WARNINGS_AS_ERRORS)
    target_compile_options(project_warnings INTERFACE
      $<$<CXX_COMPILER_ID:GNU,Clang,AppleClang>:-Werror>
    )
  endif()
endif()

# Strip absolute source paths for reproducible builds.
target_compile_options(project_options INTERFACE
  $<$<CXX_COMPILER_ID:GNU,Clang,AppleClang>:-ffile-prefix-map=${CMAKE_SOURCE_DIR}=.>
)

# Enable ABI-compatible standard library hardening across Debug and Release builds.
if(PROJECT_ENABLE_STL_HARDENING)
  target_compile_definitions(project_options INTERFACE
    _GLIBCXX_ASSERTIONS
    _LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_EXTENSIVE
  )
endif()

# Enable OpenSSF production hardening flags on optimized builds.
if(PROJECT_ENABLE_HARDENING)
  # Use position-independent code for both executables (PIE) and shared libraries (PIC).
  set(CMAKE_POSITION_INDEPENDENT_CODE ON)

  target_compile_options(project_options INTERFACE
    $<$<CXX_COMPILER_ID:GNU,Clang,AppleClang>:
      -U_FORTIFY_SOURCE
      -D_FORTIFY_SOURCE=3
      -fstack-protector-strong
      -fstack-clash-protection
      -ftrivial-auto-var-init=zero
      -fstrict-flex-arrays=3
    >
  )

  if(CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|AMD64)$")
    target_compile_options(project_options INTERFACE -fcf-protection=full)
  elseif(CMAKE_SYSTEM_PROCESSOR MATCHES "^(aarch64|ARM64)$")
    target_compile_options(project_options INTERFACE -mbranch-protection=standard)
  endif()

  target_link_options(project_options INTERFACE
    $<$<PLATFORM_ID:Linux>:
      -Wl,-z,relro
      -Wl,-z,now
      -Wl,-z,noexecstack
    >
    $<$<AND:$<PLATFORM_ID:Linux>,$<STREQUAL:$<TARGET_PROPERTY:TYPE>,EXECUTABLE>>:-pie>
  )
endif()

# Apply sanitizer flags when configured by a preset.
if(PROJECT_SANITIZER_FLAGS)
  separate_arguments(_san_list UNIX_COMMAND "${PROJECT_SANITIZER_FLAGS}")
  target_compile_options(project_options INTERFACE ${_san_list})
  target_link_options(project_options INTERFACE ${_san_list})
endif()

# Apply coverage instrumentation flags when configured by the coverage preset.
if(PROJECT_ENABLE_COVERAGE)
  if(CMAKE_CXX_COMPILER_ID STREQUAL "GNU")
    target_compile_options(project_options INTERFACE --coverage -O0 -g)
    target_link_options(project_options INTERFACE --coverage)
  elseif(CMAKE_CXX_COMPILER_ID MATCHES "Clang")
    target_compile_options(project_options INTERFACE -fprofile-instr-generate -fcoverage-mapping -O0 -g)
    target_link_options(project_options INTERFACE -fprofile-instr-generate -fcoverage-mapping)
  endif()
endif()
```

---

### 5.5 `nix/parts/cpp.nix` (Composable `flake-parts` Module and `cc-wrapper` Trap Fix)

```nix
# Composable flake-parts module owned by template-cpp.
# Child templates add nix/parts/<child>.nix to extend packages and formatters.
{ ... }:
{
  perSystem =
    { pkgs, lib, ... }:
    let
      llvm = pkgs.llvmPackages_21 or pkgs.llvmPackages_20 or pkgs.llvmPackages;
      cppTools = with pkgs; [
        # Build and compilation cache
        cmake
        ninja
        pkg-config
        ccache
        sccache

        # Compilers and LLVM tools
        gcc
        llvm.clang
        llvm.clang-tools # clang-format, clang-tidy, clangd
        llvm.llvm        # llvm-cov, llvm-profdata

        # Static analysis, complexity, and ABI checks
        cppcheck
        codechecker
        python3Packages.lizard
        libabigail

        # Security, policy, secrets, and supply chain
        checksec
        conftest
        betterleaks
        semgrep
        trivy
        syft

        # Testing, coverage, and fuzzing
        gtest
        catch2_3
        gcovr
        aflplusplus

        # CMake formatter
        gersemi
      ];
    in
    {
      # Configure treefmt-nix with clang-format and gersemi.
      treefmt = {
        programs.clang-format = {
          enable = true;
          package = llvm.clang-tools;
        };

        settings.formatter.gersemi = {
          command = lib.getExe pkgs.gersemi;
          options = [ "-i" ];
          includes = [
            "CMakeLists.txt"
            "**/CMakeLists.txt"
            "*.cmake"
          ];
        };
      };

      # Disable cc-wrapper fortify in devShell so Debug (-O0) and ASan work cleanly.
      # Production derivations (packages.default) keep full Nixpkgs hardening enabled.
      devShells.cpp = pkgs.mkShell {
        name = "cpp-dev";
        packages = cppTools;
        hardeningDisable = [ "fortify" ];

        shellHook = ''
          export CMAKE_CXX_COMPILER_LAUNCHER="ccache"
        '';
      };
    };
}
```

---

### 5.6 `scripts/verify-cpp.sh` (*Silent-on-Success* Orchestrator for C++ Gates)

```bash
#!/usr/bin/env bash
# Run layered C++ verification gates with silent-on-success output.
# Usage: scripts/verify-cpp.sh [--lint|--unit|--sanitizers|--security|--fuzz|--abi|--all]

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT_TYPE="${PROJECT_TYPE:-executable}" # executable | library | header-only
BUILD_ROOT="${ROOT_DIR}/build"
MAX_ERROR_LINES=80

run_gate() {
  local label="$1"
  shift
  local log_file
  log_file="$(mktemp)"
  if "$@" >"${log_file}" 2>&1; then
    rm -f "${log_file}"
    printf '[PASS] %s\n' "${label}"
  else
    local rc=$?
    printf '[FAIL] %s (exit %d)\n' "${label}" "${rc}" >&2
    printf 'Command: %s\n' "$*" >&2
    tail -n "${MAX_ERROR_LINES}" "${log_file}" >&2
    rm -f "${log_file}"
    return "${rc}"
  fi
}

gate_lint() {
  run_gate "format (clang-format + gersemi)" nix fmt -- --fail-on-change
  run_gate "cmake configure (debug)" cmake --preset debug
  run_gate "compile strict (-Werror)" cmake --build --preset debug
  run_gate "clang-tidy" run-clang-tidy -p "${BUILD_ROOT}/debug" -quiet "^${ROOT_DIR}/src/"
  run_gate "cppcheck" cppcheck \
    --project="${BUILD_ROOT}/debug/compile_commands.json" \
    --enable=warning,performance,portability \
    --error-exitcode=1 \
    --inline-suppr \
    --suppress=missingIncludeSystem \
    --suppress="*:*/_deps/*" \
    --quiet
  run_gate "complexity (lizard)" lizard -C 15 -L 80 -a 6 "${ROOT_DIR}/src"
}

gate_unit() {
  run_gate "cmake configure (debug)" cmake --preset debug
  run_gate "build (debug)" cmake --build --preset debug
  run_gate "ctest (debug)" ctest --preset debug
}

gate_sanitizers() {
  run_gate "cmake configure (asan-ubsan)" cmake --preset asan-ubsan
  run_gate "build (asan-ubsan)" cmake --build --preset asan-ubsan
  run_gate "ctest (asan-ubsan)" ctest --preset asan-ubsan
  run_gate "cmake configure (tsan)" cmake --preset tsan
  run_gate "build (tsan)" cmake --build --preset tsan
  run_gate "ctest (tsan)" ctest --preset tsan
}

gate_security() {
  run_gate "secrets (betterleaks)" betterleaks dir "${ROOT_DIR}" --no-banner
  run_gate "cmake configure (release-hardened)" cmake --preset release-hardened
  run_gate "build (release-hardened)" cmake --build --preset release-hardened

  if [[ "${PROJECT_TYPE}" != "header-only" ]]; then
    local target_bin
    target_bin="$(find "${BUILD_ROOT}/release-hardened" -maxdepth 3 -type f -executable ! -name '*.so*' | head -n 1 || true)"
    if [[ -n "${target_bin}" ]]; then
      run_gate "checksec + OPA policy" bash -c \
        "checksec --file='${target_bin}' --format=json | conftest test -p '${ROOT_DIR}/policy/cpp' -"
    fi
  fi

  run_gate "policy (presets + clang-tidy)" conftest test -p "${ROOT_DIR}/policy/cpp" \
    "${ROOT_DIR}/CMakePresets.base.json" "${ROOT_DIR}/CMakePresets.json" "${ROOT_DIR}/.clang-tidy"
  run_gate "SBOM + CVE (trivy)" trivy fs --scanners vuln,misconfig --severity HIGH,CRITICAL --exit-code 1 "${ROOT_DIR}"
  run_gate "cmake configure (debug for CSA)" cmake --preset debug
  run_gate "CodeChecker (CSA)" bash -c \
    "CodeChecker analyze '${BUILD_ROOT}/debug/compile_commands.json' --analyzers clangsa --output '${BUILD_ROOT}/codechecker' && CodeChecker parse '${BUILD_ROOT}/codechecker' --export text"
}

gate_fuzz() {
  run_gate "cmake configure (fuzz)" cmake --preset fuzz
  run_gate "build (fuzz)" cmake --build --preset fuzz
  run_gate "libFuzzer smoke run" bash -c \
    "for bin in '${BUILD_ROOT}/fuzz/fuzz/'*; do [[ -x \"\${bin}\" ]] && \"\${bin}\" -max_total_time=15; done"
}

gate_abi() {
  if [[ "${PROJECT_TYPE}" != "library" ]]; then
    return 0
  fi
  run_gate "ABI diff (libabigail)" abidiff --drop-private-types \
    "${ROOT_DIR}/abi/baseline.xml" \
    "$(find "${BUILD_ROOT}/release-hardened" -name 'lib*.so*' | head -n 1)"
}

MODE="${1:---all}"
case "${MODE}" in
  --lint)       gate_lint ;;
  --unit)       gate_unit ;;
  --sanitizers) gate_sanitizers ;;
  --security)   gate_security ;;
  --fuzz)       gate_fuzz ;;
  --abi)        gate_abi ;;
  --all)
    gate_lint
    gate_unit
    gate_sanitizers
    gate_security
    gate_fuzz
    gate_abi
    ;;
  *)
    printf 'Usage: %s [--lint|--unit|--sanitizers|--security|--fuzz|--abi|--all]\n' "$0" >&2
    exit 2
    ;;
esac
```

---

### 5.7 `.agents/stack-cpp.md` (Executable Rules for AI Agents)

```markdown
# C++ Stack Rules (template-cpp)

## Mandatory Engineering Constraints
1. Use C++23 (`-std=c++23`) with zero compiler extensions.
2. Never use raw `new`, `delete`, `malloc`, or `free`. Use RAII (`std::unique_ptr`, `std::make_unique`, STL containers).
3. Never use C-style casts `(T)x`. Use `static_cast`, `std::bit_cast`, or explicit conversions.
4. Never return or store `std::string_view` or `std::span` bound to a temporary or local object.
5. Check `std::optional` and `std::expected` before access. Never call unchecked `*opt` or `.value()` without validation.
6. Mark error-returning functions `[[nodiscard]]` and single-argument constructors `explicit`.
7. Follow the Rule of Zero. If you declare one special member function, declare all five explicitly.
8. Never write `using namespace` in headers. Mark free functions defined in headers `inline` or `constexpr`.
9. Never edit generated files under `build/`. Re-run `cmake --preset <name>` after adding or removing source files so `compile_commands.json` stays current.
10. Never silence warnings by disabling flags in `.clang-tidy`, `cmake/Hardening.cmake`, or `CMakePresets.base.json`.

## Verification Loop
- Run `./scripts/verify-cpp.sh --lint` and `./scripts/verify-cpp.sh --unit` after each edit batch.
- Run `./scripts/verify-cpp.sh --sanitizers` before completing any task.
- Run `./scripts/verify-cpp.sh --all` before opening a pull request.
```
