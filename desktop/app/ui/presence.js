/* 朋友那边怎么了：解析中、缓冲中、缺片、落后多少秒。
 *
 * read 把一个成员现在的样子翻成几个字，成员列表、顶栏和画面上的小条都用它，说法才一致。
 * create 管画面左上角那一条：朋友真卡住了才出来，说清是谁、卡了多久，好了就说一声再走。
 * 坐在放映厅里时，椅背名牌上已经写着，这一条就不出来。
 */
(function (global) {
  "use strict";
  // 新版会直接说在干什么，旧版只有 status。认不出的当作没说
  const FROM = { ready: "ready", loading: "loading", buffering: "buffering", missing: "missing", rewinding: "away", paused: "stopped" };
  const STUCK = { missing: 3, buffering: 2, loading: 1 };
  const LATE = 1500, LEAST = 1300, BYE = 1300;               // 卡过这么久才提，提了至少留这么久，好了再站一会儿

  function gap(sec) {
    const s = Math.round(Math.abs(sec));
    return s < 100 ? s + " 秒" : Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
  }
  /** state 是哪一种；text 是写出来的几个字，平安无事就是空的；stuck 是不是卡住了，数越大越要紧。online 说现在放的是不是网上的片子。 */
  function read(m, online) {
    const state = FROM[m?.activity] || (m?.missing ? "missing" : m?.status || (m?.loading ? "loading" : m?.private_viewing ? "away" : ""));
    const lag = state === "away" && Number.isFinite(m.lag_s) && Math.abs(m.lag_s) >= 1 ? m.lag_s : 0;
    const text = { missing: "缺片", buffering: "缓冲中", loading: online ? "解析中" : "打开中", stopped: "自己停着", catching_up: "追赶中", waiting: "待加入",
      away: lag ? (lag > 0 ? "落后 " : "超前 ") + gap(lag) : "自己看" }[state] || "";
    return { state, text, lag, stuck: STUCK[state] || 0 };
  }
  /** 一屋子人里最该提的那个，自己不算。同样要紧的有好几个就只说人数。 */
  function worst(members, online) {
    let top = null, same = 0;
    for (const m of members || []) {
      if (m.me) continue;
      const now = read(m, online), rank = now.stuck || (now.text ? .5 : 0);
      if (!rank) continue;
      if (!top || rank > top.rank) { top = { ...now, rank, name: m.name }; same = 1; }
      else if (rank === top.rank) same++;
    }
    return top && { ...top, same };
  }

  /** here() 说这一条现在该不该由这个窗口摆；top() 是它上沿的位置；can() 说能不能点「等一下」；online() 同上。 */
  function create({ st, shell, icon, esc, avatar, here, spot, can, online, laid }) {
    const el = document.createElement("div");
    Object.assign(el, { id: "yqk-company", hidden: true });
    el.setAttribute("role", "status");
    el.dataset.videoHole = "";
    shell.append(el);
    let who = "", since = 0, shownAt = 0, gone = 0, timer = 0, html = "";

    /** 秒数单独换。要是每秒整条重画，按钮会在手底下被换掉，那一下就白点了。 */
    function put(next, long = 0) {
      if (next !== html) { html = el.innerHTML = next; place(); laid(); }
      const i = el.querySelector("i"), text = long ? gap(long) : "";
      if (i && i.textContent !== text) i.textContent = text;
    }
    function place() {
      if (el.hidden) return;
      const { left, top } = spot(), at = Math.round(left) + "," + Math.round(top);
      if (el.dataset.at === at) return;
      el.dataset.at = at;
      el.style.left = Math.round(left) + "px";
      el.style.top = Math.round(top) + "px";
      laid();
    }
    function hide() {
      clearTimeout(timer);
      who = ""; html = ""; since = shownAt = gone = 0;
      if (el.hidden) return;
      el.hidden = true;
      laid();
    }
    const line = (name, cls, text, more = "") => `${avatar(name, 18)}<b>${esc(name)}</b><span class="${cls}">${text}</span>${more}`;
    function look() {
      clearTimeout(timer);
      const now = performance.now(), top = here() ? worst(st.room.members, online()) : null, stuck = top?.stuck ? top : null;
      if (!here()) return hide();
      if (stuck) {
        if (who !== stuck.name + stuck.state) { who = stuck.name + stuck.state; if (!since || gone) since = now; gone = 0; }
        const long = Math.floor((now - since) / 1000);
        if (el.hidden && now - since < LATE) { timer = setTimeout(look, LATE - (now - since) + 20); return; }
        if (el.hidden) { el.hidden = false; shownAt = now; }
        const text = stuck.text + (stuck.state === "missing" ? "" : "<i></i>");
        put(line(stuck.name, stuck.state === "missing" ? "warn" : "busy", (stuck.state === "missing" ? icon("alert", 13) : '<em aria-hidden="true"></em>') + text,
          (stuck.same > 1 ? `<small>还有 ${stuck.same - 1} 人</small>` : "") + (can() && stuck.state !== "missing" ? '<button type="button" class="yqk-btn sm" data-act="room-pause-wait" title="先暂停，等他好了再放">等一下</button>' : "")), long);
        timer = setTimeout(look, 1000 - (now - since) % 1000 + 10);
        return;
      }
      if (el.hidden) return hide();
      // 好了：先让人看清写的是什么，再说一声「好了」，站一会儿收走
      if (!gone) {
        const rest = LEAST - (now - shownAt);
        if (rest > 0) { timer = setTimeout(look, rest); return; }
        gone = now;
        const name = el.querySelector("b")?.textContent || "";
        if (!(st.room.members || []).some(m => m.name === name)) return hide();
        put(line(name, "fine", icon("check", 13) + "好了"));
      }
      if (now - gone >= BYE) return hide();
      timer = setTimeout(look, BYE - (now - gone) + 10);
    }
    const size = new ResizeObserver(place);
    size.observe(shell);
    return { changed: look, place, get visible() { return !el.hidden; }, destroy() { clearTimeout(timer); size.disconnect(); el.remove(); } };
  }
  global.YqkPresence = { read, worst, create };
})(window);
