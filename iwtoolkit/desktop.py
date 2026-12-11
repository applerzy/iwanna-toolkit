"""Standalone native Windows desktop trainer shell (pywebview + Edge WebView2)."""

from pathlib import Path
import json
import sys
from threading import Thread

# Support running directly as a PyInstaller entry script or via `python -m iwtoolkit.desktop`.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import webview
from webview.dom import DOMEventHandler

from iwtoolkit.web.server import STATIC, WorkbenchServer, library_dir


class DesktopBridge:
    """Native Windows window controls and system dialogs exposed to the UI."""

    def __init__(self):
        self._window = None
        self._maximized = False

    def attach(self, window):
        self._window = window

    def minimize(self):
        if self._window is not None:
            self._window.minimize()

    def toggle_maximize(self):
        if self._window is None:
            return False
        if self._maximized:
            self._window.restore()
            self._maximized = False
        else:
            self._window.maximize()
            self._maximized = True
        return self._maximized

    def close(self):
        if self._window is not None:
            self._window.destroy()

    def pick_game_file(self):
        if self._window is None:
            return ""
        start_dir = str(library_dir()) if library_dir().is_dir() else ""
        dialog = getattr(webview, "FileDialog", None)
        mode = dialog.OPEN if dialog is not None else webview.OPEN_DIALOG
        result = self._window.create_file_dialog(
            mode,
            directory=start_dir,
            allow_multiple=False,
            file_types=("I Wanna 游戏 (*.exe;data.win)", "所有文件 (*.*)"),
        )
        return result[0] if result else ""

    def pick_game_folder(self):
        if self._window is None:
            return ""
        start_dir = str(library_dir()) if library_dir().is_dir() else ""
        dialog = getattr(webview, "FileDialog", None)
        mode = dialog.FOLDER if dialog is not None else webview.FOLDER_DIALOG
        result = self._window.create_file_dialog(mode, directory=start_dir)
        return result[0] if result else ""


def _bind_drop(window):
    def on_drop(event):
        files = (event.get("dataTransfer") or {}).get("files") or []
        for item in files:
            full = item.get("pywebviewFullPath") or ""
            if full:
                window.evaluate_js(f"window.__iwDropPath && window.__iwDropPath({json.dumps(full)});")
                break

    try:
        window.dom.document.events.dragover += DOMEventHandler(lambda e: None, True, True)
        window.dom.document.events.drop += DOMEventHandler(on_drop, True, True)
    except Exception:
        pass


def main():
    server = WorkbenchServer(("127.0.0.1", 0))
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()

    bridge = DesktopBridge()
    icon_path = STATIC / "art" / "app_icon.ico"
    kwargs = dict(
        title="CRIMSON OVERDRIVE · I Wanna 终极修改器",
        url=server.url,
        js_api=bridge,
        width=1180,
        height=740,
        min_size=(980, 640),
        frameless=True,
        easy_drag=False,
        resizable=True,
        background_color="#07090f",
    )
    window = webview.create_window(**kwargs)
    bridge.attach(window)
    window.events.loaded += lambda: _bind_drop(window)
    try:
        webview.start(
            gui="edgechromium",
            icon=str(icon_path) if icon_path.is_file() else None,
            debug=False,
        )
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
