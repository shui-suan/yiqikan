/* 书签：在这部片子里插的眼，只存在这台电脑上，不往房间发。
 * 读写都在后端，只认本机正在放的这一部（playback.entry）。这里管弹层、进度条上的小旗和票根。
 */
(function (global) {
  "use strict";
  const LONG = 80;                                         // 备注最多几个字，后端也查
  const SAME = .8;                                         // 离得这么近（秒）就算同一处，不重复插
  // 看不见的控制字符后端不收，粘贴进来的先换成空格。U+200D 是组合表情要用的，留着。
  const clean = text => text.replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/gu, c => c === "\u200d" ? c : " ").trim();
  const make = (tag, cls, text) => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text != null) el.textContent = text;
    return el;
  };

  /** st 是主界面的状态。notice(字) 在画面上闪一句，placed() 弹层高矮变了，shown() 入口该不该露面变了。 */
  function create({ st, client, track, fmt, icon, notice, showToast, placed, shown, jumped = () => {}, loopStarted = () => {} }) {
    let entry = null, items = [], points = [], ready = false, warning = "", broken = "", denied = null;      // denied：后端说这一部不能用，旧版后端每部都会这么说
    let loading = false, again = false, tries = 0, timer = 0, saving = false, choosing = false, dropped = null;
    let text = "", hot = false, at = null, editing = null;                       // 表单：备注、高能、停住的时刻、正在改哪一条
    let ticket = null, noted = false, box = null;                                // 票根的 Markdown，noted 是带不带备注，box 是开着的弹层
    let flags = null, ranges = null, drawn = 0, shape = "", known = null;                        // known 是上次画过的，新插的才弹一下

    // 直播和读不到片长的影片没有固定的时间轴。面板里没有进度条，也不查。外部播放器只有面板，例外。
    const usable = () => { const pb = st.playback; return (st.role !== "panel" || st.companion) && pb.loaded && pb.ready !== false && !pb.live && pb.dur > 0 && Number.isInteger(pb.entry) && pb.entry !== denied; };
    const ask = (type, args = {}) => client.request("bookmark." + type, { entry, ...args });
    const fail = err => showToast("error", err?.message || "书签没有存上，请再试一次");
    const nameOf = m => m.note || (m.highlight ? "高能" : m.end_pos != null ? "片段" : "书签");
    const extent = m => m.end_pos == null ? {} : { end_pos: m.end_pos };
    const span = m => {
      if (m.end_pos == null) return fmt(m.pos);
      const clock = Math.floor(m.end_pos) === Math.floor(m.pos)
        ? t => fmt(t) + (t % 1).toFixed(3).slice(1).replace(/0+$/, "").replace(/\.$/, "") : fmt;
      return clock(m.pos) + " – " + clock(m.end_pos);
    };
    const clear = () => { text = ""; hot = false; at = editing = null; };

    async function load() {
      if (loading) { again = true; return; }
      loading = true;
      const asked = entry;
      try {
        const page = await ask("list");
        if (asked !== entry || !Array.isArray(page?.items)) return;
        items = page.items;
        warning = page.warning || "";
        broken = "";
        ready = true;
        tries = 0;
        if (editing && !items.some(m => m.id === editing.id)) clear();
        paint();
      } catch (err) {
        if (asked !== entry) return;
        if (err?.code === "BAD_REQUEST" || err?.code === "FORBIDDEN") { denied = asked; watch(); }
        else if (tries++ < 2) timer = setTimeout(load, 1500);                                         // 影片刚就绪时偶尔还不能读
        else { broken = err?.message || "没能读到书签"; paint(); }
      } finally {
        loading = false;
        if (again) { again = false; if (entry != null) load(); }
      }
    }
    /** 每次播放状态更新都叫一次。换了片才重新读，平时什么也不做。 */
    function watch() {
      const now = usable() ? st.playback.entry : null;
      if (now !== entry) {
        entry = now;
        items = []; points = [];
        ready = false;
        warning = broken = "";
        tries = 0;
        ticket = dropped = known = null;
        clear();
        clearTimeout(timer);
        if (now != null) load();
        paint();
        shown();
      } else if (flags && Math.abs(st.playback.dur - drawn) > .5) plant();
      if (box) clock();
    }

    // ------------------------------------------------ 进度条上的小旗，位置和滑块的换算一致
    function plant() {
      const old = known;
      if (ready) known = new Set(items.map(m => m.id));
      points = items.map(m => ({ pos: m.pos, label: nameOf(m) + (m.end_pos == null ? "" : " · " + span(m)) }));
      if (!flags) {
        if (!items.length) return;
        track.append(flags = make("span", "yqk-flags yqk-footprints"));
        flags.setAttribute("aria-hidden", "true");
      }
      drawn = st.playback.dur;
      const next = drawn + items.map(m => m.id + m.highlight + "/" + m.pos + "/" + m.end_pos).join();
      if (next === shape) return;                                                 // 自己插完会连着读两遍，不变就不重画，刚落下的那面才弹得完
      shape = next;
      const clips = items.filter(m => m.end_pos != null && m.end_pos <= drawn);
      if (clips.length && !ranges) {
        track.append(ranges = make("span", "yqk-clip-track"));
        ranges.setAttribute("aria-hidden", "true");
      }
      ranges?.replaceChildren(...clips.map(m => {
        const line = make("i");
        line.style.setProperty("--a", (m.pos / drawn).toFixed(6));
        line.style.setProperty("--b", (m.end_pos / drawn).toFixed(6));
        return line;
      }));
      flags.replaceChildren(...items.filter(m => m.pos <= drawn).map(m => {
        const flag = make("i", (m.highlight ? "hot" : "") + (old && !old.has(m.id) ? " fresh" : ""));
        flag.dataset.kind = m.highlight ? "hot" : "mark";
        flag.style.setProperty("--at", (m.pos / drawn).toFixed(5));
        return flag;
      }));
    }

    // ------------------------------------------------ 弹层
    const act = (what, name, glyph, more = "") => `<button type="button" class="yqk-btn icon sm quiet" data-mark-act="${what}" title="${name}" aria-label="${name}"${more}>${icon(glyph, 15)}</button>`;
    function open(host) {
      box = host;
      ticket = null;
      clear();
      box.innerHTML = `<form class="mark-form">
          <div class="mark-note"><input type="text" maxlength="${LONG}" placeholder="写句备注，可以不填" aria-label="书签备注" autocomplete="off">
            ${act("hot", "标成高能", "bolt", ' aria-pressed="false"')}</div>
          <div class="tool-row"><button class="yqk-btn primary sm"></button><button type="button" class="yqk-btn sm plain" data-mark-act="cancel" hidden>不改了</button></div>
        </form><div class="mark-body"></div>`;
      paint();
      if (!ready && entry != null) load();
    }
    const field = () => box.querySelector(".mark-note input");
    function form() {
      const input = field(), star = box.querySelector("[data-mark-act=hot]");
      if (input.value !== text) input.value = text;
      star.setAttribute("aria-pressed", String(hot));
      box.querySelector("[data-mark-act=cancel]").hidden = !editing;
      clock();
    }
    /** 按钮上写着会插在哪。开始写备注就停在那一刻，写完再点也不会跑偏。 */
    function clock() {
      const go = box.querySelector(".mark-form .primary"), label = editing ? "保存 " + fmt(editing.pos) + " 的书签" : "在 " + fmt(at ?? st.playback.pos ?? 0) + " 插眼" + (hot ? " · 高能" : "");
      if (go.textContent !== label) go.textContent = label;
    }
    function row(m) {
      const line = make("div", "mark-row" + (m.highlight ? " hot" : ""));
      const go = make("button", "mark-go");
      go.type = "button";
      go.dataset.mark = m.id;
      go.title = m.end_pos == null ? nameOf(m) : span(m) + " · " + nameOf(m);
      go.setAttribute("aria-label", "跳到 " + span(m) + "，" + nameOf(m));
      go.append(make("b", "yqk-num", span(m)), make("span", "", nameOf(m)));
      line.setAttribute("role", "listitem");
      line.append(go);
      if (m.end_pos != null) {
        line.classList.add("clip");
        if (st.player?.capabilities?.ab_loop) {
          const loop = make("button", "yqk-btn sm plain", "循环重温");
          loop.type = "button";
          loop.dataset.markAct = "loop";
          loop.title = "循环重温 " + span(m) + "，跟看时只跳到起点";
          loop.setAttribute("aria-label", loop.title);
          line.append(loop);
        }
      }
      line.insertAdjacentHTML("beforeend", act("edit", "改备注", "pen") + act("drop", "删除这个书签", "close"));
      for (const b of line.querySelectorAll("[data-mark-act]")) b.dataset.id = m.id;
      if (editing?.id === m.id) line.setAttribute("aria-current", "true");
      return line;
    }
    function list(body) {
      const wrap = make("div", "mark-list");
      wrap.setAttribute("role", "list");
      wrap.setAttribute("aria-label", "这部片子的书签");
      wrap.append(...items.map(row));
      const old = body.querySelector(".mark-list")?.scrollTop || 0;
      body.replaceChildren();
      if (warning) body.append(make("p", "mark-warn", warning));
      if (items.length) body.append(wrap);
      else body.append(make("p", "mark-empty", broken || (ready ? "看到想记住的地方就插一个。" + (st.companion ? "" : "看片时按 B 更快，Shift+B 直接标成高能。") : "正在读取书签…")));
      wrap.scrollTop = old;
      if (items.length && st.room.active) body.append(make("small", "", "点一条只有自己跳过去，朋友继续看。"));
      const foot = make("div", "tool-row mark-foot");
      foot.append(make("small", "", "只存在这台电脑"));
      if (broken) foot.insertAdjacentHTML("beforeend", '<button type="button" class="yqk-btn sm plain" data-mark-act="retry">再试一次</button>');
      else if (items.length) foot.insertAdjacentHTML("beforeend", `<button type="button" class="yqk-btn sm plain" data-mark-act="ticket" title="预览、复制或保存 Markdown 票根">${icon("ticket", 15)}文字票根 .md</button>`);
      body.append(foot);
      if (!broken && items.length && st.player?.capabilities?.replay === true) {
        // The checkbox lives only for this list render. A new movie, edit or
        // reopening the tool must never inherit permission to share notes.
        const row = make("div", "tool-row mark-replay");
        row.innerHTML = `<button type="button" class="mark-more" data-mark-act="with-notes" role="checkbox" aria-checked="false">带备注</button>
          <button type="button" class="yqk-btn sm primary" data-mark-act="replay" title="保存 .yqk-replay.json，可在安利票根工坊里加猜题">${icon("ticket", 15)}导出陪看票</button>`;
        body.append(row, make("small", "mark-replay-hint", "朋友看到对应时刻才会收到提示。"));
      }
    }
    // 票根画成一张小纸票。复制和保存的都是后端给的那段 Markdown，这里只照着念。
    function stub(body) {
      const card = make("div", "mark-ticket"), rows = [];
      for (const line of ticket.markdown.split("\n")) {
        let m;
        if (m = /^# (.+)$/.exec(line)) card.append(make("strong", "", m[1]));
        else if (m = /^\*\*(.+?)\*\* (.+)$/.exec(line)) card.append(make("p", "", m[2]));
        else if (m = /^- (\S+) · (.+)$/.exec(line)) {
          // 备注里的特殊符号在文件里转义过，预览时还原成原来的样子
          const li = make("li", /^高能/.test(m[2]) ? "hot" : ""), [, name, more] = /^(\S+ \S+)(?: · (.*))?$/.exec(m[2]) || [0, m[2]];
          const words = make("span", "", name);
          if (more) words.append(make("em", "", more.replace(/\\(.)/g, "$1").replace(/&(lt|gt|quot|amp|#39);/g, (_, c) => ({ lt: "<", gt: ">", quot: '"', amp: "&", "#39": "'" })[c])));
          if (m[1].includes("–")) li.classList.add("clip");
          li.append(words, make("b", "yqk-num", m[1]));
          rows.push(li);
        }
      }
      const ul = make("ul");
      ul.append(...rows);
      card.append(ul);
      const more = make("button", "mark-more", "附带我的备注");
      more.type = "button";
      more.dataset.markAct = "notes";
      more.setAttribute("role", "checkbox");
      more.setAttribute("aria-checked", String(noted));
      body.replaceChildren(card, more, make("small", "", noted ? "已附带备注，分享前请自行核对。" : "仅本机，已脱敏：不带备注、路径、链接和房间。不会自动发给别人。"));
      const foot = make("div", "tool-row");
      foot.innerHTML = `<button type="button" class="yqk-btn sm plain" data-mark-act="back">${icon("back", 14)}书签</button><span class="mark-out"><button type="button" class="yqk-btn sm plain" data-mark-act="copy">${icon("copy", 14)}复制</button><button type="button" class="yqk-btn sm primary" data-mark-act="save">保存 .md</button></span>`;
      body.append(foot);
    }
    function paint() {
      plant();
      if (!box?.isConnected) { box = null; return; }
      const body = box.querySelector(".mark-body"), form1 = box.querySelector(".mark-form");
      const held = body.contains(document.activeElement) && document.activeElement, keyed = held && held.matches(":focus-visible") && held;
      form1.hidden = !!ticket;
      if (ticket) stub(body);
      else { form(); list(body); }
      // 重画以后，键盘的焦点尽量留在原来那一条。鼠标点的不留，接着按空格照样是暂停。
      if (held) (keyed && (keyed.dataset.mark ? body.querySelector(`[data-mark="${keyed.dataset.mark}"]`) : body.querySelector(`[data-mark-act="${keyed.dataset.markAct}"]`)) || box).focus({ preventScroll: true });
      placed();
    }
    const settle = target => { if (!target.matches(":focus-visible")) box?.focus({ preventScroll: true }); };

    // ------------------------------------------------ 动作
    async function run(work) {
      if (saving || entry == null) return;
      saving = true;
      try { return await work(entry); }
      catch (err) { fail(err); if (err?.code === "BOOKMARK_NOT_FOUND") load(); }
      finally { saving = false; }
    }
    // 后端没有「改」，先照原来的时刻加一条新的，成了再删旧的，中途出错也不会丢。
    async function change(old, next) {
      const { item } = await ask("add", { pos: old.pos, ...extent(old), note: old.note, highlight: old.highlight, ...next });
      await ask("remove", { id: old.id });
      return item;
    }
    function submit() {
      const note = clean(text), old = editing;
      return run(async () => {
        const item = old ? await change(old, { note, highlight: hot }) : (await ask("add", { note, highlight: hot, ...(at == null ? {} : { pos: at }) })).item;
        clear();
        notice(old ? "已改好 " + fmt(item.pos) : (item.highlight ? "高能 " : "已插眼 ") + fmt(item.pos));
        load();
      });
    }
    /** 看片时按一下就插，不打开弹层。同一处按第二下不会多一条，按着 Shift 就把它升成高能。 */
    function quick(loud) {
      if (st.playback.live) return notice("直播没有固定的时间，插不了眼");
      if (entry == null) return;
      return run(async () => {
        const here = items.find(m => Math.abs(m.pos - st.playback.pos) < SAME);
        if (here && !(loud && !here.highlight)) return notice(fmt(here.pos) + " 已经插过眼了");
        const item = here ? await change(here, { highlight: true }) : (await ask("add", { highlight: loud })).item;
        notice((item.highlight ? "高能 " : "已插眼 ") + fmt(item.pos));
        load();
      });
    }
    function saveClip(pos, end_pos) {
      if (entry == null || entry !== st.playback.entry) return;
      if (items.some(m => m.pos === pos && m.end_pos === end_pos)) return notice("这段已经存过了");
      return run(async () => {
        const saved = await ask("add", { pos, end_pos });
        if (entry !== saved.entry) return;
        notice("片段已存入书签 · " + span(saved.item));
        load();
      });
    }
    async function jump(id, repeat = false) {
      const alone = st.room.active && st.room.following, from = st.playback.pos;
      const result = await ask("jump", { id, ...(repeat && !alone ? { loop: true } : {}) });
      if (result.entry !== entry) return;
      if (result.loop) {
        loopStarted(result);
        notice("循环重温 " + span(result));
        return;
      }
      notice(repeat ? "只有你跳到 " + fmt(result.pos) + "，朋友继续看" : (alone ? "只有你跳到 " : "跳到 ") + fmt(result.pos));
      jumped(from, result.pos);
    }
    async function drop(id) {
      const old = items.find(m => m.id === id), page = await ask("remove", { id });
      dropped = old && { entry, ...old };
      if (editing?.id === id) clear();
      if (Array.isArray(page?.items)) { items = page.items; paint(); }
      if (old) showToast("info", "已删除 " + fmt(old.pos) + " 的书签", { act: "undo-mark", label: "撤销" });
    }
    function undo() {
      const old = dropped;
      dropped = null;
      if (!old || old.entry !== entry) return showToast("warn", "影片已经换了，撤销不了");
      return run(async () => { await ask("add", { pos: old.pos, ...extent(old), note: old.note, highlight: old.highlight }); showToast("ok", "书签已放回"); load(); });
    }
    async function saveReplay(target) {
      if (entry == null || choosing || saving || st.player?.capabilities?.replay !== true) return;
      const check = target.closest(".mark-replay")?.querySelector("[data-mark-act=with-notes]");
      if (!check) return;
      const withNotes = check.getAttribute("aria-checked") === "true";
      choosing = target.disabled = check.disabled = true;
      try {
        const r = await client.request("window.save_replay", { entry, mode: "create", include_bookmarks: true,
          ...(withNotes ? { include_notes: true } : {}) });
        if (!r?.saved) return;
        const result = [`陪看票已保存，共 ${r.count} 个时刻`];
        if (r.merged) result.push(`合并 ${r.merged} 条重复书签`);
        if (r.skipped) result.push(`跳过 ${r.skipped} 条越界书签`);
        if (r.damaged) result.push("已忽略损坏记录");
        if (r.hidden_notes) result.push(`已隐藏 ${r.hidden_notes} 条敏感备注`);
        showToast(r.skipped || r.damaged || r.hidden_notes ? "warn" : "ok", result.join(" · "));
        check.setAttribute("aria-checked", "false");
        if (check.isConnected) paint();
      } catch (err) { fail(err); }
      finally { choosing = target.disabled = check.disabled = false; }
    }
    const keep = {
      copy: () => client.request("window.copy_text", { text: ticket.markdown }).then(() => showToast("ok", "票根已复制，可以粘贴到别处"), () => showToast("warn", "没能复制，请再试一次")),
      // 保存窗口开着的时候不再发第二次，取消了就安静回来
      save: () => {
        if (choosing) return;
        choosing = true;
        client.request("window.save_text", { text: ticket.markdown }).then(r => { if (r?.saved) showToast("ok", "票根已保存"); }, err =>
          showToast("warn", err?.code === "BAD_REQUEST" ? "这个版本还不能直接保存，请先用「复制」" : err?.message || "没能保存，请换个位置再试")).finally(() => { choosing = false; });
      }
    };
    function click(target) {
      const what = target.dataset.markAct, m = items.find(m => m.id === target.dataset.id);
      if (target.dataset.mark) { settle(target); run(() => jump(target.dataset.mark)); return; }
      if (!what) return;
      if (what === "with-notes") {
        const include = target.getAttribute("aria-checked") !== "true";
        target.setAttribute("aria-checked", String(include));
        box.querySelector(".mark-replay-hint").textContent = include
          ? "会带上备注，分享前请自行核对。" : "朋友看到对应时刻才会收到提示。";
        return;
      }
      if (what === "replay") { settle(target); saveReplay(target); return; }
      if (what === "hot") { hot = !hot; form(); field().focus({ preventScroll: true }); return; }
      if (what === "loop" && m?.end_pos != null) { settle(target); return run(() => jump(m.id, true)); }
      if (what === "edit" && m) { editing = m; text = m.note; hot = m.highlight; paint(); field().focus({ preventScroll: true }); return; }
      if (what === "cancel") { clear(); paint(); box.focus({ preventScroll: true }); return; }
      if (what === "back") { ticket = null; paint(); return; }
      settle(target);
      if (what === "retry") { broken = ""; tries = 0; paint(); load(); }
      else if (what === "drop") run(() => drop(target.dataset.id));
      else if (what === "ticket") run(async () => { noted = false; ticket = await ask("export"); paint(); });      // 每次打开都从不带备注开始
      else if (what === "notes") run(async () => { const next = !noted; ticket = await ask("export", next ? { include_notes: true } : {}); noted = next; paint(); });
      else keep[what]?.();
    }
    function typing(value) {
      text = value;
      if (!editing) at = !value ? null : at ?? st.playback.pos;
      clock();
    }
    return {
      watch, open, click, quick, typing, undo, saveClip,
      get points() { return entry === st.playback.entry ? points : []; },
      close() { box = null; },
      submit() { box?.focus({ preventScroll: true }); submit(); },
      updated(id) { if (id === entry && entry != null) load(); },
      on: () => entry != null,
      destroy() { clearTimeout(timer); flags?.remove(); ranges?.remove(); }
    };
  }
  global.YqkMarks = { create };
})(window);
