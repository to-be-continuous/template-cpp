# État de l'art C++ (2025–2026) — Conception du template Copier `template-cpp`

> **Objet** : Référentiel technique 2025–2026 pour concevoir `template-cpp`, un template Copier strict et héritable (surcouche de `template-base`, spécialisable en `template-qt-cpp`, `template-grpc-cpp` ou `template-embedded-cpp`), pensé pour le génie logiciel assisté par agents IA (*Harness Engineering*) et la reproductibilité Nix.
>
> **Périmètre** : Applications et bibliothèques C++20/C++23/C++26 sous Linux (toolchains GCC 14–16 et Clang/LLVM 19–22). Chaque outil distingue explicitement le statut *open-source CLI reproductible (Nixpkgs / builds standards)* du statut *commercial, entreprise ou recherche académique*.

---

## 1. Synthèse exécutive

L'écosystème C++ traverse en 2025–2026 sa transformation la plus profonde depuis C++11. Sous la pression conjuguée des recommandations gouvernementales de sûreté mémoire (CISA/FBI), des exigences de chaîne logistique logicielle (SBOM, CRA) et de l'industrialisation des agents IA de codage, la qualité C++ ne repose plus uniquement sur la discipline du développeur. Elle repose sur une chaîne outillée en couches : **compilateur strict + bibliothèque standard durcie + analyse statique multi-moteurs + sanitizers dynamiques + fuzzing continu + politique exécutable**.

### Maturité par discipline en 2026

| Discipline | Niveau de maturité | Socle open-source de référence (2026) | Point d'attention principal |
| :--- | :--- | :--- | :--- |
| **Build, reproductibilité & formatage** | **Élevée** | CMake 3.31/4.x + `CMakePresets.json` + Ninja + Nix (`flake-parts`) + `clang-format` + `gersemi` | Piège `cc-wrapper` Nix (`fortify` impose `-O2` en Debug/ASan) ; modules C++20 encore inégaux |
| **Compilateurs & linting sémantique** | **Élevée** | Clang 20–22 / GCC 14–16 + `clang-tidy` (`misc-include-cleaner`, `cppcoreguidelines-*`, `bugprone-*`, `cert-*`) | Coût CPU de `clang-tidy` sur gros dépôts ; besoin strict de `compile_commands.json` à jour |
| **Analyse statique avancée & ABI** | **Moyenne à élevée** | `cppcheck` 2.16–2.23 (SARIF natif) + `CodeChecker` (CSA) + `lizard` + `libabigail` (`abidiff`) | GCC `-fanalyzer` tout juste amorcé pour C++ (GCC 16) ; écart fort avec les outils commerciaux sur MISRA |
| **Durcissement, SAST, Secrets & Supply Chain** | **Contrastée** | Flags OpenSSF + `_GLIBCXX_ASSERTIONS` / `_LIBCPP_HARDENING_MODE` + `checksec` + `conftest` + `betterleaks` + `Trivy`/`Syft` | SAST OSS C++ limité (`Semgrep` CE faible) ; SBOM C++ aveugle aux libs statiques/vendorisées hors Conan/vcpkg/Nix |
| **Analyse dynamique, tests & couverture** | **Très élevée** | `ASan` + `UBSan` + `LSan` + `TSan` + `GoogleTest`/`Catch2 v3` + `gcovr` 8 / `llvm-cov` (MC/DC) | `MSan` exige toute la chaîne + `libc++` instrumentée (très coûteux sous Nix) |
| **Fuzzing, PBT & mutation testing** | **Élevée (fuzzing) / Moyenne (mutation)** | `libFuzzer` + Google `FuzzTest` + `AFL++` ; `Mull` (LLVM 16–23) | `FuzzTest` et `Mull` absents en paquets autonomes standards Nixpkgs ; `dextool` et `RapidCheck` ralentis |
| **Vérification formelle, contrats & Safe C++** | **Émergente / Spécialisée** | `CBMC`, `ESBMC`, `KLEE` ; Contrats C++26 (P2900) ; Profiles WG21 | Rejet initial du DIS C++26 fin 2026 ; Safe C++ (Circle/P3390) écarté par WG21 ; `CBMC`/`ESBMC` limités sur la STL lourde |
| **Harness Engineering pour agents IA** | **En structuration** | Portes vérifiées silencieuses (`verify.d/`), `compile_commands.json`, `CMakePresets` hérités, règles `.agents/stack-cpp.md` | Les LLM génèrent facilement des UB silencieux ou des vues pendantes sans garde-fous compilateur + ASan/UBSan |

### Ruptures structurantes 2025–2026

1. **C++23 devenu la base de production** : Clang 20–22 (sortis entre mars 2025 et février 2026) et GCC 14–16 offrent une couverture mature de `-std=c++23` (`std::expected`, `std::print`, `std::mdspan`, déduction de `this`, `std::ranges` complété). Pour `template-cpp`, **C++23** est le défaut pragmatique en 2026 (avec option C++20 pour les écosystèmes contraints et opt-in expérimental C++26).
2. **Turbulences autour de C++26 (Contrats P2900, Profiles et réflexion)** : C++26 embarque des avancées majeures (réflexion à la compilation, `std::execution`, contrats P2900, durcissement normatif de la STL P3471). Fin 2026, le premier vote ISO *Draft International Standard* (DIS) de C++26 a toutefois été rejeté — un précédent historique — en raison de désaccords profonds sur la maturité des contrats P2900. Lors de la réunion WG21 de Búzios (novembre 2026), le comité a conservé les contrats en ajoutant notamment le spécificateur `pre<enforced>(p)` pour garantir l'exécution de préconditions critiques, puis a relancé le processus de vote. En parallèle, WG21 a écarté le dialecte *Safe C++* (Sean Baxter / Circle, P3390) au profit des **C++ Safety Profiles**, encore en spécification.
3. **Bibliothèque standard durcie utilisable dès aujourd'hui en production** : Sans attendre C++26, le durcissement de la STL transforme les accès hors bornes (`std::vector::operator[]`, `std::span`, `std::string_view`, `std::optional` vide) en arrêts contrôlés (*fail-fast*) pour un surcoût mesuré autour de **0,3 %** en production (retours d'expérience Google sur `libc++` et déploiements `libstdc++`). Les macros `-D_GLIBCXX_ASSERTIONS` (GCC/`libstdc++`) et `-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_EXTENSIVE` (ou `_FAST`, Clang/`libc++`) préservent l'ABI et constituent un gain immédiat de sûreté.
4. **Modules C++20 : compilables, mais écosystème encore asymétrique** : CMake (3.28 à 4.x) supporte nativement `FILE_SET TYPE CXX_MODULES` avec Ninja, Clang 17–22 (`clang-scan-deps`, `-fmodules-driver` expérimental) et GCC 14–16. Cependant, l'interopérabilité avec les bibliothèques tierces, la distribution binaire, les analyseurs statiques (`cppcheck`, `IWYU`, certaines passes `clang-tidy`) et les caches distribués (`sccache`/`ccache`) reste inégale. `template-cpp` doit donc **conserver les en-têtes classiques par défaut** tout en préparant la structure CMake 4 pour un opt-in modules propre.
5. **Convergence vers SARIF et diagnostics de durée de vie** : GCC 15 a déprécié le format JSON hérité et GCC 16 standardise totalement ses diagnostics machine sur **SARIF 2.1.0** (accompagné de `sarif-replay`). `cppcheck` supporte `--output-format=sarif` nativement depuis la version 2.16. `clang-tidy` introduit l'export natif `--experimental-sarif-export`. Enfin, Clang fait progresser l'analyse intra-procédurale `-Wlifetime-safety` (détection statique des références pendantes via `[[clang::lifetimebound]]`, `gsl::Owner` et `gsl::Pointer`).

---

## 2. Taxonomie détaillée (8 catégories)

### Catégorie 1 — Build systems, gestion des dépendances, reproductibilité Nix et formatage

#### Systèmes de build

