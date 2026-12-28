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
from yqk import history, queue_store as queue


async def loaded(app, count):
    await app.until("""!!q('.lib-results:not([aria-busy])') &&
        document.querySelectorAll('.lib-row').length === %s""" % count, 5)


async def step(app, action, count):
    await click(app, '[data-lib="%s"]' % action)
    await loaded(app, count)


async def search(app, value, count):
    await change(app, ".lib-find input", value, "input")
    await loaded(app, count)


async def filter_history(app):
    await click(app, "[data-act=toggle-history]")
    await app.until("!!q('.hist-find input') && document.querySelectorAll('[data-drag-scope=history]').length===50", 6)
    rows = "document.querySelectorAll('[data-drag-scope=history]:not([hidden])')"
    for word, count in (("private-query", 0), ("media/", 0), ("ＳｙｎｃＣｈｅｃｋ", 1), ("山海  EXAMPLE", 2)):
        await change(app, ".hist-find input", word, "input")
        assert await app.js(rows + ".length") == count
    assert not await app.js("q('.yqk-history-more').textContent.includes('private-query')")
    assert await app.js("q('[data-act=history-clear]').hidden")
    await change(app, ".hist-find input", "山海", "input")
    await app.js("q('[data-act=dismiss-toast]')?.click()")
    await app.js("q('.hist-find input').focus();q('.yqk-history-more').scrollIntoView({block:'start'})")
    await snap(app, "history")
    await click(app, '[data-drag-scope=history]:not([hidden]) [data-act=history-remove]')
    await app.until(rows + ".length===1 && document.querySelectorAll('[data-drag-scope=history]').length===49", 6)
    assert await app.js("q('.hist-find input').value") == "山海"
    await change(app, ".hist-find input", "", "input")
    assert await app.js(rows + ".length") == 49
    await click(app, "[data-act=toggle-history]")
    print("通过  最近看过全 50 条本地筛选、移除后恢复条件、目录和 URL 参数均不可查")


async def test(app, store, last_id):
    player = await pages(app)
    await app.until('!!q("[data-act=drawer-library]")', 10)
    await app.until("q('.yqk-storage-warning')?.innerText.includes('备份')", 5)
    assert not list(Path(app.data).glob("queue.broken-*.json"))
    await click(app, "[data-act=drawer-library]")
    await loaded(app, 30)
    assert await app.js("document.activeElement===q('.lib-find input')")
    assert await app.js("q('.lib-filters [name=group]').textContent.includes('周末剧场')")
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
    await filter_history(app)
    await app.js("""document.body.focus();document.dispatchEvent(
          new KeyboardEvent('keydown',{key:'f',ctrlKey:true,bubbles:true,cancelable:true}))""")
    await loaded(app, 30)
    await change(app, ".lib-filters [name=group]", "周末剧场")
    await loaded(app, 1)
    assert await app.js("q('.lib-row').dataset.libId") == last_id
    await snap(app, "groups")
    await step(app, "reset", 30)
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
    records[-1]["local_group"] = "周末剧场"
    last = store.add(records)["ids"][-1]
    entries = []
    for i in range(50):
        item = history.item_for(str(movie) if i == 49 else "https://example.org/%d?private-query=test" % i)
        key = history.key_of(item)
        title = ("山海之间 · 潮起", "山海之间 · 林深")[i - 47] if i in (47, 48) else "森林之声 · 第 %d 集" % (49 - i)
        entries.append(dict(item, id=history.id_of(key), key=key, updated=2000 - i,
                            pos=53 + i * 17, dur=1500, done=False, title=title))
    queue.write_json(history.History(app.data).path, dict(v=1, items=entries))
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
