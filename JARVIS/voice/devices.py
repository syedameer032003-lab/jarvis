"""Microphone discovery, device selection, and Windows 11 privacy permission checks."""
from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass

logger = logging.getLogger("jarvis.voice.devices")


@dataclass(frozen=True)
class AudioDeviceInfo:
    index: int
    name: str
    channels: int
    sample_rate: float
    is_default: bool = False


def check_windows_mic_permission() -> tuple[str, str]:
    """Inspect Windows 11 CapabilityAccessManager registry for desktop microphone access.

    Returns (status, detail) where status is 'allowed', 'denied', or 'unknown'.
    """
    if sys.platform != "win32":
        return "allowed", "Non-Windows platform"

    try:
        import winreg

        paths_to_check = [
            r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone",
            r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone\NonPackaged",
        ]
        for reg_path in paths_to_check:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path, 0, winreg.KEY_READ) as key:
                    val, _ = winreg.QueryValueEx(key, "Value")
                    if str(val).strip().lower() == "deny":
                        return (
                            "denied",
                            "Windows Privacy settings currently block desktop apps from accessing the microphone.",
                        )
            except FileNotFoundError:
                continue
            except OSError:
                continue

        # Also check per-executable NonPackaged override if present
        non_pkg = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone\NonPackaged"
        exe_name = os.path.basename(sys.executable).lower()
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, non_pkg, 0, winreg.KEY_READ) as parent:
                sub_count, _, _ = winreg.QueryInfoKey(parent)
                for i in range(sub_count):
                    sub_name = winreg.EnumKey(parent, i)
                    if exe_name in sub_name.lower() or "jarvis" in sub_name.lower():
                        with winreg.OpenKey(parent, sub_name, 0, winreg.KEY_READ) as sub:
                            val, _ = winreg.QueryValueEx(sub, "Value")
                            if str(val).strip().lower() == "deny":
                                return (
                                    "denied",
                                    "Windows Privacy explicitly denied microphone access for this executable.",
                                )
        except OSError:
            pass
        return "allowed", "Windows desktop microphone access is permitted."
    except Exception as exc:
        logger.debug("Mic permission registry check skipped: %s", exc)
        return "unknown", "Could not verify Windows microphone privacy registry key."


def open_windows_mic_settings() -> bool:
    """Open Windows 11 Settings -> Privacy & security -> Microphone."""
    if sys.platform != "win32":
        return False
    try:
        os.startfile("ms-settings:privacy-microphone")  # type: ignore[attr-defined]
        return True
    except Exception as exc:
        logger.warning("Could not open Windows Microphone Settings: %s", exc)
        return False


def discover_input_devices() -> list[AudioDeviceInfo]:
    """Return available audio input devices without raising if audio backend is missing."""
    try:
        import sounddevice as sd  # type: ignore

        default_in = None
        try:
            default_pair = sd.default.device
            if isinstance(default_pair, (list, tuple)) and len(default_pair) >= 1:
                default_in = int(default_pair[0])
        except Exception:
            default_in = None

        hostapis = []
        try:
            hostapis = list(sd.query_hostapis())
        except Exception:
            hostapis = []

        devices: list[AudioDeviceInfo] = []
        seen_names: set[str] = set()
        raw_devices = list(enumerate(sd.query_devices()))

        # Put system default first, then prefer WASAPI/DirectSound/MME and deduplicate by name
        def _rank(entry: tuple[int, dict]) -> tuple[int, int]:
            idx, dev = entry
            if idx == default_in:
                return (0, idx)
            api_idx = int(dev.get("hostapi", 0))
            api_name = ""
            if 0 <= api_idx < len(hostapis):
                api_name = str(hostapis[api_idx].get("name", "")).lower()
            if "wasapi" in api_name:
                return (1, idx)
            if "directsound" in api_name:
                return (2, idx)
            if "mme" in api_name:
                return (3, idx)
            return (4, idx)

        for idx, dev in sorted(raw_devices, key=_rank):
            max_in = int(dev.get("max_input_channels", 0))
            if max_in <= 0:
                continue
            name = str(dev.get("name", f"Microphone {idx}")).strip()
            norm = name.lower()
            if norm in seen_names:
                continue
            seen_names.add(norm)
            devices.append(
                AudioDeviceInfo(
                    index=idx,
                    name=name,
                    channels=max_in,
                    sample_rate=float(dev.get("default_samplerate", 16000.0)),
                    is_default=(idx == default_in),
                )
            )
        return devices
    except Exception as exc:
        logger.debug("Audio input device discovery unavailable: %s", exc)
        return []


def resolve_input_device_index(configured: str) -> int | None:
    """Resolve configured device name or index into a sounddevice input index (None = system default)."""
    if not configured or configured.lower() == "default":
        return None
    devices = discover_input_devices()
    for dev in devices:
        if dev.name == configured or str(dev.index) == configured:
            return dev.index
    return None


def test_microphone_input(configured: str = "default", duration_sec: float = 0.6) -> tuple[bool, float, str]:
    """Probe the selected microphone briefly and return (ok, peak_rms, message)."""
    perm_status, perm_detail = check_windows_mic_permission()
    if perm_status == "denied":
        return False, 0.0, perm_detail

    try:
        import sounddevice as sd  # type: ignore
    except ImportError:
        return False, 0.0, "sounddevice package is not installed."

    devices = discover_input_devices()
    if not devices:
        return False, 0.0, "No active microphone devices found. Connect a mic or check Windows Sound settings."

    dev_idx = resolve_input_device_index(configured)
    rates = [16000, 48000, 44100]
    chosen_rate = 16000
    for r in rates:
        try:
            sd.check_input_settings(device=dev_idx, samplerate=r, channels=1, dtype="int16")
            chosen_rate = r
            break
        except Exception:
            continue

    import math
    import struct

    frames_needed = max(1, int(chosen_rate * duration_sec))
    try:
        rec = sd.rec(
            frames_needed,
            samplerate=chosen_rate,
            channels=1,
            dtype="int16",
            device=dev_idx,
            blocking=True,
        )
        raw = rec.tobytes()
        count = len(raw) // 2
        if count == 0:
            return False, 0.0, "Microphone returned no audio frames."
        samples = struct.unpack(f"<{count}h", raw[: count * 2])
        peak = max(abs(s) for s in samples) / 32768.0
        rms = math.sqrt(sum((s / 32768.0) ** 2 for s in samples) / count)
        if peak == 0.0:
            return (
                True,
                0.0,
                f"Microphone opened at {chosen_rate} Hz, but input is 0% (check physical mute or Windows Mic Privacy).",
            )
        return True, rms, f"Microphone verified at {chosen_rate} Hz (signal peak {peak * 100:.0f}%)."
    except Exception as exc:
        return False, 0.0, f"Could not open microphone: {exc}"
