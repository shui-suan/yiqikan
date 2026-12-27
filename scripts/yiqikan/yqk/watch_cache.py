"""Commit a personal cached watch-page open only after a real video frame.

mpv may accept an all_formats EDL, then report an empty EOF when the first
signed URL has expired. Keep the original open (including its deadline) alive
until playback-restart, so this cannot commit a queue entry or skip an episode.
"""
from .common import now
from .mpvipc import MpvError


class WatchAttempt:
    @staticmethod
    def eligible(bridge, target):
        return ("yiqikan-desktop-" in str(getattr(bridge.mpv, "path", ""))
                and target.startswith(("https://www.bilibili.com/video/",
                                       "https://www.bilibili.com/bangumi/play/ep")))

    def __init__(self, options):
        self.options = options
        self.wait_until = None
        self.failed_entry = None

    async def consume(self, b, event):
        ld, name = b.loading, event.get("event")
        if self.failed_entry is not None:
            if name == "start-file":
                ld.pop("watch", None)
                return False
            return (b.entry == self.failed_entry and
                    (name in ("playback-restart", "file-loaded")
                     or name == "property-change" and event.get("name") == "eof-reached"))
        if ld["entry"] is None or ld["entry"] != b.entry:
            return False
        if name == "file-loaded":
            if await b.mpv.get("user-data/yiqikan-cache-hit") != b.entry:
                ld.pop("watch", None)
                return False
            self.wait_until = now() + 4
            return True
        if not self.wait_until:
            return False
        if name == "playback-restart":
            if await b.mpv.get("video-params/w") and not await b.mpv.get("eof-reached"):
                ld.pop("watch", None)
                await b._on_mpv({"event": "file-loaded"})
                return False
            return await self.retry(b)
        if name == "property-change" and event.get("name") == "eof-reached" and event.get("data"):
            return await self.retry(b)
        return False

    async def retry(self, b):
        ld = b.loading
        self.wait_until = None
        if (not ld or ld.get("watch") is not self or ld["entry"] != b.entry
                or self.failed_entry is not None):
            return False
        if (b._owned() or b._short_open or b.pending_trust or now() + 1 >= ld["deadline"]
                or not b.trusted(ld["target"]) or not await b._native_entry_matches(b.entry, ld["target"])):
            # Do not cancel a newer short-link job while releasing this waiter.
            await b._load_failed("LOAD_FAILED", "未能重新打开：%s")
            return True
        self.failed_entry = b.entry
        ld["replaced"] = (*ld["replaced"], b.entry)
        extra = (-1, ",".join(self.options)) if self.options else ()
        try:
            result = await b.mpv.command("loadfile", ld["target"], "replace", *extra)
            ld["entry"] = result.get("playlist_entry_id") if isinstance(result, dict) else None
            await b.mpv.set("pause", bool(ld.get("pause_on_load")))
        except MpvError:
            await b._load_failed("LOAD_FAILED", "重新解析失败：%s")
        return True
