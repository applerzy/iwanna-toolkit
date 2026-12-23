"""Visual 50-slot Save Manager Window (with live screenshot / room-map previews)."""

from datetime import datetime
import os
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QListWidget,
    QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from ..models import replace_file
from .i18n import tr
from .pixel_art import pixel_icon, pixel_pixmap
from .window_capture import capture_game_screenshot


def _parse_slot_file(txt_path: Path) -> dict | None:
    if not txt_path.is_file():
        return None
    try:
        lines = txt_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    if not lines:
        return None
    name = lines[0].strip() or "---"
    room = -1
    x = y = grav = 0
    tl = -1
    ctl = -1
    try:
        if len(lines) >= 4:
            room = int(round(float(lines[1].strip())))
            x = int(round(float(lines[2].strip())))
            y = int(round(float(lines[3].strip())))
        if len(lines) >= 6:
            grav = int(round(float(lines[4].strip())))
            parts = lines[5].strip().split()
            if parts:
                tl = int(round(float(parts[0])))
            if len(parts) >= 2:
                ctl = int(round(float(parts[1])))
    except (ValueError, OverflowError):
        pass
    try:
        mtime = datetime.fromtimestamp(txt_path.stat().st_mtime).strftime("%m-%d %H:%M")
    except OSError:
        mtime = ""
    return {
        "name": name,
        "room": room,
        "x": x,
        "y": y,
        "grav": grav,
        "tl": tl,
        "ctl": ctl,
        "mtime": mtime,
    }


def _render_room_fallback(entry, room_idx: int, px: int, py: int, w: int = 160, h: int = 120) -> QPixmap | None:
    if entry is None or room_idx < 0:
        return None
    try:
        rdata = entry.room(room_idx)
    except Exception:
        return None
    rw = max(1, int(rdata.get("width", 800)))
    rh = max(1, int(rdata.get("height", 600)))
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(QColor(rdata.get("bg_color") or "#10121a"))
    painter = QPainter(img)
    sx = w / rw
    sy = h / rh
    for inst in rdata.get("instances", ()):
        ix = int(inst.get("x", 0) * sx)
        iy = int(inst.get("y", 0) * sy)
        iw = max(2, int((inst.get("sprite_w") or 32) * sx))
        ih = max(2, int((inst.get("sprite_h") or 32) * sy))
        tags = set(inst.get("tags") or ())
        if "killer" in tags or "spike" in tags:
            col = QColor("#e84057")
        elif "save" in tags:
            col = QColor("#40d8c8")
        elif "warp" in tags:
            col = QColor("#a078ff")
        elif "block" in tags:
            col = QColor("#6d7799")
        else:
            col = QColor("#3d445c")
        painter.fillRect(ix, iy, iw, ih, col)
    # Draw player marker
    mx = max(3, min(w - 4, int(px * sx)))
    my = max(3, min(h - 4, int(py * sy)))
    painter.setPen(QPen(QColor("#ffffff"), 2))
    painter.setBrush(QColor("#ff3355"))
    painter.drawEllipse(mx - 4, my - 4, 8, 8)
    painter.end()
    return QPixmap.fromImage(img)


class _ClickableThumb(QLabel):
    clicked = Signal()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


