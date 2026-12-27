"""Synthetic site extractor and real mpv. No public network or browser data."""
from pathlib import Path
import asyncio, os, secrets, subprocess, tempfile, logging, io
from test_room_stall import Bridge, Config, FLAGS, MPV, make_clip, submit, until
from queue_adapter import SRC
from yqk.common import BridgeError

LUA = r"""
local utils=require 'mp.utils'
mp.add_hook('on_load',5,function()
    local path=mp.get_property('path','')
    local edl='!new_stream;!no_clip;!no_chapters;!delay_open,media_type=video,w=640,h=360;test.mkv,length=40'
    if path:find('abcdefghijk') or path:find('123456789ab') then
        mp.set_property('stream-open-filename', 'edl://' .. edl .. ';' .. edl)
        local live = path:find('abcdefghijk') ~= nil
        mp.set_property_native('user-data/mpv/ytdl/json-subprocess-result',
            {status=0, stdout=utils.format_json({is_live=live, token='never-copy-me'})})
    else
        mp.set_property('stream-open-filename', 'no-video-here.mkv')
        local reason = 'This channel is offline'
        if path:find('login_needed') then reason='Sign in to confirm your age' end
        if path:find('region_test') then reason='Not available in your country' end
        mp.msg.error('ERROR: '.. reason .. ' ?token=never-copy-me')
    end
end)
"""


async def verify(root):
    make_clip(root)
    src = (SRC / "scripts/yiqikan/main.lua").read_text(encoding="utf-8")
    hook = src.split("mp.add_hook('on_preloaded', 20", 1)[1].split("\nend)", 1)[0]
    (root / 'ytdl_hook.lua').write_text(LUA + "mp.add_hook('on_preloaded', 20" + hook + "\nend)", encoding="utf-8")
    pipe = (r"\\.\pipe\yiqikan-live-" + secrets.token_hex(8) if os.name == "nt" else str(root / "ipc.sock"))
    proc = subprocess.Popen([MPV, "--no-config", "--load-scripts=no", "--no-terminal", "--vo=null",
                             "--no-audio", "--idle=yes", "--ytdl=no", "--http-proxy=http://127.0.0.1:1",
                             "--script=ytdl_hook.lua", "--input-ipc-server=" + pipe], cwd=root, creationflags=FLAGS)
    cfg = Config(dict(plugins="", trusted_domains="youtube.com,twitch.tv"))
    b = Bridge(pipe, cfg, script_dir=str(root), data_dir=str(root))
    captured = io.StringIO()
    handler = logging.StreamHandler(captured)
    logging.getLogger().addHandler(handler)
    task = asyncio.create_task(b.run())
    events = []
    original = b.emit

    async def capture(event, data):
        events.append((event, data))
        await original(event, data)

    b.emit = capture
    try:
        await until(lambda: task.done() or b.queue is not None and b.mpv.writer and b.activity > 0)
        if task.done():
            task.result()
        for vid, live in (("abcdefghijk", True), ("123456789ab", False)):
            url = "https://www.youtube.com/live/" + vid
            result = await submit(b, "open", input=url, add_to_queue=False)
            assert result["status"] == "loaded", result
            await until(lambda: b.frame_ready)
            fmt = await b.mpv.get("file-format")
            flag = await b.mpv.get("metadata/by-key/ytdl_is_live")
            tracks = (await b._qualities())["tracks"]
            print("YouTube multi-track", fmt, flag, b.playback_state()["live"], len(tracks))
            assert fmt == "multi/edl" and len(tracks) == 2
            assert flag == str(live).lower() and b.playback_state()["live"] is live
        for path, expected in (("sample_offline", "未开播"), ("login_needed", "登录"), ("region_test", "地区")):
            try:
                await submit(b, "open", input="https://www.twitch.tv/" + path, add_to_queue=False)
            except BridgeError as error:
                print("Twitch failure", error.code, error.message)
                assert expected in error.message and "never-copy-me" not in str(error.as_dict())
            else:
                raise AssertionError("offline stream unexpectedly played")
        assert "never-copy-me" not in repr(events) + captured.getvalue()
        print("No raw extractor text in bridge events or logs")
    finally:
        logging.getLogger().removeHandler(handler)
        b.mpv.send_nowait("quit")
        try:
            await asyncio.wait_for(task, 4)
        finally:
            b.mpv.close()
            if proc.poll() is None:
                proc.terminate()
            await asyncio.to_thread(proc.wait, timeout=3)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-live-platform-") as tmp:
        asyncio.run(verify(Path(tmp)))
