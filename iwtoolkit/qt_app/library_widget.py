"""Retro-pixel online game library browser & downloader (Fangame Archive & Delicious Fruit)."""

from __future__ import annotations

import os
from pathlib import Path
import threading
import webbrowser

from PySide6.QtCore import QObject, Qt, QSize, Signal
from PySide6.QtGui import QDoubleValidator, QGuiApplication, QIntValidator, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QProgressBar,
    QPushButton, QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QVBoxLayout, QWidget,
)

from .. import online
from .i18n import tr
from .pixel_art import pixel_icon, pixel_pixmap


def _fmt_bytes(num: int) -> str:
    if num <= 0:
        return "—"
    if num < 1024:
        return f"{num} B"
    if num < 1024 * 1024:
        return f"{num / 1024:.1f} KB"
    if num < 1024 * 1024 * 1024:
        return f"{num / (1024 * 1024):.1f} MB"
    return f"{num / (1024 * 1024 * 1024):.2f} GB"


def _fmt_speed(bps: float) -> str:
    if bps <= 0:
        return "0 KB/s"
    if bps < 1024 * 1024:
        return f"{bps / 1024:.0f} KB/s"
    return f"{bps / (1024 * 1024):.2f} MB/s"


def _fmt_eta(seconds: float) -> str:
    if seconds <= 0 or seconds > 36000:
        return "—"
    sec = int(round(seconds))
    if sec < 60:
        return f"{sec}s"
    mins, rem = divmod(sec, 60)
    if mins < 60:
        return f"{mins}m{rem:02d}s"
    hrs, mins = divmod(mins, 60)
    return f"{hrs}h{mins:02d}m"


def _shorten_path(path: Path, max_len: int = 34) -> str:
    text = str(path)
    if len(text) <= max_len:
        return text
    parts = path.parts
    if len(parts) >= 2:
        tail = os.path.join(*parts[-2:])
        if len(tail) + 4 <= max_len:
            return f"…\\{tail}"
    return "…" + text[-(max_len - 1):]


def _parse_opt_float(edit: QLineEdit) -> float | None:
    text = edit.text().strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _parse_opt_int(edit: QLineEdit) -> int | None:
    text = edit.text().strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _rating_colors(rating: float | None) -> tuple[str, str, str]:
    """Return (bg, fg, border) for a 0..10 rating badge."""
    if rating is None:
        return ("#f3efe8", "#8c847a", "#dfd8cc")
    if rating >= 8.0:
        return ("#ebf5ee", "#2f7d4b", "#b8ddc4")
    if rating >= 6.0:
        return ("#faf2e4", "#9e5c10", "#e4c796")
    return ("#f3eef8", "#6f4e8c", "#d6c5e6")


def _diff_colors(diff: float | None) -> tuple[str, str, str]:
    """Return (bg, fg, border) for a 0..100 difficulty badge."""
    if diff is None:
        return ("#f3efe8", "#8c847a", "#dfd8cc")
    if diff >= 70.0:
        return ("#faecef", "#b5283d", "#e4b6be")
    if diff >= 35.0:
        return ("#faf2e4", "#9e5c10", "#e4c796")
    return ("#edf4f7", "#2e6d7d", "#bfd9e0")


def _pill_style(bg: str, fg: str, border: str, font_size: int = 10, *, mono: bool = True) -> str:
    fam = "Consolas,monospace" if mono else '"Microsoft YaHei UI","Meiryo UI",sans-serif'
    return (
        f"background:{bg}; color:{fg}; border:1px solid {border};"
        f"font-family:{fam}; font-size:{font_size}px; font-weight:bold;"
        "padding:1px 6px;"
    )


class _LibraryBridge(QObject):
    """Thread-safe Qt signal bridge so daemon worker threads never trigger QThread GC aborts."""

    catalogLoaded = Signal(int, list, int, bool)          # req_id, games, total_or_neg1, has_more
    catalogFailed = Signal(int, str)                      # req_id, error
    detailLoaded = Signal(int, object, bytes, list)       # game_id, CatalogGame, img_bytes, reviews
    detailFailed = Signal(int, str)                       # game_id, error
    archiveReviewsLoaded = Signal(int, list)              # game_id, list[GameReview]
    mirrorFound = Signal(int, object)                     # game_id, CatalogGame | None
    dlProgress = Signal(int, int, int, float, str)        # dl_id, received, total(-1), speed, phase
    dlDone = Signal(int, object)                          # dl_id, DownloadResult
    dlCancelled = Signal(int)                             # dl_id
    dlFailed = Signal(int, str)                           # dl_id, error


class _GameCardWidget(QWidget):
    """Crisp two-line retro-pixel game card rendered inside the catalog list."""

    def __init__(self, game: online.CatalogGame, *, is_local: bool = False, parent=None):
        super().__init__(parent)
        self.game = game
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(6)
        lbl_title = QLabel(game.title or f"#{game.game_id}")
        lbl_title.setStyleSheet("font-size:13px; font-weight:bold; color:#23201e; background:transparent;")
        lbl_title.setMinimumWidth(0)
        top.addWidget(lbl_title, 1)

        if is_local:
            loc_badge = QLabel("✓")
            loc_badge.setStyleSheet(_pill_style("#ebf5ee", "#2f7d4b", "#b8ddc4", 10))
            top.addWidget(loc_badge, 0)

        if game.is_direct_download:
            dl_badge = QLabel(tr("lib.badge_direct"))
            dl_badge.setStyleSheet(_pill_style("#edf4f7", "#2e6d7d", "#bfd9e0", 10, mono=False))
        elif game.download_url:
            dl_badge = QLabel(tr("lib.badge_web"))
            dl_badge.setStyleSheet(_pill_style("#f3efe8", "#6d655d", "#dfd8cc", 10, mono=False))
        else:
            dl_badge = QLabel(tr("lib.badge_nolink"))
            dl_badge.setStyleSheet(_pill_style("#f6f2eb", "#9c9389", "#e6dfd4", 10, mono=False))
        top.addWidget(dl_badge, 0)
        lay.addLayout(top)

        bot = QHBoxLayout()
        bot.setSpacing(6)
        creators = ", ".join(game.creators[:2]) + ("…" if len(game.creators) > 2 else "")
        meta_parts = [creators or tr("lib.creator_unknown")]
        if game.release_date:
            meta_parts.append(game.release_date[:4])
        if game.engine:
            meta_parts.append(game.engine)
        if game.file_size > 0:
            meta_parts.append(_fmt_bytes(game.file_size))
        lbl_meta = QLabel(" · ".join(meta_parts))
        lbl_meta.setStyleSheet("font-size:11px; color:#857c72; background:transparent;")
        lbl_meta.setMinimumWidth(0)
        bot.addWidget(lbl_meta, 1)

        if game.rating is not None:
            rbg, rfg, rbd = _rating_colors(game.rating)
            lbl_r = QLabel(f"★ {game.rating:.1f}")
            lbl_r.setStyleSheet(_pill_style(rbg, rfg, rbd, 10))
            bot.addWidget(lbl_r, 0)

        if game.difficulty is not None:
            dbg, dfg, dbd = _diff_colors(game.difficulty)
            lbl_d = QLabel(f"▲ {game.difficulty:.0f}")
            lbl_d.setStyleSheet(_pill_style(dbg, dfg, dbd, 10))
            bot.addWidget(lbl_d, 0)

        lay.addLayout(bot)


class _ReviewCardWidget(QFrame):
    """Crisp player review card with author, date, rating/difficulty badges, and comment."""

    def __init__(self, review: online.GameReview, parent=None):
        super().__init__(parent)
        self.setObjectName("slotBox")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(5)
        lbl_author = QLabel(review.author)
        lbl_author.setStyleSheet("font-size:11.5px; font-weight:bold; color:#23201e; background:transparent;")
        top.addWidget(lbl_author)

        if review.date_created:
            lbl_date = QLabel(review.date_created)
            lbl_date.setStyleSheet("font-family:Consolas,monospace; font-size:10px; color:#8c847a; background:transparent;")
            top.addWidget(lbl_date)
        top.addStretch(1)

        if review.rating is not None:
            rbg, rfg, rbd = _rating_colors(review.rating)
            lbl_r = QLabel(f"★ {review.rating:.1f}")
            lbl_r.setStyleSheet(_pill_style(rbg, rfg, rbd, 9))
            top.addWidget(lbl_r)

        if review.difficulty is not None:
            dbg, dfg, dbd = _diff_colors(review.difficulty)
            lbl_d = QLabel(f"▲ {review.difficulty:.0f}")
            lbl_d.setStyleSheet(_pill_style(dbg, dfg, dbd, 9))
            top.addWidget(lbl_d)
        lay.addLayout(top)

        text = review.comment.strip() or tr("lib.reviews_no_comment")
        lbl_body = QLabel(text)
        lbl_body.setWordWrap(True)
        lbl_body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        color = "#3b3530" if review.comment.strip() else "#9c9389"
        lbl_body.setStyleSheet(f"font-size:11.5px; color:{color}; background:transparent;")
        lay.addWidget(lbl_body)


def _stat_tile(title: str, value: str, fg: str = "#23201e") -> tuple[QFrame, QLabel, QLabel]:
    box = QFrame(objectName="slotBox")
    lay = QVBoxLayout(box)
    lay.setContentsMargins(6, 5, 6, 5)
    lay.setSpacing(2)
    lbl_k = QLabel(title)
    lbl_k.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl_k.setStyleSheet("font-family:Consolas,monospace; font-size:10px; color:#8c847a; background:transparent;")
    lbl_v = QLabel(value)
    lbl_v.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl_v.setStyleSheet(f"font-family:Consolas,monospace; font-size:15px; font-weight:bold; color:{fg}; background:transparent;")
    lay.addWidget(lbl_k)
    lay.addWidget(lbl_v)
    return box, lbl_k, lbl_v


