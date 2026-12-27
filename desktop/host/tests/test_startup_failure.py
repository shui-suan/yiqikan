"""Check WebView2 failure with a real mpv on a private Windows desktop.

Set YQK_TEST_BIN and YQK_MPV as for test_window.py. No keyboard or mouse input.
"""
import ctypes
from ctypes import wintypes as w
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

import rig


def require_private_desktop():
    rig.u.GetThreadDesktop.restype = w.HANDLE
    desktop = w.HANDLE(rig.u.GetThreadDesktop(rig.k.GetCurrentThreadId()))
    active, size = w.BOOL(), w.DWORD()
    if not rig.u.GetUserObjectInformationW(desktop, 6, ctypes.byref(active), 4, ctypes.byref(size)) or active.value:
        raise RuntimeError("Run on an isolated desktop, never the input desktop")


def exited(pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = w.HANDLE
    handle = kernel.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
    if not handle:
        if ctypes.get_last_error() == 87:  # no longer a valid process ID
            return True
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return kernel.WaitForSingleObject(w.HANDLE(handle), 0) == 0
    finally:
        kernel.CloseHandle(w.HANDLE(handle))


def check(tmp, mode):
    app = rig.App(tmp, mode)
    # Corrupt only the private launcher's native loader. This fails even with WebView2 installed.
    home = Path(app.dir)
    for name in ("Yiqikan.exe", "Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll"):
        shutil.copyfile(Path(rig.host_bin()) / name, home / name)
    (home / "WebView2Loader.dll").touch()
    Path(app.config).write_text(json.dumps(dict(app.settings, windows=mode)), encoding="utf-8")
    proc = subprocess.Popen([home / "Yiqikan.exe", "--config", app.config])
    try:
        for _ in range(150):
            dialog = next((h for h in rig.windows() if rig.pid_of(h) == proc.pid
                           and rig.class_of(h) == "#32770" and rig.u.IsWindowVisible(w.HWND(h))), None)
            if dialog or proc.poll() is not None:
                break
            time.sleep(.1)
        assert dialog and "webview:" in app.log(), app.log()
        caption = ctypes.create_unicode_buffer(64)
        rig.u.GetWindowTextW(w.HWND(dialog), caption, len(caption))
        assert caption.value == "一起看", caption.value
        assert "closing:" in app.log(), app.log()
        # Allow Win32 to signal termination. Leave the error open past the 400 ms restart interval.
        time.sleep(.9)
        started = re.findall(r"mpv started, pid (\d+)", app.log())
        assert len(started) == 1 and exited(int(started[0])), app.log()
        assert proc.poll() is None and rig.u.IsWindowVisible(w.HWND(dialog))
        assert rig.u.PostMessageW(w.HWND(dialog), 0x10, 0, 0)  # WM_CLOSE
        assert proc.wait(timeout=5) == 0, app.log()
        print("PASS", mode, "mpv stopped while error still visible, no restart, dismissing it closes host")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


if __name__ == "__main__":
    require_private_desktop()
    with tempfile.TemporaryDirectory(prefix="yqk-startup-") as tmp:
        for mode in ("single", "dual"):
            check(tmp, mode)
