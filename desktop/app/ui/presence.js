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
  const LATE = 1500, LEAST = 1300, BYE = 1300, OFFER = 15000;   // 卡过这么久才提，提了至少留这么久，好了再站一会儿；等着人点「接着放」就站久些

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

  /** here() 说这一条现在该不该由这个窗口摆；spot() 是它摆在哪；can() 说能不能停和放；still() 说片子是不是停着；online() 同上。 */
  function create({ st, shell, icon, esc, avatar, here, spot, can, still, online, laid }) {
    const el = document.createElement("div");
    Object.assign(el, { id: "yqk-company", hidden: true });
    el.setAttribute("role", "status");
    el.dataset.videoHole = "";
    shell.append(el);
    let who = "", name = "", since = 0, shownAt = 0, gone = 0, timer = 0, html = "", ran = false;      // ran：朋友卡住以后片子还放过，后来停下就是在等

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
      who = html = name = ""; since = shownAt = gone = 0; ran = false;
      if (el.hidden) return;
      el.hidden = true;
      laid();
    }
    const line = (name, cls, text, more = "") => `${avatar(name, 18)}<b>${esc(name)}</b><span class="${cls}">${text}</span>${more}`;
    const button = (act, text, title) => `<button type="button" class="yqk-btn sm" data-act="${act}" title="${title}">${text}</button>`;
    function look() {
      clearTimeout(timer);
      const now = performance.now(), top = here() ? worst(st.room.members, online()) : null, stuck = top?.stuck ? top : null;
      if (!here()) return hide();
      if (stuck) {
        if (who !== stuck.name + stuck.state) { who = stuck.name + stuck.state; if (!since || gone) since = now; gone = 0; }
        const long = Math.floor((now - since) / 1000);
        if (el.hidden && now - since < LATE) { timer = setTimeout(look, LATE - (now - since) + 20); return; }
        if (el.hidden) { el.hidden = false; shownAt = now; }
        if (!still()) ran = true;
        name = stuck.name;
        const text = stuck.text + (stuck.state === "missing" ? "" : "<i></i>");
        put(line(stuck.name, stuck.state === "missing" ? "warn" : "busy", (stuck.state === "missing" ? icon("alert", 13) : '<em aria-hidden="true"></em>') + text,
          (stuck.same > 1 ? `<small>还有 ${stuck.same - 1} 人</small>` : "") + (stuck.state === "missing" || !can() ? "" : !still() ? button("room-pause-wait", "等一下", "先暂停，等朋友好了再放") : ran ? "<small>停着等</small>" : "")), long);
        timer = setTimeout(look, 1000 - (now - since) % 1000 + 10);
        return;
      }
      if (el.hidden) return hide();
      // 好了：先让人看清写的是什么，再说一声「好了」，站一会儿收走。刚才停下来等过的，把「接着放」递到手边
      const rest = LEAST - (now - shownAt), waited = ran && still() && can(), stay = waited ? OFFER : BYE;
      if (!gone && rest > 0) { timer = setTimeout(look, rest); return; }
      gone ||= now;
      if (now - gone >= stay || !(st.room.members || []).some(m => m.name === name)) return hide();
      put(line(name, "fine", icon("check", 13) + "好了", waited ? button("room-go-on", "接着放", "大家一起接着放") : ""));
      timer = setTimeout(look, Math.min(1000, stay - (now - gone) + 10));
    }
    const size = new ResizeObserver(place);
    size.observe(shell);
    return { changed: look, place, get visible() { return !el.hidden; }, destroy() { clearTimeout(timer); size.disconnect(); el.remove(); } };
  }
  // Only the panel (or single window) can suggest a local item. A room never
  // receives the title, history ID or the fact that two nicknames matched.
  function reunion({ st, client, esc, redraw, notify, resume, select, fetchHistory, closed }) {
    let visit, group = "", ticket = null, muted = false, review = false, busy = false, rev = 0;
    function audience() {
      const r = st.room;
      if (closed() || !st.connected || !st.player?.capabilities?.diary_reunion || st.role === "player" ||
          !r.active || r.connecting || !r.session || r.currentItemId != null || muted) return "";
      const names = r.members.filter(m => !m.me && m.name !== r.me).map(m => m.name).sort();
      return names.length ? JSON.stringify([r.session, names]) : "";
    }
    function clear(silence = false) {
      ++rev;
      busy = review = false;
      ticket = null;
      muted ||= silence;
    }
    function valid(data) {
      const c = data?.candidate;
      return group && group === audience() && data?.room_session === visit && c?.id &&
        (c.source === "queue" || c.source === "history") &&
        st.room.members.some(m => !m.me && m.name === c.by && m.name !== st.room.me);
    }
    const ask = () => client.request("diary.reunion", { room_session: visit });
    function receive(data) {
      if (!ticket && valid(data)) {
        ticket = data.candidate;
        redraw();
      }
    }
    function changed() {
      if (visit !== st.room.session) { clear(); visit = st.room.session; muted = false; }
      const key = audience();
      if (key === group) return;
      clear();
      group = key;
      if (!key) return;
      const stamp = rev;
      // The event can precede the first snapshot in a freshly opened window.
      ask().then(data => { if (stamp === rev) receive(data); }).catch(() => {});
    }
    function strip() {
      if (!ticket || !group || group !== audience()) return "";
      const c = ticket, title = review ? c.next_title : "上次和" + c.by + "看到《" + c.title + "》";
      const caption = review ? (c.source === "history" ? "最近看过" : "我的片单") + " · 仅在本机播放" : "老朋友又见面了 · 仅你可见";
      return '<section class="yqk-reunion"><small>' + caption + '</small>' +
        '<button class="yqk-btn icon sm quiet" data-act="reunion-dismiss" aria-label="本次不再提醒">×</button>' +
        '<strong title="' + esc(title) + '">' + esc(title) + '</strong><button class="yqk-btn sm lit" data-act="reunion-' +
        (review ? 'play">自己播放' : 'review">看看第 ' + esc(String(c.episode)) + ' 集') + '</button></section>';
    }
    async function press(action) {
      if (action === "dismiss") { clear(true); redraw(); return; }
      if (!ticket || busy || !group || group !== audience() || (review ? action !== "play" : action !== "review")) return;
      busy = true;
      const stamp = rev, before = ticket;
      const stale = () => { clear(true); redraw(); notify("info", "房间或片单有变化，这次先不续看"); };
      try {
        if (review && before.source === "history") await fetchHistory(50);
        if (stamp !== rev) return;
        const result = await ask();
        if (stamp !== rev) return;
        if (!valid(result) || ["by","date","source","id","title","next_title","episode"].some(k => result.candidate[k] !== before[k])) return stale();
        if (!review) { review = true; redraw(); return; }
        if (before.source === "history" && !st.history.some(h => h.id === before.id)) return stale();
        clear(true);
        redraw();
        // A second, explicit local play action uses the normal trust flow.
        return before.source === "history" ? resume(before.id) : select(before.id, { item: { title: before.next_title } });
      } catch { if (stamp === rev) stale(); }
      finally { if (stamp === rev) busy = false; }
    }
    return { changed, receive, strip, press, forget() { const visible = !!ticket; clear(true); if (visible) redraw(); } };
  }
  global.YqkPresence = { read, worst, create, reunion };
})(window);
