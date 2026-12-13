"""Compact LiveSplit-style Speedrun Splits & Segment Practice Timer Window."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QHeaderView, QLabel, QMainWindow, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .i18n import tr
from .pixel_art import pixel_icon


def format_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int(round((sec - int(sec)) * 100))
    if cs >= 100:
        cs = 0
        s += 1
        if s >= 60:
            s = 0
            m += 1
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}.{cs:02d}"
    return f"{m:02d}:{s:02d}.{cs:02d}"


def format_delta(diff: float) -> str:
    sign = "+" if diff >= 0 else "-"
    v = abs(diff)
    if v >= 60:
        m = int(v // 60)
        s = v % 60
        return f"{sign}{m}:{s:05.2f}"
    return f"{sign}{v:.2f}"


class SplitsWindow(QMainWindow):
    """Lightweight LiveSplit-style timer synced with the running game."""

    toggleTimerRequested = Signal(bool)
    resetTimerRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("splits.win_title"))
        self.setWindowIcon(pixel_icon("cherry", 2))
        self.resize(356, 476)
        self.setMinimumSize(316, 360)

        self._sl_dir: Path | None = None
        self._game_name: str = ""
        self._running = False
        self._total_sec = 0.0
        self._room_sec = 0.0
        self._cur_room_id: int | None = None
        self._cur_room_name: str = ""
        self._splits: list[dict] = []  # [{"room": id, "name": str, "seg": float, "cum": float}]
        self._pb_cum: dict[str, float] = {}     # key -> cumulative time
        self._best_seg: dict[str, float] = {}   # key -> best segment time
        self._pb_total: float | None = None

        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        # Header
        hdr = QFrame(objectName="toolbarBox")
        hl = QVBoxLayout(hdr)
        hl.setContentsMargins(10, 7, 10, 7)
        hl.setSpacing(2)
        self.lbl_game = QLabel(tr("common.not_loaded_game"))
        self.lbl_game.setStyleSheet("font-weight:bold; font-size:13px; color:#23201e;")
        self.lbl_pb = QLabel("PB: --:--.--  ·  SoB: --:--.--")
        self.lbl_pb.setStyleSheet("font-family:Consolas,monospace; font-size:11px; color:#857c72;")
        hl.addWidget(self.lbl_game)
        hl.addWidget(self.lbl_pb)
        lay.addWidget(hdr)

        # Splits Table
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([tr("splits.col_seg"), tr("splits.col_delta"), tr("splits.col_time")])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.setShowGrid(False)
        self.table.setStyleSheet(
            "QTableWidget { background:#fbf9f5; border:1px solid #e4ddd2; border-radius:6px; font-family:Consolas,monospace; font-size:11.5px; color:#23201e; }"
            "QHeaderView::section { background:#f1ede6; color:#6d655d; border:none; border-bottom:1px solid #e4ddd2; padding:4px 6px; font-size:11px; }"
        )
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        lay.addWidget(self.table, 1)

        # Big Digital Timer Readout
        clock = QFrame(objectName="bevelBox")
        cl = QVBoxLayout(clock)
        cl.setContentsMargins(10, 8, 10, 8)
        cl.setSpacing(2)

        self.lbl_total = QLabel("00:00.00")
        self.lbl_total.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.lbl_total.setStyleSheet(
            "font-family:Consolas,monospace; font-size:30px; font-weight:bold; color:#2f7d4b;"
        )
        sub_row = QHBoxLayout()
        self.lbl_cur_name = QLabel(tr("splits.cur_seg", name="—"))
        self.lbl_cur_name.setStyleSheet("font-size:11.5px; color:#857c72;")
        self.lbl_seg = QLabel("00:00.00")
        self.lbl_seg.setStyleSheet("font-family:Consolas,monospace; font-size:14px; font-weight:bold; color:#b5283d;")
        sub_row.addWidget(self.lbl_cur_name, 1)
        sub_row.addWidget(self.lbl_seg)
        cl.addWidget(self.lbl_total)
        cl.addLayout(sub_row)
        lay.addWidget(clock)

        # Controls
        btns = QHBoxLayout()
        btns.setSpacing(5)
        self.btn_toggle = QPushButton(tr("splits.start"), objectName="btnLaunch")
        self.btn_toggle.setFixedHeight(28)
        self.btn_toggle.setStyleSheet("font-size:11.5px; min-height:22px; padding:2px 8px;")
        self.btn_toggle.clicked.connect(self._on_toggle)

        self.btn_split = QPushButton(tr("splits.split"))
        self.btn_split.setFixedHeight(28)
        self.btn_split.setToolTip(tr("splits.split_tip"))
        self.btn_split.setStyleSheet("font-size:11.5px; min-height:22px; padding:2px 8px;")
        self.btn_split.clicked.connect(self._manual_split)

        self.btn_reset = QPushButton(tr("common.reset"))
        self.btn_reset.setFixedHeight(28)
        self.btn_reset.setToolTip(tr("splits.reset_tip"))
        self.btn_reset.setStyleSheet("font-size:11.5px; min-height:22px; padding:2px 8px;")
        self.btn_reset.clicked.connect(self._on_reset)

        self.btn_pb = QPushButton(tr("splits.save_pb"))
        self.btn_pb.setFixedHeight(28)
        self.btn_pb.setToolTip(tr("splits.save_pb_tip"))
        self.btn_pb.setStyleSheet("font-size:11.5px; min-height:22px; padding:2px 8px;")
        self.btn_pb.clicked.connect(self._save_pb)

        self.btn_pin = QPushButton(tr("splits.pin"), objectName="tpSeg")
        self.btn_pin.setCheckable(True)
        self.btn_pin.setFixedHeight(28)
        self.btn_pin.setStyleSheet("font-size:11.5px; min-height:22px; padding:2px 7px;")
        self.btn_pin.toggled.connect(self._toggle_pin)

        btns.addWidget(self.btn_toggle, 2)
        btns.addWidget(self.btn_split, 1)
        btns.addWidget(self.btn_reset, 1)
        btns.addWidget(self.btn_pb, 1)
        btns.addWidget(self.btn_pin, 1)
        lay.addLayout(btns)

    def load_game(self, game_name: str, sl_dir: Path, *, force: bool = False):
        if not force and self._game_name == game_name and self._sl_dir == sl_dir:
            return
        self._game_name = game_name
        self._sl_dir = sl_dir
        self.lbl_game.setText(f"{game_name}")
        self._splits.clear()
        self._cur_room_id = None
        self._cur_room_name = ""
        self._total_sec = 0.0
        self._room_sec = 0.0
        self._load_pb()
        self._rebuild_table()
        self._update_clocks()

    def _pb_file(self) -> Path | None:
        return (self._sl_dir / "splits_pb.json") if self._sl_dir else None

    def _load_pb(self):
        self._pb_cum = {}
        self._best_seg = {}
        self._pb_total = None
        p = self._pb_file()
        if p and p.is_file():
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                self._pb_cum = {str(k): float(v) for k, v in raw.get("pb_cum", {}).items()}
                self._best_seg = {str(k): float(v) for k, v in raw.get("best_seg", {}).items()}
                if raw.get("pb_total") is not None:
                    self._pb_total = float(raw["pb_total"])
            except Exception:
                pass
        self._update_pb_label()

    def _update_pb_label(self):
        pb_txt = format_time(self._pb_total) if self._pb_total is not None else "--:--.--"
        sob_txt = format_time(sum(self._best_seg.values())) if self._best_seg else "--:--.--"
        self.lbl_pb.setText(f"PB: {pb_txt}  ·  SoB: {sob_txt}")

    def _split_key(self, name: str, idx: int) -> str:
        return f"{idx}:{name}"

    def update_from_game(self, running: bool, total_sec: float, room_sec: float,
                         room_id: int, room_name: str):
        # Detect game-side Shift+F12 reset
        if total_sec < self._total_sec - 0.35 and total_sec < 0.25:
            self._splits.clear()
            self._cur_room_id = room_id
            self._cur_room_name = room_name
            self._rebuild_table()

        if running and self._cur_room_id is not None and room_id != self._cur_room_id:
            # Room changed while timer is running -> record completed split!
            seg = max(0.0, self._room_sec)
            cum = max(seg, total_sec)
            self._record_split(self._cur_room_name or f"Room #{self._cur_room_id}", seg, cum)

        self._running = bool(running)
        self._total_sec = max(0.0, float(total_sec))
        self._room_sec = max(0.0, float(room_sec))
        self._cur_room_id = room_id
        self._cur_room_name = room_name
        self.btn_toggle.setText(tr("splits.pause") if self._running else tr("splits.start"))
        self._update_clocks()

    def retranslate_ui(self):
        self.setWindowTitle(tr("splits.win_title"))
        if not self._game_name:
            self.lbl_game.setText(tr("common.not_loaded_game"))
        self.table.setHorizontalHeaderLabels([tr("splits.col_seg"), tr("splits.col_delta"), tr("splits.col_time")])
        self.btn_toggle.setText(tr("splits.pause") if self._running else tr("splits.start"))
        self.btn_split.setText(tr("splits.split"))
        self.btn_split.setToolTip(tr("splits.split_tip"))
        self.btn_reset.setText(tr("common.reset"))
        self.btn_reset.setToolTip(tr("splits.reset_tip"))
        self.btn_pb.setText(tr("splits.save_pb"))
        self.btn_pb.setToolTip(tr("splits.save_pb_tip"))
        self.btn_pin.setText(tr("splits.pin"))
        self._update_clocks()

    def _record_split(self, name: str, seg: float, cum: float):
        idx = len(self._splits)
        key = self._split_key(name, idx)
        pb_c = self._pb_cum.get(key)
        best_s = self._best_seg.get(key)
        delta = (cum - pb_c) if pb_c is not None else None
        is_gold = (best_s is not None and seg < best_s - 0.005)
        if best_s is None or seg < best_s:
            self._best_seg[key] = seg
        self._splits.append({
            "key": key,
            "name": name,
            "seg": seg,
            "cum": cum,
            "delta": delta,
            "gold": is_gold,
        })
        self._rebuild_table()

    def _manual_split(self):
        name = self._cur_room_name or f"Split #{len(self._splits) + 1}"
        prev_cum = self._splits[-1]["cum"] if self._splits else 0.0
        seg = max(0.0, self._total_sec - prev_cum)
        self._record_split(name, seg, self._total_sec)

    def _rebuild_table(self):
        self.table.setRowCount(len(self._splits))
        for row, sp in enumerate(self._splits):
            it_name = QTableWidgetItem(sp["name"])
            if sp["delta"] is not None:
                it_delta = QTableWidgetItem(format_delta(sp["delta"]))
                if sp["gold"]:
                    it_delta.setForeground(QColor("#b06810"))
                elif sp["delta"] <= 0:
                    it_delta.setForeground(QColor("#2f7d4b"))
                else:
                    it_delta.setForeground(QColor("#c53549"))
            elif sp["gold"]:
                it_delta = QTableWidgetItem("GOLD")
                it_delta.setForeground(QColor("#b06810"))
            else:
                it_delta = QTableWidgetItem(format_time(sp["seg"]))
                it_delta.setForeground(QColor("#8c847a"))
            it_delta.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            it_cum = QTableWidgetItem(format_time(sp["cum"]))
            it_cum.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if sp["gold"]:
                it_cum.setForeground(QColor("#b06810"))

            self.table.setItem(row, 0, it_name)
            self.table.setItem(row, 1, it_delta)
            self.table.setItem(row, 2, it_cum)
        if self._splits:
            self.table.scrollToBottom()
        self._update_pb_label()

    def _update_clocks(self):
        self.lbl_total.setText(format_time(self._total_sec))
        self.lbl_seg.setText(format_time(self._room_sec))
        self.lbl_cur_name.setText(tr("splits.cur_seg", name=self._cur_room_name or "—"))
        if self._running:
            col = "#2f7d4b"
            if self._pb_total is not None and self._total_sec > self._pb_total:
                col = "#c53549"
        else:
            col = "#6d655d"
        self.lbl_total.setStyleSheet(
            f"font-family:Consolas,monospace; font-size:30px; font-weight:bold; color:{col};"
        )

    def _on_toggle(self):
        self.toggleTimerRequested.emit(not self._running)

    def _on_reset(self):
        self._splits.clear()
        self._total_sec = 0.0
        self._room_sec = 0.0
        self._rebuild_table()
        self._update_clocks()
        self.resetTimerRequested.emit()

    def _save_pb(self):
        if not self._splits and self._total_sec <= 0:
            return
        for sp in self._splits:
            self._pb_cum[sp["key"]] = sp["cum"]
            cur_best = self._best_seg.get(sp["key"])
            if cur_best is None or sp["seg"] < cur_best:
                self._best_seg[sp["key"]] = sp["seg"]
        if self._total_sec > 0:
            self._pb_total = self._total_sec
        p = self._pb_file()
        if p:
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps({
                    "game": self._game_name,
                    "pb_total": self._pb_total,
                    "pb_cum": self._pb_cum,
                    "best_seg": self._best_seg,
                }, ensure_ascii=False, indent=2), encoding="utf-8")
            except OSError:
                pass
        self._update_pb_label()

    def _toggle_pin(self, checked: bool):
        was_visible = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, checked)
        if was_visible:
            self.show()
