"""Mix trusted offline Test18 builds in isolated encrypted rooms on loopback.

python -B acceptance/test_hall_upgrade.py --previous path/to/v0.11.0 --candidate dist/dual
Only run on local archives built from trusted sources.
"""
import argparse
import asyncio
import importlib
from pathlib import Path
import socket
import sys
import tempfile
from zipfile import ZipFile

from verify import check_zip


def extract(folder, root, version):
    client = folder / "Yiqikan-Win64-UI-Test18.zip"
    server = folder / "Yiqikan-Server-Test18.zip"
    for path in (client, server):
        check_zip(path)
    package = root / version
    package.mkdir()
    with ZipFile(client) as z:
        prefix = client.stem + "/app/portable_config/scripts/yiqikan/yqk/"
        for filename in ("__init__.py", "common.py", "room_transport.py", "netclient.py"):
            (package / filename).write_bytes(z.read(prefix + filename))
    with ZipFile(server) as z:
        (package / "server.pyz").write_bytes(z.read("yiqikan-room.pyz"))
    return importlib.import_module(version + ".netclient"), importlib.import_module(version + ".room_transport")


async def exercise(folder, current, clients):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = await asyncio.create_subprocess_exec(sys.executable, "-I", "-B", "server.pyz", "--port", str(port),
                                                cwd=folder, stdout=asyncio.subprocess.PIPE)
    tasks, peers, events = [], [], [[], [], []]

    async def wait_for(name, indices=(0, 1, 2)):
        async def listen():
            while any(not any(m["t"] == name for m in events[i]) for i in indices):
                await asyncio.sleep(.015)
        await asyncio.wait_for(listen(), 5)

    try:
        assert str(port) in (await asyncio.wait_for(proc.stdout.readline(), 8)).decode()
        code = (folder / "yiqikan-room.key").read_text().strip()
        for i, (net, tr) in enumerate(clients):
            peer = net.NetClient("127.0.0.1", port, "seat%d" % i, "film", "", "peer%d" % i,
                                 events[i].append, lambda *_: None, tls=tr.context(code))
            peers.append(peer)
            tasks.append(asyncio.create_task(peer.run()))
        await wait_for("room")
        assert all(bool(next(m for m in rows if m["t"] == "room").get("hall")) == current for rows in events)
        assert peers[0].send(dict(t="pl_add", items=[dict(kind="file", name="SyncCheck.mkv")], select=True))
        await wait_for("playlist")
        if current:
            assert peers[1].send(dict(t="look", look=dict(kind="cat", hue=28)))
            assert peers[1].send(dict(t="act", a="popcorn", to="seat2"))
            await wait_for("act", (1, 2))
        assert peers[1].send(dict(t="ctl", op="seek", pos=21))
        assert peers[1].send(dict(t="chat", text="开场"))
        await wait_for("chat")
        for i, rows in enumerate(events):
            assert not any(m["t"] == "error" for m in rows)
            assert any(m["t"] == "state" and m["pos"] == 21 for m in rows)
            assert any(m["t"] == "chat" and m["text"] == "开场" for m in rows)
            acts = [m for m in rows if m["t"] == "act"]
            assert len(acts) == int(current and i > 0)
            if acts:
                assert acts[0]["from"] == "seat1" and acts[0]["to"] == "seat2"
        print("PASS", folder.name, "TLS server, 1 previous + 2 new clients, playlist, seek, chat, hall negotiation")
    finally:
        for p in peers:
            p.stop()
        await asyncio.gather(*tasks, return_exceptions=True)
        if proc.returncode is None:
            proc.terminate()
        await proc.wait()


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("previous", "candidate"):
        parser.add_argument("--"+key, type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="yqk-hall-mix-") as tmp:
        sys.path.insert(0, tmp)
        try:
            prev = extract(args.previous, Path(tmp), "previous_client")
            new = extract(args.candidate, Path(tmp), "candidate_client")
            for name, current in (("previous_client", False), ("candidate_client", True)):
                await exercise(Path(tmp) / name, current, [prev, new, new])
        finally:
            sys.path.remove(tmp)


if __name__ == "__main__":
    asyncio.run(main())
