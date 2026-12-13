"""Custom PySide6 HUD widgets: chamfered glass panels, circular resource gauges, sparkline, and waveform."""
from __future__ import annotations

import math
from collections import deque

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QFrame, QWidget


class ChamferedPanel(QFrame):
    """Translucent midnight-navy HUD card with chamfered corners and electric-cyan accent glow."""

    def __init__(self, chamfer: int = 12, glow_alpha: int = 140, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._chamfer = chamfer
        self._glow_alpha = glow_alpha
        self.setAttribute(Qt.WA_TranslucentBackground, True)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w = float(self.width()) - 2.0
        h = float(self.height()) - 2.0
        c = float(min(self._chamfer, int(min(w, h) * 0.25)))
        x0, y0 = 1.0, 1.0

        path = QPainterPath()
        path.moveTo(x0 + c, y0)
        path.lineTo(x0 + w - c, y0)
        path.lineTo(x0 + w, y0 + c)
        path.lineTo(x0 + w, y0 + h - c)
        path.lineTo(x0 + w - c, y0 + h)
        path.lineTo(x0 + c, y0 + h)
        path.lineTo(x0, y0 + h - c)
        path.lineTo(x0, y0 + c)
        path.closeSubpath()

        fill = QLinearGradient(0, 0, 0, h)
        fill.setColorAt(0.0, QColor(9, 20, 44, 215))
        fill.setColorAt(0.5, QColor(6, 13, 30, 205))
        fill.setColorAt(1.0, QColor(5, 11, 24, 220))
        p.fillPath(path, fill)

        # Outer glow stroke
        p.setPen(QPen(QColor(0, 180, 255, 38), 3.2))
        p.drawPath(path)

        # Crisp primary border
        p.setPen(QPen(QColor(0, 210, 255, self._glow_alpha), 1.2))
        p.drawPath(path)

        # Top highlight bar
        top_pen = QPen(QColor(110, 235, 255, 185), 1.6)
        p.setPen(top_pen)
        p.drawLine(QPointF(x0 + c + 6, y0), QPointF(x0 + c + min(90.0, w * 0.35), y0))


class CircularGaugeWidget(QWidget):
    """Neon circular ring gauge used for CPU, RAM, and Disk/Power telemetry."""

    def __init__(
        self,
        label: str,
        accent: QColor | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._label = label
        self._value = 0.0
        self._accent = accent or QColor(0, 229, 255)
        self.setMinimumSize(68, 72)
        self.setMaximumHeight(82)

    def set_value(self, percent: float, label: str | None = None) -> None:
        self._value = max(0.0, min(100.0, float(percent)))
        if label is not None:
            self._label = label
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        size = min(w, h) - 10
        cx, cy = w / 2.0, h / 2.0
        rect = QRectF(cx - size / 2.0, cy - size / 2.0, size, size)

        # Track
        track_pen = QPen(QColor(22, 48, 86, 180), 4.5)
        track_pen.setCapStyle(Qt.RoundCap)
        p.setPen(track_pen)
        p.drawEllipse(rect)

        # Value arc
        span = -int((self._value / 100.0) * 360.0 * 16)
        arc_pen = QPen(self._accent, 4.5)
        arc_pen.setCapStyle(Qt.RoundCap)
        p.setPen(arc_pen)
        p.drawArc(rect, 90 * 16, span)

        # Label + numeric value
        p.setPen(QColor(148, 178, 214))
        p.setFont(QFont("Segoe UI", 8, QFont.DemiBold))
        p.drawText(QRectF(0, cy - 16, w, 15), Qt.AlignCenter, self._label)

        p.setPen(QColor(235, 248, 255))
        p.setFont(QFont("Segoe UI", 10, QFont.Bold))
        p.drawText(QRectF(0, cy - 1, w, 18), Qt.AlignCenter, f"{int(round(self._value))}%")


class SparklineWidget(QWidget):
    """Real-time glowing area chart for system load history."""

    def __init__(self, max_points: int = 36, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._points: deque[float] = deque([8.0] * 12, maxlen=max_points)
        self.setMinimumHeight(34)
        self.setMaximumHeight(42)

    def push(self, value: float) -> None:
        self._points.append(max(0.0, min(100.0, float(value))))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        pts = list(self._points)
        if len(pts) < 2:
            return

        step_x = w / float(len(pts) - 1)
        poly_pts: list[QPointF] = []
        for idx, val in enumerate(pts):
            x = idx * step_x
            y = h - 4.0 - ((val / 100.0) * (h - 8.0))
            poly_pts.append(QPointF(x, y))

        fill_path = QPainterPath()
        fill_path.moveTo(0.0, h)
        for pt in poly_pts:
            fill_path.lineTo(pt)
        fill_path.lineTo(w, h)
        fill_path.closeSubpath()

        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0.0, QColor(0, 229, 255, 85))
        grad.setColorAt(1.0, QColor(0, 120, 215, 8))
        p.fillPath(fill_path, grad)

        line_path = QPainterPath(poly_pts[0])
        for pt in poly_pts[1:]:
            line_path.lineTo(pt)
        p.setPen(QPen(QColor(0, 229, 255, 220), 1.6))
        p.drawPath(line_path)


class AudioWaveformWidget(QWidget):
    """Symmetric mirrored vertical-bar audio equalizer flanking the mic orb."""

    def __init__(self, mirror_left: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._mirror_left = mirror_left
        self._level = 0.0
        self._phase = 0.0
        self._active = False
        self.setMinimumHeight(26)
        self.setMaximumHeight(32)

    def update_wave(self, level: float, active: bool, phase: float) -> None:
        self._level = max(0.0, min(1.0, float(level)))
        self._active = active
        self._phase = phase
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w = self.width()
        h = self.height()
        cy = h / 2.0
        bars = 26
        spacing = max(3.5, w / float(bars + 1))

        for i in range(bars):
            t = i / float(bars - 1)
            # Envelope tapers cleanly at outer edge and builds near center
            env = math.sin(math.pi * (t * 0.85 + 0.08))
            if self._active:
                amp = (0.18 + self._level * 0.82) * env * (
                    0.55 + 0.45 * abs(math.sin(self._phase * 2.8 + i * 0.55))
                )
            else:
                amp = 0.14 * env * (0.6 + 0.4 * abs(math.sin(self._phase * 0.8 + i * 0.4)))

            bar_h = max(2.0, amp * (h - 4.0))
            x = (w - (i + 1) * spacing) if self._mirror_left else ((i + 1) * spacing)
            color = QColor(0, 229, 255, 225 if self._active else 110)
            p.setPen(QPen(color, 2.0, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x, cy - bar_h / 2.0), QPointF(x, cy + bar_h / 2.0))


class TaskProgressRing(QWidget):
    """Compact glowing circular progress ring for Active Tasks card."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._progress = 0
        self._color = QColor(16, 185, 129)
        self.setFixedSize(46, 46)

    def set_progress(self, pct: int, color: QColor | None = None) -> None:
        self._progress = max(0, min(100, int(pct)))
        if color is not None:
            self._color = color
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(5, 5, self.width() - 10, self.height() - 10)
        p.setPen(QPen(QColor(22, 48, 86, 190), 4.0))
        p.drawEllipse(rect)
        pen = QPen(self._color, 4.0)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawArc(rect, 90 * 16, -int((self._progress / 100.0) * 360.0 * 16))
