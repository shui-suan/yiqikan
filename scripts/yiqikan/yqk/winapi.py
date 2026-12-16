# -*- coding: utf-8 -*-
"""Win32 helpers (ctypes) to dock the panel window next to / inside mpv.

Every function is a harmless no-op on other systems so the rest of the code
(and the tests) can run anywhere.
"""
from __future__ import annotations

import ctypes
import logging
import os

log = logging.getLogger("yiqikan.win")

IS_WINDOWS = os.name == "nt"

if IS_WINDOWS:
    from ctypes import wintypes as wt

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    HWND = wt.HWND
    LONG_PTR = ctypes.c_ssize_t

    class RECT(ctypes.Structure):
        _fields_ = [("left", wt.LONG), ("top", wt.LONG), ("right", wt.LONG), ("bottom", wt.LONG)]

    class POINT(ctypes.Structure):
        _fields_ = [("x", wt.LONG), ("y", wt.LONG)]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", wt.DWORD)]

    EnumWindowsProc = ctypes.WINFUNCTYPE(wt.BOOL, HWND, wt.LPARAM)

    user32.EnumWindows.argtypes = [EnumWindowsProc, wt.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [HWND, ctypes.POINTER(wt.DWORD)]
    user32.GetWindowTextLengthW.argtypes = [HWND]
    user32.GetWindowTextW.argtypes = [HWND, wt.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.argtypes = [HWND, wt.LPWSTR, ctypes.c_int]
    user32.IsWindowVisible.argtypes = [HWND]
    user32.IsWindow.argtypes = [HWND]
    user32.IsIconic.argtypes = [HWND]
    user32.GetClientRect.argtypes = [HWND, ctypes.POINTER(RECT)]
    user32.GetWindowRect.argtypes = [HWND, ctypes.POINTER(RECT)]
    user32.ClientToScreen.argtypes = [HWND, ctypes.POINTER(POINT)]
    user32.SetWindowPos.argtypes = [HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
    user32.ShowWindow.argtypes = [HWND, ctypes.c_int]
    user32.GetForegroundWindow.restype = HWND
    user32.MonitorFromWindow.argtypes = [HWND, wt.DWORD]
    user32.MonitorFromWindow.restype = wt.HMONITOR
    user32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.POINTER(MONITORINFO)]
    if hasattr(user32, "GetWindowLongPtrW"):
        _get_long = user32.GetWindowLongPtrW
        _set_long = user32.SetWindowLongPtrW
    else:   # 32-bit Python
        _get_long = user32.GetWindowLongW
        _set_long = user32.SetWindowLongW
    _get_long.argtypes = [HWND, ctypes.c_int]
    _get_long.restype = LONG_PTR
    _set_long.argtypes = [HWND, ctypes.c_int, LONG_PTR]
    _set_long.restype = LONG_PTR

GWL_STYLE = -16
GWL_EXSTYLE = -20
GWLP_HWNDPARENT = -8
WS_EX_TOPMOST = 0x00000008
DWMWA_EXTENDED_FRAME_BOUNDS = 9
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_SYSMENU = 0x00080000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
MONITOR_DEFAULTTONEAREST = 2


def set_dpi_aware():
    """Physical pixels everywhere, so mpv's and the browser's rectangles match."""
    if not IS_WINDOWS:
        return
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))   # per-monitor v2
        return
    except (AttributeError, OSError):
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        try:
            user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def _windows():
    found = []

    @EnumWindowsProc
    def cb(hwnd, _lparam):
        found.append(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    return found


def _pid(hwnd):
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _title(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _class(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def mpv_windows(pid):
    """All visible top-level windows of mpv's process, best candidate first:
    class "mpv", not minimised, largest."""
    if not IS_WINDOWS:
        return []
    found = []
    for h in _windows():
        if _pid(h) == pid and user32.IsWindowVisible(h):
            x, y, w, hh = window_rect(h)
            found.append((_class(h) == "mpv", not user32.IsIconic(h), w * hh, h))
    found.sort(reverse=True)
    return [f[3] for f in found]


def describe(hwnd):
    if not (IS_WINDOWS and hwnd):
        return "-"
    return "%s class=%s iconic=%s rect=%s title=%r" % (
        hwnd, _class(hwnd), bool(user32.IsIconic(hwnd)), window_rect(hwnd), _title(hwnd)[:40])


def find_mpv_window(pid):
    wins = mpv_windows(pid)
    return wins[0] if wins else None


def is_admin():
    if not IS_WINDOWS:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def spawn_detached(args):
    """Start a program that outlives us. Browsers put their native messaging
    host into a job and end everything in that job together with it, so the
    program has to leave the job."""
    import subprocess
    quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not IS_WINDOWS:
        subprocess.Popen(args, start_new_session=True, **quiet)
        return
    detached = 0x00000008 | 0x00000200           # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen(args, creationflags=detached | 0x01000000, **quiet)    # CREATE_BREAKAWAY_FROM_JOB
    except PermissionError:
        # the job does not allow leaving: let Explorer start it, like a double click
        log.info("breakaway not allowed, starting through explorer")
        subprocess.Popen(["explorer.exe", args[0]], creationflags=detached, **quiet)


def _elevated(pid):
    """True / False, or None when Windows does not tell."""
    k32, adv = ctypes.windll.kernel32, ctypes.windll.advapi32
    k32.OpenProcess.restype = wt.HANDLE
    k32.CloseHandle.argtypes = [wt.HANDLE]
    adv.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
    adv.GetTokenInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD,
                                        ctypes.POINTER(wt.DWORD)]
    proc = k32.OpenProcess(0x1000, False, pid)           # PROCESS_QUERY_LIMITED_INFORMATION
    if not proc:
        return None
    token = wt.HANDLE()
    try:
        if not adv.OpenProcessToken(proc, 0x0008, ctypes.byref(token)):      # TOKEN_QUERY
            return None
        value, size = wt.DWORD(), wt.DWORD()
        if not adv.GetTokenInformation(token, 20, ctypes.byref(value), 4, ctypes.byref(size)):
            return None                                  # 20 = TokenElevation
        return bool(value.value)
    finally:
        if token:
            k32.CloseHandle(token)
        k32.CloseHandle(proc)


def blocks_drag_and_drop():
    """Windows refuses to drop files from a normal program onto an elevated
    one. With the built-in Administrator account everything is elevated,
    Explorer too, and dragging works."""
    if not is_admin():
        return False
    try:
        pid = wt.DWORD()
        user32.GetShellWindow.restype = HWND
        shell = user32.GetShellWindow()
        if not shell:
            return False
        user32.GetWindowThreadProcessId(shell, ctypes.byref(pid))
        return _elevated(pid.value) is False
    except (AttributeError, OSError, ctypes.ArgumentError):
        return False


def find_window_by_title(marker):
    if not IS_WINDOWS:
        return None
    for h in _windows():
        if user32.IsWindowVisible(h) and marker in _title(h):
            return h
    return None


def alive(hwnd):
    return bool(IS_WINDOWS and hwnd and user32.IsWindow(hwnd))


def shown(hwnd):
    return bool(IS_WINDOWS and hwnd and user32.IsWindowVisible(hwnd))


def minimized(hwnd):
    return bool(IS_WINDOWS and hwnd and user32.IsIconic(hwnd))


def client_rect(hwnd):
    """Client area in screen coordinates: (x, y, w, h)."""
    r = RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    p = POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(p))
    return p.x, p.y, r.right - r.left, r.bottom - r.top


def window_rect(hwnd):
    r = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def visible_rect(hwnd):
    """Window bounds without the invisible resize borders Windows 10/11 add
    around normal windows, so the panel touches mpv's visible edge."""
    r = RECT()
    try:
        dwm = ctypes.WinDLL("dwmapi")
        dwm.DwmGetWindowAttribute.argtypes = [HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
        if dwm.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r)) == 0:
            return r.left, r.top, r.right - r.left, r.bottom - r.top
    except (AttributeError, OSError):
        pass
    return window_rect(hwnd)


