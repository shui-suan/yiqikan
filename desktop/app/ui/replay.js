/* 陪看票：朋友提前留好的吐槽和猜题，看到那一刻才出现，不用同时在线。
 * 到没到点、答案是什么都由后端管，没到时间网页也不知道。这里只把送来的画出来：不暂停影片，不往房间发，文字只当文字。
 */
(function (global) {
  "use strict";
  const LONG = 120, SHORT = 60, STACK = 3;                  // 一句话、一个选项最多几个字，留言最多摞几张
  const clean = text => text.replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/gu, c => c === "\u200d" ? c : " ").trim();
  const make = (tag, cls, text) => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text != null) el.textContent = text;
    return el;
  };
  const LOOK = { note: ["chat", "留言"], highlight: ["bolt", "高能"], pause_prompt: ["pause", "提示"], quiz: ["ask", "猜题"] };

  /** root 放到点出现的卡片，laid() 是它的大小变了，seen() 是这扇窗口管不管画，speak(哪种, 字) 让放映厅里的小人演，说得完就返回真。 */
  function create({ st, client, fmt, icon, root, notice, showToast, placed, shown, laid, seen, speak }) {
    let entry = null, state = null, rev = -1, denied = null, busy = false, touched = false, warned = 0, ended = false;
    const cards = new Map(), score = { right: 0, all: 0, done: new Set() };
    let box = null, page = "", text = "", hot = false, at = null, draft = [], books = false, notes = false, form = blank();
    let beat = 0, last = 0, markersChanged;
    function blank() { return { kind: "note", text: "", options: ["", ""], answer: 0, after: 10, at: null }; }

    const on = () => { const pb = st.playback; return st.player?.capabilities?.replay === true && (st.role !== "panel" || st.companion) && pb.loaded && pb.ready !== false && !pb.live && pb.dur > 0 && Number.isInteger(pb.entry) && pb.entry !== denied; };
    const loaded = () => Boolean(state?.loaded), unsaved = () => loaded() && touched;
    const here = () => (st.playback.pos || 0) - (state?.offset || 0);              // 票上走到第几秒

    // ------------------------------------------------ 跟后端对上
    function reset() {
      state = null; rev = -1; touched = ended = false;
      markersChanged?.();
      Object.assign(score, { right: 0, all: 0 });
      score.done.clear();
      draft = []; form = blank(); text = ""; hot = books = notes = false; at = null; page = "";
      wipe();
    }
    async function load() {
      const asked = entry;
      try {
        const got = await client.request("replay.get", { entry: asked });
        if (asked === entry) accept(got);
      } catch (err) {
        if (asked !== entry || err?.code !== "BAD_REQUEST") return;                // 旧后端不认识，这一部就不再问
        denied = asked;
        watch();
      }
    }
    /** 收下新状态。另一扇窗口和自己的回执可能先后到，旧的丢掉。 */
    function accept(got) {
      if (!got || got.entry !== entry || !(got.rev >= rev)) return;
      if (got.rev !== rev) wipe();
      const was = loaded();
      state = got; rev = got.rev;
      markersChanged?.(state);
      if (was !== loaded()) shown();
      const open = new Set((got.quizzes || []).map(q => q.id));
      for (const q of got.quizzes || []) ask(q);
      for (const [key, c] of cards) if (c.quiz && c.quiz.answer == null && !open.has(c.quiz.id)) drop(key);
      paint();
    }
    function event(type, got) {
      if (!got || got.entry !== entry) return;
      if (type === "replay.updated") return accept(got);
      const cue = got.cue;
      if (type !== "replay.cue" || !cue || !loaded() || got.rev !== rev) return;
      if (cue.kind === "quiz") { if (ask(cue)) speak("quiz", ""); }
      else if (cue.kind === "reveal") reveal(cue);
      else if (LOOK[cue.kind] && !(seen() && speak(cue.kind, cue.text))) say(cue);
    }
    /** 每次播放状态更新都叫一次。换了片才重新读，平时只走题目的倒计时。 */
    function watch() {
      const now = on() ? st.playback.entry : null;
      if (now !== entry) {
        entry = now;
        reset();
        if (now != null) load();
        shown();
        paint();
      }
      if (box && page !== "make" && loaded()) clock();
      for (const [key, c] of cards) if (c.quiz) tick(key, c);
      const over = Boolean(st.playback.ended);
      if (over !== ended) { ended = over; if (over && unsaved()) farewell(); }
    }

    // ------------------------------------------------ 到点出现的卡片
    function put(key, kind, life) {
      drop(key, true);
      const el = make("section", "cue is-" + kind);
      el.dataset.cue = key;
      el.setAttribute("data-video-hole", "");
      const c = { el, kind, life, born: performance.now() };
      cards.set(key, c);
      root.append(el);
      const loose = [...cards].filter(([, c]) => !c.quiz && c.kind !== "quiz");
      if (loose.length > STACK) drop(loose[0][0], true);
      root.hidden = false;
      if (life && !beat) { last = performance.now(); beat = setInterval(age, 250); }
      return c;
    }
    function drop(key, quiet) {
      const c = cards.get(key);
      if (!c) return;
      c.el.remove();
      cards.delete(key);
      root.hidden = !cards.size;
      if (!quiet) laid();
    }
    function wipe() { for (const key of [...cards.keys()]) drop(key, true); laid(); }
    /** 停下来看的时候、鼠标指着的时候不收。 */
    function age() {
      const now = performance.now(), gone = now - last;
      last = now;
      let left = false;
      for (const [key, c] of [...cards]) {
        if (!c.life) continue;
        if (!st.playback.paused && !c.el.matches(":hover")) c.life -= gone;
        if (c.life <= 0) drop(key); else left = true;
      }
      if (!left) { clearInterval(beat); beat = 0; }
    }
    const head = (kind, words) => {
      const line = make("header"), mark = make("span", "cue-icon");
      mark.innerHTML = icon(LOOK[kind][0], 15);
      line.append(mark, make("p", "", words));
      return line;
    };
    const shut = () => { const b = make("button", "cue-shut"); b.type = "button"; b.dataset.cueAct = "close"; b.title = "收起"; b.setAttribute("aria-label", "收起"); b.innerHTML = icon("close", 12); return b; };
    let serial = 0;
    function say(cue) {
      if (!seen()) return;
      const c = put("n" + (cue.id ?? "x") + "." + ++serial, cue.kind, Math.min(9500, 3200 + [...cue.text].length * 110));
      c.el.append(head(cue.kind, cue.text), shut());
      laid();
    }
    /** 出题。状态里再送来同一道就只更新选了哪个，倒回去重来的才重新画。 */
    function ask(q) {
      if (!seen()) return false;
      const key = "q" + q.id, old = cards.get(key);
      if (old && old.quiz.answer == null) { old.quiz = { ...q, choice: q.choice ?? old.quiz.choice }; choices(old); return false; }      // 刚点的可能还没报上去
      const c = put(key, "quiz", 0), options = make("div", "cue-options");
      c.quiz = q;
      options.setAttribute("role", "group");
      options.setAttribute("aria-label", q.text);
      q.options.forEach((words, i) => {
        const b = make("button");
        b.type = "button";
        b.dataset.cuePick = i;
        b.append(make("b", "", String.fromCharCode(65 + i)), make("span", "", words));
        options.append(b);
      });
      c.el.append(head("quiz", q.text), options, make("small", "yqk-num"), make("i", "cue-line"));
      choices(c);
      tick(key, c);
      laid();
      return true;
    }
    function choices(c) {
      const { choice, answer } = c.quiz, done = answer != null;
      c.el.classList.toggle("is-done", done);
      c.el.setAttribute("aria-busy", String(!!c.sending && !done));
      for (const b of c.el.querySelectorAll("[data-cue-pick]")) {
        const i = Number(b.dataset.cuePick);
        b.setAttribute("aria-pressed", String(i === choice));
        b.setAttribute("aria-disabled", String(done || c.sending === true || choice != null));
        b.classList.toggle("right", done && i === answer);
        b.classList.toggle("wrong", done && i === choice && i !== answer);
      }
    }
    function tick(key, c) {
      const q = c.quiz, t = here(), left = q.reveal_at - t;
      if (q.answer != null) return;
      // 跳到别处了，揭晓也不会再来。题目刚到时播放位置可能还没跟上，先不急着判断
      if (performance.now() - c.born > 1500 && (t < q.at - .6 || left < -1.6)) return drop(key);
      const words = (q.choice != null ? "选好了，" : c.sending ? "正在提交，" : "") + (left > 1 ? Math.ceil(Math.min(left, q.reveal_at - q.at)) + " 秒后揭晓" : "马上揭晓"), small = c.el.querySelector("small");
      if (c.full) return;
      if (small.textContent !== words) small.textContent = words;
      c.el.style.setProperty("--left", Math.max(0, Math.min(1, left / (q.reveal_at - q.at))).toFixed(3));
    }
    function reveal(cue) {
      if (!seen()) return;
      const key = "q" + cue.id;
      if (!cards.get(key)) ask({ ...cue, kind: "quiz" });
      const c = cards.get(key), q = c.quiz = { ...cue, choice: cue.choice ?? c.quiz.choice }, right = q.choice === q.answer;
      const small = c.el.querySelector("small"), letter = String.fromCharCode(65 + q.answer);
      if (q.choice != null && !score.done.has(q.id)) { score.done.add(q.id); score.all++; if (right) score.right++; }
      small.textContent = q.choice == null ? "答案是 " + letter : right ? "猜对了！" + (score.right > 1 ? " 第 " + score.right + " 次" : "") : "差一点，是 " + letter;
      c.el.style.setProperty("--left", 0);
      c.el.classList.toggle("is-right", q.choice != null && right);
      c.life = 5200;
      if (!beat) { last = performance.now(); beat = setInterval(age, 250); }
      choices(c);
      laid();
      speak(q.choice == null ? "tell" : right ? "right" : "wrong", "");
      if (box) paint();
    }
    async function pick(c, choice) {
      const q = c.quiz;
      if (c.sending || q.choice != null || q.answer != null) return;
      const args = { entry, rev, id: q.id, choice }, key = "q" + q.id;
      const current = () => entry === args.entry && rev === args.rev && cards.get(key) === c && c.quiz.answer == null;
      c.sending = true;
      choices(c);
      tick(key, c);
      try {
        let got;
        try {
          got = await client.request("replay.answer", args);
        } catch (err) {
          // 外部播放器跳转时暂时没有确认位置。只在同一张票、同一道题仍开放时补交一次。
          if (err?.code !== "STALE_MEDIA" || !st.companion) throw err;
          for (const delay of [100, 180, 300]) {
            await new Promise(resolve => setTimeout(resolve, delay));
            if (!current() || c.quiz.choice != null) return;
            let snapshot;
            try { snapshot = await client.request("replay.get", { entry: args.entry }); }
            catch (probe) { if (probe?.code === "STALE_MEDIA") continue; throw probe; }
            if (!current()) return;
            if (snapshot?.entry !== args.entry || snapshot.rev !== args.rev) { load(); return; }
            const active = snapshot.quizzes?.find(item => item.id === q.id);
            if (!active || active.choice != null) { accept(snapshot); return; }
            got = await client.request("replay.answer", args);
            break;
          }
          if (!got) throw err;
        }
        if (entry !== args.entry || rev !== args.rev) return;
        touched = true;
        if (!current()) return;
        c.quiz.choice = choice;
        if (got?.item?.recorded === false) { c.full = true; c.el.querySelector("small").textContent = "选好了。票已经写满，带不进回执"; }
      } catch (err) {
        if (current()) failed(err);
      } finally {
        c.sending = false;
        if (current()) { choices(c); tick(key, c); }
      }
    }
    /** 看完了，反应还没带走。 */
    function farewell() {
      if (!seen()) return;
      const c = put("bye", "note", 0), row = make("div", "cue-row"), b = make("button", "yqk-btn primary sm", "存成回执…");
      b.type = "button";
      b.dataset.cueAct = "save";
      row.append(b);
      c.el.append(head("note", "看完啦。把你的吐槽和猜题结果带给朋友？"), row, shut());
      laid();
    }

    // ------------------------------------------------ 动作
    function failed(err) {
      const code = err?.code;
      showToast(/^(STALE|BUSY)/.test(code) ? "warn" : "error", code === "BAD_REQUEST" ? "这个版本还用不了陪看票，请更新一起看" : code === "STALE_MEDIA" ? "影片还没停稳，等一下再试一次" : code === "INVALID_REPLAY" && !err.message ? "这个文件不是陪看票，或者已经损坏" : err?.message || "没有成功，请再试一次");
      if (/^STALE/.test(code)) load();
    }
    async function run(work) {
      if (busy || entry == null) return;
      busy = true;
      const asked = entry;
      try { return await work(asked); }
      catch (err) { if (asked === entry) failed(err); }
      finally { busy = false; }
    }
    const bring = () => run(async asked => {
      const got = await client.request("window.open_replay", { entry: asked });
      if (got?.cancelled || asked !== entry) return;
      touched = false; ended = Boolean(st.playback.ended); page = "";
      Object.assign(score, { right: 0, all: 0 });
      score.done.clear();
      accept(got);
      notice("陪看票打开了，一共 " + got.count + " 条");
    });
    const keep = () => run(async asked => {
      const got = await client.request("window.save_replay", { entry: asked, mode: "receipt", rev });
      if (!got?.saved || asked !== entry) return;
      touched = false;
      drop("bye");
      showToast("ok", "回执存好了，一共 " + got.count + " 条，发给朋友就能看到");
      paint();
    });
    const shift = value => run(async asked => {
      const next = Number(Math.max(-600, Math.min(600, value)).toFixed(3));
      if (next === state.offset) return;
      const got = await client.request("replay.offset", { entry: asked, rev, offset: next });
      if (asked === entry) accept(got);
    });
    const unload = () => run(async asked => {
      const got = await client.request("replay.unload", { entry: asked, rev });
      if (asked !== entry) return;
      touched = false; page = "";
      wipe();
      accept(got);
    });
    const react = () => {
      const words = clean(text), loud = hot;
      if (!words) return;
      return run(async asked => {
        const got = await client.request("replay.react", { entry: asked, rev, text: words, ...(loud ? { highlight: true } : {}) });
        if (asked !== entry) return;
        touched = true;
        text = ""; hot = false;
        notice("留在 " + fmt((got?.item?.at ?? here()) + (state.offset || 0)) + " 了");
        paint();
      });
    };
    const write = () => run(async asked => {
      const events = draft.map(({ kind, at, text, options, answer, reveal_at }) => kind === "quiz" ? { kind, at, text, options, answer, reveal_at } : { kind, at, text });
      const got = await client.request("window.save_replay", { entry: asked, mode: "create", ...(events.length ? { events } : {}), ...(books ? { include_bookmarks: true } : {}), ...(books && notes ? { include_notes: true } : {}) });
      if (got?.saved) showToast("ok", "陪看票存好了，一共 " + got.count + " 条，发给朋友就行");
    });
    /** 做票时放下一条。停在开始写的那一刻，写得慢也不会跑偏。 */
    function lay() {
      const words = clean(form.text), when = Number((form.at ?? st.playback.pos ?? 0).toFixed(3)), item = { kind: form.kind, at: when, text: words };
      if (!words) return showToast("warn", form.kind === "quiz" ? "先写题目" : "先写一句话");
      if (form.kind === "quiz") {
        const options = form.options.map(clean), full = options.map((o, i) => [o, i]).filter(([o]) => o);
        if (full.length < 2) return showToast("warn", "至少写两个选项");
        const answer = full.findIndex(([, i]) => i === form.answer);
        if (answer < 0) return showToast("warn", "圈出哪个是答案");
        Object.assign(item, { options: full.map(([o]) => o), answer, reveal_at: Number((when + form.after).toFixed(3)) });
      }
      draft.push(item);
      draft.sort((a, b) => a.at - b.at);
      form = { ...blank(), kind: form.kind, after: form.after };
      paint();
    }
    /** 换片前叫一次。还有反应没带走就提醒，返回真表示先别换，再点一次才放行。 */
    function hold() {
      const doing = draft.length > 0;
      if (!unsaved() && !doing || performance.now() < warned) return false;
      warned = performance.now() + 8000;
      showToast("warn", (doing ? "陪看票还没存成文件" : "陪看的反应还没带走") + "，换片就没了。再点一次直接换", doing ? undefined : { act: "replay-save", label: "先存回执" });
      return true;
    }

    // ------------------------------------------------ 弹层里的一页
    const btn = (what, label, cls = "plain", more = "") => `<button type="button" class="yqk-btn sm ${cls}" data-replay="${what}"${more}>${label}</button>`;
    function open(host) { box = host; page = page === "make" ? page : ""; paint(); }
    function paint() {
      if (!box?.isConnected) { box = null; return; }
      const held = box.contains(document.activeElement) && document.activeElement, name = held && held.name;
      if (page === "make") maker(); else if (!loaded()) cover(); else player();
      if (held) (name && box.querySelector(`[name="${name}"]`) || box).focus({ preventScroll: true });
      placed();
    }
    function cover() {
      box.innerHTML = `<p class="mark-empty">朋友提前留的吐槽和猜题，看到那一刻才会出现。人不在，也能陪你看完。</p>
        <div class="replay-big">${btn("open", icon("ticket", 15) + "打开朋友的票…", "primary")}${btn("make", icon("pen", 14) + "给朋友做一张")}</div>
        <small>只在这台电脑上，不会发到房间。</small>`;
    }
    function player() {
      const offset = state.offset || 0;
      box.innerHTML = `<div class="tool-row"><span>正在陪看，共 ${state.count} 条</span><small class="replay-score" ${score.all ? "" : "hidden"}>猜对 ${score.right} / ${score.all}</small></div>
        <form class="mark-form" data-replay-form="react"><div class="mark-note"><input type="text" name="say" maxlength="${LONG}" placeholder="也留一句，带回给朋友" aria-label="留一句吐槽" autocomplete="off">
          <button type="button" class="yqk-btn icon sm quiet" data-replay="hot" aria-pressed="${hot}" title="标成高能" aria-label="标成高能">${icon("bolt", 15)}</button></div>
          <div class="tool-row"><button class="yqk-btn primary sm"></button></div></form>
        <div class="tool-row"><span>票比我的片子</span>${btn("zero", "归零", "plain", offset ? "" : ' aria-disabled="true"')}</div>
        <div class="align-set">${[-1, -.1].map(n => btn(n, "−" + -n)).join("")}<output class="yqk-num">${offset ? (offset > 0 ? "+" : "−") + Math.abs(offset) + " 秒" : "0 秒"}</output>${[.1, 1].map(n => btn(n, "+" + n)).join("")}</div>
        <small>来早了就加，来晚了就减。和房间的校准互不影响。</small>
        <div class="tool-row mark-foot">${page === "bye" ? "<small>反应还没带走，收起就没了</small>" + btn("drop", "不要了") : btn("unload", "收起这张票")}${btn("save", "存回执…", page === "bye" ? "primary" : "plain")}</div>`;
      box.querySelector("[name=say]").value = text;
      clock();
    }
    function clock() {
      const go = box.querySelector("[data-replay-form=react] .primary"), label = "留在 " + fmt(st.playback.pos || 0) + (hot ? " · 高能" : "");
      if (go && go.textContent !== label) go.textContent = label;
    }
    function maker() {
      const quiz = form.kind === "quiz", when = form.at ?? st.playback.pos ?? 0;
      box.innerHTML = `<div class="tool-row">${btn("back", icon("back", 14) + "返回", "quiet")}<span>给朋友做一张</span></div>
        <div class="tool-seg replay-kinds" role="group" aria-label="放什么">${["note", "highlight", "quiz", "pause_prompt"].map(k => `<button type="button" class="yqk-btn sm plain" data-replay="kind" data-kind="${k}" aria-pressed="${k === form.kind}">${LOOK[k][1]}</button>`).join("")}</div>
        <form class="mark-form" data-replay-form="lay">
          <div class="mark-note"><input type="text" name="words" maxlength="${LONG}" placeholder="${quiz ? "问什么" : form.kind === "pause_prompt" ? "比如：这里停一下猜猜" : "看到这里想说什么"}" aria-label="写什么" autocomplete="off"></div>
          ${quiz ? `<div class="replay-options" role="radiogroup" aria-label="选项，圈出答案">${form.options.map((_, i) => `<div><button type="button" role="radio" data-replay="right" data-i="${i}" aria-checked="${i === form.answer}" title="这个是答案" aria-label="选项 ${String.fromCharCode(65 + i)} 是答案"></button><input type="text" name="o${i}" maxlength="${SHORT}" placeholder="选项 ${String.fromCharCode(65 + i)}" aria-label="选项 ${String.fromCharCode(65 + i)}" autocomplete="off"></div>`).join("")}</div>
          <div class="tool-row">${form.options.length < 6 ? btn("option", "加个选项", "quiet") : ""}<label class="replay-after"><input type="number" name="after" min="1" max="3600" step="1">秒后揭晓</label></div>` : ""}
          <button class="yqk-btn primary sm">放在 ${fmt(when)}</button></form>
        <div class="mark-list replay-draft" role="list" ${draft.length ? "" : "hidden"}></div>
        <button type="button" class="mark-more" role="checkbox" data-replay="books" aria-checked="${books}">加上这部片子的书签</button>
        ${books ? `<button type="button" class="mark-more" role="checkbox" data-replay="notes" aria-checked="${notes}">连书签的备注一起</button>` : ""}
        <small>文件能直接打开看到答案和文字，发之前自己再看一眼。</small>
        ${btn("write", "存成文件…", "plain", draft.length || books ? "" : ' aria-disabled="true"')}`;
      box.querySelector("[name=words]").value = form.text;
      form.options.forEach((o, i) => { const f = box.querySelector(`[name=o${i}]`); if (f) f.value = o; });
      const after = box.querySelector("[name=after]");
      if (after) after.value = form.after;
      box.querySelector(".replay-draft").append(...draft.map((d, i) => {
        const line = make("div", "mark-row" + (d.kind === "highlight" ? " hot" : "")), words = make("span", "mark-go");
        words.append(make("b", "yqk-num", fmt(d.at)), make("span", "", (d.kind === "quiz" ? "猜题：" : "") + d.text));
        line.setAttribute("role", "listitem");
        line.append(words);
        line.insertAdjacentHTML("beforeend", `<button type="button" class="yqk-btn icon sm quiet" data-replay="cut" data-i="${i}" title="去掉这条" aria-label="去掉这条">${icon("close", 14)}</button>`);
        return line;
      }));
    }
    function typing(input) {
      const v = input.value;
      if (input.name === "say") { text = v; return; }
      if (input.name === "after") { form.after = Math.max(1, Math.min(3600, Math.round(Number(v)) || 10)); return; }
      if (form.at == null && v) { form.at = st.playback.pos || 0; box.querySelector("[data-replay-form=lay] .primary").textContent = "放在 " + fmt(form.at); }
      if (input.name === "words") form.text = v;
      else form.options[Number(input.name.slice(1))] = v;
    }
    function submit(el) { box.focus({ preventScroll: true }); return el.dataset.replayForm === "react" ? react() : lay(); }
    function click(target) {
      const what = target.dataset.replay, i = Number(target.dataset.i);
      if (!what || target.getAttribute("aria-disabled") === "true") return;
      if (!target.matches(":focus-visible")) box.focus({ preventScroll: true });
      if (what === "open") return bring();
      if (what === "save") return keep();
      if (what === "write") return write();
      if (what === "unload" && !unsaved() || what === "drop") return unload();
      if (what === "zero") return shift(0);
      if (Number(what)) return shift((state.offset || 0) + Number(what));
      if (what === "unload") page = "bye";
      else if (what === "make" || what === "back") page = what === "make" ? "make" : "";
      else if (what === "hot") hot = !hot;
      else if (what === "kind") form.kind = target.dataset.kind;
      else if (what === "right") form.answer = i;
      else if (what === "option") form.options.push("");
      else if (what === "cut") draft.splice(i, 1);
      else if (what === "books") { books = !books; if (!books) notes = false; }
      else if (what === "notes") notes = !notes;
      paint();
    }
    root.addEventListener("click", e => {
      const b = e.target.closest("[data-cue-act], [data-cue-pick]"), key = b?.closest("[data-cue]")?.dataset.cue, c = key && cards.get(key);
      if (!c) return;
      if (!b.matches(":focus-visible")) b.blur();                // 接着按空格还是暂停
      if (b.dataset.cueAct === "close") drop(key);
      else if (b.dataset.cueAct === "save") keep();
      else pick(c, Number(b.dataset.cuePick));
    });
    return { on, loaded, watch, event, onMarkers(fn) { markersChanged = fn; }, open, click, typing, submit, hold, save: keep, close() { box = null; }, destroy() { clearInterval(beat); } };
  }
  global.YqkReplay = { create };
})(window);
