"""Phase 1: Terminal text chat with streaming replies and response-time metrics."""

from __future__ import annotations

import sys
import urllib.error

from bob.config import load_config
from bob.llm import stream_chat
from bob.memory import clear_memory, load_memory_config, load_messages, save_messages
from bob.tools import maybe_run_tool


def main() -> int:
    cfg = load_config()
    mem_enabled, mem_path, max_msgs = load_memory_config()
    if mem_enabled:
        messages = load_messages(mem_path, cfg.bob.system_prompt, max_msgs)
    else:
        messages = [{"role": "system", "content": cfg.bob.system_prompt}]

    restored = max(0, len(messages) - 1)
    print(f"{cfg.bob.name} is ready. (backend={cfg.llm.backend}, model={cfg.llm.model})")
    if mem_enabled and restored:
        print(f"Loaded {restored} message(s) from {mem_path.name}.")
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
            if mem_enabled:
                clear_memory(mem_path)
            print(f"[{cfg.bob.name}: conversation & memory reset]\n")
            continue

        tool_reply = maybe_run_tool(user_text)
        if tool_reply is not None:
            print(f"{cfg.bob.name}: {tool_reply}\n  [tool: live, no LLM call]\n")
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
        if mem_enabled:
            save_messages(mem_path, messages, max_msgs)

        ttft = f"{metrics.ttft_seconds:.2f}s" if metrics.ttft_seconds is not None else "n/a"
        print(f"\n  [ttft: {ttft} | total: {metrics.total_seconds:.2f}s | chunks: {metrics.chunks}]\n")


if __name__ == "__main__":
    sys.exit(main())