class SaveSlotCard(QFrame):
    """Visual save slot card displaying live screenshot/map preview and actions."""

    selectRequested = Signal(int)
    saveRequested = Signal(int, bool, str)  # (slot, has_existing, current_name)
    launchRequested = Signal(int, dict)
    renameRequested = Signal(int, str)
    deleteRequested = Signal(int)
    previewRequested = Signal(int, str, QPixmap)
    recaptureRequested = Signal(int)

    def __init__(self, slot: int, data: dict | None, preview: QPixmap | None, room_name: str,
                 has_live_game: bool = False, parent=None, *, full_state: bool = False,
                 is_quick_slot: bool = False):
        super().__init__(parent)
        self.setObjectName("cheatRow")
        self.setFixedHeight(130)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tr("saves.card_tip"))
        self._slot = slot
        self._data = data
        self._preview = preview
        self._is_quick_slot = False

        if data is not None:
            self.setProperty("active", True)

        hl = QHBoxLayout(self)
        hl.setContentsMargins(8, 8, 9, 8)
        hl.setSpacing(10)

        # Left: 148x111 Visual Screenshot / Map Preview (click preview to zoom; empty thumb selects slot)
        has_preview = preview is not None and not preview.isNull()
        thumb = _ClickableThumb() if has_preview else QLabel()
        thumb.setFixedSize(148, 111)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        thumb.setStyleSheet(
            "background:#f3efe8; border:1px solid #e0d8cc; border-radius:4px; color:#9c9389; "
            "font-family:Consolas,monospace; font-size:11px;"
        )
        if has_preview:
            scaled = preview.scaled(
                146, 109,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            thumb.setPixmap(scaled)
            thumb.setCursor(Qt.CursorShape.PointingHandCursor)
            thumb.setToolTip(tr("saves.thumb_zoom_tip"))
            title_txt = data["name"] if data else f"#{slot:02d}"
            thumb.clicked.connect(lambda: self.previewRequested.emit(self._slot, title_txt, self._preview))
        elif data is not None:
            thumb.setText(tr("saves.thumb_no_shot"))
        else:
            thumb.setText(tr("saves.thumb_empty", slot=slot))
        hl.addWidget(thumb)

        # Right: Metadata + Action Buttons
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(6)
        self._badge = QLabel(f"#{slot:02d}")
        self._badge.setFixedWidth(34)
        self._badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._quick_tag = QLabel(tr("saves.quick_label"))
        self._quick_tag.setStyleSheet(
            "background:#c53549; color:#ffffff; border:1px solid #b02b3d; border-radius:4px; "
            "font-family:Consolas,monospace; font-size:10px; font-weight:bold; padding:1px 5px;"
        )
        self._quick_tag.setToolTip(tr("saves.quick_tag_tip"))
        if data is not None:
            title = QPushButton(f"{data['name']}  ✎")
            title.setFlat(True)
            title.setCursor(Qt.CursorShape.PointingHandCursor)
            title.setToolTip(tr("saves.rename_tip"))
            title.setMinimumWidth(0)
            title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            title.setStyleSheet(
                "QPushButton { text-align:left; font-weight:bold; font-size:13px; color:#23201e;"
                " background:transparent; border:none; padding:0; min-height:18px; }"
                "QPushButton:hover { color:#c53549; }"
            )
            title.clicked.connect(lambda: self.renameRequested.emit(self._slot, self._data["name"]))
        else:
            title = QLabel(tr("saves.empty_title"))
            title.setMinimumWidth(0)
            title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            title.setStyleSheet("font-size:12px; color:#8c847a;")
        top.addWidget(self._badge)
        top.addWidget(self._quick_tag)
        top.addWidget(title, 1)
        if data and data.get("mtime"):
            tm = QLabel(data["mtime"])
            tm.setStyleSheet("font-family:Consolas,monospace; font-size:10.5px; color:#968d83;")
            top.addWidget(tm)
        right.addLayout(top)

        if data is not None:
            rm_txt = room_name or (f"Room #{data['room']}" if data["room"] >= 0 else tr("saves.unknown_room"))
            extra = f" · TL:{data['tl']}" if data.get("tl", -1) >= 0 else ""
            if data.get("grav", 0) == -1:
                extra += tr("saves.rev_grav")
            self._sub = QLabel(rm_txt if full_state else f"{rm_txt}\n({data['x']}, {data['y']}){extra}")
            self._sub.setMinimumWidth(0)
            self._sub.setWordWrap(True)
            self._sub.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            self._sub.setStyleSheet("font-family:Consolas,monospace; font-size:11px; color:#6d655d;")
            right.addWidget(self._sub)
        else:
            self._sub = QLabel()
            self._sub.setMinimumWidth(0)
            self._sub.setWordWrap(True)
            self._sub.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            right.addWidget(self._sub)

        right.addStretch(1)

        btns = QHBoxLayout()
        btns.setSpacing(5)
        btn_save = QPushButton(tr("saves.btn_save"))
        btn_save.setFixedHeight(26)
        btn_save.setMinimumWidth(0)
        btn_save.setStyleSheet("font-size:11.5px; min-height:22px; padding:2px 6px;")
        btn_save.setEnabled(has_live_game)
        btn_save.setToolTip(
            (tr("saves.btn_save_tip_overwrite") if data is not None else tr("saves.btn_save_tip_new"))
            if has_live_game else tr("saves.btn_save_tip_idle")
        )
        btn_save.clicked.connect(
            lambda: self.saveRequested.emit(self._slot, self._data is not None, self._data["name"] if self._data else "")
        )

        btn_go = QPushButton(tr("saves.btn_load"), objectName="btnLaunch")
        btn_go.setFixedHeight(26)
        btn_go.setMinimumWidth(0)
        btn_go.setStyleSheet("font-size:11.5px; min-height:22px; padding:2px 6px;")
        btn_go.setEnabled(bool(data and (full_state or data.get("room", -1) >= 0)))
        btn_go.setToolTip(tr("saves.btn_load_tip_live") if has_live_game else tr("saves.btn_load_tip_cold"))
        btn_go.clicked.connect(lambda: self.launchRequested.emit(self._slot, self._data))

        btn_del = QPushButton(tr("common.delete"))
        btn_del.setFixedHeight(26)
        btn_del.setMinimumWidth(0)
        btn_del.setStyleSheet("font-size:11.5px; min-height:22px; padding:2px 6px;")
        btn_del.setEnabled(data is not None)
        btn_del.clicked.connect(lambda: self.deleteRequested.emit(self._slot))

        btns.addWidget(btn_save, 1)
        btns.addWidget(btn_go, 2)
        btns.addWidget(btn_del, 1)
        right.addLayout(btns)

        hl.addLayout(right, 1)
        self.set_quick_slot(is_quick_slot)

    def set_quick_slot(self, selected: bool):
        selected = bool(selected)
        self._is_quick_slot = selected
        self.setProperty("quickSlot", selected)
        self.style().unpolish(self)
        self.style().polish(self)
        self._quick_tag.setVisible(selected)
        if selected:
            self._badge.setStyleSheet(
                "background:#c53549; color:#ffffff; border:1px solid #b02b3d; border-radius:4px; "
                "font-family:Consolas,monospace; font-size:11px; font-weight:bold; padding:1px 2px;"
            )
        elif self._data is not None:
            self._badge.setStyleSheet(
                "background:#faecef; color:#b5283d; border:1px solid #e2b0b8; border-radius:4px; "
                "font-family:Consolas,monospace; font-size:11px; font-weight:bold; padding:1px 2px;"
            )
        else:
            self._badge.setStyleSheet(
                "background:#f3efe8; color:#8c847a; border:1px solid #dfd8cc; border-radius:4px; "
                "font-family:Consolas,monospace; font-size:11px; padding:1px 2px;"
            )
        if self._data is None:
            if selected:
                self._sub.setText(tr("saves.empty_sub_quick"))
                self._sub.setStyleSheet("font-size:11px; color:#b5283d;")
            else:
                self._sub.setText(tr("saves.empty_sub_idle"))
                self._sub.setStyleSheet("font-size:11px; color:#9c9389;")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.selectRequested.emit(self._slot)
            event.accept()
            return
        super().mousePressEvent(event)


class BossPhaseDialog(QDialog):
    """Focused Boss / Endurance timeline phase jumper."""

    phaseChosen = Signal(int, int, int)  # (room, frame, timeline)

    def __init__(self, entry, timelines: list[dict], has_live_game: bool, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("boss.title"))
        self.setWindowIcon(pixel_icon("cherry", 2))
        self.resize(620, 440)
        self._entry = entry
        self._timelines = timelines
        self._cur_room = -1
        self._steps: list[int] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        tip = QLabel(tr("boss.tip_live") if has_live_game else tr("boss.tip_cold"))
        tip.setWordWrap(True)
        tip.setStyleSheet("font-size:12px; color:#5e574f;")
        lay.addWidget(tip)

        mid = QHBoxLayout()
        mid.setSpacing(8)
        self.lst_tl = QListWidget()
        self.lst_tl.setFixedWidth(210)
        for tl in timelines:
            n = len(tl.get("moments", ()))
            self.lst_tl.addItem(QListWidgetItem(tr("boss.frames_count", name=tl["name"], n=n)))
        self.lst_tl.currentRowChanged.connect(self._on_tl_selected)

        self.lst_mom = QListWidget()
        self.lst_mom.itemDoubleClicked.connect(lambda _item: self._emit_selected())

        mid.addWidget(self.lst_tl)
        mid.addWidget(self.lst_mom, 1)
        lay.addLayout(mid, 1)

        foot = QHBoxLayout()
        self.lbl_room = QLabel(tr("boss.linked_room", name="—"))
        self.lbl_room.setStyleSheet("font-family:Consolas,monospace; font-size:11.5px; color:#b5283d;")
        btn_go = QPushButton(tr("boss.go_live") if has_live_game else tr("boss.go_cold"), objectName="btnLaunch")
        btn_go.setFixedHeight(28)
        btn_go.setStyleSheet("font-size:12px; min-height:22px; padding:2px 12px;")
        btn_go.clicked.connect(self._emit_selected)
        btn_close = QPushButton(tr("common.close"))
        btn_close.setFixedHeight(28)
        btn_close.clicked.connect(self.reject)
        foot.addWidget(self.lbl_room, 1)
        foot.addWidget(btn_go)
        foot.addWidget(btn_close)
        lay.addLayout(foot)

        if timelines:
            self.lst_tl.setCurrentRow(0)

    def _find_room(self, tl: dict) -> tuple[int, str]:
        from ..heuristics import timeline_room
        room = timeline_room(self._entry.project, tl)
        if room is not None:
            return room.index, room.name
        return -1, tr("boss.unlinked_room")

    def _on_tl_selected(self, row: int):
        self.lst_mom.clear()
        self._steps.clear()
        if not (0 <= row < len(self._timelines)):
            return
        tl = self._timelines[row]
        self._cur_room, rm_name = self._find_room(tl)
        self.lbl_room.setText(tr("boss.linked_room", name=rm_name))
        for m in tl.get("moments", ()):
            step = int(m["step"])
            sec = step / 50.0
            mm, ss = int(sec // 60), sec % 60
            snippet = " ".join((m.get("code") or "").split())[:52]
            self.lst_mom.addItem(QListWidgetItem(f"Frame {step:<5d} ({mm}:{ss:04.1f})   {snippet}"))
            self._steps.append(step)
        if self._steps:
            self.lst_mom.setCurrentRow(0)

    def _emit_selected(self):
        row = self.lst_mom.currentRow()
        if 0 <= row < len(self._steps) and self._cur_room >= 0:
            timeline = self._timelines[self.lst_tl.currentRow()]
            self.phaseChosen.emit(self._cur_room, self._steps[row], timeline["index"])
            self.accept()


class SavesWindow(QMainWindow):
    """Standalone Visual 50-Slot Save Manager Window."""

    activeSlotChanged = Signal(int, str)
    saveSlotRequested = Signal(int, str)
    playSlotRequested = Signal(int, str)
    playPhaseRequested = Signal(int, int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("saves.win_title"))
        self.setWindowIcon(pixel_icon("floppy", 2))
        self.resize(960, 680)
        self.setMinimumSize(880, 540)

        self._entry = None
        self._game_key: str = ""
        self._live_pid: int | None = None
        self._meta = None
        self._sl_dir: Path | None = None
        self._page = 0
        self._only_used = False
        self._active_slot = 1
        self._cards: dict[int, SaveSlotCard] = {}
        self._room_names: dict[int, str] = {}
        self._last_sig = None

        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(8)

        # Top Toolbar
        bar = QFrame(objectName="toolbarBox")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(10, 7, 10, 7)
        bl.setSpacing(8)

        ico = QLabel()
        ico.setPixmap(pixel_pixmap("floppy", 2))
        bl.addWidget(ico)

        self.lbl_title = QLabel(tr("saves.header"))
        self.lbl_title.setStyleSheet("font-weight:bold; font-size:13.5px; color:#23201e;")
        bl.addWidget(self.lbl_title)

        self.lbl_count = QLabel("0 / 50", objectName="engineBadge")
        bl.addWidget(self.lbl_count)

        self.btn_quick_slot = QPushButton(tr("saves.quick_label") + ": #01")
        self.btn_quick_slot.setFixedHeight(26)
        self.btn_quick_slot.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_quick_slot.setToolTip(tr("saves.quick_tip"))
        self.btn_quick_slot.setStyleSheet(
            "QPushButton { background:#faecef; color:#b5283d; border:1px solid #df9da7; border-radius:5px; "
            "font-family:Consolas,monospace; font-size:11.5px; font-weight:bold; padding:1px 8px; min-height:20px; }"
            "QPushButton:hover { background:#f5dce1; border-color:#c53549; }"
        )
        self.btn_quick_slot.clicked.connect(self._jump_to_active_slot)
        bl.addWidget(self.btn_quick_slot)

        bl.addStretch(1)

        self._page_btns: list[QPushButton] = []
        for p in range(5):
            b = QPushButton(f"{p * 10 + 1}-{p * 10 + 10}", objectName="tpSeg")
            b.setCheckable(True)
            b.setChecked(p == 0)
            b.setFixedHeight(26)
            b.clicked.connect(lambda _=False, pg=p: self._set_page(pg))
            self._page_btns.append(b)
            bl.addWidget(b)

        self.btn_only = QPushButton(tr("saves.only_used"), objectName="tpSeg")
        self.btn_only.setCheckable(True)
        self.btn_only.setFixedHeight(26)
        self.btn_only.toggled.connect(self._toggle_only_used)
        bl.addWidget(self.btn_only)

        self.btn_boss = QPushButton(tr("saves.boss_btn"), objectName="btnInspector")
        self.btn_boss.setFixedHeight(26)
        self.btn_boss.setToolTip(tr("saves.boss_tip"))
        self.btn_boss.setVisible(False)
        self.btn_boss.clicked.connect(self._open_boss_phases)
        bl.addWidget(self.btn_boss)

        self.btn_ref = QPushButton(tr("common.refresh"))
        self.btn_ref.setFixedHeight(26)
        self.btn_ref.clicked.connect(lambda: self.refresh(force=True))
        bl.addWidget(self.btn_ref)

        self.btn_dir = QPushButton(tr("common.open_dir"))
        self.btn_dir.setFixedHeight(26)
        self.btn_dir.clicked.connect(self._open_dir)
        bl.addWidget(self.btn_dir)

        outer.addWidget(bar)

        # Scrollable Card Grid
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(2, 2, 4, 2)
        self.grid.setSpacing(8)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1)
        self.scroll.setWidget(self.grid_host)
        outer.addWidget(self.scroll, 1)

        # Footer Status
        foot = QFrame(objectName="statusBox")
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(10, 5, 10, 5)
        self.lbl_status = QLabel(tr("saves.footer_default"))
        self.lbl_status.setStyleSheet("font-size:11.5px; color:#857c72;")
        fl.addWidget(self.lbl_status, 1)
        outer.addWidget(foot)

        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._auto_poll)
        self._full_state = False

    def set_live_pid(self, pid: int | None):
        live_pid = pid if (pid and pid > 0) else None
        if self._live_pid != live_pid:
            self._live_pid = live_pid
            self._update_status_text()
            self.refresh(force=True)

    def set_active_slot(self, slot: int):
        slot = max(1, min(50, int(slot)))
        self._active_slot = slot
        self.btn_quick_slot.setText(tr("saves.quick_label") + f": #{slot:02d}")
        for card_slot, card in self._cards.items():
            card.set_quick_slot(card_slot == slot)

    def _jump_to_active_slot(self):
        self._set_page((self._active_slot - 1) // 10)

    def _on_select_slot(self, slot: int):
        self.set_active_slot(slot)
        self.activeSlotChanged.emit(slot, self._game_key)

    def _update_status_text(self):
        if not self._sl_dir:
            self.lbl_status.setText(tr("saves.footer_default"))
            return
        tip = tr("saves.footer_tip")
        if self._full_state:
            self.lbl_status.setText(tr("saves.footer_full", tip=tip, path=self._sl_dir))
        elif self._live_pid:
            self.lbl_status.setText(tr("saves.footer_live", tip=tip, pid=self._live_pid, path=self._sl_dir))
        else:
            self.lbl_status.setText(tr("saves.footer_idle", tip=tip, path=self._sl_dir))

    def retranslate_ui(self):
        self.setWindowTitle(tr("saves.win_title"))
        self.btn_quick_slot.setToolTip(tr("saves.quick_tip"))
        self.set_active_slot(self._active_slot)
        self.btn_only.setText(tr("saves.only_used"))
        self.btn_boss.setText(tr("saves.boss_btn"))
        self.btn_boss.setToolTip(tr("saves.boss_tip"))
        self.btn_ref.setText(tr("common.refresh"))
        self.btn_dir.setText(tr("common.open_dir"))
        if self._sl_dir:
            game_name = self._meta["name"] if self._meta else self._sl_dir.parent.name
            self.lbl_title.setText(tr("saves.header_game", name=game_name))
        else:
            self.lbl_title.setText(tr("saves.header"))
        self._update_status_text()
        self.refresh(force=True)

    def load_game(self, entry, sl_dir: Path, live_pid: int | None = None, *, full_state=False,
                  active_slot: int | None = None):
        self._full_state = full_state
        self._entry = entry
        self._game_key = str(entry.source.path.resolve()) if entry is not None else ""
        self._live_pid = live_pid if (live_pid and live_pid > 0) else None
        self._meta = entry.metadata() if entry else None
        self._sl_dir = sl_dir
        if active_slot is not None:
            self._active_slot = max(1, min(50, int(active_slot)))
        self.btn_quick_slot.setText(tr("saves.quick_label") + f": #{self._active_slot:02d}")
        self._room_names = {
            r["index"]: r["name"] for r in (self._meta.get("rooms", []) if self._meta else [])
        }
        game_name = self._meta["name"] if self._meta else sl_dir.parent.name
        self.lbl_title.setText(tr("saves.header_game", name=game_name))
        timelines = [tl for tl in (self._meta.get("timelines", []) if self._meta else []) if tl.get("moments")]
        self.btn_boss.setVisible(bool(timelines))
        self._update_status_text()
        self._last_sig = None
        self.refresh(force=True)
        if not self._timer.isActive():
            self._timer.start()

    def _set_page(self, page: int):
        self._page = page
        self._only_used = False
        self.btn_only.blockSignals(True)
        self.btn_only.setChecked(False)
        self.btn_only.blockSignals(False)
        for i, b in enumerate(self._page_btns):
            b.setChecked(i == page)
        self.refresh(force=True)

    def _toggle_only_used(self, checked: bool):
        self._only_used = checked
        for i, b in enumerate(self._page_btns):
            b.setChecked((not checked) and i == self._page)
        self.refresh(force=True)

    def _dir_signature(self):
        if not self._sl_dir or not self._sl_dir.is_dir():
            return ()
        items = []
        try:
            for p in sorted(self._sl_dir.iterdir()):
                st = p.stat()
                items.append((p.name, st.st_size, st.st_mtime_ns))
        except OSError:
            pass
        return tuple(items)

    def _auto_poll(self):
        if not self.isVisible():
            return
        sig = self._dir_signature()
        if sig != self._last_sig:
            self.refresh(force=True)

    def refresh(self, force: bool = False):
        sig = self._dir_signature()
        if not force and sig == self._last_sig:
            return
        self._last_sig = sig

        # Clear grid
        self._cards.clear()
        while self.grid.count():
            item = self.grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        all_slots: dict[int, dict] = {}
        if self._sl_dir and self._sl_dir.is_dir():
            for slot in range(1, 51):
                stem = self._sl_dir / f"s{slot}"
                if self._full_state and not stem.with_suffix(".bin").is_file():
                    continue
                parsed = _parse_slot_file(stem.with_suffix(".txt"))
                if parsed is None and self._full_state:
                    parsed = {"name": tr("saves.slot_default_name", slot=slot), "room": -1, "x": 0, "y": 0}
                if parsed is not None:
                    all_slots[slot] = parsed
        self.lbl_count.setText(f"{len(all_slots)} / 50")

        if self._only_used:
            slots_to_show = sorted(all_slots.keys())
        else:
            start = self._page * 10 + 1
            slots_to_show = list(range(start, start + 10))

        if not slots_to_show:
            empty = QLabel(tr("saves.empty_list"))
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("color:#8c847a; font-size:13px; padding:48px;")
            self.grid.addWidget(empty, 0, 0, 1, 2)
            return

        for idx, slot in enumerate(slots_to_show):
            data = all_slots.get(slot)
            preview = None
            if data is not None and self._sl_dir:
                png_path = self._sl_dir / f"s{slot}.png"
                if png_path.is_file():
                    try:
                        pm = QPixmap()
                        if pm.loadFromData(png_path.read_bytes()):
                            preview = pm
                    except OSError:
                        pass
                if preview is None and data.get("room", -1) >= 0:
                    preview = _render_room_fallback(self._entry, data["room"], data["x"], data["y"], w=148, h=111)
            rm_name = self._room_names.get(data["room"], "") if data else ""
            card = SaveSlotCard(
                slot, data, preview, rm_name,
                has_live_game=bool(self._live_pid), parent=self.grid_host, full_state=self._full_state,
                is_quick_slot=(slot == self._active_slot),
            )
            card.selectRequested.connect(self._on_select_slot)
            card.saveRequested.connect(self._on_save_slot)
            card.launchRequested.connect(self._on_launch_slot)
            card.renameRequested.connect(self._on_rename_slot)
            card.deleteRequested.connect(self._on_delete_slot)
            card.previewRequested.connect(self._on_preview_slot)
            card.recaptureRequested.connect(self._on_recapture_slot)
            self._cards[slot] = card
            self.grid.addWidget(card, idx // 2, idx % 2)
        self.grid.setRowStretch((len(slots_to_show) + 1) // 2, 1)

    def _on_preview_slot(self, slot: int, title: str, pixmap: QPixmap):
        if pixmap is None or pixmap.isNull():
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("saves.preview_title", slot=slot, title=title))
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(10, 10, 10, 10)
        lbl = QLabel()
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        scaled = pixmap.scaled(
            800, 600,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        lbl.setPixmap(scaled)
        lay.addWidget(lbl)
        dlg.resize(max(420, scaled.width() + 24), max(320, scaled.height() + 24))
        dlg.exec()

    def _on_recapture_slot(self, slot: int):
        if not self._live_pid or not self._sl_dir:
            return
        if capture_game_screenshot(self._live_pid, self._sl_dir / f"s{slot}.png"):
            self.refresh(force=True)

    def _open_boss_phases(self):
        if not self._entry or not self._meta:
            return
        timelines = [tl for tl in self._meta.get("timelines", []) if tl.get("moments")]
        if not timelines:
            return
        dlg = BossPhaseDialog(self._entry, timelines, bool(self._live_pid), self)
        dlg.phaseChosen.connect(self.playPhaseRequested.emit)
        dlg.exec()

    def _on_save_slot(self, slot: int, has_existing: bool, current_name: str):
        if not self._live_pid:
            return
        if has_existing:
            label = f"「{current_name}」" if current_name else ""
            dlg = QMessageBox(
                QMessageBox.Icon.Question,
                tr("saves.overwrite_title"),
                tr("saves.overwrite_body", slot=slot, label=label),
                parent=self,
            )
            btn_ok = dlg.addButton(tr("saves.overwrite_btn"), QMessageBox.ButtonRole.AcceptRole)
            btn_cancel = dlg.addButton(tr("common.cancel"), QMessageBox.ButtonRole.RejectRole)
            dlg.setDefaultButton(btn_cancel)
            dlg.exec()
            if dlg.clickedButton() is not btn_ok:
                return
        self.saveSlotRequested.emit(slot, self._game_key)

    def _on_launch_slot(self, slot: int, data: dict):
        if not data or (not self._full_state and data.get("room", -1) < 0):
            return
        self.playSlotRequested.emit(slot, self._game_key)

    def _on_rename_slot(self, slot: int, current_name: str):
        if not self._sl_dir:
            return
        txt = self._sl_dir / f"s{slot}.txt"
        if not txt.is_file() and not self._full_state:
            return
        new_name, ok = QInputDialog.getText(
            self, tr("saves.rename_title"), tr("saves.rename_prompt", slot=slot), text=current_name
        )
        new_name = new_name.replace("\n", " ").replace("\r", " ").strip()
        if not ok or not new_name:
            return
        try:
            lines = txt.read_text(encoding="utf-8", errors="replace").splitlines() if txt.is_file() else []
            if lines:
                lines[0] = new_name
            else:
                lines = [new_name]
            replace_file(txt, ("\n".join(lines) + "\n").encode("utf-8"))
            self.refresh(force=True)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("saves.rename_fail"), str(exc))

    def _on_delete_slot(self, slot: int):
        if not self._sl_dir:
            return
        parsed = _parse_slot_file(self._sl_dir / f"s{slot}.txt")
        label = f"「{parsed['name']}」" if parsed and parsed.get("name") else ""
        dlg = QMessageBox(
            QMessageBox.Icon.Question,
            tr("saves.delete_title"),
            tr("saves.delete_body", slot=slot, label=label),
            parent=self,
        )
        btn_del = dlg.addButton(tr("common.delete"), QMessageBox.ButtonRole.DestructiveRole)
        btn_cancel = dlg.addButton(tr("common.cancel"), QMessageBox.ButtonRole.RejectRole)
        dlg.setDefaultButton(btn_cancel)
        dlg.exec()
        if dlg.clickedButton() is not btn_del:
            return
        extensions = ("bin", "txt", "png") if self._full_state else ("txt", "png", "sav")
        try:
            for ext in extensions:
                (self._sl_dir / f"s{slot}.{ext}").unlink(missing_ok=True)
        except OSError as exc:
            QMessageBox.warning(self, tr("saves.delete_fail"), str(exc))
        self.refresh(force=True)

    def _open_dir(self):
        if self._sl_dir:
            self._sl_dir.mkdir(parents=True, exist_ok=True)
            os.startfile(str(self._sl_dir), "explore")

    def closeEvent(self, event):
        self._timer.stop()
        super().closeEvent(event)
