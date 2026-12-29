# -*- coding: utf-8 -*-
"""The bridge without and with a room: playing alone, the personal list, what
stays private, plugins that fail, and the local control channel.

Run:  python tests/test_bridge.py
"""
import asyncio
import http.server
import json
import logging
import os
import shutil
import sys
import tempfile
import threading
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts", "yiqikan"))
sys.path.insert(0, HERE)

from test_integration import Client, PASSED, check, until  # noqa: E402
from yqk import bridge as bridge_module  # noqa: E402
from yqk import danmaku, media, plugin, runtime  # noqa: E402
from yqk.common import MAX_LINE, without_paths  # noqa: E402
from yqk.queue_store import QueueStore, make_item  # noqa: E402
from yqk.server import Server  # noqa: E402

BV = "https://www.bilibili.com/video/BV17Ky6zqETA/"
YT = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


class Entry:
    """Talks to the bridge the way native_host.py does."""

    def __init__(self, info, origin="entry:test"):
        self.info = info
        self.origin = origin
        self.events = []
        self.waiting = {}
        self.n = 0
        self.longest = 0
        self.raw = ""               # everything the bridge has ever sent

    async def connect(self, token=None):
        if os.name == "nt":
            loop = asyncio.get_running_loop()
            self.reader = asyncio.StreamReader(limit=16 * MAX_LINE)
            proto = asyncio.StreamReaderProtocol(self.reader)
            transport, _ = await loop.create_pipe_connection(lambda: proto, self.info["endpoint"])
            self.writer = asyncio.StreamWriter(transport, proto, self.reader, loop)
        else:
            self.reader, self.writer = await asyncio.open_unix_connection(self.info["endpoint"], limit=16 * MAX_LINE)
        self.task = asyncio.ensure_future(self._read())
        return await self.ask("hello", token=token or self.info["token"], client="test")

    async def _read(self):
        while True:
            line = await self.reader.readline()
            if not line:
                break
            self.longest = max(self.longest, len(line))
            msg = json.loads(line)
            self.raw += json.dumps(msg, ensure_ascii=False) + "\n"
            if msg["kind"] == "res":
                fut = self.waiting.pop(msg["id"], None)
                if fut:
                    fut.set_result(msg)
            else:
                self.events.append(msg)
        for fut in self.waiting.values():
            fut.cancel()

    def start(self, kind, **payload):
        self.n += 1
        rid = "t%d" % self.n
        fut = self.waiting[rid] = asyncio.get_running_loop().create_future()
        self.writer.write((json.dumps({"v": 1, "kind": "req", "id": rid, "type": kind, "origin": self.origin,
                                       "payload": payload}) + "\n").encode())
        return fut

    async def ask(self, kind, **payload):
        return await asyncio.wait_for(self.start(kind, **payload), 10)

    def seen(self, kind):
        return [e["payload"] for e in self.events if e["type"] == kind]

    def close(self):
        self.writer.close()


def ids(client):
    return [it["id"] for it in client.bridge.store.load()["items"]]


def code(res):
    return None if res["ok"] else res["error"]["code"]


async def entry_for(client, **kw):
    await until(lambda: runtime.instances(client.bridge.store.dir))
    e = Entry(runtime.instances(client.bridge.store.dir)[0])
    e.hello = await e.connect(**kw)
    return e


