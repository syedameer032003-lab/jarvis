"""Central JARVIS runtime controller coordinating intelligence, voice, memory, tools, and security."""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from copy import deepcopy
from pathlib import Path
from typing import Any, Callable

from agents.developer_skill import DeveloperIntelligenceSkill
from agents.orchestrator import AgentOrchestrator, PlannedStep
from agents.tooling import ToolDefinition, ToolRegistry
from automation.scheduler import AutomationScheduler
from computer.windows_tools import DesktopToolSuite
from config.settings import JarvisSettings, SettingsManager
from core.events import EventBus, OrbState
from core.paths import AppPaths
from core.startup import StartupManager
from integrations.registry import IntegrationRegistry
from intelligence.base import ChatMessage
from intelligence.gemini_provider import GeminiProvider, SECRET_KEY_NAME
from intelligence.ollama_provider import OllamaProvider
from intelligence.router import HybridRouter
from knowledge.research import fetch_webpage_summary, read_document
from memory.database import JarvisDatabase
from memory.manager import MemoryCategory, MemoryManager
from monitoring.system_monitor import SystemMonitor
from perception.screen import capture_screenshot, get_active_window_title
from security.credentials import CredentialStore
from security.permissions import PermissionLevel, PermissionManager
from voice.pipeline import VoicePipeline
from voice.stt import SpeechRecognizer
from voice.tts import SpeechSynthesizer

logger = logging.getLogger("jarvis.assistant")

MAX_TOOL_ROUNDS = 4

SYSTEM_PROMPT = """You are JARVIS (Just A Rather Very Intelligent System), a calm, articulate, autonomous personal desktop assistant running natively on Windows 11.
Be concise, composed, accurate, and practical.
Distinguish clearly between verified observations, reasonable inferences, and uncertain points.
Never claim an action succeeded unless it has been executed and verified.

To perform real desktop, system, file, web, media, timer, or memory operations, emit one or more tool calls on separate lines in this exact format:
[[TOOL:tool_id|{"arg":"value"}]]
You can chain tool calls across turns — after each tool runs, you will receive its [VERIFIED TOOL RESULTS] and can either run a follow-up tool or give the user a concise verified answer.

Available tools:
- open_application: {"app_name": "<name or alias like notepad, chrome, vscode, calculator, explorer, terminal, settings, spotify, teams>"}
- close_application: {"process_name": "<process name>"}
- open_folder: {"folder": "<workspace|downloads|documents|desktop|pictures|music|videos|path>"}
- list_windows: {}
- focus_window: {"title_query": "<window title>", "action": "focus|minimize|maximize|restore|minimize_all"}
- search_files: {"query": "<filename substring or empty>", "directory": "<optional shortcut or path>"}
- read_file: {"path": "<file path>"}
- create_file: {"path": "<file path>", "content": "<text>", "overwrite": false}
- create_directory: {"path": "<folder path>"}
- move_or_rename: {"path": "<source path>", "destination": "<new path>"}
- delete_file: {"path": "<file path>", "permanent": false}
- empty_recycle_bin: {}
- organize_files: {"directory": "<workspace|downloads|desktop|documents|path>"}
- take_screenshot: {}
- inspect_screen: {"include_ocr": true}
- ocr_screen: {}
- list_ui_elements: {"window_title": "", "limit": 40}
- click_ui_element: {"name_query": "<button/tab/link text>", "window_title": "", "control_type": ""}
- mouse_action: {"action": "click|double_click|right_click|move|scroll", "x": 100, "y": 100, "delta": -3}
- snap_window: {"title_query": "", "position": "left|right|top|bottom|top_left|top_right|bottom_left|bottom_right|center|maximize|minimize"}
- switch_virtual_desktop: {"action": "left|right|new|close"}
- toggle_system_setting: {"setting": "dark_mode|light_mode|power_plan|do_not_disturb|focus_assist|bluetooth|wifi|display|sound", "state": "toggle|balanced|high_performance|power_saver"}
- bluetooth_devices: {"action": "list|settings", "device_name": ""}
- hardware_vitals: {}
- open_url: {"url": "<https://...>"}
- web_search: {"query": "<search terms>"}
- fetch_webpage: {"url": "<https://...>"}
- control_volume: {"action": "up|down|mute|unmute|set", "level": 50}
- media_control: {"action": "play|pause|next|previous|stop"}
- set_brightness: {"level": 0..100}
- clipboard_get: {}
- clipboard_set: {"text": "<text>"}
- press_hotkey: {"keys": "<ctrl+c|win+d|alt+tab|...>"}
- type_text: {"text": "<text>", "press_enter": false}
- list_processes: {"limit": 12, "sort_by": "memory|cpu"}
- network_status: {}
- lock_screen: {}
- set_timer: {"seconds": 60, "message": "<reminder label>"}
- remember_fact: {"fact": "<important preference or fact>", "category": "long_term|preference"}
- recall_memory: {"query": "<search keywords>"}
- run_powershell: {"command": "<PowerShell command>"}
- clone_github_repo: {"repo_url": "<https://github.com/owner/repo>"}
Only emit [[TOOL:...]] when an actual operation or lookup is needed."""

_LEADING_FILLER_RE = re.compile(
    r"^(?:(?:hey|hi|ok|okay)\s+)?(?:jarvis[\s,]+)?(?:please\s+|kindly\s+)?"
    r"(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?",
    re.I,
)
_TRAILING_FILLER_RE = re.compile(r"\s+(?:please|for me|right now|now)$", re.I)

_VOICE_STOP_LISTENING_RE = re.compile(
    r"^(?:hey\s+|ok(?:ay)?\s+)?(?:jarvis[\s,]+)?(?:please\s+)?"
    r"(?:stop\s+listening|go\s+to\s+sleep|pause\s+listening|"
    r"turn\s+off\s+(?:the\s+)?(?:mic|microphone)|exit\s+voice\s+mode|"
    r"disable\s+voice(?:\s+mode)?|sleep(?:\s+now)?|that(?:'s|\s+is)\s+all)[\.\!\?]*$",
    re.I,
)
_VOICE_INTERRUPT_RE = re.compile(
    r"^(?:hey\s+|ok(?:ay)?\s+)?(?:jarvis[\s,]+)?(?:please\s+)?"
    r"(?:stop(?:\s+talking|\s+speaking)?|be\s+quiet|shut\s+up|cancel|never\s*mind|enough)[\.\!\?]*$",
    re.I,
)

