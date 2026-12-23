"""Text-to-speech wrapper supporting Piper with automatic espeak-ng fallback and barge-in."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from bob.audio import play_wav


class SpeechHandle:
    """Handle for an in-progress speech subprocess so it can be interrupted."""

    def __init__(self, proc: subprocess.Popen[bytes], engine: str, cleanup_path: Path | None = None) -> None:
        self.proc = proc
        self.engine = engine
        self._cleanup_path = cleanup_path

    def is_playing(self) -> bool:
        return self.proc.poll() is None

    def stop(self) -> None:
        """Interrupt speech playback immediately."""
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        if self._cleanup_path is not None:
            self._cleanup_path.unlink(missing_ok=True)
            self._cleanup_path = None

    def wait(self) -> None:
        try:
            self.proc.wait()
        finally:
            if self._cleanup_path is not None:
                self._cleanup_path.unlink(missing_ok=True)
                self._cleanup_path = None


class TextToSpeech:
    """Speak text locally using Piper (if available) or espeak-ng."""

    def __init__(
        self,
        engine: str = "auto",
        piper_model: str = "models/piper/en_US-lessac-medium.onnx",
        espeak_rate: int = 165,
    ) -> None:
        self.engine = engine.lower()
        model_path = Path(piper_model)
        if not model_path.is_absolute():
            model_path = Path(__file__).resolve().parent.parent / model_path
        self.piper_model = model_path
        self.espeak_rate = espeak_rate

    def _has_piper(self) -> bool:
        return shutil.which("piper") is not None and self.piper_model.is_file()

    def active_engine(self) -> str:
        if self.engine == "piper":
            return "piper"
        if self.engine == "espeak-ng":
            return "espeak-ng"
        return "piper" if self._has_piper() else "espeak-ng"

    def start_speak(self, text: str) -> SpeechHandle | None:
        """Start speaking text in a background subprocess (interruptible)."""
        cleaned = text.strip()
        if not cleaned:
            return None

        chosen = self.active_engine()
        if chosen == "piper":
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                wav_path = Path(tmp.name)
            subprocess.run(
                ["piper", "--model", str(self.piper_model), "--output_file", str(wav_path)],
                input=cleaned.encode("utf-8"),
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            player = shutil.which("pw-play") or shutil.which("aplay")
            if not player:
                wav_path.unlink(missing_ok=True)
                raise RuntimeError("No audio player found (pw-play or aplay).")
            proc = subprocess.Popen(
                [player, str(wav_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return SpeechHandle(proc, "piper", cleanup_path=wav_path)

        espeak = shutil.which("espeak-ng")
        if not espeak:
            raise RuntimeError("Neither Piper (with model) nor espeak-ng is available.")
        proc = subprocess.Popen(
            [espeak, "-s", str(self.espeak_rate), cleaned],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return SpeechHandle(proc, "espeak-ng")

    def speak(self, text: str) -> str:
        """Synthesize and play text synchronously. Returns the engine name used."""
        handle = self.start_speak(text)
        if handle is None:
            return self.active_engine()
        handle.wait()
        return handle.engine
