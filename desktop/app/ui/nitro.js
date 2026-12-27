/* 默契加速：大家一起按住，就一起 2 倍速，谁松手就恢复。
 * 这里只报「我按着」，按够没有、什么时候加速都由房间服务器算。按着的时候每半秒续一次，断了就当松手。
 */
(function (global) {
  "use strict";
  const AGAIN = 500;

  /** banner(字) 在画面上方写一行，空的就收起。party() 让放映厅里的小人一起打 call。 */
  function create({ st, client, icon, shell, showToast, banner, party }) {
    let mine = null, film = "", timer = 0, racing = false;
    const now = () => { const r = st.room, n = r.nitro; return r.active && n && n.needed > 1 && r.following && !r.waiting && !r.loading && !st.playback.live ? n : null; };
    async function send(held, to) {
      try { await client.request("plugin.call", { plugin_id: "sync", action: "room.nitro", args: { ...to, held } }); }
      catch (err) {
        if (!held || mine !== to) return;                    // 已经松手了，晚到的不用说
        stop(false);
        showToast("warn", /^STALE/.test(err?.code) ? "房间刚换了进度，松手再按一次" : err?.message || "没能一起加速，再按一次试试");
      }
    }
    function press() {
      const n = now();
      if (mine || !n || !n.available) return false;
      const to = mine = { room_session: st.room.session, item: Number(st.room.currentItemId), round: n.round };
      film = String(st.room.currentItemId);
      send(true, to);
      timer = setInterval(() => send(true, to), AGAIN);
      paint();
      return true;
    }
    /** 松手只说一次，用的还是按下时记住的那一轮。 */
    function stop(tell = true) {
      if (!mine) return;
      const to = mine;
      mine = null;
      clearInterval(timer);
      if (tell) send(false, to);
      paint();
    }
    function paint() {
      const n = now(), run = Boolean(n?.active);
      for (const b of shell.querySelectorAll("[data-nitro]")) {
        if (b.hidden !== !n) b.hidden = !n;
        if (!n) continue;
        const text = n.count || mine ? n.count + "/" + n.needed : "", tip = run ? "正在一起 2 倍速，松手恢复" : !n.available ? "画面稳定下来就能一起加速" : n.count && !mine ? "有人按住了，你也按住就一起加速" : "默契加速：大家都按住（G），一起 2 倍速";
        if (!b.firstChild) b.innerHTML = icon("nitro", 17) + "<span></span>";
        if (b.lastChild.textContent !== text) b.lastChild.textContent = text;
        for (const [name, v] of [["aria-pressed", mine ? "true" : "false"], ["aria-disabled", n.available || mine ? "false" : "true"], ["title", tip], ["aria-label", tip]]) if (b.getAttribute(name) !== v) b.setAttribute(name, v);
        b.classList.toggle("calling", !mine && !run && n.count > 0);
        b.classList.toggle("lit", run);
      }
      if (run === racing) return;
      racing = run;
      banner(run ? "▶▶ 默契加速 2×" : "");
      if (run) party();
    }
    /** 房间状态每次更新都叫一次。换片、跳转、缓冲、离开同看都算这一轮结束。 */
    function watch() {
      const n = now();
      if (mine && !(n && n.available && n.round === mine.round && st.room.session === mine.room_session && String(st.room.currentItemId) === film)) stop();
      paint();
    }
    return { press, stop, watch, held: () => Boolean(mine), on: () => Boolean(now()), destroy() { stop(); } };
  }
  global.YqkNitro = { create };
})(window);
