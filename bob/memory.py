"""Phase 4: Simple, human-readable local session memory stored as JSON."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from bob.config import DEFAULT_CONFIG_PATH


def load_memory_config(path: Path = DEFAULT_CONFIG_PATH) -> tuple[bool, Path, int]:
    """Return (enabled, memory_file_path, max_messages)."""
    with path.open("rb") as f:
        raw = tomllib.load(f)
    mcfg = raw.get("memory", {})
    enabled = bool(mcfg.get("enabled", True))
    mem_path = Path(str(mcfg.get("path", "memory.json")))
    if not mem_path.is_absolute():
        mem_path = path.resolve().parent / mem_path
    max_messages = int(mcfg.get("max_messages", 20))
    return enabled, mem_path, max_messages


def load_messages(memory_path: Path, system_prompt: str, max_messages: int = 20) -> list[dict[str, str]]:
    """Build the initial message list with the system prompt plus saved history."""
    messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
    if not memory_path.is_file():
        return messages
    try:
        data = json.loads(memory_path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            history = [
                {"role": str(m["role"]), "content": str(m["content"])}
                for m in data
                if isinstance(m, dict) and m.get("role") in ("user", "assistant") and "content" in m
            ]
            messages.extend(history[-max_messages:])
    except (OSError, json.JSONDecodeError):
        pass
    return messages


def save_messages(memory_path: Path, messages: list[dict[str, str]], max_messages: int = 20) -> None:
    """Persist recent user/assistant turns to a readable JSON file."""
    history = [m for m in messages if m.get("role") in ("user", "assistant")][-max_messages:]
    memory_path.write_text(
        json.dumps(history, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def clear_memory(memory_path: Path) -> None:
    """Delete the local memory file if it exists."""
    memory_path.unlink(missing_ok=True)
