"""Offline discovery policy, local handle lifetime and bridge access checks."""
import asyncio
from pathlib import Path
import secrets
import sys
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase, main
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import lan_rooms as lan, room_transport as tr
from yqk.bridge import Bridge
from yqk.common import APP_VERSION, BridgeError, MAX_LINE, decode, encode
from yqk.plugins.room_api import RoomApi


ADDR = "192.168.41.2"
ROW = dict(address=ADDR, port=45678, room="周末影厅 🌜", owner="放映员", version=APP_VERSION)


class Policy(TestCase):
    def test_interface_scope(self):
        for ip in (ADDR, "10.0.0.2", "172.31.1.1", "100.64.0.2", "25.0.1.1", "26.0.1.1"):
            self.assertTrue(lan.allowed(ip))
        for ip in ("127.0.0.1", "localhost", "example.org", "192.168.01.01", "::1", "::ffff:" + ADDR,
                   "0.0.0.0", "240.0.0.3", "255.255.255.255", "169.254.1.1", "198.18.0.1", "8.8.8.8",
                   "100.128.0.1", "172.32.0.1", None, True, 42):
            self.assertFalse(lan.allowed(ip))
            with self.assertRaises(BridgeError):
                lan.announcement(ip, 123, "R", "A")

    def test_advertisement_schema(self):
        packet = lan.announcement(ADDR, ROW["port"], ROW["room"], ROW["owner"])
        self.assertEqual(lan.parse(packet, ADDR), ROW)
        self.assertIsNone(lan.parse(packet, "192.168.41.3"))
        for invalid in (b"a" * 769, b"{}", b"\xff", b"[", b"null", b"0", b"[" * 666):
            self.assertIsNone(lan.parse(invalid, ADDR))
        ad = decode(packet)
        for fields in (dict(port=True), dict(port=1.1), dict(port=65536), dict(port=0),
                       dict(owner=""), dict(room="a\nb"), dict(owner="长" * 33),
                       dict(room="../unsafe"), dict(owner="\u202e"), dict(version=["x"]),
                       dict(t="yiqikan.nearby.2"), dict(key="private"), dict(invitation="x"),
                       dict(address="example.net"), dict(owner="YQK4-lan xxxx"), dict(room="<svg>")):
            self.assertIsNone(lan.parse(encode({**ad, **fields}), ADDR))
        for value in ("<script>", "file://private", "https://example.org", "YQK4-lan invite"):
            with self.assertRaises(BridgeError):
                lan.announcement(ADDR, 45678, "电影", value)

    def test_key_shape_lifetime_and_no_bad_key_echo(self):
        session = tr.NearbyKey()
        self.assertEqual(session.key, b"")
        first = session.issue()
        self.assertEqual(len(session.key), 16)
        self.assertEqual(first, session.issue())
        self.assertEqual(len(first), 22)
        session.revoke()
        self.assertEqual(session.key, b"")
        self.assertNotEqual(first, session.issue())
        for code in (False, [], None, "123456", "x" * 22, "♂" * 22, first[:-1], tr.new_key(), " " * 55):
            with self.assertRaises(BridgeError) as bad:
                tr.nearby_client(code)
            self.assertEqual(bad.exception.code, "BAD_KEY")
            self.assertNotIn(str(code), str(bad.exception))

    def test_no_psk_no_fallback(self):
        code = secrets.token_urlsafe(16)
        with patch.object(tr.ssl, "HAS_PSK", False, create=True):
            with self.assertRaises(BridgeError) as caught:
                tr.nearby_client(code)
            self.assertEqual(caught.exception.code, "TLS_UNAVAILABLE")


