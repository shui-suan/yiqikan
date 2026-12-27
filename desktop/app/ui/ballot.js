/* 投票选片：每人塞一部，互相投票，每人能否决一次，房主开牌才知道是谁塞的。
 * 票数和结果都由房间服务器算，点了只是说一声，画面等房间发回来的状态，不自己先加票。胜出的排在当前影片后面，不打断现在放的。
 */
(function (global) {
  "use strict";
  const make = (tag, cls, text) => { const el = document.createElement(tag); if (cls) el.className = cls; if (text != null) el.textContent = text; return el; };
  /** 后端只收干净的播放页网址。B 站和 YouTube 常见的写法先收拾成标准样子，别的原样交给它判断。 */
  function tidy(text) {
    const url = text.trim(), bili = global.YqkLinks?.biliVideo(url);
    if (bili) { const id = /BV[0-9A-Za-z]{10}|av\d+/i.exec(url)?.[0]; if (id) return "https://www.bilibili.com/video/" + id + "/" + (bili.part > 1 ? "?p=" + bili.part : ""); }
    const tube = /^https?:\/\/(?:(?:www\.|m\.)?youtube\.com\/watch\?(?:.*&)?v=|youtu\.be\/)([\w-]{11})(?:[&?#].*)?$/.exec(url);
    if (tube) return "https://www.youtube.com/watch?v=" + tube[1];
    const show = /^https?:\/\/(?:www\.)?bilibili\.com\/bangumi\/play\/((?:ep|ss)\d+)/.exec(url);
    return show ? "https://www.bilibili.com/bangumi/play/" + show[1] : url;
  }
  const nameOf = it => it.title || (/bilibili/.test(it.url) ? "B 站 " + (/BV\w+|av\d+|ep\d+|ss\d+/.exec(it.url)?.[0] || "视频") + (/[?&]p=(\d+)/.exec(it.url) ? " · P" + /[?&]p=(\d+)/.exec(it.url)[1] : "") : "YouTube " + (/v=([\w-]+)/.exec(it.url)?.[1] || "视频"));

  function mount(root, { st, client, icon, call, notify }) {
    let closed = false, waiting = "", sure = null, timer = 0, shown = "", url = "", title = "", secret = true;
    const share = () => st.player?.capabilities?.share_text === true;
    let take = null;
    const now = () => st.room.active ? st.room.ballot : null, host = () => Boolean(st.room.isHost || st.room.hosting);
    root.innerHTML = `<div class="lib-head"><strong class="ser-title">投票选片</strong><button type="button" class="yqk-btn quiet icon" aria-label="关闭" title="关闭 (Esc)" data-act="drawer-close">${icon("close", 15)}</button></div><div class="bal-body" tabindex="-1"></div>`;
    const body = root.querySelector(".bal-body");
    const btn = (op, text, cls = "plain", id) => { const b = make("button", "yqk-btn sm " + cls, text); b.type = "button"; b.dataset.bal = op; if (id != null) b.dataset.id = id; b.disabled = Boolean(waiting); return b; };

    function card(b, it) {
      const el = make("article", "bal-card" + (it.banned ? " out" : "") + (b.winner === it.id ? " win" : "") + (b.picked === it.id && b.phase === "open" ? " mine" : "")), head = make("div", "bal-name"), ops = make("div", "bal-ops");
      head.append(make("strong", "", nameOf(it)), make("small", "", it.by ? it.by + " 塞的" : b.submitted === it.id ? "你塞的，别人看不出来" : "不知道谁塞的"));
      const votes = make("b", "bal-votes yqk-num", it.banned ? "被否决" : it.votes + " 票");
      el.append(head, votes);
      if (b.phase === "open" && b.eligible && !it.banned) {
        const pick = btn("pick", b.picked === it.id ? "已投" : "投这个", b.picked === it.id ? "lit" : "plain", it.id);
        pick.setAttribute("aria-pressed", String(b.picked === it.id));
        ops.append(pick);
        if (b.banned == null) ops.append(btn("ban", sure === it.id ? "确定否决？只有一次" : "否决", sure === it.id ? "danger" : "quiet", it.id));
        el.append(ops);
      }
      return el;
    }
    function paint() {
      if (closed) return;
      const b = now(), key = JSON.stringify([b, waiting, sure, host(), secret]), form = body.querySelector("form");
      if (key === shown) return;
      if (form) { url = form.elements.url.value; title = form.elements.title.value; }
      const flip = b?.phase === "revealed" && shown && JSON.parse(shown)[0]?.phase === "open";
      shown = key;
      const parts = [], say = text => parts.push(make("p", "bal-say", text));
      if (!b) say("这个房间还不能投票选片。");
      else if (b.phase === "open") {
        if (!b.eligible) say("这一轮你进来之前就开始了，先看着，下一轮就能参加。");
        else if (b.submitted == null) {
          const f = make("form", "bal-form"), more = make("button", "mark-more", "匿名，开牌才知道是我");
          f.innerHTML = `<input class="yqk-input" name="url" type="${share() ? "text" : "url"}" inputmode="url" required spellcheck="false" autocomplete="off" aria-label="想看的视频链接" placeholder="塞一部想看的：B 站或 YouTube 链接"><input class="yqk-input" name="title" maxlength="60" autocomplete="off" aria-label="给它起个名" placeholder="给它起个名，可以不填">`;
          f.elements.url.value = url; f.elements.title.value = title;
          const said = make("small", "bal-said");
          said.setAttribute("role", "status");
          take = global.YqkLinks.accept(f.elements.url, { client, on: share, say(text) { said.textContent = text; } });
          f.elements.url.after(said);
          more.type = "button"; more.dataset.bal = "secret"; more.setAttribute("role", "checkbox"); more.setAttribute("aria-checked", String(secret));
          const go = make("button", "yqk-btn primary sm", "塞进去"); go.disabled = Boolean(waiting);
          const row = make("div", "ser-row"); row.append(more, go); f.append(row);
          parts.push(f);
        } else say("你的已经塞进去了。投一部想看的，可以改投。");
      } else if (b.phase === "revealed") {
        const win = b.items.find(it => it.id === b.winner);
        if (win) { const top = make("div", "bal-win" + (flip ? " flip" : "")); top.append(make("small", "", "接下来看"), make("strong", "", nameOf(win)), make("span", "", (win.by ? win.by + " 塞的，" : "") + win.votes + " 票。已经排到当前影片后面")); parts.push(top); }
        else say("没选出来：没人投票，或者都被否决了。片单没有变。");
      } else say(host() ? "每人塞一部想看的，再一起投票。每人能否决一次，开牌才知道是谁塞的。" : "等房主开一轮。每人塞一部，再一起投票，每人能否决一次。");
      if (b?.items?.length) { const list = make("div", "bal-list"); list.append(...b.items.map(it => card(b, it))); parts.push(list); }
      if (b && host()) {
        const foot = make("div", "ser-row bal-foot");
        if (b.phase === "open") foot.append(btn("reveal", "开牌", "primary"), btn("cancel", "取消这一轮", "quiet"));
        else foot.append(btn("start", b.phase === "revealed" ? "再来一轮" : "开始一轮", "primary"));
        parts.push(foot);
      } else if (b?.phase === "open") say("大家投好以后，由房主开牌。");
      const held = body.contains(document.activeElement) && document.activeElement, mark = held && [held.name, held.dataset?.bal, held.dataset?.id];
      body.replaceChildren(...parts);
      if (held) (mark[0] && body.querySelector(`[name="${mark[0]}"]`) || mark[1] && [...body.querySelectorAll(`[data-bal="${mark[1]}"]`)].find(x => x.dataset.id === mark[2]) || body).focus({ preventScroll: true });
    }
    /** 点了就等房间回话。等不到也别一直灰着。 */
    async function send(op, more = {}) {
      const b = now();
      if (!b || waiting) return;
      waiting = op; sure = null;
      paint();
      clearTimeout(timer);
      timer = setTimeout(() => { waiting = ""; paint(); }, 2500);
      try { await call("room.ballot", { op, room_session: st.room.session, round: b.round, ...more }); if (op === "submit") { url = title = ""; const f = body.querySelector("form"); if (f) f.reset(); } }
      catch (err) { waiting = ""; const busy = err?.code === "SPIRE_ACTIVE"; notify("warn", busy ? "正在走放映路线，走完或取消了再投票" : /^STALE/.test(err?.code) ? "这一轮刚变过，看看新的再点" : err?.message || "没有成功，请再试一次", busy ? { act: "drawer-route", scope: "room", label: "去看路线" } : undefined); paint(); }
    }
    function click(e) {
      const t = e.target.closest("[data-bal]"), op = t?.dataset.bal, id = Number(t?.dataset.id);
      if (!t || t.disabled) return;
      if (op === "secret") { secret = !secret; paint(); }
      else if (op === "ban" && sure !== id) { sure = id; paint(); }
      else if (op === "pick" || op === "ban") send(op, { id });
      else send(op);
    }
    async function submit(e) {
      e.preventDefault();
      const { elements } = e.target, got = await take();
      if (!got || closed) return;
      const clean = tidy(got), name = elements.title.value.trim();
      send("submit", { url: clean, ...(name ? { title: name } : {}), anonymous: secret });
    }
    body.addEventListener("click", click);
    body.addEventListener("submit", submit);
    paint();
    return { changed() { waiting = ""; clearTimeout(timer); paint(); }, destroy() { closed = true; clearTimeout(timer); } };
  }
  global.YqkBallot = { mount, tidy };
})(window);
