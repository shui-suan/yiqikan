"""Validate the local-only playback presets and their failure boundaries."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/yiqikan"))
from yqk.common import BridgeError
from yqk.market import schema
from yqk.market.playback import LABEL, SESSION, PlaybackPresets, audio_graph, subtitle_style
from yqk.market.service import Market
from yqk.market.state import active
from yqk.mpvipc import MpvError

INDEX = (ROOT / "market/index.v3.json").read_bytes()
CATALOG = schema.parse_index(INDEX)
QUIET = CATALOG["yiqikan.quiet"]["1.0.0"]
LARGE = CATALOG["yiqikan.large-text"]["1.0.0"]


class PresetManifest(unittest.TestCase):
    def test_exact_numbers_and_permissions(self):
        for item, apply in ((QUIET, audio_graph), (LARGE, subtitle_style)):
            defaults, kind = item["defaults"], item["kind"]
            self.assertEqual(schema.slot(kind), kind)
            self.assertEqual(schema.placement(kind)["section"], "appearance")
            for k, (low, high) in schema.LIMITS[kind].items():
                for v in (low, high):
                    apply(dict(defaults, **{k: v}))
                for bad in (True, None, {}, [], "0:movie=invalid", float("nan"), float("inf"),
                            low - 1, high + 1):
                    with self.subTest(key=k, value=bad), self.assertRaises(BridgeError):
                        apply(dict(defaults, **{k: bad}))
                with self.assertRaises(BridgeError):
                    apply({a: b for a, b in defaults.items() if a != k})
            for change in ({"defaults": dict(defaults, graph="volume=7")},
                           {"script": "run.py"}, {"permissions": []}, {"permissions": ["mpv.command"]},
                           {"permissions": ["subtitle.style" if kind == "audio" else "audio.filter"]}):
                with self.assertRaises(BridgeError):
                    schema.manifest(dict(item, **change))
        with self.assertRaises(BridgeError):
            subtitle_style(dict(LARGE["defaults"], size=24.5))
        self.assertEqual(subtitle_style(dict(LARGE["defaults"], background=1))["sub-back-color"], "#FF000000")

    def test_old_catalog_and_state_readers_do_not_lose_data(self):
        old = {k: v for k, v in schema.PERMISSIONS.items() if k not in ("audio", "subtitle")}
        with patch.object(schema, "PERMISSIONS", old):
            public = schema.parse_index(INDEX, skip_unknown=True)
        self.assertEqual(set(CATALOG) - set(public), {"yiqikan." + name for name in
                                                     ("quiet", "dialogue", "cinema", "captions", "large-text")})
        with tempfile.TemporaryDirectory() as root:
            market = Market(root)

            def cmd(action, **kw):
                return market.dispatch(action, kw)[0]

            for key in ("quiet", "captions", "dialogue", "large-text"):
                pid = "yiqikan." + key
                info = cmd("detail", id=pid)
                with self.assertRaises(BridgeError):
                    cmd("install", id=pid, version="1.0.0", grants=[], sha256=info["sha256"])
                cmd("install", id=pid, version="1.0.0", grants=info["manifest"]["permissions"],
                    sha256=info["sha256"])
            self.assertEqual(set(active(market.local.load()[0])), {"audio", "subtitle"})
            self.assertFalse(cmd("detail", id=QUIET["id"])["enabled"])
            self.assertFalse(cmd("detail", id="yiqikan.captions")["enabled"])
            cmd("permissions", id=LARGE["id"], grants=[])
            self.assertEqual(set(cmd("list")["slots"]), {"audio"})
            path = market.local.path
            original = path.read_bytes()
            self.assertEqual(market.local.load()[0]["schema"], 7)
            with patch("yqk.market.state.LATEST_FORMAT", 6):
                self.assertEqual(cmd("list")["issue"], "NEWER_FORMAT")
                with self.assertRaises(BridgeError):
                    cmd("repair", confirm=True)
                self.assertEqual(original, path.read_bytes())
            for key in ("quiet", "captions", "dialogue", "large-text"):
                cmd("uninstall", id="yiqikan." + key)
            self.assertEqual(market.local.load()[0]["schema"], 1)


class PresetSafety(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.style = {"sub-font-size": 37, "sub-outline-size": 1, "sub-pos": 99,
                      "sub-back-color": "#66000000", "sub-border-style": "outline-and-shadow"}
        self.props = {**self.style, "playlist-playing-pos": 0, "playlist/0/id": 9,
                      "sid": 1, "secondary-sid": False, "current-tracks/sub/codec": "subrip", "af": []}
        self.broken = set()
        self.writes = []
        self.mpv = Mock(command=AsyncMock(side_effect=self.command),
                        observe=AsyncMock(), get=AsyncMock(side_effect=self.props.get))
        self.bridge = Mock(entry=9, loading=None, _overlays={}, mpv=self.mpv)
        self.p = PlaybackPresets(self.bridge)

    async def command(self, op, name, *args, **kwargs):
        if op == "get_property":
            return self.props[name]
        self.assertEqual(op, "set_property")
        if name == SESSION:
            self.props[name] = args[0]
            return
        self.assertTrue(name.startswith("file-local-options/"))
        key = name.split("/", 1)[1]
        self.assertIn(key, self.style)
        self.writes.append(key)
        if key in self.broken:
            raise MpvError("not available")
        self.props[key] = args[0]

    async def test_unavailable_option_restores_every_successful_write(self):
        self.broken.add("sub-border-style")
        self.p.update(None, LARGE["defaults"])
        await self.p._flush()
        self.assertTrue(self.writes)
        self.assertEqual({k: self.props[k] for k in self.style}, self.style)
        self.bridge.toast.assert_called_once()
        self.broken.clear()
        self.p.media_changed()
        await self.p._flush()
        self.assertEqual(self.props["sub-font-size"], 54)
        self.props["sub-pos"] = 81
        self.p.update(None, None)
        await self.p._flush()
        self.assertEqual({k: self.props[k] for k in self.style}, dict(self.style, **{"sub-pos": 81}))

    async def test_no_effect_on_overlays_unknown_tracks_or_a_new_file(self):
        self.p.update(None, LARGE["defaults"])
        self.bridge._overlays["danmaku/danmaku"] = Mock(track=1)
        await self.p._flush()
        self.bridge._overlays.clear()
        for codec in ("ass", "ssa", "hdmv_pgs_subtitle", "unknown", None):
            self.props["current-tracks/sub/codec"] = codec
            self.p.media_changed(tracks_only=True)
            await self.p._flush()
        self.props.update({"current-tracks/sub/codec": "subrip", "secondary-sid": 2})
        self.p.media_changed(tracks_only=True)
        await self.p._flush()
        self.props.update({"playlist/0/id": 10, "secondary-sid": False})
        self.p.media_changed()
        await self.p._flush()
        self.assertFalse(self.writes)

    async def test_no_foreign_filter_replaced_or_removed(self):
        self.props["af"] = [{"label": LABEL, "name": "lavfi", "params": {"graph": "volume=0.75"}}]
        self.p.update(QUIET["defaults"], LARGE["defaults"])
        await self.p._flush()
        self.assertTrue(all(c.args[0] != "af" for c in self.mpv.command.await_args_list))
        self.bridge.toast.assert_called_once()
        self.assertEqual(self.props["sub-font-size"], 54)
        self.assertEqual(self.props["af"][0]["params"]["graph"], "volume=0.75")

    async def test_untrusted_restore_values_and_same_named_filters_are_ignored(self):
        graph = audio_graph(QUIET["defaults"])
        self.props["af"] = [{"label": LABEL, "name": "lavfi", "params": {"graph": graph}}]
        self.props[SESSION] = dict(entry=9, applied=subtitle_style(LARGE["defaults"]),
                                   original=dict(self.style, **{"sub-pos": "not a number"}))
        self.p.update(QUIET["defaults"], None)
        await self.p._flush()
        self.p.update(None, None)
        await self.p._flush()
        self.assertFalse(self.writes)
        self.assertIsNone(self.p.graph)
        self.assertFalse(any(c.args[0] == "af" for c in self.mpv.command.await_args_list))
        self.assertEqual(len(self.props["af"]), 1)

    async def test_queued_enable_then_revocation_cannot_apply_old_values(self):
        self.p.update(QUIET["defaults"], LARGE["defaults"])
        self.p.update(None, None)
        self.bridge.post.assert_called_once()
        await self.bridge.post.call_args.args[0]()
        self.assertTrue(all(c.args[0] == "get_property" for c in self.mpv.command.await_args_list))
        self.assertFalse(self.writes)

    async def test_revocation_while_waiting_for_property_reads(self):
        async def command(op, name, *args, **kwargs):
            if op == "get_property":
                if name == "af":
                    self.p.update(None, LARGE["defaults"])
                if name == "playlist/0/id":
                    self.p.update(None, None)
            return await self.command(op, name, *args, **kwargs)

        self.mpv.command.side_effect = command
        self.p.update(QUIET["defaults"], LARGE["defaults"])
        await self.p._flush()
        await self.p._flush()
        self.assertFalse(self.writes)
        self.assertFalse(any(c.args[0] == "af" for c in self.mpv.command.await_args_list))
        self.bridge.toast.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
