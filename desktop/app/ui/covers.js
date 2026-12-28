/* 片子的真封面：B 站和 YouTube 用公开封面，自己电脑上的片子由播放器截一帧。
 * 图只发给本机这个窗口，不进房间。要不到就一直用片名排的那张，不反复去要。
 */
(function (global) {
  "use strict";
  const GAP = 260, AT_ONCE = 3, KEEP = 48, AGAIN = 60000;       // 后端每秒收 4 次，要得比它慢一点

  /** changed() 在取到一张时叫一声。 */
  function create({ st, client, changed }) {
    const kept = new Map(), line = [];
    let session = "", busy = 0, timer = 0, last = 0;
    const able = () => st.room.active && st.player?.capabilities?.posters === true;
    /** 换了房间，编号就不是一回事了。 */
    function check() { const now = able() ? st.room.session : ""; if (now === session) return; session = now; kept.clear(); line.length = 0; }
    function next() {
      if (timer || !line.length || busy >= AT_ONCE) return;
      timer = setTimeout(() => { timer = 0; check(); last = performance.now(); const id = line.shift(); if (id && kept.has(id)) ask(id); next(); }, Math.max(0, last + GAP - performance.now()));
    }
    async function ask(id) {
      const mine = session, slot = kept.get(id), ours = () => { check(); return mine === session && kept.get(id) === slot; };
      busy++;
      try {
        const got = await client.request("queue.poster", { room_session: mine, room_item_id: id });
        if (ours() && String(got?.room_item_id) === id && got.room_session === mine && /^data:image\/jpeg;base64,[\w+/=]+$/.test(got.image || "")) {
          const img = new Image();
          img.src = got.image;
          await img.decode();
          if (ours()) { img.born = performance.now(); slot.img = img; changed?.(); }
        }
      } catch (_) { /* 没有封面就用排的那张 */ }
      finally { busy--; slot.at = Date.now(); next(); }
    }
    return {
      check,
      /** 房间片单里这一条的封面。还没有就先给空的，取到了会叫一声。 */
      get(it) {
        check();
        if (!session || !it || !/^[1-9]\d{0,15}$/.test(it.id)) return null;
        const id = String(it.id); let slot = kept.get(id);
        if (!slot) {
          kept.set(id, slot = { img: null, at: 0 }); line.push(id); next();
          if (kept.size > KEEP) for (const [k, v] of [...kept].sort((a, b) => a[1].used - b[1].used).slice(0, kept.size - KEEP)) if (v !== slot) kept.delete(k);
        }
        slot.used = performance.now();
        return slot.img;
      },
      /** 重新打开选片画面时叫一下，之前没要到的过一分钟可以再试一次。 */
      again() { for (const [id, v] of kept) if (!v.img && v.at && Date.now() - v.at > AGAIN) kept.delete(id); },
      destroy() { clearTimeout(timer); kept.clear(); line.length = 0; session = ""; },
    };
  }
  global.YqkCovers = { create };
})(window);
