"""Hardware and process resource monitoring."""
from __future__ import annotations

import os
import shutil
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class SystemMetrics:
    cpu_percent: float
    ram_used_gb: float
    ram_total_gb: float
    ram_percent: float
    disk_free_gb: float
    battery_percent: float | None
    power_plugged: bool | None
    timestamp: float


class SystemMonitor:
    """Lightweight hardware telemetry reader tuned to minimize background CPU overhead."""

    def sample(self) -> SystemMetrics:
        now = time.time()
        try:
            import psutil  # type: ignore

            cpu = float(psutil.cpu_percent(interval=None))
            vm = psutil.virtual_memory()
            ram_used_gb = vm.used / (1024 ** 3)
            ram_total_gb = vm.total / (1024 ** 3)
            ram_pct = float(vm.percent)
            disk = shutil.disk_usage(os.path.expanduser("~"))
            disk_free_gb = disk.free / (1024 ** 3)
            bat = psutil.sensors_battery()
            return SystemMetrics(
                cpu_percent=round(cpu, 1),
                ram_used_gb=round(ram_used_gb, 2),
                ram_total_gb=round(ram_total_gb, 2),
                ram_percent=round(ram_pct, 1),
                disk_free_gb=round(disk_free_gb, 1),
                battery_percent=round(float(bat.percent), 1) if bat else None,
                power_plugged=bool(bat.power_plugged) if bat else None,
                timestamp=now,
            )
        except Exception:
            disk = shutil.disk_usage(os.path.expanduser("~"))
            return SystemMetrics(
                cpu_percent=0.0,
                ram_used_gb=0.0,
                ram_total_gb=16.0,
                ram_percent=0.0,
                disk_free_gb=round(disk.free / (1024 ** 3), 1),
                battery_percent=None,
                power_plugged=None,
                timestamp=now,
            )
