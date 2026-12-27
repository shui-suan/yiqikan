# -*- coding: utf-8 -*-
"""测试工具：在临时文件夹里开一个真的桌面窗口，用 DevTools 看网页，用 Win32 看窗口和画面。

用 YQK_SRC 指定项目源码根目录，YQK_MPV 指定 mpv.exe，
YQK_TEST_BIN 指定带 DLL 的宿主目录，YQK_CHECK_VIDEO 指定测试片。
"""
import asyncio
import ctypes
import ctypes.wintypes as w
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import urllib.request
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
HOST = os.path.dirname(HERE)
PROJECT = os.path.dirname(os.path.dirname(HOST))
SRC = os.environ.get("YQK_SRC", PROJECT)
MPV = os.environ.get("YQK_MPV") or next((p for p in (os.path.join(PROJECT, "packaging", "deps", "mpv.exe"),)
                                         if os.path.isfile(p)), None) or shutil.which("mpv") or "mpv.exe"
CHECK_VIDEO = os.environ.get("YQK_CHECK_VIDEO") or os.path.join(PROJECT, "packaging", "deps", "SyncCheck.mkv")


def host_bin():
    # Packaged tests set HOST to their own isolated extraction.
    if HOST == os.path.dirname(HERE) and os.environ.get("YQK_TEST_BIN"):
        return os.environ["YQK_TEST_BIN"]
    return os.path.join(HOST, "bin")
urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))      # 本机地址不走系统代理
sys.path.insert(0, os.path.join(SRC, "scripts", "yiqikan"))
from yqk.cdp import CDP  # noqa: E402

u, g, k = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32
ctypes.windll.shcore.SetProcessDpiAwareness(2)
for f in ("GetDC", "GetWindow", "GetForegroundWindow", "GetParent", "WindowFromPoint", "GetAncestor"):
    getattr(u, f).restype = w.HWND
for f in ("CreateCompatibleDC", "CreateCompatibleBitmap", "SelectObject"):
    getattr(g, f).restype = w.HANDLE
    getattr(g, f).argtypes = {"CreateCompatibleDC": [w.HDC], "CreateCompatibleBitmap": [w.HDC, ctypes.c_int, ctypes.c_int],
                              "SelectObject": [w.HDC, w.HANDLE]}[f]
g.BitBlt.argtypes = [w.HDC] + [ctypes.c_int] * 4 + [w.HDC, ctypes.c_int, ctypes.c_int, w.DWORD]
g.GetDIBits.argtypes = [w.HDC, w.HANDLE, w.UINT, w.UINT, ctypes.c_void_p, ctypes.c_void_p, w.UINT]
g.DeleteObject.argtypes = g.DeleteDC.argtypes = [w.HANDLE]
u.GetDC.argtypes = [w.HWND]
u.ReleaseDC.argtypes = [w.HWND, w.HDC]
u.WindowFromPoint.argtypes = [w.POINT]
u.GetAncestor.argtypes = [w.HWND, w.UINT]
for f in ("GetWindowRect", "GetClientRect"):
    getattr(u, f).argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
u.ClientToScreen.argtypes = [w.HWND, ctypes.POINTER(w.POINT)]
u.PrintWindow.argtypes = [w.HWND, w.HDC, w.UINT]
u.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
u.SendMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
u.SendMessageW.restype = ctypes.c_ssize_t
u.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
u.SetWindowPos.argtypes = [w.HWND, w.HWND] + [ctypes.c_int] * 4 + [w.UINT]
u.SetForegroundWindow.argtypes = [w.HWND]
u.GetWindowRgn.argtypes = [w.HWND, w.HANDLE]
g.CreateRectRgn.restype = w.HANDLE
ENUM = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)


def windows(parent=None):
    out = []
    cb = ENUM(lambda h, _: out.append(h) or True)
    u.EnumChildWindows(w.HWND(parent), cb, 0) if parent else u.EnumWindows(cb, 0)
    return out


def class_of(h):
    b = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(w.HWND(h), b, 256)
    return b.value


def pid_of(h):
    p = w.DWORD()
    u.GetWindowThreadProcessId(w.HWND(h), ctypes.byref(p))
    return p.value


