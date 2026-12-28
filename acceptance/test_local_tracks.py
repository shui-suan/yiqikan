"""Headless mpv. Check decoded cues, track defaults and per-file recall across a restart."""
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from test_room_stall import client, Server, submit, until
from test_tracks import bilingual, CHECK_VIDEO
from yqk import danmaku, track_preferences
from yqk.bridge import Bridge
from yqk.common import BridgeError


def srt(text):
    return "1\n00:00:00,500 --> 00:00:06,000\n" + text + "\n"


async def open_paused(b, path):
    await submit(b, "open", input=str(path))
    await until(lambda: b.frame_ready)
    await b.mpv.set("pause", True)


async def cue(b, expected, overlay=False):
    m = b.mpv
    await m.command("seek", 2, "absolute+exact")
    for _ in range(40):
        await asyncio.sleep(.05)
        actual = await m.get("sub-text")
        if actual == expected and (not overlay or "Moving" in (await m.get("secondary-sub-text") or "")):
            break
    else:
        raise AssertionError((expected, actual))
    if overlay:
        assert await m.get("secondary-sub-delay") == 0


async def add(b, path, **extra):
    state = await submit(b, "control.subtitle_file", entry=b.entry, path=str(path), **extra)
    selected, = [t for t in state["tracks"] if t["selected"]]
    assert selected["local_title"] == path.name and str(state).count(path.name) == 1
    assert path.parent.name not in str(state) and "yqk-sub-" not in str(state)
    return state


async def check_captions(b, root):
    ass = root / "overlay.ass"
    ass.write_text(danmaku.to_ass([(0, 1, 25, 0xff00ff, "Moving")], size=60, opacity=1)[0], encoding="utf-8-sig")
    await b.set_overlay("danmaku/danmaku", str(ass), "弹幕")
    secondary = await b.mpv.get("secondary-sid")
    for i, (codec, encoding, text, suffix) in enumerate([
            ("gbk", "GB18030", "简体中文旧字幕", "srt"), ("gb18030", "GB18030", "四字节𠀀测试", "srt"),
            ("cp950", "Big5", "繁體中文測試", "vtt"), ("cp932", "Shift-JIS", "日本語の字幕です", "ass"),
            ("gbk", "GB18030", "歌词测试", "lrc"), ("cp950", "Big5", "繁體字幕", "ssa"),
            ("utf-16-le", "UTF-16LE", "你好世界", "srt"), ("utf-16-be", "UTF-16BE", "中文字幕", "srt"),
            ("utf-8-sig", "UTF-8", "UTF-8 原件", "srt")]):
        path = root / ("私人字幕%d." % i + suffix)
        if suffix == "vtt":
            data = "WEBVTT\n\n00:00:00.500 --> 00:00:06.000\n" + text + "\n"
        elif suffix == "ass":
            data = danmaku.to_ass([(0, 1, 25, 0xffffff, text)], size=60, opacity=1)[0]
        elif suffix == "ssa":
            data = ("[Script Info]\nScriptType: v4.00\n\n[Events]\n"
                    "Format: Marked, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
                    "Dialogue: Marked=0,0:00:00.50,0:00:06.00,Default,,0,0,0,," + text + "\n")
        elif suffix == "lrc":
            data = "[00:00.50]" + text + "\n[00:06.00]End\n"
        else:
            data = srt(text)
        raw = data.encode(codec)
        path.write_bytes(raw)
        result = await add(b, path)
        assert result["encoding"] == encoding and result["converted"] == (encoding != "UTF-8")
        assert len(result["tracks"]) == i + 3
        assert (await add(b, path))["tracks"] == result["tracks"]
        assert await b.mpv.get("secondary-sid") == secondary
        await cue(b, text, overlay=True)
        assert path.read_bytes() == raw
        print("ok  %s %s -> %s, cue %s, original intact, secondary unchanged" % (suffix, codec, encoding, text))

    # This particular Big5 byte sequence can also be decoded as GB18030.
    ambiguous = root / "private-ambiguous.srt"
    ambiguous.write_bytes(srt("繁體中文").encode("big5"))
    wrong = await add(b, ambiguous, encoding="GB18030")
    assert wrong["encoding"] == "GB18030"
    old = await b.mpv.get("sid")
    tmp = Path(b._caption_files[old].path)
    assert tmp.exists()
    right = await submit(b, "control.subtitle", entry=b.entry, id=old, encoding="Big5")
    assert right["encoding"] == "Big5" and len(right["tracks"]) == len(wrong["tracks"])
    assert [t.get("local_title") for t in right["tracks"] if t["selected"]] == [ambiguous.name]
    assert not tmp.exists()
    await cue(b, "繁體中文", overlay=True)
    for options in ({"id": secondary, "encoding": "Big5"}, {"id": await b.mpv.get("sid"), "encoding": "UTF-8"}):
        try:
            await submit(b, "control.subtitle", entry=b.entry, **options)
        except BridgeError as exc:
            assert exc.code in ("BAD_REQUEST", "INVALID_SUBTITLE")
        else:
            raise AssertionError("a bad encoding or the overlay was accepted")
    await cue(b, "繁體中文", overlay=True)
    print("ok  explicit encoding correction replaced one track and removed its previous copy")


