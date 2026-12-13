"""Screenshot capture, active window identification, and native Windows 11 OCR."""
from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ScreenCaptureResult:
    file_path: Path
    width: int
    height: int
    png_bytes: bytes


def get_active_window_title() -> str:
    if sys.platform != "win32":
        return "Non-Windows Session"
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value.strip()
    except Exception:
        return ""


def capture_screenshot(output_dir: Path, monitor_index: int = 1) -> ScreenCaptureResult:
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    target = output_dir / f"screen_{stamp}.png"

    try:
        import mss  # type: ignore
        import mss.tools  # type: ignore

        with mss.mss() as sct:
            idx = monitor_index if monitor_index < len(sct.monitors) else 0
            shot = sct.grab(sct.monitors[idx])
            png_bytes = mss.tools.to_png(shot.rgb, shot.size)
            target.write_bytes(png_bytes)
            return ScreenCaptureResult(
                file_path=target,
                width=shot.width,
                height=shot.height,
                png_bytes=png_bytes,
            )
    except ImportError as exc:
        raise RuntimeError("mss package is required for screenshot capture.") from exc


def ocr_image(image_path: Path) -> dict[str, Any]:
    """Run native Windows 11 WinRT OCR on an image file without external installs."""
    resolved = image_path.resolve()
    if not resolved.exists() or not resolved.is_file():
        return {"verified": False, "error": f"Image file not found: {resolved}"}

    if sys.platform != "win32":
        return {
            "verified": False,
            "error": "Native Windows WinRT OCR requires Windows 11.",
            "path": str(resolved),
            "text": "",
        }

    safe_path = str(resolved).replace("'", "''")
    ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
}})[0]
function Await($WinRtTask, $ResultType) {{
    $netTask = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{safe_path}')) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {{ throw 'Windows OCR language pack is unavailable.' }}
$res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
Write-Output $res.Text
""".strip()

    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            return {
                "verified": False,
                "path": str(resolved),
                "error": proc.stderr.strip()[:400] or "Windows OCR failed.",
            }
        return {
            "verified": True,
            "path": str(resolved),
            "text": proc.stdout.strip()[:12000],
        }
    except Exception as exc:
        return {"verified": False, "path": str(resolved), "error": str(exc)}


def ocr_current_screen(output_dir: Path, monitor_index: int = 1) -> dict[str, Any]:
    shot = capture_screenshot(output_dir, monitor_index=monitor_index)
    ocr = ocr_image(shot.file_path)
    return {
        "verified": bool(ocr.get("verified")),
        "path": str(shot.file_path),
        "width": shot.width,
        "height": shot.height,
        "active_window": get_active_window_title(),
        "text": ocr.get("text", ""),
        "error": ocr.get("error", ""),
    }