async def alone(tmp):
    print("\n--- playing alone, no plugins")
    A = Client("alone", tmp, 1, None, {"a.mkv": 100.0, "b.mkv": 1.0, "c.mkv": 100.0}, control=True,
               plugins="", auto_connect="no")
    await A.start()
    e = await entry_for(A)
    check(A.bridge.plugins == {}, "no plugin is running")
    snap = e.hello["data"]["snapshot"]
    check(e.hello["ok"] and e.hello["data"]["mode"] == "live" and snap["queue"]["total"] == 0, "hello answered with a snapshot")
    await e.ask("subscribe", topics=["playback", "queue", "plugins", "toast"])

    A.chat(A.path("a.mkv"))
    check(await until(lambda: A.mpv.props["path"] == A.path("a.mkv")), "typing a path plays it, without any room")
    check(await until(lambda: len(ids(A)) == 1 and A.bridge.item_id == ids(A)[0]), "it is the current entry of the personal list")

    # Display controls never send media filenames or unfiltered track metadata to the UI.
    for ctrl, payload in [("volume", dict(value=-1)), ("volume", dict(value=101)),
                          ("brightness", dict(value=False)), ("brightness", dict(value=111)),
                          ("mute", dict(muted="false")), ("quality", dict(entry=1, id=-4))]:
        check(code(await e.ask("control."+ctrl, **payload)) == "BAD_REQUEST", "invalid "+ctrl+" rejected")
    A.mpv.props["track-list"] = [{"type": "video", "id": 1, "selected": True, "demux-h": 720,
                                 "external-filename": A.path("a.mkv"), "title": "private"},
                                {"type": "video", "id": 2, "albumart": True},
                                {"type": "audio", "id": 3, "title": "private"}]
    formats = (await e.ask("control.qualities"))["data"]
    check(formats["tracks"] == [{"id": 1, "height": 720, "selected": True}],
          "quality options omit paths, titles, album art and audio tracks")
    check(code(await e.ask("control.quality", entry=-123, id=1)) == "BAD_REQUEST",
          "ignore a selection that belongs to another playlist entry")
    A.mpv.props["track-list"] = []

    # silent adding
    loads = list(A.mpv.loads)
    r = await e.ask("queue.add", items=[{"input": A.path("b.mkv"), "client_item_id": "c1"},
                                        {"input": BV + "?p=2&t=9", "client_item_id": "c2", "start_pos": 179.5, "title": "第二集"}])
    check(r["ok"] and len(r["data"]["ids"]) == 2 and r["data"]["total"] == 3, "two entries added from outside")
    await asyncio.sleep(0.5)
    check(A.mpv.loads == loads and not A.paused(), "adding does not disturb the video that is playing")
    check(await until(lambda: e.seen("queue.updated")), "connected entries are told about the new list")
    page = (await e.ask("queue.list"))["data"]
    check([it["played"] for it in page["items"]] == [True, False, False],
          "only the playing personal entry is marked, not newly added entries")
    check([x.get("start_pos") for x in page["items"]] == [0.0, 0.0, 179.5], "start position kept although the address is cleaned")
    check("local_path" not in json.dumps(page) and A.dir not in json.dumps(page, ensure_ascii=False)
          and json.dumps(A.dir)[1:-1] not in json.dumps(page, ensure_ascii=False), "entries never see a path of this computer")

    # idempotent by client_item_id, same video at another time stays separate
    r = await e.ask("queue.add", items=[{"input": BV + "?p=2", "client_item_id": "c2", "start_pos": 5}])
    check(r["data"]["total"] == 3 and r["data"]["deduped"] == r["data"]["ids"], "a repeated request is not added twice")
    check(A.bridge.store.load()["items"][2]["start_pos"] == 179.5, "... and does not change the entry")
    r = await e.ask("queue.add", items=[{"input": BV + "?p=2", "client_item_id": "c3", "start_pos": 300}])
    check(r["data"]["total"] == 4, "the same video at another time is an entry of its own")

    # end of file -> next entry
    sel = e.start("queue.select", id=ids(A)[1])
    r = await sel
    check(r["ok"] and r["data"]["status"] == "loaded" and r["data"]["item_id"] == ids(A)[1], "select answers once the video is loaded")
    check(await until(lambda: A.mpv.props["path"] == BV + "?p=2", 5), "the next entry follows by itself")
    check(await until(lambda: (A.pos() or 0) > 179 and not A.paused()), "... from its own start position, and it plays")
    check(await until(lambda: [it["played"] for it in A.bridge.store.page()["items"]] == [True, True, True, False]),
          "played persists after switching; other entries for the same URL remain unplayed")
    check(any(any(it["id"] == ids(A)[1] and it["played"] for it in event["items"])
              for event in e.seen("queue.updated")), "the played flag is pushed to connected clients")

    # open: the answer waits for mpv, other events keep flowing
    A.mpv.load_delay = 0.8
    fut = e.start("open", input=YT, start_pos=42.0)
    await asyncio.sleep(0.3)
    check(not fut.done(), "open does not answer before mpv has loaded the video")
    pong = await e.ask("queue.list")
    check(pong["ok"] and not fut.done(), "other requests are answered meanwhile (the queue is not blocked)")
    r = await fut
    check(r["ok"] and r["data"]["status"] == "loaded" and abs(A.pos() - 42) < 1, "then it reports loaded, started at 42 s")
    titles = [it.get("title") for it in A.bridge.store.load()["items"]]
    check(titles.count("Title of www.youtube.com") == 1 and "第二集" in titles, "the list learns titles from mpv, given ones stay")
    n = len(ids(A))
    r = await e.ask("open", input=YT)
    check(r["ok"] and len(ids(A)) == n, "opening the same video again does not fill up the list")
    r = await e.ask("open", input=A.path("c.mkv"), add_to_queue=False)
    check(r["ok"] and r["data"]["item_id"] is None and len(ids(A)) == n, "add_to_queue: false leaves the list alone")

    # two opens in a row: the first one gets an answer as well
    f1 = e.start("open", input=YT)
    f2 = e.start("open", input=A.path("a.mkv"))
    check(code(await f1) == "LOAD_FAILED" and (await f2)["ok"], "an open that is replaced by another one fails, the newer one loads")
    # the user opens something in mpv while an open is waiting: another web
    # address, and even the same one
    for other in (BV + "?p=9", YT):
        f1 = e.start("open", input=YT)
        await asyncio.sleep(0.2)
        A.mpv.user_load(other)
        check(code(await f1) == "LOAD_FAILED", "another video arriving does not count as success (%s)" % other[-12:])
        await until(lambda: A.mpv.loaded)
    r = await e.ask("open", input=YT, start_pos=70)
    check(r["ok"] and abs(A.pos() - 70) < 1 and A.mpv.props["start"] == "none", "the start position belongs to one file only")
    A.mpv.load_delay = 0.15

    # failures
    A.mpv.broken.add(BV)
    n = len(ids(A))
    r = await e.ask("open", input=BV)
    check(code(r) == "LOAD_FAILED" and len(ids(A)) == n, "a video that cannot be loaded is reported and not kept")
    old, bridge_module.LOAD_TIMEOUT = bridge_module.LOAD_TIMEOUT, 0.5
    A.mpv.load_delay = 30
    r = await e.ask("open", input=YT)
    check(code(r) == "LOAD_TIMEOUT", "loading for too long is reported")
    bridge_module.LOAD_TIMEOUT, A.mpv.load_delay = old, 0.15
    check(code(await e.ask("open", input="D:\\nowhere\\x.mkv")) == "FILE_NOT_FOUND", "missing file reported")
    check(code(await e.ask("open", input="file:///C:/Windows/win.ini")) == "FILE_NOT_FOUND"
          and code(await e.ask("open", input="av://lavfi:testsrc")) == "FILE_NOT_FOUND", "only http(s) and existing files")
    r = await e.ask("queue.add", items=[{"input": BV}, {"input": "https://a.com/" + "x" * 2100}])
    check(code(r) == "INVALID_MEDIA" and r["error"]["index"] == 1, "an address that is too long is refused, not cut")
    check(code(await e.ask("queue.add", items=[{"input": BV}] * 51)) == "BAD_REQUEST", "at most 50 entries at once")
    check(code(await e.ask("loadfile", url="x")) == "BAD_REQUEST" and code(await e.ask("control.quit")) in
          ("BAD_REQUEST", "PLAYER_UNAVAILABLE"), "no raw mpv commands")

    # strange sites
    evil = "https://evil.example.com/v/1"
    r = await e.ask("open", input=evil)
    check(code(r) == "UNTRUSTED_DOMAIN" and r["error"]["host"] == "evil.example.com" and evil not in A.mpv.loads,
          "an unknown site is not opened without asking")
    check((await e.ask("open", input=evil, trust_once=True))["ok"], "after confirming it plays")
    check(code(await e.ask("open", input=evil)) == "UNTRUSTED_DOMAIN", "the confirmation was for that one time")
    A.chat("/trust")
    check(await until(lambda: A.mpv.loads.count(evil) == 2), "/trust in mpv plays what was waiting")
    await until(lambda: A.mpv.loaded)

    # controls
    await e.ask("control.pause")
    check(A.paused(), "pause from outside")
    await e.ask("control.toggle_pause")
    await e.ask("control.seek", pos=50)
    await e.ask("control.seek", pos=-20, mode="relative")
    check(not A.paused() and abs(A.pos() - 30) < 1, "resume and seek from outside")
    check(await until(lambda: any(abs((p["pos"] or 0) - 30) < 2 and not p["paused"] for p in e.seen("playback.updated"))),
          "position reported to entries")
    await e.ask("control.rate", rate=1.25)
    r = await e.ask("control.boost", rate=2)
    check(r["ok"] and await until(lambda: A.mpv.props["speed"] == 2), "long press: a temporary speed")
    await e.ask("control.boost", rate=3)
    await e.ask("control.boost", rate=None)
    check(await until(lambda: A.mpv.props["speed"] == 1.25), "letting go brings back the speed from before the press")
    check((await e.ask("control.boost", rate=None))["ok"], "letting go twice does no harm")
    check(code(await e.ask("control.boost", rate=9)) == "BAD_REQUEST", "speed out of range refused")
    await e.ask("control.rate", rate=1.0)

    # Recycle cancels playback, including while the selected entry is loading.
    A.chat("/clear")
    check(await until(lambda: not ids(A) and not A.mpv.active), "clearing the list stops the personal video")
    for f in ("b.mkv", "a.mkv", "c.mkv"):
        A.chat("/add " + A.path(f))
    await until(lambda: len(ids(A)) == 3)
    A.chat("/sel 1")
    check(await until(lambda: A.bridge.item_id == ids(A)[0]), "selected the one-second clip")
    before = list(A.mpv.loads)
    A.chat("/del 1")
    check(await until(lambda: not A.mpv.active and not A.bridge.entry and len(ids(A)) == 2, .8),
          "deleting the playing entry stops mpv before EOF")
    await asyncio.sleep(1.1)
    check(A.mpv.loads == before and not e.seen("queue.updated")[-1]["current_id"]
          and not e.seen("playback.updated")[-1]["entry"], "no autoplay after recycling the playing entry")
    aid, cid = ids(A)
    A.mpv.load_delay = .6
    pending = e.start("queue.select", id=cid)
    check(await until(lambda: A.bridge.loading and A.mpv.active), "a queue selection is loading")
    check((await e.ask("queue.remove", id=cid))["data"]["trash_id"] == cid, "cancel the exact loading selection")
    cancel = await pending
    check(code(cancel) == "LOAD_FAILED" and cancel["error"]["interrupted"], "the pending select is answered")
    await A.bridge.command("queue.trash.restore", {"id": cid}, "entry:desktop")
    await asyncio.sleep(.7)
    check(not A.mpv.active and not A.bridge.item_id and ids(A) == [aid, cid], "restoring does not resume playback")
    A.mpv.load_delay = .15
    check((await e.ask("queue.select", id=aid))["ok"] and A.bridge.item_id == aid, "an explicit new play works")

    # another program (the browser while mpv runs) writes the file
    QueueStore(A.bridge.store.dir).add([make_item({"input": BV + "?p=7"})])
    n = len(e.seen("queue.updated"))
    check(await until(lambda: len(e.seen("queue.updated")) > n, 3), "changes by another process are noticed")

    # frames stay small
    big = [{"input": "https://www.bilibili.com/x/%03d" % i + "y" * 1000, "title": "长标题" * 60} for i in range(40)]
    for i in range(0, 40, 20):
        await e.ask("queue.add", items=big[i:i + 20])
    total, got, offset = None, [], 0
    while True:
        page = (await e.ask("queue.list", offset=offset))["data"]
        got += page["items"]
        offset += len(page["items"])
        if not page["has_more"]:
            break
    check(len(got) == page["total"] == len(ids(A)) and len({x["id"] for x in got}) == len(got), "long list read page by page, complete")
    check(e.longest < 48 * 1024, "every message stays under 48 KB (longest %d)" % e.longest)

    # who may connect
    bad = await entry_for(A, token="0" * 64)
    check(code(bad.hello) == "UNAUTHORIZED", "wrong token refused")
    e.writer.write(b'{"v":1,"kind":"req","id":"x"}\n{"v":1,"kind":"evt","type":"future.thing"}\nnot json\n')
    check((await e.ask("ping", c=1))["data"]["c"] == 1, "nonsense does not break the connection")

    # survives a restart, including the local file
    before = [x["id"] for x in A.bridge.store.load()["items"]]
    e.close()
    await A.stop()
    check(runtime.instances(A.bridge.store.dir) == [], "a closed bridge is not listed any more")
    A2 = Client("alone", tmp, 1, None, {"a.mkv": 100.0, "c.mkv": 100.0}, plugins="", auto_connect="no")
    await A2.start()
    check(ids(A2) == before, "the list is still there after a restart")
    A2.chat("/sel 1")
    check(await until(lambda: A2.mpv.props["path"] == A2.path("a.mkv")), "a local file from the list still plays")
    await A2.stop()


