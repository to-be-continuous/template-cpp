# Implementation Plan — `template-cpp`

> Based on the state-of-the-art analysis [docs/STATE_OF_THE_ART.md](docs/STATE_OF_THE_ART.md), the harness engineering base (`template-base`), and the conventions from `template-ansible` and `nix-template`.

## 1. Goal and Inheritance Contract (3 Layers)

`template-cpp` is a strict Copier template for any modern C++ project (**C++23 by default, C++20 as an option**) (`executable`, `library`, or `header-only`):

- **Inherits from `template-base`** through Copier layering without submodules and with **zero file conflicts**.
- **Supports child templates** (`template-qt-cpp`, `template-grpc-cpp`, `template-cuda-cpp`, `template-embedded-cpp`) through dedicated additive extension points.

| Layer | Copier Answers File | Role |
|---|---|---|
| 1. `template-base` | `.copier-answers.yml` | Generic harness (AGENTS, hooks, worktrees, `verify.sh`) |
| 2. `template-cpp` | `.copier-answers.cpp.yml` | CMake/Ninja toolchain, Nix `flake-parts`, Clang/GCC, hardened STL, sanitizers, SAST |
| 3. `template-<techno>-cpp` | `.copier-answers.<techno>-cpp.yml` | Domain extensions (Qt6, gRPC/Protobuf, CUDA, dedicated policy rules) |

### Guaranteed Inheritance Mechanisms
1. **Modular Nix `flake-parts` (`nix/parts/`)**: `flake.nix` loads `nix/parts/*.nix` automatically (`00-harness.nix`, `10-cpp.nix`, then `20-<techno>.nix` from a child template). `00-harness.nix` exposes `perSystem.harness.{mkShell,packages,nativeBuildInputs,buildInputs,env,shellHook,hardeningDisable}`.
2. **Decoupled `CMakePresets.json`**: `template-cpp` manages `cmake/presets/cpp-base.json` (hidden and public presets `clang-*`, `gcc-*`). `CMakePresets.json` loads it with `"include"`. A child template can then inherit presets with `"inherits"` without `copier update` conflicts.
3. **Composable CMake `INTERFACE` targets**: `cmake/CompilerWarnings.cmake`, `cmake/Hardening.cmake` (OpenSSF and hardened STL `_GLIBCXX_ASSERTIONS` / `_LIBCPP_HARDENING_MODE_EXTENSIVE`), `cmake/Sanitizers.cmake`, `cmake/Coverage.cmake`, `cmake/Performance.cmake`.
4. **Additive verification hooks (`scripts/verify.d/{lint,unit,security,deep,perf}/*.sh`)** and **extensible policies (`policy/*.rego`, `policy/semgrep-*.yml`)**.
5. **Collision-free agent rules and ignore rules**: `.agents/stack-cpp.md` and `.gitignore.d/10-cpp.ignore` (merged idempotently into `.git/info/exclude`).
6. **`include_starter_code` option** (`bool`, default `true`): lets a child template add its own application skeleton without overwriting files in `include/` or `src/`.

## 2. Copier Variables (`copier.yml`)

- `_subdirectory: template`
- `_templates_suffix: .jinja`
- `_answers_file: .copier-answers.cpp.yml`
- `project_type`: `executable` | `library` | `header-only` (default `executable`)
- `project_name`: `str` validated against `^[a-z][a-z0-9_-]*$`
- `cpp_namespace`: `str` validated against `^[a-z][a-z0-9_]*$`
- `project_description`: `str`
- `author`: `str` (default `Pythonpoison48`)
- `license`: `str` (default `MIT`)
- `default_branch`: `str` (default `main`)
- `cpp_standard`: `"23"` | `"20"` (default `"23"`)
- `test_framework`: `gtest` | `catch2` | `doctest` (default `gtest`)
- `include_starter_code`: `bool` (default `true`)
- `ci_provider`: `both` | `github` | `gitlab` | `none` (default `both`)
- `binary_cache`: `cachix` | `attic` | `harmonia` | `niks3` | `none` (default `cachix`)

## 3. Repository and Generated File Tree

