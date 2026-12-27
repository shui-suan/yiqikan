"""Exercise a ticket on the real decoder and two private desktop sessions.

Defaults to headless mpv. --external uses configured YQK_TEST_VLC,
YQK_TEST_MPC_HC and YQK_TEST_MPC_BE binaries, each in its own session.
"""
import argparse
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
from tempfile import TemporaryDirectory

from test_room_stall import Bridge, Config, FLAGS, MPV, Server, Stream, client, make_clip, submit, until
from test_market_playback import desktop
from test_room_live import Entry, runtime
from yqk.player_adapter import ExternalAdapter
from yqk.remote_players import create_remote
from yqk.replay_format import loads


@asynccontextmanager
async def solo(root, engine, exe):
    proc = adapter = None
    pipe = (r"\\.\pipe\yiqikan-desktop-" + secrets.token_hex(10) if os.name == "nt"
            else str(root / "yiqikan-desktop-replay.sock"))
    if engine == "mpv":
        proc = subprocess.Popen([MPV, "--no-config", "--load-scripts=no", "--no-terminal", "--vo=null",
                                 "--no-audio", "--idle=yes", "--keep-open=yes", "--input-ipc-server=" + pipe],
                                cwd=root, creationflags=FLAGS)
    else:
        adapter = ExternalAdapter(pipe, engine, lambda: create_remote(engine, exe))
    cfg = Config(dict(auto_connect="no", plugins="", filename_privacy="hash"))
    bridge = Bridge(pipe, cfg, data_dir=str(root), script_dir=str(root), control=True, adapter=adapter)
    run = asyncio.create_task(bridge.run())
    clients = []
    try:
        await until(lambda: run.done() or runtime.instances(str(root)), 18)
        if run.done():
            run.result()
        for origin in ("entry:desktop", "entry:desktop", "entry:host"):
            client = Entry(runtime.instances(str(root))[0], origin)
            clients.append(client)
            assert (await client.connect())["ok"]
            assert (await client.ask("subscribe", topics=["playback", "plugins"]))["ok"]
        yield bridge, clients
    finally:
        for c in clients:
            c.close()
        if proc:
            bridge.mpv.send_nowait("quit")
        else:
            adapter.close()
        try:
            await asyncio.wait_for(run, 6)
        finally:
            if adapter:
                await adapter.shutdown()
            elif proc.poll() is None:
                proc.terminate()
                proc.wait(4)


async def ok(page, method, **args):
    r = await page.ask(method, **args)
    assert r["ok"], (method, r.get("error"))
    return r["data"]


def cues(page, kind):
    return [x["cue"] for x in page.seen("replay.cue") if x["cue"]["kind"] == kind]


