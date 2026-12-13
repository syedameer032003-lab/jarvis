# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for Project JARVIS (Windows 11 standalone executable).

Supports:
  - onefile (default): produces dist\\JARVIS.exe
  - onedir (when JARVIS_BUILD_MODE=onedir): produces dist\\JARVIS\\JARVIS.exe
"""

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

PROJECT_ROOT = Path(SPECPATH).resolve().parent
BUILD_MODE = os.environ.get("JARVIS_BUILD_MODE", "onefile").strip().lower()
ICON_PATH = PROJECT_ROOT / "assets" / "jarvis.ico"

datas = [
    (str(PROJECT_ROOT / "assets"), "assets"),
    (str(PROJECT_ROOT / ".env.example"), "."),
]

# Include faster-whisper / certifi data files if installed
for pkg in ("certifi", "faster_whisper"):
    try:
        datas += collect_data_files(pkg)
    except Exception:
        pass

hiddenimports = [
    "pyttsx3.drivers",
    "pyttsx3.drivers.sapi5",
    "win32com",
    "win32com.client",
    "pythoncom",
    "pywintypes",
    "comtypes",
    "numpy",
    "keyring.backends",
    "keyring.backends.Windows",
    "win32ctypes",
    "win32ctypes.pywin32",
    "win32timezone",
    "sqlite3",
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
]

for pkg in ("google.genai", "pydantic", "keyring"):
    try:
        hiddenimports += collect_submodules(pkg)
    except Exception:
        pass

excludes = [
    "tkinter",
    "matplotlib",
    "scipy",
    "IPython",
    "jupyter",
    "notebook",
    "pytest",
    "torch",
    "torchaudio",
    "torchvision",
]

a = Analysis(
    [str(PROJECT_ROOT / "main.py")],
    pathex=[str(PROJECT_ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

if BUILD_MODE == "onedir":
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="JARVIS",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
        icon=str(ICON_PATH) if ICON_PATH.exists() else None,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name="JARVIS",
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name="JARVIS",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=False,
        disable_windowed_traceback=False,
        icon=str(ICON_PATH) if ICON_PATH.exists() else None,
    )
