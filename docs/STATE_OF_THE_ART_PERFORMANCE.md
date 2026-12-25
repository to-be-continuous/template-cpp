# Mesurer les performances du code C++ : état de l'art complet (2026)

> **Date** : décembre 2026
> **Public** : ingénieurs C++, mainteneurs de bibliothèques, architectes système et équipes CI/CD
> **Norme rédactionnelle** : français clair (ISO 24495-1:2023)

## Résumé exécutif

La règle d'or de l'optimisation reste immuable : **mesurez avant d'optimiser**. Sans mesure fiable, une équipe passe souvent du temps à accélérer du code qui pèse moins de 1 % du temps d'exécution, ou introduit des régressions cachées. Mesurer les performances du code C++ ne consiste pas à choisir un outil unique, mais à assembler une **pyramide de méthodes complémentaires** : l'analyse statique prédit le débit d'une boucle sans l'exécuter ; le microbenchmark isole une fonction critique ; le profilage dynamique (CPU, mémoire, verrous, GPU, énergie) localise les goulots réels ; le benchmarking continu détecte les régressions dès la fusion de code ; le profilage continu en production observe le comportement réel à grande échelle.

En 2026, cinq évolutions majeures structurent l'écosystème. Premièrement, la prise de conscience des biais de compilation, de disposition mémoire et d'analyse statistique impose des protocoles rigoureux (protections contre l'optimisation morte, randomisation ou alignement, tests non paramétriques). Deuxièmement, l'arrivée du format **SFrame** (`.sframe` dans GNU Binutils 2.45+, glibc 2.42+ et le *deferred unwinder* du noyau Linux) résout progressivement le vieux dilemme entre pointeurs de cadre (*frame pointers*) et déroulage DWARF. Troisièmement, les profileurs hybrides comme **Tracy** réunissent instrumentation à la nanoseconde, échantillonnage, vues de *chiplets* CPU et *flamegraphs* natifs. Quatrièmement, l'intégration continue abandonne les comparaisons naïves sur machines virtualisées bruyantes au profit de la simulation déterministe (**CodSpeed**) ou de la détection de points de rupture (**Apache Otava**, **Nyrkiö**, **Bencher**). Cinquièmement, **OpenTelemetry Profiles** et l'agent noyau `opentelemetry-ebpf-profiler` unifient le profilage continu en production avec les traces, les métriques et les logs.

---

## Table des matières

1. [Les fondements scientifiques et les métriques de performance](#1-les-fondements-scientifiques-et-les-métriques-de-performance)
2. [Maîtriser les statistiques, les pièges et les biais expérimentaux](#2-maîtriser-les-statistiques-les-pièges-et-les-biais-expérimentaux)
3. [Microbenchmarker le code C++ et analyser les boucles statiquement](#3-microbenchmarker-le-code-c-et-analyser-les-boucles-statiquement)
4. [Profiler le CPU par échantillonnage, instrumentation et analyse causale](#4-profiler-le-cpu-par-échantillonnage-instrumentation-et-analyse-causale)
5. [Diagnostiquer la mémoire, les caches, la concurrence et les attentes hors CPU](#5-diagnostiquer-la-mémoire-les-caches-la-concurrence-et-les-attentes-hors-cpu)
6. [Évaluer la vectorisation SIMD, les GPU et la consommation énergétique](#6-évaluer-la-vectorisation-simd-les-gpu-et-la-consommation-énergétique)
7. [Mesurer la compilation, la taille binaire et boucler avec PGO et BOLT](#7-mesurer-la-compilation-la-taille-binaire-et-boucler-avec-pgo-et-bolt)
8. [Automatiser la mesure en CI/CD et observer la production en continu](#8-automatiser-la-mesure-en-cicd-et-observer-la-production-en-continu)
9. [Matrice comparative globale, arbre de décision et checklists](#9-matrice-comparative-globale-arbre-de-décision-et-checklists)
10. [Références académiques, ouvrages et documentations officielles](#10-références-académiques-ouvrages-et-documentations-officielles)

---

## 1. Les fondements scientifiques et les métriques de performance

Avant de lancer le moindre outil, vous devez définir **ce que vous mesurez**. Une métrique mal choisie masque le vrai goulot d'étranglement et oriente l'optimisation dans la mauvaise direction.

### 1.1 Latence, débit et *tail latency* se complètent sans se remplacer

Un programme C++ se caractérise d'abord par trois familles de grandeurs temporelles :

- Le **temps mur** (*wall-clock time*) : durée réelle écoulée entre le début et la fin d'une opération, telle que la perçoit l'utilisateur. Il inclut les attentes sur le disque, le réseau, les verrous et l'ordonnanceur du système.
- Le **temps CPU** (*user time* + *system time*) : temps pendant lequel un cœur exécute activement les instructions du programme (mode utilisateur) ou du noyau pour son compte (mode noyau). Un programme multithread peut consommer 4 s de temps CPU en 1 s de temps mur. À l'inverse, un thread bloqué sur un mutex consomme 0 s de temps CPU pendant plusieurs secondes de temps mur.
- Le **débit** (*throughput*) : volume de travail traité par unité de temps (requêtes/s, Go/s, millions d'éléments/s). Optimiser le débit (par exemple en regroupant les opérations par lots, ou *batching*) dégrade parfois la latence individuelle.

Pour la latence, une valeur unique ne suffit pas. Les utilisateurs ressentent surtout la **latence de queue** (*tail latency*), c'est-à-dire les requêtes les plus lentes. On décrit la distribution complète avec des **percentiles** :

| Indicateur | Définition | Usage principal |
| :--- | :--- | :--- |
| **p50** (médiane) | 50 % des opérations sont plus rapides | Comportement typique hors valeurs extrêmes |
| **p90 / p95** | 90 % ou 95 % des opérations sont plus rapides | Dégradation modérée sur une part visible du trafic |
| **p99** | 1 opération sur 100 est plus lente | Objectif de niveau de service (SLO) courant |
| **p99.9 / p99.99** | 1 opération sur 1 000 ou 10 000 est plus lente | Finance, télécoms, jeux en ligne, systèmes temps réel |

#### Le piège de la *Coordinated Omission* et la réponse HdrHistogram

Gil Tene a popularisé le biais de **Coordinated Omission** (*omission coordonnée*). Ce biais apparaît dès qu'un banc de test fonctionne en **boucle fermée** (*closed-loop*) : le générateur envoie une requête, **attend la réponse**, puis envoie la requête suivante.

Imaginez un système censé répondre en 1 ms à raison de 1 000 requêtes par seconde. Le système gèle soudain pendant 100 ms (défaut de page, *garbage collection* côté client, préemption noyau ou contention de verrou). Un banc en boucle fermée n'enregistre qu'une seule mesure à 100 ms, car il s'est arrêté d'envoyer des requêtes pendant la pause. En réalité, 99 requêtes auraient dû partir pendant ce gel et auraient subi une attente de 99 ms, 98 ms, 97 ms, jusqu'à 1 ms. Le banc efface donc la file d'attente et affiche un p99 faussement rassurant.

Deux parades éliminent ce biais :

1. Utiliser un générateur de charge en **boucle ouverte** (*open-loop*) qui envoie les requêtes selon un calendrier fixe, indépendamment des réponses déjà reçues.
2. Enregistrer les temps dans un **HdrHistogram** (*High Dynamic Range Histogram*, [HdrHistogram_c](https://github.com/HdrHistogram/HdrHistogram_c)). Cette structure conserve une précision configurable (souvent 3 chiffres significatifs) sur plusieurs ordres de grandeur (de la nanoseconde à l'heure) avec une empreinte mémoire constante et un surcoût très faible. Elle fournit surtout `hdr_record_corrected_value`, qui injecte les échantillons manqués lorsqu'une latence dépasse l'intervalle théorique attendu entre deux requêtes.

```cpp
// Exemple : enregistrement de latences en nanosecondes avec HdrHistogram_c
// Compilation : g++ -O3 -std=c++20 latency_demo.cpp -lhdr_histogram -o latency_demo
#include <hdr/hdr_histogram.h>

#include <chrono>
#include <cstdint>
#include <cstdio>

void handle_request(); // Fonction métier à mesurer

int main() {
    hdr_histogram* hist = nullptr;
    // Plage : 1 ns à 10 s (10e9 ns), 3 chiffres significatifs
    if (hdr_init(1, 10'000'000'000LL, 3, &hist) != 0) {
        std::fprintf(stderr, "Échec d'initialisation de HdrHistogram\n");
        return 1;
    }

    constexpr int64_t expected_interval_ns = 1'000'000; // 1 ms entre requêtes (1 000 req/s)
    constexpr int iterations = 10'000;

    for (int i = 0; i < iterations; ++i) {
        const auto t0 = std::chrono::steady_clock::now();
        handle_request();
        const auto t1 = std::chrono::steady_clock::now();

        const int64_t latency_ns =
            std::chrono::duration_cast<std::chrono::nanoseconds>(t1 - t0).count();

        // Corrige automatiquement la Coordinated Omission si latency_ns > expected_interval_ns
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

### 1.2 Les modèles matériels et analytiques guident le diagnostic

Mesurer des secondes indique *si* le code est lent, jamais *pourquoi*. Les modèles analytiques relient le temps d'exécution au fonctionnement réel du processeur et du système.

#### Compteurs matériels fondamentaux (PMU)

Les processeurs modernes embarquent une unité matérielle de surveillance des performances (*Performance Monitoring Unit*, PMU). Elle compte sans ralentir le code :

- **IPC** (*Instructions Per Cycle*) : nombre moyen d'instructions validées (*retired*) par cycle d'horloge. Un processeur *superscalar* moderne peut dépasser un IPC de 3 à 5 sur un calcul bien alimenté. Un IPC inférieur à 1 signale souvent un blocage mémoire ou des erreurs de prédiction de branchement. Attention : un IPC élevé ne prouve pas l'efficacité si l'algorithme exécute trop d'instructions inutiles.
- **Taux de *cache miss*** : défauts d'accès dans les caches de données et d'instructions (**L1i**, **L1d**, **L2**, **LLC** pour *Last Level Cache*). Un accès L1d coûte environ 4 à 5 cycles ; un accès RAM coûte environ 150 à 300 cycles.
- **Erreurs de prédiction de branchement** (*branch mispredictions*) : chaque mauvaise prédiction vide le pipeline et coûte 15 à 20 cycles perdus.
- **Défauts de TLB** (**iTLB** / **dTLB**) : échecs de traduction entre adresses virtuelles et physiques, fréquents sur les grands tableaux parcourus de façon aléatoire ou les binaires obèses.
- **Bande passante mémoire** (Go/s) : débit réel échangé entre les cœurs et les contrôleurs DRAM.

#### Le modèle Roofline situe le code entre mémoire et calcul

Proposé par Williams, Waterman et Patterson (2009), le **modèle Roofline** représente la performance atteignable en fonction de l'**intensité arithmétique**, c'est-à-dire le rapport entre le nombre d'opérations de calcul (FLOP ou opérations entières) et le nombre d'octets transférés depuis la mémoire :

- **Région *Memory-Bound*** (à gauche du coude) : l'intensité arithmétique est faible. La performance est plafonnée par la bande passante mémoire (`Bande passante × Intensité`). Optimiser les opérations arithmétiques ne sert à rien ; il faut réduire les transferts, compresser les données ou améliorer la réutilisation en cache.
- **Région *Compute-Bound*** (à droite du coude) : l'intensité arithmétique est élevée. La performance est plafonnée par la puissance de calcul crête (unités vectorielles SIMD, FMA). Il faut vectoriser ou réduire le nombre d'opérations.

On trace souvent plusieurs plafonds obliques (L1, L2, LLC, DRAM) : c'est le *Cache-Aware Roofline Model* utilisé notamment par Intel Advisor et Nsight Compute.

#### Top-Down Microarchitecture Analysis (TMA / TMAM)

Conçue par Ahmad Yasin (ISPASS 2014), la méthode **Top-Down** remplace la lecture chaotique de centaines de compteurs PMU par un arbre de décision hiérarchique. Elle classe chaque **emplacement de pipeline** (*pipeline slot* : capacité maximale d'émission du processeur à chaque cycle) dans quatre catégories mutuellement exclusives au niveau 1 :

```mermaid
flowchart TD
    S["Pipeline Slots (100 %)"] --> R["Retiring (travail utile)"]
    S --> BS["Bad Speculation (spéculation gaspillée)"]
    S --> FE["Frontend Bound (manque d'instructions)"]
    S --> BE["Backend Bound (exécution bloquée)"]
    FE --> FL["Fetch Latency (L1i, iTLB, bulles)"]
    FE --> FB["Fetch Bandwidth (décodeur, µop cache)"]
    BS --> BM["Branch Mispredicts"]
    BS --> MC["Machine Clears"]
    BE --> MB["Memory Bound (L1/L2/L3/DRAM/Store)"]
    BE --> CB["Core Bound (ports ALU/SIMD, dépendances)"]
```

La méthode se décline aujourd'hui sur les trois grandes architectures :

- **Intel** : prise en charge matérielle directe des métriques TMA (Top-Down niveaux 1 à 4) et échantillonnage précis **PEBS** (*Processor Event-Based Sampling*).
- **AMD** : profilage précis **IBS** (*Instruction-Based Sampling*) et métriques Top-Down dans `perf` et **AMD uProf**.
- **ARM** : extension **SPE** (*Statistical Profiling Extension*) pour échantillonner latences mémoire et branchements sur serveurs ARMv8.2+ (Neoverse, Graviton).

#### Méthodes système et lois de scalabilité

Pour relier le code à l'infrastructure et au multithreading, quatre outils conceptuels restent indispensables :

- **Méthode USE** (Brendan Gregg) : pour chaque ressource (CPU, mémoire, disque, réseau, verrous), vérifier son **Utilisation** (*Utilization*), sa **Saturation** (files d'attente) et ses **Erreurs** (*Errors*).
- **Méthode RED** (pour les services) : suivre le débit (**Rate**), le taux d'erreurs (**Errors**) et la durée (**Duration**).
- **Loi d'Amdahl** : si une fraction séquentielle `s` (entre 0 et 1) ne peut pas être parallélisée, l'accélération maximale sur `N` cœurs vaut `1 / (s + (1 - s) / N)`. Même avec 5 % de code séquentiel, l'accélération plafonne à 20× avec une infinité de cœurs. La **loi de Gustafson** tempère ce résultat lorsque la taille du problème grandit avec le nombre de cœurs.
- **Loi de Little** : `L = λ × W`. Le nombre moyen d'opérations en cours `L` égale le débit d'arrivée `λ` multiplié par la latence moyenne `W`. Elle sert à dimensionner les pools de threads et à repérer une saturation.
- **Modèle universel de scalabilité (USL)** (Neil Gunther) : modélise la capacité réelle `C(N) = N / (1 + α(N - 1) + β × N × (N - 1))`. Le terme `α` capture la **contention** (files d'attente sur un verrou, plafonnement asymptotique). Le terme `β` capture la **cohérence** (invalidation de lignes de cache, trafic NUMA entre cœurs), qui explique pourquoi ajouter des threads finit par faire **baisser** le débit.

### 1.3 Mémoire, concurrence et énergie complètent le triptyque temps/CPU

Un état de l'art moderne ne se limite plus au temps d'exécution :

- **Empreinte mémoire** : mémoire résidente réelle (**RSS**, *Resident Set Size*), pic du tas (*peak heap*), nombre et taux d'allocations dynamiques par seconde, fragmentation et volume d'allocations temporaires détruites très vite.
- **Profilage de concurrence** : temps passé **On-CPU** (en exécution) contre temps passé **Off-CPU** (endormi sur un verrou, une E/S, un `futex` ou en attente de l'ordonnanceur).
- **Efficacité énergétique** : énergie consommée mesurée en joules via **RAPL** (*Running Average Power Limit* sur Intel et AMD), décomposée en domaines `energy-pkg` (socket entier), `energy-cores` (cœurs seuls), `energy-dram` (mémoire) et `energy-psys` (plateforme). Pour comparer deux optimisations qui jouent à la fois sur le temps et la puissance, on utilise souvent l'**EDP** (*Energy-Delay Product* = Énergie × Temps) : une optimisation qui double la puissance pour diviser le temps par 2 dégrade ou conserve l'EDP selon le contexte, alors qu'une optimisation qui réduit l'accès DRAM améliore les deux.

---

## 2. Maîtriser les statistiques, les pièges et les biais expérimentaux

Un benchmark mal conçu produit des chiffres faux avec une grande apparence de précision. Cette section détaille les biais les plus fréquents en C++ et les méthodes éprouvées pour les neutraliser.

### 2.1 Pourquoi la moyenne arithmétique trompe dans les benchmarks

Les temps d'exécution ne suivent presque jamais une loi normale (courbe en cloche). Une distribution de benchmark est **asymétrique à droite** (les interruptions système et défauts de cache allongent la queue, rien ne raccourcit le temps en dessous de la limite physique) et parfois **multimodale** (changement de fréquence CPU ou migration de cœur).

Dans ces conditions, la moyenne arithmétique et l'écart-type classique sont très sensibles aux valeurs aberrantes (*outliers*). Préférez ces indicateurs robustes :

| Indicateur | Ce qu'il mesure | Quand l'utiliser |
| :--- | :--- | :--- |
| **Médiane (p50)** | Valeur centrale insensible aux pics extrêmes | Comparaison courante de deux versions |
| **Minimum** | Borne inférieure la moins bruitée | Microbenchmark mono-thread sur machine calme (jamais seul pour des SLO) |
| **Moyenne tronquée (*trimmed mean*)** | Moyenne après retrait des X % extrêmes | Compromis stable lorsque les pics sont rares mais non nuls |
| **IQR / MAD** | Écart interquartile / écart absolu médian | Mesurer la dispersion sans être trompé par quelques pics |
| **Bootstrap non paramétrique** | Intervalle de confiance par rééchantillonnage | Estimer l'incertitude sur n'importe quelle métrique sans supposer de loi normale |

Pour décider si une version B est réellement plus rapide qu'une version A, n'utilisez pas une simple comparaison de moyennes :

- **Test U de Mann-Whitney** (*Wilcoxon rank-sum*) : test non paramétrique robuste qui compare les rangs des deux échantillons. Il ne suppose pas de distribution gaussienne. C'est le test par défaut de `compare.py` dans Google Benchmark.
- **Test t de Welch** : acceptable si la taille des échantillons est grande et la distribution proche de la symétrie, sans supposer des variances égales.
- **Test de Kolmogorov-Smirnov (KS)** : détecte un changement global de la forme de la distribution (par exemple une queue plus longue même si la médiane ne bouge pas).
- **Taille d'effet** : une différence peut être statistiquement significative (faible *p-value*) mais négligeable en pratique (0,1 %). Associez toujours la *p-value* à une taille d'effet comme le **delta de Cliff** ou la statistique **$A_{12}$ de Vargha-Delaney** (probabilité qu'une mesure tirée au hasard dans B batte une mesure de A).

#### La méthodologie Kalibera & Jones (ISMM 2013)

Dans *Rigorous Benchmarking in Reasonable Time*, Tomáš Kalibera et Richard Jones ont montré que la variabilité provient de plusieurs **niveaux hiérarchiques** : entre différentes compilations (*builds*), entre différentes exécutions du processus (*executions*) et entre les itérations internes d'une même exécution (*iterations*).

Répéter 100 000 fois la boucle interne ne réduit jamais le bruit causé par la disposition mémoire fixée au lancement du processus. Leur méthode modélise la variance à chaque niveau pour choisir un nombre minimal mais suffisant d'exécutions indépendantes et d'itérations internes. Elle produit ensuite des **intervalles de confiance sur le ratio de performance** (par exemple « B est 4,2 % plus rapide que A, IC à 95 % : [3,6 %, 4,8 %] »), beaucoup plus honnêtes qu'un simple pourcentage.

### 2.2 Déjouer les optimisations agressives du compilateur

Un compilateur C++ moderne (`-O2`, `-O3`, LTO) supprime tout calcul qui ne produit aucun effet observable. Dans un microbenchmark, quatre optimisations détruisent fréquemment la mesure :

1. **Élimination de code mort** (*Dead Code Elimination*, DCE) : si le résultat d'un appel n'est pas lu, l'appel entier disparaît. Le temps mesuré tombe à 0 ns.
2. **Évaluation constante** (*constant folding*) : si les entrées sont connues à la compilation, le compilateur calcule la réponse une seule fois avant l'exécution.
3. **Sortie d'invariants de boucle** (*Loop-Invariant Code Motion*, LICM) : si la fonction retourne toujours le même résultat sur les mêmes entrées dans la boucle, le compilateur l'exécute une seule fois *avant* la boucle.
4. **Dévirtualisation et *inlining* opportuniste** : dans un benchmark isolé, le compilateur connaît le type concret d'un objet polymorphe et supprime l'appel virtuel qui existerait pourtant en production.

Pour bloquer ces optimisations sans introduire un gros surcoût, utilisez les barrières dédiées :

- `benchmark::DoNotOptimize(expr)` (Google Benchmark) ou `ankerl::nanobench::doNotOptimizeAway(expr)` : force le compilateur à supposer que la valeur est lue ou modifiée en registre ou en mémoire. **Point critique** : passez une *lvalue* non-`const` lorsque vous voulez empêcher la suppression d'effets sur un objet, car `DoNotOptimize` n'interdit pas au compilateur de simplifier l'expression *avant* de stocker son résultat.
- `benchmark::ClobberMemory()` (Google Benchmark) : force le compilateur à vider toutes les écritures en attente vers la mémoire globale. Pour un objet local, vous devez d'abord « échapper » son pointeur de données avec `DoNotOptimize(data)`.
- En pur C++ (sans framework), on peut s'appuyer sur une courte instruction d'assembleur vide (GCC/Clang) et `std::atomic_signal_fence(std::memory_order_acq_rel)` pour bloquer le réordonnancement du compilateur, sans émettre d'instruction CPU barrière coûteuse.

```cpp
// Avant : le compilateur supprime ou sort entièrement le calcul de la boucle
static void BM_PushBack_BIAISE(benchmark::State& state) {
    for (auto _ : state) {
        std::vector<int> v;
        v.reserve(1);
        v.push_back(42); // Effet non observable : souvent éliminé en -O3
    }
}

// Après : la mémoire est échappée puis marquée modifiée
static void BM_PushBack_CORRIGE(benchmark::State& state) {
    for (auto _ : state) {
        std::vector<int> v;
        v.reserve(1);
        auto* data = v.data();          // lvalue non-const
        benchmark::DoNotOptimize(data); // Échappe le tampon local
        v.push_back(42);
        benchmark::ClobberMemory();     // Force l'écriture réelle de 42 en mémoire
    }
}

// Alternative autonome sans dépendance (GCC / Clang)
template <typename T>
inline void do_not_optimize(T& value) {
    asm volatile("" : "+r,m"(value) : : "memory");
}
```

### 2.3 Maîtriser les biais de disposition du code et de la mémoire

Dans leur article fondateur *Producing Wrong Data Without Doing Anything Obviously Wrong!* (ASPLOS 2009), Todd Mytkowicz, Amer Diwan, Matthias Hauswirth et Peter F. Sweeney ont démontré qu'un détail en apparence anodin fausse radicalement une mesure. Modifier la **taille des variables d'environnement Unix** ou changer l'**ordre des fichiers objets (`.o`) à l'édition de liens** déplace les adresses du code et de la pile. Ces décalages modifient l'alignement dans les lignes de cache, le TLB et les tables du prédicteur de branchement. Les auteurs ont observé des écarts suffisamment grands pour **inverser la conclusion** sur l'utilité d'une optimisation compilateur.

Pour contrer ce biais invisible :

- **Stabilizer** (Curtsinger et Berger, ASPLOS 2013) : outil de recherche qui randomise dynamiquement la disposition du code, de la pile et du tas au chargement et pendant l'exécution. En moyennant des exécutions sous différentes dispositions, il mesure la performance *espérée* plutôt qu'une configuration heureuse ou malheureuse.
- **Alignement explicite** : pour stabiliser les comparaisons en laboratoire, compilez parfois avec `-falign-functions=64 -falign-loops=64` afin de limiter l'impact de petits décalages d'adresses autour des frontières de ligne de cache (64 octets sur x86-64).
- **Vigilance sur le *4K aliasing* et les conflits de *cache sets*** : sur x86, deux adresses séparées par un multiple exact de 4 096 octets peuvent créer une fausse dépendance dans le tampon de chargements/écritures (*store-to-load forwarding*).
- **Prévention du *false sharing*** (faux partage) : si deux threads écrivent dans deux variables distinctes placées sur la même ligne de cache, la ligne rebondit entre les cœurs. En C++17+, séparez ces variables avec `alignas(std::hardware_destructive_interference_size)` (attention : certaines combinaisons GCC/ABI émettent un avertissement si cette constante est utilisée dans un en-tête d'ABI publique).

### 2.4 Contrôler l'environnement matériel et système sous Linux

Sur un poste de travail classique, les économies d'énergie, le *Turbo Boost* et les tâches de fond ajoutent facilement 10 à 30 % de bruit. Un protocole strict sous Linux applique les leviers suivants :

1. **Gouverneur de fréquence** : fixez le gouverneur en mode `performance` (`cpupower frequency-set -g performance`).
2. **Désactivation du Turbo Boost** : les fréquences turbo varient selon la température et la charge des autres cœurs. Désactivez-les sur Intel (`/sys/devices/system/cpu/intel_pstate/no_turbo` = `1`) ou AMD (`/sys/devices/system/cpu/cpufreq/boost` = `0`).
3. **Épinglage CPU et localité NUMA** : forcez l'exécution sur un cœur physique précis (`taskset -c 2`) et liez la mémoire au nœud NUMA local (`numactl --cpunodebind=0 --membind=0`). Évitez de partager un cœur physique avec son *sibling* Hyper-Threading / SMT.
4. **Désactivation de l'ASLR** : `setarch $(uname -m) -R` désactive la randomisation des adresses mémoire d'une exécution à l'autre (utile pour reproduire un profil précis ; à l'inverse, conservez l'ASLR si vous voulez *échantillonner* la sensibilité à la disposition mémoire façon Mytkowicz).
5. **Isolation noyau dédiée** (serveurs de benchmark) : les paramètres noyau `isolcpus=2,3 nohz_full=2,3 rcu_nocbs=2,3` réservent ces cœurs en retirant les tâches et interruptions périodiques du noyau.
6. **Chauffe préalable (*warmup*) et stabilité thermique** : exécutez quelques secondes d'itérations non mesurées pour remplir les caches, chauffer le prédicteur de branchement et stabiliser l'allocateur et la température du silicium.
7. **Exécution alternée A/B (*interleaving*)** : n'exécutez jamais 20 fois A puis 20 fois B. Alternez `A, B, A, B, ...` afin que toute dérive thermique ou tâche de fond affecte également les deux versions.

```bash
#!/usr/bin/env bash
# Préparation, exécution alternée A/B et restauration sur Linux (privilèges root requis pour sysfs)
set -euo pipefail

BIN_A="${1:?Chemin vers binaire A}"
BIN_B="${2:?Chemin vers binaire B}"
CPU_CORE=2
ARCH="$(uname -m)"

# Sauvegarde minimaliste de l'état courant
OLD_GOV="$(cat /sys/devices/system/cpu/cpu${CPU_CORE}/cpufreq/scaling_governor)"
TURBO_FILE=""
OLD_TURBO=""
if [[ -w /sys/devices/system/cpu/intel_pstate/no_turbo ]]; then
    TURBO_FILE="/sys/devices/system/cpu/intel_pstate/no_turbo"
    OLD_TURBO="$(cat "$TURBO_FILE")"
    echo 1 > "$TURBO_FILE" # Désactive Turbo Intel
elif [[ -w /sys/devices/system/cpu/cpufreq/boost ]]; then
    TURBO_FILE="/sys/devices/system/cpu/cpufreq/boost"
    OLD_TURBO="$(cat "$TURBO_FILE")"
    echo 0 > "$TURBO_FILE" # Désactive Boost AMD
fi

restore() {
    echo "$OLD_GOV" > "/sys/devices/system/cpu/cpu${CPU_CORE}/cpufreq/scaling_governor" || true
    [[ -n "$TURBO_FILE" ]] && echo "$OLD_TURBO" > "$TURBO_FILE" || true
}
trap restore EXIT

echo performance > "/sys/devices/system/cpu/cpu${CPU_CORE}/cpufreq/scaling_governor"

# Exécution alternée A/B (10 paires) sur cœur épinglé, sans ASLR, localité NUMA 0
for run in $(seq 1 10); do
    setarch "$ARCH" -R numactl --membind=0 taskset -c "$CPU_CORE" "$BIN_A" \
        --benchmark_format=json --benchmark_out="res_a_${run}.json" >/dev/null
    setarch "$ARCH" -R numactl --membind=0 taskset -c "$CPU_CORE" "$BIN_B" \
        --benchmark_format=json --benchmark_out="res_b_${run}.json" >/dev/null
done
```

### 2.5 Choisir la bonne horloge : `std::chrono`, `RDTSCP` et `CNTVCT_EL0`

Toutes les horloges ne mesurent pas la même chose et n'ont pas le même coût.

#### Horloges standard C++

- **`std::chrono::steady_clock`** : **à utiliser par défaut**. Elle est monotone (ne recule jamais lors d'une synchronisation NTP). Sous Linux, elle s'appuie sur `clock_gettime(CLOCK_MONOTONIC)` via le vDSO (sans vrai appel système coûteux), pour un surcoût typique de **15 à 30 ns**. Pour mesurer un bloc de 5 ns, il faut donc toujours le mesurer sur une boucle de centaines d'itérations.
- **`std::chrono::system_clock`** : inadaptée au benchmarking, car soumise aux sauts d'horloge murale (NTP, changement d'heure).
- **`std::chrono::high_resolution_clock`** : évitez-la dans du code portable, car la norme n'impose pas sa monotonie (c'est souvent un simple alias de `steady_clock` ou `system_clock`).

#### Compteurs matériels bas niveau et exécution dans le désordre

Sur les processeurs *out-of-order*, une instruction de lecture du compteur peut s'exécuter *avant* la fin du bloc mesuré ou *après* le début du code suivant. Il faut donc sérialiser le pipeline.

- **x86-64 (`RDTSC`, `RDTSCP`, `LFENCE`)** : conformément aux recommandations modernes dérivées de la note technique Intel (*How to Benchmark Code Execution Times on Intel IA-32 and IA-64 Instruction Set Architectures*), `LFENCE` est beaucoup plus légère que l'historique instruction `CPUID`. En début de mesure, `LFENCE` puis `RDTSC` empêchent la fuite d'instructions antérieures et la réorganisation. En fin de mesure, `RDTSCP` attend la fin des instructions précédentes et retourne l'identifiant du processeur dans `aux` (permettant de détecter une migration de cœur), puis un `LFENCE` bloque les instructions suivantes.
- **Piège critique de l'`invariant TSC`** : sur presque tous les processeurs x86-64 modernes, le drapeau `invariant_tsc` signifie que `RDTSC` avance à une **fréquence de référence constante** (proche de la fréquence nominale), même si le CPU est en veille ou en Turbo Boost. `RDTSC` est donc une excellente horloge murale haute résolution, mais **ne compte plus les vrais cycles CPU** dès que la fréquence change. Pour mesurer les vrais cycles (`cycles`), lisez les compteurs PMU via `perf_event_open` (ou `RDPMC` si autorisé).
- **ARM64 (`CNTVCT_EL0` + `ISB`)** : sur ARM64 (Apple Silicon, AWS Graviton), le registre `CNTVCT_EL0` joue le rôle du TSC, encadré par la barrière d'instructions `ISB`. Sa fréquence `CNTFRQ_EL0` est souvent faible comparée au cœur CPU (par exemple 24 MHz sur Apple Silicon, soit ~41,7 ns de résolution, ou 1 GHz sur les implémentations ARMv8.6+ récentes). Pour une résolution au cycle CPU, utilisez `PMCCNTR_EL0` via `perf_event_open`.

```cpp
// Lecture sérialisée des compteurs d'horodatage bas niveau (x86-64 et ARM64)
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
    // RDTSCP attend les instructions précédentes et lit aussi IA32_TSC_AUX (core_id)
    const uint64_t tsc = __rdtscp(&core_id);
    _mm_lfence(); // Empêche les instructions suivantes de remonter avant RDTSCP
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

## 3. Microbenchmarker le code C++ et analyser les boucles statiquement

Un microbenchmark mesure un petit fragment de code isolé (fonction, conteneur, parseur, noyau SIMD). Couplé à l'analyse statique de l'assembleur, il permet d'itérer très vite sur la conception algorithmique et la structure des données.

### 3.1 Connaître les limites du microbenchmark (*Microbenchmark Fallacy*)

Le microbenchmark brille pour comparer deux algorithmes, valider un noyau de calcul ou vérifier une complexité asymptotique. En revanche, il peut induire en erreur lorsqu'on extrapole directement ses chiffres à l'application entière :

- **Cache chaud artificiel** : répéter la même opération sur un petit tableau maintient 100 % des données dans le cache L1/L2, alors qu'en production elles résident souvent en DRAM.
- **Prédicteur de branchement trop optimiste** : des données synthétiques répétitives rendent les branches prévisibles à 99,9 %, masquant un coût de *branch misprediction* réel sur des données aléatoires.
- **Absence de contention** : un microbenchmark mono-thread ne voit jamais les conflits de lignes de cache ni la pression sur l'allocateur global.

La règle saine consiste donc à **valider tout gain micro sur un benchmark réaliste de bout en bout (macrobenchmark)** avant de célébrer ou de complexifier le code.

### 3.2 Google Benchmark (v1.9+) reste la référence industrielle

[Google Benchmark](https://github.com/google/benchmark) structure les microbenchmarks comme des tests unitaires. Depuis la branche **v1.9**, la bibliothèque exige **C++17** pour sa compilation et offre un écosystème complet : sorties console/JSON/CSV, compteurs personnalisés, estimation de complexité asymptotique, multithreading, compteurs matériels PMU via `libpfm` et comparaison statistique via `compare.py`.

#### Intégration CMake (`CMakeLists.txt`)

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

#### Exemple complet : `DoNotOptimize`, `ClobberMemory`, `UserCounters` et complexité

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
        benchmark::DoNotOptimize(data); // Échappe la mémoire locale (lvalue non-const)
        v.push_back(42);
        benchmark::ClobberMemory();     // Force l'écriture réelle en mémoire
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

    // Estimation automatique de la complexité O(N)
    state.SetComplexityN(state.range(0));

    // Débit exprimé en octets/s (puissance de 1024 via OneK::kIs1024)
    state.counters["BytesPerSec"] = benchmark::Counter(
        static_cast<double>(len),
        benchmark::Counter::kIsIterationInvariantRate,
        benchmark::Counter::OneK::kIs1024);

    // Temps moyen par opération (taux inversé)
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

#### Exécution statistique, compteurs PMU et comparaison `compare.py`

```bash
# 15 répétitions agrégées avec sortie JSON (filtre par regex si besoin)
./build/my_benchmarks \
    --benchmark_repetitions=15 \
    --benchmark_report_aggregates_only=true \
    --benchmark_format=json \
    --benchmark_out=baseline.json

# Avec compteurs matériels PMU (si Google Benchmark est compilé avec libpfm)
./build/my_benchmarks \
    --benchmark_perf_counters=PERF_COUNT_HW_CPU_CYCLES,PERF_COUNT_HW_CACHE_MISSES,PERF_COUNT_HW_BRANCH_MISSES

# Comparaison statistique entre deux captures (inclut le test U de Mann-Whitney)
python3 build/_deps/google_benchmark-src/tools/compare.py benchmarks baseline.json candidate.json
```

### 3.3 `ankerl::nanobench` privilégie la légèreté et les compteurs natifs

Développée par Martin Ankerl, [`ankerl::nanobench`](https://github.com/martinus/nanobench) est une bibliothèque **header-only** ultra-rapide qui s'auto-calibre en quelques millisecondes. Sous Linux, elle lit directement cinq compteurs matériels via `perf_event_open` (instructions, cycles, IPC, branches et *branch misses*), sans nécessiter `libpfm`. Appelez `performanceCounters(false)` pour désactiver ces cinq colonnes et leur mesure. Ses résultats s'exportent grâce à des templates **Mustache** intégrés (`json()`, `csv()`, `htmlBoxplot()`).

```cpp
#define ANKERL_NANOBENCH_IMPLEMENT
#include <nanobench.h>

#include <cmath>
#include <fstream>
#include <random>

int main() {
    ankerl::nanobench::Bench bench;
    bench.title("Générateurs pseudo-aléatoires")
         .unit("nombre")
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

    // Export HTML interactif (boxplot) et CSV
    std::ofstream html("report.html");
    ankerl::nanobench::render(ankerl::nanobench::templates::htmlBoxplot(), bench, html);

    std::ofstream csv("report.csv");
    bench.render(ankerl::nanobench::templates::csv(), csv);
    return 0;
}
```

### 3.4 Catch2 v3 réunit tests unitaires et benchmarks dans un même binaire

[Catch2 v3](https://github.com/catchorg/Catch2) est passé à une **bibliothèque compilée** modulaire (plus rapide à compiler que l'ancien en-tête unique v2). On la lie avec la cible CMake `Catch2::Catch2WithMain`. Son module de benchmark applique un rééchantillonnage **bootstrap** et signale automatiquement la variance due aux valeurs aberrantes.

La macro `BENCHMARK` mesure directement une expression, mais inclut toute initialisation placée à l'intérieur. Pour **exclure le *setup* du chronométrage**, utilisez `BENCHMARK_ADVANCED` et la méthode `meter.measure(...)` de `Catch::Benchmark::Chronometer` (ainsi que `meter.runs()` pour préparer un jeu de données par exécution si la fonction le modifie).

```cmake
# CMakeLists.txt (extrait Catch2 v3)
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

TEST_CASE("Somme d'un vecteur", "[benchmark]") {
    BENCHMARK_ADVANCED("std::accumulate sur 4096 entiers")(Catch::Benchmark::Chronometer meter) {
        // Phase de préparation : NON incluse dans le temps mesuré
        std::vector<int> data(4096);
        std::iota(data.begin(), data.end(), 1);

        // Phase mesurée : retourner la valeur bloque l'élimination de code mort
        meter.measure([&data] {
            return sum_vec(data);
        });
    };
}
```

### 3.5 Outils complémentaires et macrobenchmarking CLI avec Hyperfine

- **[Quick-Bench](https://quick-bench.com)** : bac à sable web basé sur Google Benchmark pour comparer deux extraits C++ en un clic, avec visualisation graphique et passage direct vers l'assembleur.
- **[Compiler Explorer](https://godbolt.org)** : référence incontournable pour inspecter le code assembleur généré par GCC, Clang ou MSVC et intégrer directement l'outil `llvm-mca` dans le navigateur.
- **Autres bibliothèques C++** : **Celero**, **Picobench** (très minimaliste) et **Nonius** (à l'origine de l'approche statistique reprise par Catch2) restent connues, mais Google Benchmark, nanobench et Catch2 v3 concentrent l'essentiel de l'adoption en 2026.
- **[Hyperfine](https://github.com/sharkdp/hyperfine)** : référence en ligne de commande pour le **macrobenchmarking** d'exécutables complets (chauffe automatique, détection d'outliers, export JSON/CSV/Markdown, commandes paramétrées).

```bash
# Comparaison macro de deux binaires avec warmup automatique et export Markdown
hyperfine \
    --warmup 5 \
    --runs 20 \
    --export-markdown macro_bench.md \
    --export-json macro_bench.json \
    './build_base/parser large_input.json' \
    './build_opt/parser large_input.json'
```

### 3.6 Analyse statique microarchitecturale sans exécuter le code

Avant même de lancer une mesure bruitée sur une machine, trois outils prédisent le débit et la pression sur les ports d'exécution d'une boucle chaude directement à partir du code machine :

- **[LLVM-MCA](https://llvm.org/docs/CommandGuide/llvm-mca.html)** (*LLVM Machine Code Analyzer*) : simule l'exécution cycle par cycle à l'aide des modèles de scheduling internes de LLVM (x86-64, ARM64, RISC-V). Il affiche l'IPC estimé, le goulot de ressources et la pression port par port.
- **[uiCA](https://uica.uops.info)** (*uops.info Code Analyzer*) : développé par **Andreas Abel et Jan Reineke (Université de la Sarre)** et publié à **ICS 2022**. Grâce à un modèle paramétrique très détaillé des pipelines Intel Core, uiCA atteint typiquement **moins de 1 % d'erreur** sur les blocs de base, contre 9 à 36 % pour les anciens outils statiques (IACA, anciens modèles LLVM-MCA).
- **[OSACA](https://github.com/RRZE-HPC/OSACA)** (*Open Source Architecture Code Analyzer*, FAU Erlangen) : analyseur open-source multi-architecture supportant x86-64 (Intel et AMD) et ARM64, idéal pour comparer le chemin critique et le débit de noyaux HPC.

```cpp
// Marqueurs LLVM-MCA intégrés dans une boucle C++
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
# Analyse statique directe de la sortie assembleur Clang pour AMD Zen 4
clang++ -O3 -march=znver4 -S -o - dot.cpp | llvm-mca -mcpu=znver4 -iterations=100
```

### 3.7 Comparatif des outils de microbenchmarking et d'analyse statique

| Outil | Catégorie | Dépendance / Intégration | Points forts | Limites principales |
| :--- | :--- | :--- | :--- | :--- |
| **Google Benchmark v1.9+** | Microbenchmark | CMake / Bazel (C++17+) | Standard industriel, JSON/CSV, `libpfm`, `compare.py`, complexité | Verbosité, compilation un peu plus lourde |
| **`ankerl::nanobench`** | Microbenchmark | Header-only (C++11–23) | Ultra-rapide, 5 compteurs Linux intégrés, exports Mustache | Moins outillé pour le multithreading complexe |
| **Catch2 v3** | Tests + Microbenchmark | Bibliothèque compilée (`Catch2WithMain`) | Unifie tests et benchmarks, bootstrap intégré | Moins adapté aux comparaisons PMU avancées |
| **Hyperfine** | Macrobenchmark CLI | Binaire externe (Rust) | Warmup auto, détection d'outliers, zéro modification du code | Boîte noire (temps total du processus uniquement) |
| **Quick-Bench** | Bac à sable web | Navigateur | Comparaison instantanée + assembleur | Machine partagée non contrôlée |
| **LLVM-MCA** | Analyse statique | Suite LLVM | Multi-architecture, intégré à Compiler Explorer | Ignore la DRAM réelle et les erreurs de branchement |
| **uiCA** | Analyse statique | Python / Web (`uica.uops.info`) | Précision < 1 % sur Intel Core (ICS 2022) | Centré sur les microarchitectures Intel |
| **OSACA** | Analyse statique | Python (CLI) | x86-64 (Intel/AMD) et ARM64, bon pour noyaux HPC | Analyse de boucles locales sans contexte mémoire |

---

## 4. Profiler le CPU par échantillonnage, instrumentation et analyse causale

Lorsque vous ignorez *où* le programme passe son temps, le profilage prend le relais du microbenchmark.

### 4.1 Quatre mécanismes et deux pièges fondamentaux : le *skid* et le déroulage de pile

| Approche | Fonctionnement | Surcoût typique | Usage recommandé |
| :--- | :--- | :--- | :--- |
| **Échantillonnage (*sampling*)** | Interrompt le CPU à fréquence fixe (ex. 999 Hz) ou sur débordement d'un compteur PMU | < 1 à 5 % | Profilage général et production |
| **Instrumentation manuelle / compilateur** | Insère des horodatages à l'entrée/sortie des fonctions ou des zones (`ZoneScoped`, `-finstrument-functions`) | Faible (zones larges) à élevé (fonctions courtes) | Analyse déterministe de *frames* et pipelines |
| **Instrumentation binaire / simulation** | Réécrit ou simule chaque instruction (Valgrind, Intel Pin, DynamoRIO) | ×10 à ×50 | Comptage déterministe en CI, analyse fine |
| **Traçage matériel** | Enregistre chaque branchement pris en silicium (**Intel PT**, **ARM CoreSight ETM**) | ~1 à 5 % (+ volume de traces) | Débogage de pics de latence rares à la nanoseconde |

#### Le *skid* (décalage d'attribution)

Lorsqu'un compteur matériel déborde, le processeur *out-of-order* a déjà exécuté plusieurs instructions supplémentaires avant de traiter l'interruption. L'échantillon est donc attribué quelques instructions *après* la vraie coupable : c'est le ***skid***. Pour l'éliminer :

- **Intel** : utilisez **PEBS** en ajoutant `:pp` ou `:ppp` dans `perf` (ex. `cycles:pp`).
- **AMD** : utilisez **IBS** (*Instruction-Based Sampling*).
- **ARM** : utilisez **SPE** (*Statistical Profiling Extension*).

#### Le déroulage de pile (*stack unwinding*) et l'avancée SFrame

Construire un *flamegraph* exige de reconstituer la pile d'appels (*call stack*) à chaque échantillon. Quatre techniques coexistent en 2026 :

1. **Pointeurs de cadre (*frame pointers*)** : compilez avec `-fno-omit-frame-pointer -mno-omit-leaf-frame-pointer`. Le déroulage se réduit à suivre une liste chaînée de registres en quelques nanosecondes, pour un surcoût CPU modeste (souvent < 1 à 2 % ; Fedora et Ubuntu récents l'activent désormais par défaut).
2. **DWARF (`.eh_frame`)** : utilisé avec `--call-graph dwarf` lorsqu'un binaire n'a pas de *frame pointers*. Le noyau copie la pile brute (souvent 8 à 64 Ko par échantillon) vers l'espace utilisateur : très coûteux en CPU et en bande passante disque.
3. **LBR (*Last Branch Record*)** : registre matériel (`--call-graph lbr` sur Intel) qui capture sans surcoût les 16 à 32 derniers appels/retours. Très rapide, mais profondeur limitée.
4. **SFrame (`.sframe`)** : format ELF compact et simple conçu pour le déroulage rapide sans sacrifier le registre de *frame pointer* ni parser le langage complexe de DWARF. Avec le support utilisateur dans **GNU Binutils 2.45+** et **glibc 2.42+** et l'infrastructure de **déroulage différé (*deferred unwinder*)** intégrée au noyau Linux, SFrame s'impose comme la solution d'avenir pour obtenir des piles fiables en contexte d'interruption NMI avec un surcoût minimal.

#### Compiler pour profiler sans fausser la mesure

**Ne profilez jamais un binaire compilé en `-O0`**. Sans optimisations, les abstractions C++ (itérateurs, `std::unique_ptr`, vues) dominent le profil alors qu'elles disparaissent en production. Compilez toujours en mode `RelWithDebInfo` enrichi :

```cmake
# Preset CMake recommandé pour le profilage C++ réaliste
add_compile_options(
    $<$<CONFIG:RelWithDebInfo>:-O2 -g -fno-omit-frame-pointer -mno-omit-leaf-frame-pointer>
)
add_link_options(
    $<$<CONFIG:RelWithDebInfo>:-Wl,--build-id>
)
```

Note : `-Wl,--build-id` inscrit une empreinte unique dans le binaire, indispensable pour associer les symboles de débogage séparés dans `perf`, `debuginfod`, Pyroscope ou Parca. Utilisez `-O3` à la place de `-O2` si c'est votre niveau d'optimisation de production.

### 4.2 L'écosystème Linux : `perf`, Hotspot, `samply`, `gprofng`, VTune, uProf et Valgrind

#### Linux `perf` et les FlameGraphs

`perf` est le couteau suisse du noyau Linux (`perf_events`). Choisissez toujours une fréquence première comme `-F 999` (plutôt que 1 000 Hz) pour éviter la résonance avec des minuteurs système périodiques (*lockstep sampling*).

```bash
# 1. Vue d'ensemble des compteurs et diagnostic Top-Down L1/L2
perf stat -d -d -d ./build/my_app arg1
sudo perf stat -M Topdown_L1 -a -- ./build/my_app arg1
sudo perf stat -M Topdown_L2 -a -- ./build/my_app arg1

# 2. Enregistrement précis sans skid (Intel PEBS :pp) avec frame pointers
perf record -e cycles:pp -F 999 -g --call-graph fp -o perf.data -- ./build/my_app arg1

# 3. Variante si les binaires n'ont pas de frame pointers (DWARF, plus lourd)
perf record -F 999 --call-graph dwarf,16384 -o perf_dwarf.data -- ./build/my_app arg1

# 4. Exploration CLI, annotation assembleur et comparaison différentielle
perf report -i perf.data --stdio --sort=dso,symbol
perf annotate -i perf.data --symbol='ma_fonction'
perf diff old_perf.data new_perf.data

# 5. Génération d'un FlameGraph SVG (scripts FlameGraph de Brendan Gregg)
perf script -i perf.data \
    | ./FlameGraph/stackcollapse-perf.pl \
    | ./FlameGraph/flamegraph.pl --demangle > flamegraph.svg
```

*(Des alternatives rapides à `flamegraph.pl` existent comme **Inferno** en Rust, **speedscope** ou **Firefox Profiler**.)*

#### KDAB Hotspot : l'interface graphique moderne pour `perf.data`

Développé par KDAB, [Hotspot](https://github.com/KDAB/hotspot) remplace avantageusement l'interface texte de `perf report`. Il ouvre directement `perf.data` (avec résolution hors ligne de symboles), affiche les *flamegraphs* interactifs, les vues *top-down* / *bottom-up*, la frise temporelle par thread et les annotations source/assembleur côte à côte.

#### `samply` : le profilage moderne en une commande

Écrit en Rust par Markus Stange, [`samply`](https://github.com/mstange/samply) fonctionne sous Linux et macOS (ainsi qu'avec des binaires Windows via ETW/symboles adaptés). Il pilote le profileur natif du système puis ouvre automatiquement le résultat dans **Firefox Profiler**, avec une interface fluide, une vue timeline multi-threads et une excellente gestion des fonctions *inlinées*.

```bash
# Capture et ouverture automatique dans Firefox Profiler
samply record ./build/my_app arg1

# Mode serveur/headless : sauvegarde dans un fichier JSON ouvrable plus tard
samply record --save-only -o profile.json.gz -- ./build/my_app arg1
```

#### `gprofng` : le successeur moderne de `gprof`

Historiquement développé chez Oracle puis intégré à **GNU Binutils**, `gprofng` remplace définitivement l'obsolète `gprof`. Contrairement à `gprof` (qui exige `-pg`, échoue sur les threads et ignore les bibliothèques partagées), `gprofng` profile les binaires C++ multithreadés sans recompilation spéciale, capture les compteurs matériels et fonctionne en environnement de production.

```bash
# Collecte puis affichage des fonctions les plus coûteuses
gprofng collect app -o test.er ./build/my_app arg1
gprofng display text -functions test.er
```

#### Suites constructeur : Intel VTune, `toplev` et AMD uProf

- **Intel VTune Profiler** : référence complète pour les CPU Intel (TMA niveaux 1–4, *Microarchitecture Exploration*, analyse mémoire, verrouillage, GPU Intel).
- **[`toplev`](https://github.com/andikleen/pmu-tools)** (dans `pmu-tools` d'Andi Kleen) : script Python léger et redoutable qui automatise la méthode **Top-Down L1 à L4** par-dessus `perf` sur Intel (et partiellement AMD).
- **AMD uProf** : équivalent officiel pour les processeurs AMD Ryzen et EPYC (Zen), exploitant **IBS**, la hiérarchie Top-Down et les métriques de puissance.

#### Valgrind (Callgrind et Cachegrind)

`Callgrind` et `Cachegrind` exécutent le programme dans une machine virtuelle logicielle qui simule un cache simplifié et compte exactement les instructions (`Ir`). Ils produisent un résultat **parfaitement déterministe** (idéal pour comparer deux commits en CI), visualisable dans **KCachegrind**. En contrepartie, **leur surcoût est massif (×20 à ×50)**, ils sérialisent les threads sur un seul cœur et ne simulent ni l'exécution *out-of-order* ni la vraie latence DRAM. Ne les utilisez donc pas pour prédire la vitesse murale réelle d'un programme multithreadé.

```bash
# Capture Callgrind puis inspection de la fonction chaude
valgrind --tool=callgrind --callgrind-out-file=callgrind.out --cache-sim=yes ./build/my_app
callgrind_annotate --auto=yes callgrind.out
```

### 4.3 Profilage hybride temps réel : Tracy Profiler, Perfetto SDK et Superluminal

#### Tracy Profiler (v0.11 / v0.12+)

[Tracy](https://github.com/wolfpld/tracy) est un profileur **hybride** à résolution nanoseconde combinant instrumentation manuelle et échantillonnage noyau. Il diffuse ses données en direct vers une interface graphique distante, même depuis un serveur ou un système embarqué. Les versions récentes (**v0.11 / v0.12+**) ont notamment ajouté le support de la **topologie des *dies* et *chiplets* CPU** (utile sur Ryzen/EPYC), l'agrégation en **flamegraphs** natifs et un excellent déroulage des fonctions *inlinées*.

L'option `TRACY_ON_DEMAND` évite toute mémorisation tant que l'interface graphique n'est pas connectée, réduisant presque à zéro le surcoût en attente. Lorsque `TRACY_ENABLE` est à `OFF`, toutes les macros disparaissent à la compilation.

```cmake
# Intégration CMake moderne de Tracy
set(TRACY_ENABLE ON CACHE BOOL "Activer Tracy" FORCE)
set(TRACY_ON_DEMAND ON CACHE BOOL "Capturer uniquement à la connexion" FORCE)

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
    ZoneScopedN("process_batch"); // Nom personnalisé (sinon ZoneScoped utilise le nom de fonction)
    ZoneValue(batch_size);        // Attache une métrique numérique à la zone

    {
        ZoneScopedNC("Parse", 0x3399ff); // Couleur personnalisée dans la timeline
        // ... parsing ...
    }
}

int main() {
    while (running()) {
        process_batch(1024);
        FrameMark; // Marque la fin d'une frame ou d'un cycle principal
    }
}
```

#### Perfetto SDK

[Perfetto](https://perfetto.dev) est la pile de traçage open-source de Google (successeur de `chrome://tracing`). Son SDK C++ permet d'émettre des traces légères via la macro `TRACE_EVENT`, fusionnables avec des traces noyau (ftrace) et visualisables dans `ui.perfetto.dev`.

```cpp
#include <perfetto.h>

PERFETTO_DEFINE_CATEGORIES(
    perfetto::Category("compute").SetDescription("Calcul métier C++"));
PERFETTO_TRACK_EVENT_STATIC_STORAGE();

void run_step(int step_id) {
    TRACE_EVENT("compute", "run_step", "step_id", step_id);
    // Code à tracer...
}
```

#### Superluminal

**Superluminal** est un profileur commercial reconnu dans le jeu vidéo et le C++ bas niveau pour son interface extrêmement réactive et son très faible surcoût d'échantillonnage. Historiquement centré sur Windows et consoles, il prend désormais en charge **Linux** ainsi que l'automatisation en ligne de commande via `SuperluminalCmd`.

### 4.4 Écosystèmes Windows et macOS (Apple Silicon)

#### Windows : ETW, WPR et WPA

Sous Windows, l'infrastructure de référence est **ETW** (*Event Tracing for Windows*), intégrée directement au noyau. On capture les traces (`.etl`) avec **WPR** (*Windows Performance Recorder*) ou **UIforETW**, puis on les analyse dans **WPA** (*Windows Performance Analyzer*) ou le **Visual Studio Performance Profiler**.

```powershell
# Capture CPU (échantillonnage + changements de contexte) avec WPR sous Windows (admin)
wpr -start GeneralProfile -start CPU -filemode
.\build\Release\my_app.exe
wpr -stop trace_app.etl
# Ouvrir ensuite trace_app.etl dans WPA (Windows Performance Analyzer)
```

#### macOS (Apple Silicon) : Instruments et `xctrace`

Sur macOS (M1 à M5), **Instruments** et son interface CLI **`xctrace`** exploitent directement les compteurs matériels ARM64 d'Apple Silicon. Fait notable pour les équipes multi-plateformes : grâce aux extensions Microsoft Performance Toolkit, **WPA sait désormais ouvrir nativement les fichiers `.trace` produits par Apple Instruments**, avec résolution de symboles et démagling C++.

```bash
# Capture CLI sur macOS Apple Silicon (Time Profiler)
xctrace record --template 'Time Profiler' --output app.trace --launch -- ./build/my_app arg1

# Export du schéma en XML pour post-traitement automatisé
xctrace export --input app.trace --xpath '/trace-toc/run[@number="1"]/data/table[@schema="time-profile"]'
```

### 4.5 Le profilage causal avec Coz répond à une autre question

Dans les programmes concurrents, un profileur classique répond à « *où le CPU passe-t-il le plus de temps ?* ». Optimiser la fonction la plus chaude ne garantit pourtant **aucune accélération** si elle ne se trouve pas sur le chemin critique.

Dans *Coz: Finding Code that Counts with Causal Profiling* (SOSP 2015), Charlie Curtsinger et Emery Berger ont inversé la question : « *si j'accélérais cette ligne de X %, de combien le programme irait-il plus vite ?* ». [Coz](https://github.com/plasma-umass/coz) réalise des **accélérations virtuelles** : lorsqu'un thread exécute la ligne cible, Coz ralentit légèrement *tous les autres threads*. Cela produit le même effet temporel que d'accélérer virtuellement la ligne cible, puis mesure l'impact réel sur le débit ou la latence entre des marqueurs placés par le développeur.

```cpp
#include <coz.h>

void worker_loop() {
    while (has_work()) {
        process_one_item();
        COZ_PROGRESS; // Marque une unité de débit achevée
    }
}

void handle_transaction() {
    COZ_BEGIN("transaction"); // Mesure aussi la latence d'une section précise
    do_work();
    COZ_END("transaction");
}
```

```bash
# Compilation avec symboles de débogage (-g) puis lancement via Coz
g++ -O3 -g -fno-omit-frame-pointer -pthread app.cpp -ldl -o app
coz run --- ./app
# Le fichier profile.coz produit s'ouvre ensuite dans l'interface web Coz
```

---

## 5. Diagnostiquer la mémoire, les caches, la concurrence et les attentes hors CPU

Un programme C++ lent n'est souvent pas limité par son calcul arithmétique, mais par les allocations sur le tas, les défauts de cache, les faux partages entre cœurs ou l'attente sur des verrous.

### 5.1 Profiler le tas (*heap profiling*) sans payer le prix de Valgrind

#### Heaptrack (KDAB / KDE) : le standard open-source sous Linux

[Heaptrack](https://github.com/KDE/heaptrack) intercepte les allocations (`malloc`, `operator new`, `calloc`, `realloc`, `free`) et enregistre leurs piles d'appels avec un surcoût nettement inférieur à Valgrind Massif. Il met en évidence :

- le **pic mémoire** (*peak heap*) et les fonctions responsables de l'empreinte maximale ;
- les **allocations temporaires** (allouées puis libérées aussitôt sans valeur ajoutée, souvent éliminables par `reserve()`, `std::string_view` ou des arènes mémoire) ;
- les **fuites mémoire** (blocs jamais libérés en fin d'exécution) ;
- la distribution des tailles d'allocations (nombreuses petites allocations gaspillant l'alignement).

```bash
# Capture d'une exécution (ou attachement via -p <PID>)
heaptrack ./build/my_app arg1

# Analyse graphique interactive (KDE/KDAB)
heaptrack_gui heaptrack.my_app.12345.zst

# Ou analyse résumée en ligne de commande (idéal en SSH/CI)
heaptrack_print --print-overall-allocated --print-peaks heaptrack.my_app.12345.zst
```

#### Bytehound : la haute performance multithread en Rust

[Bytehound](https://github.com/koute/bytehound) est un profileur mémoire Linux écrit en Rust conçu pour les très grosses applications C++ fortement multithreadées. Il emploie un déroulage de pile spécialisé plus rapide que les approches standard, diffuse les données via réseau (pratique sur l'embarqué), fournit une interface web et supporte des scripts de requête en langage **Rhai** pour isoler des motifs de fuite précis.

#### Valgrind DHAT et Massif

- **DHAT** (*Dynamic Heap Analysis Tool*) : montre non seulement *qui* alloue, mais aussi **si les blocs alloués sont réellement lus et écrits**, leur durée de vie moyenne et les octets gaspillés.
- **Massif** : trace l'évolution temporelle du tas (et en option de la pile avec `--stacks=yes`), utile pour visualiser des pics progressifs.

#### Profilage mémoire léger en production via allocateurs

Pour diagnostiquer une fuite ou un pic directement en production avec un surcoût minime (échantillonnage statistique des allocations), deux allocateurs dominent :

- **jemalloc** : activez `MALLOC_CONF="prof:true,prof_prefix:jeprof.out,lg_prof_interval:30"` puis exploitez les dumps avec `jeprof --pdf ./my_app jeprof.out.*`.
- **tcmalloc / gperftools** : utilisez `HEAPPROFILE=/tmp/heap.prof` et analysez les résultats avec `pprof`.

#### Suivi mémoire intégré dans Tracy Profiler

Tracy permet de visualiser chaque allocation sur la même frise temporelle que les zones CPU. **Précaution officielle indispensable** : protégez les appels `malloc`/`TracyAlloc` et `TracyFree`/`free` par un même verrou (et vérifiez la réentrance si votre allocateur interne ou le verrou alloue). Sans cette sérialisation, un thread peut libérer une adresse, un second peut la réallouer et envoyer `TracyAlloc` *avant* que le premier n'envoie `TracyFree` : Tracy détecte alors une incohérence et interrompt immédiatement la session.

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

### 5.2 Analyser la hiérarchie cache, le *false sharing* et le *padding*

#### `perf c2c` débusque le *false sharing* au niveau de la ligne de cache

La commande `perf c2c` (*Cache-to-Cache*) s'appuie sur les échantillons matériels de latence mémoire (Intel Load Latency / Precise Stores, AMD IBS, ARM SPE). Elle repère précisément les lignes de cache qui rebondissent entre cœurs ou sockets via l'état **HITM** (*Hit In Modified* : un cœur lit une ligne qu'un autre cœur vient de modifier). Elle pointe directement le nom de la variable et la ligne source responsables du faux partage.

```bash
# Enregistrement de la contention cache-à-cache (durée : 10 s ou commande cible)
sudo perf c2c record -F 60000 -a -- ./build/mt_app

# Rapport CLI trié par HITM locaux/distants
sudo perf c2c report --stdio --coalesce tid,pid,iaddr,dso
```

```cpp
#include <atomic>
#include <new>

// Mauvais : a et b partagent souvent la même ligne de cache de 64 octets (false sharing)
struct SharedBad {
    std::atomic<std::uint64_t> producer_count{0};
    std::atomic<std::uint64_t> consumer_count{0};
};

// Bon : chaque compteur possède sa propre ligne de cache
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

#### `perf mem`, NUMA et bande passante mémoire

- **`perf mem record` / `perf mem report`** : détaille les accès mémoire coûteux par niveau de cache (L1, L2, L3, RAM locale, RAM distante).
- **Localité NUMA** : sur les serveurs multi-sockets, `numastat` et `perf stat -e node-loads,node-load-misses` révèlent les accès mémoire distants qui ajoutent une forte pénalité de latence.
- **Intel Advisor** : produit un modèle *Cache-Aware Roofline* complet mesurant la bande passante réelle atteinte par vos boucles à chaque niveau de cache.

#### `pahole` élimine le gaspillage d'alignement dans les structures C++

L'outil `pahole` (du paquet `dwarves`) inspecte les informations DWARF d'un binaire compilé avec `-g` pour afficher la disposition octet par octet de chaque `struct` ou `class`, les trous de bourrage (*padding*) et les franchissements de lignes de cache.

```cpp
// Exemple de structure mal ordonnée vs réordonnée
struct PacketBad {
    bool active;      // 1 octet + 7 octets de padding
    double timestamp; // 8 octets
    bool valid;       // 1 octet + 3 octets de padding
    int id;           // 4 octets
}; // Total : 24 octets (10 octets perdus)

struct PacketGood {
    double timestamp; // 8 octets
    int id;           // 4 octets
    bool active;      // 1 octet
    bool valid;       // 1 octet + 2 octets de padding final
}; // Total : 16 octets (-33 % d'empreinte cache)
```

```bash
# Inspection avec pahole (nécessite une compilation avec -g)
pahole -C PacketBad ./build/my_app
pahole -C PacketGood ./build/my_app
```

#### LIKWID et PAPI pour la mesure fine de bandes passantes et FLOPS

En calcul scientifique (HPC), [LIKWID](https://github.com/RRZE-HPC/likwid) (`likwid-perfctr`) et [PAPI](https://icl.utk.edu/papi/) complètent `perf` en offrant des groupes de métriques prêts à l'emploi (bande passante DRAM, FLOPS vectoriels, efficacité cache) mesurables sur des régions de code délimitées par une API de marqueurs C/C++.

### 5.3 Rendre visibles les verrous et le temps *Off-CPU*

Un profileur CPU classique est **totalement aveugle aux attentes** : un thread bloqué 500 ms sur un `std::mutex`, un `futex`, une socket réseau ou un disque n'exécute aucune instruction et n'apparaît donc nulle part dans un *flamegraph* CPU.

#### `perf lock contention` (agrégation BPF en espace noyau)

Avec l'option `-b`, `perf lock contention` utilise eBPF pour agréger directement dans le noyau le nombre de contentions, le temps d'attente total, le temps moyen (`avg_wait`) et le pire cas (`wait_max`) par verrou ou par pile d'appels, sans nécessiter `CONFIG_LOCKDEP`.

```bash
# Analyse en direct de la contention de verrous pendant 10 secondes (via BPF)
sudo perf lock contention -b -a -- sleep 10

# Groupement par pile d'appels (profondeur 8) sur un exécutable donné
sudo perf lock contention -b -t -s 8 -- ./build/mt_app
```

#### `perf sched` et profilage *Off-CPU* par eBPF / `bpftrace`

- **`perf sched record` / `perf sched latency`** : mesure le temps passé en file d'attente d'ordonnancement (*runqueue latency*) lorsque trop de threads se disputent trop peu de cœurs.
- **`bpftrace`** : trace chaque changement de contexte sortant pour construire un profil *Off-CPU* révélant exactement où dorment les threads.

```bash
# Trace les piles noyau et utilisateur des threads qui quittent le CPU (Off-CPU)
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

#### Visualiser la contention des mutex dans Tracy

Remplacer un `std::mutex` par `TracyLockable(std::mutex, m_lock)` (ou `TracyLockableN` pour choisir un nom lisible) trace les acquisitions, les attentes et la durée de détention directement sur la timeline Tracy. (Les *timed mutex* ne sont pas pris en charge par `TracyLockable`.)

```cpp
#include <tracy/Tracy.hpp>

#include <mutex>

class WorkQueue {
public:
    void push(int item) {
        std::lock_guard<LockableBase(std::mutex)> lock(m_mutex);
        // ... insertion ...
    }

private:
    TracyLockableN(std::mutex, m_mutex, "WorkQueue::m_mutex");
};
```

---

## 6. Évaluer la vectorisation SIMD, les GPU et la consommation énergétique

### 6.1 Vérifier et mesurer la vectorisation SIMD

L'auto-vectorisation échoue souvent à cause d'un alias de pointeur potentiel, d'une condition interne, d'un accès mémoire non contigu ou d'une réduction flottante non associative. Avant d'écrire des intrinsèques manuelles (AVX2, AVX-512, NEON), demandez au compilateur de vous expliquer ses décisions :

```bash
# Clang : affiche les boucles vectorisées, ratées et la raison détaillée
clang++ -O3 -march=native \
    -Rpass=loop-vectorize \
    -Rpass-missed=loop-vectorize \
    -Rpass-analysis=loop-vectorize \
    -c kernel.cpp -o kernel.o

# GCC : rapport équivalent d'auto-vectorisation
g++ -O3 -march=native \
    -fopt-info-vec-all \
    -fopt-info-vec-missed \
    -c kernel.cpp -o kernel.o
```

Vérifiez ensuite l'exécution réelle sur le silicium :

- Comptez les instructions scalaires et vectorielles retirées avec `perf stat` (par exemple sur Intel `fp_arith_inst_retired.scalar_single`, `128b_packed_single`, `256b_packed_single`, `512b_packed_single`).
- Confrontez le débit obtenu au plafond **Roofline** dans **Intel Advisor** : si votre boucle est *Memory-Bound*, doubler la largeur SIMD (AVX2 -> AVX-512) n'apportera presque rien.
- Validez le débit théorique du noyau vectorisé avec **`llvm-mca`** ou **`uiCA`**.

### 6.2 Profiler les GPU et le calcul hétérogène (NVIDIA, AMD et Tracy)

Sur GPU, une mesure CPU seule est insuffisante : vous devez observer le chevauchement entre les calculs hôte, les transferts PCIe/NVLink/xGMI et les lancements de noyaux (*kernels*).

| Couche d'analyse | Écosystème NVIDIA (CUDA) | Écosystème AMD ROCm (HIP) |
| :--- | :--- | :--- |
| **API bas niveau** | CUDA Runtime / Driver API | `ROCprofiler-SDK` (C++) |
| **Chronologie système (CPU + transferts + GPU)** | **Nsight Systems (`nsys`)** | **`rocprofv3`** / **ROCm Systems Profiler (`rocprof-sys`)** |
| **Analyse fine par noyau (Roofline, registres, *occupancy*)** | **Nsight Compute (`ncu`)** | **ROCm Compute Profiler (`rocprof-compute`)** |
| **Annotations C++ de phases métier** | **NVTX3** (`nvtx3::scoped_range`) | **ROCTX** / hooks intégrés (ex. `--kokkos-trace`) |

#### Exemple d'annotation C++ avec NVTX3 et commandes `nsys` / `ncu` / `rocprofv3`

```cpp
#include <nvtx3/nvtx3.hpp>

void launch_simulation_step(int step) {
    nvtx3::scoped_range range{"simulation_step"};
    // Transferts hôte -> GPU et lancement des kernels CUDA...
}
```

```bash
# NVIDIA : chronologie globale (CUDA + NVTX + activité OS)
nsys profile -t cuda,nvtx,osrt -o timeline_app ./build/cuda_app

# NVIDIA : inspection microarchitecturale complète et Roofline d'un kernel cible
ncu --set full --kernel-name regex:"my_heavy_kernel" -o kernel_report ./build/cuda_app

# AMD ROCm : trace unifiée HIP/HSA et marqueurs Kokkos avec rocprofv3
rocprofv3 --hip-trace --kernel-trace --stats -o rocm_report -- ./build/hip_app
```

Pour les applications graphiques ou temps réel (Vulkan, OpenGL, Direct3D 12, CUDA, OpenCL), **Tracy Profiler** affiche également les **zones GPU** directement alignées sur la timeline CPU grâce aux requêtes d'horodatage matérielles.

### 6.3 Mesurer la consommation énergétique via RAPL

Sur les processeurs Intel (depuis Sandy Bridge) et AMD (Zen), **RAPL** (*Running Average Power Limit*) expose des registres matériels (MSR) mesurant l'énergie en joules sur quatre domaines principaux : `energy-pkg` (socket entier : cœurs, caches, *uncore*), `energy-cores` (cœurs seuls), `energy-dram` (contrôleur mémoire/DIMM) et `energy-psys` (plateforme globale sur certains systèmes récents).

```bash
# Mesure immédiate en ligne de commande via Linux perf (souvent root ou perf_event_paranoid adapté)
sudo perf stat -e power/energy-pkg/,power/energy-cores/ ./build/my_app arg1

# Mesure par région avec LIKWID (groupe ENERGY, binaire instrumenté avec -DLIKWID_PERFMON)
likwid-perfctr -C 0 -g ENERGY -m ./build/my_app_likwid
```

#### Exemple C++ : API de marqueurs LIKWID et lecture portable PAPI

```cpp
// Option A : LIKWID Marker API (compiler avec -DLIKWID_PERFMON -llikwid)
#include <likwid.h>

void run_with_likwid() {
    LIKWID_MARKER_INIT;
    LIKWID_MARKER_REGISTER("kernel_energy");
    LIKWID_MARKER_START("kernel_energy");
    // ... calcul à mesurer ...
    LIKWID_MARKER_STOP("kernel_energy");
    LIKWID_MARKER_CLOSE;
}
```

```cpp
// Option B : PAPI (compiler avec -lpapi, nécessite le composant RAPL actif)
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
    // ... calcul à mesurer (assez long, > quelques dizaines de ms) ...
    PAPI_stop(event_set, values);

    // Vérifiez l'unité exacte du composant RAPL de votre version de PAPI (souvent nJ)
    std::printf("Énergie socket : %.3f J\n", static_cast<double>(values[0]) / 1e9);
    PAPI_cleanup_eventset(event_set);
    PAPI_destroy_eventset(&event_set);
    return 0;
}
```

**Limites à connaître sur RAPL** : la granularité de mise à jour des compteurs est typiquement proche de **1 ms** (ne mesurez pas un appel de 10 µs isolé) ; le domaine `energy-pkg` englobe **tout le socket** (inclut donc l'activité des autres processus et la puissance de fuite statique) ; l'accès non privilégié aux compteurs est restreint sur les noyaux Linux récents (correctif de sécurité contre les attaques par canal auxiliaire *PLATYPUS*).

---

## 7. Mesurer la compilation, la taille binaire et boucler avec PGO et BOLT

La performance d'un projet C++ inclut aussi le **temps de compilation** (productivité quotidienne) et la **taille des binaires** (pression sur l'I-cache et l'iTLB).

### 7.1 Localiser ce qui ralentit la compilation C++

| Outil / Option | Compilateur / Build | Granularité | Ce qu'il révèle |
| :--- | :--- | :--- | :--- |
| **`-ftime-trace`** | Clang / LLVM | Par fichier (`.cpp`) | Parsing des en-têtes, instanciations de templates, passes d'optimisation backend |
| **[`ClangBuildAnalyzer`](https://github.com/aras-p/ClangBuildAnalyzer)** | Clang / LLVM | Projet entier (agrégé) | En-têtes les plus coûteux globalement, templates et fonctions les plus lents |
| **`ninjatracing`** | Ninja | Ordonnancement global | Trous de parallélisme, tâches sur le chemin critique (`-e` fusionne `-ftime-trace`) |
| **`-ftime-report`** | GCC | Par fichier (`.cpp`) | Répartition du temps par passe compilateur |
| **`vcperf` / C++ Build Insights** | MSVC (Windows) | Projet entier (ETW) | Traces `.etl` analysables dans WPA (templates, headers, linker) |

```bash
# Activation de -ftime-trace dans CMake + agrégation projet via ClangBuildAnalyzer
cmake -B build -G Ninja \
    -DCMAKE_CXX_COMPILER=clang++ \
    -DCMAKE_CXX_FLAGS="-ftime-trace"

ClangBuildAnalyzer --start build
cmake --build build -j
ClangBuildAnalyzer --stop build capture.bin
ClangBuildAnalyzer --analyze capture.bin > build_report.txt

# Visualisation macro du parallélisme Ninja (avec fusion des traces Clang)
python3 ninjatracing -e build/.ninja_log > ninja_trace.json
# Ouvrir ninja_trace.json dans https://ui.perfetto.dev
```

### 7.2 Mesurer la taille binaire pour protéger l'I-cache

L'inflation des templates, l'*inlining* agressif et les symboles de débogage peuvent faire exploser un exécutable C++, saturant le cache d'instructions (L1i) et l'iTLB. **[Bloaty McBloatface](https://github.com/google/bloaty)** (Google) ventile précisément le poids d'un binaire ELF, Mach-O ou PE par section, unité de compilation ou symbole, et propose un mode **différentiel** entre deux versions.

```bash
# Ventilation par sections puis symboles les plus volumineux
bloaty ./build/my_app -d sections,symbols -n 20

# Comparaison différentielle : qu'est-ce qui a grossi entre old_app et new_app ?
bloaty ./build_new/my_app -- ./build_old/my_app -d compileunits,symbols

# Alternatives légères standard (binutils)
size ./build/my_app
nm --size-sort --demangle --reverse-sort ./build/my_app | head -n 20
```

### 7.3 Fermer la boucle mesure → optimisation : PGO, AutoFDO et LLVM BOLT

Les données de mesure ne servent pas qu'à réécrire du code source ; le compilateur et l'éditeur de liens peuvent les exploiter directement :

1. **PGO instrumenté** (*Profile-Guided Optimization*) : on compile une première fois avec instrumentation (`-fprofile-generate`), on exécute le programme sur une charge représentative, puis on recompile avec `-fprofile-use`. Le compilateur améliore l'*inlining*, l'ordre des blocs de base et la prédiction de branchement.
2. **AutoFDO / Sample PGO** : exploite un profil matériel réel (`perf record -e BR_INST_RETIRED.NEAR_TAKEN:pp -j any,u`, via LBR) pour guider la recompilation (`-fprofile-sample-use`) sans jamais déployer de binaire instrumenté en production.
3. **[LLVM BOLT](https://github.com/llvm/llvm-project/tree/main/bolt)** (*Binary Optimization and Layout Tool*) : optimiseur **post-édition de liens** qui réordonne les blocs de base et sépare le code chaud du code froid (*hot/cold splitting*) directement dans le binaire final. Sur de gros binaires C++ riches en templates (compilateurs, bases de données, navigateurs), BOLT procure couramment **5 à 20 % de gain supplémentaire** *après* `-O3` et PGO.

```bash
# Chaîne complète : PGO instrumenté (Clang) + post-optimisation LLVM BOLT
# Étape 1 : compilation instrumentée PGO
clang++ -O3 -fprofile-generate=pgo_data -Wl,--emit-relocs app.cpp -o app_gen
./app_gen < charge_representative.dat
llvm-profdata merge -output=app.profdata pgo_data/*.profraw

# Étape 2 : recompilation PGO en conservant les relocations (--emit-relocs) pour BOLT
clang++ -O3 -fprofile-use=app.profdata -Wl,--emit-relocs app.cpp -o app_pgo

# Étape 3 : collecte d'un profil matériel LBR puis réorganisation post-link avec BOLT
perf record -e cycles:u -j any,u -o perf_bolt.data -- ./app_pgo < charge_representative.dat
perf2bolt -p perf_bolt.data -o perf.fdata ./app_pgo
llvm-bolt ./app_pgo -o ./app_bolt \
    -data=perf.fdata \
    -reorder-blocks=ext-tsp \
    -reorder-functions=cdsort \
    -split-functions \
    -dyno-stats
```

*(Pour un déploiement encore plus fin à l'échelle du datacenter, Google propose aussi **Propeller**, qui applique un réordonnancement de code similaire directement au moment de l'édition de liens.)*

---

## 8. Automatiser la mesure en CI/CD et observer la production en continu

Une mesure ponctuelle évite une régression aujourd'hui ; l'automatisation empêche les régressions de revenir le mois suivant.

### 8.1 Pourquoi le temps mur en CI mutualisée génère trop de faux positifs

Exécuter un microbenchmark chronométré sur des runners cloud mutualisés produit couramment **10 à 40 % de bruit**. Les causes sont multiples : voisins bruyants sur le même hôte physique, virtualisation, changement dynamique de fréquence (DVFS/Turbo), limitation thermique (*throttling*) et migrations de vCPU. Comparer naïvement deux moyennes avec un seuil fixe de 5 % noie l'équipe sous les fausses alertes, jusqu'à ce qu'elle ignore les rapports.

### 8.2 Trois architectures fiables pour le benchmarking continu C++

1. **Simulation déterministe / comptage d'instructions** : remplace le temps mur volatil par un nombre déterministe d'instructions et d'accès cache simulés. **[CodSpeed](https://github.com/CodSpeedHQ/codspeed-cpp)** (`codspeed-cpp` + Google Benchmark) ramène la variance **sous 1 %** et génère des *flamegraphs* différentiels sur chaque *pull/merge request*. Une approche open-source autonome repose sur **Valgrind Callgrind / Cachegrind** (`Ir` et simulations cache). Limite commune : la simulation ne capture pas fidèlement la microarchitecture réelle ni la contention multithread.
2. **Runners *bare-metal* dédiés + exécution A/B alternée** : réserve une machine physique avec cœurs isolés, gouverneur `performance` et Turbo désactivé. Chaque PR exécute la branche cible et la branche de référence en alternance (protocole de la section 2.4), puis applique `compare.py` (test U de Mann-Whitney) sur les sorties JSON Google Benchmark.
3. **Séries temporelles et détection de points de rupture (*Change Point Detection*)** : accepte qu'un bruit résiduel existe, stocke les mesures de chaque commit et détecte statistiquement les *changements durables* plutôt qu'un simple pic isolé. **[Apache Otava](https://github.com/apache/otava)** (Incubating, ex-*Hunter* créé chez MongoDB) applique l'algorithme **E-Divisive Means** sans seuil statique arbitraire. **[Nyrkiö](https://nyrkio.com)** industrialise cette lignée en plateforme moderne de suivi. **[Bencher](https://bencher.dev)** fournit une suite open-source et cloud multi-langages acceptant nativement les JSON de Google Benchmark, Catch2 et Valgrind.

| Plateforme / Outil | Mécanisme principal | Hébergement | Intégration C++ | Atout distinctif |
| :--- | :--- | :--- | :--- | :--- |
| **CodSpeed** | Simulation / comptage d'instructions (mode `simulation`) | Cloud managé (CLI local dispo) | `codspeed-cpp` (fork Google Benchmark) | Variance < 1 %, *flamegraphs* différentiels PR |
| **Bencher** | Seuils statistiques sur séries temporelles | Cloud ou auto-hébergé (Docker) | Natif (JSON Google Benchmark, Catch2, Valgrind) | Multi-langages, très simple à brancher |
| **Apache Otava** | Détection de ruptures **E-Divisive Means** | Open-source (CLI / Python) | CSV, Postgres, InfluxDB, JSON converti | Zéro seuil manuel, pensé pour gros historiques |
| **Nyrkiö** | Analyse de points de rupture (lignée Otava) | Cloud ou open-source | Runners CI + JSON/CSV | Tableaux de bord clairs et alertes automatiques |

#### Intégration CMake avec `codspeed-cpp` et pipelines CI

```cmake
# benchmarks/CMakeLists.txt (compatible CodSpeed avec Google Benchmark)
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
# Exemple GitLab CI (.gitlab-ci.yml) : build RelWithDebInfo + artefacts Google Benchmark JSON + CodSpeed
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
# Exemple GitHub Actions (.github/workflows/benchmarks.yml)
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

### 8.3 Le profilage continu en production unifie l'observabilité via eBPF et OTel

Les benchmarks de laboratoire ne reproduisent jamais toutes les distributions de données réelles d'une flotte de serveurs. Le **profilage continu** (*continuous profiling*) comble cet écart en échantillonnant constamment les serveurs de production avec un **surcoût inférieur à 1 %**.

En 2025–2026, l'écosystème converge autour de trois briques open-source :

- **[OpenTelemetry Profiles](https://opentelemetry.io)** : officiellement annoncé en *Alpha publique* comme **quatrième pilier d'observabilité** (aux côtés des traces, métriques et logs). Le format OTLP Profiles est compatible sans perte avec `pprof` et compresse les données grâce à des dictionnaires de chaînes partagés.
- **`opentelemetry-ebpf-profiler`** : agent système issu du don d'Elastic à la CNCF/OpenTelemetry. Déployé en *DaemonSet* sans modifier ni recompiler le code C++, il utilise **eBPF** et `perf_events` pour dérouler nativement les piles C/C++ depuis le noyau à très faible coût.
- **Backends de stockage et visualisation** : **[Grafana Pyroscope](https://grafana.com/oss/pyroscope/)** (intégration native OTel et corrélation profils/traces/métriques/logs dans Grafana) et **[Parca](https://www.parca.dev)** (projet CNCF Sandbox orienté *eBPF-first* et simplicité d'infrastructure).

#### Prérequis indispensables pour vos binaires C++ de production

Pour obtenir des *flamegraphs* lisibles (noms de fonctions et numéros de lignes) dans un profileur eBPF en production sans livrer les symboles dans les conteneurs :

1. Compilez avec `-fno-omit-frame-pointer -mno-omit-leaf-frame-pointer` (ou `.sframe` lorsque votre noyau et votre outillage le supportent pleinement).
2. Ajoutez `-Wl,--build-id` à l'édition de liens.
3. Générez et archivez les **symboles de débogage séparés** (`objcopy --only-keep-debug` puis `strip --strip-debug`) dans un serveur **`debuginfod`** ou directement dans Pyroscope/Parca.

---

## 9. Matrice comparative globale, arbre de décision et checklists

### 9.1 Matrice comparative des outils majeurs (2026)

| Outil | Catégorie | OS principaux | Mécanisme | Surcoût typique | Déterminisme | Adapté CI | Licence | Cas d'usage idéal |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Google Benchmark v1.9+** | Microbenchmark | Linux, macOS, Windows | Boucle adaptative + PMU (`libpfm`) | Faible | Moyen (bon si isolé) | Oui (bare-metal / CodSpeed) | Apache-2.0 | Standard bibliothèque / moteur C++ |
| **`ankerl::nanobench`** | Microbenchmark | Linux, macOS, Windows | Boucle + `perf_event_open` natif | Très faible | Moyen | Oui | MIT | Itération rapide, header-only |
| **Catch2 v3** | Tests + Microbench | Multi-plateforme | Boucle + bootstrap | Faible | Moyen | Oui | BSL-1.0 | Projets utilisant déjà Catch2 |
| **Hyperfine** | Macrobenchmark CLI | Linux, macOS, Windows | Exécutions répétées CLI | Nul (boîte noire) | Moyen | Oui | Apache-2.0 / MIT | Comparer des binaires complets |
| **LLVM-MCA** | Analyse statique | Multi-plateforme | Simulation modèle CPU LLVM | Nul (hors exécution) | Total | Oui | Apache-2.0 (LLVM) | Optimiser une boucle assembleur |
| **uiCA** | Analyse statique | Linux, Web | Simulation paramétrique Intel | Nul (hors exécution) | Total | Oui | Open-source | Débit précis (< 1 %) sur Intel Core |
| **OSACA** | Analyse statique | Multi-plateforme | Analyse graphe dépendances | Nul (hors exécution) | Total | Oui | AGPL-3.0 | Boucles x86-64 et ARM64 (HPC) |
| **Linux `perf`** | CPU / Cache / Lock / Énergie | Linux | PMU, PEBS, IBS, SPE, eBPF | < 1 à 5 % | Faible (réel) | Limité | GPL-2.0 | Diagnostic bas niveau complet |
| **KDAB Hotspot** | GUI `perf.data` | Linux | Visualisation `perf` | Nul (post-mortem) | — | Non | GPL-2.0+ | Explorer des traces `perf` vite |
| **`samply`** | CPU Sampling | Linux, macOS | `perf` / natif → Firefox Profiler | < 2 % | Faible (réel) | Non | Apache-2.0 / MIT | Profilage rapide orienté développeur |
| **`gprofng`** | CPU Sampling | Linux | Échantillonnage multithread | Faible | Faible | Limité | GPL-3.0 | Remplaçant moderne de `gprof` |
| **Tracy Profiler** | Hybride CPU/GPU/Mem/Lock | Multi-plateforme | Instrumentation + sampling | Faible (mode *on-demand*) | Élevé (zones) | Non (interactif) | BSD-3 | Jeux, temps réel, pipelines complexes |
| **Perfetto SDK** | Traçage système/app | Multi-plateforme | Instrumentation `TRACE_EVENT` | Faible | Élevé (traces) | Non | Apache-2.0 | Corrélation multi-threads et noyau |
| **Superluminal** | CPU Sampling | Windows, consoles, Linux | Échantillonnage bas surcoût | Très faible | Faible | Limité (CLI) | Commerciale | Débogage rapide haute réactivité |
| **Coz** | Profilage causal | Linux | Accélérations virtuelles | Faible à moyen | Statistique | Non | BSD-2 | Programmes concurrents complexes |
| **Valgrind (Callgrind/DHAT)** | Simulation CPU/Tas | Linux | Instrumentation dynamique | ×20 à ×50 | Total | Oui (`Ir` CI) | GPL-2.0 | Comptage déterministe, analyse fin tas |
| **KDE Heaptrack** | Heap Profiler | Linux | Interception `malloc`/`new` | Moyen | Élevé | Limité | LGPL-2.1+ | Fuites, pics et allocs temporaires |
| **Bytehound** | Heap Profiler | Linux | Interception + unwind rapide | Faible à moyen | Élevé | Non | MIT / Apache-2.0 | Grosses apps C++ multithreadées |
| **Nsight / `rocprofv3`** | GPU / Hétérogène | Linux, Windows | Compteurs et traces GPU | Faible (`nsys`) à élevé (`ncu`) | Moyen | Limité | Propriétaire / MIT (ROCm) | Kernels CUDA / HIP / Kokkos |
| **CodSpeed / Otava / Bencher / Nyrkiö** | Benchmarking continu | CI / Cloud | Simulation ou séries temporelles | Faible | Élevé (CodSpeed) | **Oui** | Mixte (OS + SaaS) | Prévenir les régressions sur PR/MR |
| **OTel eBPF / Pyroscope / Parca** | Profilage continu | Linux (prod) | eBPF + `perf_events` | < 1 % | Statistique | Non (prod) | Apache-2.0 | Observabilité flotte en production |

### 9.2 Arbre de décision rapide par symptôme observé

| Symptôme observé | Hypothèse principale | Outil prioritaire | Métrique clé à vérifier |
| :--- | :--- | :--- | :--- |
| Latence **p99** élevée mais médiane excellente | File d'attente, *Coordinated Omission*, verrou, pic GC/allocateur | `HdrHistogram` + **Tracy** / **Perfetto** / `perf sched` | Distribution p50/p99/p99.9, *runqueue latency* |
| CPU à **100 %** mais débit faible | Mauvais algorithme, *cache misses* DRAM ou *branch mispredicts* | `perf stat -M Topdown_L1/L2` puis `perf record -e cycles:pp` | **IPC**, *Memory Bound*, *Bad Speculation* |
| CPU sous-utilisé (**< 30 %**) alors que c'est lent | Attente *Off-CPU* (mutex, futex, E/S, réseau) | `perf lock contention -b` + `bpftrace` (*Off-CPU*) + Tracy Locks | `avg_wait`, `wait_max`, temps hors CPU |
| Ajouter des threads **dégrade** le débit | Contention de verrous ou incohérence de cache (terme `β` de l'USL) | `perf lock contention -b` + **`perf c2c`** | Nombre de **HITM** locaux/distants |
| Deux compteurs atomiques indépendants s'écroulent en MT | ***False sharing*** sur la même ligne de cache (64 octets) | **`perf c2c report`** | Adresse partagée, offset dans la ligne |
| Microbenchmark « passe à 0 ns » ou écart aberrant | Élimination de code mort (DCE), LICM ou *constant folding* | Inspection asm (**Compiler Explorer**) + `DoNotOptimize` / `ClobberMemory` | Code assembleur réellement généré |
| Résultat qui **varie de 15 %** entre deux exécutions en CI | Bruit cloud, turbo, disposition mémoire ou faux positif | **CodSpeed** (simulation) ou bare-metal A/B + **Apache Otava** | Variance, *p-value* Mann-Whitney, *change point* |
| Empreinte RAM croissante ou pics inexpliqués | Fuites, allocations temporaires, *padding* excessif | **Heaptrack** / **Bytehound** / **DHAT** + **`pahole`** | Pic tas, octets alloués/libérés, trous DWARF |
| Boucle numérique plus lente que prévu | Auto-vectorisation bloquée ou goulot ports d'exécution | `-Rpass-missed=loop-vectorize` / `-fopt-info-vec-missed` + **`llvm-mca` / `uiCA`** | Largeur vectorielle, IPC estimé, pression ports |
| Compilation C++ qui dépasse plusieurs minutes | En-têtes lourds, templates explosifs, trou de parallélisme Ninja | Clang **`-ftime-trace`** + **`ClangBuildAnalyzer`** + **`ninjatracing`** | Top headers / templates, chemin critique build |
| Exécutable trop volumineux / hausse des *L1i misses* | Duplication de templates, *inlining* excessif | **`Bloaty`** (diff) + **PGO / LLVM BOLT** | Poids par section/symbole, *iTLB / L1i misses* |
| Kernel GPU lent malgré un GPU occupé | Transferts PCIe sérialisés, faible *occupancy*, limite bande passante | **`nsys`** puis **`ncu`** (ou **`rocprofv3`** / `rocprof-compute`) | Chevauchement H2D/kernel, Roofline GPU |

### 9.3 Checklist opérationnelle de reproductibilité

#### 1. Compilation et binaire
- [ ] Compilé en mode optimisé réaliste (`Release` ou `RelWithDebInfo` avec `-O2` ou `-O3`, jamais `-O0`).
- [ ] Symboles et dérouulage préservés pour le profilage (`-g -fno-omit-frame-pointer -mno-omit-leaf-frame-pointer -Wl,--build-id`, ou `.sframe`).
- [ ] Version exacte du compilateur, drapeaux (`-march=...`, LTO, PGO) et bibliothèque standard consignés.

#### 2. Conception du code de benchmark
- [ ] Entrées représentatives (taille réaliste, distribution réaliste pour le cache et le prédicteur de branchement).
- [ ] Résultats et mémoire locale protégés contre DCE/LICM (`DoNotOptimize` sur *lvalue* non-`const` + `ClobberMemory` si nécessaire).
- [ ] Phase de préparation (*setup*) exclue du chronométrage (`BENCHMARK_ADVANCED`, itération Google Benchmark hors boucle).
- [ ] Latences mesurées avec `std::chrono::steady_clock` (ou `LFENCE`/`RDTSCP` sérialisé en connaissant les limites de `invariant_tsc`), sans biais de *Coordinated Omission* (`HdrHistogram`).

#### 3. Machine et système d'exploitation
- [ ] Gouverneur CPU fixé sur `performance` et Turbo Boost désactivé pour les mesures fines.
- [ ] Processus épinglé sur un cœur physique isolé (`taskset`) et lié au nœud NUMA local (`numactl`).
- [ ] Politique ASLR maîtrisée (`setarch -R` pour stabiliser, ou ASLR actif sur grand nombre d'exécutions pour détecter un biais de disposition).
- [ ] Chauffe préalable (*warmup*) suffisante et absence de charges concurrentes (navigateurs, conteneurs, indexeurs).

#### 4. Analyse statistique
- [ ] Exécution alternée A/B (*interleaving*) entre la référence et la modification.
- [ ] Plusieurs exécutions de processus indépendantes (pas seulement des itérations internes), selon l'approche Kalibera & Jones.
- [ ] Médiane, IQR / percentiles et intervalle de confiance rapportés (pas la moyenne seule).
- [ ] Comparaison appuyée par un test non paramétrique (Mann-Whitney U) et une taille d'effet (delta de Cliff ou `A12`).

#### 5. Traçabilité et CI/CD
- [ ] Artefacts JSON / CSV / traces archivés avec le hash Git, le modèle CPU, la version du noyau et la date.
- [ ] Régression surveillée par simulation déterministe (CodSpeed / Valgrind `Ir`) ou détection de points de rupture (Otava / Bencher / Nyrkiö).
- [ ] Gains micro validés sur un scénario macro représentatif avant fusion.

### 9.4 Conclusion

Mesurer efficacement un programme C++ exige de **remplacer l'intuition par une chaîne d'outils articulée**. Aucun outil ne répond seul à toutes les questions : la simulation déterministe sécurise vos *pull requests* sans faux positifs, le microbenchmark encadré par des barrières compilateur et des tests non paramétriques valide les choix algorithmiques, l'analyse statique (`llvm-mca`, `uiCA`, `pahole`) explique le comportement du silicium avant l'exécution, les profileurs hybrides et matériels (`perf`, SFrame, `perf c2c`, Tracy, Heaptrack, `nsys`/`rocprofv3`) localisent les vrais goulots en CPU, mémoire, concurrence et énergie, et **OpenTelemetry Profiles** via eBPF ancre la mesure dans le réel de la production. Adopter cette discipline transforme la performance d'un art fragile en une pratique d'ingénierie reproductible.

---

## 10. Références académiques, ouvrages et documentations officielles

### Articles scientifiques fondateurs

1. **Todd Mytkowicz, Amer Diwan, Matthias Hauswirth & Peter F. Sweeney**, *Producing Wrong Data Without Doing Anything Obviously Wrong!*, ASPLOS 2009.
2. **Samuel Williams, Andrew Waterman & David Patterson**, *Roofline: An Insightful Visual Performance Model for Multicore Architectures*, Communications of the ACM, vol. 52, n° 4, 2009.
3. **Charlie Curtsinger & Emery D. Berger**, *STABILIZER: Statistically Sound Performance Evaluation*, ASPLOS 2013.
4. **Tomáš Kalibera & Richard Jones**, *Rigorous Benchmarking in Reasonable Time*, ISMM 2013.
5. **Ahmad Yasin**, *A Top-Down Method for Performance Analysis and Counters Architecture*, ISPASS 2014.
6. **Charlie Curtsinger & Emery D. Berger**, *Coz: Finding Code that Counts with Causal Profiling*, SOSP 2015.
7. **Andreas Abel & Jan Reineke**, *uiCA: Accurate Throughput Prediction of Basic Blocks on Recent Intel Microarchitectures*, ICS 2022.

### Ouvrages et guides techniques de référence

- **Brendan Gregg**, *Systems Performance: Enterprise and the Cloud* (2e édition, Addison-Wesley, 2020).
- **Denis Bakhvalov**, *Performance Analysis and Tuning on Modern CPUs* (2e édition, 2024).
- **Fedor G. Pikus**, *The Art of Writing Efficient Programs* (Packt, 2021).
- **Agner Fog**, *Software Optimization Resources* — [https://www.agner.org/optimize/](https://www.agner.org/optimize/).
- **Gil Tene**, *How NOT to Measure Latency* (concept de *Coordinated Omission* et HdrHistogram).
- **Intel Corporation**, *How to Benchmark Code Execution Times on Intel IA-32 and IA-64 Instruction Set Architectures* (note technique).

### Documentations et dépôts officiels

- **Microbenchmarking & Analyse statique** :
  - Google Benchmark : [https://github.com/google/benchmark](https://github.com/google/benchmark)
  - `ankerl::nanobench` : [https://github.com/martinus/nanobench](https://github.com/martinus/nanobench)
  - Catch2 : [https://github.com/catchorg/Catch2](https://github.com/catchorg/Catch2)
  - Quick-Bench : [https://quick-bench.com](https://quick-bench.com)
  - Compiler Explorer : [https://godbolt.org](https://godbolt.org)
  - Hyperfine : [https://github.com/sharkdp/hyperfine](https://github.com/sharkdp/hyperfine)
  - LLVM-MCA : [https://llvm.org/docs/CommandGuide/llvm-mca.html](https://llvm.org/docs/CommandGuide/llvm-mca.html)
  - uiCA : [https://uica.uops.info](https://uica.uops.info)
  - OSACA : [https://github.com/RRZE-HPC/OSACA](https://github.com/RRZE-HPC/OSACA)
- **Profilage CPU, hybride, mémoire et latence** :
  - Tracy Profiler : [https://github.com/wolfpld/tracy](https://github.com/wolfpld/tracy)
  - Perfetto : [https://perfetto.dev](https://perfetto.dev)
  - KDAB Hotspot : [https://github.com/KDAB/hotspot](https://github.com/KDAB/hotspot)
  - `samply` : [https://github.com/mstange/samply](https://github.com/mstange/samply)
  - FlameGraph (Brendan Gregg) : [https://github.com/brendangregg/FlameGraph](https://github.com/brendangregg/FlameGraph)
  - `pmu-tools` (`toplev`) : [https://github.com/andikleen/pmu-tools](https://github.com/andikleen/pmu-tools)
  - Coz : [https://github.com/plasma-umass/coz](https://github.com/plasma-umass/coz)
  - KDE Heaptrack : [https://github.com/KDE/heaptrack](https://github.com/KDE/heaptrack)
  - Bytehound : [https://github.com/koute/bytehound](https://github.com/koute/bytehound)
  - `HdrHistogram_c` : [https://github.com/HdrHistogram/HdrHistogram_c](https://github.com/HdrHistogram/HdrHistogram_c)
  - LIKWID : [https://github.com/RRZE-HPC/likwid](https://github.com/RRZE-HPC/likwid)
  - PAPI : [https://icl.utk.edu/papi/](https://icl.utk.edu/papi/)
- **Compilation, taille binaire et optimisation post-link** :
  - Bloaty McBloatface : [https://github.com/google/bloaty](https://github.com/google/bloaty)
  - ClangBuildAnalyzer : [https://github.com/aras-p/ClangBuildAnalyzer](https://github.com/aras-p/ClangBuildAnalyzer)
  - LLVM BOLT : [https://github.com/llvm/llvm-project/tree/main/bolt](https://github.com/llvm/llvm-project/tree/main/bolt)
- **Benchmarking continu (CI) et profilage continu (production)** :
  - CodSpeed C++ : [https://github.com/CodSpeedHQ/codspeed-cpp](https://github.com/CodSpeedHQ/codspeed-cpp)
  - Bencher : [https://bencher.dev](https://bencher.dev)
  - Apache Otava : [https://github.com/apache/otava](https://github.com/apache/otava)
  - Nyrkiö : [https://nyrkio.com](https://nyrkio.com)
  - OpenTelemetry : [https://opentelemetry.io](https://opentelemetry.io)
  - Grafana Pyroscope : [https://grafana.com/oss/pyroscope/](https://grafana.com/oss/pyroscope/)
  - Parca : [https://www.parca.dev](https://www.parca.dev)
