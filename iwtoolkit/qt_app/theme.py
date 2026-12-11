"""Aseprite-inspired retro pixel-tool theme, custom pixel widgets and GML highlighter."""

import re
from PySide6.QtCore import Qt, QRect, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import QAbstractButton, QLabel, QSizePolicy


RETRO_PIXEL_QSS = """
* {
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
    color: #e6e8f2;
    outline: 0;
}

QMainWindow, QDialog, QWidget#root {
    background-color: #1f202a;
}

QWidget#titlebar {
    background-color: #16171f;
    border-bottom: 1px solid #0e0f14;
}

QLabel#verBadge {
    font-family: Consolas, monospace;
    font-size: 10px;
    font-weight: bold;
    color: #6df2e6;
    background-color: #193136;
    border: 1px solid #2d666b;
    padding: 1px 5px;
}

QPushButton#tbToolBtn {
    background-color: #252735;
    color: #dfe4f5;
    font-size: 11.5px;
    font-weight: bold;
    min-height: 18px;
    max-height: 24px;
    padding: 1px 7px;
    border-top: 1px solid #3c3f52;
    border-left: 1px solid #3c3f52;
    border-right: 1px solid #111218;
    border-bottom: 2px solid #111218;
}
QPushButton#tbToolBtn:hover:enabled {
    background-color: #32364a;
    border-top-color: #5b6180;
    border-left-color: #5b6180;
    color: #ffffff;
}
QPushButton#tbToolBtn:pressed:enabled {
    background-color: #1c1d28;
    padding-top: 2px;
    padding-bottom: 0px;
}

QWidget#navStrip {
    background-color: #13141c;
    border-bottom: 2px solid #0b0c12;
}

QPushButton#navTab {
    background-color: #1b1d28;
    color: #8f97b5;
    font-size: 12px;
    font-weight: bold;
    min-height: 24px;
    max-height: 28px;
    padding: 2px 10px;
    border-top: 2px solid #262938;
    border-left: 1px solid #262938;
    border-right: 1px solid #0d0e14;
    border-bottom: 2px solid #0d0e14;
}
QPushButton#navTab:hover:!checked {
    background-color: #252838;
    color: #d6dcf0;
}
QPushButton#navTab:checked {
    background-color: #282a37;
    color: #ffffff;
    border-top: 2px solid #e63956;
    border-left: 1px solid #42465c;
    border-right: 1px solid #11121a;
    border-bottom: 2px solid #282a37;
}
QPushButton#navTab[accent="cyan"]:checked {
    border-top: 2px solid #4be3d6;
    color: #6df2e6;
}

QLabel#tbTitle {
    font-family: Consolas, "Cascadia Mono", monospace;
    font-size: 13px;
    font-weight: bold;
    color: #ffffff;
    letter-spacing: 1px;
}

QLabel#tbSub {
    font-size: 11px;
    color: #888ea8;
}

QFrame#bevelBox, QFrame#slotBox, QFrame#cheatRow, QFrame#toolbarBox, QFrame#statusBox {
    background-color: #282a37;
    border-top: 2px solid #3c3f52;
    border-left: 2px solid #3c3f52;
    border-right: 2px solid #14151c;
    border-bottom: 2px solid #14151c;
}

QFrame#slotBox {
    background-color: #181922;
    border-top: 2px solid #0f1017;
    border-left: 2px solid #0f1017;
    border-right: 2px solid #35384a;
    border-bottom: 2px solid #35384a;
}

QFrame#cheatRow {
    background-color: #262835;
}
QFrame#cheatRow:hover {
    background-color: #2d3040;
}
QFrame#cheatRow[active="true"] {
    background-color: #292d3d;
    border-left: 4px solid #4be3d6;
}
QFrame#cheatRow[godActive="true"] {
    background-color: #35232d;
    border-left: 4px solid #e63956;
}
QFrame#cheatRow[quickSlot="true"] {
    background-color: #421d28;
    border-top: 2px solid #e63956;
    border-left: 4px solid #ff4d6d;
    border-right: 2px solid #9c2038;
    border-bottom: 2px solid #9c2038;
}
QFrame#cheatRow[quickSlot="true"]:hover {
    background-color: #4d2230;
}

QFrame#statusBox {
    background-color: #15161e;
    border-top: 2px solid #0d0e14;
    border-left: 0px;
    border-right: 0px;
    border-bottom: 0px;
}

QPushButton {
    background-color: #333647;
    color: #edf0fa;
    font-weight: bold;
    padding: 5px 10px;
    min-height: 22px;
    border-top: 2px solid #4c5069;
    border-left: 2px solid #4c5069;
    border-right: 2px solid #171821;
    border-bottom: 3px solid #12131a;
}
QPushButton:hover:enabled {
    background-color: #3e4257;
    border-top: 2px solid #5e6380;
    border-left: 2px solid #5e6380;
}
QPushButton:pressed:enabled {
    background-color: #282a38;
    border-top: 2px solid #15161e;
    border-left: 2px solid #15161e;
    border-right: 2px solid #454961;
    border-bottom: 2px solid #454961;
    padding-top: 6px;
    padding-bottom: 4px;
}
QPushButton:disabled {
    background-color: #242632;
    color: #636880;
    border-color: #1c1d26;
}

QPushButton#winBtn, QPushButton#winCloseBtn {
    background-color: #252735;
    border-top: 1px solid #3c3f52;
    border-left: 1px solid #3c3f52;
    border-right: 1px solid #111218;
    border-bottom: 2px solid #111218;
    min-width: 26px;
    max-width: 26px;
    min-height: 22px;
    max-height: 22px;
    padding: 0px;
    font-family: Consolas, monospace;
    font-size: 12px;
}
QPushButton#winCloseBtn:hover {
    background-color: #e63956;
    border-top-color: #ff7a92;
    border-left-color: #ff7a92;
    color: #ffffff;
}

QPushButton#btnLaunch {
    background-color: #d92b4b;
    color: #ffffff;
    font-size: 14px;
    font-weight: bold;
    min-height: 36px;
    border-top: 2px solid #ff6b86;
    border-left: 2px solid #ff6b86;
    border-right: 2px solid #7d1226;
    border-bottom: 4px solid #630c1d;
}
QPushButton#btnLaunch:hover:enabled {
    background-color: #ed3658;
    border-top-color: #ff8ea2;
    border-left-color: #ff8ea2;
}
QPushButton#btnLaunch:pressed:enabled {
    background-color: #b81f3b;
    border-top: 2px solid #630c1d;
    border-left: 2px solid #630c1d;
    border-right: 2px solid #ff6b86;
    border-bottom: 2px solid #ff6b86;
}
QPushButton#btnLaunch:disabled {
    background-color: #38222a;
    color: #7d636d;
    border-top: 2px solid #472d36;
    border-left: 2px solid #472d36;
    border-right: 2px solid #1d1216;
    border-bottom: 3px solid #170e11;
}

QPushButton#btnInspector {
    background-color: #1d3c40;
    color: #6df2e6;
    font-size: 13px;
    font-weight: bold;
    min-height: 30px;
    border-top: 2px solid #397a7e;
    border-left: 2px solid #397a7e;
    border-right: 2px solid #0e2022;
    border-bottom: 3px solid #0b181a;
}
QPushButton#btnInspector:hover:enabled {
    background-color: #254f54;
    color: #ffffff;
    border-top-color: #4be3d6;
    border-left-color: #4be3d6;
}
QPushButton#btnInspector:disabled {
    background-color: #1d282b;
    color: #5b7175;
    border-top: 2px solid #2a393d;
    border-left: 2px solid #2a393d;
    border-right: 2px solid #12191b;
    border-bottom: 3px solid #0e1416;
}

QPushButton#tpSeg, QPushButton#layerBtn {
    background-color: #1c1d27;
    color: #8f96b3;
    font-size: 12px;
    padding: 3px 8px;
    min-height: 20px;
    border: 2px solid #12131a;
}
QPushButton#tpSeg:checked, QPushButton#layerBtn:checked {
    background-color: #1f4547;
    color: #6df2e6;
    border-top: 2px solid #4be3d6;
    border-left: 2px solid #4be3d6;
    border-right: 2px solid #0f2426;
    border-bottom: 2px solid #0f2426;
}
QPushButton#layerBtn[kind="hidden"]:checked {
    background-color: #3d2147;
    color: #f3b5ff;
    border-top-color: #d977f2;
    border-left-color: #d977f2;
}
QPushButton#layerBtn[kind="hazard"]:checked {
    background-color: #471d29;
    color: #ff8fa3;
    border-top-color: #e63956;
    border-left-color: #e63956;
}

QLineEdit, QComboBox {
    background-color: #14151d;
    color: #edf0fa;
    padding: 4px 7px;
    min-height: 22px;
    border-top: 2px solid #0c0d12;
    border-left: 2px solid #0c0d12;
    border-right: 2px solid #3a3d52;
    border-bottom: 2px solid #3a3d52;
    selection-background-color: #e63956;
}
QLineEdit:focus, QComboBox:focus {
    border: 2px solid #4be3d6;
}
QComboBox::drop-down {
    width: 20px;
    background-color: #2b2e3d;
    border-left: 1px solid #12131a;
}
QComboBox::down-arrow {
    width: 0px;
    height: 0px;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid #9da6c4;
}
QComboBox::down-arrow:hover {
    border-top-color: #6df2e6;
}
QComboBox QAbstractItemView {
    background-color: #1b1c26;
    border: 2px solid #4be3d6;
    selection-background-color: #e63956;
    selection-color: #ffffff;
}

QCheckBox {
    spacing: 6px;
    color: #c5cbe0;
    font-size: 12px;
}
QCheckBox::indicator {
    width: 14px;
    height: 14px;
    background-color: #14151d;
    border-top: 2px solid #0b0c12;
    border-left: 2px solid #0b0c12;
    border-right: 2px solid #3c3f54;
    border-bottom: 2px solid #3c3f54;
}
QCheckBox::indicator:checked {
    background-color: #4be3d6;
    border: 2px solid #165e59;
}

QTreeWidget, QListWidget {
    background-color: #161720;
    border-top: 2px solid #0d0e14;
    border-left: 2px solid #0d0e14;
    border-right: 2px solid #36394c;
    border-bottom: 2px solid #36394c;
    alternate-background-color: #1a1b26;
    show-decoration-selected: 1;
}
QTreeWidget::item, QListWidget::item {
    padding: 3px 4px;
}
QTreeWidget::item:hover, QListWidget::item:hover {
    background-color: #262938;
}
QTreeWidget::item:selected, QListWidget::item:selected {
    background-color: #47202d;
    color: #ffffff;
    border-left: 3px solid #e63956;
}

QPlainTextEdit {
    background-color: #12131b;
    color: #dde3f5;
    font-family: Consolas, "Cascadia Mono", monospace;
    font-size: 12.5px;
    border-top: 2px solid #0a0b10;
    border-left: 2px solid #0a0b10;
    border-right: 2px solid #35384a;
    border-bottom: 2px solid #35384a;
    selection-background-color: #e63956;
}

QSplitter::handle {
    background-color: #14151d;
    width: 5px;
    height: 5px;
}
QSplitter::handle:hover {
    background-color: #4be3d6;
}

QScrollBar:vertical {
    background: #14151d;
    width: 12px;
    border-left: 1px solid #0c0d12;
}
QScrollBar::handle:vertical {
    background: #383b4f;
    min-height: 24px;
    border-top: 1px solid #525673;
    border-bottom: 2px solid #1a1b26;
}
QScrollBar::handle:vertical:hover { background: #4c506b; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }

QScrollBar:horizontal {
    background: #14151d;
    height: 12px;
    border-top: 1px solid #0c0d12;
}
QScrollBar::handle:horizontal {
    background: #383b4f;
    min-width: 24px;
    border-left: 1px solid #525673;
    border-right: 2px solid #1a1b26;
}
QScrollBar::handle:horizontal:hover { background: #4c506b; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; }

QLabel#engineBadge {
    font-family: Consolas, monospace;
    font-size: 11px;
    font-weight: bold;
    padding: 2px 7px;
    background-color: #1b3d40;
    color: #5ef2e6;
    border: 2px solid #32878a;
}
QLabel#engineBadge[warn="true"] {
    background-color: #453118;
    color: #f6c14a;
    border: 2px solid #a87424;
}

QProgressBar#pixelProgress {
    background-color: #11121a;
    border-top: 2px solid #090a0f;
    border-left: 2px solid #090a0f;
    border-right: 2px solid #35384a;
    border-bottom: 2px solid #35384a;
    min-height: 10px;
    max-height: 10px;
    text-align: center;
    color: transparent;
}
QProgressBar#pixelProgress::chunk {
    background-color: #4be3d6;
    width: 10px;
    margin: 1px;
}
"""


