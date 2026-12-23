"""Speech-to-text wrapper (faster-whisper)."""

from __future__ import annotations

import wave
from pathlib import Path
from typing import Any


def _load_wav_as_float32(audio_path: Path) -> Any:
    """Load a mono 16-bit PCM WAV file into a float32 numpy array (bypasses PyAV)."""
    import numpy as np  # type: ignore[import-not-found]

    with wave.open(str(audio_path), "rb") as wf:
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
            raise RuntimeError(
                f"Expected mono 16-bit WAV, got {wf.getnchannels()}ch {wf.getsampwidth() * 8}-bit."
            )
        pcm = wf.readframes(wf.getnframes())
    return np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0


class SpeechToText:
    """Lazy-loaded faster-whisper transcriber."""

    def __init__(self, model_name: str = "tiny.en", compute_type: str = "int8") -> None:
        self.model_name = model_name
        self.compute_type = compute_type
        self._model: Any = None

    def _load(self) -> Any:
        if self._model is not None:
            return self._model
        try:
            from faster_whisper import WhisperModel  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "faster-whisper is not installed in .venv. "
                "Install it with `pip install faster-whisper` (if wheels are available for Python 3.14)."
            ) from exc
        try:
            self._model = WhisperModel(
                self.model_name,
                device="cpu",
                compute_type=self.compute_type,
                local_files_only=True,
            )
        except Exception:  # noqa: BLE001
            self._model = WhisperModel(
                self.model_name,
                device="cpu",
                compute_type=self.compute_type,
            )
        return self._model

    def transcribe(self, audio_path: Path, initial_prompt: str | None = None) -> str:
        """Transcribe a WAV file to plain text."""
        model = self._load()
        audio = _load_wav_as_float32(audio_path)
        kwargs: dict[str, Any] = {"beam_size": 3, "vad_filter": False}
        if initial_prompt:
            kwargs["initial_prompt"] = initial_prompt
        segments, _info = model.transcribe(audio, **kwargs)
        return " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