```text
template-cpp/
├── copier.yml
├── LICENSE
├── PLAN.md
├── README.md
├── docs/STATE_OF_THE_ART.md
├── .gitignore
├── .github/
│   ├── workflows/test-template.yml
│   └── zizmor.yml
├── tests/test_template.py
└── template/
    ├── {{ _copier_conf.answers_file }}.jinja
    ├── .agents/stack-cpp.md.jinja
    ├── .clang-format
    ├── .clang-tidy.jinja
    ├── .envrc
    ├── .gitignore.d/10-cpp.ignore
    ├── .yamllint.yml
    ├── CMakeLists.txt.jinja
    ├── CMakePresets.json.jinja
    ├── LICENSE.jinja
    ├── README.md.jinja
    ├── statix.toml
    ├── flake.nix.jinja
    ├── nix/parts/
    │   ├── 00-harness.nix
    │   └── 10-cpp.nix.jinja
    ├── cmake/
    │   ├── CompilerWarnings.cmake
    │   ├── Coverage.cmake
    │   ├── Hardening.cmake
    │   ├── Sanitizers.cmake
    │   ├── Config.cmake.in.jinja                 (if library or header-only)
    │   └── presets/cpp-base.json.jinja
    ├── include/{{ cpp_namespace }}/core.hpp.jinja (if include_starter_code)
    ├── src/
    │   ├── core.cpp.jinja                        (if include_starter_code && != header-only)
    │   └── main.cpp.jinja                        (if include_starter_code && executable)
    ├── tests/
    │   ├── CMakeLists.txt.jinja                  (if include_starter_code)
    │   └── test_core.cpp.jinja                   (matched to gtest | catch2 | doctest)
    ├── fuzz/
    │   ├── CMakeLists.txt.jinja                  (if include_starter_code)
    │   └── fuzz_core.cpp.jinja                   (libFuzzer)
    ├── policy/
    │   ├── cpp.rego.jinja
    │   └── semgrep-cpp.yml
    ├── scripts/
    │   ├── check-nixf.sh
    │   ├── verify-cpp.sh.jinja
    │   └── verify.d/{lint,unit,security,deep}/.gitkeep
    ├── .github/                                  (if ci_provider in [github, both])
    │   ├── zizmor.yml
    │   ├── actions/setup-nix-cpp/action.yml.jinja
    │   └── workflows/{ci,lint,unit,security,deep}-cpp.yml.jinja
    └── .gitlab-ci.yml + .gitlab/ci/cpp-*.yml     (if ci_provider in [gitlab, both])
```

## 4. Quality Gate Layers (`./scripts/verify-cpp.sh`)

All gates enforce the **silent-on-success** rule and `NIX_ABORT_ON_WARN=true`.

1. **`--lint`**:
   - Nix/Shell/YAML/CI base: `nix fmt -- --fail-on-change` (includes `clang-format` and `gersemi`), `statix`, `deadnix --fail`, `check-nixf.sh`, `flake-checker`, `shellcheck --severity=style`, `yamllint -s`, `betterleaks dir . --redact`, `gitlab-ci` schema, `actionlint`, `zizmor --persona=pedantic`.
   - C++ static checks: generate `build/clang-debug/compile_commands.json`, run `clang-tidy` (`WarningsAsErrors: '*'`, `bugprone-*`, `cppcoreguidelines-*`, `cert-*`, `clang-analyzer-*`, `modernize-*`, `performance-*`, `concurrency-*`, `misc-include-cleaner`), `cppcheck --enable=warning,style,performance,portability --error-exitcode=1`, and `lizard -l cpp -C 15`.
   - In `header-only` mode: compile a standalone check translation unit (TU) for each public header.
   - Hooks: `scripts/verify.d/lint/*.sh`.
2. **`--unit`**:
   - Build and run `ctest --output-on-failure` with `clang-debug` (with hardened STL active).
   - Build and run `ctest` with `gcc-coverage` and `gcovr` (minimum thresholds: line ≥ 80%, branch ≥ 70% on `src/` and `include/`).
   - Hooks: `scripts/verify.d/unit/*.sh`.
