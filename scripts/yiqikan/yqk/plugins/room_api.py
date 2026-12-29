# -*- coding: utf-8 -*-
"""What a window with buttons can do with a room (mixed into SyncPlugin).

Requests come in as plugin.call {"plugin_id": "sync", "action": ..., "args": {...}}
and go out as plugin.event {"plugin_id": "sync", "name": ..., "data": ...}:
  room_updated      the state below, whenever something in it changes
  playlist_updated  first page of the room's list
  chat              {"kind": "me" | "chat" | "sys", "from", "text", "ts"}
  room.act          one live gesture, never a chat or a replayable snapshot

The invitation holds the room's password. It is only given out on request,
never in an event, because the browser extension gets the events as well.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import secrets
import sys
import time

from urllib.parse import quote, unquote
from ..common import (MAX_LINE, MAX_NAME, MAX_ROOM, BridgeError, encode, RateLimit, as_int, as_number, clean_text,
                      hall_act, hall_look, now, room_title)
from .. import lan_rooms, room_relay, room_transport as transport
from ..media import desktop_label, host_of
from ..local_video import local_video as _local_video
from .hall import RoomArt
from .room_extras import RoomExtras
from .. import ballot, coop_map, map_signals, preferences, social, spire_map, spoiler, spotlight
from ..queue_store import PAGE_BYTES, PAGE_ITEMS, roll_offset, waiting_hint

log = logging.getLogger("yiqikan.sync")

ROOM = "main"                   # a window opens one room per server
ENTER_TIMEOUT = 15.0
CHAT_LOG = 200
SUBSTITUTE_TIMEOUT = 4.0
OTHER_NETS = [ipaddress.ip_network(n) for n in
              ("100.64.0.0/10",             # Tailscale
               "25.0.0.0/8", "26.0.0.0/8")]  # Hamachi, Radmin VPN
PROXY_NET = ipaddress.ip_network("198.18.0.0/15")   # Clash and the like, leads nowhere
GLOBAL6 = ipaddress.ip_network("2000::/3")
ULA6 = ipaddress.ip_network("fc00::/7")
TAILNET6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")


def usable(addr):
    """Legacy invitations without TLS are limited to trusted local networks."""
    return (addr.version == 4 and not (addr.is_loopback or addr.is_link_local or addr.is_unspecified or addr.is_multicast)
            and addr not in PROXY_NET and (addr.is_private or any(addr in n for n in OTHER_NETS)))


def _network_kind(addr):
    """YQK4 listeners only. Keep this aligned with MainWindow.RoomNetworkKind."""
    if addr.version == 6:
        if addr.scope_id is not None or not (addr in GLOBAL6 or addr in ULA6):
            return None
        return "vpn" if addr in TAILNET6 else "lan"
    if usable(addr):
        return "vpn" if any(addr in n for n in OTHER_NETS) else "lan"
    return None


def _host_ip(address, mode):
    if not isinstance(address, str) or "%" in address:
        raise ValueError
    if address.startswith("[") and address.endswith("]"):
        ip = ipaddress.IPv6Address(address[1:-1])
    else:
        ip = ipaddress.ip_address(address)
    # The loopback v6 address is allowed only when supplied explicitly. Never
    # offer it in a shareable network list or choose it for another machine.
    if _network_kind(ip) or str(ip) == "::1" or (mode == "map" and str(ip) == "127.0.0.1"):
        return ip
    raise ValueError


def networks():
    """Use the same set of local interfaces as the mpv server command."""
    from .sync import local_addresses
    found = []
    for addr in local_addresses():
        kind = _network_kind(addr)
        if kind:
            label = str(addr) if addr.version == 4 else ("公网 IPv6" if addr in GLOBAL6 else "内网 IPv6")
            found.append({"address": str(addr), "name": label, "kind": kind})
    return found


def parse_invitation(text):
    """Test02 uses two fields. The desktop UI adds the encoded room name."""
    words = text.split() if isinstance(text, str) else []
    ip, _, port = (words or [""])[0].rpartition(":")
    try:
        addr = ipaddress.IPv4Address(ip)
        ok = (len(words) in (2, 3) and usable(addr) and 1 <= int(port) <= 65535
              and len(words[1]) <= 128)
    except ValueError:
        ok = False
    if not ok:
        raise BridgeError("BAD_INVITATION", "这不是有效的邀请，请让朋友重新复制完整的一行")
    room = clean_text(unquote(words[2]), MAX_ROOM) if len(words) == 3 else "test"
    return str(addr), int(port), words[1], room or ROOM


class RoomApi(RoomExtras):
    # Legacy map invitation helpers may be used without a running desktop session.
    _relay = None
    _relay_failed = False

    def _api_init(self):
        self._lan = lan_rooms.Nearby()
        self._entering = None           # a "host" or "join" that is not finished
        self._invitation = None
        self._map_code = None          # local mapped rooms only, never broadcast
        self._transport = None
        self._relay = None
        self._relay_failed = False
        self._ended = None              # why we are out of the room, if we did not leave
        self._failed = None             # the room's video that would not load
        self._file_checks = set()
        self._pending_substitute = None
        self._chat_log = []
        self._sent_state = None
        self._named = False
        self._desktop = "yiqikan-desktop-" in str(getattr(self.mpv, "path", ""))
        self._osd_chat = True
        self._nitro = None
        self._nitro_limit = RateLimit(4, 3)
        self._ballot = None
        self._spire = None
        self._coop = None
        self._coop_signals = map_signals.Signals()
        self._spotlight = None
        self._light_signals = map_signals.Signals()
        self._afterglow = self._chain = None
        self._hall_writer = self._my_look = self._room_art = None
        self._art_supported = False
        self.owner, self.control_mode = None, "free"
        self._owner_reconnecting = False
        self._room_trash = []
        # These cursors belong to this local subscription. Reordering and
        # replacing rows are changes even if both page counts stay the same.
        self._playlist_rev = self._trash_rev = 0
        self.follow_pref = getattr(self.bridge, "follow_pref", "ready")
        self._follow_selection = False
        self.waiting = False           # desktop lobby, no playback until the member opts in
        if self._desktop:
            try:
                name = clean_text(preferences.load(self._profile()).get("name"), MAX_NAME)
            except OSError:
                name = ""
            self._named = bool(name)
            # the Windows user name is nobody's business
            self.my_name = name or self.cfg.str("name") or "观众" + secrets.token_hex(2)

    def _profile(self):
        return os.path.join(self.ctx.data_dir, "profile.json")

    def _rename(self, name):
        name = clean_text(name, MAX_NAME)
        if not name:
            return
        self.my_name, self._named = name, True
        if self._desktop:
            try:
                preferences.update(self._profile(), {"name": name})
            except (OSError, BridgeError):
                log.warning("profile name not saved")
                self.ctx.bridge.toast("warn", "昵称仅本次生效，未能保存到本机")

    # =============================================================== requests
    async def on_call(self, action, args):
        if action.startswith("room."):
            action = action[5:]
        fn = getattr(self, "_do_" + action, None) if action.isidentifier() else None
        if fn is None:
            raise BridgeError("BAD_REQUEST", "同步插件不认识这个操作：%s" % action)
        if action in ("act", "look", "art_put", "art_get"):
            self._check_session(args)
            if not self._has_hall():
                raise BridgeError("NO_HALL", "当前房间不支持放映厅互动，请更新房间服务器")
            # No playback mutation. Avoid rebuilding 50 member rows per pen sample.
            return await fn(args)
        if "room_session" in args:
            self._check_session(args)
        if action in ("ballot", "spire", "coop", "chain") and args.get("op") == "start":
            if self._spotlight and self._spotlight["phase"] != "idle":
                raise BridgeError("SPOTLIGHT_ACTIVE", "请先结束打光选片")
        if action in ("pulse", "laser", "dub", "spoiler", "intermission", "bingo", "countdown", "auto_wait", "episode_candidate", "diagnostics", "ballot", "spire", "coop", "afterglow", "chain", "spotlight"):
            return await fn(args)  # no synthetic updates before the server acts
        res = await fn(args)
        self._changed()
        return res if res is not None else {}

    def _need_room(self):
        if not self._in_room():
            raise BridgeError("NOT_IN_ROOM", "还没加入房间")

    def _check_session(self, args):
        if not self._in_room() or not self._room_session or args.get("room_session") != self._room_session:
            raise BridgeError("STALE_ROOM", "房间连接已改变，请确认后重试")

    def _need_item(self, args):
        it = next((x for x in self.items if x.get("id") == as_int(args.get("id"))), None)
        if it is None:
            raise BridgeError("BAD_REQUEST", "房间片单里没有这一项")
        return it

    def _tell(self, msg):
        self._need_room()
        if not self.net.send(msg):
            raise BridgeError("NOT_IN_ROOM", "和房间断开了，正在重连")

    async def _do_diagnostics(self, args):
        if not self._desktop:
            raise BridgeError("FORBIDDEN", "同步诊断仅供本机桌面使用")
        export = args.get("export", False)
        if type(export) is not bool or args.keys() - {"room_session", "export"}:
            raise BridgeError("BAD_REQUEST", "请检查诊断参数")
        return self._diagnostics.snapshot(self, export)

    async def _do_state(self, args):
        return self.get_ui_state()

    # ------------------------------------------------------- getting in and out
    async def _do_networks(self, args):
        found = await asyncio.get_running_loop().run_in_executor(None, networks)
        return {"networks": [{k: n[k] for k in ("address", "name", "kind")} for n in found]}

    async def _do_discover(self, args):
        if not self._desktop or args:
            raise BridgeError("BAD_REQUEST", "仅支持在桌面端查找附近房间")
        if self.net is not None or self.local_server is not None:
            raise BridgeError("ALREADY_IN_ROOM", "先离开现在的房间，再查找附近房间")
        # The scan is a future, not a 1.8 second stall in the playback queue.
        return self._lan.discover(networks)

    async def _do_lan_code(self, args):
        self._check_session(args)
        if (not self._desktop or args.keys() != {"room_session"} or self.owner != self.my_name
                or self.local_server is None or not self._lan.pairing):
            raise BridgeError("FORBIDDEN", "仅开启附近发现的本机房主可查看附近加入码")
        return {"code": self._lan.pairing.issue()}

    async def _do_lan_join(self, args):
        if not self._desktop or args.keys() - {"name", "id", "code"}:
            raise BridgeError("BAD_REQUEST", "请从附近房间列表选房间")
        if self.net is not None or self.local_server is not None:
            raise BridgeError("ALREADY_IN_ROOM", "先离开现在的房间，再加入新的")
        ad = self._lan.lookup(args.get("id"))
        tls = transport.nearby_client(args.get("code"))
        dest = "%s:%s" % (ad["address"], ad["port"])
        mode = _network_kind(ipaddress.IPv4Address(ad["address"]))
        return await self._enter(dest, "", args.get("name"), ad["room"], mode, None, tls)

    async def _do_host(self, args):
        """{"address", "name"}: open a room on this computer and go in."""
        from ..server import Server
        if self.local_server is not None:
            raise BridgeError("ALREADY_IN_ROOM", "你已经开着一个房间了")
        if self.net is not None:
            raise BridgeError("ALREADY_IN_ROOM", "先离开现在的房间，再开新的")
        mode = args.get("mode", "lan")
        if mode not in (*transport.MODES, "relay"):
            raise BridgeError("BAD_REQUEST", "请选择有效的连接方式")
        discoverable = args.get("discoverable", False)
        if type(discoverable) is not bool or (discoverable and (
                not self._desktop or mode not in ("lan", "vpn"))):
            raise BridgeError("BAD_REQUEST", "附近发现仅支持桌面端的局域网或组网房间")
        name = args.get("name")
        room = clean_text(args.get("room"), MAX_ROOM) or ROOM
        if mode == "relay":
            if not self._desktop:
                raise BridgeError("FORBIDDEN", "请用桌面端使用中继")
            if set(args) - {"mode", "external", "code", "name", "room", "discoverable"}:
                raise BridgeError("BAD_REQUEST", "中继房间只需要节点地址和建房码")
            link = room_relay.Link.create(args.get("external"), str(args.get("code") or "").strip())
            key = transport.new_key()
            srv = Server()
            try:
                await srv.start(host="127.0.0.1", port=0, tls=transport.context(key, server=True))
                self.local_server, self.local_server_password = srv, ""
                pending = await self._enter("127.0.0.1:%d" % srv.port, "", name, room, mode,
                                            link.invitation(key, room), transport.context(key), relay=link)
                link.publish(srv.port, lambda status: self.ctx.post(self._relay_changed, link, status))
                return pending
            except BaseException as exc:
                if self.local_server is srv:
                    await self._leave_room()
                else:
                    await srv.stop()
                if isinstance(exc, OSError):
                    raise BridgeError("ROOM_FAILED", "无法打开本机房间，请检查回环连接") from None
                raise
        if mode == "server":
            dest = transport.endpoint(args.get("external"))
            key = str(args.get("code") or "").strip()
            return await self._secure_entry(mode, dest, dest, key, name, room)

        address = args.get("address")
        if address is not None and not isinstance(address, str):
            raise BridgeError("NO_NETWORK", "请选择有效的本机地址")
        port = 0
        if mode == "map":
            address = address or "127.0.0.1"
            port = transport.port_number(args.get("local_port"))
            external = args.get("external")
            # SakuraFrp and other tools may not assign a public address until
            # the local listener exists. Do not put the local address in an invite.
            public = None if external is None or (isinstance(external, str) and not external.strip()) else transport.endpoint(external)
        if mode == "lan" and discoverable:
            found = await asyncio.to_thread(networks)
            address = await asyncio.to_thread(lan_rooms.lan_address, found, address)
        elif mode == "lan" and not address:
            found = await asyncio.get_running_loop().run_in_executor(None, networks)
            # Public IPv6 must be chosen explicitly, even on an IPv6-only PC.
            # Preserve the old IPv4 default before trying a private IPv6.
            safe = [n for n in found if ipaddress.ip_address(n["address"]) not in GLOBAL6]
            if not safe and found:
                raise BridgeError("NO_NETWORK", "只找到公网 IPv6，请确认网络环境后手动选择本机地址")
            if safe:
                address = min(safe, key=lambda n: (":" in n["address"], n["kind"] != "lan"))["address"]
        try:
            ip = _host_ip(address, mode)
        except (ValueError, TypeError):
            raise BridgeError("NO_NETWORK", "请选择本机的局域网、虚拟网卡或可用 IPv6 地址") from None

        code = transport.new_key()
        if discoverable and not lan_rooms.allowed(str(ip)):
            raise BridgeError("NO_NETWORK", "附近房间需要局域网或组网 IPv4 网卡")
        if discoverable and mode == "lan" and _network_kind(ip) == "vpn":
            raise BridgeError("NO_NETWORK", "虚拟网卡请切换到组网模式后选择")
        pairing = transport.NearbyKey() if discoverable else None
        srv = Server()
        try:
            await srv.start(host=str(ip), port=port, tls=transport.context(code, server=True, nearby=pairing))
        except OSError as e:
            await srv.stop()
            if port:
                raise BridgeError("ROOM_FAILED", "本地端口 %d 无法使用，请确认端口未被占用、网卡在线" % port) from e
            raise BridgeError("ROOM_FAILED", "无法在所选地址开房，请检查网卡是否在线") from e
        local = ("[%s]:%d" if ip.version == 6 else "%s:%d") % (ip, srv.port)
        self.local_server, self.local_server_password = srv, ""
        try:
            pending = await self._secure_entry(mode, local, public if mode == "map" else local, code, name, room)
            if discoverable:
                self._lan.advertise(pairing, str(ip), srv.port, room, self.my_name,
                                    lambda: self.local_server is srv and self._in_room()
                                    and self.room_name == room and self.owner == self.my_name)
            return pending
        except Exception:
            await self._leave_room()
            raise

    _do_create = _do_host

    async def _do_join(self, args):
        if self.net is not None:
            raise BridgeError("ALREADY_IN_ROOM", "先离开现在的房间，再加入新的")
        text = args.get("invitation") or args.get("invite")
        if isinstance(text, str) and text.strip().startswith(room_relay.PREFIX):
            if not self._desktop:
                raise BridgeError("FORBIDDEN", "请用桌面端使用中继")
            link, code, room = room_relay.Link.read(text)
            return await self._enter(link.address, "", args.get("name"), room, "relay",
                                     link.invitation(code, room), transport.context(code), relay=link)
        if isinstance(text, str) and text.strip().startswith("YQK4-"):
            mode, dest, code, room = transport.read_invite(text)
            return await self._secure_entry(mode, dest, dest, code, args.get("name"), room)
        address, port, password, room = parse_invitation(text)
        local = "%s:%d" % (address, port)
        invite = "%s %s %s" % (local, password, quote(room, safe=""))
        return await self._enter(local, password, args.get("name"), room, "legacy", invite)

    async def _secure_entry(self, mode, address, public, code, name, room):
        invitation = "" if public is None else transport.invite(mode, public, code, room)
        pending = await self._enter(address, "", name, room, mode, invitation, transport.context(code))
        if mode == "map" and self.local_server is not None:
            self._map_code = code
        return pending

    async def _enter(self, address, password, name, room, mode, invitation, tls=None, *, relay=None):
        """Connecting uses the local address for a mapped host, never its public route."""
        self._rename(name)
        self.room_name = room
        self._ended = None
        self._chat_log = []
        self._relay_failed = False
        if relay is None:
            await self._connect(address, password=password, tls=tls)
        else:
            await self._connect(address, password=password, tls=tls, relay=relay)
        self._invitation = invitation
        self._transport = mode
        self._entering = (asyncio.get_running_loop().create_future(), now() + ENTER_TIMEOUT)
        return self._entering[0]

    async def _relay_changed(self, link, status):
        if self._relay is not link:
            return
        link.status = status
        if status == "failed" and self._entering:
            self._relay_failed = True
            await self._enter_failed(BridgeError("RELAY_FAILED", "中继注册失败，请核对节点地址和建房码"))
        elif status == "relayed" and self._in_room():
            self._entered_room()
        self._changed()

    def _entered_room(self, error=None):
        if error is None and getattr(self, "_relay", None):
            if self._relay.host and self._relay.status != "relayed":
                return  # The local snapshot alone cannot prove the relay is ready.
            self._relay.status = "relayed"
        if self._entering is None:
            return
        fut, self._entering = self._entering[0], None
        if not fut.done():
            fut.set_result(error or self.get_ui_state())

    async def _enter_failed(self, error):
        if self._entering is None:
            return
        fut, self._entering = self._entering[0], None
        await self._leave_room()
        self._changed()
        if not fut.done():
            fut.set_result(error)

    async def _leave_room(self):
        if getattr(self, "_lan", None):
            self._lan.stop()
        srv, self.local_server = self.local_server, None
        if srv is not None:
            srv.say_goodbye("房主关闭了房间")
        await self._disconnect(quiet=True)
        if srv is not None:
            await srv.stop()

    async def _do_leave(self, args):
        """The host closes the room for everybody."""
        self._relay_failed = False
        self._ended = None
        self._entered_room(BridgeError("CANCELLED", "已取消加入"))
        await self._leave_room()
        self._changed()

    async def _do_connect(self, args):
        """A server of one's own (no invitation)."""
        self.set_identity(args.get("room"), args.get("name"))
        password = args.get("password")
        await self._connect(str(args.get("server") or "") or None, password if isinstance(password, str) else None)

    async def _do_disconnect(self, args):
        await self._disconnect()

    async def _do_invitation(self, args):
        self._need_room()
        if self._relay and self._relay.status != "relayed":
            raise BridgeError("RELAY_FAILED", "中继尚未就绪，请稍后再邀请")
        if self._invitation is None:
            raise BridgeError("BAD_REQUEST", "这个房间不是用邀请进来的")
        result = {"invitation": self._invitation}
        if self._map_code and self._transport == "map" and self.local_server is not None:
            result["mapping"] = {"local": self.server_label, "process": os.path.basename(sys.executable),
                                 "pid": os.getpid()}
        return result

    async def _do_set_external(self, args):
        """Publish a tunnel address without touching the listening socket or session."""
        self._need_room()
        if self._transport != "map" or self.local_server is None or not self._map_code:
            raise BridgeError("BAD_REQUEST", "只有本机端口映射房间的创建者可以修改外部地址")
        external = transport.endpoint(args.get("external"))
        self._invitation = transport.invite("map", external, self._map_code, self.room_name)
        return await self._do_invitation({})

    # ---------------------------------------------------------------- together
    def _can_control(self):
        return getattr(self, "control_mode", "free") == "free" or self.owner == self.my_name

    def _require_control(self, owner_only=False):
        self._need_room()
        if not self._can_control() or owner_only and self.owner != self.my_name:
            raise BridgeError("FORBIDDEN", "此操作仅限房主")

    async def _do_ballot(self, args):
        self._check_session(args)
        if not self._desktop or not self._ballot:
            raise BridgeError("NO_BALLOT", "本房间不支持投票选片，请更新客户端与房间服务器")
        command = dict(args)
        del command["room_session"]
        if command == {"op": "get"}:
            return self._ballot
        ballot.check(command, self._ballot, self.owner == self.my_name, (self._current_item() or {}).get("uri"))
        if command["op"] == "start" and self._chain and self._chain["phase"] == "active":
            raise BridgeError("CHAIN_ACTIVE", "请先结束或取消接龙")
        if command["op"] == "start" and self._spire and self._spire["phase"] in ("choosing", "watching"):
            raise BridgeError("SPIRE_ACTIVE", "请先完成或取消放映路线")
        if command["op"] == "start" and self._coop and self._coop["phase"] in coop_map.ACTIVE:
            raise BridgeError("COOP_ACTIVE", "请先完成或取消多人地图")
        self._tell({"t": "ballot", **command})
        return {"submitted": True}

    async def _do_spire(self, args):
        from ..spire_client import query
        self._check_session(args)
        if not self._desktop or not self._spire:
            raise BridgeError("NO_SPIRE", "本房间不支持放映路线，请更新客户端与房间服务器")
        command = dict(args)
        del command["room_session"]
        answer = query(command, self._spire, self.items, local=False)
        if answer is not None:
            return answer
        spire_map.check(command, self._spire, self.owner == self.my_name)
        if command["op"] == "start" and self._chain and self._chain["phase"] == "active":
            raise BridgeError("CHAIN_ACTIVE", "请先结束或取消接龙")
        if command["op"] == "start" and self._ballot and self._ballot["phase"] == "open":
            raise BridgeError("BALLOT_OPEN", "请先揭晓或取消选片投票")
        if command["op"] == "start" and self._coop and self._coop["phase"] in coop_map.ACTIVE:
            raise BridgeError("COOP_ACTIVE", "请先完成或取消多人地图")
        self._tell({"t": "spire", **command})
        return {"submitted": True}

    def _light_snapshot(self):
        state = getattr(self, "_spotlight", None)
        if not state or not self._in_room():
            return None
        clock = self.net.server_now()
        ms = max(0, min(10000, round((state["until"] - clock) * 1000))) if clock is not None else None
        return dict(state, remaining_ms=ms)

    async def _do_spotlight(self, args):
        self._check_session(args)
        if not self._desktop or not self._spotlight:
            raise BridgeError("NO_SPOTLIGHT", "请更新房间服务器以使用打光选片")
        command = dict(args)
        del command["room_session"]
        if command == {"op": "get"}:
            return self._light_snapshot()
        if command.get("op") in map_signals.LIGHT_OPS:
            event = spotlight.signal(self._light_signals, command, self._spotlight)
            if not event:
                return {"submitted": False}
            for key in ("points", "x", "y"):
                if key in event:
                    command[key] = event[key]
        else:
            spotlight.check(command, self._spotlight, self.owner == self.my_name)
        self._tell({"t": "spotlight", **command})
        return {"submitted": True}

    async def _do_coop(self, args):
        from ..spire_client import coop_query
        self._check_session(args)
        if not self._desktop or not self._coop:
            raise BridgeError("NO_COOP", "本房间不支持多人地图，请更新客户端和房间服务器")
        command = dict(args)
        del command["room_session"]
        answer = coop_query(command, self._coop, self.items)
        if answer is not None:
            return answer
        op = coop_map.check(command, self._coop, self.owner == self.my_name)
        if op == "start":
            if self._chain and self._chain["phase"] == "active":
                raise BridgeError("CHAIN_ACTIVE", "请先结束或取消接龙")
            if self._ballot and self._ballot["phase"] == "open":
                raise BridgeError("BALLOT_OPEN", "请先揭晓或取消选片投票")
            if self._spire and self._spire["phase"] in ("choosing", "watching"):
                raise BridgeError("SPIRE_ACTIVE", "请先完成或取消放映路线")
        if op in map_signals.OPS:
            signal = self._coop_signals.make(command, self._coop["layers"], self._coop["me"])
            if signal is None:
                return {"submitted": False}
            # Drop excess precision so an accepted stroke fits the wire bound.
            if op == "stroke":
                command["points"] = signal["points"]
        self._tell({"t": "coop", **command})
        return {"submitted": True}

    async def _do_afterglow(self, args):
        return self._social("afterglow", args)

    async def _do_chain(self, args):
        return self._social("chain", args)

    def _social(self, kind, args):
        self._check_session(args)
        state = getattr(self, "_" + kind, None)
        if not self._desktop or not state:
            raise BridgeError("NO_" + kind.upper(), "本房间不支持这项活动，请更新客户端与房间服务器")
        command = dict(args)
        del command["room_session"]
        if command == {"op": "get"}:
            return state
        if command == {"op": "export"}:
            return social.report(kind, state, self.items)
        op = social.check(kind, command, state, self.owner == self.my_name, self.current, self._room_live())
        if kind == "chain":
            if op == "start":
                if (self._ballot and self._ballot["phase"] == "open"
                        or self._spire and self._spire["phase"] in ("choosing", "watching")
                        or self._coop and self._coop["phase"] in coop_map.ACTIVE):
                    raise BridgeError("CHAIN_CONFLICT", "请先结束投票或放映路线")
                if not any(it["id"] != self.current for it in self.items):
                    raise BridgeError("CHAIN_EMPTY", "请先在房间片单中准备待选影片")
            elif op == "pick" and self._index_of(command["id"]) < 0:
                raise BridgeError("CHAIN_CHOICE", "该影片已离开片单")
        self._tell({"t": kind, **command})
        return {"submitted": True}

    def _take_nitro(self, data):
        """Accept only public counts and the base rate, never peer-supplied labels."""
        self._nitro = None
        if not getattr(self, "_desktop", False) or not isinstance(data, dict):
            return
        turn, count, needed = (as_int(data.get(k)) for k in ("round", "count", "needed"))
        base = as_number(data.get("base"))
        active = data.get("active")
        if (turn is not None and 0 <= turn < 2**53 and count is not None and needed is not None
                and 0 <= count <= needed <= 50 and needed >= 2 and base is not None and .25 <= base <= 2
                and type(active) is bool and (not active or count == needed)):
            self._nitro = dict(round=turn, count=count, needed=needed, active=active, base=base)

    def _nitro_status(self):
        data = getattr(self, "_nitro", None)
        if not data or not self._in_room() or self.current is None or self._room_live():
            return None
        available = (self._on_current() and not self.waiting and not self.rs["paused"] and data["base"] < 2
                     and not self.m.get("pause") and not self.m.get("paused-for-cache")
                     and not self.m.get("eof-reached") and self.bridge.seek_stalled is not True
                     and self.net.server_now() is not None)
        return dict(data, available=available)

    async def _expire_nitro(self):
        # The server restores its own clock when a lease lapses. If incoming
        # packets disappear without a TCP close, stop locally as well instead
        # of waiting for the longer socket watchdog.
        data = getattr(self, "_nitro", None)
        if not data or not data["active"] or self._room_clock_at is None or now() - self._room_clock_at < 2.5:
            return
        self.rs.update(pos=self._room_position(), at_local=now(), rate=data["base"])
        self._nitro = None
        if self._on_current():
            await self._set_slow(False)
        self._changed()

    async def _do_nitro(self, args):
        self._check_session(args)
        if (args.keys() != {"room_session", "item", "round", "held"} or type(args["held"]) is not bool
                or as_int(args["round"]) is None or as_int(args["item"]) is None):
            raise BridgeError("BAD_REQUEST", "请核对默契加速参数")
        status = self._nitro_status()
        if not status:
            raise BridgeError("NO_NITRO", "需要两人以上使用新版桌面端和房间服务器同看点播")
        if args["item"] != self.current or args["round"] != status["round"]:
            raise BridgeError("STALE_NITRO", "同看状态已改变，请松开后重新按住")
        if args["held"]:
            if not status["available"]:
                raise BridgeError("NO_NITRO", "请在正常同看播放时按住加速")
            if not self._nitro_limit.allow(now()):
                raise BridgeError("BUSY", "加速请求过于频繁")
        self._tell({"t": "nitro", "item": self.current, "round": status["round"], "held": args["held"],
                    "at": self.net.server_now(), "rev": self.rs["rev"]})
        return {"submitted": True}

    async def _do_control_mode(self, args):
        self._require_control(owner_only=True)
        mode = args.get("mode")
        if mode not in ("host", "free"):
            raise BridgeError("BAD_REQUEST", "请选择自由同看或房主控制")
        self._tell({"t": "policy", "mode": mode})

    async def _do_pause_wait(self, args):
        self._require_control()
        if self.current is not None and not self.rs["paused"]:
            self._send_ctl("pause", self._room_position())

    async def _do_ready(self, args):
        self._need_room()
        self._set_ready(bool(args.get("ready", True)))
        if self.ready and self.waiting and self.current is not None and self.follow_pref == "ready":
            await self._back()

    # -------------------------------------------------------- live cinema
    def _hall_enabled(self):
        return getattr(self.bridge.plugins.get("hall"), "enabled", False)

    def _has_hall(self):
        return (self._hall_writer is not None and self._in_room()
                and self.net.writer is self._hall_writer and self._hall_enabled())

    def _reset_hall(self, *, reconnect=False):
        # Disconnection can arrive before the optional UI has initialized.
        if getattr(self, "_room_art", None):
            self._room_art.close()
        self._hall_writer = self._room_art = None
        self._art_supported = self._pointing = False
        if not reconnect or (getattr(self, "_my_look", None) or {}).get("art"):
            self._my_look = None

    def hall_changed(self, enabled):
        if self.net is not None:
            self.net.hall = enabled
        if not enabled:
            self._my_look = None
            self._pointing = False
            if self._room_art:
                self._room_art.close()
                self._room_art = None
        if not self._in_room() or self.net.writer is not self._hall_writer:
            return
        if self._art_supported:
            self.net.send({"t": "hall_sub", "enabled": enabled})
            if enabled:
                self._room_art = RoomArt(self.net)
                self._prune_art()
        elif not enabled:
            self.net.send({"t": "look", "look": None})
        self._changed()

    def _start_hall(self, snapshot):
        self._reset_hall(reconnect=True)
        self._hall_writer = self.net.writer if snapshot.get("hall") is True else None
        self._art_supported = snapshot.get("art") is True and self._hall_writer is not None
        if self._art_supported:
            enabled = self._hall_enabled()
            # The plugin may have changed between hello and this snapshot.
            self.net.send({"t": "hall_sub", "enabled": enabled})
            if enabled:
                self._room_art = RoomArt(self.net)
        self._gestures = RateLimit(2, 3)
        self._pointers = RateLimit(16, 4)
        self._looks = RateLimit(4, 5)
        self._pointing = False
        if self._my_look and self._has_hall():
            # Reconnecting can lose the socket again while applying the snapshot.
            # Cosmetic state must never interrupt the playback restore path.
            self.net.send({"t": "look", "look": self._my_look})

    def _set_members(self, rows):
        # Validate optional attributes once per membership change, not on
        # every playback update while a large room watches the same movie.
        self.members = {}
        for row in rows or ():
            if isinstance(row, dict) and isinstance(row.get("name"), str):
                self.members[row["name"]] = dict(row, look=hall_look(row.get("look")))
        self._prune_art()

    def _prune_art(self):
        if self._room_art:
            self._room_art.prune({m["look"]["art"] for m in self.members.values()
                                  if (m.get("look") or {}).get("art")})

    def _wardrobe(self):
        if not self._room_art:
            raise BridgeError("NO_ART", "房间服务器需要更新才能分享自制形象")
        return self._room_art

    async def _do_art_put(self, args):
        return self._wardrobe().stage(args)

    async def _do_art_get(self, args):
        return self._wardrobe().get(args.get("art"))

    def _can_point(self):
        # A paused film is fine. A waiting lobby, private rewatch, blocked
        # seek or previous frame left visible during a switch is not.
        return (self._can_recover() and not self.waiting and not self.m.get("seeking")
                and not self.m.get("paused-for-cache") and self.bridge.seek_stalled is not True
                and self.pending_untrusted is None and not self._missing_now())

    async def _do_look(self, args):
        look = hall_look(args.get("look"))
        if "look" not in args or (look is None and args["look"] is not None):
            raise BridgeError("BAD_REQUEST", "请选择有效的放映厅形象")
        if look != self._my_look:
            msg = {"t": "look", "look": look}
            if (look or {}).get("art"):
                msg["png"] = self._wardrobe().outfit(look["art"])
            if look and not self._looks.allow(now()):
                raise BridgeError("BUSY", "请稍后再换形象")
            self._tell(msg)
            self._my_look = look
        if self._room_art and not (look or {}).get("art"):
            self._room_art.unwear()
        return {"look": look}

    async def _do_act(self, args):
        act = hall_act(args, self.members)
        if act is None:
            raise BridgeError("BAD_REQUEST", "动作无效或对方已离开房间")
        if act["a"] == "point":
            # The WebView batches mouse samples. A seek can invalidate the
            # frame even though the file and room did not change.
            if (not self._can_point()
                    or ("room_item_id" in args and str(args["room_item_id"]) != str(self.current))
                    or ("room_revision" in args and as_int(args["room_revision"]) != self.rs["rev"])):
                return {"sent": False}
            if act["on"]:
                if not self._pointers.allow(now()):
                    return {"sent": False}
            elif not self._pointing:
                return {"sent": False}
            self._pointing = act["on"]
            act.update(item=self.current, rev=self.rs["rev"])
        elif not self._gestures.allow(now()):
            return {"sent": False}
        self._tell({"t": "act", "at": self.net.server_now(), **act})
        return {"sent": True}

    async def _receive_act(self, writer, msg, received):
        if not self._has_hall() or writer is not self._hall_writer:
            return
        sender = msg.get("from")
        if not isinstance(sender, str) or sender not in self.members:
            return
        act = hall_act(msg, self.members)
        if act is None:
            return
        point = act["a"] == "point"
        at = as_number(msg.get("at"))
        t = now()
        lifetime = 1.2 if point else 2.5
        if t - received > lifetime or at is None or t - self.net.to_local(at) > lifetime:
            return
        if point and (as_int(msg.get("item")) != self.current
                      or as_int(msg.get("rev")) != self.rs["rev"] or not self._can_point()):
            return
        if point:
            act.update(room_item_id=self.current, room_revision=self.rs["rev"])
        relay = as_int(msg.get("relay"))
        if act["a"] == "popcorn" and "to" in act and relay is not None and 2 <= relay <= 99:
            act["relay"] = relay
        self.ctx.emit_plugin_event("room.act", {"from": sender, "room_session": self._room_session, **act})

    async def _do_chat(self, args):
        text = str(args.get("text") or "").strip()
        if not text:
            raise BridgeError("BAD_REQUEST", "还没写内容")
        if spoiler.reserved(text):
            raise BridgeError("BAD_REQUEST", "请使用防剧透胶囊发送")
        self._tell({"t": "chat", "text": text})

    async def _do_chat_log(self, args):
        entries, size = [], 0
        for entry in reversed(self._chat_log):
            size += len(json.dumps(entry, ensure_ascii=False).encode("utf-8"))
            if size > PAGE_BYTES:
                break
            entries.append(entry)
        return {"entries": entries[::-1]}

    async def _do_private(self, args):
        self._need_room()
        if self.loading is not None:
            raise BridgeError("BUSY", "房间影片正在加载，稍后再试")
        await self._on_private_open()
        self._set_ready(False)
        return self.get_ui_state()

    async def _do_osd_chat(self, args):
        self._need_room()
        self._osd_chat = bool(args.get("enabled"))
        return {"osd_chat": self._osd_chat}

    async def _do_back(self, args):
        """To the room's video; also tries again after a failure."""
        self._need_room()
        if self.current is None:
            raise BridgeError("BAD_REQUEST", "房间现在没有在放视频")
        await self._back()
        return self.get_ui_state()

    async def _do_trust(self, args):
        """Approve only the pending room item, even when two videos share a host."""
        self._need_room()
        it = self.pending_untrusted
        current = self._current_item()
        if (not it or not current or self.private or it["id"] != self.current
                or it["id"] != as_int(args.get("id")) or it["uri"] != current.get("uri")
                or not it.get("confirmation") or it["confirmation"] != args.get("confirmation")
                or host_of(it["uri"]) != args.get("host")):
            raise BridgeError("BAD_REQUEST", "房间影片已变化，请重新确认")
        self.pending_untrusted = None
        await self._ensure_loaded(confirmed_uri=it["uri"])
        return self.get_ui_state()

    async def _do_rescan(self, args):
        self._need_room()
        self.finder.invalidate()
        if self.current is not None and self.loaded_item != self.current and not self.private:
            pending = await self._ensure_loaded()
            if pending is not None:
                return pending
        return {"found": self.missing is None}

    def _clear_substitute(self):
        self._drop_offer()
        self._source_epoch = object()  # invalidate pending DAV choices even after A -> B -> A
        self._dav_origin = None
        self._substitute = None
        self._pending_substitute = None  # even switching away and back invalidates the pending choice
        self._reset_source_offset()

    def _substitute_key(self, item):
        if (self._in_room() and self._room_session and item and item.get("kind") == "file"
                and item.get("id") == self.current and self.current is not None):
            return self._room_session, self.current, item.get("name"), item.get("size")
        return None

    def _substitute_path(self, item):
        if self._substitute and self._substitute[0] == self._substitute_key(item):
            return self._substitute[1]
        return None

    def _missing_key(self, args):
        if not self._desktop:
            raise BridgeError("FORBIDDEN", "请在本机桌面播放器中选择影片")
        self._check_session(args)
        key = self._substitute_key(self._current_item())
        if (not key or args.get("room_item_id") != str(self.current) or not self._missing_now()
                or self.waiting or self.loading is not None or self.lookup.play is not None or self._room_live()):
            raise BridgeError("STALE_MEDIA", "只可为当前缺少的房间影片选择本机文件")
        return key

    async def _do_substitute(self, args):
        """Only bind the missing selection. No queue, finder or room playlist writes."""
        self._missing_key(args)
        if set(args) != {"room_session", "room_item_id", "path"}:
            raise BridgeError("BAD_REQUEST", "请选择一个本地视频文件")
        return await self._bind_local(args, None)

    async def _bind_local(self, args, link):
        from ..episode_match import EpisodeMatch
        key = self._missing_key(args)
        if (self._pending_substitute is not None and not self._pending_substitute.done()
                or len(self._file_checks) >= 2):
            raise BridgeError("BUSY", "上次磁盘检查仍未完成，请检查磁盘连接后重试")
        # Even a removable local drive can hang. Keep the room command queue free
        # and re-check the selection on it when the result arrives.
        loop = asyncio.get_running_loop()
        reply = self._pending_substitute = loop.create_future()
        item = dict(self._current_item())
        session = self._room_session

        def inspect_file():
            if link:
                return link.confirm(session, item, args["token"]), link
            path = _local_video(args["path"])
            return path, EpisodeMatch.bind(session, item, path) if path else None

        job = loop.run_in_executor(None, inspect_file)
        self._file_checks.add(job)  # one retry can proceed even if a timed-out drive is still busy

        def finish(value):
            if self._pending_substitute is reply:
                self._pending_substitute = None
            if not reply.done():
                reply.set_result(value)

        async def commit(result):
            path, series = result or (None, None)
            if reply.done():
                return
            binding = None
            try:
                if (self.bridge.plugins.get("sync") is not self or self._missing_key(args) != key
                        or self._episode_key(item) != self._episode_key(self._current_item())
                        or self._pending_substitute is not reply):
                    raise BridgeError("STALE_MEDIA", "房间影片已更改，请重新选择")
                if not path:
                    if link:
                        self._drop_offer()
                        self._changed()
                        raise BridgeError("STALE_MEDIA", "本机影片有变化，请重新选择")
                    raise BridgeError("INVALID_MEDIA", "请选择本机磁盘上的有效视频文件")
                self._clear_substitute()
                binding = self._substitute = key, path
                self._failed = None
                await self._load_room_target(self._current_item(), path)
                if self._substitute is not binding:
                    raise BridgeError("LOAD_FAILED", "无法加载所选本机影片")
                self._episode_link = series
                self._changed()
                answer = self.get_ui_state()
            except Exception as exc:
                if binding and self._substitute is binding:
                    self._clear_substitute()
                    self.missing, self.loading = self.current, None
                if not binding and isinstance(exc, BridgeError):
                    answer = exc
                else:
                    log.warning("local substitute failed: %s", type(exc).__name__)
                    answer = BridgeError("LOAD_FAILED", "无法加载所选本机影片")
            finish(answer)

        def ready(done):
            self._file_checks.discard(done)
            timer.cancel()
            path = None if done.cancelled() or done.exception() else done.result()
            if not reply.done():
                self.bridge.post(commit, path)

        timer = loop.call_later(SUBSTITUTE_TIMEOUT, finish,
                                BridgeError("LOAD_TIMEOUT", "检查本机影片超时，请检查磁盘后重试"))
        job.add_done_callback(ready)
        return reply

    # --------------------------------------------------------- the room's list
    async def _do_share(self, args):
        """Bind a desktop confirmation to exactly one selection and one room."""
        ids = [args[k] for k in ("item_id", "id") if k in args]
        if ids and ("entry" in args or any(not isinstance(v, str) or not v.strip()
                                           or v != ids[0] or len(v) > 128 for v in ids)):
            raise BridgeError("BAD_REQUEST", "分享的片单条目无效，请重新选择")
        if "entry" in args and type(args["entry"]) is not int:
            raise BridgeError("STALE_MEDIA", "请等影片加载完成后重新分享")
        if self._desktop and not ids and "entry" not in args:
            raise BridgeError("BAD_REQUEST", "请选择要分享的影片")
        if self._desktop and "entry" in args and "room_session" not in args:
            raise BridgeError("STALE_ROOM", "请重新确认分享的房间")
        play = bool(args.get("play_now", args.get("play", True)))
        return await self._share(ids[0] if ids else None, play, entry=args.get("entry"),
                                 queue_only=not play and "play_now" in args, to=as_int(args.get("to")))

    _do_share_item = _do_share

    def publish_series(self, session, rows):
        """One atomic, queue-only submission. This is not a plugin.call action.

        Rows are from a confirmed local preview. Send no source link, selection
        token, private label or per-viewer state. The room owns deduplication.
        """
        self._check_session({"room_session": session})
        items = [{"kind": "url", "uri": row["url"]} for row in rows]
        for row, item in zip(rows, items):
            if row.get("start_pos"):
                item["start_pos"] = row["start_pos"]
        msg = {"t": "pl_add", "items": items, "select": False, "queue_only": True}
        # Retain every URL even for 200 long Chinese titles in a 64 KiB frame.
        # Budget the JSON-escaped title bytes fairly and never split a batch.
        available = MAX_LINE - len(encode(msg))
        if available < 0:
            raise BridgeError("SERIES_LIMIT", "链接总长度超限，请少选几集")
        budget = available // len(items) - len(b',"title":""')
        for row, item in zip(rows, items):
            title = room_title(row["title"], row["url"])
            if title and budget >= 4:
                # Clean display text uses at most four UTF-8 bytes per
                # codepoint. Quotes and backslashes each cost two bytes.
                item["title"] = title if len(encode(title)) - 3 <= budget else title[:budget // 4]
        if len(encode(msg)) > MAX_LINE:
            raise BridgeError("SERIES_LIMIT", "片单总长度超限，请少选几集")
        self._tell(msg)
        return {"submitted": len(items)}

    async def _do_add_files(self, args):
        """A deliberate drop onto the room queue. Never select, open or upload."""
        from ..queue_store import make_item
        self._need_room()
        paths = args.get("files")
        if not isinstance(paths, list) or not 1 <= len(paths) <= 20:
            raise BridgeError("BAD_REQUEST", "请一次拖入 1 到 20 个视频文件")
        items = []
        for path in paths:
            if not isinstance(path, str) or not os.path.isabs(path):
                raise BridgeError("INVALID_MEDIA", "需要本地视频文件")
            raw = make_item({"input": path})
            items.append(await self._make_item(raw["local_path"]))
        self._tell({"t": "pl_add", "items": items, "select": False, "queue_only": True, "to": as_int(args.get("to"))})
        return {"added": len(items)}

    async def _do_add(self, args):
        """{"input", "title"?, "play": false}: straight into the room's list."""
        from ..queue_store import make_item
        self._need_room()
        raw = make_item(args)           # checks it like the personal list does
        item = await self._make_item(raw["uri"] if raw["kind"] == "url" else raw["local_path"])
        if raw["kind"] == "url":
            title = room_title(raw.get("title"), raw["uri"])
            if title:
                item["title"] = title
        play = bool(args.get("play"))
        return self._publish_item(item, play, queue_only=not play, to=as_int(args.get("to")))

    def _playlist_page(self, offset=0, limit=PAGE_ITEMS):
        offset = min(max(0, as_int(offset) or 0), len(self.items))
        limit = min(max(1, as_int(limit) or PAGE_ITEMS), PAGE_ITEMS)
        out, size = [], 0
        for it in self.items[offset:offset + limit]:
            x = {"id": it.get("id"), "kind": it.get("kind"), "label": desktop_label(it), "by": it.get("by"),
                 "mine": it.get("by") == self.my_name, "played": bool(it.get("played"))}
            for k in ("uri", "dur", "size"):
                if it.get(k) is not None:
                    x[k] = it[k]
            size += len(json.dumps(x, ensure_ascii=False).encode("utf-8"))
            if out and size > PAGE_BYTES:
                break
            out.append(x)
        page = {"items": out, "total": len(self.items), "offset": offset, "current_id": self.current,
                "rev": self._playlist_rev, "has_more": offset + len(out) < len(self.items)}
        return waiting_hint(page, self.items)

    async def _do_playlist(self, args):
        if "roll" in args:
            self._check_session(args)
            offset, info = roll_offset(self.items, args["roll"])
            if args["roll"]["current"] != (str(self.current) if self.current is not None else None):
                raise BridgeError("STALE_ROOM", "房间正在播放的影片已更换，请重新抽取")
            return dict(self._playlist_page(offset, 1), roll=info)
        return self._playlist_page(args.get("offset"), args.get("limit"))

    async def _do_select(self, args):
        it = self._need_item(args)
        self._play_link = None
        if it["id"] == self.current:
            await self._do_back(args)   # it is on already: that is where he wants to go
        else:
            self._require_control()
            self._tell({"t": "pl_select", "id": it["id"]})
            self._follow_selection = it["id"]

    async def _do_remove(self, args):
        self._require_control()
        target = self._need_item(args)["id"]
        self._tell({"t": "pl_remove", "id": target})
        return {"trash_id": target}

    async def _do_collect(self, args):
        from ..queue_store import make_item
        item = self._need_item(args)
        to = as_int(args.get("to"))
        if args.get("to") is not None and to is None:
            raise BridgeError("BAD_REQUEST", "插入位置必须是整数")

        async def collect(actual, local, expired):
            if not local:
                raise BridgeError("INVALID_MEDIA", "本机没有匹配的文件，暂时不能收藏")
            result = self.bridge.store.add([local], to=to)
            self.bridge._queue_changed()
            return result

        if item["kind"] == "url":
            raw = {"input": item["uri"], "title": item.get("title")}
            return await collect(item, make_item(raw), False)
        return self.lookup.start(item, collect)

    def _trash_page(self, args):
        start = max(0, as_int(args.get("offset")) or 0)
        limit = min(PAGE_ITEMS, max(1, as_int(args.get("limit")) or PAGE_ITEMS))
        return {"items": self._room_trash[start:start + limit], "total": len(self._room_trash),
                "offset": start, "rev": self._trash_rev, "has_more": start + limit < len(self._room_trash)}

    async def _do_trash_list(self, args):
        self._need_room()
        return self._trash_page(args)

    async def _do_trash_restore(self, args):
        self._require_control()
        self._tell({"t": "trash", "op": "restore", "id": as_int(args.get("id"))})

    async def _do_trash_purge(self, args):
        self._require_control(owner_only=True)
        self._tell({"t": "trash", "op": "purge", "id": as_int(args.get("id"))})

    async def _do_trash_clear(self, args):
        self._require_control(owner_only=True)
        self._tell({"t": "trash", "op": "clear"})

    async def _do_move(self, args):
        self._require_control()
        item = self._need_item(args)["id"]
        if "after_current" in args:
            # Use the complete local mirror, even if the UI loaded only one page.
            self._check_session(args)
            if args.keys() - {"room_session", "id", "after_current"}:
                raise BridgeError("BAD_REQUEST", "请只选择一种片单排序方式")
            current = self.current
            if args["after_current"] != (None if current is None else str(current)):
                raise BridgeError("STALE_ROOM", "房间已换片，请重新选择")
            pos = self._index_of(current) if current is not None else -1
            start = self._index_of(item)
            if current is not None and pos < 0:
                raise BridgeError("STALE_ROOM", "片单正在更新，请稍后再试")
            if item == current or start == pos + 1:
                raise BridgeError("BAD_REQUEST", "已在播放或已是下一部")
            # Old servers consume the zero-based destination; newer ones
            # resolve it again from the guarded selection at dispatch.
            to = pos if start < pos else pos + 1
            self._tell({"t": "pl_move", "id": item, "to": to, "after_current": current})
        else:
            to = as_int(args.get("to"))
            if to is None:
                raise BridgeError("BAD_REQUEST", "位置不对")
            self._tell({"t": "pl_move", "id": item, "to": to})

    async def _do_next(self, args):
        self._step_room("pl_next", +1)

    async def _do_prev(self, args):
        self._step_room("pl_prev", -1)

    def _step_room(self, t, step):
        self._require_control()
        i = self._index_of(self.current)
        loop = self.cfg.bool("loop_playlist")
        poll = getattr(self, "_spotlight", None) if step == 1 else None
        if poll and poll["phase"] == "open":
            raise BridgeError("SPOTLIGHT_ACTIVE", "打光投票中，稍等片刻或取消")
        if poll and poll["override"]:
            target = poll["next_id"] or (self.items[0]["id"] if loop and self.items else None)
        elif i >= 0 and (loop or 0 <= i + step < len(self.items)):
            target = self.items[(i + step) % len(self.items)]["id"]
        else:
            target = None
        if target is None:
            raise BridgeError("BAD_REQUEST", "已经是最后一个了" if step > 0 else "已经是第一个了")
        self._tell({"t": t, "from": self.current, "loop": loop})
        self._follow_selection = target

    # ================================================================== state
    def _status_of(self, name, mm):
        """What the others see of somebody. "away" does not say what he watches."""
        if name == self.my_name and self._chase:
            return "catching_up"
        if name == self.my_name and self.waiting:
            return "ready" if self.ready else "waiting"
        if name != self.my_name and mm.get("view") in ("waiting", "catching_up", "away"):
            return "ready" if mm.get("ready") and mm["view"] == "waiting" else mm["view"]
        if self.current is None:
            return "ready" if mm.get("ready") else "idle"
        if name == self.my_name:        # our own report is up to a second old
            if self.private:
                return "away"
            if self._missing_now():
                return "missing"
        if mm.get("item") == self.current:
            return "buffering" if mm.get("buffering") else "watching"
        if mm.get("loading") == self.current:
            return "loading"
        if mm.get("missing") == self.current:
            return "missing"
        return "away"

    def _missing_now(self):
        return self.missing is not None and self.missing == self.current and not self.private

    def get_ui_state(self):
        it = self._current_item()
        title = desktop_label(it) if it else ""
        pending = self.pending_untrusted
        if pending is not None and pending.get("id") != self.current:
            pending = None
        failed = self._failed if self._failed and self._failed["id"] == self.current else None
        members = []
        live = self._room_live()
        for name, mm in sorted(self.members.items(), key=lambda x: (x[0] != self.my_name, x[0]))[:50]:
            lag = None if live else self.lags.get(name)
            members.append({"name": name, "me": name == self.my_name, "ready": bool(mm.get("ready")),
                            "status": self._status_of(name, mm), "look": mm.get("look"),
                            **self._member_activity(mm),
                            "lag": lag if isinstance(lag, (int, float)) and not isinstance(lag, bool) else None})
        return {"connected": self._in_room(), "connecting": self.net is not None and not self._in_room(),
                "lan_discovery": self._desktop,
                "relay_available": self._desktop and room_relay.available(),
                "relay_status": (self._relay.status if self._relay else "failed" if self._relay_failed else None),
                "has_invitation": (self._desktop and self._in_room() and bool(self._invitation)
                                   and (not self._relay or self._relay.status == "relayed")),
                "discoverable": self._desktop and bool(getattr(self, "_lan", None) and self._lan.beacon)
                                and self._in_room() and self.owner == self.my_name,
                "room_session": self._room_session if self._in_room() else None,
                "source_offset": self.source_offset, "substitute": bool(self._substitute_path(it)),
                "hall": self._has_hall(), "art": self._has_hall() and self._room_art is not None,
                "owner": self.owner, "control_mode": self.control_mode,
                "owner_reconnecting": self._in_room() and getattr(self, "_owner_reconnecting", False),
                "is_host": self.owner == self.my_name, "can_control": self._can_control(),
                "trash_count": len(self._room_trash),
                "transport": self._transport,
                "hosting": self.local_server is not None and self._in_room(), "ended": self._ended,
                "osd_chat": self._osd_chat, "room": self.room_name, "me": self.my_name, "named": self._named, "ready": self.ready,
                "catchup": dict(self._review) if self._review and self.private and self._in_room() else None,
                "replay": bool(self.private and self._in_room() and self._same_video()),
                "boost": self._hold is not None, "nitro": self._nitro_status(),
                "ballot": self._ballot if self._in_room() else None,
                "spire": self._spire if self._in_room() else None,
                "coop": (self._coop or None) if self._in_room() else None,
                "spotlight": self._light_snapshot(),
                "pulse": bool(self._pulse_capable and self._in_room()),
                "laser": bool(self._interactions and self._in_room()),
                "dub": bool(self._interactions and self._in_room()),
                "party": bool(self._party and self._in_room()),
                "countdown_available": bool(self._launch_capable and self._in_room()),
                "countdown": self._countdown_view(),
                "intermission": self._rest_view(),
                "bingo": self._bingo if self._in_room() else None,
                "spoiler": bool(self._spoilers and self._in_room()),
                "auto_wait": self._auto_wait if self._in_room() else None,
                "episode_available": bool(self._episode_offer and self._missing_now() and self._in_room()),
                "afterglow": social.summary(self._afterglow) if self._in_room() else None,
                "chain": social.summary(self._chain) if self._in_room() else None,
                "private": self.private and self._in_room(), "members": members,
                "waiting": bool(self.waiting and it and self._in_room()),
                "loading": self.loading is not None or self.lookup.play is not None,
                "title": title, "count": len(self.items),
                "current": None if it is None else {"id": it["id"], "kind": it.get("kind"), "label": title,
                                                    "uri": it.get("uri")},
                "playback": None if it is None else {"live": live,
                                                     "room_pos": round(self._room_position(), 3),
                                                     "paused": self.rs["paused"], "pos": round(self._expected(), 3),
                                                     "ended": bool(not live and self.rs.get("ended") and self._on_current()
                                                                   and not self.waiting),
                                                     "rev": self.rs["rev"], "rate": 1.0 if live else self.rs.get("rate", 1.0),
                                                     "ts": round(time.time(), 3)},
                "missing": {"id": it["id"], "label": title} if it and self._missing_now() else None,
                "untrusted": None if pending is None else {"id": pending["id"], "host": host_of(pending["uri"]),
                                                           "label": desktop_label(pending),
                                                           "confirmation": pending.get("confirmation")},
                "failed": failed}

    def _changed(self):
        """Tell the entries, but only when there is news."""
        st = self.get_ui_state()
        play = st["playback"]
        # Compare values directly. Clock progress and small lag fluctuations
        # must not cause a broadcast, nor should rounding affect the event.
        key = dict(st, rev=self.rs["rev"], playback=play and (play["paused"], play["ended"], play["live"]),
                   members=[dict(m, lag=None if m["lag"] is None else round(m["lag"] * 2))
                            for m in st["members"]])
        # The desktop counts down locally. Don't resend a whole card on
        # every position sample while the only change is a few milliseconds.
        if st["countdown"]:
            key["countdown"] = dict(st["countdown"], remaining_ms=0)
        if st["intermission"]:
            key["intermission"] = dict(st["intermission"], remaining_ms=0)
        if key != self._sent_state:
            self._sent_state = key
            self.ctx.emit_plugin_event("room_updated", st)

    def _list_changed(self, title_update=None):
        self._playlist_rev += 1
        page = self._playlist_page()
        if title_update:
            page["title_update"] = {"id": title_update["id"], "title": desktop_label(title_update)}
        self.ctx.emit_plugin_event("playlist_updated", page)

    def _set_trash(self, items):
        self._room_trash = items
        self._trash_rev += 1
        self.ctx.emit_plugin_event("trash_updated", self._trash_page({}))

    def _chat_entry(self, kind, sender, text):
        entry = {"kind": kind, "from": sender, "text": text, "ts": int(time.time())}
        self._chat_log.append(entry)
        del self._chat_log[:-CHAT_LOG]
        self.ctx.emit_plugin_event("chat", entry)
