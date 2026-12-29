"""Opt-in local episode pairing. The room never chooses a path or starts playback."""
from __future__ import annotations

import os
import re
import secrets
import threading
import time
import unicodedata
from typing import NamedTuple

from .common import MAX_NAME, BridgeError, bare_filename, clean_text
from .local_inputs import checked_file
from .local_video import MAX_ENTRIES, VIDEO_EXTENSIONS, _checked, long_local_path
from .next_episode import _MARKED, episode

OFFER_SECONDS = 300
_MAX_GROUPS = 512
_SERIES = re.compile(r"[0-9a-f]{16}")
_EXTRA = re.compile(r"(?:^|[\W_])(?:ova|oad|sp|pv|op|ed|extra|trailer|special)(?![a-z])|花絮|预告|番外")
_TAG = re.compile(r"[\[(](?:[0-9a-f]{8}|[0-9]{3,4}p|[hx]\.?26[45]|av1|hevc|4k|bdrip|web-dl)[\])]$")
_RANGE = re.compile(r"\s*[集话話]?\s*(?:[-–—+~&至.、到]|and|to)\s*(?!\d{3,4}p)\d")
_SEASON = re.compile(r"(?<![a-z])(?:s|season[ ._-]*)\d{1,3}(?![0-9a-z])")


def _number(name):
    if not bare_filename(name):
        return None
    stem, ext = os.path.splitext(name)
    if ext.lower() not in VIDEO_EXTENSIONS:
        return None
    stem = unicodedata.normalize("NFKC", stem).casefold().strip()
    if (re.fullmatch(r"(?:cc)?tv[ ._-]*\d+\+?", stem)
            or re.fullmatch(r"(?:本机影片\s*)?#[0-9a-f]+", stem)):
        return None
    # Preserve season numbers in the series key rather than reading 第2季 as episode 2.
    stem = re.sub(r"第\s*(\d{1,3})\s*季", r" s\1 ", stem).strip()
    while tag := _TAG.search(stem):
        stem = stem[:tag.start()].rstrip(" .-_")
    marks = list(_MARKED.finditer(stem))
    if len(marks) > 1 or _EXTRA.search(stem):
        return None
    if (marks and _RANGE.match(stem[marks[0].end():])
            or not marks and _SEASON.search(stem)):
        return None
    pair = episode(stem + ext)
    if not pair or not 1 <= pair[1] <= 99999:
        return None
    return pair


def episode_hint(name, series_tokens, *, folder=None):
    """Publisher only. Random per-room group identifiers, never stable title hashes."""
    pair = _number(name)
    if not pair:
        return {}
    key = (os.path.normcase(folder) if folder else "", pair[0])
    if key not in series_tokens:
        if len(series_tokens) >= _MAX_GROUPS:
            return {}
        series_tokens[key] = secrets.token_hex(8)
    return dict(series_id=series_tokens[key], episode=pair[1])


def _room_episode(item):
    if (not isinstance(item, dict) or item.get("kind") != "file"
            or type(item.get("id")) is not int or not 0 < item["id"] < 2 ** 53
            or not bare_filename(item.get("name"))):
        return None
    size = item.get("size")
    if size is not None and (type(size) is not int or not 0 <= size < 2 ** 53):
        return None
    if "series_id" in item or "episode" in item:
        group, number = item.get("series_id"), item.get("episode")
        if (isinstance(group, str) and _SERIES.fullmatch(group)
                and type(number) is int and 1 <= number <= 99999):
            return ("room", group), number
        return None
    # Older rooms may expose a real filename, but a privacy alias or playlist
    # index cannot establish a relationship between two independent files.
    by = item.get("by")
    if not by or clean_text(by, MAX_NAME) != by:
        return None
    pair = _number(item["name"])
    if pair and pair[0] and not re.fullmatch(r"(?:s\d{1,3})?(?:ep(?:isode)?|e|第)", pair[0]):
        return ("plain", by, pair[0]), pair[1]
    return None


class Offer(NamedTuple):
    title: str
    episode: int
    token: str


def _signature(path):
    def stamp(info):
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    info = os.lstat(path)
    if info.st_nlink != 1:
        return None
    if not checked_file(path, VIDEO_EXTENSIONS):
        return None
    after = os.lstat(path)
    # Reject observable edits during header inspection, even on the same inode.
    if after.st_nlink != 1 or stamp(info) != stamp(after):
        return None
    return stamp(after)


class EpisodeMatch:
    """One local choice for one room. File probes run outside the command loop."""

    def __init__(self, session, remote, local, root, stat):
        self._session = session
        self._remote, self._local = remote, local
        self._root, self._stat = root, stat
        self._guard = threading.Lock()
        self._generation = 0
        self._pending = None

    @classmethod
    def bind(cls, session, item, path):
        """Call only after the user has chosen a substitute in the native picker."""
        remote = _room_episode(item)
        if not session or not remote or not _checked(path):
            return None
        try:
            path = long_local_path(path)
            local = _number(os.path.basename(path))
            root = os.path.dirname(path)
            if local and _checked(root, folder=True) and _signature(path):
                return cls(session, remote, local, root, os.lstat(root))
        except (BridgeError, ValueError, OSError):
            pass
        return None

    def invalidate(self):
        """A stale worker must not publish a suggestion after A → B → A."""
        with self._guard:
            self._generation += 1
            self._pending = None
            return self._generation

    def _target(self, session, item):
        remote = _room_episode(item)
        if (session != self._session or not remote or self._remote[0] != remote[0]
                or remote[1] <= self._remote[1]):
            return None
        number = self._local[1] + remote[1] - self._remote[1]
        if number <= 99999:
            return item["id"], item["name"], item.get("size"), number
        return None

    def _same_dir(self):
        return (_checked(self._root, folder=True) and
                os.path.samestat(self._stat, os.lstat(self._root)))

    def _find(self, number):
        """No recursive search, tie breaking, or filesystem path from the network."""
        if not self._same_dir():
            return None
        found = None
        with os.scandir(self._root) as entries:
            for count, entry in enumerate(entries, 1):
                if count > MAX_ENTRIES:
                    return None
                if _number(entry.name) == (self._local[0], number):
                    if found is not None:
                        return None
                    found = entry.name
        if not found or not self._same_dir():
            return None
        path = os.path.join(self._root, found)
        stamp = _signature(path)
        if stamp and self._same_dir():
            return found, stamp
        return None

    def suggest(self, session, item):
        generation = self.invalidate()
        target = self._target(session, item)
        if not target:
            return None
        try:
            found = self._find(target[-1])
        except (OSError, ValueError, BridgeError):
            return None
        if found:
            with self._guard:
                if generation == self._generation:
                    offer = Offer(found[0], target[-1], secrets.token_hex(16))
                    self._pending = (target, found, offer.token, time.monotonic() + OFFER_SECONDS)
                    return offer
        return None

    def confirm(self, session, item, token):
        """Consume an exact offer once. Reject replacements and newly ambiguous matches."""
        target = self._target(session, item)
        with self._guard:
            saved = self._pending
            if not saved or saved[0] != target or not isinstance(token, str) or saved[2] != token:
                return None
            self._pending = None
            generation = self._generation
        try:
            if time.monotonic() > saved[3] or self._find(target[-1]) != saved[1]:
                return None
        except (OSError, ValueError, BridgeError):
            return None
        with self._guard:
            if generation == self._generation and time.monotonic() <= saved[3]:
                return os.path.join(self._root, saved[1][0])
        return None
