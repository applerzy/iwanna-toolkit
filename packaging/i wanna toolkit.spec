# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent

DROP_BINARY_SUBSTRINGS = (
    'opengl32sw.dll',
    'qt6quick', 'qt6qml', 'qt6pdf', 'qt6network', 'qt6opengl', 'qt6svg',
    'qt6virtualkeyboard', 'qt6sql', 'qt6multimedia', 'qt6web', 'qt6dbus',
    'qtnetwork.pyd', 'qtopengl', 'qtsvg', 'qtqml', 'qtquick', 'qtpdf',
    'qdirect2d.dll', 'qoffscreen.dll', 'qminimal.dll',
    'qtiff.dll', 'qwebp.dll', 'qjpeg.dll', 'qgif.dll', 'qico.dll', 'qicns.dll', 'qwbmp.dll', 'qtga.dll', 'qpdf.dll', 'qsvg.dll',
    'plugins\\tls\\', 'plugins/tls/', 'plugins\\networkinformation\\', 'plugins/networkinformation/',
    'plugins\\generic\\', 'plugins/generic/', 'plugins\\iconengines\\', 'plugins/iconengines/',
    'plugins\\platforminputcontexts\\', 'plugins/platforminputcontexts/',
    'pil\\_avif', 'pil/_avif', 'pil\\_webp', 'pil/_webp', 'pil\\_imagingcms', 'pil/_imagingcms',
    'pil\\_imagingft', 'pil/_imagingft', 'pil\\_imagingtk', 'pil/_imagingtk', 'pil\\_imagingmorph', 'pil/_imagingmorph',
    'numpy', 'openblas', 'scipy',
)

DROP_DATA_SUBSTRINGS = (
    'pyside6\\translations\\', 'pyside6/translations/',
    'pyside6\\qml\\', 'pyside6/qml/',
)

binaries = []
crypto_candidates = sorted((ROOT / 'iwtoolkit' / 'gm8').glob('_crypto*.pyd'))
for pyd in crypto_candidates:
    binaries.append((str(pyd), r'iwtoolkit\gm8'))

runner_exe = ROOT / 'iwtoolkit' / 'gm8' / 'runner' / 'gm8emulator.exe'
if runner_exe.is_file():
    binaries.append((str(runner_exe), r'iwtoolkit\gm8\runner'))

a = Analysis(
    [str(ROOT / 'iwtoolkit' / 'qt_app' / 'main.py')],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=[
        (str(ROOT / 'iwtoolkit' / 'gm8' / 'runner' / 'LICENCE.md'), r'iwtoolkit\gm8\runner'),
    ],
    hiddenimports=['iwtoolkit.gm8._crypto'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'numpy', 'scipy', 'pandas', 'matplotlib', 'tkinter', '_tkinter', 'unittest', 'pydoc', 'doctest',
        'PySide6.QtNetwork', 'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtPdf', 'PySide6.QtSvg',
        'PySide6.QtOpenGL', 'PySide6.QtOpenGLWidgets', 'PySide6.QtSql', 'PySide6.QtMultimedia',
        'PySide6.QtWebEngine', 'PySide6.QtWebEngineWidgets', 'PySide6.QtWebChannel', 'PySide6.QtDBus',
        'PIL.AvifImagePlugin', 'PIL.WebPImagePlugin', 'PIL.ImageCms', 'PIL.ImageTk',
    ],
    noarchive=False,
    optimize=1,
)


def keep_entry(entry, drops):
    name = entry[0].lower()
    src = (entry[1] or '').lower()
    return not any(tok in name or tok in src for tok in drops)


a.binaries = [b for b in a.binaries if keep_entry(b, DROP_BINARY_SUBSTRINGS)]
a.datas = [d for d in a.datas if keep_entry(d, DROP_DATA_SUBSTRINGS)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='i wanna toolkit',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[str(ROOT / 'iwtoolkit' / 'qt_app' / 'pixel_cherry.ico')],
)