class API(IsolatedAsyncioTestCase):
    def setUp(self):
        p = self.api = RoomApi()
        p._lan = lan.Nearby()
        p._desktop = True
        p.net = p.local_server = None
        p.owner = p.my_name = ROW["owner"]
        p._room_session = "current"
        p._in_room = lambda: p.net is not None
        p._changed = Mock()
        p._enter = AsyncMock()
        self.networks = self.enterContext(patch("yqk.plugins.room_api.networks", return_value=[
            {"address": ADDR, "kind": "lan"}]))
        self.overlay = self.enterContext(patch.object(lan, "vpn_addresses", return_value=set()))
        self.addCleanup(p._lan.stop)

    async def test_lan_does_not_fall_back_to_overlay(self):
        p = self.api
        private_vpn = "10.4.1.2"
        self.assertTrue(lan._overlay(131, "test"))
        self.assertTrue(lan._overlay(6, "wireGuard adapter"))
        self.assertFalse(lan._overlay(6, "Ethernet"))
        self.overlay.return_value = {private_vpn}
        self.networks.return_value = [{"kind": "lan", "address": private_vpn},
                                      {"kind": "vpn", "address": "100.64.0.1"},
                                      {"kind": "lan", "address": "fd00::1"}]
        with patch("yqk.server.Server") as factory, patch.object(tr, "context"), \
                patch.object(lan, "Beacon") as beacon:
            service = factory.return_value
            service.port = ROW["port"]
            service.start = AsyncMock()
            for selected in (None, "", private_vpn, "100.64.0.1"):
                with self.assertRaises(BridgeError) as error:
                    await p.on_call("room.create", dict(address=selected, discoverable=True))
                self.assertEqual(error.exception.code, "NO_NETWORK")
            service.start.assert_not_awaited()
            beacon.assert_not_called()

            # Legacy opt-out still accepts its original VPN fallback.
            await p.on_call("room.create", {})
            self.assertEqual(service.start.await_args.kwargs["host"], private_vpn)
            beacon.assert_not_called()
            p.local_server = None
            self.networks.return_value.append({"kind": "lan", "address": ADDR})
            await p.on_call("room.create", {"discoverable": True})
            self.assertEqual(service.start.await_args.kwargs["host"], ADDR)
            self.assertEqual(beacon.call_args.args[0], ADDR)
            p.local_server = None
            p._lan.stop()
            await p.on_call("room.create", dict(mode="vpn", address="100.64.0.1", discoverable=True))
            self.assertEqual(beacon.call_args.args[0], "100.64.0.1")

    async def test_explicit_opt_in_only(self):
        p = self.api
        for args in ({"mode": "server"}, {"mode": "map"}, {"address": "fd00::1"},
                     {"discoverable": 1, "address": ADDR}, {"discoverable": "true", "address": ADDR}):
            with self.assertRaises(BridgeError):
                await p.on_call("room.host", {"discoverable": True, **args})
        with patch("yqk.server.Server") as factory, patch.object(tr, "context") as tls, \
                patch.object(lan, "Beacon") as beacon:
            service = factory.return_value
            service.port = ROW["port"]
            service.start = AsyncMock()
            await p.on_call("room.create", dict(address=ADDR))
            self.assertFalse(beacon.called)
            self.assertIsNone(tls.call_args_list[0].kwargs["nearby"])
            p.local_server = None
            await p.on_call("room.host", dict(mode="vpn", address=ADDR, discoverable=True))
            self.assertTrue(beacon.called)
            self.assertEqual(p._lan.pairing.key, b"")
            self.assertIsNotNone(tls.call_args_list[2].kwargs["nearby"])
            p.net = object()
            self.assertFalse(p._lan.pairing.key)
            with self.assertRaises(BridgeError):
                await p.on_call("room.lan_code", {"room_session": "stale"})
            self.assertFalse(p._lan.pairing.key)
            result = await p.on_call("room.lan_code", {"room_session": "current"})
            self.assertEqual(len(result["code"]), 22)
            p.my_name = "visitor"
            with self.assertRaises(BridgeError):
                await p.on_call("lan_code", {"room_session": "current"})
            hold = p._lan.pairing
            p._lan.stop()
            self.assertEqual(hold.key, b"")
            beacon.return_value.close.assert_called_once()

    async def test_discover_cancellable_and_bounded(self):
        nearby = self.api._lan
        args = lambda: [{"address": ADDR}]
        task = nearby.discover(args)
        with self.assertRaises(BridgeError) as busy:
            nearby.discover(args)
        self.assertEqual(busy.exception.code, "BUSY")
        nearby.stop()
        self.assertEqual((await task).code, "CANCELLED")
        self.assertEqual((await nearby.discover(lambda: [])).code, "NO_NETWORK")
        with patch.object(lan, "_listen", new=AsyncMock(side_effect=OSError())):
            self.assertEqual((await nearby.discover(args)).code, "LAN_UNAVAILABLE")
        with patch.object(lan, "_listen", new=AsyncMock(return_value=[ROW] * lan._MAX_ROOMS)):
            rooms = await nearby.discover(args)
            self.assertLess(len(encode(rooms)), MAX_LINE)
            self.assertEqual(len(rooms["rooms"]), lan._MAX_ROOMS)

    async def test_local_handles_expire_and_do_not_select_other_destinations(self):
        p = self.api
        with patch("yqk.plugins.room_api.networks", return_value=[{"address": ADDR}]), \
                patch.object(lan, "_listen", new=AsyncMock(return_value=[ROW])):
            first = (await (await p.on_call("room.discover", {})))["rooms"][0]["id"]
            second = (await (await p.on_call("room.discover", {})))["rooms"][0]["id"]
        with self.assertRaises(BridgeError):
            await p.on_call("room.lan_join", {"id": first})
        for injected in ("host", "address", "port", "room", "invite", "password", "url"):
            with self.assertRaises(BridgeError):
                await p.on_call("room.lan_join", {"id": second, injected: "x"})
        with patch.object(tr, "nearby_client", return_value="tls"):
            await p.on_call("room.lan_join", dict(id=second, name="Guest", code="mock"))
            p._enter.assert_awaited_once_with(ADDR + ":45678", "", "Guest", ROW["room"], "lan", None, "tls")
        p._lan.until = 0
        with self.assertRaises(BridgeError) as expired:
            await p.on_call("room.lan_join", {"id": second})
        self.assertEqual(expired.exception.code, "STALE_DISCOVERY")

    async def test_extensions_excluded_even_without_prefix(self):
        base = SimpleNamespace(mpv=SimpleNamespace(path="yiqikan-desktop-x"))
        for method in ("discover", "lan_code", "lan_join", "host", "create"):
            for action in (method, "room." + method):
                args = {"discoverable": True} if method in ("host", "create") else {}
                with self.assertRaises(BridgeError) as exc:
                    await Bridge.command(base, "plugin.call", dict(plugin_id="sync", action=action, args=args),
                                         "entry:browser-ext")
                self.assertEqual("FORBIDDEN", exc.exception.code)


if __name__ == "__main__":
    main(verbosity=2)
