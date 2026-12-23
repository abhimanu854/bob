"""Connected Jarvis-like Terminal UI (TUI) for Bob using Textual and Rich.

Features:
- Header: BOB, model name, real Ollama status, live clock
- Center: Unicode/braille animated orb driven by REAL audio levels when listening/speaking
- Side panel: real CPU, RAM, GPU, disk, and battery bars (auto-hidden below 92 cols)
- Main panel: scrollable conversation with streaming replies
- Background workers: LLM, STT, TTS, and telemetry never block the UI
"""

from __future__ import annotations

import datetime as dt
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import wave
from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.reactive import reactive
from textual.widgets import Input, Static

from bob.assistant import _load_voice_cfg
from bob.config import load_config
from bob.llm import stream_chat
from bob.memory import clear_memory, load_memory_config, load_messages, save_messages
from bob.stt import SpeechToText
from bob.telemetry import TelemetryReader
from bob.tools import maybe_run_tool
from bob.tts import SpeechHandle, TextToSpeech
from bob.wake_assistant import _strip_wake_phrase

TRUECOLOR = os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit")
CYAN = "#00e5ff" if TRUECOLOR else "bright_cyan"
CYAN_DIM = "#007c91" if TRUECOLOR else "cyan"
AMBER = "#ffb300" if TRUECOLOR else "bright_yellow"
MUTED = "#5f8a99" if TRUECOLOR else "bright_black"
TEXT_MAIN = "#d8f6ff" if TRUECOLOR else "white"

SPINNER_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]


def _make_bar(pct: float | None, width: int = 9, color: str = CYAN) -> Text:
    t = Text()
    if pct is None:
        t.append("─" * width, style=MUTED)
        t.append("  N/A", style=MUTED)
        return t
    filled = max(0, min(width, round(pct / 100.0 * width)))
    bar_color = AMBER if pct >= 85 else color
    t.append("━" * filled, style=bar_color)
    t.append("─" * (width - filled), style=MUTED)
    t.append(f" {pct:4.0f}%", style=TEXT_MAIN)
    return t