_OPEN_FOLDER_RE = re.compile(
    r"^(?:open|show)\s+(?:my\s+|the\s+)?(workspace|downloads?|documents?|desktop|pictures|music|videos)(?:\s+folder)?$",
    re.I,
)
_ORGANIZE_FILES_RE = re.compile(
    r"^(?:organize|clean\s+up|sort)\s+(?:my\s+|the\s+)?(workspace|downloads?|documents?|desktop|pictures|music|videos)(?:\s+folder)?$",
    re.I,
)
_OPEN_APP_RE = re.compile(r"^(?:open|launch|start|run)\s+([a-zA-Z0-9 _\.:/-]{2,60})$", re.I)
_CLOSE_APP_RE = re.compile(r"^(?:close|quit|exit|kill)\s+([a-zA-Z0-9 _\.-]{2,40})$", re.I)
_FOCUS_WINDOW_RE = re.compile(
    r"^(?:(focus|switch\s+to|bring\s+up|minimize|maximize|restore)\s+)(?:window\s+)?(.+)$",
    re.I,
)
_SEARCH_FILES_RE = re.compile(r"^(?:search|find|list)\s+files?(?:\s+(?:for|named|matching)\s+(.+))?$", re.I)
_READ_FILE_RE = re.compile(r"^read\s+(?:the\s+)?file\s+(.+)$", re.I)
_CREATE_DIR_RE = re.compile(r"^(?:create|make)\s+(?:a\s+)?(?:folder|directory)\s+(?:called\s+|named\s+)?(.+)$", re.I)
_CREATE_FILE_RE = re.compile(
    r"^(?:create|make|write)\s+(?:a\s+)?file\s+(?:called\s+|named\s+)?([^\s]+)(?:\s+(?:with|containing)\s+(.+))?$",
    re.I,
)
_POWERSHELL_RE = re.compile(r"^(?:run\s+)?powershell\s+(.+)$", re.I)
_WEB_FETCH_RE = re.compile(r"^(?:fetch\s+url|summarize\s+url)\s+(https?://\S+)$", re.I)
_WEB_SEARCH_RE = re.compile(r"^(?:search\s+(?:the\s+)?(?:web|google|internet)\s+for|google)\s+(.+)$", re.I)
_OPEN_URL_RE = re.compile(r"^(?:open\s+(?:url|website)\s+)?(https?://\S+)$", re.I)
_VOLUME_SET_RE = re.compile(r"^(?:set\s+)?volume\s+(?:to\s+)?(\d{1,3})%?$", re.I)
_BRIGHTNESS_SET_RE = re.compile(r"^(?:set\s+)?brightness\s+(?:to\s+)?(\d{1,3})%?$", re.I)
_CLIPBOARD_SET_RE = re.compile(r"^copy\s+(.+?)(?:\s+to\s+(?:the\s+)?clipboard)?$", re.I)
_HOTKEY_RE = re.compile(r"^(?:press\s+(?:hotkey\s+)?|hotkey\s+)([a-z0-9\+\-\s]+)$", re.I)
_TYPE_TEXT_RE = re.compile(r"^type\s+(?:text\s+)?(.+)$", re.I)
_TIMER_RE = re.compile(
    r"^(?:set\s+(?:a\s+)?)?(?:timer|alarm)\s+(?:for\s+)?(\d+)\s*(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h)(?:\s+(?:for|named|called|to)\s+(.+))?$",
    re.I,
)
_REMIND_RE = re.compile(
    r"^remind\s+me\s+in\s+(\d+)\s*(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h)(?:\s+to\s+(.+))?$",
    re.I,
)
_REMEMBER_RE = re.compile(r"^(?:remember\s+(?:that\s+)?|save\s+memory\s+)(.+)$", re.I)
_RECALL_RE = re.compile(r"^(?:what\s+do\s+you\s+remember\s+about|recall(?:\s+memory)?(?:\s+for)?)\s+(.+)$", re.I)
_CLONE_REPO_RE = re.compile(r"(https://github\.com/[\w\.-]+/[\w\.-]+)", re.I)
_SNAP_WINDOW_RE = re.compile(
    r"^(?:snap|tile|dock|move)\s+(?:(?:the\s+|this\s+)?(?:active\s+)?window|(.+?))\s+(?:to\s+(?:the\s+)?)?"
    r"(left|right|top|bottom|top\s*left|top\s*right|bottom\s*left|bottom\s*right|center|maximize|minimize)$",
    re.I,
)
_CLICK_UI_RE = re.compile(r"^click\s+(?:on\s+)?(?:the\s+)?(.+?)(?:\s+button|\s+tab|\s+link|\s+menu)?$", re.I)
_VISUAL_SCREEN_QUERY_RE = re.compile(
    r"\b(?:what(?:'s| is)\s+on\s+(?:my\s+)?screen|look\s+at\s+(?:my\s+|the\s+)?screen|"
    r"see\s+(?:my\s+|the\s+)?screen|inspect\s+(?:my\s+|the\s+)?screen|"
    r"read\s+(?:my\s+|the\s+)?screen|analyze\s+(?:my\s+|the\s+)?screen|"
    r"what\s+am\s+i\s+looking\s+at|what(?:'s| is)\s+this\s+error|explain\s+this\s+screen)\b",
    re.I,
)
_TOOL_TAG_RE = re.compile(r"\[\[TOOL:([a-zA-Z0-9_]+)\|(\{.*?\})\]\]", re.S)


