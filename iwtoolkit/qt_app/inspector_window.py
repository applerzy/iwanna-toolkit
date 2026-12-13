"""Window 2: Standalone Native Qt6 Room Blueprint Inspector & GM Project Unpacker IDE."""

import os
from pathlib import Path
from PySide6.QtCore import Qt, QPointF, QRectF, QThread, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QGuiApplication, QImage, QPainter, QPen, QPixmap, QTransform,
)
from PySide6.QtWidgets import (
    QComboBox, QFrame, QGraphicsItem, QGraphicsPixmapItem, QGraphicsRectItem,
    QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSplitter, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ..detector import RECOGNIZED_ENGINES
from ..gm8 import exporter as gm8_export
from ..gms import exporter as gms_export
from ..models import workspace_temp
from ..web.server import GM8, output_directory, publish_files
from .i18n import tr
from .pixel_art import pixel_icon, pixel_pixmap
from .theme import GmlHighlighter


class ExportWorker(QThread):
    finishedOk = Signal(str, str, dict)
    failed = Signal(str)

    def __init__(self, entry, fmt: str):
        super().__init__()
        self._entry = entry
        self._fmt = fmt

    def run(self):
        try:
            entry = self._entry
            fmt = self._fmt
            gm8 = entry.source.engine in GM8
            if fmt == "gmk":
                if entry.source.engine != "gm80":
                    raise ValueError(tr("insp.gmk_only"))
                fmt = "auto"
            out = output_directory({}, entry, "exported", entry.source.path)
            exporter = gm8_export if gm8 else gms_export
            with workspace_temp() as temp:
                stage = Path(temp) / "exported"
                result = exporter.export_game(entry.source, stage, fmt)
                publish_files(stage, out)
                out_path = str(out / result.relative_to(stage))
            stats = {k: len(entry.groups[k]) for k in ("rooms", "objects", "scripts", "sprites")}
            self.finishedOk.emit(out_path, str(out), stats)
        except Exception as exc:
            self.failed.emit(str(exc))


class PixelRoomView(QGraphicsView):
    """60fps hardware-accelerated nearest-neighbor pixel room viewport."""

    hovered = Signal(int, int, object)
    instanceClicked = Signal(object)
    playAtRequested = Signal(int, int)
    zoomChanged = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setBackgroundBrush(QColor("#11121a"))
        self.setRenderHints(QPainter.RenderHint.TextAntialiasing)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setMouseTracking(True)

        self._zoom = 1.0
        self._panning = False
        self._pan_start = None
        self._moved = False
        self._room_data = None
        self._instances = []
        self._selected_id = None
        self._pixmap_cache: dict[tuple[str, int], QPixmap] = {}
        self._entry = None
        self._flags = {"grid": False, "hidden": True, "hazards": True, "names": False}

    def set_entry(self, entry):
        self._entry = entry
        self._pixmap_cache.clear()
        self._room_data = None
        self._instances = []
        self._selected_id = None
        self._scene.clear()

    def set_flag(self, key: str, value: bool):
        self._flags[key] = value
        if self._room_data is not None:
            self.render_room(self._room_data, keep_view=True)

    def set_selected(self, inst_id):
        self._selected_id = inst_id
        if self._room_data is not None:
            self.render_room(self._room_data, keep_view=True)

    def _get_pixmap(self, kind: str, idx: int) -> QPixmap | None:
        if idx is None or idx < 0 or self._entry is None:
            return None
        key = (kind, idx)
        if key not in self._pixmap_cache:
            raw = self._entry.image(kind, idx)
            if not raw:
                self._pixmap_cache[key] = QPixmap()
            else:
                img = QImage.fromData(raw, "PNG")
                self._pixmap_cache[key] = QPixmap.fromImage(img)
        pm = self._pixmap_cache[key]
        return None if pm.isNull() else pm

    def render_room(self, room_data: dict, *, keep_view: bool = False):
        self._room_data = room_data
        self._instances = room_data.get("instances", [])
        self._scene.clear()

        w = max(1, int(room_data["width"]))
        h = max(1, int(room_data["height"]))
        self._scene.setSceneRect(-32, -32, w + 64, h + 64)

        # Room backdrop rect
        bg_hex = room_data.get("bg_color") or "#1b1d28"
        bg_rect = QGraphicsRectItem(0, 0, w, h)
        bg_rect.setBrush(QBrush(QColor(bg_hex)))
        bg_rect.setPen(QPen(QColor("#4be3d6"), 1))
        bg_rect.setZValue(-100000)
        self._scene.addItem(bg_rect)

        # Visible backgrounds (non-foreground first)
        for bg in room_data.get("backgrounds", []):
            if not bg.get("visible") or bg.get("foreground"):
                continue
            pm = self._get_pixmap("backgrounds", bg.get("background_index", -1))
            if pm is None:
                continue
            item = QGraphicsPixmapItem(pm)
            item.setTransformationMode(Qt.TransformationMode.FastTransformation)
            if bg.get("stretch"):
                item.setScale(1.0)
                t = QTransform()
                t.scale(w / max(1, pm.width()), h / max(1, pm.height()))
                item.setTransform(t)
            else:
                item.setPos(bg.get("x", 0), bg.get("y", 0))
            item.setZValue(-90000)
            self._scene.addItem(item)

        # Tiles
        for tile in room_data.get("tiles", []):
            pm = self._get_pixmap("backgrounds", tile.get("bg_index", -1))
            if pm is None:
                continue
            tw, th = int(tile.get("w", 0)), int(tile.get("h", 0))
            if tw <= 0 or th <= 0:
                continue
            sub = pm.copy(int(tile.get("bg_x", 0)), int(tile.get("bg_y", 0)), tw, th)
            ti = QGraphicsPixmapItem(sub)
            ti.setTransformationMode(Qt.TransformationMode.FastTransformation)
            ti.setPos(tile.get("x", 0), tile.get("y", 0))
            ti.setZValue(-float(tile.get("depth", 0)))
            self._scene.addItem(ti)

        show_hidden = self._flags["hidden"]
        show_hazards = self._flags["hazards"]
        show_names = self._flags["names"]
        label_font = QFont("Consolas", 8, QFont.Weight.Bold)

        # Instances (already sorted by depth descending from ProjectEntry.room)
        for order, inst in enumerate(self._instances):
            vis = bool(inst.get("visible", True))
            tags = set(inst.get("tags", ()))
            is_hidden = (not vis) or ("hidden" in tags)
            is_trigger = "trigger" in tags
            is_killer = ("killer" in tags) or ("spike" in tags)
            is_plain_block = ("block" in tags) and (not is_trigger) and (not is_killer)

            if not vis and not show_hidden:
                continue

            z_base = -float(inst.get("depth", 0)) + order * 1e-4
            x = float(inst["x"])
            y = float(inst["y"])
            sx = float(inst.get("scale_x", 1.0) or 1.0)
            sy = float(inst.get("scale_y", 1.0) or 1.0)
            rot = float(inst.get("rotation", 0.0) or 0.0)
            ox = float(inst.get("origin_x", 0.0) or 0.0)
            oy = float(inst.get("origin_y", 0.0) or 0.0)
            sw = float(inst.get("sprite_w", 0) or 0)
            sh = float(inst.get("sprite_h", 0) or 0)

            pm = self._get_pixmap("sprites", inst.get("sprite_index", -1))
            if pm is not None:
                pi = QGraphicsPixmapItem(pm)
                pi.setTransformationMode(Qt.TransformationMode.FastTransformation)
                pi.setOffset(-ox, -oy)
                t = QTransform()
                t.translate(x, y)
                t.rotate(-rot)
                t.scale(sx, sy)
                pi.setTransform(t)
                if not vis:
                    pi.setOpacity(0.5)
                pi.setZValue(z_base)
                self._scene.addItem(pi)
                sw = float(pm.width())
                sh = float(pm.height())

            bw = max(16.0, sw)
            bh = max(16.0, sh)
            bx = -ox if pm is not None else -8.0
            by = -oy if pm is not None else -8.0

            def add_box(color: str, dashed: bool, z_off: float, fill_alpha: int = 0):
                rect = QGraphicsRectItem(bx, by, bw, bh)
                pen = QPen(QColor(color), 1.5)
                pen.setCosmetic(True)
                if dashed:
                    pen.setStyle(Qt.PenStyle.DashLine)
                rect.setPen(pen)
                if fill_alpha:
                    c = QColor(color)
                    c.setAlpha(fill_alpha)
                    rect.setBrush(QBrush(c))
                t = QTransform()
                t.translate(x, y)
                t.rotate(-rot)
                t.scale(sx, sy)
                rect.setTransform(t)
                rect.setZValue(50000 + z_off)
                self._scene.addItem(rect)

            if show_hidden and (is_hidden or is_trigger):
                col = "#f6c14a" if is_trigger else ("#818cf8" if is_plain_block else "#e879f9")
                add_box(col, True, 1.0, 38 if not is_plain_block else 18)

            if show_hazards and is_killer:
                add_box("#ff3b5c", False, 2.0, 26)

            if self._selected_id is not None and inst["id"] == self._selected_id:
                add_box("#4be3d6", False, 10.0, 48)

            if show_names and not is_plain_block:
                lbl = QGraphicsSimpleTextItem(inst["object_name"])
                lbl.setFont(label_font)
                lbl.setBrush(QBrush(QColor("#fde68a" if is_trigger else "#f5d0fe" if is_hidden else "#d8f5ff")))
                lbl.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
                lbl.setPos(x + 2, y - 12)
                lbl.setZValue(60000)
                self._scene.addItem(lbl)

        # Optional 32px pixel grid
        if self._flags["grid"]:
            grid_pen = QPen(QColor(150, 175, 220, 62), 1)
            grid_pen.setCosmetic(True)
            for gx in range(0, w + 1, 32):
                line = self._scene.addLine(gx, 0, gx, h, grid_pen)
                line.setZValue(40000)
            for gy in range(0, h + 1, 32):
                line = self._scene.addLine(0, gy, w, gy, grid_pen)
                line.setZValue(40000)

        if not keep_view:
            self.fit_room()

    def fit_room(self):
        if self._room_data is None:
            return
        w = max(1, int(self._room_data["width"]))
        h = max(1, int(self._room_data["height"]))
        self.resetTransform()
        self.fitInView(QRectF(-16, -16, w + 32, h + 32), Qt.AspectRatioMode.KeepAspectRatio)
        self._zoom = self.transform().m11()
        self.zoomChanged.emit(self._zoom)

    def set_zoom(self, target: float):
        target = max(0.15, min(8.0, target))
        factor = target / max(0.01, self._zoom)
        self.scale(factor, factor)
        self._zoom = self.transform().m11()
        self.zoomChanged.emit(self._zoom)

    def _hit_test(self, pt: QPointF):
        if not self._room_data:
            return None
        show_hidden = self._flags["hidden"]
        x, y = pt.x(), pt.y()
        for inst in reversed(self._instances):
            if not inst.get("visible", True) and not show_hidden:
                continue
            ix, iy = float(inst["x"]), float(inst["y"])
            sx = float(inst.get("scale_x", 1.0) or 1.0)
            sy = float(inst.get("scale_y", 1.0) or 1.0)
            ox = float(inst.get("origin_x", 0.0) or 0.0)
            oy = float(inst.get("origin_y", 0.0) or 0.0)
            sw = max(16.0, float(inst.get("sprite_w", 0) or 0))
            sh = max(16.0, float(inst.get("sprite_h", 0) or 0))
            bx = -ox if inst.get("sprite_w", 0) else -8.0
            by = -oy if inst.get("sprite_h", 0) else -8.0
            left = ix + min(bx * sx, (bx + sw) * sx)
            right = ix + max(bx * sx, (bx + sw) * sx)
            top = iy + min(by * sy, (by + sh) * sy)
            bottom = iy + max(by * sy, (by + sh) * sy)
            if left <= x <= right and top <= y <= bottom:
                return inst
        return None

    def wheelEvent(self, event):
        if self._room_data is None:
            return
        delta = event.angleDelta().y()
        factor = 1.2 if delta > 0 else 1 / 1.2
        new_z = max(0.15, min(8.0, self._zoom * factor))
        real_factor = new_z / max(0.01, self._zoom)
        self.scale(real_factor, real_factor)
        self._zoom = self.transform().m11()
        self.zoomChanged.emit(self._zoom)

    def mousePressEvent(self, event):
        if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton):
            self._panning = True
            self._moved = False
            self._pan_start = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._panning and self._pan_start is not None:
            delta = event.position() - self._pan_start
            if abs(delta.x()) > 3 or abs(delta.y()) > 3:
                self._moved = True
            self._pan_start = event.position()
            self.horizontalScrollBar().setValue(int(self.horizontalScrollBar().value() - delta.x()))
            self.verticalScrollBar().setValue(int(self.verticalScrollBar().value() - delta.y()))
        pt = self.mapToScene(event.position().toPoint())
        hit = self._hit_test(pt)
        self.hovered.emit(int(round(pt.x())), int(round(pt.y())), hit)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._panning:
            self._panning = False
            self.setCursor(Qt.CursorShape.ArrowCursor)
            if not self._moved:
                pt = self.mapToScene(event.position().toPoint())
                if event.button() == Qt.MouseButton.LeftButton:
                    hit = self._hit_test(pt)
                    self._selected_id = hit["id"] if hit else None
                    if self._room_data is not None:
                        self.render_room(self._room_data, keep_view=True)
                    self.instanceClicked.emit(hit)
                elif event.button() == Qt.MouseButton.RightButton and self._room_data is not None:
                    rx = max(0, min(int(self._room_data["width"]), int(round(pt.x()))))
                    ry = max(0, min(int(self._room_data["height"]), int(round(pt.y()))))
                    menu = QMenu(self)
                    act = menu.addAction(pixel_icon("play", 1), tr("insp.play_here", rx=rx, ry=ry))
                    if menu.exec(event.globalPosition().toPoint()) == act:
                        self.playAtRequested.emit(rx, ry)
        super().mouseReleaseEvent(event)