async def hidden_names(tmp):
    print("\n--- filename_privacy = hash: nothing outside of mpv learns a file name")
    server = Server(password="pw")
    await server.start(host="127.0.0.1", port=0)
    files = {"秘密影片.mkv": 100.0, "another secret.mkv": 1.0, "third.mkv": 100.0}
    A = Client("hidden", tmp, server.port, None, files, control=True, filename_privacy="hash", auto_connect="no")
    B = Client("friend", tmp, server.port, None, {}, control=True, filename_privacy="hash", auto_connect="no")
    secret, second, third = (A.path(f) for f in files)
    await A.start()
    e = await entry_for(A)
    await e.ask("subscribe", topics=["playback", "queue", "plugins", "toast"])
    hidden = media.privacy_name("秘密影片.mkv", "hash")

    A.chat("/add " + secret)
    r = None
    if await until(lambda: len(ids(A)) == 1):
        r = await e.ask("queue.list")
    check(r["data"]["items"][0]["name"] == hidden, "the list has a code instead of the name")
    check(any("秘密影片.mkv" in t for t in A.mpv.lua_texts()), "... the user's own screen shows the name")
    await e.ask("queue.add", items=[{"input": second, "title": "another secret"}, {"input": YT, "title": "网页标题"}])
    page = (await e.ask("queue.list"))["data"]["items"]
    check("title" not in page[1] and page[2]["title"] == "网页标题", "titles: none for files, kept for web videos")
    r = await e.ask("queue.select", id=ids(A)[0])
    await asyncio.sleep(1.3)
    check(r["ok"] and e.seen("playback.updated")[-1]["title"] == "（隐藏的文件名）", "playing: no name in the title either")
    await e.ask("queue.select", id=ids(A)[2])           # from a file to a web video
    check(await until(lambda: e.seen("playback.updated")[-1]["title"].startswith("Title of")), "web videos have their title")
    await e.ask("queue.select", id=ids(A)[1])
    check(await until(lambda: A.mpv.props["path"] == YT and A.mpv.loaded, 5), "a file that ends is followed by the next entry")

    # everything that can go wrong
    A.mpv.refused.add(secret)
    r = await e.ask("queue.select", id=ids(A)[0])
    check(code(r) == "LOAD_FAILED", "mpv refuses a file")
    A.mpv.refused.clear()
    A.mpv.broken.add(secret)
    r = await e.ask("queue.select", id=ids(A)[0])
    check(code(r) == "LOAD_FAILED", "mpv cannot play a file")
    A.chat("/sel 1")
    check(await until(lambda: any("加载失败" in t["text"] for t in e.seen("ui.toast"))), "typed in mpv: the entry hears about it")
    A.mpv.broken.clear()
    os.rename(secret, secret + ".away")
    r = await e.ask("queue.select", id=ids(A)[0])
    check(code(r) == "FILE_NOT_FOUND", "a file is gone")
    A.chat("/sel 1")
    A.chat("/open " + secret)
    A.chat("/del 1")
    await until(lambda: len(ids(A)) == 2)

    # shared: the friend gets the code, not the title
    await B.start()
    A.chat("/connect")
    B.chat("/connect")
    await until(lambda: A.comp and B.comp and len(A.comp.members) == 2 and B.comp._in_room())
    A.bridge.store.update(ids(A)[0], title="another secret")
    r = await e.ask("plugin.call", plugin_id="sync", action="share_item", args={"id": ids(A)[0], "play": False})
    check(r["ok"] and await until(lambda: len(B.comp.items) == 1) and "secret" not in json.dumps(B.comp.items),
          "a shared file does not tell the room its name")
    await asyncio.sleep(0.3)

    # an internal error must not repeat what it was about
    old = A.bridge._control

    async def crash(what, payload):
        raise OSError(2, "gone", third)
    A.bridge._control = crash
    # Pause can be handled by the room without ever calling the local driver.
    r = await e.ask("control.volume", value=60)
    A.bridge._control = old
    check(code(r) == "INTERNAL_ERROR", "an internal error is reported")
    for what, text in (("a path", A.dir), ("a path", json.dumps(A.dir)[1:-1]), ("a name", "秘密影片"),
                       ("a name", "another secret"), ("a name", "third.mkv")):
        check(text not in e.raw, "%d KB sent to the entry, never %s (%s)" % (len(e.raw) // 1024, what, text[-14:]))
    check(without_paths("a C:\\x y\\（1）.mkv") == "a （本机路径）" and without_paths("b \\\\nas\\v\\a.mkv") == "b （本机路径）"
          and without_paths("https://a.com/b c:d") == "https://a.com/b c:d", "safety net: paths are cut out, addresses are not")
    e.close()
    await A.stop()
    await B.stop()
    await server.stop()


async def short_links(tmp):
    print("\n--- which site did the user agree to?")
    A = Client("links", tmp, 1, None, {}, control=True, plugins="", auto_connect="no")
    await A.start()
    e = await entry_for(A)
    leads = {}
    real, bridge_module.expand_short_url = bridge_module.expand_short_url, lambda u: leads.get(u, u)
    link = "https://b23.tv/abc"
    try:
        leads[link] = BV
        check((await e.ask("open", input=link))["ok"] and A.mpv.loads[-1] == BV, "a short link to a known site just plays")
        leads[link] = "https://one.example/v"
        n = len(A.mpv.loads)
        r = await e.ask("open", input=link)
        check(code(r) == "UNTRUSTED_DOMAIN" and r["error"]["host"] == "one.example", "to an unknown one: the question names that site")
        r = await e.ask("open", input=link, trust_once=True)
        check(code(r) == "UNTRUSTED_DOMAIN", "a yes that does not say to which site is not enough here")
        leads[link] = "https://two.example/v"
        r = await e.ask("open", input=link, trust_once=True, trust_host="one.example")
        check(code(r) == "UNTRUSTED_DOMAIN" and r["error"]["host"] == "two.example" and len(A.mpv.loads) == n,
              "it leads somewhere else by now: asked again, nothing opened")
        r = await e.ask("open", input=link, trust_once=True, trust_host="two.example")
        check(r["ok"] and A.mpv.loads[-1] == "https://two.example/v", "the site that was agreed to plays")
        check(code(await e.ask("open", input="https://two.example/v")) == "UNTRUSTED_DOMAIN", "... once")
        check(code(await e.ask("open", input="https://three.example/v", trust_once=True, trust_host="two.example"))
              == "UNTRUSTED_DOMAIN", "a yes to one site does not open another one")
        del leads[link]
        r = await e.ask("open", input=link)
        check(code(r) == "UNTRUSTED_DOMAIN" and r["error"]["host"] == "b23.tv", "a link that does not say where it leads: ask")
        A.chat("/trust")
        check(await until(lambda: A.mpv.loads[-1] == link), "/trust opens it")
        r = await e.ask("queue.add", items=[{"input": "https://four.example/v"}])
        r = await e.ask("queue.select", id=r["data"]["ids"][0], trust_once=True, trust_host="four.example")
        check(r["ok"], "the same for an entry of the list")
    finally:
        bridge_module.expand_short_url = real
    e.close()
    await A.stop()

    # the real thing: 127.0.0.1 plays the shortener, localhost the site behind it
    hits = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_HEAD(self):
            hits.append((self.headers["Host"].split(":")[0], self.path))
            to = {"/a": "/b", "/b": "http://localhost:%d/video" % self.server.server_port,
                  "/f": "file:///C:/Windows/win.ini"}.get(self.path)
            self.send_response(302 if to else 200)
            if to:
                self.send_header("Location", to)
            self.end_headers()

        def log_message(self, *a):
            pass
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % httpd.server_port
    old, media.is_short_link = media.is_short_link, lambda u: media.host_of(u) == "127.0.0.1"
    try:
        expand = asyncio.get_running_loop().run_in_executor
        check(await expand(None, media.expand_short_url, base + "/a") == "http://localhost:%d/video" % httpd.server_port,
              "redirects are followed to the site behind them")
        check(hits == [("127.0.0.1", "/a"), ("127.0.0.1", "/b")], "that site itself is not contacted")
        check(await expand(None, media.expand_short_url, base + "/x") == base + "/x"
              and await expand(None, media.expand_short_url, base + "/f") == base + "/f", "no answer, or not a web address: unchanged")
    finally:
        media.is_short_link = old
        httpd.shutdown()


async def broken_plugin(tmp):
    print("\n--- a plugin that fails")
    logging.disable(logging.CRITICAL)           # the tracebacks are intended
    plugin.BUILTIN["bad"] = ("test_bridge", "BadPlugin", "坏插件")
    plugin.BUILTIN["worse"] = ("no_such_module", "X", "更坏")
    P = Client("bad", tmp, 1, None, {"a.mkv": 100.0}, plugins="bad,worse,sync", auto_connect="no")
    await P.start()
    await until(lambda: P.comp)
    P.chat(P.path("a.mkv"))
    check(await until(lambda: P.mpv.props["path"] == P.path("a.mkv") and P.bridge.item_id), "video plays although a plugin throws everywhere")
    await asyncio.sleep(1.5)
    n = sum("坏插件" in t for t in P.mpv.lua_texts())
    check(n == 1, "the user is told once (%d)" % n)
    P.chat("/plugin bad off")
    check(await until(lambda: "bad" not in P.bridge.plugins), "it can be switched off")
    check(plugin.choices(P.bridge.store.dir) == {"bad": False}, "... and that is remembered")
    del plugin.BUILTIN["bad"], plugin.BUILTIN["worse"]
    logging.disable(logging.NOTSET)
    await P.stop()


class BadPlugin(plugin.BridgePlugin):
    plugin_id = "bad"
    name = "坏插件"

    async def on_event(self, event, data):
        raise RuntimeError("boom")

    async def on_intercept_command(self, kind, payload, origin):
        raise KeyError(kind)

    def get_ui_state(self):
        raise ValueError("ui")


async def danmaku_plugin(tmp):
    print("\n--- danmaku plugin")
    danmaku.build = lambda url, cache, proxy="", **kw: (os.path.join(tmp, "x.ass"), "t", 7, 0)
    D = Client("dm", tmp, 1, None, {"a.mkv": 100.0}, plugins="danmaku", auto_connect="no")
    await D.start()
    D.chat(BV)
    check(await until(lambda: len(D.mpv.props["track-list"]) == 1), "danmaku track added for a Bilibili video")
    D.chat("/plugin danmaku off")
    check(await until(lambda: not D.mpv.props["track-list"]), "switching the plugin off removes the track")
    D.chat("/plugin danmaku on")
    check(await until(lambda: len(D.mpv.props["track-list"]) == 1), "switching it on again loads it for the current video")
    D.chat(D.path("a.mkv"))
    await until(lambda: D.mpv.props["path"] == D.path("a.mkv"))
    await asyncio.sleep(0.3)
    check(not D.mpv.props["track-list"], "nothing loaded for a local file")
    await D.stop()


async def rooms(tmp):
    print("\n--- personal list and room")
    server = Server(password="pw")
    await server.start(host="127.0.0.1", port=0)
    files = {"mine1.mkv": 1.5, "mine2.mkv": 100.0, "room.mkv": 100.0, "x1.mkv": 1.5, "x2.mkv": 100.0}
    A = Client("A", tmp, server.port, None, files, control=True, auto_connect="no")
    B = Client("B", tmp, server.port, None, files)
    await A.start()
    await B.start()
    e = await entry_for(A)
    await e.ask("subscribe", topics=["plugins"])
    for f in ("mine1.mkv", "mine2.mkv"):
        A.chat("/add " + A.path(f))
    await until(lambda: len(ids(A)) == 2)
    A.chat("/sel 2")
    await until(lambda: A.mpv.props["path"] == A.path("mine2.mkv"))
    mine = ids(A)

    async def nothing_shared(what):
        await asyncio.sleep(1.3)
        text = json.dumps([[r.items for r in server.rooms.values()], B.comp.items, B.comp.members,
                           [m for m in B.mpv.lua_msgs]], ensure_ascii=False)
        check("mine" not in text, what)

    A.chat("/connect")
    check(await until(lambda: A.comp._in_room() and len(B.comp.members) == 2), "A joins while watching his own video")
    check(A.mpv.props["path"] == A.path("mine2.mkv") and not A.paused(), "an empty room does not interrupt it")
    await nothing_shared("joining shares neither the video nor the personal list, not even a name")

    r = await e.ask("open", input=A.path("mine1.mkv"))
    check(r["ok"], "A opens another video from outside while in the room")
    check(await until(lambda: A.mpv.props["path"] == A.path("mine2.mkv") and len(A.mpv.loads) >= 3, 6),
          "his list goes on by itself at the end of it")
    await nothing_shared("still nothing shared")

    # the room plays something
    B.chat("/addplay " + B.path("room.mkv"))
    check(await until(lambda: A.mpv.props["path"] == A.path("room.mkv") and A.comp.loaded_item == A.comp.current),
          "B plays something for the room: A follows")
    check(A.bridge.item_id is None and ids(A) == mine, "A's personal list is untouched")
    r = await e.ask("queue.add", items=[{"input": BV}])
    await asyncio.sleep(0.5)
    check(r["ok"] and A.mpv.props["path"] == A.path("room.mkv") and len(B.comp.items) == 1, "adding to the personal list stays personal")

    # watching something of his own, then back
    A.chat("/my 2")
    check(await until(lambda: A.mpv.props["path"] == A.path("mine2.mkv") and A.comp.private), "/my 2 plays a personal entry")
    # _on_restart intentionally ignores seeks before the first sync report.
    # A's local file open can finish before B's 1 Hz tick.
    check(await until(lambda: B.comp._on_current() and B.comp.synced), "B has synchronized the room file before seeking")
    B.mpv.user_seek(60.0)
    check(await until(lambda: abs(A.comp._expected() - 60) < 2), "A receives the room clock while watching privately")
    check((A.pos() or 0) < 30, "the room's seeking does not touch it")
    await nothing_shared("nobody in the room learns what it is")
    A.comp.net.writer.transport.abort()
    await until(lambda: not A.comp._in_room(), 3)
    check(await until(lambda: A.comp._in_room(), 8), "A reconnects")
    await asyncio.sleep(0.5)
    check(A.mpv.props["path"] == A.path("mine2.mkv"), "a short disconnect does not pull him away from his video")
    A.chat("/back")
    check(await until(lambda: A.mpv.props["path"] == A.path("room.mkv") and abs((A.pos() or 0) - 60) < 2), "/back returns to the room's video")

    # mpv's own playlist: only the opened file is shared
    A.mpv.user_load(A.path("mine1.mkv"), A.path("mine2.mkv"))
    check(await until(lambda: A.mpv.props["path"] == A.path("mine1.mkv") and A.comp.private), "files dropped onto mpv play for A only")
    await nothing_shared("a file opened directly in mpv stays private")
    A.mpv.user_load(A.path("room.mkv"))
    check(await until(lambda: A.comp._on_current() and not A.comp.private), "opening the room's own video means joining in")
    A.bridge.cfg.set("share_opened_files", "yes")
    A.mpv.user_load(A.path("x1.mkv"), A.path("x2.mkv"))
    check(await until(lambda: B.mpv.props["path"] == B.path("x1.mkv")), "share_opened_files = yes shares it at once")
    check([it["name"] for it in B.comp.items] == ["room.mkv", "x1.mkv"], "... but not the rest of the selection")
    await until(lambda: A.comp.synced and B.comp.synced, 3)
    for c in (A, B):
        c.mpv.user_pause(False)
        await asyncio.sleep(0.2)
    check(await until(lambda: A.mpv.props["eof-reached"], 6), "it ends")
    await asyncio.sleep(1.0)
    check("x2.mkv" not in json.dumps(B.comp.items) and A.mpv.loads[-1] == A.path("x1.mkv"),
          "mpv does not slip the next file of the selection into the room")

    # sharing is an explicit act
    r = await e.ask("plugin.call", plugin_id="sync", action="share_item", args={"id": ids(A)[-1]})
    check(r["ok"] and await until(lambda: B.mpv.props["path"] == BV), "sharing an entry on purpose plays it for everyone")
    check(await until(lambda: A.comp._on_current()), "A is in sync with it as well")
    check(any(p["plugin_id"] == "sync" and len(p["data"].get("members", [])) == 2 for p in e.seen("plugin.event")),
          "entries get the room's state")
    result = await e.ask("queue.remove", id=ids(A)[-1])
    check(result["ok"] and A.mpv.props["path"] == BV and B.mpv.props["path"] == BV
          and A.comp._on_current(), "deleting the personal copy of a shared URL leaves room playback intact")

    # leaving
    mine = ids(A)
    A.chat("/disconnect")
    check(await until(lambda: A.comp.net is None), "A leaves")
    check(ids(A) == mine and A.comp.items == [], "the personal list survives leaving the room")
    check(A.mpv.props["path"] == BV, "the video stays open")
    check(A.mpv.props["keep-open"] == "yes", "mpv's playlist behaviour is back to normal")
    A.chat("/sel 1")
    check(await until(lambda: A.mpv.props["path"] == A.path("mine1.mkv")), "and the list plays")
    check(await until(lambda: A.mpv.props["path"] == A.path("mine2.mkv"), 6), "... one after the other")

    # switching the plugin off while in a room
    A.chat("/connect")
    await until(lambda: A.comp._in_room())
    r = await e.ask("plugin.toggle", plugin_id="sync", enabled=False)
    check(r["ok"] and A.comp is None and await until(lambda: len(B.comp.members) == 1), "switching off the sync plugin leaves the room")
    check(ids(A) == mine, "personal list still untouched")
    A.chat("/next")
    check(await until(lambda: A.mpv.props["path"] == BV), "the bridge keeps working without it")
    e.close()
    await A.stop()
    await B.stop()
    await server.stop()


async def watch_history(tmp):
    print("\n--- watch history")
    from yqk.history import History
    # Keep the real cadence for first writes. A 1000 s interval can suppress
    # even the first notification on a just-booted CI runner.
    A = Client("hist", tmp, 1, None, {"long.mkv": 600.0, "other.mkv": 300.0, "clip.mkv": 30.0},
               control=True, plugins="", auto_connect="no")
    await A.start()
    e = await entry_for(A)
    check(e.hello["data"]["snapshot"]["history"] == {"enabled": True, "items": []}, "hello brings the (empty) watch history")
    await e.ask("subscribe", topics=["history", "playback"])

    A.mpv.load_delay = 0.6
    fut = e.start("open", input=A.path("long.mkv"))
    await asyncio.sleep(0.3)
    check(A.bridge.playback_state()["ready"] is False, "while it loads, the first picture is not ready")
    check((await fut)["ok"], "a long video plays")
    A.mpv.load_delay = 0.15
    check(await until(lambda: any(p.get("ready") and p.get("has_video") for p in e.seen("playback.updated")), 3),
          "playback.updated says when the first picture is there")
    A.mpv.user_seek(3.0)  # stay below MIN_WATCHED until the position under test
    await asyncio.sleep(0.2)
    check(A.bridge.playback_state()["ready"], "a seek does not make it wait again")
    check(not e.seen("history.updated"), "no history entry before ten seconds")
    A.mpv.user_seek(120.0)
    check(await until(lambda: e.seen("history.updated"), 4), "after ten seconds it is remembered, and the page is told")
    first = e.seen("history.updated")[-1]["items"]
    check(len(first) == 1 and first[0]["title"] == "long.mkv" and 119 < first[0]["pos"] < 125 and not first[0]["done"],
          "... with its title and position")
    told = len(e.seen("history.updated"))
    A.mpv.user_seek(300.0)
    await asyncio.sleep(0.3)
    A.mpv.user_pause(True)
    check(await until(lambda: abs(A.bridge.history.load()[0]["pos"] - 300) < 1, 3), "pausing saves the position at once")
    check(len(e.seen("history.updated")) == told, "a new position alone does not make the page rebuild its list")
    listed = (await e.ask("history.list"))["data"]
    check(listed["enabled"] and abs(listed["items"][0]["pos"] - 300) < 1, "history.list has the latest position")
    raw = json.dumps(listed, ensure_ascii=False)
    check(A.dir not in raw and json.dumps(A.dir)[1:-1] not in raw and "local_path" not in raw,
          "no path of this computer in it")

    check((await e.ask("open", input=A.path("other.mkv")))["ok"], "another video")
    A.mpv.user_seek(50.0)
    check(await until(lambda: [x["title"] for x in A.bridge.history.page()["items"]] == ["other.mkv", "long.mkv"], 4),
          "the newest one comes first")
    in_list = ids(A)
    hid = A.bridge.history.page()["items"][1]["id"]
    r = await e.ask("history.resume", id=hid)
    check(r["ok"] and r["data"]["status"] == "loaded", "history.resume answers like open")
    check(A.mpv.props["path"] == A.path("long.mkv") and 296 < (A.pos() or 0) < 302, "... and starts just before where it stopped")
    check(ids(A) == in_list, "resuming does not add to the personal list")

    A.mpv.user_seek(598.0)
    check(await until(lambda: A.mpv.props["eof-reached"], 6), "it plays to the end")
    check(await until(lambda: A.bridge.history.page()["items"][0]["done"], 3), "now it counts as seen")
    check(e.seen("history.updated")[-1]["items"][0]["done"], "... and the page is told (no more \"continue\")")
    check((await e.ask("control.toggle_pause"))["ok"], "play at EOF accepted")
    check(await until(lambda: not A.mpv.props["pause"] and not A.mpv.props["eof-reached"]
                      and .1 < (A.pos() or 0) < 3), "keep-open restarts and the clock advances")
    A.mpv.user_seek(599.8)
    check(await until(lambda: A.bridge.m["eof-reached"] and A.bridge.m["pause"], 3), "can finish again")
    r = await e.ask("history.resume", id=hid)
    check(r["ok"] and (A.pos() or 0) < 3, "a seen video starts from the beginning")

    with patch.object(A.bridge.history, "SAVE_EVERY", 0.5):
        check((await e.ask("history.clear"))["data"] == {"enabled": True, "items": []}, "history.clear empties it")
        A.mpv.user_seek(200.0)
        await asyncio.sleep(2.0)
        check(A.bridge.history.load() == [], "the video that keeps playing does not put itself back")

    A.mpv._set("vid", False)
    check((await e.ask("open", input=A.path("clip.mkv")))["ok"], "a 30 s clip")
    state = A.bridge.playback_state()
    check(state["has_video"] is False and state["ready"], "sound only: has_video false, nothing to wait for")
    A.mpv._set("vid", 1)
    A.mpv.user_seek(20.0)
    await asyncio.sleep(1.5)
    check(A.bridge.history.load() == [], "clips under a minute are not remembered")
    for kind, payload in (("history.resume", {"id": "h_nope"}), ("history.remove", {"id": 5}), ("history.resume", {})):
        check(code(await e.ask(kind, **payload)) == "BAD_REQUEST", kind + " with a wrong id is refused")

    # an online video from a site that is not trusted asks first, like open
    h = A.bridge.history
    h.begin({"kind": "url", "uri": "https://example.org/watch/7"}, "示例视频")
    h.track(100.0, 1000.0)
    h.note()
    h.session = None
    web = h.page()["items"][0]
    check(web["title"] == "示例视频" and web["host"] == "example.org", "online videos show their title and site")
    r = await e.ask("history.resume", id=web["id"])
    check(code(r) == "UNTRUSTED_DOMAIN" and r["error"].get("host") == "example.org", "an untrusted site asks for confirmation")
    r = await e.ask("history.resume", id=web["id"], trust_once=True, trust_host="example.org")
    check(r["ok"] and abs((A.pos() or 0) - 98) < 2, "confirmed once, it resumes")

    h.enabled = False
    check((await e.ask("history.list"))["data"] == {"enabled": False, "items": []}, "watch_history = no hides it")
    check(code(await e.ask("history.resume", id=web["id"])) == "BAD_REQUEST", "... and resume is refused")
    h.enabled = True

    check((await e.ask("open", input=A.path("other.mkv")))["ok"], "back to the other video")
    with patch.object(A.bridge.history, "SAVE_EVERY", float("inf")):
        A.mpv.user_seek(200.0)
        await asyncio.sleep(1.5)
        e.close()
        await A.stop()
    saved = [x for x in History(A.bridge.store.dir).load() if x.get("local_path") == A.path("other.mkv")]
    check(saved and abs(saved[0]["pos"] - 200) < 3, "closing the player saves where it was")


async def main():
    tmp = tempfile.mkdtemp(prefix="yqkb")
    await alone(tmp)
    await hidden_names(tmp)
    await short_links(tmp)
    await broken_plugin(tmp)
    await danmaku_plugin(tmp)
    await rooms(tmp)
    await watch_history(tmp)
    print("\nALL %d BRIDGE CHECKS PASSED" % len(PASSED))
    await asyncio.sleep(0.2)
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
