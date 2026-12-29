"""Local ticket lifecycle. Only observed playback and revealed room projections enter it."""
import logging
import secrets
import time
from collections import OrderedDict

from .common import BridgeError, as_pos, now
from .diary import Diary
from .media import is_url
from .private_library import relay
from .queue_store import local_filename
from .reunion import Reunion
from .spire_map import _public_label

log = logging.getLogger("yiqikan.diary")
MIN_WATCH = 30


class WatchJournal:
    def __init__(self, bridge):
        self.b = bridge
        self.store = Diary(bridge.store.dir, lock_timeout=.04)
        self.reunion = Reunion(self)
        self.recent = OrderedDict()
        self.current = None
        self.last = None
        self.warned = False

    def _notify(self):
        self.b.emit_entry("diary.updated", {"revision": self.store.revision})

    def request(self, kind, payload):
        revision = self.store.revision
        value = self.store.request(kind, payload, local_names=self.b._local_names)
        if not self.store.enabled:
            self.reunion.clear()
            self.current = self.last = None
            self.recent.clear()
        if kind in ("diary.prefs", "diary.delete") and self.store.revision != revision:
            self._notify()
        return value

    def _save(self, row):
        if not self.store.enabled or not row:
            return
        if not row.get("ended_at"):
            row["ended_at"] = int(time.time())
        try:
            if self.store.archive(row):
                self._notify()
                self.warned = False
        except (BridgeError, OSError, ValueError):
            # A broken/locked optional archive must never prevent playback or reconnect.
            if not self.warned:
                self.warned = True
                log.warning("local ticket could not be saved")

    def leave(self):
        self.reunion.clear()
        self.recent.clear()
        if self.current and "_room_key" in self.current:
            retain = self.entry == self.b.entry and not self.b.m.get("eof-reached")
            self.finish(end=True)
            if retain:
                self._start()

    def reconnect(self, sync, previous):
        """Rebind only the verified, still-playing item on a transport reconnect."""
        row = self.current
        if not row or self.entry != self.b.entry or not sync._on_current():
            return
        if row.get("_room_key") != (previous, sync.current) or row.get("room") != sync.room_name:
            return
        self.recent.clear()
        row["_room_key"] = (sync._room_session, sync.current)
        self._join(sync)
        for kind in ("afterglow", "chain", "coop"):
            self.social(sync, kind, getattr(sync, "_" + kind, None))

    def _join(self, sync):
        if (not self.current or self.entry != self.b.entry or not sync or not sync._on_current()
                or not sync._room_session or type(sync.current) is not int):
            return
        key = sync._room_session, sync.current
        if self.current.get("_room_key", key) != key:
            self.leave()
            if not self.current:
                return
        self.current["_room_key"] = key
        if self.recent.get(key) is not self.current:
            self.recent[key] = self.current
            self.recent.move_to_end(key)
            while len(self.recent) > 12:
                self.recent.popitem(last=False)
        self.current["room"] = sync.room_name
        old = self.current.get("peers", [])
        self.current["peers"] = list(dict.fromkeys(
            [*old, *(n for n in sync.members if n != sync.my_name)]))[:49]

    def begin(self):
        self.finish(end=True)
        self._start()
        self._join(self.b.plugins.get("sync"))

    def _start(self):
        b = self.b
        path = b.m.get("path")
        if not self.store.enabled or not path or b.entry is None:
            return
        if relay(path):
            kind, title = "library", "私有片库"
        elif b.is_substitute():
            kind, title = "file", "本机替代片源"
        elif is_url(path):
            kind = "live" if b.live_window.live else "url"
            title = self._online_title()
        else:
            kind = "file"
            title = (local_filename(path) if b._local_names else None) or "本机影片"
        self.current = dict(id="d_" + secrets.token_hex(12), kind=kind, title=title,
                            duration_s=0, film_s=as_pos(b.m.get("duration")), moments=[])
        self.entry = b.entry
        self.last = (now(), as_pos(b.pos))

    def _online_title(self):
        # Accept metadata only on public pages. No resolved CDN titles or signed URLs.
        b = self.b
        title = b.m.get("media-title")
        source = b._share_source
        url = source[2] if source and source[0] == b.entry else b.m.get("path")
        if isinstance(url, str) and isinstance(title, str) and title not in url:
            clean = _public_label(dict(kind="url", uri=url, title=title))
            if clean:
                return clean
        return "直播" if b.live_window.live else "在线视频"

    def tick(self):
        b, row = self.b, self.current
        if not row or self.entry != b.entry or not self.store.enabled:
            return
        self._join(b.plugins.get("sync"))
        if row is not self.current:
            return
        t, pos = now(), as_pos(b.pos)
        previous, previous_pos = self.last
        self.last = (t, pos)
        if b.live_window.live:
            row["kind"] = "live"
        if not row.get("film_s"):
            row["film_s"] = as_pos(b.m.get("duration"))
        if (b.m.get("pause") or b.m.get("paused-for-cache") or b.m.get("eof-reached")
                or b.loading or not b.frame_ready or not 0 < t - previous <= 3):
            return
        # Count wall time, never credit a seek, a frozen audio clock or time asleep.
        if pos is not None and previous_pos is not None and 0 < pos - previous_pos <= (t - previous) * 8 + .25:
            row["duration_s"] += t - previous

    def finish(self, *, ended=False, end=False):
        row = self.current
        if not row:
            return
        if end:
            self.current = self.last = None
        if (row["duration_s"] >= MIN_WATCH or row.get("ended_at")
                or ended and (self.b.frame_ready or row["duration_s"] > 0)):
            if row["kind"] in ("url", "live") and self.b.entry == self.entry:
                title = self._online_title()
                if title not in ("直播", "在线视频"):
                    row["title"] = title
            if not row.get("ended_at") or not row.get("_finished"):
                row["ended_at"] = int(time.time())
                row["_finished"] = True
            self._save(row)

    def resonance(self, sync, event):
        self._join(sync)
        row = self.recent.get((sync._room_session, sync.current))
        if row and row is self.current and len(row["moments"]) < 60:
            row["moments"].append(dict(kind="resonance", pos=event.get("pos", 0), peers=event["peers"]))
            self._save(row)

    def social(self, sync, kind, state):
        if not self.store.enabled or not sync._room_session or not state:
            return
        self._join(sync)
        ident = state.get("item") if kind == "afterglow" else sync.current
        row = self.recent.get((sync._room_session, ident))
        if not row:
            return  # never create tickets for a spectator, stale socket or unplayed title
        if kind == "afterglow":
            if state.get("phase") != "revealed" or not state.get("eligible") or not state.get("cards"):
                return
            row["afterglow"] = state["cards"]
        else:
            if not state.get("path"):
                return
            # Ignore re-sent votes, camera signals and already recorded selections.
            signature = (state["round"], len(state["path"]))
            if row.get("_" + kind) == signature:
                return
            row["_" + kind] = signature
            items = {it["id"]: it for it in sync.items if type(it.get("id")) is int and it["id"] > 0}

            def title(i):
                return _public_label(items.get(i, {})) or "影片已隐藏"

            if kind == "chain":
                row["relay"] = [dict(by=x["by"], title=title(x["id"])) for x in state["path"]]
            elif kind == "coop":
                row["metro"] = dict(
                    rode=[title(x["selected"]) if x["kind"] != "rest" else "中场小憩" for x in state["path"]],
                    missed=[title(i) for x in state["path"] for i in x.get("skipped", [])])
            else:
                return
        self._save(row)
