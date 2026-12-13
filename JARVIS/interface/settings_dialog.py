"""Settings and credential configuration panel & dialog with live connection, mic, and voice testing."""
from __future__ import annotations

import threading
from copy import deepcopy
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.assistant import JarvisController
from intelligence.gemini_provider import DEFAULT_GEMINI_MODELS, SECRET_KEY_NAME
from voice.devices import (
    check_windows_mic_permission,
    discover_input_devices,
    open_windows_mic_settings,
    test_microphone_input,
)


class _SettingsSignals(QObject):
    ollama_models_ready = Signal(list, str)
    gemini_models_ready = Signal(list, str)
    connection_test_result = Signal(str, bool, str)
    mic_test_result = Signal(bool, float, str)


class SettingsPanel(QWidget):
    """Reusable settings panel embedded in the HUD Settings page and modal dialog."""

    def __init__(
        self,
        controller: JarvisController,
        on_saved: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller
        self.on_saved = on_saved
        self._signals = _SettingsSignals()
        self._signals.ollama_models_ready.connect(self._apply_discovered_models)
        self._signals.gemini_models_ready.connect(self._apply_discovered_gemini_models)
        self._signals.connection_test_result.connect(self._on_test_result)
        self._signals.mic_test_result.connect(self._on_mic_test_result)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        self._build_ai_tab()
        self._build_voice_tab()
        self._build_memory_security_tab()
        self._build_system_tab()

        footer = QHBoxLayout()
        self.status_label = QLabel("")
        self.status_label.setObjectName("MutedText")
        footer.addWidget(self.status_label, 1)

        save_btn = QPushButton("Save Settings")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self.save_settings)
        footer.addWidget(save_btn)
        root.addLayout(footer)

        # Populate Ollama models asynchronously so opening Settings never stalls the UI
        self._discover_ollama_async()

    def sync_from_controller(self) -> None:
        """Refresh form controls when settings are changed from the sidebar."""
        ai = self.controller.settings.ai
        voice = self.controller.settings.voice
        self.routing_combo.setCurrentText(ai.routing_mode)
        self.ollama_url.setText(ai.ollama_url)
        self.ollama_model_combo.setCurrentText(ai.ollama_model)
        self.gemini_model_combo.setCurrentText(ai.gemini_model)
        self.voice_enabled_cb.setChecked(voice.enabled)
        self.tts_engine_combo.setCurrentText(voice.tts_engine)
        self.speech_rate_spin.setValue(voice.speech_rate)
        self.continuous_cb.setChecked(voice.continuous_listening)
        self.wake_required_cb.setChecked(voice.wake_word_required)
        self.wake_word_input.setText(voice.wake_word)
        self.auto_listen_cb.setChecked(voice.auto_listen_on_start)
        sec = self.controller.settings.security
        self.autonomy_combo.setCurrentText(sec.autonomy_mode)
        self.soft_delete_cb.setChecked(sec.soft_delete_to_trash)

    def _build_ai_tab(self) -> None:
        tab = QWidget()
        form = QFormLayout(tab)
        ai = self.controller.settings.ai

        self.routing_combo = QComboBox()
        self.routing_combo.addItems(["auto", "local", "cloud"])
        self.routing_combo.setCurrentText(ai.routing_mode)
        form.addRow("Routing Mode:", self.routing_combo)

        ollama_row = QHBoxLayout()
        self.ollama_url = QLineEdit(ai.ollama_url)
        test_ollama_btn = QPushButton("Test Ollama")
        test_ollama_btn.clicked.connect(self._test_ollama)
        ollama_row.addWidget(self.ollama_url, 1)
        ollama_row.addWidget(test_ollama_btn)
        form.addRow("Ollama Endpoint:", ollama_row)

        model_row = QHBoxLayout()
        self.ollama_model_combo = QComboBox()
        self.ollama_model_combo.setEditable(True)
        self.ollama_model_combo.addItem(ai.ollama_model)
        self.ollama_model_combo.setCurrentText(ai.ollama_model)
        refresh_btn = QPushButton("Discover Models")
        refresh_btn.clicked.connect(self._discover_ollama_async)
        model_row.addWidget(self.ollama_model_combo, 1)
        model_row.addWidget(refresh_btn)
        form.addRow("Local Ollama Model:", model_row)

        self.unload_local_cb = QCheckBox("Unload idle local models to conserve 16 GB RAM")
        self.unload_local_cb.setChecked(ai.unload_unused_local_models)
        form.addRow("", self.unload_local_cb)

        key_row = QHBoxLayout()
        self.gemini_key_input = QLineEdit()
        self.gemini_key_input.setEchoMode(QLineEdit.Password)
        existing_key = self.controller.credentials.get_secret(
            SECRET_KEY_NAME, env_var="GEMINI_API_KEY"
        )
        if existing_key:
            self.gemini_key_input.setPlaceholderText(
                "Configured in secure store (leave blank to keep existing key)"
            )
        else:
            self.gemini_key_input.setPlaceholderText("Paste Gemini API key (AIza...)")

        self.reveal_key_btn = QPushButton("Show")
        self.reveal_key_btn.setCheckable(True)
        self.reveal_key_btn.toggled.connect(
            lambda checked: self.gemini_key_input.setEchoMode(
                QLineEdit.Normal if checked else QLineEdit.Password
            )
        )
        test_gemini_btn = QPushButton("Test Gemini")
        test_gemini_btn.clicked.connect(self._test_gemini)
        key_row.addWidget(self.gemini_key_input, 1)
        key_row.addWidget(self.reveal_key_btn)
        key_row.addWidget(test_gemini_btn)
        form.addRow("Gemini API Key:", key_row)

        self.gemini_model_combo = QComboBox()
        self.gemini_model_combo.setEditable(True)
        self.gemini_model_combo.addItems(DEFAULT_GEMINI_MODELS)
        self.gemini_model_combo.setCurrentText(ai.gemini_model)
        form.addRow("Gemini Standard Model:", self.gemini_model_combo)

        self.allow_private_cloud_cb = QCheckBox(
            "Allow cloud routing for privacy-flagged queries"
        )
        self.allow_private_cloud_cb.setChecked(ai.allow_cloud_for_private)
        form.addRow("", self.allow_private_cloud_cb)

        self.tabs.addTab(tab, "Hybrid AI")

    def _discover_ollama_async(self) -> None:
        current = self.ollama_model_combo.currentText().strip()
        url = self.ollama_url.text().strip() or "http://127.0.0.1:11434"

        def _work() -> None:
            self.controller.ollama.update_config(url, current)
            models = self.controller.ollama.list_models()
            self._signals.ollama_models_ready.emit(models, current)

        threading.Thread(target=_work, daemon=True).start()

    def _apply_discovered_models(self, models: list, current: str) -> None:
        self.ollama_model_combo.clear()
        self.ollama_model_combo.addItem("")
        if models:
            self.ollama_model_combo.addItems([str(m) for m in models])
        self.ollama_model_combo.setCurrentText(current)

    def _apply_discovered_gemini_models(self, models: list, current: str) -> None:
        self.gemini_model_combo.clear()
        items = [str(m) for m in models] if models else list(DEFAULT_GEMINI_MODELS)
        self.gemini_model_combo.addItems(items)
        if current in items:
            self.gemini_model_combo.setCurrentText(current)
        else:
            self.gemini_model_combo.setCurrentText(items[0])

    def _test_ollama(self) -> None:
        url = self.ollama_url.text().strip() or "http://127.0.0.1:11434"
        self.status_label.setText("Testing Ollama connection...")

        def _work() -> None:
            ok, detail, models = self.controller.test_ollama_connection(url)
            self._signals.ollama_models_ready.emit(
                models, self.ollama_model_combo.currentText().strip()
            )
            self._signals.connection_test_result.emit("Ollama", ok, detail)

        threading.Thread(target=_work, daemon=True).start()

    def _test_gemini(self) -> None:
        candidate = self.gemini_key_input.text().strip()
        current_model = self.gemini_model_combo.currentText().strip()
        self.status_label.setText("Testing Gemini API connection...")

        def _work() -> None:
            ok, detail = self.controller.test_gemini_connection(
                candidate if candidate else None
            )
            if ok:
                models = self.controller.gemini.list_models()
                self._signals.gemini_models_ready.emit(models, current_model)
            self._signals.connection_test_result.emit("Gemini", ok, detail)

        threading.Thread(target=_work, daemon=True).start()

    def _on_test_result(self, provider: str, ok: bool, detail: str) -> None:
        prefix = "OK" if ok else "Failed"
        self.status_label.setText(f"{provider} {prefix}: {detail}")
        if ok:
            QMessageBox.information(self, f"{provider} Connection Verified", detail)
        else:
            QMessageBox.warning(self, f"{provider} Connection Issue", detail)

    def _build_voice_tab(self) -> None:
        tab = QWidget()
        form = QFormLayout(tab)
        voice = self.controller.settings.voice

        self.voice_enabled_cb = QCheckBox("Enable speech synthesis & voice controls")
        self.voice_enabled_cb.setChecked(voice.enabled)
        form.addRow("", self.voice_enabled_cb)

        mic_row = QHBoxLayout()
        self.mic_combo = QComboBox()
        self._populate_mic_devices(voice.microphone_device)
        refresh_mic_btn = QPushButton("Refresh")
        refresh_mic_btn.clicked.connect(
            lambda: self._populate_mic_devices(self.mic_combo.currentText())
        )
        test_mic_btn = QPushButton("Test Mic")
        test_mic_btn.clicked.connect(self._test_microphone)
        perm_btn = QPushButton("Mic Permissions")
        perm_btn.clicked.connect(self._open_mic_permissions)
        mic_row.addWidget(self.mic_combo, 1)
        mic_row.addWidget(refresh_mic_btn)
        mic_row.addWidget(test_mic_btn)
        mic_row.addWidget(perm_btn)
        form.addRow("Microphone:", mic_row)

        perm_status, perm_msg = check_windows_mic_permission()
        self.mic_test_lbl = QLabel(f"Mic status: {perm_msg}")
        self.mic_test_lbl.setWordWrap(True)
        self.mic_test_lbl.setStyleSheet(
            "font-size: 11px; color: #FCA5A5;" if perm_status == "denied" else "font-size: 11px; color: #7DD3FC;"
        )
        form.addRow("", self.mic_test_lbl)

        self.whisper_combo = QComboBox()
        self.whisper_combo.addItems(["tiny.en", "base.en", "small.en"])
        self.whisper_combo.setCurrentText(voice.whisper_model)
        form.addRow("Whisper Model (CPU int8):", self.whisper_combo)

        tts_row = QHBoxLayout()
        self.tts_engine_combo = QComboBox()
        self.tts_engine_combo.addItems(["auto", "sapi5", "piper", "kokoro"])
        self.tts_engine_combo.setCurrentText(voice.tts_engine)
        test_voice_btn = QPushButton("Test Voice")
        test_voice_btn.clicked.connect(self._test_voice_output)
        tts_row.addWidget(self.tts_engine_combo, 1)
        tts_row.addWidget(test_voice_btn)
        form.addRow("Speech Engine:", tts_row)

        self.speech_rate_spin = QDoubleSpinBox()
        self.speech_rate_spin.setRange(0.6, 1.8)
        self.speech_rate_spin.setSingleStep(0.05)
        self.speech_rate_spin.setValue(voice.speech_rate)
        form.addRow("Speech Rate:", self.speech_rate_spin)

        self.interrupt_cb = QCheckBox("Interrupt JARVIS speech immediately when user speaks")
        self.interrupt_cb.setChecked(voice.interrupt_on_speech)
        form.addRow("", self.interrupt_cb)

        self.continuous_cb = QCheckBox(
            "Continuous hands-free Siri mode (keep listening until you say 'stop listening')"
        )
        self.continuous_cb.setChecked(voice.continuous_listening)
        form.addRow("", self.continuous_cb)

        self.wake_required_cb = QCheckBox(
            "Require wake word before acting in continuous Voice Mode"
        )
        self.wake_required_cb.setChecked(voice.wake_word_required)
        form.addRow("", self.wake_required_cb)

        self.wake_word_input = QLineEdit(voice.wake_word)
        self.wake_word_input.setPlaceholderText("jarvis")
        form.addRow("Wake Word:", self.wake_word_input)

        self.auto_listen_cb = QCheckBox("Start Voice Mode automatically when JARVIS launches")
        self.auto_listen_cb.setChecked(voice.auto_listen_on_start)
        form.addRow("", self.auto_listen_cb)

        self.tabs.addTab(tab, "Voice Engine")

    def _populate_mic_devices(self, selected: str) -> None:
        self.mic_combo.clear()
        self.mic_combo.addItem("default")
        for dev in discover_input_devices():
            self.mic_combo.addItem(dev.name)
        self.mic_combo.setCurrentText(selected or "default")

    def _test_microphone(self) -> None:
        selected = self.mic_combo.currentText()
        self.mic_test_lbl.setText("Listening for 0.8s to verify microphone signal — say something...")
        self.status_label.setText("Testing microphone...")

        def _work() -> None:
            ok, rms, msg = test_microphone_input(selected, duration_sec=0.8)
            self._signals.mic_test_result.emit(ok, rms, msg)

        threading.Thread(target=_work, daemon=True).start()

    def _on_mic_test_result(self, ok: bool, _rms: float, msg: str) -> None:
        self.mic_test_lbl.setText(msg)
        self.status_label.setText(msg)
        if not ok:
            box = QMessageBox(self)
            box.setWindowTitle("Microphone Access Check")
            box.setIcon(QMessageBox.Warning)
            box.setText(msg)
            open_btn = box.addButton("Open Windows Mic Settings", QMessageBox.ActionRole)
            box.addButton(QMessageBox.Ok)
            box.exec()
            if box.clickedButton() == open_btn:
                open_windows_mic_settings()
        else:
            QMessageBox.information(self, "Microphone Check", msg)

    def _open_mic_permissions(self) -> None:
        if not open_windows_mic_settings():
            QMessageBox.information(
                self,
                "Windows Microphone Permissions",
                "Open Windows Settings -> Privacy & security -> Microphone and turn ON "
                "'Microphone access' and 'Let desktop apps access your microphone'.",
            )

    def _test_voice_output(self) -> None:
        self.controller.synthesizer.engine_preference = self.tts_engine_combo.currentText()
        self.controller.synthesizer.rate = float(self.speech_rate_spin.value())
        self.controller.synthesizer.speak("JARVIS voice output is online and ready.")
        self.status_label.setText("Playing voice synthesis test...")

    def _build_memory_security_tab(self) -> None:
        tab = QWidget()
        form = QFormLayout(tab)
        mem = self.controller.settings.memory
        sec = self.controller.settings.security

        self.project_input = QLineEdit(mem.active_project)
        form.addRow("Active Project Scope:", self.project_input)

        self.retention_spin = QSpinBox()
        self.retention_spin.setRange(1, 3650)
        self.retention_spin.setValue(mem.retention_days)
        form.addRow("History Retention (days):", self.retention_spin)

        self.autonomy_combo = QComboBox()
        self.autonomy_combo.addItems(["balanced", "god_mode", "safe"])
        self.autonomy_combo.setCurrentText(sec.autonomy_mode)
        self.autonomy_combo.setToolTip(
            "safe: ask before non-readonly actions | balanced: ask outside workspace | god_mode: autonomous except lock/empty-bin/installs"
        )
        form.addRow("Autonomy Profile:", self.autonomy_combo)

        self.soft_delete_cb = QCheckBox(
            "Move deleted files to Recycle Bin instead of permanent delete"
        )
        self.soft_delete_cb.setChecked(sec.soft_delete_to_trash)
        form.addRow("", self.soft_delete_cb)

        self.approval_ps_cb = QCheckBox(
            "Require approval for non-allowlisted PowerShell commands"
        )
        self.approval_ps_cb.setChecked(sec.require_approval_for_powershell)
        form.addRow("", self.approval_ps_cb)

        self.workspace_writes_cb = QCheckBox(
            "Require approval when writing outside JARVIS workspace"
        )
        self.workspace_writes_cb.setChecked(sec.workspace_only_writes)
        form.addRow("", self.workspace_writes_cb)

        action_row = QHBoxLayout()
        export_btn = QPushButton("Export Memory JSON")
        export_btn.clicked.connect(self._export_memory)
        backup_btn = QPushButton("Backup Database Now")
        backup_btn.clicked.connect(self._backup_db)
        action_row.addWidget(export_btn)
        action_row.addWidget(backup_btn)
        form.addRow("Data Controls:", action_row)

        self.tabs.addTab(tab, "Memory & Security")

    def _build_system_tab(self) -> None:
        tab = QWidget()
        form = QFormLayout(tab)
        ui = self.controller.settings.ui

        self.startup_cb = QCheckBox(
            "Launch JARVIS automatically when signing in to Windows (per-user)"
        )
        self.startup_cb.setChecked(ui.launch_at_startup)
        form.addRow("", self.startup_cb)

        self.start_min_cb = QCheckBox("Start minimized in system tray")
        self.start_min_cb.setChecked(ui.start_minimized)
        form.addRow("", self.start_min_cb)

        self.close_to_tray_cb = QCheckBox(
            "Minimize to system tray instead of exiting on window close"
        )
        self.close_to_tray_cb.setChecked(ui.minimize_to_tray)
        form.addRow("", self.close_to_tray_cb)

        data_lbl = QLabel(str(self.controller.paths.root))
        data_lbl.setWordWrap(True)
        form.addRow("Persistent Data Folder:", data_lbl)

        self.tabs.addTab(tab, "Windows & Startup")

    def _export_memory(self) -> None:
        dest, _ = QFileDialog.getSaveFileName(
            self,
            "Export JARVIS Memory",
            str(self.controller.paths.backups / "jarvis_memory_export.json"),
            "JSON Files (*.json)",
        )
        if dest:
            self.controller.memory.export_all(Path(dest))
            QMessageBox.information(
                self, "Export Complete", f"Memory exported to:\n{dest}"
            )

    def _backup_db(self) -> None:
        backup_path = self.controller.db.create_backup("manual")
        QMessageBox.information(
            self, "Backup Created", f"SQLite backup saved to:\n{backup_path}"
        )

    def save_settings(self) -> bool:
        try:
            updated = deepcopy(self.controller.settings)
            updated.ai.routing_mode = self.routing_combo.currentText()
            updated.ai.ollama_url = (
                self.ollama_url.text().strip() or "http://127.0.0.1:11434"
            )
            updated.ai.ollama_model = self.ollama_model_combo.currentText().strip()
            updated.ai.unload_unused_local_models = self.unload_local_cb.isChecked()
            updated.ai.gemini_model = (
                self.gemini_model_combo.currentText().strip() or "gemini-2.5-flash"
            )
            updated.ai.allow_cloud_for_private = self.allow_private_cloud_cb.isChecked()

            updated.voice.enabled = self.voice_enabled_cb.isChecked()
            updated.voice.microphone_device = self.mic_combo.currentText()
            updated.voice.whisper_model = self.whisper_combo.currentText()
            updated.voice.tts_engine = self.tts_engine_combo.currentText()
            updated.voice.speech_rate = float(self.speech_rate_spin.value())
            updated.voice.interrupt_on_speech = self.interrupt_cb.isChecked()
            updated.voice.continuous_listening = self.continuous_cb.isChecked()
            updated.voice.wake_word_required = self.wake_required_cb.isChecked()
            updated.voice.wake_word = self.wake_word_input.text().strip().lower() or "jarvis"
            updated.voice.auto_listen_on_start = self.auto_listen_cb.isChecked()

            updated.memory.active_project = (
                self.project_input.text().strip() or "default"
            )
            updated.memory.retention_days = int(self.retention_spin.value())
            updated.security.autonomy_mode = self.autonomy_combo.currentText()
            updated.security.soft_delete_to_trash = self.soft_delete_cb.isChecked()
            updated.security.require_approval_for_powershell = (
                self.approval_ps_cb.isChecked()
            )
            updated.security.workspace_only_writes = (
                self.workspace_writes_cb.isChecked()
            )

            updated.ui.launch_at_startup = self.startup_cb.isChecked()
            updated.ui.start_minimized = self.start_min_cb.isChecked()
            updated.ui.minimize_to_tray = self.close_to_tray_cb.isChecked()

            new_key = self.gemini_key_input.text().strip()
            self.controller.apply_settings(
                updated, gemini_api_key=new_key if new_key else None
            )
            if new_key:
                self.gemini_key_input.clear()
                self.gemini_key_input.setPlaceholderText(
                    "Configured in secure store (leave blank to keep existing key)"
                )

            self.status_label.setText("Settings saved successfully.")
            if self.on_saved:
                self.on_saved()
            return True
        except Exception as exc:
            self.status_label.setText(f"Save failed: {exc}")
            QMessageBox.critical(
                self, "Failed to Save Settings", f"Could not save settings:\n{exc}"
            )
            return False


class SettingsDialog(QDialog):
    """Modal dialog wrapper around SettingsPanel."""

    def __init__(self, controller: JarvisController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("JARVIS Settings")
        self.resize(680, 560)
        layout = QVBoxLayout(self)
        self.panel = SettingsPanel(controller, on_saved=self.accept, parent=self)
        layout.addWidget(self.panel)