- **CMake 3.31 / 4.x + Ninja + `CMakePresets.json`** *(Open-source CLI — Nixpkgs : `cmake`, `ninja`)* : Standard industriel incontournable. **CMake 4.0** supprime les couches de compatibilité antérieures à 3.5 et clarifie le graphe de dépendances des modules C++20 (`FILE_SET TYPE CXX_MODULES`). Les schémas `CMakePresets.json` (version 6 pour une compatibilité large IDE/CI, jusqu'à la version 12 dans CMake 4.4 avec `--presets-file` et résolution stable de `${fileDir}`) permettent le découpage multi-fichiers via `"include"` et `"inherits"`. L'activation systématique de `CMAKE_EXPORT_COMPILE_COMMANDS=ON` avec le générateur **Ninja** produit la base `compile_commands.json` indispensable à `clangd`, `clang-tidy`, `cppcheck`, `CodeChecker`, `IWYU` et aux agents IA.
- **Meson** *(Open-source CLI — Nixpkgs : `meson`, `ninja`)* : Syntaxe lisible, non Turing-complète, rapide, excellent support de `pkg-config`, `compile_commands.json` généré d'office et options sanitizers intégrées (`-Db_sanitize=address,undefined`). Moins universel que CMake pour les écosystèmes enfants comme Qt ou gRPC/Protobuf complexes.
- **Bazel** *(Open-source CLI — Nixpkgs : `bazel`)* : Référence pour les très grands monorepos polyglottes à builds hermétiques et cache distant (utilisé nativement par Abseil, GoogleTest, FuzzTest). Coût d'adoption élevé pour un template Copier léger ; l'interopérabilité avec `compile_commands.json` nécessite des outils tiers (`hedron_compile_commands` ou `refresh_compile_commands`).

#### Gestion des dépendances : Conan 2, vcpkg vs Nixpkgs natif

- **Nixpkgs natif (`flake-parts` + `pkg-config` / hooks CMake)** *(Open-source CLI — Nixpkgs)* : Dans un écosystème déjà piloté par Nix (`template-base`), Nixpkgs fournit directement les compilateurs, les bibliothèques (`fmt`, `nlohmann_json`, `abseil-cpp`, `gtest`, `catch2_3`, `grpc`, `qt6`) et leurs graphes de dépendances complets, sans réseau durant la compilation.
  - **Piège critique du `cc-wrapper` Nixpkgs** : Par défaut, le wrapper de compilateur Nix active des options de durcissement (`fortify`, `stackprotector`, etc.). En particulier, `fortify` injecte `-D_FORTIFY_SOURCE=2/3` et **force silencieusement `-O2`**, ce qui invalide `-DCMAKE_BUILD_TYPE=Debug` (`-O0`) et peut perturber `ASan`/`UBSan`. **Remède obligatoire** : dans le `devShell` (développement, Debug, Sanitizers), désactiver explicitement `hardeningDisable = [ "fortify" ];` (ou `NIX_HARDENING_ENABLE = "";` si le CMake gère intégralement ses flags par preset) afin que les presets CMake contrôlent seuls l'optimisation et le durcissement ; conserver en revanche le durcissement complet dans la dérivation de packaging production (`packages.default`).
- **Conan 2** *(Open-source CLI — Nixpkgs : `conan`)* : Référence multiplateforme hors Nix. L'architecture v2 (`CMakeDeps`, `CMakeToolchain`, `conan.lock`) garantit le verrouillage précis des graphes de dépendances binaires et facilite la génération de SBOM fiables.
- **vcpkg (mode Manifest `vcpkg.json`)** *(Open-source CLI — Nixpkgs : `vcpkg`)* : Très bien intégré à CMake (`CMAKE_TOOLCHAIN_FILE`) et aux environnements Windows/MSVC/Linux. Moins naturel dans une build Nix hermétique en raison des téléchargements sources/ports durant la configuration.
- **Stratégie recommandée pour `template-cpp`** : **Nixpkgs natif par défaut** pour la reproductibilité totale en local et en CI, avec `find_package(... REQUIRED)` standard dans `CMakeLists.txt` (sans chemins codés en dur), afin qu'un projet consommateur puisse basculer ou cohabiter proprement avec Conan 2 ou vcpkg via un toolchain file CMake sans réécrire le build.

#### Formatage, cache de compilation et builds reproductibles

- **`clang-format`** *(Open-source CLI — Nixpkgs : `clang-tools`)* : Standard absolu pour C/C++ (`.cpp`, `.hpp`, `.h`, `.cppm`). Intégré nativement dans `treefmt-nix` via `programs.clang-format.enable = true`.
- **`gersemi` vs `cmake-format`** :
  - **`gersemi`** *(Open-source CLI, Python — Nixpkgs : `gersemi`)* : Activement maintenu, inspiré de `black`, opinionated, gère la syntaxe CMake moderne (`block()`, `FILE_SET`). **Choix recommandé** pour `template-cpp`. À noter : `treefmt-nix` expose nativement `programs.cmake-format`, donc `gersemi` s'intègre proprement dans `treefmt-nix` via un bloc déclaratif `settings.formatter.gersemi`.
  - **`cmake-format`** (`cheshirekow/cmake_format`, Nixpkgs : `cmake-format`) : Pratiquement non maintenu depuis plusieurs années ; échoue ou formate mal les constructions CMake récentes. **À éviter** pour les nouveaux projets.
  - **`cmakefmt`** *(émergent, Rust)* : Alternative rapide compatible avec d'anciennes configurations `cmake-format`, encore jeune dans Nixpkgs.
- **`treefmt-nix`** *(Open-source — Flake input `numtide/treefmt-nix`)* : Orchestre `clang-format`, `gersemi` et les formateurs hérités de `template-base` (Nix, Markdown, YAML, Shell) derrière une seule commande (`nix fmt`) et un contrôle CI (`nix flake check`).
- **Cache de compilation (`ccache` / `sccache`)** *(Open-source CLI — Nixpkgs : `ccache`, `sccache`)* : Activable via `CMAKE_CXX_COMPILER_LAUNCHER`. `ccache` excelle en local (cache disque rapide, support C/C++ mature) ; `sccache` (Mozilla, Rust) s'impose en CI grâce aux backends distants (S3, GCS, Redis, GitHub Actions Cache).
- **Builds reproductibles** : Injecter `-ffile-prefix-map=${CMAKE_SOURCE_DIR}=.` (évite les chemins absolus dans les binaires et symboles DWARF), respecter `SOURCE_DATE_EPOCH` et éviter les macros `__DATE__` / `__TIME__` (détectables via `-Werror=date-time`).

---

### Catégorie 2 — Compilateurs, flags stricts et linting sémantique

#### Compilateurs et drapeaux d'avertissement stricts

En 2026, la double validation **GCC (14–16)** et **Clang (20–22)** reste un multiplicateur de qualité peu coûteux : chaque compilateur détecte des classes de bogues que l'autre laisse passer.

- **Socle commun GCC + Clang (cible `INTERFACE` dédiée au projet, jamais propagée aux en-têtes tiers inclus en `SYSTEM`)** :
  `-Wall -Wextra -Wpedantic -Wshadow -Wnon-virtual-dtor -Wold-style-cast -Wcast-align -Wunused -Woverloaded-virtual -Wconversion -Wsign-conversion -Wnull-dereference -Wdouble-promotion -Wformat=2 -Wimplicit-fallthrough -Werror=return-type -Werror=date-time` (et `-Werror` activé par preset CI/lint, désactivable localement pendant le prototypage).
- **Compléments GCC** : `-Wmisleading-indentation -Wduplicated-cond -Wduplicated-branches -Wlogical-op -Wuseless-cast -Wsuggest-override`.
- **Compléments Clang (20–22)** : `-Wlifetime-safety` (ou groupes granulaires `-Wdangling`, `-Wdangling-gsl` selon la version exacte de Clang disponible dans Nixpkgs) pour repérer statiquement les retours d'adresses pile et références pendantes annotées par `[[clang::lifetimebound]]`, `gsl::Owner` et `gsl::Pointer`.
- **Diagnostics SARIF natifs** :
  - GCC 15/16 : `-fdiagnostics-add-output=sarif` (ou `-fdiagnostics-format=sarif-file` sur GCC 14/15), le format JSON hérité étant retiré dans GCC 16.
  - Clang : `-fdiagnostics-format=sarif` (en évolution selon les versions LLVM).

#### Linting sémantique : `clang-tidy`, IWYU et `cpplint`

- **`clang-tidy`** *(Open-source CLI — Nixpkgs : `clang-tools`)* : Pilier central du linting C++ moderne. Opère sur l'AST complet via `compile_commands.json`, propose des corrections automatiques (`--fix`) et supporte `WarningsAsErrors` pour les portes CI.
  - **Familles clés à activer de manière sélective** :
    - `bugprone-*` : pièges subtils (`use-after-move`, `unchecked-optional-access`, `narrowing-conversions`, `dangling-handle`, `suspicious-stringview-data-usage`).
    - `cppcoreguidelines-*` : application pragmatique des C++ Core Guidelines (propriété RAII, proscription des casts C, initialisation explicite).
    - `cert-*` : règles SEI CERT C++ orientées sûreté et sécurité.
    - `clang-analyzer-*` : pont direct vers le moteur symbolique du Clang Static Analyzer (hors passes trop lentes).
    - `modernize-*` : idiomes C++20/23 (`use-override`, `use-nullptr`, `use-nodiscard`, `use-emplace`, `pass-by-value`), en désactivant les règles stylistiques discutables (`modernize-use-trailing-return-type`).
    - `performance-*` : copies inutiles, passages par référence constante, mouvements manquants.
    - `concurrency-*` : primitives de synchronisation non thread-safe.
    - `misc-*` : dont **`misc-include-cleaner`** (moteur `clang-include-cleaner` partagé avec `clangd`, mature dans Clang 19–22) qui détecte les `#include` inutilisés ou transitifs sans nécessiter une passe de build séparée.
  - **SARIF** : Support natif apparu dans LLVM récent via `--experimental-sarif-export=<fichier>` ; en cas de version LLVM plus ancienne dans un canal Nix stable, le convertisseur Rust `clang-tidy-sarif` ou l'orchestrateur `CodeChecker` assure une sortie SARIF 2.1.0 fiable.
- **`include-what-you-use` (IWYU)** *(Open-source CLI — Nixpkgs : `include-what-you-use`)* : Activement maintenu en parité stricte avec chaque version majeure de Clang (IWYU 0.26 pour Clang 22 en mars 2026 ; IWYU 0.27 pour Clang 23 en octobre 2026). Supérieur à `misc-include-cleaner` sur deux points : fichiers de mapping `.imp` pour les bibliothèques tierces complexes (Qt, Boost) et conversion automatique en déclarations anticipées (*forward declarations*) via `fix_includes.py`. Plus lourd en CI (passe compilateur dédiée). **Verdict** : privilégier `misc-include-cleaner` dans `template-cpp` par défaut, et réserver IWYU aux templates enfants lourds (`template-qt-cpp`) ou aux audits d'hygiène de compilation.
- **`cpplint`** *(Open-source CLI — Nixpkgs : `cpplint`)* : Analyseur syntaxique historique par expressions régulières issu du guide de style Google. Aucune compréhension de l'AST, du préprocesseur ou des types ; largement redondant et inférieur au couple `clang-format` + `clang-tidy`. **Verdict : ne pas retenir** dans `template-cpp`.

---

### Catégorie 3 — Analyse statique avancée, détection de bugs et métriques

#### Outils open-source CLI

- **`cppcheck` (2.16–2.23)** *(Open-source CLI, GPLv3 — Nixpkgs : `cppcheck`)* : Analyseur statique complémentaire de Clang, basé sur son propre analyseur symbolique *ValueFlow*. Très actif en 2025–2026 (jusqu'à la version 2.23 fin 2026 avec migration PCRE2).
  - **Atouts clés** : Consomme directement `--project=build/<preset>/compile_commands.json`, génère du **SARIF natif** depuis la 2.16 via `--output-format=sarif`, ne nécessite pas de compilateur spécifique et repère des défauts de flux de valeurs complémentaires à Clang.
  - **Limites** : Moins précis que Clang sur les templates C++20/23 très avancés ; la couverture MISRA C++ complète appartient à l'édition commerciale *Cppcheck Premium*. Sous Nixpkgs, veiller à bien passer `--suppress=*:${NIX_STORE}/*` ou `--suppress=missingIncludeSystem` pour éviter le bruit sur les en-têtes du Nix store.
- **Clang Static Analyzer (CSA) & `CodeChecker` (Ericsson)** *(Open-source CLI, Apache 2.0 — Nixpkgs : `clang-tools`, `codechecker`)* :
  - Le CSA réalise une exécution symbolique sensible aux chemins (*path-sensitive*), incluant l'analyse inter-unités de traduction (CTU, *Cross-Translation Unit*).
  - **`CodeChecker`** remplace avantageusement `scan-build` : il orchestre depuis un seul CLI les moteurs CSA, `clang-tidy`, `cppcheck`, GCC analyzer et Infer, gère l'analyse incrémentale, les baselines de suppression, le diff sur PR et l'export/import **SARIF** (`CodeChecker parse -e sarif` / ingestions SARIF). **Choix fort** pour la couche d'analyse approfondie (gate `--security` ou CI étendue).
- **GCC `-fanalyzer`** *(Open-source CLI — Nixpkgs : `gcc`)* :
  - **Statut critique 2025–2026** : Dans **GCC 14 et GCC 15**, `-fanalyzer` reste officiellement **limité au langage C** (la documentation GNU avertit explicitement que les résultats en C++ ne sont pas fiables). **GCC 16** franchit un cap important en fusionnant un support C++ initial (supergraphe réécrit, suivi des chemins d'exceptions), mais l'écosystème reste encore jeune face au CSA. **Verdict** : ne jamais en faire l'analyseur C++ principal sur GCC 14/15 ; activer uniquement en mode consultatif/opt-in sur GCC 16+.
- **Facebook `Infer`** *(Open-source CLI, MIT — Absent en paquet Nixpkgs standard)* : Analyseur inter-procédural fondé sur la logique de séparation (déréférencements nuls, fuites, *data races*). Supporte C/C++ via interception Clang (et intégrable dans `CodeChecker`), mais son déploiement reproductible sous Nix reste complexe (dépendances OCaml + Clang spécifique). **Verdict** : optionnel / avancé hors socle de base.

#### Outils commerciaux et entreprise (référence comparative)

- **`SonarQube` (CFamily)** *(Commercial — Developer / Enterprise Edition)* : Attention au piège fréquent : **SonarQube Community Edition ne supporte pas C/C++**. Les éditions payantes (Developer/Enterprise) offrent un excellent analyseur CFamily, l'export/ingestion SARIF et une couverture jusqu'à 100 % des 179 règles MISRA C++:2023.
- **`PVS-Studio`** *(Commercial, licence gratuite possible pour projets OSS éligibles)* : Très réputé pour son faible taux de faux positifs sur les bugs logiques C++ subtils, support MISRA/CERT et export SARIF via `plog-converter`.
- **`Coverity` (Black Duck, ex-Synopsys)** *(Commercial, Coverity Scan gratuit pour projets OSS publics)* : Référence industrielle inter-procédurale à grande échelle, support natif MISRA C++:2023 et export SARIF.

#### Métriques de complexité et compatibilité ABI

- **`lizard`** *(Open-source CLI, MIT — Nixpkgs : `python3Packages.lizard`)* : Analyse la complexité cyclomatique (CCN), la longueur des fonctions (NLOC) et le nombre de paramètres sans nécessiter de prétraitement ni d'en-têtes. Idéal comme garde-fou léger anti-dérive pour les agents IA (`lizard -C 15 -L 80 -a 6 src/`).
- **`libabigail` (`abidw` + `abidiff`)** *(Open-source CLI, Apache 2.0/LLVM — Nixpkgs : `libabigail`)* : Indispensable dès que `project_type == library`. `abidw` capture la signature binaire DWARF d'un `.so` en fichier ABIXML versionnable ; `abidiff` compare la nouvelle bibliothèque à la référence et échoue en code retour non nul en cas de rupture ABI (vtable modifiée, réordonnancement de membres, mangling cassé).

---

### Catégorie 4 — Sécurité SAST, durcissement binaire & STL, Policy-as-Code, Secrets et Supply Chain

#### Durcissement compilateur, éditeur de liens et STL (Guide OpenSSF 2025–2026)

Le *Compiler Options Hardening Guide for C and C++* de l'OpenSSF établit la ligne de base de production :

1. **Durcissement de la bibliothèque standard (ABI-compatible, surcoût < 1 %)** :
   - **GCC / `libstdc++`** : `-D_GLIBCXX_ASSERTIONS` (vérifie les bornes de `std::vector`, `std::string`, `std::span`, `std::array`, le déréférencement de `std::optional`, etc., sans modifier l'ABI contrairement à `-D_GLIBCXX_DEBUG`).
   - **Clang / `libc++`** : `-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_EXTENSIVE` (ou `_LIBCPP_HARDENING_MODE_FAST` pour les charges ultra-sensibles à la latence ; `_DEBUG` réservé aux tests car non compatible ABI).
2. **Mitigations compilateur et linker (profils `release-hardened`)** :
   - `-D_FORTIFY_SOURCE=3` (avec `-O2` ou `-O3`, précédé de `-U_FORTIFY_SOURCE` pour éviter les redéfinitions).
   - `-fstack-protector-strong` et `-fstack-clash-protection`.
   - `-ftrivial-auto-var-init=zero` (élimine les lectures de pile non initialisées exploitables).
   - `-fstrict-flex-arrays=3` (fiabilise les calculs de taille d'objets pour `_FORTIFY_SOURCE`).
   - `-fcf-protection=full` (x86_64 Intel CET) ou `-mbranch-protection=standard` (AArch64 PAC/BTI).
   - `-fPIE` à la compilation + `-pie -Wl,-z,relro,-z,now,-z,noexecstack` à l'édition de liens (ASLR binaire, Full RELRO, pile non exécutable).
   - **Flag parapluie GCC 14+** : `-fhardened` active un bouquet équivalent d'un seul coup sous GCC ; en multi-compilateurs (GCC + Clang), conserver des drapeaux explicites dans un module `cmake/Hardening.cmake` garantit une parité transparente et vérifiable.
3. **Control Flow Integrity (`-fsanitize=cfi`)** : Sous Clang avec `-flto=thin` (ou `-flto`) et `-fvisibility=hidden`, protège contre le détournement d'appels indirects et de vtables. Pertinent en preset optionnel `release-cfi` pour les services exposés réseau (ex. `template-grpc-cpp`).
4. **Vérification automatisée des binaires (`checksec`)** *(Open-source CLI, BSD-3 — Nixpkgs : `checksec`)* : Inspecte les ELF produits (`checksec --file=<bin> --format=json`) pour prouver que Full RELRO, Canary, NX, PIE et Fortify sont réellement présents dans l'artefact final — et non neutralisés par erreur dans le build.

#### SAST, Policy-as-Code, Secrets et Supply Chain

- **`Semgrep`** *(Open-source CE LGPL / Pro commercial — Nixpkgs : `semgrep`)* : **Nuance critique en C++** : le moteur OSS (CE) reste limité et expérimental en C++ (analyse intra-fichier uniquement, aveugle aux macros complexes et au suivi de teinte inter-fichiers, réservés au *Semgrep Pro Engine* payant). Utile dans `template-cpp` pour des règles organisationnelles syntaxiques rapides (interdiction de `strcpy`/`sprintf`, `system()`, `rand()`, mots-clés interdits), mais **insuffisant comme unique SAST C++**.
- **`CodeQL`** *(Gratuit pour OSS & recherche ; licence commerciale GHAS pour code propriétaire — CLI GitHub / overlay Nix)* : Étalon-or SAST pour C++ grâce à sa base relationnelle AST + flux de données + suivi de teinte (CWE mémoire, injections, entiers). Sortie SARIF native. À intégrer en workflow CI GitHub/GitLab plutôt que dans la boucle locale rapide de l'agent.
- **`OPA / Conftest`** *(Open-source CLI, Apache 2.0 — Nixpkgs : `conftest`, `open-policy-agent`)* : Permet de coder en Rego des garde-fous non contournables sur les artefacts JSON/YAML du projet :
  - vérifier la présence des flags de durcissement dans `checksec --format=json` et `compile_commands.json` ;
  - empêcher un agent IA d'affaiblir `.clang-tidy` (ex. suppression de `WarningsAsErrors`) ou `CMakePresets.json` ;
  - contrôler les licences autorisées dans le SBOM CycloneDX généré.
- **`betterleaks`** *(Open-source CLI — Nixpkgs : `betterleaks`)* : Successeur actif de `gitleaks` (désormais gelé en fonctionnalités), développé par Zach Rice avec Aikido Security. Introduit un filtrage par efficacité de tokens BPE réduisant nettement les faux positifs par rapport à l'entropie de Shannon, une validation active optionnelle des secrets, et conserve la compatibilité avec `gitleaks.toml`. Sortie JSON/JSONL exploitable en CI (SARIF via action/convertisseur).
- **`Trivy` & `Syft`** *(Open-source CLI, Apache 2.0 — Nixpkgs : `trivy`, `syft`)* :
  - `Trivy` couvre le scan de vulnérabilités (CVE), misconfigurations et la génération CycloneDX/SPDX (sortie SARIF native).
  - `Syft` excelle dans l'inventaire SBOM profond.
  - **Angle mort C++ majeur** : Contrairement à Rust (`Cargo.lock`) ou Go (`go.sum`), les binaires C++ liés statiquement ou les bibliothèques *header-only* / vendorisées échappent largement à l'inspection binaire de `Trivy` et `Syft`. Des SBOM fiables exigent des manifests verrouillés (`conan.lock`, `vcpkg.json`) ou l'extraction du graphe de dérivation Nix (clôture du Nix store).

---

### Catégorie 5 — Analyse dynamique, Sanitizers, Tests unitaires, Mocking et Couverture

#### Sanitizers et analyse dynamique

| Outil | Compilateur | Classes de bogues détectées | Surcoût typique | Combinabilité & contraintes |
| :--- | :--- | :--- | :--- | :--- |
| **ASan + LSan** (`-fsanitize=address,leak`) | GCC, Clang | Débordements pile/tas/globaux, *use-after-free*, *use-after-return*, fuites mémoire | ~2x CPU, ~2–3x RAM | Compatible avec UBSan. Désactiver `fortify` sous Nix (`devShell`). |
| **UBSan** (`-fsanitize=undefined`) | GCC, Clang | Débordement entier signé, décalages invalides, pointeur nul, mauvais alignement, `vptr` | ~1,2–1,5x CPU | Toujours ajouter `-fno-sanitize-recover=all` en CI pour échouer immédiatement. |
| **TSan** (`-fsanitize=thread`) | GCC, Clang | *Data races*, blocages potentiels (ordre de verrous) | ~5–15x CPU, ~5–10x RAM | **Exclusif** avec ASan et MSan. Exige un preset CMake dédié (`tsan`). |
| **MSan** (`-fsanitize=memory`) | **Clang uniquement** | Lecture de mémoire non initialisée (avec `-fsanitize-memory-track-origins=2`) | ~3x CPU, ~2x RAM | **Exclusif** avec ASan/TSan. Exige **toutes** les dépendances + `libc++`/`libc++abi` compilées avec MSan (barrière forte sous Nixpkgs). |
| **Valgrind** (`memcheck`, `helgrind`) | Indépendant (binaire ELF) | Erreurs mémoire et fuites sans recompilation | ~10–30x CPU | Disponible en Nixpkgs (`valgrind`). Utile en filet de sécurité si une dépendance tierce ne peut pas être recompilée avec ASan/MSan. |

#### Comparaison des frameworks de tests unitaires et mocking

| Framework | Nixpkgs | Temps de compilation | Découverte CMake/CTest | Mocking intégré | Pont Fuzzing/PBT | Verdict `template-cpp` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **GoogleTest / GoogleMock** | `gtest` | Moyen (bibliothèque compilée) | `gtest_discover_tests` natif | **Oui (`GMock`)** | **Natif avec Google `FuzzTest`** | **Choix principal recommandé** (ou défaut option 1) pour sa polyvalence, GMock et FuzzTest |
| **Catch2 v3** | `catch2_3` | Bon (passé en bibliothèque compilée en v3, adieu lenteur header-only v2) | `catch_discover_tests` natif | Non (associer à `trompeloeil`) | Via `RapidCheck` | **Excellente alternative** (option Copier `test_framework`), syntaxe `SECTION` très lisible et micro-benchmarks inclus |
| **doctest** | `doctest` | **Très rapide** (header-only minimaliste) | `doctest_discover_tests` | Non | Limité | Pertinent pour `header-only` ou `template-embedded-cpp` contraint |
| **Boost.UT** (`boost-ext/ut`) | Non standard top-level (`FetchContent`/dérivation) | Très rapide (C++20 sans macros) | Manuel / CTest standard | Non | Limité | Niche C++20 moderne ; moins universel pour les LLM et templates enfants |

#### Couverture de code (lignes, branches et MC/DC)

- **`gcovr` 8** *(Open-source CLI — Nixpkgs : `gcovr`)* : Référence pour GCC (`--coverage`), gère la couverture de lignes, de **branches** (`--branches`, `--fail-under-branch`), la couverture de conditions GCC 14+ (`-fcondition-coverage` avec `--conditions`), et exporte en Cobertura XML, HTML, JSON et SonarQube.
- **`llvm-cov` / `llvm-profdata`** *(Open-source CLI — Nixpkgs : `llvmPackages.llvm`)* : Couverture *source-based* Clang (`-fprofile-instr-generate -fcoverage-mapping`), plus précise que les compteurs `gcov` sur les macros et templates C++. Prend en charge nativement la couverture **MC/DC** (*Modified Condition/Decision Coverage* via `-fcoverage-mcdc`), critère exigé en sûreté critique (ISO 26262 ASIL D, DO-178C) pour des templates enfants comme `template-embedded-cpp`.

---

### Catégorie 6 — Fuzzing, Property-Based Testing (PBT), Mutation Testing et Chaos

- **`libFuzzer`** *(Open-source intégré à Clang — Nixpkgs : `clang`)* : Zéro dépendance externe (`-fsanitize=fuzzer,address,undefined`). Idéal pour fournir une porte `--fuzz` prête à l'emploi dans `template-cpp` (exécution bornée `-max_total_time=30` sur corpus versionné en CI, campagnes longues en nightly).
- **Google `FuzzTest`** *(Open-source, Apache 2.0 — CMake `FetchContent` ou sous-module ; pas de paquet autonome standard Nixpkgs)* : État de l'art 2025–2026 pour unifier **Property-Based Testing** et **fuzzing guidé par couverture**. La macro `FUZZ_TEST` cohabite avec `TEST` (GoogleTest), utilise des *domains* typés (sans écrire manuellement de décodeurs d'octets `LLVMFuzzerTestOneInput`), s'exécute comme test unitaire déterministe en CI rapide et bascule sur `libFuzzer` ou **Centipede** (moteur distribué successeur de `libFuzzer`) en mode fuzzing intensif.
- **`AFL++`** *(Open-source CLI, Apache 2.0 — Nixpkgs : `aflplusplus`)* : Référence *greybox* (modes LLVM-LTO, persistant, Redqueen, QEMU). Complémentaire de `libFuzzer`/`FuzzTest` pour des campagnes de sécurité dédiées sur parsers, protocoles réseau ou formats binaires.
- **`RapidCheck`** *(Open-source, BSD-2 — Nixpkgs : `rapidcheck`)* : PBT à la QuickCheck avec *shrinking* automatique, intégrable à GTest/Catch2. Maintenance amont devenue sporadique : privilégier `FuzzTest` sur les nouveaux projets GoogleTest, ou garder `RapidCheck` uniquement si l'utilisateur choisit Catch2 v3 sans FuzzTest.
- **`Mull`** *(Open-source, Apache 2.0 — Absent du Nixpkgs standard ; paquets officiels / overlay / dérivation personnalisée)* : Test de mutation C/C++ opérant sur l'IR LLVM. Très actif en 2025–2026 : supporte **LLVM 16 à LLVM 23** (versions 0.35–0.37) avec architecture découplée (`mull-runner`, `mull-reporter` + plugin compilateur `mull-<N>`). Excellent pour évaluer la qualité réelle des assertions dans un audit périodique (gate nightly), mais trop lourd pour la boucle rapide des agents.
- **`dextool mutate`** *(Open-source, BSL-1.0 — Absent de Nixpkgs standard)* : Basé sur `libclang` et `compile_commands.json`. Activité amont ralentie/stagnante ; désormais surtout présent dans les études académiques et installations existantes.
- **Chaos et injection de fautes** : En C++ natif, l'injection de pannes reste pragmatique et ciblée : allocateurs de test échouant au *N*-ième appel (`std::bad_alloc`), injection d'erreurs d'appels système Linux via `strace -e inject=...` ou bibliothèques `LD_PRELOAD` (ex. `libfiu`) pour valider la résilience des chemins d'erreur (`std::expected`, RAII).

---

### Catégorie 7 — Vérification formelle, contrats, C++ Profiles & Safe C++ (2022–2026)

- **Contrats C++26 (P2900) et Safety Profiles** :
  - Les contrats (`pre`, `post`, `contract_assert` — syntaxe stabilisée dans P2900, complétée après Búzios fin 2026 par `pre<enforced>`) visent à remplacer les macros `assert` par des spécifications vérifiables statiquement ou à l'exécution. Le durcissement normatif de la STL (P3471) s'y appuie. Leur adoption en production attend la ratification finale du DIS C++26 et la sortie généralisée des toolchains (GCC 16+, Clang 22+/23).
  - Les **C++ Safety Profiles** (portés par Herb Sutter et Bjarne Stroustrup) représentent la feuille de route officielle de WG21 pour offrir des sous-ensembles vérifiés à la compilation (bornes, types, initialisation, durées de vie) sans scinder l'écosystème. En 2026, ils restent au stade de spécification évolutive et ne remplacent pas les garde-fous existants (`clang-tidy`, `-Wlifetime-safety`, sanitizers, STL durcie).
- **Initiatives de dialectes sûrs (statut 2025–2026)** :
  - **Circle / Safe C++ (Sean Baxter, P3390)** : A démontré la faisabilité d'un *borrow checker* de style Rust dans un dialecte C++. **Non retenu par WG21** en faveur des Profiles ; développement mis en pause. Ne constitue pas une cible industrielle pour `template-cpp`.
  - **Cpp2 / `cppfront` (Herb Sutter)** : Transpileur expérimental vers C++ standard explorant des défauts plus sûrs. Reste un incubateur de prototypage, non un socle de production.
- **Vérification formelle (Model Checking et Exécution symbolique)** *(Open-source CLI / Recherche & Sûreté critique)* :
  - **`CBMC`** *(Nixpkgs : `cbmc`)* et **`ESBMC`** *(overlay/dérivation Nix ; lignée SMT)* : Vérificateurs de modèles bornés (*Bounded Model Checkers*) prouvant mathématiquement l'absence de débordements, de divisions par zéro ou de violations d'assertions sur des bornes de boucles données. Ils progressent sur des sous-ensembles C++20/23, mais explosent combinatoirement sur la STL complexe (allocateurs, coroutines, ranges). Pertinents pour des noyaux algorithmiques isolés ou `template-embedded-cpp`.
  - **`KLEE`** *(Nixpkgs : `klee`)* : Moteur d'exécution symbolique sur bitcode LLVM pour explorer automatiquement des chemins critiques et générer des entrées de tests. Même contrainte de passage à l'échelle sur le C++ haut niveau.
- **Normes de codage sûreté** :
  - **`MISRA C++:2023`** : Publié fin 2023, **remplace officiellement `MISRA C++:2008` et `AUTOSAR C++14`** en unifiant 179 directives basées sur **C++17** (avec compatibilité progressive vers C++20). Référence incontournable pour l'automobile (ISO 26262), l'aéronautique et le médical, mais sa vérification automatisée complète exige des analyseurs commerciaux (SonarQube Enterprise, Coverity, PVS-Studio, Cppcheck Premium, Axivion/LDRA).
  - **`C++ Core Guidelines`** : Référentiel ouvert et pragmatique pour C++20/23, directement automatisable en open-source via `clang-tidy` (`cppcoreguidelines-*`) et les annotations GSL.

---

### Catégorie 8 — Harness Engineering pour agents IA & Architecture héritable (`template-cpp` → `template-<techno>-cpp`)

Concevoir `template-cpp` pour des agents IA exige d'optimiser deux propriétés simultanément : **un retour machine déterministe à faible bruit** (pour ne pas saturer la fenêtre de contexte de l'agent) et **une extensibilité sans conflit de fusion** pour les templates enfants.

#### 1. Portes de vérification en couches (*Silent-on-Success*)

Un script de vérification unique (`scripts/verify.sh` pilotant les fragments modulaires de `scripts/verify.d/`) expose des profils de coût croissant :

| Flag | Contenu vérifié | Temps cible | Usage agent / CI |
| :--- | :--- | :--- | :--- |
| `--lint` | Formatage (`treefmt --fail-on-change` : `clang-format` + `gersemi`), configuration CMake (`compile_commands.json`), compilation stricte `-Werror`, `clang-tidy`, `cppcheck`, `lizard` | 5–30 s | Après chaque lot d'éditions de l'agent |
| `--unit` | Compilation preset `debug` (STL durcie active) + exécution `ctest --output-on-failure` | 5–20 s | Boucle TDD rapide |
| `--sanitizers` | Preset `asan-ubsan` (`ASan` + `LSan` + `UBSan` avec `-fno-sanitize-recover=all`) + preset `tsan` (si code concurrent) | 15–60 s | Avant tout commit / fin de tâche |
| `--security` | Compilation `release-hardened`, `checksec` + `conftest` (politiques OPA Rego sur binaires, presets, `.clang-tidy`), `betterleaks`, `Semgrep` (règles org), `Trivy`/`Syft` (SBOM CycloneDX + CVE), `CodeChecker` (CSA) | 30–120 s | Validation pré-PR et pipeline CI |
| `--fuzz` | Compilation preset `fuzz` (`-fsanitize=fuzzer,address,undefined`) et exécution bornée des cibles fuzz sur corpus + 30 s par cible | 30–180 s | Validation parsers / entrées non fiables / CI |
| `--abi` *(si `library`)* | Capture `abidw` + comparaison `abidiff` contre la baseline versionnée `abi/baseline.xml` | 5–15 s | Pré-release / PR sur bibliothèques publiques |
| `--all` | Chaînage séquentiel complet (`--lint` → `--unit` → `--sanitizers` → `--security` → `--fuzz` [+ `--abi`]) | 1–5 min | Gate finale avant fusion |

**Contrat *Silent-on-Success*** : en cas de succès, chaque porte n'écrit qu'une ligne récapitulative (ou rien en mode `--quiet`). En cas d'échec, elle affiche uniquement le nom de la porte, la commande exacte à relancer et les diagnostics pertinents (bornés à 80 lignes) avec chemins `fichier:ligne:colonne` pour une correction autonome immédiate par l'agent.

#### 2. Pièges fréquents des LLM en C++ et règles `.agents/stack-cpp.md`

Les modèles de langage reproduisent massivement des idiomes C++98/14 dangereux issus de leurs corpus d'entraînement. Le fichier `.agents/stack-cpp.md` transforme chaque piège récurrent en règle brève, vérifiée automatiquement par le harnais :

1. **Allocation brute (`new`/`delete`, `malloc`/`free`)** → Interdite ; imposer RAII (`std::unique_ptr`, `std::make_unique`, conteneurs STL). Vérifié par `cppcoreguidelines-owning-memory` et `cppcoreguidelines-no-malloc`.
2. **Vues pendantes (`std::string_view`, `std::span` sur temporaires)** → Ne jamais retourner une vue sur une variable locale ou stocker une vue issue d'un `std::string` temporaire. Vérifié par `bugprone-dangling-handle`, `-Wdangling` / `-Wlifetime-safety` et `ASan`.
3. **Violations ODR dans les en-têtes** → Toute fonction libre ou variable définie dans un `.hpp` doit être `inline` ou `constexpr` ; interdiction de `using namespace` dans les en-têtes. Vérifié par `misc-definitions-in-headers` et `google-build-using-namespace`.
4. **Oubli de `[[nodiscard]]`, `explicit` et Rule of Zero** → Marquer `[[nodiscard]]` toute fonction renvoyant `std::expected`, `std::optional` ou code d'erreur ; marquer `explicit` tout constructeur à un argument ; privilégier la *Rule of Zero* (sinon *Rule of Five* explicite). Vérifié par `modernize-use-nodiscard`, `google-explicit-constructor`, `cppcoreguidelines-special-member-functions`.
5. **Conversions silencieuses et mélanges signé/non signé** → Préférer `std::ssize()`, les indices cohérents et `static_cast` / vérifications explicites. Vérifié par `-Wconversion -Wsign-conversion -Werror` et `bugprone-narrowing-conversions`.
6. **Comportements indéfinis (UB)** → Initialiser toute variable à la déclaration, ne jamais déréférencer `std::optional` ou `std::expected` sans test préalable (`.has_value()` / `.and_then()`), bannir les casts de style C `(T)x`. Vérifié par `bugprone-unchecked-optional-access`, `-Wold-style-cast`, `UBSan` et la STL durcie.
7. **Désynchronisation de `compile_commands.json` et artefacts générés** → Ne jamais modifier les fichiers sous `build/` ; reconfigurer via `cmake --preset <nom>` après tout ajout de fichier source pour rafraîchir `compile_commands.json` (lié symboliquement à la racine ou pointé explicitement par `--build-dir`).
8. **Piège Nix `cc-wrapper`** → Ne jamais contourner un échec `Debug`/`ASan` en retirant les sanitizers ; s'appuyer sur le `devShell` configuré sans `fortify` imposé.

#### 3. Mécanismes exacts d'héritabilité (`template-base` → `template-cpp` → `template-<techno>-cpp`)

L'objectif central d'une hiérarchie Copier est d'éviter que les mises à jour de `template-cpp` n'entrent en conflit avec les fichiers propres à `template-qt-cpp`, `template-grpc-cpp` ou `template-embedded-cpp`.

1. **Module Nix composable (`nix/parts/cpp.nix`)** :
   - `template-base` fournit le squelette `flake.nix` utilisant `flake-parts` qui importe automatiquement les modules présents dans `nix/parts/*.nix`.
   - `template-cpp` dépose `nix/parts/cpp.nix` (expose des options `flake-parts` ou des listes extensibles : compilateur, packages de base, `treefmt` pour `clang-format` et `gersemi`, `devShell` avec `hardeningDisable = [ "fortify" ]`).
   - Un template enfant dépose son propre fichier `nix/parts/qt.nix`, `nix/parts/grpc.nix` ou `nix/parts/embedded.nix` qui **étend** le `devShell` et `treefmt` sans jamais éditer `nix/parts/cpp.nix`.
2. **Héritage natif des presets CMake (`CMakePresets.base.json` → `CMakePresets.json`)** :
   - `template-cpp` possède `CMakePresets.base.json` (presets cachés `"hidden": true` : `cpp-base`, `cpp-debug`, `cpp-release-hardened`, `cpp-asan-ubsan`, `cpp-tsan`, `cpp-coverage`, `cpp-fuzz`).
   - Le projet ou le template enfant possède `CMakePresets.json` qui déclare `"include": ["CMakePresets.base.json"]` et hérite via `"inherits": ["cpp-asan-ubsan", "qt-common"]`. Les mises à jour Copier de `CMakePresets.base.json` s'appliquent sans aucun conflit.
3. **Architecture drop-in des portes (`scripts/verify.d/`)** :
   - Chaque contrôle est un script autonome numéroté (`10-format.sh`, `20-cpp-lint.sh`, `30-cpp-unit.sh`, `40-cpp-sanitizers.sh`, `50-cpp-security.sh`, `60-cpp-fuzz.sh`, `70-cpp-abi.sh`) déclarant sa catégorie (`lint`, `unit`, `security`, etc.).
   - Un template enfant ajoute simplement `25-qt-qmllint.sh`, `25-grpc-buf.sh` ou `45-embedded-size-budget.sh` dans `scripts/verify.d/`.
4. **Politiques OPA stratifiées (`policy/`)** :
   - `conftest test -p policy/` charge récursivement `policy/base/`, `policy/cpp/` et `policy/<child>/`. Un template enfant peut ajouter des règles Rego (ex. interdiction d'exceptions ou RTTI dans `template-embedded-cpp`, vérification TLS dans `template-grpc-cpp`) sans modifier les règles parentes.
5. **Paramétrage Copier `project_type` (`executable` | `library` | `header-only`)** :
   - **`executable`** : Cible `add_executable` + bibliothèque interne `OBJECT`/`STATIC` `core` (pour tester et fuzzer la logique sans `main()`), durcissement PIE + Full RELRO vérifié par `checksec`, pas de porte `--abi`.
   - **`library`** : Cible `add_library` (static/shared contrôlé par `BUILD_SHARED_LIBS`), contrôle de visibilité (`CMAKE_CXX_VISIBILITY_PRESET=hidden` + `generate_export_header`), installation/export CMake (`<Pkg>Config.cmake`), porte `--abi` activée (`abidw`/`abidiff`), `checksec` adapté aux bibliothèques partagées (sans exiger PIE exécutable).
   - **`header-only`** : Cible `add_library(... INTERFACE)`, test de compilation autonome de chaque en-tête public (génération d'un `.cpp` minimal par header pour détecter les inclusions manquantes), tests + sanitizers exécutés sur les cibles de test consommatrices, pas de `checksec` ni d'`abidiff` sur binaire livré.

---

## 3. Matrice comparative synthétique

> **Légende Verdict** : **Cœur** = inclus et actif par défaut dans `template-cpp` ; **Optionnel** = activable par réponse Copier ou template enfant ; **CI / Nightly** = exécuté hors boucle rapide agent ; **Référence / Hors socle** = outil commercial, redondant ou non retenu.

| Outil | Catégorie | Maturité (2026) | Auto-fix | SARIF | Nixpkgs | Coût / Licence | Verdict `template-cpp` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **CMake (3.31/4.x) + Ninja** | 1. Build | Très élevée | Non | N/A | Oui (`cmake`, `ninja`) | OSS (BSD-3 / Apache 2.0) | **Cœur** (`CMakePresets.base.json`) |
| **Meson** | 1. Build | Élevée | Non | N/A | Oui (`meson`) | OSS (Apache 2.0) | Référence (hors socle CMake) |
| **Bazel** | 1. Build | Élevée | Non | N/A | Oui (`bazel`) | OSS (Apache 2.0) | Référence (grands monorepos) |
| **Conan 2** | 1. Dépendances | Élevée | Non | N/A | Oui (`conan`) | OSS (MIT) | **Optionnel** (compat `find_package`) |
| **vcpkg** | 1. Dépendances | Élevée | Non | N/A | Oui (`vcpkg`) | OSS (MIT) | **Optionnel** (toolchain hors Nix) |
| **Nix (`flake-parts` + `treefmt-nix`)** | 1. Reproductibilité | Élevée | Oui (`nix fmt`) | N/A | Natif | OSS (LGPL / MIT) | **Cœur** (`nix/parts/cpp.nix`) |
| **`clang-format`** | 1. Formatage | Très élevée | Oui (`-i`) | Non | Oui (`clang-tools`) | OSS (Apache 2.0/LLVM) | **Cœur** (via `treefmt`) |
| **`gersemi`** | 1. Formatage CMake | Élevée | Oui (`-i`) | Non | Oui (`gersemi`) | OSS (MPL-2.0) | **Cœur** (via `treefmt`) |
| **`cmake-format`** | 1. Formatage CMake | Obsolète | Oui | Non | Oui (`cmake-format`) | OSS (GPLv3) | **Hors socle** (non maintenu) |
| **`ccache` / `sccache`** | 1. Cache build | Très élevée | N/A | N/A | Oui (`ccache`, `sccache`) | OSS (GPLv3 / Apache 2.0) | **Cœur** (`ccache` local, `sccache` CI) |
| **GCC 14–16 / Clang 20–22** | 2. Compilateurs | Très élevée | Partiel (Fix-Its) | Oui (natif GCC 15/16, Clang) | Oui (`gcc`, `clang`) | OSS (GPLv3 / Apache 2.0) | **Cœur** (double matrice CI) |
| **`clang-tidy`** (+ `misc-include-cleaner`) | 2. Linting AST | Très élevée | Oui (`--fix`) | Oui (`--experimental-sarif-export` / wrapper) | Oui (`clang-tools`) | OSS (Apache 2.0/LLVM) | **Cœur** (`--lint`) |
| **`include-what-you-use` (IWYU)** | 2. Hygiène headers | Élevée (0.26/0.27) | Oui (`fix_includes.py`) | Non | Oui (`include-what-you-use`) | OSS (NCSA) | **Optionnel** (enfants lourds / Qt) |
| **`cpplint`** | 2. Style regex | Legacy / limitée | Non | Non | Oui (`cpplint`) | OSS (BSD-3) | **Hors socle** (redondant) |
| **`cppcheck` (2.16–2.23)** | 3. Analyse statique | Élevée | Non | **Oui** (`--output-format=sarif`) | Oui (`cppcheck`) | OSS (GPLv3) / Premium payant | **Cœur** (`--lint` / `--security`) |
| **`CodeChecker` + CSA** | 3. Analyse path-sensitive | Élevée | Non | **Oui** (`parse` / ingest) | Oui (`codechecker`, `clang-tools`) | OSS (Apache 2.0/LLVM) | **Cœur** (`--security` / CI) |
| **GCC `-fanalyzer`** | 3. Analyse statique | Faible en C++ (naissant GCC 16) | Non | **Oui** (GCC SARIF) | Oui (`gcc`) | OSS (GPLv3) | **Optionnel** (advisory GCC 16+ seul) |
| **Facebook `Infer`** | 3. Analyse inter-procédurale | Moyenne (C++) | Non | Oui | Non (hors standard) | OSS (MIT) | Hors socle (intégration lourde) |
| **`lizard`** | 3. Métriques complexité | Élevée | Non | Non (XML/CSV) | Oui (`python3Packages.lizard`) | OSS (MIT) | **Cœur** (`--lint`) |
| **`libabigail` (`abidw`/`abidiff`)** | 3. Compatibilité ABI | Élevée | Non | Non | Oui (`libabigail`) | OSS (Apache 2.0/LLVM) | **Cœur si `library`** (`--abi`) |
| **`SonarQube` (CFamily)** | 3. Qualité & MISRA | Très élevée | Non | Oui | Non (serveur/scanner) | **Commercial** (Dev/Enterprise) | Référence entreprise |
| **`PVS-Studio` / `Coverity`** | 3. SAST & MISRA | Très élevée | Non | Oui | Non | **Commercial** (gratuit OSS sous conditions) | Référence entreprise / sûreté |
| **OpenSSF Hardening + STL durcie** | 4. Durcissement | Très élevée | N/A | N/A | Natif (flags compilateur) | OSS (natif GCC/Clang) | **Cœur** (`cmake/Hardening.cmake`) |
| **`checksec`** | 4. Audit binaire ELF | Élevée | Non | Non (JSON -> OPA) | Oui (`checksec`) | OSS (BSD-3) | **Cœur** (`--security`) |
| **`Semgrep`** | 4. SAST patterns | Moyenne/faible (C++ OSS) | Partiel | **Oui** (`--sarif`) | Oui (`semgrep`) | OSS CE (LGPL) / Pro commercial | **Optionnel** (règles org ciblées) |
| **`CodeQL`** | 4. SAST taint/AST | Très élevée | Non | **Oui** (natif) | Overlay / CLI GitHub | Gratuit OSS / Commercial GHAS | **CI** (GitHub/GitLab Code Scanning) |
| **`OPA / Conftest`** | 4. Policy-as-Code | Très élevée | Non | Oui (via sortie/plugin) | Oui (`conftest`) | OSS (Apache 2.0) | **Cœur** (`--security`, `policy/`) |
| **`betterleaks`** | 4. Secrets | Élevée (successeur Gitleaks) | Non | Via wrapper/action (JSONL natif) | Oui (`betterleaks`) | OSS | **Cœur** (`--security`) |
| **`Trivy` / `Syft`** | 4. Supply Chain / SBOM | Élevée (limites C++ statique) | Non | **Oui** (`Trivy`) | Oui (`trivy`, `syft`) | OSS (Apache 2.0) | **Cœur** (`--security`, SBOM CycloneDX) |
| **`ASan` + `LSan` + `UBSan`** | 5. Sanitizers | Très élevée | Non | Non | Natif (`clang`/`gcc`) | OSS | **Cœur** (`--sanitizers`) |
| **`TSan`** | 5. Concurrence | Élevée | Non | Non | Natif (`clang`/`gcc`) | OSS | **Cœur** (preset dédié `--sanitizers`) |
| **`MSan`** | 5. Mémoire non init. | Élevée (Clang seul) | Non | Non | Complexe (`libc++` MSan requis) | OSS | **CI / Nightly** (dérivation dédiée) |
| **`Valgrind`** | 5. Analyse dynamique | Très élevée | Non | Non (XML) | Oui (`valgrind`) | OSS (GPLv2) | **Optionnel** (secours sans rebuild) |
| **`GoogleTest` / `GoogleMock`** | 5. Tests & Mocking | Très élevée | Non | Non (JUnit/JSON) | Oui (`gtest`) | OSS (BSD-3) | **Cœur** (défaut #1, pont FuzzTest) |
| **`Catch2 v3`** | 5. Tests & Benchmarks | Très élevée | Non | Non (JUnit/Sonar) | Oui (`catch2_3`) | OSS (BSL-1.0) | **Optionnel** (choix Copier alternatif) |
| **`doctest`** | 5. Tests légers | Élevée | Non | Non (JUnit) | Oui (`doctest`) | OSS (MIT) | **Optionnel** (`header-only`/embedded) |
| **`Boost.UT`** | 5. Tests C++20 | Moyenne | Non | Non | Non standard (`FetchContent`) | OSS (BSL-1.0) | Hors socle (niche C++20) |
| **`gcovr` 8 / `llvm-cov`** | 5. Couverture (branches/MC/DC) | Très élevée | Non | Non (Cobertura/LCOV/JSON) | Oui (`gcovr`, `llvm`) | OSS (BSD-3 / Apache 2.0) | **Cœur** (`--coverage` / CI) |
| **`libFuzzer`** | 6. Fuzzing | Très élevée | Non | Non | Natif (`clang`) | OSS (Apache 2.0/LLVM) | **Cœur** (`--fuzz`, zéro dép.) |
| **Google `FuzzTest`** | 6. Fuzzing + PBT | Élevée | Non | Non | Non standalone (`FetchContent`) | OSS (Apache 2.0) | **Optionnel** (recommandé avec GTest) |
| **`AFL++`** | 6. Fuzzing greybox | Très élevée | Non | Non | Oui (`aflplusplus`) | OSS (Apache 2.0) | **CI / Nightly** (campagnes sécurité) |
| **`RapidCheck`** | 6. PBT | Moyenne (maintenance faible) | Non | Non | Oui (`rapidcheck`) | OSS (BSD-2) | **Optionnel** (si Catch2 sans FuzzTest) |
| **`Mull`** | 6. Mutation testing | Moyenne-élevée (LLVM 16–23) | Non | Non (HTML/SQLite/JSON) | Non (overlay / paquets upstream) | OSS (Apache 2.0) | **CI / Nightly** (audit assertions) |
| **`dextool mutate`** | 6. Mutation testing | Stagnante | Non | Non | Non | OSS (BSL-1.0) | Hors socle (remplacé par Mull) |
| **`CBMC` / `ESBMC` / `KLEE`** | 7. Vérification formelle | Spécialisée | Non | Non | Oui (`cbmc`, `klee`) ; `esbmc` overlay | OSS (BSD / Apache / NCSA) | **Optionnel** (`template-embedded-cpp`) |
| **Contrats C++26 / Profiles** | 7. Sûreté langage | En cours (DIS re-ballot fin 2026) | N/A | N/A | Expérimental (GCC 16+) | Norme ISO | Veille active (ne pas imposer en 2026) |
| **`Cpp2` / `Circle Safe C++`** | 7. Dialectes sûrs | Expérimental / En pause | N/A | N/A | Non | OSS / Propriétaire | **Hors socle** (non retenu WG21) |

---

## 4. Angles morts majeurs de l'écosystème C++ en 2026

Même avec le harnais le plus strict, sept angles morts structurels subsistent en C++ en 2026. Les équipes et les concepteurs de templates doivent les connaître pour compenser par l'architecture.

1. **Absence d'analyse statique complète et standardisée de la sûreté mémoire temporelle** : Avec la mise à l'écart de *Safe C++* (P3390) et des *C++ Safety Profiles* encore en spécification, C++ ne possède aucun vérificateur de durée de vie inter-procédural complet comparable au *borrow checker* de Rust. `-Wlifetime-safety` dans Clang progresse, mais reste intra-procédural et dépendant d'annotations (`[[clang::lifetimebound]]`). **Compensation obligatoire** : combiner RAII strict, STL durcie en production, `ASan` + `UBSan` sur chaque suite de tests et fuzzing continu.
2. **Fragmentation persistante autour des modules C++20** : Bien que CMake 4.x + Ninja + Clang 20–22 / GCC 14–16 compilent les modules nommés, l'écosystème satellite suit avec retard (`cppcheck`, `IWYU`, certaines passes `clang-tidy`, caches distribués `ccache`/`sccache` sur BMI, distribution de bibliothèques précompilées). Imposer les modules par défaut dans `template-cpp` casserait la compatibilité des templates enfants et des outils d'analyse.
3. **Opacité de la chaîne logistique logicielle (SBOM C++)** : En l'absence d'un gestionnaire de paquets universel, les bibliothèques liées statiquement, *header-only* ou copiées dans le dépôt (*vendoring*) restent invisibles pour `Trivy` et `Syft` lors d'un scan binaire. Sans discipline stricte (dépendances gérées uniquement via **Nixpkgs**, **Conan 2** verrouillé ou **vcpkg** manifest), le SBOM généré donne une fausse impression de conformité.
4. **Mur du préprocesseur et des templates pour le SAST et la vérification formelle** : Les macros, l'instanciation tardive de templates et les coroutines limitent fortement les moteurs légers (`Semgrep` CE) et font exploser les vérificateurs formels (`CBMC`, `ESBMC`, `KLEE`). En C++, le SAST fiable reste indissociable d'un vrai frontal compilateur (`CodeQL`, `CodeChecker`/CSA, `clang-tidy`).
5. **Barrière « tout ou rien » de MemorySanitizer (`MSan`)** : Contrairement à `ASan`/`UBSan`, `MSan` produit des faux positifs immédiats dès qu'une seule bibliothèque tierce ou la bibliothèque standard n'est pas instrumentée. Sous Nixpkgs, cela impose de recompiler `libc++`, `libc++abi` et chaque dépendance C++ avec `MSan`, ce qui le rend irréaliste dans une boucle locale rapide. `-ftrivial-auto-var-init=zero` et `Valgrind` compensent partiellement ce trou en développement courant.
6. **Fracture open-source / commercial pour la conformité normative (MISRA C++:2023)** : Aucun outil 100 % open-source ne couvre aujourd'hui l'intégralité des 179 règles de `MISRA C++:2023`. Les projets soumis à certification (automobile, avionique, défense, médical) doivent prévoir un adaptateur CI optionnel vers `SonarQube Enterprise`, `Coverity`, `PVS-Studio` ou `Cppcheck Premium`.
7. **Incertitude calendrier autour des contrats C++26 et fragilité ABI** : Le rejet initial du DIS C++26 fin 2026 et la dichotomie persistante `libstdc++` vs `libc++` rappellent que la portabilité binaire C++ reste fragile. Tout projet de type `library` doit traiter son ABI comme un contrat vérifié automatiquement (`libabigail` + visibilité cachée par défaut), et non comme un effet de bord du compilateur.

---

## 5. Architecture de référence et snippets de configuration concrets

### Arborescence héritable (`template-base` → `template-cpp` → `template-<techno>-cpp`)

```text
.
├── flake.nix                      # Owned by template-base (imports nix/parts/*.nix)
├── nix/
│   └── parts/
│       ├── base.nix               # Owned by template-base
│       ├── cpp.nix                # Owned by template-cpp (toolchain, treefmt, devShell)
│       └── qt.nix                 # Optional: owned by child template (e.g., template-qt-cpp)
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

### 5.1 `.clang-tidy` (strict, curé, prêt pour agents IA)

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

### 5.2 `.clang-format` (déterministe, C++23)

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

### 5.3 `CMakePresets.base.json` (parent `template-cpp`) et `CMakePresets.json` (enfant)

#### `CMakePresets.base.json` (détenu par `template-cpp`)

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

#### `CMakePresets.json` (détenu par le projet ou un template enfant, ex. `template-grpc-cpp`)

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

### 5.4 `cmake/Hardening.cmake` (avertissements stricts, durcissement OpenSSF et STL durcie)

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

### 5.5 `nix/parts/cpp.nix` (module `flake-parts` composable et gestion du piège `cc-wrapper`)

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

### 5.6 `scripts/verify-cpp.sh` (orchestrateur *Silent-on-Success* des portes C++)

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

### 5.7 `.agents/stack-cpp.md` (règles exécutables pour agents IA)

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
