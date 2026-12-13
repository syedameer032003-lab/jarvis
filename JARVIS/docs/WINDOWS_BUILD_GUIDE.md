# Windows 11 Build & Packaging Guide

## Target Hardware & Software
- Windows 11 (64-bit)
- Python 3.11 or 3.12 (`python.org` installer with `py` launcher or `python` on `PATH`)
- Optional local AI: [Ollama](https://ollama.com) installed and running (`http://127.0.0.1:11434`)
- Optional cloud AI: Gemini API key (entered securely inside JARVIS Settings -> Hybrid AI)

## One-Click Build (`JARVIS\dist\JARVIS.exe`)
1. Extract `JARVIS.zip` to a local folder (e.g. `C:\Users\<You>\Projects\JARVIS`).
2. Open the `JARVIS` folder and run:
   ```bat
   build.bat
   ```
   Or from PowerShell 5.1:
   ```powershell
   .\build.ps1
   ```
3. `build.ps1` automatically:
   - Detects Python 3.11 / 3.12
   - Creates `.venv` and installs `requirements.txt`
   - Generates `assets\jarvis.ico` if absent
   - Runs the full `pytest` suite
   - Packages `dist\JARVIS.exe` using `packaging\JARVIS.spec`
   - Runs `dist\JARVIS.exe --check-env` in an isolated temporary directory to verify the executable starts cleanly
   - Writes full logs to `logs\build.log`

## Optional Packaging Modes
- **One-file (default)**: `.\build.ps1 -Mode onefile` -> produces `dist\JARVIS.exe`
- **One-directory (faster cold start)**: `.\build.ps1 -Mode onedir` -> produces `dist\JARVIS\JARVIS.exe`
- **Clean rebuild**: `.\build.ps1 -Clean`

## Persistent Data Location
All configuration, SQLite databases, memory, backups, downloaded Whisper/Piper models, and logs are stored outside the executable in:
```text
%LOCALAPPDATA%\JARVIS\
```
Upgrading or replacing `JARVIS.exe` preserves all user data.