def _num_edit(placeholder: str, width: int, *, is_float: bool = False, lo: float = 0, hi: float = 100) -> QLineEdit:
    ed = QLineEdit()
    ed.setPlaceholderText(placeholder)
    ed.setFixedWidth(width)
    ed.setFixedHeight(24)
    ed.setAlignment(Qt.AlignmentFlag.AlignCenter)
    if is_float:
        val = QDoubleValidator(lo, hi, 1, ed)
        val.setNotation(QDoubleValidator.Notation.StandardNotation)
        ed.setValidator(val)
    else:
        ed.setValidator(QIntValidator(int(lo), int(hi), ed))
    ed.setStyleSheet(
        "QLineEdit { background:#f3efe8; color:#23201e; font-family:Consolas,monospace;"
        " font-size:11px; padding:1px 4px; min-height:18px; border:1px solid #ded6ca; border-radius:4px; }"
        "QLineEdit:focus { background:#ffffff; border:1px solid #c53549; }"
    )
    return ed


class LibraryBrowserWidget(QWidget):
    """Interactive Fangame Archive / Delicious Fruit browser with DF-style filters, reviews & fast downloads."""

    gameReadyToLoad = Signal(str)
    downloadDirChanged = Signal(str)

    def __init__(self, source: str, download_dir: Path, parent=None):
        super().__init__(parent)
        self.source = source  # "df" or "archive"
        self._download_dir = Path(download_dir)
        self._page = 0
        self._limit = 25
        self._has_more = False
        self._total = -1
        self._random_mode = False
        self._sort_desc = True
        self._req_seq = 0
        self._loaded_once = False
        self._games: list[online.CatalogGame] = []
        self._selected: online.CatalogGame | None = None
        self._mirror: online.CatalogGame | None = None
        self._local_game_path: Path | None = None
        self._active_dl_title: str = ""
        self._last_result: online.DownloadResult | None = None
        self._closed = False
        self._dl_seq = 0
        self._dl_running = False
        self._dl_cancel_event: threading.Event | None = None
        self._pending_detail_ids: set[int] = set()
        self._pending_review_ids: set[int] = set()
        self._pending_mirror_ids: set[int] = set()
        self._detail_cache: dict[int, tuple[online.CatalogGame, bytes, list[online.GameReview]]] = {}
        self._reviews_cache: dict[int, list[online.GameReview]] = {}
        self._mirror_cache: dict[int, online.CatalogGame | None] = {}

        self._bridge = _LibraryBridge(self)
        self._bridge.catalogLoaded.connect(self._on_catalog_loaded)
        self._bridge.catalogFailed.connect(self._on_catalog_failed)
        self._bridge.detailLoaded.connect(self._on_detail_loaded)
        self._bridge.detailFailed.connect(self._on_detail_failed)
        self._bridge.archiveReviewsLoaded.connect(self._on_archive_reviews_loaded)
        self._bridge.mirrorFound.connect(self._on_mirror_found)
        self._bridge.dlProgress.connect(self._on_dl_progress)
        self._bridge.dlDone.connect(self._on_dl_done)
        self._bridge.dlCancelled.connect(self._on_dl_cancelled)
        self._bridge.dlFailed.connect(self._on_dl_failed)

        self._build_ui()

    def _spawn(self, target, *args):
        threading.Thread(target=target, args=args, daemon=True).start()

    def _safe_emit(self, signal, *args):
        if self._closed:
            return
        try:
            signal.emit(*args)
        except RuntimeError:
            pass

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 7, 10, 7)
        root.setSpacing(7)

        # ---- Top Search, Filters & Download Dir Bar ----
        bar = QFrame(objectName="bevelBox")
        bl = QVBoxLayout(bar)
        bl.setContentsMargins(8, 7, 8, 7)
        bl.setSpacing(6)

        row1 = QHBoxLayout()
        row1.setSpacing(5)

        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText(
            tr("lib.search_ph_df") if self.source == "df" else tr("lib.search_ph_archive")
        )
        self.ed_search.setFixedHeight(28)
        self.ed_search.returnPressed.connect(self._on_search_clicked)

        self.cmb_sort = QComboBox()
        self.cmb_sort.setFixedWidth(108)
        self.cmb_sort.setFixedHeight(28)
        self._populate_sort_combo()
        self.cmb_sort.currentIndexChanged.connect(lambda _=0: self._on_search_clicked())

        self.btn_sort_dir = QPushButton("↓")
        self.btn_sort_dir.setFixedSize(28, 28)
        self.btn_sort_dir.setStyleSheet("font-family:Consolas,monospace; font-size:13px; min-height:22px; padding:0;")
        self.btn_sort_dir.setToolTip(tr("lib.sort_dir_desc"))
        self.btn_sort_dir.clicked.connect(self._toggle_sort_dir)

        self.cmb_tag = QComboBox()
        self.cmb_tag.setFixedWidth(106)
        self.cmb_tag.setFixedHeight(28)
        self._populate_tag_combo()
        self.cmb_tag.currentIndexChanged.connect(lambda _=0: self._on_search_clicked())

        self.btn_filters = QPushButton(tr("lib.filter_btn"), objectName="tpSeg")
        self.btn_filters.setCheckable(True)
        self.btn_filters.setFixedHeight(28)
        self.btn_filters.setStyleSheet("font-size:11.5px; min-height:22px; padding:2px 9px;")
        self.btn_filters.toggled.connect(self._toggle_filter_drawer)

        self.btn_search = QPushButton(tr("lib.search_btn"), objectName="btnInspector")
        self.btn_search.setIcon(pixel_icon("search", 1))
        self.btn_search.setFixedHeight(28)
        self.btn_search.setStyleSheet("min-height:22px; padding:2px 10px; font-size:12px;")
        self.btn_search.clicked.connect(self._on_search_clicked)

        row1.addWidget(self.ed_search, 1)
        row1.addWidget(self.cmb_sort)
        row1.addWidget(self.btn_sort_dir)
        row1.addWidget(self.cmb_tag)
        row1.addWidget(self.btn_filters)
        if self.source == "archive":
            self.btn_random = QPushButton(tr("lib.random_btn"))
            self.btn_random.setToolTip(tr("lib.random_tip"))
            self.btn_random.setFixedHeight(28)
            self.btn_random.setStyleSheet("min-height:22px; padding:2px 9px; font-size:12px;")
            self.btn_random.clicked.connect(self._on_random_clicked)
            row1.addWidget(self.btn_random)
        else:
            self.btn_random = None
        row1.addWidget(self.btn_search)
        bl.addLayout(row1)

        # ---- Collapsible DF-Style Advanced Filter Drawer ----
        self.filter_drawer = QFrame(objectName="slotBox")
        fd = QVBoxLayout(self.filter_drawer)
        fd.setContentsMargins(8, 7, 8, 7)
        fd.setSpacing(6)

        frow1 = QHBoxLayout()
        frow1.setSpacing(6)
        self.lbl_f_author = QLabel(tr("lib.filter_author"))
        self.lbl_f_author.setStyleSheet("font-size:11px; color:#756d65; background:transparent;")
        self.ed_author = QLineEdit()
        self.ed_author.setPlaceholderText(tr("lib.filter_author_ph"))
        self.ed_author.setFixedHeight(24)
        self.ed_author.setStyleSheet(
            "QLineEdit { background:#f3efe8; color:#23201e; font-size:11.5px; padding:1px 6px;"
            " min-height:18px; border:1px solid #ded6ca; border-radius:4px; }"
            "QLineEdit:focus { background:#ffffff; border:1px solid #c53549; }"
        )
        self.ed_author.returnPressed.connect(self._on_search_clicked)

        self.lbl_f_rating = QLabel(tr("lib.filter_rating"))
        self.lbl_f_rating.setStyleSheet("font-size:11px; color:#756d65; background:transparent;")
        self.ed_rating_min = _num_edit("0.0", 44, is_float=True, lo=0.0, hi=10.0)
        self.ed_rating_max = _num_edit("10.0", 44, is_float=True, lo=0.0, hi=10.0)

        self.lbl_f_diff = QLabel(tr("lib.filter_diff"))
        self.lbl_f_diff.setStyleSheet("font-size:11px; color:#756d65; background:transparent;")
        self.ed_diff_min = _num_edit("0", 42, is_float=False, lo=0, hi=100)
        self.ed_diff_max = _num_edit("100", 42, is_float=False, lo=0, hi=100)

        self.lbl_f_year = QLabel(tr("lib.filter_year"))
        self.lbl_f_year.setStyleSheet("font-size:11px; color:#756d65; background:transparent;")
        self.ed_year_from = _num_edit("2007", 48, is_float=False, lo=2000, hi=2035)
        self.ed_year_to = _num_edit("2026", 48, is_float=False, lo=2000, hi=2035)

        for ed in (self.ed_rating_min, self.ed_rating_max, self.ed_diff_min, self.ed_diff_max,
                   self.ed_year_from, self.ed_year_to):
            ed.returnPressed.connect(self._on_search_clicked)

        dash_style = "font-family:Consolas,monospace; color:#9c9389; background:transparent;"
        frow1.addWidget(self.lbl_f_author)
        frow1.addWidget(self.ed_author, 1)
        frow1.addWidget(self.lbl_f_rating)
        frow1.addWidget(self.ed_rating_min)
        d1 = QLabel("~"); d1.setStyleSheet(dash_style); frow1.addWidget(d1)
        frow1.addWidget(self.ed_rating_max)
        frow1.addWidget(self.lbl_f_diff)
        frow1.addWidget(self.ed_diff_min)
        d2 = QLabel("~"); d2.setStyleSheet(dash_style); frow1.addWidget(d2)
        frow1.addWidget(self.ed_diff_max)
        frow1.addWidget(self.lbl_f_year)
        frow1.addWidget(self.ed_year_from)
        d3 = QLabel("~"); d3.setStyleSheet(dash_style); frow1.addWidget(d3)
        frow1.addWidget(self.ed_year_to)
        fd.addLayout(frow1)

        frow2 = QHBoxLayout()
        frow2.setSpacing(8)
        if self.source == "archive":
            self.lbl_f_engine = QLabel(tr("lib.filter_engine"))
            self.lbl_f_engine.setStyleSheet("font-size:11px; color:#756d65; background:transparent;")
            self.cmb_engine = QComboBox()
            self.cmb_engine.setFixedWidth(155)
            self.cmb_engine.setFixedHeight(24)
            self._populate_engine_combo()

            self.lbl_f_exclude = QLabel(tr("lib.filter_exclude"))
            self.lbl_f_exclude.setStyleSheet("font-size:11px; color:#756d65; background:transparent;")
            self.cmb_tag_not = QComboBox()
            self.cmb_tag_not.setFixedWidth(112)
            self.cmb_tag_not.setFixedHeight(24)
            self._populate_exclude_combo()

            self.chk_direct = QCheckBox(tr("lib.direct_only"))
            self.chk_direct.setToolTip(tr("lib.direct_only_tip"))
            self.chk_has_dl = None

            frow2.addWidget(self.lbl_f_engine)
            frow2.addWidget(self.cmb_engine)
            frow2.addWidget(self.lbl_f_exclude)
            frow2.addWidget(self.cmb_tag_not)
            frow2.addWidget(self.chk_direct)
        else:
            self.lbl_f_engine = None
            self.cmb_engine = None
            self.lbl_f_exclude = None
            self.cmb_tag_not = None
            self.chk_direct = None
            self.chk_has_dl = QCheckBox(tr("lib.filter_has_dl"))
            frow2.addWidget(self.chk_has_dl)

        frow2.addStretch(1)
        self.btn_filter_reset = QPushButton(tr("common.reset"))
        self.btn_filter_reset.setFixedHeight(24)
        self.btn_filter_reset.setStyleSheet("font-size:11px; min-height:18px; padding:1px 9px;")
        self.btn_filter_reset.clicked.connect(self._reset_filters)

        self.btn_filter_apply = QPushButton(tr("lib.filter_apply"), objectName="btnInspector")
        self.btn_filter_apply.setFixedHeight(24)
        self.btn_filter_apply.setStyleSheet("font-size:11px; min-height:18px; padding:1px 10px;")
        self.btn_filter_apply.clicked.connect(self._on_search_clicked)

        frow2.addWidget(self.btn_filter_reset)
        frow2.addWidget(self.btn_filter_apply)
        fd.addLayout(frow2)

        self.filter_drawer.hide()
        bl.addWidget(self.filter_drawer)

        # Sub-row: Site URL + Download Directory
        row2 = QHBoxLayout()
        row2.setSpacing(6)
        site_ico = QLabel()
        site_ico.setPixmap(pixel_pixmap("fruit" if self.source == "df" else "library", 1))
        self.lbl_site_url = QLabel(
            "delicious-fruit.com" if self.source == "df" else "fangame-archive.com"
        )
        self.lbl_site_url.setStyleSheet("font-family:Consolas,monospace; font-size:11px; color:#b5283d; font-weight:bold;")
        self.btn_open_home = QPushButton(tr("lib.open_web_page"))
        self.btn_open_home.setIcon(pixel_icon("globe", 1))
        self.btn_open_home.setFixedHeight(22)
        self.btn_open_home.setStyleSheet("font-size:11px; min-height:18px; padding:1px 8px;")
        self.btn_open_home.clicked.connect(self._open_site_home)

        self.lbl_dl_dir_title = QLabel(tr("lib.dl_dir_label"))
        self.lbl_dl_dir_title.setStyleSheet("font-size:11px; color:#857c72;")
        self.lbl_dl_dir = QLabel(_shorten_path(self._download_dir))
        self.lbl_dl_dir.setStyleSheet(
            "font-family:Consolas,monospace; font-size:11px; color:#4f4842;"
            "background:#f3efe8; border:1px solid #dfd8cc; border-radius:4px; padding:2px 7px;"
        )
        self.lbl_dl_dir.setToolTip(str(self._download_dir))

        self.btn_change_dir = QPushButton(tr("lib.change_dir"))
        self.btn_change_dir.setFixedHeight(22)
        self.btn_change_dir.setStyleSheet("font-size:11px; min-height:18px; padding:1px 8px;")
        self.btn_change_dir.clicked.connect(self._choose_download_dir)

        self.btn_open_dl_dir = QPushButton(tr("lib.open_dl_dir"))
        self.btn_open_dl_dir.setFixedHeight(22)
        self.btn_open_dl_dir.setStyleSheet("font-size:11px; min-height:18px; padding:1px 8px;")
        self.btn_open_dl_dir.clicked.connect(self._open_download_dir)

        row2.addWidget(site_ico)
        row2.addWidget(self.lbl_site_url)
        row2.addWidget(self.btn_open_home)
        row2.addStretch(1)
        row2.addWidget(self.lbl_dl_dir_title)
        row2.addWidget(self.lbl_dl_dir)
        row2.addWidget(self.btn_change_dir)
        row2.addWidget(self.btn_open_dl_dir)
        bl.addLayout(row2)
        root.addWidget(bar)

        # ---- Main Two-Column Splitter ----
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        # Left column: Game cards + pagination
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 4, 0)
        ll.setSpacing(5)

        self.lbl_list_status = QLabel("")
        self.lbl_list_status.setStyleSheet("font-size:11.5px; color:#857c72; padding:0 2px;")
        self.lbl_list_status.hide()
        ll.addWidget(self.lbl_list_status)

        self.list_games = QListWidget()
        self.list_games.setSpacing(3)
        self.list_games.setUniformItemSizes(False)
        self.list_games.currentRowChanged.connect(self._on_row_selected)
        self.list_games.itemDoubleClicked.connect(self._on_card_double_clicked)
        ll.addWidget(self.list_games, 1)

        pager = QHBoxLayout()
        pager.setSpacing(6)
        self.btn_prev = QPushButton(tr("lib.prev_page"))
        self.btn_prev.setFixedHeight(26)
        self.btn_prev.setStyleSheet("font-size:11.5px; min-height:20px; padding:2px 10px;")
        self.btn_prev.setEnabled(False)
        self.btn_prev.clicked.connect(self._on_prev_page)

        self.lbl_page = QLabel("")
        self.lbl_page.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_page.setStyleSheet("font-family:Consolas,monospace; font-size:11.5px; color:#6d655d;")

        self.btn_next = QPushButton(tr("lib.next_page"))
        self.btn_next.setFixedHeight(26)
        self.btn_next.setStyleSheet("font-size:11.5px; min-height:20px; padding:2px 10px;")
        self.btn_next.setEnabled(False)
        self.btn_next.clicked.connect(self._on_next_page)

        pager.addWidget(self.btn_prev)
        pager.addWidget(self.lbl_page, 1)
        pager.addWidget(self.btn_next)
        ll.addLayout(pager)
        splitter.addWidget(left)

        # Right column: Detail Header + Sub-tabs (Overview | Reviews) + Pinned Actions
        right = QFrame(objectName="bevelBox")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(10, 9, 10, 9)
        rl.setSpacing(7)

        self.lbl_det_title = QLabel(tr("lib.select_hint"))
        self.lbl_det_title.setWordWrap(True)
        self.lbl_det_title.setStyleSheet("font-size:15px; font-weight:bold; color:#23201e;")
        rl.addWidget(self.lbl_det_title)

        self.lbl_det_sub = QLabel("")
        self.lbl_det_sub.setWordWrap(True)
        self.lbl_det_sub.setStyleSheet("font-size:11.5px; color:#756d65;")
        rl.addWidget(self.lbl_det_sub)

        # 3 Stat tiles
        stats = QHBoxLayout()
        stats.setSpacing(6)
        self._tile_rating, self._lbl_k_rating, self._lbl_v_rating = _stat_tile(tr("lib.stat_rating"), "—")
        self._tile_diff, self._lbl_k_diff, self._lbl_v_diff = _stat_tile(tr("lib.stat_diff"), "—")
        third_title = tr("lib.stat_reviews") if self.source == "df" else tr("lib.stat_size")
        self._tile_extra, self._lbl_k_extra, self._lbl_v_extra = _stat_tile(third_title, "—")
        stats.addWidget(self._tile_rating, 1)
        stats.addWidget(self._tile_diff, 1)
        stats.addWidget(self._tile_extra, 1)
        rl.addLayout(stats)

        # Sub-tab bar: Overview | Reviews
        sub_tabs = QHBoxLayout()
        sub_tabs.setSpacing(4)
        self.det_tab_group = QButtonGroup(self)
        self.det_tab_group.setExclusive(True)

        self.btn_det_overview = QPushButton(tr("lib.tab_overview"), objectName="tpSeg")
        self.btn_det_overview.setCheckable(True)
        self.btn_det_overview.setChecked(True)
        self.btn_det_overview.setFixedHeight(24)

        self.btn_det_reviews = QPushButton(tr("lib.tab_reviews"), objectName="tpSeg")
        self.btn_det_reviews.setCheckable(True)
        self.btn_det_reviews.setFixedHeight(24)

        self.det_tab_group.addButton(self.btn_det_overview, 0)
        self.det_tab_group.addButton(self.btn_det_reviews, 1)
        self.det_tab_group.idClicked.connect(self._switch_detail_tab)
        sub_tabs.addWidget(self.btn_det_overview, 1)
        sub_tabs.addWidget(self.btn_det_reviews, 1)
        rl.addLayout(sub_tabs)

        # Sub-tab stacked content (Scrollable!)
        self.det_pages = QStackedWidget()

        # Page 0: Overview (Clickable tags + optional screenshot + bio + local ready banner)
        ov_scroll = QScrollArea()
        ov_scroll.setWidgetResizable(True)
        ov_scroll.setFrameShape(QFrame.Shape.NoFrame)
        ov_scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        ov_body = QWidget()
        ovl = QVBoxLayout(ov_body)
        ovl.setContentsMargins(0, 2, 2, 2)
        ovl.setSpacing(7)

        # Already downloaded banner (hidden unless found locally)
        self.local_box = QFrame(objectName="slotBox")
        self.local_box.setStyleSheet(
            "QFrame#slotBox { background:#ebf5ee; border:1px solid #b8ddc4; border-radius:6px; }"
        )
        loc_l = QHBoxLayout(self.local_box)
        loc_l.setContentsMargins(8, 5, 8, 5)
        loc_l.setSpacing(6)
        self.lbl_local_ready = QLabel(tr("lib.local_ready"))
        self.lbl_local_ready.setWordWrap(True)
        self.lbl_local_ready.setStyleSheet("font-size:11px; color:#2f7d4b; font-weight:bold; background:transparent;")
        self.btn_local_load = QPushButton(tr("lib.load_now_btn"), objectName="btnLaunch")
        self.btn_local_load.setIcon(pixel_icon("play", 1))
        self.btn_local_load.setFixedHeight(24)
        self.btn_local_load.setStyleSheet("font-size:11px; min-height:18px; padding:1px 8px;")
        self.btn_local_load.clicked.connect(self._on_load_local)
        loc_l.addWidget(self.lbl_local_ready, 1)
        loc_l.addWidget(self.btn_local_load, 0)
        self.local_box.hide()
        ovl.addWidget(self.local_box)

        # Clickable tag chips container
        self.tags_wrap = QWidget()
        self.tags_grid = QGridLayout(self.tags_wrap)
        self.tags_grid.setContentsMargins(0, 0, 0, 0)
        self.tags_grid.setSpacing(4)
        ovl.addWidget(self.tags_wrap)

        self.lbl_detail_note = QLabel("")
        self.lbl_detail_note.setStyleSheet("font-size:11px; color:#8c847a;")
        self.lbl_detail_note.hide()
        ovl.addWidget(self.lbl_detail_note)

        # Screenshot preview (ONLY shown when an actual screenshot image is available!)
        self.ss_frame = QFrame(objectName="slotBox")
        self.ss_frame.setFixedHeight(130)
        ssl = QVBoxLayout(self.ss_frame)
        ssl.setContentsMargins(4, 4, 4, 4)
        self.lbl_screenshot = QLabel("")
        self.lbl_screenshot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_screenshot.setStyleSheet("background:transparent;")
        ssl.addWidget(self.lbl_screenshot, 1)
        self.ss_frame.hide()
        ovl.addWidget(self.ss_frame)

        self.lbl_desc = QLabel("")
        self.lbl_desc.setWordWrap(True)
        self.lbl_desc.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_desc.setStyleSheet("font-size:11.5px; color:#4f4842;")
        self.lbl_desc.hide()
        ovl.addWidget(self.lbl_desc)
        ovl.addStretch(1)

        ov_scroll.setWidget(ov_body)
        self.det_pages.addWidget(ov_scroll)

        # Page 1: Community Reviews (Scrollable review cards!)
        rev_scroll = QScrollArea()
        rev_scroll.setWidgetResizable(True)
        rev_scroll.setFrameShape(QFrame.Shape.NoFrame)
        rev_scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        self.rev_body = QWidget()
        self.rev_layout = QVBoxLayout(self.rev_body)
        self.rev_layout.setContentsMargins(0, 2, 2, 2)
        self.rev_layout.setSpacing(6)
        self.lbl_rev_status = QLabel(tr("lib.reviews_empty"))
        self.lbl_rev_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_rev_status.setStyleSheet("font-size:11.5px; color:#8c847a; padding:18px 8px;")
        self.rev_layout.addWidget(self.lbl_rev_status)
        self.rev_layout.addStretch(1)
        rev_scroll.setWidget(self.rev_body)
        self.det_pages.addWidget(rev_scroll)

        rl.addWidget(self.det_pages, 1)

        # Pinned Download / External Actions
        self.btn_primary_dl = QPushButton(tr("lib.download_btn"), objectName="btnLaunch")
        self.btn_primary_dl.setIcon(pixel_icon("download", 1))
        self.btn_primary_dl.setFixedHeight(34)
        self.btn_primary_dl.setEnabled(False)
        self.btn_primary_dl.clicked.connect(self._on_primary_action)
        rl.addWidget(self.btn_primary_dl)

        self.btn_find_mirror = QPushButton(tr("lib.find_mirror"), objectName="btnInspector")
        self.btn_find_mirror.setIcon(pixel_icon("search", 1))
        self.btn_find_mirror.setFixedHeight(28)
        self.btn_find_mirror.setStyleSheet("font-size:12px; min-height:22px;")
        self.btn_find_mirror.hide()
        self.btn_find_mirror.clicked.connect(self._on_find_mirror)
        rl.addWidget(self.btn_find_mirror)

        self.lbl_mirror_note = QLabel("")
        self.lbl_mirror_note.setWordWrap(True)
        self.lbl_mirror_note.setStyleSheet("font-size:11px; color:#b5283d;")
        self.lbl_mirror_note.hide()
        rl.addWidget(self.lbl_mirror_note)

        sec_row = QHBoxLayout()
        sec_row.setSpacing(6)
        self.btn_open_page = QPushButton(tr("lib.open_web_page"))
        self.btn_open_page.setIcon(pixel_icon("globe", 1))
        self.btn_open_page.setFixedHeight(26)
        self.btn_open_page.setStyleSheet("font-size:11.5px; min-height:20px;")
        self.btn_open_page.setEnabled(False)
        self.btn_open_page.clicked.connect(self._on_open_game_page)

        self.btn_copy_link = QPushButton(tr("lib.copy_link"))
        self.btn_copy_link.setFixedHeight(26)
        self.btn_copy_link.setStyleSheet("font-size:11.5px; min-height:20px;")
        self.btn_copy_link.setEnabled(False)
        self.btn_copy_link.clicked.connect(self._on_copy_link)

        sec_row.addWidget(self.btn_open_page, 1)
        sec_row.addWidget(self.btn_copy_link, 1)
        rl.addLayout(sec_row)

        splitter.addWidget(right)
        splitter.setSizes([545, 405])
        root.addWidget(splitter, 1)

        # ---- Persistent Bottom Download Dock (stays visible while browsing!) ----
        self.dl_box = QFrame(objectName="slotBox")
        dl_l = QVBoxLayout(self.dl_box)
        dl_l.setContentsMargins(10, 6, 10, 6)
        dl_l.setSpacing(5)

        dl_top = QHBoxLayout()
        dl_top.setSpacing(8)
        self.lbl_dl_title = QLabel("")
        self.lbl_dl_title.setStyleSheet("font-size:12px; font-weight:bold; color:#23201e; background:transparent;")
        self.lbl_dl_title.hide()
        self.lbl_dl_status = QLabel(tr("lib.dl_dock_idle"))
        self.lbl_dl_status.setStyleSheet("font-family:Consolas,monospace; font-size:11px; color:#756d65; background:transparent;")
        self.btn_cancel_dl = QPushButton(tr("common.cancel"))
        self.btn_cancel_dl.setFixedHeight(24)
        self.btn_cancel_dl.setStyleSheet("font-size:11px; min-height:18px; padding:1px 9px;")
        self.btn_cancel_dl.hide()
        self.btn_cancel_dl.clicked.connect(self._on_cancel_download)

        self.btn_load_now = QPushButton(tr("lib.load_now_btn"), objectName="btnLaunch")
        self.btn_load_now.setIcon(pixel_icon("play", 1))
        self.btn_load_now.setFixedHeight(26)
        self.btn_load_now.setStyleSheet("font-size:11.5px; min-height:20px; padding:1px 10px;")
        self.btn_load_now.hide()
        self.btn_load_now.clicked.connect(self._on_load_downloaded)

        self.btn_open_extracted = QPushButton(tr("lib.open_extracted"))
        self.btn_open_extracted.setFixedHeight(26)
        self.btn_open_extracted.setStyleSheet("font-size:11px; min-height:20px; padding:1px 9px;")
        self.btn_open_extracted.hide()
        self.btn_open_extracted.clicked.connect(self._on_open_extracted)

        dl_top.addWidget(self.lbl_dl_title, 0)
        dl_top.addWidget(self.lbl_dl_status, 1)
        dl_top.addWidget(self.btn_cancel_dl, 0)
        dl_top.addWidget(self.btn_load_now, 0)
        dl_top.addWidget(self.btn_open_extracted, 0)
        dl_l.addLayout(dl_top)

        self.dl_progress = QProgressBar(objectName="pixelProgress")
        self.dl_progress.setRange(0, 100)
        self.dl_progress.setValue(0)
        self.dl_progress.hide()
        dl_l.addWidget(self.dl_progress)

        root.addWidget(self.dl_box)

    def _populate_sort_combo(self):
        cur = self.cmb_sort.currentData() if self.cmb_sort.count() else "rating"
        self.cmb_sort.blockSignals(True)
        self.cmb_sort.clear()
        self.cmb_sort.addItem(tr("lib.sort_rating"), "rating")
        self.cmb_sort.addItem(tr("lib.sort_diff"), "difficulty")
        self.cmb_sort.addItem(tr("lib.sort_date"), "date")
        self.cmb_sort.addItem(tr("lib.sort_name"), "name")
        idx = self.cmb_sort.findData(cur)
        self.cmb_sort.setCurrentIndex(max(0, idx))
        self.cmb_sort.blockSignals(False)

    def _populate_tag_combo(self):
        cur = self.cmb_tag.currentData() if self.cmb_tag.count() else ""
        self.cmb_tag.blockSignals(True)
        self.cmb_tag.clear()
        self.cmb_tag.addItem(tr("lib.tag_all"), "")
        for tag in online.POPULAR_TAGS:
            self.cmb_tag.addItem(f"#{tag}", tag)
        idx = self.cmb_tag.findData(cur)
        self.cmb_tag.setCurrentIndex(max(0, idx))
        self.cmb_tag.blockSignals(False)

    def _populate_engine_combo(self):
        if self.cmb_engine is None:
            return
        cur = self.cmb_engine.currentData() if self.cmb_engine.count() else ""
        self.cmb_engine.blockSignals(True)
        self.cmb_engine.clear()
        self.cmb_engine.addItem(tr("lib.filter_engine_all"), "")
        for eng in online.POPULAR_ENGINES:
            self.cmb_engine.addItem(eng, eng)
        idx = self.cmb_engine.findData(cur)
        self.cmb_engine.setCurrentIndex(max(0, idx))
        self.cmb_engine.blockSignals(False)

    def _populate_exclude_combo(self):
        if self.cmb_tag_not is None:
            return
        cur = self.cmb_tag_not.currentData() if self.cmb_tag_not.count() else ""
        self.cmb_tag_not.blockSignals(True)
        self.cmb_tag_not.clear()
        self.cmb_tag_not.addItem(tr("lib.filter_exclude_none"), "")
        for tag in online.POPULAR_TAGS:
            self.cmb_tag_not.addItem(f"-#{tag}", tag)
        idx = self.cmb_tag_not.findData(cur)
        self.cmb_tag_not.setCurrentIndex(max(0, idx))
        self.cmb_tag_not.blockSignals(False)

    def _toggle_filter_drawer(self, checked: bool):
        self.filter_drawer.setVisible(checked)

    def _toggle_sort_dir(self):
        self._sort_desc = not self._sort_desc
        self.btn_sort_dir.setText("↓" if self._sort_desc else "↑")
        self.btn_sort_dir.setToolTip(tr("lib.sort_dir_desc") if self._sort_desc else tr("lib.sort_dir_asc"))
        self._on_search_clicked()

    def _collect_filters(self) -> dict:
        return {
            "query": self.ed_search.text().strip(),
            "author": self.ed_author.text().strip(),
            "tag": str(self.cmb_tag.currentData() or ""),
            "tag_not": str(self.cmb_tag_not.currentData() or "") if self.cmb_tag_not is not None else "",
            "engine": str(self.cmb_engine.currentData() or "") if self.cmb_engine is not None else "",
            "sort": str(self.cmb_sort.currentData() or "rating"),
            "order_dir": "DESC" if self._sort_desc else "ASC",
            "rating_min": _parse_opt_float(self.ed_rating_min),
            "rating_max": _parse_opt_float(self.ed_rating_max),
            "difficulty_min": _parse_opt_float(self.ed_diff_min),
            "difficulty_max": _parse_opt_float(self.ed_diff_max),
            "year_from": _parse_opt_int(self.ed_year_from),
            "year_to": _parse_opt_int(self.ed_year_to),
            "direct_only": bool(self.chk_direct and self.chk_direct.isChecked()),
            "has_download": bool(self.chk_has_dl and self.chk_has_dl.isChecked()),
        }

    def _active_filter_count(self) -> int:
        f = self._collect_filters()
        count = 0
        if f["author"]:
            count += 1
        if f["rating_min"] is not None or f["rating_max"] is not None:
            count += 1
        if f["difficulty_min"] is not None or f["difficulty_max"] is not None:
            count += 1
        if f["year_from"] is not None or f["year_to"] is not None:
            count += 1
        if f["engine"]:
            count += 1
        if f["tag_not"]:
            count += 1
        if f["direct_only"] or f["has_download"]:
            count += 1
        return count

    def _refresh_filter_badge(self):
        n = self._active_filter_count()
        self.btn_filters.setText(tr("lib.filter_btn_n", n=n) if n > 0 else tr("lib.filter_btn"))

    def _reset_filters(self):
        self.ed_author.clear()
        self.ed_rating_min.clear()
        self.ed_rating_max.clear()
        self.ed_diff_min.clear()
        self.ed_diff_max.clear()
        self.ed_year_from.clear()
        self.ed_year_to.clear()
        self.cmb_tag.setCurrentIndex(0)
        if self.cmb_engine is not None:
            self.cmb_engine.setCurrentIndex(0)
        if self.cmb_tag_not is not None:
            self.cmb_tag_not.setCurrentIndex(0)
        if self.chk_direct is not None:
            self.chk_direct.setChecked(False)
        if self.chk_has_dl is not None:
            self.chk_has_dl.setChecked(False)
        self._refresh_filter_badge()
        self._on_search_clicked()

    def _filter_by_tag_chip(self, tag: str):
        norm = tag.strip().lower()
        idx = self.cmb_tag.findData(norm)
        if idx < 0:
            self.cmb_tag.addItem(f"#{tag}", norm)
            idx = self.cmb_tag.count() - 1
        self.cmb_tag.setCurrentIndex(idx)

    def ensure_loaded(self):
        if not self._loaded_once:
            self._loaded_once = True
            self._fetch_page()

    def set_download_dir(self, path: Path):
        self._download_dir = Path(path)
        self.lbl_dl_dir.setText(_shorten_path(self._download_dir))
        self.lbl_dl_dir.setToolTip(str(self._download_dir))

    def _choose_download_dir(self):
        picked = QFileDialog.getExistingDirectory(
            self, tr("lib.choose_dl_dir"), str(self._download_dir)
        )
        if picked:
            self.set_download_dir(Path(picked))
            self.downloadDirChanged.emit(picked)
            if self._games:
                self._rebuild_list_widgets()
            if self._selected is not None:
                self._refresh_local_badge(self._selected)

    def _open_download_dir(self):
        self._download_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(self._download_dir))
        except OSError:
            pass

    def _open_site_home(self):
        url = "https://delicious-fruit.com/" if self.source == "df" else "https://fangame-archive.com/"
        webbrowser.open(url)

    def _on_search_clicked(self):
        self._page = 0
        self._random_mode = False
        self._refresh_filter_badge()
        self._fetch_page()

    def _on_random_clicked(self):
        self._page = 0
        self._random_mode = True
        self._fetch_page()

    def _on_prev_page(self):
        if self._page > 0:
            self._page -= 1
            self._fetch_page()

    def _on_next_page(self):
        if self._has_more:
            self._page += 1
            self._fetch_page()

    def _fetch_page(self):
        self._req_seq += 1
        req_id = self._req_seq
        self.lbl_list_status.setText(tr("lib.loading"))
        self.lbl_list_status.show()
        self.btn_prev.setEnabled(False)
        self.btn_next.setEnabled(False)
        self.btn_search.setEnabled(False)
        if self.btn_random is not None:
            self.btn_random.setEnabled(False)

        filters = self._collect_filters()
        page = self._page
        limit = self._limit
        random_mode = self._random_mode
        source = self.source

        def _run():
            try:
                if source == "df":
                    games, has_more = online.search_df(
                        query=filters.get("query", ""),
                        author=filters.get("author", ""),
                        tag=filters.get("tag", ""),
                        sort=filters.get("sort", "rating"),
                        order_dir=filters.get("order_dir", "DESC"),
                        rating_min=filters.get("rating_min"),
                        rating_max=filters.get("rating_max"),
                        difficulty_min=filters.get("difficulty_min"),
                        difficulty_max=filters.get("difficulty_max"),
                        year_from=filters.get("year_from"),
                        year_to=filters.get("year_to"),
                        has_download=bool(filters.get("has_download", False)),
                        page=page,
                        limit=limit,
                    )
                    self._safe_emit(self._bridge.catalogLoaded, req_id, games, -1, has_more)
                else:
                    if random_mode:
                        games = online.random_archive(count=limit)
                        self._safe_emit(self._bridge.catalogLoaded, req_id, games, len(games), False)
                    else:
                        sort_key = "title" if filters.get("sort") == "name" else filters.get("sort", "rating")
                        games, total = online.search_archive(
                            query=filters.get("query", ""),
                            creator=filters.get("author", ""),
                            tag=filters.get("tag", ""),
                            tag_not=filters.get("tag_not", ""),
                            engine=filters.get("engine", ""),
                            sort=sort_key,
                            order_dir=filters.get("order_dir", "desc").lower(),
                            rating_min=filters.get("rating_min"),
                            rating_max=filters.get("rating_max"),
                            difficulty_min=filters.get("difficulty_min"),
                            difficulty_max=filters.get("difficulty_max"),
                            year_from=filters.get("year_from"),
                            year_to=filters.get("year_to"),
                            offset=page * limit,
                            limit=limit,
                            direct_only=bool(filters.get("direct_only", False)),
                        )
                        has_more = (page + 1) * limit < total
                        self._safe_emit(self._bridge.catalogLoaded, req_id, games, total, has_more)
            except Exception as exc:
                self._safe_emit(self._bridge.catalogFailed, req_id, str(exc))

        self._spawn(_run)

    def _on_catalog_loaded(self, req_id: int, games: list, total: int, has_more: bool):
        if self._closed or req_id != self._req_seq:
            return
        self.btn_search.setEnabled(True)
        if self.btn_random is not None:
            self.btn_random.setEnabled(True)
        self._games = list(games)
        self._total = total
        self._has_more = has_more
        self._rebuild_list_widgets()

        if not self._games:
            self.lbl_list_status.setText(tr("lib.empty"))
            self.lbl_list_status.show()
            self.lbl_page.setText("")
        else:
            self.lbl_list_status.hide()
            if total >= 0:
                self.lbl_page.setText(tr("lib.page_info_total", page=self._page + 1, total=f"{total:,}"))
            else:
                self.lbl_page.setText(tr("lib.page_info_simple", page=self._page + 1, count=len(self._games)))
            self.list_games.blockSignals(True)
            self.list_games.setCurrentRow(0)
            self.list_games.blockSignals(False)
            self._on_row_selected(0)

        self.btn_prev.setEnabled(self._page > 0 and not self._random_mode)
        self.btn_next.setEnabled(self._has_more and not self._random_mode)

    def _on_catalog_failed(self, req_id: int, msg: str):
        if self._closed or req_id != self._req_seq:
            return
        self.btn_search.setEnabled(True)
        if self.btn_random is not None:
            self.btn_random.setEnabled(True)
        self.lbl_list_status.setText(tr("lib.load_err", msg=msg))
        self.lbl_list_status.show()
        self.btn_prev.setEnabled(self._page > 0)
        self.btn_next.setEnabled(False)

    def _rebuild_list_widgets(self):
        prev_row = self.list_games.currentRow()
        self.list_games.blockSignals(True)
        self.list_games.clear()
        for game in self._games:
            is_local = online.find_local_downloaded_game(self._download_dir, game.title, game.game_id) is not None
            item = QListWidgetItem()
            card = _GameCardWidget(game, is_local=is_local)
            item.setSizeHint(QSize(0, 54))
            self.list_games.addItem(item)
            self.list_games.setItemWidget(item, card)
        if 0 <= prev_row < len(self._games):
            self.list_games.setCurrentRow(prev_row)
        self.list_games.blockSignals(False)

    def _on_card_double_clicked(self, _item):
        if self._local_game_path is not None and self._local_game_path.is_file():
            self.gameReadyToLoad.emit(str(self._local_game_path))
        elif self.btn_primary_dl.isEnabled():
            self._on_primary_action()

    def _switch_detail_tab(self, idx: int):
        self.det_pages.setCurrentIndex(idx)
        if idx == 1 and self._selected is not None and self.source == "archive":
            self._ensure_archive_reviews(self._selected)

    def _on_row_selected(self, row: int):
        if row < 0 or row >= len(self._games):
            return
        game = self._games[row]
        self._selected = game
        self._mirror = self._mirror_cache.get(game.game_id)
        self._render_detail(game)

        if self.source == "df":
            cached = self._detail_cache.get(game.game_id)
            if cached is not None:
                det, img, revs = cached
                self._selected = det
                self.lbl_detail_note.hide()
                self._render_detail(det, img, revs)
            else:
                self.lbl_detail_note.setText(tr("lib.loading_detail"))
                self.lbl_detail_note.show()
                self._render_reviews(None, loading=True)
                self._ensure_df_detail(game.game_id)
        else:
            cached_revs = self._reviews_cache.get(game.game_id)
            if cached_revs is not None:
                self._render_reviews(cached_revs)
            else:
                self.btn_det_reviews.setText(
                    tr("lib.tab_reviews_n", n=game.rating_count) if game.rating_count else tr("lib.tab_reviews")
                )
                if self.det_pages.currentIndex() == 1:
                    self._ensure_archive_reviews(game)
                else:
                    self._render_reviews(None, loading=False)

    def _ensure_df_detail(self, game_id: int):
        if game_id in self._pending_detail_ids or game_id in self._detail_cache:
            return
        self._pending_detail_ids.add(game_id)

        def _run():
            try:
                detail = online.fetch_df_detail(game_id)
                reviews = list(detail.reviews)
                try:
                    full_reviews = online.fetch_df_reviews(game_id, limit=25, timeout=10.0)
                    if full_reviews:
                        reviews = full_reviews
                except Exception:
                    pass
                img_bytes = b""
                for url in detail.screenshot_urls[:2]:
                    try:
                        img_bytes = online.fetch_image_bytes(url, timeout=8.0)
                        if img_bytes:
                            break
                    except Exception:
                        continue
                self._safe_emit(self._bridge.detailLoaded, game_id, detail, img_bytes, reviews)
            except Exception as exc:
                self._safe_emit(self._bridge.detailFailed, game_id, str(exc))

        self._spawn(_run)

    def _ensure_archive_reviews(self, game: online.CatalogGame):
        if game.game_id in self._reviews_cache:
            self._render_reviews(self._reviews_cache[game.game_id])
            return
        self._render_reviews(None, loading=True)
        if game.game_id in self._pending_review_ids:
            return
        self._pending_review_ids.add(game.game_id)
        gid, title = game.game_id, game.title

        def _run():
            try:
                _, reviews = online.find_df_reviews_by_title(title, limit=25, timeout=12.0)
            except Exception:
                reviews = []
            self._safe_emit(self._bridge.archiveReviewsLoaded, gid, reviews)

        self._spawn(_run)

    def _on_archive_reviews_loaded(self, game_id: int, reviews: list):
        self._pending_review_ids.discard(game_id)
        if self._closed:
            return
        self._reviews_cache[game_id] = list(reviews)
        if self._selected and self._selected.game_id == game_id:
            self._render_reviews(reviews)

    def _on_detail_loaded(self, game_id: int, detail: online.CatalogGame, img_bytes: bytes, reviews: list):
        self._pending_detail_ids.discard(game_id)
        if self._closed:
            return
        self._detail_cache[game_id] = (detail, img_bytes, list(reviews))
        if self._selected and self._selected.game_id == game_id:
            self._selected = detail
            self.lbl_detail_note.hide()
            self._render_detail(detail, img_bytes, reviews)

    def _on_detail_failed(self, game_id: int, _msg: str):
        self._pending_detail_ids.discard(game_id)
        if self._closed:
            return
        if self._selected and self._selected.game_id == game_id:
            self.lbl_detail_note.hide()
            self._render_reviews([], loading=False)

    def _effective_download_url(self) -> tuple[str, bool]:
        if self._mirror and self._mirror.download_url and self._mirror.is_direct_download:
            return self._mirror.download_url, True
        if self._selected:
            return self._selected.download_url, self._selected.is_direct_download
        return "", False

    def _refresh_local_badge(self, game: online.CatalogGame):
        self._local_game_path = online.find_local_downloaded_game(self._download_dir, game.title, game.game_id)
        self.local_box.setVisible(self._local_game_path is not None)

    def _populate_tag_chips(self, tags: tuple[str, ...]):
        while self.tags_grid.count():
            item = self.tags_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        if not tags:
            self.tags_wrap.hide()
            return
        self.tags_wrap.show()
        cols = 4
        for idx, tag in enumerate(tags[:12]):
            btn = QPushButton(f"#{tag}")
            btn.setToolTip(tr("lib.tag_click_tip"))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(22)
            btn.setStyleSheet(
                "QPushButton { background:#f3efe8; color:#4f4842; border:1px solid #dfd8cc; border-radius:4px;"
                " font-family:Consolas,monospace; font-size:10.5px; font-weight:normal;"
                " padding:1px 6px; min-height:16px; }"
                "QPushButton:hover { background:#faecef; color:#b5283d; border-color:#df9da7; }"
            )
            btn.clicked.connect(lambda _=False, t=tag: self._filter_by_tag_chip(t))
            self.tags_grid.addWidget(btn, idx // cols, idx % cols)

    def _render_reviews(self, reviews: list[online.GameReview] | None, *, loading: bool = False):
        while self.rev_layout.count():
            item = self.rev_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        if loading:
            lbl = QLabel(tr("lib.reviews_loading"))
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet("font-size:11.5px; color:#b5283d; padding:18px 8px;")
            self.rev_layout.addWidget(lbl)
            self.rev_layout.addStretch(1)
            return

        if not reviews:
            if reviews is not None:
                self.btn_det_reviews.setText(tr("lib.tab_reviews"))
            lbl = QLabel(tr("lib.reviews_empty"))
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet("font-size:11.5px; color:#8c847a; padding:18px 8px;")
            self.rev_layout.addWidget(lbl)
            self.rev_layout.addStretch(1)
            return

        self.btn_det_reviews.setText(tr("lib.tab_reviews_n", n=len(reviews)))
        for rev in reviews[:30]:
            self.rev_layout.addWidget(_ReviewCardWidget(rev))
        self.rev_layout.addStretch(1)

    def _render_detail(self, game: online.CatalogGame, img_bytes: bytes = b"",
                       reviews: list[online.GameReview] | None = None):
        self.lbl_det_title.setText(game.title or f"#{game.game_id}")
        creators = ", ".join(game.creators) if game.creators else tr("lib.creator_unknown")
        sub = [creators]
        if game.release_date:
            sub.append(game.release_date)
        if game.engine:
            sub.append(game.engine)
        self.lbl_det_sub.setText(" · ".join(sub))

        _, rfg, _ = _rating_colors(game.rating)
        self._lbl_v_rating.setText(f"{game.rating:.1f}" if game.rating is not None else "—")
        self._lbl_v_rating.setStyleSheet(
            f"font-family:Consolas,monospace; font-size:15px; font-weight:bold; color:{rfg}; background:transparent;"
        )
        _, dfg, _ = _diff_colors(game.difficulty)
        self._lbl_v_diff.setText(f"{game.difficulty:.1f}" if game.difficulty is not None else "—")
        self._lbl_v_diff.setStyleSheet(
            f"font-family:Consolas,monospace; font-size:15px; font-weight:bold; color:{dfg}; background:transparent;"
        )
        if self.source == "df":
            self._lbl_v_extra.setText(str(game.rating_count) if game.rating_count else "—")
        else:
            self._lbl_v_extra.setText(_fmt_bytes(game.file_size))

        self._refresh_local_badge(game)
        self._populate_tag_chips(game.tags)

        # Only show screenshot box if an actual image decoded cleanly
        if img_bytes:
            pm = QPixmap()
            if pm.loadFromData(img_bytes):
                scaled = pm.scaled(360, 120, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
                self.lbl_screenshot.setPixmap(scaled)
                self.ss_frame.show()
            else:
                self.ss_frame.hide()
        else:
            self.ss_frame.hide()

        desc_txt = (game.description or "").strip()[:400]
        self.lbl_desc.setText(desc_txt)
        self.lbl_desc.setVisible(bool(desc_txt))

        if reviews is not None:
            self._render_reviews(reviews)
        elif game.reviews:
            self._render_reviews(list(game.reviews))

        dl_url, is_direct = self._effective_download_url()
        busy = self._dl_running
        self.btn_primary_dl.setEnabled(bool(dl_url) and not busy)
        if is_direct:
            self.btn_primary_dl.setObjectName("btnLaunch")
            self.btn_primary_dl.setText(
                tr("lib.redownload_btn") if self._local_game_path else tr("lib.download_btn")
            )
            self.btn_primary_dl.setIcon(pixel_icon("download", 1))
        elif dl_url:
            self.btn_primary_dl.setObjectName("btnInspector")
            self.btn_primary_dl.setText(tr("lib.open_dl_link"))
            self.btn_primary_dl.setIcon(pixel_icon("globe", 1))
        else:
            self.btn_primary_dl.setObjectName("btnInspector")
            self.btn_primary_dl.setText(tr("lib.badge_nolink"))
        self.btn_primary_dl.style().unpolish(self.btn_primary_dl)
        self.btn_primary_dl.style().polish(self.btn_primary_dl)

        if self.source == "df" and not is_direct:
            self.btn_find_mirror.setEnabled(not busy)
            self.btn_find_mirror.show()
        else:
            self.btn_find_mirror.hide()

        if self._mirror and self._mirror.is_direct_download:
            self.lbl_mirror_note.setText(tr("lib.mirror_found", size=_fmt_bytes(self._mirror.file_size)))
            self.lbl_mirror_note.show()
        elif self.source == "df" and game.game_id in self._mirror_cache and self._mirror_cache[game.game_id] is None:
            self.lbl_mirror_note.setText(tr("lib.mirror_not_found"))
            self.lbl_mirror_note.show()
        else:
            self.lbl_mirror_note.hide()

        self.btn_open_page.setEnabled(bool(game.page_url))
        self.btn_copy_link.setEnabled(bool(dl_url or game.page_url))

    def _on_find_mirror(self):
        if not self._selected:
            return
        gid, title = self._selected.game_id, self._selected.title
        self.btn_find_mirror.setEnabled(False)
        self.lbl_mirror_note.setText(tr("lib.mirror_searching"))
        self.lbl_mirror_note.show()
        if gid in self._pending_mirror_ids:
            return
        self._pending_mirror_ids.add(gid)

        def _run():
            try:
                mirror = online.find_archive_mirror(title)
            except Exception:
                mirror = None
            self._safe_emit(self._bridge.mirrorFound, gid, mirror)

        self._spawn(_run)

    def _on_mirror_found(self, game_id: int, mirror):
        self._pending_mirror_ids.discard(game_id)
        if self._closed:
            return
        self._mirror_cache[game_id] = mirror
        if self._selected and self._selected.game_id == game_id:
            self._mirror = mirror
            cached = self._detail_cache.get(game_id)
            img = cached[1] if cached else b""
            revs = cached[2] if cached else None
            self._render_detail(self._selected, img, revs)

    def _on_open_game_page(self):
        if self._selected and self._selected.page_url:
            webbrowser.open(self._selected.page_url)

    def _on_copy_link(self):
        dl_url, _ = self._effective_download_url()
        target = dl_url or (self._selected.page_url if self._selected else "")
        if target:
            QGuiApplication.clipboard().setText(target)
            self.lbl_dl_status.setText(tr("lib.copied"))

    def _on_load_local(self):
        if self._local_game_path and self._local_game_path.is_file():
            self.gameReadyToLoad.emit(str(self._local_game_path))

    def _on_primary_action(self):
        if not self._selected:
            return
        dl_url, is_direct = self._effective_download_url()
        if not dl_url:
            return
        if not is_direct:
            webbrowser.open(dl_url)
            return

        folder_name = online.sanitize_folder_name(self._selected.title, self._selected.game_id)
        self._last_result = None
        self._dl_seq += 1
        dl_id = self._dl_seq
        self._dl_running = True
        cancel_ev = threading.Event()
        self._dl_cancel_event = cancel_ev
        self._active_dl_title = self._selected.title or folder_name
        self.lbl_dl_title.setText(self._active_dl_title[:34] + ("…" if len(self._active_dl_title) > 34 else ""))
        self.lbl_dl_title.show()
        self.dl_progress.setRange(0, 100)
        self.dl_progress.setValue(0)
        self.dl_progress.show()
        self.btn_cancel_dl.show()
        self.btn_cancel_dl.setEnabled(True)
        self.btn_load_now.hide()
        self.btn_open_extracted.hide()
        self.btn_primary_dl.setEnabled(False)
        self.lbl_dl_status.setStyleSheet("font-family:Consolas,monospace; font-size:11px; color:#b5283d; background:transparent;")
        self.lbl_dl_status.setText(tr("lib.downloading_unknown", done="0 KB", speed="0 KB/s"))

        dest_root = self._download_dir

        def _run():
            try:
                def _cb(received: int, total: int | None, speed_bps: float, phase: str):
                    self._safe_emit(
                        self._bridge.dlProgress, dl_id, int(received),
                        -1 if total is None else int(total), float(speed_bps), phase,
                    )

                res = online.download_and_extract(
                    dl_url, dest_root, folder_name,
                    progress_cb=_cb, cancel_event=cancel_ev,
                )
                self._safe_emit(self._bridge.dlDone, dl_id, res)
            except online.DownloadCancelled:
                self._safe_emit(self._bridge.dlCancelled, dl_id)
            except Exception as exc:
                self._safe_emit(self._bridge.dlFailed, dl_id, str(exc))

        self._spawn(_run)

    def _on_cancel_download(self):
        if self._dl_cancel_event is not None:
            self._dl_cancel_event.set()
            self.btn_cancel_dl.setEnabled(False)

    def _on_dl_progress(self, dl_id: int, received: int, total: int, speed_bps: float, phase: str):
        if self._closed or dl_id != self._dl_seq:
            return
        if phase == "extracting":
            self.dl_progress.setRange(0, 0)
            self.lbl_dl_status.setStyleSheet("font-family:Consolas,monospace; font-size:11px; color:#a36012; background:transparent;")
            self.lbl_dl_status.setText(tr("lib.extracting"))
            return
        if total > 0:
            pct = min(100, int(received * 100 / total))
            self.dl_progress.setRange(0, 100)
            self.dl_progress.setValue(pct)
            eta = _fmt_eta((total - received) / speed_bps) if speed_bps > 100 else "—"
            self.lbl_dl_status.setText(
                tr("lib.downloading", done=_fmt_bytes(received), total=_fmt_bytes(total),
                   pct=pct, speed=_fmt_speed(speed_bps), eta=eta)
            )
        else:
            self.dl_progress.setRange(0, 0)
            self.lbl_dl_status.setText(
                tr("lib.downloading_unknown", done=_fmt_bytes(received), speed=_fmt_speed(speed_bps))
            )

    def _on_dl_done(self, dl_id: int, result: online.DownloadResult):
        if self._closed or dl_id != self._dl_seq:
            return
        self._dl_running = False
        self._dl_cancel_event = None
        self._last_result = result
        self.dl_progress.setRange(0, 100)
        self.dl_progress.setValue(100)
        self.btn_cancel_dl.hide()
        self.btn_cancel_dl.setEnabled(True)
        self.btn_primary_dl.setEnabled(True)
        self.btn_open_extracted.show()
        self.lbl_dl_status.setStyleSheet("font-family:Consolas,monospace; font-size:11px; color:#2f7d4b; background:transparent;")
        if result.primary_game_path is not None:
            self.lbl_dl_status.setText(tr("lib.dl_done_ready", name=result.primary_game_path.name))
            self.btn_load_now.show()
        else:
            self.lbl_dl_status.setText(result.note or tr("lib.dl_done_folder"))
            self.btn_load_now.hide()
        if self._selected is not None:
            self._refresh_local_badge(self._selected)
        if self._games:
            self._rebuild_list_widgets()

    def _on_dl_cancelled(self, dl_id: int):
        if self._closed or dl_id != self._dl_seq:
            return
        self._dl_running = False
        self._dl_cancel_event = None
        self.dl_progress.hide()
        self.btn_cancel_dl.hide()
        self.btn_cancel_dl.setEnabled(True)
        self.btn_primary_dl.setEnabled(True)
        self.lbl_dl_status.setText(tr("lib.dl_cancelled"))

    def _on_dl_failed(self, dl_id: int, msg: str):
        if self._closed or dl_id != self._dl_seq:
            return
        self._dl_running = False
        self._dl_cancel_event = None
        self.dl_progress.hide()
        self.btn_cancel_dl.hide()
        self.btn_cancel_dl.setEnabled(True)
        self.btn_primary_dl.setEnabled(True)
        self.lbl_dl_status.setText(tr("lib.dl_failed", msg=msg))

    def _on_load_downloaded(self):
        if self._last_result and self._last_result.primary_game_path:
            self.gameReadyToLoad.emit(str(self._last_result.primary_game_path))

    def _on_open_extracted(self):
        if self._last_result and self._last_result.extract_dir.exists():
            try:
                os.startfile(str(self._last_result.extract_dir))
            except OSError:
                pass

    def retranslate_ui(self):
        self.ed_search.setPlaceholderText(
            tr("lib.search_ph_df") if self.source == "df" else tr("lib.search_ph_archive")
        )
        self.btn_search.setText(tr("lib.search_btn"))
        self.btn_sort_dir.setToolTip(tr("lib.sort_dir_desc") if self._sort_desc else tr("lib.sort_dir_asc"))
        self._populate_sort_combo()
        self._populate_tag_combo()
        self._populate_engine_combo()
        self._populate_exclude_combo()
        self._refresh_filter_badge()
        self.lbl_f_author.setText(tr("lib.filter_author"))
        self.ed_author.setPlaceholderText(tr("lib.filter_author_ph"))
        self.lbl_f_rating.setText(tr("lib.filter_rating"))
        self.lbl_f_diff.setText(tr("lib.filter_diff"))
        self.lbl_f_year.setText(tr("lib.filter_year"))
        if self.lbl_f_engine is not None:
            self.lbl_f_engine.setText(tr("lib.filter_engine"))
        if self.lbl_f_exclude is not None:
            self.lbl_f_exclude.setText(tr("lib.filter_exclude"))
        if self.chk_direct is not None:
            self.chk_direct.setText(tr("lib.direct_only"))
            self.chk_direct.setToolTip(tr("lib.direct_only_tip"))
        if self.chk_has_dl is not None:
            self.chk_has_dl.setText(tr("lib.filter_has_dl"))
        self.btn_filter_reset.setText(tr("common.reset"))
        self.btn_filter_apply.setText(tr("lib.filter_apply"))
        if self.btn_random is not None:
            self.btn_random.setText(tr("lib.random_btn"))
            self.btn_random.setToolTip(tr("lib.random_tip"))
        self.btn_open_home.setText(tr("lib.open_web_page"))
        self.lbl_dl_dir_title.setText(tr("lib.dl_dir_label"))
        self.btn_change_dir.setText(tr("lib.change_dir"))
        self.btn_open_dl_dir.setText(tr("lib.open_dl_dir"))
        self.btn_prev.setText(tr("lib.prev_page"))
        self.btn_next.setText(tr("lib.next_page"))
        self._lbl_k_rating.setText(tr("lib.stat_rating"))
        self._lbl_k_diff.setText(tr("lib.stat_diff"))
        self._lbl_k_extra.setText(tr("lib.stat_reviews") if self.source == "df" else tr("lib.stat_size"))
        self.btn_det_overview.setText(tr("lib.tab_overview"))
        self.btn_det_reviews.setText(tr("lib.tab_reviews"))
        self.lbl_local_ready.setText(tr("lib.local_ready"))
        self.btn_local_load.setText(tr("lib.load_now_btn"))
        self.btn_find_mirror.setText(tr("lib.find_mirror"))
        self.btn_open_page.setText(tr("lib.open_web_page"))
        self.btn_copy_link.setText(tr("lib.copy_link"))
        self.btn_cancel_dl.setText(tr("common.cancel"))
        self.btn_load_now.setText(tr("lib.load_now_btn"))
        self.btn_open_extracted.setText(tr("lib.open_extracted"))
        if not self._active_dl_title and self._last_result is None:
            self.lbl_dl_status.setText(tr("lib.dl_dock_idle"))
        if self._games:
            self._rebuild_list_widgets()
            if self._total >= 0:
                self.lbl_page.setText(tr("lib.page_info_total", page=self._page + 1, total=f"{self._total:,}"))
            else:
                self.lbl_page.setText(tr("lib.page_info_simple", page=self._page + 1, count=len(self._games)))
        if self._selected is not None:
            cached = self._detail_cache.get(self._selected.game_id)
            img = cached[1] if cached else b""
            revs = cached[2] if cached else self._reviews_cache.get(self._selected.game_id)
            self._render_detail(self._selected, img, revs)
        else:
            self.lbl_det_title.setText(tr("lib.select_hint"))

    def shutdown(self):
        self._closed = True
        if self._dl_cancel_event is not None:
            self._dl_cancel_event.set()


class UnifiedLibraryWidget(QWidget):
    """Single Game Library view with an in-page switcher between Fangame Archive and Delicious Fruit."""

    gameReadyToLoad = Signal(str)
    downloadDirChanged = Signal(str)

    def __init__(self, download_dir: Path, parent=None):
        super().__init__(parent)
        self._download_dir = Path(download_dir)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Compact sub-header bar for picking Fangame Archive vs Delicious Fruit
        bar = QFrame(objectName="navStrip")
        bar.setFixedHeight(36)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(10, 4, 10, 4)
        bl.setSpacing(8)

        self.lbl_source = QLabel(tr("lib.source_label"))
        self.lbl_source.setStyleSheet("font-size:11.5px; color:#857c72; font-weight:bold; background:transparent;")

        self.src_group = QButtonGroup(self)
        self.src_group.setExclusive(True)

        self.btn_src_archive = QPushButton(tr("tab.archive"), objectName="tpSeg")
        self.btn_src_archive.setIcon(pixel_icon("library", 1))
        self.btn_src_archive.setCheckable(True)
        self.btn_src_archive.setChecked(True)
        self.btn_src_archive.setFixedHeight(26)

        self.btn_src_df = QPushButton(tr("tab.df"), objectName="tpSeg")
        self.btn_src_df.setIcon(pixel_icon("fruit", 1))
        self.btn_src_df.setCheckable(True)
        self.btn_src_df.setFixedHeight(26)

        self.src_group.addButton(self.btn_src_archive, 0)
        self.src_group.addButton(self.btn_src_df, 1)
        self.src_group.idClicked.connect(self._switch_source)

        bl.addWidget(self.lbl_source)
        bl.addWidget(self.btn_src_archive)
        bl.addWidget(self.btn_src_df)
        bl.addStretch(1)
        root.addWidget(bar)

        self.stack = QStackedWidget()
        self.archive_browser = LibraryBrowserWidget("archive", self._download_dir)
        self.df_browser = LibraryBrowserWidget("df", self._download_dir)
        for browser in (self.archive_browser, self.df_browser):
            browser.gameReadyToLoad.connect(self.gameReadyToLoad.emit)
            browser.downloadDirChanged.connect(self._sync_download_dir)
        self.stack.addWidget(self.archive_browser)
        self.stack.addWidget(self.df_browser)
        root.addWidget(self.stack, 1)

    def _switch_source(self, idx: int):
        self.stack.setCurrentIndex(idx)
        if idx == 0:
            self.archive_browser.ensure_loaded()
        else:
            self.df_browser.ensure_loaded()

    def _sync_download_dir(self, path_str: str):
        self.set_download_dir(Path(path_str))
        self.downloadDirChanged.emit(path_str)

    def set_download_dir(self, path: Path):
        self._download_dir = Path(path)
        self.archive_browser.set_download_dir(self._download_dir)
        self.df_browser.set_download_dir(self._download_dir)

    def ensure_loaded(self):
        if self.stack.currentIndex() == 0:
            self.archive_browser.ensure_loaded()
        else:
            self.df_browser.ensure_loaded()

    def retranslate_ui(self):
        self.lbl_source.setText(tr("lib.source_label"))
        self.btn_src_archive.setText(tr("tab.archive"))
        self.btn_src_df.setText(tr("tab.df"))
        self.archive_browser.retranslate_ui()
        self.df_browser.retranslate_ui()

    def shutdown(self):
        self.archive_browser.shutdown()
        self.df_browser.shutdown()
