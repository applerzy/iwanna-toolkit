"""Window 1: Ultra-Clean Compact Native Qt6 Retro Pixel I Wanna Trainer."""

import json
import os
from collections import deque
from dataclasses import asdict, replace
from pathlib import Path
import subprocess
from time import monotonic
from PySide6.QtCore import Qt, QPoint, QSignalBlocker, QThread, QTimer, Signal
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame,
    QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox, QProgressBar, QPushButton, QScrollArea,
    QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from .. import updater
from ..cheats import DEFAULT_PAUSE_KEY, INPUT_KEYS, LIVE_OPTION_FIELDS, PAUSE_KEYS, CheatConfig, InputSettings
from ..detector import HELPERS
from ..gm8 import opengmk
from ..gms.patcher import isolated_save_name, repair_gms_runner_pe
from ..models import replace_file, workspace_temp
from ..web.server import (
    GM8, SAMPLES, ProjectCache, gms_runner, output_directory, publish_files, publish_patch,
)
from .i18n import APP_VERSION, LANGUAGES, get_lang, set_lang, tr, tr_backend
from .inspector_window import InspectorWindow
from .library_widget import UnifiedLibraryWidget
from .pixel_art import pixel_icon, pixel_pixmap
from .saves_window import SavesWindow
from .splits_window import SplitsWindow
from .theme import PixelKeycap, PixelSwitch
from .update_dialog import UpdateCheckWorker, UpdateDialog
from .window_capture import capture_game_screenshot, is_game_running


LAUNCH_IPC_TIMEOUT = 30
LAUNCH_WAITING_STATUS = "游戏仍在启动，尚未收到首个联动状态"


SKIP_DIRS = {"output", "iw_sl", "__pycache__", ".git", "node_modules", "exported", "patched"}
SKIP_EXE_PARTS = ("_iwmod", "iwanna实用工具", "i wanna toolkit", "unins", "setup", "install", "crashreport", "redist", "vcredist")


def _config_file() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    return base / "iwanna_tool_config.json"


def _load_user_config() -> dict:
    try:
        p = _config_file()
        if p.is_file():
            values = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(values, dict):
                return values
    except Exception:
        pass
    return {}


def _save_user_config(data: dict):
    try:
        p = _config_file()
        p.parent.mkdir(parents=True, exist_ok=True)
        values = _load_user_config() | data
        replace_file(p, json.dumps(values, ensure_ascii=False, indent=2).encode("utf-8"))
        return True
    except (OSError, ValueError):
        return False


def _is_candidate_exe(p: Path) -> bool:
    low = p.name.casefold()
    if low in HELPERS:
        return False
    if any(part in low for part in SKIP_EXE_PARTS):
        return False
    try:
        return p.stat().st_size >= 180_000
    except OSError:
        return False


class DirScanWorker(QThread):
    """Fast lightweight scanner that lists all IW game entries under a folder without decrypting EXEs."""

    progress = Signal(int, int, str)
    finishedScan = Signal(str, list)
    failed = Signal(str)

    def __init__(self, root: Path):
        super().__init__()
        self._root = root

    def run(self):
        try:
            root = self._root.resolve()
            dirs: list[tuple[Path, int]] = [(root, 0)]
            visited_dirs: list[Path] = []
            while dirs:
                cur, depth = dirs.pop(0)
                visited_dirs.append(cur)
                if depth >= 4:
                    continue
                try:
                    subs = sorted(
                        (d for d in cur.iterdir() if d.is_dir() and d.name.casefold() not in SKIP_DIRS),
                        key=lambda x: x.name.casefold(),
                    )
                except OSError:
                    continue
                for d in subs:
                    dirs.append((d, depth + 1))

            total = max(1, len(visited_dirs))
            games: list[dict] = []
            seen_paths: set[Path] = set()

            for idx, folder in enumerate(visited_dirs, 1):
                if idx == 1 or idx == total or idx % 4 == 0:
                    self.progress.emit(idx, total, tr("worker.scan_progress", idx=idx, total=total))
                try:
                    files = list(folder.iterdir())
                except OSError:
                    continue
                win = next((f for f in files if f.is_file() and f.name.casefold() in ("data.win", "game.win")), None)
                exes = sorted(
                    (f for f in files if f.is_file() and f.suffix.casefold() == ".exe" and _is_candidate_exe(f)),
                    key=lambda f: f.stat().st_size if f.exists() else 0,
                    reverse=True,
                )
                if win is not None:
                    target = exes[0] if exes else win
                    if target.resolve() not in seen_paths:
                        seen_paths.add(target.resolve())
                        rel = folder.relative_to(root)
                        rel_str = "" if str(rel) == "." else str(rel)
                        size_mb = (win.stat().st_size + (exes[0].stat().st_size if exes else 0)) / (1024 * 1024)
                        games.append({
                            "name": folder.name if folder != root else target.stem,
                            "exe_name": target.name,
                            "rel": rel_str,
                            "path": str(target),
                            "hint": "GMS",
                            "size_mb": round(size_mb, 1),
                        })
                    continue

                for exe in exes:
                    rp = exe.resolve()
                    if rp in seen_paths:
                        continue
                    seen_paths.add(rp)
                    rel = folder.relative_to(root)
                    rel_str = "" if str(rel) == "." else str(rel)
                    size_mb = exe.stat().st_size / (1024 * 1024)
                    # If folder has only 1 exe and is a subfolder, show folder/exe clearly
                    display = exe.stem
                    if folder != root and len(exes) == 1 and folder.name.casefold() != exe.stem.casefold():
                        display = f"{folder.name}  ({exe.stem})"
                    games.append({
                        "name": display,
                        "exe_name": exe.name,
                        "rel": rel_str,
                        "path": str(exe),
                        "hint": "EXE",
                        "size_mb": round(size_mb, 1),
                    })

            games.sort(key=lambda g: (g["rel"].casefold(), g["name"].casefold()))
            self.finishedScan.emit(str(root), games)
        except Exception as exc:
            self.failed.emit(str(exc))


class LoadWorker(QThread):
    progress = Signal(int, str)
    loaded = Signal(object, dict)
    failed = Signal(str)

    def __init__(self, cache: ProjectCache, path: Path):
        super().__init__()
        self._cache = cache
        self._path = path

    def run(self):
        try:
            self.progress.emit(0, tr("worker.parsing", name=self._path.name))
            entry = self._cache.get(self._path)
            self.progress.emit(90, tr("worker.indexing"))
            meta = entry.metadata()
            self.progress.emit(100, tr("worker.load_done"))
            self.loaded.emit(entry, meta)
        except Exception as exc:
            self.failed.emit(str(exc))


def _patch_output(entry, full_state: bool, safe_minimal: bool = False) -> Path:
    operation = "full-minimal" if safe_minimal else "full" if full_state else "patched"
    return output_directory({}, entry, operation, entry.source.path)


def _live_save_dir(entry, out: Path) -> Path:
    if entry.source.engine.startswith("gms_"):
        name = isolated_save_name(entry.source.path, entry.project.metadata.get("name") or "")
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / name / "iw_sl"
    return out / "iw_sl"


class PatchWorker(QThread):
    progress = Signal(int, str)
    finishedOk = Signal(str, str, str, bool, int, str)
    failed = Signal(str)

    def __init__(self, entry, config: CheatConfig, copy_aux: bool, launch: bool):
        super().__init__()
        self._entry = entry
        self._game_key = str(entry.source.path.resolve())
        self._config = config
        self._copy_aux = copy_aux
        self._launch = launch
        self.process = None
        self.started_at = None

    def run(self):
        try:
            entry = self._entry
            if entry.status():
                raise ValueError(entry.status())
            gm8 = entry.source.engine in GM8
            self.progress.emit(15, tr("worker.prep_out"))
            full_state = gm8 and self._config.full_state
            out = _patch_output(entry, full_state, gm8 and self._config.safe_minimal)
            if full_state and not opengmk.runner_path().is_file():
                raise ValueError(tr("worker.missing_opengmk"))
            with workspace_temp() as temp:
                stage = Path(temp) / "patched"
                self.progress.emit(35, tr("worker.patching"))
                if gm8:
                    use_aux = self._copy_aux and entry.source.path.parent != SAMPLES.resolve()
                    config = replace(self._config, start_slot=None) if full_state else self._config
                    runner = entry.patch_game(stage, config, use_aux)
                else:
                    result = entry.patch_game(stage, self._config)
                    runner = gms_runner(result, entry)
                if self._launch and runner is None:
                    raise ValueError(tr("worker.missing_runner"))
                self.progress.emit(80, tr("worker.sync_files"))
                if full_state:
                    publish_files(stage, out, preserve_existing_aux=True)
                else:
                    publish_patch(stage, out, entry)
                executable = str(out / runner.relative_to(stage)) if runner else ""
                if not gm8 and executable:
                    repair_gms_runner_pe(Path(executable))
            pid = 0
            sl_dir = _live_save_dir(entry, out) if self._launch else None
            if self._launch and executable:
                self.progress.emit(95, tr("worker.launching"))
                try:
                    sl_dir.mkdir(parents=True, exist_ok=True)
                    for name in ("cmd.txt", "state.txt"):
                        (sl_dir / name).unlink(missing_ok=True)
                except OSError:
                    if full_state:
                        raise
                cwd = Path(executable).parent
                self.started_at = monotonic()
                if full_state:
                    args = opengmk.launch_args(entry.source.path, Path(executable), sl_dir,
                                              self._config.start_slot, pause_key=self._config.pause_key)
                    child_env = opengmk.isolated_env(out, sl_dir)
                    with (sl_dir / "runner.log").open("wb") as log:
                        self.process = subprocess.Popen(
                            args, cwd=cwd, env=child_env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                            creationflags=subprocess.CREATE_NO_WINDOW,
                        )
                else:
                    if gm8:
                        self.process = subprocess.Popen([executable], cwd=cwd, env=opengmk.isolated_env(out))
                    else:
                        self.process = subprocess.Popen([executable], cwd=cwd)
                pid = int(self.process.pid)
            self.progress.emit(100, tr("common.done"))
            self.finishedOk.emit(self._game_key, str(out), executable, self._launch, pid, str(sl_dir or ""))
        except Exception as exc:
            self.failed.emit(str(exc))


class FolderLibraryDialog(QDialog):
    """Fast searchable launcher for a folder containing multiple I Wanna games."""

    gameChosen = Signal(str, bool)  # (path, launch_now)
    changeFolderRequested = Signal()

    def __init__(self, folder: str, games: list[dict], parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("folder.title"))
        self.setWindowIcon(pixel_icon("folder", 2))
        self.resize(540, 480)
        self._games = games

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        # Top path bar
        top = QHBoxLayout()
        top.setSpacing(6)
        self.lbl_dir = QLabel(folder)
        self.lbl_dir.setStyleSheet("font-family:Consolas,monospace; font-size:11.5px; color:#6df2e6;")
        self.lbl_dir.setToolTip(folder)
        btn_switch = QPushButton(tr("folder.switch_btn"))
        btn_switch.setFixedWidth(68)
        btn_switch.clicked.connect(self._on_change_folder)
        top.addWidget(self.lbl_dir, 1)
        top.addWidget(btn_switch)
        lay.addLayout(top)

        # Search row
        srow = QHBoxLayout()
        srow.setSpacing(6)
        self.ed_filter = QLineEdit()
        self.ed_filter.setPlaceholderText(tr("folder.search_ph"))
        self.ed_filter.textChanged.connect(self._apply_filter)
        self.lbl_count = QLabel(tr("folder.count", n=len(games)))
        self.lbl_count.setStyleSheet("font-family:Consolas,monospace; font-size:11.5px; color:#9da5c4;")
        srow.addWidget(self.ed_filter, 1)
        srow.addWidget(self.lbl_count)
        lay.addLayout(srow)

        # List
        self.list_widget = QListWidget()
        self.list_widget.setAlternatingRowColors(True)
        self.list_widget.itemDoubleClicked.connect(self._on_double_click)
        lay.addWidget(self.list_widget, 1)

        # Footer buttons
        foot = QHBoxLayout()
        foot.setSpacing(6)
        hint = QLabel(tr("folder.hint"))
        hint.setStyleSheet("font-size:11.5px; color:#8890ad;")
        btn_load = QPushButton(tr("folder.load_btn"))
        btn_load.clicked.connect(lambda: self._emit_selected(False))
        btn_play = QPushButton(tr("folder.launch_btn"), objectName="btnLaunch")
        btn_play.setStyleSheet("min-height:26px; font-size:12.5px; padding:4px 14px;")
        btn_play.clicked.connect(lambda: self._emit_selected(True))
        foot.addWidget(hint, 1)
        foot.addWidget(btn_load)
        foot.addWidget(btn_play)
        lay.addLayout(foot)

        self._apply_filter("")
        self.ed_filter.setFocus()

    def _apply_filter(self, text: str):
        q = text.strip().casefold()
        self.list_widget.clear()
        shown = 0
        for g in self._games:
            hay = f"{g['name']} {g['rel']} {g['exe_name']}".casefold()
            if q and q not in hay:
                continue
            prefix = f"[{g['hint']}] "
            sub = f"  ·  {g['rel']}" if g["rel"] else ""
            item = QListWidgetItem(f"{prefix}{g['name']}  ({g['size_mb']} MB){sub}")
            item.setData(Qt.ItemDataRole.UserRole, g["path"])
            item.setToolTip(g["path"])
            self.list_widget.addItem(item)
            shown += 1
        self.lbl_count.setText(f"{shown}/{len(self._games)}" if q else tr("folder.count", n=len(self._games)))
        if shown > 0:
            self.list_widget.setCurrentRow(0)

    def _on_double_click(self, item: QListWidgetItem):
        path = item.data(Qt.ItemDataRole.UserRole)
        if path:
            self.gameChosen.emit(path, True)
            self.accept()

    def _emit_selected(self, launch_now: bool):
        item = self.list_widget.currentItem()
        if not item:
            return
        path = item.data(Qt.ItemDataRole.UserRole)
        if path:
            self.gameChosen.emit(path, launch_now)
            self.accept()

    def _on_change_folder(self):
        self.reject()
        self.changeFolderRequested.emit()


