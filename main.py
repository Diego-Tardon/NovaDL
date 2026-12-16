# -*- coding: utf-8 -*-
"""NovaDL - Descargador multimedia basado en yt-dlp + PySide6.  (Midnight Purple Edition)

Requisitos:
    pip install PySide6 yt-dlp
    FFmpeg en el PATH (obligatorio para MP3, recortes y unir video+audio)

Notas de codificación y recursos:
    * Este archivo debe guardarse siempre como UTF-8 (sin BOM).
    * La interfaz no usa glifos Unicode decorativos: todos los iconos y el logotipo son
      SVG incrustados en este archivo y se dibujan con Qt, así que se ven igual en el
      .py y en el .exe, con o sin la fuente instalada.
    * El historial se guarda en un JSON dentro de la carpeta de datos de la aplicación.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from string import Template
from typing import Optional

from PySide6.QtCore import (
    QByteArray, QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRect, QRectF,
    QSettings, QSize, QStandardPaths, Qt, QThread, Signal,
)
from PySide6.QtGui import (
    QColor, QFont, QGuiApplication, QIcon, QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame,
    QGraphicsOpacityEffect, QGridLayout, QHBoxLayout, QLabel, QLayout, QLineEdit,
    QMainWindow, QMessageBox, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
    QStackedWidget, QStyle, QStyleOptionButton, QTextEdit, QVBoxLayout, QWidget,
)

APP_NAME = "NovaDL"
ORG_NAME = "NovaDL"
APP_VERSION = "2.0"
APP_ICON = "Nova.ico"
DEFAULT_DEST = Path.home() / "Music"
HISTORY_LIMIT = 200
BROWSERS = {
    "Ninguno": None, "Brave": "brave", "Chrome": "chrome",
    "Edge": "edge", "Firefox": "firefox", "Opera": "opera",
}
QUALITIES = {"Mejor disponible": None, "1080p": 1080, "720p": 720, "480p": 480, "360p": 360}
TIME_RE = re.compile(r"^(?:(\d+):)?([0-5]?\d):([0-5]?\d(?:\.\d+)?)$|^\d+(?:\.\d+)?$")


# --------------------------------------------------------------------------- #
# Paleta Midnight Purple (basada en Catppuccin Mocha)
# --------------------------------------------------------------------------- #
def _rgba(hex_color: str, alpha: float) -> str:
    c = QColor(hex_color)
    return f"rgba({c.red()},{c.green()},{c.blue()},{alpha})"


P: dict[str, str] = {
    "bg": "#11101A",        # fondo principal
    "panel": "#191725",     # paneles
    "card": "#242033",      # tarjetas / campos
    "accent": "#B48EFA",    # morado principal
    "text": "#D8C8F5",      # texto principal
    "muted": "#A69BB8",     # texto secundario
    "ok": "#A6E3A1",
    "warn": "#F9E2AF",
    "err": "#F38BA8",
    # derivados
    "ink": "#15121F",       # texto sobre el morado
    "dim": "#8A7FA0",       # pistas y rótulos terciarios
    "off": "#6A617D",       # elementos deshabilitados
    "line": "#2D2840",
    "line2": "#3D3657",
    "card_hi": "#2D2840",
    "card_lo": "#1D1A2B",
    "accent_hi": "#C8AAFF",
    "accent_lo": "#9A72E8",
}
P.update(
    accent_soft=_rgba(P["accent"], 0.14),
    accent_soft2=_rgba(P["accent"], 0.08),
    accent_ring=_rgba(P["accent"], 0.50),
    accent_dis=_rgba(P["accent"], 0.20),
    accent_dis_text=_rgba(P["text"], 0.45),
    ok_soft=_rgba(P["ok"], 0.10), ok_line=_rgba(P["ok"], 0.30),
    warn_soft=_rgba(P["warn"], 0.10), warn_line=_rgba(P["warn"], 0.30),
    err_soft=_rgba(P["err"], 0.12), err_line=_rgba(P["err"], 0.32),
    err_hover=_rgba(P["err"], 0.22),
)
STATE_COLORS = {"ok": P["ok"], "busy": P["warn"], "error": P["err"]}


# --------------------------------------------------------------------------- #
# Recursos (funciona igual en .py y en .exe de PyInstaller)
# --------------------------------------------------------------------------- #
def resource_path(name: str) -> Path:
    """Ruta a un recurso empaquetado (carpeta temporal de PyInstaller o del script)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / name


def history_path() -> Path:
    override = os.environ.get("NOVADL_HISTORY")
    if override:
        return Path(override)
    base = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
    return Path(base or Path.home() / ".novadl") / "history.json"


# --------------------------------------------------------------------------- #
# Iconos SVG (incrustados: sin archivos externos ni glifos de fuente)
# --------------------------------------------------------------------------- #
# Cuadrícula 24x24, trazo redondeado de 2 px. "{c}" se sustituye por el color.
SVG_BODIES = {
    "download": '<path d="M12 4v11"/><path d="m7 11 5 5 5-5"/><path d="M5 20h14"/>',
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "trash": ('<path d="M4 7h16"/><path d="M10 11v6"/><path d="M14 11v6"/>'
              '<path d="m6 7 1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12"/><path d="M9 7V4h6v3"/>'),
    "plus": '<path d="M12 5v14"/><path d="M5 12h14"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2" fill="{c}" stroke="none"/>',
    "history": ('<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>'
                '<path d="M12 7v5l3 2"/>'),
    "paste": ('<rect x="8" y="3" width="8" height="4" rx="1"/>'
              '<path d="M16 5h2a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h2"/>'),
    "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    "link": ('<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/>'
             '<path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>'),
    "music": '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
    "video": '<rect x="3" y="5" width="13" height="14" rx="2"/><path d="m16 10 5-3v10l-5-3"/>',
    "chevron": '<path d="m6 9 6 6 6-6"/>',
    "chevron-up": '<path d="m6 15 6-6 6 6"/>',
    "check": '<path d="m5 12 5 5 9-10"/>',
    "check-circle": '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
    "alert": ('<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>'
              '<path d="M12 9v4"/><path d="M12 17h.01"/>'),
    "x-circle": '<circle cx="12" cy="12" r="9"/><path d="m9 9 6 6"/><path d="m15 9-6 6"/>',
    "x": '<path d="m6 6 12 12"/><path d="m18 6-12 12"/>',
    "sliders": ('<path d="M4 6h10"/><path d="M18 6h2"/><circle cx="16" cy="6" r="2"/>'
                '<path d="M4 12h2"/><path d="M10 12h10"/><circle cx="8" cy="12" r="2"/>'
                '<path d="M4 18h10"/><path d="M18 18h2"/><circle cx="16" cy="18" r="2"/>'),
    "cookie": ('<path d="M12 3a9 9 0 1 0 9 9 4 4 0 0 1-5-5 4 4 0 0 1-4-4z"/>'
               '<path d="M9 10h.01"/><path d="M8 15h.01"/><path d="M14 14h.01"/><path d="M12 18h.01"/>'),
    "user": '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "eye": '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "calendar": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18"/><path d="M8 3v4"/><path d="M16 3v4"/>',
    "monitor": '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8"/><path d="M12 16v4"/>',
    "globe": ('<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/>'
              '<path d="M12 3a14 14 0 0 1 0 18 14 14 0 0 1 0-18z"/>'),
    "scissors": ('<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/>'
                 '<path d="M20 4 8.1 15.9"/><path d="m14.5 14.5 5.5 5.5"/><path d="M8.1 8.1 12 12"/>'),
    "image": '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="m21 16-5-5-9 9"/>',
}

LOGO_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">'
    '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
    '<stop offset="0" stop-color="#CBB0FF"/><stop offset="1" stop-color="#7F5AF0"/>'
    '</linearGradient></defs>'
    '<rect width="48" height="48" rx="13" fill="url(#g)"/>'
    '<g fill="none" stroke="#15121F" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M20 12v17"/><path d="m13 22 7 7 7-7"/><path d="M12 36h16"/></g>'
    '<path d="M35 7.5l1.7 3.8 3.8 1.7-3.8 1.7L35 18.5l-1.7-3.8-3.8-1.7 3.8-1.7z" fill="#15121F"/>'
    '</svg>'
)


def _device_ratio() -> float:
    screen = QGuiApplication.primaryScreen()
    return max(2.0, screen.devicePixelRatio() if screen else 2.0)


def _render_svg(svg: str, size: int, dpr: float) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pm = QPixmap(round(size * dpr), round(size * dpr))
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(dpr)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.Antialiasing)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    return pm


def svg_pixmap(name: str, color: str, size: int, dpr: Optional[float] = None) -> QPixmap:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        + SVG_BODIES[name].replace("{c}", color) + "</svg>"
    )
    return _render_svg(svg, size, dpr or _device_ratio())


def logo_pixmap(size: int) -> QPixmap:
    return _render_svg(LOGO_SVG, size, _device_ratio())


def svg_icon(name: str, color: str, disabled: Optional[str] = None, hover: Optional[str] = None,
             size: int = 18, checked: Optional[str] = None) -> QIcon:
    """QIcon nítido (HiDPI) con variantes: normal, hover, deshabilitado y marcado (checked)."""
    dpr = _device_ratio()
    disabled = disabled or P["off"]
    icon = QIcon()
    icon.addPixmap(svg_pixmap(name, color, size, dpr), QIcon.Normal, QIcon.Off)
    icon.addPixmap(svg_pixmap(name, hover or color, size, dpr), QIcon.Active, QIcon.Off)
    icon.addPixmap(svg_pixmap(name, disabled, size, dpr), QIcon.Disabled, QIcon.Off)
    if checked:
        icon.addPixmap(svg_pixmap(name, checked, size, dpr), QIcon.Normal, QIcon.On)
        icon.addPixmap(svg_pixmap(name, checked, size, dpr), QIcon.Active, QIcon.On)
        icon.addPixmap(svg_pixmap(name, disabled, size, dpr), QIcon.Disabled, QIcon.On)
    return icon


