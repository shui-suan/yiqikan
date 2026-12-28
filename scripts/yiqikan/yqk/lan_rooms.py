"""Opt-in, passive room discovery for the desktop. Advertisements are untrusted.

The host sends only on the interface bound to its room. Guests briefly listen
for our application group. No port probes, reply packets or dialing on receipt.
"""
from __future__ import annotations

import asyncio
from functools import cache
import ipaddress
import re
import secrets
import socket
import sys

from .common import APP_VERSION, MAX_NAME, MAX_ROOM, BridgeError, clean_text, decode, encode, now

_GROUP = "239.255.89.113"
_PORT = 47824
_TAG = "yiqikan.nearby.1"
_INTERVAL = 0.7
_WINDOW = 1.8
_MAX_AD = 768
_MAX_ROOMS = 48
_EXPIRY = 45
_NETWORKS = [ipaddress.ip_network(net) for net in
             ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10",
              "25.0.0.0/8", "26.0.0.0/8")]  # including explicitly selected VPN interfaces


def allowed(address):
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError:
        return False
    return isinstance(address, str) and any(ip in block for block in _NETWORKS)


def _overlay(kind, description):
    # Match the Windows host's network picker even on RFC1918 VPNs.
    return kind == 131 or any(word in description.casefold() for word in (
        "easytier", "tailscale", "zerotier", "wireguard", "hamachi",
        "radmin", "wintun", "tap-windows", "netbird"))


@cache
def _adapter_type():
    import ctypes as c

    # Prefixes of IP_ADAPTER_UNICAST_ADDRESS and IP_ADAPTER_ADDRESSES.
    class Unicast(c.Structure):
        pass

    Unicast._fields_ = [("alignment", c.c_uint64), ("next", c.POINTER(Unicast)),
                        ("addr", c.c_void_p), ("length", c.c_int)]

    class Adapter(c.Structure):
        pass

    Adapter._fields_ = [
        ("alignment", c.c_uint64), ("next", c.POINTER(Adapter)),
        ("id", c.c_void_p), ("unicast", c.POINTER(Unicast)), ("unused", c.c_void_p * 4),
        ("description", c.c_wchar_p), ("name", c.c_wchar_p),
        ("mac", c.c_byte * 8), ("properties", c.c_uint32 * 3), ("kind", c.c_uint32)]
    return Adapter


def vpn_addresses():
    """Native local adapter metadata only. Never expose or log adapter names."""
    if sys.platform != "win32":
        return set()
    import ctypes as c

    size = c.c_uint32(16384)
    for _ in range(3):
        if not 0 < size.value <= 8 * 1024 * 1024:
            break
        buf = c.create_string_buffer(size.value)
        result = c.windll.iphlpapi.GetAdaptersAddresses(socket.AF_INET, 0, None, buf, c.byref(size))
        if result == 111:  # ERROR_BUFFER_OVERFLOW, size was updated
            continue
        if result != 0:
            break
        out = set()
        ptr = c.cast(buf, c.POINTER(_adapter_type()))
        while ptr:
            adapter = ptr.contents
            ptr = adapter.next
            if not _overlay(adapter.kind, "%s %s" % (adapter.name, adapter.description)):
                continue
            current = adapter.unicast
            while current:
                entry = current.contents
                current = entry.next
                if entry.addr and entry.length >= 16 and c.c_ushort.from_address(entry.addr).value == socket.AF_INET:
                    out.add(socket.inet_ntoa(c.string_at(entry.addr + 4, 4)))
        return out
    raise BridgeError("NO_NETWORK", "无法核实网卡类型，已取消附近发现，请明确选择组网或使用完整邀请")


def lan_address(found, address):
    """A LAN opt-in does not grant permission to advertise over a VPN."""
    try:
        vpn = vpn_addresses()
    except OSError:
        raise _no_lan() from None
    for row in found:
        candidate = row["address"]
        if (row["kind"] == "lan" and allowed(candidate) and candidate not in vpn
                and (not address or candidate == address)):
            return candidate
    raise BridgeError("NO_NETWORK", "请明确选择局域网 IPv4 网卡，虚拟网卡请切换至组网模式后选择")


def _label(value, limit):
    return (isinstance(value, str) and value and value == clean_text(value, limit)
            and not re.search(r'[<>/\\\x80-\x9f\u2028\u2029]|YQK4-', value, re.I))


def announcement(address, port, room, owner):
    if not allowed(address) or type(port) is not int or not 1 <= port <= 65535:
        raise BridgeError("NO_NETWORK", "附近房间需要局域网或组网 IPv4 网卡")
    if not _label(room, MAX_ROOM) or not _label(owner, MAX_NAME):
        raise BridgeError("BAD_REQUEST", "请检查附近房间名称和昵称，勿填链接、路径或邀请")
    return encode(dict(t=_TAG, address=address, port=port, room=room, owner=owner, version=APP_VERSION))


