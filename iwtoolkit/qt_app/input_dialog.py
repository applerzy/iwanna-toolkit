"""Practice shortcuts and game input bindings for the trainer."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QLabel,
    QMessageBox, QPushButton, QScrollArea, QTabWidget, QVBoxLayout, QWidget,
)

from ..cheats import DEFAULT_PAUSE_KEY, INPUT_KEYS, InputSettings, ShortcutConflict
from ..hotkeys import DEFAULT_KEYS, KEY_NAMES, SHIFT, key_name
from .i18n import tr


def action_label(name):
    return tr("input." + {"rapid": "rapid_toggle", "shoot": "rapid_hold"}.get(name, name))


def virtual_key(event):
    # Native VK preserves the physical number row and brackets with Shift held.
    if event.nativeVirtualKey():
        return event.nativeVirtualKey()
    key = event.key()
    if Qt.Key.Key_F1 <= key <= Qt.Key.Key_F12:
        return 112 + key - Qt.Key.Key_F1
    if 48 <= key <= 57 or 65 <= key <= 90:
        return key
    return {
        Qt.Key.Key_Return: 13, Qt.Key.Key_Enter: 13, Qt.Key.Key_Space: 32,
        Qt.Key.Key_PageUp: 33, Qt.Key.Key_PageDown: 34, Qt.Key.Key_End: 35,
        Qt.Key.Key_Home: 36, Qt.Key.Key_Left: 37, Qt.Key.Key_Up: 38,
        Qt.Key.Key_Right: 39, Qt.Key.Key_Down: 40, Qt.Key.Key_Insert: 45,
        Qt.Key.Key_Delete: 46, Qt.Key.Key_BracketLeft: 219, Qt.Key.Key_BracketRight: 221,
    }.get(key)


class ShortcutButton(QPushButton):
    changed = Signal()
    invalid = Signal()

    def __init__(self, name, code, default):
        super().__init__(key_name(code))
        self.code = code
        self.allow_shift = name != "pause"
        self.setAccessibleName(action_label(name))
        self.setAutoDefault(False)
        self.setCheckable(True)
        self.setFixedSize(119, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tr("input.default_key", key=key_name(default)))
        self.setStyleSheet("""
            QPushButton { font-weight: 600; padding: 0 4px; min-height: 20px; }
            QPushButton:checked { background: #c53549; color: white; border-color: #a52d40; }
            QPushButton[conflict="true"]:!checked { background: #fce8e8; color: #ae2036; border-color: #ce7280; }
        """)
        self.toggled.connect(self._show_binding)

    def _show_binding(self, recording):
        if recording:
            self.setFocus()
        self.setText(tr("input.wait") if recording else key_name(self.code))

    def set_code(self, code):
        self.code = code
        self.setChecked(False)
        self.setText(key_name(code))
        self.changed.emit()

    def focusOutEvent(self, event):
        self.setChecked(False)
        super().focusOutEvent(event)

    def keyPressEvent(self, event):
        if not self.isChecked():
            super().keyPressEvent(event)
            return
        if event.isAutoRepeat() or event.key() == Qt.Key.Key_Shift:
            return
        if event.key() == Qt.Key.Key_Escape:
            self.setChecked(False)
            return
        if event.key() == Qt.Key.Key_Backspace:
            self.set_code(0)
            return
        code = virtual_key(event)
        modifiers = event.modifiers()
        shift = Qt.KeyboardModifier.ShiftModifier
        if code not in KEY_NAMES or modifiers not in (Qt.KeyboardModifier.NoModifier, shift) or (
                modifiers == shift and not self.allow_shift):
            self.invalid.emit()
            return
        self.set_code(code | (SHIFT if modifiers == shift else 0))


class InputDialog(QDialog):
    def __init__(self, current: InputSettings, parent=None, *, pause_key=DEFAULT_PAUSE_KEY):
        super().__init__(parent)
        self.settings = current
        self.pause_key = pause_key
        self.setWindowTitle(tr("input.title"))
        self.resize(646, min(614, self.screen().availableGeometry().height() - 80))
        self.setMinimumWidth(556)
        outer = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet("""
            QTabWidget::pane { border:1px solid #e4ddd2; border-radius:6px; background:#fbf9f5; }
            QTabBar::tab { padding:7px 18px; color:#756d65; border-bottom:2px solid transparent; }
            QTabBar::tab:selected { color:#b5283d; font-weight:600; border-color:#c53549; }
            QScrollArea, QWidget#keyPage { background:#fbf9f5; border:none; }
        """)
        outer.addWidget(self.tabs, 1)
        self.shortcuts = {}
        self._shortcut_page(self._page("input.tools"), current, pause_key)
        self._controls_page(self._page("input.game"), current)
        self.status = QLabel(tr("input.apply"))
        self.status.setWordWrap(True)
        outer.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
                                   | QDialogButtonBox.StandardButton.RestoreDefaults)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("common.save"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("common.cancel"))
        reset = buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults)
        reset.setText(tr("common.restore_defaults"))
        reset.clicked.connect(self.reset)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

    def _page(self, title):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget(objectName="keyPage")
        scroll.setWidget(content)
        self.tabs.addTab(scroll, tr(title))
        layout = QVBoxLayout(content)
        layout.setContentsMargins(14, 10, 14, 12)
        return layout

    def _shortcut_page(self, page, current, pause_key):
        hint = QLabel(tr("input.keys_help"))
        hint.setWordWrap(True)
        page.addWidget(hint)
        columns = QHBoxLayout()
        columns.setSpacing(24)
        page.addLayout(columns, 1)
        sections = (
            (("state", ("pause", "save", "load", "reroll", "slot_menu")),
             ("practice", ("god", "shield", "jump", "rapid", "reveal", "teleport", "hits", "reset_hits"))),
            (("movement", ("slower", "faster", "normal_speed", "normal_speed_alt", "previous_room",
                           "next_room", "home", "rewind", "forward")),
             ("hud", ("hud", "timer", "reset_timer"))),
        )
        for column in sections:
            grid = QGridLayout()
            grid.setColumnStretch(0, 1)
            grid.setVerticalSpacing(5)
            columns.addLayout(grid, 1)
            row = 0
            for group, actions in column:
                heading = QLabel(tr("input.section_" + group))
                heading.setStyleSheet("font-weight:bold; color:#b5283d; padding-top:5px;")
                grid.addWidget(heading, row, 0, 1, 2)
                row += 1
                for name in actions:
                    label = QLabel(action_label(name))
                    if name == "pause":
                        button = ShortcutButton(name, pause_key, DEFAULT_PAUSE_KEY)
                    else:
                        button = ShortcutButton(name, current.hotkey(name), DEFAULT_KEYS[name])
                    if name == "slot_menu":
                        label.setToolTip(tr("input.legacy"))
                    button.changed.connect(self._check_shortcuts)
                    button.invalid.connect(lambda: self._status(tr("input.unsupported")))
                    button.toggled.connect(lambda on: None if on else self._check_shortcuts())
                    self.shortcuts[name] = button
                    grid.addWidget(label, row, 0)
                    grid.addWidget(button, row, 1)
                    row += 1
            grid.setRowStretch(row, 1)

    def _controls_page(self, outer, current):
        hint = QLabel(tr("input.hint"))
        hint.setWordWrap(True)
        outer.addWidget(hint)
        grid = QGridLayout()
        grid.addWidget(QLabel(tr("input.game_key")), 0, 0)
        grid.addWidget(QLabel(tr("input.new_key")), 0, 1)
        self.aliases = []
        defaults = (37, 39, 38, 40, 16, 90)
        targets = {target for _, target in current.aliases}
        rows = (*current.aliases, *((0, target) for target in defaults if target not in targets))
        for row, (source, target) in enumerate(rows[:max(6, len(current.aliases))], 1):
            game_key, new_key = self.key_box(target), self.key_box(source, optional=True)
            self.aliases.append((game_key, new_key))
            grid.addWidget(game_key, row, 0)
            grid.addWidget(new_key, row, 1)
        outer.addLayout(grid)
        self.nudge = QCheckBox(tr("input.enable_nudge"))
        self.nudge.setChecked(current.nudge)
        outer.addWidget(self.nudge)
        nudges = QHBoxLayout()
        self.left = self.key_box(current.nudge_left)
        self.right = self.key_box(current.nudge_right)
        for label, box in ((tr("input.nudge_left"), self.left), (tr("input.nudge_right"), self.right)):
            nudges.addWidget(QLabel(label))
            nudges.addWidget(box)
        outer.addLayout(nudges)
        jc_row = QHBoxLayout()
        self.jc = QCheckBox(tr("input.enable_jc"))
        self.jc.setChecked(current.jump_cancel)
        self.jc_key = self.key_box(current.jump_cancel_key)
        jc_row.addWidget(self.jc)
        jc_row.addWidget(self.jc_key)
        outer.addLayout(jc_row)
        bh_row = QHBoxLayout()
        self.bh = QCheckBox(tr("input.enable_bh"))
        self.bh.setChecked(current.bunny_hop)
        self.bh_key = self.key_box(current.bunny_hop_key)
        bh_row.addWidget(self.bh)
        bh_row.addWidget(self.bh_key)
        outer.addLayout(bh_row)
        jc_hint = QLabel(tr("input.jc_hint"))
        jc_hint.setWordWrap(True)
        outer.addWidget(jc_hint)
        self.shoot_key = self.key_box(current.shoot_key, keys={0: tr("input.follow_game"), **INPUT_KEYS})
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("input.rapid_hold")))
        row.addWidget(self.shoot_key, 1)
        outer.addLayout(row)
        outer.addStretch()

    @staticmethod
    def key_box(selected, optional=False, keys=INPUT_KEYS):
        box = QComboBox()
        if optional:
            box.addItem("—", 0)
        for key, label in sorted(keys.items()):
            box.addItem(label, key)
        box.setCurrentIndex(box.findData(selected))
        return box

    def reset(self):
        for (original, new_key), target in zip(self.aliases, (37, 39, 38, 40, 16, 90)):
            original.setCurrentIndex(original.findData(target))
        for _, new_key in self.aliases:
            new_key.setCurrentIndex(new_key.findData(0))
        defaults = InputSettings()
        for box, value in ((self.left, defaults.nudge_left), (self.right, defaults.nudge_right),
                           (self.jc_key, defaults.jump_cancel_key), (self.bh_key, defaults.bunny_hop_key),
                           (self.shoot_key, defaults.shoot_key)):
            box.setCurrentIndex(box.findData(value))
        for name, button in self.shortcuts.items():
            button.set_code(DEFAULT_PAUSE_KEY if name == "pause" else defaults.hotkey(name))
        self.nudge.setChecked(False)
        self.jc.setChecked(False)
        self.bh.setChecked(False)

    def _status(self, message=""):
        self.status.setStyleSheet("color:#b5283d" if message else "")
        self.status.setText(message or tr("input.apply"))

    @staticmethod
    def _conflict_text(error):
        return tr("input.duplicate", key=key_name(error.key), first=action_label(error.first),
                  second=action_label(error.second))

    def _shortcuts(self):
        return dict(rapid_toggle_key=self.shortcuts["rapid"].code,
                    overrides=tuple((name, self.shortcuts[name].code) for name in DEFAULT_KEYS if name != "rapid"))

    def _check_shortcuts(self):
        conflicts = ()
        try:
            shortcuts = InputSettings(**self._shortcuts())
            if conflict := shortcuts.conflict(self.shortcuts["pause"].code):
                raise ShortcutConflict(*conflict)
            self._status()
        except ShortcutConflict as error:
            conflicts = error.first, error.second
            self._status(self._conflict_text(error))
        for name, button in self.shortcuts.items():
            if bool(button.property("conflict")) != (name in conflicts):
                button.setProperty("conflict", name in conflicts)
                button.style().unpolish(button)
                button.style().polish(button)

    def accept(self):
        try:
            settings = InputSettings(
                aliases=tuple((new.currentData(), game.currentData()) for game, new in self.aliases
                              if new.currentData()),
                nudge=self.nudge.isChecked(), nudge_left=self.left.currentData(), nudge_right=self.right.currentData(),
                jump_cancel=self.jc.isChecked(), jump_cancel_key=self.jc_key.currentData(),
                bunny_hop=self.bh.isChecked(), bunny_hop_key=self.bh_key.currentData(),
                shoot_key=self.shoot_key.currentData(), **self._shortcuts(),
            )
            pause = self.shortcuts["pause"].code
            if conflict := settings.conflict(pause):
                raise ShortcutConflict(*conflict)
        except ShortcutConflict as exc:
            QMessageBox.warning(self, tr("input.conflict_title"), self._conflict_text(exc))
            return
        except ValueError as exc:
            QMessageBox.warning(self, tr("input.conflict_title"), str(exc))
            return
        self.settings = settings
        self.pause_key = pause
        super().accept()
