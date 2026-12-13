"""GitHub Releases update check & download dialog (pure stdlib backend scaffold)."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import threading
import webbrowser

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QVBoxLayout,
)

from .. import updater
from .i18n import APP_VERSION, tr
from .pixel_art import pixel_icon


class UpdateCheckWorker(QObject):
    """Daemon-thread update checker that never triggers QThread GC aborts."""

    finishedCheck = Signal(object)  # UpdateCheckResult

    def __init__(self, current_version: str, repo: str | None = None, parent=None):
        super().__init__(parent)
        self._current_version = current_version
        self._repo = repo
        self._closed = False

    def start(self):
        def _run():
            res = updater.check_for_updates(self._current_version, repo=self._repo)
            if not self._closed:
                try:
                    self.finishedCheck.emit(res)
                except RuntimeError:
                    pass

        threading.Thread(target=_run, daemon=True).start()

    def wait(self, _ms: int = 0):
        self._closed = True


class _UpdateBridge(QObject):
    checkDone = Signal(object)
    dlProgress = Signal(int, int)
    dlDone = Signal(str)
    dlFailed = Signal(str)


class UpdateDialog(QDialog):
    """Clean player-facing dialog for checking & downloading official updates."""

    settingsSaved = Signal(bool)  # auto_check

    def __init__(self, auto_check: bool = True, parent=None, *,
                 initial_result: updater.UpdateCheckResult | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("upd.title"))
        self.setWindowIcon(pixel_icon("update", 2))
        self.setMinimumWidth(400)
        self._result: updater.UpdateCheckResult | None = initial_result
        self._closed = False
        self._dl_cancel_event: threading.Event | None = None
        self._bridge = _UpdateBridge(self)
        self._bridge.checkDone.connect(self._on_check_done)
        self._bridge.dlProgress.connect(self._on_dl_progress)
        self._bridge.dlDone.connect(self._on_dl_done)
        self._bridge.dlFailed.connect(self._on_dl_failed)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        # Header card
        hdr = QFrame(objectName="slotBox")
        hl = QVBoxLayout(hdr)
        hl.setContentsMargins(10, 8, 10, 8)
        hl.setSpacing(6)

        lbl_ver = QLabel(tr("upd.cur_ver", ver=APP_VERSION))
        lbl_ver.setStyleSheet("font-family:Consolas,monospace; font-size:13px; font-weight:bold; color:#c53549; background:transparent;")
        hl.addWidget(lbl_ver)

        self.chk_auto = QCheckBox(tr("upd.auto_check"))
        self.chk_auto.setChecked(bool(auto_check))
        hl.addWidget(self.chk_auto)
        lay.addWidget(hdr)

        # Status & release notes area
        self.lbl_status = QLabel("")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("font-size:12.5px; color:#23201e;")
        lay.addWidget(self.lbl_status)

        self.txt_notes = QPlainTextEdit()
        self.txt_notes.setReadOnly(True)
        self.txt_notes.setFixedHeight(130)
        self.txt_notes.hide()
        lay.addWidget(self.txt_notes)

        self.progress = QProgressBar(objectName="pixelProgress")
        self.progress.setRange(0, 100)
        self.progress.hide()
        lay.addWidget(self.progress)

        # Action buttons
        btns = QHBoxLayout()
        btns.setSpacing(6)

        self.btn_check = QPushButton(tr("upd.check_btn"), objectName="btnInspector")
        self.btn_check.setIcon(pixel_icon("update", 1))
        self.btn_check.clicked.connect(self._on_check_clicked)

        self.btn_download = QPushButton(tr("upd.download_btn"), objectName="btnLaunch")
        self.btn_download.setIcon(pixel_icon("download", 1))
        self.btn_download.hide()
        self.btn_download.clicked.connect(self._on_download_clicked)

        self.btn_open_rel = QPushButton(tr("upd.open_release"))
        self.btn_open_rel.setIcon(pixel_icon("globe", 1))
        self.btn_open_rel.hide()
        self.btn_open_rel.clicked.connect(self._on_open_release)

        self.btn_close = QPushButton(tr("common.close"))
        self.btn_close.clicked.connect(self.accept)

        btns.addWidget(self.btn_check)
        btns.addWidget(self.btn_download)
        btns.addWidget(self.btn_open_rel)
        btns.addStretch(1)
        btns.addWidget(self.btn_close)
        lay.addLayout(btns)

        if initial_result is not None:
            self._apply_result(initial_result)
        elif not updater.resolve_repo():
            self._apply_result(updater.UpdateCheckResult(status="not_configured", current_version=APP_VERSION))
        else:
            self._on_check_clicked()

    def _persist_settings(self):
        self.settingsSaved.emit(self.chk_auto.isChecked())

    def closeEvent(self, event):
        self._closed = True
        if self._dl_cancel_event is not None:
            self._dl_cancel_event.set()
        super().closeEvent(event)

    def reject(self):
        self._closed = True
        if self._dl_cancel_event is not None:
            self._dl_cancel_event.set()
        super().reject()

    def accept(self):
        self._closed = True
        self._persist_settings()
        super().accept()

    def _safe_emit(self, signal, *args):
        if self._closed:
            return
        try:
            signal.emit(*args)
        except RuntimeError:
            pass

    def _on_check_clicked(self):
        self._persist_settings()
        self.btn_check.setEnabled(False)
        self.btn_download.hide()
        self.btn_open_rel.hide()
        self.txt_notes.hide()
        self.lbl_status.setText(tr("upd.checking"))
        self.progress.setRange(0, 0)
        self.progress.show()

        def _run():
            res = updater.check_for_updates(APP_VERSION)
            self._safe_emit(self._bridge.checkDone, res)

        threading.Thread(target=_run, daemon=True).start()

    def _on_check_done(self, res: updater.UpdateCheckResult):
        if self._closed:
            return
        self.btn_check.setEnabled(True)
        self.progress.hide()
        self.progress.setRange(0, 100)
        self._apply_result(res)

    def _apply_result(self, res: updater.UpdateCheckResult):
        self._result = res
        self.btn_download.hide()
        self.btn_open_rel.hide()
        self.txt_notes.hide()
        if res.status == "not_configured":
            self.lbl_status.setStyleSheet("font-size:12px; color:#5e574f;")
            self.lbl_status.setText(tr("upd.not_configured"))
        elif res.status == "up_to_date":
            self.lbl_status.setStyleSheet("font-size:12.5px; color:#2f7d4b; font-weight:bold;")
            self.lbl_status.setText(tr("upd.up_to_date", latest=res.latest_version or APP_VERSION))
            if res.html_url:
                self.btn_open_rel.show()
        elif res.status == "update_available":
            self.lbl_status.setStyleSheet("font-size:13px; color:#a36012; font-weight:bold;")
            self.lbl_status.setText(tr("upd.available", latest=res.latest_version, current=res.current_version))
            if res.release_notes:
                self.txt_notes.setPlainText(res.release_notes.strip())
                self.txt_notes.show()
            if res.asset_url:
                self.btn_download.show()
            if res.html_url:
                self.btn_open_rel.show()
        else:
            self.lbl_status.setStyleSheet("font-size:12px; color:#c53549;")
            self.lbl_status.setText(tr("upd.error", msg=res.error or "Unknown error"))

    def _on_open_release(self):
        if self._result and self._result.html_url:
            webbrowser.open(self._result.html_url)

    def _on_download_clicked(self):
        if not self._result or not self._result.asset_url:
            return
        dest_dir = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "iwanna_toolkit_updates"
        self.btn_download.setEnabled(False)
        self.btn_check.setEnabled(False)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.show()

        cancel_ev = threading.Event()
        self._dl_cancel_event = cancel_ev
        url = self._result.asset_url
        fname = self._result.asset_name or "i wanna toolkit.exe"

        def _run():
            try:
                def _cb(received: int, total: int | None, _speed: float):
                    self._safe_emit(self._bridge.dlProgress, int(received), -1 if total is None else int(total))

                out = updater.download_update_asset(
                    url, dest_dir, filename=fname, progress_cb=_cb, cancel_event=cancel_ev,
                )
                self._safe_emit(self._bridge.dlDone, str(out))
            except Exception as exc:
                self._safe_emit(self._bridge.dlFailed, str(exc))

        threading.Thread(target=_run, daemon=True).start()

    def _on_dl_progress(self, received: int, total: int):
        if self._closed:
            return
        if total > 0:
            self.progress.setRange(0, 100)
            self.progress.setValue(min(100, int(received * 100 / total)))
        else:
            self.progress.setRange(0, 0)

    def _on_dl_done(self, path_str: str):
        if self._closed:
            return
        self.btn_download.setEnabled(True)
        self.btn_check.setEnabled(True)
        self.progress.setRange(0, 100)
        self.progress.setValue(100)
        downloaded = Path(path_str)
        self.lbl_status.setStyleSheet("font-size:12px; color:#2f7d4b;")
        self.lbl_status.setText(tr("upd.dl_done", path=str(downloaded)))

        if getattr(sys, "frozen", False) and downloaded.suffix.lower() == ".exe":
            reply = QMessageBox.question(
                self,
                tr("upd.apply_confirm_title"),
                tr("upd.apply_confirm_body"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                script = updater.prepare_self_update_script(
                    Path(sys.executable), downloaded, downloaded.parent / "apply_update.cmd", pid=os.getpid()
                )
                subprocess.Popen(["cmd", "/c", str(script)], creationflags=0x08000000)
                if self.parent() is not None:
                    self.parent().close()
                self.accept()
                return
        try:
            os.startfile(str(downloaded.parent))
        except OSError:
            pass

    def _on_dl_failed(self, msg: str):
        self.btn_download.setEnabled(True)
        self.btn_check.setEnabled(True)
        self.progress.hide()
        self.lbl_status.setStyleSheet("font-size:12px; color:#c53549;")
        self.lbl_status.setText(tr("upd.error", msg=msg))