def parse(packet, source):
    if not 0 < len(packet) <= _MAX_AD or not allowed(source):
        return None
    try:
        ad = decode(packet)
    except (ValueError, UnicodeError, RecursionError):
        return None
    if (ad.keys() != {"t", "address", "port", "room", "owner", "version"} or ad.pop("t") != _TAG
            or ad["address"] != source or type(ad["port"]) is not int or not 1 <= ad["port"] <= 65535
            or not isinstance(ad["version"], str) or not re.fullmatch(r"[0-9]{1,5}(\.[0-9]{1,5}){2}", ad["version"])
            or not _label(ad["room"], MAX_ROOM) or not _label(ad["owner"], MAX_NAME)):
        return None
    return ad


class Beacon:
    """Single-interface, TTL 1. The pairing credential cannot enter the packet."""
    def __init__(self, address, port, room, owner, live):
        self.packet = announcement(address, port, room, owner)
        self.live = live
        self.timer = None
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.bind((address, 0))
            self.sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
            self.sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
            self.sock.setblocking(False)
            self.timer = asyncio.get_running_loop().call_soon(self._tick)
        except Exception:
            self.close()
            raise

    def _tick(self):
        if self.live():
            try:
                self.sock.sendto(self.packet, (_GROUP, _PORT))
            except OSError:
                # A disconnected adapter can recover. Do not fall back to
                # broadcasting on another interface or interrupt playback.
                pass
        self.timer = asyncio.get_running_loop().call_later(_INTERVAL, self._tick)

    def close(self):
        if self.timer:
            self.timer.cancel()
        self.sock.close()


def _no_lan():
    return BridgeError("LAN_UNAVAILABLE", "附近发现暂不可用，请检查组播权限或改用完整邀请")


async def _listen(interfaces):
    loop = asyncio.get_running_loop()
    group = socket.inet_aton(_GROUP)
    rooms = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("", _PORT))
        joined = False
        for address in interfaces:
            try:
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, group + socket.inet_aton(address))
                joined = True
            except OSError:
                continue
        if not joined:
            raise _no_lan()
        sock.setblocking(False)
        deadline = now() + _WINDOW
        # Cap both work and serialized result size, even with unsolicited UDP.
        for _ in range(512):
            remaining = deadline - now()
            if remaining <= 0:
                break
            try:
                packet, sender = await asyncio.wait_for(loop.sock_recvfrom(sock, _MAX_AD + 1), remaining)
            except asyncio.TimeoutError:
                break
            except OSError as err:
                if getattr(err, "winerror", None) == 10040:  # WSAEMSGSIZE
                    continue
                raise
            ad = parse(packet, sender[0])
            if ad:
                # Only use public-range VPN sources on that same kind of VPN.
                if sender[0].startswith(("25.", "26.")) and not any(
                        ip.split(".")[0] == sender[0].split(".")[0] for ip in interfaces):
                    continue
                rooms.setdefault((sender[0], ad["port"]), ad)
                if len(rooms) >= _MAX_ROOMS:
                    break
    return list(rooms.values())


class Nearby:
    """Local, volatile handles. Callers cannot supply a destination IP or port."""
    def __init__(self):
        self.beacon = self.pairing = self.task = None
        self.results = {}
        self.until = 0

    def stop(self):
        if self.beacon:
            self.beacon.close()
            self.beacon = None
        if self.pairing:
            self.pairing.revoke()
            self.pairing = None
        if self.task:
            self.task.cancel()
            self.task = None
        self.results.clear()

    def advertise(self, pairing, *args):
        try:
            self.beacon = Beacon(*args)
        except OSError:
            raise _no_lan() from None
        self.pairing = pairing

    def lookup(self, token):
        if not isinstance(token, str) or token not in self.results or now() >= self.until:
            raise BridgeError("STALE_DISCOVERY", "附近房间列表已过期，请重新刷新")
        return self.results[token]

    def discover(self, networks):
        if self.task and not self.task.done():
            raise BridgeError("BUSY", "正在查找附近房间")
        self.results.clear()
        answer = asyncio.get_running_loop().create_future()

        def finished(job):
            # stop() may run before the task even starts. The bridge expects
            # errors as results, including for a cancelled lookup.
            if job.cancelled() or self.task is not job:
                result = BridgeError("CANCELLED", "已取消查找附近房间")
            else:
                result = _no_lan() if job.exception() else job.result()
            if not answer.done():
                answer.set_result(result)

        self.task = asyncio.create_task(self._refresh(networks))
        self.task.add_done_callback(finished)
        return answer

    async def _refresh(self, networks):
        try:
            found = await asyncio.to_thread(networks)
            addresses = list(dict.fromkeys(row["address"] for row in found if allowed(row["address"])))[:16]
            if not addresses:
                return BridgeError("NO_NETWORK", "未找到适用的局域网或组网 IPv4 网卡，请改用完整邀请")
            offers = await _listen(addresses)
        except asyncio.CancelledError:
            return BridgeError("CANCELLED", "已取消查找附近房间")
        except BridgeError as exc:
            return exc
        except OSError:
            return _no_lan()
        self.until = now() + _EXPIRY
        self.results = {secrets.token_hex(12): ad for ad in offers}
        return {"rooms": [dict(row, id=token) for token, row in self.results.items()], "expires_in": _EXPIRY}
