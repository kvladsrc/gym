set shell := ["bash", "-euo", "pipefail", "-c"]

mod assets_studio
mod cothic "games/cothic"
mod cv
mod dubbing
mod? finish_the_game "games/finish_the_game"
mod? fjord "games/fjord"
mod neural_network
mod? pointandclick "games/pointandclick"
mod presentations
mod? procedural "games/procedural"
mod? realms "games/realms"
mod? shotcall "games/shotcall"
mod? shotsearch "games/shotsearch"
mod? skateknight "games/skateknight"
mod? snow_climb "games/snow_climb"
mod? soulslike "games/soulslike"
mod talos "production/kubernetes/talos"
mod? tents "games/tents"
mod? vyuchka "games/vyuchka"
mod yaqs "games/yaqs"
mod zooreader "games/zooreader"

# Show all available commands
default:
    @just --list --list-submodules

# Browser panel that starts and stops the local services, http://127.0.0.1:9090/
panel *args="":
    python3 scripts/panel/panel.py {{ args }}

# Panel tests with throwaway processes; no real service is touched
panel-check:
    python3 scripts/panel/test_panel.py

# Run pre-commit on all files
lint:
    pre-commit run --all-files --show-diff-on-failure

# Build and check the Emacs configuration without activating Home Manager
emacs-check:
    #!/usr/bin/env bash
    set -euo pipefail
    nix_bin=$(command -v nix || printf '%s' /nix/var/nix/profiles/default/bin/nix)
    emacs_package=$("$nix_bin" build --no-link --print-out-paths ./home-manager#homeConfigurations.myuser.config.programs.emacs.finalPackage)
    "$emacs_package/bin/emacs" --batch -q -l home-manager/tests/emacs-config.el

# Auto-fix formatting via pre-commit hooks
fmt:
    -pre-commit run clang-format --all-files
    -pre-commit run shfmt        --all-files
    -pre-commit run buildifier   --all-files
    -pre-commit run prettier     --all-files
    -pre-commit run go-fmt       --all-files
    -pre-commit run go-imports   --all-files

# Update Nix flakes
flake-update:
    nix flake update
    cd home-manager && nix flake update

# Resolve Helm dependencies exactly as Flux does for Git-backed charts
helm-check-deps:
    bash scripts/check_helm_dependencies.sh

# Upgrade Flux and regenerate the install manifest
flux-upgrade:
    flux install --export --components-extra=image-reflector-controller,image-automation-controller > production/kubernetes/flux/infrastructure/flux-system/gotk-components.yaml

# Run Renovate now, as Zuul's daily renovate-bot job does (its credentials from
# zuul-config; Gerrit through the cluster's node port, outside Authentik).
# Unlike the daily job, without Renovate's default limits (2 new changes an
# hour, 10 open): one manual run proposes every pending update.
# Pass Renovate flags, e.g. `just renovate --dry-run=lookup`.
renovate *args="":
    #!/usr/bin/env bash
    set -euo pipefail
    secrets=~/repos/zuul-config/zuul.d/jobs.yaml
    secret() { yq -r ".[] | select(.secret.name == \"gerrit_basic_auth\") | .secret.data.$1" "$secrets"; }
    port=$(kubectl -n gerrit-cluster get svc gerrit-service -o jsonpath='{.spec.ports[?(@.port==80)].nodePort}')
    node=$(kubectl get nodes -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')
    export LOG_LEVEL=info RENOVATE_CONFIG_FILE="$PWD/renovate.json"
    export RENOVATE_USERNAME RENOVATE_PASSWORD RENOVATE_GITHUB_COM_TOKEN
    RENOVATE_USERNAME=$(secret renovate_username)
    RENOVATE_PASSWORD=$(secret renovate_password)
    RENOVATE_GITHUB_COM_TOKEN=$(secret renovate_github_token)
    renovate --platform=gerrit --endpoint="http://$node:$port" \
        --git-author="Renovate Bot <renovate@bonfire.lit>" \
        --pr-hourly-limit=0 --pr-concurrent-limit=0 {{ args }} src

# Run all bazel tests
test *args="":
    bazelisk test //... --verbose_failures {{ args }}

# Check cross-file production infrastructure invariants
infra-doctor:
    bazelisk run //production/infra-doctor

# Sync selected directories/files to the public gym repo

gym_dir := env("HOME") / "repos" / "gym"

sync-gym dest=gym_dir:
    @just cv build
    @just presentations backprop
    bash scripts/sync_gym.sh {{ dest }}

# Exercise public sync in isolated fixtures, without changing ~/repos/gym
sync-gym-check:
    python3 scripts/test_sync_gym.py
