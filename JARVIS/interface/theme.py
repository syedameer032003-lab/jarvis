"""Cinematic midnight-navy and electric-cyan HUD theme matching Project JARVIS visual language."""
from __future__ import annotations

PALETTE = {
    "bg_root": "#020611",
    "bg_deep": "#050B18",
    "bg_panel": "#081226",
    "bg_surface": "#0B1830",
    "bg_elevated": "#102344",
    "border_subtle": "#15325B",
    "border_cyan": "#00B4FF",
    "cyan": "#00E5FF",
    "blue": "#38BDF8",
    "cobalt": "#2563EB",
    "text_primary": "#E6F1FF",
    "text_muted": "#8BA4C7",
    "green": "#10B981",
    "amber": "#F59E0B",
    "red": "#EF4444",
}

JARVIS_QSS = f"""
QMainWindow, QDialog {{
    background-color: {PALETTE['bg_root']};
    color: {PALETTE['text_primary']};
    font-family: "Segoe UI", "Plus Jakarta Sans", sans-serif;
    font-size: 13px;
}}
QLabel {{
    color: {PALETTE['text_primary']};
    background: transparent;
}}
QLabel#SectionTitle {{
    color: {PALETTE['cyan']};
    font-size: 13px;
    font-weight: 600;
    letter-spacing: 0.5px;
}}
QLabel#MutedText {{
    color: {PALETTE['text_muted']};
    font-size: 11px;
}}
QListWidget, QTextEdit, QPlainTextEdit {{
    background-color: rgba(6, 14, 30, 210);
    color: {PALETTE['text_primary']};
    border: 1px solid {PALETTE['border_subtle']};
    border-radius: 8px;
    padding: 8px;
    selection-background-color: rgba(0, 180, 255, 85);
}}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background-color: rgba(7, 17, 36, 225);
    color: {PALETTE['text_primary']};
    border: 1px solid rgba(0, 180, 255, 95);
    border-radius: 6px;
    padding: 6px 10px;
    min-height: 20px;
}}
QLineEdit:focus, QComboBox:focus, QTextEdit:focus {{
    border: 1px solid {PALETTE['cyan']};
}}
QComboBox::drop-down {{
    border: none;
    width: 20px;
}}
QComboBox QAbstractItemView {{
    background-color: {PALETTE['bg_surface']};
    color: {PALETTE['text_primary']};
    border: 1px solid {PALETTE['border_cyan']};
    selection-background-color: rgba(0, 180, 255, 80);
}}
QPushButton {{
    background-color: rgba(13, 29, 60, 210);
    color: {PALETTE['text_primary']};
    border: 1px solid rgba(56, 189, 248, 85);
    border-radius: 6px;
    padding: 6px 13px;
    font-weight: 500;
}}
QPushButton:hover {{
    border: 1px solid {PALETTE['cyan']};
    background-color: rgba(0, 140, 220, 75);
}}
QPushButton:pressed {{
    background-color: rgba(0, 180, 255, 110);
}}
QPushButton#NavBtn {{
    text-align: left;
    padding: 8px 12px;
    border: 1px solid transparent;
    border-radius: 6px;
    background-color: transparent;
    color: {PALETTE['text_muted']};
    font-size: 13px;
}}
QPushButton#NavBtn:hover {{
    color: {PALETTE['text_primary']};
    background-color: rgba(0, 180, 255, 30);
    border: 1px solid rgba(0, 229, 255, 65);
}}
QPushButton#NavBtn[active="true"] {{
    color: #FFFFFF;
    font-weight: 600;
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(0, 195, 255, 95), stop:1 rgba(13, 35, 72, 120));
    border: 1px solid rgba(0, 229, 255, 165);
}}
QPushButton#PrimaryBtn {{
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284C7, stop:1 #0EA5E9);
    border: 1px solid {PALETTE['cyan']};
    color: #FFFFFF;
    font-weight: 600;
}}
QPushButton#PrimaryBtn:hover {{
    background-color: #00A6E8;
}}
QPushButton#DangerBtn {{
    background-color: rgba(127, 29, 29, 175);
    border: 1px solid {PALETTE['red']};
    color: #FECACA;
}}
QPushButton#DangerBtn:hover {{
    background-color: rgba(185, 28, 28, 210);
}}
QPushButton#QuickActionTile {{
    background-color: rgba(10, 24, 52, 205);
    border: 1px solid rgba(0, 180, 255, 95);
    border-radius: 8px;
    padding: 8px 4px;
    color: {PALETTE['text_primary']};
    font-size: 11px;
    font-weight: 600;
}}
QPushButton#QuickActionTile:hover {{
    border: 1px solid {PALETTE['cyan']};
    background-color: rgba(0, 140, 220, 75);
}}
QPushButton#ModeTabBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 5px 14px;
    color: {PALETTE['text_muted']};
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#ModeTabBtn[active="true"] {{
    background-color: rgba(0, 160, 235, 90);
    border: 1px solid {PALETTE['cyan']};
    color: #FFFFFF;
}}
QSlider::groove:horizontal {{
    height: 5px;
    background: rgba(21, 50, 91, 200);
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background: {PALETTE['cyan']};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: #FFFFFF;
    border: 2px solid {PALETTE['cyan']};
    width: 12px;
    margin: -4px 0;
    border-radius: 6px;
}}
QProgressBar {{
    background-color: rgba(10, 22, 46, 220);
    border: 1px solid rgba(0, 180, 255, 75);
    border-radius: 4px;
    height: 7px;
    text-align: center;
}}
QProgressBar::chunk {{
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #10B981, stop:1 #00E5FF);
    border-radius: 3px;
}}
QTabWidget::pane {{
    border: 1px solid {PALETTE['border_subtle']};
    border-radius: 8px;
    background-color: {PALETTE['bg_panel']};
}}
QTabBar::tab {{
    background-color: {PALETTE['bg_surface']};
    color: {PALETTE['text_muted']};
    padding: 7px 14px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 2px;
}}
QTabBar::tab:selected {{
    background-color: {PALETTE['bg_elevated']};
    color: {PALETTE['cyan']};
    border-bottom: 2px solid {PALETTE['cyan']};
}}
QScrollBar:vertical {{
    background: transparent;
    width: 7px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: rgba(0, 180, 255, 85);
    border-radius: 3px;
    min-height: 24px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
"""
