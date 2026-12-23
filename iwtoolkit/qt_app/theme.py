"""Warm ivory paper-and-ink theme (1C), smooth toggle switches, and GML syntax highlighter."""

import re
from PySide6.QtCore import Qt, QRectF, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import QAbstractButton, QLabel, QSizePolicy


RETRO_PIXEL_QSS = """
* {
    font-family: "Microsoft YaHei UI", "Segoe UI Variable", "Segoe UI", sans-serif;
    font-size: 13px;
    color: #23201e;
    outline: 0;
}

QMainWindow, QDialog, QWidget#root {
    background-color: #f1ede6;
}

QWidget#titlebar {
    background-color: #f1ede6;
    border-bottom: none;
}

QWidget#sideRail {
    background-color: #f1ede6;
}

QWidget#mainCanvas {
    background-color: #fbf9f5;
    border-top: 1px solid #e4ddd2;
    border-left: 1px solid #e4ddd2;
    border-top-left-radius: 10px;
}

QWidget#practicePage, QWidget#settingsPage {
    background-color: transparent;
}

QLabel#tbTitle {
    font-size: 13px;
    font-weight: 600;
    color: #23201e;
}

QLabel#tbSub {
    font-size: 11px;
    color: #8c847a;
}

QLabel#verBadge {
    font-family: Consolas, "Cascadia Mono", monospace;
    font-size: 10.5px;
    color: #8c847a;
    background-color: transparent;
    border: none;
    padding: 0px 2px;
}

QPushButton#sideNavBtn {
    background-color: transparent;
    color: #5e574f;
    font-size: 13px;
    font-weight: 500;
    text-align: left;
    padding: 7px 11px;
    min-height: 22px;
    border: none;
    border-radius: 7px;
}
QPushButton#sideNavBtn:hover:enabled {
    background-color: #e8e2d8;
    color: #23201e;
}
QPushButton#sideNavBtn:checked {
    background-color: #e4ddd1;
    color: #1f1c1a;
    font-weight: 600;
}
QPushButton#sideNavBtn:disabled {
    color: #b5ada2;
    background-color: transparent;
}

QPushButton#winBtn, QPushButton#winCloseBtn {
    background-color: transparent;
    color: #70685f;
    border: none;
    border-radius: 5px;
    min-width: 28px;
    max-width: 28px;
    min-height: 24px;
    max-height: 24px;
    padding: 0px;
    font-size: 13px;
    font-weight: 500;
}
QPushButton#winBtn:hover {
    background-color: #e4ddd2;
    color: #23201e;
}
QPushButton#winCloseBtn:hover {
    background-color: #c53549;
    color: #ffffff;
}

QFrame#hairline, QFrame#verticalDivider {
    background-color: #e6dfd4;
    border: none;
}

QFrame#hairline {
    max-height: 1px;
    min-height: 1px;
}

QFrame#liveBar {
    background-color: #f3efe8;
    border: 1px solid #e6dfd4;
    border-radius: 7px;
}

QFrame#bevelBox, QFrame#slotBox, QFrame#cheatRow, QFrame#toolbarBox {
    background-color: #ffffff;
    border: 1px solid #e6dfd4;
    border-radius: 7px;
}

QFrame#slotBox {
    background-color: #f6f2eb;
    border: 1px solid #e4ddd2;
}

QFrame#cheatRow:hover {
    background-color: #fcfaf6;
    border-color: #dcd3c6;
}
QFrame#cheatRow[active="true"] {
    background-color: #ffffff;
    border-left: 3px solid #388e55;
}
QFrame#cheatRow[godActive="true"] {
    background-color: #fff9fa;
    border-left: 3px solid #c53549;
}
QFrame#cheatRow[quickSlot="true"] {
    background-color: #fdf2f4;
    border: 1px solid #d97a87;
    border-left: 3px solid #c53549;
}

QFrame#statusBox {
    background-color: #f1ede6;
    border-top: 1px solid #e4ddd2;
}

QPushButton {
    background-color: #f1ede6;
    color: #2f2a26;
    font-weight: 500;
    padding: 5px 11px;
    min-height: 20px;
    border: 1px solid #ddd5c9;
    border-radius: 6px;
}
QPushButton:hover:enabled {
    background-color: #e9e3d9;
    border-color: #cfc6b8;
    color: #1c1917;
}
QPushButton:pressed:enabled {
    background-color: #e0d8cc;
}
QPushButton:disabled {
    background-color: #f5f2ec;
    color: #b3aba0;
    border-color: #eae4da;
}

QPushButton#tbToolBtn {
    background-color: #f1ede6;
    color: #3d3732;
    font-size: 12px;
    font-weight: 500;
    padding: 3px 10px;
    min-height: 20px;
    border: 1px solid #ddd5c9;
    border-radius: 6px;
}
QPushButton#tbToolBtn:hover:enabled {
    background-color: #e8e2d8;
    color: #1c1917;
}

QPushButton#btnLaunch {
    background-color: #c53549;
    color: #fffcf9;
    font-size: 13px;
    font-weight: 600;
    padding: 6px 15px;
    min-height: 24px;
    border: 1px solid #b32c3f;
    border-radius: 6px;
}
QPushButton#btnLaunch:hover:enabled {
    background-color: #b42c3f;
    border-color: #9e2435;
}
QPushButton#btnLaunch:pressed:enabled {
    background-color: #9c2334;
}
QPushButton#btnLaunch:disabled {
    background-color: #ece6dc;
    color: #9e958b;
    border-color: #dfd7cb;
}

QPushButton#btnInspector {
    background-color: #f1ede6;
    color: #2f2a26;
    font-size: 12.5px;
    font-weight: 500;
    padding: 5px 12px;
    min-height: 22px;
    border: 1px solid #ddd5c9;
    border-radius: 6px;
}
QPushButton#btnInspector:hover:enabled {
    background-color: #e8e2d8;
    border-color: #ccc2b3;
    color: #1c1917;
}
QPushButton#btnInspector:disabled {
    background-color: #f5f2ec;
    color: #b3aba0;
    border-color: #eae4da;
}

QPushButton#tpSeg, QPushButton#layerBtn {
    background-color: #f3efe8;
    color: #6b635b;
    font-size: 11.5px;
    font-weight: 500;
    padding: 3px 9px;
    min-height: 18px;
    border: 1px solid #e0d8cc;
    border-radius: 5px;
}
QPushButton#tpSeg:hover:enabled:!checked, QPushButton#layerBtn:hover:enabled:!checked {
    background-color: #eae4da;
    color: #23201e;
}
QPushButton#tpSeg:checked, QPushButton#layerBtn:checked {
    background-color: #faecef;
    color: #b5283d;
    border: 1px solid #df9da7;
    font-weight: 600;
}
QPushButton#layerBtn[kind="hidden"]:checked {
    background-color: #f3ecfa;
    color: #7742a8;
    border-color: #c9ade3;
}
QPushButton#layerBtn[kind="hazard"]:checked {
    background-color: #faecef;
    color: #b5283d;
    border-color: #df9da7;
}

QPushButton#quietMiniBtn {
    background-color: #fbf9f5;
    color: #4f4842;
    font-size: 11.5px;
    font-weight: 500;
    padding: 2px 7px;
    min-height: 18px;
    border: 1px solid #e2dbd0;
    border-radius: 5px;
}
QPushButton#quietMiniBtn:hover:enabled {
    background-color: #ffffff;
    border-color: #cfc6b8;
    color: #1f1c1a;
}
QPushButton#quietMiniBtn:disabled {
    background-color: #f5f2ec;
    color: #bcb4a9;
    border-color: #eae4da;
}

QLineEdit, QComboBox, QSpinBox {
    background-color: #f3efe8;
    color: #23201e;
    padding: 4px 8px;
    min-height: 20px;
    border: 1px solid #ded6ca;
    border-radius: 5px;
    selection-background-color: #c53549;
    selection-color: #ffffff;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    background-color: #ffffff;
    border: 1px solid #c53549;
}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {
    background-color: #f6f3ed;
    color: #afa79c;
    border-color: #ebe5dc;
}
QComboBox::drop-down {
    width: 20px;
    background-color: transparent;
    border: none;
}
QComboBox::down-arrow {
    width: 0px;
    height: 0px;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid #7c7369;
}
QComboBox::down-arrow:hover {
    border-top-color: #23201e;
}
QComboBox QAbstractItemView {
    background-color: #fbf9f5;
    color: #23201e;
    border: 1px solid #d5cdc0;
    border-radius: 6px;
    selection-background-color: #faecef;
    selection-color: #b5283d;
    padding: 2px;
}

QCheckBox {
    spacing: 6px;
    color: #544d46;
    font-size: 12px;
}
QCheckBox:disabled {
    color: #b3aba0;
}
QCheckBox::indicator {
    width: 14px;
    height: 14px;
    background-color: #fbf9f5;
    border: 1px solid #bdb4a7;
    border-radius: 3px;
}
QCheckBox::indicator:hover:enabled {
    border-color: #8f867b;
}
QCheckBox::indicator:checked {
    background-color: #c53549;
    border: 1px solid #b02b3d;
}
QCheckBox::indicator:disabled {
    background-color: #f3efe8;
    border-color: #ded7cc;
}

QTreeWidget, QListWidget {
    background-color: #fbf9f5;
    color: #23201e;
    border: 1px solid #e4ddd2;
    border-radius: 6px;
    alternate-background-color: #f6f2eb;
    show-decoration-selected: 1;
}
QTreeWidget::item, QListWidget::item {
    padding: 4px 6px;
    border-radius: 4px;
}
QTreeWidget::item:hover, QListWidget::item:hover {
    background-color: #efeae1;
}
QTreeWidget::item:selected, QListWidget::item:selected {
    background-color: #faecef;
    color: #a82336;
}

QPlainTextEdit {
    background-color: #fbf9f5;
    color: #23201e;
    font-family: Consolas, "Cascadia Mono", monospace;
    font-size: 12.5px;
    border: 1px solid #e4ddd2;
    border-radius: 6px;
    selection-background-color: #f5d2d8;
    selection-color: #23201e;
}

QSplitter::handle {
    background-color: #e8e2d8;
    width: 4px;
    height: 4px;
}
QSplitter::handle:hover {
    background-color: #c53549;
}

QScrollBar:vertical {
    background: transparent;
    width: 9px;
    margin: 2px 1px;
}
QScrollBar::handle:vertical {
    background: #d5cdc0;
    min-height: 28px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover { background: #bab0a1; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }

QScrollBar:horizontal {
    background: transparent;
    height: 9px;
    margin: 1px 2px;
}
QScrollBar::handle:horizontal {
    background: #d5cdc0;
    min-width: 28px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal:hover { background: #bab0a1; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; }

QLabel#engineBadge {
    font-family: Consolas, "Cascadia Mono", monospace;
    font-size: 11px;
    font-weight: 600;
    padding: 1px 7px;
    background-color: #f1ede6;
    color: #5e574f;
    border: 1px solid #dfd8cc;
    border-radius: 4px;
}
QLabel#engineBadge[warn="true"] {
    background-color: #faf2e4;
    color: #a36012;
    border: 1px solid #e4c796;
}

QProgressBar#pixelProgress {
    background-color: #ece6dc;
    border: none;
    border-radius: 2px;
    min-height: 4px;
    max-height: 4px;
    text-align: center;
    color: transparent;
}
QProgressBar#pixelProgress::chunk {
    background-color: #c53549;
    border-radius: 2px;
}

QMessageBox {
    background-color: #fbf9f5;
}
QMessageBox QLabel {
    color: #23201e;
}
"""


