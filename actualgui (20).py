#!/usr/bin/env python3
"""
MinecraftConsoleLauncher GUI Edition -- PyQt6 GUI front-end for launcher.py
(the offline Minecraft launcher).

launcher.py stays a fully working, unmodified CLI tool -- this file just
imports it and drives its existing functions from a Qt UI instead of
argparse/terminal prompts. Anything long-running (downloads, installs,
launching the game, starting a server) runs on a background QThread so the
UI never freezes; console output from launcher.py (which uses plain
print()) is captured and shown in a log panel at the bottom of the window.

Run:
    python gui.py

Requires everything launcher.py requires (requests, colorama) plus PyQt6:
    pip install PyQt6 requests colorama
"""

import html
import json
import platform
import re
import shutil
import sys
import types
from pathlib import Path

from PyQt6.QtCore import (
    Qt, QThread, pyqtSignal, QObject, QProcess, QSize, QTimer, QSettings,
    QPropertyAnimation, QEasingCurve, QSequentialAnimationGroup, pyqtProperty,
    QRectF, QPointF, QUrl,
)
from PyQt6.QtGui import (
    QFont, QTextCursor, QColor, QTextCharFormat, QKeySequence, QShortcut,
    QPainter, QPainterPath, QDesktopServices,
)
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QTabWidget, QTabBar, QVBoxLayout, QHBoxLayout,
    QFormLayout, QLabel, QLineEdit, QPushButton, QComboBox, QSpinBox,
    QTableWidget, QTableWidgetItem, QHeaderView, QPlainTextEdit, QCheckBox,
    QListWidget, QListWidgetItem, QDialog, QDialogButtonBox, QMessageBox,
    QSplitter, QGroupBox, QFileDialog, QAbstractItemView, QInputDialog,
    QDoubleSpinBox, QStyle, QSizePolicy, QGraphicsOpacityEffect, QSlider,
    QColorDialog, QScrollArea, QTextBrowser,
)

import launcher as lc

# playit.gg agent -- downloaded on demand, avoids exposing the home IP directly
# by tunneling through playit.gg's relay instead of forwarding the router port.
#
# v1.0.x ships two different binaries: "playit" is the daemon that holds the
# actual tunnel connection, and "playit-cli" is a separate frontend used to
# claim/provision it (talks to the daemon over a local IPC socket). Linux
# ships both. Windows only ships the single unified exe/msi (no standalone
# CLI asset exists for it), which handles claiming itself when run directly.
PLAYIT_RELEASE_TAG = "v1.0.10"
PLAYIT_ASSET_BASE = f"https://github.com/playit-cloud/playit-agent/releases/download/{PLAYIT_RELEASE_TAG}"
PLAYIT_ASSETS = {
    ("windows", "amd64"): "playit-windows-x86_64-signed.exe",
    ("linux", "amd64"): "playit-linux-amd64",
    ("linux", "aarch64"): "playit-linux-aarch64",
    ("linux", "armv7"): "playit-linux-armv7",
    ("linux", "i686"): "playit-linux-i686",
}
PLAYIT_CLI_ASSETS = {
    ("linux", "amd64"): "playit-cli-linux-amd64",
    ("linux", "aarch64"): "playit-cli-linux-aarch64",
    ("linux", "armv7"): "playit-cli-linux-armv7",
    ("linux", "i686"): "playit-cli-linux-i686",
}

# GUI mode never has a terminal to prompt on. A handful of launcher.py's
# lower-level helpers call input() as a last-resort confirmation; patch it
# so a stray call returns "no" instead of hanging a background thread
# forever waiting on stdin that will never come.
lc.input = lambda *a, **k: "n"

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
SN = types.SimpleNamespace


# ---------------------------------------------------------------------------
# Theme
# ---------------------------------------------------------------------------
# The whole app is themed from a single dict. Buttons tagged with the
# dynamic "accent" or "destructive" property (see mkbtn()) pick up the
# matching accent colors. Users can tweak the palette live from the
# Settings tab; changes persist via QSettings.

def _clamp(v):
    return max(0, min(255, v))


def lighten(hexcolor, amount):
    """Blend a #rrggbb color toward white by `amount` (0-1)."""
    c = QColor(hexcolor)
    r = _clamp(int(c.red() + (255 - c.red()) * amount))
    g = _clamp(int(c.green() + (255 - c.green()) * amount))
    b = _clamp(int(c.blue() + (255 - c.blue()) * amount))
    return QColor(r, g, b).name()


def darken(hexcolor, amount):
    """Blend a #rrggbb color toward black by `amount` (0-1)."""
    c = QColor(hexcolor)
    r = _clamp(int(c.red() * (1 - amount)))
    g = _clamp(int(c.green() * (1 - amount)))
    b = _clamp(int(c.blue() * (1 - amount)))
    return QColor(r, g, b).name()


def _is_dark(hexcolor):
    c = QColor(hexcolor)
    return (c.red() * 299 + c.green() * 587 + c.blue() * 114) / 1000 < 140


DEFAULT_THEME = {
    "accent": "#5b8def",
    "destructive": "#e5534b",
    "bg": "#1e1f26",
    "bg_alt": "#262832",
    "bg_elev": "#2d2f3a",
    "text": "#e6e6ea",
    "text_dim": "#9a9ca8",
    "border": "#3a3d4a",
    "gradient": True,
    "gradient_start": "#82abf5",
    "gradient_end": "#5b8def",
    "radius": 6,
    "font_size": 10,
}

THEME_PRESETS = {
    "Default (blue)": dict(DEFAULT_THEME),
    "Emerald": {**DEFAULT_THEME, "accent": "#3fb977", "gradient_start": lighten("#3fb977", 0.28), "gradient_end": "#3fb977"},
    "Grape": {**DEFAULT_THEME, "accent": "#9b6bf2", "gradient_start": lighten("#9b6bf2", 0.28), "gradient_end": "#9b6bf2"},
    "Sunset": {**DEFAULT_THEME, "accent": "#f2894e", "destructive": "#d8434a", "gradient_start": lighten("#f2894e", 0.28), "gradient_end": "#f2894e"},
    "Midnight blue": {**DEFAULT_THEME, "bg": "#151821", "bg_alt": "#1c2130", "bg_elev": "#232a3d", "border": "#2b3247"},
    "Slate light": {
        "accent": "#3568d4", "destructive": "#c93838",
        "bg": "#eceef2", "bg_alt": "#dfe2e8", "bg_elev": "#f5f6f9", "text": "#20232b",
        "text_dim": "#6b6f7a", "border": "#c7cbd4", "gradient": True,
        "gradient_start": lighten("#3568d4", 0.28), "gradient_end": "#3568d4",
        "radius": 6, "font_size": 10,
    },
}


def build_stylesheet(theme):
    accent = theme["accent"]
    accent_hover = lighten(accent, 0.15)
    destructive = theme["destructive"]
    destructive_hover = lighten(destructive, 0.12)
    bg = theme["bg"]
    bg_alt = theme["bg_alt"]
    bg_elev = theme["bg_elev"]
    text = theme["text"]
    dark_bg = _is_dark(bg)
    # text_dim/border: literal theme colors now, but fall back to the old
    # auto-computed values if a saved settings file predates those keys.
    text_dim = theme.get("text_dim") or (darken(text, 0.35) if not dark_bg else lighten(bg_elev, 0.35))
    border = theme.get("border") or (lighten(bg, 0.18) if dark_bg else darken(bg, 0.14))
    console_bg = darken(bg, 0.12) if dark_bg else darken(bg, 0.04)
    r = theme.get("radius", 6)
    r_sm = max(0, r - 1)
    fs = theme.get("font_size", 10)
    use_gradient = theme.get("gradient", True)
    grad_start = theme.get("gradient_start") or lighten(accent, 0.28)
    grad_end = theme.get("gradient_end") or accent
    accent_bg = (
        f"qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {grad_start}, stop:1 {grad_end})"
        if use_gradient else accent
    )
    accent_bg_hover = (
        f"qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {lighten(grad_start, 0.15)}, stop:1 {lighten(grad_end, 0.15)})"
        if use_gradient else accent_hover
    )

    return f"""
* {{
    color: {text};
    font-family: "Segoe UI", "Cantarell", sans-serif;
    font-size: {fs}pt;
}}
QMainWindow, QWidget {{ background: {bg}; }}
QLabel {{ background: transparent; }}
QLabel[role="heading"] {{ font-size: {fs + 2}pt; font-weight: 600; padding: 2px 0; }}
QLabel[role="dim"] {{ color: {text_dim}; }}

QTabWidget::pane {{ border: 1px solid {border}; border-radius: {r}px; top: -1px; background: {bg_alt}; }}
QTabBar::tab {{
    background: {bg};
    color: {text_dim};
    padding: 9px 18px;
    margin-right: 2px;
    border-top-left-radius: {r}px;
    border-top-right-radius: {r}px;
}}
QTabBar::tab:selected {{ background: {bg_alt}; color: {text}; font-weight: 600; }}
QTabBar::tab:hover:!selected {{ color: {text}; background: {darken(bg_alt, 0.08) if dark_bg else darken(bg_alt, 0.03)}; }}

QGroupBox {{
    border: 1px solid {border};
    border-radius: {r + 2}px;
    margin-top: 16px;
    padding-top: 12px;
    background: {bg_alt};
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
    color: {text_dim};
}}

QPushButton {{
    background: {bg_elev};
    border: 1px solid {border};
    border-radius: {r}px;
    padding: 7px 16px;
    min-height: 20px;
}}
QPushButton:hover {{ border-color: {accent}; }}
QPushButton:pressed {{ border-color: {accent}; }}
QPushButton:disabled {{ color: {text_dim}; background: {bg_alt}; }}
QPushButton[accent="true"] {{
    background: {accent_bg};
    border-color: {accent};
    color: #ffffff;
    font-weight: 600;
}}
QPushButton[accent="true"]:hover {{
    background: {accent_bg_hover};
}}
QPushButton[destructive="true"] {{ background: transparent; border-color: {destructive}; color: {destructive}; }}
QPushButton[destructive="true"]:hover {{ background: {destructive}; color: #ffffff; }}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {bg};
    border: 1px solid {border};
    border-radius: {r_sm}px;
    padding: 6px 8px;
    selection-background-color: {accent};
}}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{ border-color: {lighten(border, 0.3) if dark_bg else darken(border, 0.15)}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border: 1px solid {accent}; background: {lighten(bg, 0.04) if dark_bg else darken(bg, 0.015)}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background: {bg_elev}; border: 1px solid {border}; border-radius: {r_sm}px;
    selection-background-color: {accent}; outline: none; padding: 2px;
}}

QTableWidget, QListWidget {{
    background: {bg};
    border: 1px solid {border};
    border-radius: {r}px;
    gridline-color: {border};
    alternate-background-color: {bg_alt};
}}
QHeaderView::section {{
    background: {bg_elev};
    color: {text_dim};
    padding: 7px;
    border: none;
    border-bottom: 1px solid {border};
    font-weight: 600;
}}
QTableWidget::item, QListWidget::item {{ padding: 5px; border-radius: {r_sm}px; }}
QTableWidget::item:hover, QListWidget::item:hover {{ background: {bg_elev}; }}
QTableWidget::item:selected, QListWidget::item:selected {{ background: {accent}; color: #ffffff; }}

QPlainTextEdit#console {{
    background: {console_bg};
    border: 1px solid {border};
    border-radius: {r}px;
    padding: 6px;
}}
QTextBrowser {{
    background: {bg_alt};
    border: 1px solid {border};
    border-radius: {r}px;
    padding: 12px;
}}

QCheckBox::indicator {{
    width: 16px; height: 16px;
    border: 1px solid {border};
    border-radius: 4px;
    background: {bg};
}}
QCheckBox::indicator:hover {{ border-color: {accent}; }}
QCheckBox::indicator:checked {{ background: {accent}; border-color: {accent}; }}

QSlider::groove:horizontal {{ height: 4px; background: {border}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: {accent}; width: 16px; height: 16px; margin: -6px 0; border-radius: 8px;
}}

QSplitter::handle {{ background: {border}; }}
QSplitter::handle:vertical {{ height: 3px; }}

QStatusBar {{ background: {bg_alt}; border-top: 1px solid {border}; color: {text_dim}; }}
QScrollBar:vertical {{ background: {bg}; width: 12px; border: none; }}
QScrollBar::handle:vertical {{ background: {border}; border-radius: 5px; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: {accent}; }}
QScrollBar:horizontal {{ background: {bg}; height: 12px; border: none; }}
QScrollBar::handle:horizontal {{ background: {border}; border-radius: 5px; min-width: 24px; }}
QToolTip {{ background: {bg_elev}; color: {text}; border: 1px solid {border}; padding: 4px; }}
"""


