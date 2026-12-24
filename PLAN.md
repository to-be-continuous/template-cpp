# Plan d'implémentation — `template-cpp`

> Basé sur l'état de l'art [docs/STATE_OF_THE_ART.md](docs/STATE_OF_THE_ART.md), sur le socle de *harness engineering* (`template-base`) et sur les conventions établies par `template-ansible` et `nix-template`.

## 1. Objectif et contrat d'héritage (3 couches)

`template-cpp` est un template Copier strict pour tout projet **C++ moderne (C++23 par défaut, C++20 en option)** (`executable`, `library`, ou `header-only`) :

- **Hérite de `template-base`** par superposition Copier sans submodule et avec **zéro conflit de fichiers**.
- **Est héritable par des templates spécialisés** (`template-qt-cpp`, `template-grpc-cpp`, `template-cuda-cpp`, `template-embedded-cpp`) via des points d'extension additifs dédiés.

| Couche | Fichier de réponses Copier | Rôle |
|---|---|---|
| 1. `template-base` | `.copier-answers.yml` | Harness générique (AGENTS, hooks, worktrees, `verify.sh`) |
| 2. `template-cpp` | `.copier-answers.cpp.yml` | Chaîne CMake/Ninja, Nix `flake-parts`, Clang/GCC, STL durcie, sanitizers, SAST |
| 3. `template-<techno>-cpp` | `.copier-answers.<techno>-cpp.yml` | Extensions domaine (Qt6, gRPC/Protobuf, CUDA, règles politiques dédiées) |

### Mécanismes d'héritabilité garantis
1. **Nix `flake-parts` modulaire (`nix/parts/`)** : `flake.nix` charge automatiquement `nix/parts/*.nix` (`00-harness.nix`, `10-cpp.nix`, puis `20-<techno>.nix` fourni par un enfant). `00-harness.nix` expose `perSystem.harness.{mkShell,packages,nativeBuildInputs,buildInputs,env,shellHook,hardeningDisable}`.
2. **`CMakePresets.json` découplé** : `template-cpp` gère `cmake/presets/cpp-base.json` (presets cachés et publics `clang-*`, `gcc-*`). `CMakePresets.json` l'inclut via `"include"` afin qu'un enfant puisse hériter des presets avec `"inherits"` sans conflit `copier update`.
3. **Cibles CMake `INTERFACE` composables** : `cmake/CompilerWarnings.cmake`, `cmake/Hardening.cmake` (OpenSSF + STL durcie `_GLIBCXX_ASSERTIONS` / `_LIBCPP_HARDENING_MODE_EXTENSIVE`), `cmake/Sanitizers.cmake`, `cmake/Coverage.cmake`.
4. **Hooks de vérification additifs (`scripts/verify.d/{lint,unit,security,deep}/*.sh`)** et **politiques extensibles (`policy/*.rego`, `policy/semgrep-*.yml`)**.
5. **Règles agent & ignore sans collision** : `.agents/stack-cpp.md` et `.gitignore.d/10-cpp.ignore` (synchronisé idempotemment dans `.git/info/exclude`).
6. **Option `include_starter_code`** (`bool`, défaut `true`) : permet à un template enfant de poser son propre squelette applicatif sans écrasement dans `include/` ou `src/`.

## 2. Variables Copier (`copier.yml`)

- `_subdirectory: template`
- `_templates_suffix: .jinja`
- `_answers_file: .copier-answers.cpp.yml`
- `project_type`: `executable` | `library` | `header-only` (défaut `executable`)
- `project_name`: `str` validé `^[a-z][a-z0-9_-]*$`
- `cpp_namespace`: `str` validé `^[a-z][a-z0-9_]*$`
- `project_description`: `str`
- `author`: `str` (défaut `Pythonpoison48`)
- `license`: `str` (défaut `MIT`)
- `default_branch`: `str` (défaut `main`)
- `cpp_standard`: `"23"` | `"20"` (défaut `"23"`)
- `test_framework`: `gtest` | `catch2` | `doctest` (défaut `gtest`)
- `include_starter_code`: `bool` (défaut `true`)
- `ci_provider`: `both` | `github` | `gitlab` | `none` (défaut `both`)
- `binary_cache`: `cachix` | `attic` | `harmonia` | `niks3` | `none` (défaut `cachix`)

## 3. Arborescence du dépôt et des fichiers générés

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
    │   ├── Config.cmake.in.jinja                 (si library ou header-only)
    │   └── presets/cpp-base.json.jinja
    ├── include/{{ cpp_namespace }}/core.hpp.jinja (si include_starter_code)
    ├── src/
    │   ├── core.cpp.jinja                        (si include_starter_code && != header-only)
    │   └── main.cpp.jinja                        (si include_starter_code && executable)
    ├── tests/
    │   ├── CMakeLists.txt.jinja                  (si include_starter_code)
    │   └── test_core.cpp.jinja                   (adapté à gtest | catch2 | doctest)
    ├── fuzz/
    │   ├── CMakeLists.txt.jinja                  (si include_starter_code)
    │   └── fuzz_core.cpp.jinja                   (libFuzzer)
    ├── policy/
    │   ├── cpp.rego.jinja
    │   └── semgrep-cpp.yml
    ├── scripts/
    │   ├── check-nixf.sh
    │   ├── verify-cpp.sh.jinja
    │   └── verify.d/{lint,unit,security,deep}/.gitkeep
    ├── .github/                                  (si ci_provider in [github, both])
    │   ├── zizmor.yml
    │   ├── actions/setup-nix-cpp/action.yml.jinja
    │   └── workflows/{ci,lint,unit,security,deep}-cpp.yml.jinja
    └── .gitlab-ci.yml + .gitlab/ci/cpp-*.yml     (si ci_provider in [gitlab, both])
