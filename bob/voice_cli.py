"""Phase 2: Push-to-talk voice chat with STT, streaming LLM, TTS, and timing metrics."""

from __future__ import annotations

import sys
import tempfile
import time
import tomllib
from pathlib import Path

from bob.audio import record_push_to_talk
from bob.config import DEFAULT_CONFIG_PATH, load_config
from bob.llm import stream_chat
from bob.stt import SpeechToText
from bob.tts import TextToSpeech


def _load_voice_cfg(path: Path = DEFAULT_CONFIG_PATH) -> dict:
    with path.open("rb") as f:
        raw = tomllib.load(f)
    return raw.get("voice", {})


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

    messages: list[dict[str, str]] = [
        {"role": "system", "content": cfg.bob.system_prompt}
    ]

    print(f"{cfg.bob.name} Voice (Phase 2) ready. TTS engine: {tts.active_engine()}")
    print("Press Enter to talk, or type 'q' then Enter to quit.\n")

    while True:
        try:
            cmd = input("[Enter = talk | q = quit] > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print(f"\n{cfg.bob.name}: Signing off.")
            return 0
        if cmd in ("q", "quit", "exit"):
            print(f"{cfg.bob.name}: Signing off.")
            return 0

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            wav_path = Path(tmp.name)

        try:
            t_start = time.perf_counter()
            record_push_to_talk(wav_path, sample_rate=sample_rate)
            t_rec = time.perf_counter() - t_start

            t_stt_start = time.perf_counter()
            try:
                transcript = stt.transcribe(wav_path)
            except Exception as exc:  # noqa: BLE001
                print(f"[STT Error] {exc}\n")
                continue
            t_stt = time.perf_counter() - t_stt_start

            if not transcript:
                print("[No speech detected]\n")
                continue
            print(f"You: {transcript}")
            messages.append({"role": "user", "content": transcript})

            print(f"{cfg.bob.name}: ", end="", flush=True)
            reply_parts: list[str] = []
            chunks, metrics = stream_chat(cfg.llm, messages)
            for chunk in chunks:
                print(chunk, end="", flush=True)
                reply_parts.append(chunk)
            print()

            reply = "".join(reply_parts)
            messages.append({"role": "assistant", "content": reply})

            t_tts_start = time.perf_counter()
            used_tts = tts.speak(reply)
            t_tts = time.perf_counter() - t_tts_start

            ttft = f"{metrics.ttft_seconds:.2f}s" if metrics.ttft_seconds is not None else "n/a"
            print(
                f"  [rec: {t_rec:.2f}s | stt: {t_stt:.2f}s | "
                f"llm_ttft: {ttft} | llm_total: {metrics.total_seconds:.2f}s | "
                f"tts({used_tts}): {t_tts:.2f}s]\n"
            )
        finally:
            wav_path.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