def app_icon() -> QIcon:
    """Nova.ico si existe; si no, el logotipo vectorial de NovaDL."""
    ico = resource_path(APP_ICON)
    if ico.is_file():
        return QIcon(str(ico))
    icon = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(logo_pixmap(s))
    return icon


def icon_label(name: str, color: str, size: int = 16) -> QLabel:
    lbl = QLabel()
    lbl.setFixedSize(size, size)
    lbl.setPixmap(svg_pixmap(name, color, size))
    lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
    return lbl


def rounded_cover(pix: QPixmap, w: int, h: int, radius: int) -> QPixmap:
    """Miniatura recortada a 'cover' con esquinas redondeadas."""
    dpr = _device_ratio()
    out = QPixmap(round(w * dpr), round(h * dpr))
    out.fill(Qt.transparent)
    out.setDevicePixelRatio(dpr)
    scaled = pix.scaled(round(w * dpr), round(h * dpr), Qt.KeepAspectRatioByExpanding,
                        Qt.SmoothTransformation)
    scaled.setDevicePixelRatio(dpr)
    p = QPainter(out)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, w, h), radius, radius)
    p.setClipPath(path)
    p.drawPixmap(QPointF(-(scaled.width() / dpr - w) / 2, -(scaled.height() / dpr - h) / 2), scaled)
    p.end()
    return out


# --------------------------------------------------------------------------- #
# Widgets propios
# --------------------------------------------------------------------------- #
class Dot(QWidget):
    """Indicador circular (lleno o solo aro) dibujado con QPainter, sin glifos de fuente."""

    def __init__(self, color: str, filled: bool = True, size: int = 8, parent=None) -> None:
        super().__init__(parent)
        self._color = QColor(color)
        self._filled = filled
        self.setFixedSize(size, size)

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self._filled:
            p.setPen(Qt.NoPen)
            p.setBrush(self._color)
            p.drawEllipse(self.rect())
        else:
            p.setPen(QPen(self._color, 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QRectF(self.rect()).adjusted(1, 1, -1, -1))
        p.end()


class StatusBadge(QFrame):
    """Insignia de estado: punto de color + texto (el estilo sale del QSS por 'state')."""

    def __init__(self, text: str = "LISTO", state: str = "ok") -> None:
        super().__init__(objectName="status")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 16, 8)
        lay.setSpacing(8)
        self.dot = Dot(STATE_COLORS[state])
        self.label = QLabel(text, objectName="statusText")
        lay.addWidget(self.dot, alignment=Qt.AlignVCenter)
        lay.addWidget(self.label)
        self.set_state(text, state)

    def set_state(self, text: str, state: str) -> None:
        self.label.setText(text)
        self.dot.set_color(STATE_COLORS[state])
        self.setProperty("state", state)
        for w in (self, self.label):
            w.style().unpolish(w)
            w.style().polish(w)


class ChevronComboBox(QComboBox):
    """QComboBox con una flecha vectorial en el botón desplegable (estilizado por QSS)."""

    ARROW_AREA = 28  # mismo ancho que 'QComboBox::drop-down' en STYLE

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        area = QRectF(self.width() - self.ARROW_AREA, 0, self.ARROW_AREA, self.height())
        cx, cy = area.center().x(), area.center().y()
        pen = QPen(QColor(P["muted"] if self.isEnabled() else P["off"]), 1.8)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(pen)
        p.drawPolyline([QPointF(cx - 4, cy - 2), QPointF(cx, cy + 2), QPointF(cx + 4, cy - 2)])
        p.end()


class CheckBox(QCheckBox):
    """QCheckBox con marca de verificación vectorial (el QSS solo pinta el recuadro)."""

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if not self.isChecked():
            return
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        r = QRectF(self.style().subElementRect(QStyle.SE_CheckBoxIndicator, opt, self))
        pen = QPen(QColor(P["ink"] if self.isEnabled() else P["off"]), 2.0)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(pen)
        c = r.center()
        p.drawPolyline([QPointF(c.x() - 4, c.y() + 0.2), QPointF(c.x() - 1.2, c.y() + 3.0),
                        QPointF(c.x() + 4, c.y() - 3.0)])
        p.end()


class ElidedLabel(QLabel):
    """QLabel de una línea que recorta con '…' según el ancho disponible."""

    def __init__(self, text: str = "", **kw) -> None:
        super().__init__("", **kw)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.set_full_text(text)

    def set_full_text(self, text: str) -> None:
        self._full = text
        self.setToolTip(text)
        self._apply()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply()

    def _apply(self) -> None:
        super().setText(self.fontMetrics().elidedText(self._full, Qt.ElideRight, max(self.width(), 10)))


class FlowLayout(QLayout):
    """Disposición que reparte los elementos en líneas y salta de línea al faltar ancho."""

    def __init__(self, parent=None, h_spacing: int = 8, v_spacing: int = 8) -> None:
        super().__init__(parent)
        self._items: list = []
        self._h, self._v = h_spacing, v_spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i: int):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i: int):  # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._layout(rect, False)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_h = area.x(), area.y(), 0
        for item in self._items:
            hint = item.sizeHint()
            if x > area.x() and x + hint.width() > area.right() + 1:
                x = area.x()
                y += line_h + self._v
                line_h = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._h
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y() + m.bottom()


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


class Choice(QWidget):
    """Grupo exclusivo de botones con API tipo QComboBox (currentText / setCurrentText)."""

    currentTextChanged = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: dict[str, QPushButton] = {}

    def _register(self, key: str, button: QPushButton) -> None:
        self._buttons[key] = button
        self._group.addButton(button)
        button.toggled.connect(lambda on, k=key: self.currentTextChanged.emit(k) if on else None)

    def currentText(self) -> str:  # noqa: N802
        for key, btn in self._buttons.items():
            if btn.isChecked():
                return key
        return ""

    def setCurrentText(self, text: str) -> None:  # noqa: N802
        btn = self._buttons.get(text)
        if btn is not None:
            btn.setChecked(True)


class FormatCard(QPushButton):
    """Tarjeta seleccionable (icono + título + subtítulo) para elegir el formato de salida."""

    def __init__(self, title: str, subtitle: str, icon: str) -> None:
        super().__init__()
        self.setObjectName("formatCard")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(76)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._icon_name = icon
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(14)
        self._icon = QLabel(objectName="fcIcon")
        self._icon.setFixedSize(44, 44)
        self._icon.setAlignment(Qt.AlignCenter)
        col = QVBoxLayout()
        col.setSpacing(1)
        col.addStretch()
        col.addWidget(QLabel(title, objectName="fcTitle"))
        col.addWidget(QLabel(subtitle, objectName="fcSub"))
        col.addStretch()
        self._check = icon_label("check-circle", P["accent"], 20)
        lay.addWidget(self._icon)
        lay.addLayout(col, 1)
        lay.addWidget(self._check)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.toggled.connect(self._refresh)
        self._refresh(False)

    def _refresh(self, on: bool) -> None:
        self._icon.setPixmap(svg_pixmap(self._icon_name, P["accent"] if on else P["muted"], 22))
        self._check.setVisible(on)


class FormatChoice(Choice):
    def __init__(self) -> None:
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        for key, sub, icon in (("MP3", "Audio", "music"), ("MP4", "Vídeo", "video")):
            card = FormatCard(key, sub, icon)
            self._register(key, card)
            lay.addWidget(card, 1)
        self._buttons["MP3"].setChecked(True)


class QualityChoice(Choice):
    def __init__(self, names) -> None:
        super().__init__()
        lay = FlowLayout(self, 8, 8)
        for name in names:
            chip = QPushButton(name, objectName="chip")
            chip.setCheckable(True)
            chip.setCursor(Qt.PointingHandCursor)
            self._register(name, chip)
            lay.addWidget(chip)
        first = next(iter(self._buttons.values()))
        first.setChecked(True)


class MetaChip(QFrame):
    def __init__(self, icon: str, text: str) -> None:
        super().__init__(objectName="metaChip")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(9, 5, 11, 5)
        lay.setSpacing(6)
        lay.addWidget(icon_label(icon, P["muted"], 14))
        lay.addWidget(QLabel(text, objectName="metaChipText"))


