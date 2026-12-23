"""Jarvis-like TUI layout & orb-state demo (NOT connected to Bob yet).

Switch orb states with number keys:
  1 = idle   2 = listening   3 = thinking   4 = speaking   q = quit
"""

from __future__ import annotations

import datetime as dt
import math
import os
import sys

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.reactive import reactive
from textual.widgets import Input, Static

from bob.config import load_config
from bob.telemetry import TelemetryReader

TRUECOLOR = os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit")
CYAN = "#00e5ff" if TRUECOLOR else "bright_cyan"
CYAN_DIM = "#007c91" if TRUECOLOR else "cyan"
AMBER = "#ffb300" if TRUECOLOR else "bright_yellow"
MUTED = "#5f8a99" if TRUECOLOR else "bright_black"
TEXT_MAIN = "#d8f6ff" if TRUECOLOR else "white"

BRAILLE_BARS = "▁▂▃▄▅▆▇█"
SPINNER_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]


def _make_bar(pct: float | None, width: int = 12, color: str = CYAN) -> Text:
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


def _render_orb(state: str, tick: int) -> Text:
    """Render a compact Unicode/braille orb or waveform distinct for each state."""
    t = Text()
    phase = tick * 0.35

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
        t.append("      IDLE · STANDBY", style=MUTED)
        return t

    if state == "listening":
        cols = 19
        rows = 5
        levels = []
        for c in range(cols):
            dist = abs(c - cols // 2) / (cols // 2)
            env = max(0.15, 1.0 - dist * 0.85)
            lvl = env * (0.45 + 0.55 * abs(math.sin(phase * 1.15 + c * 0.55)))
            levels.append(int(lvl * rows))
        for r in range(rows, 0, -1):
            row_chars = []
            for lv in levels:
                if lv >= r:
                    row_chars.append("⣿")
                elif lv == r - 1:
                    row_chars.append("⣤")
                else:
                    row_chars.append(" ")
            style = AMBER if r == rows else CYAN
            t.append(" " + "".join(row_chars) + "\n", style=style)
        t.append("   LISTENING · DEMO LVL", style=CYAN)
        return t

    if state == "thinking":
        spinner = SPINNER_FRAMES[tick % len(SPINNER_FRAMES)]
        ring_chars = list("⣿⣿⣿⣿⣿⣿")
        idx = tick % len(ring_chars)
        lines = [
            "     ⣀⣤⣶⣿⣶⣤⣀     ",
            f"   ⣴⡿⠋ {spinner}   ⠋⢿⣦   ",
            "  ⣿   ⢀⣀⣿⣀⡀   ⣿  ",
            f"   ⠻⣧⡀   {spinner} ⣠⣼⠟   ",
            "     ⠉⠛⠿⣿⠿⠛⠉     ",
        ]
        for i, line in enumerate(lines):
            style = AMBER if (i + idx) % 2 == 0 else CYAN_DIM
            t.append(line + "\n", style=style)
        t.append("     THINKING · CORE", style=AMBER)
        return t

    # speaking
    cols = 19
    rows = 5
    for r in range(rows, 0, -1):
        row_str = " "
        for c in range(cols):
            wave = abs(math.sin(phase * 1.6 + c * 0.7)) * 0.75 + abs(math.cos(phase * 0.9 - c * 0.4)) * 0.25
            h = wave * rows
            if h >= r:
                row_str += "█" if r == rows else "▓"
            elif h >= r - 0.5:
                row_str += "▄"
            else:
                row_str += " "
        style = AMBER if r >= rows - 1 else CYAN
        t.append(row_str + "\n", style=style)
    t.append("   SPEAKING · DEMO LVL", style=AMBER)
    return t


class BobHeader(Static):
    def render(self) -> Text:
        app: BobTUIDemo = self.app  # type: ignore[assignment]
        now = dt.datetime.now().strftime("%H:%M:%S")
        t = Text()
        t.append(" ◉ BOB ", style=f"bold {CYAN}")
        t.append("│ ", style=MUTED)
        t.append(f"{app.model_name} ", style=TEXT_MAIN)
        t.append("│ ", style=MUTED)
        t.append("OFFLINE ", style=AMBER)
        t.append("(demo) ", style=MUTED)
        t.append("│ ", style=MUTED)
        t.append(now, style=CYAN)
        return t


class OrbWidget(Static):
    def render(self) -> Text:
        app: BobTUIDemo = self.app  # type: ignore[assignment]
        return _render_orb(app.orb_state, app.tick)


class SidePanel(Static):
    def render(self) -> Text:
        app: BobTUIDemo = self.app  # type: ignore[assignment]
        s = app.telemetry_data
        t = Text()
        t.append("TELEMETRY\n", style=f"bold {CYAN}")
        t.append("─" * 19 + "\n", style=MUTED)
        t.append("CPU  ", style=MUTED)
        t.append(_make_bar(s.cpu_percent, width=9))
        t.append("\nRAM  ", style=MUTED)
        t.append(_make_bar(s.ram_percent, width=9))
        t.append(f"\n     {s.ram_used_gb:.1f}/{s.ram_total_gb:.1f}G\n", style=MUTED)
        t.append("GPU  ", style=MUTED)
        t.append(_make_bar(s.gpu_percent, width=9))
        if s.gpu_percent is None:
            t.append(f"\n     {s.gpu_label}\n", style=MUTED)
        else:
            t.append("\n")
        t.append("DSK  ", style=MUTED)
        t.append(_make_bar(s.disk_percent, width=9))
        t.append(f"\n     {s.disk_used_gb:.0f}/{s.disk_total_gb:.0f}G\n", style=MUTED)
        t.append("BAT  ", style=MUTED)
        t.append(_make_bar(s.battery_percent, width=9))
        if s.battery_status != "N/A":
            t.append(f"\n     {s.battery_status}", style=MUTED)
        return t


class BobTUIDemo(App[None]):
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
    #body {
        height: 1fr;
    }
    #side {
        width: 22;
        padding: 1 1;
        border-right: solid #007c91;
    }
    #side.hidden {
        display: none;
    }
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
        height: 4;
        border-top: solid #007c91;
        background: #061326;
        padding: 0 1;
    }
    #demo-input {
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
        Binding("1", "set_state('idle')", "Idle", show=False),
        Binding("2", "set_state('listening')", "Listening", show=False),
        Binding("3", "set_state('thinking')", "Thinking", show=False),
        Binding("4", "set_state('speaking')", "Speaking", show=False),
        Binding("q", "quit", "Quit", show=False),
    ]

    orb_state = reactive("idle")
    tick = reactive(0)

    def __init__(self) -> None:
        super().__init__()
        cfg = load_config()
        self.model_name = cfg.llm.model
        self._reader = TelemetryReader()
        self.telemetry_data = self._reader.read(min_interval=0.0)

    def compose(self) -> ComposeResult:
        yield BobHeader(id="header")
        with Horizontal(id="body"):
            yield SidePanel(id="side")
            with Vertical(id="main"):
                yield OrbWidget(id="orb-box")
                with VerticalScroll(id="chat-scroll"):
                    yield Static(
                        f"[{CYAN}]BOB ▸[/{CYAN}] Layout demo online. Press [bold]1[/bold] idle · "
                        f"[bold]2[/bold] listening · [bold]3[/bold] thinking · [bold]4[/bold] speaking.\n\n"
                        f"[{MUTED}]YOU ▸[/{MUTED}] What is my system status?\n"
                        f"[{CYAN}]BOB ▸[/{CYAN}] Side panel shows live CPU, RAM, disk, and battery from this machine.\n\n"
                        f"[{MUTED}]Note: Audio orb levels for states 2 & 4 are simulated in this demo. "
                        f"Not connected to Bob yet.[/{MUTED}]",
                        id="chat-log",
                    )
        with Vertical(id="footer-bar"):
            yield Input(placeholder="Input disabled in layout demo (press 1-4 to switch orb, q to quit)", disabled=True, id="demo-input")
            yield Static(
                f"[{CYAN}]1-4[/{CYAN}] state  │  "
                f"[{MUTED}]t talk (off)[/{MUTED}]  │  "
                f"[{MUTED}]m mute (off)[/{MUTED}]  │  "
                f"[{MUTED}]s stop (off)[/{MUTED}]  │  "
                f"[{MUTED}]c clear (off)[/{MUTED}]  │  "
                f"[{CYAN}]q[/{CYAN}] quit",
                id="hints",
            )

    def on_mount(self) -> None:
        self._update_layout()
        # Low CPU refresh: ~5 FPS for orb, 1 Hz for clock & telemetry
        self.set_interval(0.2, self._on_orb_tick)
        self.set_interval(1.0, self._refresh_telemetry)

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

    def action_set_state(self, state: str) -> None:
        self.orb_state = state
        self.query_one("#orb-box", OrbWidget).refresh()


def main() -> int:
    BobTUIDemo().run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
