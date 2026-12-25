# template-cpp

Strict, reproducible, and inheritable Copier template for modern **C++23 / C++20** projects (`executable`, `library`, or `header-only`). This template overlays cleanly on top of `template-base` with zero file conflicts and acts as a composable parent layer for domain-specific child templates (`template-qt-cpp`, `template-grpc-cpp`, `template-cuda-cpp`, `template-embedded-cpp`).

## 3-Layer Zero-Conflict Architecture

| Layer | Answers File | Ownership |
| :--- | :--- | :--- |
| 1. `template-base` | `.copier-answers.yml` | Generic harness (`AGENTS.md`, `.gitignore`, `.githooks/`, `lefthook.yml`, `scripts/verify.sh`, worktrees) |
| 2. `template-cpp` | `.copier-answers.cpp.yml` | Modular Nix (`flake-parts`), CMake/Ninja presets, GCC 15 + Clang 21, hardened STL, `clang-tidy`, `cppcheck`, `lizard`, `gcovr`, ASan/UBSan/TSan/Valgrind/libFuzzer, `checksec`, `libabigail`, OPA/Semgrep/Syft/Trivy |
| 3. Child template (e.g. `template-qt-cpp`) | `.copier-answers.qt-cpp.yml` | Child CMake presets (`inherits`), `nix/parts/20-*.nix`, `scripts/verify.d/*/*.sh`, `policy/*.rego`, `policy/semgrep-*.yml`, `.agents/stack-*.md`, `.gitignore.d/20-*.ignore` |

### Inheritability Mechanisms

- **Auto-discovered `flake-parts` modules (`nix/parts/*.nix`)**: `00-harness.nix` defines composable `perSystem.harness.{mkShell,packages,nativeBuildInputs,buildInputs,env,shellHook,hardeningDisable}` options; `10-cpp.nix` provides the C++ toolchain with `hardeningDisable = [ "fortify" ]`; child layers add `20-*.nix` without editing `flake.nix`.
- **Composable CMake presets (`cmake/presets/cpp-base.json`)**: root `CMakePresets.json` includes `cmake/presets/cpp-base.json` so child templates inherit `clang-*` and `gcc-*` presets cleanly with `"inherits"`.
- **Composable CMake `INTERFACE` modules**: `cmake/CompilerWarnings.cmake`, `cmake/Hardening.cmake`, `cmake/Sanitizers.cmake`, `cmake/Coverage.cmake`, and `cmake/Performance.cmake`.
- **Idempotent ignore fragments (`.gitignore.d/*.ignore`)**: synced into `.git/info/exclude` inside the `00-harness.nix` shell hook so layers never conflict on `.gitignore`.
- **Additive verification hooks (`scripts/verify.d/{lint,unit,security,deep,perf}/*.sh`)** and **additive policies (`policy/*.rego`, `policy/semgrep-*.yml`)**.
- **`include_starter_code: false`**: lets child templates provide their own application skeleton cleanly.

## Quality Gates (`./scripts/verify-cpp.sh`)

All gates enforce silent-on-success (`PASS`/`FAIL`) output and `NIX_ABORT_ON_WARN=true`.

1. **`--lint`**: `treefmt` (`nixfmt --strict`, `shfmt`, `taplo`, `clang-format`, `gersemi`), `statix`, `deadnix --fail`, `nixf-tidy`, `flake-checker`, `shellcheck --severity=style`, `yamllint -s`, `betterleaks dir`, `gitlab-ci` schema, `actionlint`, `zizmor --persona=pedantic`, strict `clang-debug` build (`-Werror`), standalone header checks (`header-only`), `clang-tidy` (`WarningsAsErrors: '*'`), `cppcheck`, `lizard`, plus `scripts/verify.d/lint/*.sh`.
2. **`--unit`**: `clang-debug` build and `ctest` (hardened STL enabled), `gcc-coverage` build and `ctest`, `gcovr` coverage gate (line >= 80%, branch >= 70%), plus `scripts/verify.d/unit/*.sh`.
3. **`--security`**: `gcc-release-hardened` OpenSSF build, `checksec` + `conftest` validation (`executable` / `library`), `semgrep` over all `policy/semgrep-*.yml`, `conftest` over all `policy/*.rego`, `syft` CycloneDX SBOM, `trivy fs` scan (SARIF), plus `scripts/verify.d/security/*.sh`.
4. **`--deep`** (aliases `--sanitizers`, `--fuzz`, `--abi`): `clang-asan-ubsan`, `clang-tsan`, `valgrind`, `libFuzzer`, `abidw` (`library`), plus `scripts/verify.d/deep/*.sh`.
5. **`--perf`**: `clang-benchmark` (`bench_core` Google Benchmark, `bench_nanobench`, `bench_latency` HdrHistogram), deterministic Valgrind `callgrind` and `dhat` parsing, `clang-time-trace` compile-time analysis, `bloaty` + `pahole` binary/padding inspection, Clang vectorization + `llvm-mca` static loop analysis, `perf/summary.json` + OPA validation, `perf/REPORT.md`, plus `scripts/verify.d/perf/*.sh` (local profiling helpers under `scripts/perf/`).
6. **`--all`**: runs `--lint`, `--unit`, `--security`, `--deep`, and `--perf` in order.

## Usage with `template-base`

```bash
# 1. Apply the base agent harness
copier copy gh:to-be-continuous/template-base ./my-project \
  -d lint_command="./scripts/verify-cpp.sh --lint" \
  -d test_command="./scripts/verify-cpp.sh --unit"

# 2. Overlay template-cpp (zero file conflicts)
copier copy gh:to-be-continuous/template-cpp ./my-project

# 3. Initialize Git, lock Nix inputs, and install hooks
cd ./my-project
git init && git add .
nix flake update
nix develop --command lefthook install

# 4. Run quality gates
nix develop --command ./scripts/verify-cpp.sh --lint
nix develop --command ./scripts/verify-cpp.sh --unit
nix develop --command ./scripts/verify-cpp.sh --security
nix develop --command ./scripts/verify-cpp.sh --deep
```

## Independent Layer Updates

```bash
copier update -a .copier-answers.yml
copier update -a .copier-answers.cpp.yml
```