class JarvisController:
    """Top-level facade wiring all JARVIS subsystems together."""

    def __init__(self, paths: AppPaths, startup_manager: StartupManager | None = None) -> None:
        self.paths = paths
        self.bus = EventBus()
        self.settings_mgr = SettingsManager(paths)
        self.settings: JarvisSettings = self.settings_mgr.settings
        self.startup_manager = startup_manager or StartupManager()

        self.credentials = CredentialStore(paths)
        self.db = JarvisDatabase(paths)
        self.memory = MemoryManager(self.db)
        self.permissions = PermissionManager(
            settings=self.settings.security,
            workspace_root=paths.workspace,
        )

        self.ollama = OllamaProvider(
            base_url=self.settings.ai.ollama_url,
            default_model=self.settings.ai.ollama_model,
        )
        self.gemini = GeminiProvider(
            credentials=self.credentials,
            default_model=self.settings.ai.gemini_model,
        )
        self.router = HybridRouter(self.settings.ai, self.ollama, self.gemini)

        self.desktop_tools = DesktopToolSuite(paths)
        self.developer_skill = DeveloperIntelligenceSkill(paths)
        self.registry = ToolRegistry(self.permissions, self.memory)
        self._timers_lock = threading.Lock()
        self._timers: list[threading.Timer] = []
        self._register_default_tools()

        self.orchestrator = AgentOrchestrator(self.registry, self.memory, self.bus)
        self.monitor = SystemMonitor()
        self.scheduler = AutomationScheduler(self.db)
        self.integrations = IntegrationRegistry()

        self.recognizer = SpeechRecognizer(paths, model_size=self.settings.voice.whisper_model)
        self.synthesizer = SpeechSynthesizer(
            paths,
            engine_preference=self.settings.voice.tts_engine,
            voice_name=self.settings.voice.tts_voice,
            rate=self.settings.voice.speech_rate,
            on_speaking_changed=self._on_tts_speaking,
        )
        self.voice_pipeline = VoicePipeline(
            settings=self.settings.voice,
            bus=self.bus,
            recognizer=self.recognizer,
            synthesizer=self.synthesizer,
            on_transcript=self._handle_voice_transcript,
        )

        self._active_conversation_id: str = self._ensure_initial_conversation()
        self._generation_cancel = threading.Event()
        self._turn_running = threading.Event()
        self._approval_bridge: Callable[[str, str, dict], bool] | None = None

    def _ensure_initial_conversation(self) -> str:
        existing = self.memory.list_conversations(
            project=self.settings.memory.active_project, limit=1
        )
        if existing:
            return str(existing[0]["id"])
        return self.memory.create_conversation(
            title="New Session", project=self.settings.memory.active_project
        )

    def _register_default_tools(self) -> None:
        tools = [
            ToolDefinition(
                tool_id="open_application",
                description="Launch a desktop application on Windows 11.",
                input_schema={"required": ["app_name"], "properties": {"app_name": {"type": "string"}}},
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.open_application,
            ),
            ToolDefinition(
                tool_id="close_application",
                description="Close a running application by process name.",
                input_schema={"required": ["process_name"], "properties": {"process_name": {"type": "string"}}},
                permission_level=PermissionLevel.APPROVAL_REQUIRED,
                handler=self.desktop_tools.close_application,
            ),
            ToolDefinition(
                tool_id="open_folder",
                description="Open workspace or user folders (downloads, documents, desktop) in File Explorer.",
                input_schema={"required": [], "properties": {"folder": {"type": "string"}}},
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.open_folder,
            ),
            ToolDefinition(
                tool_id="list_windows",
                description="List visible desktop window titles and active foreground window.",
                input_schema={"required": [], "properties": {}},
                permission_level=PermissionLevel.READ_ONLY,
                handler=self.desktop_tools.list_windows,
            ),
            ToolDefinition(
                tool_id="focus_window",
                description="Focus, minimize, maximize, restore, or minimize_all desktop windows.",
                input_schema={
                    "required": ["title_query"],
                    "properties": {"title_query": {"type": "string"}, "action": {"type": "string"}},
                },
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.focus_window,
            ),
            ToolDefinition(
                tool_id="search_files",
                description="Search or list files in the workspace or specified directory.",
                input_schema={
                    "required": [],
                    "properties": {"query": {"type": "string"}, "directory": {"type": "string"}},
                },
                permission_level=PermissionLevel.READ_ONLY,
                handler=self.desktop_tools.search_files,
            ),
            ToolDefinition(
                tool_id="read_file",
                description="Read a permitted text file.",
                input_schema={"required": ["path"], "properties": {"path": {"type": "string"}}},
                permission_level=PermissionLevel.READ_ONLY,
                handler=self.desktop_tools.read_file,
            ),
            ToolDefinition(
                tool_id="create_file",
                description="Create a text file inside permitted workspace.",
                input_schema={
                    "required": ["path"],
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                        "overwrite": {"type": "boolean"},
                    },
                },
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.create_file,
            ),
            ToolDefinition(
                tool_id="create_directory",
                description="Create a folder inside permitted workspace.",
                input_schema={"required": ["path"], "properties": {"path": {"type": "string"}}},
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.create_directory,
            ),
            ToolDefinition(
                tool_id="move_or_rename",
                description="Move or rename a file.",
                input_schema={
                    "required": ["path", "destination"],
                    "properties": {"path": {"type": "string"}, "destination": {"type": "string"}},
                },
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.move_or_rename,
            ),
            ToolDefinition(
                tool_id="delete_file",
                description="Delete a file safely to Recycle Bin (or permanently with permanent=true).",
                input_schema={
                    "required": ["path"],
                    "properties": {"path": {"type": "string"}, "permanent": {"type": "boolean"}},
                },
                permission_level=PermissionLevel.STANDARD,
                handler=self._delete_file_tool,
            ),
            ToolDefinition(
                tool_id="empty_recycle_bin",
                description="Empty the Windows Recycle Bin (always requires approval).",
                input_schema={"required": [], "properties": {}},
                permission_level=PermissionLevel.APPROVAL_REQUIRED,
                handler=self.desktop_tools.empty_recycle_bin,
            ),
            ToolDefinition(
                tool_id="organize_files",
                description="Sort loose files in a folder into category subfolders.",
                input_schema={"required": [], "properties": {"directory": {"type": "string"}}},
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.organize_files,
            ),
            ToolDefinition(
                tool_id="take_screenshot",
                description="Capture a screenshot for visual inspection.",
                input_schema={"required": [], "properties": {}},
                permission_level=PermissionLevel.READ_ONLY,
                handler=self.desktop_tools.take_screenshot,
            ),
            ToolDefinition(
                tool_id="inspect_screen",
                description="Capture current screen metadata and optional Windows OCR text.",
                input_schema={"required": [], "properties": {"include_ocr": {"type": "boolean"}}},
                permission_level=PermissionLevel.READ_ONLY,
                handler=self.desktop_tools.inspect_screen,
            ),
            ToolDefinition(
                tool_id="ocr_screen",
                description="Extract visible text from the current Windows 11 screen using native WinRT OCR.",
                input_schema={"required": [], "properties": {}},
                permission_level=PermissionLevel.READ_ONLY,
                handler=self.desktop_tools.ocr_screen,
            ),
            ToolDefinition(
                tool_id="list_ui_elements",
                description="List clickable Windows UI Automation controls in the active or named window.",
                input_schema={
                    "required": [],
                    "properties": {"window_title": {"type": "string"}, "limit": {"type": "integer"}},
                },
                permission_level=PermissionLevel.READ_ONLY,
                handler=self.desktop_tools.list_ui_elements,
            ),
            ToolDefinition(
                tool_id="click_ui_element",
                description="Click or invoke a real Windows UI button, tab, link, or menu item by name.",
                input_schema={
                    "required": ["name_query"],
                    "properties": {
                        "name_query": {"type": "string"},
                        "window_title": {"type": "string"},
                        "control_type": {"type": "string"},
                    },
                },
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.click_ui_element,
            ),
            ToolDefinition(
                tool_id="mouse_action",
                description="Perform precision mouse click, double-click, right-click, move, or scroll.",
                input_schema={
                    "required": ["action"],
                    "properties": {
                        "action": {"type": "string"},
                        "x": {"type": "integer"},
                        "y": {"type": "integer"},
                        "button": {"type": "string"},
                        "delta": {"type": "integer"},
                    },
                },
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.mouse_action,
            ),
            ToolDefinition(
                tool_id="snap_window",
                description="Snap/tile the active or named window cleanly (left, right, center, maximize, etc.).",
                input_schema={
                    "required": ["position"],
                    "properties": {"title_query": {"type": "string"}, "position": {"type": "string"}},
                },
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.snap_window,
            ),
            ToolDefinition(
                tool_id="switch_virtual_desktop",
                description="Switch, create, or close Windows 11 Virtual Desktops (left, right, new, close).",
                input_schema={"required": ["action"], "properties": {"action": {"type": "string"}}},
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.switch_virtual_desktop,
            ),
            ToolDefinition(
                tool_id="toggle_system_setting",
                description="Toggle Windows 11 Dark Mode, Power Plan, Focus Assist, or quick system settings.",
                input_schema={
                    "required": ["setting"],
                    "properties": {"setting": {"type": "string"}, "state": {"type": "string"}},
                },
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.toggle_system_setting,
            ),
            ToolDefinition(
                tool_id="bluetooth_devices",
                description="Inspect paired Bluetooth devices or open Bluetooth settings.",
                input_schema={
                    "required": [],
                    "properties": {"action": {"type": "string"}, "device_name": {"type": "string"}},
                },
                permission_level=PermissionLevel.READ_ONLY,
                handler=self.desktop_tools.bluetooth_devices,
            ),
            ToolDefinition(
                tool_id="hardware_vitals",
                description="Inspect detailed PC CPU, RAM, battery, disk, active window, and top processes.",
                input_schema={"required": [], "properties": {}},
                permission_level=PermissionLevel.READ_ONLY,
                handler=self.desktop_tools.hardware_vitals,
            ),
            ToolDefinition(
                tool_id="open_url",
                description="Open an HTTP/HTTPS URL in the default browser.",
                input_schema={"required": ["url"], "properties": {"url": {"type": "string"}}},
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.open_url,
            ),
            ToolDefinition(
                tool_id="web_search",
                description="Open a Google web search in the default browser.",
                input_schema={"required": ["query"], "properties": {"query": {"type": "string"}}},
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.web_search_browser,
            ),
            ToolDefinition(
                tool_id="fetch_webpage",
                description="Fetch and read text summary from a webpage URL.",
                input_schema={"required": ["url"], "properties": {"url": {"type": "string"}}},
                permission_level=PermissionLevel.READ_ONLY,
                handler=self.fetch_webpage_tool,
            ),
            ToolDefinition(
                tool_id="control_volume",
                description="Adjust or mute system audio volume on Windows 11.",
                input_schema={
                    "required": ["action"],
                    "properties": {"action": {"type": "string"}, "level": {"type": "integer"}},
                },
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.control_volume,
            ),
            ToolDefinition(
                tool_id="media_control",
                description="Control media playback (play, pause, next, previous, stop).",
                input_schema={"required": ["action"], "properties": {"action": {"type": "string"}}},
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.media_control,
            ),
            ToolDefinition(
                tool_id="set_brightness",
                description="Set Windows laptop display brightness percentage (0-100).",
                input_schema={"required": ["level"], "properties": {"level": {"type": "integer"}}},
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.set_brightness,
            ),
            ToolDefinition(
                tool_id="clipboard_get",
                description="Read current text from the system clipboard.",
                input_schema={"required": [], "properties": {}},
                permission_level=PermissionLevel.READ_ONLY,
                handler=self.desktop_tools.clipboard_get,
            ),
            ToolDefinition(
                tool_id="clipboard_set",
                description="Copy text onto the system clipboard.",
                input_schema={"required": ["text"], "properties": {"text": {"type": "string"}}},
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.clipboard_set,
            ),
            ToolDefinition(
                tool_id="press_hotkey",
                description="Send a keyboard shortcut (e.g. ctrl+c, win+d, alt+tab).",
                input_schema={"required": ["keys"], "properties": {"keys": {"type": "string"}}},
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.press_hotkey,
            ),
            ToolDefinition(
                tool_id="type_text",
                description="Type text into the currently focused desktop window.",
                input_schema={
                    "required": ["text"],
                    "properties": {"text": {"type": "string"}, "press_enter": {"type": "boolean"}},
                },
                permission_level=PermissionLevel.STANDARD,
                handler=self.desktop_tools.type_text,
            ),
            ToolDefinition(
                tool_id="list_processes",
                description="List top running processes sorted by memory or CPU.",
                input_schema={
                    "required": [],
                    "properties": {"limit": {"type": "integer"}, "sort_by": {"type": "string"}},
                },
                permission_level=PermissionLevel.READ_ONLY,
                handler=self.desktop_tools.list_processes,
            ),
            ToolDefinition(
                tool_id="network_status",
                description="Check Wi-Fi SSID, local IP address, and internet connectivity.",
                input_schema={"required": [], "properties": {}},
                permission_level=PermissionLevel.READ_ONLY,
                handler=self.desktop_tools.network_status,
            ),
            ToolDefinition(
                tool_id="lock_screen",
                description="Lock the Windows 11 workstation immediately.",
                input_schema={"required": [], "properties": {}},
                permission_level=PermissionLevel.APPROVAL_REQUIRED,
                handler=self.desktop_tools.lock_screen,
            ),
            ToolDefinition(
                tool_id="set_timer",
                description="Schedule a spoken countdown timer or reminder.",
                input_schema={
                    "required": ["seconds"],
                    "properties": {"seconds": {"type": "integer"}, "message": {"type": "string"}},
                },
                permission_level=PermissionLevel.STANDARD,
                handler=self.set_timer,
            ),
            ToolDefinition(
                tool_id="remember_fact",
                description="Save an important user preference or project fact into long-term SQLite memory.",
                input_schema={
                    "required": ["fact"],
                    "properties": {"fact": {"type": "string"}, "category": {"type": "string"}},
                },
                permission_level=PermissionLevel.STANDARD,
                handler=self.remember_fact_tool,
            ),
            ToolDefinition(
                tool_id="recall_memory",
                description="Search saved SQLite memories for relevant context.",
                input_schema={"required": ["query"], "properties": {"query": {"type": "string"}}},
                permission_level=PermissionLevel.READ_ONLY,
                handler=self.recall_memory_tool,
            ),
            ToolDefinition(
                tool_id="run_powershell",
                description="Execute an allowlisted or approved PowerShell command.",
                input_schema={"required": ["command"], "properties": {"command": {"type": "string"}}},
                permission_level=PermissionLevel.APPROVAL_REQUIRED,
                handler=self.desktop_tools.run_powershell,
            ),
            ToolDefinition(
                tool_id="clone_github_repo",
                description="Clone and inspect a GitHub repository inside JARVIS workspace.",
                input_schema={"required": ["repo_url"], "properties": {"repo_url": {"type": "string"}}},
                permission_level=PermissionLevel.APPROVAL_REQUIRED,
                handler=self.developer_skill.clone_repository,
            ),
        ]
        for tool in tools:
            self.registry.register(tool)

    # --- Tool Callbacks (Files, Timers, Research, Memory) ---

    def _delete_file_tool(self, path: str, permanent: bool = False) -> dict[str, Any]:
        use_permanent = bool(permanent) or (not self.settings.security.soft_delete_to_trash)
        return self.desktop_tools.delete_file(path=path, permanent=use_permanent)

    def set_timer(self, seconds: int, message: str = "Timer complete") -> dict[str, Any]:
        dur = max(1, min(86400, int(seconds)))
        label = (message or "Timer complete").strip() or "Timer complete"

        def _fire() -> None:
            with self._timers_lock:
                self._timers = [t for t in self._timers if t.is_alive()]
            alert = f"Reminder: {label}"
            self.bus.publish("notification.raised", level="info", title="JARVIS Timer", message=alert)
            self.bus.publish("activity.added", label=f"Timer: {label[:24]}", status="ok", timestamp=time.time())
            self.memory.append_message(self._active_conversation_id, "assistant", alert, provider="timer", model="desktop")
            self.bus.publish(
                "conversation.completed",
                conversation_id=self._active_conversation_id,
                content=alert,
                provider="timer",
                model="desktop",
            )
            if self.settings.voice.enabled:
                self.synthesizer.speak(alert)

        timer = threading.Timer(float(dur), _fire)
        timer.daemon = True
        with self._timers_lock:
            self._timers.append(timer)
        timer.start()
        return {"verified": True, "seconds": dur, "message": label}

    def fetch_webpage_tool(self, url: str) -> dict[str, Any]:
        item = fetch_webpage_summary(url)
        return {
            "verified": True,
            "title": item.title,
            "url": url,
            "epistemic_status": item.epistemic_status,
            "summary": item.content[:3500],
        }

    def remember_fact_tool(self, fact: str, category: str = "long_term") -> dict[str, Any]:
        clean = fact.strip()
        if not clean:
            return {"verified": False, "error": "Fact cannot be empty."}
        cat = MemoryCategory.PREFERENCE if category.strip().lower() == "preference" else MemoryCategory.LONG_TERM
        entry = self.memory.add_memory(
            content=clean,
            category=cat,
            project=self.settings.memory.active_project,
            source="assistant",
            confirmed=True,
        )
        self.bus.publish("activity.added", label="Memory saved", status="ok", timestamp=time.time())
        return {"verified": True, "id": entry.id, "category": cat.value, "content": entry.content}

    def recall_memory_tool(self, query: str) -> dict[str, Any]:
        matches = self.memory.retrieve_context(
            query.strip(), project=self.settings.memory.active_project, limit=8
        )
        return {
            "verified": True,
            "count": len(matches),
            "memories": [{"category": m.category.value, "content": m.content} for m in matches],
        }

    # --- Lifecycle ---

    def start_background_services(self) -> None:
        self.synthesizer.start()
        self.scheduler.start()
        if self.settings.memory.retention_days > 0:
            self.memory.prune_expired(self.settings.memory.retention_days)

    def shutdown(self) -> None:
        self._generation_cancel.set()
        with self._timers_lock:
            for t in self._timers:
                t.cancel()
            self._timers.clear()
        self.permissions.trigger_emergency_stop()
        self.voice_pipeline.stop_listening(process_buffer=False)
        self.synthesizer.stop()
        self.scheduler.stop()
        self.db.close()

    def set_approval_handler(self, handler: Callable[[str, str, dict], bool]) -> None:
        self._approval_bridge = handler

        def _wrapped(tool_id: str, reason: str, args: dict) -> bool:
            self.bus.publish("orb.state_changed", state=OrbState.APPROVAL)
            return handler(tool_id, reason, args)

        self.permissions.set_approval_callback(_wrapped)

    @property
    def active_conversation_id(self) -> str:
        return self._active_conversation_id

    def select_conversation(self, conversation_id: str) -> None:
        self._active_conversation_id = conversation_id

    def new_conversation(self) -> str:
        self._active_conversation_id = self.memory.create_conversation(
            title="New Session", project=self.settings.memory.active_project
        )
        return self._active_conversation_id

    def set_ollama_model(self, model: str) -> None:
        updated = deepcopy(self.settings)
        updated.ai.ollama_model = model.strip()
        self.apply_settings(updated)

    def apply_settings(self, new_settings: JarvisSettings, gemini_api_key: str | None = None) -> None:
        # SettingsManager.save returns Path, while updating settings_mgr.settings in place.
        self.settings_mgr.save(new_settings)
        self.settings = self.settings_mgr.settings

        if gemini_api_key is not None:
            self.credentials.set_secret(SECRET_KEY_NAME, gemini_api_key)

        self.permissions.settings = self.settings.security
        self.router.update_settings(self.settings.ai)
        self.voice_pipeline.update_settings(self.settings.voice)
        self.recognizer.model_size = self.settings.voice.whisper_model

        try:
            self.startup_manager.sync(
                enabled=self.settings.ui.launch_at_startup,
                minimized=self.settings.ui.start_minimized,
            )
        except Exception as exc:
            logger.warning("Startup sync warning: %s", exc)

        self.bus.publish("settings.updated", routing_mode=self.settings.ai.routing_mode)
        self.bus.publish("activity.added", label="Settings updated", status="ok", timestamp=time.time())

    def test_gemini_connection(self, candidate_key: str | None = None) -> tuple[bool, str]:
        if candidate_key is not None and candidate_key.strip():
            self.credentials.set_secret(SECRET_KEY_NAME, candidate_key.strip())
        health = self.gemini.health_check()
        if not health.available:
            return False, health.detail
        try:
            models = self.gemini.list_models()
            return True, f"Connected. {len(models)} model(s) available (active: {self.gemini.default_model})."
        except Exception as exc:
            return False, str(exc)

    def test_ollama_connection(self, url: str | None = None) -> tuple[bool, str, list[str]]:
        if url:
            self.ollama.update_config(url.strip(), self.settings.ai.ollama_model)
        health = self.ollama.health_check()
        return health.available, health.detail, health.models

    def _idle_or_listening_orb(self) -> OrbState:
        return OrbState.LISTENING if self.voice_pipeline.is_listening() else OrbState.IDLE

    def interrupt_all(self) -> None:
        self._generation_cancel.set()
        self.synthesizer.interrupt()
        orb = self._idle_or_listening_orb()
        self.bus.publish("orb.state_changed", state=orb)
        if orb == OrbState.LISTENING:
            self.bus.publish(
                "voice.status",
                status="Interrupted — listening for your next command...",
                hearing=False,
            )

    def emergency_stop(self) -> None:
        self.permissions.trigger_emergency_stop()
        self.voice_pipeline.stop_listening(process_buffer=False)
        self.bus.publish("voice.mode_stopped")
        self.interrupt_all()
        self.bus.publish(
            "notification.raised",
            level="warning",
            title="Emergency Stop Activated",
            message="All autonomous tool executions and speech playback have been halted.",
        )

    def clear_emergency_stop(self) -> None:
        self.permissions.clear_emergency_stop()
        self.bus.publish("activity.added", label="Operations resumed", status="ok", timestamp=time.time())

    def _on_tts_speaking(self, speaking: bool) -> None:
        self.voice_pipeline.on_tts_state(speaking)
        if speaking:
            self.bus.publish("orb.state_changed", state=OrbState.SPEAKING)
        else:
            orb = self._idle_or_listening_orb()
            self.bus.publish("orb.state_changed", state=orb)
            if orb == OrbState.LISTENING:
                self.bus.publish(
                    "voice.status",
                    status="Listening continuously — speak anytime (say 'stop listening' to pause)...",
                    hearing=False,
                )

    def _pause_voice_mode_by_voice(self, speak_confirmation: bool = True) -> None:
        self._generation_cancel.set()
        self.synthesizer.interrupt()
        self.voice_pipeline.stop_listening(process_buffer=False)
        self.bus.publish("voice.mode_stopped")
        msg = "Voice listening paused. Press Talk whenever you want me back."
        self.memory.append_message(
            self._active_conversation_id, "assistant", msg, provider="voice", model="siri-loop"
        )
        self.bus.publish(
            "conversation.completed",
            conversation_id=self._active_conversation_id,
            content=msg,
            provider="voice",
            model="siri-loop",
        )
        self.bus.publish("orb.state_changed", state=OrbState.IDLE)
        if speak_confirmation and self.settings.voice.enabled:
            self.synthesizer.speak("Voice listening paused.")

    def _handle_voice_transcript(self, transcript: str) -> None:
        clean = transcript.strip()
        if not clean:
            return

        if _VOICE_STOP_LISTENING_RE.match(clean):
            self._pause_voice_mode_by_voice(speak_confirmation=True)
            return

        if _VOICE_INTERRUPT_RE.match(clean):
            if self.synthesizer.is_speaking() or self._turn_running.is_set():
                self.interrupt_all()
                return
            self._pause_voice_mode_by_voice(speak_confirmation=True)
            return

        self.submit_user_message(clean, speak_reply=True)

    def submit_user_message(
        self,
        text: str,
        explicit_provider: str | None = None,
        speak_reply: bool = True,
        attachment_path: Path | None = None,
        force_command_mode: bool = False,
    ) -> None:
        clean = text.strip()
        if not clean and attachment_path is None:
            return
        self._generation_cancel.clear()
        threading.Thread(
            target=self._process_turn,
            args=(clean, explicit_provider, speak_reply, attachment_path, force_command_mode),
            name="jarvis-turn-worker",
            daemon=True,
        ).start()

    @staticmethod
    def _normalize_command_phrase(text: str) -> str:
        s = text.strip().rstrip("?!.")
        s = _LEADING_FILLER_RE.sub("", s).strip()
        s = _TRAILING_FILLER_RE.sub("", s).strip()
        return s

    @staticmethod
    def _unit_to_seconds(amount: int, unit: str) -> int:
        u = unit.lower()
        if u.startswith("h"):
            return amount * 3600
        if u.startswith("m"):
            return amount * 60
        return amount

    def _try_direct_tool_intent(self, prompt: str, force_command_mode: bool = False) -> str | None:
        """Recognize deterministic desktop, system, and developer commands and return verified outcomes."""
        stripped = self._normalize_command_phrase(prompt)
        lower = stripped.lower()

        if self.permissions.emergency_stopped and force_command_mode:
            return "Emergency Stop is currently active. Click 'Resume' in the top bar before running desktop operations."

        # 1. URL / Web Search (check before generic open_application)
        web_fetch_match = _WEB_FETCH_RE.match(stripped)
        if web_fetch_match:
            url = web_fetch_match.group(1)
            res = self.registry.invoke("fetch_webpage", {"url": url})
            self.bus.publish("activity.added", label=f"Fetched {url[:28]}", status="ok" if res.success else "error", timestamp=time.time())
            if res.success:
                return f"Source: {res.output.get('title')} ({res.output.get('epistemic_status')})\n\n{res.output.get('summary', '')[:2000]}"
            return f"Could not fetch URL: {res.error}"

        web_search_match = _WEB_SEARCH_RE.match(stripped)
        if web_search_match:
            q = web_search_match.group(1).strip()
            res = self.registry.invoke("web_search", {"query": q})
            self.bus.publish("activity.added", label=f"Searched web: {q[:24]}", status="ok" if res.success else "error", timestamp=time.time())
            return f"Opened web search for '{q}'." if res.success else f"Web search failed: {res.error}"

        url_match = _OPEN_URL_RE.match(stripped)
        if url_match:
            url = url_match.group(1).strip()
            res = self.registry.invoke("open_url", {"url": url})
            self.bus.publish("activity.added", label=f"Opened {url[:26]}", status="ok" if res.success else "error", timestamp=time.time())
            return f"Opened {url} in your browser." if res.success else f"Could not open URL: {res.error}"

        # 2. Timers & Reminders
        timer_match = _TIMER_RE.match(stripped) or _REMIND_RE.match(stripped)
        if timer_match:
            amount = int(timer_match.group(1))
            unit = timer_match.group(2)
            label = (timer_match.group(3) or "Timer complete").strip()
            secs = self._unit_to_seconds(amount, unit)
            res = self.registry.invoke("set_timer", {"seconds": secs, "message": label})
            self.bus.publish("activity.added", label=f"Timer {amount}{unit[0]}", status="ok" if res.success else "error", timestamp=time.time())
            return f"Timer set for {amount} {unit}: {label}." if res.success else f"Could not set timer: {res.error}"

        # 3. Volume, Media & Brightness controls
        vol_set = _VOLUME_SET_RE.match(stripped)
        if vol_set:
            lvl = int(vol_set.group(1))
            res = self.registry.invoke("control_volume", {"action": "set", "level": lvl})
            return f"Set volume to {lvl}%." if res.success else f"Volume control failed: {res.error}"
        if lower in {"mute", "mute volume", "mute audio", "mute sound"}:
            res = self.registry.invoke("control_volume", {"action": "mute"})
            return "Toggled audio mute." if res.success else f"Mute failed: {res.error}"
        if lower in {"unmute", "unmute volume", "unmute audio"}:
            res = self.registry.invoke("control_volume", {"action": "unmute"})
            return "Toggled audio unmute." if res.success else f"Unmute failed: {res.error}"
        if lower in {"volume up", "increase volume", "turn up volume", "louder"}:
            res = self.registry.invoke("control_volume", {"action": "up"})
            return "Increased volume." if res.success else f"Volume up failed: {res.error}"
        if lower in {"volume down", "decrease volume", "turn down volume", "quieter"}:
            res = self.registry.invoke("control_volume", {"action": "down"})
            return "Decreased volume." if res.success else f"Volume down failed: {res.error}"

        media_map = {
            "play music": "play",
            "resume music": "play",
            "play": "play",
            "pause music": "pause",
            "pause": "pause",
            "next track": "next",
            "next song": "next",
            "skip song": "next",
            "skip track": "next",
            "previous track": "previous",
            "previous song": "previous",
            "stop music": "stop",
        }
        if lower in media_map:
            act = media_map[lower]
            res = self.registry.invoke("media_control", {"action": act})
            return f"Sent media {act} command." if res.success else f"Media control failed: {res.error}"

        bright_match = _BRIGHTNESS_SET_RE.match(stripped)
        if bright_match:
            lvl = max(0, min(100, int(bright_match.group(1))))
            res = self.registry.invoke("set_brightness", {"level": lvl})
            return f"Set screen brightness to {lvl}%." if res.success else f"Brightness control failed: {res.error}"

        # 4. Clipboard, Hotkeys & Typing
        if lower in {"read clipboard", "what is on my clipboard", "what's on my clipboard", "get clipboard", "clipboard"}:
            res = self.registry.invoke("clipboard_get", {})
            if res.success:
                txt = res.output.get("text", "")
                return f"Clipboard contents:\n{txt[:2000]}" if txt else "Your clipboard is currently empty."
            return f"Could not read clipboard: {res.error}"

        clip_set = _CLIPBOARD_SET_RE.match(stripped)
        if clip_set:
            txt = clip_set.group(1).strip()
            res = self.registry.invoke("clipboard_set", {"text": txt})
            return "Copied text to clipboard." if res.success else f"Clipboard write failed: {res.error}"

        hotkey_match = _HOTKEY_RE.match(stripped)
        if hotkey_match:
            keys = hotkey_match.group(1).strip()
            res = self.registry.invoke("press_hotkey", {"keys": keys})
            return f"Pressed shortcut {res.output.get('keys', keys)}." if res.success else f"Hotkey failed: {res.error}"

        type_match = _TYPE_TEXT_RE.match(stripped)
        if type_match:
            txt = type_match.group(1).strip()
            res = self.registry.invoke("type_text", {"text": txt, "press_enter": False})
            return f"Typed text ({res.output.get('chars', len(txt))} chars)." if res.success else f"Typing failed: {res.error}"

        # 5. Take screenshot
        if "screenshot" in lower or "capture screen" in lower or "capture my screen" in lower:
            res = self.registry.invoke("take_screenshot", {})
            self.bus.publish("activity.added", label="Captured screenshot", status="ok" if res.success else "error", timestamp=time.time())
            if res.success:
                return f"Screenshot captured and saved to {res.output.get('path')} ({res.output.get('width')}x{res.output.get('height')})."
            return f"Screenshot failed: {res.error}"

        # 6. Windows inspection & control
        if lower in {"minimize all", "minimize all windows", "show desktop"}:
            res = self.registry.invoke("focus_window", {"title_query": "", "action": "minimize_all"})
            return "Minimized all windows to show desktop." if res.success else f"Could not show desktop: {res.error}"

        if any(
            phrase in lower
            for phrase in ("list windows", "open windows", "active window", "what windows are open", "show open apps")
        ):
            res = self.registry.invoke("list_windows", {})
            if res.success:
                active = res.output.get("active_window", "Unknown")
                wins = res.output.get("windows", [])[:12]
                listing = ", ".join(wins) if wins else "None reported"
                return f"Active window: {active}. Visible windows ({len(res.output.get('windows', []))}): {listing}."
            return f"Could not inspect windows: {res.error}"

        focus_match = _FOCUS_WINDOW_RE.match(stripped)
        if focus_match:
            verb = focus_match.group(1).lower()
            query = focus_match.group(2).strip()
            action = verb if verb in {"minimize", "maximize", "restore"} else "focus"
            res = self.registry.invoke("focus_window", {"title_query": query, "action": action})
            return (
                f"Window '{res.output.get('window')}' {action} completed."
                if res.success
                else f"Window control failed: {res.error}"
            )

        # 7. Folders & File organization (check before open_application!)
        folder_match = _OPEN_FOLDER_RE.match(stripped)
        if folder_match:
            folder_name = folder_match.group(1).strip().lower()
            res = self.registry.invoke("open_folder", {"folder": folder_name})
            return f"Opened {res.output.get('path', folder_name)}." if res.success else f"Could not open folder: {res.error}"

        org_match = _ORGANIZE_FILES_RE.match(stripped)
        if org_match:
            folder_name = org_match.group(1).strip().lower()
            res = self.registry.invoke("organize_files", {"directory": folder_name})
            self.bus.publish("activity.added", label=f"Organized {folder_name}", status="ok" if res.success else "error", timestamp=time.time())
            return (
                f"Organized {res.output.get('moved_files', 0)} file(s) inside {res.output.get('root')}."
                if res.success
                else f"Organization failed: {res.error}"
            )

        # 8. Open / Close application
        open_match = _OPEN_APP_RE.match(stripped)
        if open_match:
            app_name = open_match.group(1).strip()
            task = self.orchestrator.create_task(
                objective=f"Open {app_name}",
                steps=[
                    PlannedStep(1, "open_application", {"app_name": app_name}, f"Launch {app_name}")
                ],
            )
            done = self.orchestrator.execute_task(task)
            self.bus.publish("activity.added", label=f"Opened {app_name}", status="ok" if done.status == "completed" else "error", timestamp=time.time())
            return f"Launched {app_name}." if done.status == "completed" else done.final_report

        close_match = _CLOSE_APP_RE.match(stripped)
        if close_match:
            proc_name = close_match.group(1).strip()
            task = self.orchestrator.create_task(
                objective=f"Close {proc_name}",
                steps=[
                    PlannedStep(1, "close_application", {"process_name": proc_name}, f"Close {proc_name}")
                ],
            )
            done = self.orchestrator.execute_task(task)
            return f"Closed {proc_name}." if done.status == "completed" else done.final_report

        # 9. Search / Read / Create Files
        search_match = _SEARCH_FILES_RE.match(stripped)
        if search_match:
            q = (search_match.group(1) or "").strip().strip('"').strip("'")
            res = self.registry.invoke("search_files", {"query": q})
            self.bus.publish("activity.added", label=f"Searched files '{q or '*'}'", status="ok" if res.success else "error", timestamp=time.time())
            if res.success:
                matches = res.output.get("matches", [])
                if not matches:
                    return f"No files matching '{q}' were found in {res.output.get('root')}."
                preview = "\n".join(f"- {m}" for m in matches[:10])
                return f"Found {len(matches)} file(s) in {res.output.get('root')}:\n{preview}"
            return f"File search failed: {res.error}"

        read_match = _READ_FILE_RE.match(stripped)
        if read_match:
            p = read_match.group(1).strip().strip('"').strip("'")
            res = self.registry.invoke("read_file", {"path": p})
            if res.success:
                return f"Contents of {res.output.get('path')}:\n\n{res.output.get('content', '')[:3000]}"
            return f"Could not read file: {res.error}"

        dir_match = _CREATE_DIR_RE.match(stripped)
        if dir_match:
            p = dir_match.group(1).strip().strip('"').strip("'")
            res = self.registry.invoke("create_directory", {"path": p})
            return f"Directory ready at {res.output.get('path')}." if res.success else f"Directory creation failed: {res.error}"

        file_match = _CREATE_FILE_RE.match(stripped)
        if file_match:
            p = file_match.group(1).strip().strip('"').strip("'")
            body = (file_match.group(2) or "").strip()
            res = self.registry.invoke("create_file", {"path": p, "content": body})
            return f"Created file {res.output.get('path')}." if res.success else f"File creation failed: {res.error}"

        # 10. Phase 1 Screen OCR, UI Automation, Window Snapping, Virtual Desktops & Deep OS Controls
        if lower in {"ocr screen", "ocr my screen", "extract text from screen", "read text on screen"}:
            res = self.registry.invoke("ocr_screen", {})
            self.bus.publish("activity.added", label="OCR screen", status="ok" if res.success else "error", timestamp=time.time())
            if res.success:
                txt = res.output.get("text", "")
                return f"Text detected on screen:\n\n{txt[:3000]}" if txt else "OCR completed, but no text was detected."
            return f"Screen OCR failed: {res.error}"

        snap_match = _SNAP_WINDOW_RE.match(stripped)
        if snap_match:
            win_q = (snap_match.group(1) or "").strip()
            pos = snap_match.group(2).strip().lower().replace(" ", "_")
            res = self.registry.invoke("snap_window", {"title_query": win_q, "position": pos})
            self.bus.publish("activity.added", label=f"Snap window {pos}", status="ok" if res.success else "error", timestamp=time.time())
            return (
                f"Snapped '{res.output.get('window', 'active window')}' to {pos}."
                if res.success
                else f"Window snap failed: {res.error}"
            )

        vd_map = {
            "next desktop": "right",
            "next virtual desktop": "right",
            "previous desktop": "left",
            "previous virtual desktop": "left",
            "new desktop": "new",
            "new virtual desktop": "new",
            "create virtual desktop": "new",
            "close virtual desktop": "close",
        }
        if lower in vd_map:
            act = vd_map[lower]
            res = self.registry.invoke("switch_virtual_desktop", {"action": act})
            return f"Virtual desktop action '{act}' executed." if res.success else f"Virtual desktop failed: {res.error}"

        if lower in {"enable dark mode", "dark mode", "turn on dark mode"}:
            res = self.registry.invoke("toggle_system_setting", {"setting": "dark_mode", "state": "on"})
            return "Enabled Windows Dark Mode." if res.success else f"Dark mode toggle failed: {res.error}"
        if lower in {"disable dark mode", "light mode", "enable light mode", "turn off dark mode"}:
            res = self.registry.invoke("toggle_system_setting", {"setting": "light_mode", "state": "off"})
            return "Switched Windows to Light Mode." if res.success else f"Light mode toggle failed: {res.error}"
        if lower in {"toggle dark mode", "switch theme"}:
            res = self.registry.invoke("toggle_system_setting", {"setting": "dark_mode", "state": "toggle"})
            return (
                f"Switched Windows theme to {res.output.get('active', 'toggled')} mode."
                if res.success
                else f"Theme toggle failed: {res.error}"
            )

        if lower in {"power saver", "power saver mode", "battery saver mode", "enable power saver"}:
            res = self.registry.invoke("toggle_system_setting", {"setting": "power_plan", "state": "power_saver"})
            return "Switched Windows power plan to Power Saver." if res.success else f"Power plan failed: {res.error}"
        if lower in {"high performance", "high performance mode", "performance mode"}:
            res = self.registry.invoke("toggle_system_setting", {"setting": "power_plan", "state": "high_performance"})
            return "Switched Windows power plan to High Performance." if res.success else f"Power plan failed: {res.error}"
        if lower in {"balanced power", "balanced power mode", "balanced mode"}:
            res = self.registry.invoke("toggle_system_setting", {"setting": "power_plan", "state": "balanced"})
            return "Switched Windows power plan to Balanced." if res.success else f"Power plan failed: {res.error}"

        if lower in {"list bluetooth", "list bluetooth devices", "bluetooth devices", "show bluetooth devices"}:
            res = self.registry.invoke("bluetooth_devices", {"action": "list"})
            if res.success:
                devs = res.output.get("devices", [])
                if not devs:
                    return "No paired Bluetooth devices were reported."
                lines = [f"- {d['name']} ({d['status']})" for d in devs[:12]]
                return f"Bluetooth devices ({len(devs)}):\n" + "\n".join(lines)
            return f"Bluetooth inspection failed: {res.error}"

        if lower in {"list ui elements", "list buttons", "list buttons on screen", "what buttons are on screen"}:
            res = self.registry.invoke("list_ui_elements", {"limit": 25})
            if res.success:
                els = res.output.get("elements", [])
                lines = [f"- [{e['control_type']}] {e['name']} @ ({e['x']}, {e['y']})" for e in els[:15]]
                return f"Controls in '{res.output.get('window', 'Active Window')}':\n" + "\n".join(lines)
            return f"UI inspection failed: {res.error}"

        click_match = _CLICK_UI_RE.match(stripped)
        if click_match:
            q = click_match.group(1).strip()
            res = self.registry.invoke("click_ui_element", {"name_query": q})
            return (
                f"Clicked '{res.output.get('name', q)}' ({res.output.get('control_type', 'control')})."
                if res.success
                else f"Could not click '{q}': {res.error}"
            )

        if lower in {"empty recycle bin", "clear recycle bin"}:
            res = self.registry.invoke("empty_recycle_bin", {})
            return "Recycle Bin emptied." if res.success else f"Recycle Bin action blocked or failed: {res.error}"

        if lower in {"hardware vitals", "pc vitals", "full system health", "hardware health"}:
            res = self.registry.invoke("hardware_vitals", {})
            if res.success:
                v = res.output
                bat = f", Battery {v.get('battery_percent')}%" if v.get("battery_percent") is not None else ""
                return (
                    f"Hardware vitals ({v.get('hostname')}): CPU {v.get('cpu_percent', '?')}%, "
                    f"RAM {v.get('ram_used_gb', '?')}/{v.get('ram_total_gb', '?')} GB, "
                    f"Disk free {v.get('disk_free_gb', '?')} GB{bat}. Active window: {v.get('active_window', 'Unknown')}."
                )
            return f"Hardware vitals check failed: {res.error}"

        # 11. Processes, Network & Lock Screen
        if any(
            k in lower
            for k in ("list processes", "running processes", "top processes", "what's using cpu", "what is using ram", "what's using ram")
        ):
            sort_by = "cpu" if "cpu" in lower else "memory"
            res = self.registry.invoke("list_processes", {"limit": 8, "sort_by": sort_by})
            if res.success:
                top = res.output.get("top", [])
                lines = [f"- {r['name']} (PID {r['pid']}): {r['memory_mb']} MB, CPU {r['cpu_percent']}%" for r in top]
                return f"Top processes by {sort_by} ({res.output.get('count', 0)} running):\n" + "\n".join(lines)
            return f"Could not inspect processes: {res.error}"

        if any(
            k in lower
            for k in ("network status", "wifi status", "check wifi", "check internet", "am i online", "what is my ip", "my ip address")
        ):
            res = self.registry.invoke("network_status", {})
            if res.success:
                wifi = f", Wi-Fi: {res.output.get('wifi_ssid')}" if res.output.get("wifi_ssid") else ""
                net = "Online" if res.output.get("internet_connected") else "Offline"
                return f"Network status: {net}, Local IP: {res.output.get('local_ip')}{wifi}."
            return f"Could not inspect network: {res.error}"

        if lower in {"lock screen", "lock my pc", "lock computer", "lock windows"}:
            res = self.registry.invoke("lock_screen", {})
            return "Workstation locked." if res.success else f"Lock screen blocked or unavailable: {res.error}"

        # 12. Memory Remember / Recall
        rem_match = _REMEMBER_RE.match(stripped)
        if rem_match:
            fact = rem_match.group(1).strip()
            res = self.registry.invoke("remember_fact", {"fact": fact, "category": "long_term"})
            return f"Saved to long-term memory: {fact}" if res.success else f"Could not save memory: {res.error}"

        recall_match = _RECALL_RE.match(stripped)
        if recall_match:
            q = recall_match.group(1).strip()
            res = self.registry.invoke("recall_memory", {"query": q})
            if res.success:
                mems = res.output.get("memories", [])
                if not mems:
                    return f"No saved memories matched '{q}'."
                lines = [f"- [{m['category']}] {m['content']}" for m in mems]
                return "Saved memories:\n" + "\n".join(lines)
            return f"Memory lookup failed: {res.error}"

        # 13. PowerShell
        ps_match = _POWERSHELL_RE.match(stripped)
        if ps_match:
            cmd = ps_match.group(1).strip()
            res = self.registry.invoke("run_powershell", {"command": cmd})
            self.bus.publish("activity.added", label=f"PowerShell: {cmd[:28]}", status="ok" if res.success else "error", timestamp=time.time())
            if res.success:
                out = res.output.get("stdout", "") or "(Command completed with no output.)"
                return f"PowerShell output:\n{out}"
            return f"PowerShell not executed: {res.error or res.output.get('stderr', '')}"

        # 14. System telemetry summary
        if any(
            k in lower
            for k in (
                "system status",
                "system resources",
                "check system",
                "cpu usage",
                "ram usage",
                "memory usage",
                "battery status",
                "check battery",
            )
        ) or lower in {"cpu", "ram", "battery"}:
            m = self.monitor.sample()
            bat = f", Battery {m.battery_percent:.0f}%" if m.battery_percent is not None else ""
            return (
                f"System status: CPU {m.cpu_percent:.1f}%, RAM {m.ram_used_gb:.1f}/{m.ram_total_gb:.1f} GB ({m.ram_percent:.0f}%), "
                f"Disk free {m.disk_free_gb:.1f} GB{bat}."
            )

        # 15. Database backup
        if "backup database" in lower or "create backup" in lower:
            backup_path = self.db.create_backup("command")
            self.bus.publish("activity.added", label="Backup completed", status="ok", timestamp=time.time())
            return f"SQLite backup created at {backup_path}."

        # 16. GitHub clone / inspect
        if "build this github project" in lower or "clone" in lower:
            repo_match = _CLONE_REPO_RE.search(stripped)
            if repo_match:
                repo_url = repo_match.group(1)
                task = self.orchestrator.create_task(
                    objective=f"Clone and inspect {repo_url}",
                    steps=[
                        PlannedStep(1, "clone_github_repo", {"repo_url": repo_url}, f"Clone {repo_url}")
                    ],
                )
                done = self.orchestrator.execute_task(task)
                self.bus.publish("activity.added", label=f"Cloned {repo_url.split('/')[-1]}", status="ok" if done.status == "completed" else "error", timestamp=time.time())
                return done.final_report

        if force_command_mode and stripped:
            return (
                "Command not recognized as a built-in desktop action. Try commands such as: "
                "'open notepad', 'open downloads', 'organize downloads', 'snap window left', "
                "'ocr screen', 'click Save', 'enable dark mode', 'list bluetooth devices', "
                "'list processes', 'set a timer for 2 minutes', or 'hardware vitals'."
            )

        return None

    def _run_llm_tool_directives(self, reply_text: str) -> tuple[str, list[str]]:
        """Execute any [[TOOL:id|{json}]] directives emitted by the AI provider via ToolRegistry."""
        matches = list(_TOOL_TAG_RE.finditer(reply_text))
        if not matches:
            return reply_text, []

        reports: list[str] = []
        cleaned = reply_text
        for match in matches[:5]:
            tool_id = match.group(1).strip()
            raw_json = match.group(2).strip()
            cleaned = cleaned.replace(match.group(0), "").strip()
            try:
                args = json.loads(raw_json)
                if not isinstance(args, dict):
                    args = {}
            except json.JSONDecodeError:
                reports.append(f"[{tool_id}] Invalid JSON arguments.")
                continue

            self.bus.publish("orb.state_changed", state=OrbState.EXECUTING)
            res = self.registry.invoke(tool_id, args)
            self.bus.publish(
                "activity.added",
                label=f"{tool_id}",
                status="ok" if res.success else "error",
                timestamp=time.time(),
            )
            if res.success:
                reports.append(f"[{tool_id}] Verified OK: {json.dumps(res.output, default=str)[:900]}")
            else:
                reports.append(f"[{tool_id}] Failed: {res.error}")

        return cleaned, reports

    def _process_turn(
        self,
        user_text: str,
        explicit_provider: str | None,
        speak_reply: bool,
        attachment_path: Path | None,
        force_command_mode: bool = False,
    ) -> None:
        conv_id = self._active_conversation_id
        self._turn_running.set()
        try:
            self.memory.append_message(conv_id, "user", user_text)
            self.bus.publish("conversation.user_added", conversation_id=conv_id, content=user_text)

            # Handle deterministic tool intent if matched
            direct_report = self._try_direct_tool_intent(user_text, force_command_mode=force_command_mode)
            if direct_report is not None:
                self.memory.append_message(conv_id, "assistant", direct_report, provider="tools", model="desktop")
                self.bus.publish(
                    "conversation.completed",
                    conversation_id=conv_id,
                    content=direct_report,
                    provider="tools",
                    model="desktop",
                )
                if speak_reply and self.settings.voice.enabled:
                    self.synthesizer.speak(direct_report)
                else:
                    self.bus.publish("orb.state_changed", state=self._idle_or_listening_orb())
                return

            self.bus.publish("orb.state_changed", state=OrbState.REASONING)

            memories = self.memory.retrieve_context(
                user_text, project=self.settings.memory.active_project, limit=6
            )
            memory_block = ""
            if memories:
                lines = [f"- [{m.category.value}] {m.content}" for m in memories]
                memory_block = "\n\nConfirmed user & project context:\n" + "\n".join(lines)

            attachment_bytes: bytes | None = None
            attachment_mime = "image/png"
            doc_context = ""
            if attachment_path is not None and attachment_path.exists():
                suffix = attachment_path.suffix.lower()
                if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
                    attachment_bytes = attachment_path.read_bytes()
                    attachment_mime = "image/jpeg" if suffix in {".jpg", ".jpeg"} else f"image/{suffix.lstrip('.')}"
                else:
                    item = read_document(attachment_path)
                    doc_context = f"\n\n[Attached local document: {item.title}]\n{item.content[:8000]}"
            elif _VISUAL_SCREEN_QUERY_RE.search(user_text):
                try:
                    shot = capture_screenshot(self.paths.cache / "screenshots")
                    attachment_bytes = shot.png_bytes
                    attachment_mime = "image/png"
                    active_win = get_active_window_title()
                    doc_context = f"\n\n[Live screen attached ({shot.width}x{shot.height}); Active window: {active_win}]"
                    self.bus.publish("activity.added", label="Captured live screen", status="ok", timestamp=time.time())
                except Exception as exc:
                    logger.debug("Auto screen vision capture skipped: %s", exc)

            history_rows = self.memory.get_messages(
                conv_id, limit=self.settings.memory.max_context_messages
            )
            chat_messages: list[ChatMessage] = []
            for idx, row in enumerate(history_rows):
                is_last = idx == len(history_rows) - 1
                content = str(row["content"]) + (doc_context if is_last else "")
                chat_messages.append(
                    ChatMessage(
                        role=str(row["role"]),
                        content=content,
                        image_bytes=attachment_bytes if is_last else None,
                        image_mime=attachment_mime,
                    )
                )

            actual_provider = "hybrid"
            actual_model = "auto"
            final_reply = ""
            accumulated_tool_reports: list[str] = []

            for round_idx in range(MAX_TOOL_ROUNDS):
                if self._generation_cancel.is_set():
                    break

                self.bus.publish("orb.state_changed", state=OrbState.REASONING)
                decision, stream = self.router.stream_response(
                    messages=chat_messages,
                    system_prompt=SYSTEM_PROMPT + memory_block,
                    explicit_provider=explicit_provider,
                )
                actual_provider = decision.provider_name
                actual_model = decision.model
                self.bus.publish(
                    "provider.active",
                    provider=decision.provider_name,
                    model=decision.model,
                    reason=decision.reason,
                )

                round_chunks: list[str] = []
                for chunk in stream:
                    if self._generation_cancel.is_set():
                        break
                    actual_provider = chunk.provider or actual_provider
                    actual_model = chunk.model or actual_model
                    if chunk.text:
                        round_chunks.append(chunk.text)
                        # Stream cleanly when there are no raw tool directives yet
                        if "[[TOOL:" not in "".join(round_chunks):
                            self.bus.publish(
                                "conversation.token",
                                conversation_id=conv_id,
                                token=chunk.text,
                                provider=actual_provider,
                                model=actual_model,
                            )

                raw_round = "".join(round_chunks).strip()
                cleaned_round, tool_reports = self._run_llm_tool_directives(raw_round)

                if not tool_reports:
                    final_reply = cleaned_round
                    break

                accumulated_tool_reports.extend(tool_reports)
                joined_tools = "\n".join(tool_reports)
                streamed_any = bool(cleaned_round) and "[[TOOL:" not in cleaned_round

                if round_idx + 1 >= MAX_TOOL_ROUNDS or self._generation_cancel.is_set():
                    if streamed_any:
                        self.bus.publish(
                            "conversation.token",
                            conversation_id=conv_id,
                            token=f"\n\n{joined_tools}",
                            provider=actual_provider,
                            model=actual_model,
                        )
                    final_reply = (
                        f"{cleaned_round}\n\n{joined_tools}".strip()
                        if cleaned_round
                        else "\n".join(accumulated_tool_reports)
                    )
                    break

                if streamed_any:
                    self.bus.publish(
                        "conversation.token",
                        conversation_id=conv_id,
                        token="\n\n",
                        provider=actual_provider,
                        model=actual_model,
                    )

                # Feed verified tool output back to the AI for follow-up action or concise summary
                chat_messages.append(ChatMessage(role="assistant", content=raw_round))
                chat_messages.append(
                    ChatMessage(
                        role="user",
                        content=(
                            "[VERIFIED TOOL RESULTS]\n"
                            f"{joined_tools}\n\n"
                            "If more desktop steps are needed, emit the next [[TOOL:...]] directive; "
                            "otherwise provide a clear, concise final response based strictly on these verified results."
                        ),
                    )
                )

            if not final_reply and self._generation_cancel.is_set():
                final_reply = "[Response interrupted by user.]"
            elif not final_reply and accumulated_tool_reports:
                final_reply = "\n".join(accumulated_tool_reports)
            elif not final_reply:
                final_reply = "I did not receive a response from the active AI provider."

            self.memory.append_message(
                conv_id,
                "assistant",
                final_reply,
                provider=actual_provider,
                model=actual_model,
            )
            self.bus.publish(
                "conversation.completed",
                conversation_id=conv_id,
                content=final_reply,
                provider=actual_provider,
                model=actual_model,
            )

            if speak_reply and self.settings.voice.enabled and not self._generation_cancel.is_set():
                self.synthesizer.speak(final_reply)
            else:
                self.bus.publish("orb.state_changed", state=self._idle_or_listening_orb())

        except Exception as exc:
            logger.exception("Turn execution error: %s", exc)
            err_msg = str(exc)
            self.bus.publish("orb.state_changed", state=OrbState.ERROR)
            self.bus.publish(
                "notification.raised",
                level="error",
                title="Execution / Provider Error",
                message=err_msg,
            )
            self.bus.publish(
                "conversation.error",
                conversation_id=conv_id,
                error=err_msg,
            )
        finally:
            self._turn_running.clear()
