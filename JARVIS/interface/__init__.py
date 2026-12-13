"""Cinematic PySide6 desktop interface for Project JARVIS."""
from .hud_widgets import ChamferedPanel, CircularGaugeWidget, SparklineWidget
from .main_window import JarvisMainWindow, launch_desktop_app
from .orb_widget import IntelligenceOrbWidget
from .settings_dialog import SettingsDialog, SettingsPanel

__all__ = [
    "ChamferedPanel",
    "CircularGaugeWidget",
    "IntelligenceOrbWidget",
    "JarvisMainWindow",
    "SettingsDialog",
    "SettingsPanel",
    "SparklineWidget",
    "launch_desktop_app",
]