```

## 4. Couches de *quality gates* (`./scripts/verify-cpp.sh`)

Toutes les portes appliquent la règle du **succès silencieux** et `NIX_ABORT_ON_WARN=true`.

1. **`--lint`** :
   - Socle Nix/Shell/YAML/CI (`nix fmt -- --fail-on-change` incluant `clang-format` + `gersemi`, `statix`, `deadnix --fail`, `check-nixf.sh`, `flake-checker`, `shellcheck --severity=style`, `yamllint -s`, `betterleaks dir . --redact`, `gitlab-ci` schema, `actionlint`, `zizmor --persona=pedantic`).
   - Statique C++ : génération `build/clang-debug/compile_commands.json`, `clang-tidy` (`WarningsAsErrors: '*'`, `bugprone-*`, `cppcoreguidelines-*`, `cert-*`, `clang-analyzer-*`, `modernize-*`, `performance-*`, `concurrency-*`, `misc-include-cleaner`), `cppcheck --enable=warning,style,performance,portability --error-exitcode=1`, `lizard -l cpp -C 15`.
   - En mode `header-only`, compilation d'un TU de vérification autonome par en-tête public.
   - Hooks `scripts/verify.d/lint/*.sh`.
2. **`--unit`** :
   - Build & `ctest --output-on-failure` sous `clang-debug` (avec STL durcie activée).
   - Build & `ctest` sous `gcc-coverage` + `gcovr` (seuil ligne ≥ 80 %, branche ≥ 70 % sur `src/` et `include/`).
   - Hooks `scripts/verify.d/unit/*.sh`.
3. **`--security`** :
   - Build durci OpenSSF + STL durcie (`gcc-release-hardened` : `-U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=3`, `-D_GLIBCXX_ASSERTIONS`, `-fstack-protector-strong`, `-fstack-clash-protection`, `-ftrivial-auto-var-init=zero`, `-fstrict-flex-arrays=3`, Full RELRO, PIE/PIC, NX).
   - Si binaire produit (`executable` ou `library` partagée) : `checksec --format=json` validé par `conftest test --policy policy`.
   - `semgrep` sur `policy/semgrep-*.yml` (interdiction `new`/`delete` nus, `reinterpret_cast`, `const_cast`, C-style casts dangereux, `system()`, `strcpy`/`sprintf`).
   - `conftest test --policy policy` sur `CMakePresets.json` et métadonnées.
   - `syft dir:. -o cyclonedx-json=sbom-cpp.cdx.json` + `trivy fs` (vulnérabilités, secrets, misconfig).
   - Hooks `scripts/verify.d/security/*.sh`.
4. **`--deep`** (alias `--sanitizers` / `--fuzz` / `--abi`) :
   - Preset `clang-asan-ubsan` (`-fsanitize=address,undefined -fno-sanitize-recover=all`).
   - Preset `clang-tsan` (`-fsanitize=thread`).
   - `valgrind --leak-check=full --error-exitcode=1` sur le binaire de tests `clang-debug`.
   - Smoke fuzzing `libFuzzer` (`-max_total_time=10` sur `fuzz_core`).
   - Si `project_type == library` : génération baseline ABI avec `abidw` (`libabigail`).
   - Hooks `scripts/verify.d/deep/*.sh`.
5. **`--all`** : exécute `--lint`, `--unit`, `--security`, `--deep`.

## 5. Paquets Nix vérifiés (`nixos-unstable`)

- `00-harness.nix` : socle commun (18 outils vérifiés).
- `10-cpp.nix` : `cmake`, `ninja`, `pkgconf`, `ccache`, `gcc15`, `llvmPackages_21.clang`, `clang-tools`, `gersemi`, `cppcheck`, `gcovr`, `python3Packages.lizard`, `valgrind`, `checksec`, `libabigail`, `syft`, plus `gtest` / `catch2_3` / `doctest` selon `test_framework` — avec `harness.hardeningDisable = [ "fortify" ];` dans le `devShell`.
- `treefmt` : `programs.nixfmt` (`strict = true`), `programs.shfmt`, `programs.taplo`, `programs.clang-format`, `settings.formatter.gersemi`.

## 6. Plan de tests et validation (`tests/test_template.py`)

1. Rendu `executable` (`test_framework=gtest`, `ci_provider=both`, `cpp_standard=23`).
2. Rendu `library` (`test_framework=catch2`, `ci_provider=none`, `cpp_standard=20`).
3. Rendu `header-only` (`test_framework=doctest`, `ci_provider=none`) et rendu `include_starter_code=false`.
4. **Test de superposition 2 couches** (`template-base` + `template-cpp`, zéro conflit).
5. **Test d'héritage 3 couches** (enfant simulé `nix/parts/20-qt.nix`, `scripts/verify.d/lint/50-qt.sh`, `policy/qt.rego`, `.agents/stack-qt.md`, `.gitignore.d/20-qt.ignore`) + exécution réelle `nix flake update`, `nix flake check`, `./scripts/verify-cpp.sh --lint`, `--unit`, `--security`, `--deep`.
