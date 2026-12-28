"""Mixed protocol regression against the actual isolated Test18 standalone ZIP."""
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/yiqikan"))
from yqk.common import APP_VERSION, PROTO_VERSION, decode, encode
from yqk.netclient import NetClient
from yqk.room_transport import context


async def until(pred):
    async def poll():
        while not pred():
            await asyncio.sleep(.01)
    await asyncio.wait_for(poll(), 5)


@asynccontextmanager
async def daemon(folder, build):
    with ZipFile(build / "Yiqikan-Server-Test18.zip") as z:
        z.extract("yiqikan-room.pyz", folder)
    cmd = [sys.executable, "-I", "-S", "-B", "-X", "utf8", "yiqikan-room.pyz"]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    probe = await asyncio.to_thread(subprocess.run, [*cmd, "--preflight", "--port", str(port)],
                                    cwd=folder, capture_output=True, timeout=8)
    assert probe.returncode == 0 and not probe.stderr
    expected = dict(status="ready", version=APP_VERSION, python313=True, tls13_psk=True,
                    key_file="new", bind="ready", health_interval=True)
    assert json.loads(probe.stdout) == expected
    cmd.extend(["--port", str(port), "--host-grace", "7", "--max-rooms", "1"])
    probe = await asyncio.to_thread(subprocess.run, [*cmd, "--preflight", "--json"],
                                    cwd=folder, capture_output=True, timeout=8)
    assert probe.returncode == 0 and not probe.stderr
    assert json.loads(probe.stdout) == {**expected, "host_grace": 7, "max_rooms": 1}
    assert not (folder / "yiqikan-room.key").exists()
    print("PASS secure ZIP: legacy and JSON preflight, temporary bind, no key created")
    proc = await asyncio.create_subprocess_exec(
        *cmd, "--health-interval", "1", cwd=folder, stdout=asyncio.subprocess.PIPE)
    try:
        first = await asyncio.wait_for(proc.stdout.readline(), 8)
        assert str(port).encode() in first
        await asyncio.wait_for(proc.stdout.readline(), 3)
        yield port, (folder / "yiqikan-room.key").read_text("ascii").strip(), proc.stdout
    finally:
        if proc.returncode is None:
            proc.terminate()
        await asyncio.wait_for(proc.wait(), 8)


@asynccontextmanager
async def connect(port, code, name, supports, *, reviews=False, relay=False):
    messages = []
    c = NetClient("127.0.0.1", port, name, "私密测试房", "", "device-" + name,
                  messages.append, lambda *args: None, tls=context(code))
    c.ballot = supports
    c.afterglow, c.chain = reviews, relay
    job = asyncio.create_task(c.run())
    try:
        await until(lambda: any(m["t"] == "room" for m in messages))
        yield c, messages
    finally:
        c.stop()
        await asyncio.wait_for(job, 5)


def last(messages, kind):
    return next((m for m in reversed(messages) if m["t"] == kind), {})


