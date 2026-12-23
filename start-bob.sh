#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$(readlink -f "$0")")"

# Start Ollama automatically if it isn't already responding
if ! curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
    echo "Starting Ollama in the background..."
    nohup ollama serve >/tmp/ollama.log 2>&1 &
    for _ in $(seq 1 20); do
        if curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
            break
        fi
        sleep 0.5
    done
fi

# shellcheck disable=SC1091
source .venv/bin/activate

case "${1:-tui}" in
    --text|text)
        exec python -m bob.cli
        ;;
    --ptt|ptt)
        exec python -m bob.assistant
        ;;
    --wake|wake)
        exec python -m bob.wake_assistant
        ;;
    --ui|ui)
        exec python -m bob.web_ui
        ;;
    --tui|tui|*)
        exec python -m bob.tui
        ;;
esac
