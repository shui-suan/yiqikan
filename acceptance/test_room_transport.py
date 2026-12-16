"""Test04 房间传输。只用临时文件、随机密钥和回环连接。"""
import asyncio
import ssl
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "yiqikan"))
from yiqikan_secure_server import load_code
from yqk import room_transport as tr
from yqk.common import BridgeError
from yqk.netclient import NetClient
from yqk.plugins.room_api import RoomApi, parse_invitation
from yqk.server import Server


class Invitations(unittest.TestCase):
    def test_destinations(self):
        self.assertEqual(tr.endpoint(" tcp://WATCH.example.com:18000 "), "watch.example.com:18000")
        self.assertEqual(tr.endpoint("100.64.0.7:1"), "100.64.0.7:1")
        self.assertEqual(tr.endpoint("[2001:db8::1]:65535"), "[2001:db8::1]:65535")
        self.assertTrue(tr.endpoint("放映.example:8080").startswith("xn--"))
        for bad in ("", "x", "bad address:80", "http://host:90", "a@b:80", "a/path:80",
                    "1.2.3.256:80", "0.0.0.0:93", "[::]:443", "a:0", "a:-3", "a:65536", "a:80/"):
            with self.assertRaises(BridgeError, msg=bad):
                tr.endpoint(bad)

    def test_names_and_keys(self):
        code = tr.new_key()
        for mode in tr.MODES:
            args = (mode, "watch.example.com:18000", code, "周五 影片 🎞️")
            text = tr.invite(*args)
            self.assertEqual(tr.read_invite(text), args)
        for bad in (text[:-1] + "!", text.replace(code, "abc"), text + " abc",
                    text.replace("YQK4-", "YQK3-"), text.replace("server", "bad")):
            with self.assertRaises(BridgeError) as caught:
                tr.read_invite(bad)
            self.assertNotIn(code, str(caught.exception))

    def test_legacy(self):
        self.assertEqual(parse_invitation("192.168.2.1:8888 older")[-1], "test")
        for old in ("watch.example.com:8888 older", "8.8.8.8:8888 older", "127.0.0.1:8888 older"):
            with self.assertRaises(BridgeError):
                parse_invitation(old)

    def test_server_key_persistence(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "instance.key"
            first = load_code(path)
            self.assertEqual(first, load_code(path))
            self.assertNotEqual(first, load_code(path.with_name("another.key")))
            self.assertEqual(len(tr.key_bytes(first)), 32)

    def test_unavailable_has_no_fallback(self):
        with patch.object(ssl, "HAS_PSK", False, create=True):
            with self.assertRaises(BridgeError) as caught:
                tr.context(tr.new_key())
            self.assertEqual(caught.exception.code, "TLS_UNAVAILABLE")


class MappedRoom(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        api = self.api = RoomApi()
        api._in_room = lambda: True
        api._transport = "map"
        api._map_code = tr.new_key()
        api._invitation = ""
        api.local_server = object()
        api.server_label = "127.0.0.1:8999"
        api.room_name = "测试"

    async def test_only_publish_valid_endpoint(self):
        api = self.api
        initial = await api._do_invitation({})
        self.assertEqual(initial["invitation"], "")
        self.assertNotIn(api._map_code, str(initial))
        self.assertEqual(initial["mapping"]["local"], api.server_label)
        ready = await api._do_set_external({"external": "example.org:19000"})
        self.assertNotIn(api.server_label, ready["invitation"])
        with self.assertRaises(BridgeError):
            await api._do_set_external({"external": "https://invalid.test/"})
        self.assertEqual(ready, await api._do_invitation({}))

    async def test_only_host_can_update(self):
        api = self.api
        api.local_server = None
        with self.assertRaises(BridgeError):
            await api._do_set_external({"external": "example.org:19000"})
        self.assertNotIn("mapping", await api._do_invitation({}))
        api.local_server = object()
        api._transport = "lan"
        with self.assertRaises(BridgeError):
            await api._do_set_external({"external": "example.org:19000"})


class Handshake(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Failed TLS handshakes deliberately abort before the server callback.
        asyncio.get_running_loop().set_debug(False)
        self.code = tr.new_key()
        self.server = Server()
        await self.server.start("127.0.0.1", 0, tls=tr.context(self.code, server=True))

    async def asyncTearDown(self):
        await self.server.stop()

    async def test_tls13(self):
        r, w = await asyncio.open_connection("127.0.0.1", self.server.port, ssl=tr.context(self.code))
        try:
            channel = w.get_extra_info("ssl_object")
            self.assertEqual(channel.version(), "TLSv1.3")
            self.assertTrue(channel.session_reused)
            self.assertIn(b"welcome", await asyncio.wait_for(r.readline(), 3))
        finally:
            w.close()
            await w.wait_closed()

    async def test_wrong_key(self):
        status = []
        client = NetClient("127.0.0.1", self.server.port, "客人", "测试", "", "", lambda m: self.fail(),
                           lambda kind, text: status.append(kind), tls=tr.context(tr.new_key()))
        await asyncio.wait_for(client.run(), 4)
        self.assertFalse(client.connected)
        self.assertEqual(status, ["auth_failed"])

    async def test_reset_after_join_remains_retryable(self):
        client = NetClient("127.0.0.1", self.server.port, "客人", "测试", "", "", lambda m: None,
                           lambda kind, text: None, tls=tr.context(self.code))
        client._has_joined = True
        with patch.object(asyncio, "open_connection", new=AsyncMock(side_effect=ConnectionResetError())):
            with self.assertRaises(ConnectionResetError):
                await client._session()

    async def test_plaintext_rejected(self):
        r, w = await asyncio.open_connection("127.0.0.1", self.server.port)
        try:
            w.write(b'{"t":"hello"}\n')
            await w.drain()
            self.assertFalse(await asyncio.wait_for(r.read(1024), 3))
        except ConnectionError:
            pass
        finally:
            w.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