async def exercise(root, server):
    class LocalBridge(Bridge):
        def __init__(self, *args, **kw):
            super().__init__(*args, **dict(kw, data_dir=str(root / "profile")))

    def player(name):
        return client(root, name, server.port, bridge=LocalBridge,
                      extra=("--aid=auto", "--ao=null", "--sub-auto=no"))

    movie, other = root / "片源甲.mkv", root / "片源乙.mkv"
    async with player("first") as (b, _):
        await open_paused(b, CHECK_VIDEO)
        frame = root / "frame.jpg"
        await b.mpv.command("screenshot-to-file", str(frame), "video")
        clip = bilingual(frame.read_bytes())
        for path in (movie, other):
            path.write_bytes(clip)
            path.with_suffix(".en.srt").write_text(srt("English"), encoding="utf-8")
            path.with_suffix(".zh.srt").write_bytes(srt("中文外挂字幕").encode("gbk"))
        await open_paused(b, movie)
        await check_captions(b, root)
        await b.clear_overlay("danmaku/danmaku")
        await submit(b, "control.audio_track", entry=b.entry, id=2)
        await submit(b, "control.audio_delay", entry=b.entry, step=-.1)
        state = await submit(b, "control.subtitles")
        sid = next(t["id"] for t in state["tracks"] if t["language"] == "en")
        second = next(t["id"] for t in state["tracks"] if t["language"] == "zh")
        await submit(b, "control.subtitle", entry=b.entry, id=sid)
        await submit(b, "control.secondary_subtitle", entry=b.entry, id=second)
        await submit(b, "control.subtitle", entry=b.entry, delay=.35)
        await submit(b, "control.subtitle", entry=b.entry, visible=False)
        await submit(b, "control.track_preferences", audio="ja", subtitle="zho")
        assert await b.mpv.get("aid") == 2 and await b.mpv.get("sub-delay") == .35
        assert await b.mpv.get("audio-delay") == -.1 and await b.mpv.get("secondary-sid") == second
        copies = [Path(c.path) for c in b._caption_files.values() if c.folder]
        assert copies and all(p.exists() for p in copies)
        await open_paused(b, other)
        assert not any(p.exists() for p in copies)
        assert await b.mpv.get("aid") == 1 and await b.mpv.get("sub-delay") == 0
        assert await b.mpv.get("audio-delay") == 0 and not await b.mpv.get("secondary-sid")
        assert await b.mpv.get("sub-visibility") is True
        await cue(b, "中文外挂字幕")
        state = await submit(b, "control.subtitles")
        assert state["encoding"] == "GB18030" and state["converted"] and len(state["tracks"]) == 2
        print("ok  next episode used preferred languages, reset both delays, dropped secondary and cleaned copies")
        auto = Path(b._caption_files[await b.mpv.get("sid")].path)
        assert auto.exists()
    assert not auto.exists()
    async with player("private") as (b, _):
        b.history.enabled = False
        profile = root / "profile" / track_preferences.FILENAME
        previous = profile.read_bytes()
        await b.mpv.set("audio-delay", .125)  # player baseline should also survive a temporary edit
        await open_paused(b, movie)
        assert await b.mpv.get("audio-delay") == .125 and not await b.mpv.get("secondary-sid")
        await cue(b, "中文外挂字幕")
        state = await submit(b, "control.subtitles")
        second = next(t["id"] for t in state["tracks"] if t["language"] == "en")
        await submit(b, "control.secondary_subtitle", entry=b.entry, id=second)
        await submit(b, "control.audio_delay", entry=b.entry, step=.05)
        assert await b.mpv.get("audio-delay") == .175 and await b.mpv.get("secondary-sid") == second
        await open_paused(b, other)
        assert await b.mpv.get("audio-delay") == .125 and not await b.mpv.get("secondary-sid")
        assert profile.read_bytes() == previous
        print("ok  history disabled ignored saved choices, preserved player baseline and left profile unchanged")
    async with player("restart") as (b, _):
        assert await submit(b, "control.track_preferences") == {"audio": "ja", "subtitle": "zho"}
        await open_paused(b, movie)
        assert await b.mpv.get("aid") == 2 and await b.mpv.get("sub-delay") == .35
        assert (await submit(b, "control.audio_delay", entry=b.entry))["delay"] == -.1
        assert await b.mpv.get("sub-visibility") is False
        await submit(b, "control.subtitle", entry=b.entry, visible=True)
        await cue(b, "English")
        assert await b.mpv.get("secondary-sub-text") == "中文外挂字幕"
        try:
            await b.set_overlay("danmaku/danmaku", str(root / "overlay.ass"), "弹幕")
        except BridgeError as exc:
            assert exc.code == "SUBTITLE_BUSY"
        else:
            raise AssertionError("restored secondary was replaced by danmaku")
        print("ok  restart restored audio track, -100 ms audio, +350 ms hidden caption and second cue, blocked overlay")
        await submit(b, "control.secondary_subtitle", entry=b.entry, id=None)
        await submit(b, "control.audio_delay", entry=b.entry, reset=True)
        external = root / "private-ambiguous.srt"
        await add(b, external, encoding="Big5")
        await submit(b, "control.subtitle", entry=b.entry, delay=-.2)
        await open_paused(b, other)
        await open_paused(b, movie)
        assert await b.mpv.get("sub-delay") == 0
        assert await b.mpv.get("audio-delay") == 0 and not await b.mpv.get("secondary-sid")
        print("ok  explicit secondary off and audio sync reset persisted across a reload")
        state = await add(b, external)
        assert state["delay"] == -.2 and state["encoding"] == "Big5"
        await cue(b, "繁體中文")
        second = next(t["id"] for t in state["tracks"] if t["language"] == "en")
        await submit(b, "control.secondary_subtitle", entry=b.entry, id=second)
        await submit(b, "control.audio_delay", entry=b.entry, step=.05)
        data = (root / "profile" / track_preferences.FILENAME).read_text(encoding="utf-8")
        assert track_preferences.valid_settings(json.loads(data))
        row = json.loads(data)["items"][0]
        assert row["audio_delay"] == .05 and row["secondary"]["id"] == second
        for marker in ("private", "sensitive", "片源", "字幕", "UTF-16", "yqk-sub-", ".mkv", ".srt"):
            assert marker not in data
        await submit(b, "control.track_preferences", clear=True)
        await open_paused(b, movie)
        assert await b.mpv.get("aid") == 1 and await b.mpv.get("sub-delay") == 0
        assert await b.mpv.get("audio-delay") == 0 and not await b.mpv.get("secondary-sid")
        await cue(b, "中文外挂字幕")
        print("ok  manual re-add restored -200 ms, opaque profile, clear kept language defaults")
        await subfolders(b, root, movie, other)


