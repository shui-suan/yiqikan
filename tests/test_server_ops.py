"""Standalone server limits, aggregate-only health, and shutdown (loopback TLS)."""
import asyncio
from contextlib import redirect_stdout, suppress
import io
import json
from pathlib import Path
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"
sys.path.insert(0, str(ROOT))
import yiqikan_secure_server as ops
from yqk.common import APP_VERSION, PROTO_VERSION, decode, encode
from yqk.room_transport import context, new_key


class AdmissionTests(unittest.TestCase):
    def test_limits_are_per_instance(self):
        first = ops.SecureServer(host_grace=4, max_rooms=1)
        second = ops.SecureServer()
        self.assertEqual((first.owner_grace, first.max_rooms), (4, 1))
        self.assertEqual((second.owner_grace, second.max_rooms), (18, 200))
        self.assertEqual(ops.Server().owner_grace, 0)
        for key, values in (("max_rooms", [0, True, 2.5, ops.Admission.TOTAL + 1]),
                            ("host_grace", [-1, 61, 0.1, False])):
            for value in values:
                with self.assertRaises(ValueError):
                    ops.SecureServer(**{key: value})

    def test_nat_and_ipv6(self):
        gate = ops.Admission()
        with patch.object(ops, "now", return_value=1) as clock, patch("yqk.common.now", return_value=1):
            slots = [gate.take("192.0.2.1") for _ in range(64)]
            self.assertNotIn(None, slots)
            self.assertIsNone(gate.take("::ffff:192.0.2.1"))
            for slot in slots:
                gate.release(slot)
            self.assertIsNone(gate.take("192.0.2.1"), "close does not refund a start")
            clock.return_value = 1.125
            self.assertIsNotNone(gate.take("192.0.2.1"))
            self.assertIsNone(gate.take("192.0.2.1"))
            self.assertEqual(gate.source("2001:db8::1"), gate.source("2001:db8::ffff"))
            self.assertNotEqual(gate.source("2001:db8::1"), gate.source("2001:db8:1::1"))

    def test_saturation_never_evicts_active_users(self):
        gate = ops.Admission()
        gate.TOTAL, gate.MAX_SOURCES = 2, 3
        first, second = gate.take("192.0.2.1"), gate.take("192.0.2.2")
        self.assertIsNone(gate.take("192.0.2.3"))
        gate.release(second)
        gate.release(gate.take("192.0.2.3"))
        self.assertIsNone(gate.take("192.0.2.4"))
        self.assertEqual(gate.current, 1)
        self.assertEqual(gate.refused, 2)
        gate.expire(ops.now() + 9)
        self.assertFalse(gate.cooldown)
        self.assertIsNotNone(gate.take("192.0.2.4"))
        gate.release(first)

    def test_runtime_probe_never_touches_files(self):
        with tempfile.TemporaryDirectory() as temp:
            command = [sys.executable, "-B", "-X", "utf8", str(ROOT / "yiqikan_secure_server.py"),
                       "--host", "127.0.0.1", "--key-file", "private-file.key", "--check"]
            probe = subprocess.run(command, cwd=temp, capture_output=True, timeout=10)
            self.assertEqual(probe.stderr, b"")
            self.assertEqual(list(Path(temp).iterdir()), [])
            available = getattr(ssl, "HAS_PSK", False) and ssl.HAS_TLSv1_3
            self.assertEqual(probe.returncode, 0 if available else 1)
            self.assertEqual(json.loads(probe.stdout),
                             {"status": "ready" if available else "unavailable", "version": APP_VERSION})
            path = Path(temp) / "private-file.key"
            path.write_bytes(b"invalid private key")
            again = subprocess.run(command, cwd=temp, capture_output=True, timeout=10)
            self.assertEqual(again.stdout, probe.stdout)
            self.assertEqual(path.read_bytes(), b"invalid private key")

    def test_startup_error_never_prints_key_path(self):
        with tempfile.TemporaryDirectory() as temp:
            code = "secret.key"
            (Path(temp) / code).write_bytes(b"private data")
            result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ROOT / "yiqikan_secure_server.py"),
                                     "--host", "127.0.0.1", "--key-file", code], cwd=temp, capture_output=True,
                                    timeout=10)
            self.assertNotEqual(result.returncode, 0)
            for value in (b"private data", b"secret.key", b"127.0.0.1", b"Traceback"):
                self.assertNotIn(value, result.stdout + result.stderr)


class PreflightTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.key = Path(tmp.name).resolve() / "sensitive.key"
        self.base = [sys.executable, "-B", "-X", "utf8", str(ROOT / "yiqikan_secure_server.py"),
                     "--key-file", self.key.name]
        self.command = [*self.base, "--preflight"]

    def probe(self, *fields, exitcode):
        result = subprocess.run([*self.command, *fields], cwd=self.key.parent, capture_output=True, timeout=10)
        self.assertEqual(result.stderr, b"")
        self.assertEqual(result.returncode, exitcode)
        self.assertEqual(len(result.stdout.splitlines()), 1)
        return json.loads(result.stdout)

    @unittest.skipUnless(getattr(ssl, "HAS_PSK", False) and ssl.HAS_TLSv1_3, "TLS-PSK required")
    def test_new_valid_busy_and_immediate_release(self):
        with socket.create_server(("127.0.0.1", 0)) as listener:
            port = listener.getsockname()[1]
            status = self.probe("--port", str(port), exitcode=1)
            self.assertIn(status["bind"], ("denied", "in_use"))
            self.assertEqual(list(self.key.parent.iterdir()), [])
        status = self.probe("--port", str(port), exitcode=0)
        self.assertEqual(status, dict(status="ready", version=APP_VERSION, python313=True,
                                      tls13_psk=True, key_file="new", bind="ready", health_interval=True))
        for seconds, rooms in ((0, 1), (60, 512), (61, 1), (18, 0)):
            valid = seconds <= 60 and rooms >= 1
            result = self.probe("--port", str(port), "--json", "--host-grace", str(seconds),
                                "--max-rooms", str(rooms), exitcode=0 if valid else 1)
            self.assertEqual(result, {**status, "status": "ready" if valid else "unavailable",
                                      "host_grace": seconds if seconds <= 60 else None,
                                      "max_rooms": rooms or None})
        self.assertEqual(list(self.key.parent.iterdir()), [])
        original = (new_key() + "\r\n").encode("ascii")
        self.key.write_bytes(original)
        self.assertEqual(self.probe("--port", str(port), exitcode=0), {**status, "key_file": "valid"})
        self.assertEqual(self.key.read_bytes(), original)
        with socket.create_server(("127.0.0.1", port)):
            pass

    def test_invalid_config_and_private_arguments(self):
        original = b"invalid private key"
        self.key.write_bytes(original)
        status = self.probe("--host", "private.host.invalid", "--health-interval", "3601", exitcode=1)
        self.assertEqual(status, dict(status="unavailable", version=APP_VERSION,
                                      python313=sys.version_info >= (3, 13), tls13_psk=ops.probe_tls(),
                                      key_file="invalid", bind="invalid", health_interval=False))
        self.assertEqual(self.key.read_bytes(), original)
        for fields in (("--port", "private-value"), ("--check",), ("--secret-arg",)):
            self.assertEqual(self.probe(*fields, exitcode=2), dict(status="invalid_arguments", version=APP_VERSION))

    def test_preflight_json_limits_and_redaction(self):
        # Force a known bind failure without using any network resource.
        self.command.extend(["--json", "--host", "private.host.invalid"])
        status = self.probe(exitcode=1)
        self.assertEqual(status, dict(status="unavailable", version=APP_VERSION,
                                      python313=sys.version_info >= (3, 13), tls13_psk=ops.probe_tls(),
                                      key_file="new", bind="invalid", health_interval=True,
                                      host_grace=18, max_rooms=200))
        for seconds, rooms in ((0, 1), (60, 512), (-1, 0), (61, 513), (4, -1), (99, 50)):
            result = self.probe("--host-grace", str(seconds), "--max-rooms", str(rooms), exitcode=1)
            self.assertEqual(result, {**status,
                                      "host_grace": seconds if 0 <= seconds <= 60 else None,
                                      "max_rooms": rooms if 1 <= rooms <= 512 else None})
        for fields in (("--host-grace", "private-value"), ("--max-rooms", "1.25"), ("--unknown",)):
            self.assertEqual(self.probe(*fields, exitcode=2), dict(status="invalid_arguments", version=APP_VERSION))
        self.assertFalse(self.key.exists())

    def test_startup_refuses_invalid_options_before_creating_key(self):
        for fields in (("--json",), ("--host-grace", "-1"), ("--host-grace", "61"),
                       ("--max-rooms", "0"), ("--max-rooms", "513")):
            result = subprocess.run([*self.base, *fields],
                                    cwd=self.key.parent, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(list(self.key.parent.iterdir()))
            self.assertNotIn(self.key.name.encode(), result.stdout + result.stderr)

    def test_python_without_ssl_still_returns_json(self):
        bootstrap = ("import runpy,sys;sys.modules['ssl']=None;sys.path.insert(0,sys.argv[1]);"
                     "runpy.run_module('yiqikan_secure_server',run_name='__main__')")
        self.command = [sys.executable, "-B", "-X", "utf8", "-c", bootstrap, str(ROOT), "--preflight"]
        self.assertEqual(self.probe(exitcode=1), dict(status="unavailable", version=APP_VERSION,
                                                     python313=sys.version_info >= (3, 13), tls13_psk=False))

    def test_no_resolution_or_connection(self):
        with patch.object(socket, "getaddrinfo", side_effect=AssertionError("DNS")), \
                patch.object(socket, "create_connection", side_effect=AssertionError("outbound")), \
                patch.object(socket, "create_server") as listen:
            self.assertEqual(ops.probe_bind("[::1]", 8999), "ready")
            listen.assert_called_once_with(("::1", 8999), family=socket.AF_INET6, backlog=1)
            listen.reset_mock()
            for address, port in (("example.invalid", 8999), ("", 8999), ("127.0.0.1", 0),
                                  ("127.0.0.1", 65536), ("[127.0.0.1]", 8999), ("ff02::1", 8999)):
                self.assertEqual(ops.probe_bind(address, port), "invalid")
            listen.assert_not_called()
            with patch.object(ops.ssl, "HAS_PSK", False, create=True):
                self.assertFalse(ops.probe_tls())

    @unittest.skipIf(sys.version_info < (3, 13), "Standalone server requires Python 3.13")
    def test_key_limits_and_non_files(self):
        self.assertEqual(ops.probe_key(self.key.parent), "unavailable")
        self.assertEqual(ops.probe_key(self.key / "nested"), "unavailable")
        self.key.write_bytes(new_key().encode("ascii") + b" " * 257)
        self.assertEqual(ops.probe_key(self.key), "invalid")
        self.key.write_bytes(b"\xff")
        self.assertEqual(ops.probe_key(self.key), "invalid")
        if sys.platform == "win32":
            self.assertEqual(ops.probe_key(Path(r"\\host.invalid\private\key")), "unavailable")
            self.assertEqual(ops.probe_key(self.key.with_name("NUL")), "unavailable")
        else:
            link = self.key.with_name("link")
            link.symlink_to(self.key)
            self.assertEqual(ops.probe_key(link), "unavailable")


async def until(predicate):
    async def wait():
        while not predicate():
            await asyncio.sleep(.01)
    await asyncio.wait_for(wait(), 4)


async def receive(reader, kind):
    async def read():
        while line := await reader.readline():
            msg = decode(line)
            if msg["t"] == kind:
                return msg
        raise AssertionError("room connection closed before " + kind)
    return await asyncio.wait_for(read(), 5)


async def close(writer):
    writer.close()
    with suppress(OSError, asyncio.TimeoutError):
        await asyncio.wait_for(writer.wait_closed(), 2)


async def join(port, code, i):
    # No optional capabilities, like a client built before the hall extension.
    r, w = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port, ssl=context(code)), 5)
    try:
        await receive(r, "welcome")
        w.write(encode(dict(t="hello", v=PROTO_VERSION, name=f"private user {i}", room="private room")))
        await receive(r, "room")
        return r, w
    except BaseException:
        await close(w)
        raise


