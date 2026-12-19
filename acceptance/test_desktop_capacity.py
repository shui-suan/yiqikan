"""Large room and private lists using an isolated dual package and loopback TLS server."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile

from test_desktop_dual import pages
from test_desktop_room import released, action, click, rig
from test_desktop_market import snap

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk import queue_store, room_transport as transport
from yqk.server import Server, Room


def item(i):
    return dict(id=i, kind="url", title="本机回归 %03d" % i, by="同伴",
                uri="https://example.org/local/%s?test=%s" % (i, "x" * 1480))


async def more(page, selector, rows, count):
    for _ in range(12):
        if await page.js("document.querySelectorAll(%s).length" % json.dumps(rows)) == count:
            break
        await page.until("!!q(%s)?.offsetWidth" % json.dumps(selector), 3)
        old = await page.js("document.querySelectorAll(%s).length" % json.dumps(rows))
        await page.js("q(%s).scrollIntoView({block:'center'})" % json.dumps(selector))
        await click(page, selector)
        await page.until("document.querySelectorAll(%s).length>%s" % (json.dumps(rows), old), 4)
    ids = await page.js("""[...document.querySelectorAll(%s)].map(r=>r.dataset.rowId||r.dataset.trashId)""" %
                        json.dumps(rows))
    assert len(set(ids)) == len(ids) == count, len(ids)
    assert not await page.js("!!q(%s)" % json.dumps(selector))
    return ids


async def run(app):
    rig.HOST = app.host_dir
    app.settings["windows"] = "dual"
    app.args = []
    store = queue_store.QueueStore(app.data)
    records = [queue_store.make_item({"input": item(i)["uri"], "title": "私人 %03d" % i})
               for i in range(120)]
    private_ids = store.add(records)["ids"]
    store.clear()
    private_ids2 = store.add([queue_store.make_item({"input": item(i)["uri"]}) for i in range(70)])["ids"]

    server, room = Server(), Room("分页测试")
    room.items = [item(i) for i in range(1, 107)]
    room.trash = [(i - 1, item(i)) for i in range(107, 213)]
    room.next_id = 213
    server.rooms[room.name] = room
    key = transport.new_key()
    await server.start("127.0.0.1", 0, tls=transport.context(key, server=True))
    invitation = transport.invite("server", "127.0.0.1:%d" % server.port, key, room.name)
    await app.start()
    try:
        player = await pages(app)
        await action(app, "drawer-join")
        await app.js("""const form=q('#yqk-form-join');
          form.querySelector('#yqk-join-nick').value='观众';
          form.querySelector('#yqk-join-invite').value=%s;
          form.requestSubmit()""" % json.dumps(invitation))
        await app.until("room.connected && room.count===106", 10)
        await app.until("!!q('#yqk-landing [data-drag-scope=room]')", 5)
        await snap(app, "long-room")
        assert await app.js("""(() => {
            const rect = q('#yqk-chat-input').getBoundingClientRect();
            return rect.height > 0 && q('#yqk-chat-input') ===
                document.elementFromPoint(rect.left + 12, rect.top + rect.height/2);
        })()"""), "默认面板聊天输入框需滚动才能访问"
        assert await app.js("""q('.yqk-member-list').scrollWidth <= q('.yqk-member-list').clientWidth""")
        assert await app.js("""q('#yqk-landing .yqk-group-label').innerText.includes('已加载')""")
        displayed = await app.js("q('#yqk-landing [data-act=list-room] .yqk-scope-count').innerText")
        assert displayed == "106", displayed
        ids = await more(app, "#yqk-landing [data-act=room-more]",
                         "#yqk-landing [data-drag-scope=room]", 106)
        assert await app.js("""!q('#yqk-landing .yqk-group-label').innerText.includes('已加载')""")
        assert list(map(int, ids)) == list(range(1, 107))
        assert await app.js("q('#yqk-landing [data-row-id=\"106\"]').dataset.origIdx==='105'")
        await click(app, "#yqk-landing .yqk-trash-btn")
        await app.until("!!q('.yqk-trash-row')", 5)
        await snap(app, "room-trash")
        trash = await more(app, "[data-act=trash-more]", ".yqk-trash-row", 106)
        assert set(map(int, trash)) == set(range(107, 213))
        await click(app, '[data-trash-id="212"] [data-act=trash-restore]')
        await app.until("room.count===107", 5)
        assert room.items[-1]["id"] == 212 and len(room.trash) == 105
        await action(app, "drawer-close")
        print("通过  加密房间 106 条长链接多页、回收站第三页恢复、完整计数和排序")
        await click(app, "#yqk-landing [data-act=list-personal]")
        ids = await more(app, "#yqk-landing [data-act=queue-more]",
                         "#yqk-landing [data-drag-scope=personal]", 70)
        assert ids == private_ids2
        await click(app, "#yqk-landing .yqk-trash-btn")
        await app.until("!!q('.yqk-trash-row')", 5)
        trash = await more(app, "[data-act=trash-more]", ".yqk-trash-row", 120)
        assert set(trash) == set(private_ids)
        assert len(room.items) == 107 and not any("私人" in r["title"] for r in room.items)
        assert not rig.u.IsWindowVisible(player.hwnd)
        print("通过  70 条个人片单、120 条回收站，不共享、不自动开播")
    except Exception:
        await snap(app, "paging-failure")
        raise
    finally:
        await app.close()
        await server.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yqk-paging-", ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(released(tmp)[1]))