class AnimatedButton(QPushButton):
    """A QPushButton with a smoothly animated hover/press overlay and a
    Material-style click ripple.

    Qt stylesheets don't support CSS-style transitions, so the usual
    QSS hover/pressed states snap instantly. This paints translucent
    overlays on top of the button -- opacity of the button itself is
    never touched, so the button never dims or disappears; it just gets
    a soft highlight on hover, a glowing edge, and a ripple that expands
    outward from the click point.

    Everything here is drawn strictly INSIDE the button's own rect, on
    top of the untouched native paint (super().paintEvent()). Two things
    were tried and reverted because they don't hold up in this app's
    tightly-packed layouts, where buttons often sit flush against a
    group box's inner edge with little to no spare margin:
      - QGraphicsDropShadowEffect for a hover "lift" -- made the widget
        render fully blank on hover on some Qt/driver combinations.
      - Actually scaling the whole button larger on hover (via a
        transformed painter, then via pixmap compositing) -- growing
        past the widget's own allocated rect visibly overflows into
        neighboring widgets/panels here, AND the real clickable hit
        region never moves with the painted scale, so the drawn button
        and where hover/clicks actually register disagree with each
        other. Confirmed via screenshots, not just theory.
    Net result: no whole-button growth. Press still gives a size cue via
    a safe INSET shrink (drawn smaller, never larger, so it can never
    overflow), alongside the tint/ripple/edge-glow.
    """

    RADIUS = 6  # kept in sync with the active theme by MainWindow

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._hover = 0.0
        self._press = 0.0
        self._ripple_radius = 0.0
        self._ripple_opacity = 0.0
        self._ripple_pos = QPointF(0, 0)

        self._hover_anim = QPropertyAnimation(self, b"hoverAmount", self)
        self._hover_anim.setDuration(150)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._press_anim = QPropertyAnimation(self, b"pressAmount", self)
        self._press_anim.setDuration(110)
        self._press_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._ripple_anim = QPropertyAnimation(self, b"rippleRadius", self)
        self._ripple_anim.setDuration(420)
        self._ripple_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._ripple_fade = QPropertyAnimation(self, b"rippleOpacity", self)
        self._ripple_fade.setDuration(420)
        self._ripple_fade.setEasingCurve(QEasingCurve.Type.InCubic)

    # -- animated properties --------------------------------------------
    def _get_hover(self):
        return self._hover

    def _set_hover(self, v):
        self._hover = v
        self.update()

    hoverAmount = pyqtProperty(float, _get_hover, _set_hover)

    def _get_press(self):
        return self._press

    def _set_press(self, v):
        self._press = v
        self.update()

    pressAmount = pyqtProperty(float, _get_press, _set_press)

    def _get_ripple_radius(self):
        return self._ripple_radius

    def _set_ripple_radius(self, v):
        self._ripple_radius = v
        self.update()

    rippleRadius = pyqtProperty(float, _get_ripple_radius, _set_ripple_radius)

    def _get_ripple_opacity(self):
        return self._ripple_opacity

    def _set_ripple_opacity(self, v):
        self._ripple_opacity = v
        self.update()

    rippleOpacity = pyqtProperty(float, _get_ripple_opacity, _set_ripple_opacity)

    def _animate(self, anim, target):
        current = self._hover if anim is self._hover_anim else self._press
        anim.stop()
        anim.setStartValue(current)
        anim.setEndValue(target)
        anim.start()

    # -- events -----------------------------------------------------------
    def enterEvent(self, event):
        super().enterEvent(event)
        if self.isEnabled():
            self._animate(self._hover_anim, 1.0)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._animate(self._hover_anim, 0.0)

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        if self.isEnabled():
            self._ripple_pos = event.position()
            diag = (self.width() ** 2 + self.height() ** 2) ** 0.5

            self._ripple_anim.stop()
            self._ripple_anim.setStartValue(0.0)
            self._ripple_anim.setEndValue(diag)
            self.rippleRadius = 0.0
            self._ripple_anim.start()

            self._ripple_fade.stop()
            self._ripple_fade.setStartValue(0.75)
            self._ripple_fade.setEndValue(0.0)
            self.rippleOpacity = 0.75
            self._ripple_fade.start()

            self._animate(self._press_anim, 1.0)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        self._animate(self._press_anim, 0.0)

    def paintEvent(self, event):
        super().paintEvent(event)
        if (
            self._hover <= 0.001
            and self._press <= 0.001
            and self._ripple_opacity <= 0.001
        ):
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Press gives a size cue by shrinking the drawn overlay INWARD --
        # never larger than self.rect(), so it can never overflow into a
        # neighboring widget the way whole-button growth did.
        inset = 2.0 * self._press
        draw_rect = QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)

        path = QPainterPath()
        path.addRoundedRect(draw_rect, max(0.0, self.RADIUS - inset), max(0.0, self.RADIUS - inset))
        painter.setClipPath(path)
        # Soft light lift on hover, expanding ripple on click, subtle dark
        # press tint on top -- all additive overlays drawn inside the
        # button's own bounds on the fully-opaque native paint, so the
        # button itself never dims, clips, or disappears.
        if self._hover > 0:
            alpha = int(28 * self._hover)
            painter.fillRect(draw_rect, QColor(255, 255, 255, alpha))
            # thin bright edge along the top -- reads as a subtle "lift"
            # without needing an out-of-bounds drop shadow
            glow_pen_alpha = int(120 * self._hover)
            painter.setPen(QColor(255, 255, 255, glow_pen_alpha))
            painter.drawLine(
                QPointF(draw_rect.left() + self.RADIUS, draw_rect.top() + 1),
                QPointF(draw_rect.right() - self.RADIUS, draw_rect.top() + 1),
            )
        if self._ripple_opacity > 0.001 and self._ripple_radius > 0:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, int(90 * self._ripple_opacity)))
            painter.drawEllipse(self._ripple_pos, self._ripple_radius, self._ripple_radius)
        if self._press > 0:
            alpha = int(45 * self._press)
            painter.fillRect(draw_rect, QColor(0, 0, 0, alpha))
        painter.end()