class InspectorWindow(QMainWindow):
    """Standalone Native IDE Window for Room Visualization, GML Browsing & Project Export."""

    playRequested = Signal(int, int, int, int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("insp.win_title"))
        self.setWindowIcon(pixel_icon("cherry", 2))
        self.resize(1240, 780)
        self.setMinimumSize(980, 640)

        self._entry = None
        self._meta = None
        self._current_room_idx = None
        self._current_tl_steps: list[int] = []
        self._export_worker = None
        self._last_export_dir = None
        self._current_events = []

        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(6)

        # ---- Top Pixel Toolbar ----
        toolbar = QFrame(objectName="toolbarBox")
        tb = QHBoxLayout(toolbar)
        tb.setContentsMargins(8, 6, 8, 6)
        tb.setSpacing(6)

        logo = QLabel()
        logo.setPixmap(pixel_pixmap("room", 2))
        tb.addWidget(logo)

        self.lbl_game = QLabel(tr("common.not_loaded_game"))
        self.lbl_game.setStyleSheet("font-weight:bold; font-size:13px; color:#23201e;")
        tb.addWidget(self.lbl_game)

        self.lbl_badge = QLabel("IDLE", objectName="engineBadge")
        tb.addWidget(self.lbl_badge)

        tb.addSpacing(8)
        self.btn_fit = None
        for key, text, cb in (
            (None, "-", lambda: self.view.set_zoom(self.view._zoom / 1.25)),
            (None, "100%", lambda: self.view.set_zoom(1.0)),
            (None, "+", lambda: self.view.set_zoom(self.view._zoom * 1.25)),
            ("fit", tr("insp.fit"), lambda: self.view.fit_room()),
        ):
            b = QPushButton(text)
            b.setFixedHeight(26)
            b.clicked.connect(cb)
            if key == "fit":
                self.btn_fit = b
            tb.addWidget(b)

        self.lbl_zoom = QLabel("100%")
        self.lbl_zoom.setStyleSheet("font-family:Consolas,monospace; color:#b5283d; min-width:44px;")
        tb.addWidget(self.lbl_zoom)

        tb.addSpacing(8)
        self.btn_grid = self._layer_btn(tr("insp.grid32"), False, "grid", "")
        self.btn_hidden = self._layer_btn(tr("insp.show_hidden"), True, "hidden", "hidden")
        self.btn_hazard = self._layer_btn(tr("insp.mark_killers"), True, "hazards", "hazard")
        self.btn_names = self._layer_btn(tr("insp.show_names"), False, "names", "")
        for b in (self.btn_grid, self.btn_hidden, self.btn_hazard, self.btn_names):
            tb.addWidget(b)

        tb.addStretch(1)

        self.btn_play_room = QPushButton(tr("insp.play_room"), objectName="btnInspector")
        self.btn_play_room.setIcon(pixel_icon("play", 1))
        self.btn_play_room.setFixedHeight(28)
        self.btn_play_room.setStyleSheet("font-size:12px; min-height:24px; padding:3px 10px;")
        self.btn_play_room.setToolTip(tr("insp.play_room_tip"))
        self.btn_play_room.setEnabled(False)
        self.btn_play_room.clicked.connect(self._play_current_room)
        tb.addWidget(self.btn_play_room)

        self.cmb_export = QComboBox()
        self.cmb_export.setMinimumWidth(145)
        tb.addWidget(self.cmb_export)

        self.btn_export = QPushButton(tr("insp.export_btn"), objectName="btnLaunch")
        self.btn_export.setIcon(pixel_icon("export", 1))
        self.btn_export.setFixedHeight(28)
        self.btn_export.setStyleSheet("font-size:12px; min-height:24px; padding:3px 10px;")
        self.btn_export.clicked.connect(self._run_export)
        tb.addWidget(self.btn_export)

        self.btn_open_export = QPushButton(tr("common.open_dir"))
        self.btn_open_export.setFixedHeight(28)
        self.btn_open_export.setVisible(False)
        self.btn_open_export.clicked.connect(self._open_export_dir)
        tb.addWidget(self.btn_open_export)

        outer.addWidget(toolbar)

        # ---- Main 3-Pane Native Splitter ----
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        # Left Pane: Resource Tree + Global Code Search
        left = QFrame(objectName="bevelBox")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(6, 6, 6, 6)
        ll.setSpacing(6)

        search_row = QHBoxLayout()
        search_row.setSpacing(4)
        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText(tr("insp.search_ph"))
        self.ed_search.returnPressed.connect(self._run_search)
        self.btn_search = QPushButton(tr("insp.search_btn"))
        self.btn_search.setIcon(pixel_icon("search", 1))
        self.btn_search.clicked.connect(self._run_search)
        search_row.addWidget(self.ed_search, 1)
        search_row.addWidget(self.btn_search)
        ll.addLayout(search_row)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.itemClicked.connect(self._on_tree_click)
        ll.addWidget(self.tree, 1)

        # Center Pane: Pixel Room Blueprint Canvas
        center = QFrame(objectName="bevelBox")
        cl = QVBoxLayout(center)
        cl.setContentsMargins(4, 4, 4, 4)
        cl.setSpacing(4)

        self.view = PixelRoomView()
        self.view.hovered.connect(self._on_hover)
        self.view.instanceClicked.connect(self._on_instance_clicked)
        self.view.playAtRequested.connect(self._play_at_point)
        self.view.zoomChanged.connect(lambda z: self.lbl_zoom.setText(f"{int(round(z * 100))}%"))
        cl.addWidget(self.view, 1)

        map_foot = QHBoxLayout()
        map_foot.setContentsMargins(4, 2, 4, 2)
        self.lbl_coords = QLabel(tr("insp.coords_empty"))
        self.lbl_coords.setStyleSheet("font-family:Consolas,monospace; color:#b5283d; font-size:12px;")
        self.lbl_room_meta = QLabel(tr("insp.select_room_hint"))
        self.lbl_room_meta.setStyleSheet("color:#756d65; font-size:12px;")
        map_foot.addWidget(self.lbl_coords)
        map_foot.addSpacing(12)
        map_foot.addWidget(self.lbl_room_meta, 1)
        cl.addLayout(map_foot)

        # Right Pane: Inspector + GML Code Viewer
        right = QFrame(objectName="bevelBox")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(8, 8, 8, 8)
        rl.setSpacing(6)

        head_row = QHBoxLayout()
        self.lbl_inspect_title = QLabel(tr("insp.props_header"))
        self.lbl_inspect_title.setStyleSheet("font-weight:bold; font-size:13px; color:#23201e;")
        self.btn_play_tl = QPushButton(tr("insp.play_frame"), objectName="btnInspector")
        self.btn_play_tl.setFixedHeight(24)
        self.btn_play_tl.setStyleSheet("font-size:11px; min-height:20px; padding:2px 8px;")
        self.btn_play_tl.setVisible(False)
        self.btn_play_tl.clicked.connect(self._play_selected_tl_moment)
        self.btn_copy = QPushButton(tr("insp.copy_code"))
        self.btn_copy.setFixedHeight(24)
        self.btn_copy.clicked.connect(self._copy_code)
        head_row.addWidget(self.lbl_inspect_title, 1)
        head_row.addWidget(self.btn_play_tl)
        head_row.addWidget(self.btn_copy)
        rl.addLayout(head_row)

        self.lbl_inspect_sub = QLabel("")
        self.lbl_inspect_sub.setWordWrap(True)
        self.lbl_inspect_sub.setStyleSheet("font-family:Consolas,monospace; color:#756d65; font-size:11.5px;")
        rl.addWidget(self.lbl_inspect_sub)

        self.event_list = QListWidget()
        self.event_list.setMaximumHeight(125)
        self.event_list.currentRowChanged.connect(self._on_event_selected)
        rl.addWidget(self.event_list)

        self.code_edit = QPlainTextEdit()
        self.code_edit.setReadOnly(True)
        self.code_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self._highlighter = GmlHighlighter(self.code_edit.document())
        rl.addWidget(self.code_edit, 1)

        splitter.addWidget(left)
        splitter.addWidget(center)
        splitter.addWidget(right)
        splitter.setSizes([280, 600, 360])
        outer.addWidget(splitter, 1)

        # Bottom Progress + Status Bar
        self.progress = QProgressBar(objectName="pixelProgress")
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        outer.addWidget(self.progress)

        status = QFrame(objectName="statusBox")
        sl = QHBoxLayout(status)
        sl.setContentsMargins(8, 4, 8, 4)
        self.lbl_status = QLabel(tr("common.ready"))
        self.lbl_status.setStyleSheet("color:#857c72; font-size:12px;")
        sl.addWidget(self.lbl_status, 1)
        outer.addWidget(status)

    def _layer_btn(self, label: str, checked: bool, flag_key: str, kind: str) -> QPushButton:
        b = QPushButton(label, objectName="layerBtn")
        b.setCheckable(True)
        b.setChecked(checked)
        if kind:
            b.setProperty("kind", kind)
        b.toggled.connect(lambda val, k=flag_key: self.view.set_flag(k, val))
        return b

    def load_entry(self, entry):
        self._entry = entry
        self._meta = entry.metadata()
        self.view.set_entry(entry)
        self.btn_open_export.setVisible(False)
        self._last_export_dir = None

        self.lbl_game.setText(self._meta["name"])
        eng = self._engine_tag(self._meta)
        self.lbl_badge.setText(eng)
        self.lbl_badge.setProperty("warn", not self._meta["can_patch"])
        self.lbl_badge.style().unpolish(self.lbl_badge)
        self.lbl_badge.style().polish(self.lbl_badge)

        # Export format choices
        self._populate_export_choices()
        self.btn_export.setEnabled(bool(self._meta["can_export"]))
        self.btn_play_room.setEnabled(bool(self._meta["can_patch"] and self._meta["rooms"]))

        # Build GameMaker-style native resource tree
        self.tree.clear()
        rooms = self._meta["rooms"]
        objs = self._meta["objects"]
        scripts = self._meta["scripts"]
        timelines = (entry.project.metadata.get("timelines", []) if entry.project else [])

        root_rooms = QTreeWidgetItem([f"Rooms ({len(rooms)})"])
        root_rooms.setIcon(0, pixel_icon("room", 1))
        for r in rooms:
            item = QTreeWidgetItem([f"#{r['index']}  {r['name']}  ({r['instance_count']})"])
            item.setData(0, Qt.ItemDataRole.UserRole, ("room", r["index"]))
            root_rooms.addChild(item)

        root_objs = QTreeWidgetItem([f"Objects ({len(objs)})"])
        root_objs.setIcon(0, pixel_icon("object", 1))
        for o in objs:
            item = QTreeWidgetItem([f"{o['name']}  #{o['index']}"])
            item.setData(0, Qt.ItemDataRole.UserRole, ("object", o["index"]))
            root_objs.addChild(item)

        root_scripts = QTreeWidgetItem([f"Scripts ({len(scripts)})"])
        root_scripts.setIcon(0, pixel_icon("script", 1))
        for s in scripts:
            item = QTreeWidgetItem([f"{s['name']}  #{s['index']}"])
            item.setData(0, Qt.ItemDataRole.UserRole, ("script", s["index"]))
            root_scripts.addChild(item)

        tops = [root_rooms, root_objs, root_scripts]
        if timelines:
            root_tl = QTreeWidgetItem([f"Timelines ({len(timelines)})"])
            root_tl.setIcon(0, pixel_icon("bolt", 1))
            for tl in timelines:
                item = QTreeWidgetItem([f"{tl['name']}  ({len(tl['moments'])})"])
                item.setData(0, Qt.ItemDataRole.UserRole, ("timeline", tl))
                root_tl.addChild(item)
            tops.append(root_tl)

        self.tree.addTopLevelItems(tops)
        root_rooms.setExpanded(True)

        # Auto-open first gameplay-looking room (prefer room with > 15 instances)
        if rooms:
            pick = next((r for r in rooms if r["instance_count"] >= 15), rooms[0])
            self._open_room(pick["index"])
        else:
            self.lbl_room_meta.setText(tr("insp.no_rooms"))

    def _populate_export_choices(self):
        if not self._meta:
            return
        prev = self.cmb_export.currentData()
        self.cmb_export.clear()
        if self._meta["engine"] in GM8:
            self.cmb_export.addItem(tr("insp.exp_auto_gm81"), "auto")
            self.cmb_export.addItem(tr("insp.exp_gm81"), "gm81")
            if self._meta["engine"] == "gm80":
                self.cmb_export.addItem(tr("insp.exp_gmk"), "gmk")
            self.cmb_export.addItem(tr("insp.exp_folder_gm8"), "folder")
        elif self._meta["yyc"]:
            self.cmb_export.addItem(tr("insp.exp_folder_rooms"), "folder")
        else:
            self.cmb_export.addItem(tr("insp.exp_gmx"), "gmx")
            self.cmb_export.addItem(tr("insp.exp_folder_gm8"), "folder")
        if prev is not None:
            idx = self.cmb_export.findData(prev)
            if idx >= 0:
                self.cmb_export.setCurrentIndex(idx)

    def retranslate_ui(self):
        self.setWindowTitle(tr("insp.win_title"))
        if not self._meta:
            self.lbl_game.setText(tr("common.not_loaded_game"))
            self.lbl_room_meta.setText(tr("insp.select_room_hint"))
            self.lbl_inspect_title.setText(tr("insp.props_header"))
        if self.btn_fit is not None:
            self.btn_fit.setText(tr("insp.fit"))
        self.btn_grid.setText(tr("insp.grid32"))
        self.btn_hidden.setText(tr("insp.show_hidden"))
        self.btn_hazard.setText(tr("insp.mark_killers"))
        self.btn_names.setText(tr("insp.show_names"))
        self.btn_play_room.setText(tr("insp.play_room"))
        self.btn_play_room.setToolTip(tr("insp.play_room_tip"))
        self.btn_export.setText(tr("insp.export_btn"))
        self.btn_open_export.setText(tr("common.open_dir"))
        self.ed_search.setPlaceholderText(tr("insp.search_ph"))
        self.btn_search.setText(tr("insp.search_btn"))
        self.btn_play_tl.setText(tr("insp.play_frame"))
        self.btn_copy.setText(tr("insp.copy_code"))
        self._populate_export_choices()
        if self._current_room_idx is not None and self._entry is not None:
            self._open_room(self._current_room_idx)
        else:
            self.lbl_coords.setText(tr("insp.coords_empty"))
            self.lbl_status.setText(tr("common.ready"))

    @staticmethod
    def _engine_tag(meta: dict) -> str:
        if meta.get("yyc"):
            return "GMS YYC"
        if meta["engine"].startswith("gms_"):
            return "GMS 1.4 VM" if (meta.get("version") or "").startswith("1.") else "GMS VM"
        return {"gm80": "GM8.0", "gm81": "GM8.1", "mmf2": "MMF2",
                **RECOGNIZED_ENGINES}.get(meta["engine"], "UNKNOWN")

    def _on_tree_click(self, item: QTreeWidgetItem, _col: int):
        payload = item.data(0, Qt.ItemDataRole.UserRole)
        if not payload or not self._entry:
            return
        kind = payload[0]
        if kind == "room":
            self._open_room(payload[1])
        elif kind == "object":
            self._show_object(payload[1])
        elif kind == "script":
            self._show_script(payload[1])
        elif kind == "timeline":
            self._show_timeline(payload[1])
        elif kind == "hit":
            hit = payload[1]
            hit_type = hit.get("type") or hit.get("kind")
            if hit_type == "script":
                self._show_script(hit["index"])
            elif hit_type == "object":
                self._show_object(hit["index"], select_event=hit.get("event_index"))
            elif hit_type in ("room", "instance"):
                self._open_room(hit["index"], focus_instance=hit.get("instance_id"))

    def _open_room(self, index: int, focus_instance=None):
        if not self._entry:
            return
        try:
            data = self._entry.room(index)
        except Exception as exc:
            self.lbl_status.setText(tr("insp.err_room", exc=exc))
            return
        self._current_room_idx = index
        self.view.render_room(data, keep_view=False)
        self.lbl_room_meta.setText(
            tr(
                "insp.room_info",
                name=data["name"], idx=data["index"], w=data["width"], h=data["height"],
                fps=data["speed"], insts=len(data["instances"]), tiles=len(data["tiles"]),
            )
        )
        self.lbl_inspect_title.setText(tr("insp.room_title", name=data["name"]))
        self.lbl_inspect_sub.setText(
            tr("insp.room_sub", idx=data["index"], w=data["width"], h=data["height"], bg=data["bg_color"])
        )
        self._current_events = [("Room Creation Code", data.get("creation_code") or tr("insp.no_room_cc"))]
        self._populate_events()
        if focus_instance is not None:
            inst = next((i for i in data["instances"] if i["id"] == focus_instance), None)
            if inst:
                self.view.set_selected(inst["id"])
                self._on_instance_clicked(inst)

    def _on_hover(self, x: int, y: int, inst):
        if inst:
            self.lbl_coords.setText(tr("insp.coords_inst", x=x, y=y, name=inst["object_name"]))
        else:
            self.lbl_coords.setText(tr("insp.coords_only", x=x, y=y))

    def _on_instance_clicked(self, inst):
        if not inst or not self._entry:
            return
        self._show_object(inst["object_index"], instance=inst)

    def _show_object(self, obj_index: int, instance=None, select_event=None):
        if not self._entry:
            return
        try:
            obj = self._entry.object(obj_index)
        except Exception as exc:
            self.lbl_status.setText(tr("insp.err_obj", exc=exc))
            return
        tags = ", ".join(obj.get("tags", ())) or tr("insp.normal_obj")
        if instance:
            self.lbl_inspect_title.setText(tr("insp.inst_title", name=instance["object_name"], id=instance["id"]))
            self.lbl_inspect_sub.setText(
                tr(
                    "insp.inst_sub",
                    x=instance["x"], y=instance["y"], sx=instance["scale_x"], sy=instance["scale_y"],
                    rot=instance["rotation"], vis=tr("insp.visible") if instance["visible"] else tr("insp.hidden"),
                    tags=tags,
                )
            )
        else:
            self.lbl_inspect_title.setText(tr("insp.obj_title", name=obj["name"], idx=obj["index"]))
            self.lbl_inspect_sub.setText(
                tr(
                    "insp.obj_sub",
                    parent=obj.get("parent_name") or tr("common.none"), depth=obj["depth"],
                    vis=tr("insp.visible") if obj["visible"] else tr("insp.hidden"), tags=tags,
                )
            )

        events = []
        if instance and instance.get("creation_code"):
            events.append(("Instance Creation Code", instance["creation_code"]))
        for ev in obj.get("events", []):
            events.append((ev["name"], ev["code"] or tr("insp.empty_event")))
        if not events:
            events.append((tr("insp.note_tab"), tr("insp.no_code_events")))
        self._current_events = events
        self._populate_events(select_idx=select_event if isinstance(select_event, int) else 0)

    def _show_script(self, script_index: int):
        if not self._entry:
            return
        try:
            sc = self._entry.script(script_index)
        except Exception as exc:
            self.lbl_status.setText(tr("insp.err_script", exc=exc))
            return
        self.lbl_inspect_title.setText(tr("insp.script_title", name=sc["name"]))
        self.lbl_inspect_sub.setText(f"Script #{sc['index']}")
        self._current_events = [(sc["name"], sc["code"] or tr("insp.empty_script"))]
        self._populate_events()

    def _show_timeline(self, tl: dict):
        self._current_tl = tl
        self.lbl_inspect_title.setText(tr("insp.tl_title", name=tl["name"]))
        moments = tl.get("moments", [])
        self.lbl_inspect_sub.setText(tr("insp.tl_sub", idx=tl["index"], n=len(moments)))
        events = []
        self._current_tl_steps = []
        for m in moments:
            step = m["step"]
            sec = step / 50.0
            mm, ss = int(sec // 60), sec % 60
            events.append((f"Frame {step}  ({mm}:{ss:04.1f})", m["code"] or tr("insp.empty_moment")))
            self._current_tl_steps.append(step)
        if not events:
            events.append((tr("insp.empty_tl"), tr("insp.no_moments")))
        self._current_events = events
        self._populate_events()
        self.btn_play_tl.setVisible(bool(self._current_tl_steps and self._meta and self._meta["can_patch"]))

    def _find_room_for_timeline(self, tl: dict | None) -> int:
        if tl is not None and self._entry is not None:
            from ..heuristics import timeline_room
            room = timeline_room(self._entry.project, tl, self._current_room_idx)
            if room is not None:
                return room.index
        return self._current_room_idx if self._current_room_idx is not None else -1

    def _play_selected_tl_moment(self):
        row = self.event_list.currentRow()
        if 0 <= row < len(self._current_tl_steps):
            timeline = self._current_tl
            room_idx = self._find_room_for_timeline(timeline)
            self.playRequested.emit(room_idx, -1, -1, self._current_tl_steps[row], timeline["index"])

    def _play_current_room(self):
        if self._current_room_idx is None or not self._entry:
            return
        sx, sy = -1, -1
        try:
            data = self._entry.room(self._current_room_idx)
            insts = data.get("instances", [])
            has_spawn = any(
                "playerstart" in i["object_name"].lower() or "player" in i.get("tags", ())
                for i in insts
            )
            if not has_spawn:
                pick = next((i for i in insts if "save" in i.get("tags", ()) or "save" in i["object_name"].lower()), None)
                if pick is not None:
                    sx, sy = int(round(pick["x"])) + 16, int(round(pick["y"])) + 16
                else:
                    sx, sy = int(data["width"] // 2), int(data["height"] // 2)
        except Exception:
            pass
        self.playRequested.emit(self._current_room_idx, sx, sy, -1, -1)

    def _play_at_point(self, x: int, y: int):
        if self._current_room_idx is not None:
            self.playRequested.emit(self._current_room_idx, x, y, -1, -1)

    def _populate_events(self, select_idx: int = 0):
        self.btn_play_tl.setVisible(False)
        self.event_list.blockSignals(True)
        self.event_list.clear()
        for name, _ in self._current_events:
            self.event_list.addItem(QListWidgetItem(name))
        self.event_list.blockSignals(False)
        if self._current_events:
            idx = max(0, min(select_idx, len(self._current_events) - 1))
            self.event_list.setCurrentRow(idx)
            self.code_edit.setPlainText(self._current_events[idx][1])
        else:
            self.code_edit.clear()

    def _on_event_selected(self, row: int):
        if 0 <= row < len(self._current_events):
            self.code_edit.setPlainText(self._current_events[row][1])

    def _copy_code(self):
        text = self.code_edit.toPlainText()
        if text:
            QGuiApplication.clipboard().setText(text)
            self.lbl_status.setText(tr("insp.copied"))

    def _run_search(self):
        q = self.ed_search.text().strip()
        if not q or not self._entry:
            return
        hits = self._entry.search(q)
        # Remove old search branch if present
        if self.tree.topLevelItemCount() > 0 and self.tree.topLevelItem(0).data(0, Qt.ItemDataRole.UserRole) == ("search_root",):
            self.tree.takeTopLevelItem(0)
        branch = QTreeWidgetItem([tr("insp.search_title", q=q, n=len(hits))])
        branch.setData(0, Qt.ItemDataRole.UserRole, ("search_root",))
        branch.setIcon(0, pixel_icon("search", 1))
        for h in hits:
            kind_lbl = h.get("type") or h.get("kind", "?")
            sub = QTreeWidgetItem([f"[{kind_lbl}] {h['name']} :L{h['line']}"])
            sub.setData(0, Qt.ItemDataRole.UserRole, ("hit", h))
            branch.addChild(sub)
        self.tree.insertTopLevelItem(0, branch)
        branch.setExpanded(True)
        self.lbl_status.setText(tr("insp.search_status", q=q, n=len(hits)))

    def _run_export(self):
        if not self._entry or self._export_worker is not None:
            return
        fmt = self.cmb_export.currentData() or "auto"
        self.btn_export.setEnabled(False)
        self.progress.setRange(0, 0)
        self.progress.setVisible(True)
        self.lbl_status.setText(tr("insp.exporting"))
        self._export_worker = ExportWorker(self._entry, fmt)
        self._export_worker.finishedOk.connect(self._on_export_ok)
        self._export_worker.failed.connect(self._on_export_fail)
        self._export_worker.start()

    def _on_export_ok(self, out_path: str, out_dir: str, stats: dict):
        self._export_worker = None
        self.btn_export.setEnabled(True)
        self.progress.setVisible(False)
        self._last_export_dir = out_dir
        self.btn_open_export.setVisible(True)
        self.lbl_status.setText(
            tr(
                "insp.export_ok",
                path=out_path, rooms=stats["rooms"], objects=stats["objects"],
                scripts=stats["scripts"], sprites=stats["sprites"],
            )
        )

    def _on_export_fail(self, msg: str):
        self._export_worker = None
        self.btn_export.setEnabled(True)
        self.progress.setVisible(False)
        self.lbl_status.setText(tr("insp.export_fail", msg=msg))
        QMessageBox.warning(self, tr("insp.export_fail_title"), msg)

    def _open_export_dir(self):
        if self._last_export_dir and Path(self._last_export_dir).is_dir():
            os.startfile(self._last_export_dir, "explore")
