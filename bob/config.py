"""Load Bob configuration from config.toml."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.toml"


@dataclass(frozen=True)
class LLMConfig:
    backend: str
    base_url: str
    model: str
    temperature: float
    num_ctx: int
    num_thread: int
    num_predict: int
    timeout_seconds: int


@dataclass(frozen=True)
class BobConfig:
    name: str
    system_prompt: str


@dataclass(frozen=True)
class AppConfig:
    llm: LLMConfig
    bob: BobConfig


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> AppConfig:
    """Parse config.toml into typed dataclasses."""
    with path.open("rb") as f:
        raw = tomllib.load(f)

    llm_raw = raw["llm"]
    bob_raw = raw["bob"]

    return AppConfig(
        llm=LLMConfig(
            backend=str(llm_raw["backend"]).strip().lower(),
            base_url=str(llm_raw["base_url"]).rstrip("/"),
            model=str(llm_raw["model"]).strip(),
            temperature=float(llm_raw.get("temperature", 0.7)),
            num_ctx=int(llm_raw.get("num_ctx", 2048)),
            num_thread=int(llm_raw.get("num_thread", 4)),
            num_predict=int(llm_raw.get("num_predict", 80)),
            timeout_seconds=int(llm_raw.get("timeout_seconds", 120)),
        ),
        bob=BobConfig(
            name=str(bob_raw.get("name", "Bob")).strip(),
            system_prompt=str(bob_raw["system_prompt"]).strip(),
        ),
    )