class AnimatedTabBar(QTabBar):
    """A QTabBar with a smoothly sliding accent underline beneath the
    selected tab. QSS handles all other tab styling (colors, hover,
    padding); this only adds the animated indicator, hand-painted on top
    of the native paint -- same safe pattern as AnimatedButton, no
    QGraphicsEffect involved.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.accent_color = "#4a9eff"
        self._underline = QRectF()
        self._underline_anim = QPropertyAnimation(self, b"underlineRect", self)
        self._underline_anim.setDuration(220)
        self._underline_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.currentChanged.connect(self._on_current_changed)

    def _get_underline(self):
        return self._underline

    def _set_underline(self, r):
        self._underline = r
        self.update()

    underlineRect = pyqtProperty(QRectF, _get_underline, _set_underline)

    def _target_rect(self, index):
        rect = QRectF(self.tabRect(index))
        return QRectF(rect.x() + 6, rect.bottom() - 3, max(0.0, rect.width() - 12), 3)

    def _on_current_changed(self, index):
        if index < 0:
            return
        target = self._target_rect(index)
        if self._underline.width() <= 0:
            self._underline = target
            self.update()
            return
        self._underline_anim.stop()
        self._underline_anim.setStartValue(self._underline)
        self._underline_anim.setEndValue(target)
        self._underline_anim.start()

    def showEvent(self, event):
        super().showEvent(event)
        # tabRect() isn't reliable before the first layout pass, so the
        # underline is (re)placed once the bar actually becomes visible.
        if self.currentIndex() >= 0:
            self._underline = self._target_rect(self.currentIndex())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.currentIndex() >= 0:
            self._underline = self._target_rect(self.currentIndex())

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._underline.width() <= 0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.accent_color))
        painter.drawRoundedRect(self._underline, 1.5, 1.5)
        painter.end()


def mkbtn(text="", icon=None, accent=False, destructive=False, tooltip=None):
    """Build an AnimatedButton with consistent icon/accent styling."""
    b = AnimatedButton(text)
    if icon is not None:
        b.setIcon(icon)
        b.setIconSize(QSize(16, 16))
    if accent:
        b.setProperty("accent", "true")
    if destructive:
        b.setProperty("destructive", "true")
    if tooltip:
        b.setToolTip(tooltip)
    return b


# ---------------------------------------------------------------------------
# stdout capture -> log panel
# ---------------------------------------------------------------------------

class EmittingStream(QObject):
    text_written = pyqtSignal(str)

    def write(self, text):
        text = ANSI_RE.sub("", text)
        if text:
            self.text_written.emit(text)

    def flush(self):
        pass


# ---------------------------------------------------------------------------
# Background worker
# ---------------------------------------------------------------------------

class Worker(QThread):
    """Runs fn(*args, **kwargs) off the GUI thread."""
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, fn, args=(), kwargs=None):
        super().__init__()
        self.fn = fn
        self.args = args
        self.kwargs = kwargs or {}

    def run(self):
        try:
            result = self.fn(*self.args, **self.kwargs)
        except SystemExit:
            self.failed.emit("Failed -- see the log above for details.")
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")
        else:
            self.done.emit(result)


def _get_json(url, params=None):
    """Like launcher.get_json, but raises instead of calling die()/sys.exit
    -- safe to call from the GUI thread for quick lookups (search, version
    lists) where a Qt dialog will handle the error."""
    r = lc._session.get(url, params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def _format_count(n):
    """Compact display for a download/follower count: 1234 -> '1.2k'."""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return str(n)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


# ---------------------------------------------------------------------------
# Small reusable dialogs
# ---------------------------------------------------------------------------

class PickDialog(QDialog):
    """Generic single-selection list picker. items is a list of (label, data)."""

    def __init__(self, title, items, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(560, 420)
        self.chosen = None
        layout = QVBoxLayout(self)
        self.list = QListWidget()
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        for label, data in items:
            it = QListWidgetItem(label)
            it.setData(Qt.ItemDataRole.UserRole, data)
            self.list.addItem(it)
        self.list.itemDoubleClicked.connect(self.accept)
        layout.addWidget(self.list)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        row = self.list.currentItem()
        if row is not None:
            self.chosen = row.data(Qt.ItemDataRole.UserRole)
        super().accept()

    @staticmethod
    def pick(title, items, parent=None):
        dlg = PickDialog(title, items, parent)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.chosen
        return None


class SearchResultWidget(QWidget):
    """One row in SearchDialog's results list: bold title, accent-colored
    author, a green download count, and a dim, ellipsis-truncated
    description -- instead of one flat plain-text line."""

    MAX_DESC = 100

    def __init__(self, title, author, downloads_str, description, theme, parent=None):
        super().__init__(parent)
        theme = theme or DEFAULT_THEME
        # The app-wide stylesheet paints an opaque background on every
        # QWidget (including this one and its QLabel children), which would
        # otherwise hide the QListWidget's own selection/hover highlight
        # behind this custom row. Force transparency so that shows through.
        self.setStyleSheet("QWidget { background: transparent; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(2)

        top = QLabel(
            f"<b>{html.escape(title)}</b> "
            f"&nbsp;<span style='color:{theme.get('accent', '#5b8def')}'>by {html.escape(author)}</span>"
            f"&nbsp;&nbsp;<span style='color:#3fb977'>\u2b07 {html.escape(downloads_str)} downloads</span>"
        )
        top.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(top)

        desc_text = (description or "").strip().replace("\n", " ")
        if len(desc_text) > self.MAX_DESC:
            desc_text = desc_text[: self.MAX_DESC].rstrip() + "\u2026"
        desc = QLabel(html.escape(desc_text))
        desc.setStyleSheet(f"color: {theme.get('text_dim', '#9a9ca8')};")
        desc.setWordWrap(True)
        lay.addWidget(desc)


class SearchDialog(QDialog):
    """Live-search picker: results show immediately on open (blank query
    still returns something -- Modrinth's search sorts by relevance/
    downloads even with no query text), re-search automatically (debounced)
    as the user types, and page through further results with Next/Previous.

    search_fn(query, offset) -> (items, total_hits) where items is a list
    of (title, author, downloads_str, description, data) tuples and
    total_hits is the server's reported total match count (or None if
    unknown, which just hides the "of N" count).
    """

    PAGE_SIZE = 20

    def __init__(self, title, search_fn, parent=None, theme=None):
        super().__init__(parent)
        self._theme = theme
        self.setWindowTitle(title)
        self.resize(680, 500)
        self.chosen = None
        self._search_fn = search_fn
        self._offset = 0
        self._total = None

        layout = QVBoxLayout(self)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Type to search\u2026 (blank shows results too)")
        layout.addWidget(self.search_edit)

        self.status_label = QLabel("")
        self.status_label.setProperty("role", "dim")
        layout.addWidget(self.status_label)

        self.list = QListWidget()
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.setAlternatingRowColors(True)
        self.list.itemDoubleClicked.connect(self.accept)
        layout.addWidget(self.list)

        page_row = QHBoxLayout()
        self.prev_btn = mkbtn("\u2190 Previous")
        self.prev_btn.clicked.connect(self._go_prev)
        self.page_label = QLabel("")
        self.page_label.setProperty("role", "dim")
        self.next_btn = mkbtn("Next \u2192")
        self.next_btn.clicked.connect(self._go_next)
        page_row.addWidget(self.prev_btn)
        page_row.addStretch()
        page_row.addWidget(self.page_label)
        page_row.addStretch()
        page_row.addWidget(self.next_btn)
        layout.addLayout(page_row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        # Debounced live search: every keystroke restarts a short timer
        # instead of searching immediately, so a fast typist doesn't fire
        # a network request per character.
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(350)
        self._debounce.timeout.connect(self._search_from_start)
        self.search_edit.textChanged.connect(lambda: self._debounce.start())

        self._run_search()  # initial search on open, with whatever's in the box (blank by default)

    def _search_from_start(self):
        # A new query always restarts at page 1.
        self._offset = 0
        self._run_search()

    def _go_prev(self):
        self._offset = max(0, self._offset - self.PAGE_SIZE)
        self._run_search()

    def _go_next(self):
        self._offset += self.PAGE_SIZE
        self._run_search()

    def _run_search(self):
        query = self.search_edit.text().strip()
        self.status_label.setText("Searching\u2026")
        self.list.clear()
        self.prev_btn.setEnabled(False)
        self.next_btn.setEnabled(False)
        QApplication.processEvents()
        try:
            items, total = self._search_fn(query, self._offset)
        except Exception as e:  # noqa: BLE001
            self.status_label.setText(f"Search failed: {e}")
            self.page_label.setText("")
            return
        self._total = total
        if not items:
            if self._offset > 0:
                # ran off the end of the results -- step back one page
                self._offset = max(0, self._offset - self.PAGE_SIZE)
                self._run_search()
                return
            self.status_label.setText(f"No results for '{query}'." if query else "No results.")
            self.page_label.setText("")
            return
        self.status_label.setText(f"{len(items)} result(s)" + (f" for '{query}'" if query else ""))
        for title, author, downloads_str, description, data in items:
            it = QListWidgetItem()
            it.setData(Qt.ItemDataRole.UserRole, data)
            self.list.addItem(it)
            row_widget = SearchResultWidget(title, author, downloads_str, description, self._theme)
            it.setSizeHint(row_widget.sizeHint())
            self.list.setItemWidget(it, row_widget)
        self.list.setCurrentRow(0)

        start = self._offset + 1
        end = self._offset + len(items)
        self.page_label.setText(
            f"{start}\u2013{end} of {self._total}" if self._total is not None else f"{start}\u2013{end}"
        )
        self.prev_btn.setEnabled(self._offset > 0)
        if self._total is not None:
            self.next_btn.setEnabled(end < self._total)
        else:
            # unknown total -- assume more pages exist if this page was full
            self.next_btn.setEnabled(len(items) == self.PAGE_SIZE)

    def accept(self):
        row = self.list.currentItem()
        if row is not None:
            self.chosen = row.data(Qt.ItemDataRole.UserRole)
        super().accept()

    @staticmethod
    def pick(title, search_fn, parent=None, theme=None):
        dlg = SearchDialog(title, search_fn, parent, theme=theme)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.chosen
        return None


def confirm(parent, text, title="Confirm"):
    return QMessageBox.question(
        parent, title, text,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
    ) == QMessageBox.StandardButton.Yes


def info(parent, text, title="Done"):
    QMessageBox.information(parent, title, text)


def error(parent, text, title="Error"):
    QMessageBox.critical(parent, title, str(text))


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("MinecraftConsoleLauncher GUI Edition")
        self.resize(1280, 840)

        self.settings = QSettings("MinecraftConsoleLauncherGUIEdition", "Appearance")
        self.theme = self._load_theme()
        AnimatedButton.RADIUS = self.theme.get("radius", 6)
        self.setStyleSheet(build_stylesheet(self.theme))

        self.busy = False
        self._workers = []  # keep references so QThreads aren't GC'd mid-run
        self._server_process = None
        self._server_process_name = None
        self._playit_process = None
        self._playit_cli_process = None
        self._faded_in = False
        self._busy_anim = None
        self._tab_bars = []  # AnimatedTabBar instances, kept in sync on theme change

        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(10, 10, 10, 8)
        outer.setSpacing(8)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabBar(AnimatedTabBar())
        self.tabs.tabBar().accent_color = self.theme["accent"]
        self._tab_bars.append(self.tabs.tabBar())

        console_panel = QWidget()
        cp_layout = QVBoxLayout(console_panel)
        cp_layout.setContentsMargins(0, 0, 0, 0)
        cp_layout.setSpacing(4)
        console_head = QHBoxLayout()
        heading = QLabel("Console")
        heading.setProperty("role", "heading")
        console_head.addWidget(heading)
        console_head.addStretch()
        self.console_clear_btn = mkbtn(
            "Clear",
            tooltip="Clear the console output",
        )
        self.console_clear_btn.clicked.connect(lambda: self.console.clear())
        console_head.addWidget(self.console_clear_btn)
        cp_layout.addLayout(console_head)

        self.console = QPlainTextEdit()
        self.console.setObjectName("console")
        self.console.setReadOnly(True)
        self.console.setFont(QFont("Consolas" if sys.platform == "win32" else "Monospace", 9))
        self.console.setMaximumBlockCount(20000)
        cp_layout.addWidget(self.console)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.tabs)
        splitter.addWidget(console_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([620, 200])
        outer.addWidget(splitter)

        self.status = self.statusBar()
        self.status_label = QLabel("Ready")
        self.status.addWidget(self.status_label)
        self._status_effect = QGraphicsOpacityEffect(self.status_label)
        self.status_label.setGraphicsEffect(self._status_effect)

        self._stream = EmittingStream()
        self._stream.text_written.connect(self._append_console)
        sys.stdout = self._stream
        sys.stderr = self._stream

        self._build_versions_tab()
        self._build_instances_tab()
        self._build_mods_tab()
        self._build_shaders_tab()
        self._build_resourcepacks_tab()
        self._build_modpacks_tab()
        self._build_servers_tab()
        self._build_guide_tab()
        self._build_settings_tab()

        self.refresh_instances()
        self.refresh_servers()

        self.tabs.currentChanged.connect(self._animate_tab_change)

        QShortcut(QKeySequence("F5"), self, activated=self._refresh_current_tab)
        QShortcut(QKeySequence("Ctrl+Q"), self, activated=self.close)

    # -- window fade-in ------------------------------------------------------

    def showEvent(self, event):
        super().showEvent(event)
        if not self._faded_in:
            self._faded_in = True
            self.setWindowOpacity(0.0)
            self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
            self._fade_anim.setDuration(260)
            self._fade_anim.setStartValue(0.0)
            self._fade_anim.setEndValue(1.0)
            self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._fade_anim.start()

    # -- tab switch animation -------------------------------------------------

    def _animate_tab_change(self, index):
        w = self.tabs.widget(index)
        if w is None:
            return
        effect = QGraphicsOpacityEffect(w)
        w.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", w)
        anim.setDuration(180)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        w._tab_anim = anim  # keep alive until it finishes
        anim.start()

    # -- busy indicator animation ---------------------------------------------

    def _start_busy_anim(self):
        self._stop_busy_anim()
        group = QSequentialAnimationGroup(self)
        dim = QPropertyAnimation(self._status_effect, b"opacity", self)
        dim.setDuration(550)
        dim.setStartValue(1.0)
        dim.setEndValue(0.35)
        bright = QPropertyAnimation(self._status_effect, b"opacity", self)
        bright.setDuration(550)
        bright.setStartValue(0.35)
        bright.setEndValue(1.0)
        group.addAnimation(dim)
        group.addAnimation(bright)
        group.setLoopCount(-1)
        self._busy_anim = group
        group.start()

    def _stop_busy_anim(self):
        if self._busy_anim is not None:
            self._busy_anim.stop()
            self._busy_anim = None
        self._status_effect.setOpacity(1.0)

    # -- console -----------------------------------------------------------

    def _append_console(self, text):
        cursor = self.console.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)

        fmt = QTextCharFormat()
        lowered = text.lower()
        if any(k in lowered for k in ("error", "traceback", "failed", "exception")):
            fmt.setForeground(QColor(self.theme["destructive"]))
        elif any(k in lowered for k in ("warn", "warning")):
            fmt.setForeground(QColor("#e0a63c"))
        elif any(k in lowered for k in ("done", "installed", "success", "complete", "restored")):
            fmt.setForeground(QColor("#5fd08a"))
        else:
            fmt.setForeground(QColor(self.theme["text"]))

        cursor.insertText(text, fmt)
        self.console.setTextCursor(cursor)
        self.console.ensureCursorVisible()

    # -- status bar ----------------------------------------------------------

    def _set_status(self, text, timeout_ms=None):
        self.status_label.setText(text)
        if timeout_ms:
            QTimer.singleShot(timeout_ms, lambda: self.status_label.setText("Ready"))

    # -- theme / settings ------------------------------------------------------

    def _load_theme(self):
        theme = dict(DEFAULT_THEME)
        for key, default in DEFAULT_THEME.items():
            val = self.settings.value(key, default)
            if key in ("radius", "font_size"):
                try:
                    val = int(val)
                except (TypeError, ValueError):
                    val = default
            elif key == "gradient":
                if isinstance(val, str):
                    val = val.strip().lower() in ("1", "true", "yes", "on")
                else:
                    val = bool(val)
            theme[key] = val
        return theme

    def _save_theme(self):
        for key, val in self.theme.items():
            self.settings.setValue(key, val)

    def _apply_theme(self):
        AnimatedButton.RADIUS = self.theme.get("radius", 6)
        self.setStyleSheet(build_stylesheet(self.theme))
        for bar in self._tab_bars:
            bar.accent_color = self.theme["accent"]
            bar.update()
        self._save_theme()

    def _set_theme_color(self, key, hexcolor):
        self.theme[key] = hexcolor
        if key in self._color_chips:
            self._set_chip_color(self._color_chips[key], hexcolor)
        self._apply_theme()

    def _pick_theme_color(self, key):
        current = QColor(self.theme[key])
        color = QColorDialog.getColor(current, self, "Choose a color")
        if color.isValid():
            self._set_theme_color(key, color.name())

    def _set_chip_color(self, chip, hexcolor):
        chip.setStyleSheet(
            f"background: {hexcolor}; border: 1px solid #00000055; border-radius: 5px;"
        )

    def _apply_preset(self, name):
        preset = THEME_PRESETS.get(name)
        if preset:
            self._apply_preset_direct(preset)

    def _reset_theme(self):
        self._apply_preset_direct(DEFAULT_THEME)

    def _apply_preset_direct(self, preset):
        self.theme.update(preset)
        for key, chip in self._color_chips.items():
            self._set_chip_color(chip, self.theme[key])
        self.set_radius.blockSignals(True)
        self.set_radius.setValue(self.theme["radius"])
        self.set_radius.blockSignals(False)
        self.set_fontsize.blockSignals(True)
        self.set_fontsize.setValue(self.theme["font_size"])
        self.set_fontsize.blockSignals(False)
        self.set_gradient.blockSignals(True)
        self.set_gradient.setChecked(self.theme.get("gradient", True))
        self.set_gradient.blockSignals(False)
        for ctrl in getattr(self, "_gradient_controls", []):
            ctrl.setEnabled(self.set_gradient.isChecked())
        self._apply_theme()

    def _on_radius_changed(self, value):
        self.theme["radius"] = value
        self._apply_theme()

    def _on_fontsize_changed(self, value):
        self.theme["font_size"] = value
        self._apply_theme()

    def _on_gradient_toggled(self, checked):
        self.theme["gradient"] = checked
        for ctrl in getattr(self, "_gradient_controls", []):
            ctrl.setEnabled(checked)
        self._apply_theme()

    def _build_guide_tab(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        heading = QLabel("Guide")
        heading.setProperty("role", "heading")
        layout.addWidget(heading)

        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setHtml(f"""
        <style>
            h2 {{ margin-top: 18px; margin-bottom: 4px; }}
            h3 {{ margin-top: 12px; margin-bottom: 2px; }}
            p, li {{ line-height: 1.4; }}
            code {{ background: {darken(self.theme['bg_alt'], 0.15) if _is_dark(self.theme['bg']) else lighten(self.theme['bg_alt'], 0.5)};
                     padding: 1px 5px; border-radius: 4px; }}
        </style>

        <h2>What this app does</h2>
        <p>One tool for offline-mode Minecraft: download and launch versions, manage instances,
        install mods/shaders/resourcepacks/modpacks, and host and manage your own server --
        all in one place. Each tab below is self-contained; you don't have to visit them in order.</p>

        <h2>Tabs, top to bottom</h2>
        <ul>
            <li><b>Versions &amp; Install</b> -- browse and download Minecraft versions.</li>
            <li><b>Instances</b> -- your installed game copies: launch, rename, clone, delete, migrate.</li>
            <li><b>Mods / Shaders / Resource Packs</b> -- search Modrinth/CurseForge or add by URL, per instance.</li>
            <li><b>Modpacks</b> -- browse and install full modpacks in one step.</li>
            <li><b>Servers</b> -- host your own server. Covered in detail below.</li>
            <li><b>Settings</b> -- theme, colors, and app-wide preferences.</li>
        </ul>

        <h2>The Servers tab</h2>
        <p>Pick or install a server on the left; everything on the right is organized into
        sub-tabs so you're not scrolling through one giant page:</p>

        <h3>Console</h3>
        <p>Set RAM, Start/Stop the server process, watch its live output, and send console
        commands (e.g. <code>say hi</code>, <code>stop</code>) from the input box at the bottom.</p>

        <h3>Networking</h3>
        <p>The <b>playit.gg tunnel</b> -- lets players connect without forwarding a port on
        your router, so your home IP is never exposed. It's independent of the server process:
        starting/stopping the Minecraft server doesn't start/stop the tunnel, and vice versa.</p>
        <ul>
            <li><b>First time (Linux):</b> click Start -- it downloads the agent, opens a claim
            link in your browser automatically, and remembers you from then on.</li>
            <li><b>First time (Windows):</b> playit.gg doesn't publish a standalone claim tool
            for Windows, so paste an agent secret key (from playit.gg's dashboard, or from
            claiming once on another machine) into the secret field and click Save, then Start.</li>
            <li><b>Either way:</b> create one tunnel for this server at
            <a href="https://playit.gg/account/tunnels">playit.gg/account/tunnels</a> (TCP,
            matching the port shown in this tab). Once connected, the status line shows the
            public address to give your players -- something like
            <code>your-tunnel-name.tun.ply.gg</code> (Java: no port needed, it uses SRV records;
            Bedrock: append the port shown on the dashboard).</li>
        </ul>

        <h3>Configuration</h3>
        <p>Edits <code>server.properties</code> directly. Common settings (MOTD, difficulty,
        gamemode, seed, player/view/simulation limits, PvP, whitelist, etc.) have their own
        fields; <b>Save config</b> updates just those keys and leaves everything else in the
        file untouched. Need something not listed? Check "Edit raw server.properties instead"
        for a plain text editor over the whole file. Changes take effect on the next server start.</p>

        <h3>Mods &amp; Backups</h3>
        <p>Search-and-install or add-by-URL for server-side mods, with update checking.
        Backups can be full or incremental, listed, restored, or deleted from the same panel.</p>

        <h3>Logs &amp; Manage</h3>
        <p>View the latest log or crash report without leaving the app. Deleting a server here
        is permanent -- back it up first if you're not sure.</p>

        <h2>A couple of things worth knowing</h2>
        <ul>
            <li>Hosting a server means your PC is the server -- performance and uptime depend
            entirely on your own hardware and connection.</li>
            <li>You must accept Mojang's EULA when installing a server -- that's Mojang's
            requirement, not this app's.</li>
            <li>Public exposure carries a real DDoS/abuse risk on home connections. playit.gg
            hides your IP, but doesn't add DDoS-scrubbing -- keep the address private if that's
            a concern.</li>
        </ul>
        """)
        layout.addWidget(browser)
        self.tabs.addTab(w, "Guide")

    def _build_settings_tab(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        self._color_chips = {}

        preset_box = QGroupBox("Theme preset")
        pl = QHBoxLayout(preset_box)
        pl.addWidget(QLabel("Start from:"))
        preset_combo = QComboBox()
        preset_combo.addItems(list(THEME_PRESETS.keys()))
        preset_combo.currentTextChanged.connect(self._apply_preset)
        pl.addWidget(preset_combo, stretch=1)
        layout.addWidget(preset_box)

        colors_box = QGroupBox("Colors")
        cf = QFormLayout(colors_box)
        color_rows = [
            ("accent", "Accent"),
            ("destructive", "Destructive / warning"),
            ("bg", "Background"),
            ("bg_alt", "Panel background"),
            ("bg_elev", "Elevated (buttons, cards)"),
            ("text", "Text"),
            ("text_dim", "Secondary text"),
            ("border", "Border"),
        ]
        for key, label in color_rows:
            row = QHBoxLayout()
            chip = AnimatedButton()
            chip.setFixedSize(28, 22)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            self._set_chip_color(chip, self.theme[key])
            chip.clicked.connect(lambda checked=False, k=key: self._pick_theme_color(k))
            self._color_chips[key] = chip
            change_btn = mkbtn("Change\u2026")
            change_btn.clicked.connect(lambda checked=False, k=key: self._pick_theme_color(k))
            row.addWidget(chip)
            row.addWidget(change_btn)
            row.addStretch()
            cf.addRow(label + ":", row)
        layout.addWidget(colors_box)

        layout_box = QGroupBox("Layout")
        lf = QFormLayout(layout_box)
        self.set_radius = QSlider(Qt.Orientation.Horizontal)
        self.set_radius.setRange(0, 16)
        self.set_radius.setValue(self.theme["radius"])
        self.set_radius.valueChanged.connect(self._on_radius_changed)
        lf.addRow("Corner radius:", self.set_radius)
        self.set_fontsize = QSpinBox()
        self.set_fontsize.setRange(8, 16)
        self.set_fontsize.setValue(self.theme["font_size"])
        self.set_fontsize.valueChanged.connect(self._on_fontsize_changed)
        lf.addRow("Font size (pt):", self.set_fontsize)
        layout.addWidget(layout_box)

        effects_box = QGroupBox("Effects")
        ef = QVBoxLayout(effects_box)
        self.set_gradient = QCheckBox("Use a gradient on accent buttons (unticked = flat color)")
        self.set_gradient.setChecked(self.theme.get("gradient", True))
        self.set_gradient.toggled.connect(self._on_gradient_toggled)
        ef.addWidget(self.set_gradient)

        grad_row = QHBoxLayout()
        grad_row.addWidget(QLabel("Gradient colors:"))
        self._gradient_controls = []
        for key, label in [("gradient_start", "Start"), ("gradient_end", "End")]:
            grad_row.addWidget(QLabel(label + ":"))
            chip = AnimatedButton()
            chip.setFixedSize(28, 22)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            self._set_chip_color(chip, self.theme[key])
            chip.clicked.connect(lambda checked=False, k=key: self._pick_theme_color(k))
            self._color_chips[key] = chip
            change_btn = mkbtn("Change\u2026")
            change_btn.clicked.connect(lambda checked=False, k=key: self._pick_theme_color(k))
            grad_row.addWidget(chip)
            grad_row.addWidget(change_btn)
            self._gradient_controls.extend([chip, change_btn])
        grad_row.addStretch()
        ef.addLayout(grad_row)
        for ctrl in self._gradient_controls:
            ctrl.setEnabled(self.set_gradient.isChecked())
        layout.addWidget(effects_box)

        reset_row = QHBoxLayout()
        reset_btn = mkbtn(
            "Reset to defaults",
            destructive=True,
        )
        reset_btn.clicked.connect(self._reset_theme)
        reset_row.addWidget(reset_btn)
        reset_row.addStretch()
        layout.addLayout(reset_row)

        hint = QLabel("Changes apply instantly and are remembered next time you open the launcher.")
        hint.setProperty("role", "dim")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        layout.addStretch()
        self.tabs.addTab(w, "Settings")

    def _refresh_current_tab(self):
        refreshers = {
            0: self.refresh_version_list,
            1: self.refresh_instances,
        }
        fn = refreshers.get(self.tabs.currentIndex())
        if fn:
            fn()
        elif self.tabs.currentIndex() == 6:  # servers tab
            self.refresh_servers()

    # -- generic async task runner -----------------------------------------

    def run_task(self, fn, args=(), kwargs=None, on_done=None, on_error=None, busy_widgets=None, status=None):
        if self.busy:
            info(self, "Another operation is already running -- please wait for it to finish.")
            return
        self.busy = True
        for w in (busy_widgets or []):
            w.setEnabled(False)
        self._set_status(status or "Working\u2026")
        self._start_busy_anim()

        worker = Worker(fn, args, kwargs)
        self._workers.append(worker)

        def cleanup():
            self.busy = False
            for w in (busy_widgets or []):
                w.setEnabled(True)
            if worker in self._workers:
                self._workers.remove(worker)

        def _done(result):
            cleanup()
            self._stop_busy_anim()
            self._set_status("Ready")
            if on_done:
                on_done(result)

        def _failed(msg):
            cleanup()
            self._stop_busy_anim()
            self._set_status("Failed -- see console/log", timeout_ms=6000)
            if on_error:
                on_error(msg)
            else:
                error(self, msg)

        worker.done.connect(_done)
        worker.failed.connect(_failed)
        worker.start()

    # =======================================================================
    # Versions & Install tab
    # =======================================================================

    def _build_versions_tab(self):
        w = QWidget()
        layout = QVBoxLayout(w)

        filt_row = QHBoxLayout()
        self.ver_show_releases = QCheckBox("Releases")
        self.ver_show_releases.setChecked(True)
        self.ver_show_snapshots = QCheckBox("Snapshots")
        self.ver_count = QSpinBox()
        self.ver_count.setRange(5, 500)
        self.ver_count.setValue(40)
        refresh_btn = mkbtn("Refresh version list")
        refresh_btn.clicked.connect(self.refresh_version_list)
        filt_row.addWidget(self.ver_show_releases)
        filt_row.addWidget(self.ver_show_snapshots)
        filt_row.addWidget(QLabel("Count:"))
        filt_row.addWidget(self.ver_count)
        filt_row.addWidget(refresh_btn)
        filt_row.addStretch()
        layout.addLayout(filt_row)

        self.ver_table = QTableWidget(0, 3)
        self.ver_table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.ver_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.ver_table.setHorizontalHeaderLabels(["Version", "Type", "Released"])
        self.ver_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.ver_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.ver_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.ver_table.itemDoubleClicked.connect(self._use_selected_version)
        layout.addWidget(self.ver_table, stretch=1)

        form_box = QGroupBox("Install")
        form = QFormLayout(form_box)
        self.install_version = QLineEdit()
        self.install_version.setPlaceholderText("e.g. 1.21.11, latest, latest-snapshot (double-click a row above)")
        self.install_loader = QComboBox()
        self.install_loader.addItems(["vanilla", "fabric", "forge"])
        self.install_loader_version = QLineEdit()
        self.install_loader_version.setPlaceholderText("(optional -- default: latest/recommended)")
        self.install_name = QLineEdit()
        self.install_name.setPlaceholderText("(optional -- default: the version id)")
        self.install_skip_assets = QCheckBox("Skip asset download (faster, but sound/textures may be missing)")
        self.install_java = QLineEdit()
        java_browse = mkbtn("Browse\u2026")
        java_browse.clicked.connect(lambda: self._browse_exe(self.install_java))
        java_row = QHBoxLayout()
        java_row.addWidget(self.install_java)
        java_row.addWidget(java_browse)

        form.addRow("Version:", self.install_version)
        form.addRow("Loader:", self.install_loader)
        form.addRow("Loader version:", self.install_loader_version)
        form.addRow("Install as name:", self.install_name)
        form.addRow("", self.install_skip_assets)
        form.addRow("Java (optional):", java_row)

        self.install_btn = mkbtn("Install", accent=True)
        self.install_btn.clicked.connect(self.do_install)
        form.addRow(self.install_btn)
        layout.addWidget(form_box)

        self.tabs.addTab(w, "Versions && Install")

    def _browse_exe(self, line_edit):
        path, _ = QFileDialog.getOpenFileName(self, "Select java executable")
        if path:
            line_edit.setText(path)

    def refresh_version_list(self):
        def task():
            return lc.fetch_manifest()

        def done(manifest):
            kinds = set()
            if self.ver_show_releases.isChecked():
                kinds.add("release")
            if self.ver_show_snapshots.isChecked():
                kinds.add("snapshot")
            if not kinds:
                kinds = {"release"}
            versions = [v for v in manifest["versions"] if v["type"] in kinds]
            versions = versions[: self.ver_count.value()]
            self.ver_table.setRowCount(len(versions))
            for row, v in enumerate(versions):
                self.ver_table.setItem(row, 0, QTableWidgetItem(v["id"]))
                self.ver_table.setItem(row, 1, QTableWidgetItem(v["type"]))
                self.ver_table.setItem(row, 2, QTableWidgetItem(v["releaseTime"][:10]))

        self.run_task(task, on_done=done, busy_widgets=[self.install_btn])

    def _use_selected_version(self, *_):
        row = self.ver_table.currentRow()
        if row >= 0:
            self.install_version.setText(self.ver_table.item(row, 0).text())

    def do_install(self):
        version = self.install_version.text().strip()
        if not version:
            error(self, "Enter a version id (or double-click one in the list above).")
            return

        def task():
            manifest = lc.fetch_manifest()
            mc_version = lc.resolve_version_id(version, manifest)
            version_json = lc.fetch_version_json(mc_version, manifest)
            lc.download_client_jar(version_json, mc_version)
            lc.download_libraries(version_json, mc_version)
            if not self.install_skip_assets.isChecked():
                lc.download_assets(version_json)
            loader = self.install_loader.currentText()
            loader_version = self.install_loader_version.text().strip() or None
            java = self.install_java.text().strip() or None
            if loader == "fabric":
                version_id = lc.install_fabric(mc_version, loader_version)
            elif loader == "forge":
                version_id = lc.install_forge(mc_version, loader_version, java)
            else:
                version_id = mc_version
            name = self.install_name.text().strip() or version_id
            lc.save_instance(name, version_id, mc_version, loader)
            return name

        def done(name):
            info(self, f"Installed as '{name}'.")
            self.refresh_instances()

        self.run_task(task, on_done=done, busy_widgets=[self.install_btn])

    # =======================================================================
    # Instances tab
    # =======================================================================

    def _build_instances_tab(self):
        w = QWidget()
        layout = QHBoxLayout(w)

        left = QVBoxLayout()
        self.inst_table = QTableWidget(0, 4)
        self.inst_table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.inst_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.inst_table.setHorizontalHeaderLabels(["Name", "Loader", "MC version", "Version id"])
        self.inst_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.inst_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.inst_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.inst_table.itemSelectionChanged.connect(self._on_instance_selected)
        left.addWidget(QLabel("Installations"))
        left.addWidget(self.inst_table)
        refresh_btn = mkbtn("Refresh")
        refresh_btn.clicked.connect(self.refresh_instances)
        left.addWidget(refresh_btn)
        layout.addLayout(left, stretch=2)

        right = QVBoxLayout()

        launch_box = QGroupBox("Launch")
        f = QFormLayout(launch_box)
        self.launch_username = QLineEdit()
        self.launch_ram = QSpinBox()
        self.launch_ram.setRange(512, 65536)
        self.launch_ram.setSingleStep(512)
        self.launch_ram.setValue(4096)
        self.launch_java = QLineEdit()
        f.addRow("Username:", self.launch_username)
        f.addRow("RAM (MB):", self.launch_ram)
        f.addRow("Java (optional):", self.launch_java)
        self.launch_btn = mkbtn("Launch", accent=True)
        self.launch_btn.clicked.connect(self.do_launch)
        f.addRow(self.launch_btn)
        right.addWidget(launch_box)

        manage_box = QGroupBox("Manage")
        mrow1 = QHBoxLayout()
        rename_btn = mkbtn("Rename\u2026")
        rename_btn.clicked.connect(self.do_rename)
        clone_btn = mkbtn("Clone\u2026")
        clone_btn.clicked.connect(self.do_clone)
        delete_btn = mkbtn("Delete\u2026", destructive=True)
        delete_btn.clicked.connect(self.do_delete_instance)
        mrow1.addWidget(rename_btn)
        mrow1.addWidget(clone_btn)
        mrow1.addWidget(delete_btn)
        mbox_layout = QVBoxLayout(manage_box)
        mbox_layout.addLayout(mrow1)
        migrate_btn = mkbtn("Migrate to another version\u2026")
        migrate_btn.clicked.connect(self.do_migrate)
        mbox_layout.addWidget(migrate_btn)
        right.addWidget(manage_box)

        backup_box = QGroupBox("Backups (world saves)")
        bl = QVBoxLayout(backup_box)
        brow = QHBoxLayout()
        self.backup_full = QCheckBox("Full (everything, not just saves)")
        create_backup_btn = mkbtn("Create backup")
        create_backup_btn.clicked.connect(self.do_backup_create)
        brow.addWidget(self.backup_full)
        brow.addWidget(create_backup_btn)
        bl.addLayout(brow)
        self.backup_list = QListWidget()
        self.backup_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.backup_list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        bl.addWidget(self.backup_list)
        brow2 = QHBoxLayout()
        refresh_backups_btn = mkbtn("Refresh")
        refresh_backups_btn.clicked.connect(self.refresh_backups)
        restore_backup_btn = mkbtn("Restore selected\u2026")
        restore_backup_btn.clicked.connect(self.do_backup_restore)
        delete_backup_btn = mkbtn("Delete selected\u2026", destructive=True)
        delete_backup_btn.clicked.connect(self.do_backup_delete)
        brow2.addWidget(refresh_backups_btn)
        brow2.addWidget(restore_backup_btn)
        brow2.addWidget(delete_backup_btn)
        bl.addLayout(brow2)
        right.addWidget(backup_box)

        logs_box = QGroupBox("Logs")
        lrow = QHBoxLayout(logs_box)
        view_log_btn = mkbtn("View latest.log")
        view_log_btn.clicked.connect(lambda: self.do_view_logs(crash=False))
        view_crash_btn = mkbtn("View latest crash report")
        view_crash_btn.clicked.connect(lambda: self.do_view_logs(crash=True))
        lrow.addWidget(view_log_btn)
        lrow.addWidget(view_crash_btn)
        right.addWidget(logs_box)

        right.addStretch()
        layout.addLayout(right, stretch=3)

        self.tabs.addTab(w, "Instances")

    def refresh_instances(self):
        names = lc.list_instances()
        self.inst_table.setRowCount(len(names))
        for row, name in enumerate(names):
            inst = lc.load_instance(name)
            self.inst_table.setItem(row, 0, QTableWidgetItem(name))
            self.inst_table.setItem(row, 1, QTableWidgetItem(inst.get("loader", "")))
            self.inst_table.setItem(row, 2, QTableWidgetItem(inst.get("mc_version", "")))
            self.inst_table.setItem(row, 3, QTableWidgetItem(inst.get("version_id", "")))
        self._refresh_combo_lists()

    def _selected_instance(self):
        row = self.inst_table.currentRow()
        if row < 0:
            return None
        return self.inst_table.item(row, 0).text()

    def _on_instance_selected(self):
        name = self._selected_instance()
        if not name:
            return
        inst = lc.load_instance(name) or {}
        self.launch_username.setText(inst.get("username", ""))
        self.launch_ram.setValue(inst.get("ram", 4096))
        self.refresh_backups()

    def do_launch(self):
        name = self._selected_instance()
        if not name:
            error(self, "Select an installation first.")
            return
        username = self.launch_username.text().strip()
        if not username:
            error(self, "Enter a username.")
            return
        ram = self.launch_ram.value()
        java = self.launch_java.text().strip() or None
        ns = SN(name=name, username=username, ram=ram, java=java)

        def task():
            lc.cmd_launch(ns)

        self.run_task(task, on_done=lambda _: None, busy_widgets=[self.launch_btn])

    def do_rename(self):
        name = self._selected_instance()
        if not name:
            error(self, "Select an installation first.")
            return
        new_name, ok = QInputDialog.getText(self, "Rename", f"New name for '{name}':")
        if not ok or not new_name.strip():
            return
        ns = SN(name=name, new_name=new_name.strip())

        def task():
            lc.cmd_rename(ns)

        self.run_task(task, on_done=lambda _: self.refresh_instances())

    def do_clone(self):
        name = self._selected_instance()
        if not name:
            error(self, "Select an installation first.")
            return
        new_name, ok = QInputDialog.getText(self, "Clone", f"Name for the clone of '{name}':")
        if not ok or not new_name.strip():
            return
        ns = SN(name=name, new_name=new_name.strip())

        def task():
            lc.cmd_clone(ns)

        self.run_task(task, on_done=lambda _: self.refresh_instances())

    def do_delete_instance(self):
        name = self._selected_instance()
        if not name:
            error(self, "Select an installation first.")
            return
        if not confirm(self, f"Delete installation '{name}'? This removes its saves, mods, and settings."):
            return
        ns = SN(name=name, yes=True)

        def task():
            lc.cmd_delete(ns)

        self.run_task(task, on_done=lambda _: self.refresh_instances())

    def do_migrate(self):
        name = self._selected_instance()
        if not name:
            error(self, "Select an installation first.")
            return
        version, ok = QInputDialog.getText(self, "Migrate", "Target Minecraft version (or 'latest'):")
        if not ok or not version.strip():
            return
        loader, ok = QInputDialog.getItem(
            self, "Migrate", "Loader (leave as current to keep it):",
            ["(keep current)", "vanilla", "fabric", "forge"], editable=False
        )
        if not ok:
            return
        loader_arg = None if loader == "(keep current)" else loader
        ns = SN(name=name, version=version.strip(), loader=loader_arg, loader_version=None, java=None)

        def task():
            lc.cmd_migrate(ns)

        self.run_task(task, on_done=lambda _: self.refresh_instances())

    def refresh_backups(self):
        name = self._selected_instance()
        self.backup_list.clear()
        if not name:
            return
        bdir = lc.instance_backups_dir(name)
        if bdir.exists():
            for p in sorted(bdir.glob("*.zip")):
                size_mb = p.stat().st_size / (1024 * 1024)
                self.backup_list.addItem(f"{p.name}  ({size_mb:.1f} MB)")

    def _selected_backup_filename(self):
        item = self.backup_list.currentItem()
        if not item:
            return None
        return item.text().split("  (")[0]

    def do_backup_create(self):
        name = self._selected_instance()
        if not name:
            error(self, "Select an installation first.")
            return
        ns = SN(name=name, full=self.backup_full.isChecked())

        def task():
            lc.cmd_backup_create(ns)

        self.run_task(task, on_done=lambda _: self.refresh_backups())

    def do_backup_restore(self):
        name = self._selected_instance()
        filename = self._selected_backup_filename()
        if not name or not filename:
            error(self, "Select an installation and a backup first.")
            return
        if not confirm(self, f"Restore '{filename}' into '{name}'? This overwrites matching files."):
            return
        ns = SN(name=name, backup=filename, yes=True)

        def task():
            lc.cmd_backup_restore(ns)

        self.run_task(task, on_done=lambda _: info(self, "Restored."))

    def do_backup_delete(self):
        name = self._selected_instance()
        filename = self._selected_backup_filename()
        if not name or not filename:
            error(self, "Select an installation and a backup first.")
            return
        if not confirm(self, f"Delete backup '{filename}'?"):
            return
        ns = SN(name=name, backup=filename, yes=True)

        def task():
            lc.cmd_backup_delete(ns)

        self.run_task(task, on_done=lambda _: self.refresh_backups())

    def do_view_logs(self, crash):
        name = self._selected_instance()
        if not name:
            error(self, "Select an installation first.")
            return
        ns = SN(name=name, crash=crash, tail=200)

        def task():
            lc.cmd_logs(ns)

        self.run_task(task, on_done=lambda _: None)

    # =======================================================================
    # Shared: instance combo box used by mods/shaders/resourcepacks tabs
    # =======================================================================

    def _refresh_combo_lists(self):
        names = lc.list_instances()
        for combo in getattr(self, "_instance_combos", []):
            current = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(names)
            if current in names:
                combo.setCurrentText(current)
            combo.blockSignals(False)

    def _new_instance_combo(self):
        combo = QComboBox()
        combo.addItems(lc.list_instances())
        if not hasattr(self, "_instance_combos"):
            self._instance_combos = []
        self._instance_combos.append(combo)
        return combo

    # =======================================================================
    # Modrinth search/browse helper (shared by mods/shaders/resourcepacks/modpacks)
    # =======================================================================

    def _search_modrinth(self, project_type, mc_version=None, loader=None):
        facets = []
        if mc_version:
            facets.append([f"versions:{mc_version}"])
        if project_type == "mod" and loader in ("fabric", "forge"):
            facets.append([f"categories:{loader}"])
        elif project_type != "mod":
            facets.append([f"project_type:{project_type}"])

        def do_search(query, offset):
            data = _get_json(
                f"{lc.MODRINTH_API}/search",
                params={
                    "query": query, "limit": SearchDialog.PAGE_SIZE, "offset": offset,
                    "facets": json.dumps(facets),
                },
            )
            hits = data.get("hits", [])
            items = []
            for h in hits:
                title = h.get("title", h.get("slug"))
                author = h.get("author") or "unknown"
                downloads = _format_count(h.get("downloads", 0))
                desc = h.get("description") or ""
                items.append((title, author, downloads, desc, h))
            return items, data.get("total_hits")

        return SearchDialog.pick("Search Modrinth", do_search, self, theme=self.theme)

    def _pick_project_version(self, slug, title, mc_version=None):
        try:
            versions = _get_json(f"{lc.MODRINTH_API}/project/{slug}/version")
        except Exception as e:  # noqa: BLE001
            error(self, f"Couldn't fetch versions: {e}")
            return None
        if not versions:
            info(self, f"No versions found for '{slug}'.")
            return None
        if mc_version:
            versions = sorted(versions, key=lambda v: mc_version not in v.get("game_versions", []))
        items = []
        for v in versions:
            vname = v.get("name") or v.get("version_number", "?")
            loaders = ", ".join(v.get("loaders", [])) or "-"
            gvs = v.get("game_versions", [])
            gv_display = ", ".join(gvs[:5]) + (" ..." if len(gvs) > 5 else "")
            match = ""
            if mc_version:
                match = " [matches]" if mc_version in gvs else " [no match]"
            label = f"{vname}  ({loaders})  mc: {gv_display}{match}"
            items.append((label, v))
        return PickDialog.pick(f"{title} \u2014 pick a version", items, self)

    def _pick_file(self, version):
        files = version.get("files", [])
        if not files:
            return None
        if len(files) == 1:
            return files[0]
        items = [
            (f"{f.get('filename')}  ({f.get('size', 0) / (1024 * 1024):.1f} MB)"
             + (" [primary]" if f.get("primary") else ""), f)
            for f in files
        ]
        return PickDialog.pick("This version has multiple files", items, self)

    def _browse_install(self, project_type, mc_version, loader, dest_dir, label, warn_shader_loader=False):
        chosen = self._search_modrinth(project_type, mc_version, loader)
        if chosen is None:
            return
        slug = chosen["slug"]
        title = chosen.get("title", slug)
        version = self._pick_project_version(slug, title, mc_version)
        if version is None:
            return
        if warn_shader_loader:
            lc._warn_shader_loader_mismatch(version.get("loaders"), loader)
        elif project_type == "mod" and loader not in ("vanilla",) and loader not in version.get("loaders", []):
            lc.warn(f"this version lists loaders [{', '.join(version.get('loaders', [])) or '-'}], "
                    f"which doesn't include '{loader}' -- it may not load.")
        file_info = self._pick_file(version)
        if file_info is None:
            return

        def task():
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / file_info["filename"]
            lc.download(file_info["url"], dest, sha1=file_info.get("hashes", {}).get("sha1"))
            lc.success(f"installed: {file_info['filename']}")
            return dest

        self.run_task(task, on_done=lambda _: info(self, f"Installed {label}: {file_info['filename']}"))

    # =======================================================================
    # Mods tab
    # =======================================================================

    def _build_mods_tab(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        top = QHBoxLayout()
        top.addWidget(QLabel("Installation:"))
        self.mods_combo = self._new_instance_combo()
        self.mods_combo.currentTextChanged.connect(self.refresh_mods_list)
        top.addWidget(self.mods_combo)
        top.addStretch()
        layout.addLayout(top)

        self.mods_list = QListWidget()
        self.mods_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.mods_list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout.addWidget(self.mods_list)

        row = QHBoxLayout()
        browse_btn = mkbtn("Search && install\u2026", accent=True)
        browse_btn.clicked.connect(self.mods_browse)
        row.addWidget(browse_btn)
        self.mods_url = QLineEdit()
        self.mods_url.setPlaceholderText("Modrinth or CurseForge mod page URL")
        row.addWidget(self.mods_url)
        add_url_btn = mkbtn("Add by URL")
        add_url_btn.clicked.connect(self.mods_add_url)
        row.addWidget(add_url_btn)
        layout.addLayout(row)

        row2 = QHBoxLayout()
        refresh_btn = mkbtn("Refresh")
        refresh_btn.clicked.connect(self.refresh_mods_list)
        update_btn = mkbtn("Check for updates")
        update_btn.clicked.connect(self.mods_update)
        remove_btn = mkbtn("Remove selected\u2026", destructive=True)
        remove_btn.clicked.connect(self.mods_remove)
        row2.addWidget(refresh_btn)
        row2.addWidget(update_btn)
        row2.addWidget(remove_btn)
        layout.addLayout(row2)

        self.tabs.addTab(w, "Mods")

    def _mods_instance(self):
        name = self.mods_combo.currentText()
        if not name:
            return None, None
        inst = lc.load_instance(name)
        return name, inst

    def refresh_mods_list(self):
        name, inst = self._mods_instance()
        self.mods_list.clear()
        if not inst:
            return
        d = lc.instance_mods_dir(name)
        if d.exists():
            for p in sorted(d.glob("*.jar")):
                self.mods_list.addItem(p.name)

    def mods_browse(self):
        name, inst = self._mods_instance()
        if not inst:
            error(self, "Pick an installation first (install one on the Versions tab if needed).")
            return
        self._browse_install("mod", inst["mc_version"], inst["loader"], lc.instance_mods_dir(name), "mod")
        self.refresh_mods_list()

    def mods_add_url(self):
        name, inst = self._mods_instance()
        url = self.mods_url.text().strip()
        if not inst or not url:
            error(self, "Pick an installation and enter a URL.")
            return
        ns = SN(name=name, url=url)

        def task():
            lc.cmd_mods_add(ns)

        self.run_task(task, on_done=lambda _: self.refresh_mods_list())

    def mods_update(self):
        name, inst = self._mods_instance()
        if not inst:
            error(self, "Pick an installation first.")
            return
        ns = SN(name=name)

        def task():
            lc.cmd_mods_update(ns)

        self.run_task(task, on_done=lambda _: self.refresh_mods_list())

    def mods_remove(self):
        name, inst = self._mods_instance()
        item = self.mods_list.currentItem()
        if not inst or not item:
            error(self, "Pick an installation and select a mod first.")
            return
        filename = item.text()
        if not confirm(self, f"Delete '{filename}'?"):
            return
        ns = SN(name=name, filename=filename, yes=True)

        def task():
            lc.cmd_mods_remove(ns)

        self.run_task(task, on_done=lambda _: self.refresh_mods_list())

    # =======================================================================
    # Shaders tab
    # =======================================================================

    def _build_shaders_tab(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        top = QHBoxLayout()
        top.addWidget(QLabel("Installation:"))
        self.shaders_combo = self._new_instance_combo()
        self.shaders_combo.currentTextChanged.connect(self.refresh_shaders_list)
        top.addWidget(self.shaders_combo)
        top.addStretch()
        layout.addLayout(top)

        self.shaders_list = QListWidget()
        self.shaders_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.shaders_list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout.addWidget(self.shaders_list)

        row = QHBoxLayout()
        browse_btn = mkbtn("Search && install\u2026", accent=True)
        browse_btn.clicked.connect(self.shaders_browse)
        row.addWidget(browse_btn)
        self.shaders_url = QLineEdit()
        self.shaders_url.setPlaceholderText("Modrinth shaderpack page URL")
        row.addWidget(self.shaders_url)
        add_url_btn = mkbtn("Add by URL")
        add_url_btn.clicked.connect(self.shaders_add_url)
        row.addWidget(add_url_btn)
        layout.addLayout(row)

        row2 = QHBoxLayout()
        refresh_btn = mkbtn("Refresh")
        refresh_btn.clicked.connect(self.refresh_shaders_list)
        update_btn = mkbtn("Check for updates")
        update_btn.clicked.connect(self.shaders_update)
        remove_btn = mkbtn("Remove selected\u2026", destructive=True)
        remove_btn.clicked.connect(self.shaders_remove)
        row2.addWidget(refresh_btn)
        row2.addWidget(update_btn)
        row2.addWidget(remove_btn)
        layout.addLayout(row2)

        self.tabs.addTab(w, "Shaders")

    def _shaders_instance(self):
        name = self.shaders_combo.currentText()
        if not name:
            return None, None
        return name, lc.load_instance(name)

    def refresh_shaders_list(self):
        name, inst = self._shaders_instance()
        self.shaders_list.clear()
        if not inst:
            return
        d = lc.instance_shaderpacks_dir(name)
        if d.exists():
            for p in sorted(d.glob("*.zip")):
                self.shaders_list.addItem(p.name)

    def shaders_browse(self):
        name, inst = self._shaders_instance()
        if not inst:
            error(self, "Pick an installation first.")
            return
        self._browse_install("shader", inst["mc_version"], inst["loader"],
                              lc.instance_shaderpacks_dir(name), "shaderpack", warn_shader_loader=True)
        self.refresh_shaders_list()

    def shaders_add_url(self):
        name, inst = self._shaders_instance()
        url = self.shaders_url.text().strip()
        if not inst or not url:
            error(self, "Pick an installation and enter a URL.")
            return
        ns = SN(name=name, url=url)

        def task():
            lc.cmd_shaders_add(ns)

        self.run_task(task, on_done=lambda _: self.refresh_shaders_list())

    def shaders_update(self):
        name, inst = self._shaders_instance()
        if not inst:
            error(self, "Pick an installation first.")
            return
        ns = SN(name=name)

        def task():
            lc.cmd_shaders_update(ns)

        self.run_task(task, on_done=lambda _: self.refresh_shaders_list())

    def shaders_remove(self):
        name, inst = self._shaders_instance()
        item = self.shaders_list.currentItem()
        if not inst or not item:
            error(self, "Pick an installation and select a shaderpack first.")
            return
        filename = item.text()
        if not confirm(self, f"Delete '{filename}'?"):
            return
        ns = SN(name=name, filename=filename, yes=True)

        def task():
            lc.cmd_shaders_remove(ns)

        self.run_task(task, on_done=lambda _: self.refresh_shaders_list())

    # =======================================================================
    # Resource packs tab
    # =======================================================================

    def _build_resourcepacks_tab(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        top = QHBoxLayout()
        top.addWidget(QLabel("Installation:"))
        self.rp_combo = self._new_instance_combo()
        self.rp_combo.currentTextChanged.connect(self.refresh_rp_list)
        top.addWidget(self.rp_combo)
        top.addStretch()
        layout.addLayout(top)

        self.rp_list = QListWidget()
        self.rp_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.rp_list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout.addWidget(self.rp_list)

        row = QHBoxLayout()
        browse_btn = mkbtn("Search && install\u2026", accent=True)
        browse_btn.clicked.connect(self.rp_browse)
        row.addWidget(browse_btn)
        self.rp_url = QLineEdit()
        self.rp_url.setPlaceholderText("Modrinth resource pack page URL")
        row.addWidget(self.rp_url)
        add_url_btn = mkbtn("Add by URL")
        add_url_btn.clicked.connect(self.rp_add_url)
        row.addWidget(add_url_btn)
        layout.addLayout(row)

        row2 = QHBoxLayout()
        refresh_btn = mkbtn("Refresh")
        refresh_btn.clicked.connect(self.refresh_rp_list)
        update_btn = mkbtn("Check for updates")
        update_btn.clicked.connect(self.rp_update)
        remove_btn = mkbtn("Remove selected\u2026", destructive=True)
        remove_btn.clicked.connect(self.rp_remove)
        row2.addWidget(refresh_btn)
        row2.addWidget(update_btn)
        row2.addWidget(remove_btn)
        layout.addLayout(row2)

        self.tabs.addTab(w, "Resource Packs")

    def _rp_instance(self):
        name = self.rp_combo.currentText()
        if not name:
            return None, None
        return name, lc.load_instance(name)

    def refresh_rp_list(self):
        name, inst = self._rp_instance()
        self.rp_list.clear()
        if not inst:
            return
        d = lc.instance_resourcepacks_dir(name)
        if d.exists():
            for p in sorted(d.glob("*.zip")):
                self.rp_list.addItem(p.name)

    def rp_browse(self):
        name, inst = self._rp_instance()
        if not inst:
            error(self, "Pick an installation first.")
            return
        self._browse_install("resourcepack", inst["mc_version"], inst["loader"],
                              lc.instance_resourcepacks_dir(name), "resource pack")
        self.refresh_rp_list()

    def rp_add_url(self):
        name, inst = self._rp_instance()
        url = self.rp_url.text().strip()
        if not inst or not url:
            error(self, "Pick an installation and enter a URL.")
            return
        ns = SN(name=name, url=url)

        def task():
            lc.cmd_resourcepacks_add(ns)

        self.run_task(task, on_done=lambda _: self.refresh_rp_list())

    def rp_update(self):
        name, inst = self._rp_instance()
        if not inst:
            error(self, "Pick an installation first.")
            return
        ns = SN(name=name)

        def task():
            lc.cmd_resourcepacks_update(ns)

        self.run_task(task, on_done=lambda _: self.refresh_rp_list())

    def rp_remove(self):
        name, inst = self._rp_instance()
        item = self.rp_list.currentItem()
        if not inst or not item:
            error(self, "Pick an installation and select a resource pack first.")
            return
        filename = item.text()
        if not confirm(self, f"Delete '{filename}'?"):
            return
        ns = SN(name=name, filename=filename, yes=True)

        def task():
            lc.cmd_resourcepacks_remove(ns)

        self.run_task(task, on_done=lambda _: self.refresh_rp_list())

    # =======================================================================
    # Modpacks tab
    # =======================================================================

    def _build_modpacks_tab(self):
        w = QWidget()
        layout = QVBoxLayout(w)

        browse_box = QGroupBox("Browse Modrinth modpacks")
        bl = QHBoxLayout(browse_box)
        browse_btn = mkbtn("Search modpacks\u2026", accent=True)
        browse_btn.clicked.connect(self.modpack_browse)
        bl.addWidget(browse_btn)
        layout.addWidget(browse_box)

        install_box = QGroupBox("Install from URL")
        f = QFormLayout(install_box)
        self.modpack_url = QLineEdit()
        self.modpack_url.setPlaceholderText("https://modrinth.com/modpack/<slug> or a direct .mrpack link")
        self.modpack_version = QLineEdit()
        self.modpack_version.setPlaceholderText("(optional -- default: latest)")
        self.modpack_name = QLineEdit()
        self.modpack_name.setPlaceholderText("name for the new installation")
        f.addRow("URL:", self.modpack_url)
        f.addRow("Version:", self.modpack_version)
        f.addRow("Install as name:", self.modpack_name)
        row = QHBoxLayout()
        install_btn = mkbtn("Install", accent=True)
        install_btn.clicked.connect(self.modpack_install_url)
        versions_btn = mkbtn("List versions of this URL")
        versions_btn.clicked.connect(self.modpack_list_versions)
        row.addWidget(install_btn)
        row.addWidget(versions_btn)
        f.addRow(row)
        layout.addWidget(install_box)

        layout.addStretch()
        self.tabs.addTab(w, "Modpacks")

    def modpack_browse(self):
        chosen = self._search_modrinth("modpack")
        if chosen is None:
            return
        slug = chosen["slug"]
        title = chosen.get("title", slug)
        version = self._pick_project_version(slug, title, mc_version=None)
        if version is None:
            return
        name, ok = QInputDialog.getText(self, "Install modpack", "Name for the new installation:", text=slug)
        if not ok or not name.strip():
            return
        name = name.strip()
        if lc.load_instance(name):
            error(self, f"An installation named '{name}' already exists.")
            return
        files = version.get("files", [])
        file_info = next((f for f in files if f.get("primary")), files[0] if files else None)
        if not file_info:
            error(self, "This modpack version has no downloadable file.")
            return

        def task():
            lc.install_modpack_from_mrpack_url(file_info["url"], file_info["filename"], name, None)

        self.run_task(task, on_done=lambda _: (info(self, f"Modpack installed as '{name}'."), self.refresh_instances()))

    def modpack_install_url(self):
        url = self.modpack_url.text().strip()
        name = self.modpack_name.text().strip()
        version = self.modpack_version.text().strip() or None
        if not url or not name:
            error(self, "Enter a URL and a name.")
            return
        if lc.load_instance(name):
            error(self, f"An installation named '{name}' already exists.")
            return

        def task():
            lc.install_modpack_modrinth(url, name, None, version)

        self.run_task(task, on_done=lambda _: (info(self, f"Modpack installed as '{name}'."), self.refresh_instances()))

    def modpack_list_versions(self):
        url = self.modpack_url.text().strip()
        m = re.search(r"modrinth\.com/modpack/([^/?#]+)", url)
        if not m:
            error(self, "Expected a Modrinth modpack URL, e.g. https://modrinth.com/modpack/<slug>")
            return
        slug = m.group(1)
        try:
            versions = _get_json(f"{lc.MODRINTH_API}/project/{slug}/version")
        except Exception as e:  # noqa: BLE001
            error(self, f"Couldn't fetch versions: {e}")
            return
        if not versions:
            info(self, f"No versions found for '{slug}'.")
            return
        lines = [f"Versions for '{slug}' (newest first):"]
        for v in versions:
            gv = ", ".join(v.get("game_versions", []))
            loaders = ", ".join(v.get("loaders", []))
            date = v.get("date_published", "")[:10]
            lines.append(f"  {v['version_number']:<15} mc=[{gv}] loader=[{loaders}] {date}")
        print("\n".join(lines))

    # =======================================================================
    # Servers tab
    # =======================================================================

    def _build_servers_tab(self):
        w = QWidget()
        layout = QHBoxLayout(w)

        left = QVBoxLayout()
        servers_heading = QLabel("Servers")
        servers_heading.setProperty("role", "heading")
        left.addWidget(servers_heading)
        self.srv_table = QTableWidget(0, 4)
        self.srv_table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.srv_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.srv_table.setHorizontalHeaderLabels(["Name", "MC version", "Loader", "RAM"])
        self.srv_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.srv_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.srv_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.srv_table.setAlternatingRowColors(True)
        self.srv_table.itemSelectionChanged.connect(self._on_server_selected)
        left.addWidget(self.srv_table)
        refresh_btn = mkbtn("Refresh")
        refresh_btn.clicked.connect(self.refresh_servers)
        left.addWidget(refresh_btn)

        install_box = QGroupBox("Install a new server")
        f = QFormLayout(install_box)
        f.setVerticalSpacing(8)
        self.srv_install_version = QLineEdit()
        self.srv_install_version.setPlaceholderText("e.g. 1.21.11, latest")
        self.srv_install_loader = QComboBox()
        self.srv_install_loader.addItems(["vanilla", "fabric", "forge"])
        self.srv_install_loader_version = QLineEdit()
        self.srv_install_loader_version.setPlaceholderText("(optional)")
        self.srv_install_name = QLineEdit()
        self.srv_install_name.setPlaceholderText("(optional -- default: the version id)")
        self.srv_accept_eula = QCheckBox("I accept Mojang's EULA (https://aka.ms/MinecraftEULA)")
        f.addRow("Version:", self.srv_install_version)
        f.addRow("Loader:", self.srv_install_loader)
        f.addRow("Loader version:", self.srv_install_loader_version)
        f.addRow("Name:", self.srv_install_name)
        f.addRow("", self.srv_accept_eula)
        install_btn = mkbtn("Install server", accent=True)
        install_btn.clicked.connect(self.server_install)
        f.addRow(install_btn)
        left.addWidget(install_box)

        layout.addLayout(left, stretch=2)

        detail_tabs = QTabWidget()
        detail_tabs.setDocumentMode(True)
        detail_tabs.setTabBar(AnimatedTabBar())
        detail_tabs.tabBar().accent_color = self.theme["accent"]
        self._tab_bars.append(detail_tabs.tabBar())

        # -- Console sub-tab: the primary, most-used view -------------------
        console_page = QWidget()
        cl0 = QVBoxLayout(console_page)
        run_box = QGroupBox("Run")
        rl = QVBoxLayout(run_box)
        rrow = QHBoxLayout()
        self.srv_ram = QSpinBox()
        self.srv_ram.setRange(512, 65536)
        self.srv_ram.setSingleStep(512)
        self.srv_ram.setValue(2048)
        rrow.addWidget(QLabel("RAM (MB):"))
        rrow.addWidget(self.srv_ram)
        rrow.addStretch()
        self.srv_start_btn = mkbtn("Start", accent=True)
        self.srv_start_btn.clicked.connect(self.server_start)
        self.srv_stop_btn = mkbtn("Stop", destructive=True)
        self.srv_stop_btn.clicked.connect(self.server_stop)
        self.srv_stop_btn.setEnabled(False)
        rrow.addWidget(self.srv_start_btn)
        rrow.addWidget(self.srv_stop_btn)
        rl.addLayout(rrow)

        self.srv_console = QPlainTextEdit()
        self.srv_console.setObjectName("console")
        self.srv_console.setReadOnly(True)
        self.srv_console.setFont(QFont("Consolas" if sys.platform == "win32" else "Monospace", 9))
        rl.addWidget(self.srv_console)

        crow = QHBoxLayout()
        self.srv_cmd_input = QLineEdit()
        self.srv_cmd_input.setPlaceholderText("server console command (e.g. 'say hi', 'stop')")
        self.srv_cmd_input.returnPressed.connect(self.server_send_command)
        send_btn = mkbtn("Send", accent=True)
        send_btn.clicked.connect(self.server_send_command)
        crow.addWidget(self.srv_cmd_input)
        crow.addWidget(send_btn)
        rl.addLayout(crow)
        cl0.addWidget(run_box)
        detail_tabs.addTab(console_page, "Console")

        # -- Networking sub-tab: playit.gg tunnel ----------------------------
        net_page = QWidget()
        nl = QVBoxLayout(net_page)
        playit_box = QGroupBox("playit.gg Tunnel (no port forwarding, home IP stays hidden)")
        pl = QVBoxLayout(playit_box)
        note = QLabel(
            "Runs independently of the server process -- starting or stopping the "
            "Minecraft server does not touch this. On Linux this can claim itself "
            "automatically (browser approval, one time). On Windows, playit.gg doesn't "
            "publish a standalone claim tool, so paste an agent secret key below (from "
            "playit.gg's dashboard, or from claiming once on another machine/OS) and "
            "it starts automatically from then on. Either way, you still create one "
            "tunnel for this server at playit.gg/account/tunnels (TCP, port below)."
        )
        note.setProperty("role", "dim")
        note.setWordWrap(True)
        pl.addWidget(note)
        prow = QHBoxLayout()
        self.srv_playit_port = QSpinBox()
        self.srv_playit_port.setRange(1, 65535)
        self.srv_playit_port.setValue(25565)
        prow.addWidget(QLabel("Port:"))
        prow.addWidget(self.srv_playit_port)
        prow.addStretch()
        self.srv_playit_start_btn = mkbtn("Install / Start", accent=True)
        self.srv_playit_start_btn.clicked.connect(self.server_playit_start)
        self.srv_playit_stop_btn = mkbtn("Stop", destructive=True)
        self.srv_playit_stop_btn.clicked.connect(self.server_playit_stop)
        self.srv_playit_stop_btn.setEnabled(False)
        dashboard_btn = mkbtn("Open dashboard")
        dashboard_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl("https://playit.gg/account/tunnels"))
        )
        prow.addWidget(self.srv_playit_start_btn)
        prow.addWidget(self.srv_playit_stop_btn)
        prow.addWidget(dashboard_btn)
        pl.addLayout(prow)
        self.srv_playit_status = QLabel("Not running.")
        self.srv_playit_status.setWordWrap(True)
        pl.addWidget(self.srv_playit_status)
        srow = QHBoxLayout()
        self.srv_playit_secret = QLineEdit()
        self.srv_playit_secret.setPlaceholderText("Paste an existing playit.gg agent secret key here (optional)")
        self.srv_playit_secret.setEchoMode(QLineEdit.EchoMode.Password)
        save_secret_btn = mkbtn("Save secret")
        save_secret_btn.clicked.connect(self.server_playit_save_secret)
        srow.addWidget(self.srv_playit_secret)
        srow.addWidget(save_secret_btn)
        pl.addLayout(srow)
        self.srv_playit_log = QPlainTextEdit()
        self.srv_playit_log.setObjectName("console")
        self.srv_playit_log.setReadOnly(True)
        self.srv_playit_log.setFont(QFont("Consolas" if sys.platform == "win32" else "Monospace", 9))
        self.srv_playit_log.setFixedHeight(140)
        pl.addWidget(self.srv_playit_log)
        nl.addWidget(playit_box)
        detail_tabs.addTab(net_page, "Networking")

        # -- Configuration sub-tab: server.properties ------------------------
        config_page = QWidget()
        cl = QVBoxLayout(config_page)
        config_box = QGroupBox("Server Config (server.properties)")
        cbl = QVBoxLayout(config_box)
        hint = QLabel("Changes are written to disk on Save and take effect the next time the server starts.")
        hint.setProperty("role", "dim")
        hint.setWordWrap(True)
        cbl.addWidget(hint)

        cf = QFormLayout()
        cf.setVerticalSpacing(8)
        self.srv_cfg_motd = QLineEdit()
        self.srv_cfg_motd.setPlaceholderText("A Minecraft Server")
        self.srv_cfg_difficulty = QComboBox()
        self.srv_cfg_difficulty.addItems(["peaceful", "easy", "normal", "hard"])
        self.srv_cfg_gamemode = QComboBox()
        self.srv_cfg_gamemode.addItems(["survival", "creative", "adventure", "spectator"])
        self.srv_cfg_level_type = QComboBox()
        self.srv_cfg_level_type.setEditable(True)
        self.srv_cfg_level_type.addItems([
            "minecraft:normal", "minecraft:flat", "minecraft:large_biomes",
            "minecraft:amplified", "minecraft:single_biome_surface",
        ])
        self.srv_cfg_level_seed = QLineEdit()
        self.srv_cfg_level_seed.setPlaceholderText("(blank = random)")
        self.srv_cfg_max_players = QSpinBox()
        self.srv_cfg_max_players.setRange(1, 2000)
        self.srv_cfg_max_players.setValue(20)
        self.srv_cfg_view_distance = QSpinBox()
        self.srv_cfg_view_distance.setRange(3, 32)
        self.srv_cfg_view_distance.setValue(10)
        self.srv_cfg_sim_distance = QSpinBox()
        self.srv_cfg_sim_distance.setRange(3, 32)
        self.srv_cfg_sim_distance.setValue(10)
        self.srv_cfg_spawn_protection = QSpinBox()
        self.srv_cfg_spawn_protection.setRange(0, 100000)
        self.srv_cfg_spawn_protection.setValue(16)
        self.srv_cfg_pvp = QCheckBox("PvP enabled")
        self.srv_cfg_pvp.setChecked(True)
        self.srv_cfg_online_mode = QCheckBox("Online mode (Mojang account auth)")
        self.srv_cfg_online_mode.setChecked(True)
        self.srv_cfg_hardcore = QCheckBox("Hardcore")
        self.srv_cfg_allow_flight = QCheckBox("Allow flight")
        self.srv_cfg_command_blocks = QCheckBox("Enable command blocks")
        self.srv_cfg_whitelist = QCheckBox("Whitelist enabled")

        cf.addRow("MOTD:", self.srv_cfg_motd)
        cf.addRow("Difficulty:", self.srv_cfg_difficulty)
        cf.addRow("Default gamemode:", self.srv_cfg_gamemode)
        cf.addRow("Level type:", self.srv_cfg_level_type)
        cf.addRow("Level seed:", self.srv_cfg_level_seed)
        cf.addRow("Max players:", self.srv_cfg_max_players)
        cf.addRow("View distance:", self.srv_cfg_view_distance)
        cf.addRow("Simulation distance:", self.srv_cfg_sim_distance)
        cf.addRow("Spawn protection radius:", self.srv_cfg_spawn_protection)
        toggles_row1 = QHBoxLayout()
        toggles_row1.addWidget(self.srv_cfg_pvp)
        toggles_row1.addWidget(self.srv_cfg_online_mode)
        toggles_row1.addWidget(self.srv_cfg_hardcore)
        cf.addRow("", toggles_row1)
        toggles_row2 = QHBoxLayout()
        toggles_row2.addWidget(self.srv_cfg_allow_flight)
        toggles_row2.addWidget(self.srv_cfg_command_blocks)
        toggles_row2.addWidget(self.srv_cfg_whitelist)
        cf.addRow("", toggles_row2)
        cbl.addLayout(cf)

        cfg_btn_row = QHBoxLayout()
        reload_cfg_btn = mkbtn("Reload")
        reload_cfg_btn.clicked.connect(self.server_config_reload)
        save_cfg_btn = mkbtn("Save config", accent=True)
        save_cfg_btn.clicked.connect(self.server_config_save)
        cfg_btn_row.addWidget(reload_cfg_btn)
        cfg_btn_row.addWidget(save_cfg_btn)
        cfg_btn_row.addStretch()
        self.srv_cfg_raw_toggle = QCheckBox("Edit raw server.properties instead")
        self.srv_cfg_raw_toggle.toggled.connect(self._on_srv_cfg_raw_toggled)
        cfg_btn_row.addWidget(self.srv_cfg_raw_toggle)
        cbl.addLayout(cfg_btn_row)

        self.srv_cfg_raw = QPlainTextEdit()
        self.srv_cfg_raw.setObjectName("console")
        self.srv_cfg_raw.setFont(QFont("Consolas" if sys.platform == "win32" else "Monospace", 9))
        self.srv_cfg_raw.setFixedHeight(180)
        self.srv_cfg_raw.setVisible(False)
        cbl.addWidget(self.srv_cfg_raw)
        cl.addWidget(config_box)
        detail_tabs.addTab(config_page, "Configuration")

        # -- Mods & Backups sub-tab ------------------------------------------
        mb_page = QWidget()
        mbl = QVBoxLayout(mb_page)
        mods_box = QGroupBox("Mods")
        ml = QVBoxLayout(mods_box)
        self.srv_mods_list = QListWidget()
        self.srv_mods_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.srv_mods_list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.srv_mods_list.setAlternatingRowColors(True)
        ml.addWidget(self.srv_mods_list)
        mrow2 = QHBoxLayout()
        browse_btn = mkbtn("Search && install\u2026", accent=True)
        browse_btn.clicked.connect(self.server_mods_browse)
        mrow2.addWidget(browse_btn)
        ml.addLayout(mrow2)
        mrow3 = QHBoxLayout()
        self.srv_mods_url = QLineEdit()
        self.srv_mods_url.setPlaceholderText("Modrinth/CurseForge mod URL")
        mrow3.addWidget(self.srv_mods_url)
        add_url_btn = mkbtn("Add by URL")
        add_url_btn.clicked.connect(self.server_mods_add_url)
        mrow3.addWidget(add_url_btn)
        ml.addLayout(mrow3)
        mrow4 = QHBoxLayout()
        refresh_mods_btn = mkbtn("Refresh")
        refresh_mods_btn.clicked.connect(self.refresh_server_mods)
        update_mods_btn = mkbtn("Check for updates")
        update_mods_btn.clicked.connect(self.server_mods_update)
        remove_mods_btn = mkbtn("Remove selected\u2026", destructive=True)
        remove_mods_btn.clicked.connect(self.server_mods_remove)
        mrow4.addWidget(refresh_mods_btn)
        mrow4.addWidget(update_mods_btn)
        mrow4.addWidget(remove_mods_btn)
        ml.addLayout(mrow4)
        mbl.addWidget(mods_box)

        backup_box = QGroupBox("Backups")
        bl = QVBoxLayout(backup_box)
        self.srv_backup_list = QListWidget()
        self.srv_backup_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.srv_backup_list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.srv_backup_list.setAlternatingRowColors(True)
        bl.addWidget(self.srv_backup_list)
        brow = QHBoxLayout()
        self.srv_backup_full = QCheckBox("Full")
        create_backup_btn = mkbtn("Create", accent=True)
        create_backup_btn.clicked.connect(self.server_backup_create)
        refresh_backups_btn = mkbtn("Refresh")
        refresh_backups_btn.clicked.connect(self.refresh_server_backups)
        restore_backup_btn = mkbtn("Restore\u2026")
        restore_backup_btn.clicked.connect(self.server_backup_restore)
        delete_backup_btn = mkbtn("Delete\u2026", destructive=True)
        delete_backup_btn.clicked.connect(self.server_backup_delete)
        brow.addWidget(self.srv_backup_full)
        brow.addWidget(create_backup_btn)
        brow.addWidget(refresh_backups_btn)
        brow.addWidget(restore_backup_btn)
        brow.addWidget(delete_backup_btn)
        bl.addLayout(brow)
        mbl.addWidget(backup_box)
        detail_tabs.addTab(mb_page, "Mods && Backups")

        # -- Logs & Manage sub-tab --------------------------------------------
        lm_page = QWidget()
        lml = QVBoxLayout(lm_page)
        logs_box = QGroupBox("Logs")
        lrow = QHBoxLayout(logs_box)
        view_log_btn = mkbtn("View latest.log")
        view_log_btn.clicked.connect(lambda: self.server_view_logs(crash=False))
        view_crash_btn = mkbtn("View latest crash report")
        view_crash_btn.clicked.connect(lambda: self.server_view_logs(crash=True))
        lrow.addWidget(view_log_btn)
        lrow.addWidget(view_crash_btn)
        lrow.addStretch()
        lml.addWidget(logs_box)

        manage_box = QGroupBox("Manage")
        mrow = QHBoxLayout(manage_box)
        delete_btn = mkbtn("Delete server\u2026", destructive=True)
        delete_btn.clicked.connect(self.server_delete)
        mrow.addWidget(delete_btn)
        mrow.addStretch()
        lml.addWidget(manage_box)
        lml.addStretch()
        detail_tabs.addTab(lm_page, "Logs && Manage")

        for page in (console_page, net_page, config_page, mb_page, lm_page):
            page.layout().addStretch()

        layout.addWidget(detail_tabs, stretch=3)
        self.tabs.addTab(w, "Servers")

    def refresh_servers(self):
        names = lc.list_servers()
        self.srv_table.setRowCount(len(names))
        for row, name in enumerate(names):
            cfg = lc.load_server_config(name) or {}
            self.srv_table.setItem(row, 0, QTableWidgetItem(name))
            self.srv_table.setItem(row, 1, QTableWidgetItem(cfg.get("mc_version", "")))
            self.srv_table.setItem(row, 2, QTableWidgetItem(cfg.get("loader", "vanilla")))
            self.srv_table.setItem(row, 3, QTableWidgetItem(str(cfg.get("ram", 2048))))

    def _selected_server(self):
        row = self.srv_table.currentRow()
        if row < 0:
            return None
        return self.srv_table.item(row, 0).text()

    def _on_server_selected(self):
        name = self._selected_server()
        if not name:
            return
        cfg = lc.load_server_config(name) or {}
        self.srv_ram.setValue(cfg.get("ram", 2048))
        self.refresh_server_mods()
        self.refresh_server_backups()
        self.server_config_reload()

    # -- server.properties editor -------------------------------------------

    def _server_properties_path(self, name):
        return lc.server_dir(name) / "server.properties"

    def _read_server_properties(self, name):
        """Parses server.properties into an ordered dict, ignoring comments
        and blank lines. Returns {} if the file doesn't exist yet (it's
        written by the Minecraft server itself on its first boot)."""
        path = self._server_properties_path(name)
        props = {}
        if path.exists():
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    continue
                key, _, value = stripped.partition("=")
                props[key.strip()] = value.strip()
        return props

    def _write_server_properties(self, name, updates):
        """Updates known keys in-place, preserving existing line order,
        comments, and any keys this editor doesn't know about. Appends
        anything in `updates` that isn't already present. Creates the
        file if it doesn't exist yet."""
        path = self._server_properties_path(name)
        updates = dict(updates)
        if path.exists():
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        else:
            lines = ["#Minecraft server properties"]
        seen = set()
        out = []
        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                key = stripped.split("=", 1)[0].strip()
                if key in updates:
                    out.append(f"{key}={updates[key]}")
                    seen.add(key)
                    continue
            out.append(line)
        for key, value in updates.items():
            if key not in seen:
                out.append(f"{key}={value}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(out) + "\n", encoding="utf-8")

    def _on_srv_cfg_raw_toggled(self, checked):
        self.srv_cfg_raw.setVisible(checked)
        if checked:
            name = self._selected_server()
            if name and self._server_properties_path(name).exists():
                self.srv_cfg_raw.setPlainText(
                    self._server_properties_path(name).read_text(encoding="utf-8", errors="replace")
                )
            else:
                self.srv_cfg_raw.setPlainText("")

    def server_config_reload(self):
        name = self._selected_server()
        if not name:
            return
        props = self._read_server_properties(name)

        def _bool(key, default):
            return props.get(key, str(default)).strip().lower() == "true"

        def _int(key, default):
            try:
                return int(props.get(key, default))
            except (TypeError, ValueError):
                return default

        self.srv_cfg_motd.setText(props.get("motd", "A Minecraft Server"))
        self.srv_cfg_difficulty.setCurrentText(props.get("difficulty", "easy"))
        self.srv_cfg_gamemode.setCurrentText(props.get("gamemode", "survival"))
        self.srv_cfg_level_type.setCurrentText(props.get("level-type", "minecraft:normal"))
        self.srv_cfg_level_seed.setText(props.get("level-seed", ""))
        self.srv_cfg_max_players.setValue(_int("max-players", 20))
        self.srv_cfg_view_distance.setValue(_int("view-distance", 10))
        self.srv_cfg_sim_distance.setValue(_int("simulation-distance", 10))
        self.srv_cfg_spawn_protection.setValue(_int("spawn-protection", 16))
        self.srv_cfg_pvp.setChecked(_bool("pvp", True))
        self.srv_cfg_online_mode.setChecked(_bool("online-mode", True))
        self.srv_cfg_hardcore.setChecked(_bool("hardcore", False))
        self.srv_cfg_allow_flight.setChecked(_bool("allow-flight", False))
        self.srv_cfg_command_blocks.setChecked(_bool("enable-command-block", False))
        self.srv_cfg_whitelist.setChecked(_bool("white-list", False))
        self.srv_playit_port.setValue(_int("server-port", 25565))

        if self.srv_cfg_raw_toggle.isChecked():
            self._on_srv_cfg_raw_toggled(True)

    def server_config_save(self):
        name = self._selected_server()
        if not name:
            error(self, "Select a server first.")
            return

        if self.srv_cfg_raw_toggle.isChecked():
            path = self._server_properties_path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self.srv_cfg_raw.toPlainText(), encoding="utf-8")
            info(self, "server.properties saved.")
            return

        updates = {
            "motd": self.srv_cfg_motd.text().strip() or "A Minecraft Server",
            "difficulty": self.srv_cfg_difficulty.currentText(),
            "gamemode": self.srv_cfg_gamemode.currentText(),
            "level-type": self.srv_cfg_level_type.currentText().strip() or "minecraft:normal",
            "level-seed": self.srv_cfg_level_seed.text().strip(),
            "max-players": str(self.srv_cfg_max_players.value()),
            "view-distance": str(self.srv_cfg_view_distance.value()),
            "simulation-distance": str(self.srv_cfg_sim_distance.value()),
            "spawn-protection": str(self.srv_cfg_spawn_protection.value()),
            "pvp": "true" if self.srv_cfg_pvp.isChecked() else "false",
            "online-mode": "true" if self.srv_cfg_online_mode.isChecked() else "false",
            "hardcore": "true" if self.srv_cfg_hardcore.isChecked() else "false",
            "allow-flight": "true" if self.srv_cfg_allow_flight.isChecked() else "false",
            "enable-command-block": "true" if self.srv_cfg_command_blocks.isChecked() else "false",
            "white-list": "true" if self.srv_cfg_whitelist.isChecked() else "false",
        }
        self._write_server_properties(name, updates)
        info(self, "server.properties saved. Restart the server for changes to take effect.")

    # -- playit.gg tunnel -------------------------------------------------

    def _playit_dir(self):
        d = Path(lc.__file__).resolve().parent / "playit"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _playit_arch(self):
        m = platform.machine().lower()
        if m in ("amd64", "x86_64"):
            return "amd64"
        if m in ("arm64", "aarch64"):
            return "aarch64"
        if m.startswith("armv7"):
            return "armv7"
        if m in ("i386", "i686", "x86"):
            return "i686"
        return "amd64"

    def _playit_secret_path(self):
        return self._playit_dir() / "playit.toml"

    def _playit_own_secret_file(self):
        # A secret WE store, in a format we control -- used for the
        # paste-your-own-secret path, which works identically on every OS
        # via the daemon's `--secret` flag and needs no companion CLI.
        return self._playit_dir() / "secret.txt"

    def _playit_socket_path(self):
        # A portable, non-service run has no access to the default system
        # socket location (/run/playit/... on Linux needs root/systemd), so
        # daemon and cli are pinned to the same local path explicitly.
        return self._playit_dir() / "playit.sock"

    def server_playit_save_secret(self):
        value = self.srv_playit_secret.text().strip()
        if not value:
            error(self, "Paste a secret key first.")
            return
        self._playit_own_secret_file().write_text(value, encoding="utf-8")
        self.srv_playit_secret.clear()
        self.srv_playit_status.setText("Secret saved. Click Start to connect with it.")

    def _playit_paths(self):
        """Returns (agent_path, agent_asset_name, cli_path_or_None, cli_asset_name_or_None).

        Linux ships a daemon ("playit") plus a separate CLI ("playit-cli")
        used to claim it. Windows only ships the daemon -- verified by
        inspecting the binary directly (identical --help surface to
        Linux's daemon, no claim/setup strings anywhere in it) -- so
        cli_path is None there and it cannot claim itself.
        """
        osname = lc.current_os()
        arch = self._playit_arch()
        ext = ".exe" if osname == "windows" else ""

        agent_fname = PLAYIT_ASSETS.get((osname, arch)) or PLAYIT_ASSETS.get((osname, "amd64"))
        if agent_fname is None:
            raise RuntimeError(
                f"No prebuilt playit.gg agent for {osname}/{arch}. Grab one manually "
                f"from https://playit.gg/download and save it into {self._playit_dir()} "
                f"as 'playit{ext}'."
            )
        agent_path = self._playit_dir() / f"playit{ext}"

        cli_fname = PLAYIT_CLI_ASSETS.get((osname, arch)) or PLAYIT_CLI_ASSETS.get((osname, "amd64"))
        cli_path = (self._playit_dir() / f"playit-cli{ext}") if cli_fname else None

        return agent_path, agent_fname, cli_path, cli_fname

    def _playit_ensure_binaries(self):
        """Blocking -- runs on a worker thread. Downloads whatever this OS
        needs (just the agent on Windows; agent + cli on Linux) and returns
        (agent_path, cli_path_or_None)."""
        agent_path, agent_fname, cli_path, cli_fname = self._playit_paths()
        osname = lc.current_os()

        if not agent_path.exists():
            lc.download(f"{PLAYIT_ASSET_BASE}/{agent_fname}", agent_path)
            if osname != "windows":
                agent_path.chmod(agent_path.stat().st_mode | 0o111)

        if cli_path is not None and not cli_path.exists():
            lc.download(f"{PLAYIT_ASSET_BASE}/{cli_fname}", cli_path)
            if osname != "windows":
                cli_path.chmod(cli_path.stat().st_mode | 0o111)

        return agent_path, cli_path

    def server_playit_start(self):
        if self._playit_process is not None:
            info(self, "The playit.gg agent is already running.")
            return

        own_secret_file = self._playit_own_secret_file()
        has_own_secret = own_secret_file.exists() and own_secret_file.stat().st_size > 0

        agent_path, _, cli_path, _ = self._playit_paths()
        first_run = not agent_path.exists()

        def task():
            return self._playit_ensure_binaries()

        def done(paths):
            agent_path, cli_path = paths

            proc = QProcess(self)
            proc.setWorkingDirectory(str(self._playit_dir()))
            proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
            proc.readyReadStandardOutput.connect(self._on_playit_output)
            proc.finished.connect(self._on_playit_finished)

            if has_own_secret:
                # Fast path, works identically on every OS, no CLI needed:
                # a secret the user already has (from claiming once on any
                # machine, or from their playit.gg dashboard) passed inline.
                secret_value = own_secret_file.read_text(encoding="utf-8").strip()
                proc.start(str(agent_path), ["--secret", secret_value])
                self._playit_process = proc
                self.srv_playit_status.setText(
                    "Starting with the saved secret -- check playit.gg/account/tunnels "
                    "for its public address."
                )
                self._playit_watch_for_silence()

            elif cli_path is not None:
                # Linux-style split: daemon holds the tunnel, cli claims it.
                # Pinned to a local socket path -- see _playit_socket_path.
                secret_path = self._playit_secret_path()
                already_claimed = secret_path.exists() and secret_path.stat().st_size > 0
                socket_path = self._playit_socket_path()
                proc.start(str(agent_path), [
                    "--secret-path", str(secret_path),
                    "--socket-path", str(socket_path),
                ])
                self._playit_process = proc
                if already_claimed:
                    self.srv_playit_status.setText(
                        "Daemon starting with saved credentials -- check "
                        "playit.gg/account/tunnels for its public address."
                    )
                else:
                    self.srv_playit_status.setText("Starting the playit.gg daemon\u2026")
                    # Give the daemon a moment to bind its IPC socket before
                    # the cli tries to reach it -- firing both at once is a
                    # race that makes the cli fail silently.
                    QTimer.singleShot(1500, lambda: self._playit_start_claim(cli_path))
                self._playit_watch_for_silence()

            else:
                # Windows with no companion CLI and no saved secret --
                # starting the daemon here would just sit waiting for a
                # secret nobody can provide, forever, with no output. Don't
                # start it; tell the person what to do instead.
                self.srv_playit_status.setText(
                    "playit.gg doesn't publish a standalone claim tool for Windows, so "
                    "this can't claim itself automatically here. Paste an agent secret "
                    "key above (from playit.gg's dashboard, or from claiming once on "
                    "Linux/another machine) and click Start again."
                )
                self.srv_playit_start_btn.setEnabled(True)
                self.srv_playit_stop_btn.setEnabled(False)
                return

            self.srv_playit_start_btn.setEnabled(False)
            self.srv_playit_stop_btn.setEnabled(True)

        def failed(msg):
            self.srv_playit_status.setText(f"Couldn't start playit.gg: {msg}")

        self.run_task(
            task, on_done=done, on_error=failed,
            busy_widgets=[self.srv_playit_start_btn],
            status="Downloading the playit.gg agent\u2026" if first_run else "Starting the playit.gg agent\u2026",
        )

    def _playit_watch_for_silence(self):
        """If nothing has updated the status text within 20s of starting,
        the process is producing no useful output -- say so explicitly
        instead of leaving a stale 'Starting...' message up forever."""
        starting_text = self.srv_playit_status.text()

        def check():
            if self._playit_process is None:
                return
            if self.srv_playit_status.text() == starting_text:
                self.srv_playit_status.setText(
                    starting_text + " No response yet -- check the log below for what "
                    "it's actually doing, or its port may be blocked."
                )

        QTimer.singleShot(20000, check)

    def _playit_start_claim(self, cli_path):
        """Runs `playit-cli setup` -- talks to the already-running daemon
        over IPC, prints a claim URL, and waits for browser approval before
        provisioning the secret. Only used on Linux (see _playit_paths)."""
        if self._playit_process is None:
            return  # stopped before the delay elapsed
        proc = QProcess(self)
        proc.setWorkingDirectory(str(self._playit_dir()))
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.readyReadStandardOutput.connect(self._on_playit_cli_output)
        proc.finished.connect(self._on_playit_cli_finished)
        proc.start(str(cli_path), ["--socket-path", str(self._playit_socket_path()), "setup"])
        self._playit_cli_process = proc

    def _on_playit_output(self):
        self._handle_playit_stream(self._playit_process)

    def _on_playit_cli_output(self):
        self._handle_playit_stream(self._playit_cli_process)

    def _handle_playit_stream(self, proc):
        if proc is None:
            return
        text = bytes(proc.readAllStandardOutput()).decode("utf-8", errors="replace")
        if not text:
            return
        self.srv_playit_log.appendPlainText(text.rstrip("\n"))

        claim = re.search(r"https://playit\.gg/claim/\S+", text)
        if claim:
            url = claim.group(0)
            self.srv_playit_status.setText(
                f"Not claimed yet -- opening {url} in your browser. Approve the agent "
                f"there, then create a tunnel for this server at playit.gg/account/tunnels "
                f"(TCP, port {self.srv_playit_port.value()})."
            )
            QDesktopServices.openUrl(QUrl(url))
            return

        if "error" in text.lower() or "not reachable" in text.lower():
            self.srv_playit_status.setText(f"playit.gg reported an error -- see the log below.")
            return

        if "approved" in text.lower():
            self.srv_playit_status.setText(
                "Agent approved. If you haven't yet, create a tunnel for this server at "
                "playit.gg/account/tunnels (TCP, port "
                f"{self.srv_playit_port.value()}) -- its public address will show up on "
                "that page once that's done."
            )

        addr = re.search(r"\b[a-zA-Z0-9.-]+\.(?:joinmc\.link|ply\.gg|playit\.gg)(?::\d+)?\b", text)
        if addr:
            self.srv_playit_status.setText(f"Connected -- players connect to: {addr.group(0)}")

    def _on_playit_finished(self, *_):
        self._playit_process = None
        self.srv_playit_start_btn.setEnabled(True)
        self.srv_playit_stop_btn.setEnabled(False)
        self.srv_playit_log.appendPlainText("\n[playit.gg agent exited]")

    def _on_playit_cli_finished(self, *_):
        self._playit_cli_process = None

    def server_playit_stop(self):
        if self._playit_cli_process is not None:
            self._playit_cli_process.terminate()
            self._playit_cli_process = None
        if self._playit_process is None:
            return
        self._playit_process.terminate()

    def server_install(self):
        if not self.srv_accept_eula.isChecked():
            error(self, "You must accept Mojang's EULA to install a server.")
            return
        version = self.srv_install_version.text().strip()
        if not version:
            error(self, "Enter a Minecraft version.")
            return
        ns = SN(
            version=version,
            loader=self.srv_install_loader.currentText(),
            loader_version=self.srv_install_loader_version.text().strip() or None,
            name=self.srv_install_name.text().strip() or None,
            accept_eula=True,
            java=None,
        )

        def task():
            lc.cmd_server_install(ns)

        self.run_task(task, on_done=lambda _: (info(self, "Server installed."), self.refresh_servers()))

    def server_delete(self):
        name = self._selected_server()
        if not name:
            error(self, "Select a server first.")
            return
        if not confirm(self, f"Delete server '{name}'? This removes its world and settings."):
            return
        ns = SN(name=name, yes=True)

        def task():
            lc.cmd_server_delete(ns)

        self.run_task(task, on_done=lambda _: self.refresh_servers())

    # -- run/stop (QProcess so we can send console commands) ---------------

    def _prepare_server_cmd(self, name, ram_override, java_arg):
        cfg = lc.load_server_config(name)
        if not cfg:
            raise RuntimeError(f"No server named '{name}'.")
        sdir = lc.server_dir(name)
        loader = cfg.get("loader", "vanilla")
        version_json = lc.fetch_version_json(cfg["mc_version"])
        required_major = version_json.get("javaVersion", {}).get("majorVersion")
        java_bin = lc.resolve_java(java_arg, required_major)

        if ram_override is not None:
            ram = ram_override
            cfg["ram"] = ram
            lc.server_config_path(name).write_text(json.dumps(cfg, indent=2))
        else:
            ram = cfg.get("ram", 2048)

        if loader == "forge":
            forge_version = cfg.get("forge_version")
            args_subdir = sdir / "libraries" / "net" / "minecraftforge" / "forge" / f"{cfg['mc_version']}-{forge_version}"
            args_file = args_subdir / ("win_args.txt" if lc.current_os() == "windows" else "unix_args.txt")
            if not forge_version or not args_file.exists():
                raise RuntimeError("Couldn't find Forge's launch argument file -- try reinstalling this server.")
            (sdir / "user_jvm_args.txt").write_text(f"-Xmx{ram}M\n-Xms{min(ram, 1024)}M\n")
            rel_args_file = args_file.relative_to(sdir).as_posix()
            cmd = [java_bin, "@user_jvm_args.txt", f"@{rel_args_file}", "nogui"]
        else:
            cmd = [java_bin, f"-Xmx{ram}M", f"-Xms{min(ram, 1024)}M", "-jar", "server.jar", "nogui"]
        return cmd, str(sdir)

    def server_start(self):
        name = self._selected_server()
        if not name:
            error(self, "Select a server first.")
            return
        if self._server_process is not None:
            error(self, "A server is already running -- stop it first.")
            return
        ram = self.srv_ram.value()

        def task():
            return self._prepare_server_cmd(name, ram, None)

        def done(result):
            cmd, cwd = result
            self.srv_console.clear()
            proc = QProcess(self)
            proc.setWorkingDirectory(cwd)
            proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
            proc.readyReadStandardOutput.connect(
                lambda: self.srv_console.appendPlainText(
                    bytes(proc.readAllStandardOutput()).decode("utf-8", errors="replace").rstrip("\n")
                )
            )
            proc.finished.connect(self._on_server_finished)
            proc.start(cmd[0], cmd[1:])
            self._server_process = proc
            self._server_process_name = name
            self.srv_start_btn.setEnabled(False)
            self.srv_stop_btn.setEnabled(True)

        self.run_task(task, on_done=done, busy_widgets=[self.srv_start_btn])

    def _on_server_finished(self, *_):
        self._server_process = None
        self._server_process_name = None
        self.srv_start_btn.setEnabled(True)
        self.srv_stop_btn.setEnabled(False)
        self.srv_console.appendPlainText("\n[server process exited]")

    def server_stop(self):
        if self._server_process is None:
            return
        self._server_process.write(b"stop\n")

    def server_send_command(self):
        if self._server_process is None:
            error(self, "The server isn't running.")
            return
        cmd = self.srv_cmd_input.text().strip()
        if not cmd:
            return
        self._server_process.write((cmd + "\n").encode("utf-8"))
        self.srv_cmd_input.clear()

    # -- server mods ---------------------------------------------------------

    def refresh_server_mods(self):
        name = self._selected_server()
        self.srv_mods_list.clear()
        if not name:
            return
        d = lc.server_mods_dir(name)
        if d.exists():
            for p in sorted(d.glob("*.jar")):
                self.srv_mods_list.addItem(p.name)

    def server_mods_browse(self):
        name = self._selected_server()
        if not name:
            error(self, "Select a server first.")
            return
        cfg = lc.load_server_config(name) or {}
        self._browse_install(
            "mod", cfg.get("mc_version"), cfg.get("loader", "vanilla"),
            lc.server_mods_dir(name), "mod",
        )
        self.refresh_server_mods()

    def server_mods_add_url(self):
        name = self._selected_server()
        url = self.srv_mods_url.text().strip()
        if not name or not url:
            error(self, "Select a server and enter a URL.")
            return
        ns = SN(name=name, url=url)

        def task():
            lc.cmd_server_mods_add(ns)

        self.run_task(task, on_done=lambda _: self.refresh_server_mods())

    def server_mods_update(self):
        name = self._selected_server()
        if not name:
            error(self, "Select a server first.")
            return
        ns = SN(name=name)

        def task():
            lc.cmd_server_mods_update(ns)

        self.run_task(task, on_done=lambda _: self.refresh_server_mods())

    def server_mods_remove(self):
        name = self._selected_server()
        item = self.srv_mods_list.currentItem()
        if not name or not item:
            error(self, "Select a server and a mod first.")
            return
        filename = item.text()
        if not confirm(self, f"Delete '{filename}'?"):
            return
        ns = SN(name=name, filename=filename, yes=True)

        def task():
            lc.cmd_server_mods_remove(ns)

        self.run_task(task, on_done=lambda _: self.refresh_server_mods())

    # -- server backups -------------------------------------------------------

    def refresh_server_backups(self):
        name = self._selected_server()
        self.srv_backup_list.clear()
        if not name:
            return
        d = lc.server_backups_dir(name)
        if d.exists():
            for p in sorted(d.glob("*.zip")):
                size_mb = p.stat().st_size / (1024 * 1024)
                self.srv_backup_list.addItem(f"{p.name}  ({size_mb:.1f} MB)")

    def _selected_server_backup(self):
        item = self.srv_backup_list.currentItem()
        if not item:
            return None
        return item.text().split("  (")[0]

    def server_backup_create(self):
        name = self._selected_server()
        if not name:
            error(self, "Select a server first.")
            return
        ns = SN(name=name, full=self.srv_backup_full.isChecked())

        def task():
            lc.cmd_server_backup_create(ns)

        self.run_task(task, on_done=lambda _: self.refresh_server_backups())

    def server_backup_restore(self):
        name = self._selected_server()
        filename = self._selected_server_backup()
        if not name or not filename:
            error(self, "Select a server and a backup first.")
            return
        if not confirm(self, f"Restore '{filename}' into server '{name}'?"):
            return
        ns = SN(name=name, backup=filename, yes=True)

        def task():
            lc.cmd_server_backup_restore(ns)

        self.run_task(task, on_done=lambda _: info(self, "Restored."))

    def server_backup_delete(self):
        name = self._selected_server()
        filename = self._selected_server_backup()
        if not name or not filename:
            error(self, "Select a server and a backup first.")
            return
        if not confirm(self, f"Delete backup '{filename}'?"):
            return
        ns = SN(name=name, backup=filename, yes=True)

        def task():
            lc.cmd_server_backup_delete(ns)

        self.run_task(task, on_done=lambda _: self.refresh_server_backups())

    def server_view_logs(self, crash):
        name = self._selected_server()
        if not name:
            error(self, "Select a server first.")
            return
        ns = SN(name=name, crash=crash, tail=200)

        def task():
            lc.cmd_server_logs(ns)

        self.run_task(task, on_done=lambda _: None)

    # -- shutdown --------------------------------------------------------------

    def closeEvent(self, event):
        if self._server_process is not None:
            if not confirm(self, "A server is still running. Stop it and exit?"):
                event.ignore()
                return
            self._server_process.write(b"stop\n")
            self._server_process.waitForFinished(5000)
        sys.stdout = sys.__stdout__
        sys.stderr = sys.__stderr__
        event.accept()


def main():
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
