# PROJECT JARVIS — Architecture Specification

## 1. Design Principles
- **Local-First & Resource-Conscious**: Optimized for Windows 11 on Intel Core i5-13420H with 16 GB RAM. Local Ollama models are discovered dynamically and unloaded when idle (`keep_alive: 0`). Whisper runs in `int8` CPU mode (`4` threads).
- **Decoupled Event-Driven Runtime**: Background workers (AI streaming, microphone VAD, faster-whisper transcription, TTS playback, task orchestration, system telemetry) publish events onto `core.events.EventBus`. The PySide6 UI consumes them through `QtEventBridge` signals so the animation loop never blocks.
- **Strict Resource / User-Data Separation**: Bundled assets resolve via `sys._MEIPASS` (`core.paths.get_resource_path`). Persistent state lives in `%LOCALAPPDATA%\JARVIS\` (`config/`, `database/`, `conversations/`, `memory/`, `logs/`, `cache/`, `models/`, `backups/`, `workspace/`), surviving executable upgrades.

## 2. Module Responsibilities
| Package | Responsibility |
| :--- | :--- |
| `core/` | App paths, thread-safe `EventBus`, `OrbState`, secret-redacting logger, crash hook, `SingleInstanceGuard`, per-user `StartupManager`, and `JarvisController`. |
| `config/` | Validated `JarvisSettings` dataclasses and atomic JSON persistence (`settings.json`). |
| `intelligence/` | Provider-independent `AIProvider` protocol, `OllamaProvider` (auto-discovery, streaming, unloading), `GeminiProvider` (`google-genai` SDK), and `HybridRouter`. |
| `voice/` | Microphone discovery (`sounddevice`), `VoiceActivityDetector`, `SpeechRecognizer` (`faster-whisper`), and interruptible `SpeechSynthesizer` (Piper / Kokoro / Windows SAPI5). |
| `memory/` | SQLite WAL engine (`JarvisDatabase`), backup/restore, conversation history, search, retention pruning, audit log, and confirmed-vs-inferred memory separation (`MemoryManager`). |
| `security/` | OS keyring credential store (`CredentialStore`), command allowlists/denylists, workspace containment, approval callback, and emergency stop (`PermissionManager`). |
| `computer/` | Verified Windows 11 desktop tools (`DesktopToolSuite`: app launch/close, window enumeration, file search/read/create, clipboard, PowerShell 5.1). |
| `perception/` | Screenshot capture (`mss`) and active foreground window detection (`user32`). |
| `agents/` | `ToolRegistry` (schema validation, permissions, audit), `AgentOrchestrator` (bounded multi-step execution, retries, verification, cancellation), and `DeveloperIntelligenceSkill` (GitHub clone, framework detection, Gradle/Android/ADB inspection). |
| `knowledge/` | Local document & PDF extraction (`pypdf`), and untrusted web content retrieval with explicit provenance markers. |
| `automation/` | SQLite-backed background `AutomationScheduler`. |
| `integrations/` | Independent optional integration discovery (`browser`, `github`, `android_adb`, `email`, `calendar`). |
| `interface/` | PySide6 dark-navy/electric-cyan UI, `IntelligenceOrbWidget` (8 states), `JarvisMainWindow`, `SettingsDialog`, and `QSystemTrayIcon`. |
| `monitoring/` | Low-overhead CPU, RAM, disk, and battery sampling (`SystemMonitor`). |

## 3. Hybrid AI Routing Policy
1. **Privacy Gate**: Queries matching sensitive/private markers stay strictly on local Ollama when `allow_cloud_for_private` is `False`.
2. **Manual Mode**: Users may force `local` (Ollama) or `cloud` (Gemini) at any time from the header or Settings.
3. **Auto Mode**: Local-first by default (`OllamaProvider`). Escalates to `GeminiProvider` when configured and reachable for multimodal image inspection or high-complexity reasoning, with automatic fallback if Ollama is offline.

## 4. Security & Permission Model
- Never runs elevated as Administrator by default; per-user Windows login startup uses `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`.
- Every tool invocation passes through `ToolRegistry.validate_arguments` -> `PermissionManager.evaluate_tool` -> optional `QMessageBox` user approval -> execution -> post-condition verification -> SQLite `audit_logs`.
- Denylist blocks destructive patterns (`Invoke-Expression`, `format`, `diskpart`, `Start-Process -Verb RunAs`, system directory writes) regardless of prompt or external file contents.