async def file_dialog(app, path=None, while_open=None):
    """只向测试进程的文件框发送消息。打开、另存为和文件夹选择框的输入控件编号可能不同。"""
    for _ in range(120):
        await asyncio.sleep(.08)
        dialog = next((h for h in windows() if pid_of(h) == app.proc.pid
                       and class_of(h) == "#32770" and u.IsWindowVisible(h)), None)
        if not dialog:
            continue
        edit = next((h for h in windows(dialog) if class_of(h) == "Edit"
                     and u.GetDlgCtrlID(w.HWND(h)) in (1148, 1001, 1152) and u.IsWindowVisible(h)), None)
        if not edit:
            continue
        if while_open:
            await while_open()
        assert pid_of(edit) == pid_of(dialog) == app.proc.pid
        if path is not None:
            text = ctypes.create_unicode_buffer(str(path))
            assert u.SendMessageW(edit, 0x000C, 0, ctypes.addressof(text))  # WM_SETTEXT
            value = ctypes.create_unicode_buffer(len(text) + 1)
            u.SendMessageW(edit, 0x000D, len(value), ctypes.addressof(value))
            assert value.value == str(path)
        assert u.PostMessageW(dialog, 0x111, 1 if path is not None else 2, 0)
        # In a folder picker the first OK may enter the directory. Confirm
        # only after the picker has selected the requested test folder.
        entering = path is not None and u.GetDlgCtrlID(w.HWND(edit)) == 1152
        for _ in range(75):
            await asyncio.sleep(.08)
            if not u.IsWindowVisible(dialog):
                return
            if entering and pid_of(dialog) == pid_of(edit) == app.proc.pid:
                u.SendMessageW(edit, 0x000D, len(value), ctypes.addressof(value))
                if value.value == os.path.basename(path):
                    assert u.PostMessageW(dialog, 0x111, 1, 0)
                    entering = False
        raise AssertionError("本进程的文件框收到选择后没有关闭")
    raise AssertionError("没有找到测试进程的文件名输入框")


def client(h):
    """窗口内容区在屏幕上的位置：(x, y, 宽, 高)。"""
    r, p = w.RECT(), w.POINT(0, 0)
    u.GetClientRect(h, ctypes.byref(r))
    u.ClientToScreen(h, ctypes.byref(p))
    return p.x, p.y, r.right, r.bottom


class Shot:
    """只拍这个窗口自己的内容（被别的窗口挡住也能拍），不拍屏幕，免得拍到用户的东西。"""

    def __init__(self, hwnd):
        r = w.RECT()
        u.GetWindowRect(hwnd, ctypes.byref(r))
        width, height = r.right - r.left, r.bottom - r.top
        x, y, self.w, self.h = client(hwnd)
        dx, dy = x - r.left, y - r.top
        screen = u.GetDC(None)
        dc, dc2 = g.CreateCompatibleDC(screen), g.CreateCompatibleDC(screen)
        bmp, bmp2 = g.CreateCompatibleBitmap(screen, width, height), g.CreateCompatibleBitmap(screen, self.w, self.h)
        g.SelectObject(dc, bmp)
        g.SelectObject(dc2, bmp2)
        u.PrintWindow(hwnd, dc, 2)                                        # PW_RENDERFULLCONTENT
        g.BitBlt(dc2, 0, 0, self.w, self.h, dc, dx, dy, 0x00CC0020)
        head = ctypes.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, self.w, -self.h, 1, 32, 0, 0, 0, 0, 0, 0), 44)
        self.data = ctypes.create_string_buffer(self.w * self.h * 4)
        g.GdiFlush()
        g.GetDIBits(dc2, bmp2, 0, self.h, self.data, head, 0)
        for d in (dc, dc2):
            g.DeleteDC(d)
        for b in (bmp, bmp2):
            g.DeleteObject(b)
        u.ReleaseDC(None, screen)

    def at(self, x, y):
        b, g_, r, _ = self.data.raw[(y * self.w + x) * 4:][:4]
        return r, g_, b

    def colors(self, x, y, width, height, step=8):
        """这一块里有多少种颜色：黑屏只有一种。"""
        raw = self.data.raw
        return len({raw[(j * self.w + i) * 4:(j * self.w + i) * 4 + 3]
                    for j in range(y, y + height, step) for i in range(x, x + width, step)})

    def save(self, path):
        raw, line = self.data.raw, self.w * 4
        rows = bytearray()
        for j in range(self.h):
            row = raw[j * line:(j + 1) * line]
            out = bytearray(self.w * 3)
            out[0::3], out[1::3], out[2::3] = row[2::4], row[1::4], row[0::4]
            rows += b"\0" + out
        chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
        with open(path, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0)) +
                    chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + chunk(b"IEND", b""))