class PixelKeycap(QLabel):
    """Crisp 3D mechanical retro pixel keycap label."""

    def __init__(self, text: str, tone: str = "neutral", parent=None):
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedSize(50, 26)
        palettes = {
            "crimson": ("#4a1a28", "#ff8da1", "#782b41", "#240a12"),
            "cyan": ("#173a3d", "#6df2e6", "#2e6e73", "#0c2022"),
            "neutral": ("#333647", "#e6e8f2", "#50546e", "#161720"),
        }
        bg, fg, hi, lo = palettes.get(tone, palettes["neutral"])
        self.setStyleSheet(
            f"background:{bg}; color:{fg}; font-family:Consolas,monospace; font-size:11px; font-weight:bold;"
            f"border-top:2px solid {hi}; border-left:2px solid {hi};"
            f"border-right:2px solid {lo}; border-bottom:3px solid {lo};"
        )


class PixelSwitch(QAbstractButton):
    """Sharp rectangular retro pixel toggle switch (Aseprite / arcade hardware feel)."""

    toggledState = Signal(bool)

    def __init__(self, checked: bool = False, crimson: bool = False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self._crimson = crimson
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(54, 24)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.toggled.connect(self.toggledState.emit)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        w, h = self.width(), self.height()
        on = self.isChecked()
        enabled = self.isEnabled()

        # Recessed pixel track
        if not enabled:
            track = QColor("#1b1c24")
        elif on:
            track = QColor("#4d1726" if self._crimson else "#163d3f")
        else:
            track = QColor("#15161f")

        p.fillRect(0, 0, w, h, track)
        # Inner pixel bevel
        p.setPen(QPen(QColor("#0a0b10"), 2))
        p.drawLine(0, 0, w - 1, 0)
        p.drawLine(0, 0, 0, h - 1)
        p.setPen(QPen(QColor("#3c3f54"), 2))
        p.drawLine(0, h - 1, w - 1, h - 1)
        p.drawLine(w - 1, 0, w - 1, h - 1)

        # Tiny status label inside track
        font = QFont("Consolas", 8, QFont.Weight.Bold)
        p.setFont(font)
        if on:
            p.setPen(QColor("#ff8da1" if self._crimson else "#6df2e6"))
            p.drawText(QRect(4, 0, 28, h), Qt.AlignmentFlag.AlignCenter, "ON")
        else:
            p.setPen(QColor("#69708c"))
            p.drawText(QRect(22, 0, 28, h), Qt.AlignmentFlag.AlignCenter, "OFF")

        # Hard pixel thumb block
        tx = w - 20 if on else 4
        if not enabled:
            body, hi, lo = QColor("#3a3d4d"), QColor("#4b4f63"), QColor("#20212b")
        elif on:
            if self._crimson:
                body, hi, lo = QColor("#e63956"), QColor("#ff879c"), QColor("#7d1226")
            else:
                body, hi, lo = QColor("#4be3d6"), QColor("#9cfaf2"), QColor("#1d736e")
        else:
            body, hi, lo = QColor("#535770"), QColor("#727796"), QColor("#252736")

        p.fillRect(tx, 4, 16, h - 8, body)
        p.setPen(QPen(hi, 2))
        p.drawLine(tx, 4, tx + 15, 4)
        p.drawLine(tx, 4, tx, h - 5)
        p.setPen(QPen(lo, 2))
        p.drawLine(tx, h - 5, tx + 15, h - 5)
        p.drawLine(tx + 15, 4, tx + 15, h - 5)


class GmlHighlighter(QSyntaxHighlighter):
    """Crisp high-contrast GML syntax highlighter for the native code viewer."""

    def __init__(self, document):
        super().__init__(document)

        def fmt(color: str, bold: bool = False, italic: bool = False) -> QTextCharFormat:
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            if bold:
                f.setFontWeight(QFont.Weight.Bold)
            if italic:
                f.setFontItalic(True)
            return f

        self._rules = [
            (re.compile(r"\b(?:if|else|for|while|do|until|repeat|switch|case|default|break|continue|exit|return|var|globalvar|with|and|or|xor|not|div|mod|true|false|noone|all|self|other|global)\b"),
             fmt("#ff5c7c", bold=True)),
            (re.compile(r"\b(?:x|y|xprevious|yprevious|hspeed|vspeed|speed|direction|gravity|friction|sprite_index|image_index|image_speed|image_xscale|image_yscale|image_angle|image_alpha|visible|solid|depth|room|room_speed|room_width|room_height|mouse_x|mouse_y|vk_\w+)\b"),
             fmt("#c0a3ff")),
            (re.compile(r"\b[a-zA-Z_]\w*(?=\s*\()"), fmt("#4be3d6")),
            (re.compile(r"\b(?:0x[0-9a-fA-F]+|\d+(?:\.\d+)?)\b"), fmt("#f6c14a")),
            (re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''), fmt("#82d4ff")),
            (re.compile(r"//[^\n]*"), fmt("#6f7796", italic=True)),
        ]

    def highlightBlock(self, text: str):
        for pattern, char_fmt in self._rules:
            for m in pattern.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), char_fmt)
