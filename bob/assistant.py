"""Phase 3: Wake word ('Hey Bob') and interruptible assistant loop."""

from __future__ import annotations

import select
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import wave
from pathlib import Path

from bob.config import DEFAULT_CONFIG_PATH, load_config
from bob.llm import stream_chat
from bob.memory import load_memory_config, load_messages, save_messages
from bob.stt import SpeechToText
from bob.tools import maybe_run_tool
from bob.tts import SpeechHandle, TextToSpeech


def _load_voice_cfg(path: Path = DEFAULT_CONFIG_PATH) -> dict:
    with path.open("rb") as f:
        raw = tomllib.load(f)
    return raw.get("voice", {})


def _record_utterance(
    output_path: Path,
    sample_rate: int = 16000,
    silence_seconds: float = 1.2,
    max_seconds: float = 10.0,
    rms_threshold: int = 450,
) -> float:
    """Record from mic until silence or max_seconds using pw-record/arecord."""
    import numpy as np  # type: ignore[import-not-found]

    recorder = shutil.which("pw-record") or shutil.which("arecord")
    if not recorder:
        raise RuntimeError("No recorder found (pw-record or arecord).")

    if Path(recorder).name == "pw-record":
        cmd = [recorder, "--rate", str(sample_rate), "--channels", "1", "--format", "s16", "-"]
    else:
        cmd = [recorder, "-f", "S16_LE", "-r", str(sample_rate), "-c", "1", "-t", "raw", "-"]

    chunk_samples = 1600  # 100ms at 16kHz
    chunk_bytes = chunk_samples * 2
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    frames: list[bytes] = []
    started_speaking = False
    silent_time = 0.0
    t0 = time.perf_counter()

    try:
        assert proc.stdout is not None
        while (time.perf_counter() - t0) < max_seconds:
            data = proc.stdout.read(chunk_bytes)
            if not data:
                break
            frames.append(data)
            pcm = np.frombuffer(data, dtype=np.int16).astype(np.float32)
            rms = float(np.sqrt(np.mean(pcm * pcm))) if pcm.size else 0.0
            if rms >= rms_threshold:
                started_speaking = True
                silent_time = 0.0
            elif started_speaking:
                silent_time += len(pcm) / sample_rate
                if silent_time >= silence_seconds:
                    break
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    with wave.open(str(output_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"".join(frames))
    return time.perf_counter() - t0


def _wait_or_interrupt(handle: SpeechHandle | None) -> bool:
    """Wait for speech to finish. Returns True if the user pressed Enter to interrupt."""
    if handle is None:
        return False
    while handle.is_playing():
        ready, _, _ = select.select([sys.stdin], [], [], 0.1)
        if ready:
            sys.stdin.readline()
            handle.stop()
            print("  [interrupted]")
            return True
    handle.wait()
    return False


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

    restored = max(0, len(messages) - 1)
    print(f"{cfg.bob.name} Assistant (Phase 3/4) ready. TTS engine: {tts.active_engine()}")
    if mem_enabled and restored:
        print(f"Loaded {restored} message(s) from {mem_path.name}.")
    print("Press Enter to speak (auto-stops on silence). Press Enter while Bob speaks to interrupt.")
    print("Type 'q' + Enter to quit.\n")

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
            print("Listening... (stops automatically on silence)")
            t_rec = _record_utterance(wav_path, sample_rate=sample_rate)

            t_stt_start = time.perf_counter()
            transcript = stt.transcribe(wav_path)
            t_stt = time.perf_counter() - t_stt_start
            if not transcript:
                print("[No speech detected]\n")
                continue

            print(f"You: {transcript}")

            tool_reply = maybe_run_tool(transcript)
            if tool_reply is not None:
                print(f"{cfg.bob.name}: {tool_reply}")
                t_tts_start = time.perf_counter()
                handle = tts.start_speak(tool_reply)
                _wait_or_interrupt(handle)
                t_tts = time.perf_counter() - t_tts_start
                print(f"  [rec: {t_rec:.2f}s | stt: {t_stt:.2f}s | tool: live | tts: {t_tts:.2f}s]\n")
                continue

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
            if mem_enabled:
                save_messages(mem_path, messages, max_msgs)

            t_tts_start = time.perf_counter()
            handle = tts.start_speak(reply)
            interrupted = _wait_or_interrupt(handle)
            t_tts = time.perf_counter() - t_tts_start

            ttft = f"{metrics.ttft_seconds:.2f}s" if metrics.ttft_seconds is not None else "n/a"
            status = "interrupted" if interrupted else "done"
            print(
                f"  [rec: {t_rec:.2f}s | stt: {t_stt:.2f}s | "
                f"llm_ttft: {ttft} | llm_total: {metrics.total_seconds:.2f}s | "
                f"tts({tts.active_engine()}, {status}): {t_tts:.2f}s]\n"
            )
        finally:
            wav_path.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