async def verify(folder, build):
    async with daemon(folder, build) as (port, code, output), AsyncExitStack() as stack:
        host, a = await stack.enter_async_context(connect(port, code, "房主", True, reviews=True, relay=True))
        reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port, ssl=context(code)), 5)
        try:
            assert decode(await asyncio.wait_for(reader.readline(), 5))["owner_grace"] == 7
            writer.write(encode(dict(t="hello", v=PROTO_VERSION, room="full", name="blocked")))
            assert decode(await asyncio.wait_for(reader.readline(), 5))["code"] == "too_many_rooms"
        finally:
            writer.close()
            await asyncio.wait_for(writer.wait_closed(), 5)
        print("PASS secure ZIP: negotiated 7 s grace, second room refused at configured limit 1")
        guest, b = await stack.enter_async_context(connect(port, code, "投稿人", True, reviews=True))
        old, legacy = await stack.enter_async_context(connect(port, code, "旁观", False))
        assert host.send(dict(t="pl_add", select=True, items=[
            dict(kind="file", name="current.mkv"), dict(kind="file", name="later.mkv")]))
        await until(lambda: last(legacy, "playlist").get("current"))
        before = last(legacy, "playlist")
        idle = last(a, "room")["ballot"]
        assert host.send(dict(t="ballot", op="start", round=idle["round"]))
        await until(lambda: last(b, "ballot"))
        turn = last(b, "ballot")["ballot"]["round"]
        url = "https://www.bilibili.com/video/BV1qW4y1a7fU/?p=3"
        assert guest.send(dict(t="ballot", op="submit", round=turn, url=url, title="候选影片"))
        await until(lambda: last(a, "ballot").get("ballot", {}).get("items"))
        state = last(a, "ballot")["ballot"]
        assert state["submitted"] is None and state["items"][0]["by"] is None
        assert "投稿人" not in json.dumps(state, ensure_ascii=False)
        assert old.send(dict(t="chat", text="测试消息"))
        await until(lambda: last(a, "chat").get("text") == "测试消息")
        assert url not in json.dumps(legacy)
        assert host.send(dict(t="ballot", op="pick", round=turn, id=1))
        await until(lambda: last(a, "ballot")["ballot"]["picked"] == 1)
        assert host.send(dict(t="ballot", op="reveal", round=turn))
        await until(lambda: len(last(legacy, "playlist").get("items", [])) == 3)
        after = last(legacy, "playlist")
        assert after["current"] == before["current"]
        assert after["items"][::2] == before["items"] and after["items"][1]["uri"] == url
        assert all(m["t"] != "ballot" and "ballot" not in m for m in legacy)
        await until(lambda: last(b, "ballot")["ballot"]["phase"] == "revealed")
        assert last(b, "ballot")["ballot"]["items"][0]["by"] == guest.name
        for _ in range(4):
            stat = json.loads(await asyncio.wait_for(output.readline(), 3))
            assert stat["status"] == "running" and stat["version"] == APP_VERSION
            assert set(stat) == {"status", "version", "uptime_s", "connections", "handshakes",
                                 "joined", "active_rooms", "limited", "handshake_failures", "errors"}
            assert all(type(v) is int and v >= 0 for k, v in stat.items() if k not in ("status", "version"))
            if stat["joined"] == 3:
                assert stat["active_rooms"] == 1 and stat["errors"] == 0
                break
        else:
            raise AssertionError("no live health sample with all three clients")
        print("PASS secure ZIP: anonymous pick, legacy chat and next slot, aggregate health")

        # Test the actual bytes received, including the snapshot sent after a
        # late join. A client may understand reviews without supporting relay.
        note = "片尾的彩蛋"
        assert host.send(dict(t="afterglow", op="start", item=before["current"],
                              round=last(a, "room")["afterglow"]["round"]))
        await until(lambda: last(b, "afterglow"))
        turn = last(b, "afterglow")["afterglow"]["round"]
        assert guest.send(dict(t="afterglow", op="submit", round=turn, text=note, mood="wow"))
        await until(lambda: last(a, "afterglow")["afterglow"]["count"] == 1)
        assert note not in str(a) and not last(a, "afterglow")["afterglow"]["cards"]
        async with connect(port, code, "迟到", False, reviews=True) as (_, late):
            assert not last(late, "room")["afterglow"]["eligible"]
            assert host.send(dict(t="afterglow", op="submit", round=turn, text="还想再看", mood="love"))
            await until(lambda: last(late, "afterglow").get("afterglow", {}).get("phase") == "revealed")
            await until(lambda: last(a, "afterglow")["afterglow"]["phase"] == "revealed")
            assert note in str(last(a, "afterglow")) and note not in str(late)
            assert last(a, "afterglow")["afterglow"]["total"] == 2
        assert host.send(dict(t="chain", op="start", round=last(a, "room")["chain"]["round"]))
        await until(lambda: last(a, "chain"))
        picked = after["items"][-1]["id"]
        assert host.send(dict(t="chain", op="pick", round=last(a, "chain")["chain"]["round"], id=picked))
        for messages in (legacy, b):
            await until(lambda: last(messages, "playlist")["items"][1]["id"] == picked)
            assert last(messages, "playlist")["current"] == before["current"]
            assert all(m["t"] != "chain" and "chain" not in m for m in messages)
        assert all(m["t"] != "afterglow" and "afterglow" not in m for m in legacy)
        print("PASS secure ZIP: separate capabilities, no pre-reveal text or late access, legacy playlist")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-server-zip-") as tmp:
        asyncio.run(verify(Path(tmp), Path(os.environ.get("YQK_RELEASES", ROOT / "dist"))))
