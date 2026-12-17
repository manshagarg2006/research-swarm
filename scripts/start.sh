#!/usr/bin/env bash
# Start the dashboard (and optionally a research run) from the project folder.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -x .venv/bin/research-swarm ]] || { echo "Run scripts/install_macos.sh first." >&2; exit 1; }
exec .venv/bin/research-swarm dashboard "$@"
