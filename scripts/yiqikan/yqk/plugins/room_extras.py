"""Optional desktop-only room projections. Never accept a path from a peer."""
import asyncio

from ..common import BridgeError, as_int, as_pos, now


class RoomExtras:
    @property
    def _journal(self):
        return getattr(getattr(self, "bridge", None), "journal", None)

    def _room_features(self, snapshot):
        self._forget_timer()
        self._episode_link = self._episode_offer = None
        self._series_tokens = {}
        self._offer_epoch = object()
        self._offer_scan = None
        desktop = getattr(self, "_desktop", False)
        self._episode_capable = desktop and snapshot.get("episode_match") is True
        self._presence_capable = desktop and snapshot.get("presence") is True
        self._pulse_capable = desktop and snapshot.get("pulse") is True
        self._last_beat = None

    def _member_activity(self, mm):
        if not self._presence_capable:
            return {}
        activity = mm.get("activity")
        if activity not in ("ready", "paused", "missing", "loading", "buffering", "rewinding"):
            return {}
        if activity == "rewinding":
            lag = as_int(mm.get("lag_s"))
            if lag is None or not -86400 <= lag <= 86400 or self._room_live():
                return {}
            return dict(activity=activity, lag_s=lag)
        return dict(activity=activity)

    async def _do_pulse(self, args):
        self._check_session(args)
        if not self._pulse_capable:
            raise BridgeError("UNSUPPORTED", "房间服务器还不支持心跳")
        kind, strength = args.get("kind"), as_int(args.get("strength", 1))
        if (args.keys() - {"kind", "strength", "room_session"}
                or kind not in ("tap", "hold") or strength not in (1, 2, 3)):
            raise BridgeError("BAD_REQUEST", "心跳类型或强度无效")
        if self.private or self.waiting or self._chase or self._missing_now():
            raise BridgeError("NOT_FOLLOWING", "回到房间一起看的时候再发")
        t = now()
        if self._last_beat is not None and t - self._last_beat < .3:
            return {"sent": False}
        self._tell(dict(t="pulse", kind=kind, strength=strength, item=self.current))
        self._last_beat = t
        return {"sent": True}

    def _receive_pulse(self, msg):
        by, kind, strength = msg.get("by"), msg.get("kind"), as_int(msg.get("strength"))
        if (not self._pulse_capable or not isinstance(by, str) or by not in self.members
                or kind not in ("tap", "hold") or strength not in (1, 2, 3)
                or type(msg.get("resonance")) is not bool or "item" not in msg
                or msg["item"] != self.current or type(msg["item"]) is not type(self.current)):
            return
        event = dict(by=by, kind=kind, strength=strength, resonance=msg["resonance"],
                     room_session=self._room_session)
        pos = as_pos(msg.get("pos"))
        if pos is not None and self.current is not None and not self._room_live():
            event["pos"] = pos
        if event["resonance"]:
            peers = msg.get("peers")
            if (not isinstance(peers, list) or len(peers) != 2 or by not in peers
                    or peers[0] == peers[1] or not all(isinstance(n, str) and n in self.members for n in peers)):
                return
            event["peers"] = peers[:]
            streak = as_int(msg.get("streak"))
            if streak and 0 < streak <= 1000000:
                event["streak"] = streak
            if self._on_current() and self._journal:
                self._journal.resonance(self, event)
        self.ctx.emit_plugin_event("room.pulse", event)

    def _forget_timer(self):
        if getattr(self, "_offer_timer", None):
            self._offer_timer.cancel()
        self._offer_timer = None

    def _drop_offer(self):
        self._forget_timer()
        self._offer_epoch = object()
        self._episode_offer = self._offer_scan = None
        if self._episode_link:
            self._episode_link.invalidate()

    @staticmethod
    def _episode_key(item):
        return tuple((item or {}).get(k) for k in ("id", "kind", "name", "size", "series_id", "episode", "by"))

    def _suggest_episode(self, item):
        link = self._episode_link
        if (not link or not self._desktop or not self._missing_now() or self.waiting
                or len(self._file_checks) >= 2 or self._pending_substitute is not None):
            return
        self._drop_offer()
        session, epoch = self._room_session, self._offer_epoch
        loop = asyncio.get_running_loop()
        job = loop.run_in_executor(None, link.suggest, session, dict(item))
        self._file_checks.add(job)
        self._offer_scan = job
        key = self._episode_key(item)

        def expire():
            # A stalled removable disk must not hold up the bridge or block a manual choice.
            if self._offer_epoch is epoch and self._offer_scan is job:
                self._drop_offer()
        timer = loop.call_later(4, expire)

        async def retire():
            if self._offer_epoch is epoch and self._episode_offer:
                self._drop_offer()
                self._changed()

        async def publish(offer):
            if (self._offer_epoch is epoch and self._episode_link is link and self._in_room()
                    and self._missing_now() and not self.waiting and self._room_session == session
                    and self._episode_key(self._current_item()) == key and self._pending_substitute is None):
                from ..episode_match import OFFER_SECONDS
                self._episode_offer = offer
                self._offer_timer = loop.call_later(OFFER_SECONDS, self.bridge.post, retire)
                self._changed()

        def ready(done):
            timer.cancel()
            self._file_checks.discard(done)
            if self._offer_scan is done:
                self._offer_scan = None
            if not done.cancelled() and not done.exception() and done.result():
                self.bridge.post(publish, done.result())
        job.add_done_callback(ready)

    async def _do_episode_candidate(self, args):
        self._missing_key(args)
        if args.keys() != {"room_session", "room_item_id"}:
            raise BridgeError("BAD_REQUEST", "只需要房间与影片编号")
        offer = self._episode_offer
        if not offer:
            return {"candidate": None, "pending": self._offer_scan is not None}
        result = dict(episode=offer.episode, token=offer.token)
        if self.bridge._local_names:
            result["local_title"] = offer.title
        return {"candidate": result, "pending": False}

    async def _do_match_episode(self, args):
        self._missing_key(args)
        if (args.keys() != {"room_session", "room_item_id", "token"}
                or not self._episode_offer or self._episode_offer.token != args["token"]):
            raise BridgeError("STALE_MEDIA", "续配候选已失效，请重新选择")
        return await self._bind_local(args, self._episode_link)
