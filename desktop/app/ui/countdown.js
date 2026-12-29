/* 房间统一开演。倒数只显示服务端给的剩余时间，页面绝不自行发播放。 */
(function (global) {
  "use strict";
  function create({ st, shell, slot, foley, call, notify, laid, here }) {
    const r = st.room;
    const box = document.createElement("div");
    box.id = "yqk-countdown";
    box.hidden = true;
    box.dataset.videoHole = "";
    box.innerHTML = '<span class="cd-dial"><svg viewBox="0 0 60 60" aria-hidden="true">' +
      '<circle cx="30" cy="30" r="26" pathLength="1"/></svg><b class="yqk-num"></b></span>' +
      '<div><strong>同步开演</strong><button type="button" data-count="cancel">取消</button></div>';
    const digit = box.querySelector("b"), cancel = box.querySelector("button");
    shell.append(box);
    let key, until = 0, timer, beat = 0, busy = false, closed = false;

    function available() {
      return st.connected && r.active && !r.connecting && r.countdownAvailable &&
        r.currentItemId != null && r.clock?.paused && !r.clock.ended;
    }
    function startable() {
      const p = st.playback;
      return available() && !r.countdown && r.canControl && r.following && !r.waiting &&
        !r.loading && !r.intermission && !r.autoWait?.waiting?.length && p.loaded &&
        p.paused && p.ready !== false && !p.live && !p.loading && !p.buffering && !p.ended;
    }
    function entry() {
      if (available() && r.countdown) return r.canControl
        ? '<button type="button" data-count="cancel" class="yqk-btn sm">取消倒数</button>'
        : '<small class="cd-watch">即将开演</small>';
      return startable() ? '<button class="yqk-btn sm" type="button" data-count="start" title="倒数三秒，和朋友同时播放">3-2-1 开演</button>' : "";
    }
    function place() {
      const rect = !closed && key && until > performance.now() && here() && slot.getBoundingClientRect();
      if (!rect || rect.width < 184 || rect.height < 94) {
        if (!box.hidden) { box.hidden = true; laid(); }
        return;
      }
      const before = box.style.cssText, hidden = box.hidden;
      box.hidden = false;
      cancel.hidden = !r.canControl;
      box.style.left = Math.round(rect.left + (rect.width - box.offsetWidth) / 2) + "px";
      box.style.top = Math.round(rect.top + (rect.height - box.offsetHeight) / 2) + "px";
      if (hidden || box.style.cssText !== before) laid();
    }
    function tick() {
      const left = until - performance.now();
      if (closed || left <= 0 || !key) { place(); return; }
      const n = Math.ceil(left / 1000);
      if (beat !== n) {
        beat = n;
        digit.textContent = String(n);
        // 以同一个服务端截止时间校准圆环，重复状态包不重放提示音。
        if (box.hidden) box.style.setProperty("--cd-elapsed", (left - 3000) + "ms");
        place();
        if (!box.hidden) foley.play("count");
      }
      timer = setTimeout(tick, Math.max(1, Math.ceil(left - (n - 1) * 1000)));
    }
    function changed() {
      clearTimeout(timer);
      const a = available() && r.countdown;
      const next = a && a.id && a.total_ms === 3000 && Number.isFinite(a.remaining_ms)
        ? JSON.stringify([r.session, r.currentItemId, a.id]) : null;
      const deadline = performance.now() + Math.min(3000, a?.remaining_ms ?? 0);
      if (key !== next) { key = next; beat = 0; until = deadline; }
      else until = Math.min(until, deadline);
      tick();
      place();
    }
    async function click(e) {
      const op = e.target.closest("[data-count]")?.dataset.count;
      if (!op || busy || !available() || !r.canControl || st.locked) return;
      const args = { room_session:r.session, room_item_id:String(r.currentItemId), op };
      if (op === "cancel" && r.countdown) args.id = r.countdown.id;
      else if (op !== "start" || !startable()) return;
      busy = true;
      try { await call("room.countdown", args); }
      catch (err) { if (!closed && args.room_session === r.session) notify("warn", err.message || "房间状态已改变"); }
      finally { busy = false; }
    }
    shell.addEventListener("click", click);
    return { changed, place, entry, destroy() {
      closed = true;
      clearTimeout(timer);
      shell.removeEventListener("click", click);
      box.remove();
    }};
  }
  global.YqkCountdown = { create };
})(window);
