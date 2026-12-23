"""Hands-free wake-word assistant loop ('Hey Bob') using existing faster-whisper STT."""

from __future__ import annotations

import re
import sys
import tempfile
import time
from pathlib import Path

from bob.assistant import _load_voice_cfg, _record_utterance, _wait_or_interrupt
from bob.config import load_config
from bob.llm import stream_chat
from bob.memory import load_memory_config, load_messages, save_messages
from bob.stt import SpeechToText
from bob.tools import maybe_run_tool
from bob.tts import TextToSpeech

WAKE_PATTERN = re.compile(r"\b(?:hey|hi|ok|okay|yo)?[\s,]*(?:bob|bobb|boop|boo)\b[\s,.:!?]*", re.IGNORECASE)


def _strip_wake_phrase(text: str) -> str | None:
    """Return the command after the wake phrase, or None if wake phrase wasn't heard."""
    match = WAKE_PATTERN.search(text)
    if not match:
        return None
    return text[match.end():].strip()


CYAN = "\033[96m"
DIM = "\033[2m"
BOLD = "\033[1m"
RESET = "\033[0m"


def _print_hud(model_name: str, tts_engine: str) -> None:
    print(f"{CYAN}{BOLD}")
    print("  ╔══════════════════════════════════════════════╗")
    print("  ║        ◉  B.O.B. // OFFLINE CORE  ◉          ║")
    print("  ╚══════════════════════════════════════════════╝")
    print(f"{RESET}{DIM}  LLM: {model_name}  │  TTS: {tts_engine}  │  Say 'Hey Bob...'{RESET}\n")


def _handle_command(
    command: str,
    cfg,
    messages: list[dict[str, str]],
    tts: TextToSpeech,
    mem_enabled: bool,
    mem_path: Path,
    max_msgs: int,
) -> None:
    print(f"{BOLD}  YOU ▸{RESET} {command}")

    tool_reply = maybe_run_tool(command)
    if tool_reply is not None:
        print(f"{CYAN}{BOLD}  BOB ▸{RESET} {tool_reply}")
        handle = tts.start_speak(tool_reply)
        _wait_or_interrupt(handle)
        print(f"{DIM}  └─ tool: live{RESET}\n")
        return

    messages.append({"role": "user", "content": command})
    print(f"{CYAN}{BOLD}  BOB ▸{RESET} ", end="", flush=True)
    reply_parts: list[str] = []
    chunks, metrics = stream_chat(cfg.llm, messages)
    for chunk in chunks:
        print(chunk, end="", flush=True)
        reply_parts.append(chunk)
    print()

    reply = "".join(reply_parts)
    messages.append({"role": "assistant", "content": reply})
    if mem_enabled:
        save_messages(mem_path, messages, max_msgs)

    t_tts_start = time.perf_counter()
    print(f"{DIM}  [synthesizing voice...]{RESET}", end="\r", flush=True)
    handle = tts.start_speak(reply)
    print(" " * 32, end="\r", flush=True)
    interrupted = _wait_or_interrupt(handle)
    t_tts = time.perf_counter() - t_tts_start
    ttft = f"{metrics.ttft_seconds:.2f}s" if metrics.ttft_seconds is not None else "n/a"
    status = "interrupted" if interrupted else "done"
    print(f"{DIM}  └─ ttft: {ttft} │ total: {metrics.total_seconds:.2f}s │ tts({status}): {t_tts:.2f}s{RESET}\n")


def main() -> int:
    cfg = load_config()
    vcfg = _load_voice_cfg()
    sample_rate = int(vcfg.get("sample_rate", 16000))

    stt = SpeechToText(
        model_name=str(vcfg.get("whisper_model", "tiny.en")),
        compute_type=str(vcfg.get("whisper_compute_type", "int8")),
    )
    tts = TextToSpeech(
        engine=str(vcfg.get("tts_engine", "auto")),
        piper_model=str(vcfg.get("piper_model", "models/piper/en_US-lessac-medium.onnx")),
        espeak_rate=int(vcfg.get("espeak_rate", 165)),
    )

    mem_enabled, mem_path, max_msgs = load_memory_config()
    if mem_enabled:
        messages = load_messages(mem_path, cfg.bob.system_prompt, max_msgs)
    else:
        messages = [{"role": "system", "content": cfg.bob.system_prompt}]

    _print_hud(cfg.llm.model, tts.active_engine())

    while True:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            wav_path = Path(tmp.name)
        try:
            try:
                _record_utterance(
                    wav_path,
                    sample_rate=sample_rate,
                    silence_seconds=0.9,
                    max_seconds=6.0,
                    rms_threshold=250,
                )
            except KeyboardInterrupt:
                print(f"\n{cfg.bob.name}: Signing off.")
                return 0

            transcript = stt.transcribe(wav_path, initial_prompt="Hey Bob.")
            if not transcript:
                continue

            command = _strip_wake_phrase(transcript)
            if command is None:
                print(f"  [heard: {transcript}]")
                continue

            if not command:
                # User just said "Hey Bob" — acknowledge and listen for the command
                handle = tts.start_speak("Yes?")
                if handle:
                    handle.wait()
                print("Bob: Yes? (listening...)")
                with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as cmd_tmp:
                    cmd_wav = Path(cmd_tmp.name)
                try:
                    _record_utterance(cmd_wav, sample_rate=sample_rate, silence_seconds=1.2, max_seconds=10.0)
                    command = stt.transcribe(cmd_wav)
                finally:
                    cmd_wav.unlink(missing_ok=True)
                if not command:
                    continue

            _handle_command(command, cfg, messages, tts, mem_enabled, mem_path, max_msgs)
        finally:
            wav_path.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
