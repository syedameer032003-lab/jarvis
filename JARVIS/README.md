# PROJECT JARVIS

**Just A Rather Very Intelligent System** — a native Windows 11 personal AI desktop assistant built with Python 3.11/3.12 and PySide6.

## Highlights
- **Cinematic Native Desktop Interface**: Deep midnight-navy & electric-cyan PySide6 interface featuring an 8-state animated Intelligence Orb (`IDLE`, `LISTENING`, `PROCESSING`, `REASONING`, `SPEAKING`, `EXECUTING`, `APPROVAL`, `ERROR`), live transcription, system telemetry, and system tray operation.
- **Hybrid AI Intelligence**: Local-first routing via **Ollama** (automatic model discovery, streaming, idle model unloading for 16 GB RAM efficiency) paired with optional **Gemini** cloud escalation and strict privacy boundaries.
- **Interruptible Voice Engine**: Microphone discovery, streaming VAD, local `faster-whisper` (`int8` CPU) transcription, and buffered Piper / Kokoro / Windows SAPI5 speech synthesis with instant interruption.
- **Persistent SQLite Memory**: Searchable conversation history, confirmed vs. inferred memory separation, project scoping, JSON export, retention pruning, and atomic database backups in `%LOCALAPPDATA%\JARVIS\`.
- **Verified Desktop Control & Autonomous Agents**: Schema-validated tools, permission allowlists/denylists, approval dialogs, emergency stop, audit logs, and developer/GitHub/Android project inspection.
- **Standalone Windows Executable**: Package directly to `dist\JARVIS.exe` with `build.bat`.

## Quick Start on Windows 11
1. Ensure Python 3.11 or 3.12 is installed.
2. Run from source:
   ```bat
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   python main.py
   ```
3. Or build the standalone executable (`dist\JARVIS.exe`) in one step:
   ```bat
   build.bat
   ```

See `docs/WINDOWS_BUILD_GUIDE.md` and `ARCHITECTURE.md` for full details.
