"""Packaged panel, real queue and mpv. Uses only the archive's local SyncCheck video."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile

from test_desktop_dual import pages
from test_desktop_room import released, click, rig
from test_desktop_market import change, snap

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import queue_store as queue


async def loaded(app, count):
    await app.until("""!!q('.lib-results:not([aria-busy])') &&
        document.querySelectorAll('.lib-row').length === %s""" % count, 5)


async def step(app, action, count):
    await click(app, '[data-lib="%s"]' % action)
    await loaded(app, count)


async def search(app, value, count):
    await change(app, ".lib-find input", value, "input")
    await loaded(app, count)


async def test(app, store, last_id):
    player = await pages(app)
    await app.until('!!q("[data-act=drawer-library]")', 10)
    await app.until("q('.yqk-storage-warning')?.innerText.includes('备份')", 5)
    assert not list(Path(app.data).glob("queue.broken-*.json"))
    await click(app, "[data-act=drawer-library]")
    await loaded(app, 30)
    assert await app.js("document.activeElement===q('.lib-find input')")
    assert await app.js("q('.lib-results').clientHeight>90 && q('.yqk-library').scrollWidth<=q('.yqk-library').clientWidth+1")
    assert not await app.js("q('.lib-results').innerText.includes('signature')")
    await snap(app, "library")
    await step(app, "next", 30)
    await step(app, "next", 4)
    assert await app.js("q('.lib-row:last-child').dataset.libId") == last_id
    await step(app, "prev", 30)
    await change(app, ".lib-filters [name=status]", "played")
    await loaded(app, 21)
    await change(app, ".lib-filters [name=sort]", "title")
    await loaded(app, 21)
    assert "01" in await app.js("q('.lib-row strong').textContent")
    assert store.load()["items"][-1]["id"] == last_id
    await step(app, "reset", 30)
    # Search the visible basename, never an arbitrary saved title or parent folder.
    await search(app, "SyncCheck", 1)
    assert await app.js("q('.lib-row strong').textContent") == "SyncCheck.mkv"
    await search(app, "media/", 0)
    await search(app, "同步", 0)
    await app.js("""(()=>{let i=q('.lib-find input');i.dispatchEvent(new CompositionEvent('compositionstart'));
        i.value='ＳｙｎｃＣｈｅｃｋ';i.dispatchEvent(new InputEvent('input',{isComposing:true}));})()""")
    await asyncio.sleep(.2)
    assert await app.js("!q('.lib-row')")
    await app.js("q('.lib-find input').dispatchEvent(new CompositionEvent('compositionend'))")
    await loaded(app, 1)
    assert await app.js("q('.lib-row').dataset.libId") == last_id
    print("通过  64 条跨页查找、状态过滤、排序不改原列表、输入法、仅按文件名检索")
    await step(app, "remove", 0)
    assert len(list(Path(app.data).glob("queue.broken-*.json"))) == 1
    await step(app, "trash", 1)
    await step(app, "purge", 1)
    await step(app, "cancel", 1)
    await step(app, "restore", 0)
    await step(app, "queue", 1)
    assert store.load()["items"][-1]["id"] == last_id
    await click(app, "[data-act=drawer-close]")
    await app.js("""document.body.focus();document.dispatchEvent(
          new KeyboardEvent('keydown',{key:'f',ctrlKey:true,bubbles:true,cancelable:true}))""")
    await loaded(app, 30)
    await change(app, ".lib-filters [name=kind]", "file")
    await loaded(app, 1)
    await click(app, '[data-lib="play"]')
    await app.until("last.ready && last.pos>0.1", 12)
    assert rig.u.IsWindowVisible(player.hwnd)
    assert store.load()["current_id"] == last_id
    print("通过  精确移入个人回收站、取消永删、恢复原位、Ctrl+F、原条目真实开播")


async def run(app):
    rig.HOST = app.host_dir
    app.settings["windows"] = "dual"
    app.args = []
    store = queue.QueueStore(app.data)
    movie = Path(app.config).parent / "media/SyncCheck.mkv"
    records = [dict(queue.make_item({"input": "https://example.org/movie/%s?signature=test" % i,
                                     "title": "第 %02d 集 · 自然之声" % i}), played=i % 3 == 1)
               for i in range(63)]
    records.append(queue.make_item({"input": str(movie), "title": "同步校准片"}))
    last = store.add(records)["ids"][-1]
    data = store.load()
    data["items"].append({"kind": "url", "id": "bad", "uri": ["invalid"]})
    queue.write_json(store.path, data)
    await app.start()
    try:
        await test(app, store, last)
    except Exception:
        await snap(app, "library-failure")
        print(await app.js("document.querySelector('#yqk-drawer')?.innerText.slice(0,140)"))
        raise
    finally:
        await app.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-library-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(released(tmp)[1]))