# ---------------------------------------------------------------- 真的鼠标键盘
class KEYIN(ctypes.Structure):
    _fields_ = [("vk", w.WORD), ("scan", w.WORD), ("flags", w.DWORD), ("time", w.DWORD), ("extra", ctypes.c_size_t)]


class MOUSEIN(ctypes.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("data", w.DWORD), ("flags", w.DWORD), ("time", w.DWORD), ("extra", ctypes.c_size_t)]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("k", KEYIN), ("m", MOUSEIN)]
    _fields_ = [("type", w.DWORD), ("u", _U)]


def send(*items):
    a = (INPUT * len(items))(*items)
    u.SendInput(len(items), a, ctypes.sizeof(INPUT))


def key(vk):
    for up in (0, 2):
        i = INPUT(type=1)
        i.u.k = KEYIN(vk, u.MapVirtualKeyW(vk, 0), up, 0, 0)
        send(i)


def click(x, y, times=1):
    u.SetCursorPos(x, y)
    for _ in range(times):
        for f in (2, 4):
            i = INPUT(type=0)
            i.u.m = MOUSEIN(0, 0, 0, f, 0, 0)
            send(i)


def mouse(flags, data=0):
    i = INPUT(type=0)
    i.u.m = MOUSEIN(0, 0, data & 0xFFFFFFFF, flags, 0, 0)
    send(i)


def press(x, y):
    u.SetCursorPos(x, y)
    mouse(2)


def release():
    mouse(4)


def glide(x0, y0, x1, y1, steps=20):
    """按住键慢慢移过去（拖放要一路收到移动才认目标）。"""
    import time
    sw, sh = u.GetSystemMetrics(0) - 1, u.GetSystemMetrics(1) - 1
    for i in range(1, steps + 1):
        m = INPUT(type=0)
        m.u.m = MOUSEIN(int((x0 + (x1 - x0) * i / steps) * 65535 / sw), int((y0 + (y1 - y0) * i / steps) * 65535 / sh),
                        0, 0x8001, 0, 0)                                   # MOVE | ABSOLUTE
        send(m)
        time.sleep(0.015)


def region(h):
    """窗口挖空的情况：0 没挖，1 整块挖空，2/3 挖了几块。"""
    r = g.CreateRectRgn(0, 0, 0, 0)
    kind = u.GetWindowRgn(h, r)
    g.DeleteObject(r)
    return kind


def floats(h):
    """贴在画面上的悬浮按钮（分层子窗口），从左到右列出看得见的：(句柄, 左, 上, 宽, 高)。"""
    out = []
    for c in windows(h):
        if (class_of(c).startswith("WindowsForms") and u.GetWindowLongW(w.HWND(c), -20) & 0x80000
                and u.IsWindowVisible(w.HWND(c))):
            r = w.RECT()
            u.GetWindowRect(w.HWND(c), ctypes.byref(r))
            out.append((c, r.left, r.top, r.right - r.left, r.bottom - r.top))
    return sorted(out, key=lambda f: f[1:])