class Collapsible(QFrame):
    """Sección desplegable con animación suave de altura."""

    toggled = Signal(bool)

    def __init__(self, title: str, hint: str, icon: str, flat: bool = False) -> None:
        super().__init__(objectName="collapsible")
        self.setProperty("flat", flat)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.header = QPushButton(objectName="collapseHeader")
        self.header.setCheckable(True)
        self.header.setCursor(Qt.PointingHandCursor)
        self.header.setFixedHeight(50)
        self.header.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(16, 0, 16, 0)
        hl.setSpacing(10)
        hl.addWidget(icon_label(icon, P["muted"], 18))
        hl.addWidget(QLabel(title, objectName="collTitle"))
        hl.addWidget(QLabel(hint, objectName="collHint"))
        hl.addStretch()
        self._chev = icon_label("chevron", P["muted"], 16)
        hl.addWidget(self._chev)
        for child in self.header.findChildren(QLabel):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)

        self.body = QWidget(objectName="collBody")
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(16, 6, 16, 16)
        self.body_layout.setSpacing(14)
        self.body.setMaximumHeight(0)
        self.body.setVisible(False)

        outer.addWidget(self.header)
        outer.addWidget(self.body)

        self._anim = QPropertyAnimation(self.body, b"maximumHeight", self)
        self._anim.setDuration(220)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.finished.connect(self._anim_done)
        self.header.toggled.connect(self._on_toggled)

    def is_open(self) -> bool:
        return self.header.isChecked()

    def set_open(self, open_: bool, animate: bool = True) -> None:
        if open_ == self.header.isChecked():
            return
        self._animate = animate
        self.header.setChecked(open_)

    def _on_toggled(self, open_: bool) -> None:
        self._chev.setPixmap(svg_pixmap("chevron-up" if open_ else "chevron", P["muted"], 16))
        animate = getattr(self, "_animate", True)
        self._animate = True
        self._anim.stop()
        if open_:
            self.body.setVisible(True)
            self.body.layout().activate()
            target = self.body.sizeHint().height()
            if animate:
                self.body.setMaximumHeight(self.body.height() if self.body.height() > 0 else 0)
                self._anim.setStartValue(self.body.maximumHeight())
                self._anim.setEndValue(target)
                self._anim.start()
            else:
                self.body.setMaximumHeight(16777215)
        else:
            if animate:
                self._anim.setStartValue(self.body.height())
                self._anim.setEndValue(0)
                self._anim.start()
            else:
                self.body.setMaximumHeight(0)
                self.body.setVisible(False)
        self.toggled.emit(open_)

    def _anim_done(self) -> None:
        if self.header.isChecked():
            self.body.setMaximumHeight(16777215)  # permite que el contenido crezca libremente
        else:
            self.body.setVisible(False)


class Banner(QFrame):
    """Mensaje de éxito / aviso / error con acción opcional y aparición suave."""

    action_clicked = Signal()
    ICONS = {"ok": ("check-circle", P["ok"]), "warn": ("alert", P["warn"]),
             "error": ("x-circle", P["err"])}

    def __init__(self) -> None:
        super().__init__(objectName="banner")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 10, 12)
        lay.setSpacing(12)
        self._icon = QLabel()
        self._icon.setFixedSize(22, 22)
        self._text = QLabel(objectName="bannerText")
        self._text.setWordWrap(True)
        self._text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._action = QPushButton(objectName="bannerAction")
        self._action.setCursor(Qt.PointingHandCursor)
        self._action.clicked.connect(self.action_clicked)
        self._close = QPushButton(objectName="bannerClose")
        self._close.setIcon(svg_icon("x", P["muted"], hover=P["text"], size=14))
        self._close.setIconSize(QSize(14, 14))
        self._close.setCursor(Qt.PointingHandCursor)
        self._close.setToolTip("Cerrar")
        self._close.clicked.connect(self.dismiss)
        lay.addWidget(self._icon, alignment=Qt.AlignTop)
        lay.addWidget(self._text, 1)
        lay.addWidget(self._action, alignment=Qt.AlignVCenter)
        lay.addWidget(self._close, alignment=Qt.AlignTop)
        self._fade: Optional[QPropertyAnimation] = None
        self.hide()

    def show_message(self, kind: str, text: str, action: str = "") -> None:
        icon, color = self.ICONS[kind]
        self._icon.setPixmap(svg_pixmap(icon, color, 22))
        self._text.setText(text)
        self._action.setText(action)
        self._action.setVisible(bool(action))
        self.setProperty("kind", kind)
        self.style().unpolish(self)
        self.style().polish(self)
        self.setVisible(True)
        effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(effect)
        self._fade = QPropertyAnimation(effect, b"opacity", self)
        self._fade.setDuration(260)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.finished.connect(lambda: self.setGraphicsEffect(None))
        self._fade.start()

    def dismiss(self) -> None:
        self.setGraphicsEffect(None)
        self.hide()


# --------------------------------------------------------------------------- #
# Utilidades
# --------------------------------------------------------------------------- #
def parse_time(value: str) -> float:
    """Convierte 'HH:MM:SS', 'MM:SS' o segundos a float. Lanza ValueError si es inválido."""
    value = value.strip()
    if not TIME_RE.match(value):
        raise ValueError(f"Tiempo no válido: '{value}'")
    seconds = 0.0
    for part in value.split(":"):
        seconds = seconds * 60 + float(part)
    return seconds


def fmt_speed(bps: Optional[float]) -> str:
    if not bps:
        return "—"
    for unit in ("B/s", "KB/s", "MB/s", "GB/s"):
        if bps < 1024:
            return f"{bps:.1f} {unit}"
        bps /= 1024
    return f"{bps:.1f} TB/s"


def fmt_eta(seconds: Optional[float]) -> str:
    if seconds is None:
        return "—"
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def fmt_count(n) -> str:
    try:
        n = float(n)
    except (TypeError, ValueError):
        return ""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}".replace(".", ",") + " M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}".replace(".", ",") + " K"
    return f"{int(n)}"


def fmt_upload_date(value) -> str:
    value = str(value or "")
    if re.fullmatch(r"\d{8}", value):
        return f"{value[6:8]}/{value[4:6]}/{value[0:4]}"
    return ""


def reveal_in_file_manager(path: Path) -> None:
    """Abre la carpeta; si 'path' es un archivo existente, lo deja seleccionado."""
    try:
        if sys.platform == "win32":
            if path.is_file():
                subprocess.Popen(f'explorer /select,"{path}"')
            else:
                os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(path)] if path.is_file() else ["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path.parent if path.is_file() else path)])
    except OSError:
        pass


# --------------------------------------------------------------------------- #
# Modelo de opciones
# --------------------------------------------------------------------------- #
@dataclass
class Options:
    url: str
    destination: str
    fmt: str = "MP3"
    quality: str = "Mejor disponible"
    browser: str = "Ninguno"
    cookie_file: str = ""
    start: str = ""
    end: str = ""
    precise: bool = False


class DownloadCancelled(Exception):
    """Se lanza desde el hook de progreso para abortar una descarga."""


# --------------------------------------------------------------------------- #
# Historial (solo descargas realmente ejecutadas)
# --------------------------------------------------------------------------- #
class HistoryStore:
    KEYS = ("name", "format", "date", "status", "path", "folder")

    def __init__(self, path: Path) -> None:
        self.path = path
        self.items: list[dict] = []
        self.load()

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = []
        self.items = [
            {k: str(d.get(k, "")) for k in self.KEYS}
            for d in (data if isinstance(data, list) else []) if isinstance(d, dict)
        ][:HISTORY_LIMIT]

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.items, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass

    def add(self, name: str, fmt: str, status: str, path: str = "", folder: str = "") -> None:
        self.items.insert(0, {
            "name": name, "format": fmt, "status": status, "path": path, "folder": folder,
            "date": datetime.now().isoformat(timespec="seconds"),
        })
        del self.items[HISTORY_LIMIT:]
        self.save()

    def clear(self) -> None:
        self.items = []
        self.save()


# --------------------------------------------------------------------------- #
# Worker (hilo de trabajo)
# --------------------------------------------------------------------------- #
class Worker(QThread):
    progress = Signal(dict)
    info_ready = Signal(dict, bytes)
    download_done = Signal(dict)
    finished_ok = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, mode: str, opts: Options):
        super().__init__()
        self.mode = mode
        self.opts = opts
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    # -- configuración de yt-dlp ------------------------------------------- #
    def _base_opts(self) -> dict:
        o = self.opts
        ydl = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "windowsfilenames": True,
            "socket_timeout": 15,
            "retries": 10,
        }
        if o.cookie_file and Path(o.cookie_file).is_file():
            ydl["cookiefile"] = o.cookie_file
        elif BROWSERS.get(o.browser):
            ydl["cookiesfrombrowser"] = (BROWSERS[o.browser],)
        return ydl

    def _speed_opts(self) -> dict:
        """Parámetros de rendimiento."""
        return {
            "concurrent_fragment_downloads": 16,   # HLS/DASH: 16 fragmentos en paralelo
            "http_chunk_size": 10 * 1024 * 1024,   # evita el throttling por conexión (YouTube)
            "throttledratelimit": 100_000,         # re-extrae si la velocidad cae bajo 100 KB/s
            "fragment_retries": 10,
            "buffersize": 1024 * 64,
            "continuedl": True,
            "overwrites": False,
        }

    def _format_opts(self) -> dict:
        o = self.opts
        if o.fmt == "MP3":
            return {
                "format": "bestaudio/best",
                "postprocessors": [{
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }],
            }
        h = QUALITIES.get(o.quality)
        cap = f"[height<={h}]" if h else ""
        # Prioriza mp4+m4a: se unen sin recodificar (mucho más rápido).
        return {
            "format": (
                f"bestvideo{cap}[ext=mp4]+bestaudio[ext=m4a]/"
                f"bestvideo{cap}+bestaudio/best{cap}"
            ),
            "merge_output_format": "mp4",
        }

    # -- ejecución --------------------------------------------------------- #
    def run(self) -> None:
        try:
            import yt_dlp
            from yt_dlp.utils import download_range_func

            ydl_opts = self._base_opts()

            if self.mode == "info":
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(self.opts.url, download=False)
                self.info_ready.emit(info, self._fetch_thumbnail(info))
                return

            dest = Path(self.opts.destination).expanduser()
            dest.mkdir(parents=True, exist_ok=True)
            ydl_opts.update(self._speed_opts())
            ydl_opts.update(self._format_opts())
            ydl_opts.update({
                "outtmpl": str(dest / "%(title).180B [%(id)s].%(ext)s"),
                "progress_hooks": [self._hook],
            })

            if self.opts.start.strip() and self.opts.end.strip():
                start, end = parse_time(self.opts.start), parse_time(self.opts.end)
                if end <= start:
                    raise ValueError("El tiempo final debe ser mayor que el inicial.")
                ydl_opts["download_ranges"] = download_range_func(None, [(start, end)])
                ydl_opts["force_keyframes_at_cuts"] = self.opts.precise

            # extract_info(download=True) es lo que ejecuta ydl.download() internamente;
            # se usa para conocer el archivo final y registrarlo en el historial.
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(self.opts.url, download=True)
            self.download_done.emit(self._summarize(info))
            self.finished_ok.emit(str(dest))

        except DownloadCancelled:
            self.cancelled.emit()
        except Exception as exc:  # noqa: BLE001 - se muestra al usuario
            if self._cancel:
                self.cancelled.emit()
            else:
                self.failed.emit(str(exc))

    @staticmethod
    def _summarize(info) -> dict:
        info = info or {}
        path = ""
        try:
            downloads = info.get("requested_downloads") or []
            path = (downloads[0].get("filepath") if downloads else "") or info.get("filepath") or ""
        except (AttributeError, IndexError, TypeError):
            path = ""
        return {"title": str(info.get("title") or ""), "filepath": str(path or "")}

    def _hook(self, d: dict) -> None:
        if self._cancel:
            raise DownloadCancelled()
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes", 0)
            self.progress.emit({
                "percent": int(done / total * 100) if total else 0,
                "speed": fmt_speed(d.get("speed")),
                "eta": fmt_eta(d.get("eta")),
                "status": "Descargando",
            })
        elif status == "finished":
            self.progress.emit({"percent": 100, "status": "Procesando archivo", "speed": "", "eta": ""})

    @staticmethod
    def _fetch_thumbnail(info: dict) -> bytes:
        url = info.get("thumbnail")
        if not url:
            return b""
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                return resp.read()
        except Exception:  # noqa: BLE001
            return b""