3. **`--security`**:
   - OpenSSF and hardened STL build (`gcc-release-hardened`: `-U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=3`, `-D_GLIBCXX_ASSERTIONS`, `-fstack-protector-strong`, `-fstack-clash-protection`, `-ftrivial-auto-var-init=zero`, `-fstrict-flex-arrays=3`, Full RELRO, PIE/PIC, NX).
   - If the build produces a binary (`executable` or shared `library`): run `checksec --format=json` and check the output with `conftest test --policy policy`.
   - Run `semgrep` with `policy/semgrep-*.yml` (blocks raw `new`/`delete`, `reinterpret_cast`, `const_cast`, unsafe C-style casts, `system()`, `strcpy`/`sprintf`).
   - Run `conftest test --policy policy` on `CMakePresets.json` and metadata.
   - Run `syft dir:. -o cyclonedx-json=sbom-cpp.cdx.json` and `trivy fs` (vulnerabilities, secrets, misconfigurations).
   - Hooks: `scripts/verify.d/security/*.sh`.
4. **`--deep`** (aliases: `--sanitizers` / `--fuzz` / `--abi`):
   - Preset `clang-asan-ubsan` (`-fsanitize=address,undefined -fno-sanitize-recover=all`).
   - Preset `clang-tsan` (`-fsanitize=thread`).
   - Run `valgrind --leak-check=full --error-exitcode=1` on the `clang-debug` test binary.
   - Run `libFuzzer` smoke fuzzing (`-max_total_time=10` on `fuzz_core`).
   - If `project_type == library`: generate an ABI baseline with `abidw` (`libabigail`).
   - Hooks: `scripts/verify.d/deep/*.sh`.
5. **`--perf`**:
   - Presets `clang-benchmark` / `gcc-benchmark` / `clang-profile` / `clang-time-trace` / `clang-pgo-generate` / `clang-pgo-use`.
   - Benchmarks: Google Benchmark (`bench_core`), `ankerl::nanobench` (`bench_nanobench`), `HdrHistogram` Coordinated-Omission latency (`bench_latency`).
   - Deterministic Valgrind `callgrind` (`Ir`, cache/branch misses) and `dhat` heap summary parsing, Clang `-ftime-trace` + `.ninja_log` analysis, `bloaty` + `pahole` binary/padding analysis, Clang vectorization + `llvm-mca` static loop analysis, `perf/summary.json` (OPA validated) and `perf/REPORT.md`.
   - Local scripts under `scripts/perf/` (`run-isolated-bench.sh`, `compare-benchmarks.py`, `detect-changepoints.py`, `profile-cpu.sh`, `profile-memory.sh`, `optimize-pgo-bolt.sh`, `collect-metrics.py`).
   - Hooks: `scripts/verify.d/perf/*.sh`.
6. **`--all`**: runs `--lint`, `--unit`, `--security`, `--deep`, and `--perf`.

## 5. Verified Nix Packages (`nixos-unstable`)

- `00-harness.nix`: shared base (18 verified tools).
- `10-cpp.nix`: `cmake`, `ninja`, `pkgconf`, `ccache`, `gcc15`, `llvmPackages_21.clang`, `clang-tools`, `gersemi`, `cppcheck`, `gcovr`, `python3Packages.lizard`, `valgrind`, `checksec`, `libabigail`, `syft`, plus `gtest` / `catch2_3` / `doctest` based on `test_framework` — with `harness.hardeningDisable = [ "fortify" ];` in the `devShell`.
- `treefmt`: `programs.nixfmt` (`strict = true`), `programs.shfmt`, `programs.taplo`, `programs.clang-format`, `settings.formatter.gersemi`.

## 6. Test and Validation Plan (`tests/test_template.py`)

1. Render `executable` (`test_framework=gtest`, `ci_provider=both`, `cpp_standard=23`).
2. Render `library` (`test_framework=catch2`, `ci_provider=none`, `cpp_standard=20`).
3. Render `header-only` (`test_framework=doctest`, `ci_provider=none`) and render `include_starter_code=false`.
4. **2-layer overlay test** (`template-base` + `template-cpp`, zero conflicts).
5. **3-layer inheritance test** (simulated child with `nix/parts/20-qt.nix`, `scripts/verify.d/lint/50-qt.sh`, `policy/qt.rego`, `.agents/stack-qt.md`, `.gitignore.d/20-qt.ignore`). Run `nix flake update`, `nix flake check`, and `./scripts/verify-cpp.sh --lint`, `--unit`, `--security`, and `--deep`.
