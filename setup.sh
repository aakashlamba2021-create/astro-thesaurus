#!/usr/bin/env bash
# One-command environment setup for Astro Thesaurus v2.2 (Linux / macOS).
# Creates a Python venv, installs pinned dependencies, and checks for the
# non-pip prerequisites (Ollama, optionally Node.js and a C compiler).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

PYTHON_BIN="${PYTHON_BIN:-python3}"

echo "== Checking prerequisites =="

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
    echo "ERROR: $PYTHON_BIN not found. Install Python 3.11+ first." >&2
    exit 1
fi
if ! "$PYTHON_BIN" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    echo "ERROR: $($PYTHON_BIN --version) is too old. Python 3.11 or newer is required." >&2
    exit 1
fi
echo "Python:  $($PYTHON_BIN --version)"

if ! command -v cc >/dev/null 2>&1 && ! command -v gcc >/dev/null 2>&1; then
    echo "NOTE: no C compiler found. That is fine on common platforms (x86-64 Linux, macOS), where" >&2
    echo "      'rebound' installs prebuilt. Elsewhere install one, e.g. 'sudo apt install build-essential'." >&2
fi

if command -v node >/dev/null 2>&1; then
    echo "Node.js: $(node --version)"
else
    echo "WARNING: Node.js not found. It is optional: only server_v2.js uses it." >&2
fi

if command -v ollama >/dev/null 2>&1; then
    echo "Ollama:  $(ollama --version 2>&1 | head -1)"
else
    echo "WARNING: Ollama not found. Built-in scenarios work without it; written chat answers" >&2
    echo "         and free-form scenarios need it." >&2
    echo "         Install from https://ollama.com/download, then run: ollama pull llama3.1" >&2
fi

echo
echo "== Setting up Python virtual environment (.venv) =="
"$PYTHON_BIN" -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
pip install --upgrade pip -q
pip install -r requirements.txt

echo
echo "== Verifying project modules import correctly =="
python -c "
import importlib
mods = ['physics_engine','orbital_physics','query_rag','intent_parser','chat_service',
        'rebound_engine','scenario_validator','ai_scenario_generator','visualizer',
        'simulation_service','websocket_server','api_server']
for m in mods:
    importlib.import_module(m)
print('All modules imported successfully.')
"

echo
echo "== Done =="
echo "Next steps:"
echo "  1. source .venv/bin/activate"
echo "  2. ollama pull llama3.1        (if not already pulled)"
echo "  3. python rebuild_balanced.py  (builds chroma_db/, one-time)"
echo "  4. python websocket_server.py"
echo "  5. open http://localhost:8000"
echo
echo "To run the validation test suite (see VALIDATION.md):"
echo "  pip install -r requirements-dev.txt"
echo "  pytest -m \"not network\""
