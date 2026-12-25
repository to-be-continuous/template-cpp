{
  inputs,
  lib,
  flake-parts-lib,
  ...
}:
{
  options.perSystem = flake-parts-lib.mkPerSystemOption (
    { pkgs, ... }: {
      options.harness = {
        mkShell = lib.mkOption {
          type = lib.types.functionTo lib.types.package;
          default = pkgs.mkShell;
          description = "Shell builder function used to construct devShells.default.";
        };

        packages = lib.mkOption {
          type = lib.types.listOf lib.types.package;
          default = [ ];
          description = "Packages added to devShells.default across harness layers.";
        };

        nativeBuildInputs = lib.mkOption {
          type = lib.types.listOf lib.types.package;
          default = [ ];
          description = "Native build inputs added to devShells.default across harness layers.";
        };

        buildInputs = lib.mkOption {
          type = lib.types.listOf lib.types.package;
          default = [ ];
          description = "Build inputs added to devShells.default across harness layers.";
        };

        env = lib.mkOption {
          type = lib.types.attrsOf lib.types.str;
          default = { };
          description = "Environment variables exported in devShells.default.";
        };

        shellHook = lib.mkOption {
          type = lib.types.lines;
          default = "";
          description = "Shell hook fragments concatenated in devShells.default.";
        };

        hardeningDisable = lib.mkOption {
          type = lib.types.listOf lib.types.str;
          default = [ ];
          description = "Hardening flags disabled in devShells.default.";
        };
      };
    }
  );

  config.perSystem =
    { config, pkgs, ... }:
    let
      # Work around nixpkgs-unstable tomli 2.5.0 vs semgrep tomli~=2.4.0 constraint.
      semgrepPkg =
        if pkgs.semgrep ? overridePythonAttrs then
          pkgs.semgrep.overridePythonAttrs (old: {
            pythonRelaxDeps = (old.pythonRelaxDeps or [ ]) ++ [ "tomli" ];
          })
        else
          pkgs.semgrep;
    in
    {
      treefmt = {
        projectRootFile = "flake.nix";

        settings.global.excludes = [
          ".copier-answers*.yml"
          ".direnv/**"
          ".githooks/**"
          "abi/**"
          "build/**"
          "checksec-*.json"
          "compile_commands.json"
          "coverage/**"
          "flake.lock"
          "lefthook.yml"
          "perf/**"
          "scripts/new-worktree.sh"
          "scripts/verify.sh"
          "*.sarif"
          "*.cdx.json"
        ];

        programs = {
          nixfmt = {
            enable = true;
            strict = true;
          };

          shfmt = {
            enable = true;
            indent_size = 2;
            simplify = true;
          };

          taplo.enable = true;
        };
      };

      harness = {
        packages = [
          pkgs.actionlint
          pkgs.betterleaks
          pkgs.check-jsonschema
          pkgs.conftest
          pkgs.deadnix
          pkgs.flake-checker
          pkgs.jq
          pkgs.lefthook
          pkgs.nixf
          pkgs.nixfmt
          semgrepPkg
          pkgs.shellcheck
          pkgs.shfmt
          pkgs.statix
          pkgs.taplo
          pkgs.trivy
          pkgs.yamllint
          pkgs.zizmor
        ];

        env = {
          LC_ALL = "C.UTF-8";
          LANG = "C.UTF-8";
        };

        shellHook = ''
          if [ -e .git ] && [ -d .gitignore.d ]; then
            _git_common_dir="$(git rev-parse --git-common-dir 2>/dev/null || echo .git)"
            mkdir -p "$_git_common_dir/info"
            _exclude_file="$_git_common_dir/info/exclude"
            touch "$_exclude_file"
            _begin="# BEGIN harness-gitignore-d"
            _end="# END harness-gitignore-d"
            _tmp_exclude="$(mktemp)"
            awk -v b="$_begin" -v e="$_end" '
              $0 == b { skip = 1; next }
              $0 == e { skip = 0; next }
              !skip { print }
            ' "$_exclude_file" > "$_tmp_exclude"
            {
              printf '%s\n' "$_begin"
              for _ignore_fragment in .gitignore.d/*.ignore; do
                if [ -f "$_ignore_fragment" ]; then
                  printf '# from %s\n' "$_ignore_fragment"
                  cat "$_ignore_fragment"
                  printf '\n'
                fi
              done
              printf '%s\n' "$_end"
            } >> "$_tmp_exclude"
            if ! cmp -s "$_exclude_file" "$_tmp_exclude"; then
              mv "$_tmp_exclude" "$_exclude_file"
            else
              rm -f "$_tmp_exclude"
            fi
            unset _git_common_dir _exclude_file _begin _end _tmp_exclude _ignore_fragment
          fi

          if [ -e .git ] && [ -f lefthook.yml ]; then
            lefthook install >/dev/null 2>&1 || true
          fi
        '';
      };

      devShells.default = config.harness.mkShell (
        {
          inherit (config.harness)
            packages
            nativeBuildInputs
            buildInputs
            env
            shellHook
            ;
        }
        // lib.optionalAttrs (config.harness.hardeningDisable != [ ]) {
          inherit (config.harness) hardeningDisable;
        }
      );

      checks = {
        statix = pkgs.runCommand "check-statix" { } ''
          ${pkgs.statix}/bin/statix check ${inputs.self}
          touch "$out"
        '';

        deadnix = pkgs.runCommand "check-deadnix" { } ''
          ${pkgs.deadnix}/bin/deadnix --fail ${inputs.self}
          touch "$out"
        '';

        nixf-tidy =
          pkgs.runCommand "check-nixf-tidy"
            {
              nativeBuildInputs = [
                pkgs.jq
                pkgs.nixf
              ];
            }
            ''
              cd ${inputs.self}
              bash ./scripts/check-nixf.sh
              touch "$out"
            '';
      };
    };
}
