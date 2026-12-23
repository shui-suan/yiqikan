"""Exercise v0.9.0 and Test18 with temporary market profiles, never the daily player."""
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import tempfile

from test_desktop_seekbar import HUNTER, NIGHT, WILDS, WAVE, call, install, pages, released, rig
from verify import check_zip


@asynccontextmanager
async def playing(panel, state=None):
    store = Path(panel.data) / "market/installed.json"
    if state is not None:
        store.parent.mkdir(parents=True, exist_ok=True)
        with store.open("xb") as f:
            f.write(state)
    rig.HOST = panel.host_dir
    assert panel.settings["windows"] == "dual"
    panel.args = [str(Path(panel.config).parent / "media/SyncCheck.mkv")]
    try:
        await panel.start()
        player = await pages(panel)
        await panel.until("last.ready && !last.paused && last.pos>0", 9)
        yield player, store
    finally:
        if getattr(panel, "hwnd", None):
            await panel.close()
        elif getattr(panel, "proc", None) and panel.proc.poll() is None:
            panel.proc.terminate()
            panel.proc.wait(timeout=10)


async def run(work):
    prior, current = (Path(os.environ[k]).resolve() for k in ("YQK_PREVIOUS", "YQK_RELEASES"))
    name = "Yiqikan-Win64-UI-%s.zip"
    before, after = check_zip(prior / (name % "Test16")), check_zip(current / (name % "Test18"))
    assert before != after, "需分别提供 v0.9.0 和当前版的离线包"
    print("v0.9.0", before, "Test18", after)
    old, protected = released(work / "old", prior)
    new, _ = released(work / "new", current)
    async with playing(old) as (player, store):
        presets = {}
        for pid, hue in ((NIGHT, 207), (HUNTER, 119)):
            settings = dict(await install(old, pid), hue=hue)
            info = await call(player, "market.detail", id=pid)
            await call(player, "market.configure", id=pid, revision=info["revision"],
                       grants=info["grants"], settings=settings)
            presets[pid] = settings, info["grants"]
    original = store.read_bytes()
    assert json.loads(original)["schema"] == 3

    async def restored(view):
        for pid, (settings, grants) in presets.items():
            info = await call(view, "market.detail", id=pid)
            assert info["enabled"] and info["grants"] == grants and info["settings"] == settings
        await view.until("document.documentElement.style.getPropertyValue('--tint-hue')==='207' && "
                         "q('#yqk-shell').style.getPropertyValue('--bar-hue')==='119'", 4)

    async with playing(new, original) as (player, store):
        await restored(player)
        print("通过  v0.9.0 自定义配色与进度条、启用状态和权限均保留")
        info = await call(new, "market.detail", id=WILDS)
        assert info["manifest"]["defaults"] == WAVE
        await call(new, "market.install", id=WILDS, version=info["manifest"]["version"],
                   grants=["ui.seekbar"], sha256=info["sha256"], revision=info["revision"])
        await player.until("q('#yqk-shell').classList.contains('bar-wave')", 4)
        wave = store.read_bytes()
        assert json.loads(wave)["schema"] == 4
        await call(new, "market.uninstall", id=WILDS)
        await call(new, "market.toggle", id=HUNTER, enabled=True)
        await restored(player)
    compatible = store.read_bytes()
    assert json.loads(compatible)["schema"] == 3
    async with playing(protected, wave) as (player, store):
        assert (await call(player, "market.list"))["issue"] == "NEWER_FORMAT"
    assert store.read_bytes() == wave
    print("通过  v0.9.0 暂停新版插件，保留格式 4 存档且播放正常")
    rollback = released(work / "return", prior)[0]
    async with playing(rollback, compatible) as (player, store):
        await restored(player)
    print("通过  卸载波浪插件并重新启用原进度条后，旧版双窗恢复原主题和进度条")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-presets-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(Path(tmp)))
