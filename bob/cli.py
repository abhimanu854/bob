"""Phase 1: Terminal text chat with streaming replies and response-time metrics."""

from __future__ import annotations

import sys
import urllib.error

from bob.config import load_config
from bob.llm import stream_chat


def main() -> int:
    cfg = load_config()
    messages: list[dict[str, str]] = [
        {"role": "system", "content": cfg.bob.system_prompt}
    ]

    print(f"{cfg.bob.name} is ready. (backend={cfg.llm.backend}, model={cfg.llm.model})")
    print("Commands: /reset to clear history, /quit to exit.\n")

    while True:
        try:
            user_text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print(f"\n{cfg.bob.name}: Signing off.")
            return 0

        if not user_text:
            continue
        if user_text in ("/quit", "/exit"):
            print(f"{cfg.bob.name}: Signing off.")
            return 0
        if user_text == "/reset":
            messages = [{"role": "system", "content": cfg.bob.system_prompt}]
            print(f"[{cfg.bob.name}: conversation reset]\n")
            continue

        messages.append({"role": "user", "content": user_text})
        print(f"{cfg.bob.name}: ", end="", flush=True)

        reply_parts: list[str] = []
        try:
            chunks, metrics = stream_chat(cfg.llm, messages)
            for chunk in chunks:
                print(chunk, end="", flush=True)
                reply_parts.append(chunk)
        except urllib.error.URLError as exc:
            print(f"\n[Error] Could not reach {cfg.llm.base_url}: {exc}")
            print("Make sure your local LLM server is running (e.g. `ollama serve`).\n")
            messages.pop()
            continue
        except Exception as exc:  # noqa: BLE001
            print(f"\n[Error] {exc}\n")
            messages.pop()
            continue

        reply = "".join(reply_parts)
        messages.append({"role": "assistant", "content": reply})

        ttft = f"{metrics.ttft_seconds:.2f}s" if metrics.ttft_seconds is not None else "n/a"
        print(f"\n  [ttft: {ttft} | total: {metrics.total_seconds:.2f}s | chunks: {metrics.chunks}]\n")


if __name__ == "__main__":
    sys.exit(main())
