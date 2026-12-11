"""Entry point for the pure native Qt 6 (PySide6) I Wanna Trainer & Unpacker IDE."""

from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from iwtoolkit.qt_app.pixel_art import pixel_icon
from iwtoolkit.qt_app.theme import RETRO_PIXEL_QSS
from iwtoolkit.qt_app.trainer_window import TrainerWindow


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("i wanna toolkit")
    app.setStyle("Fusion")
    app.setWindowIcon(pixel_icon("cherry", 2))
    app.setStyleSheet(RETRO_PIXEL_QSS)

    win = TrainerWindow()
    win.show()

    # Optional: pass a game path directly on the command line (e.g., drag an exe onto our exe!)
    if len(sys.argv) > 1:
        candidate = Path(sys.argv[1])
        if candidate.exists():
            if candidate.is_dir():
                win.open_folder(candidate)
            else:
                win.load_game(candidate)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