async def subfolders(b, root, movie, other):
    subs, subtitles = root / "Subs", root / "Subtitles"
    subs.mkdir()
    subtitles.mkdir()
    episode = root / "剧集 EP1.mkv"
    episode.write_bytes(movie.read_bytes())
    zh = subs / "剧集 EP1.chs.srt"
    jp = subtitles / "剧集 EP1.jpn.srt"
    zh_raw = srt("中文外挂字幕").encode("gbk")
    jp_raw = srt("日本語の字幕です").encode("cp932")
    zh.write_bytes(zh_raw)
    jp.write_bytes(jp_raw)
    (subs / "剧集 EP10.chs.srt").write_bytes(zh_raw)
    (subtitles / "剧集 EP1.en.srt").write_bytes(b"#EXTM3U\nhttps://example.invalid")
    await submit(b, "control.track_preferences", subtitle="")
    await open_paused(b, episode)
    state = await submit(b, "control.subtitles")
    assert len(state["tracks"]) == 2 and state["encoding"] == "GB18030"
    assert {t["local_title"] for t in state["tracks"]} == {zh.name, jp.name}
    assert root.name not in str(state) and str(state).count("剧集") == 2
    assert "caption.srt" not in str(state) and "yqk-sub-" not in str(state)
    await cue(b, "中文外挂字幕")
    second = next(t for t in state["tracks"] if t["language"] == "jpn")
    assert second["encoding"] == "Shift-JIS" and second["converted"]
    primary = next(t["id"] for t in state["tracks"] if t["selected"])
    state = await submit(b, "control.subtitle", entry=b.entry, id=second["id"], encoding="Shift-JIS")
    second = next(t for t in state["tracks"] if t["selected"])
    await submit(b, "control.subtitle", entry=b.entry, id=primary)
    await submit(b, "control.secondary_subtitle", entry=b.entry, id=second["id"])
    await cue(b, "中文外挂字幕")
    assert await b.mpv.get("secondary-sub-text") == "日本語の字幕です"
    await open_paused(b, other)
    episode.with_suffix(".en.srt").write_text(srt("English"), encoding="utf-8")
    await open_paused(b, episode)
    state = await submit(b, "control.subtitles")
    assert len(state["tracks"]) == 3
    assert [t["local_title"] for t in state["tracks"] if t["secondary"]] == [jp.name]
    assert b._caption_files[state["secondary_id"]].requested == "Shift-JIS"
    await cue(b, "中文外挂字幕")
    assert await b.mpv.get("secondary-sub-text") == "日本語の字幕です"
    print("ok  dual captions followed original files across reordered snapshots, preserved secondary encoding")
    await submit(b, "control.secondary_subtitle", entry=b.entry, id=None)
    assert len((await add(b, jp))["tracks"]) == 3
    await submit(b, "control.subtitle", entry=b.entry, delay=.3)
    await open_paused(b, other)
    await open_paused(b, episode)
    state = await submit(b, "control.subtitles")
    assert state["secondary_id"] is None
    assert len(state["tracks"]) == 3 and state["encoding"] == "Shift-JIS" and state["delay"] == .3
    await cue(b, "日本語の字幕です")
    assert zh.read_bytes() == zh_raw and jp.read_bytes() == jp_raw
    print("ok  Subs + Subtitles: GBK and Shift-JIS dual captions, no EP10, no duplicate, remembered after reorder")


async def main(root):
    server = Server()
    await server.start(host="127.0.0.1", port=0)
    try:
        await exercise(root, server)
    finally:
        await server.stop()


if __name__ == "__main__":
    with TemporaryDirectory(prefix="yqk-local-tracks-") as temp:
        asyncio.run(main(Path(temp)))