class OverrideDialog(QDialog):
    """Minimal modal for overriding auto-detected Player / Kill / Save targets."""

    def __init__(self, meta: dict, current: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("override.title"))
        self.setWindowIcon(pixel_icon("gear", 2))
        self.resize(360, 190)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(7)

        self.cmb_player = QComboBox()
        self.cmb_player.addItem(tr("common.auto"), None)
        for o in meta["objects"]:
            self.cmb_player.addItem(f"{o['name']} #{o['index']}", o["index"])

        self.cmb_kill = QComboBox()
        self.cmb_kill.addItem(tr("common.auto"), None)
        for s in meta["scripts"]:
            self.cmb_kill.addItem(f"{s['name']} #{s['index']}", s["index"])

        self.cmb_save = QComboBox()
        self.cmb_save.addItem(tr("common.auto"), None)
        for s in meta["scripts"]:
            self.cmb_save.addItem(f"{s['name']} #{s['index']}", s["index"])

        for cmb, key in ((self.cmb_player, "player"), (self.cmb_kill, "kill_script"), (self.cmb_save, "save")):
            val = current.get(key)
            if val is not None:
                idx = cmb.findData(val)
                if idx >= 0:
                    cmb.setCurrentIndex(idx)

        for label, cmb in ((tr("override.player"), self.cmb_player), (tr("override.death"), self.cmb_kill), (tr("override.save"), self.cmb_save)):
            row = QHBoxLayout()
            lbl = QLabel(label)
            lbl.setFixedWidth(52)
            row.addWidget(lbl)
            row.addWidget(cmb, 1)
            lay.addLayout(row)

        btns = QHBoxLayout()
        btns.addStretch(1)
        b_reset = QPushButton(tr("common.reset"))
        b_reset.clicked.connect(self._reset)
        b_ok = QPushButton(tr("common.ok"), objectName="btnLaunch")
        b_ok.setStyleSheet("min-height:22px; font-size:12px; padding:3px 14px;")
        b_ok.clicked.connect(self.accept)
        btns.addWidget(b_reset)
        btns.addWidget(b_ok)
        lay.addLayout(btns)

    def _reset(self):
        self.cmb_player.setCurrentIndex(0)
        self.cmb_kill.setCurrentIndex(0)
        self.cmb_save.setCurrentIndex(0)

    def values(self) -> dict:
        return {
            "player": self.cmb_player.currentData(),
            "kill_script": self.cmb_kill.currentData(),
            "save": self.cmb_save.currentData(),
        }