# --------------------------------------------------------------------------- #
# Página de historial
# --------------------------------------------------------------------------- #
HISTORY_STATUS = {
    "completed": ("Completada", "ok"),
    "cancelled": ("Cancelada", "warn"),
    "failed": ("Con error", "error"),
}


class HistoryRow(QFrame):
    def __init__(self, entry: dict, on_open) -> None:
        super().__init__(objectName="historyRow")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 12, 12)
        lay.setSpacing(14)

        is_audio = entry.get("format") == "MP3"
        icon = QLabel(objectName="histIcon")
        icon.setFixedSize(42, 42)
        icon.setAlignment(Qt.AlignCenter)
        icon.setPixmap(svg_pixmap("music" if is_audio else "video", P["accent"], 20))

        col = QVBoxLayout()
        col.setSpacing(3)
        col.addWidget(ElidedLabel(entry.get("name") or "Sin nombre", objectName="histName"))
        try:
            when = datetime.fromisoformat(entry.get("date", "")).strftime("%d/%m/%Y  %H:%M")
        except ValueError:
            when = "Fecha desconocida"
        col.addWidget(QLabel(f"{entry.get('format', '')}  ·  {when}", objectName="histMeta"))

        text, kind = HISTORY_STATUS.get(entry.get("status", ""), ("Desconocido", "warn"))
        pill = QLabel(text, objectName="pill")
        pill.setProperty("kind", kind)

        btn = QPushButton(objectName="iconButton")
        btn.setIcon(svg_icon("folder", P["muted"], hover=P["text"], size=18))
        btn.setIconSize(QSize(18, 18))
        btn.setToolTip("Abrir carpeta de destino")
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(lambda: on_open(entry))

        lay.addWidget(icon)
        lay.addLayout(col, 1)
        lay.addWidget(pill, alignment=Qt.AlignVCenter)
        lay.addWidget(btn, alignment=Qt.AlignVCenter)


class HistoryPage(QWidget):
    open_requested = Signal(dict)
    clear_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(QLabel("Historial de descargas", objectName="sectionHeading"))
        self.count = QLabel("", objectName="hint")
        titles.addWidget(self.count)
        head.addLayout(titles)
        head.addStretch()
        self.clear_btn = QPushButton(" Limpiar historial", objectName="secondaryButton")
        self.clear_btn.setIcon(svg_icon("trash", P["muted"], hover=P["err"], size=16))
        self.clear_btn.setIconSize(QSize(16, 16))
        self.clear_btn.setCursor(Qt.PointingHandCursor)
        self.clear_btn.clicked.connect(self.clear_requested)
        head.addWidget(self.clear_btn, alignment=Qt.AlignVCenter)
        root.addLayout(head)

        self.empty = QFrame(objectName="emptyState")
        el = QVBoxLayout(self.empty)
        el.setContentsMargins(24, 48, 24, 48)
        el.setSpacing(10)
        el.setAlignment(Qt.AlignCenter)
        ico = QLabel()
        ico.setPixmap(svg_pixmap("history", P["dim"], 40))
        ico.setAlignment(Qt.AlignCenter)
        t = QLabel("Todavía no hay descargas", objectName="emptyTitle")
        t.setAlignment(Qt.AlignCenter)
        s = QLabel("Las descargas que realices aparecerán aquí.", objectName="muted")
        s.setAlignment(Qt.AlignCenter)
        for w in (ico, t, s):
            el.addWidget(w)
        root.addWidget(self.empty)

        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget(objectName="scrollBody")
        outer = QVBoxLayout(body)
        outer.setContentsMargins(0, 0, 8, 8)
        outer.setSpacing(0)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(8)
        outer.addLayout(self.rows)
        outer.addStretch()
        self.scroll.setWidget(body)
        root.addWidget(self.scroll, 1)

    def set_items(self, items: list[dict]) -> None:
        clear_layout(self.rows)
        for entry in items:
            self.rows.addWidget(HistoryRow(entry, self.open_requested.emit))
        n = len(items)
        self.count.setText("Sin registros" if not n else f"{n} {'registro' if n == 1 else 'registros'}")
        self.empty.setVisible(n == 0)
        self.scroll.setVisible(n > 0)
        self.clear_btn.setEnabled(n > 0)


