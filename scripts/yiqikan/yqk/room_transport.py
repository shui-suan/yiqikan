"""Desktop invitations and authenticated TLS. No implicit retry in cleartext."""
from __future__ import annotations

import base64
import binascii
import ipaddress
import re
import secrets
import ssl

from .common import MAX_ROOM, BridgeError, clean_text

MODES = ("lan", "vpn", "map", "server")
IDENTITY = "yiqikan-room-4"
NEARBY = "yiqikan-nearby-1"


def port_number(value):
    if isinstance(value, bool) or not re.fullmatch(r"[0-9]{1,5}", str(value)) or not 1 <= int(value) <= 65535:
        raise BridgeError("BAD_PORT", "端口请填 1 至 65535 的整数")
    return int(value)


def endpoint(text):
    """Strict host:port. Brackets are required around IPv6 addresses."""
    raw = text.strip() if isinstance(text, str) else ""
    if raw.lower().startswith("tcp://"):
        raw = raw[6:]
    host, sep, port = raw.rpartition(":")
    bad = BridgeError("BAD_ENDPOINT", "请填写 TCP 地址和端口，例如 watch.example.com:18999")
    if not sep or not host or len(host) > 255 or "%" in host or any(c.isspace() for c in host):
        raise bad
    if host.startswith("[") and host.endswith("]"):
        try:
            ip = ipaddress.IPv6Address(host[1:-1])
        except ValueError:
            raise bad from None
        if ip.is_unspecified or ip.is_multicast or ip.is_link_local:
            raise bad
        host = "[%s]" % ip
    else:
        try:
            host = host.encode("idna").decode("ascii").lower()
        except UnicodeError:
            raise bad from None
        if re.fullmatch(r"[0-9.]+", host):
            try:
                ip = ipaddress.IPv4Address(host)
            except ValueError:
                raise bad from None
            if ip.is_unspecified or ip.is_multicast or ip.is_link_local or ip.is_reserved:
                raise bad
        elif (len(host) > 253 or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
                                    for part in host.split("."))):
            raise bad
    return "%s:%d" % (host, port_number(port))


def _pack(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unpack(text):
    if not re.fullmatch(r"[-_A-Za-z0-9]+", text):
        raise ValueError
    result = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if _pack(result) != text:
        raise ValueError
    return result


def new_key():
    return _pack(secrets.token_bytes(32))


def key_bytes(code):
    try:
        if not isinstance(code, str) or len(code) != 43:
            raise ValueError
        value = _unpack(code)
        if len(value) == 32:
            return value
    except (ValueError, binascii.Error):
        pass
    raise BridgeError("BAD_KEY", "连接码无效，请复制独立服务端连接码文件中的完整一行")


def invite(mode, address, code, room):
    if mode not in MODES or not room:
        raise BridgeError("BAD_INVITATION", "房间信息不完整")
    key_bytes(code)
    return "YQK4-%s %s %s %s" % (mode, endpoint(address), code, _pack(room.encode("utf-8")))


def read_invite(text):
    try:
        tag, address, code, encoded = text.split()
        mode = tag[5:]
        if not tag.startswith("YQK4-") or mode not in MODES or len(encoded) > 344:
            raise ValueError
        room = _unpack(encoded).decode("utf-8")
        if not room or clean_text(room, MAX_ROOM) != room:
            raise ValueError
        key_bytes(code)
        return mode, endpoint(address), code, room
    except (ValueError, AttributeError, BridgeError, binascii.Error):
        raise BridgeError("BAD_INVITATION", "邀请不完整，请复制以 YQK4 开头的整行邀请") from None


def _tls(server):
    if not getattr(ssl, "HAS_PSK", False) or not getattr(ssl, "HAS_TLSv1_3", False):
        raise BridgeError("TLS_UNAVAILABLE", "加密房间需要带 TLS-PSK 的 Python 3.13 或更高版本")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    if server:
        ctx.num_tickets = 0
    return ctx


def context(code, server=False, *, nearby=None):
    """The original 256-bit invitation stays valid, independent of opt-in discovery."""
    ctx = _tls(server)
    key = key_bytes(code)
    if server:
        def select(identity):
            if identity == IDENTITY:
                return key
            if identity == NEARBY and nearby is not None:
                return nearby.key
            return b""
        ctx.set_psk_server_callback(select)
    else:
        # No CA store is loaded. Retain CERT_REQUIRED and verify PSK use on connect.
        ctx.set_psk_client_callback(lambda hint: (IDENTITY, key))
    return ctx


class NearbyKey:
    """A second PSK only issued at the host's request. Never derive a PSK from a PIN."""
    key = b""

    def issue(self):
        if not self.key:
            self.key = secrets.token_bytes(16)
        return _pack(self.key)

    def revoke(self):
        self.key = b""


def nearby_client(code):
    if isinstance(code, str) and len(code.strip()) == 22:
        try:
            key = _unpack(code.strip())
        except (ValueError, binascii.Error):
            pass
        else:
            if len(key) == 16:
                ctx = _tls(False)
                ctx.set_psk_client_callback(lambda hint: (NEARBY, key))
                return ctx
    raise BridgeError("BAD_KEY", "请向房主索取本次房间的 22 位附近加入码")
