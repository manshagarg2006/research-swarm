#!/usr/bin/env bash
# Installs Research Swarm into ./.venv on macOS (Apple Silicon or Intel).
# Does not install Ollama or download any model: see docs/INSTALLATION.md.
set -euo pipefail
cd "$(dirname "$0")/.."

PY="${PYTHON:-}"
if [[ -z "$PY" ]]; then
  for c in python3.12 python3.11 python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then PY="$c"; break; fi
  done
fi
if [[ -z "$PY" ]]; then
  echo "Python 3.11+ not found. Install it with: brew install python@3.11" >&2
  exit 1
fi
echo "Using $($PY --version) at $(command -v "$PY")"
"$PY" -m venv .venv
.venv/bin/pip install -U pip >/dev/null
if [[ "${RS_NO_PYMUPDF:-0}" == "1" ]]; then
  .venv/bin/pip install -e .
else
  .venv/bin/pip install -e ".[pdf]"   # PyMuPDF (AGPL-3.0) for better PDF extraction and PDF export
fi
.venv/bin/research-swarm doctor || true
echo
echo "Installed. Next:"
echo "  source .venv/bin/activate"
echo "  research-swarm research --topic \"your question\" --mode quick"
echo "  research-swarm dashboard   # http://127.0.0.1:8765"
