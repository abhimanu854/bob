"""Streaming LLM client supporting Ollama and OpenAI-compatible servers (llama.cpp)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Iterator

from bob.config import LLMConfig


@dataclass
class StreamMetrics:
    ttft_seconds: float | None = None
    total_seconds: float = 0.0
    chunks: int = 0


def _stream_ollama(
    config: LLMConfig,
    messages: list[dict[str, str]],
    metrics: StreamMetrics,
) -> Iterator[str]:
    url = f"{config.base_url}/api/chat"
    payload = {
        "model": config.model,
        "messages": messages,
        "stream": True,
        "options": {
            "temperature": config.temperature,
            "num_ctx": config.num_ctx,
            "num_thread": config.num_thread,
            "num_predict": config.num_predict,
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    start = time.perf_counter()
    with urllib.request.urlopen(req, timeout=config.timeout_seconds) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8").strip()
            if not line:
                continue
            data = json.loads(line)
            if "error" in data:
                raise RuntimeError(f"Ollama error: {data['error']}")
            chunk = data.get("message", {}).get("content", "")
            if chunk:
                if metrics.ttft_seconds is None:
                    metrics.ttft_seconds = time.perf_counter() - start
                metrics.chunks += 1
                yield chunk
            if data.get("done"):
                break
    metrics.total_seconds = time.perf_counter() - start


def _stream_openai(
    config: LLMConfig,
    messages: list[dict[str, str]],
    metrics: StreamMetrics,
) -> Iterator[str]:
    url = f"{config.base_url}/v1/chat/completions"
    payload = {
        "model": config.model,
        "messages": messages,
        "stream": True,
        "temperature": config.temperature,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    start = time.perf_counter()
    with urllib.request.urlopen(req, timeout=config.timeout_seconds) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8").strip()
            if not line or not line.startswith("data:"):
                continue
            body = line.removeprefix("data:").strip()
            if body == "[DONE]":
                break
            data = json.loads(body)
            choices = data.get("choices", [])
            if not choices:
                continue
            chunk = choices[0].get("delta", {}).get("content", "")
            if chunk:
                if metrics.ttft_seconds is None:
                    metrics.ttft_seconds = time.perf_counter() - start
                metrics.chunks += 1
                yield chunk
    metrics.total_seconds = time.perf_counter() - start


def stream_chat(
    config: LLMConfig,
    messages: list[dict[str, str]],
) -> tuple[Iterator[str], StreamMetrics]:
    """Return a streaming text iterator and a mutable StreamMetrics instance."""
    metrics = StreamMetrics()
    if config.backend == "ollama":
        return _stream_ollama(config, messages, metrics), metrics
    if config.backend == "openai":
        return _stream_openai(config, messages, metrics), metrics
    raise ValueError(f"Unsupported backend: {config.backend!r} (use 'ollama' or 'openai')")
