"""Bounded, dependency-free PNG reader shared by the importer, client and room.

The bridge and the room both have 64 KiB lines. One base64 image plus its
envelope fits without changing the limits for playback, chat or playlists.
No filenames, ancillary text, EXIF, APNG frames or executable content.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import re
import struct
import zlib

from .common import BridgeError

MAX_BYTES = 40 * 1024
MAX_INPUT = 45 * 1024
PNG = b"\x89PNG\r\n\x1a\n"
KEEP = {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"}


def invalid(message="形象图需要有效的透明 PNG"):
    raise BridgeError("INVALID_AVATAR", message)


def identifier(data):
    return hashlib.sha256(data).hexdigest()[:32]


def valid_id(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{32}", value) is not None


def dimensions(w, h):
    rows = 4 if 2 * h < 5 * w else 12
    if w % 3 or h % rows or not 24 <= w // 3 <= 96 or not 24 <= h // rows <= 128:
        invalid("形象图应为 3 列、4 或 12 行，每格宽 24–96、高 24–128 像素")
    return rows


def _unfilter(line, previous, n, kind):
    if kind == 0:
        return
    if kind == 1:
        for i in range(n, len(line)):
            line[i] = (line[i] + line[i - n]) & 255
    elif kind == 2:
        for i, up in enumerate(previous):
            line[i] = (line[i] + up) & 255
    elif kind in (3, 4):
        for i, up in enumerate(previous):
            left = line[i - n] if i >= n else 0
            if kind == 3:
                predictor = (left + up) // 2
            else:
                corner = previous[i - n] if i >= n else 0
                a, b = abs(up - corner), abs(left - corner)
                c = abs(left + up - 2 * corner)
                predictor = left if a <= b and a <= c else up if b <= c else corner
            line[i] = (line[i] + predictor) & 255
    else:
        invalid()


def _chunk(kind, data):
    payload = kind + data
    return struct.pack(">I", len(data)) + payload + struct.pack(">I", binascii.crc32(payload))


def _portrait(lines, width, height, rows, depth, colors, edge, first_y):
    """Render a single bounded, static front pose without copying source metadata."""
    w, h = width // 3, height // rows
    scale = min(1, edge / max(w, h))
    out_w, out_h = round(w * scale), round(h * scale)

    def pixel(x, y):
        line = lines[y]
        if colors is None:
            return bytes(line[x * 4:x * 4 + 4])
        bit = x * depth
        return colors[(line[bit // 8] >> (8 - depth - bit % 8)) & ((1 << depth) - 1)]

    # A valid sheet can have empty cells. Try the idle pose before falling
    # back to a cell containing a verified, visible source pixel.
    def render(left, top):
        palette = {bytes(4): 0}
        raw = bytearray()
        for j in range(out_h):
            raw.append(0)
            py = top + (2 * j + 1) * h // (2 * out_h)
            for i in range(out_w):
                color = pixel(left + (2 * i + 1) * w // (2 * out_w), py)
                raw.append(palette.setdefault(color, len(palette)) if color[3] else 0)
        return palette, raw

    palette, raw = render(w, 0)
    if len(palette) == 1:
        x = next(x for x in range(width) if pixel(x, first_y)[3])
        left, top = x // w * w, first_y // h * h
        palette, raw = render(left, top)
        if len(palette) == 1:  # Very sparse sheet, lost to downsampling.
            palette[pixel(x, first_y)] = 1
            raw[(first_y - top) * out_h // h * (out_w + 1) + 1 + (x - left) * out_w // w] = 1

    header = struct.pack(">IIBBBBB", out_w, out_h, 8, 3, 0, 0, 0)
    image = (PNG + _chunk(b"IHDR", header) + _chunk(b"PLTE", b"".join(c[:3] for c in palette))
             + _chunk(b"tRNS", bytes(c[3] for c in palette)) + _chunk(b"IDAT", zlib.compress(raw))
             + _chunk(b"IEND", b""))
    return base64.b64encode(image).decode("ascii")


def _pixels(blocks, width, height, depth, rgba, palette, alpha, preview_edge=0):
    # Check the actual scanlines. A small compressed input must not turn into
    # an unbounded allocation or an expensive animation in the webview.
    stride = width * 4 if rgba else (width * depth + 7) // 8
    size = (stride + 1) * height
    obj = zlib.decompressobj()
    try:
        raw = obj.decompress(b"".join(blocks), size + 1)
    except zlib.error:
        invalid()
    if len(raw) != size or not obj.eof or obj.unused_data or obj.unconsumed_tail:
        invalid()
    previous = bytearray(stride)
    visible = set()
    clear = False
    colors = None
    lines = [] if preview_edge else None
    first_y = None
    if not rgba:
        entries = len(palette) // 3
        colors = [palette[i*3:i*3+3] + bytes([alpha[i] if i < len(alpha) else 255])
                  for i in range(entries)]
    for offset in range(0, size, stride + 1):
        line = bytearray(raw[offset + 1:offset + 1 + stride])
        _unfilter(line, previous, 4 if rgba else 1, raw[offset])
        previous = line
        if lines is not None:
            lines.append(line)
        if rgba:
            used = (line[i:i+4] for i in range(0, stride, 4))
        else:
            if depth == 8:
                indices = set(line)
            else:
                indices = {(line[x // 8] >> (8 - depth - x % 8)) & ((1 << depth) - 1)
                           for x in range(0, width * depth, depth)}
            if max(indices) >= entries:
                invalid("形象图使用了不存在的颜色")
            used = (colors[i] for i in indices)
        for color in used:
            if color[3]:
                visible.add(bytes(color))
                if len(visible) > 64:
                    invalid("请将形象减少到 64 种可见颜色以内")
            else:
                clear = True
        if lines is not None and first_y is None and visible:
            first_y = len(lines) - 1
    if not visible or not clear:
        invalid("请使用透明背景，并至少画出一个角色")
    if lines is not None:
        return _portrait(lines, width, height, dimensions(width, height), depth, colors, preview_edge, first_y)


def clean(data, *, importing=False):
    """Check a PNG. Only a deliberate local import can remove metadata."""
    return _decode(data, importing)[:4]


def _decode(data, importing, preview_edge=0):
    if not isinstance(data, bytes) or len(data) > (MAX_INPUT if importing else MAX_BYTES):
        invalid("形象图不得超过 40 KiB")
    if not data.startswith(PNG):
        invalid()
    out = bytearray(PNG)
    off = len(PNG)
    seen = set()
    palette = alpha = b""
    blocks = []
    for _ in range(128):
        if off + 12 > len(data):
            invalid()
        n, kind = struct.unpack_from(">I4s", data, off)
        end = off + n + 12
        if (end > len(data) or not re.fullmatch(b"[A-Za-z]{4}", kind)
                or binascii.crc32(data[off+4:end-4]) != int.from_bytes(data[end-4:end], "big")
                or (not seen and kind != b"IHDR") or (kind in seen and kind != b"IDAT")):
            invalid()
        part = data[off+8:end-4]
        if kind in KEEP:
            out += data[off:end]
        elif not importing or not kind[:1].islower() or kind in (b"acTL", b"fcTL", b"fdAT"):
            invalid("请使用单张静态 PNG，并先移除图像附带信息")
        off = end
        if kind == b"IHDR":
            if n != 13:
                invalid()
            w, h, depth, color, method, filt, interlace = struct.unpack(">IIBBBBB", part)
            rows = dimensions(w, h)
            rgba = color == 6 and depth == 8
            if method or filt or interlace or not (rgba or color == 3 and depth in (1, 2, 4, 8)):
                invalid("请导出非交错的 8 位 RGBA 或索引色 PNG")
        elif kind == b"PLTE":
            if blocks or not n or n % 3 or n > 3 * (1 << depth):
                invalid()
            palette = part
        elif kind == b"tRNS":
            if rgba or blocks or not 0 < n <= len(palette) // 3:
                invalid()
            alpha = part
        elif kind == b"IDAT":
            if not rgba and not palette:
                invalid()
            blocks.append(part)
        elif kind == b"IEND":
            if n or off != len(data) or not blocks:
                invalid()
            if len(out) > MAX_BYTES:
                invalid("形象图不得超过 40 KiB")
            thumb = _pixels(blocks, w, h, depth, rgba, palette, alpha, preview_edge)
            return bytes(out), w, h, rows, thumb
        if kind in KEEP:
            seen.add(kind)
    invalid()


def inspect(png, *, importing=False, art=None, preview_edge=0):
    if not isinstance(png, str) or len(png) > 4 * (((MAX_INPUT if importing else MAX_BYTES) + 2) // 3):
        invalid("请提供 40 KiB 以内的 PNG 图像")
    try:
        data = base64.b64decode(png, validate=True)
    except (ValueError, binascii.Error):
        invalid()
    if type(preview_edge) is not int or preview_edge not in (0, 40, 48):
        invalid()
    clean_data, w, h, rows, thumb = _decode(data, importing, preview_edge)
    key = identifier(clean_data)
    if art is not None and (not valid_id(art) or art != key):
        invalid("形象编号和图片不一致")
    encoded = base64.b64encode(clean_data).decode("ascii")
    if not importing and encoded != png:
        invalid()
    result = dict(art=key, png=encoded, width=w, height=h, rows=rows)
    if preview_edge:
        result["thumbnail"] = thumb
    return result
