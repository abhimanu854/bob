"""Audio recording and playback helpers using PipeWire (pw-record/pw-play) or ALSA."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def _pick_binary(*candidates: str) -> str:
    for name in candidates:
        path = shutil.which(name)
        if path:
            return path
    raise RuntimeError(f"None of the audio tools were found: {', '.join(candidates)}")


def record_push_to_talk(output_path: Path, sample_rate: int = 16000) -> None:
    """Record mono 16-bit WAV audio while waiting for the user to press Enter."""
    recorder = _pick_binary("pw-record", "arecord")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if Path(recorder).name == "pw-record":
        cmd = [
            recorder,
            "--rate", str(sample_rate),
            "--channels", "1",
            "--format", "s16",
            str(output_path),
        ]
    else:
        cmd = [
            recorder,
            "-f", "S16_LE",
            "-r", str(sample_rate),
            "-c", "1",
            "-t", "wav",
            str(output_path),
        ]

    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        input("Recording... press Enter to stop. ")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def play_wav(wav_path: Path) -> None:
    """Play a WAV file synchronously using pw-play or aplay."""
    player = _pick_binary("pw-play", "aplay")
    subprocess.run([player, str(wav_path)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