class PixelKeycap(QLabel):
    """Quiet subtle shortcut hint label (kept class name for backward compatibility)."""

    def __init__(self, text: str, tone: str = "neutral", parent=None):
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet(
            "background:transparent; color:#948b81; font-family:Consolas,monospace;"
            "font-size:11px; font-weight:500; padding:0px 3px;"
        )


class PixelSwitch(QAbstractButton):
    """Clean pill toggle switch matching the warm ivory paper-and-ink theme."""

    toggledState = Signal(bool)

    def __init__(self, checked: bool = False, crimson: bool = False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self._crimson = crimson
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(38, 20)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.toggled.connect(self.toggledState.emit)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        on = self.isChecked()
        enabled = self.isEnabled()
        r = h / 2.0

        track_rect = QRectF(0.75, 0.75, w - 1.5, h - 1.5)
        if not enabled:
            fill = QColor("#eae4da") if not on else QColor("#dfc2c7")
            border = QColor("#ddd6ca") if not on else QColor("#d4b4ba")
            knob = QColor("#c8c0b4") if not on else QColor("#faf7f5")
        elif on:
            fill = QColor("#c53549")
            border = QColor("#b32c3f")
            knob = QColor("#ffffff")
        else:
            fill = QColor("#fbf9f5")
            border = QColor("#aba296")
            knob = QColor("#7a7268")

        p.setPen(QPen(border, 1.25))
        p.setBrush(fill)
        p.drawRoundedRect(track_rect, r - 0.75, r - 0.75)

        d = h - 6.0
        kx = (w - d - 3.0) if on else 3.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(knob)
        p.drawEllipse(QRectF(kx, 3.0, d, d))


class GmlHighlighter(QSyntaxHighlighter):
    """High-contrast light-paper GML syntax highlighter for the code viewer."""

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
             fmt("#b52840", bold=True)),
            (re.compile(r"\b(?:x|y|xprevious|yprevious|hspeed|vspeed|speed|direction|gravity|friction|sprite_index|image_index|image_speed|image_xscale|image_yscale|image_angle|image_alpha|visible|solid|depth|room|room_speed|room_width|room_height|mouse_x|mouse_y|vk_\w+)\b"),
             fmt("#5d45b0")),
            (re.compile(r"\b[a-zA-Z_]\w*(?=\s*\()"), fmt("#1e766e")),
            (re.compile(r"\b(?:0x[0-9a-fA-F]+|\d+(?:\.\d+)?)\b"), fmt("#ad6310")),
            (re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''), fmt("#266294")),
            (re.compile(r"//[^\n]*"), fmt("#8f877c", italic=True)),
        ]

    def highlightBlock(self, text: str):
        for pattern, char_fmt in self._rules:
            for m in pattern.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), char_fmt)
