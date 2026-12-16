// 网页和窗口收发消息的最小示例。正式入口 desktop/app/client.js 也是这样做的。
export const client = (() => {
  const wv = window.chrome.webview, waiting = new Map(), handlers = new Set();
  let seq = 0;
  wv.addEventListener("message", ({ data: m }) => {
    if (m.event) { for (const h of [...handlers]) h({ type: m.type, payload: m.payload }); return; }
    const w = waiting.get(m.id);
    if (!w) return;
    waiting.delete(m.id);
    m.ok ? w.resolve(m.data) : w.reject(Object.assign(new Error(m.error.message), m.error));
  });
  return {
    request(type, payload = {}, files) {
      return new Promise((resolve, reject) => {
        const id = ++seq, msg = { id, type, payload };
        waiting.set(id, { resolve, reject });
        files ? wv.postMessageWithAdditionalObjects(msg, files) : wv.postMessage(msg);
      });
    },
    onEvent(h) { handlers.add(h); return () => handlers.delete(h); },
  };
})();

// 让画面一直贴着 slot。holes 返回要盖在画面上的元素（它们所在的位置会从画面里挖掉）。
export function followSlot(slot, holes = () => []) {
  let last = "";
  const box = (e) => { const r = e.getBoundingClientRect(); return { x: r.x, y: r.y, width: r.width, height: r.height }; };
  const seen = (e) => e.checkVisibility({ visibilityProperty: true }) && e.getBoundingClientRect().width > 0;
  const tick = () => {
    const p = { ...box(slot), dpr: devicePixelRatio, visible: seen(slot),
      holes: holes().filter(seen).map((e) => ({ ...box(e), radius: parseFloat(getComputedStyle(e).borderTopLeftRadius) || 0 })) };
    const s = JSON.stringify(p);
    if (s !== last) { last = s; client.request("window.video", p); }
    requestAnimationFrame(tick);
  };
  tick();
}