async def exercise(root, bridge, writer, viewer, browser):
    film = root / "test.mkv"
    await ok(writer, "open", input=str(film))
    await until(lambda: bridge.frame_ready and bridge.m.get("duration"))
    await ok(writer, "control.pause")
    await until(lambda: bridge.m["pause"])
    await asyncio.sleep(.35)
    entry = bridge.entry
    assert (await ok(writer, "hello"))["snapshot"]["player"]["capabilities"]["replay"]
    assert not (await ok(viewer, "replay.get", entry=entry))["loaded"]
    await ok(writer, "bookmark.add", entry=entry, pos=3, highlight=True, note="仅自己知道")
    events = [
        dict(kind="note", at=1, text="留意画面左上角"),
        dict(kind="quiz", at=2, text="下一秒会出现什么？", options=["圆形", "方块"], answer=1, reveal_at=5),
        dict(kind="pause_prompt", at=2.4, text="猜好了再往下看"),
        dict(kind="note", at=2, text="这里是隐藏彩蛋", unlock_at=5.5)]
    result = await ok(writer, "replay.export", entry=entry, mode="create",
                      include_bookmarks=True, events=events)
    ticket = result["text"]
    assert result["count"] == 5 and "仅自己知道" not in ticket and film.name not in ticket
    assert str(root) not in ticket and "高能" in ticket
    (root / "party.yqk-replay.json").write_text(ticket, encoding="utf8")
    assert (await browser.ask("replay.import", text=ticket, entry=entry))["error"]["code"] == "FORBIDDEN"
    # Open with the actual desktop pipe. A just-loaded ticket never appears in hello.
    state = await ok(writer, "replay.import", entry=entry, text=ticket, offset=1.5)
    assert state["loaded"] and not state["quizzes"] and state["offset"] == 1.5
    state = await ok(viewer, "replay.offset", entry=entry, rev=state["rev"], offset=1)
    ident = dict(entry=entry, rev=state["rev"])
    assert not (await viewer.ask("replay.import", entry=entry, text="{}"))["ok"]
    assert (await ok(viewer, "replay.get", entry=entry))["rev"] == state["rev"]
    assert not (await viewer.ask("replay.answer", **ident, id=2, choice=1))["ok"]
    await ok(writer, "control.play")
    await until(lambda: bool(cues(viewer, "note")), 6)
    first = await bridge.mpv.get("time-pos")
    assert 1.95 <= first < 3, first
    await until(lambda: cues(viewer, "pause_prompt"), 4)
    assert not bridge.m["pause"]
    await ok(writer, "control.pause")
    await until(lambda: bridge.m["pause"])
    question, = cues(viewer, "quiz")
    assert question["choice"] is None and "answer" not in question
    assert (await ok(viewer, "replay.get", entry=entry))["quizzes"] == [question]
    await ok(viewer, "replay.answer", **ident, id=question["id"], choice=0)
    await ok(viewer, "replay.react", **ident, text="我猜是圆形")
    interim = await ok(writer, "replay.export", mode="receipt", **ident)
    assert "answer" not in interim["text"] and "隐藏彩蛋" not in interim["text"]
    assert '"answer"' not in viewer.raw and "隐藏彩蛋" not in viewer.raw
    assert len(cues(viewer, "quiz")) == 1
    await ok(writer, "control.play")
    await until(lambda: cues(viewer, "reveal"), 6)
    answer, = cues(viewer, "reveal")
    reveal = await bridge.mpv.get("time-pos")
    assert answer["answer"] == 1 and answer["choice"] == 0 and reveal >= 5.95
    await until(lambda: len(cues(viewer, "note")) == 2)
    assert cues(viewer, "note")[-1]["text"] == "这里是隐藏彩蛋"
    assert len(cues(viewer, "highlight")) == 1
    await ok(writer, "control.pause")
    await until(lambda: bridge.m["pause"])
    receipt = await ok(writer, "replay.export", mode="receipt", **ident)
    assert receipt["count"] == 7 and "我猜是圆形" in receipt["text"]
    assert "仅自己知道" not in receipt["text"] and "test.mkv" not in receipt["text"]
    assert len(loads(receipt["text"])["events"]) == 7
    print(bridge.engine, "first note at", round(first, 3), "reveal at", round(reveal, 3),
          "sealed interim, 7 events in return ticket", flush=True)
    if bridge.engine == "mpv":
        await ok(writer, "control.seek", pos=1)
    else:
        # Simulate dragging in the native companion while paused. No bridge
        # seek or replay.get may be needed to rearm the quiz.
        async with bridge.mpv._lock:
            await bridge.mpv._remote.seek(3.8)
        await until(lambda: len(cues(viewer, "quiz")) == 2)
        assert bridge.m["pause"]
        async with bridge.mpv._lock:
            await bridge.mpv._remote.seek(1)
    await until(lambda: (bridge.pos or 99) < 1.5 or (bridge.engine != "mpv" and
                (bridge.mpv.confirmed_position or 99) < 1.5))
    await asyncio.sleep(.4)
    assert not (await viewer.ask("replay.export", mode="receipt", **ident))["ok"]
    await ok(writer, "control.play")
    expected = 2 if bridge.engine == "mpv" else 3
    await until(lambda: len(cues(viewer, "quiz")) == expected)
    assert len(cues(viewer, "reveal")) == 1
    await ok(writer, "control.pause")
    await until(lambda: bridge.m["pause"])
    await ok(writer, "replay.unload", **ident)
    assert not (await viewer.ask("replay.react", **ident, text="旧回执"))["ok"]
    # Wire expansion exceeds 64 KiB, but the file is still a valid 64 KiB document.
    many = [dict(kind="note", at=20 + i / 10, text="星" * 90) for i in range(200)]
    large = await ok(writer, "replay.export", entry=entry, mode="create", events=many)
    assert 60_000 < len(large["text"].encode()) <= 65536
    state = await ok(writer, "replay.import", entry=entry, text=large["text"])
    assert state["count"] == 200
    await ok(writer, "replay.unload", entry=entry, rev=state["rev"])
    reloaded = await ok(writer, "replay.import", entry=entry, text=receipt["text"], offset=1)
    assert all("answer" not in q for q in reloaded["quizzes"])
    other = root / "next.mkv"
    shutil.copyfile(film, other)
    await ok(writer, "open", input=str(other))
    await until(lambda: bridge.entry != entry and bridge.frame_ready)
    assert not (await ok(viewer, "replay.get", entry=bridge.entry))["loaded"]
    assert not browser.seen("replay.cue") and not browser.seen("replay.updated")
    assert "隐藏彩蛋" not in browser.raw and "我猜是圆形" not in browser.raw
    print("ok  rewind, unload, large IPC, reimport, no stale session or browser leak", flush=True)


