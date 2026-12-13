"""Main cinematic HUD desktop window, 8-page workspace, system tray, and Qt event bridge."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QIcon,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPen,
    QRadialGradient,
    QShortcut,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizeGrip,
    QSlider,
    QStackedWidget,
    QSystemTrayIcon,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from agents.orchestrator import PlannedStep
from core.assistant import JarvisController
from core.events import OrbState
from core.paths import get_resource_path
from memory.manager import MemoryCategory

from voice.devices import (
    check_windows_mic_permission,
    discover_input_devices,
    open_windows_mic_settings,
)

from .hud_widgets import (
    AudioWaveformWidget,
    ChamferedPanel,
    CircularGaugeWidget,
    SparklineWidget,
    TaskProgressRing,
)
from .orb_widget import IntelligenceOrbWidget
from .settings_dialog import SettingsPanel
from .theme import JARVIS_QSS, PALETTE


class QtEventBridge(QObject):
    """Marshals background EventBus events onto the Qt GUI thread safely."""

    orb_state_signal = Signal(object)
    voice_level_signal = Signal(float)
    voice_status_signal = Signal(str, bool)
    mic_blocked_signal = Signal(str)
    transcript_signal = Signal(str)
    user_msg_signal = Signal(str)
    token_signal = Signal(str, str, str)
    completed_signal = Signal(str, str, str)
    error_signal = Signal(str)
    provider_signal = Signal(str, str)
    health_snapshot_signal = Signal(dict)
    task_signal = Signal(dict)
    activity_signal = Signal(str, str, float)
    notification_signal = Signal(str, str, str)
    approval_request_signal = Signal(str, str, str)
    settings_updated_signal = Signal()
    activate_window_signal = Signal()
    voice_mode_stopped_signal = Signal()


class JarvisMainWindow(QMainWindow):
    """Primary JARVIS cinematic HUD desktop application."""

    NAV_ITEMS = [
        ("home", "Home"),
        ("conversations", "Conversations"),
        ("tasks", "Tasks"),
        ("automation", "Automation"),
        ("tools", "Tools"),
        ("memory", "Memory"),
        ("settings", "Settings"),
        ("about", "About"),
    ]

    def __init__(self, controller: JarvisController) -> None:
        super().__init__()
        self.controller = controller
        self._force_quit = False
        self._streaming_open = False
        self._pending_attachment: Path | None = None
        self._input_mode = "type"  # talk | type | command
        self._voice_level = 0.0
        self._wave_phase = 0.0
        self._current_orb_state = OrbState.IDLE
        self._active_task_id: str | None = None
        self._drag_pos: QPoint | None = None

        self._approval_lock = threading.Lock()
        self._approval_event = threading.Event()
        self._approval_result = False

        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setWindowTitle("JARVIS — Personal Intelligence System")
        self.setMinimumSize(1080, 700)
        self.resize(
            max(1220, controller.settings.ui.window_width),
            max(760, controller.settings.ui.window_height),
        )
        icon_path = get_resource_path("assets", "jarvis.ico")
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self.bridge = QtEventBridge()
        self._wire_bridge()
        self._build_ui()
        self._setup_tray()

        self._refresh_conversations()
        self._refresh_memories()
        self._refresh_audit_logs()
        self._refresh_tasks_list()
        self._refresh_automation_list()
        self._refresh_provider_health()
        self._refresh_system_metrics()
        self._seed_recent_activity()

        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._update_clock)
        self._clock_timer.start(1000)
        self._update_clock()

        self._wave_timer = QTimer(self)
        self._wave_timer.timeout.connect(self._tick_waveform)
        self._wave_timer.start(35)

        self._metrics_timer = QTimer(self)
        self._metrics_timer.timeout.connect(self._refresh_system_metrics)
        self._metrics_timer.start(2200)

        self._health_timer = QTimer(self)
        self._health_timer.timeout.connect(self._refresh_provider_health)
        self._health_timer.start(10000)

        self.controller.set_approval_handler(self._request_approval_blocking)
        self.controller.start_background_services()
        self._register_window_shortcuts()

        if self.controller.settings.voice.auto_listen_on_start:
            QTimer.singleShot(900, self._start_auto_voice_mode)

    # --- Custom Cinematic HUD Backdrop ---

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = float(self.width()), float(self.height())

        # Deep space-navy gradient
        bg = QLinearGradient(0, 0, 0, h)
        bg.setColorAt(0.0, QColor(3, 8, 20))
        bg.setColorAt(0.5, QColor(4, 12, 30))
        bg.setColorAt(1.0, QColor(2, 6, 16))
        p.fillRect(self.rect(), bg)

        # Central ambient electric-cyan radial bloom
        bloom = QRadialGradient(QPoint(int(w * 0.5), int(h * 0.44)), max(w, h) * 0.46)
        bloom.setColorAt(0.0, QColor(0, 180, 255, 42))
        bloom.setColorAt(0.5, QColor(14, 74, 160, 20))
        bloom.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(self.rect(), bloom)

        # Subtle architectural HUD grid lines
        p.setPen(QPen(QColor(0, 175, 255, 14), 1))
        step = 64
        for x in range(0, int(w), step):
            p.drawLine(x, 0, x, int(h))
        for y in range(0, int(h), step):
            p.drawLine(0, y, int(w), y)

    # --- Frameless Header Drag Support ---

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and event.position().y() <= 68:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_pos is not None and event.buttons() & Qt.LeftButton and not self.isMaximized():
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.position().y() <= 68:
            self._toggle_maximize()
        super().mouseDoubleClickEvent(event)

    # --- EventBus Bridge ---

    def _wire_bridge(self) -> None:
        bus = self.controller.bus
        bus.subscribe("orb.state_changed", lambda e: self.bridge.orb_state_signal.emit(e.payload.get("state")))
        bus.subscribe("voice.level", lambda e: self.bridge.voice_level_signal.emit(float(e.payload.get("level", 0.0))))
        bus.subscribe(
            "voice.status",
            lambda e: self.bridge.voice_status_signal.emit(
                str(e.payload.get("status", "")),
                bool(e.payload.get("hearing", False)),
            ),
        )
        bus.subscribe("voice.mic_blocked", lambda e: self.bridge.mic_blocked_signal.emit(str(e.payload.get("reason", ""))))
        bus.subscribe("voice.transcript", lambda e: self.bridge.transcript_signal.emit(str(e.payload.get("text", ""))))
        bus.subscribe("conversation.user_added", lambda e: self.bridge.user_msg_signal.emit(str(e.payload.get("content", ""))))
        bus.subscribe(
            "conversation.token",
            lambda e: self.bridge.token_signal.emit(
                str(e.payload.get("token", "")),
                str(e.payload.get("provider", "")),
                str(e.payload.get("model", "")),
            ),
        )
        bus.subscribe(
            "conversation.completed",
            lambda e: self.bridge.completed_signal.emit(
                str(e.payload.get("content", "")),
                str(e.payload.get("provider", "")),
                str(e.payload.get("model", "")),
            ),
        )
        bus.subscribe("conversation.error", lambda e: self.bridge.error_signal.emit(str(e.payload.get("error", ""))))
        bus.subscribe(
            "provider.active",
            lambda e: self.bridge.provider_signal.emit(
                str(e.payload.get("provider", "")),
                str(e.payload.get("model", "")),
            ),
        )
        bus.subscribe("task.updated", lambda e: self.bridge.task_signal.emit(dict(e.payload.get("task", {}))))
        bus.subscribe(
            "activity.added",
            lambda e: self.bridge.activity_signal.emit(
                str(e.payload.get("label", "")),
                str(e.payload.get("status", "ok")),
                float(e.payload.get("timestamp", time.time())),
            ),
        )
        bus.subscribe(
            "notification.raised",
            lambda e: self.bridge.notification_signal.emit(
                str(e.payload.get("level", "info")),
                str(e.payload.get("title", "")),
                str(e.payload.get("message", "")),
            ),
        )
        bus.subscribe("settings.updated", lambda _e: self.bridge.settings_updated_signal.emit())
        bus.subscribe("voice.mode_stopped", lambda _e: self.bridge.voice_mode_stopped_signal.emit())

        self.bridge.orb_state_signal.connect(self._on_orb_state)
        self.bridge.voice_level_signal.connect(self._on_voice_level)
        self.bridge.voice_status_signal.connect(self._on_voice_status)
        self.bridge.mic_blocked_signal.connect(self._on_mic_blocked)
        self.bridge.transcript_signal.connect(self._on_transcript)
        self.bridge.user_msg_signal.connect(self._append_user_message)
        self.bridge.token_signal.connect(self._append_stream_token)
        self.bridge.completed_signal.connect(self._finish_assistant_message)
        self.bridge.error_signal.connect(self._append_error_message)
        self.bridge.provider_signal.connect(self._on_provider_active)
        self.bridge.health_snapshot_signal.connect(self._apply_provider_health)
        self.bridge.task_signal.connect(self._on_task_updated)
        self.bridge.activity_signal.connect(self._on_activity_added)
        self.bridge.notification_signal.connect(self._on_notification)
        self.bridge.approval_request_signal.connect(self._show_approval_dialog)
        self.bridge.settings_updated_signal.connect(self._on_settings_updated)
        self.bridge.activate_window_signal.connect(self.bring_to_front)
        self.bridge.voice_mode_stopped_signal.connect(self._on_voice_mode_stopped)

    # --- UI Construction ---

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(10)

        root.addLayout(self._build_top_header())

        body = QHBoxLayout()
        body.setSpacing(12)
        body.addWidget(self._build_left_column())
        body.addWidget(self._build_center_column(), 1)
        body.addWidget(self._build_right_column())
        root.addLayout(body, 1)

        # Bottom-right resize grip for frameless window
        grip_row = QHBoxLayout()
        grip_row.setContentsMargins(0, 0, 0, 0)
        grip_row.addStretch(1)
        grip_row.addWidget(QSizeGrip(self))
        root.addLayout(grip_row)

    def _build_top_header(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        bar.setSpacing(12)

        # Left Brand Lockup
        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        mini_emblem = QLabel("◎")
        mini_emblem.setStyleSheet("font-size: 26px; color: #00E5FF; font-weight: bold;")
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        title = QLabel("JARVIS")
        title.setStyleSheet("font-size: 22px; font-weight: 700; color: #E6F7FF; letter-spacing: 3px;")
        subtitle = QLabel("Just A Rather Very Intelligent System")
        subtitle.setStyleSheet("font-size: 11px; color: #8BA4C7;")
        brand_text.addWidget(title)
        brand_text.addWidget(subtitle)
        brand_row.addWidget(mini_emblem)
        brand_row.addLayout(brand_text)

        left_wrap = QWidget()
        left_wrap.setLayout(brand_row)
        left_wrap.setFixedWidth(250)
        bar.addWidget(left_wrap)

        # Center Chamfered Tagline / Status Banner
        banner = ChamferedPanel(chamfer=10, glow_alpha=155)
        banner.setFixedHeight(40)
        banner_layout = QHBoxLayout(banner)
        banner_layout.setContentsMargins(20, 4, 20, 4)
        self.header_status_lbl = QLabel("Always here. Always listening. Always assisting.")
        self.header_status_lbl.setAlignment(Qt.AlignCenter)
        self.header_status_lbl.setStyleSheet("font-size: 13px; color: #D8F3FF; font-weight: 500;")
        banner_layout.addWidget(self.header_status_lbl)
        bar.addWidget(banner, 1)

        # Right Clock + Window Controls
        right_wrap = QWidget()
        right_wrap.setFixedWidth(280)
        right_row = QHBoxLayout(right_wrap)
        right_row.setContentsMargins(0, 0, 0, 0)
        right_row.setSpacing(10)

        clock_col = QVBoxLayout()
        clock_col.setSpacing(0)
        self.clock_time_lbl = QLabel("00:00:00")
        self.clock_time_lbl.setAlignment(Qt.AlignRight)
        self.clock_time_lbl.setStyleSheet("font-size: 17px; font-weight: 700; color: #F0F9FF;")
        self.clock_date_lbl = QLabel("")
        self.clock_date_lbl.setAlignment(Qt.AlignRight)
        self.clock_date_lbl.setStyleSheet("font-size: 10px; color: #8BA4C7;")
        clock_col.addWidget(self.clock_time_lbl)
        clock_col.addWidget(self.clock_date_lbl)
        right_row.addLayout(clock_col, 1)

        self.estop_btn = QPushButton("Stop")
        self.estop_btn.setObjectName("DangerBtn")
        self.estop_btn.setToolTip("Emergency Stop all tools and speech")
        self.estop_btn.setFixedHeight(28)
        self.estop_btn.clicked.connect(self._on_emergency_stop)
        right_row.addWidget(self.estop_btn)

        min_btn = QPushButton("—")
        min_btn.setFixedSize(28, 28)
        min_btn.clicked.connect(self.showMinimized)
        max_btn = QPushButton("□")
        max_btn.setFixedSize(28, 28)
        max_btn.clicked.connect(self._toggle_maximize)
        close_btn = QPushButton("✕")
        close_btn.setFixedSize(28, 28)
        close_btn.clicked.connect(self.close)
        right_row.addWidget(min_btn)
        right_row.addWidget(max_btn)
        right_row.addWidget(close_btn)

        bar.addWidget(right_wrap)
        return bar

    def _build_left_column(self) -> QWidget:
        col = QWidget()
        col.setFixedWidth(248)
        layout = QVBoxLayout(col)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        # 1. Navigation Card
        nav_card = ChamferedPanel(chamfer=12, glow_alpha=135)
        nav_layout = QVBoxLayout(nav_card)
        nav_layout.setContentsMargins(10, 10, 10, 10)
        nav_layout.setSpacing(3)

        self.nav_buttons: dict[str, QPushButton] = {}
        nav_icons = {
            "home": "⌂",
            "conversations": "💬",
            "tasks": "☑",
            "automation": "⚙",
            "tools": "🛠",
            "memory": "◫",
            "settings": "⚡",
            "about": "ⓘ",
        }
        for key, label in self.NAV_ITEMS:
            btn = QPushButton(f"  {nav_icons.get(key, '•')}   {label}")
            btn.setObjectName("NavBtn")
            btn.setProperty("active", key == "home")
            btn.clicked.connect(lambda _checked=False, k=key: self._navigate_to(k))
            self.nav_buttons[key] = btn
            nav_layout.addWidget(btn)
        layout.addWidget(nav_card)

        # 2. AI Providers Card
        ai_card = ChamferedPanel(chamfer=12, glow_alpha=135)
        ai_layout = QVBoxLayout(ai_card)
        ai_layout.setContentsMargins(12, 10, 12, 10)
        ai_layout.setSpacing(6)

        ai_hdr = QHBoxLayout()
        ai_title = QLabel("AI Providers")
        ai_title.setObjectName("SectionTitle")
        ai_hdr.addWidget(ai_title)
        ai_hdr.addStretch(1)
        ai_cfg_btn = QPushButton("Configure")
        ai_cfg_btn.setStyleSheet("padding: 2px 8px; font-size: 10px;")
        ai_cfg_btn.clicked.connect(lambda: self._navigate_to("settings"))
        ai_hdr.addWidget(ai_cfg_btn)
        ai_layout.addLayout(ai_hdr)

        self.ollama_dot = QLabel("●")
        self.ollama_dot.setStyleSheet("color: #F59E0B; font-size: 12px;")
        self.ollama_status_lbl = QLabel("Ollama (Local)\nChecking...")
        self.ollama_status_lbl.setStyleSheet("font-size: 11px;")
        row1 = QHBoxLayout()
        row1.addWidget(self.ollama_dot)
        row1.addWidget(self.ollama_status_lbl, 1)
        ai_layout.addLayout(row1)

        ollama_model_row = QHBoxLayout()
        ollama_model_lbl = QLabel("Ollama Model:")
        ollama_model_lbl.setStyleSheet("font-size: 11px; color: #94A3B8;")
        self.ollama_model_sidebar = QComboBox()
        self.ollama_model_sidebar.setMinimumWidth(110)
        if self.controller.settings.ai.ollama_model:
            self.ollama_model_sidebar.addItem(self.controller.settings.ai.ollama_model)
        self.ollama_model_sidebar.currentTextChanged.connect(self._on_sidebar_ollama_model_changed)
        refresh_ollama_btn = QPushButton("↻")
        refresh_ollama_btn.setFixedSize(26, 26)
        refresh_ollama_btn.setToolTip("Refresh local Ollama models")
        refresh_ollama_btn.clicked.connect(self._refresh_provider_health)
        ollama_model_row.addWidget(ollama_model_lbl)
        ollama_model_row.addWidget(self.ollama_model_sidebar, 1)
        ollama_model_row.addWidget(refresh_ollama_btn)
        ai_layout.addLayout(ollama_model_row)

        self.gemini_dot = QLabel("●")
        self.gemini_dot.setStyleSheet("color: #F59E0B; font-size: 12px;")
        self.gemini_status_lbl = QLabel("Gemini (Cloud)\nChecking...")
        self.gemini_status_lbl.setStyleSheet("font-size: 11px;")
        row2 = QHBoxLayout()
        row2.addWidget(self.gemini_dot)
        row2.addWidget(self.gemini_status_lbl, 1)
        ai_layout.addLayout(row2)

        router_row = QHBoxLayout()
        router_lbl = QLabel("Model Router:")
        router_lbl.setStyleSheet("font-size: 11px; color: #94A3B8;")
        self.provider_combo = QComboBox()
        self.provider_combo.addItems(["auto", "local", "cloud"])
        self.provider_combo.setCurrentText(self.controller.settings.ai.routing_mode)
        self.provider_combo.currentTextChanged.connect(self._on_router_changed)
        router_row.addWidget(router_lbl)
        router_row.addWidget(self.provider_combo, 1)
        ai_layout.addLayout(router_row)
        layout.addWidget(ai_card)

        # 3. System Resources Card
        sys_card = ChamferedPanel(chamfer=12, glow_alpha=135)
        sys_layout = QVBoxLayout(sys_card)
        sys_layout.setContentsMargins(12, 10, 12, 10)
        sys_layout.setSpacing(6)

        sys_title = QLabel("System Resources")
        sys_title.setObjectName("SectionTitle")
        sys_layout.addWidget(sys_title)

        gauges_row = QHBoxLayout()
        gauges_row.setSpacing(4)
        self.cpu_gauge = CircularGaugeWidget("CPU", QColor(16, 185, 129))
        self.ram_gauge = CircularGaugeWidget("RAM", QColor(0, 229, 255))
        self.disk_gauge = CircularGaugeWidget("DISK", QColor(56, 189, 248))
        gauges_row.addWidget(self.cpu_gauge)
        gauges_row.addWidget(self.ram_gauge)
        gauges_row.addWidget(self.disk_gauge)
        sys_layout.addLayout(gauges_row)

        self.sparkline = SparklineWidget()
        sys_layout.addWidget(self.sparkline)
        self.sys_detail_lbl = QLabel("16 GB RAM · Windows Host")
        self.sys_detail_lbl.setObjectName("MutedText")
        self.sys_detail_lbl.setAlignment(Qt.AlignCenter)
        sys_layout.addWidget(self.sys_detail_lbl)

        layout.addWidget(sys_card)
        return col

    def _build_center_column(self) -> QWidget:
        col = QWidget()
        layout = QVBoxLayout(col)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_home_page())          # 0: home
        self.pages.addWidget(self._build_conversations_page()) # 1: conversations
        self.pages.addWidget(self._build_tasks_page())         # 2: tasks
        self.pages.addWidget(self._build_automation_page())    # 3: automation
        self.pages.addWidget(self._build_tools_page())         # 4: tools
        self.pages.addWidget(self._build_memory_page())        # 5: memory
        self.pages.addWidget(self._build_settings_page())      # 6: settings
        self.pages.addWidget(self._build_about_page())         # 7: about
        layout.addWidget(self.pages, 1)

        self.bottom_dock = self._build_bottom_dock()
        layout.addWidget(self.bottom_dock)
        return col

    def _build_home_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.orb = IntelligenceOrbWidget(fps=self.controller.settings.ui.orb_fps)
        layout.addWidget(self.orb, 1)

        # Live Holographic Response & Hearing Overlay right below the Orb
        self.home_feed_card = ChamferedPanel(chamfer=10, glow_alpha=130)
        feed_layout = QVBoxLayout(self.home_feed_card)
        feed_layout.setContentsMargins(14, 8, 14, 8)
        feed_layout.setSpacing(4)

        feed_hdr = QHBoxLayout()
        self.home_heard_lbl = QLabel("Ready — type a message, switch to Command, or press Talk to speak.")
        self.home_heard_lbl.setStyleSheet("font-size: 11px; color: #7DD3FC; font-weight: 600;")
        self.home_heard_lbl.setWordWrap(True)
        feed_hdr.addWidget(self.home_heard_lbl, 1)

        full_chat_btn = QPushButton("Open Full Chat")
        full_chat_btn.setStyleSheet("padding: 2px 9px; font-size: 10px;")
        full_chat_btn.clicked.connect(lambda: self._navigate_to("conversations"))
        feed_hdr.addWidget(full_chat_btn)
        feed_layout.addLayout(feed_hdr)

        self.home_reply_view = QTextEdit()
        self.home_reply_view.setReadOnly(True)
        self.home_reply_view.setMaximumHeight(130)
        self.home_reply_view.setPlaceholderText("JARVIS responses and verified command outcomes appear here immediately...")
        feed_layout.addWidget(self.home_reply_view)

        layout.addWidget(self.home_feed_card)
        return page

    def _build_bottom_dock(self) -> ChamferedPanel:
        dock = ChamferedPanel(chamfer=14, glow_alpha=170)
        dock_layout = QVBoxLayout(dock)
        dock_layout.setContentsMargins(16, 10, 16, 10)
        dock_layout.setSpacing(8)

        # Row 1: Mirrored waveforms + live voice status label
        wave_row = QHBoxLayout()
        wave_row.setSpacing(10)
        self.wave_left = AudioWaveformWidget(mirror_left=True)
        self.dock_status_lbl = QLabel("Ready")
        self.dock_status_lbl.setAlignment(Qt.AlignCenter)
        self.dock_status_lbl.setMinimumWidth(180)
        self.dock_status_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #BAE6FD;")
        self.wave_right = AudioWaveformWidget(mirror_left=False)
        wave_row.addWidget(self.wave_left, 1)
        wave_row.addWidget(self.dock_status_lbl)
        wave_row.addWidget(self.wave_right, 1)
        dock_layout.addLayout(wave_row)

        # Row 2: Input bar + Hero Microphone Orb Button + Send / Interrupt
        input_row = QHBoxLayout()
        input_row.setSpacing(8)

        attach_btn = QPushButton("📎")
        attach_btn.setToolTip("Attach image, PDF, or text document")
        attach_btn.setFixedSize(36, 36)
        attach_btn.clicked.connect(self._on_attach_file)

        self.prompt_input = QLineEdit()
        self.prompt_input.setPlaceholderText("How can I help you today?")
        self.prompt_input.setMinimumHeight(36)
        self.prompt_input.returnPressed.connect(self._on_send_text)

        self.mic_btn = QPushButton("🎙")
        self.mic_btn.setCheckable(True)
        self.mic_btn.setFixedSize(48, 48)
        self.mic_btn.setToolTip("Click to start/stop listening")
        self.mic_btn.setStyleSheet(
            "QPushButton { border-radius: 24px; font-size: 20px; background-color: #072146; border: 2px solid #00E5FF; }"
            "QPushButton:checked { background-color: #065F46; border: 2px solid #34D399; }"
        )
        self.mic_btn.clicked.connect(self._on_toggle_mic)

        send_btn = QPushButton("➤")
        send_btn.setObjectName("PrimaryBtn")
        send_btn.setFixedSize(40, 36)
        send_btn.setToolTip("Send message or command")
        send_btn.clicked.connect(self._on_send_text)

        self.interrupt_btn = QPushButton("Mute")
        self.interrupt_btn.setFixedHeight(36)
        self.interrupt_btn.setToolTip("Interrupt speech / cancel current generation")
        self.interrupt_btn.clicked.connect(self.controller.interrupt_all)

        input_row.addWidget(attach_btn)
        input_row.addWidget(self.prompt_input, 1)
        input_row.addWidget(self.mic_btn)
        input_row.addWidget(send_btn)
        input_row.addWidget(self.interrupt_btn)
        dock_layout.addLayout(input_row)

        # Row 3: Talk / Type / Command Mode Tabs
        mode_row = QHBoxLayout()
        mode_row.addStretch(1)
        self.mode_buttons: dict[str, QPushButton] = {}
        for mode_id, label in [("talk", "🎙 Talk"), ("type", "⌨ Type"), ("command", "⚡ Command")]:
            btn = QPushButton(label)
            btn.setObjectName("ModeTabBtn")
            btn.setProperty("active", mode_id == self._input_mode)
            btn.clicked.connect(lambda _c=False, m=mode_id: self._set_input_mode(m))
            self.mode_buttons[mode_id] = btn
            mode_row.addWidget(btn)
        mode_row.addStretch(1)
        dock_layout.addLayout(mode_row)

        return dock

    def _build_right_column(self) -> QWidget:
        col = QWidget()
        col.setFixedWidth(276)
        layout = QVBoxLayout(col)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        # 1. Active Tasks Card
        tasks_card = ChamferedPanel(chamfer=12, glow_alpha=135)
        t_layout = QVBoxLayout(tasks_card)
        t_layout.setContentsMargins(12, 10, 12, 10)
        t_layout.setSpacing(6)

        t_hdr = QHBoxLayout()
        t_title = QLabel("Active Tasks")
        t_title.setObjectName("SectionTitle")
        self.active_task_count_lbl = QLabel("0")
        self.active_task_count_lbl.setStyleSheet(
            "background: rgba(0,180,255,45); border: 1px solid #00B4FF; border-radius: 9px; padding: 1px 7px; font-size: 11px;"
        )
        t_hdr.addWidget(t_title)
        t_hdr.addStretch(1)
        t_hdr.addWidget(self.active_task_count_lbl)
        t_layout.addLayout(t_hdr)

        t_body = QHBoxLayout()
        self.task_ring = TaskProgressRing()
        t_info = QVBoxLayout()
        t_info.setSpacing(3)
        self.active_task_name_lbl = QLabel("No active tasks")
        self.active_task_name_lbl.setStyleSheet("font-size: 12px; font-weight: 600;")
        self.active_task_name_lbl.setWordWrap(True)
        self.active_task_state_lbl = QLabel("Standby")
        self.active_task_state_lbl.setStyleSheet("font-size: 11px; color: #34D399;")
        self.active_task_bar = QProgressBar()
        self.active_task_bar.setValue(0)
        t_info.addWidget(self.active_task_name_lbl)
        t_info.addWidget(self.active_task_state_lbl)
        t_info.addWidget(self.active_task_bar)
        t_body.addWidget(self.task_ring)
        t_body.addLayout(t_info, 1)
        t_layout.addLayout(t_body)

        t_btns = QHBoxLayout()
        cancel_task_btn = QPushButton("Stop Task")
        cancel_task_btn.setStyleSheet("padding: 3px 8px; font-size: 11px;")
        cancel_task_btn.clicked.connect(self._cancel_active_task)
        view_tasks_btn = QPushButton("Open Tasks")
        view_tasks_btn.setStyleSheet("padding: 3px 8px; font-size: 11px;")
        view_tasks_btn.clicked.connect(lambda: self._navigate_to("tasks"))
        t_btns.addWidget(cancel_task_btn)
        t_btns.addWidget(view_tasks_btn)
        t_layout.addLayout(t_btns)
        layout.addWidget(tasks_card)

        # 2. Recent Activity Card
        act_card = ChamferedPanel(chamfer=12, glow_alpha=135)
        a_layout = QVBoxLayout(act_card)
        a_layout.setContentsMargins(12, 10, 12, 10)
        a_layout.setSpacing(6)

        a_hdr = QHBoxLayout()
        a_title = QLabel("Recent Activity")
        a_title.setObjectName("SectionTitle")
        view_all_btn = QPushButton("View All →")
        view_all_btn.setStyleSheet("border: none; background: transparent; color: #38BDF8; font-size: 11px; padding: 0;")
        view_all_btn.clicked.connect(lambda: self._navigate_to("tools"))
        a_hdr.addWidget(a_title)
        a_hdr.addStretch(1)
        a_hdr.addWidget(view_all_btn)
        a_layout.addLayout(a_hdr)

        self.activity_list = QListWidget()
        self.activity_list.setStyleSheet("border: none; background: transparent; padding: 0; font-size: 11px;")
        a_layout.addWidget(self.activity_list, 1)
        layout.addWidget(act_card, 1)

        # 3. Quick Actions Card
        qa_card = ChamferedPanel(chamfer=12, glow_alpha=135)
        qa_layout = QVBoxLayout(qa_card)
        qa_layout.setContentsMargins(12, 10, 12, 10)
        qa_layout.setSpacing(6)

        qa_title = QLabel("Quick Actions")
        qa_title.setObjectName("SectionTitle")
        qa_layout.addWidget(qa_title)

        grid = QGridLayout()
        grid.setSpacing(6)
        actions = [
            ("🎙\nVoice", lambda: self.mic_btn.click()),
            ("👁\nSee Screen", self._quick_see_screen),
            ("📁\nFiles", self._quick_open_workspace),
            ("🌐\nSearch", self._quick_web_search),
            ("▶\nTasks", lambda: self._navigate_to("tasks")),
            ("◧\nSnap Left", lambda: self.controller.submit_user_message("snap window left", speak_reply=False, force_command_mode=True)),
            ("🌙\nTheme", lambda: self.controller.submit_user_message("toggle dark mode", speak_reply=False, force_command_mode=True)),
            ("🛡\nAutonomy", self._cycle_autonomy_mode),
        ]
        for idx, (text, handler) in enumerate(actions):
            btn = QPushButton(text)
            btn.setObjectName("QuickActionTile")
            btn.setMinimumHeight(46)
            btn.clicked.connect(handler)
            grid.addWidget(btn, idx // 4, idx % 4)
        qa_layout.addLayout(grid)
        layout.addWidget(qa_card)

        # 4. Voice Status Card
        voice_card = ChamferedPanel(chamfer=12, glow_alpha=135)
        v_layout = QVBoxLayout(voice_card)
        v_layout.setContentsMargins(12, 10, 12, 10)
        v_layout.setSpacing(6)

        v_hdr = QHBoxLayout()
        v_title = QLabel("Voice Status")
        v_title.setObjectName("SectionTitle")
        self.voice_active_pill = QPushButton("Active" if self.controller.settings.voice.enabled else "Muted")
        self.voice_active_pill.setCheckable(True)
        self.voice_active_pill.setChecked(self.controller.settings.voice.enabled)
        self.voice_active_pill.setStyleSheet(
            "QPushButton { padding: 2px 10px; border-radius: 10px; font-size: 11px; border: 1px solid #10B981; color: #34D399; }"
            "QPushButton:!checked { border: 1px solid #EF4444; color: #FCA5A5; }"
        )
        self.voice_active_pill.toggled.connect(self._on_voice_enabled_toggled)
        v_hdr.addWidget(v_title)
        v_hdr.addStretch(1)
        v_hdr.addWidget(self.voice_active_pill)
        v_layout.addLayout(v_hdr)

        vol_row = QHBoxLayout()
        vol_row.addWidget(QLabel("Rate"))
        self.voice_rate_slider = QSlider(Qt.Horizontal)
        self.voice_rate_slider.setRange(60, 180)
        self.voice_rate_slider.setValue(int(self.controller.settings.voice.speech_rate * 100))
        self.voice_rate_slider.valueChanged.connect(self._on_voice_rate_changed)
        vol_row.addWidget(self.voice_rate_slider, 1)
        v_layout.addLayout(vol_row)

        prof_row = QHBoxLayout()
        prof_row.addWidget(QLabel("Voice Profile:"))
        self.voice_profile_combo = QComboBox()
        self.voice_profile_combo.addItems(["auto", "sapi5", "piper", "kokoro"])
        self.voice_profile_combo.setCurrentText(self.controller.settings.voice.tts_engine)
        self.voice_profile_combo.currentTextChanged.connect(self._on_voice_engine_changed)
        test_spk_btn = QPushButton("Test")
        test_spk_btn.setToolTip("Test speaker voice output")
        test_spk_btn.setStyleSheet("padding: 3px 8px; font-size: 11px;")
        test_spk_btn.clicked.connect(self._test_speaker_quick)
        prof_row.addWidget(self.voice_profile_combo, 1)
        prof_row.addWidget(test_spk_btn)
        v_layout.addLayout(prof_row)

        layout.addWidget(voice_card)
        return col

    # --- Secondary Stacked Pages (All Functional) ---

    def _build_conversations_page(self) -> QWidget:
        panel = ChamferedPanel(chamfer=12, glow_alpha=140)
        layout = QHBoxLayout(panel)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)

        left = QVBoxLayout()
        new_btn = QPushButton("+ New Conversation")
        new_btn.setObjectName("PrimaryBtn")
        new_btn.clicked.connect(self._on_new_conversation)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search conversation history...")
        self.search_input.textChanged.connect(self._on_search_history)
        self.conv_list = QListWidget()
        self.conv_list.itemClicked.connect(self._on_conversation_selected)
        left.addWidget(new_btn)
        left.addWidget(self.search_input)
        left.addWidget(self.conv_list, 1)

        left_wrap = QWidget()
        left_wrap.setFixedWidth(220)
        left_wrap.setLayout(left)
        layout.addWidget(left_wrap)

        self.chat_view = QTextEdit()
        self.chat_view.setReadOnly(True)
        layout.addWidget(self.chat_view, 1)
        return panel

    def _build_tasks_page(self) -> QWidget:
        panel = ChamferedPanel(chamfer=12, glow_alpha=140)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        hdr = QHBoxLayout()
        t = QLabel("Autonomous Task Queue & Execution History")
        t.setObjectName("SectionTitle")
        hdr.addWidget(t)
        hdr.addStretch(1)
        run_btn = QPushButton("Run Quick Diagnostic Task")
        run_btn.setObjectName("PrimaryBtn")
        run_btn.clicked.connect(self._run_sample_diagnostic_task)
        hdr.addWidget(run_btn)
        layout.addLayout(hdr)

        self.tasks_list = QListWidget()
        layout.addWidget(self.tasks_list, 1)
        return panel

    def _build_automation_page(self) -> QWidget:
        panel = ChamferedPanel(chamfer=12, glow_alpha=140)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        hdr = QHBoxLayout()
        t = QLabel("Background Automation & Scheduled Jobs")
        t.setObjectName("SectionTitle")
        hdr.addWidget(t)
        hdr.addStretch(1)
        add_btn = QPushButton("+ Add Health Check Job")
        add_btn.setObjectName("PrimaryBtn")
        add_btn.clicked.connect(self._add_scheduled_job)
        hdr.addWidget(add_btn)
        layout.addLayout(hdr)

        self.automation_list = QListWidget()
        layout.addWidget(self.automation_list, 1)
        return panel

    def _build_tools_page(self) -> QWidget:
        panel = ChamferedPanel(chamfer=12, glow_alpha=140)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        t1 = QLabel("Registered Desktop & Developer Tools")
        t1.setObjectName("SectionTitle")
        layout.addWidget(t1)

        tools_list = QListWidget()
        for tool in self.controller.registry.list_tools():
            tools_list.addItem(f"{tool.tool_id} [{tool.permission_level.value}] — {tool.description}")
        tools_list.setMaximumHeight(190)
        layout.addWidget(tools_list)

        hdr2 = QHBoxLayout()
        t2 = QLabel("Security & Execution Audit Logs")
        t2.setObjectName("SectionTitle")
        ref_btn = QPushButton("Refresh")
        ref_btn.clicked.connect(self._refresh_audit_logs)
        hdr2.addWidget(t2)
        hdr2.addStretch(1)
        hdr2.addWidget(ref_btn)
        layout.addLayout(hdr2)

        self.audit_list = QListWidget()
        layout.addWidget(self.audit_list, 1)
        return panel

    def _build_memory_page(self) -> QWidget:
        panel = ChamferedPanel(chamfer=12, glow_alpha=140)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        t = QLabel("Persistent SQLite Memory & Confirmed Context")
        t.setObjectName("SectionTitle")
        layout.addWidget(t)

        self.memory_list = QListWidget()
        layout.addWidget(self.memory_list, 1)

        add_row = QHBoxLayout()
        self.mem_input = QLineEdit()
        self.mem_input.setPlaceholderText("Add confirmed user preference or project fact...")
        add_btn = QPushButton("Save Fact")
        add_btn.setObjectName("PrimaryBtn")
        add_btn.clicked.connect(self._on_add_memory)
        del_btn = QPushButton("Delete Selected")
        del_btn.clicked.connect(self._on_delete_memory)
        add_row.addWidget(self.mem_input, 1)
        add_row.addWidget(add_btn)
        add_row.addWidget(del_btn)
        layout.addLayout(add_row)
        return panel

    def _build_settings_page(self) -> QWidget:
        panel = ChamferedPanel(chamfer=12, glow_alpha=140)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 14, 16, 14)
        t = QLabel("JARVIS System Configuration & Credentials")
        t.setObjectName("SectionTitle")
        layout.addWidget(t)

        self.settings_panel = SettingsPanel(
            self.controller,
            on_saved=self._on_settings_saved_inline,
        )
        layout.addWidget(self.settings_panel, 1)
        return panel

    def _build_about_page(self) -> QWidget:
        panel = ChamferedPanel(chamfer=12, glow_alpha=140)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)

        title = QLabel("PROJECT JARVIS — Desktop Intelligence Architecture")
        title.setStyleSheet("font-size: 16px; font-weight: 700; color: #00E5FF;")
        layout.addWidget(title)

        info = QLabel(
            f"Runtime: Native Python {sys.version.split()[0]} + PySide6\n"
            f"Persistent Data Directory: {self.controller.paths.root}\n"
            f"SQLite Database: {self.controller.db.db_path}\n"
            f"Workspace Sandbox: {self.controller.paths.workspace}\n\n"
            "Subsystems:\n"
            "• Hybrid AI Router (Local Ollama + Cloud Gemini)\n"
            "• Local Voice Engine (sounddevice + VAD + faster-whisper + Piper/SAPI5)\n"
            "• Security Policy Engine (Allowlists, Denylists, Approvals, Emergency Stop)\n"
            "• Autonomous Task Orchestrator & Developer Intelligence Skill"
        )
        info.setWordWrap(True)
        info.setStyleSheet("line-height: 1.5; color: #CBD5E1;")
        layout.addWidget(info)
        layout.addStretch(1)
        return panel

    # --- Navigation & Tray ---

    def _navigate_to(self, key: str) -> None:
        idx = [k for k, _ in self.NAV_ITEMS].index(key)
        self.pages.setCurrentIndex(idx)
        for k, btn in self.nav_buttons.items():
            btn.setProperty("active", k == key)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        # Keep bottom dock visible on Home & Conversations
        self.bottom_dock.setVisible(key in {"home", "conversations"})

    def _toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_icon = None
            return
        self.tray_icon = QSystemTrayIcon(self.windowIcon(), self)
        menu = QMenu(self)

        show_act = QAction("Show JARVIS", self)
        show_act.triggered.connect(self.bring_to_front)
        mic_act = QAction("Toggle Microphone", self)
        mic_act.triggered.connect(lambda: self.mic_btn.click())
        stop_act = QAction("Interrupt Speech", self)
        stop_act.triggered.connect(self.controller.interrupt_all)
        quit_act = QAction("Quit JARVIS", self)
        quit_act.triggered.connect(self.quit_gracefully)

        menu.addAction(show_act)
        menu.addAction(mic_act)
        menu.addAction(stop_act)
        menu.addSeparator()
        menu.addAction(quit_act)

        self.tray_icon.setContextMenu(menu)
        self.tray_icon.activated.connect(
            lambda reason: self.bring_to_front()
            if reason == QSystemTrayIcon.DoubleClick
            else None
        )
        self.tray_icon.show()

    def bring_to_front(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _register_window_shortcuts(self) -> None:
        self._sc_voice = QShortcut(QKeySequence("Ctrl+Space"), self)
        self._sc_voice.activated.connect(lambda: self.mic_btn.click())
        self._sc_vision = QShortcut(QKeySequence("Ctrl+Shift+V"), self)
        self._sc_vision.activated.connect(self._quick_see_screen)
        self._sc_panic = QShortcut(QKeySequence("Ctrl+Alt+Esc"), self)
        self._sc_panic.activated.connect(self._on_emergency_stop)

    def _quick_see_screen(self) -> None:
        self.controller.submit_user_message(
            "Look at my screen and summarize what is open or if there are any issues.",
            speak_reply=self.controller.settings.voice.enabled,
        )

    def _cycle_autonomy_mode(self) -> None:
        order = ["balanced", "god_mode", "safe"]
        cur = self.controller.settings.security.autonomy_mode
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "balanced"
        updated = deepcopy(self.controller.settings)
        updated.security.autonomy_mode = nxt
        self.controller.apply_settings(updated)
        label = {"safe": "Safe", "balanced": "Balanced", "god_mode": "God Mode"}.get(nxt, nxt)
        self.home_heard_lbl.setText(f"Autonomy Profile switched to: {label}")
        self.dock_status_lbl.setText(f"Security profile: {label}")

    def quit_gracefully(self) -> None:
        self._force_quit = True
        self.close()

    def closeEvent(self, event) -> None:  # noqa: N802
        if (
            not self._force_quit
            and self.controller.settings.ui.minimize_to_tray
            and getattr(self, "tray_icon", None) is not None
        ):
            event.ignore()
            self.hide()
            self.tray_icon.showMessage(
                "JARVIS",
                "JARVIS remains active in the system tray.",
                QSystemTrayIcon.Information,
                2000,
            )
            return

        self.controller.shutdown()
        if getattr(self, "tray_icon", None) is not None:
            self.tray_icon.hide()
        event.accept()
        QApplication.quit()

    # --- Live Timers & Updates ---

    def _update_clock(self) -> None:
        now = datetime.now()
        self.clock_time_lbl.setText(now.strftime("%H:%M:%S"))
        self.clock_date_lbl.setText(now.strftime("%a, %b %d, %Y"))

    def _tick_waveform(self) -> None:
        self._wave_phase = (self._wave_phase + 0.12) % 628.0
        active = self._current_orb_state in {OrbState.LISTENING, OrbState.SPEAKING}
        lvl = (
            max(self._voice_level, 0.45)
            if self._current_orb_state == OrbState.SPEAKING
            else self._voice_level
        )
        self.wave_left.update_wave(lvl, active, self._wave_phase)
        self.wave_right.update_wave(lvl, active, self._wave_phase)
        self._voice_level *= 0.85

    def _refresh_system_metrics(self) -> None:
        m = self.controller.monitor.sample()
        self.cpu_gauge.set_value(m.cpu_percent, "CPU")
        self.ram_gauge.set_value(m.ram_percent, "RAM")
        if m.battery_percent is not None:
            self.disk_gauge.set_value(m.battery_percent, "BAT")
        else:
            self.disk_gauge.set_value(min(100.0, max(5.0, 100.0 - (m.disk_free_gb / 5.0))), "DISK")
        self.sparkline.push(m.cpu_percent)
        self.sys_detail_lbl.setText(
            f"RAM {m.ram_used_gb:.1f}/{m.ram_total_gb:.0f} GB · Disk {m.disk_free_gb:.0f} GB Free"
        )

    def _refresh_provider_health(self) -> None:
        def _probe() -> None:
            snap = self.controller.router.status_snapshot()
            self.bridge.health_snapshot_signal.emit(snap)

        threading.Thread(target=_probe, daemon=True).start()

    def _apply_provider_health(self, snap: dict) -> None:
        ollama = snap.get("ollama")
        gemini = snap.get("gemini")
        if ollama:
            if ollama.available:
                self.ollama_dot.setStyleSheet("color: #10B981; font-size: 12px;")
                self.ollama_status_lbl.setText(f"Ollama (Local)\n{ollama.active_model}")
            else:
                self.ollama_dot.setStyleSheet("color: #EF4444; font-size: 12px;")
                self.ollama_status_lbl.setText("Ollama (Local)\nOffline")

            # Sync sidebar Ollama model dropdown without firing change signals
            models = [str(m) for m in (ollama.models or []) if str(m).strip()]
            configured = self.controller.settings.ai.ollama_model.strip()
            selected = configured if configured in models else (ollama.active_model or configured)
            self.ollama_model_sidebar.blockSignals(True)
            self.ollama_model_sidebar.clear()
            if models:
                self.ollama_model_sidebar.addItems(models)
                if selected and selected in models:
                    self.ollama_model_sidebar.setCurrentText(selected)
            elif selected:
                self.ollama_model_sidebar.addItem(selected)
            else:
                self.ollama_model_sidebar.addItem("No models")
            self.ollama_model_sidebar.blockSignals(False)

        if gemini:
            if gemini.available:
                self.gemini_dot.setStyleSheet("color: #10B981; font-size: 12px;")
                self.gemini_status_lbl.setText(f"Gemini (Cloud)\nConnected ({gemini.active_model})")
            elif self.controller.gemini.has_api_key():
                self.gemini_dot.setStyleSheet("color: #F59E0B; font-size: 12px;")
                self.gemini_status_lbl.setText("Gemini (Cloud)\nKey saved (Offline)")
            else:
                self.gemini_dot.setStyleSheet("color: #64748B; font-size: 12px;")
                self.gemini_status_lbl.setText("Gemini (Cloud)\nKey not configured")

    # --- Event Slots ---

    def _on_orb_state(self, state: OrbState) -> None:
        if not isinstance(state, OrbState):
            return
        self._current_orb_state = state
        self.orb.set_state(state)
        banner_map = {
            OrbState.IDLE: "Always here. Always listening. Always assisting.",
            OrbState.LISTENING: (
                "Listening continuously — say 'stop listening' to pause."
                if self.controller.settings.voice.continuous_listening
                else "Listening for your voice instruction..."
            ),
            OrbState.PROCESSING: "Processing audio & recognizing speech...",
            OrbState.REASONING: "Reasoning with Hybrid AI...",
            OrbState.SPEAKING: "Speaking response...",
            OrbState.EXECUTING: "Executing verified desktop action...",
            OrbState.APPROVAL: "Security confirmation required...",
            OrbState.ERROR: "Action encountered an issue — check details below.",
        }
        self.header_status_lbl.setText(banner_map.get(state, "Ready"))
        if state == OrbState.IDLE and self.mic_btn.isChecked() and not self.controller.voice_pipeline.is_listening():
            self._on_voice_mode_stopped()

    def _on_voice_mode_stopped(self) -> None:
        self.mic_btn.blockSignals(True)
        self.mic_btn.setChecked(False)
        self.mic_btn.blockSignals(False)
        if self._input_mode == "talk":
            self._set_input_mode("type")

    def _start_auto_voice_mode(self) -> None:
        if not self.controller.voice_pipeline.is_listening():
            self._set_input_mode("talk")

    def _on_voice_level(self, level: float) -> None:
        self._voice_level = level
        self.orb.set_audio_level(level)

    def _on_voice_status(self, status: str, hearing: bool) -> None:
        self.dock_status_lbl.setText(status)
        if hearing:
            self.dock_status_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #34D399;")
        else:
            self.dock_status_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #BAE6FD;")
        self.home_heard_lbl.setText(status)

    def _on_transcript(self, text: str) -> None:
        self.home_heard_lbl.setText(f"Heard: \"{text}\"")
        self.dock_status_lbl.setText("Heard speech — responding...")

    def _on_provider_active(self, provider: str, model: str) -> None:
        self.dock_status_lbl.setText(f"Generating via {provider.upper()} ({model})...")

    def _on_settings_updated(self) -> None:
        self.provider_combo.blockSignals(True)
        self.provider_combo.setCurrentText(self.controller.settings.ai.routing_mode)
        self.provider_combo.blockSignals(False)

        self.voice_active_pill.blockSignals(True)
        self.voice_active_pill.setChecked(self.controller.settings.voice.enabled)
        self.voice_active_pill.setText("Active" if self.controller.settings.voice.enabled else "Muted")
        self.voice_active_pill.blockSignals(False)

        self.voice_rate_slider.blockSignals(True)
        self.voice_rate_slider.setValue(int(self.controller.settings.voice.speech_rate * 100))
        self.voice_rate_slider.blockSignals(False)

        self.voice_profile_combo.blockSignals(True)
        self.voice_profile_combo.setCurrentText(self.controller.settings.voice.tts_engine)
        self.voice_profile_combo.blockSignals(False)

        if hasattr(self, "settings_panel"):
            self.settings_panel.sync_from_controller()
        self._refresh_provider_health()

    def _test_speaker_quick(self) -> None:
        self.dock_status_lbl.setText("Testing speaker output...")
        self.controller.synthesizer.engine_preference = self.voice_profile_combo.currentText()
        self.controller.synthesizer.rate = round(self.voice_rate_slider.value() / 100.0, 2)
        self.controller.synthesizer.speak("JARVIS voice systems online.")

    def _on_settings_saved_inline(self) -> None:
        self._on_settings_updated()
        self.home_heard_lbl.setText("Settings & credentials saved.")
        self._navigate_to("home")

    def _on_sidebar_ollama_model_changed(self, model_name: str) -> None:
        cleaned = model_name.strip()
        if not cleaned or cleaned == "No models":
            return
        self.controller.set_ollama_model(cleaned)
        self.home_heard_lbl.setText(f"Ollama model switched to: {cleaned}")

    def _on_mic_blocked(self, reason: str) -> None:
        self.mic_btn.blockSignals(True)
        self.mic_btn.setChecked(False)
        self.mic_btn.blockSignals(False)
        self._set_input_mode("type")
        self.home_heard_lbl.setText(reason)

        box = QMessageBox(self)
        box.setWindowTitle("Microphone Access Required")
        box.setIcon(QMessageBox.Warning)
        box.setText("JARVIS cannot capture audio from your microphone.")
        box.setInformativeText(
            f"{reason}\n\nPlease ensure Windows Microphone access and 'Let desktop apps access your microphone' are enabled, and select the right microphone in Settings."
        )
        open_win_btn = box.addButton("Open Windows Mic Settings", QMessageBox.ActionRole)
        open_cfg_btn = box.addButton("Voice Settings", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Close)
        box.exec()
        if box.clickedButton() == open_win_btn:
            open_windows_mic_settings()
        elif box.clickedButton() == open_cfg_btn:
            self._navigate_to("settings")
            self.settings_panel.tabs.setCurrentIndex(1)

    # --- Chat & Command Input ---

    def _set_input_mode(self, mode: str) -> None:
        self._input_mode = mode
        for m, btn in self.mode_buttons.items():
            btn.setProperty("active", m == mode)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        if mode == "talk":
            if not self.controller.voice_pipeline.is_listening():
                self.mic_btn.setChecked(True)
                self._on_toggle_mic(True)
        elif mode == "command":
            self.prompt_input.setPlaceholderText("Enter desktop command (e.g. open notepad, take screenshot, system status)...")
            self.prompt_input.setFocus()
        else:
            self.prompt_input.setPlaceholderText("How can I help you today?")
            self.prompt_input.setFocus()

    def _on_toggle_mic(self, checked: bool) -> None:
        if checked:
            perm_status, perm_detail = check_windows_mic_permission()
            if perm_status == "denied":
                self._on_mic_blocked(perm_detail)
                return
            if not discover_input_devices():
                self._on_mic_blocked("No microphone device detected on Windows.")
                return
            started = self.controller.voice_pipeline.start_listening()
            if not started:
                self.mic_btn.blockSignals(True)
                self.mic_btn.setChecked(False)
                self.mic_btn.blockSignals(False)
        else:
            self.controller.voice_pipeline.stop_listening(process_buffer=True)

    def _on_attach_file(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Attach Document or Image",
            str(self.controller.paths.workspace),
            "Supported Files (*.png *.jpg *.jpeg *.pdf *.txt *.md *.py *.json);;All Files (*)",
        )
        if file_path:
            self._pending_attachment = Path(file_path)
            self.home_heard_lbl.setText(f"Attached: {self._pending_attachment.name}")

    def _on_send_text(self) -> None:
        text = self.prompt_input.text().strip()
        if not text and self._pending_attachment is None:
            return
        self.prompt_input.clear()
        attachment = self._pending_attachment
        self._pending_attachment = None
        self.home_heard_lbl.setText(f"You: {text}")
        self.dock_status_lbl.setText("Processing...")
        self.controller.submit_user_message(
            text=text or f"Analyze attached file {attachment.name if attachment else ''}",
            explicit_provider=self.provider_combo.currentText(),
            speak_reply=self.controller.settings.voice.enabled,
            attachment_path=attachment,
            force_command_mode=(self._input_mode == "command"),
        )

    def _append_user_message(self, content: str) -> None:
        self._streaming_open = False
        html = f"<p style='color:#BAE6FD;'><b style='color:#38BDF8;'>You</b>: {self._escape(content)}</p>"
        self.chat_view.append(html)
        self.home_reply_view.clear()
        self.home_reply_view.append(html)

    def _append_stream_token(self, token: str, provider: str, model: str) -> None:
        for view in (self.chat_view, self.home_reply_view):
            cursor = view.textCursor()
            cursor.movePosition(QTextCursor.End)
            if not self._streaming_open:
                cursor.insertHtml(
                    f"<p style='color:#E6F1FF;'><b style='color:#00E5FF;'>JARVIS</b> "
                    f"<span style='color:#64748B;font-size:11px;'>[{provider}:{model}]</span>: "
                )
            cursor.insertText(token)
            view.setTextCursor(cursor)
            view.ensureCursorVisible()
        self._streaming_open = True

    def _finish_assistant_message(self, content: str, provider: str, model: str) -> None:
        if not self._streaming_open:
            html = (
                f"<p style='color:#E6F1FF;'><b style='color:#00E5FF;'>JARVIS</b> "
                f"<span style='color:#64748B;font-size:11px;'>[{provider}:{model}]</span>: {self._escape(content)}</p>"
            )
            self.chat_view.append(html)
            self.home_reply_view.append(html)
        self._streaming_open = False
        self.dock_status_lbl.setText("Ready")
        self._refresh_audit_logs()

    def _append_error_message(self, error: str) -> None:
        self._streaming_open = False
        html = f"<p style='color:#FCA5A5;'><b>Error</b>: {self._escape(error)}</p>"
        self.chat_view.append(html)
        self.home_reply_view.append(html)
        self.dock_status_lbl.setText("Error — see details")

    # --- Sidebar & Card Actions ---

    def _on_router_changed(self, mode: str) -> None:
        updated = deepcopy(self.controller.settings)
        updated.ai.routing_mode = mode
        self.controller.apply_settings(updated)

    def _on_voice_enabled_toggled(self, enabled: bool) -> None:
        self.voice_active_pill.setText("Active" if enabled else "Muted")
        updated = deepcopy(self.controller.settings)
        updated.voice.enabled = enabled
        if not enabled:
            self.controller.interrupt_all()
        self.controller.apply_settings(updated)

    def _on_voice_rate_changed(self, val: int) -> None:
        updated = deepcopy(self.controller.settings)
        updated.voice.speech_rate = round(val / 100.0, 2)
        self.controller.apply_settings(updated)

    def _on_voice_engine_changed(self, engine: str) -> None:
        updated = deepcopy(self.controller.settings)
        updated.voice.tts_engine = engine
        self.controller.apply_settings(updated)

    def _quick_open_workspace(self) -> None:
        ws = self.controller.paths.workspace
        ws.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(ws))  # type: ignore[attr-defined]
        else:
            self._on_attach_file()

    def _quick_web_search(self) -> None:
        url, ok = QInputDialog.getText(
            self,
            "JARVIS Web Fetch",
            "Enter HTTPS URL to read and summarize:",
            text="https://",
        )
        if ok and url.strip().startswith("http"):
            self._navigate_to("home")
            self.controller.submit_user_message(f"fetch url {url.strip()}", speak_reply=False)

    def _cancel_active_task(self) -> None:
        if self._active_task_id:
            self.controller.orchestrator.cancel_task(self._active_task_id)

    def _run_sample_diagnostic_task(self) -> None:
        def _run() -> None:
            task = self.controller.orchestrator.create_task(
                "Inspect Desktop Windows & Workspace",
                [
                    PlannedStep(1, "list_windows", {}, "List open windows"),
                    PlannedStep(2, "search_files", {"query": ""}, "Scan workspace"),
                ],
            )
            self.controller.orchestrator.execute_task(task)

        threading.Thread(target=_run, daemon=True).start()

    def _on_task_updated(self, task: dict) -> None:
        task_id = str(task.get("task_id", ""))
        status = str(task.get("status", "planned"))
        obj = str(task.get("objective", "Task"))
        steps = task.get("steps", [])
        done_steps = sum(1 for s in steps if s.get("status") == "completed")
        total = max(1, len(steps))
        pct = int((done_steps / total) * 100) if status != "completed" else 100

        if status in {"planned", "running"}:
            self._active_task_id = task_id
            self.active_task_count_lbl.setText("1")
            self.active_task_state_lbl.setText("In Progress...")
            self.active_task_state_lbl.setStyleSheet("font-size: 11px; color: #34D399;")
            self.task_ring.set_progress(max(15, pct), QColor(16, 185, 129))
        else:
            self._active_task_id = None
            self.active_task_count_lbl.setText("0")
            self.active_task_state_lbl.setText(status.capitalize())
            color = QColor(0, 229, 255) if status == "completed" else QColor(239, 68, 68)
            self.task_ring.set_progress(100 if status == "completed" else pct, color)

        self.active_task_name_lbl.setText(obj)
        self.active_task_bar.setValue(pct)
        self._refresh_tasks_list()

    def _refresh_tasks_list(self) -> None:
        self.tasks_list.clear()
        for t in self.controller.memory.list_tasks(limit=25):
            self.tasks_list.addItem(f"[{t['status'].upper()}] {t['objective']} — {t['result_summary']}")

    def _seed_recent_activity(self) -> None:
        self.activity_list.clear()
        logs = self.controller.memory.list_audit_logs(limit=6)
        if not logs:
            self.activity_list.addItem("✓ System initialized")
            return
        for row in logs:
            mark = "✓" if row["success"] else "!"
            self.activity_list.addItem(f"{mark} {row['tool_id']} ({row['decision']})")

    def _on_activity_added(self, label: str, status: str, _ts: float) -> None:
        mark = "✓" if status == "ok" else "!"
        self.activity_list.insertItem(0, f"{mark} {label}")
        while self.activity_list.count() > 12:
            self.activity_list.takeItem(self.activity_list.count() - 1)

    def _on_notification(self, level: str, title: str, message: str) -> None:
        self._on_activity_added(f"{title}: {message[:36]}", "ok" if level == "info" else "err", time.time())

    # --- Conversations, Memory, Automation, Audit Helpers ---

    def _refresh_conversations(self) -> None:
        self.conv_list.clear()
        for conv in self.controller.memory.list_conversations():
            item = QListWidgetItem(conv["title"])
            item.setData(Qt.UserRole, conv["id"])
            self.conv_list.addItem(item)
        self._load_active_conversation()

    def _load_active_conversation(self) -> None:
        self.chat_view.clear()
        msgs = self.controller.memory.get_messages(self.controller.active_conversation_id)
        for msg in msgs:
            role = msg["role"]
            content = msg["content"]
            if role == "user":
                self.chat_view.append(
                    f"<p style='color:#BAE6FD;'><b style='color:#38BDF8;'>You</b>: {self._escape(content)}</p>"
                )
            else:
                self.chat_view.append(
                    f"<p style='color:#E6F1FF;'><b style='color:#00E5FF;'>JARVIS</b> "
                    f"<span style='color:#64748B;font-size:11px;'>[{msg.get('provider','')}]</span>: {self._escape(content)}</p>"
                )

    def _on_new_conversation(self) -> None:
        self.controller.new_conversation()
        self._refresh_conversations()

    def _on_conversation_selected(self, item: QListWidgetItem) -> None:
        conv_id = item.data(Qt.UserRole)
        if conv_id:
            self.controller.select_conversation(str(conv_id))
            self._load_active_conversation()

    def _on_search_history(self, text: str) -> None:
        if not text.strip():
            self._refresh_conversations()
            return
        self.conv_list.clear()
        for row in self.controller.memory.search_history(text):
            item = QListWidgetItem(f"{row['conversation_title']}: {row['content'][:32]}")
            item.setData(Qt.UserRole, row["conversation_id"])
            self.conv_list.addItem(item)

    def _refresh_memories(self) -> None:
        self.memory_list.clear()
        for entry in self.controller.memory.list_memories():
            status = "Confirmed" if entry.confirmed else "Inferred"
            item = QListWidgetItem(f"[{entry.category.value} · {status}] {entry.content}")
            item.setData(Qt.UserRole, entry.id)
            self.memory_list.addItem(item)

    def _on_add_memory(self) -> None:
        text = self.mem_input.text().strip()
        if not text:
            return
        self.controller.memory.add_memory(
            content=text,
            category=MemoryCategory.LONG_TERM,
            project=self.controller.settings.memory.active_project,
            source="user",
            confirmed=True,
        )
        self.mem_input.clear()
        self._refresh_memories()
        self._on_activity_added("Memory updated", "ok", time.time())

    def _on_delete_memory(self) -> None:
        item = self.memory_list.currentItem()
        if item and item.data(Qt.UserRole):
            self.controller.memory.delete_memory(str(item.data(Qt.UserRole)))
            self._refresh_memories()

    def _refresh_automation_list(self) -> None:
        self.automation_list.clear()
        jobs = self.controller.scheduler.list_jobs()
        if not jobs:
            self.automation_list.addItem("No scheduled jobs configured yet.")
            return
        for job in jobs:
            state = "Enabled" if job.enabled else "Paused"
            self.automation_list.addItem(f"[{state}] {job.name} — every {job.interval_sec}s ({job.action_type})")

    def _add_scheduled_job(self) -> None:
        self.controller.scheduler.add_job("Ollama & System Check", 300, "health_check", {})
        self._refresh_automation_list()
        self._on_activity_added("Automation job added", "ok", time.time())

    def _refresh_audit_logs(self) -> None:
        self.audit_list.clear()
        for row in self.controller.memory.list_audit_logs(limit=40):
            flag = "OK" if row["success"] else "FAIL"
            self.audit_list.addItem(f"[{flag}] {row['tool_id']} ({row['decision']}) -> {row['output_summary'][:70]}")

    def _on_emergency_stop(self) -> None:
        if self.controller.permissions.emergency_stopped:
            self.controller.clear_emergency_stop()
            self.estop_btn.setText("Stop")
            self.estop_btn.setObjectName("DangerBtn")
            self.estop_btn.style().unpolish(self.estop_btn)
            self.estop_btn.style().polish(self.estop_btn)
            self.header_status_lbl.setText("Always here. Always listening. Always assisting.")
        else:
            self.controller.emergency_stop()
            self.estop_btn.setText("Resume")
            self.estop_btn.setObjectName("PrimaryBtn")
            self.estop_btn.style().unpolish(self.estop_btn)
            self.estop_btn.style().polish(self.estop_btn)
            self.header_status_lbl.setText("EMERGENCY STOP ACTIVE — Click 'Resume' to re-enable desktop operations.")

    def _request_approval_blocking(self, tool_id: str, reason: str, arguments: dict) -> bool:
        with self._approval_lock:
            self._approval_event.clear()
            self._approval_result = False
            self.bridge.approval_request_signal.emit(
                tool_id, reason, json.dumps(arguments, indent=2)
            )
            self._approval_event.wait(timeout=60.0)
            return self._approval_result

    def _show_approval_dialog(self, tool_id: str, reason: str, args_json: str) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("JARVIS Security Approval Required")
        box.setIcon(QMessageBox.Warning)
        box.setText(f"Tool '{tool_id}' requires your explicit approval.")
        box.setInformativeText(f"Reason: {reason}\n\nArguments:\n{args_json}")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        self._approval_result = box.exec() == QMessageBox.Yes
        self._approval_event.set()

    @staticmethod
    def _escape(text: str) -> str:
        return (
            text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\n", "<br>")
        )


def launch_desktop_app(
    controller: JarvisController,
    start_minimized: bool = False,
    instance_guard=None,
) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("JARVIS")
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(JARVIS_QSS)

    window = JarvisMainWindow(controller)
    if instance_guard is not None:
        instance_guard.start_activation_listener(lambda: window.bridge.activate_window_signal.emit())

    if not start_minimized:
        window.show()
    elif getattr(window, "tray_icon", None) is None:
        window.showMinimized()

    return app.exec()