def is_topmost(hwnd):
    return bool(IS_WINDOWS and hwnd and _get_long(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST)


def set_topmost(hwnd, on):
    """Topmost when mpv is (ontop=yes), and put the panel at the top of its band."""
    if not (IS_WINDOWS and hwnd):
        return
    after = ctypes.c_void_p(-1) if on else ctypes.c_void_p(-2)     # HWND_TOPMOST / HWND_NOTOPMOST
    user32.SetWindowPos(hwnd, after, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
    if not on:
        user32.SetWindowPos(hwnd, ctypes.c_void_p(0), 0, 0, 0, 0,   # HWND_TOP
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)


def foreground():
    return user32.GetForegroundWindow() if IS_WINDOWS else None


def work_area(hwnd):
    mon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    user32.GetMonitorInfoW(mon, ctypes.byref(info))
    w = info.rcWork
    return w.left, w.top, w.right - w.left, w.bottom - w.top


def dpi_scale(hwnd):
    try:
        user32.GetDpiForWindow.argtypes = [HWND]
        return max(1.0, user32.GetDpiForWindow(hwnd) / 96.0)
    except (AttributeError, OSError):
        return 1.0


def make_panel(hwnd, owner):
    """Kept for compatibility: the panel is no longer made an owned window of
    mpv. Ownership across processes broke when mpv runs as administrator (the
    panel got minimised); showing, hiding and z-order are handled by the dock
    loop instead. Undo an owner left by an older version."""
    if not IS_WINDOWS:
        return
    if _get_long(hwnd, GWLP_HWNDPARENT):
        _set_long(hwnd, GWLP_HWNDPARENT, 0)


def move(hwnd, x, y, w, h):
    user32.SetWindowPos(hwnd, None, int(x), int(y), int(w), int(h),
                        SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW)


def show(hwnd, visible):
    if IS_WINDOWS and hwnd:
        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE if visible else SW_HIDE)