async def check_private_cues(host, friend, room, origin):
    owner, peer = host.plugins["sync"], friend.plugins["sync"]
    await owner.on_call("add", {"input": origin + "/film.mkv", "play": True})
    await until(lambda: host.frame_ready and friend.frame_ready and owner._on_current() and peer._on_current())
    await submit(host, "control.play", scope="room")
    await until(lambda: not room.paused and not host.m["pause"] and (friend.pos or 0) > .2)
    async with desktop(host) as viewer, desktop(friend) as other:
        sent, send = [], owner.net.send

        def trace(msg):
            sent.append(json.dumps(msg, ensure_ascii=False))
            return send(msg)

        owner.net.send = trace
        try:
            before = await friend.mpv.get("time-pos")
            position = await host.mpv.get("time-pos")
            rev = room.rev
            events = [dict(at=position + 1, kind="pause_prompt", text="我的私密提示")]
            doc = await ok(viewer, "replay.export", entry=host.entry, mode="create", events=events)
            state = await ok(viewer, "replay.import", entry=host.entry, text=doc["text"])
            await until(lambda: cues(viewer, "pause_prompt"), 4)
            await ok(viewer, "replay.react", entry=host.entry, rev=state["rev"], text="我的私密回执")
            await asyncio.sleep(.55)
            assert room.rev == rev and not room.paused and owner._on_current() and peer._on_current()
            assert await friend.mpv.get("time-pos") > before + .5
            assert not other.seen("replay.cue") and not other.seen("replay.updated")
            assert not (await ok(other, "replay.get", entry=friend.entry))["loaded"]
            assert "我的私密" not in other.raw
            assert not any("我的私密" in s or "replay." in s or '"t": "ctl"' in s for s in sent)
            print("ok  two real mpv clients: local-only prompts and replies, peer continues")
        finally:
            owner.net.send = send


async def check_room(root):
    stream = Stream(make_clip(root))
    stream.resume.set()
    http = await asyncio.start_server(stream.serve, "127.0.0.1", 0)
    origin = "http://127.0.0.1:%d" % http.sockets[0].getsockname()[1]
    server = Server()
    async with http:
        await server.start(host="127.0.0.1", port=0)
        try:
            async with client(root, "host", server.port, control=True) as (host, _), \
                    client(root, "peer", server.port, control=True) as (friend, _):
                await check_private_cues(host, friend, server.rooms["test"], origin)
        finally:
            await server.stop()


async def main(kind, path):
    with TemporaryDirectory(prefix="yqk-ghost-") as temp:
        root = Path(temp).resolve()
        make_clip(root)
        async with solo(root, kind, path) as (bridge, clients):
            await exercise(root, bridge, *clients)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--external", action="store_true")
    args = parser.parse_args()
    if args.external:
        names = ("vlc", "mpc-hc", "mpc-be")
        configured = [(name, os.environ.get("YQK_TEST_" + name.upper().replace("-", "_"))) for name in names]
        if not any(path for _, path in configured):
            parser.error("Set a YQK_TEST_* player path")
        for name, exe in configured:
            if exe:
                asyncio.run(main(name, exe))
    else:
        asyncio.run(main("mpv", MPV))
        with TemporaryDirectory(prefix="yqk-ghost-room-") as tmp:
            asyncio.run(check_room(Path(tmp).resolve()))
