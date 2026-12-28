"""One-shot sibling suggestions. Never enumerate a directory supplied by a page."""
import asyncio
import os
import re
import secrets
import unicodedata

from .common import BridgeError, now
from .local_inputs import checked_file
from .local_video import MAX_ENTRIES, VIDEO_EXTENSIONS, _natural_key, _checked
from .queue_store import make_item

_MARKED = re.compile(r"(?:第\s*|(?<![a-z])(?:ep(?:isode)?|e)\s*|(?<=\d)e)([0-9]{1,5})(?![0-9])", re.I)
_PLAIN = re.compile(r"(?<![0-9])([0-9]{1,4})(?![0-9])")


def episode(name):
    stem = unicodedata.normalize("NFKC", os.path.splitext(name)[0]).casefold().strip()
    match = _MARKED.search(stem)
    if not match:
        # Release tags are not episode numbers.
        stem = re.sub(r"(?:[ ._-]*[\[（(【]?(?:\d{3,4}p|[hx]\.?26[45]|av1|hevc|4k)[\]）)】]?)+$", "", stem)
        # A single trailing or leading number, or [02]. Don't mistake years,
        # codec numbers or resolution tags for episode labels.
        numbers = list(_PLAIN.finditer(stem))
        if len(numbers) != 1:
            return None
        match = numbers[0]
        if int(match[1]) >= 1000 or re.search(r"(?:[hx]|[0-9])$", stem[:match.start()]):
            return None
        if stem[match.end():].strip(" .-_]】)") and stem[:match.start()].strip(" .-_[【("):
            return None
    return stem[:match.start(1)].strip(" .-_"), int(match[1])


def suggest(path, engine="mpv"):
    # Use the companion's own video formats and restrictions. Do not suggest
    # an audio file just because the external player could open it.
    extensions = VIDEO_EXTENSIONS
    if engine != "mpv":
        from .remote_players import VIDEO_EXTENSIONS as extensions, validate_media
    path = _checked(path, extensions=extensions)
    if not path:
        return None
    key = episode(os.path.basename(path))
    if not key:
        return None
    folder = os.path.dirname(path)
    try:
        choices = []
        with os.scandir(folder) as entries:
            for count, entry in enumerate(entries, 1):
                if count > MAX_ENTRIES:
                    return None
                if os.path.splitext(entry.name)[1].lower() not in extensions:
                    continue
                other = episode(entry.name)
                if other and other[0] == key[0] and other[1] > key[1]:
                    choices.append((other[1], entry.name))
        # Bound file probes even when a large directory contains many invalid candidates.
        for number, name in sorted(choices, key=lambda pair: (pair[0], _natural_key(pair[1])))[:32]:
            try:
                candidate = checked_file(os.path.join(folder, name), extensions)
                if engine != "mpv":
                    candidate = validate_media(candidate)
                info = os.lstat(candidate)
            except (BridgeError, OSError, ValueError):
                continue
            return candidate, (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns), number
    except (OSError, ValueError):
        pass
    return None


def request(bridge, args):
    entry = args.get("entry")
    token = args.get("token")
    if (type(entry) is not int or set(args) not in ({"entry"}, {"entry", "token"})
            or "token" in args and (not isinstance(token, str) or len(token) != 32)):
        raise BridgeError("BAD_REQUEST", "请用当前影片查询，或确认刚才的下一集")
    if getattr(bridge, "_episode_busy", False):
        raise BridgeError("BUSY", "正在检查下一集")
    path = bridge.m.get("path")

    def current():
        if (bridge.entry != entry or bridge.m.get("path") != path or not path or bridge.loading
                or bridge.is_substitute() or bridge._owned() or not bridge.frame_ready):
            raise BridgeError("STALE_MEDIA", "请在个人播放本机影片时重新查询下一集")

    current()
    bridge._episode_busy = True
    loop = asyncio.get_running_loop()
    reply = loop.create_future()
    previous = getattr(bridge, "_episode_offer", None)
    bridge._episode_offer = None

    async def finish(task):
        bridge._episode_busy = False
        try:
            found = task.result()
            current()
            if token is None:
                result = {"entry": entry, "available": bool(found)}
                if found:
                    label = os.path.basename(found[0]) if bridge._local_names else "下一集"
                    # Both windows can query the same episode without invalidating
                    # the other window's button. Confirmation still consumes it.
                    reuse = (previous and previous[:3] == (entry, path, found)
                             and now() <= bridge._episode_deadline)
                    result.update(token=previous[3] if reuse else secrets.token_hex(16),
                                  title=label, episode=found[2])
                    bridge._episode_offer = (entry, path, found, result["token"])
                    bridge._episode_deadline = now() + 300
                reply.set_result(result)
            elif (not found or previous != (entry, path, found, token)
                  or now() > bridge._episode_deadline or not await bridge._native_entry_matches(entry, path)):
                raise BridgeError("STALE_MEDIA", "下一集已变更，请重新确认")
            else:
                pending = await bridge.play(make_item({"input": found[0]}), "entry:desktop")
                pending.add_done_callback(lambda done: reply.set_result(done.result()))
        except BridgeError as exc:
            reply.set_result(exc)
        except Exception:
            reply.set_result(BridgeError("INVALID_MEDIA", "无法打开下一集"))

    worker = loop.run_in_executor(None, suggest, path, getattr(bridge, "engine", "mpv"))
    worker.add_done_callback(lambda t: bridge.post(finish, t))
    return reply