class HelpDialog(QDialog):
    """Top-tier quick-reference manual: scannable, concise, and synced with live hotkeys."""

    def __init__(self, parent=None, *, pause_key: int = DEFAULT_PAUSE_KEY):
        super().__init__(parent)
        self.setWindowTitle(tr("help.title"))
        self.setWindowIcon(pixel_icon("cherry", 2))
        self.resize(706, 650)
        self.setMinimumSize(650, 520)

        pause_label = PAUSE_KEYS.get(pause_key, f"VK {pause_key}") if pause_key else tr("common.unset")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 8)
        outer.setSpacing(8)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        scroll.viewport().setStyleSheet("background: transparent;")

        content = QWidget()
        content.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(2, 2, 6, 4)
        lay.setSpacing(9)

        # ---- 1. Three-step Quick Start (horizontal cards) ----
        steps_row = QHBoxLayout()
        steps_row.setSpacing(8)
        for num, title, sub in (
            ("01", tr("help.step1_title"), tr("help.step1_sub")),
            ("02", tr("help.step2_title"), tr("help.step2_sub")),
            ("03", tr("help.step3_title"), tr("help.step3_sub", pause=pause_label)),
        ):
            card = QFrame(objectName="bevelBox")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(4)
            top = QHBoxLayout()
            top.setSpacing(6)
            badge = QLabel(num)
            badge.setFixedSize(26, 20)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setStyleSheet(
                "font-family:Consolas,monospace; font-size:11px; font-weight:bold;"
                "color:#10131c; background:#6df2e6;"
            )
            ttl = QLabel(title)
            ttl.setStyleSheet("font-weight:bold; font-size:12.5px; color:#eef2ff;")
            top.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
            top.addWidget(ttl, 1, Qt.AlignmentFlag.AlignVCenter)
            desc = QLabel(sub)
            desc.setWordWrap(True)
            desc.setStyleSheet("font-size:11.5px; color:#a9b3cf;")
            cl.addLayout(top)
            cl.addWidget(desc)
            steps_row.addWidget(card, 1)
        lay.addLayout(steps_row)

        def make_section(title: str, subtitle: str = ""):
            box = QFrame(objectName="bevelBox")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(11, 9, 11, 9)
            bl.setSpacing(7)
            hdr = QHBoxLayout()
            hdr.setSpacing(8)
            h = QLabel(title)
            h.setStyleSheet("font-weight:bold; font-size:13px; color:#6df2e6;")
            hdr.addWidget(h, 0)
            if subtitle:
                s = QLabel(subtitle)
                s.setStyleSheet("font-size:11px; color:#848fb0;")
                hdr.addWidget(s, 1)
            else:
                hdr.addStretch(1)
            bl.addLayout(hdr)
            lay.addWidget(box)
            return bl

        def keycap(text: str, accent: bool = False, width: int = 114):
            k = QLabel(text)
            k.setAlignment(Qt.AlignmentFlag.AlignCenter)
            k.setFixedWidth(width)
            if accent:
                k.setStyleSheet(
                    "background:#231b2c; color:#ff8fa8; font-family:Consolas,monospace;"
                    "font-size:11.5px; font-weight:bold; padding:3px 6px; border:1px solid #8a4b63;"
                )
            else:
                k.setStyleSheet(
                    "background:#171a24; color:#d8e2ff; font-family:Consolas,monospace;"
                    "font-size:11px; font-weight:bold; padding:2px 5px; border:1px solid #3c435c;"
                )
            return k

        # ---- 2. Core Hero Card: Pause & Savestate ----
        core = make_section(tr("help.sec_core"), tr("help.sec_core_sub"))
        core_grid = QGridLayout()
        core_grid.setHorizontalSpacing(14)
        core_grid.setVerticalSpacing(6)
        core_items = (
            (pause_label, tr("help.core_pause"), tr("help.core_pause_desc")),
            ("F7", tr("help.core_save"), tr("help.core_save_desc")),
            ("F8", tr("help.core_load"), tr("help.core_load_desc")),
            ("Shift+F8", tr("help.core_reroll"), tr("help.core_reroll_desc")),
        )
        for i, (k_txt, name_txt, note_txt) in enumerate(core_items):
            cell = QHBoxLayout()
            cell.setSpacing(8)
            cell.addWidget(keycap(k_txt, accent=True, width=86), 0, Qt.AlignmentFlag.AlignTop)
            txt = QVBoxLayout()
            txt.setSpacing(1)
            t1 = QLabel(name_txt)
            t1.setStyleSheet("font-weight:bold; font-size:12px; color:#f0f4ff;")
            t2 = QLabel(note_txt)
            t2.setWordWrap(True)
            t2.setStyleSheet("font-size:11px; color:#9fa9c7;")
            txt.addWidget(t1)
            txt.addWidget(t2)
            cell.addLayout(txt, 1)
            core_grid.addLayout(cell, i // 2, i % 2)
        core.addLayout(core_grid)

        # ---- 3. Compact 2-Column Hotkey Cheat Sheet ----
        keys_box = make_section(tr("help.sec_keys"))
        cols = QHBoxLayout()
        cols.setSpacing(14)

        def add_group(parent_row, group_title: str, pairs):
            col = QVBoxLayout()
            col.setSpacing(5)
            gt = QLabel(group_title)
            gt.setStyleSheet("font-size:11px; font-weight:bold; color:#8f9bbd; padding-bottom:1px;")
            col.addWidget(gt)
            for k_txt, desc_txt in pairs:
                r = QHBoxLayout()
                r.setSpacing(8)
                r.addWidget(keycap(k_txt, accent=False, width=126), 0, Qt.AlignmentFlag.AlignVCenter)
                d = QLabel(desc_txt)
                d.setWordWrap(True)
                d.setStyleSheet("font-size:11.5px; color:#d7ddf0;")
                r.addWidget(d, 1)
                col.addLayout(r)
            col.addStretch(1)
            parent_row.addLayout(col, 1)

        add_group(cols, tr("help.grp_practice"), (
            ("F1 / Shift+F1", tr("help.k_god")),
            ("F10 / Shift+F10", tr("help.k_hit")),
            ("Insert", tr("help.k_jump")),
            ("End", tr("help.k_rapid")),
            ("Shift+F3", tr("help.k_tp")),
            ("F3", tr("help.k_reveal")),
        ))
        add_group(cols, tr("help.grp_flow"), (
            ("F5 / F6", tr("help.k_speed")),
            ("[ / ]", tr("help.k_tl")),
            ("PgUp / PgDn", tr("help.k_room")),
            ("Home", tr("help.k_home")),
            ("F9 / F12", tr("help.k_hud")),
            ("F2 / F4", tr("help.k_native")),
        ))
        keys_box.addLayout(cols)

        # ---- 4. Concise Practical Notes ----
        tips = make_section(tr("help.sec_notes"))
        for lead, detail in (
            (tr("help.note_slot_k"), tr("help.note_slot_v")),
            (tr("help.note_safe_k"), tr("help.note_safe_v")),
            (tr("help.note_keys_k"), tr("help.note_keys_v")),
            (tr("help.note_audio_k"), tr("help.note_audio_v")),
            (tr("help.note_rooms_k"), tr("help.note_rooms_v")),
        ):
            r = QHBoxLayout()
            r.setSpacing(8)
            tag = QLabel(lead)
            tag.setFixedWidth(108)
            tag.setStyleSheet("font-size:11.5px; font-weight:bold; color:#c4d0f5;")
            val = QLabel(detail)
            val.setWordWrap(True)
            val.setStyleSheet("font-size:11.5px; color:#b3bddb;")
            r.addWidget(tag, 0, Qt.AlignmentFlag.AlignTop)
            r.addWidget(val, 1)
            tips.addLayout(r)

        lay.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        foot = QHBoxLayout()
        hint = QLabel(tr("help.footer"))
        hint.setStyleSheet("font-size:11px; color:#7f89a8;")
        foot.addWidget(hint, 1)
        btn_ok = QPushButton(tr("common.close"))
        btn_ok.setFixedWidth(80)
        btn_ok.clicked.connect(self.accept)
        foot.addWidget(btn_ok)
        outer.addLayout(foot)


class InputDialog(QDialog):
    def __init__(self, current: InputSettings, parent=None, *, pause_key=DEFAULT_PAUSE_KEY):
        super().__init__(parent)
        self.settings = current
        self.pause_key = pause_key
        self.setWindowTitle(tr("input.title"))
        self.setMinimumWidth(385)
        outer = QVBoxLayout(self)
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
        row = QHBoxLayout()
        self.pause = self.key_box(pause_key, optional=True, keys=PAUSE_KEYS)
        row.addWidget(QLabel(tr("input.pause")))
        row.addWidget(self.pause)
        outer.addLayout(row)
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
        for _, new_key in self.aliases:
            new_key.setCurrentIndex(new_key.findData(0))
        defaults = InputSettings()
        for box, value in ((self.left, defaults.nudge_left), (self.right, defaults.nudge_right),
                           (self.jc_key, defaults.jump_cancel_key), (self.bh_key, defaults.bunny_hop_key),
                           (self.pause, DEFAULT_PAUSE_KEY)):
            box.setCurrentIndex(box.findData(value))
        self.nudge.setChecked(False)
        self.jc.setChecked(False)
        self.bh.setChecked(False)

    def accept(self):
        try:
            self.settings = InputSettings(
                aliases=tuple((new.currentData(), game.currentData()) for game, new in self.aliases
                              if new.currentData()),
                nudge=self.nudge.isChecked(), nudge_left=self.left.currentData(), nudge_right=self.right.currentData(),
                jump_cancel=self.jc.isChecked(), jump_cancel_key=self.jc_key.currentData(),
                bunny_hop=self.bh.isChecked(), bunny_hop_key=self.bh_key.currentData(),
            )
        except ValueError as exc:
            QMessageBox.warning(self, tr("input.conflict_title"), str(exc))
            return
        pause_key = self.pause.currentData()
        if pause_key:
            used = {src for src, _ in self.settings.aliases} | {dst for _, dst in self.settings.aliases}
            if self.settings.nudge:
                used.update((self.settings.nudge_left, self.settings.nudge_right))
            if self.settings.jump_cancel:
                used.add(self.settings.jump_cancel_key)
            if self.settings.bunny_hop:
                used.add(self.settings.bunny_hop_key)
            if pause_key in used:
                QMessageBox.warning(self, tr("input.conflict_title"), tr("input.pause_conflict"))
                return
        self.pause_key = pause_key
        super().accept()


class _StatusLabel(QLabel):
    """Word-wrapping status label that expands vertically inside a fixed-width window."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setWordWrap(True)
        self.setMinimumWidth(0)

    def setText(self, text: str):
        super().setText(text)
        self.setToolTip(text)
        self._sync_height()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_height()

    def _sync_height(self):
        width = self.width() if self.width() > 40 else 444
        self.setMinimumHeight(0)
        needed = self.heightForWidth(width)
        if needed > 0:
            self.setMinimumHeight(needed)


class TrainerWindow(QMainWindow):
    """Window 1: Compact Native Qt6 Retro Pixel I Wanna Trainer."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("i wanna toolkit")
        self.setWindowIcon(pixel_icon("cherry", 2))
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self._compact_size = (538, 632)
        self._library_size = (980, 704)
        self.setFixedSize(*self._compact_size)
        self.setAcceptDrops(True)

        cfg = _load_user_config()
        set_lang(cfg.get("language", "zh"))
        self._auto_check_updates: bool = bool(cfg.get("auto_check_updates", True))
        self._update_worker: UpdateCheckWorker | None = None
        default_dl = Path.cwd() / "output" / "downloads"
        self._download_dir: Path = Path(cfg.get("download_dir") or default_dl)
        try:
            self._input_settings = InputSettings(**cfg.get("input_settings", {}))
        except (TypeError, ValueError):
            self._input_settings = InputSettings()
        pause_key = cfg.get("pause_key", DEFAULT_PAUSE_KEY)
        self._pause_key = (pause_key if type(pause_key) is int and (pause_key == 0 or pause_key in PAUSE_KEYS)
                           else DEFAULT_PAUSE_KEY)
        self._launched_inputs: InputSettings | None = None
        self._launched_pause_key: int | None = None
        self._drag_offset: QPoint | None = None
        self._cache = ProjectCache(capacity=4)
        self._entry = None
        self._meta = None
        self._last_dir = cfg.get("last_dir", "")
        self._folder_root: str = cfg.get("last_folder_root", "")
        self._folder_games: list[dict] = []
        self._pending_launch_after_load = False
        self._overrides = {"player": None, "kill_script": None, "save": None}
        self._load_worker = None
        self._patch_worker = None
        self._scan_worker = None
        self._inspector: InspectorWindow | None = None
        self._saves_win: SavesWindow | None = None
        self._splits_win: SplitsWindow | None = None
        self._last_patch_dir: str | None = None
        self._last_patch_key: str | None = None
        self._last_patch_full_state = False
        self._last_patch_safe_minimal = False
        self._launched_pid: int | None = None
        self._launched_sl_dir: Path | None = None
        self._launched_game_key: str = ""
        self._launched_full_state = False
        self._launched_process = None
        self._launched_safe_minimal = False
        self._launch_started_at = None
        self._slot_mtimes: dict[int, int] = {}
        self._state_mtime: int = -1
        self._last_live_load: tuple[int, int, int] | None = None
        self._cmd_seq = 0
        self._live_has_ack: bool | None = None
        self._live_cmd_active: tuple[int, str | None] | None = None
        self._live_cmd_queue = deque()
        self._syncing_from_game: bool = False
        self._live_tp_on: bool = True
        self._live_speed_idx: int = 2
        self._live_slot: int = 1
        self._poll_ticks = 0
        self._protected_noticed: set[str] = set()
        self._shot_timer = QTimer(self)
        self._shot_timer.setInterval(150)
        self._shot_timer.timeout.connect(self._poll_live_saves)

        root = QWidget(objectName="root")
        root.setStyleSheet("QWidget#root { border: 2px solid #44485e; }")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(2, 2, 2, 2)
        outer.setSpacing(0)

        # ---- Titlebar ----
        self.titlebar = QWidget(objectName="titlebar")
        self.titlebar.setFixedHeight(34)
        tb = QHBoxLayout(self.titlebar)
        tb.setContentsMargins(8, 0, 6, 0)
        tb.setSpacing(5)

        ico_lbl = QLabel()
        ico_lbl.setPixmap(pixel_pixmap("cherry", 1))
        tb.addWidget(ico_lbl)
        tb.addWidget(QLabel("i wanna toolkit", objectName="tbTitle"))
        self.lbl_ver = QLabel(APP_VERSION, objectName="verBadge")
        self.lbl_ver.setFixedHeight(20)
        tb.addWidget(self.lbl_ver)
        tb.addStretch(1)

        self.cmb_lang = QComboBox()
        self.cmb_lang.setFixedSize(62, 23)
        self.cmb_lang.setToolTip(tr("common.lang_tooltip"))
        self.cmb_lang.setStyleSheet(
            "QComboBox { background:#181b26; color:#d8e2ff; border:1px solid #3c435c;"
            " font-size:11px; padding:0px 4px; min-height:19px; max-height:23px; }"
            "QComboBox:hover { border-color:#6df2e6; }"
            "QComboBox::drop-down { width:14px; border:none; }"
        )
        for code, label in LANGUAGES:
            self.cmb_lang.addItem(label, code)
        self.cmb_lang.setCurrentIndex(max(0, self.cmb_lang.findData(get_lang())))
        self.cmb_lang.currentIndexChanged.connect(self._on_language_changed)

        self.btn_inputs = QPushButton(tr("trainer.keys_btn"), objectName="tbToolBtn")
        self.btn_inputs.setFixedHeight(23)
        self.btn_inputs.setToolTip(tr("trainer.keys_tip"))
        self.btn_inputs.clicked.connect(self._open_inputs)

        self.btn_update = QPushButton(tr("trainer.update_btn"), objectName="tbToolBtn")
        self.btn_update.setIcon(pixel_icon("update", 1))
        self.btn_update.setFixedHeight(23)
        self.btn_update.setToolTip(tr("trainer.update_tip"))
        self.btn_update.clicked.connect(lambda _=False: self._open_update_dialog())

        self.btn_help = QPushButton("?", objectName="winBtn")
        self.btn_help.setToolTip(tr("trainer.help_tip"))
        self.btn_help.clicked.connect(self._open_help)
        btn_min = QPushButton("_", objectName="winBtn")
        btn_min.clicked.connect(self.showMinimized)
        btn_close = QPushButton("×", objectName="winCloseBtn")
        btn_close.clicked.connect(self.close)
        tb.addWidget(self.cmb_lang)
        tb.addWidget(self.btn_inputs)
        tb.addWidget(self.btn_update)
        tb.addWidget(self.btn_help)
        tb.addWidget(btn_min)
        tb.addWidget(btn_close)
        outer.addWidget(self.titlebar)

        # ---- Top 2-Tab Arcade Navigation Strip ----
        self.nav_strip = QWidget(objectName="navStrip")
        self.nav_strip.setFixedHeight(32)
        nav = QHBoxLayout(self.nav_strip)
        nav.setContentsMargins(8, 4, 8, 0)
        nav.setSpacing(6)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)

        self.tab_trainer = QPushButton(tr("tab.trainer"), objectName="navTab")
        self.tab_trainer.setIcon(pixel_icon("cherry", 1))
        self.tab_trainer.setCheckable(True)
        self.tab_trainer.setChecked(True)

        self.tab_library = QPushButton(tr("tab.library"), objectName="navTab")
        self.tab_library.setIcon(pixel_icon("library", 1))
        self.tab_library.setProperty("accent", "cyan")
        self.tab_library.setCheckable(True)

        for idx, btn in enumerate((self.tab_trainer, self.tab_library)):
            self.nav_group.addButton(btn, idx)
            nav.addWidget(btn, 1)
        self.nav_group.idClicked.connect(self._switch_main_tab)
        outer.addWidget(self.nav_strip)

        # ---- Stacked Pages (0: Trainer, 1: Unified Game Library [Archive / DF]) ----
        self.pages = QStackedWidget()

        # ---- Page 0: Trainer Body ----
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(9, 8, 9, 7)
        bl.setSpacing(6)

        # 1. Game Slot
        slot = QFrame(objectName="slotBox")
        slot.setFixedHeight(86)
        sl = QVBoxLayout(slot)
        sl.setContentsMargins(8, 8, 8, 8)
        sl.setSpacing(7)

        top_slot = QHBoxLayout()
        top_slot.setSpacing(6)
        self.lbl_badge = QLabel("—", objectName="engineBadge")
        self.lbl_game = QLabel(tr("trainer.drop_hint"))
        self.lbl_game.setStyleSheet("font-weight:bold; font-size:13px; color:#ffffff;")
        self.btn_override = QPushButton("")
        self.btn_override.setIcon(pixel_icon("gear", 1))
        self.btn_override.setToolTip(tr("trainer.override_tip"))
        self.btn_override.setFixedSize(28, 26)
        self.btn_override.setEnabled(False)
        self.btn_override.clicked.connect(self._open_overrides)
        top_slot.addWidget(self.lbl_badge)
        top_slot.addWidget(self.lbl_game, 1)
        top_slot.addWidget(self.btn_override)
        sl.addLayout(top_slot)

        pick_row = QHBoxLayout()
        pick_row.setSpacing(6)
        self.btn_pick_file = QPushButton(tr("trainer.open_file"))
        self.btn_pick_file.setIcon(pixel_icon("folder", 1))
        self.btn_pick_file.clicked.connect(self._pick_file)

        self.btn_pick_dir = QPushButton(tr("trainer.open_dir"))
        self.btn_pick_dir.setIcon(pixel_icon("folder", 1))
        self.btn_pick_dir.setToolTip(tr("trainer.open_dir_tip"))
        self.btn_pick_dir.clicked.connect(self._pick_dir)

        self.btn_folder_list = QPushButton(tr("trainer.list_btn"))
        self.btn_folder_list.setToolTip(tr("trainer.list_tip"))
        self.btn_folder_list.setFixedWidth(54)
        self.btn_folder_list.setVisible(bool(self._folder_root and Path(self._folder_root).is_dir()))
        self.btn_folder_list.clicked.connect(self._reopen_folder_list)

        pick_row.addWidget(self.btn_pick_file, 1)
        pick_row.addWidget(self.btn_pick_dir, 1)
        pick_row.addWidget(self.btn_folder_list)
        sl.addLayout(pick_row)
        bl.addWidget(slot)

        # 2. Compact Single-Line Cheat Rows (all toggleable in-game anytime; F2/F4 left 100% native!)
        self.sw_god, self.chk_hit, self.ed_hp = self._add_god_row(bl)
        self.tp_group = self._add_teleport_row(bl)
        self.sw_jump, self.lbl_jump = self._add_cheat_row(bl, "boot", "Ins", "neutral", tr("cheat.inf_jump"), False)
        self.sw_rapid, self.spn_rf = self._add_rapid_row(bl)
        self.sw_reveal, self.lbl_reveal = self._add_cheat_row(bl, "eye", "F3", "neutral", tr("cheat.reveal"), False)
        self.sw_hud, self.chk_timer, self.btn_splits = self._add_hud_row(bl)

        # 3. Live Real-Time Status & Control Strip (thprac-style bidirectional sync)
        live_box = QFrame(objectName="bevelBox")
        live_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        lv = QVBoxLayout(live_box)
        lv.setContentsMargins(8, 7, 8, 7)
        lv.setSpacing(6)

        lrow1 = QHBoxLayout()
        lrow1.setSpacing(6)
        self.lbl_live_dot = QLabel(tr("live.standby"))
        self.lbl_live_dot.setStyleSheet("font-family:Consolas,monospace; font-size:11px; font-weight:bold; color:#7a829e;")
        self.lbl_live_room = QLabel(tr("live.standby_hint"))
        self.lbl_live_room.setStyleSheet("font-family:Consolas,monospace; font-size:11px; color:#b8c0da;")
        self.lbl_live_hit = QLabel("HIT 0")
        self.lbl_live_hit.setStyleSheet("font-family:Consolas,monospace; font-size:11px; font-weight:bold; color:#ff9eb0;")
        self.btn_reset_hit = QPushButton(tr("live.reset_hit"))
        self.btn_reset_hit.setFixedHeight(20)
        self.btn_reset_hit.setStyleSheet("font-size:10.5px; min-height:16px; padding:1px 6px;")
        self.btn_reset_hit.setToolTip(tr("live.reset_hit_tip"))
        self.btn_reset_hit.setEnabled(False)
        self.btn_reset_hit.clicked.connect(lambda: self._push_live_cmd(act=2))
        lrow1.addWidget(self.lbl_live_dot)
        lrow1.addWidget(self.lbl_live_room, 1)
        lrow1.addWidget(self.lbl_live_hit)
        lrow1.addWidget(self.btn_reset_hit)
        lv.addLayout(lrow1)

        lrow2 = QHBoxLayout()
        lrow2.setSpacing(4)
        self.btn_spd_down = QPushButton("-")
        self.btn_spd_down.setFixedSize(22, 22)
        self.btn_spd_down.setStyleSheet("font-size:11px; min-height:18px; padding:0;")
        self.btn_spd_down.setToolTip(tr("live.spd_down_tip"))
        self.btn_spd_down.clicked.connect(lambda: self._step_live_speed(-1))

        self.btn_spd_val = QPushButton("1x")
        self.btn_spd_val.setFixedHeight(22)
        self.btn_spd_val.setMinimumWidth(42)
        self.btn_spd_val.setStyleSheet("font-family:Consolas,monospace; font-size:11px; min-height:18px; padding:1px 5px;")
        self.btn_spd_val.setToolTip(tr("live.spd_reset_tip"))
        self.btn_spd_val.clicked.connect(lambda: self._set_live_speed(2))

        self.btn_spd_up = QPushButton("+")
        self.btn_spd_up.setFixedSize(22, 22)
        self.btn_spd_up.setStyleSheet("font-size:11px; min-height:18px; padding:0;")
        self.btn_spd_up.setToolTip(tr("live.spd_up_tip"))
        self.btn_spd_up.clicked.connect(lambda: self._step_live_speed(1))

        self.btn_sl_prev = QPushButton("<")
        self.btn_sl_prev.setFixedSize(22, 22)
        self.btn_sl_prev.setStyleSheet("font-size:11px; min-height:18px; padding:0;")
        self.btn_sl_prev.clicked.connect(lambda: self._step_live_slot(-1))

        self.lbl_live_slot = QLabel("SL#1")
        self.lbl_live_slot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_live_slot.setFixedWidth(48)
        self.lbl_live_slot.setStyleSheet("font-family:Consolas,monospace; font-size:11px; color:#6df2e6; font-weight:bold;")

        self.btn_sl_next = QPushButton(">")
        self.btn_sl_next.setFixedSize(22, 22)
        self.btn_sl_next.setStyleSheet("font-size:11px; min-height:18px; padding:0;")
        self.btn_sl_next.clicked.connect(lambda: self._step_live_slot(1))

        self.btn_live_save = QPushButton(tr("live.save_btn"))
        self.btn_live_save.setFixedHeight(22)
        self.btn_live_save.setStyleSheet("font-size:11px; min-height:18px; padding:1px 7px;")
        self.btn_live_save.setToolTip(tr("live.save_tip"))
        self.btn_live_save.clicked.connect(lambda: self._push_live_cmd(act=4))

        self.btn_live_load = QPushButton(tr("live.load_btn"))
        self.btn_live_load.setFixedHeight(22)
        self.btn_live_load.setStyleSheet("font-size:11px; min-height:18px; padding:1px 7px;")
        self.btn_live_load.setToolTip(tr("live.load_tip"))
        self.btn_live_load.clicked.connect(lambda: self._push_live_cmd(act=5))

        self.btn_live_tp = QPushButton(tr("live.tp_on"), objectName="tpSeg")
        self.btn_live_tp.setCheckable(True)
        self.btn_live_tp.setChecked(True)
        self.btn_live_tp.setFixedHeight(22)
        self.btn_live_tp.setStyleSheet("font-size:10.5px; min-height:18px; padding:1px 6px;")
        self.btn_live_tp.setToolTip(tr("live.tp_tip"))
        self.btn_live_tp.toggled.connect(self._on_live_tp_toggled)

        self.chk_aux = QCheckBox(tr("live.copy_aux"))
        self.chk_aux.setToolTip(tr("live.copy_aux_tip"))
        self.chk_aux.setChecked(True)

        self.runner_mode = QComboBox()
        self.runner_mode.addItem(tr("runner.native"), False)
        self.runner_mode.addItem(tr("runner.full"), True)
        self.runner_mode.addItem(tr("runner.minimal"), "minimal")
        self.runner_mode.setFixedWidth(114)
        self.runner_mode.setToolTip(tr("runner.mode_tip"))
        self.runner_mode.hide()
        self.runner_mode.currentIndexChanged.connect(self._on_runner_mode_changed)

        self.lbl_core_keys = QLabel()
        self.lbl_core_keys.setStyleSheet("font-family:Consolas,monospace; font-size:10.5px; color:#8d96b8;")
        self.lbl_core_keys.setToolTip(tr("live.core_keys_tip"))
        self._refresh_core_key_hint()

        for w in (
            self.btn_spd_down, self.btn_spd_val, self.btn_spd_up,
            self.btn_sl_prev, self.lbl_live_slot, self.btn_sl_next,
            self.btn_live_save, self.btn_live_load, self.btn_live_tp,
        ):
            lrow2.addWidget(w)
        lrow2.addStretch(1)
        lrow2.addWidget(self.chk_aux)
        lv.addLayout(lrow2)
        lrow3 = QHBoxLayout()
        lrow3.setSpacing(8)
        lrow3.addWidget(self.runner_mode, 0)
        lrow3.addWidget(self.lbl_core_keys, 1)
        lv.addLayout(lrow3)
        bl.addWidget(live_box)

        self._live_ctrl_buttons = (
            self.btn_reset_hit, self.btn_spd_down, self.btn_spd_val, self.btn_spd_up,
            self.btn_sl_prev, self.btn_sl_next, self.btn_live_save, self.btn_live_load,
            self.btn_live_tp,
        )
        for b in self._live_ctrl_buttons:
            b.setEnabled(False)

        # Connect ALL cheat toggles to real-time live command sync (thprac-style!)
        for sw, key in ((self.sw_god, "god"), (self.sw_jump, "jump"),
                        (self.sw_rapid, "rapid"), (self.sw_reveal, "reveal"), (self.sw_hud, "hud")):
            sw.toggled.connect(lambda _=False, field=key: self._push_live_cmd(field=field))
        self.chk_hit.toggled.connect(lambda _=False: self._push_live_cmd(field="hit_on"))
        self.chk_timer.toggled.connect(lambda _=False: self._push_live_cmd(field="timer"))
        self.ed_hp.editingFinished.connect(self._send_live_hp)
        self.spn_rf.valueChanged.connect(lambda _=0: self._push_live_cmd(field="rf_int"))
        self.tp_group.buttonClicked.connect(lambda _=None: self._push_live_cmd(field="tp_mode"))

        # 4. Actions
        act_row = QHBoxLayout()
        act_row.setSpacing(5)
        self.btn_gen_only = QPushButton(tr("action.export"))
        self.btn_gen_only.setToolTip(tr("action.export_tip"))
        self.btn_gen_only.setFixedHeight(36)
        self.btn_gen_only.setEnabled(False)
        self.btn_gen_only.clicked.connect(lambda: self._run_patch(launch=False))

        self.btn_launch = QPushButton(tr("action.launch"), objectName="btnLaunch")
        self.btn_launch.setIcon(pixel_icon("play", 1))
        self.btn_launch.setFixedHeight(36)
        self.btn_launch.setEnabled(False)
        self.btn_launch.clicked.connect(lambda: self._run_patch(launch=True))

        self.btn_saves = QPushButton(tr("action.saves"), objectName="btnInspector")
        self.btn_saves.setIcon(pixel_icon("floppy", 1))
        self.btn_saves.setToolTip(tr("action.saves_tip"))
        self.btn_saves.setFixedHeight(36)
        self.btn_saves.setEnabled(False)
        self.btn_saves.clicked.connect(self._open_saves)

        self.btn_inspector = QPushButton(tr("action.rooms"), objectName="btnInspector")
        self.btn_inspector.setIcon(pixel_icon("room", 1))
        self.btn_inspector.setToolTip(tr("action.rooms_tip"))
        self.btn_inspector.setFixedHeight(36)
        self.btn_inspector.setEnabled(False)
        self.btn_inspector.clicked.connect(self._open_inspector)

        act_row.addWidget(self.btn_gen_only, 2)
        act_row.addWidget(self.btn_launch, 4)
        act_row.addWidget(self.btn_saves, 3)
        act_row.addWidget(self.btn_inspector, 3)
        bl.addStretch(1)
        bl.addLayout(act_row)

        self.library_hub = UnifiedLibraryWidget(self._download_dir)
        self.library_hub.gameReadyToLoad.connect(self._on_library_load_game)
        self.library_hub.downloadDirChanged.connect(self._on_download_dir_changed)
        self.archive_browser = self.library_hub.archive_browser
        self.df_browser = self.library_hub.df_browser

        self.pages.addWidget(body)
        self.pages.addWidget(self.library_hub)
        outer.addWidget(self.pages, 1)

        # ---- Retro Pixel Progress Bar ----
        self.progress = QProgressBar(objectName="pixelProgress")
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        outer.addWidget(self.progress)

        # ---- Status Bar ----
        status = QFrame(objectName="statusBox")
        status.setMinimumHeight(28)
        st = QHBoxLayout(status)
        st.setContentsMargins(9, 6, 7, 6)
        st.setSpacing(6)
        self.lbl_status = _StatusLabel(tr("common.not_loaded"))
        self.lbl_status.setStyleSheet("font-family:Consolas,monospace; font-size:11px; color:#8890ad;")
        self.btn_open_out = QPushButton(tr("common.dir"))
        self.btn_open_out.setFixedHeight(20)
        self.btn_open_out.setStyleSheet("font-size:11px; padding:1px 7px; min-height:16px;")
        self.btn_open_out.setVisible(False)
        self.btn_open_out.clicked.connect(self._open_patch_dir)
        st.addWidget(self.lbl_status, 1)
        st.addWidget(self.btn_open_out, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addWidget(status)

        self._set_controls_enabled(False)
        if os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen":
            QTimer.singleShot(0, self._show_startup_notice)
            if self._auto_check_updates and updater.resolve_repo():
                QTimer.singleShot(1500, self._start_silent_update_check)

    def _switch_main_tab(self, idx: int):
        self.pages.setCurrentIndex(idx)
        target_w, target_h = self._compact_size if idx == 0 else self._library_size
        self.setFixedSize(target_w, target_h)
        screen = self.screen()
        if screen is not None:
            avail = screen.availableGeometry()
            nx = min(max(self.x(), avail.left()), max(avail.left(), avail.right() - target_w + 1))
            ny = min(max(self.y(), avail.top()), max(avail.top(), avail.bottom() - target_h + 1))
            if (nx, ny) != (self.x(), self.y()):
                self.move(nx, ny)
        if idx == 1:
            self.library_hub.ensure_loaded()

    def _on_download_dir_changed(self, path_str: str):
        self._download_dir = Path(path_str)
        self.library_hub.set_download_dir(self._download_dir)
        _save_user_config({"download_dir": str(self._download_dir)})

    def _on_library_load_game(self, path_str: str):
        p = Path(path_str)
        self.tab_trainer.setChecked(True)
        self._switch_main_tab(0)
        if p.exists():
            self.load_game(p)

    def _open_update_dialog(self, initial_result=None):
        dlg = UpdateDialog(
            auto_check=self._auto_check_updates,
            parent=self,
            initial_result=initial_result,
        )
        dlg.settingsSaved.connect(self._on_update_settings_saved)
        dlg.exec()

    def _on_update_settings_saved(self, auto_check: bool):
        self._auto_check_updates = auto_check
        _save_user_config({"auto_check_updates": auto_check})

    def _start_silent_update_check(self):
        repo = updater.resolve_repo()
        if not repo:
            return
        w = UpdateCheckWorker(APP_VERSION, repo=repo)
        w.finishedCheck.connect(self._on_silent_update_result)
        self._update_worker = w
        w.start()

    def _on_silent_update_result(self, res: updater.UpdateCheckResult):
        if res.status == "update_available":
            self.btn_update.setText(f"{tr('trainer.update_btn')} ●")
            self.btn_update.setToolTip(tr("upd.available", latest=res.latest_version, current=res.current_version))

    @staticmethod
    def _is_protected_game(entry) -> bool:
        src = getattr(entry, "source", None)
        if src is None:
            return False
        return bool(getattr(src, "upx", False) or getattr(src, "yyc", False)
                    or getattr(src, "protection", None) in ("antidec2",))

    def _show_startup_notice(self):
        box = QMessageBox(
            QMessageBox.Icon.Information,
            tr("notice.startup_title"),
            tr("notice.startup_body"),
            parent=self,
        )
        box.addButton(tr("notice.agree"), QMessageBox.ButtonRole.AcceptRole)
        box.exec()

    def _maybe_show_protected_notice(self, entry, game_key: str):
        if (os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
                or game_key in self._protected_noticed
                or not self._is_protected_game(entry)):
            return
        self._protected_noticed.add(game_key)
        box = QMessageBox(
            QMessageBox.Icon.Information,
            tr("notice.protected_title"),
            tr("notice.protected_body"),
            parent=self,
        )
        box.addButton(tr("notice.protected_ok"), QMessageBox.ButtonRole.AcceptRole)
        box.exec()

    def _start_progress(self, text: str, maximum: int = 0, value: int = 0):
        self.lbl_status.setText(text)
        self.progress.setRange(0, maximum)
        self.progress.setValue(value)
        self.progress.setVisible(True)

    def _update_progress(self, value: int, text: str, maximum: int = 100):
        if text:
            self.lbl_status.setText(text)
        if value <= 0 and maximum == 100:
            self.progress.setRange(0, 0)
        else:
            self.progress.setRange(0, maximum)
            self.progress.setValue(min(value, maximum))
        self.progress.setVisible(True)

    def _finish_progress(self):
        self.progress.setVisible(False)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)

    def _add_god_row(self, parent_layout):
        row = QFrame(objectName="cheatRow")
        row.setFixedHeight(38)
        hl = QHBoxLayout(row)
        hl.setContentsMargins(8, 4, 9, 4)
        hl.setSpacing(6)

        ico = QLabel()
        ico.setPixmap(pixel_pixmap("shield", 1))
        ico.setFixedSize(18, 18)
        ico.setAlignment(Qt.AlignmentFlag.AlignCenter)

        key = PixelKeycap("F1", "crimson")

        t_lbl = QLabel(tr("cheat.god"))
        t_lbl.setStyleSheet("font-weight:bold; font-size:13px; color:#ffffff;")
        self.lbl_god = t_lbl

        chk_hit = QCheckBox(tr("cheat.hit_count"))
        chk_hit.setToolTip(tr("cheat.hit_count_tip"))
        chk_hit.setChecked(True)
        chk_hit.setStyleSheet("font-size:12px; color:#ff9eb0;")

        hp_lbl = QLabel(tr("cheat.hp"))
        hp_lbl.setStyleSheet("font-size:11.5px; color:#9fa8c7;")
        self.lbl_hp = hp_lbl
        ed_hp = QLineEdit()
        ed_hp.setPlaceholderText("∞")
        ed_hp.setValidator(QIntValidator(0, 999, ed_hp))
        ed_hp.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ed_hp.setFixedWidth(44)
        ed_hp.setFixedHeight(22)
        ed_hp.setStyleSheet(
            "background:#141620; color:#ffd0da; border:1px solid #484e68; "
            "font-family:Consolas,monospace; font-size:11.5px; padding:1px 3px;"
        )
        ed_hp.setToolTip(tr("cheat.hp_tip"))

        sw = PixelSwitch(checked=True, crimson=True)
        sw.setToolTip(tr("cheat.god_tip"))

        def sync_style(state: bool):
            row.setProperty("godActive", state)
            row.style().unpolish(row)
            row.style().polish(row)

        sw.toggledState.connect(sync_style)
        sync_style(True)

        hl.addWidget(ico)
        hl.addWidget(key)
        hl.addWidget(t_lbl, 1)
        hl.addWidget(chk_hit)
        hl.addWidget(hp_lbl)
        hl.addWidget(ed_hp)
        hl.addWidget(sw)
        parent_layout.addWidget(row)
        return sw, chk_hit, ed_hp

    def _add_rapid_row(self, parent_layout):
        row = QFrame(objectName="cheatRow")
        row.setFixedHeight(38)
        hl = QHBoxLayout(row)
        hl.setContentsMargins(8, 4, 9, 4)
        hl.setSpacing(6)

        ico = QLabel()
        ico.setPixmap(pixel_pixmap("bolt", 1))
        ico.setFixedSize(18, 18)
        ico.setAlignment(Qt.AlignmentFlag.AlignCenter)

        key = PixelKeycap("End", "crimson")

        t_lbl = QLabel(tr("cheat.rapid"))
        t_lbl.setStyleSheet("font-weight:bold; font-size:13px; color:#ffffff;")
        self.lbl_rapid = t_lbl

        lbl_rate = QLabel(tr("cheat.interval"))
        lbl_rate.setStyleSheet("font-size:11.5px; color:#9fa8c7;")
        self.lbl_rf_rate = lbl_rate
        spn_rf = QSpinBox()
        spn_rf.setRange(1, 60)
        spn_rf.setValue(4)
        spn_rf.setSuffix(tr("cheat.frames"))
        spn_rf.setFixedWidth(58)
        spn_rf.setFixedHeight(22)
        spn_rf.setStyleSheet(
            "background:#141620; color:#ffd0da; border:1px solid #484e68; "
            "font-family:Consolas,monospace; font-size:11px; padding:1px 3px;"
        )
        spn_rf.setToolTip(tr("cheat.rapid_int_tip"))

        sw = PixelSwitch(checked=False, crimson=False)
        sw.setToolTip(tr("cheat.rapid_tip"))

        def sync_style(state: bool):
            row.setProperty("active", state)
            row.style().unpolish(row)
            row.style().polish(row)

        sw.toggledState.connect(sync_style)
        sync_style(False)

        hl.addWidget(ico)
        hl.addWidget(key)
        hl.addWidget(t_lbl, 1)
        hl.addWidget(lbl_rate)
        hl.addWidget(spn_rf)
        hl.addWidget(sw)
        parent_layout.addWidget(row)
        return sw, spn_rf

    def _add_hud_row(self, parent_layout):
        row = QFrame(objectName="cheatRow")
        row.setFixedHeight(38)
        hl = QHBoxLayout(row)
        hl.setContentsMargins(8, 4, 9, 4)
        hl.setSpacing(6)

        ico = QLabel()
        ico.setPixmap(pixel_pixmap("hud", 1))
        ico.setFixedSize(18, 18)
        ico.setAlignment(Qt.AlignmentFlag.AlignCenter)

        key = PixelKeycap("F9", "neutral")

        t_lbl = QLabel("HUD")
        t_lbl.setStyleSheet("font-weight:bold; font-size:13px; color:#ffffff;")

        chk_timer = QCheckBox(tr("cheat.timer_f12"))
        chk_timer.setToolTip(tr("cheat.timer_tip"))
        chk_timer.setChecked(False)
        chk_timer.setStyleSheet("font-size:12px; color:#6df2e6;")

        btn_splits = QPushButton(tr("cheat.splits_btn"))
        btn_splits.setFixedHeight(22)
        btn_splits.setStyleSheet("font-size:11px; min-height:18px; padding:1px 7px;")
        btn_splits.setToolTip(tr("cheat.splits_tip"))
        btn_splits.clicked.connect(self._open_splits)

        sw = PixelSwitch(checked=False, crimson=False)
        sw.setToolTip(tr("cheat.hud_tip"))

        def sync_style(state: bool):
            row.setProperty("active", state)
            row.style().unpolish(row)
            row.style().polish(row)

        sw.toggledState.connect(sync_style)
        sync_style(False)

        hl.addWidget(ico)
        hl.addWidget(key)
        hl.addWidget(t_lbl, 1)
        hl.addWidget(chk_timer)
        hl.addWidget(btn_splits)
        hl.addWidget(sw)
        parent_layout.addWidget(row)
        return sw, chk_timer, btn_splits

    def _add_cheat_row(self, parent_layout, icon_name: str, key_text: str, key_tone: str,
                       title: str, default_on: bool, crimson: bool = False) -> tuple[PixelSwitch, QLabel]:
        row = QFrame(objectName="cheatRow")
        row.setFixedHeight(38)
        hl = QHBoxLayout(row)
        hl.setContentsMargins(8, 4, 9, 4)
        hl.setSpacing(8)

        ico = QLabel()
        ico.setPixmap(pixel_pixmap(icon_name, 1))
        ico.setFixedSize(18, 18)
        ico.setAlignment(Qt.AlignmentFlag.AlignCenter)

        key = PixelKeycap(key_text, key_tone)

        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("font-weight:bold; font-size:13px; color:#ffffff;")

        sw = PixelSwitch(checked=default_on, crimson=crimson)
        sw.setToolTip(tr("cheat.default_state_tip", key_text=key_text))

        def sync_style(state: bool):
            if crimson:
                row.setProperty("godActive", state)
            else:
                row.setProperty("active", state)
            row.style().unpolish(row)
            row.style().polish(row)

        sw.toggledState.connect(sync_style)
        sync_style(default_on)

        hl.addWidget(ico)
        hl.addWidget(key)
        hl.addWidget(t_lbl, 1)
        hl.addWidget(sw)
        parent_layout.addWidget(row)
        return sw, t_lbl

    def _add_teleport_row(self, parent_layout) -> QButtonGroup:
        row = QFrame(objectName="cheatRow")
        row.setFixedHeight(38)
        row.setProperty("active", True)
        hl = QHBoxLayout(row)
        hl.setContentsMargins(8, 4, 9, 4)
        hl.setSpacing(8)

        ico = QLabel()
        ico.setPixmap(pixel_pixmap("bolt", 1))
        ico.setFixedSize(18, 18)
        ico.setAlignment(Qt.AlignmentFlag.AlignCenter)

        key = PixelKeycap("TP", "cyan")
        key.setToolTip(tr("cheat.tp_tip"))
        self.key_tp = key

        t_lbl = QLabel(tr("cheat.tp"))
        t_lbl.setStyleSheet("font-weight:bold; font-size:13px; color:#ffffff;")
        self.lbl_tp = t_lbl

        seg_box = QHBoxLayout()
        seg_box.setSpacing(2)
        group = QButtonGroup(self)
        group.setExclusive(True)
        for idx, (label, val) in enumerate((
            (tr("cheat.tp_mid"), "middle"),
            (tr("cheat.tp_ctrl_l"), "ctrl_left"),
            (tr("cheat.tp_right"), "right"),
        )):
            b = QPushButton(label, objectName="tpSeg")
            b.setCheckable(True)
            b.setChecked(idx == 0)
            b.setProperty("tpVal", val)
            b.setToolTip(tr("cheat.tp_mode_tip"))
            group.addButton(b, idx)
            seg_box.addWidget(b)

        hl.addWidget(ico)
        hl.addWidget(key)
        hl.addWidget(t_lbl, 1)
        hl.addLayout(seg_box)
        parent_layout.addWidget(row)
        return group

    def _set_controls_enabled(self, patchable: bool):
        for sw in (self.sw_god, self.sw_jump, self.sw_rapid, self.sw_reveal, self.sw_hud):
            sw.setEnabled(patchable)
        self.chk_hit.setEnabled(patchable)
        self.ed_hp.setEnabled(patchable)
        self.spn_rf.setEnabled(patchable)
        self.chk_timer.setEnabled(patchable)
        self.btn_splits.setEnabled(patchable)
        for b in self.tp_group.buttons():
            b.setEnabled(patchable)
        self.chk_aux.setEnabled(patchable)
        self.btn_gen_only.setEnabled(patchable)
        self.btn_launch.setEnabled(patchable)
        self.btn_saves.setEnabled(patchable)
        self.btn_override.setEnabled(patchable)
        self.runner_mode.setEnabled(patchable)

    # ---- Frameless Dragging ----
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= self.titlebar.height() + 4:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    # ---- Drag & Drop ----
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            p = Path(url.toLocalFile())
            if p.exists():
                if p.is_dir():
                    self.open_folder(p)
                else:
                    self.load_game(p)
                break

    # ---- Language Switching ----
    def _on_language_changed(self):
        code = self.cmb_lang.currentData() or "zh"
        set_lang(code)
        _save_user_config({"language": get_lang()})
        self.retranslate_ui()

    def retranslate_ui(self):
        self.cmb_lang.setToolTip(tr("common.lang_tooltip"))
        self.btn_help.setToolTip(tr("trainer.help_tip"))
        self.btn_inputs.setText(tr("trainer.keys_btn"))
        self.btn_inputs.setToolTip(tr("trainer.keys_tip"))
        self.btn_update.setText(tr("trainer.update_btn"))
        self.btn_update.setToolTip(tr("trainer.update_tip"))
        self.tab_trainer.setText(tr("tab.trainer"))
        self.tab_library.setText(tr("tab.library"))
        if not self._meta:
            self.lbl_game.setText(tr("trainer.drop_hint"))
            self.lbl_status.setText(tr("common.not_loaded"))
        else:
            self._update_status_line()
        self.btn_override.setToolTip(tr("trainer.override_tip"))
        self.btn_pick_file.setText(tr("trainer.open_file"))
        self.btn_pick_dir.setText(tr("trainer.open_dir"))
        self.btn_pick_dir.setToolTip(tr("trainer.open_dir_tip"))
        self.btn_folder_list.setText(tr("trainer.list_btn"))
        self.btn_folder_list.setToolTip(tr("trainer.list_tip"))

        self.lbl_god.setText(tr("cheat.god"))
        self.chk_hit.setText(tr("cheat.hit_count"))
        self.chk_hit.setToolTip(tr("cheat.hit_count_tip"))
        self.lbl_hp.setText(tr("cheat.hp"))
        self.ed_hp.setToolTip(tr("cheat.hp_tip"))
        self.sw_god.setToolTip(tr("cheat.god_tip"))

        self.key_tp.setToolTip(tr("cheat.tp_tip"))
        self.lbl_tp.setText(tr("cheat.tp"))
        for idx, key in enumerate(("cheat.tp_mid", "cheat.tp_ctrl_l", "cheat.tp_right")):
            b = self.tp_group.button(idx)
            if b is not None:
                b.setText(tr(key))
                b.setToolTip(tr("cheat.tp_mode_tip"))

        self.lbl_jump.setText(tr("cheat.inf_jump"))
        self.sw_jump.setToolTip(tr("cheat.default_state_tip", key_text="Ins"))
        self.lbl_rapid.setText(tr("cheat.rapid"))
        self.lbl_rf_rate.setText(tr("cheat.interval"))
        self.spn_rf.setSuffix(tr("cheat.frames"))
        self.spn_rf.setToolTip(tr("cheat.rapid_int_tip"))
        self.sw_rapid.setToolTip(tr("cheat.rapid_tip"))
        self.lbl_reveal.setText(tr("cheat.reveal"))
        self.sw_reveal.setToolTip(tr("cheat.default_state_tip", key_text="F3"))
        self.chk_timer.setText(tr("cheat.timer_f12"))
        self.chk_timer.setToolTip(tr("cheat.timer_tip"))
        self.btn_splits.setText(tr("cheat.splits_btn"))
        self.btn_splits.setToolTip(tr("cheat.splits_tip"))
        self.sw_hud.setToolTip(tr("cheat.hud_tip"))

        self.btn_reset_hit.setText(tr("live.reset_hit"))
        self.btn_reset_hit.setToolTip(tr("live.reset_hit_tip"))
        self.btn_spd_down.setToolTip(tr("live.spd_down_tip"))
        self.btn_spd_val.setToolTip(tr("live.spd_reset_tip"))
        self.btn_spd_up.setToolTip(tr("live.spd_up_tip"))
        self.btn_live_save.setText(tr("live.save_btn"))
        self.btn_live_save.setToolTip(tr("live.save_tip"))
        self.btn_live_load.setText(tr("live.load_btn"))
        self.btn_live_load.setToolTip(tr("live.load_tip"))
        self.btn_live_tp.setText(tr("live.tp_on") if self._live_tp_on else tr("live.tp_off"))
        self.btn_live_tp.setToolTip(tr("live.tp_tip"))
        self.chk_aux.setText(tr("live.copy_aux"))
        self.chk_aux.setToolTip(tr("live.copy_aux_tip"))
        with QSignalBlocker(self.runner_mode):
            for idx, key in enumerate(("runner.native", "runner.full", "runner.minimal")):
                if idx < self.runner_mode.count():
                    self.runner_mode.setItemText(idx, tr(key))
        self.runner_mode.setToolTip(tr("runner.mode_tip"))
        self.lbl_core_keys.setToolTip(tr("live.core_keys_tip"))
        self._refresh_core_key_hint()

        self.btn_gen_only.setText(tr("action.export"))
        self.btn_gen_only.setToolTip(tr("action.export_tip"))
        self.btn_launch.setText(tr("action.launch"))
        self.btn_saves.setText(tr("action.saves"))
        self.btn_saves.setToolTip(tr("action.saves_tip"))
        self.btn_inspector.setText(tr("action.rooms"))
        self.btn_inspector.setToolTip(tr("action.rooms_tip"))
        self.btn_open_out.setText(tr("common.dir"))

        connected = bool(self._active_live_pid())
        self.lbl_live_dot.setText(tr("live.connected") if connected else tr("live.standby"))
        if not connected:
            self.lbl_live_room.setText(tr("live.standby_hint"))

        self.library_hub.retranslate_ui()
        for win in (self._saves_win, self._inspector, self._splits_win):
            if win is not None:
                win.retranslate_ui()

    # ---- File / Folder Pickers ----
    def _pick_file(self):
        chosen, _ = QFileDialog.getOpenFileName(
            self, tr("dlg.open_game_title"), self._last_dir,
            tr("dlg.open_game_filter"),
        )
        if chosen:
            p = Path(chosen)
            self._last_dir = str(p.parent)
            _save_user_config({"last_dir": self._last_dir, "last_folder_root": self._folder_root})
            self.load_game(p)

    def _pick_dir(self):
        start = self._folder_root or self._last_dir
        chosen = QFileDialog.getExistingDirectory(self, tr("dlg.open_dir_title"), start)
        if chosen:
            p = Path(chosen)
            self._last_dir = str(p)
            self.open_folder(p)

    def _reopen_folder_list(self):
        if self._folder_games and self._folder_root:
            self._show_folder_dialog(self._folder_root, self._folder_games)
        elif self._folder_root and Path(self._folder_root).is_dir():
            self.open_folder(Path(self._folder_root))
        else:
            self._pick_dir()

    def open_folder(self, folder: Path):
        if self._scan_worker is not None or self._load_worker is not None:
            return
        self.btn_pick_file.setEnabled(False)
        self.btn_pick_dir.setEnabled(False)
        self.btn_folder_list.setEnabled(False)
        self._start_progress(tr("status.scanning_dir", name=folder.name), maximum=0, value=0)
        self._scan_worker = DirScanWorker(folder)
        self._scan_worker.progress.connect(lambda cur, tot, msg: self._update_progress(cur, msg, tot))
        self._scan_worker.finishedScan.connect(self._on_folder_scanned)
        self._scan_worker.failed.connect(self._on_folder_scan_failed)
        self._scan_worker.start()

    def _on_folder_scanned(self, root: str, games: list):
        # The result can reach the UI before QThread.run() returns.
        self._scan_worker.wait()
        self._scan_worker = None
        self.btn_pick_file.setEnabled(True)
        self.btn_pick_dir.setEnabled(True)
        self.btn_folder_list.setEnabled(True)
        self._finish_progress()

        if not games:
            self.lbl_status.setText(tr("status.no_games_in_dir"))
            QMessageBox.information(self, tr("dlg.no_games_title"), tr("dlg.no_games_body", root=root))
            return

        if len(games) == 1:
            self.load_game(Path(games[0]["path"]))
            return

        self._folder_root = root
        self._folder_games = games
        self.btn_folder_list.setVisible(True)
        _save_user_config({"last_dir": self._last_dir, "last_folder_root": self._folder_root})
        self.lbl_status.setText(tr("status.scanned_count", count=len(games)))
        self._show_folder_dialog(root, games)

    def _on_folder_scan_failed(self, msg: str):
        self._scan_worker.wait()
        self._scan_worker = None
        self.btn_pick_file.setEnabled(True)
        self.btn_pick_dir.setEnabled(True)
        self.btn_folder_list.setEnabled(True)
        self._finish_progress()
        self.lbl_status.setText(tr("status.scan_failed", msg=msg))
        QMessageBox.warning(self, tr("dlg.scan_failed_title"), msg)

    def _show_folder_dialog(self, root: str, games: list[dict]):
        dlg = FolderLibraryDialog(root, games, self)
        dlg.gameChosen.connect(self._on_folder_game_chosen)
        dlg.changeFolderRequested.connect(self._pick_dir)
        dlg.exec()

    def _on_folder_game_chosen(self, path: str, launch_now: bool):
        self._pending_launch_after_load = launch_now
        self.load_game(Path(path))

    def _refresh_core_key_hint(self):
        pause_txt = (
            tr("live.core_keys_pause", key=PAUSE_KEYS.get(self._pause_key, f"VK{self._pause_key}"))
            if self._pause_key else ""
        )
        self.lbl_core_keys.setText(tr("live.core_keys_fmt", pause_txt=pause_txt))

    def _open_help(self):
        HelpDialog(self, pause_key=self._pause_key).exec()

    def _open_inputs(self):
        dialog = InputDialog(self._input_settings, self, pause_key=self._pause_key)
        if dialog.exec():
            changed = (dialog.settings != self._input_settings or dialog.pause_key != self._pause_key)
            if _save_user_config({"input_settings": asdict(dialog.settings), "pause_key": dialog.pause_key}):
                self._input_settings = dialog.settings
                self._pause_key = dialog.pause_key
                self._refresh_core_key_hint()
                if changed and self._active_live_pid() and is_game_running(self._launched_pid):
                    self.lbl_status.setText(tr("status.keys_saved"))
            else:
                QMessageBox.warning(self, tr("dlg.keys_save_failed_title"), tr("dlg.keys_save_failed_body"))

    def _open_overrides(self):
        if not self._meta:
            return
        dlg = OverrideDialog(self._meta, self._overrides, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._overrides = dlg.values()
            self._update_status_line()

    def load_game(self, path: Path):
        if self._load_worker is not None:
            return
        self._start_progress(tr("status.loading_file", name=path.name), maximum=0, value=0)
        self.btn_pick_file.setEnabled(False)
        self.btn_pick_dir.setEnabled(False)
        self.btn_folder_list.setEnabled(False)
        self.btn_open_out.setVisible(False)
        self._load_worker = LoadWorker(self._cache, path)
        self._load_worker.progress.connect(lambda v, t: self._update_progress(v, t, 100))
        self._load_worker.loaded.connect(self._on_loaded)
        self._load_worker.failed.connect(self._on_load_failed)
        self._load_worker.start()

    def _on_loaded(self, entry, meta: dict):
        if self._load_worker is not None:
            self._load_worker.wait()
        self._load_worker = None
        self.btn_pick_file.setEnabled(True)
        self.btn_pick_dir.setEnabled(True)
        self.btn_folder_list.setEnabled(True)
        self._finish_progress()

        new_key = str(entry.source.path.resolve())
        if new_key != self._last_patch_key:
            self._last_patch_dir = None
            self._last_patch_key = None
            self.btn_open_out.setVisible(False)
        else:
            self.btn_open_out.setVisible(bool(self._last_patch_dir))

        new_game = new_key != self._current_game_key()
        self._entry = entry
        self._meta = meta
        if new_game:
            self._live_slot = 1
            self.lbl_live_slot.setText("SL#1")
        gm8_patchable = bool(meta["can_patch"] and entry.source.engine in GM8)
        requires_native = bool(gm8_patchable and meta.get("capabilities", {}).get("requires_native_runner"))
        runner_available = gm8_patchable and opengmk.runner_path().is_file()
        default_runner = False if requires_native else runner_available
        if new_game or not runner_available:
            with QSignalBlocker(self.runner_mode):
                self.runner_mode.setCurrentIndex(self.runner_mode.findData(default_runner))
        # 默认隐藏模式切换，避免让用户做技术选择；仅在启动失败切入应急模式或检测到原生核心扩展时显露以便切回。
        self.runner_mode.setVisible(gm8_patchable and self.runner_mode.currentData() is not True)
        self._overrides = {"player": None, "kill_script": None, "save": None}

        tag = InspectorWindow._engine_tag(meta)
        if meta.get("upx"):
            tag += "+UPX"
        self.lbl_badge.setText(tag)
        self.lbl_badge.setProperty("warn", not meta["can_patch"])
        self.lbl_badge.style().unpolish(self.lbl_badge)
        self.lbl_badge.style().polish(self.lbl_badge)

        self.lbl_game.setText(meta["name"])
        warnings = meta.get("capabilities", {}).get("warnings", [])
        self.lbl_game.setToolTip("\n".join([meta["path"], *warnings]))

        # Unlock ALL features for both GM8 and GMS VM games!
        self._set_controls_enabled(bool(meta["can_patch"]))

        self.btn_inspector.setEnabled(bool(meta["can_export"]))
        self._update_status_line()

        if self._inspector is not None and self._inspector.isVisible() and meta["can_export"]:
            self._inspector.load_entry(entry)
        if self._saves_win is not None:
            if meta["can_patch"]:
                self._load_saves_window()
            elif self._saves_win.isVisible():
                self._saves_win.hide()
        if self._splits_win is not None:
            if meta["can_patch"]:
                self._splits_win.load_game(meta["name"], self._resolve_sl_dir())
            elif self._splits_win.isVisible():
                self._splits_win.hide()
        live = bool(self._active_live_pid())
        self._set_live_connected(live)
        if live:
            self._state_mtime = -1

        if new_game:
            self._maybe_show_protected_notice(entry, new_key)
        if self._pending_launch_after_load:
            self._pending_launch_after_load = False
            if meta["can_patch"]:
                self._run_patch(launch=True)
            else:
                QMessageBox.information(
                    self,
                    tr("dlg.view_only_title"),
                    tr_backend(meta.get("status") or "") or tr("dlg.view_only_default"),
                )

    def _on_load_failed(self, msg: str):
        self._load_worker.wait()
        self._load_worker = None
        self._pending_launch_after_load = False
        self.btn_pick_file.setEnabled(True)
        self.btn_pick_dir.setEnabled(True)
        self.btn_folder_list.setEnabled(True)
        self._finish_progress()
        shown = tr_backend(msg)
        self.lbl_status.setText(tr("common.failed_msg", msg=shown))
        QMessageBox.warning(self, tr("dlg.load_failed_title"), shown)

    def _update_status_line(self):
        if not self._meta:
            return
        if not self._meta["can_patch"]:
            text = tr_backend(self._meta.get("status") or "") or tr("dlg.view_only_title")
            self.lbl_status.setText(text)
            self.lbl_status.setToolTip(text)
            return
        m = self._meta["matches"]
        objs = {o["index"]: o["name"] for o in self._meta["objects"]}
        scrs = {s["index"]: s["name"] for s in self._meta["scripts"]}
        p = objs.get(self._overrides["player"]) if self._overrides["player"] is not None else (
            m["player_objects"][0] if m["player_objects"] else (m["world_objects"][0] if m["world_objects"] else "-")
        )
        k = scrs.get(self._overrides["kill_script"]) if self._overrides["kill_script"] is not None else (
            m["kill_scripts"][0] if m["kill_scripts"] else ("col" if m["kill_events"] else "-")
        )
        r = self._meta["resources"]
        caps = self._meta.get("capabilities", {})
        native_note = ""
        tooltip_extra = ""
        if caps.get("requires_native_runner") and self.runner_mode.currentData() is False:
            native_note = tr("status.native_ext_badge")
            dlls = ", ".join(caps.get("native_runner_dlls") or ())
            tooltip_extra = tr("status.native_ext_note", dlls=dlls)
        text = tr("status.meta_summary", rooms=r["rooms"], objects=r["objects"], p=p, k=k, native_note=native_note)
        self.lbl_status.setText(text)
        self.lbl_status.setToolTip(text + tooltip_extra)

    def _full_state(self) -> bool:
        return bool(self._entry and self._entry.source.engine in GM8 and self.runner_mode.currentData())

    def _safe_minimal(self) -> bool:
        return self._full_state() and self.runner_mode.currentData() == "minimal"

    def _on_runner_mode_changed(self):
        live = self._active_live_pid()
        self._set_live_connected(bool(live))
        if live:
            self._state_mtime = -1
        if self._saves_win is not None and self._entry is not None:
            self._load_saves_window()
        if self._splits_win is not None and self._meta:
            self._splits_win.load_game(self._meta["name"], self._resolve_sl_dir())

    def _current_game_key(self) -> str:
        return str(self._entry.source.path.resolve()) if self._entry is not None else ""

    def _current_hp_max(self) -> int:
        txt = self.ed_hp.text().strip()
        if not txt:
            return 0
        try:
            return max(0, min(999, int(txt)))
        except ValueError:
            return 0

    def _build_config(self, start_room=None, start_x=None, start_y=None, start_tl_pos=None,
                      start_slot=None, start_tl_index=None) -> CheatConfig:
        checked_tp = self.tp_group.checkedButton()
        tp = checked_tp.property("tpVal") if checked_tp else "middle"
        return CheatConfig(
            god=self.sw_god.isChecked(),
            hit_count=self.chk_hit.isChecked(),
            hp_max=self._current_hp_max(),
            tp=tp,
            inf_jump=self.sw_jump.isChecked(),
            reveal=self.sw_reveal.isChecked(),
            rapid_fire=self.sw_rapid.isChecked(),
            rf_interval=int(self.spn_rf.value()),
            hud=self.sw_hud.isChecked(),
            timer=self.chk_timer.isChecked(),
            start_room=start_room,
            start_x=start_x,
            start_y=start_y,
            start_tl_pos=start_tl_pos,
            start_slot=start_slot,
            start_tl_index=start_tl_index,
            player_override=self._overrides["player"],
            kill_override=self._overrides["kill_script"],
            save_override=self._overrides["save"],
            inputs=self._input_settings,
            pause_key=self._pause_key,
            full_state=self._full_state(),
            safe_minimal=self._safe_minimal(),
        )

    def _run_patch(self, *, launch: bool, start_room=None, start_x=None, start_y=None,
                   start_tl_pos=None, start_slot=None, start_tl_index=None):
        if not self._entry or self._patch_worker is not None:
            return
        if launch and self._full_state() and self._active_live_pid() and is_game_running(self._launched_pid):
            self.lbl_status.setText(tr("status.full_running"))
            return
        self.btn_launch.setEnabled(False)
        self.btn_gen_only.setEnabled(False)
        self.runner_mode.setEnabled(False)
        self._start_progress(tr("status.generating_patch"), maximum=100, value=10)
        cfg = self._build_config(
            start_room=start_room, start_x=start_x, start_y=start_y,
            start_tl_pos=start_tl_pos, start_slot=start_slot, start_tl_index=start_tl_index,
        )
        if not launch:
            cfg = replace(cfg, full_state=False, safe_minimal=False)
        self._patch_worker = PatchWorker(self._entry, cfg, self.chk_aux.isChecked(), launch)
        self._patch_worker.progress.connect(lambda v, t: self._update_progress(v, t, 100))
        self._patch_worker.finishedOk.connect(self._on_patch_ok)
        self._patch_worker.failed.connect(self._on_patch_fail)
        self._patch_worker.start()

    def _on_patch_ok(self, game_key: str, out_dir: str, exe_path: str, launched: bool, pid: int, live_sl_dir: str):
        self._patch_worker.wait()
        full_state = self._patch_worker._config.full_state
        safe_minimal = self._patch_worker._config.safe_minimal
        start_slot = self._patch_worker._config.start_slot
        launched_inputs = self._patch_worker._config.inputs
        launched_pause_key = self._patch_worker._config.pause_key
        started_at = self._patch_worker.started_at
        vm_slots = self._patch_worker._entry.source.engine.startswith("gms_")
        process = self._patch_worker.process
        self._patch_worker = None
        can_patch = bool(self._meta and self._meta.get("can_patch"))
        self.btn_launch.setEnabled(can_patch)
        self.btn_gen_only.setEnabled(can_patch)
        self.runner_mode.setEnabled(can_patch)
        self._finish_progress()
        if game_key == self._current_game_key():
            self._last_patch_dir = out_dir
            self._last_patch_full_state = full_state
            self._last_patch_safe_minimal = safe_minimal
            self._last_patch_key = game_key
            self.btn_open_out.setVisible(True)
            name = Path(exe_path).name if exe_path else Path(out_dir).name
            self.lbl_status.setText(tr("status.launched" if launched else "status.exported", name=name))
        if launched and pid > 0:
            self._start_live_capture(pid, Path(live_sl_dir), game_key, full_state=full_state,
                                     vm_slots=vm_slots, safe_minimal=safe_minimal,
                                     start_slot=start_slot)
            self._launched_process = process
            self._launch_started_at = started_at
            self._launched_inputs = launched_inputs
            self._launched_pause_key = launched_pause_key
        if game_key == self._current_game_key() and self._saves_win is not None and self._saves_win.isVisible():
            self._load_saves_window()

    @staticmethod
    def _scan_slot_mtimes(sl_dir: Path | None) -> dict[int, int]:
        mtimes: dict[int, int] = {}
        if sl_dir is None or not sl_dir.is_dir():
            return mtimes
        try:
            for entry in os.scandir(sl_dir):
                name = entry.name
                if name.startswith("s") and name.endswith(".txt") and name[1:-4].isdigit():
                    slot = int(name[1:-4])
                    if 1 <= slot <= 50:
                        mtimes[slot] = entry.stat().st_mtime_ns
        except OSError:
            pass
        return mtimes

    def _active_live_pid(self) -> int | None:
        if (self._launched_pid and self._launched_game_key == self._current_game_key()
                and self._launched_full_state == self._full_state()
                and self._launched_safe_minimal == self._safe_minimal()):
            return self._launched_pid
        return None

    def _set_live_connected(self, connected: bool):
        for b in self._live_ctrl_buttons:
            slot_control = b in (self.btn_sl_prev, self.btn_sl_next, self.btn_live_save, self.btn_live_load)
            b.setEnabled(connected and (slot_control or not self._safe_minimal()))
        if connected:
            self.lbl_live_dot.setText(tr("live.connected"))
            self.lbl_live_dot.setStyleSheet(
                "font-family:Consolas,monospace; font-size:11px; font-weight:bold; color:#6df2e6;"
            )
            self.lbl_live_room.setText(tr("live.connected_hint"))
        else:
            self.lbl_live_dot.setText(tr("live.standby"))
            self.lbl_live_dot.setStyleSheet(
                "font-family:Consolas,monospace; font-size:11px; font-weight:bold; color:#7a829e;"
            )
            self.lbl_live_room.setText(tr("live.standby_hint"))
            self.lbl_live_hit.setText("HIT 0")
            self.btn_spd_val.setText("1x")
            self.lbl_live_slot.setText(f"SL#{self._live_slot}")

    def _set_live_slot(self, slot: int, *, push: bool = False, sync_saves: bool = True):
        self._live_slot = max(1, min(50, int(slot)))
        self.lbl_live_slot.setText(f"SL#{self._live_slot}")
        if sync_saves and self._saves_win is not None:
            self._saves_win.set_active_slot(self._live_slot)
        if push:
            self._push_live_cmd(field="sl_slot")

    def _start_live_capture(self, pid: int, sl_dir: Path, game_key: str, *, full_state=False, vm_slots=False,
                            safe_minimal=False, start_slot: int | None = None):
        self._launched_full_state = full_state
        self._launched_safe_minimal = safe_minimal
        self._launched_vm_slots = vm_slots
        self._launched_pid = pid
        self._launched_sl_dir = sl_dir
        self._launched_game_key = game_key
        self._slot_mtimes = self._scan_slot_mtimes(sl_dir)
        self._state_mtime = -1
        self._last_live_load = None
        self._cmd_seq = 0
        self._live_tp_on = True
        self._live_speed_idx = 2
        if start_slot is not None:
            target_slot = max(1, min(50, int(start_slot)))
        elif game_key == self._current_game_key():
            target_slot = max(1, min(50, int(self._live_slot)))
        else:
            target_slot = 1
        self._live_slot = target_slot
        self.lbl_live_slot.setText(f"SL#{target_slot}")
        self._poll_ticks = 0
        self._live_has_ack = None
        self._live_cmd_active = None
        self._live_cmd_queue.clear()
        self._set_live_connected(bool(self._active_live_pid()))
        if self._saves_win is not None and game_key == self._current_game_key():
            self._saves_win.set_active_slot(target_slot)
        if start_slot is None and target_slot != 1:
            self._push_live_cmd(field="sl_slot")
        if not self._shot_timer.isActive():
            self._shot_timer.start()

    def _current_tp_mode_idx(self) -> int:
        checked_tp = self.tp_group.checkedButton()
        tp = checked_tp.property("tpVal") if checked_tp else "middle"
        return {"middle": 0, "ctrl_left": 1, "right": 2}.get(tp, 0)

    def _send_live_hp(self):
        if self.ed_hp.isModified():
            self.ed_hp.setModified(False)
            self._push_live_cmd(field="hp_max")

    def _push_live_cmd(self, act: int = 0, a1: int = -1, a2: int = -1, a3: int = -1,
                       a4: int = 0, a5: int = -1, a6: int = -1, *, field: str | None = None) -> bool:
        if self._syncing_from_game:
            return False
        if not self._active_live_pid() or not self._launched_sl_dir:
            return False
        self._cmd_seq += 1
        lines = [
            str(int(self.sw_god.isChecked())),
            str(int(self.chk_hit.isChecked())),
            str(self._current_hp_max()),
            str(int(self._live_tp_on)),
            str(self._current_tp_mode_idx()),
            str(int(self.sw_jump.isChecked())),
            str(int(self.sw_rapid.isChecked())),
            str(int(self.sw_reveal.isChecked())),
            str(int(self.sw_hud.isChecked())),
            str(int(self.chk_timer.isChecked())),
            str(int(self._live_speed_idx)),
            str(int(self._live_slot)),
            str(int(act)),
            str(int(a1)),
            str(int(a2)),
            str(int(a3)),
            str(int(a4)),
            str(int(a5)),
            str(int(a6)),
            str(int(self.spn_rf.value())),
        ]
        self._live_cmd_queue.append((self._cmd_seq, field, lines))
        return self._flush_live_cmd()

    def _flush_live_cmd(self) -> bool:
        if not self._live_cmd_queue or self._live_cmd_active is not None:
            return True
        seq, field, lines = self._live_cmd_queue[0]
        sl_dir = self._launched_sl_dir
        payload = [str(seq), *lines]
        if self._live_has_ack is not False:
            mask = 0 if field is None else 1 << LIVE_OPTION_FIELDS.index(field)
            payload.extend(("-1", str(mask)))
        try:
            sl_dir.mkdir(parents=True, exist_ok=True)
            tmp = sl_dir / ".cmd.tmp"
            tmp.write_text("\n".join(payload) + "\n", encoding="ascii")
            os.replace(tmp, sl_dir / "cmd.txt")
        except OSError:
            return False
        self._live_cmd_queue.popleft()
        self._live_cmd_active = (seq, field)
        return True

    def _step_live_speed(self, delta: int):
        self._set_live_speed(max(0, min(4, self._live_speed_idx + delta)))

    def _set_live_speed(self, idx: int):
        self._live_speed_idx = max(0, min(4, int(idx)))
        labels = ("0.25x", "0.5x", "1x", "2x", "4x")
        self.btn_spd_val.setText(labels[self._live_speed_idx])
        self._push_live_cmd(field="speed_idx")

    def _step_live_slot(self, delta: int):
        self._set_live_slot((self._live_slot - 1 + delta) % 50 + 1, push=True)

    def _on_live_tp_toggled(self, checked: bool):
        self._live_tp_on = bool(checked)
        self.btn_live_tp.setText(tr("live.tp_on") if checked else tr("live.tp_off"))
        self._push_live_cmd(field="tp_on")

    def _apply_live_state(self, state_path: Path, *, show=True):
        try:
            st = state_path.stat()
            if st.st_mtime_ns == self._state_mtime:
                return
            lines = state_path.read_text(encoding="utf-8", errors="replace").splitlines()
            if len(lines) < 2:
                return
            nums = [int(round(float({"true": "1", "false": "0"}.get(x.lower(), x))))
                    for x in lines[0].split()]
            if len(nums) < 16:
                return
            self._state_mtime = st.st_mtime_ns
        except (OSError, ValueError, OverflowError):
            return

        self._live_has_ack = len(nums) >= 25
        if self._live_has_ack:
            ack = nums[24]
            self._cmd_seq = max(self._cmd_seq, ack)
            if self._live_cmd_active is not None and ack >= self._live_cmd_active[0]:
                self._live_cmd_active = None
        if not show:
            return
        pending = {field for _, field, _ in self._live_cmd_queue}
        if self._live_cmd_active is not None:
            pending.add(self._live_cmd_active[1])

        (god, hit_on, hits, hp, hp_max, tp_on, tp_mode, jump, rapid, reveal,
         hud, timer, speed_idx, sl_slot, _room_id, room_spd) = nums[:16]
        rf_int = nums[16] if len(nums) >= 17 else self.spn_rf.value()
        tl_prog = nums[17] if len(nums) >= 18 else -1
        t_total_cs = nums[18] if len(nums) >= 19 else 0
        t_room_cs = nums[19] if len(nums) >= 20 else 0
        room_name = lines[1].strip() or f"Room #{_room_id}"
        if len(nums) >= 23:
            load_update = tuple(nums[20:23])
            if load_update != self._last_live_load:
                self._last_live_load = load_update
                _, load_slot, result = load_update
                slot_keys = {
                    1: "status.slot_waiting_stage",
                    2: "status.slot_loaded",
                    3: "status.slot_partial",
                    4: "status.slot_empty",
                    5: "status.slot_mismatch",
                    6: "status.slot_pos",
                    7: "status.slot_boss",
                    8: "status.slot_phase",
                    9: "status.slot_endurance",
                    10: "status.slot_save_fail",
                    11: "status.slot_gms_loaded",
                }
                if result in slot_keys:
                    self.lbl_status.setText(tr(slot_keys[result], slot=load_slot))

        self._syncing_from_game = True
        try:
            for widget, field, value in (
                (self.sw_god, "god", god), (self.chk_hit, "hit_on", hit_on),
                (self.sw_jump, "jump", jump), (self.sw_rapid, "rapid", rapid),
                (self.sw_reveal, "reveal", reveal), (self.sw_hud, "hud", hud),
                (self.chk_timer, "timer", timer),
            ):
                if field not in pending:
                    widget.setChecked(bool(value))
            if "hp_max" not in pending and not self.ed_hp.isModified():
                want_hp = str(hp_max) if hp_max > 0 else ""
                if self.ed_hp.text() != want_hp:
                    self.ed_hp.setText(want_hp)
            if "rf_int" not in pending and 1 <= rf_int <= 60 and self.spn_rf.value() != rf_int:
                self.spn_rf.setValue(rf_int)
            tp_btn = self.tp_group.button(tp_mode)
            if "tp_mode" not in pending and tp_btn is not None and not tp_btn.isChecked():
                tp_btn.setChecked(True)
            if "tp_on" not in pending:
                self._live_tp_on = bool(tp_on)
                self.btn_live_tp.setChecked(self._live_tp_on)
                self.btn_live_tp.setText(tr("live.tp_on") if self._live_tp_on else tr("live.tp_off"))
            if "speed_idx" not in pending:
                self._live_speed_idx = max(0, min(4, speed_idx))
                labels = ("0.25x", "0.5x", "1x", "2x", "4x")
                self.btn_spd_val.setText(labels[self._live_speed_idx])
            if "sl_slot" not in pending:
                self._set_live_slot(sl_slot, push=False)

            hp_str = f"HP {hp}/{hp_max}" if hp_max > 0 else "HP ∞"
            self.lbl_live_hit.setText(f"HIT {hits} · {hp_str}")
            short_rm = room_name if len(room_name) <= 15 else room_name[:14] + "…"
            tl_part = f" · TL:{tl_prog}" if tl_prog >= 0 else ""
            self.lbl_live_room.setText(f"{short_rm} · {room_spd}fps{tl_part}")
            self.lbl_live_room.setToolTip(
                tr("status.live_room_tip", room_name=room_name, room_id=_room_id, room_spd=room_spd)
                + (tr("status.live_tl_tip", tl_prog=tl_prog) if tl_prog >= 0 else "")
            )
        finally:
            self._syncing_from_game = False

        if self._splits_win is not None:
            self._splits_win.update_from_game(
                bool(timer), t_total_cs / 100.0, t_room_cs / 100.0, _room_id, room_name
            )

    def _show_launch_failure(self, status: int, log_path: Path | None):
        self.lbl_status.setText(tr("dlg.startup_exit_title"))
        message = (opengmk.diagnose_runner_log(log_path, status) if log_path
                   else tr("dlg.startup_exit_msg", status=status))
        dialog = QMessageBox(QMessageBox.Icon.Warning, tr("dlg.startup_abort_status"), message, parent=self)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.addButton(tr("common.close"), QMessageBox.ButtonRole.RejectRole)
        minimal_btn = None
        fallback = None
        orig_btn = None
        if log_path:
            if not self._launched_safe_minimal:
                minimal_btn = dialog.addButton(tr("dlg.retry_minimal"), QMessageBox.ButtonRole.ActionRole)
            fallback = dialog.addButton(tr("dlg.retry_native"), QMessageBox.ButtonRole.ActionRole)
            dialog.setInformativeText(tr("dlg.retry_hint_compat"))
        else:
            dialog.setInformativeText(tr("dlg.retry_hint_orig"))
        if self._entry is not None and self._entry.source.path.is_file():
            orig_btn = dialog.addButton(tr("dlg.launch_original"), QMessageBox.ButtonRole.ActionRole)
        dialog.exec()
        clicked = dialog.clickedButton()
        if minimal_btn is not None and clicked is minimal_btn:
            self.runner_mode.setCurrentIndex(self.runner_mode.findData("minimal"))
            self.runner_mode.setVisible(True)
            self._run_patch(launch=True)
        elif fallback is not None and clicked is fallback:
            self.runner_mode.setCurrentIndex(self.runner_mode.findData(False))
            self.runner_mode.setVisible(True)
            self._run_patch(launch=True)
        elif orig_btn is not None and clicked is orig_btn:
            try:
                src = self._entry.source.path
                subprocess.Popen([str(src)], cwd=str(src.parent))
            except OSError as exc:
                QMessageBox.warning(self, tr("dlg.cannot_launch_orig"), str(exc))

    def _poll_live_saves(self):
        if not self._launched_pid or not self._launched_sl_dir:
            self._shot_timer.stop()
            return
        self._poll_ticks += 1
        status = self._launched_process.poll() if self._launched_process is not None else None
        if status is not None or (self._poll_ticks % 10 == 0 and not is_game_running(self._launched_pid)):
            early = self._launch_started_at is not None
            active = self._active_live_pid()
            full_state = self._launched_full_state
            log_path = self._launched_sl_dir / "runner.log"
            self._launched_process = None
            self._launch_started_at = None
            self._launched_pid = None
            self._shot_timer.stop()
            self._set_live_connected(False)
            if self._saves_win is not None:
                self._saves_win.set_live_pid(None)
            if active and status is not None:
                if early:
                    self._show_launch_failure(status, log_path if full_state else None)
                elif status != 0:
                    self.lbl_status.setText(tr("status.runtime_exit"))
                    if full_state:
                        self.lbl_status.setToolTip(opengmk.diagnose_runner_log(log_path, status))
            return
        if self._live_has_ack is False and not (self._launched_sl_dir / "cmd.txt").exists():
            self._live_cmd_active = None
        # 1. Pull real-time state from game -> update TrainerWindow switches & counters
        st_path = self._launched_sl_dir / "state.txt"
        active = bool(self._active_live_pid())
        self._apply_live_state(st_path, show=active)
        if self._launch_started_at is not None:
            if self._state_mtime >= 0:
                self._launch_started_at = None
                if active and self.lbl_status.text() in (LAUNCH_WAITING_STATUS, tr("live.waiting_first_sync")):
                    self.lbl_status.setText(tr("status.game_connected"))
                    self.lbl_status.setToolTip("")
            elif active and monotonic() - self._launch_started_at >= LAUNCH_IPC_TIMEOUT:
                self.lbl_status.setText(tr("live.waiting_first_sync"))
                self.lbl_status.setToolTip(tr("status.no_window_hint"))
        self._flush_live_cmd()
        if self._launched_full_state:
            return
        # GMS writes its own preview. Capture native GM8 saves externally.
        current = self._scan_slot_mtimes(self._launched_sl_dir)
        captured_any = False
        for slot, mtime in current.items():
            if mtime != self._slot_mtimes.get(slot):
                self._slot_mtimes[slot] = mtime
                if self._launched_vm_slots or capture_game_screenshot(
                        self._launched_pid, self._launched_sl_dir / f"s{slot}.png"):
                    captured_any = True
        for stale in list(self._slot_mtimes):
            if stale not in current:
                del self._slot_mtimes[stale]
        if captured_any and self._saves_win is not None and self._saves_win.isVisible():
            if self._saves_win._sl_dir == self._launched_sl_dir:
                self._saves_win.refresh(force=True)

    def _on_patch_fail(self, msg: str):
        self._patch_worker.wait()
        self._patch_worker = None
        can_patch = bool(self._meta and self._meta.get("can_patch"))
        self.btn_launch.setEnabled(can_patch)
        self.btn_gen_only.setEnabled(can_patch)
        self.runner_mode.setEnabled(can_patch)
        self._finish_progress()
        shown = tr_backend(msg)
        self.lbl_status.setText(tr("common.failed_msg", msg=shown))
        QMessageBox.warning(self, tr("common.failed"), shown)

    def _open_patch_dir(self):
        if self._last_patch_dir and Path(self._last_patch_dir).is_dir():
            os.startfile(self._last_patch_dir, "explore")

    def _resolve_sl_dir(self) -> Path:
        if self._entry is not None:
            full_state = self._full_state()
            safe_minimal = self._safe_minimal()
            if (self._last_patch_dir and self._last_patch_key == self._current_game_key()
                    and self._last_patch_full_state == full_state
                    and self._last_patch_safe_minimal == safe_minimal):
                out = Path(self._last_patch_dir)
            else:
                out = _patch_output(self._entry, full_state, safe_minimal)
            return _live_save_dir(self._entry, out)
        if self._last_patch_dir:
            return Path(self._last_patch_dir) / "iw_sl"
        return Path.cwd() / "iw_sl"

    def _open_splits(self):
        if not self._entry or not self._meta:
            return
        if self._splits_win is None:
            self._splits_win = SplitsWindow()
            self._splits_win.toggleTimerRequested.connect(self._on_splits_toggle)
            self._splits_win.resetTimerRequested.connect(lambda: self._push_live_cmd(act=3))
        self._splits_win.load_game(self._meta["name"], self._resolve_sl_dir())
        self._splits_win.show()
        self._splits_win.raise_()
        self._splits_win.activateWindow()

    def _on_splits_toggle(self, want_on: bool):
        self.chk_timer.setChecked(bool(want_on))

    def _load_saves_window(self):
        self._saves_win.load_game(self._entry, self._resolve_sl_dir(), live_pid=self._active_live_pid(),
                                  full_state=self._full_state(), active_slot=self._live_slot)

    def _open_saves(self):
        if not self._entry or not self._meta:
            return
        if self._saves_win is None:
            self._saves_win = SavesWindow()
            self._saves_win.activeSlotChanged.connect(self._select_slot_from_saves)
            self._saves_win.saveSlotRequested.connect(self._save_from_saves)
            self._saves_win.playSlotRequested.connect(self._play_from_saves)
            self._saves_win.playPhaseRequested.connect(
                lambda room, frame, timeline: self._play_from_inspector(room, -1, -1, frame, timeline))
        self._load_saves_window()
        self._saves_win.show()
        self._saves_win.raise_()
        self._saves_win.activateWindow()

    def _select_slot_from_saves(self, slot: int, game_key: str):
        if game_key and game_key != self._current_game_key():
            return
        self._set_live_slot(slot, push=True, sync_saves=False)
        self.lbl_status.setText(tr("status.quick_slot_set", slot=f"{self._live_slot:02d}"))

    def _open_inspector(self):
        if not self._entry or not self._meta or not self._meta["can_export"]:
            return
        if self._inspector is None:
            self._inspector = InspectorWindow()
            self._inspector.playRequested.connect(self._play_from_inspector)
        self._inspector.load_entry(self._entry)
        self._inspector.show()
        self._inspector.raise_()
        self._inspector.activateWindow()

    def _save_from_saves(self, slot: int, game_key: str):
        if not self._entry or not self._meta or not self._meta["can_patch"]:
            return
        if game_key and game_key != self._current_game_key():
            return
        self._set_live_slot(slot, push=False)
        live_pid = self._active_live_pid()
        if live_pid and is_game_running(live_pid):
            sent = self._push_live_cmd(act=4, field="sl_slot")
            self.lbl_status.setText(tr("status.cmd_save_sent", slot=slot) if sent else tr("status.cmd_write_fail"))
            if sent and self._saves_win is not None:
                QTimer.singleShot(500, lambda: self._saves_win and self._saves_win.refresh(force=True))

    def _play_from_saves(self, slot: int, game_key: str):
        if not self._entry or not self._meta or not self._meta["can_patch"]:
            return
        if game_key and game_key != self._current_game_key():
            return
        self._set_live_slot(slot, push=False)
        live_pid = self._active_live_pid()
        if live_pid and is_game_running(live_pid):
            sent = self._push_live_cmd(act=5, field="sl_slot")
            self.lbl_status.setText(tr("status.cmd_load_sent", slot=slot) if sent else tr("status.cmd_write_fail"))
            return
        self._run_patch(launch=True, start_slot=slot)

    def _play_from_inspector(self, room_idx: int, x: int, y: int, tl_pos: int, tl_index: int = -1):
        if not self._meta or not self._meta["can_patch"]:
            QMessageBox.information(
                self, tr("common.tip"),
                tr_backend(self._meta.get("status") or "") if self._meta else tr("dlg.unsupported_launch"),
            )
            return
        live_pid = self._active_live_pid()
        if room_idx >= 0 and live_pid and is_game_running(live_pid):
            sent = self._push_live_cmd(act=1, a1=room_idx, a2=x, a3=y, a4=0, a5=tl_pos, a6=tl_index)
            stale = (
                self._launched_inputs is not None
                and (self._launched_inputs != self._input_settings or self._launched_pause_key != self._pause_key)
            )
            suffix = tr("status.keys_restart_suffix") if sent and stale else ""
            self.lbl_status.setText(
                tr("status.cmd_room_sent", room_idx=room_idx, suffix=suffix) if sent else tr("status.cmd_write_fail")
            )
            return
        sr = room_idx if room_idx >= 0 else None
        sx = x if x >= 0 else None
        sy = y if y >= 0 else None
        stl = tl_pos if tl_pos >= 0 else None
        tid = tl_index if tl_index >= 0 else None
        self._run_patch(launch=True, start_room=sr, start_x=sx, start_y=sy, start_tl_pos=stl, start_tl_index=tid)

    def closeEvent(self, event):
        self._shot_timer.stop()
        self.library_hub.shutdown()
        for worker in (self._scan_worker, self._load_worker, self._patch_worker, self._update_worker):
            if worker is not None:
                worker.wait(1500)
        if self._inspector is not None:
            self._inspector.close()
        if self._saves_win is not None:
            self._saves_win.close()
        if self._splits_win is not None:
            self._splits_win.close()
        super().closeEvent(event)
