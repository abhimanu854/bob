"""Real, low-overhead system telemetry readers (pure Python stdlib + Linux /proc & /sys)."""

from __future__ import annotations

import shutil
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SystemTelemetry:
    cpu_percent: float | None
    ram_percent: float
    ram_used_gb: float
    ram_total_gb: float
    gpu_label: str
    gpu_percent: float | None
    disk_percent: float
    disk_used_gb: float
    disk_total_gb: float
    battery_percent: float | None
    battery_status: str


class TelemetryReader:
    """Reads real CPU, RAM, GPU, disk, and battery metrics."""

    def __init__(self) -> None:
        self._prev_cpu: tuple[int, int] | None = None
        self._last_read: float = 0.0
        self._cached: SystemTelemetry | None = None

    def _read_cpu_percent(self) -> float | None:
        try:
            line = Path("/proc/stat").read_text(encoding="utf-8").splitlines()[0]
            parts = [int(x) for x in line.split()[1:]]
            idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
            total = sum(parts)
        except (OSError, ValueError, IndexError):
            return None

        if self._prev_cpu is None:
            self._prev_cpu = (idle, total)
            return None

        prev_idle, prev_total = self._prev_cpu
        self._prev_cpu = (idle, total)
        d_total = total - prev_total
        d_idle = idle - prev_idle
        if d_total <= 0:
            return None
        return max(0.0, min(100.0, (1.0 - d_idle / d_total) * 100.0))

    def _read_ram(self) -> tuple[float, float, float]:
        meminfo: dict[str, int] = {}
        try:
            for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                parts = line.split()
                if len(parts) >= 2:
                    meminfo[parts[0].rstrip(":")] = int(parts[1])
        except OSError:
            return 0.0, 0.0, 0.0
        total_gb = meminfo.get("MemTotal", 0) / (1024 * 1024)
        avail_gb = meminfo.get("MemAvailable", 0) / (1024 * 1024)
        used_gb = max(0.0, total_gb - avail_gb)
        pct = (used_gb / total_gb * 100.0) if total_gb > 0 else 0.0
        return pct, used_gb, total_gb

    def _read_gpu(self) -> tuple[str, float | None]:
        # Integrated Intel iGPU usually does not expose utilization without root/intel_gpu_top
        for card in sorted(Path("/sys/class/drm").glob("card[0-9]/device/gpu_busy_percent")):
            try:
                pct = float(card.read_text(encoding="utf-8").strip())
                return "iGPU", max(0.0, min(100.0, pct))
            except (OSError, ValueError):
                continue
        return "UHD G4 (N/A)", None

    def _read_disk(self) -> tuple[float, float, float]:
        usage = shutil.disk_usage("/")
        total_gb = usage.total / (1024**3)
        used_gb = usage.used / (1024**3)
        pct = (used_gb / total_gb * 100.0) if total_gb > 0 else 0.0
        return pct, used_gb, total_gb

    def _read_battery(self) -> tuple[float | None, str]:
        power_dir = Path("/sys/class/power_supply")
        if not power_dir.is_dir():
            return None, "N/A"
        for entry in sorted(power_dir.iterdir()):
            if entry.name.startswith("BAT"):
                cap_file = entry / "capacity"
                status_file = entry / "status"
                if cap_file.is_file():
                    try:
                        cap = float(cap_file.read_text(encoding="utf-8").strip())
                        status = status_file.read_text(encoding="utf-8").strip() if status_file.is_file() else ""
                        return cap, status
                    except (OSError, ValueError):
                        continue
        return None, "N/A"

    def read(self, min_interval: float = 1.0) -> SystemTelemetry:
        now = time.monotonic()
        if self._cached is not None and (now - self._last_read) < min_interval:
            return self._cached
        cpu_pct = self._read_cpu_percent()
        ram_pct, ram_used, ram_total = self._read_ram()
        gpu_label, gpu_pct = self._read_gpu()
        disk_pct, disk_used, disk_total = self._read_disk()
        bat_pct, bat_status = self._read_battery()
        self._cached = SystemTelemetry(
            cpu_percent=cpu_pct,
            ram_percent=ram_pct,
            ram_used_gb=ram_used,
            ram_total_gb=ram_total,
            gpu_label=gpu_label,
            gpu_percent=gpu_pct,
            disk_percent=disk_pct,
            disk_used_gb=disk_used,
            disk_total_gb=disk_total,
            battery_percent=bat_pct,
            battery_status=bat_status,
        )
        self._last_read = now
        return self._cached
