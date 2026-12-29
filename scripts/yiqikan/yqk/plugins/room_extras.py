"""Optional desktop-only room projections. Never accept a path from a peer."""
import asyncio

from .. import party, room_interactions, spoiler
from ..common import BridgeError, RateLimit, as_int, as_number, as_pos, now
from ..mpvipc import sample_position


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
        self._shield_capable = self._presence_capable and snapshot.get("shield") is True
        self._pulse_capable = desktop and snapshot.get("pulse") is True
        self._last_beat = None
        self._spoilers = spoiler.Inbox() if desktop and snapshot.get("spoiler") is True else None
        self._party = desktop and snapshot.get("party") is True
        self._launch_capable = desktop and snapshot.get("countdown") is True
        self._countdown = None
        self._rest = self._bingo = None
        self._rest_until = 0
        self._interactions = desktop and snapshot.get("interactions") is True
        self._auto_wait = room_interactions.read_wait(snapshot.get("auto_wait")) if self._interactions else None
        self._last_dub = self._drawing = None
        self._laser_rate = RateLimit(20, 6)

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
        if self._shield_capable and mm.get("shield") is True and activity in ("ready", "paused", "buffering"):
            return dict(activity=activity, shield=True)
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

    def _interaction_args(self, args):
        self._check_session(args)
        if not self._interactions:
            raise BridgeError("UNSUPPORTED", "请先更新房间服务器")
        item = str(self.current) if self.current is not None else None
        if "room_item_id" not in args or args["room_item_id"] != item:
            raise BridgeError("STALE_ITEM", "房间已换片，请重新操作")
        return {k: v for k, v in args.items() if k not in ("room_item_id", "room_session")}

    async def _do_countdown(self, args):
        self._check_session(args)
        self._require_control()
        if not self._launch_capable:
            raise BridgeError("UNSUPPORTED", "请先更新房间服务器")
        if self.current is None or args.get("room_item_id") != str(self.current):
            raise BridgeError("STALE_ITEM", "请确认当前影片")
        data = {k: v for k, v in args.items() if k not in ("room_session", "room_item_id")}
        if not party.valid_command("countdown", data):
            raise BridgeError("BAD_REQUEST", "请检查开演倒数选项")
        if data["op"] == "start":
            pos = as_pos(self.bridge.pos)
            if (not self._on_current() or self.waiting or self._missing_now() or self._room_live()
                    or not self.rs["paused"] or self.rs.get("ended") or self._rest or self._countdown
                    or (self._auto_wait or {}).get("waiting") or self._between_files or self.after_load
                    or not self.bridge.frame_ready or not self.m.get("pause") or self.m.get("paused-for-cache")
                    or self.bridge.seek_stalled or self.m.get("eof-reached") or pos is None):
                raise BridgeError("NOT_READY", "请在影片就绪并暂停后倒数开演")
            # The last periodic report may predate a manual pause. Send one
            # current, privacy-filtered report before the start request.
            self._report(pos)
        elif not self._countdown or data["id"] != self._countdown["id"]:
            raise BridgeError("STALE_ITEM", "本次倒数已结束")
        self._tell(dict(data, t="countdown", item=self.current, rev=self.rs["rev"]))
        return {"sent": True}

    def _countdown_view(self):
        if self._countdown and self._in_room():
            left = max(0, min(3000, round((self._launch_until - now()) * 1000)))
            if left:
                return dict(self._countdown, total_ms=3000, remaining_ms=left)

    def _receive_countdown(self, msg):
        if (not self._launch_capable or self.current is None or as_int(msg.get("item")) != self.current
                or as_int(msg.get("rev")) != self.rs["rev"] or not party.valid_countdown(msg)):
            return
        if not msg["remaining_ms"]:
            if self._countdown and self._countdown["id"] == msg["id"]:
                self._countdown = None
            return
        if not self.rs["paused"] or self.rs.get("ended") or self._room_live() or msg["by"] not in self.members:
            return
        left = msg["remaining_ms"] / 1000
        clock = as_number(self.net.server_now())
        if clock is not None:
            left = min(left, msg["until"] - clock)
        if left <= 0:
            return
        self._launch_rev = self.rs["rev"]
        self._launch_until = now() + left
        self._countdown = dict(id=msg["id"], by=msg["by"])

    async def _do_intermission(self, args):
        return self._send_party("intermission", args)

    async def _do_bingo(self, args):
        return self._send_party("bingo", args)

    def _send_party(self, kind, args):
        self._check_session(args)
        if not self._party:
            raise BridgeError("UNSUPPORTED", "请先更新房间服务器")
        if self.current is None or args.get("room_item_id") != str(self.current):
            raise BridgeError("STALE_ITEM", "请确认当前影片")
        data = {k: v for k, v in args.items() if k not in ("room_item_id", "room_session")}
        if not party.valid_command(kind, data):
            raise BridgeError("BAD_REQUEST", "请检查中场休息选项或九个不同的短句（每格 1–16 字）")
        self._tell(dict(data, t=kind, item=self.current, rev=self.rs["rev"]))
        return {"sent": True}

    def _rest_view(self):
        if self._rest and self._in_room():
            return dict(self._rest, remaining_ms=max(0, round((self._rest_until - now()) * 1000)))

    def _receive_party(self, msg):
        if (not self._party or self.current is None or as_int(msg.get("item")) != self.current
                or msg.keys() != {"t", "item", "intermission", "bingo", "bell"}):
            return
        rest, game, old = msg["intermission"], msg["bingo"], self._rest
        if ((rest is not None and not party.valid_rest(rest))
                or (game is not None and not party.valid_game(game))):
            return
        self._rest, self._bingo = rest, game
        if rest:
            self._rest_until = now() + rest["remaining_ms"] / 1000
        elif old and msg["bell"] == old["id"]:
            self.ctx.emit_plugin_event("room.bell", dict(
                room_session=self._room_session, room_item_id=str(self.current), id=old["id"], by=old["by"]))

    async def _do_spoiler(self, args):
        self._check_session(args)
        box = self._spoilers
        if box is None:
            raise BridgeError("UNSUPPORTED", "房间服务器不支持防剧透胶囊")
        if not self.current or args.get("room_item_id") != str(self.current):
            raise BridgeError("STALE_ITEM", "请确认当前房间的影片")
        if self._room_live():
            raise BridgeError("LIVE_CONTROL", "防剧透胶囊仅在点播时可用")
        data = {k: v for k, v in args.items() if k not in ("room_item_id", "room_session", "op")}
        op = args.get("op")
        if op == "list" and not data:
            return {"items": [row.copy() for row in box.rows.values()]}
        if op == "open" and data.keys() == {"id"}:
            return box.open(self, data["id"])
        text = data.pop("text", None)
        if op != "send" or not spoiler.safe(text):
            raise BridgeError("BAD_REQUEST", "请发 1–120 字单行纯文本，不含链接、标记或私密信息")
        if (not self._on_current() or self.waiting or self._missing_now()
                or self._between_files or self.after_load or self.bridge.loading):
            raise BridgeError("NOT_FOLLOWING", "回到房间一起看时才能埋胶囊")
        clock = None
        if "after" in data:
            pos = as_pos(await sample_position(self.mpv))
            self._check_session(args)
            if box is not self._spoilers or not self._on_current() or args["room_item_id"] != str(self.current):
                raise BridgeError("STALE_ITEM", "影片已变更，请重新设置拆封时间")
            if pos is not None:
                clock = self._to_room(pos)
        at = spoiler.deadline(data, clock)
        if len(box.sealed) >= spoiler.MAX_PENDING:
            raise BridgeError("SPOILER_LIMIT", "本片已有 30 条待拆胶囊，等拆开一些再发")
        if not box.rate.allow(now()):
            raise BridgeError("RATE_LIMIT", "发得太快了，稍等一下")
        self._tell(dict(t="spoiler", item=self.current, rev=self.rs["rev"], text=text, at=at))
        return {"sent": True}

    async def _do_auto_wait(self, args):
        payload = self._interaction_args(args)
        if self.owner != self.my_name:
            raise BridgeError("FORBIDDEN", "请让房主操作")
        if not room_interactions.wait_command(payload):
            raise BridgeError("BAD_REQUEST", "请检查自动等待选项")
        if self._room_live() and payload.get("enabled"):
            raise BridgeError("LIVE_CONTROL", "仅在点播房间里使用自动等待")
        self._tell(dict(payload, t="auto_wait", item=self.current, rev=self.rs["rev"]))
        return {"sent": True}

    async def _do_laser(self, args):
        return self._send_gesture("laser", args)

    async def _do_dub(self, args):
        return self._send_gesture("dub", args)

    def _send_gesture(self, kind, args):
        payload = room_interactions.gesture(kind, self._interaction_args(args))
        if not payload:
            raise BridgeError("BAD_REQUEST", "请发 1–40 字单行纯文本，不含链接、标记或私密信息"
                              if kind == "dub" else "请检查激光笔坐标")
        t = now()
        if payload.get("op") == "end":
            if self._drawing != self.current or self.current is None:
                return {"sent": False}
            self._drawing = None
        elif not self._on_current() or self.waiting or self._chase or self._missing_now():
            raise BridgeError("NOT_FOLLOWING", "回到房间一起看的时候再发")
        elif kind == "laser":
            if not self._laser_rate.allow(t):
                return {"sent": False}
            self._drawing = self.current
        else:
            if self._last_dub is not None and t - self._last_dub < 3:
                return {"sent": False}
            self._last_dub = t
        self._tell(dict(payload, t=kind, item=self.current, rev=self.rs["rev"]))
        return {"sent": True}

    def _receive_gesture(self, msg):
        by = msg.get("by")
        if (not self._interactions or not isinstance(by, str) or by not in self.members
                or not self._on_current() or self.waiting or self._chase or self._missing_now()
                or as_int(msg.get("item")) != self.current or as_int(msg.get("rev")) != self.rs["rev"]):
            return
        payload = room_interactions.gesture(msg["t"], {k: v for k, v in msg.items()
                                                       if k not in ("t", "by", "item", "rev")})
        if payload:
            event = dict(payload, by=by, room_session=self._room_session, room_item_id=str(self.current))
            self.ctx.emit_plugin_event("room." + msg["t"], event)

    def _receive_wait(self, msg):
        state = room_interactions.read_wait(msg.get("auto_wait"))
        if self._interactions and state is not None:
            self._auto_wait = state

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
