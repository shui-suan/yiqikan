"""Time a real panel from clicking search to a usable first page with groups.

Run on an isolated Windows desktop. YQK_RELEASES supplies the dual ZIP.
"""
import argparse
import asyncio
import json
from pathlib import Path
import statistics
import tempfile

from test_desktop_library import pages, queue, released, rig


async def measure(app, size, runs):
    rig.HOST = app.host_dir
    store = queue.QueueStore(app.data)
    rows = [dict(queue.make_item({"input": f"https://example.org/course/{i}",
                                  "title": f"公开课 第 {i:04d} 节 甲乙丙丁 测速"}),
                 local_group=f"分组 {i % 25:02d}") for i in range(size)]
    store.add(rows)
    await app.start()
    try:
        await pages(app)
        await app.until('!!q("[data-act=drawer-library]")', 10)
        await app.js("""chrome.webview.addEventListener("message", ({data:m})=>{
          if (m.ok && Array.isArray(m.data?.items) && m.data?.count === window.testSize)
            window.searchReplies++;
        })""")
        times, counts = [], []
        for trial in range(runs + 1):
            await app.js("window.testSize=" + str(size))
            await app.js("""(()=>{
              window.duration=null; window.searchReplies=0;
              const obs=new MutationObserver(()=>{
                if(document.querySelectorAll('.lib-row').length===30 &&
                   q('.lib-filters [name=group]')?.options.length===27){
                  window.duration=performance.now()-start;
                  obs.disconnect();
                }
              });
              obs.observe(q('#yqk-drawer'),{childList:true,subtree:true});
              const start=performance.now();
              q('[data-act=drawer-library]').click();
            })()""")
            duration = await app.until("window.duration", 8)
            replies = await app.js("window.searchReplies")
            assert replies > 0
            assert await app.js("q('.lib-filters [name=group]').textContent.includes('分组 24')")
            if trial:
                times.append(duration)
                counts.append(replies)
            await app.js("q('#yqk-drawer [data-act=drawer-close]').click()")
            await app.until("!q('.lib-results')", 4)
            await asyncio.sleep(.25)
        return {"items": size, "responses": counts,
                "median_ms": round(statistics.median(times), 2), "milliseconds": times}
    finally:
        await app.close()


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--runs", type=int, default=9)
    args.add_argument("--size", type=int, default=200)
    config = args.parse_args()
    assert 30 <= config.size <= 1000 and config.runs > 0
    with tempfile.TemporaryDirectory(prefix="yqk-drawer-", ignore_cleanup_errors=True) as tmp:
        print(json.dumps(asyncio.run(measure(released(tmp)[1], config.size, config.runs))))
