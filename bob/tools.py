"""Phase 5: Allow-listed local tools (time, system stats, opening apps, timers).

Safety:
- Never executes arbitrary shell commands from user or model output.
- Apps can only be launched from the fixed ALLOWED_APPS dictionary.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

# Fixed allow-list: friendly name -> candidate executable names
ALLOWED_APPS: dict[str, tuple[str, ...]] = {
    "terminal": ("xfce4-terminal", "gnome-terminal", "xterm"),
    "browser": ("google-chrome", "chromium", "firefox"),
    "files": ("thunar", "nautilus", "pcmanfm"),
    "editor": ("mousepad", "gedit", "nano"),
    "calculator": ("galculator", "gnome-calculator"),
}

_ACTIVE_TIMERS: list[threading.Timer] = []


def get_time() -> str:
    """Return the current local date and time."""
    now = dt.datetime.now()
    return now.strftime("It's %I:%M %p on %A, %B %d, %Y.")


def get_relative_date(offset_days: int, label: str) -> str:
    """Return yesterday's, today's, or tomorrow's exact local date."""
    target = dt.datetime.now() + dt.timedelta(days=offset_days)
    return target.strftime(f"{label} is %A, %B %d, %Y.")


def _read_ram_summary() -> str:
    meminfo: dict[str, int] = {}
    for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 2:
            meminfo[parts[0].rstrip(":")] = int(parts[1])  # KiB
    total_gb = meminfo.get("MemTotal", 0) / (1024 * 1024)
    avail_gb = meminfo.get("MemAvailable", 0) / (1024 * 1024)
    used_gb = max(0.0, total_gb - avail_gb)
    return f"RAM: {used_gb:.2f} / {total_gb:.2f} GiB used ({avail_gb:.2f} GiB available)"


def _read_battery_summary() -> str:
    power_dir = Path("/sys/class/power_supply")
    if not power_dir.is_dir():
        return "Battery: not detected"
    for entry in sorted(power_dir.iterdir()):
        if entry.name.startswith("BAT"):
            cap_file = entry / "capacity"
            status_file = entry / "status"
            if cap_file.is_file():
                cap = cap_file.read_text(encoding="utf-8").strip()
                status = status_file.read_text(encoding="utf-8").strip() if status_file.is_file() else "unknown"
                return f"Battery: {cap}% ({status})"
    return "Battery: not detected"


def get_system_stats() -> str:
    """Read live CPU load, RAM, disk, and battery directly from the OS."""
    load1, load5, load15 = os.getloadavg()
    cpus = os.cpu_count() or 1
    cpu_line = f"CPU load: {load1:.2f} / {load5:.2f} / {load15:.2f} ({cpus} threads)"

    ram_line = _read_ram_summary()

    usage = shutil.disk_usage("/")
    total_gb = usage.total / (1024**3)
    free_gb = usage.free / (1024**3)
    used_gb = usage.used / (1024**3)
    disk_line = f"Disk (/): {used_gb:.1f} / {total_gb:.1f} GiB used ({free_gb:.1f} GiB free)"

    bat_line = _read_battery_summary()
    return "\n".join((cpu_line, ram_line, disk_line, bat_line))


def open_app(app_key: str) -> str:
    """Launch an app strictly from ALLOWED_APPS without shell=True."""
    key = app_key.strip().lower()
    candidates = ALLOWED_APPS.get(key)
    if not candidates:
        allowed = ", ".join(sorted(ALLOWED_APPS))
        return f"I can only open these allow-listed apps: {allowed}."
    for exe in candidates:
        path = shutil.which(exe)
        if path:
            subprocess.Popen(
                [path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return f"Opening {key} ({exe})."
    return f"None of the candidates for '{key}' ({', '.join(candidates)}) are installed."


def set_timer(seconds: int, label: str = "timer") -> str:
    """Start a background timer that notifies in the terminal when finished."""
    if seconds <= 0 or seconds > 86400:
        return "Timer duration must be between 1 second and 24 hours."

    def _fire() -> None:
        print(f"\n[Bob Timer] Time's up: {label} ({seconds}s)!\a", flush=True)

    timer = threading.Timer(seconds, _fire)
    timer.daemon = True
    timer.start()
    _ACTIVE_TIMERS.append(timer)
    return f"Timer set for {seconds} seconds ({label})."


def maybe_run_tool(user_text: str) -> str | None:
    """Match direct tool requests deterministically so Bob never guesses system facts."""
    text = user_text.strip().lower()
    if not text:
        return None

    # Time / date (including yesterday / today / tomorrow)
    if re.search(r"\btomorrow\b", text) and re.search(r"\b(date|day|what)\b", text):
        return get_relative_date(1, "Tomorrow")
    if re.search(r"\byesterday\b", text) and re.search(r"\b(date|day|what)\b", text):
        return get_relative_date(-1, "Yesterday")
    if re.search(r"\b(what(?:'s| is|'s the| is the) time|where(?:'s| is) the time|current time|time now|time is it|date today|what day is it|today's date|what's the date|what is the date)\b", text):
        return get_time()

    # System stats
    if re.search(r"\b(system stats|cpu|ram|memory usage|disk space|free disk|battery)\b", text):
        return get_system_stats()

    # Open allow-listed app
    m_open = re.search(r"\bopen\s+([a-z0-9_-]+)\b", text)
    if m_open:
        return open_app(m_open.group(1))

    # Timer (e.g., "set timer 10 seconds", "timer for 2 minutes")
    m_timer = re.search(r"\btimer\b.*?(\d+)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes)\b", text)
    if m_timer:
        amount = int(m_timer.group(1))
        unit = m_timer.group(2)
        seconds = amount * 60 if unit.startswith("m") else amount
        return set_timer(seconds)

    return None
