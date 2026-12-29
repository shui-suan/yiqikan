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
  function create({ st, client, track, chip, layout, next, fmt, icon, notice, showToast, placed, shown, landed }) {
    let entry = null, denied = null, rows = [], read = false, turn = 0, tries = 0, timer = 0, busy = false;
    let place = null, opening = null, over = null;         // place 上次问的是哪一章；opening 正在片头里时，正片从哪开始；over 片头在哪结束，过了就不再提
    let box = null, lit = null, ticks = null, shape = "";

    let memory = null, hint = "", dismissed = "", saving = false;
    const numbered = () => rows.length > 1;
    // 直播没有章节。小面板里没有进度条，也不查。
    const usable = () => { const pb = st.playback; return st.player?.capabilities?.chapters === true && st.role !== "panel" && pb.loaded && pb.ready !== false && !pb.live && pb.dur > 0 && Number.isInteger(pb.entry) && pb.entry !== denied; };
    const on = () => entry != null && (numbered() || !!memory);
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
        memory = got.memory ?? null;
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
        opening = over = place = memory = null;
        dismissed = "";
        updateChip();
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
      updateChip();
      const here = at();
      if (here !== place) { place = here; opening = null; clearTimeout(timer); load(); }
      if (box) mark();
    }
    const intro = () => on() && opening != null && opening - st.playback.pos > 1 ? opening : null;
    const past = () => on() && over != null && opening == null && st.playback.pos >= over - 1;

    // ------------------------------------------------ 进度条下面的小刻度，位置和滑块的换算一致
    function plant() {
      const dur = st.playback.dur, next = on() && numbered() ? Math.round(dur * 2) + ":" + entry : "";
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

    // 只有用户指定过本剧时才露面。始终由本机后端重查记忆、当前播放项和房间权限。
    const valid = () => memory && memory.intro + memory.outro < st.playback.dur;
    function region() {
      const p = st.playback;
      if (!valid() || p.ended || p.entry !== entry) return "";
      if (memory.intro && p.pos < memory.intro - .3) return "intro";
      return memory.outro && p.pos >= p.dur - memory.outro && p.pos < p.dur - Math.min(1, memory.outro / 2) ? "outro" : "";
    }
    const together = () => st.room.active && st.room.following && !st.room.waiting && !st.room.loading && st.room.canControl !== false;
    function updateChip() {
      const kind = region(), room = st.room.active;
      if (dismissed && kind !== dismissed) dismissed = "";
      const offer = kind === "outro" && !room && next()?.offer?.entry === entry;
      const key = kind && kind !== dismissed && st.view === "player" && !st.locked && !st.pip
        ? [entry, kind, memory.intro, room, together(), !!offer, st.room.session, st.room.currentItemId].join("/") : "";
      if (key === hint) return;
      hint = key;
      chip.hidden = !key;
      chip.replaceChildren();
      if (key) {
        const add = (how, label, title) => {
          const b = make("button", "yqk-btn quiet sm yqk-num", label);
          b.type = "button";
          b.dataset.skip = how;
          b.title = title || label;
          b.setAttribute("aria-label", b.title);
          chip.append(b);
        };
        const text = kind === "intro" ? "跳过片头 " + fmt(memory.intro) : "跳过片尾";
        add("personal", text, room ? "只有我" + text : text);
        if (offer) add("next", "下一集", next().offer.title);
        if (together()) add("room", "一起跳", "带房间一起" + text);
        add("dismiss", "×", "这次不跳");
      }
      layout();
    }
    chip.addEventListener("click", async event => {
      const scope = event.target.closest("button")?.dataset.skip, kind = region(), asked = entry, r = st.room;
      if (!scope || !kind || busy || st.locked || chip.hidden) return;
      event.target.blur();
      if (scope === "dismiss") { dismissed = kind; return updateChip(); }
      if (scope === "next") return next()?.go();
      if (scope === "room" && !together()) return;
      busy = true;
      try {
        const from = st.playback.pos, got = await client.request("control.skip_intro", {
          entry: asked, scope, remembered: kind, ...(r.active ? { room_session: r.session, room_item_id: String(r.currentItemId) } : {})
        });
        if (asked !== st.playback.entry) return;
        dismissed = kind;
        updateChip();
        landed(from, got.target, got.undo, kind === "intro" ? "正片" : "片尾");
      } catch (err) { showToast("warn", err?.message || "没能跳过去"); }
      finally { busy = false; }
    });

    function settings() {
      const dur = st.playback.dur;
      const button = (value, label, lit, disabled = false) =>
        '<button type="button" class="yqk-btn sm plain" data-series="' + value + '"' +
        (lit == null ? "" : ' aria-pressed="' + lit + '"') + (disabled ? " disabled" : "") + ">" + label + "</button>";
      const { intro, outro } = memory;
      return '<section class="series-setting"><div class="tool-row"><strong>本剧片头片尾</strong>' +
        button("clear", "清除记忆", null, !intro && !outro) + '</div><div class="tool-row">' +
        button("now", "记当前点为片头结束", null) + '<b class="yqk-num">' + (intro ? fmt(intro) : "未记") + '</b></div>' +
        '<div class="tool-seg">' + [60, 85, 90, 120].map(n => button(n, n + " 秒", intro === n, n + outro >= dur)).join("") + '</div>' +
        '<div class="tool-row"><label class="intro-own">片尾提前<input type="number" name="outro" min="0" max="600" step="1" value="' + outro + '">秒</label>' +
        button("outro", "记下", null) + '</div><small>' + (valid() ? "仅本机记忆 · 同剧下集提示，点了才跳。" : "片头与片尾合计超过本集片长，暂不提示。") + '</small></section>';
    }
    async function save(value) {
      if (!box || !memory || saving || !usable() || entry !== st.playback.entry) return;
      const asked = entry;
      const pair = { ...memory };
      if (value === "clear") pair.intro = pair.outro = 0;
      else if (value === "outro") {
        const n = box.querySelector("[name=outro]").valueAsNumber;
        if (!Number.isInteger(n) || n < 0 || n > 600) return notice("片尾请填 0 到 600 秒的整数");
        pair.outro = n;
      } else {
        pair.intro = value === "now" ? Math.round(st.playback.pos) : Number(value);
        if (pair.intro < 1 || pair.intro > 600) return notice("请在前 1 到 600 秒内记下片头");
      }
      if (pair.intro + pair.outro >= st.playback.dur) return notice("片头和片尾合计需短于本集片长");
      saving = true;
      try {
        const got = await client.request("control.chapters", { entry: asked, memory: pair.intro || pair.outro ? pair : null });
        if (asked !== entry || asked !== st.playback.entry || !got?.memory) return;
        turn++;
        memory = got.memory;
        dismissed = "";
        if (box?.isConnected) open(box);
        updateChip();
        shown();
        notice(value === "clear" ? "本剧记忆已清除" : "已记住，只在本机提示");
      } catch (err) { showToast("warn", err?.message || "没能记住"); }
      finally { saving = false; }
    }

    // ------------------------------------------------ 弹层
    function open(host) {
      box = host;
      lit = null;
      const nav = (how, body, hint) => `<button type="button" class="yqk-btn sm plain" data-chapter="${how}" title="${hint}">${body}</button>`;
      box.innerHTML = `<div class="chap-nav">${nav("previous", icon("back", 14) + "上一章", "上一章（PageUp）")}<span class="yqk-num"></span>${nav("next", "下一章" + icon("right", 14), "下一章（PageDown）")}</div>
        <div class="mark-list chap-list" role="list" aria-label="这部片子的章节"></div><small></small>`;
      if (!numbered()) box.replaceChildren();
      if (memory) box.insertAdjacentHTML("beforeend", settings());
      if (numbered()) box.querySelector(".chap-list").append(...rows.map(r => {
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
      if (!numbered()) return;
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
      if (busy || !on() || !numbered()) return;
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
    return { on, numbered, at, watch, near, intro, past, open, go, save, updateChip, hasIntro: () => !!(valid() && memory.intro), close() { box = null; }, destroy() { clearTimeout(timer); turn++; } };
  }
  global.YqkChapters = { create };
})(window);
