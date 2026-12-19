"""Measure the cost of an unrelated user's file lock on a following room request.

Use a fresh, dual-window ZIP. No real playlist, account or network room is used.
"""
import argparse
import asyncio
import json
from pathlib import Path
from statistics import median
import sys
import tempfile

from test_desktop_upgrade import call, pages, released, rig

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/yiqikan"))
from yqk.queue_store import file_lock

# Sends both on the same bridge connection, in order. Measure receipt of the
# chat response (not delivery to a remote member). No WebDriver timing noise.
PAIR = """(name => new Promise((resolve,reject) => {
  const key = 'busy-' + Math.random(), t = performance.now();
  let error, elapsed;
  const receive = ({data:r}) => {
    if (r.id === key) error = r.error?.code || 'unexpected success';
    if (r.id === key + '-chat') {
      if (r.error || !r.ok) { fail('chat rejected'); return; }
      elapsed = performance.now()-t;
    }
    if (error && elapsed != null) {
      clearTimeout(timeout);
      chrome.webview.removeEventListener('message',receive);
      resolve({error, elapsed});
    }
  };
  const fail = reason => {
    clearTimeout(timeout);
    chrome.webview.removeEventListener('message',receive);
    reject(new Error(reason));
  };
  const timeout = setTimeout(() => fail('no response'),8000);
  chrome.webview.addEventListener('message',receive);
  chrome.webview.postMessage({id:key,type:name+'.clear',payload:{}});
  chrome.webview.postMessage({id:key+'-chat',type:'plugin.call',payload:{
    plugin_id:'sync',action:'room.chat',args:{text:'本机排队时间测量'}
  }});
}))"""


async def run(panel, rounds):
    rig.HOST = panel.host_dir
    panel.args = []
    try:
        await panel.start()
        await pages(panel)
        await call(panel, "plugin.call", plugin_id="sync", action="room.create",
                   args=dict(mode="map", local_port=rig.free_port(), address="127.0.0.1",
                             name="本机测试", room="回环测试"))
        await call(panel, "queue.add", items=[dict(input="https://example.org/offline")], select=False)
        result = {}
        for name in ("queue", "history"):
            measurements = []
            for _ in range(rounds):
                with file_lock(str(Path(panel.data) / (name + ".lock"))):
                    row = await panel.js(PAIR + "(" + json.dumps(name) + ")")
                assert row["error"] in ("INTERNAL_ERROR", "STORAGE_ERROR", "STORAGE_BUSY"), row
                measurements.append(round(row["elapsed"], 2))
            result[name] = dict(ms=measurements, median_ms=median(measurements))
            print(name, result[name], flush=True)
        assert len((await call(panel, "queue.list"))["items"]) == 1
        await call(panel, "queue.clear")
        assert not (await call(panel, "queue.list"))["items"]
        await call(panel, "history.clear")
        await call(panel, "plugin.call", plugin_id="sync", action="room.leave", args={})
        return result
    finally:
        if getattr(panel, "hwnd", None):
            await panel.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=3, choices=range(1, 11))
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="yiqikan-locked-", ignore_cleanup_errors=True) as tmp:
        app = released(Path(tmp))[0]
        results = asyncio.run(run(app, args.rounds))
        if args.check:
            assert max(r["median_ms"] for r in results.values()) < 300, results
