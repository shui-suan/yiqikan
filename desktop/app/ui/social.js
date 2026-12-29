/* 散场短评和观影接龙。
 * 散场：每人写一句刚才那部，先扣着，交齐了一起翻开。
 * 接龙：候选是手牌，轮到谁谁打一张，接在正在放的后面。没打出去的还在片单原来的位置。
 * 谁写了什么、轮到谁都以服务器为准，这里只摆给大家看。两样都由人自己点开，不在放片时弹出来。
 */
(function (global) {
  "use strict";
  const { COLORS, card, bounds, fit, doll, sheet, hash, split, put, reel: reelOf, Sound, clamp } = global.YqkKit;
  const CALL = "yqk.social.call", MOODS = { love: "喜欢", laugh: "笑了", moved: "感动", wow: "惊喜", think: "回味", calm: "平静" };
  const FACE = { love: "heart", laugh: "laugh", moved: "cry", wow: "shock", think: "front", calm: "clap" };

  /** area() 是能盖住的那块；reach() 把放映窗叫出来；drives() 这一页管不管画面；taken() 说别的大画面是不是开着；here() 说这个窗口看不看得见；clear() 把它们先收起来；hush(动作) 收掉带这个按钮的提示；minded() 说放完后的小卡是不是已经管着这一刻；redraw() 让入口重画。 */
  function create({ st, client, call, icon, esc, label, notify, shell, area, laid, drives, reach, covers, figure, fade, taken, here, clear, hush, minded, redraw }) {
    const el = document.createElement("section");
    Object.assign(el, { id: "yqk-social", hidden: true });
    el.dataset.videoHole = "";
    el.innerHTML = `<header><small></small><h2></h2><p></p></header>
      <div class="so-opts"></div><div class="so-board"></div><div class="so-hand" role="group" aria-label="手牌"></div><div class="so-foot"></div>`;
    shell.append(el);
    const $ = s => el.querySelector(s), quiet = global.matchMedia("(prefers-reduced-motion: reduce)"), reel = reelOf(st);
    let view = "", full = null, fullKey = "", asking = "", session = "", busy = "", page = 0, step = 0, beat = 0, mood = "love", draft = "", told = "", turned = "", sure = false;

    // -------------------------------------------------------------- 房间
    const glow = () => st.room.active && st.room.afterglow?.phase ? st.room.afterglow : null, chain = () => st.room.active && st.room.chain?.phase ? st.room.chain : null;
    const host = () => Boolean(st.room.isHost || st.room.hosting), playing = () => (st.room.playlist || []).filter(it => /^[1-9]\d{0,15}$/.test(it.id));
    const names = new Map(), title = id => names.get(String(id)) || "这部不在片单里了", brief = id => { const { name, ep, part } = split(title(id)); return name + (ep ? part ? " P" + ep : " 第 " + ep + " 话" : ""); };
    const member = name => (st.room.members || []).find(m => m.name === name) || { name }, me = () => st.room.me || (st.room.members || []).find(m => m.me)?.name || "";
    /** 一人一个颜色，照名字定：每家的成员顺序不一样，按顺序给会对不上。撞色了往后让一个。 */
    function tint(name) {
      const used = new Set();
      for (const n of [...new Set([...(st.room.members || []).map(m => m.name), name])].sort()) {
        let c = hash(n) % COLORS.length;
        while (used.has(c) && used.size < COLORS.length) c = (c + 1) % COLORS.length;
        if (n === name) return COLORS[c];
        used.add(c);
      }
    }
    const left = () => { const p = st.playback; return p.loaded && p.dur > 0 && p.pos != null ? p.dur - p.pos : 1e9; };
    /** 这部放完了，或者只剩片尾。 */
    const ending = () => Boolean(reel.current()) && (reel.finished() || left() < 40);

    const of = kind => kind === "chain" ? chain() : glow(), room_ = (kind, args) => call("room." + (kind === "chain" ? "chain" : "afterglow"), { room_session: st.room.session, ...args });
    /** 发出去只算送到了，等房间那边真的变了才算成。 */
    const waits = new Set(), heard = done => new Promise(end => { const mine = st.room.session, stop = ok => { waits.delete(look); clearTimeout(t); end(ok); }, look = () => { if (st.room.session !== mine) stop(false); else if (done()) stop(true); }, t = setTimeout(stop, 2500, false); waits.add(look); look(); });
    async function send(kind, op, more = {}) {
      const s = of(kind), was = JSON.stringify(s);
      if (!s || busy) return false;
      busy = op; paint();
      try { await room_(kind, { op, round: s.round, ...more }); return await heard(() => JSON.stringify(of(kind)) !== was); }
      catch (err) { complain(err); return false; }
      finally { busy = ""; paint(); }
    }
    function complain(err) {
      const code = err?.code || "";
      if (/^STALE/.test(code) || /_PHASE$|_TURN$|_CHOICE$/.test(code)) return notify("info", "刚刚变过，看看新的再点");
      if (code === "AFTERGLOW_SEAT") return notify("info", "这一轮只有放完时在场的人能写，每人一条");
      if (code === "CHAIN_EMPTY") return notify("info", "房间片单里还没有能接的片，先加几部", { act: "drawer-url", label: "去加片" });
      if (code === "CHAIN_CONFLICT") return notify("warn", "投票或者专线还开着，先结束再接龙");
      if (code === "SPOTLIGHT_ACTIVE") return notify("warn", "正在打光选片，选完再接龙");
      if (code === "BAD_REQUEST" && /短评/.test(err.message || "")) return notify("warn", "只能写一行 80 字以内，别带网址、账号这些");
      notify("warn", err?.message || "没有成功，请再试一次");
    }
    /** 房间推来的只有人数和轮到谁，写了什么、接了哪些要另外问一次。只在开着的时候问。 */
    async function ask() {
      const kind = view, s = of(kind);
      if (el.hidden || !s) return;
      const key = [kind, st.room.session, s.round, s.phase, s.count].join("/");
      if (key === fullKey || key === asking) return;
      asking = key;
      try {
        const got = await room_(kind, { op: "get" });
        if (asking !== key || got?.round !== s.round) return;
        full = got; fullKey = key; paint();
      } catch (err) { if (asking === key) complain(err); }
      finally { if (asking === key) { asking = ""; const now = of(kind); if (now && view === kind && [now.round, now.count].join() !== [s.round, s.count].join()) ask(); } }
    }

    /** 界面没开着时说一声，两个窗口只有看得见的那个说。刚进房间就已经是那样的，不算新鲜事。 */
    let last = null, owe = "";                               // owe：这一轮短评还没提过。开局的消息先到，「放完了」晚一步，等到了再提
    function nudge() {
      const c = chain(), g = glow(), was = last, more = act => ({ act: "social-" + act[0], label: act[1] });
      last = { chain: c && { ...c }, glow: g && { ...g } };
      if (was?.glow && g && g.round !== was.glow.round) owe = g.phase === "idle" ? "" : g.round;
      if (!el.hidden && view === "glow") owe = "";
      if (was?.chain?.eligible && !c?.eligible) hush("social-chain");
      if (!was || !el.hidden || busy || !here() || taken() || !st.room.following) return;
      if (c?.phase === "active" && was.chain && c.round !== was.chain.round) {
        if (c.eligible) return notify("info", "轮到你接片了", more(["chain", "去出牌"]));
        if (was.chain.phase !== "active") return notify("info", "房主开了接龙，一人接一部", more(["chain", "看看"]));
      }
      if (!owe || g?.round !== owe || !g.eligible || ["choosing", "watching", "resting"].includes(st.room.coop?.phase)) return;
      if (g.phase === "open" ? g.total < 2 || g.submitted || !reel.finished() : !g.count) return;
      owe = "";
      if (g.phase === "open" && minded()) return;            // 小卡上已经有「说一句」了
      g.phase === "open" ? notify("info", "放完了，说一句刚才那部？", more(["glow", "写一句"])) : notify("info", "短评都写好了，翻开看看", more(["glow", "翻开"]));
    }

    // -------------------------------------------------------------- 开和关
    function open(kind) {
      clear(); hush("social-" + kind);
      view = kind; el.hidden = false; el.dataset.view = kind; full = null; fullKey = ""; page = 0; sure = false;
      el.setAttribute("aria-label", kind === "chain" ? "观影接龙" : "散场短评");
      put($(".so-board"), " "); form = null; covers?.again(); place(); paint(); ask(); laid();
      clearInterval(beat);
      if (!quiet.matches) beat = setInterval(() => { step++; for (const c of el.querySelectorAll("canvas[data-who]")) figureOn(c); }, 170);
    }
    function close() {
      if (el.hidden) return;
      fade?.(el);
      el.hidden = true; view = ""; full = null; clearInterval(beat); beat = 0; Sound.close(); laid(); redraw();
    }
    function place() {
      if (el.hidden) return;
      if (taken()) return close();
      const r = area(), style = `left:${Math.round(r.left)}px;top:${Math.round(r.top)}px;width:${Math.round(r.width)}px;height:${Math.round(r.height)}px`;
      el.classList.toggle("slim", r.width < 620); el.classList.toggle("short", r.height < 460);
      if (el.dataset.at === style) return;
      el.dataset.at = style; el.style.cssText = style; laid();
      if (view === "chain") paint();
    }

    // -------------------------------------------------------------- 画
    const btn = (op, text, cls = "", more = "") => `<button type="button" class="${cls}" data-act="social-${op}"${more}>${text}</button>`;
    /** 小面板里小一号。 */
    const size_ = (big, small) => el.classList.contains("slim") ? small : big;
    const dollTag = (name, act, high) => `<canvas data-who="${esc(name)}" data-pose="${act}" data-high="${high}" aria-hidden="true"></canvas>`;
    function figureOn(c) {
      const who = member(c.dataset.who), s = figure?.({ ...who, me: who.me ?? who.name === me() }) || sheet(who), d = Math.min(global.devicePixelRatio || 1, 2), high = +c.dataset.high, k = fit(s, high, d), w = Math.ceil(s.w * k), h = Math.ceil(bounds(s).h * k + 5);
      if (c.width !== Math.round(w * d) || c.height !== Math.round(h * d)) { c.width = Math.round(w * d); c.height = Math.round(h * d); c.style.width = w + "px"; c.style.height = h + "px"; }
      const g = c.getContext("2d"); g.setTransform(d, 0, 0, d, 0, 0); g.clearRect(0, 0, w, h);
      doll(g, s, c.dataset.pose, quiet.matches ? 1 : [0, 1, 2, 1][(step + (c.dataset.who.length || 0)) % 4], w / 2, h - 2, k);
    }
    function posterOn(c) {
      const id = c.dataset.film, it = playing().find(x => String(x.id) === id), img = covers?.get(it) || null, key = title(id) + (img ? "*" : "");
      if (c.dataset.drawn === key) return;
      c.dataset.drawn = key; c.width = 240; c.height = 340;
      const g = c.getContext("2d"); g.imageSmoothingQuality = "high"; card(g, title(id), img, 0, 0, 240, 340, true);
    }
    const dress = () => { for (const c of el.querySelectorAll("canvas[data-who]")) figureOn(c); for (const c of el.querySelectorAll("canvas[data-film]")) posterOn(c); };
    function say(small, big, hint) { for (const [q, v] of [["header small", small], ["header h2", big], ["header p", hint]]) { const n = $(q); if (n.textContent !== v) n.textContent = v; } }

    function paint() {
      if (el.hidden) return;
      put($(".so-opts"), btn("sound", icon(Sound.on ? "sound" : "muted", 17), "ico", ` title="${Sound.on ? "关掉提示音" : "打开提示音"}" aria-label="提示音" aria-pressed="${Sound.on}"`) + btn("close", icon("close", 17), "ico", ' title="收起来 (Esc)" aria-label="收起来"'));
      view === "chain" ? paintChain() : paintGlow();
      dress();
    }

    // -------------------------------------------------------------- 散场：一人一张，扣着写，一起翻
    /** 自己那张卡整块重画时不换节点，打到一半的字不丢。 */
    let form = null;
    function writing() {
      if (form) return form;
      form = document.createElement("form");
      form.className = "so-card so-mine";
      form.innerHTML = `<textarea name="text" maxlength="80" rows="4" required aria-label="说一句刚才那部" placeholder="说一句刚才那部"></textarea><div role="group" aria-label="什么心情">${Object.entries(MOODS).map(([k, v]) => `<button type="button" data-mood="${k}" aria-pressed="${k === mood}">${v}</button>`).join("")}</div><footer>${dollTag(me(), FACE[mood], size_(68, 46))}<button type="submit">写好了，扣上</button></footer>`;
      const area_ = form.elements.text;
      area_.value = draft;
      area_.addEventListener("input", () => { if (/[\r\n]/.test(area_.value)) area_.value = area_.value.replace(/\s*[\r\n]+\s*/g, " "); draft = area_.value; });
      area_.addEventListener("keydown", e => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); form.requestSubmit(); } });
      form.addEventListener("click", e => {
        const b = e.target.closest("[data-mood]"); if (!b) return;
        mood = form.dataset.mood = b.dataset.mood;
        for (const o of form.querySelectorAll("[data-mood]")) o.setAttribute("aria-pressed", String(o === b));
        const c = form.querySelector("canvas"); c.dataset.pose = FACE[mood]; figureOn(c);
      });
      form.addEventListener("submit", async e => { e.preventDefault(); const text = area_.value.trim(); if (text && await send("glow", "submit", { text, mood })) { draft = area_.value = ""; Sound.pop(); } });
      form.dataset.mood = mood;
      return form;
    }
    function paintGlow() {
      const s = glow(); if (!s || s.phase === "idle") return close();
      const open_ = s.phase === "open", write = open_ && s.eligible && !s.submitted, board = $(".so-board"), film = s.item == null ? "" : brief(s.item), cards = !open_ && full?.phase === "revealed" ? full.cards : [];
      const others = open_ ? s.total - (s.eligible ? 1 : 0) : 0, down = open_ ? s.count - (s.submitted ? 1 : 0) : 0;
      say(film ? "刚看完 " + film : "刚看完", open_ ? write ? "散场前，说一句" : "等大家写完，一起翻" : cards.length ? "刚才那部，大家说" : s.eligible ? "这一轮没有人写" : "这一轮已经翻开了", open_ ? write ? "写完先扣着，交齐了一起翻开。没翻之前谁也看不到" : s.eligible ? `${s.count} / ${s.total} 人写好了` : "放完时你还没进来，这一轮先看看" : cards.length || !s.eligible ? "" : "");
      if (open_) {
        const back = (cls, text) => `<div class="so-card so-back${cls}">${text}</div>`;
        const html = (s.submitted ? back(" so-down so-own", "你的扣上了") : "") + Array.from({ length: Math.min(others, 11) }, (_, i) => i < down ? back(" so-down", "") : back("", "还在写")).join("") + (others > 11 ? back("", "还有 " + (others - 11) + " 人") : "");
        let rest = board.querySelector(".so-rest"); if (!rest) { put(board, " "); board.replaceChildren(rest = document.createElement("div")); rest.className = "so-rest"; }
        put(rest, html);
        if (write && form?.parentNode !== board) { board.prepend(writing()); if (!el.contains(document.activeElement)) form.elements.text.focus({ preventScroll: true }); }
        if (!write && form) { form.remove(); form = null; }
      } else {
        if (form) { form.remove(); form = null; }
        const key = "glow/" + s.round, first = turned !== key && cards.length;
        put(board, cards.map((c, i) => `<article class="so-card so-shown" data-mood="${Object.hasOwn(MOODS, c.mood) ? c.mood : "calm"}" data-size="${[...c.text].length < 10 ? "l" : [...c.text].length < 32 ? "m" : "s"}" style="--i:${i}"><p>${esc(c.text)}</p><footer>${dollTag(c.by, FACE[c.mood] || "front", size_(72, 46))}<span><b>${esc(c.by)}</b>${MOODS[c.mood] || ""}</span></footer></article>`).join(""));
        board.classList.toggle("flip", Boolean(cards.length) && !quiet.matches && (first || board.classList.contains("flip") && turned === key));
        if (first) { turned = key; Sound.go(); cards.forEach((_, i) => setTimeout(() => { if (view === "glow") Sound.tick(i / cards.length); }, 160 + i * 150)); }
      }
      board.classList.toggle("one", (open_ ? s.total : cards.length) < 6);
      put($(".so-hand"), "");
      put($(".so-foot"), open_ ? host() ? (s.count ? btn("reveal", "不等了，翻开", "big") : "") + btn("cancel-glow", sure ? "确定不聊了？" : "这轮不聊了", sure ? "sure" : "quiet") : "" : cards.length ? btn("save-glow", "复制成散场纪念", "big") : "");
    }

    // -------------------------------------------------------------- 接龙：桌上接成一串，手里的牌轮流打
    /** 桌上只换变了的那几张：已经在的不重画，新打的那张才飞进来。 */
    function deal(line, list) {
      const was = line.children.length;
      list.forEach(([key, html], i) => {
        const old = line.children[i]; if (old?.dataset.key === key) return;
        const box = document.createElement("template"); box.innerHTML = html;
        const li = box.content.firstElementChild; li.dataset.key = key; old ? old.replaceWith(li) : line.append(li);
      });
      while (line.children.length > list.length) line.lastElementChild.remove();
      if (line.children.length !== was) line.scrollTo({ left: 1e6, behavior: was && !quiet.matches ? "smooth" : "auto" });
    }
    const room = () => { const w = el.clientWidth, slim = el.classList.contains("slim"); return clamp(Math.floor((w - (slim ? 76 : 190)) / (slim ? 74 : 104)), 3, 11); };
    function paintChain() {
      const s = chain(); if (!s || s.phase === "idle") return close();
      const on = s.phase === "active", path = full?.path || [], has = new Set(playing().map(it => String(it.id))), hand = on ? (full?.choices || []).map(String).filter(id => has.has(id) && id !== reel.current()) : [], mine = on && s.eligible;
      const size = room(), pages = Math.max(1, Math.ceil(hand.length / size)); page = clamp(page, 0, pages - 1);
      say(on ? s.count ? `已经接了 ${s.count} 部` : "第一棒" : "今晚的接龙", on ? mine ? hand.length || !full ? "轮到你了，打一张" : "手里没牌了" : `等 ${s.next} 出牌` : `接了 ${s.count} 部`, on ? hand.length || !full ? "打出去的接在后面放，没打的还在片单原来的位置" : host() ? "能接的都接完了，就到这儿吧" : "能接的都接完了，等房主收尾" : "从正在放的这部往后，就按这个顺序");
      const now = reel.current(), film = (id, by, cls = "") => `<li class="so-film${cls}" style="--c:${by ? tint(by) : "transparent"}"><canvas data-film="${esc(id)}" role="img" aria-label="${esc(brief(id))}"></canvas><b>${esc(brief(id))}</b><small>${by ? esc(by) + "接的" : "正在放"}</small></li>`;
      const slot = on ? `<li class="so-film so-slot${mine ? " mine" : ""}" style="--c:${tint(s.next)}"><span>${dollTag(s.next, mine ? "front" : "right", size_(88, 62))}</span><b>${mine ? "你" : esc(s.next)}</b><small>${mine ? "打一张放这儿" : "想想出哪张"}</small></li>` : "";
      const board = $(".so-board"), list = [...(now && has.has(now) ? [["n" + now + title(now), film(now, "", " so-now")]] : []), ...path.map(p => ["f" + p.id + p.by + title(p.id), film(String(p.id), p.by)]), ...(on ? [["s" + s.next + mine, slot]] : [])];
      let line = board.querySelector(".so-line"); if (!line) { put(board, '<ol class="so-line"></ol>'); line = board.firstElementChild; }
      if (full || !s.count) deal(line, list);
      board.classList.remove("flip", "one");
      if (s.round !== told) { if (told && mine) Sound.ding(); told = s.round; }
      const shown = hand.slice(page * size, page * size + size), mid = (shown.length - 1) / 2;
      put($(".so-hand"), !on ? "" : (pages > 1 ? btn("page", icon("back", 16), "ico so-turn", ` data-id="-1" aria-label="前面的牌"${page ? "" : " disabled"}`) : "") + `<div class="so-fan">${shown.map((id, i) => `<button type="button" class="so-play" data-act="social-pick" data-id="${esc(id)}" style="--t:${((i - mid) * 3.4).toFixed(1)}deg;--y:${(Math.abs(i - mid) ** 1.7 * 2.3).toFixed(1)}px" title="${esc(title(id))}" aria-label="打出 ${esc(brief(id))}"${mine && !busy ? "" : " disabled"}><canvas data-film="${esc(id)}" aria-hidden="true"></canvas></button>`).join("")}</div>` + (pages > 1 ? btn("page", icon("right", 16), "ico so-turn", ` data-id="1" aria-label="后面的牌"${page < pages - 1 ? "" : " disabled"}`) : ""));
      $(".so-hand").classList.toggle("mine", mine);
      put($(".so-foot"), on ? host() ? (mine ? "" : btn("skip", `跳过 ${esc(s.next)}`, "quiet")) + (s.count ? btn("finish", "就到这儿", "big soft") : btn("cancel-chain", "不接了", "quiet")) : "" : btn("save-chain", "复制这份片单", "big") + (host() ? btn("start", "再接一轮", "big soft") : ""));
    }

    // -------------------------------------------------------------- 按钮
    async function show(kind) {
      if (drives()) return open(kind);
      if (await reach()) { try { localStorage.setItem(CALL, JSON.stringify([Date.now(), kind])); } catch (_) { /* 叫不到就在这边开 */ } return; }
      open(kind);
    }
    async function save(kind) {
      try {
        const got = await room_(kind, { op: "export" });
        await client.request("window.copy_text", { text: String(got?.markdown || "") });
        notify("ok", kind === "chain" ? "片单已复制，去聊天窗口粘贴就行" : "散场纪念已复制，里面没有昵称和房间名");
      } catch (err) { notify("warn", err?.message || "没能复制"); }
    }
    async function press(op, id) {
      Sound.wake(); if (op !== "cancel-glow") sure = false;
      if (op === "close") return close();
      if (op === "sound") { Sound.on = !Sound.on; if (Sound.on) { Sound.wake(); Sound.ping(); } return paint(); }
      if (op === "glow" || op === "chain") return show(op);
      if (op === "ask") { const now = Number(reel.current()); if (now && await send("glow", "start", { item: now })) show("glow"); return; }
      if (op === "start") { if (await send("chain", "start")) show("chain"); return; }
      if (op === "page") { page += Number(id); return paint(); }
      if (op === "pick") { const b = [...el.querySelectorAll(".so-play")].find(x => x.dataset.id === id); b?.classList.add("gone"); Sound.pop(); if (!await send("chain", "pick", { id: Number(id) })) b?.classList.remove("gone"); return; }
      if (op === "skip" || op === "finish") return void send("chain", op);
      if (op === "cancel-chain") return void send("chain", "cancel");
      if (op === "reveal") return void send("glow", "reveal");
      if (op === "cancel-glow") { if (!sure) { sure = true; return paint(); } sure = false; if (await send("glow", "cancel")) close(); return; }
      if (op === "save-glow" || op === "save-chain") return save(op.slice(5));
    }
    el.addEventListener("wheel", e => { const line = e.target.closest(".so-line"); if (line && Math.abs(e.deltaY) > Math.abs(e.deltaX)) { line.scrollLeft += e.deltaY; e.preventDefault(); } else if (e.target.closest(".so-hand") && view === "chain" && el.querySelector(".so-turn")) { const now = performance.now(); if (now - (el.turnedAt || 0) > 260) { el.turnedAt = now; page += Math.sign(e.deltaY); paint(); } e.preventDefault(); } }, { passive: false });
    el.addEventListener("keydown", e => { if (e.key !== "Escape" && e.target.matches("textarea")) e.stopPropagation(); });

    /** 入口。散场单独一条；接龙没开时是房主的一个小按钮，开了人人都看得到轮到谁。 */
    const bar = (act, pic, cls, text, more, tip) => `<button type="button" class="mt-strip${cls}" data-act="social-${act}" title="${esc(tip)}">${icon(pic, 16)}<b>${text}</b><small>${esc(more)}</small></button>`;
    function glowStrip() {
      const s = glow(); if (!s) return "";
      if (s.phase === "open") { const film = s.item == null ? "" : split(title(s.item)).name; if (!s.eligible) return ""; return s.total < 2 && !s.count && !host() ? "" : bar("glow", "pen", " on", "散场短评", s.submitted ? `${s.count} / ${s.total} 人写好了` : film ? `说一句《${film}》` : "说一句刚才那部", "写完先扣着，交齐了一起翻开"); }
      if (s.phase === "revealed" && s.eligible && s.count) return bar("glow", "pen", " on", "散场短评", `${s.count} 条，翻开看看`, "刚才那部，大家说了什么");
      return host() && ending() && !st.room.clock?.live && (st.room.members || []).length > 1 ? bar("ask", "pen", "", "散场聊两句", "每人写一句，一起翻", "每人写一句刚才那部，交齐了一起翻开") : "";
    }
    function chainStrip() {
      const s = chain(); if (!s) return "";
      if (s.phase === "active") return bar("chain", "link", " on", "观影接龙", s.eligible ? "轮到你了" : `等 ${s.next} 出牌`, "打开接龙");
      return host() ? bar("start", "link", "", "观影接龙", s.phase === "finished" ? "再接一轮" : "一人接一部", "轮流打一张，接成今晚的片单") : "";
    }
    const doneStrip = () => { const s = chain(); return s?.phase === "finished" && s.count ? bar("chain", "link", " on", "今晚的接龙", `接了 ${s.count} 部`, "看看接出来的片单") : ""; };

    const size = new ResizeObserver(() => place()); size.observe(shell);
    const heardCall = e => { if (e.key !== CALL || !e.newValue || !drives()) return; try { const [at, kind] = JSON.parse(e.newValue); if (Date.now() - at < 5000 && ["glow", "chain"].includes(kind)) open(kind); } catch (_) { /* 不认识就算了 */ } };
    global.addEventListener("storage", heardCall);
    /** 换了一间房，上一间写到一半的、看过的都不带过来。 */
    function arrive() { if (st.room.session === session) return; session = st.room.session; names.clear(); reel.reset(); draft = told = turned = ""; last = null; owe = ""; form?.remove(); form = null; if (!el.hidden) close(); }
    return { press, close, place, glowStrip, chainStrip, doneStrip,
      /** 刚才那部还能写一句。 */
      get writable() { const s = glow(); return Boolean(s?.phase === "open" && s.eligible && !s.submitted && s.total > 1); },
      get visible() { return !el.hidden; }, get chaining() { return chain()?.phase === "active"; },
      refreshArt() { if (!el.hidden) dress(); }, redress() { if (!el.hidden) dress(); },
      /** 房间、片单或者播放有变化时叫一声。 */
      changed() { arrive(); reel.follow(); for (const it of playing()) names.set(String(it.id), label(it)); for (const f of [...waits]) f(); nudge(); if (el.hidden) return; if (!of(view)) return close(); paint(); ask(); },
      destroy() { size.disconnect(); clearInterval(beat); global.removeEventListener("storage", heardCall); Sound.close(); el.remove(); } };
  }
  global.YqkSocial = { create };
})(window);
