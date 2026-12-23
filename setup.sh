#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
    python3 -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate
pip install --upgrade pip >/dev/null
pip install -r requirements.txt

echo ""
echo "Setup complete."
echo "1. Ensure Ollama is running:   ollama serve"
echo "2. Pull the small model (~400 MB):  ollama pull qwen2.5:0.5b"
echo "3. Start Bob (Phase 1):        source .venv/bin/activate && python -m bob.cli"
