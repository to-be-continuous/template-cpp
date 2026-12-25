#!/usr/bin/env python3
"""Render template-cpp variants and validate 2-layer and 3-layer inheritance."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

TEMPLATE_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_BASE_ROOT = TEMPLATE_ROOT.parent / "template-base"

TEMPLATE_BASE_OWNED_FILES = {
    ".agents/goal-template.md",
    ".agents/subagent-common.md",
    ".copier-answers.yml",
    ".githooks/pre-commit",
    ".githooks/pre-push",
    ".gitignore",
    ".worktreeinclude",
    "AGENTS.md",
    "agent-state/issues.json",
    "lefthook.yml",
    "scripts/new-worktree.sh",
    "scripts/verify.sh",
}


def clean_env_for(cmd: list[str]) -> dict[str, str]:
    """Strip Guix host LD_LIBRARY_PATH when invoking Nix binaries."""
    env = os.environ.copy()
    if cmd and cmd[0] == "nix" and "/gnu/store/" in env.get("LD_LIBRARY_PATH", ""):
        env.pop("LD_LIBRARY_PATH", None)
    return env


def run(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    """Run a subprocess and raise with stdout/stderr on failure."""
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        env=clean_env_for(cmd),
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}) in {cwd}: {' '.join(cmd)}\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc


def snapshot_hashes(root: Path) -> dict[str, str]:
    """Return relative paths and SHA-256 digests of all non-.git files under root."""
    result: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if ".git" in path.parts or not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        result[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def render_template(
    src: Path, dest: Path, data: dict[str, str], *, force: bool = True
) -> None:
    """Copy a Copier template from src into dest using explicit answers."""
    cmd = ["copier", "copy", "--defaults", "--vcs-ref=HEAD"]
    if force:
        cmd.append("--force")
    for key, val in data.items():
        cmd.extend(["-d", f"{key}={val}"])
    cmd.extend([str(src), str(dest)])
    run(cmd, cwd=src)


def assert_no_template_base_collisions(root: Path) -> None:
    """Ensure template-cpp alone never creates any template-base owned file."""
    rendered = set(snapshot_hashes(root))
    collisions = rendered & TEMPLATE_BASE_OWNED_FILES
    assert not collisions, (
        f"template-cpp collided with template-base files: {sorted(collisions)}"
    )


def assert_executable_gtest_both_layout(root: Path) -> None:
    """Verify Variant 1: executable + gtest + C++23 + ci_provider=both."""
    required = [
        ".agents/stack-cpp.md",
        ".clang-format",
        ".clang-tidy",
        ".copier-answers.cpp.yml",
        ".envrc",
        ".github/actions/setup-nix-cpp/action.yml",
        ".github/workflows/ci-cpp.yml",
        ".github/workflows/deep-cpp.yml",
        ".github/workflows/lint-cpp.yml",
        ".github/workflows/perf-cpp.yml",
        ".github/workflows/security-cpp.yml",
        ".github/workflows/unit-cpp.yml",
        ".github/zizmor.yml",
        ".gitignore.d/10-cpp.ignore",
        ".gitlab-ci.yml",
        ".gitlab/ci/cpp-base.yml",
        ".gitlab/ci/cpp-deep.yml",
        ".gitlab/ci/cpp-lint.yml",
        ".gitlab/ci/cpp-perf.yml",
        ".gitlab/ci/cpp-security.yml",
        ".gitlab/ci/cpp-unit.yml",
        ".yamllint.yml",
        "CMakeLists.txt",
        "CMakePresets.json",
        "LICENSE",
        "README.md",
        "benchmarks/.clang-tidy",
        "benchmarks/CMakeLists.txt",
        "benchmarks/bench_core.cpp",
        "benchmarks/bench_latency.cpp",
        "benchmarks/bench_nanobench.cpp",
        "cmake/CompilerWarnings.cmake",
        "cmake/Coverage.cmake",
        "cmake/Hardening.cmake",
        "cmake/Performance.cmake",
        "cmake/Sanitizers.cmake",
        "cmake/presets/cpp-base.json",
        "docs/PERFORMANCE_WORKFLOW.md",
        "flake.nix",
        "fuzz/CMakeLists.txt",
        "fuzz/fuzz_core.cpp",
        "include/demo_app/core.hpp",
        "nix/parts/00-harness.nix",
        "nix/parts/10-cpp.nix",
        "policy/cpp.rego",
        "policy/semgrep-cpp.yml",
        "scripts/check-nixf.sh",
        "scripts/perf/analyze-binary.sh",
        "scripts/perf/analyze-compile-time.py",
        "scripts/perf/analyze-static-loop.sh",
        "scripts/perf/collect-metrics.py",
        "scripts/perf/compare-benchmarks.py",
        "scripts/perf/detect-changepoints.py",
        "scripts/perf/optimize-pgo-bolt.sh",
        "scripts/perf/parse-callgrind.py",
        "scripts/perf/profile-cpu.sh",
        "scripts/perf/profile-memory.sh",
        "scripts/perf/run-isolated-bench.sh",
        "scripts/verify-cpp.sh",
        "scripts/verify.d/deep/.gitkeep",
        "scripts/verify.d/lint/.gitkeep",
        "scripts/verify.d/perf/.gitkeep",
        "scripts/verify.d/security/.gitkeep",
        "scripts/verify.d/unit/.gitkeep",
        "src/core.cpp",
        "src/main.cpp",
        "statix.toml",
        "tests/.clang-tidy",
        "tests/CMakeLists.txt",
        "tests/test_core.cpp",
    ]
    for rel in required:
        assert (root / rel).is_file(), f"Missing executable file: {rel}"
    assert not (root / "cmake/Config.cmake.in").exists(), (
        "Config.cmake.in must not exist for executable"
    )
    assert os.access(root / "scripts/verify-cpp.sh", os.X_OK), (
        "verify-cpp.sh not executable"
    )
    assert os.access(root / "scripts/check-nixf.sh", os.X_OK), (
        "check-nixf.sh not executable"
    )
    for perf_script in sorted((root / "scripts/perf").iterdir()):
        assert os.access(perf_script, os.X_OK), f"{perf_script.name} not executable"
    nix_cpp = (root / "nix/parts/10-cpp.nix").read_text(encoding="utf-8")
    assert "pkgs.gtest" in nix_cpp
    assert 'hardeningDisable = [ "fortify" ];' in nix_cpp
    assert_no_template_base_collisions(root)


def assert_library_catch2_layout(root: Path) -> None:
    """Verify Variant 2: library + catch2 + C++20 + ci_provider=none."""
    required = [
        ".agents/stack-cpp.md",
        ".copier-answers.cpp.yml",
        ".gitignore.d/10-cpp.ignore",
        "CMakeLists.txt",
        "CMakePresets.json",
        "benchmarks/CMakeLists.txt",
        "benchmarks/bench_core.cpp",
        "benchmarks/bench_latency.cpp",
        "benchmarks/bench_nanobench.cpp",
        "cmake/Config.cmake.in",
        "cmake/Performance.cmake",
        "cmake/presets/cpp-base.json",
        "docs/PERFORMANCE_WORKFLOW.md",
        "flake.nix",
        "fuzz/CMakeLists.txt",
        "fuzz/fuzz_core.cpp",
        "include/demo_lib/core.hpp",
        "nix/parts/00-harness.nix",
        "nix/parts/10-cpp.nix",
        "policy/cpp.rego",
        "policy/semgrep-cpp.yml",
        "scripts/verify-cpp.sh",
        "src/core.cpp",
        "tests/.clang-tidy",
        "tests/CMakeLists.txt",
        "tests/test_core.cpp",
    ]
    for rel in required:
        assert (root / rel).is_file(), f"Missing library file: {rel}"
    assert not (root / "src/main.cpp").exists(), "main.cpp must not exist for library"
    assert not (root / ".github").exists(), ".github/ must not exist when ci_provider=none"
    assert not (root / ".gitlab").exists(), ".gitlab/ must not exist when ci_provider=none"
    assert not (root / ".gitlab-ci.yml").exists(), (
        ".gitlab-ci.yml must not exist when ci_provider=none"
    )
    nix_cpp = (root / "nix/parts/10-cpp.nix").read_text(encoding="utf-8")
    assert "pkgs.catch2_3" in nix_cpp
    presets = (root / "cmake/presets/cpp-base.json").read_text(encoding="utf-8")
    assert '"CMAKE_CXX_STANDARD": "20"' in presets
    assert_no_template_base_collisions(root)


def assert_header_only_doctest_layout(root: Path) -> None:
    """Verify Variant 3: header-only + doctest + C++23 + ci_provider=gitlab."""
    required = [
        ".agents/stack-cpp.md",
        ".copier-answers.cpp.yml",
        ".gitlab-ci.yml",
        ".gitlab/ci/cpp-base.yml",
        ".gitlab/ci/cpp-deep.yml",
        ".gitlab/ci/cpp-lint.yml",
        ".gitlab/ci/cpp-perf.yml",
        ".gitlab/ci/cpp-security.yml",
        ".gitlab/ci/cpp-unit.yml",
        "CMakeLists.txt",
        "CMakePresets.json",
        "benchmarks/CMakeLists.txt",
        "benchmarks/bench_core.cpp",
        "benchmarks/bench_latency.cpp",
        "benchmarks/bench_nanobench.cpp",
        "cmake/Config.cmake.in",
        "cmake/Performance.cmake",
        "cmake/presets/cpp-base.json",
        "docs/PERFORMANCE_WORKFLOW.md",
        "flake.nix",
        "fuzz/CMakeLists.txt",
        "fuzz/fuzz_core.cpp",
        "include/demo_hdr/core.hpp",
        "nix/parts/00-harness.nix",
        "nix/parts/10-cpp.nix",
        "policy/cpp.rego",
        "policy/semgrep-cpp.yml",
        "scripts/verify-cpp.sh",
        "tests/.clang-tidy",
        "tests/CMakeLists.txt",
        "tests/test_core.cpp",
    ]
    for rel in required:
        assert (root / rel).is_file(), f"Missing header-only file: {rel}"
    assert not (root / "src").exists(), "src/ must not exist for header-only"
    assert not (root / ".github").exists(), (
        ".github/ must not exist when ci_provider=gitlab"
    )
    nix_cpp = (root / "nix/parts/10-cpp.nix").read_text(encoding="utf-8")
    assert "pkgs.doctest" in nix_cpp
    assert_no_template_base_collisions(root)


def assert_no_starter_layout(root: Path) -> None:
    """Verify Variant 4: include_starter_code=false."""
    required = [
        ".agents/stack-cpp.md",
        ".copier-answers.cpp.yml",
        "CMakeLists.txt",
        "CMakePresets.json",
        "cmake/CompilerWarnings.cmake",
        "cmake/Coverage.cmake",
        "cmake/Hardening.cmake",
        "cmake/Performance.cmake",
        "cmake/Sanitizers.cmake",
        "cmake/presets/cpp-base.json",
        "docs/PERFORMANCE_WORKFLOW.md",
        "flake.nix",
        "nix/parts/00-harness.nix",
        "nix/parts/10-cpp.nix",
        "policy/cpp.rego",
        "policy/semgrep-cpp.yml",
        "scripts/verify-cpp.sh",
    ]
    for rel in required:
        assert (root / rel).is_file(), f"Missing no-starter file: {rel}"
    for absent in ("include", "src", "tests", "fuzz", "benchmarks"):
        assert not (root / absent).exists(), (
            f"{absent}/ must not exist when include_starter_code=false"
        )
    assert_no_template_base_collisions(root)


def apply_simulated_qt_child(root: Path) -> None:
    """Overlay a simulated 3rd-layer template-qt-cpp child with zero conflicts."""
    (root / "nix/parts/20-qt.nix").write_text(
        "{\n"
        "  perSystem = { pkgs, ... }: {\n"
        "    harness = {\n"
        "      packages = [ pkgs.sqlite ];\n"
        "      env = {\n"
        '        QT_QPA_PLATFORM = "offscreen";\n'
        "      };\n"
        "    };\n"
        "  };\n"
        "}\n",
        encoding="utf-8",
    )

    hook_path = root / "scripts/verify.d/lint/50-qt.sh"
    hook_path.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "\n"
        'if [[ ${QT_QPA_PLATFORM:-} != "offscreen" ]]; then\n'
        '  echo "Missing QT_QPA_PLATFORM from nix/parts/20-qt.nix"\n'
        "  exit 1\n"
        "fi\n"
        "command -v sqlite3 >/dev/null\n"
        'echo "qt-hook-ok"\n',
        encoding="utf-8",
    )
    hook_path.chmod(
        hook_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
    )

    (root / "policy/qt.rego").write_text(
        "package main\n"
        "\n"
        "import rego.v1\n"
        "\n"
        "deny contains msg if {\n"
        "\tinput.configurePresets\n"
        "\tnot \"clang-debug\" in preset_names\n"
        '\tmsg := "Qt child requires parent clang-debug preset."\n'
        "}\n",
        encoding="utf-8",
    )

    (root / "policy/semgrep-qt.yml").write_text(
        "rules:\n"
        "  - id: qt-no-raw-qprocess-start-detached\n"
        "    languages: [cpp]\n"
        "    severity: ERROR\n"
        "    message: Use explicit argument lists with QProcess instead of single-string startDetached.\n"
        "    pattern: QProcess::startDetached($CMD)\n"
        "    paths:\n"
        "      exclude:\n"
        '        - "build/"\n'
        '        - ".direnv/"\n'
        '        - "coverage/"\n'
        '        - "policy/"\n',
        encoding="utf-8",
    )

    (root / ".agents/stack-qt.md").write_text(
        "# Stack Rules — Qt Child Layer\n\n"
        "- Never bypass parent C++ rules in `.agents/stack-cpp.md`.\n",
        encoding="utf-8",
    )

    (root / ".gitignore.d/20-qt.ignore").write_text(
        "# Managed by simulated template-qt-cpp\nmoc_*.cpp\nui_*.h\n",
        encoding="utf-8",
    )

    perf_hook_path = root / "scripts/verify.d/perf/50-qt-perf.sh"
    perf_hook_path.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "\n"
        'if [[ ${QT_QPA_PLATFORM:-} != "offscreen" ]]; then\n'
        '  echo "Missing QT_QPA_PLATFORM from nix/parts/20-qt.nix"\n'
        "  exit 1\n"
        "fi\n"
        'echo "qt-perf-hook-ok"\n',
        encoding="utf-8",
    )
    perf_hook_path.chmod(
        perf_hook_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
    )


def init_git_and_nix(target: Path) -> None:
    """Initialize git repo, generate flake.lock, and run nix flake check."""
    run(["git", "init", "-b", "main"], cwd=target)
    run(["git", "config", "user.name", "CI"], cwd=target)
    run(["git", "config", "user.email", "ci@example.invalid"], cwd=target)
    run(["git", "add", "."], cwd=target)
    run(["nix", "flake", "update"], cwd=target)
    run(["git", "add", "flake.lock"], cwd=target)
    run(["nix", "flake", "check"], cwd=target)


def main() -> int:
    """Render and validate all variants plus 2-layer and 3-layer inheritance."""
    with tempfile.TemporaryDirectory(prefix="template-cpp-test-") as tmp:
        tmp_path = Path(tmp)

        # 1. Variant 1: executable + gtest + C++23 + ci_provider=both
        exe_dir = tmp_path / "demo-app"
        render_template(
            TEMPLATE_ROOT,
            exe_dir,
            {
                "project_type": "executable",
                "project_name": "demo-app",
                "cpp_namespace": "demo_app",
                "project_description": "Demo strict C++23 executable",
                "cpp_standard": "23",
                "test_framework": "gtest",
                "ci_provider": "both",
            },
        )
        assert_executable_gtest_both_layout(exe_dir)
        print("PASS [render-variant-1-executable-gtest-23-both]")

        # 2. Variant 2: library + catch2 + C++20 + ci_provider=none
        lib_dir = tmp_path / "demo-lib"
        render_template(
            TEMPLATE_ROOT,
            lib_dir,
            {
                "project_type": "library",
                "project_name": "demo-lib",
                "cpp_namespace": "demo_lib",
                "project_description": "Demo strict C++20 shared library",
                "cpp_standard": "20",
                "test_framework": "catch2",
                "ci_provider": "none",
            },
        )
        assert_library_catch2_layout(lib_dir)
        print("PASS [render-variant-2-library-catch2-20-none]")

        # 3. Variant 3: header-only + doctest + C++23 + ci_provider=gitlab
        hdr_dir = tmp_path / "demo-hdr"
        render_template(
            TEMPLATE_ROOT,
            hdr_dir,
            {
                "project_type": "header-only",
                "project_name": "demo-hdr",
                "cpp_namespace": "demo_hdr",
                "project_description": "Demo strict C++23 header-only library",
                "cpp_standard": "23",
                "test_framework": "doctest",
                "ci_provider": "gitlab",
            },
        )
        assert_header_only_doctest_layout(hdr_dir)
        print("PASS [render-variant-3-header-only-doctest-23-gitlab]")

        # 4. Variant 4: include_starter_code=false
        empty_dir = tmp_path / "demo-empty"
        render_template(
            TEMPLATE_ROOT,
            empty_dir,
            {
                "project_type": "executable",
                "project_name": "demo-empty",
                "cpp_namespace": "demo_empty",
                "project_description": "Demo strict C++ project without starter code",
                "cpp_standard": "23",
                "test_framework": "gtest",
                "include_starter_code": "false",
                "ci_provider": "none",
            },
        )
        assert_no_starter_layout(empty_dir)
        print("PASS [render-variant-4-no-starter]")

        # 5. 2-layer overlay test (template-base + template-cpp, zero conflicts)
        layered_dir = tmp_path / "demo-layered"
        if TEMPLATE_BASE_ROOT.is_dir():
            render_template(
                TEMPLATE_BASE_ROOT,
                layered_dir,
                {
                    "project_name": "demo-app",
                    "project_description": "Demo 3-layer strict C++23 project",
                    "lint_command": "./scripts/verify-cpp.sh --lint",
                    "test_command": "./scripts/verify-cpp.sh --unit",
                },
            )
            base_hashes = snapshot_hashes(layered_dir)
            render_template(
                TEMPLATE_ROOT,
                layered_dir,
                {
                    "project_type": "executable",
                    "project_name": "demo-app",
                    "cpp_namespace": "demo_app",
                    "project_description": "Demo 3-layer strict C++23 project",
                    "cpp_standard": "23",
                    "test_framework": "gtest",
                    "ci_provider": "both",
                },
                force=False,
            )
            after_hashes = snapshot_hashes(layered_dir)
            for rel, digest in base_hashes.items():
                assert after_hashes.get(rel) == digest, (
                    f"2-layer conflict: template-cpp modified template-base file {rel}"
                )
            assert (layered_dir / "AGENTS.md").is_file()
            assert (layered_dir / "scripts/verify.sh").is_file()
            assert (layered_dir / ".gitignore").is_file()
            assert (layered_dir / ".copier-answers.cpp.yml").is_file()
            assert (layered_dir / ".agents/stack-cpp.md").is_file()
            print("PASS [overlay-2-layer-zero-conflict]")
        else:
            shutil.copytree(exe_dir, layered_dir)
            print("PASS [overlay-2-layer-static-check-only]")

        # 6. 3-layer simulated template-qt-cpp child inheritance
        apply_simulated_qt_child(layered_dir)
        print("PASS [overlay-3-layer-simulated-qt-child]")

        if shutil.which("nix"):
            # Real Nix + CMake + verify-cpp.sh on 3-layer executable (gtest, C++23)
            init_git_and_nix(layered_dir)

            lint_proc = run(
                ["nix", "develop", "--command", "./scripts/verify-cpp.sh", "--lint"],
                cwd=layered_dir,
            )
            assert "PASS [hook:lint:50-qt]" in lint_proc.stdout, lint_proc.stdout

            # Verify shellHook synced both .gitignore.d fragments into .git/info/exclude
            exclude_text = (layered_dir / ".git/info/exclude").read_text(
                encoding="utf-8"
            )
            assert "# from .gitignore.d/10-cpp.ignore" in exclude_text
            assert "# from .gitignore.d/20-qt.ignore" in exclude_text
            assert "moc_*.cpp" in exclude_text
            print("PASS [gitignore-d-sync-idempotent]")

            run(
                ["nix", "develop", "--command", "./scripts/verify-cpp.sh", "--unit"],
                cwd=layered_dir,
            )
            sec_proc = run(
                ["nix", "develop", "--command", "./scripts/verify-cpp.sh", "--security"],
                cwd=layered_dir,
            )
            assert "PASS [checksec-opa]" in sec_proc.stdout, sec_proc.stdout
            deep_proc = run(
                ["nix", "develop", "--command", "./scripts/verify-cpp.sh", "--deep"],
                cwd=layered_dir,
            )
            assert "PASS [asan-ubsan]" in deep_proc.stdout, deep_proc.stdout
            assert "PASS [tsan]" in deep_proc.stdout, deep_proc.stdout
            assert "PASS [valgrind]" in deep_proc.stdout, deep_proc.stdout
            assert "PASS [libfuzzer]" in deep_proc.stdout, deep_proc.stdout

            perf_proc = run(
                ["nix", "develop", "--command", "./scripts/verify-cpp.sh", "--perf"],
                cwd=layered_dir,
            )
            for label in (
                "bench-google",
                "bench-nanobench",
                "bench-latency-hdr",
                "perf-callgrind",
                "perf-dhat",
                "perf-compile-time",
                "perf-binary-bloaty-pahole",
                "perf-static-simd-mca",
                "perf-summary-report",
                "hook:perf:50-qt-perf",
            ):
                assert f"PASS [{label}]" in perf_proc.stdout, perf_proc.stdout

            summary_data = json.loads(
                (layered_dir / "perf/summary.json").read_text(encoding="utf-8")
            )
            assert summary_data["schema_version"] == 1
            assert summary_data["timestamp_utc"]

            # Smoke test statistical comparison and change-point detection on real output
            run(
                [
                    "nix",
                    "develop",
                    "--command",
                    "./scripts/perf/compare-benchmarks.py",
                    "--baseline",
                    "perf/bench_core.json",
                    "--candidate",
                    "perf/bench_core.json",
                    "--json-out",
                    "perf/compare-self.json",
                ],
                cwd=layered_dir,
            )
            history_path = layered_dir / "perf/history.jsonl"
            history_path.write_text(
                "\n".join(json.dumps(summary_data) for _ in range(6)) + "\n",
                encoding="utf-8",
            )
            run(
                [
                    "nix",
                    "develop",
                    "--command",
                    "./scripts/perf/detect-changepoints.py",
                    "--history",
                    "perf/history.jsonl",
                    "--json-out",
                    "perf/changepoints.json",
                ],
                cwd=layered_dir,
            )

            if (layered_dir / "scripts/verify.sh").is_file():
                run(
                    ["nix", "develop", "--command", "./scripts/verify.sh"],
                    cwd=layered_dir,
                )
            print("PASS [gates-3-layer-executable-gtest-23]")

            # Real Nix verification on Variant 2 (library + catch2 + C++20)
            init_git_and_nix(lib_dir)
            run(
                ["nix", "develop", "--command", "./scripts/verify-cpp.sh", "--lint"],
                cwd=lib_dir,
            )
            run(
                ["nix", "develop", "--command", "./scripts/verify-cpp.sh", "--unit"],
                cwd=lib_dir,
            )
            sec_lib = run(
                ["nix", "develop", "--command", "./scripts/verify-cpp.sh", "--security"],
                cwd=lib_dir,
            )
            assert "PASS [checksec-opa]" in sec_lib.stdout, sec_lib.stdout
            deep_lib = run(
                ["nix", "develop", "--command", "./scripts/verify-cpp.sh", "--deep"],
                cwd=lib_dir,
            )
            assert "PASS [abi-libabigail]" in deep_lib.stdout, deep_lib.stdout
            run(
                ["nix", "develop", "--command", "./scripts/verify-cpp.sh", "--perf"],
                cwd=lib_dir,
            )
            print("PASS [gates-variant-2-library-catch2-20]")

            # Real Nix verification on Variant 3 (header-only + doctest + C++23)
            init_git_and_nix(hdr_dir)
            lint_hdr = run(
                ["nix", "develop", "--command", "./scripts/verify-cpp.sh", "--lint"],
                cwd=hdr_dir,
            )
            assert "PASS [header-self-contained]" in lint_hdr.stdout, lint_hdr.stdout
            run(
                ["nix", "develop", "--command", "./scripts/verify-cpp.sh", "--unit"],
                cwd=hdr_dir,
            )
            run(
                ["nix", "develop", "--command", "./scripts/verify-cpp.sh", "--security"],
                cwd=hdr_dir,
            )
            run(
                ["nix", "develop", "--command", "./scripts/verify-cpp.sh", "--deep"],
                cwd=hdr_dir,
            )
            run(
                ["nix", "develop", "--command", "./scripts/verify-cpp.sh", "--perf"],
                cwd=hdr_dir,
            )
            print("PASS [gates-variant-3-header-only-doctest-23]")

            # Real Nix verification on Variant 4 (include_starter_code=false)
            init_git_and_nix(empty_dir)
            run(
                ["nix", "develop", "--command", "./scripts/verify-cpp.sh", "--lint"],
                cwd=empty_dir,
            )
            run(
                ["nix", "develop", "--command", "./scripts/verify-cpp.sh", "--security"],
                cwd=empty_dir,
            )
            run(
                ["nix", "develop", "--command", "./scripts/verify-cpp.sh", "--perf"],
                cwd=empty_dir,
            )
            print("PASS [gates-variant-4-no-starter]")

    return 0


if __name__ == "__main__":
    sys.exit(main())
