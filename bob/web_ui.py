"""Lightweight Jarvis-themed local web UI for Bob (pure stdlib HTTP server)."""

from __future__ import annotations

import json
import sys
import tempfile
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from bob.assistant import _load_voice_cfg, _record_utterance
from bob.config import load_config
from bob.llm import stream_chat
from bob.memory import load_memory_config, load_messages, save_messages
from bob.stt import SpeechToText
from bob.tools import get_system_stats, maybe_run_tool
from bob.tts import TextToSpeech

UI_HTML = Path(__file__).resolve().parent / "ui" / "index.html"
PORT = 8765

_CFG = load_config()
_VCFG = _load_voice_cfg()
_STT = SpeechToText(
    model_name=str(_VCFG.get("whisper_model", "base.en")),
    compute_type=str(_VCFG.get("whisper_compute_type", "int8")),
)
_TTS = TextToSpeech(
    engine=str(_VCFG.get("tts_engine", "auto")),
    piper_model=str(_VCFG.get("piper_model", "models/piper/en_GB-alan-medium.onnx")),
    espeak_rate=int(_VCFG.get("espeak_rate", 165)),
)
_MEM_ENABLED, _MEM_PATH, _MAX_MSGS = load_memory_config()
_MESSAGES = (
    load_messages(_MEM_PATH, _CFG.bob.system_prompt, _MAX_MSGS)
    if _MEM_ENABLED
    else [{"role": "system", "content": _CFG.bob.system_prompt}]
)


class BobHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path in ("/", "/index.html"):
            html = UI_HTML.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return
        if self.path == "/api/stats":
            self._send_json({"stats": get_system_stats()})
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:
        if self.path == "/api/voice":
            sample_rate = int(_VCFG.get("sample_rate", 16000))
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                wav_path = Path(tmp.name)
            try:
                _record_utterance(wav_path, sample_rate=sample_rate, silence_seconds=1.1, max_seconds=10.0, rms_threshold=250)
                transcript = _STT.transcribe(wav_path, initial_prompt="Hey Bob.")
            except Exception as exc:  # noqa: BLE001
                wav_path.unlink(missing_ok=True)
                self._send_json({"error": f"STT error: {exc}"}, status=500)
                return
            finally:
                wav_path.unlink(missing_ok=True)

            if not transcript:
                self._send_json({"transcript": "", "reply": "", "meta": "No speech detected."})
                return

            reply, meta = self._answer(transcript, speak=True)
            self._send_json({"transcript": transcript, "reply": reply, "meta": meta})
            return

        if self.path != "/api/chat":
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        user_text = str(data.get("message", "")).strip()
        if not user_text:
            self._send_json({"error": "Empty message."}, status=400)
            return

        reply, meta = self._answer(user_text, speak=False)
        self._send_json({"reply": reply, "meta": meta})

    def _answer(self, user_text: str, speak: bool = False) -> tuple[str, str]:
        tool_reply = maybe_run_tool(user_text)
        if tool_reply is not None:
            if speak:
                _TTS.speak(tool_reply)
            return tool_reply, "tool: live"

        _MESSAGES.append({"role": "user", "content": user_text})
        chunks, metrics = stream_chat(_CFG.llm, _MESSAGES)
        reply = "".join(chunks).strip()
        _MESSAGES.append({"role": "assistant", "content": reply})
        if _MEM_ENABLED:
            save_messages(_MEM_PATH, _MESSAGES, _MAX_MSGS)

        if speak:
            _TTS.speak(reply)

        ttft = f"{metrics.ttft_seconds:.2f}s" if metrics.ttft_seconds is not None else "n/a"
        return reply, f"ttft: {ttft} | total: {metrics.total_seconds:.2f}s"


def main() -> int:
    url = f"http://127.0.0.1:{PORT}"
    print(f"Bob Jarvis UI running at {url} (Ctrl+C to stop)")
    webbrowser.open(url)
    server = HTTPServer(("127.0.0.1", PORT), BobHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBob UI stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