def _render_orb(state: str, tick: int, audio_level: float, muted: bool) -> Text:
    t = Text()
    phase = tick * 0.35
    lvl = max(0.05, min(1.0, audio_level))

    if state == "idle":
        pulse = 0.5 + 0.5 * math.sin(phase * 0.45)
        ring_style = CYAN if pulse > 0.45 else CYAN_DIM
        core = "◉" if pulse > 0.55 else "◎"
        lines = [
            "     ⣀⣤⣶⣿⣶⣤⣀     ",
            "   ⣴⡿⠟⠁   ⠈⠻⢿⣦   ",
            f"  ⣿⠃    {core}    ⠘⣿  ",
            "   ⠻⣧⣄⡀   ⢀⣠⣴⠟   ",
            "     ⠉⠛⠿⣿⠿⠛⠉     ",
        ]
        for i, line in enumerate(lines):
            t.append(line + "\n", style=ring_style if i != 2 else CYAN)
        label = "IDLE · MUTED" if muted else "IDLE · STANDBY"
        t.append(f"      {label}", style=MUTED)
        return t

    if state == "listening":
        cols = 19
        rows = 5
        levels = []
        for c in range(cols):
            dist = abs(c - cols // 2) / (cols // 2)
            env = max(0.15, 1.0 - dist * 0.85)
            h = env * lvl * (0.65 + 0.35 * abs(math.sin(phase * 1.1 + c * 0.5)))
            levels.append(int(h * rows))
        for r in range(rows, 0, -1):
            row_chars = [
                "⣿" if lv >= r else ("⣤" if lv == r - 1 else " ")
                for lv in levels
            ]
            t.append(" " + "".join(row_chars) + "\n", style=AMBER if r == rows else CYAN)
        t.append(f"   LISTENING · {int(lvl * 100):3d}%", style=CYAN)
        return t

    if state == "thinking":
        spinner = SPINNER_FRAMES[tick % len(SPINNER_FRAMES)]
        idx = tick % 2
        lines = [
            "     ⣀⣤⣶⣿⣶⣤⣀     ",
            f"   ⣴⡿⠋ {spinner}   ⠋⢿⣦   ",
            "  ⣿   ⢀⣀⣿⣀⡀   ⣿  ",
            f"   ⠻⣧⡀   {spinner} ⣠⣼⠟   ",
            "     ⠉⠛⠿⣿⠿⠛⠉     ",
        ]
        for i, line in enumerate(lines):
            t.append(line + "\n", style=AMBER if (i + idx) % 2 == 0 else CYAN_DIM)
        t.append("     THINKING · CORE", style=AMBER)
        return t

    # speaking
    cols = 19
    rows = 5
    for r in range(rows, 0, -1):
        row_str = " "
        for c in range(cols):
            wave = abs(math.sin(phase * 1.5 + c * 0.65)) * 0.7 + 0.3
            h = lvl * wave * rows
            if h >= r:
                row_str += "█" if r == rows else "▓"
            elif h >= r - 0.5:
                row_str += "▄"
            else:
                row_str += " "
        t.append(row_str + "\n", style=AMBER if r >= rows - 1 else CYAN)
    t.append(f"   SPEAKING · {int(lvl * 100):3d}%", style=AMBER)
    return t


class BobHeader(Static):
    def render(self) -> Text:
        app: BobTUI = self.app  # type: ignore[assignment]
        now = dt.datetime.now().strftime("%H:%M:%S")
        t = Text()
        t.append(" ◉ BOB ", style=f"bold {CYAN}")
        t.append("│ ", style=MUTED)
        t.append(f"{app.model_name} ", style=TEXT_MAIN)
        t.append("│ ", style=MUTED)
        if app.server_online:
            t.append("ONLINE ", style=CYAN)
        else:
            t.append("OFFLINE ", style=AMBER)
        t.append("│ ", style=MUTED)
        t.append(now, style=CYAN)
        return t


class OrbWidget(Static):
    def render(self) -> Text:
        app: BobTUI = self.app  # type: ignore[assignment]
        return _render_orb(app.orb_state, app.tick, app.audio_level, app.muted)


class SidePanel(Static):
    def render(self) -> Text:
        app: BobTUI = self.app  # type: ignore[assignment]
        s = app.telemetry_data
        t = Text()
        t.append("TELEMETRY\n", style=f"bold {CYAN}")
        t.append("─" * 19 + "\n", style=MUTED)
        t.append("CPU  ", style=MUTED)
        t.append(_make_bar(s.cpu_percent))
        t.append("\nRAM  ", style=MUTED)
        t.append(_make_bar(s.ram_percent))
        t.append(f"\n     {s.ram_used_gb:.1f}/{s.ram_total_gb:.1f}G\n", style=MUTED)
        t.append("GPU  ", style=MUTED)
        t.append(_make_bar(s.gpu_percent))
        if s.gpu_percent is None:
            t.append(f"\n     {s.gpu_label}\n", style=MUTED)
        else:
            t.append("\n")
        t.append("DSK  ", style=MUTED)
        t.append(_make_bar(s.disk_percent))
        t.append(f"\n     {s.disk_used_gb:.0f}/{s.disk_total_gb:.0f}G\n", style=MUTED)
        t.append("BAT  ", style=MUTED)
        t.append(_make_bar(s.battery_percent))
        if s.battery_status != "N/A":
            t.append(f"\n     {s.battery_status}", style=MUTED)
        return t


class BobTUI(App[None]):
    CSS = """
    Screen {
        background: #040914;
        color: #d8f6ff;
    }
    BobHeader {
        dock: top;
        height: 1;
        background: #061326;
        border-bottom: solid #007c91;
    }
    #body { height: 1fr; }
    #side {
        width: 22;
        padding: 1 1;
        border-right: solid #007c91;
    }
    #side.hidden { display: none; }
    #main {
        width: 1fr;
        padding: 0 1;
    }
    #orb-box {
        height: 8;
        content-align: center middle;
        border-bottom: solid #007c91;
    }
    #chat-scroll {
        height: 1fr;
        padding: 1 0;
    }
    #footer-bar {
        dock: bottom;
        height: 3;
        border-top: solid #007c91;
        background: #061326;
        padding: 0 1;
    }
    #chat-input {
        height: 1;
        border: none;
        background: #040914;
        color: #d8f6ff;
    }
    #hints {
        height: 1;
        color: #5f8a99;
    }
    """

    BINDINGS = [
        Binding("t", "talk", "Talk", show=False),
        Binding("m", "toggle_mute", "Mute", show=False),
        Binding("s", "stop_active", "Stop", show=False),
        Binding("c", "clear_chat", "Clear", show=False),
        Binding("q", "quit", "Quit", show=False),
    ]

    orb_state = reactive("idle")
    tick = reactive(0)
    audio_level = reactive(0.0)
    muted = reactive(False)
    server_online = reactive(False)

    def __init__(self) -> None:
        super().__init__()
        self.cfg = load_config()
        self.vcfg = _load_voice_cfg()
        self.model_name = self.cfg.llm.model
        self._reader = TelemetryReader()
        self.telemetry_data = self._reader.read(min_interval=0.0)

        self.mem_enabled, self.mem_path, self.max_msgs = load_memory_config()
        self.messages = (
            load_messages(self.mem_path, self.cfg.bob.system_prompt, self.max_msgs)
            if self.mem_enabled
            else [{"role": "system", "content": self.cfg.bob.system_prompt}]
        )
        self.stt = SpeechToText(
            model_name=str(self.vcfg.get("whisper_model", "base.en")),
            compute_type=str(self.vcfg.get("whisper_compute_type", "int8")),
        )
        self.tts = TextToSpeech(
            engine=str(self.vcfg.get("tts_engine", "auto")),
            piper_model=str(self.vcfg.get("piper_model", "models/piper/en_GB-alan-medium.onnx")),
            espeak_rate=int(self.vcfg.get("espeak_rate", 165)),
        )
        self._stop_event = threading.Event()
        self._active_speech: SpeechHandle | None = None
        self._busy = False
        self._chat_counter = 0

    def compose(self) -> ComposeResult:
        yield BobHeader(id="header")
        with Horizontal(id="body"):
            yield SidePanel(id="side")
            with Vertical(id="main"):
                yield OrbWidget(id="orb-box")
                with VerticalScroll(id="chat-scroll"):
                    yield Static(
                        f"[{CYAN}]BOB ▸[/{CYAN}] Core online. Say [bold]'Hey Bob...'[/bold], type below, or press [bold]t[/bold] to talk.",
                        id="msg-init",
                    )
        with Vertical(id="footer-bar"):
            yield Input(placeholder="Type a message and press Enter...", id="chat-input")
            yield Static(
                f"[{CYAN}]t[/{CYAN}] talk  │  "
                f"[{CYAN}]m[/{CYAN}] mute  │  "
                f"[{CYAN}]s[/{CYAN}] stop  │  "
                f"[{CYAN}]c[/{CYAN}] clear  │  "
                f"[{CYAN}]q[/{CYAN}] quit",
                id="hints",
            )

    def on_mount(self) -> None:
        self._update_layout()
        self.set_interval(0.18, self._on_orb_tick)
        self.set_interval(1.0, self._refresh_telemetry)
        self.set_interval(5.0, self._check_server)
        self._check_server()
        self.query_one("#chat-input", Input).focus()
        self._warmup_llm()
        self._start_wake_loop()

    def on_resize(self) -> None:
        self._update_layout()

    def _update_layout(self) -> None:
        side = self.query_one("#side")
        if self.size.width < 92:
            side.add_class("hidden")
        else:
            side.remove_class("hidden")

    def _on_orb_tick(self) -> None:
        self.tick += 1
        self.query_one("#orb-box", OrbWidget).refresh()

    def _refresh_telemetry(self) -> None:
        self.telemetry_data = self._reader.read(min_interval=0.9)
        self.query_one("#header", BobHeader).refresh()
        self.query_one("#side", SidePanel).refresh()

    @work(thread=True)
    def _warmup_llm(self) -> None:
        """Send a tiny hidden prompt at startup so Ollama preloads the model into RAM."""
        import json as _json

        try:
            url = f"{self.cfg.llm.base_url}/api/chat"
            payload = {
                "model": self.cfg.llm.model,
                "messages": [{"role": "user", "content": "hi"}],
                "stream": False,
                "options": {"num_predict": 1, "num_ctx": self.cfg.llm.num_ctx},
            }
            req = urllib.request.Request(
                url,
                data=_json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=60):
                pass
            self.call_from_thread(setattr, self, "server_online", True)
        except Exception:  # noqa: BLE001
            pass

    @work(thread=True)
    def _check_server(self) -> None:
        try:
            url = f"{self.cfg.llm.base_url}/api/tags"
            with urllib.request.urlopen(url, timeout=1.5):
                online = True
        except Exception:  # noqa: BLE001
            online = False
        self.call_from_thread(setattr, self, "server_online", online)

    def _append_msg(self, markup: str) -> Static:
        self._chat_counter += 1
        widget = Static(markup, id=f"msg-{self._chat_counter}")
        scroll = self.query_one("#chat-scroll", VerticalScroll)
        scroll.mount(widget)
        scroll.scroll_end(animate=False)
        return widget

    def _update_msg(self, widget: Static, text: str, meta: str = "") -> None:
        body = f"[{CYAN}]BOB ▸[/{CYAN}] {text}"
        if meta:
            body += f"\n[{MUTED}]  └─ {meta}[/{MUTED}]"
        widget.update(body)
        self.query_one("#chat-scroll", VerticalScroll).scroll_end(animate=False)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        event.input.value = ""
        if not text or self._busy:
            return
        self._append_msg(f"[bold]YOU ▸[/bold] {text}")
        self._run_turn(text)

    def action_talk(self) -> None:
        if self._busy:
            return
        self._stop_event.clear()
        self._run_voice_turn()

    def action_toggle_mute(self) -> None:
        self.muted = not self.muted
        if self.muted and self._active_speech is not None:
            self._active_speech.stop()
        self.query_one("#orb-box", OrbWidget).refresh()

    def action_stop_active(self) -> None:
        self._stop_event.set()
        if self._active_speech is not None:
            self._active_speech.stop()
        self.orb_state = "idle"
        self.audio_level = 0.0

    def action_clear_chat(self) -> None:
        if self._busy:
            return
        self.messages = [{"role": "system", "content": self.cfg.bob.system_prompt}]
        if self.mem_enabled:
            clear_memory(self.mem_path)
        scroll = self.query_one("#chat-scroll", VerticalScroll)
        scroll.remove_children()
        self._append_msg(f"[{CYAN}]BOB ▸[/{CYAN}] Memory cleared.")

    @work(thread=True)
    def _run_voice_turn(self) -> None:
        import numpy as np  # type: ignore[import-not-found]

        self._busy = True
        self.call_from_thread(setattr, self, "orb_state", "listening")
        sample_rate = int(self.vcfg.get("sample_rate", 16000))
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            wav_path = Path(tmp.name)

        recorder = shutil.which("pw-record") or shutil.which("arecord")
        if not recorder:
            self.call_from_thread(self._append_msg, f"[{AMBER}]No audio recorder found.[/{AMBER}]")
            self._finish_turn()
            return

        if Path(recorder).name == "pw-record":
            cmd = [recorder, "--rate", str(sample_rate), "--channels", "1", "--format", "s16", "-"]
        else:
            cmd = [recorder, "-f", "S16_LE", "-r", str(sample_rate), "-c", "1", "-t", "raw", "-"]

        chunk_bytes = 1600 * 2  # 100ms
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        frames: list[bytes] = []
        started = False
        silent = 0.0
        t0 = time.perf_counter()

        try:
            assert proc.stdout is not None
            while not self._stop_event.is_set() and (time.perf_counter() - t0) < 10.0:
                data = proc.stdout.read(chunk_bytes)
                if not data:
                    break
                frames.append(data)
                pcm = np.frombuffer(data, dtype=np.int16).astype(np.float32)
                rms = float(np.sqrt(np.mean(pcm * pcm))) if pcm.size else 0.0
                # Real normalized audio level for the orb
                level = min(1.0, rms / 2500.0)
                self.call_from_thread(setattr, self, "audio_level", level)
                if rms >= 250:
                    started = True
                    silent = 0.0
                elif started:
                    silent += len(pcm) / sample_rate
                    if silent >= 1.1:
                        break
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

        if self._stop_event.is_set() or not frames:
            wav_path.unlink(missing_ok=True)
            self._finish_turn()
            return

        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(b"".join(frames))

        self.call_from_thread(setattr, self, "orb_state", "thinking")
        self.call_from_thread(setattr, self, "audio_level", 0.0)
        try:
            transcript = self.stt.transcribe(wav_path, initial_prompt="Hey Bob.")
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self._append_msg, f"[{AMBER}]STT error: {exc}[/{AMBER}]")
            wav_path.unlink(missing_ok=True)
            self._finish_turn()
            return
        finally:
            wav_path.unlink(missing_ok=True)

        if not transcript:
            self._finish_turn()
            return

        self.call_from_thread(self._append_msg, f"[bold]YOU ▸[/bold] {transcript}")
        self._process_prompt(transcript)

    @work(thread=True)
    def _run_turn(self, text: str) -> None:
        self._busy = True
        self._stop_event.clear()
        self._process_prompt(text)

    def _process_prompt(self, text: str) -> None:
        self.call_from_thread(setattr, self, "orb_state", "thinking")
        bob_widget = self.call_from_thread(self._append_msg, f"[{CYAN}]BOB ▸[/{CYAN}] ...")

        tool_reply = maybe_run_tool(text)
        if tool_reply is not None:
            self.call_from_thread(self._update_msg, bob_widget, tool_reply, "tool: live")
            self._speak_with_level(tool_reply)
            self._finish_turn()
            return

        self.messages.append({"role": "user", "content": text})
        parts: list[str] = []
        try:
            chunks, metrics = stream_chat(self.cfg.llm, self.messages)
            for chunk in chunks:
                if self._stop_event.is_set():
                    break
                parts.append(chunk)
                self.call_from_thread(self._update_msg, bob_widget, "".join(parts))
        except Exception as exc:  # noqa: BLE001
            self.messages.pop()
            self.call_from_thread(self._update_msg, bob_widget, f"Error: {exc}")
            self._finish_turn()
            return

        reply = "".join(parts).strip()
        self.messages.append({"role": "assistant", "content": reply})
        if self.mem_enabled:
            save_messages(self.mem_path, self.messages, self.max_msgs)

        ttft = f"{metrics.ttft_seconds:.2f}s" if metrics.ttft_seconds is not None else "n/a"
        meta = f"ttft: {ttft} │ total: {metrics.total_seconds:.2f}s"
        self.call_from_thread(self._update_msg, bob_widget, reply, meta)
        self._speak_with_level(reply)
        self._finish_turn()

    def _speak_with_level(self, text: str) -> None:
        if self.muted or self._stop_event.is_set() or not text.strip():
            return
        self.call_from_thread(setattr, self, "orb_state", "speaking")
        handle = self.tts.start_speak(text)
        self._active_speech = handle
        if handle is None:
            return
        # Gentle animated speaking level while subprocess plays
        t_start = time.monotonic()
        while handle.is_playing():
            if self._stop_event.is_set() or self.muted:
                handle.stop()
                break
            lvl = 0.45 + 0.45 * abs(math.sin((time.monotonic() - t_start) * 6.5))
            self.call_from_thread(setattr, self, "audio_level", lvl)
            time.sleep(0.1)
        handle.wait()
        self._active_speech = None

    @work(thread=True)
    def _start_wake_loop(self) -> None:
        """Continuously listen for 'Hey Bob...' in the background while idle."""
        import numpy as np  # type: ignore[import-not-found]

        sample_rate = int(self.vcfg.get("sample_rate", 16000))
        recorder = shutil.which("pw-record") or shutil.which("arecord")
        if not recorder:
            return
        chunk_bytes = 1600 * 2  # 100ms

        while not self.is_running:
            time.sleep(0.1)

        while self.is_running:
            if self._busy:
                time.sleep(0.2)
                continue

            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                wav_path = Path(tmp.name)

            if Path(recorder).name == "pw-record":
                cmd = [recorder, "--rate", str(sample_rate), "--channels", "1", "--format", "s16", "-"]
            else:
                cmd = [recorder, "-f", "S16_LE", "-r", str(sample_rate), "-c", "1", "-t", "raw", "-"]

            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            frames: list[bytes] = []
            started = False
            silent = 0.0
            t0 = time.perf_counter()

            try:
                assert proc.stdout is not None
                while self.is_running and not self._busy and (time.perf_counter() - t0) < 6.0:
                    data = proc.stdout.read(chunk_bytes)
                    if not data:
                        break
                    pcm = np.frombuffer(data, dtype=np.int16).astype(np.float32)
                    rms = float(np.sqrt(np.mean(pcm * pcm))) if pcm.size else 0.0
                    if rms >= 250:
                        started = True
                        silent = 0.0
                        frames.append(data)
                        self.call_from_thread(setattr, self, "audio_level", min(1.0, rms / 2500.0))
                    elif started:
                        frames.append(data)
                        silent += len(pcm) / sample_rate
                        if silent >= 0.9:
                            break
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()

            if not self.is_running or self._busy or not started or not frames:
                wav_path.unlink(missing_ok=True)
                continue

            try:
                with wave.open(str(wav_path), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(sample_rate)
                    wf.writeframes(b"".join(frames))
                transcript = self.stt.transcribe(wav_path, initial_prompt="Hey Bob.")
            except Exception as exc:  # noqa: BLE001
                import traceback
                tb = traceback.extract_tb(exc.__traceback__)[-1]
                self.call_from_thread(
                    self._append_msg,
                    f"[{AMBER}]Wake STT error ({tb.filename}:{tb.lineno} in {tb.name}): {exc}[/{AMBER}]",
                )
                time.sleep(2.0)
                continue
            finally:
                wav_path.unlink(missing_ok=True)

            if not transcript or self._busy:
                continue

            command = _strip_wake_phrase(transcript)
            if command is None:
                self.call_from_thread(self._append_msg, f"[{MUTED}]  [heard: {transcript}][/{MUTED}]")
                continue

            self._busy = True
            self._stop_event.clear()
            if not command:
                self._speak_with_level("Yes?")
                self.call_from_thread(setattr, self, "orb_state", "listening")
                self._run_voice_turn_sync()
            else:
                self.call_from_thread(self._append_msg, f"[bold]YOU ▸[/bold] {command}")
                self._process_prompt(command)

    def _run_voice_turn_sync(self) -> None:
        """Record a single follow-up command after 'Hey Bob' -> 'Yes?'."""
        import numpy as np  # type: ignore[import-not-found]

        sample_rate = int(self.vcfg.get("sample_rate", 16000))
        recorder = shutil.which("pw-record") or shutil.which("arecord")
        if not recorder:
            self._finish_turn()
            return
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            wav_path = Path(tmp.name)
        if Path(recorder).name == "pw-record":
            cmd = [recorder, "--rate", str(sample_rate), "--channels", "1", "--format", "s16", "-"]
        else:
            cmd = [recorder, "-f", "S16_LE", "-r", str(sample_rate), "-c", "1", "-t", "raw", "-"]

        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        frames: list[bytes] = []
        started = False
        silent = 0.0
        t0 = time.perf_counter()
        try:
            assert proc.stdout is not None
            while not self._stop_event.is_set() and (time.perf_counter() - t0) < 10.0:
                data = proc.stdout.read(3200)
                if not data:
                    break
                frames.append(data)
                pcm = np.frombuffer(data, dtype=np.int16).astype(np.float32)
                rms = float(np.sqrt(np.mean(pcm * pcm))) if pcm.size else 0.0
                self.call_from_thread(setattr, self, "audio_level", min(1.0, rms / 2500.0))
                if rms >= 250:
                    started = True
                    silent = 0.0
                elif started:
                    silent += len(pcm) / sample_rate
                    if silent >= 1.1:
                        break
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

        if self._stop_event.is_set() or not frames:
            wav_path.unlink(missing_ok=True)
            self._finish_turn()
            return
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(b"".join(frames))
        self.call_from_thread(setattr, self, "orb_state", "thinking")
        self.call_from_thread(setattr, self, "audio_level", 0.0)
        try:
            transcript = self.stt.transcribe(wav_path, initial_prompt="Hey Bob.")
        except Exception:  # noqa: BLE001
            self._finish_turn()
            return
        finally:
            wav_path.unlink(missing_ok=True)
        if not transcript:
            self._finish_turn()
            return
        self.call_from_thread(self._append_msg, f"[bold]YOU ▸[/bold] {transcript}")
        self._process_prompt(transcript)

    def _finish_turn(self) -> None:
        self._busy = False
        self.call_from_thread(setattr, self, "audio_level", 0.0)
        self.call_from_thread(setattr, self, "orb_state", "idle")


def main() -> int:
    app = BobTUI()
    try:
        import multiprocessing.resource_tracker as rt
        rt.ensure_running()
        app.stt._load()  # Load before Textual redirects terminal fds
    except Exception:  # noqa: BLE001
        pass
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
