# -*- coding: utf-8 -*-
"""The whole way in a real (headless) Edge or Chrome: extension -> native host
-> mpv -> video, and mpv has to survive the end of the browser.

Uses temporary folders for the browser profile, mpv and the run-time files.
The native host is registered for the current user while the test runs and
removed afterwards; the test refuses to run if it is registered already.

Run:  python tests/test_browser.py EXTENSION_FOLDER [browser.exe] [mpv.exe]
"""
import asyncio
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import winreg

HERE = os.path.dirname(os.path.abspath(__file__))
EXT = sys.argv.pop(1)
BROWSER = sys.argv.pop(1) if len(sys.argv) > 1 else r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
sys.path.insert(0, HERE)

from test_native_host import make_wav, portable_mpv  # noqa: E402
from test_integration import PASSED, check, until  # noqa: E402
from yqk import runtime  # noqa: E402
from yqk.cdp import CDP  # noqa: E402

KEY = ("MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA8Mo64vExitspaxig8ZXF6GVU/L9dgVoXmF3LXJ3z6SIxxRUgqr3fumE2S4rcHzrBnjvKFFce93Z5wZ4I"
       "YBvpTHP4XFV9s3CNiJQ1naMezp8QBVV4WHcGRDgr04DSNoDuH6+gkQPzvmMV94fWwLBy8IwqJn+RNMfnIPQq9YeQMEwuk04hTclIMoTqed68rCRBVU+zXUPd14MF"
       "LysJgrpGNDKmb1BKzqXWUBuYULKqk6V4c0IwHSY9byrqhwmqQdfxkM93gqePcHPOEZIxLgluvf+oq8G/P2PlZmLSky1U5ZjpKBx6lo2aEMhbJ06Z3IOmQTj3vBJy"
       "tnTDhFGCDgj2IQIDAQAB")
EXT_ID = "pjmkapoakjbehbmjiaifijhhhklkblna"
REG = [r"Software\Google\Chrome\NativeMessagingHosts", r"Software\Microsoft\Edge\NativeMessagingHosts"]
NAME = "com.yiqikan.bridge"


def registered():
    for key in REG:
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CURRENT_USER, key + "\\" + NAME))
            return True
        except FileNotFoundError:
            pass
    return False


class Page:
    def __init__(self, cdp, session):
        self.cdp, self.session = cdp, session

    async def js(self, expr):
        r = await self.cdp.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True},
                                session=self.session, timeout=60)
        if r.get("exceptionDetails"):
            raise AssertionError(json.dumps(r["exceptionDetails"], ensure_ascii=False)[:600])
        return r["result"].get("value")

    async def cmd(self, cmd, **kw):
        return await self.js("chrome.runtime.sendMessage(%s)" % json.dumps(dict(kw, cmd=cmd)))

    async def state(self):
        return (await self.cmd("ui.get_state"))["state"]


async def start_browser(tmp, ext, env):
    profile = tempfile.mkdtemp(prefix="profile", dir=tmp)
    port_file = os.path.join(profile, "DevToolsActivePort")

    def ready():
        try:
            with open(port_file) as f:
                return f.read().count("\n") >= 1
        except OSError:
            return False
    proc = subprocess.Popen([BROWSER, "--headless=new", "--user-data-dir=" + profile, "--remote-debugging-port=0",
                             "--no-first-run", "--no-default-browser-check", "--disable-gpu",
                             "--disable-features=DisableLoadExtensionCommandLineSwitch",
                             "--disable-extensions-except=" + ext, "--load-extension=" + ext, "about:blank"], env=env)
    try:
        await until(ready, 20)
        port, path = open(port_file).read().split("\n")[:2]
        cdp = CDP()
        await cdp.connect("ws://127.0.0.1:%s%s" % (port, path))
        for _ in range(20):
            t = await cdp.send("Target.createTarget", {"url": "chrome-extension://%s/sidepanel.html" % EXT_ID})
            s = await cdp.send("Target.attachToTarget", {"targetId": t["targetId"], "flatten": True})
            page = Page(cdp, s["sessionId"])
            await asyncio.sleep(0.5)
            if await page.js("typeof chrome !== 'undefined' && !!chrome.runtime && !!chrome.runtime.id"):
                return proc, cdp, page
            await cdp.send("Target.closeTarget", {"targetId": t["targetId"]})
        # Google Chrome ignores --load-extension, Edge and Chromium do not
        raise AssertionError("FAIL: the browser did not load the extension")
    except BaseException:
        proc.kill()             # nobody else knows about it yet
        raise


