"""External zero-freeze Windows live game window screenshot capture.

Captures the launched game's client area from outside the game process so
pressing F7 in GM8.0 / GM8.1 / GMS never calls Direct3D screen_save() or
stalls the game's render loop.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    _user32 = ctypes.windll.user32
    _gdi32 = ctypes.windll.gdi32
    _kernel32 = ctypes.windll.kernel32

    PW_CLIENTONLY = 0x00000001
    PW_RENDERFULLCONTENT = 0x00000002
    SRCCOPY = 0x00CC0020
    CAPTUREBLT = 0x40000000
    DIB_RGB_COLORS = 0
    BI_RGB = 0
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259
    TH32CS_SNAPPROCESS = 0x00000002
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class _BITMAPINFO(ctypes.Structure):
        _fields_ = [
            ("bmiHeader", _BITMAPINFOHEADER),
            ("bmiColors", wintypes.DWORD * 3),
        ]

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.POINTER(wintypes.ULONG)),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    _ENUM_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    _user32.EnumWindows.argtypes = [_ENUM_PROC, wintypes.LPARAM]
    _user32.EnumWindows.restype = wintypes.BOOL
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.IsIconic.restype = wintypes.BOOL
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetClientRect.restype = wintypes.BOOL
    _user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    _user32.ClientToScreen.restype = wintypes.BOOL
    _user32.GetDC.argtypes = [wintypes.HWND]
    _user32.GetDC.restype = wintypes.HDC
    _user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _user32.ReleaseDC.restype = ctypes.c_int
    _user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    _user32.PrintWindow.restype = wintypes.BOOL

    _gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    _gdi32.CreateCompatibleDC.restype = wintypes.HDC
    _gdi32.DeleteDC.argtypes = [wintypes.HDC]
    _gdi32.DeleteDC.restype = wintypes.BOOL
    _gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    _gdi32.SelectObject.restype = wintypes.HGDIOBJ
    _gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _gdi32.DeleteObject.restype = wintypes.BOOL
    _gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC,
        ctypes.POINTER(_BITMAPINFO),
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.HANDLE,
        wintypes.DWORD,
    ]
    _gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    _gdi32.BitBlt.argtypes = [
        wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD,
    ]
    _gdi32.BitBlt.restype = wintypes.BOOL

    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    _kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    _kernel32.Process32FirstW.restype = wintypes.BOOL
    _kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    _kernel32.Process32NextW.restype = wintypes.BOOL


def _process_tree_pids(root_pid: int) -> set[int]:
    """Return root_pid plus any live descendant PIDs (covers wrapper/SFX runners)."""
    pids = {int(root_pid)}
    if not IS_WINDOWS:
        return pids
    snap = _kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID_HANDLE_VALUE:
        return pids
    try:
        children: dict[int, list[int]] = {}
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        ok = _kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            children.setdefault(int(entry.th32ParentProcessID), []).append(int(entry.th32ProcessID))
            ok = _kernel32.Process32NextW(snap, ctypes.byref(entry))
        stack = [int(root_pid)]
        while stack:
            cur = stack.pop()
            for child in children.get(cur, ()):
                if child not in pids:
                    pids.add(child)
                    stack.append(child)
    finally:
        _kernel32.CloseHandle(snap)
    return pids


def _pid_alive(pid: int) -> bool:
    if not IS_WINDOWS or pid <= 0:
        return False
    handle = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return False
    try:
        code = wintypes.DWORD(0)
        if not _kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == STILL_ACTIVE
    finally:
        _kernel32.CloseHandle(handle)


def is_game_running(pid: int | None) -> bool:
    if not IS_WINDOWS or not pid:
        return False
    if _pid_alive(pid):
        return True
    for child in _process_tree_pids(pid):
        if child != pid and _pid_alive(child):
            return True
    return False


def find_game_window(pid: int | None) -> int | None:
    """Find the largest visible non-minimized top-level window for pid or its children."""
    if not IS_WINDOWS or not pid:
        return None
    target_pids = _process_tree_pids(pid)
    best_hwnd: int | None = None
    best_area = 0

    @_ENUM_PROC
    def _cb(hwnd, _lparam):
        nonlocal best_hwnd, best_area
        if not _user32.IsWindowVisible(hwnd) or _user32.IsIconic(hwnd):
            return True
        win_pid = wintypes.DWORD(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(win_pid))
        if int(win_pid.value) not in target_pids:
            return True
        rc = wintypes.RECT()
        if not _user32.GetClientRect(hwnd, ctypes.byref(rc)):
            return True
        w = rc.right - rc.left
        h = rc.bottom - rc.top
        if w >= 120 and h >= 90 and w * h > best_area:
            best_area = w * h
            best_hwnd = int(hwnd)
        return True

    _user32.EnumWindows(_cb, 0)
    return best_hwnd


def _has_nonblack_pixels(buf: bytes, width: int, height: int) -> bool:
    """Sample pixels across the BGRA buffer to detect blank D3D PrintWindow captures."""
    stride = width * 4
    step_y = max(1, height // 16)
    step_x = max(1, width // 16)
    for y in range(step_y // 2, height, step_y):
        row = y * stride
        for x in range(step_x // 2, width, step_x):
            idx = row + x * 4
            if buf[idx] or buf[idx + 1] or buf[idx + 2]:
                return True
    return False


def capture_hwnd_image(hwnd: int) -> QImage | None:
    """Capture the client area of hwnd without interfering with the target process."""
    if not IS_WINDOWS or not hwnd:
        return None
    rc = wintypes.RECT()
    if not _user32.GetClientRect(hwnd, ctypes.byref(rc)):
        return None
    w = int(rc.right - rc.left)
    h = int(rc.bottom - rc.top)
    if w < 16 or h < 16 or w > 7680 or h > 4320:
        return None

    screen_dc = _user32.GetDC(0)
    if not screen_dc:
        return None
    mem_dc = _gdi32.CreateCompatibleDC(screen_dc)
    if not mem_dc:
        _user32.ReleaseDC(0, screen_dc)
        return None

    bmi = _BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = w
    bmi.bmiHeader.biHeight = -h  # top-down DIB
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = BI_RGB

    bits_ptr = ctypes.c_void_p()
    hbitmap = _gdi32.CreateDIBSection(
        mem_dc, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits_ptr), None, 0
    )
    if not hbitmap or not bits_ptr.value:
        _gdi32.DeleteDC(mem_dc)
        _user32.ReleaseDC(0, screen_dc)
        return None

    old_obj = _gdi32.SelectObject(mem_dc, hbitmap)
    try:
        byte_count = w * h * 4
        ok = bool(_user32.PrintWindow(hwnd, mem_dc, PW_CLIENTONLY | PW_RENDERFULLCONTENT))
        raw = ctypes.string_at(bits_ptr.value, byte_count) if ok else b""
        if not ok or not _has_nonblack_pixels(raw, w, h):
            # Fallback to DWM-composited desktop BitBlt of the exact client rect
            pt = wintypes.POINT(0, 0)
            if not _user32.ClientToScreen(hwnd, ctypes.byref(pt)):
                return None
            if not _gdi32.BitBlt(mem_dc, 0, 0, w, h, screen_dc, pt.x, pt.y, SRCCOPY | CAPTUREBLT):
                return None
            raw = ctypes.string_at(bits_ptr.value, byte_count)
        img = QImage(raw, w, h, w * 4, QImage.Format.Format_RGB32)
        return img.copy() if not img.isNull() else None
    finally:
        _gdi32.SelectObject(mem_dc, old_obj)
        _gdi32.DeleteObject(hbitmap)
        _gdi32.DeleteDC(mem_dc)
        _user32.ReleaseDC(0, screen_dc)


def capture_game_screenshot(pid: int | None, dest_png: Path, max_w: int = 640, max_h: int = 480) -> bool:
    """Capture the running game window and save atomically as PNG."""
    hwnd = find_game_window(pid)
    if not hwnd:
        return False
    img = capture_hwnd_image(hwnd)
    if img is None or img.isNull():
        return False
    if img.width() > max_w or img.height() > max_h:
        img = img.scaled(
            max_w, max_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    dest_png.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_png.with_name(f".{dest_png.stem}.tmp.png")
    try:
        if not img.save(str(tmp_path), "PNG"):
            return False
        os.replace(tmp_path, dest_png)
        return True
    except OSError:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        return False