@unittest.skipUnless(getattr(ssl, "HAS_PSK", False) and ssl.HAS_TLSv1_3, "TLS-PSK required")
class StandaloneTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        asyncio.get_running_loop().set_debug(False)
        self.code = new_key()
        self.server = ops.SecureServer()
        await self.server.start("127.0.0.1", 0, context(self.code, server=True))
        self.port = self.server.port

    async def asyncTearDown(self):
        await self.server.stop()

    async def test_tls_capacity_race_and_room_clocks(self):
        server = ops.SecureServer(host_grace=0, max_rooms=6)
        await server.start("127.0.0.1", 0, context(self.code, server=True))
        self.addAsyncCleanup(server.stop)
        tls = context(self.code)

        async def enter(i, room):
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection("127.0.0.1", server.port, ssl=tls), 5)
            self.addAsyncCleanup(close, writer)
            self.assertNotIn("owner_grace", await receive(reader, "welcome"))
            writer.write(encode(dict(t="hello", v=PROTO_VERSION, name=str(i), room=room)))
            result = decode(await asyncio.wait_for(reader.readline(), 5))
            if result["t"] == "error":
                self.assertEqual(result["code"], "too_many_rooms")
                return None
            self.assertEqual(result["t"], "joined")
            await receive(reader, "room")
            return room, reader, writer

        results = await asyncio.gather(*(enter(i, f"test-{i}") for i in range(24)))
        accepted = [item for item in results if item]
        self.assertEqual(len(accepted), 6)
        self.assertEqual(server.health()["active_rooms"], 6)

        async def pair(i, room, host, writer):
            _, peer, _ = await enter(i + 24, room)
            writer.write(encode(dict(t="pl_add", select=True, items=[dict(kind="file", name=f"{i}.mkv")])))
            update = await receive(peer, "playlist")
            self.assertEqual(update["items"][0]["name"], f"{i}.mkv")
            # Ignore clock messages emitted before the peer joined.
            await receive(host, "playlist")
            left, right = await asyncio.gather(receive(host, "sync"), receive(peer, "sync"))
            self.assertEqual(left, right)

        await asyncio.gather(*(pair(i, *item) for i, item in enumerate(accepted)))
        self.assertEqual(server.health()["joined"], 12)
        self.assertEqual(server.health()["errors"], 0)
        await close(accepted[0][2])
        self.assertIsNone(await enter(60, "new"))
        self.assertEqual(server.health()["active_rooms"], 6)

    async def test_pre_tls_limits_and_recovery(self):
        server = self.server
        server.gate.PER_SOURCE = 2
        first, second = await asyncio.gather(*[asyncio.open_connection("127.0.0.1", self.port) for _ in range(2)])
        self.addAsyncCleanup(close, first[1])
        self.addAsyncCleanup(close, second[1])
        await until(lambda: server.health()["handshakes"] == 2)
        r, w = await asyncio.open_connection("127.0.0.1", self.port)
        self.addAsyncCleanup(close, w)
        with suppress(ConnectionError):
            self.assertEqual(await asyncio.wait_for(r.read(1), 2), b"")
        self.assertEqual(server.health()["limited"], 1)
        self.assertEqual(server.health()["handshakes"], 2)
        await close(first[1])
        await until(lambda: server.gate.current == 1)
        _, writer = await join(self.port, self.code, 1)
        self.addAsyncCleanup(close, writer)
        self.assertEqual(server.health()["joined"], 1)
        self.assertEqual(server.health()["handshake_failures"], 1)
        self.assertEqual(server.health()["errors"], 0)

    async def test_busy_room_and_incomplete_handshake_stop(self):
        server = self.server
        peers = await asyncio.gather(*(join(self.port, self.code, i) for i in range(12)))
        for _, writer in peers:
            self.addAsyncCleanup(close, writer)
        r, w = peers[0]
        w.write(encode(dict(t="chat", text="private chat message")))
        w.write(encode(dict(t="pl_add", items=[dict(kind="file", name="private.mkv")], queue_only=True)))
        await receive(r, "chat")
        await receive(r, "playlist")
        _, raw = await asyncio.open_connection("127.0.0.1", self.port)
        self.addAsyncCleanup(close, raw)
        await until(lambda: len(server.handshakes) == 1)
        data = server.health()
        self.assertIs(type(data.pop("uptime_s")), int)
        self.assertEqual(data, dict(status="running", version=APP_VERSION, connections=13, handshakes=1,
                                    joined=12, active_rooms=1, limited=0, handshake_failures=0, errors=0))
        self.assertNotIn(self.code, json.dumps(data))
        stop = asyncio.create_task(server.stop())
        notices = await asyncio.gather(*(receive(reader, "bye") for reader, _ in peers))
        self.assertTrue(all(msg.get("text") == "服务器关闭了房间" for msg in notices))
        await asyncio.wait_for(stop, 4)
        self.assertEqual(server.health()["connections"], 0)
        self.assertEqual(server.health()["handshakes"], 0)
        self.assertEqual(server.health()["errors"], 0)
        self.assertFalse(server.clients)
        self.assertFalse(server.unclaimed)

    async def test_ctrl_c_hook_notifies_before_exit_and_restores_handler(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()) as out:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            path = Path(folder) / "private.key"
            previous = signal.getsignal(signal.SIGINT)
            options = ops.argparse.Namespace(host="127.0.0.1", port=port, key_file=path, health_interval=1)
            task = asyncio.create_task(ops.run(options))
            try:
                await until(lambda: str(port) in out.getvalue())
                code = path.read_text("ascii").strip()
                reader, writer = await join(port, code, 0)
                self.addAsyncCleanup(close, writer)
                await until(lambda: "uptime_s" in out.getvalue())
                status = json.loads(out.getvalue().splitlines()[-1])
                self.assertEqual(status["status"], "running")
                for secret in (code, "127.0.0.1", "private", str(path)):
                    self.assertNotIn(secret, out.getvalue())
                handler = signal.getsignal(signal.SIGINT)
                self.assertIsNot(handler, previous)
                handler(signal.SIGINT, None)  # Do not send an actual signal to the test runner.
                await receive(reader, "bye")
                await asyncio.wait_for(task, 4)
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
            self.assertIs(signal.getsignal(signal.SIGINT), previous)


if __name__ == "__main__":
    unittest.main(verbosity=2)
