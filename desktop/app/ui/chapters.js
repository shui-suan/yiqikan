/* 章节：影片自己带的章节表，每部片子读一次。标题只当文字显示，不往房间发，点一章也只有自己跳过去。
 * 这一章是不是片头由后端认，这里不按名字猜。
 */
(function (global) {
  "use strict";
  const BACK = 5;                                          // 这一章放过几秒以后，「上一章」先回到这一章的开头
  const make = (tag, cls, text) => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text != null) el.textContent = text;
    return el;
  };

  /** shown() 有没有章节变了，landed(从哪, 到哪, 撤销, 章名) 跳过去了。 */
  function create({ st, client, track, fmt, icon, notice, showToast, placed, shown, landed }) {
    let entry = null, denied = null, rows = [], read = false, turn = 0, tries = 0, timer = 0, busy = false;
    let place = null, opening = null, over = null;         // place 上次问的是哪一章；opening 正在片头里时，正片从哪开始；over 片头在哪结束，过了就不再提
    let box = null, lit = null, ticks = null, shape = "";

    // 直播没有章节。小面板里没有进度条，也不查。
    const usable = () => { const pb = st.playback; return st.player?.capabilities?.chapters === true && st.role !== "panel" && pb.loaded && pb.ready !== false && !pb.live && pb.dur > 0 && Number.isInteger(pb.entry) && pb.entry !== denied; };
    const on = () => entry != null && rows.length > 1;
    /** 某一刻在第几章，还没到第一章是 -1。跳到章节开头时画面可能落在前一帧，放宽一点。 */
    function at(pos = st.playback.pos) {
      let n = -1;
      while (n + 1 < rows.length && rows[n + 1].start <= pos + .05) n++;
      return n;
    }

    async function load() {
      const mine = ++turn, asked = entry;
      try {
        const got = await client.request("control.chapters", { entry: asked });
        if (mine !== turn || got?.entry !== asked || !Array.isArray(got.chapters)) return;
        opening = typeof got.intro_end === "number" ? got.intro_end : null;
        over = opening ?? over;
        tries = 0;
        if (read) return shown();
        read = true;
        rows = got.chapters;
        place = at();
        plant();
        shown();
        if (box) open(box);
      } catch (err) {
        if (mine !== turn) return;
        if (/^(BAD_REQUEST|FORBIDDEN|PLAYER_UNSUPPORTED|LIVE_STREAM)$/.test(err?.code)) denied = asked;
        else if (tries++ < 3) timer = setTimeout(load, 1500);                       // 影片刚就绪时偶尔还不能读
      }
    }
    /** 播放状态每次更新都叫一声。换了片才重新读，换了一章才再问一次是不是片头。 */
    function watch() {
      const now = usable() ? st.playback.entry : null;
      if (now !== entry) {
        const had = on();
        entry = now;
        rows = [];
        read = false;
        opening = over = place = null;
        tries = 0;
        turn++;
        clearTimeout(timer);
        plant();
        if (had) shown();
        if (now != null) load();
        return;
      }
      if (!on()) return;
      plant();
      const here = at();
      if (here !== place) { place = here; opening = null; clearTimeout(timer); load(); }
      if (box) mark();
    }
    const intro = () => on() && opening != null && opening - st.playback.pos > 1 ? opening : null;
    const past = () => on() && over != null && opening == null && st.playback.pos >= over - 1;

    // ------------------------------------------------ 进度条下面的小刻度，位置和滑块的换算一致
    function plant() {
      const dur = st.playback.dur, next = on() ? Math.round(dur * 2) + ":" + entry : "";
      if (next === shape) return;
      shape = next;
      if (!ticks) {
        if (!next) return;
        track.append(ticks = make("span", "yqk-chaps"));
        ticks.setAttribute("aria-hidden", "true");
      }
      let last = 0;                                        // 挨得太近的只画头一个，也不在最前面画
      ticks.replaceChildren(...(next ? rows : []).map(r => r.start / dur).filter(k => k < 1 && k - last > .006 && (last = k)).map(k => {
        const tick = make("i");
        tick.style.setProperty("--at", k.toFixed(5));
        return tick;
      }));
    }
    /** 指着进度条时写出那里是哪一章。k 是 0 到 1。 */
    const near = k => on() ? rows[at(k * st.playback.dur)]?.title || "" : "";

    // ------------------------------------------------ 弹层
    function open(host) {
      box = host;
      lit = null;
      const nav = (how, body, hint) => `<button type="button" class="yqk-btn sm plain" data-chapter="${how}" title="${hint}">${body}</button>`;
      box.innerHTML = `<div class="chap-nav">${nav("previous", icon("back", 14) + "上一章", "上一章（PageUp）")}<span class="yqk-num"></span>${nav("next", "下一章" + icon("right", 14), "下一章（PageDown）")}</div>
        <div class="mark-list chap-list" role="list" aria-label="这部片子的章节"></div><small></small>`;
      box.querySelector(".chap-list").append(...rows.map(r => {
        const line = make("div", "mark-row"), go = make("button", "mark-go");
        line.setAttribute("role", "listitem");
        go.type = "button";
        go.dataset.chapter = r.index;
        go.title = r.title;
        go.append(make("b", "yqk-num", fmt(r.start)), make("span", "", r.title));
        line.append(go);
        return line;
      }));
      mark();
      placed();
    }
    /** 只改哪一章亮着，不重画列表。 */
    function mark() {
      if (!box?.isConnected) { box = null; return; }
      const here = at(), alone = st.room.active ? "点一章只有自己跳过去，朋友继续看。" : "看片时按 PageUp、PageDown 也能换章。", hint = box.querySelector("small");
      if (hint.textContent !== alone) hint.textContent = alone;
      if (here === lit) return;
      const list = box.querySelector(".chap-list"), first = lit === null;
      lit = here;
      [...list.children].forEach((line, i) => { if (i === here) line.setAttribute("aria-current", "true"); else line.removeAttribute("aria-current"); });
      box.querySelector(".chap-nav span").textContent = here < 0 ? "共 " + rows.length + " 章" : here + 1 + " / " + rows.length;
      box.querySelector("[data-chapter=previous]").setAttribute("aria-disabled", String(here < 0));
      box.querySelector("[data-chapter=next]").setAttribute("aria-disabled", String(here >= rows.length - 1));
      const now = list.children[here];
      if (now && (first || !list.matches(":hover"))) list.scrollTop = now.offsetTop - list.offsetTop - (list.clientHeight - now.offsetHeight) / 2;
    }

    /** how 是 previous、next 或第几章。 */
    async function go(how) {
      if (busy || !on()) return;
      const here = at(), from = st.playback.pos, asked = entry;
      const back = how === "previous" && here >= 0 && from - rows[here].start > BACK;
      if (how === "previous" && !back && here < 1) return notice("前面没有章节了");
      if (how === "next" && here >= rows.length - 1) return notice("后面没有章节了");
      busy = true;
      try {
        const got = await client.request("control.chapter", { entry: asked, ...(back ? { index: here } : how === "previous" || how === "next" ? { direction: how } : { index: Number(how) }) });
        if (asked === st.playback.entry) landed(from, got.start, got.undo, rows[got.index]?.title || "");
      } catch (err) {
        if (err?.code === "NO_CHAPTER") notice(how === "next" ? "后面没有章节了" : "前面没有章节了");
        else showToast("warn", err?.message || "没能跳过去");
      } finally { busy = false; }
    }
    return { on, at, watch, near, intro, past, open, go, close() { box = null; }, destroy() { clearTimeout(timer); turn++; } };
  }
  global.YqkChapters = { create };
})(window);