async def main():
    check(not registered(), "no native host registered before the test")
    tmp = tempfile.mkdtemp(prefix="yqke")
    data = os.path.join(tmp, "data")
    env = dict(os.environ, YQK_RUNTIME_DIR=data)
    ext = os.path.join(tmp, "extension")
    shutil.copytree(EXT, ext)
    mf = json.load(open(os.path.join(ext, "manifest.json"), encoding="utf-8"))
    mf["key"] = KEY
    json.dump(mf, open(os.path.join(ext, "manifest.json"), "w", encoding="utf-8"), ensure_ascii=False)

    site = os.path.join(tmp, "site")
    os.makedirs(site)
    make_wav(os.path.join(site, "v.wav"), 90)

    media = open(os.path.join(site, "v.wav"), "rb").read()

    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):               # with ranges: without them mpv cannot seek
            rng = self.headers.get("Range")
            start = int(rng.split("=")[1].split("-")[0]) if rng else 0
            self.send_response(206 if rng else 200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Accept-Ranges", "bytes")
            if rng:
                self.send_header("Content-Range", "bytes %d-%d/%d" % (start, len(media) - 1, len(media)))
            self.send_header("Content-Length", str(len(media) - start))
            self.send_header("Connection", "close")     # mpv 0.41 crashes when a kept connection breaks
            self.end_headers()
            try:
                self.wfile.write(media[start:])
            except OSError:
                pass

        def log_message(self, *a):
            pass
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/v.wav" % httpd.server_address[1]

    home, scripts = portable_mpv(tmp, "trusted_domains = bilibili.com\n")
    with open(os.path.join(home, "portable_config", "mpv.conf"), "a") as f:
        ytdl = os.environ.get("YQK_YTDL") or shutil.which("yt-dlp")
        if ytdl:
            f.write("script-opts=ytdl_hook-ytdl_path=%s\n" % ytdl.replace("\\", "/"))
    proc = cdp = None

    def mpv_pid():
        found = runtime.instances(data)
        return found[0]["mpv_pid"] if found else None

    try:
        # without the host first: entries are kept in the browser
        proc, cdp, page = await start_browser(tmp, ext, env)
        st = await page.state()
        check(st["hostStatus"] == "missing", "extension runs; without the host it says so (%s)" % st["hostMessage"])
        await page.cmd("ui.queue_add_url", url=url + "?n=1", title="暂存的")
        check(len((await page.state())["offlineQueue"]) == 1, "an entry is kept in the browser meanwhile")

        subprocess.run([sys.executable, os.path.join(scripts, "register_host.py")], env=env, check=True)
        await page.cmd("ui.reconnect")
        st = await page.state()
        check(st["hostStatus"] == "standby" and st["bridgeReady"], "after registering: standby (%s)" % st["hostMessage"])
        check(st["snapshot"]["queue"]["total"] == 1 and not st["offlineQueue"], "the kept entry moved into the list on this computer")
        await asyncio.sleep(1.5)
        check(mpv_pid() is None, "opening the side panel did not start mpv")

        t = time.time()
        r = await page.cmd("ui.open_url", url=url, start_pos=30)
        check(not r["ok"] and r.get("code") == "UNTRUSTED_DOMAIN" and mpv_pid() is None, "unknown site: asks first, mpv not started")
        r = await page.cmd("ui.confirm_trust_once")
        check(r["ok"], "confirmed: mpv starts and plays (%.1f s)" % (time.time() - t))
        pid = mpv_pid()
        for _ in range(16):
            await asyncio.sleep(0.5)
            st = await page.state()
            if (st["snapshot"]["playback"]["pos"] or 0) > 31:
                break
        check(st["hostStatus"] == "connected" and st["snapshot"]["playback"]["pos"] > 31, "side panel shows the position (%s)"
              % st["snapshot"]["playback"]["pos"])
        await page.cmd("ui.toggle_pause")
        await asyncio.sleep(0.5)
        check((await page.state())["snapshot"]["playback"]["paused"], "pause from the side panel")
        await page.cmd("ui.toggle_pause")

        if os.environ.get("YQK_ONLINE"):        # a real video, needs the internet
            t = time.time()
            r = await page.cmd("ui.open_url", url="https://www.bilibili.com/video/BV1GJ411x7h7/?t=60", title="")
            st = await page.state()
            print("    ", json.dumps(st["snapshot"]["playback"], ensure_ascii=False))
            check(r["ok"] and st["snapshot"]["playback"]["pos"] >= 59, "Bilibili video from second 60 (%.1f s)" % (time.time() - t))
            await page.cmd("ui.open_url", url=url, start_pos=30)
            await page.cmd("ui.confirm_trust_once")
            await asyncio.sleep(2)

        # the browser ends
        try:
            await cdp.send("Browser.close", {})
        except Exception:
            pass
        proc.wait(15)
        await asyncio.sleep(3)
        out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"], capture_output=True, text=True).stdout
        check("mpv.exe" in out, "mpv is still running after the browser has ended")
        check(mpv_pid() == pid, "... and so is the bridge")

        proc, cdp, page = await start_browser(tmp, ext, env)
        await page.state()
        await asyncio.sleep(0.5)
        st = await page.state()
        check(st["hostStatus"] == "connected" and st["snapshot"]["playback"]["pos"] > 33 and not st["snapshot"]["playback"]["paused"],
              "a new browser finds it, still playing (%s)" % st["snapshot"]["playback"]["pos"])
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
        await asyncio.sleep(2)
        check((await page.state())["hostStatus"] == "standby", "mpv closed: the side panel goes back to standby")
    finally:
        subprocess.run([sys.executable, os.path.join(scripts, "register_host.py"), "--remove"], env=env)
        if mpv_pid():
            subprocess.run(["taskkill", "/PID", str(mpv_pid()), "/F"], capture_output=True)
        if proc and proc.poll() is None:
            try:
                await cdp.send("Browser.close", {})
                proc.wait(10)
            except Exception:
                proc.kill()
        httpd.shutdown()
        log = os.path.join(data, "native_host.log")
        if os.path.exists(log) and "Traceback" in open(log, encoding="utf-8").read():
            print(open(log, encoding="utf-8").read()[-3000:])
    check(not registered(), "registration removed again")
    print("\nALL %d BROWSER CHECKS PASSED" % len(PASSED))
    shutil.rmtree(tmp, ignore_errors=True)      # ~150 MB of browser profile


if __name__ == "__main__":
    asyncio.run(main())