# --------------------------------------------------------------------------- #
# Ventana principal
# --------------------------------------------------------------------------- #
class NovaDL(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.settings = QSettings(ORG_NAME, APP_NAME)
        self.cookie_file = ""
        self.worker: Optional[Worker] = None
        self.has_ffmpeg = shutil.which("ffmpeg") is not None
        self.history = HistoryStore(history_path())
        self._job: dict = {}
        self._analyzed = {"url": "", "title": ""}
        self._mode = ""
        self._bar_anim: Optional[QPropertyAnimation] = None

        self.setWindowTitle(f"{APP_NAME} Downloader")
        self.setWindowIcon(app_icon())
        screen = QGuiApplication.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            self.resize(min(1280, avail.width() - 80), min(860, avail.height() - 80))
        else:
            self.resize(1280, 860)
        self.setMinimumSize(960, 600)
        self.setAcceptDrops(True)
        self.setStyleSheet(STYLE)

        self._build_ui()
        self._load_settings()
        self._reset_preview()
        self._refresh_history()
        self._update_cookie_summary()
        self._log("Motor listo." + ("" if self.has_ffmpeg else
                  " AVISO: FFmpeg no encontrado: MP3, recortes y unión de video fallarán."))

    # -- construcción de UI ------------------------------------------------ #
    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_sidebar())
        outer.addWidget(self._build_content(), 1)

    def _build_sidebar(self) -> QFrame:
        bar = QFrame(objectName="sidebar")
        bar.setFixedWidth(244)
        lay = QVBoxLayout(bar)
        lay.setContentsMargins(14, 20, 14, 16)
        lay.setSpacing(4)

        # Marca
        brand = QHBoxLayout()
        brand.setContentsMargins(6, 0, 0, 0)
        brand.setSpacing(12)
        logo = QLabel()
        logo.setFixedSize(40, 40)
        logo.setPixmap(logo_pixmap(40))
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(QLabel(APP_NAME, objectName="brand"))
        names.addWidget(QLabel("MEDIA DOWNLOADER", objectName="eyebrow"))
        brand.addWidget(logo)
        brand.addLayout(names)
        brand.addStretch()
        lay.addLayout(brand)
        lay.addSpacing(24)

        # Navegación
        lay.addWidget(QLabel("ESPACIO DE TRABAJO", objectName="sideLabel"))
        lay.addSpacing(4)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons = []
        for idx, (text, icon) in enumerate((("Descargador", "download"), ("Historial", "history"))):
            btn = self._nav(text, icon, checkable=True)
            self.nav_group.addButton(btn, idx)
            self.nav_buttons.append(btn)
            lay.addWidget(btn)
        self.nav_buttons[0].setChecked(True)
        self.nav_group.idClicked.connect(self._goto)
        lay.addSpacing(16)

        # Herramientas
        lay.addWidget(QLabel("HERRAMIENTAS", objectName="sideLabel"))
        lay.addSpacing(4)
        open_btn = self._nav("Abrir carpeta", "folder")
        open_btn.clicked.connect(self.open_destination)
        lay.addWidget(open_btn)
        clean_btn = self._nav("Limpiar parciales", "trash")
        clean_btn.clicked.connect(self.clean_temp)
        lay.addWidget(clean_btn)
        cookie_btn = self._nav("Cookies", "cookie")
        cookie_btn.clicked.connect(self._open_cookie_settings)
        lay.addWidget(cookie_btn)
        self.cookie_summary = QLabel("", objectName="sideHint")
        self.cookie_summary.setWordWrap(True)
        lay.addWidget(self.cookie_summary)

        lay.addStretch()

        # Motor
        lay.addWidget(QLabel("MOTOR", objectName="sideLabel"))
        lay.addSpacing(4)
        for name, ok in (("yt-dlp", True), ("FFmpeg", self.has_ffmpeg)):
            row = QHBoxLayout()
            row.setContentsMargins(6, 0, 0, 0)
            row.setSpacing(10)
            row.addWidget(Dot(P["ok"] if ok else P["off"], filled=ok), alignment=Qt.AlignVCenter)
            row.addWidget(QLabel(name, objectName="engineOk" if ok else "engineOff"), 1)
            lay.addLayout(row)
        lay.addSpacing(12)
        lay.addWidget(QLabel(f"{APP_NAME}  ·  v{APP_VERSION}", objectName="sideHint"))
        return bar

    def _build_content(self) -> QWidget:
        content = QWidget(objectName="content")
        col = QVBoxLayout(content)
        col.setContentsMargins(32, 24, 24, 16)
        col.setSpacing(16)

        top = QHBoxLayout()
        head = QVBoxLayout()
        head.setSpacing(2)
        head.addWidget(QLabel("NovaDL Downloader", objectName="pageTitle"))
        head.addWidget(QLabel("Tu descarga, a otro nivel.", objectName="muted"))
        top.addLayout(head)
        top.addStretch()
        self.status = StatusBadge("LISTO", "ok")
        top.addWidget(self.status, alignment=Qt.AlignTop)
        col.addLayout(top)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_download_page())
        self.history_page = HistoryPage()
        self.history_page.open_requested.connect(self._open_history_entry)
        self.history_page.clear_requested.connect(self._clear_history)
        self.stack.addWidget(self.history_page)
        col.addWidget(self.stack, 1)
        return content

    # -- página: descargador ----------------------------------------------- #
    def _build_download_page(self) -> QWidget:
        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget(objectName="scrollBody")
        b = QVBoxLayout(body)
        b.setContentsMargins(0, 0, 10, 8)
        b.setSpacing(14)

        b.addWidget(self._build_link_panel())
        b.addWidget(self._build_preview_panel())
        b.addWidget(self._build_format_panel())
        b.addWidget(self._build_advanced())
        b.addWidget(self._build_progress_panel())

        footer = QLabel("Descarga solo contenido que tengas derecho a guardar.", objectName="footer")
        footer.setAlignment(Qt.AlignCenter)
        b.addWidget(footer)
        b.addStretch()
        self.scroll.setWidget(body)
        return self.scroll

    def _build_link_panel(self) -> QFrame:
        panel, v = self._panel("ENLACE")
        row = QHBoxLayout()
        row.setSpacing(10)
        self.url = QLineEdit(objectName="urlInput",
                             placeholderText="Pega aquí el enlace o arrástralo a la ventana…")
        self.url.addAction(svg_icon("link", P["dim"], size=16), QLineEdit.LeadingPosition)
        self.url.setClearButtonEnabled(True)
        self.url.returnPressed.connect(self.analyze)
        self.paste_btn = QPushButton(" Pegar", objectName="secondaryButton")
        self.paste_btn.setIcon(svg_icon("paste", P["muted"], hover=P["text"], size=16))
        self.paste_btn.setIconSize(QSize(16, 16))
        self.paste_btn.setCursor(Qt.PointingHandCursor)
        self.paste_btn.clicked.connect(lambda: self.url.setText(QApplication.clipboard().text().strip()))
        self.analyze_btn = QPushButton(" Analizar", objectName="primaryButton")
        self.analyze_btn.setIcon(svg_icon("search", P["ink"], disabled="#7F7596", size=16))
        self.analyze_btn.setIconSize(QSize(16, 16))
        self.analyze_btn.setCursor(Qt.PointingHandCursor)
        self.analyze_btn.clicked.connect(self.analyze)
        row.addWidget(self.url, 1)
        row.addWidget(self.paste_btn)
        row.addWidget(self.analyze_btn)
        v.addLayout(row)
        return panel

    def _build_preview_panel(self) -> QFrame:
        panel, v = self._panel("VISTA PREVIA")
        row = QHBoxLayout()
        row.setSpacing(20)
        self.thumb = QLabel(objectName="thumb")
        self.thumb.setFixedSize(256, 144)
        self.thumb.setAlignment(Qt.AlignCenter)

        col = QVBoxLayout()
        col.setSpacing(10)
        self.det_title = QLabel("", objectName="detailTitle")
        self.det_title.setWordWrap(True)
        self.det_title.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.channel_row = QWidget()
        cr = QHBoxLayout(self.channel_row)
        cr.setContentsMargins(0, 0, 0, 0)
        cr.setSpacing(8)
        cr.addWidget(icon_label("user", P["accent"], 16))
        self.det_channel = QLabel("", objectName="detailMeta")
        cr.addWidget(self.det_channel, 1)
        self.det_meta = QLabel("", objectName="hint")
        self.det_meta.setWordWrap(True)
        self.chips = QWidget()
        self.chips_layout = FlowLayout(self.chips, 8, 8)
        col.addWidget(self.det_title)
        col.addWidget(self.channel_row)
        col.addWidget(self.chips)
        col.addWidget(self.det_meta)
        col.addStretch()
        row.addWidget(self.thumb, 0, Qt.AlignTop)
        row.addLayout(col, 1)
        v.addLayout(row)
        return panel

    def _build_format_panel(self) -> QFrame:
        panel, v = self._panel("FORMATO Y CALIDAD")
        self.format = FormatChoice()
        self.format.currentTextChanged.connect(self._format_changed)
        v.addWidget(self.format)
        v.addSpacing(2)
        v.addWidget(QLabel("Calidad de vídeo", objectName="fieldLabel"))
        self.quality = QualityChoice(QUALITIES.keys())
        v.addWidget(self.quality)
        self.quality_hint = QLabel("La calidad solo se aplica al formato MP4.", objectName="hint")
        v.addWidget(self.quality_hint)
        return panel

    def _build_advanced(self) -> Collapsible:
        self.advanced = Collapsible("Configuración avanzada", "Recorte, destino y cookies", "sliders")
        lay = self.advanced.body_layout

        # Recorte
        lay.addLayout(self._block_title("scissors", "Recorte de vídeo", "Opcional"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        grid.addWidget(QLabel("Tiempo de inicio", objectName="fieldLabel"), 0, 0)
        grid.addWidget(QLabel("Tiempo final", objectName="fieldLabel"), 0, 1)
        self.start = QLineEdit(placeholderText="00:00:00")
        self.end = QLineEdit(placeholderText="00:00:30")
        grid.addWidget(self.start, 1, 0)
        grid.addWidget(self.end, 1, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)
        self.precise = CheckBox("Corte preciso al fotograma (más lento; recodifica)")
        self.precise.setCursor(Qt.PointingHandCursor)
        lay.addWidget(self.precise)
        lay.addWidget(QLabel("HH:MM:SS o MM:SS  ·  Deja ambos vacíos para descargar completo.",
                             objectName="hint"))
        lay.addWidget(self._divider())

        # Destino
        lay.addLayout(self._block_title("folder", "Carpeta de destino"))
        drow = QHBoxLayout()
        drow.setSpacing(10)
        self.destination = QLineEdit(str(DEFAULT_DEST))
        browse = QPushButton(" Examinar", objectName="secondaryButton")
        browse.setIcon(svg_icon("folder", P["muted"], hover=P["text"], size=16))
        browse.setIconSize(QSize(16, 16))
        browse.setCursor(Qt.PointingHandCursor)
        browse.clicked.connect(self.browse_destination)
        drow.addWidget(self.destination, 1)
        drow.addWidget(browse)
        lay.addLayout(drow)
        lay.addWidget(self._divider())

        # Cookies
        self.cookie_block = QWidget()
        cb = QVBoxLayout(self.cookie_block)
        cb.setContentsMargins(0, 0, 0, 0)
        cb.setSpacing(10)
        cb.addLayout(self._block_title("cookie", "Cookies (inicio de sesión / X)"))
        crow = QHBoxLayout()
        crow.setSpacing(10)
        self.browser = ChevronComboBox()
        self.browser.addItems(BROWSERS.keys())
        self.browser.currentTextChanged.connect(lambda _t: self._update_cookie_summary())
        imp = QPushButton(" Importar cookies.txt", objectName="secondaryButton")
        imp.setIcon(svg_icon("plus", P["muted"], hover=P["text"], size=16))
        imp.setIconSize(QSize(16, 16))
        imp.setCursor(Qt.PointingHandCursor)
        imp.clicked.connect(self.import_cookies)
        crow.addWidget(QLabel("Navegador:", objectName="fieldLabel"))
        crow.addWidget(self.browser, 1)
        crow.addWidget(imp)
        cb.addLayout(crow)
        self.cookie_status = QLabel("Sin archivo de cookies", objectName="hint")
        self.cookie_status.setWordWrap(True)
        cb.addWidget(self.cookie_status)
        lay.addWidget(self.cookie_block)
        return self.advanced

    def _build_progress_panel(self) -> QFrame:
        panel, v = self._panel("DESCARGA")

        actions = QHBoxLayout()
        actions.setSpacing(12)
        self.download_btn = QPushButton("  INICIAR DESCARGA", objectName="downloadButton")
        self.download_btn.setIcon(svg_icon("download", P["ink"], disabled="#7F7596", size=20))
        self.download_btn.setIconSize(QSize(20, 20))
        self.download_btn.setCursor(Qt.PointingHandCursor)
        self.download_btn.clicked.connect(self.download)
        self.cancel_btn = QPushButton("  CANCELAR", objectName="cancelButton")
        self.cancel_btn.setIcon(svg_icon("stop", P["err"], disabled=P["off"], size=16))
        self.cancel_btn.setIconSize(QSize(16, 16))
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel)
        actions.addWidget(self.download_btn, 3)
        actions.addWidget(self.cancel_btn, 1)
        v.addLayout(actions)
        v.addSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(10)
        self.stage_dot = Dot(P["off"])
        self.progress_label = QLabel("Esperando una descarga", objectName="stage")
        self.progress_value = QLabel("0%", objectName="percent")
        top.addWidget(self.stage_dot, alignment=Qt.AlignVCenter)
        top.addWidget(self.progress_label)
        top.addStretch()
        top.addWidget(self.progress_value)
        v.addLayout(top)

        self.progress = QProgressBar(textVisible=False)
        self.progress.setRange(0, 100)
        v.addWidget(self.progress)

        stats = QHBoxLayout()
        stats.setSpacing(24)
        self.stat_speed = self._stat(stats, "VELOCIDAD")
        self.stat_eta = self._stat(stats, "TIEMPO RESTANTE")
        self.stat_out = self._stat(stats, "SALIDA")
        stats.addStretch()
        v.addLayout(stats)

        self.banner = Banner()
        self.banner.action_clicked.connect(self._open_last_download)
        v.addWidget(self.banner)

        self.log_section = Collapsible("Registro de actividad", "", "history", flat=True)
        self.log = QTextEdit(readOnly=True)
        self.log.setMinimumHeight(96)
        self.log.setMaximumHeight(140)
        self.log.setPlaceholderText("La actividad de NovaDL aparecerá aquí.")
        self.log_section.body_layout.setContentsMargins(0, 0, 0, 0)
        self.log_section.body_layout.addWidget(self.log)
        v.addWidget(self.log_section)
        self._set_stage("Esperando una descarga", "idle")
        return panel

    # -- helpers de UI ----------------------------------------------------- #
    @staticmethod
    def _panel(caption: str) -> tuple[QFrame, QVBoxLayout]:
        panel = QFrame(objectName="panel")
        v = QVBoxLayout(panel)
        v.setContentsMargins(20, 16, 20, 20)
        v.setSpacing(12)
        v.addWidget(QLabel(caption, objectName="caption"))
        return panel, v

    @staticmethod
    def _block_title(icon: str, title: str, hint: str = "") -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(icon_label(icon, P["accent"], 16))
        row.addWidget(QLabel(title, objectName="blockTitle"))
        if hint:
            row.addWidget(QLabel(hint, objectName="hint"))
        row.addStretch()
        return row

    @staticmethod
    def _divider() -> QFrame:
        return QFrame(objectName="divider")

    @staticmethod
    def _stat(parent: QHBoxLayout, caption: str) -> QLabel:
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(QLabel(caption, objectName="statCaption"))
        value = QLabel("—", objectName="statValue")
        col.addWidget(value)
        parent.addLayout(col)
        return value

    @staticmethod
    def _nav(text: str, icon: str, checkable: bool = False) -> QPushButton:
        btn = QPushButton("  " + text, objectName="navButton")
        btn.setIcon(svg_icon(icon, P["muted"], hover=P["text"], size=18, checked=P["accent"]))
        btn.setIconSize(QSize(18, 18))
        btn.setCheckable(checkable)
        btn.setCursor(Qt.PointingHandCursor)
        return btn

    def _goto(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        self.nav_buttons[index].setChecked(True)
        if index == 1:
            self._refresh_history()

    def _open_cookie_settings(self) -> None:
        self._goto(0)
        self.advanced.set_open(True)
        self.scroll.ensureWidgetVisible(self.cookie_block, 0, 60)

    def _update_cookie_summary(self) -> None:
        if self.cookie_file:
            text = "Archivo: " + Path(self.cookie_file).name
        elif BROWSERS.get(self.browser.currentText()):
            text = "Navegador: " + self.browser.currentText()
        else:
            text = "Sin cookies configuradas"
        self.cookie_summary.setText(text)

    def _set_status(self, text: str, state: str) -> None:
        self.status.set_state(text, state)

    def _set_stage(self, text: str, kind: str) -> None:
        colors = {"idle": P["off"], "busy": P["accent"], "ok": P["ok"], "warn": P["warn"],
                  "error": P["err"]}
        self.progress_label.setText(text)
        self.stage_dot.set_color(colors[kind])

    def _set_progress(self, pct: int, animate: bool = True) -> None:
        self.progress_value.setText(f"{pct}%")
        if self._bar_anim is not None:
            self._bar_anim.stop()
        if not animate or pct == 0:
            self.progress.setValue(pct)
            return
        self._bar_anim = QPropertyAnimation(self.progress, b"value", self)
        self._bar_anim.setDuration(240)
        self._bar_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._bar_anim.setStartValue(self.progress.value())
        self._bar_anim.setEndValue(pct)
        self._bar_anim.start()

    def _log(self, message: str) -> None:
        self.log.append(f"[{datetime.now():%H:%M:%S}] {message}")

    def _set_busy(self, busy: bool) -> None:
        self.download_btn.setEnabled(not busy)
        self.analyze_btn.setEnabled(not busy)
        self.url.setEnabled(not busy)
        self.cancel_btn.setEnabled(busy and self.worker is not None and self.worker.mode == "download")

    def _format_changed(self, value: str) -> None:
        is_video = value == "MP4"
        self.quality.setEnabled(is_video)
        self.quality_hint.setVisible(not is_video)

    # -- vista previa ------------------------------------------------------ #
    def _reset_preview(self) -> None:
        self.thumb.setPixmap(svg_pixmap("image", P["off"], 44))
        self.det_title.setText("Pega un enlace para comenzar")
        self.channel_row.setVisible(False)
        clear_layout(self.chips_layout)
        self.chips.setVisible(False)
        self.det_meta.setText("Arrastra un enlace a la ventana o pulsa Pegar, y luego Analizar.")
        self.det_meta.setVisible(True)

    # -- persistencia ------------------------------------------------------ #
    def _load_settings(self) -> None:
        s = self.settings
        self.destination.setText(s.value("destination", str(DEFAULT_DEST)))
        self.format.setCurrentText(s.value("format", "MP3"))
        self.quality.setCurrentText(s.value("quality", "Mejor disponible"))
        self.browser.setCurrentText(s.value("browser", "Ninguno"))
        self._format_changed(self.format.currentText())
        if str(s.value("advanced_open", "false")).lower() == "true":
            self.advanced.set_open(True, animate=False)

    def closeEvent(self, event) -> None:  # noqa: N802
        s = self.settings
        s.setValue("destination", self.destination.text())
        s.setValue("format", self.format.currentText())
        s.setValue("quality", self.quality.currentText())
        s.setValue("browser", self.browser.currentText())
        s.setValue("advanced_open", self.advanced.is_open())
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(3000)
        super().closeEvent(event)

    # -- drag & drop ------------------------------------------------------- #
    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasText() or event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        md = event.mimeData()
        text = md.urls()[0].toString() if md.hasUrls() else md.text().strip()
        self._goto(0)
        self.url.setText(text)
        self.analyze()

    # -- acciones ---------------------------------------------------------- #
    def import_cookies(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Seleccionar cookies", str(Path.home()),
            "Archivos de cookies (*.txt);;Todos los archivos (*)")
        if path:
            self.cookie_file = path
            self.cookie_status.setText("Archivo: " + Path(path).name)
            self.browser.setCurrentText("Ninguno")
            self._update_cookie_summary()
            self._log("Archivo de cookies importado (se mantiene local).")

    def browse_destination(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Carpeta de destino", self.destination.text())
        if path:
            self.destination.setText(path)

    def open_destination(self) -> None:
        path = Path(self.destination.text()).expanduser()
        path.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])

    def clean_temp(self) -> None:
        dest = Path(self.destination.text()).expanduser()
        files = [p for pat in ("*.part", "*.ytdl", "*.temp") for p in dest.glob(pat)] if dest.is_dir() else []
        if not files:
            QMessageBox.information(self, APP_NAME, "No hay archivos parciales en la carpeta de destino.")
            return
        if QMessageBox.question(self, APP_NAME, f"Se eliminarán {len(files)} archivo(s) parcial(es). ¿Continuar?") \
                != QMessageBox.Yes:
            return
        removed = 0
        for f in files:
            try:
                f.unlink()
                removed += 1
            except OSError as exc:
                self._log(f"No se pudo borrar {f.name}: {exc}")
        self._log(f"Parciales eliminados: {removed}")

    def _collect(self) -> Options:
        return Options(
            url=self.url.text().strip(),
            destination=self.destination.text().strip(),
            fmt=self.format.currentText(),
            quality=self.quality.currentText(),
            browser=self.browser.currentText(),
            cookie_file=self.cookie_file,
            start=self.start.text(),
            end=self.end.text(),
            precise=self.precise.isChecked(),
        )

    def _validate(self, opts: Options, mode: str) -> bool:
        def warn(title: str, msg: str) -> bool:
            if mode == "download" and (opts.start.strip() or opts.end.strip()):
                self.advanced.set_open(True)
            QMessageBox.warning(self, title, msg)
            return False

        if not opts.url:
            return warn("Falta el enlace", "Pega un enlace antes de continuar.")
        if not opts.url.lower().startswith(("http://", "https://")):
            return warn("Enlace no válido", "El enlace debe comenzar con http:// o https://.")
        if mode == "download":
            if bool(opts.start.strip()) != bool(opts.end.strip()):
                return warn("Recorte incompleto", "Indica inicio y final, o deja ambos vacíos.")
            try:
                if opts.start.strip():
                    s, e = parse_time(opts.start), parse_time(opts.end)
                    if e <= s:
                        return warn("Recorte no válido", "El final debe ser mayor que el inicio.")
            except ValueError as exc:
                return warn("Recorte no válido", str(exc))
            if (opts.fmt == "MP3" or opts.start.strip()) and not self.has_ffmpeg:
                return warn("FFmpeg requerido", "Instala FFmpeg y agrégalo al PATH para esta operación.")
        return True

    def _start(self, mode: str) -> None:
        if self.worker and self.worker.isRunning():
            return
        opts = self._collect()
        if not self._validate(opts, mode):
            return
        self._mode = mode
        self.banner.dismiss()
        self._set_progress(0, animate=False)
        self.stat_speed.setText("—")
        self.stat_eta.setText("—")
        if mode == "download":
            out = "MP3 · Audio" if opts.fmt == "MP3" else f"MP4 · {opts.quality}"
            self.stat_out.setText(out)
            self._job = {"url": opts.url, "format": opts.fmt, "dest": opts.destination,
                         "title": "", "filepath": ""}
        self._set_stage("Analizando enlace…" if mode == "info" else "Iniciando descarga…", "busy")
        self._set_status("PROCESANDO", "busy")

        self.worker = Worker(mode, opts)
        self.worker.progress.connect(self._on_progress)
        self.worker.info_ready.connect(self._on_info)
        self.worker.download_done.connect(self._on_download_done)
        self.worker.finished_ok.connect(self._on_finished)
        self.worker.failed.connect(self._on_error)
        self.worker.cancelled.connect(self._on_cancelled)
        self.worker.finished.connect(self._cleanup_worker)
        self._set_busy(True)
        self.worker.start()

    def analyze(self) -> None:
        self._start("info")

    def download(self) -> None:
        self._start("download")

    def cancel(self) -> None:
        if self.worker:
            self.worker.cancel()
            self.cancel_btn.setEnabled(False)
            self._set_stage("Cancelando…", "warn")

    # -- historial --------------------------------------------------------- #
    def _record_history(self, status: str) -> None:
        job = self._job
        if not job:
            return
        filepath = job.get("filepath", "")
        if filepath:
            name = Path(filepath).name
        else:
            name = job.get("title") or (
                self._analyzed["title"] if self._analyzed["url"] == job.get("url") else "") \
                or job.get("url", "")
        self.history.add(name, job.get("format", ""), status, filepath, job.get("dest", ""))
        self._refresh_history()

    def _refresh_history(self) -> None:
        self.history_page.set_items(self.history.items)

    def _open_history_entry(self, entry: dict) -> None:
        path = Path(entry.get("path", "")) if entry.get("path") else None
        folder = Path(entry.get("folder", "")) if entry.get("folder") else None
        if path and path.is_file():
            reveal_in_file_manager(path)
        elif folder and folder.is_dir():
            reveal_in_file_manager(folder)
        else:
            QMessageBox.information(self, APP_NAME, "La carpeta de destino ya no existe.")

    def _clear_history(self) -> None:
        if not self.history.items:
            return
        if QMessageBox.question(self, APP_NAME, "¿Borrar todo el historial de descargas?\n"
                                "Los archivos descargados no se eliminan.") != QMessageBox.Yes:
            return
        self.history.clear()
        self._refresh_history()

    def _open_last_download(self) -> None:
        filepath = self._job.get("filepath", "")
        if filepath and Path(filepath).is_file():
            reveal_in_file_manager(Path(filepath))
        else:
            self.open_destination()

    # -- señales del worker ------------------------------------------------ #
    def _on_progress(self, data: dict) -> None:
        self._set_progress(int(data.get("percent", 0)))
        self._set_stage(data.get("status", "Descargando"), "busy")
        self.stat_speed.setText(data.get("speed") or "—")
        self.stat_eta.setText(data.get("eta") or "—")

    def _on_info(self, info: dict, thumb: bytes) -> None:
        title = info.get("title") or "Sin título"
        uploader = info.get("uploader") or info.get("channel") or ""
        self._analyzed = {"url": self.url.text().strip(), "title": title}
        self.det_title.setText(title)
        self.det_channel.setText(uploader or "Origen no disponible")
        self.channel_row.setVisible(True)

        clear_layout(self.chips_layout)
        resolution = (f"{info['height']}p" if info.get("height") else info.get("resolution") or "")
        views = fmt_count(info.get("view_count"))
        for icon, text in (
            ("clock", info.get("duration_string") or ""),
            ("eye", f"{views} vistas" if views else ""),
            ("calendar", fmt_upload_date(info.get("upload_date"))),
            ("monitor", resolution if resolution != "audio only" else ""),
            ("globe", info.get("extractor_key") or ""),
        ):
            if text:
                self.chips_layout.addWidget(MetaChip(icon, text))
        has_chips = self.chips_layout.count() > 0
        self.chips.setVisible(has_chips)
        self.det_meta.setVisible(not has_chips)
        if not has_chips:
            self.det_meta.setText("No hay más información disponible para este enlace.")

        pix = QPixmap()
        if thumb and pix.loadFromData(thumb):
            self.thumb.setPixmap(rounded_cover(pix, 256, 144, 12))
        else:
            self.thumb.setPixmap(svg_pixmap("image", P["off"], 44))
        self._set_stage("Enlace analizado", "ok")
        self._set_status("LISTO", "ok")
        self._log("Analizado: " + title)

    def _on_download_done(self, result: dict) -> None:
        self._job["title"] = result.get("title", "")
        self._job["filepath"] = result.get("filepath", "")

    def _on_finished(self, dest: str) -> None:
        self._set_progress(100)
        self.stat_eta.setText("—")
        self._set_stage("Descarga completada", "ok")
        self._set_status("LISTO", "ok")
        self._log("Descarga finalizada. Carpeta: " + dest)
        self._record_history("completed")
        name = Path(self._job.get("filepath", "")).name
        text = "La descarga ha finalizado correctamente."
        if name:
            text += f"\n{name}"
        self.banner.show_message("ok", text, "Abrir carpeta")

    def _on_error(self, message: str) -> None:
        self._set_status("ERROR", "error")
        self._set_stage("Error", "error")
        self._log("ERROR: " + message)
        if self._mode == "download":
            self._record_history("failed")
        self.banner.show_message(
            "error",
            f"No se pudo completar.\n{message[:600]}\n\n"
            "Si el sitio requiere sesión, importa un archivo de cookies o elige tu navegador "
            "en Configuración avanzada.")

    def _on_cancelled(self) -> None:
        self._set_status("CANCELADO", "error")
        self._set_stage("Descarga cancelada", "warn")
        self._log("Descarga cancelada por el usuario.")
        if self._mode == "download":
            self._record_history("cancelled")
        self.banner.show_message(
            "warn", "Descarga cancelada. Puedes borrar los restos con «Limpiar parciales».")

    def _cleanup_worker(self) -> None:
        self.worker = None
        self._set_busy(False)


# --------------------------------------------------------------------------- #
# Estilos
# --------------------------------------------------------------------------- #
STYLE = Template("""
* { outline: none; }
QMainWindow, QWidget#content { background: $bg; color: $text; }
QWidget#scrollBody { background: transparent; }
QLabel { color: $text; font-size: 12px; background: transparent; }
QToolTip { background: $card; color: $text; border: 1px solid $line2; border-radius: 6px; padding: 5px 8px; }

/* ---- Barra lateral ---- */
QFrame#sidebar { background: $panel; border: none; border-right: 1px solid $line; }
QLabel#brand { color: $text; font-size: 19px; font-weight: 700; }
QLabel#eyebrow { color: $accent; font-size: 9px; font-weight: 700; letter-spacing: 2px; }
QLabel#sideLabel { color: $dim; font-size: 10px; font-weight: 700; letter-spacing: 1px; padding-left: 8px; }
QLabel#sideHint { color: $dim; font-size: 11px; padding-left: 8px; }
QLabel#engineOk { color: $ok; font-size: 12px; }
QLabel#engineOff { color: $dim; font-size: 12px; }
QPushButton#navButton { background: transparent; color: $muted; text-align: left; padding: 10px 12px; border: none; border-left: 3px solid transparent; border-radius: 8px; font-size: 13px; font-weight: 500; }
QPushButton#navButton:hover { background: $card_lo; color: $text; }
QPushButton#navButton:checked { background: $accent_soft; color: $accent; border-left: 3px solid $accent; font-weight: 600; }

/* ---- Tipografía ---- */
QLabel#pageTitle { color: $text; font-size: 24px; font-weight: 700; }
QLabel#sectionHeading { color: $text; font-size: 18px; font-weight: 700; }
QLabel#muted { color: $muted; font-size: 12px; }
QLabel#hint { color: $dim; font-size: 11px; }
QLabel#caption { color: $muted; font-size: 10px; font-weight: 700; letter-spacing: 1.5px; }
QLabel#fieldLabel { color: $muted; font-size: 11px; font-weight: 600; }
QLabel#blockTitle { color: $text; font-size: 12px; font-weight: 600; }
QLabel#detailTitle { color: $text; font-size: 17px; font-weight: 600; }
QLabel#detailMeta { color: $muted; font-size: 13px; }
QLabel#footer { color: $dim; font-size: 10px; padding: 6px; }
QLabel#thumb { background: $card; border: 1px solid $line; border-radius: 12px; }

/* ---- Superficies ---- */
QFrame#panel { background: $panel; border: 1px solid $line; border-radius: 14px; }
QFrame#divider { background: $line; border: none; min-height: 1px; max-height: 1px; }
QFrame#metaChip { background: $card; border: 1px solid $line; border-radius: 9px; }
QLabel#metaChipText { color: $muted; font-size: 11px; font-weight: 500; }

/* ---- Estado ---- */
QFrame#status { border: none; border-radius: 10px; }
QLabel#statusText { font-size: 10px; font-weight: 800; letter-spacing: 1px; background: transparent; }
QFrame#status[state="ok"]    { background: $ok_soft; }
QFrame#status[state="busy"]  { background: $warn_soft; }
QFrame#status[state="error"] { background: $err_soft; }
QFrame#status[state="ok"] QLabel#statusText    { color: $ok; }
QFrame#status[state="busy"] QLabel#statusText  { color: $warn; }
QFrame#status[state="error"] QLabel#statusText { color: $err; }

/* ---- Campos ---- */
QLineEdit, QComboBox { background: $card; color: $text; border: 1px solid $line; border-radius: 10px; padding: 9px 12px; min-height: 20px; selection-background-color: $accent_ring; selection-color: $text; }
QLineEdit#urlInput { padding: 11px 12px; font-size: 13px; }
QLineEdit:hover, QComboBox:hover { border-color: $line2; }
QLineEdit:focus, QComboBox:focus { border: 1px solid $accent; }
QLineEdit:disabled, QComboBox:disabled { color: $off; background: $panel; }
QComboBox::drop-down { border: none; width: 28px; background: transparent; }
QComboBox::down-arrow { image: none; }
QComboBox QAbstractItemView { background: $card; color: $text; selection-background-color: $accent_soft; selection-color: $accent; border: 1px solid $line2; border-radius: 8px; padding: 4px; }

/* ---- Botones ---- */
QPushButton { background: $card; color: $text; border: none; border-radius: 10px; padding: 9px 16px; font-size: 12px; font-weight: 600; }
QPushButton:hover { background: $card_hi; }
QPushButton:pressed { background: $card_lo; }
QPushButton:disabled { color: $off; background: $panel; }
QPushButton#primaryButton, QPushButton#downloadButton { background: $accent; color: $ink; font-weight: 700; }
QPushButton#primaryButton { padding: 11px 20px; min-width: 92px; }
QPushButton#downloadButton { font-size: 13px; letter-spacing: 1px; padding: 15px; }
QPushButton#primaryButton:hover, QPushButton#downloadButton:hover { background: $accent_hi; }
QPushButton#primaryButton:pressed, QPushButton#downloadButton:pressed { background: $accent_lo; }
QPushButton#primaryButton:disabled, QPushButton#downloadButton:disabled { background: $accent_dis; color: $accent_dis_text; }
QPushButton#secondaryButton { background: $card; color: $text; padding: 11px 16px; }
QPushButton#cancelButton { background: $err_soft; color: $err; font-size: 13px; font-weight: 700; padding: 15px; }
QPushButton#cancelButton:hover { background: $err_hover; }
QPushButton#cancelButton:disabled { background: $panel; color: $off; }
QPushButton#iconButton { background: transparent; padding: 8px; border-radius: 8px; }
QPushButton#iconButton:hover { background: $card; }

/* ---- Selector de formato y calidad ---- */
QPushButton#formatCard { background: $card; border: 1px solid $line; border-radius: 12px; text-align: left; padding: 0; }
QPushButton#formatCard:hover { background: $card_hi; border-color: $line2; }
QPushButton#formatCard:checked { background: $accent_soft2; border: 1px solid $accent; }
QLabel#fcIcon { background: $panel; border-radius: 11px; }
QPushButton#formatCard:checked QLabel#fcIcon { background: $accent_soft; }
QLabel#fcTitle { color: $text; font-size: 16px; font-weight: 700; }
QLabel#fcSub { color: $muted; font-size: 11px; }
QPushButton#chip { background: $card; color: $muted; border: 1px solid $line; border-radius: 16px; padding: 7px 16px; font-size: 12px; font-weight: 600; }
QPushButton#chip:hover { color: $text; border-color: $line2; }
QPushButton#chip:checked { background: $accent_soft; color: $accent; border: 1px solid $accent_ring; border-radius: 16px; }
QPushButton#chip:disabled { background: $panel; color: $off; border: 1px solid $line; border-radius: 16px; }
QPushButton#chip:checked:disabled { background: $panel; color: $off; border: 1px solid $line2; border-radius: 16px; }

/* ---- Secciones desplegables ---- */
QFrame#collapsible { background: $panel; border: 1px solid $line; border-radius: 14px; }
QFrame#collapsible[flat="true"] { background: transparent; border: none; }
QPushButton#collapseHeader { background: transparent; border: none; border-radius: 12px; padding: 0; text-align: left; }
QPushButton#collapseHeader:hover { background: $card_lo; }
QLabel#collTitle { color: $text; font-size: 13px; font-weight: 600; }
QLabel#collHint { color: $dim; font-size: 11px; }
QWidget#collBody { background: transparent; }
QCheckBox { color: $muted; spacing: 10px; font-size: 12px; }
QCheckBox:disabled { color: $off; }
QCheckBox::indicator { width: 18px; height: 18px; border: 1.5px solid $line2; border-radius: 5px; background: $card; }
QCheckBox::indicator:hover { border-color: $accent; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; }

/* ---- Progreso y mensajes ---- */
QLabel#stage { color: $text; font-size: 13px; font-weight: 600; }
QLabel#percent { color: $text; font-size: 28px; font-weight: 700; }
QLabel#statCaption { color: $dim; font-size: 9px; font-weight: 700; letter-spacing: 1px; }
QLabel#statValue { color: $text; font-size: 14px; font-weight: 600; }
QProgressBar { background: $card; border: none; border-radius: 4px; min-height: 8px; max-height: 8px; }
QProgressBar::chunk { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 $accent_lo, stop:1 $accent_hi); border-radius: 4px; }
QFrame#banner { background: $card; border: 1px solid $line; border-radius: 12px; }
QFrame#banner[kind="ok"]    { background: $ok_soft; border: 1px solid $ok_line; }
QFrame#banner[kind="warn"]  { background: $warn_soft; border: 1px solid $warn_line; }
QFrame#banner[kind="error"] { background: $err_soft; border: 1px solid $err_line; }
QLabel#bannerText { color: $text; font-size: 12px; }
QPushButton#bannerAction { background: transparent; color: $text; border: 1px solid $line2; border-radius: 8px; padding: 7px 14px; }
QPushButton#bannerAction:hover { background: $card_hi; }
QPushButton#bannerClose { background: transparent; border-radius: 6px; padding: 4px; }
QPushButton#bannerClose:hover { background: $card_hi; }
QTextEdit { background: $card; color: $muted; border: 1px solid $line; border-radius: 10px; padding: 8px; font-size: 11px; }

/* ---- Historial ---- */
QFrame#historyRow { background: $panel; border: 1px solid $line; border-radius: 12px; }
QFrame#historyRow:hover { border-color: $line2; background: $card_lo; }
QLabel#histIcon { background: $card; border-radius: 11px; }
QLabel#histName { color: $text; font-size: 13px; font-weight: 600; }
QLabel#histMeta { color: $muted; font-size: 11px; }
QLabel#pill { border-radius: 9px; padding: 4px 11px; font-size: 10px; font-weight: 700; }
QLabel#pill[kind="ok"]    { color: $ok; background: $ok_soft; }
QLabel#pill[kind="warn"]  { color: $warn; background: $warn_soft; }
QLabel#pill[kind="error"] { color: $err; background: $err_soft; }
QFrame#emptyState { background: $panel; border: 1px dashed $line2; border-radius: 14px; }
QLabel#emptyTitle { color: $text; font-size: 15px; font-weight: 600; }

/* ---- Scroll y diálogos ---- */
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px 0; }
QScrollBar::handle:vertical { background: $line2; border-radius: 3px; min-height: 32px; margin: 0 2px; }
QScrollBar::handle:vertical:hover { background: $dim; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0 2px; }
QScrollBar::handle:horizontal { background: $line2; border-radius: 3px; min-width: 32px; margin: 2px 0; }
QScrollBar::handle:horizontal:hover { background: $dim; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QMessageBox, QDialog { background: $panel; }
QMessageBox QLabel { color: $text; font-size: 12px; }
""").substitute(P)


def main() -> None:
    if sys.platform == "win32":
        # Identidad propia en la barra de tareas de Windows (muestra Nova.ico, no el de Python).
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("NovaDL.Downloader.2")
        except Exception:  # noqa: BLE001
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(ORG_NAME)
    app.setWindowIcon(app_icon())
    font = QFont("Segoe UI", 10)
    font.setFamilies(["Segoe UI", "Segoe UI Variable", "Arial", "Helvetica"])
    app.setFont(font)
    window = NovaDL()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()