def press_float(one, side="right"):
    """直接给悬浮按钮发一次单击，不动系统鼠标。图标在靠窗口边的那一头，另一头是悬停才出现的文字。"""
    h, _, _, width, height = one
    x = 12 if height > 80 else 29           # 高的是拉耳，圆的是锁
    if side == "right":
        x = width - x
    at = x | ((height // 2) << 16)
    for msg, flag in ((0x201, 1), (0x202, 0)):
        assert u.PostMessageW(w.HWND(h), msg, flag, at)


def wheel(x, y, delta):
    """One notch is 120; negative scrolls toward the user."""
    u.SetCursorPos(x, y)
    mouse(0x0800, delta)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def user_resize(h, width, height):
    """和用户拖边框一样：系统先发 WM_ENTERSIZEMOVE，拖完发 WM_EXITSIZEMOVE。"""
    u.SendMessageW(h, 0x0231, 0, 0)
    u.SetWindowPos(h, None, 0, 0, width, height, 0x16)
    u.SendMessageW(h, 0x0232, 0, 0)


class App:
    """一个正在运行的桌面窗口。"""

    def __init__(self, tmp, name="a", ui=None, conf="", args=(), scale=None):
        self.dir = os.path.join(tmp, name + " 测试")
        self.data = os.path.join(self.dir, "data")
        home = os.path.join(self.dir, "portable_config")
        os.makedirs(self.data)
        os.makedirs(os.path.join(home, "script-opts"))
        shutil.copytree(os.path.join(SRC, "scripts", "yiqikan"), os.path.join(home, "scripts", "yiqikan"),
                        ignore=shutil.ignore_patterns("__pycache__", "*.log*"))
        index = os.path.join(SRC, "market", "index.v3.json")
        market = os.path.join(home, "scripts", "yiqikan", "yqk", "market")
        if os.path.isdir(market) and os.path.isfile(index):
            shutil.copyfile(index, os.path.join(market, "index.v3.json"))
        with open(os.path.join(home, "mpv.conf"), "w", encoding="utf-8") as f:
            f.write("ao=null\n")
        with open(os.path.join(home, "script-opts", "yiqikan.conf"), "w", encoding="utf-8") as f:
            f.write("python = %s\nname = %s\nplugins = sync\nroom = t\n%s" % (
                os.path.join(os.path.dirname(sys.executable), "pythonw.exe"), name, conf))
        self.config = os.path.join(self.dir, "desktop.json")
        self.settings = {"ui": ui or os.path.join(HOST, "demo"), "mpv": MPV, "mpv_config": home, "data": self.data}
        self.args, self.scale, self.cdp = list(args), scale, None

    async def start(self):
        self.port = free_port()
        extra = "--remote-debugging-port=%d" % self.port
        if self.scale:
            extra += " --force-device-scale-factor=%s" % self.scale
        with open(self.config, "w", encoding="utf-8") as f:
            json.dump(dict(self.settings, browser_arguments=extra), f)
        self.proc = subprocess.Popen([os.path.join(host_bin(), "Yiqikan.exe"), "--debug", "--config", self.config] + self.args)
        # A caller may not enter its cleanup block until start() returns.
        # In particular a failed WebView leaves no usable HWND or CDP session.
        try:
            return await self._attach()
        except BaseException:
            try:
                if self.cdp:
                    self.cdp.close()
                    self.cdp = None
            finally:
                self._stop_process()
            raise

    def _stop_process(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(timeout=5)

    async def _attach(self):
        for _ in range(60):
            await asyncio.sleep(0.1)
            if self.proc.poll() is not None:
                raise AssertionError("网页创建前宿主已退出：" + self.log())
            try:
                pages = json.load(urllib.request.urlopen("http://127.0.0.1:%d/json" % self.port, timeout=1))
            except OSError:
                continue
            page = [p for p in pages if p["type"] == "page" and p["url"].startswith("https://ui.yiqikan.example/")]
            if page:
                break
        else:
            raise AssertionError("网页没有出来：" + self.log())
        url = json.load(urllib.request.urlopen("http://127.0.0.1:%d/json/version" % self.port, timeout=3))["webSocketDebuggerUrl"]
        self.cdp = CDP()
        await self.cdp.connect(url)
        r = await self.cdp.send("Target.attachToTarget", {"targetId": page[0]["id"], "flatten": True})
        self.session = r["sessionId"]
        self.hwnd = next(h for h in windows() if pid_of(h) == self.proc.pid and class_of(h).startswith("WindowsForms")
                         and u.IsWindowVisible(h))
        return self

    async def js(self, expr):
        r = await self.cdp.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True},
                                session=self.session, timeout=60)
        if r.get("exceptionDetails"):
            raise AssertionError(json.dumps(r["exceptionDetails"], ensure_ascii=False)[:800])
        return r["result"].get("value")

    async def until(self, expr, timeout=20):
        for _ in range(int(timeout * 10)):
            v = await self.js(expr)
            if v:
                return v
            await asyncio.sleep(0.1)
        raise AssertionError("等不到：%s\n%s" % (expr, self.log()))

    def log(self):
        try:
            with open(os.path.join(self.data, "desktop.log"), encoding="utf-8-sig") as f:
                return f.read()[-3000:]
        except OSError:
            return "（没有日志）"

    def shot(self):
        return Shot(self.hwnd)

    def mpv_window(self):
        return next((h for h in windows(self.hwnd) if class_of(h) == "mpv"), None)

    async def close(self):
        if self.cdp:
            self.cdp.close()
            self.cdp = None
        if self.proc.poll() is None:
            u.PostMessageW(self.hwnd, 0x0010, 0, 0)
            for _ in range(100):
                if self.proc.poll() is not None:
                    return
                await asyncio.sleep(0.1)
            self._stop_process()


def idle_seconds():
    class LII(ctypes.Structure):
        _fields_ = [("size", w.UINT), ("time", w.DWORD)]
    i = LII(8, 0)
    u.GetLastInputInfo(ctypes.byref(i))
    return (k.GetTickCount() - i.time) / 1000.0
