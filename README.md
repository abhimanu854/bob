# Bob

A small, local, Jarvis-like conversational AI for Fedora Linux (XFCE).
Fully offline after setup, built with free and open-source components.

## System Profile

See [SYSTEM.md](SYSTEM.md) for the detected hardware and recommendations.

## Project Structure

```text
bob/
├── config.toml        # Model, backend, and Bob's personality
├── requirements.txt   # Python dependencies (Phase 1 uses stdlib only)
├── setup.sh           # Virtual environment setup helper
├── SYSTEM.md          # Hardware check & model recommendation
├── README.md
└── bob/
    ├── __init__.py
    ├── config.py      # TOML config loader
    ├── llm.py         # Streaming client (Ollama & OpenAI-compatible/llama.cpp)
    └── cli.py         # Phase 1 terminal chat loop + timing metrics
```

## Quick Start (Phase 1)

```bash
chmod +x setup.sh
./setup.sh
```

Then start your local model server and chat:

```bash
# If using Ollama (already installed on this machine):
ollama serve
ollama pull qwen2.5:0.5b   # ~400 MB

# In a terminal:
source .venv/bin/activate
python -m bob.cli
```

To use `llama.cpp`'s `llama-server` instead, set `backend = "openai"` and `base_url = "http://localhost:8080"` in `config.toml`.

## Roadmap

- [x] **Step 0:** System check & recommendations (`SYSTEM.md`)
- [x] **Phase 1:** Terminal text chat with streaming replies and Bob's system prompt
- [x] **Phase 2:** Push-to-talk voice input (`faster-whisper`) and spoken replies (`espeak-ng`/Piper)
- [x] **Phase 3:** Hands-free silence-stopped listening & barge-in interruption (`bob.assistant`)
- [x] **Phase 4:** Local, readable session memory (`memory.json`)
- [x] **Phase 5:** Allow-listed tools (time, live system stats, apps, timers)

## Measured Latency (Pentium Gold 7505, 3.4 GiB RAM, CPU-only)

| Phase | STT | LLM TTFT | LLM Total | TTS |
| :--- | :--- | :--- | :--- | :--- |
| **Phase 1 (cold first turn)** | — | 3.15s | 3.88s (22 chunks) | — |
| **Phase 2 (warm voice turn)** | 2.45s | 0.43s | 0.75s | 2.94s (`espeak-ng`) |
