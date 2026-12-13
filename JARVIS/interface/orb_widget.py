"""Cinematic Holographic Intelligence Orb + Projector Pedestal widget with 8 operational states."""
from __future__ import annotations

import math
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget

from core.events import OrbState


class IntelligenceOrbWidget(QWidget):
    """Non-blocking animated holographic globe orb + pedestal visualizing JARVIS's live state."""

    STATE_COLORS: dict[OrbState, tuple[QColor, QColor]] = {
        OrbState.IDLE: (QColor(0, 229, 255), QColor(37, 99, 235)),
        OrbState.LISTENING: (QColor(34, 211, 238), QColor(16, 185, 129)),
        OrbState.PROCESSING: (QColor(56, 189, 248), QColor(99, 102, 241)),
        OrbState.REASONING: (QColor(0, 229, 255), QColor(59, 130, 246)),
        OrbState.SPEAKING: (QColor(103, 232, 249), QColor(0, 180, 255)),
        OrbState.EXECUTING: (QColor(56, 189, 248), QColor(6, 182, 212)),
        OrbState.APPROVAL: (QColor(245, 158, 11), QColor(217, 119, 6)),
        OrbState.ERROR: (QColor(239, 68, 68), QColor(153, 27, 27)),
    }

    def __init__(self, fps: int = 45, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = OrbState.IDLE
        self._phase = 0.0
        self._audio_level = 0.0
        self._smoothed_audio = 0.0
        self.setMinimumSize(280, 260)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(max(16, int(1000 / max(15, fps))))

    def set_state(self, state: OrbState) -> None:
        self._state = state
        self.update()

    def set_audio_level(self, level: float) -> None:
        self._audio_level = max(0.0, min(1.0, float(level)))

    def _tick(self) -> None:
        speed = {
            OrbState.IDLE: 0.025,
            OrbState.LISTENING: 0.075,
            OrbState.PROCESSING: 0.13,
            OrbState.REASONING: 0.10,
            OrbState.SPEAKING: 0.11,
            OrbState.EXECUTING: 0.15,
            OrbState.APPROVAL: 0.055,
            OrbState.ERROR: 0.085,
        }.get(self._state, 0.03)
        self._phase = (self._phase + speed) % (math.pi * 200)
        self._smoothed_audio = (self._smoothed_audio * 0.70) + (self._audio_level * 0.30)
        self._audio_level *= 0.86
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        w, h = float(self.width()), float(self.height())
        cx = w / 2.0
        cy = h * 0.44
        base_r = min(w * 0.24, h * 0.30)

        primary, secondary = self.STATE_COLORS.get(
            self._state, self.STATE_COLORS[OrbState.IDLE]
        )

        breath = math.sin(self._phase) * 0.035
        if self._state == OrbState.LISTENING:
            breath += self._smoothed_audio * 0.14
        elif self._state == OrbState.SPEAKING:
            breath += abs(math.sin(self._phase * 2.4)) * 0.08
        r = base_r * (1.0 + breath)

        # 1. Vertical holographic projection beam behind orb
        beam_w = r * 1.15
        beam_grad = QLinearGradient(cx, cy - r * 1.5, cx, h * 0.90)
        beam_grad.setColorAt(0.0, QColor(primary.red(), primary.green(), primary.blue(), 0))
        beam_grad.setColorAt(0.45, QColor(primary.red(), primary.green(), primary.blue(), 42))
        beam_grad.setColorAt(0.90, QColor(primary.red(), primary.green(), primary.blue(), 110))
        beam_grad.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(cx - beam_w / 2.0, cy - r * 1.5, beam_w, h * 0.90), beam_grad)

        # 2. Concentric holographic projector pedestal at bottom
        ped_y = cy + r * 1.18
        for idx, (rx_mult, ry_mult, alpha) in enumerate(
            [(1.55, 0.26, 75), (1.18, 0.19, 130), (0.82, 0.13, 210)]
        ):
            ped_rx = r * rx_mult
            ped_ry = r * ry_mult
            ped_rect = QRectF(cx - ped_rx, ped_y - ped_ry, ped_rx * 2.0, ped_ry * 2.0)
            p.setBrush(QColor(4, 15, 36, 170))
            p.setPen(QPen(QColor(primary.red(), primary.green(), primary.blue(), alpha), 1.6))
            p.drawEllipse(ped_rect)

        ped_core = QRadialGradient(QPointF(cx, ped_y), r * 0.9)
        ped_core.setColorAt(0.0, QColor(200, 250, 255, 190))
        ped_core.setColorAt(0.4, QColor(primary.red(), primary.green(), primary.blue(), 95))
        ped_core.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setBrush(ped_core)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(cx - r * 0.9, ped_y - r * 0.16, r * 1.8, r * 0.32))

        # 3. Outer halo around orb
        halo = QRadialGradient(QPointF(cx, cy), r * 1.75)
        halo.setColorAt(0.0, QColor(primary.red(), primary.green(), primary.blue(), 95))
        halo.setColorAt(0.55, QColor(secondary.red(), secondary.green(), secondary.blue(), 35))
        halo.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setBrush(halo)
        p.drawEllipse(QPointF(cx, cy), r * 1.75, r * 1.75)

        # 4. Main translucent holographic sphere
        sphere_grad = QRadialGradient(QPointF(cx - r * 0.2, cy - r * 0.25), r * 1.25)
        sphere_grad.setColorAt(0.0, QColor(140, 240, 255, 155))
        sphere_grad.setColorAt(0.45, QColor(primary.red(), primary.green(), primary.blue(), 110))
        sphere_grad.setColorAt(0.85, QColor(secondary.red(), secondary.green(), secondary.blue(), 165))
        sphere_grad.setColorAt(1.0, QColor(3, 18, 45, 225))
        p.setBrush(sphere_grad)
        p.setPen(QPen(QColor(150, 245, 255, 210), 1.8))
        p.drawEllipse(QPointF(cx, cy), r, r)

        # 5. Wireframe globe meridians & constellation dots inside sphere
        p.save()
        wire_pen = QPen(QColor(180, 245, 255, 65), 1.0)
        p.setPen(wire_pen)
        p.setBrush(Qt.NoBrush)
        for lat_factor in (-0.55, -0.25, 0.0, 0.25, 0.55):
            y_off = r * lat_factor
            half_chord = math.sqrt(max(0.0, r * r - y_off * y_off))
            p.drawEllipse(
                QRectF(cx - half_chord, cy + y_off - half_chord * 0.22, half_chord * 2.0, half_chord * 0.44)
            )
        for m in range(4):
            ang = (self._phase * 0.45) + (m * math.pi / 4.0)
            rx_m = abs(math.cos(ang)) * r
            p.drawEllipse(QRectF(cx - rx_m, cy - r, rx_m * 2.0, r * 2.0))
        p.restore()

        # 6. Tilted glowing orbital ellipses around the sphere
        for tilt_deg, rx_scale, ry_scale, speed_mult, alpha in (
            (-16.0, 1.48, 0.40, 1.0, 195),
            (18.0, 1.38, 0.36, -1.25, 155),
            (0.0, 1.62, 0.46, 0.7, 90),
        ):
            p.save()
            p.translate(cx, cy)
            p.rotate(tilt_deg)
            rx_o = r * rx_scale
            ry_o = r * ry_scale
            ring_rect = QRectF(-rx_o, -ry_o, rx_o * 2.0, ry_o * 2.0)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(primary.red(), primary.green(), primary.blue(), 65), 3.0))
            p.drawEllipse(ring_rect)
            p.setPen(QPen(QColor(185, 248, 255, alpha), 1.4))
            p.drawEllipse(ring_rect)

            # Orbiting energy arc highlight
            arc_pen = QPen(QColor(225, 252, 255, 235), 2.2)
            arc_pen.setCapStyle(Qt.RoundCap)
            p.setPen(arc_pen)
            start_deg = int(((self._phase * 55.0 * speed_mult) % 360.0) * 16)
            p.drawArc(ring_rect, start_deg, 75 * 16)
            p.restore()

        # 7. Outer precision halo arcs (like the circular HUD arcs in reference)
        outer_r = r * 1.24
        outer_rect = QRectF(cx - outer_r, cy - outer_r, outer_r * 2.0, outer_r * 2.0)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(primary.red(), primary.green(), primary.blue(), 110), 1.4))
        deg1 = int(((self._phase * 38.0) % 360.0) * 16)
        p.drawArc(outer_rect, deg1, 105 * 16)
        p.drawArc(outer_rect, deg1 + 180 * 16, 105 * 16)

        if self._state == OrbState.SPEAKING:
            wave_pen = QPen(QColor(224, 252, 255, 210), 1.8)
            p.setPen(wave_pen)
            for i in range(20):
                ang = (2 * math.pi * i) / 20.0
                amp = 5.0 + 10.0 * abs(math.sin(self._phase * 2.6 + i * 0.6))
                r0 = r * 1.03
                p.drawLine(
                    QPointF(cx + math.cos(ang) * r0, cy + math.sin(ang) * r0),
                    QPointF(cx + math.cos(ang) * (r0 + amp), cy + math.sin(ang) * (r0 + amp)),
                )

        # 8. Core Holographic Title ("JARVIS" + "PERSONAL AI ASSISTANT")
        p.setPen(QColor(232, 249, 255, 245))
        title_font = QFont("Segoe UI", max(14, int(r * 0.26)), QFont.Bold)
        title_font.setLetterSpacing(QFont.AbsoluteSpacing, 3.5)
        p.setFont(title_font)
        p.drawText(QRectF(cx - r, cy - 22, r * 2.0, 32), Qt.AlignCenter, "JARVIS")

        p.setPen(QColor(175, 236, 255, 215))
        sub_font = QFont("Segoe UI", max(7, int(r * 0.085)), QFont.DemiBold)
        sub_font.setLetterSpacing(QFont.AbsoluteSpacing, 2.0)
        p.setFont(sub_font)
        p.drawText(QRectF(cx - r, cy + 10, r * 2.0, 18), Qt.AlignCenter, "PERSONAL AI ASSISTANT")
