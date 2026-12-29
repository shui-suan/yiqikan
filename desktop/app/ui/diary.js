/* 票夹：和朋友一起看过的每一晚。一部片子一张票，月历上看哪天看了什么，票根墙上一张张翻，点开是那晚大家说过的话。
 *
 * 内容都在这台电脑上，由播放端收（diary.*），不进房间。列表里只有票面，短评、接龙、专线这些点开一张才去要。
 * 从哪个窗口点开就在哪个窗口看，不去盖正在放的片子。片名、昵称、短评都来自外面，只当文字放。
 */
(function (global) {
  "use strict";
  const { tone, art, inkOf, fit, bounds, doll, sheet, split, put, clamp } = global.YqkKit;
  const WEEK = "一二三四五六日", MOODS = { love: "喜欢", laugh: "笑了", moved: "感动", wow: "惊喜", think: "回味", calm: "平静" };
  const FACE = { love: "heart", laugh: "laugh", moved: "cry", wow: "shock", think: "front", calm: "clap" }, KEY = "yqk.diary.view";
  const two = n => String(n).padStart(2, "0");
  /** "2026-12-28" 拆成数。写坏了的当没有。 */
  const day = text => { const m = /^(\d{4})-(\d\d)-(\d\d)$/.exec(text || ""); return m ? { y: +m[1], m: +m[2], d: +m[3], w: (new Date(+m[1], m[2] - 1, +m[3]).getDay() + 6) % 7 } : null; };
  const lasted = sec => { const m = Math.round((sec || 0) / 60); return m < 60 ? m + " 分钟" : Math.floor(m / 60) + " 小时" + (m % 60 ? " " + m % 60 + " 分" : ""); };
  const clock = sec => { const s = Math.max(0, Math.floor(sec || 0)), h = Math.floor(s / 3600); return (h ? h + ":" + two(Math.floor(s / 60) % 60) : two(Math.floor(s / 60))) + ":" + two(s % 60); };

  /** able() 说播放端会不会收票；area() 是能盖住的那块；taken() 说别的大画面开着；redraw() 让首页的入口重画。 */
  function create({ st, client, icon, esc, notify, shell, area, laid, figure, fade, clear, taken, able, redraw }) {
    const el = document.createElement("section");
    Object.assign(el, { id: "yqk-diary", hidden: true });
    el.dataset.videoHole = "";
    el.setAttribute("aria-label", "票夹");
    el.innerHTML = `<header><small>只存在这台电脑</small><h2>票夹</h2></header>
      <div class="dy-opts"><label class="dy-find">${icon("search", 15)}<input type="search" maxlength="60" placeholder="找片名或者朋友" aria-label="在票夹里找" autocomplete="off"></label><span class="dy-views"></span></div>
      <nav class="dy-bar"></nav><div class="dy-body"></div><footer class="dy-foot"></footer>`;
    shell.append(el);
    const $ = s => el.querySelector(s), quiet = global.matchMedia("(prefers-reduced-motion: reduce)"), find = $("input");
    let view = "month", month = null, months = [], stats = null, items = [], more = false, enabled = true, query = "", picked = "", full = null, opened = "", loading = false, failed = "", sure = false, seq = 0, step = 0, beat = 0, latest = null, typing = 0;
    try { if (localStorage.getItem(KEY) === "wall") view = "wall"; } catch (_) { /* 只是记住习惯 */ }

    // ---------------------------------------------------------------- 取
    const whole = m => /^\d{4}-\d\d$/.test(m || "") ? m : null, thisMonth = () => { const d = new Date(); return d.getFullYear() + "-" + two(d.getMonth() + 1); };
    const sane = it => it && typeof it.id === "string" && day(it.date) && typeof it.title === "string";
    function take(got) {
      enabled = got?.enabled !== false;
      months = (Array.isArray(got?.months) ? got.months : []).filter(m => whole(m?.month)).sort((a, b) => a.month < b.month ? -1 : 1);
      items = (Array.isArray(got?.items) ? got.items : []).filter(sane).sort((a, b) => (b.ended_at || 0) - (a.ended_at || 0) || (a.date < b.date ? 1 : -1));
      more = Boolean(got?.has_more);
      stats = got?.stats || null;
      if (!query) month = whole(got?.month) || month || thisMonth();
      if (!items.some(it => it.date === picked)) picked = items[0]?.date || "";
    }
    async function load(want = {}) {
      const mine = ++seq;
      loading = true; failed = ""; paint();
      try {
        const got = await client.request("diary.list", query ? { query } : want.month || month ? { month: want.month || month } : {});
        if (mine !== seq) return;
        if (want.month) month = want.month;
        take(got);
      } catch (err) { if (mine === seq) failed = err?.message || "票夹没能打开"; }
      finally { if (mine === seq) { loading = false; paint(); } }
    }
    /** 首页那一条只要最近的一张。 */
    async function peek() {
      if (!able()) { latest = null; return; }
      try { const got = await client.request("diary.list", { limit: 1 }), it = (got?.items || []).find(sane); latest = it || null; redraw(); } catch (_) { /* 首页少一条，不打扰 */ }
    }
    const pictures = new Map(), queue = [];
    let pumping = false;
    /** 海报一张张要，要到一张换一张。没有的就用按片名画的那张。 */
    function picture(id) {
      if (pictures.has(id)) return pictures.get(id);
      const it = items.find(x => x.id === id) || (full?.id === id ? full : null);
      pictures.set(id, null);
      if (it?.poster) { queue.push(id); pump(); }
      return null;
    }
    async function pump() {
      if (pumping) return;
      pumping = true;
      while (queue.length && !el.hidden) {
        const id = queue.shift();
        try {
          const got = await client.request("diary.poster", { id });
          if (got?.id !== id || !/^data:image\/(?:jpeg|png|webp);base64,[\w+/=]{16,65536}$/.test(got.image || "")) continue;
          const img = new Image(); img.src = got.image; await img.decode();
          if (pictures.size > 160) pictures.clear();
          pictures.set(id, img);
          for (const c of el.querySelectorAll(`canvas[data-art="${CSS.escape(id)}"]`)) artOn(c);
        } catch (_) { /* 这张就用画的 */ }
      }
      pumping = false;
    }

    // ---------------------------------------------------------------- 画
    function artOn(c) {
      const it = items.find(x => x.id === c.dataset.art) || (full?.id === c.dataset.art ? full : null); if (!it) return;
      const img = picture(it.id), d = Math.min(global.devicePixelRatio || 1, 2), w = c.clientWidth || 90, h = c.clientHeight || 90, key = [w, h, d, img ? 1 : 0, it.title].join();
      if (c.dataset.drawn === key) return;
      c.dataset.drawn = key; c.width = Math.round(w * d); c.height = Math.round(h * d);
      const g = c.getContext("2d"), src = img || art(it.title), sw = img ? img.naturalWidth : 240, sh = img ? img.naturalHeight : 340, z = Math.max(c.width / sw, c.height / sh);
      g.imageSmoothingQuality = "high";
      // 画的那张好看的在下半截，照片取中间
      g.drawImage(src, (sw - c.width / z) / 2, (sh - c.height / z) * (img ? .4 : .82), c.width / z, c.height / z, 0, 0, c.width, c.height);
    }
    function figureOn(c) {
      const who = (st.room.active && st.room.members || []).find(m => m.name === c.dataset.who) || { name: c.dataset.who }, s = figure?.(who) || sheet(who), d = Math.min(global.devicePixelRatio || 1, 2), high = +c.dataset.high, k = fit(s, high, d), w = Math.ceil(s.w * k), h = Math.ceil(bounds(s).h * k + 4);
      if (c.width !== Math.round(w * d) || c.height !== Math.round(h * d)) { c.width = Math.round(w * d); c.height = Math.round(h * d); c.style.width = w + "px"; c.style.height = h + "px"; }
      const g = c.getContext("2d"); g.setTransform(d, 0, 0, d, 0, 0); g.clearRect(0, 0, w, h);
      doll(g, s, c.dataset.pose, quiet.matches ? 1 : [0, 1, 2, 1][(step + c.dataset.who.length) % 4], w / 2, h - 2, k);
    }
    const dress = () => { for (const c of el.querySelectorAll("canvas[data-who]")) figureOn(c); for (const c of el.querySelectorAll("canvas[data-art]")) artOn(c); };
    const btn = (op, text, cls = "", rest = "") => `<button type="button" class="${cls}" data-act="diary-${op}"${rest}>${text}</button>`;
    const person = (name, pose, high) => `<canvas data-who="${esc(name)}" data-pose="${pose}" data-high="${high}" aria-hidden="true"></canvas>`;
    const film = title => { const { name, ep, part } = split(title); return { name, ep: ep ? part ? "P" + ep : "第 " + ep + " 话" : "" }; };
    const crowd = list => { const all = (Array.isArray(list) ? list : []).filter(n => typeof n === "string" && n).map(n => n.slice(0, 32)); return all.length > 3 ? all.slice(0, 2).join("、") + " 等 " + all.length + " 人" : all.join("、"); };
    const count = (it, k) => { const n = it.marks?.[k]; return n > 0 ? Math.round(n) : 0; };
    const badges = it => [["resonance", "beat", "同频"], ["said", "pen", "短评"], ["relay", "link", "接龙"], ["stops", "metro", "专线"], ["high", "flag", "高能"]].filter(([k]) => count(it, k)).slice(0, 4).map(([k, pic, name]) => `<i class="is-${k}" title="${name}">${icon(pic, 12)}${count(it, k)}</i>`).join("");
    const dateOf = it => { const t = day(it.date); return `${t.m} 月 ${t.d} 日 周${WEEK[t.w]}`; };
    const hour = it => { if (!(it.ended_at > 0)) return ""; const t = new Date(it.ended_at * 1000); return two(t.getHours()) + ":" + two(t.getMinutes()); };

    /** 一张票。撕口的齿和虚线是样式画的，歪多少照编号定，每次打开都一样。 */
    function ticket(it, plain) {
      const { name, ep } = film(it.title), ink = inkOf(it.title), tilt = ((it.id.charCodeAt(it.id.length - 1) || 0) % 5 - 2) * .34;
      return `<button type="button" class="dy-ticket" data-act="diary-open" data-id="${esc(it.id)}" style="--c:${ink[1]};--tilt:${tilt}deg"><span class="dy-paper"><canvas data-art="${esc(it.id)}" aria-hidden="true"></canvas>
        <span class="dy-face"><small>${plain ? hour(it) && hour(it) + " 散场" : dateOf(it)}</small><b>${esc(name)}</b>${ep ? `<em>${esc(ep)}</em>` : ""}<span class="dy-with">${(it.peers || []).slice(0, 3).map(n => person(String(n), "front", 26)).join("")}<span>${it.peers?.length ? "和" + esc(crowd(it.peers)) : ""}</span></span><span class="dy-marks"><i>${lasted(it.duration_s)}</i>${badges(it)}</span></span></span></button>`;
    }
    function calendar() {
      const [y, m] = month.split("-").map(Number), first = (new Date(y, m - 1, 1).getDay() + 6) % 7, days = new Date(y, m, 0).getDate(), now = new Date(), today = now.getFullYear() === y && now.getMonth() + 1 === m ? now.getDate() : 0;
      const nights = new Map(); for (const it of items) { if (!nights.has(it.date)) nights.set(it.date, []); nights.get(it.date).push(it); }
      let html = [...WEEK].map(w => `<span class="dy-week" aria-hidden="true">${w}</span>`).join("");
      for (let i = 1; i <= days; i++) {
        const date = `${month}-${two(i)}`, list = nights.get(date), at = i === 1 ? ` style="grid-column:${first + 1}"` : "";
        if (!list) { html += `<span class="dy-day${i === today ? " now" : ""}"${at}>${i}</span>`; continue; }
        const top = list[0], warm = list.reduce((n, it) => n + count(it, "resonance"), 0);
        html += `<button type="button" class="dy-day has${i === today ? " now" : ""}" data-act="diary-day" data-id="${date}"${at} aria-pressed="${date === picked}" aria-label="${i} 日，${esc(list.map(it => film(it.title).name).join("、"))}"><canvas data-art="${esc(top.id)}" aria-hidden="true"></canvas><b>${i}</b>${list.length > 1 ? `<i>${list.length} 部</i>` : ""}${warm ? `<u aria-hidden="true">${icon("beat", 11)}</u>` : ""}</button>`;
      }
      return `<div class="dy-cal" data-rows="${Math.ceil((first + days) / 7)}">${html}</div>`;
    }
    function night() {
      const list = items.filter(it => it.date === picked);
      if (!list.length) return `<div class="dy-night empty"><p>${loading ? "" : "这个月还没一起看过"}</p></div>`;
      const all = list.reduce((n, it) => n + (it.duration_s || 0), 0);
      return `<div class="dy-night"><h3>${dateOf(list[0])}<small>${list.length > 1 ? list.length + " 部 · " + lasted(all) : esc(list[0].room || "")}</small></h3>${list.map(it => ticket(it, true)).join("")}</div>`;
    }
    const empty = (title, hint, act = "") => `<div class="dy-none">${person("团子", "front", 84)}<b>${title}</b><p>${hint}</p>${act}</div>`;

    // 点开的那一张
    function inside() {
      const it = full || items.find(x => x.id === opened), { name, ep } = film(it.title), t = day(it.date), ink = inkOf(it.title), peers = (it.peers || []).map(String), pal = [...peers.map(name => ({ name }))];
      const cards = (it.afterglow || []).filter(c => typeof c?.text === "string").slice(0, 24), relay = (it.relay || []).filter(r => typeof r?.title === "string").slice(0, 40), rode = (it.metro?.rode || []).filter(x => typeof x === "string"), missed = (it.metro?.missed || []).filter(x => typeof x === "string");
      const marks = (it.moments || []).filter(m => m?.pos >= 0).slice(0, 60), long = it.film_s > 0 ? it.film_s : Math.max(...marks.map(m => m.pos), 1) * 1.04;
      const said = m => m.kind === "resonance" ? "和" + crowd((m.peers || []).filter(n => peers.includes(n))).replace(/^$/, "朋友") + "同频" : m.note ? "高能：" + String(m.note).slice(0, 80) : "高能";
      const section = (title, html, cls = "") => html ? `<section class="${cls}"><h4>${title}</h4>${html}</section>` : "";
      return `<article class="dy-full" style="--c:${ink[1]};--deep:${ink[0]}">
        <div class="dy-big"><div class="dy-main"><canvas data-art="${esc(it.id)}" aria-hidden="true"></canvas><div class="dy-face"><small>${esc([hour(it) && hour(it) + " 散场", it.room].filter(Boolean).join(" · "))}</small><h3>${esc(name)}</h3>${ep ? `<em>${esc(ep)}</em>` : ""}<div class="dy-with">${peers.slice(0, 5).map((n, i) => person(n, i % 2 ? "left" : "front", 52)).join("")}<span>和${esc(crowd(peers) || "朋友")}<small>一起看了 ${lasted(it.duration_s)}</small></span></div></div></div>
          <div class="dy-stub"><small>${t.y} 年 ${t.m} 月</small><b>${t.d}</b><small>周${WEEK[t.w]} · ${peers.length > 1 ? peers.length + 1 + " 人场" : "双人场"}</small>${count(it, "resonance") ? `<u>${icon("beat", 14)}同频 ×${count(it, "resonance")}</u>` : ""}</div></div>
        ${full ? "" : '<p class="dy-wait" role="status">正在翻这一晚…</p>'}
        ${section("那晚的几个瞬间", marks.length ? `<div class="dy-line">${marks.map(m => `<i class="is-${m.kind === "resonance" ? "resonance" : "high"}" style="left:${(clamp(m.pos / long) * 100).toFixed(2)}%" title="${clock(m.pos)} ${esc(said(m))}"></i>`).join("")}</div><ul class="dy-when">${marks.slice(0, 8).map(m => `<li class="is-${m.kind === "resonance" ? "resonance" : "high"}"><b>${clock(m.pos)}</b>${esc(said(m))}</li>`).join("")}${marks.length > 8 ? `<li>还有 ${marks.length - 8} 个</li>` : ""}</ul>` : "")}
        ${section("散场时说的", cards.length ? `<div class="dy-said">${cards.map(c => `<blockquote data-mood="${Object.hasOwn(MOODS, c.mood) ? c.mood : "calm"}"><p>${esc(c.text.slice(0, 80))}</p><footer>${person(String(c.by || ""), FACE[c.mood] || "front", 40)}<span><b>${esc(String(c.by || "").slice(0, 32))}</b>${MOODS[c.mood] || ""}</span></footer></blockquote>`).join("")}</div>` : "")}
        ${section("接龙", relay.length ? `<ol class="dy-relay">${relay.map(r => `<li style="--c:${tone(pal, String(r.by || ""))}"><b>${esc(film(r.title).name)}</b><small>${esc(String(r.by || "").slice(0, 32))}接的</small></li>`).join("")}</ol>` : "")}
        ${section("今晚专线", rode.length ? `<ol class="dy-ride">${rode.map(x => `<li><b>${esc(film(x).name)}</b></li>`).join("")}${missed.slice(0, 6).map(x => `<li class="missed"><b>${esc(film(x).name)}</b><small>没坐到</small></li>`).join("")}</ol>` : "")}
        <div class="dy-ops">${btn("copy", icon("copy", 15) + "复制成纪念", "big", ' title="里面没有昵称、房间名和网址"')}${btn("tear", sure ? "确定撕掉？" : "撕掉这张", sure ? "sure" : "")}</div></article>`;
    }

    function bar() {
      if (opened) return btn("back", icon("back", 16) + "回到票夹", "dy-back");
      if (query) return `<b class="dy-found">${loading ? "正在找" : `找到 ${items.length}${more ? "+" : ""} 张`}</b>`;
      const at = months.findIndex(m => m.month === month), prev = months.filter(m => m.month < month).at(-1), next = months.find(m => m.month > month) || (month < thisMonth() ? { month: thisMonth(), nights: 0 } : null), [y, m] = (month || thisMonth()).split("-").map(Number);
      const go = (to, pic, word) => btn("month", icon(pic, 16), "ico", to ? ` data-id="${to.month}" title="${+to.month.slice(5)} 月${to.nights ? "，" + to.nights + " 晚" : ""}" aria-label="${word}"` : ` disabled aria-label="${word}"`);
      const s = stats || {}, figures = [[s.nights || (at >= 0 ? months[at].nights : 0), "晚"], [s.films, "部"], [s.seconds > 0 ? Math.max(1, Math.round(s.seconds / 3600)) : 0, "小时"], [s.resonance, "次同频"]].filter(([n]) => n > 0);
      return `<span class="dy-month">${go(prev, "back", "上一个月")}<b>${y === new Date().getFullYear() ? "" : y + " 年 "}${m} 月</b>${go(next, "right", "下一个月")}</span><span class="dy-stats">${figures.map(([n, word]) => `<span><b>${n}</b>${word}</span>`).join("")}</span>`;
    }
    function body() {
      if (failed) return empty("没能打开", esc(failed), btn("again", "再试一次", "big"));
      if (opened && (full || items.some(it => it.id === opened))) return inside();
      if (query) return items.length ? `<div class="dy-wall">${items.map(it => ticket(it)).join("")}</div>` : loading ? "" : empty("没找到", "试试片名里的一两个字，或者朋友的名字");
      if (!months.length && !items.length) return loading ? "" : empty("还没有票", enabled ? "在房间里和朋友看完一部，这里就会多一张。" : "自动收票关着。打开以后，和朋友看完一部就会多一张。");
      if (view === "wall") return items.length ? `<div class="dy-wall">${items.map(it => ticket(it)).join("")}</div>${more ? '<p class="dy-more">这个月太多了，剩下的可以搜片名找</p>' : ""}` : empty("这个月还没一起看过", "翻到别的月份看看");
      return `<div class="dy-split">${calendar()}${night()}</div>`;
    }
    let shown = "";
    function paint() {
      if (el.hidden) return;
      put($(".dy-views"), (opened ? "" : [["month", "calendar", "月历"], ["wall", "ticket", "票根"]].map(([id, pic, name]) => btn("view", icon(pic, 16), "ico", ` data-id="${id}" aria-pressed="${view === id && !query}" title="${name}" aria-label="${name}"`)).join("")) + btn("close", icon("close", 17), "ico", ' title="收起来 (Esc)" aria-label="收起来"'));
      put($(".dy-bar"), bar());
      const box = $(".dy-body"), what = [opened, query ? "find" : view, month].join("/"), top = box.scrollTop;
      put(box, body());
      box.classList.toggle("wait", loading && !opened);
      if (what !== shown) { shown = what; box.scrollTop = 0; } else box.scrollTop = top;
      put($(".dy-foot"), opened ? "" : `<button type="button" class="dy-keep" data-act="diary-keep" role="switch" aria-checked="${enabled}"><span class="yqk-toggle ${enabled ? "yes" : ""}"><i></i></span>看完自动收进来</button>`);
      dress();
    }

    // ---------------------------------------------------------------- 开、关、按
    function open(id) {
      clear?.();
      cut(area());                                           // 先定宽窄再露出来，搜索框才不会当着面缩一下
      el.hidden = false; opened = ""; full = null; sure = false; failed = ""; query = find.value = "";
      place(); paint(); laid();
      load().then(() => { if (id) show(id); });
      clearInterval(beat);
      if (!quiet.matches) beat = setInterval(() => { step++; for (const c of el.querySelectorAll("canvas[data-who]")) figureOn(c); }, 190);
    }
    function close() {
      if (el.hidden) return;
      fade?.(el);
      el.hidden = true; seq++; clearInterval(beat); clearTimeout(typing); beat = 0; opened = ""; full = null; queue.length = 0;
      laid(); redraw();
    }
    const cut = r => { el.classList.toggle("slim", r.width < 620); el.classList.toggle("short", r.height < 460); };
    function place() {
      if (el.hidden) return;
      if (taken()) return close();
      const r = area(), at = [r.left, r.top, r.width, r.height].map(Math.round).join();
      if (el.dataset.at === at) return;
      el.dataset.at = at;
      cut(r);
      const [left, top, width, height] = at.split(",");
      el.style.cssText = `left:${left}px;top:${top}px;width:${width}px;height:${height}px`;
      laid();
      dress();
    }
    async function show(id) {
      opened = id; full = null; sure = false; paint();
      try { const got = await client.request("diary.get", { id }); if (opened !== id) return; if (!sane(got)) throw new Error("这张票打不开了"); full = got; paint(); }
      catch (err) { if (opened !== id) return; opened = ""; notify("warn", err?.message || "这张票打不开了"); load(); }
    }
    async function press(op, id) {
      if (op !== "tear" && sure) { sure = false; if (op !== "back" && op !== "close") paint(); }
      if (op === "show") return open(id);
      if (op === "close") return close();
      if (op === "back") { opened = ""; full = null; return paint(); }
      if (op === "again") return load();
      if (op === "view") { view = id; try { localStorage.setItem(KEY, id); } catch (_) { /* 只是记住习惯 */ } if (query) { query = find.value = ""; return load(); } return paint(); }
      if (op === "month" && whole(id)) { month = id; picked = ""; items = []; stats = null; return load({ month: id }); }
      if (op === "day") { if (id === picked) { const list = items.filter(it => it.date === id); if (list.length === 1) return show(list[0].id); } picked = id; return paint(); }
      if (op === "open") return show(id);
      if (op === "copy") {
        try { const got = await client.request("diary.export", { id: opened }); await client.request("window.copy_text", { text: String(got?.markdown || "") }); notify("ok", "复制好了，里面没有昵称和房间名"); }
        catch (err) { notify("warn", err?.message || "没能复制"); }
        return;
      }
      if (op === "tear") {
        if (!sure) { sure = true; return paint(); }
        const gone = opened, big = el.querySelector(".dy-big");
        sure = false;
        try { await client.request("diary.delete", { id: gone }); } catch (err) { paint(); return notify("warn", err?.message || "没能撕掉"); }
        if (big && !quiet.matches) { big.classList.add("torn"); await new Promise(done => setTimeout(done, 460)); }
        if (opened === gone) { opened = ""; full = null; }
        items = items.filter(it => it.id !== gone);
        load(); peek();
        return;
      }
      if (op === "keep") {
        const was = enabled; enabled = !was; paint();
        try { const got = await client.request("diary.prefs", { enabled: !was }); enabled = got?.enabled !== false; }
        catch (err) { enabled = was; notify("warn", err?.message || "没能改过来"); }
        paint();
      }
    }
    find.addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(() => { const next = find.value.trim(); if (next === query) return; query = next; opened = ""; full = null; load(); }, 260); });
    el.addEventListener("keydown", e => {
      if (e.key === "Escape") {
        e.stopPropagation(); e.preventDefault();
        if (e.target === find && find.value) { clearTimeout(typing); query = find.value = ""; load(); } else if (opened) press("back"); else close();
      } else if (!opened && !query && e.target !== find && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
        const b = el.querySelector(`[data-act="diary-month"]:${e.key === "ArrowLeft" ? "first" : "last"}-of-type:not(:disabled)`);
        e.stopPropagation(); if (b) { e.preventDefault(); press("month", b.dataset.id); }
      } else e.stopPropagation();                            // 在这儿打字、按键都不去动片子
    });
    const size = new ResizeObserver(() => place());
    size.observe(shell);

    return { open, close, place, press, peek, get visible() { return !el.hidden; },
      /** Esc 一层层退：先从一张票退回票夹，再收起来。 */
      back() { if (opened) press("back"); else close(); },
      /** 首页上的一条。没有票的时候不出来。 */
      strip() {
        if (!able() || !latest) return "";
        const t = day(latest.date), now = new Date(), ago = Math.round((new Date(now.getFullYear(), now.getMonth(), now.getDate()) - new Date(t.y, t.m - 1, t.d)) / 864e5);
        const when = ago < 1 ? "今天" : ago === 1 ? "昨晚" : ago < 7 ? ago + " 天前" : `${t.m} 月 ${t.d} 日`;
        return `<button type="button" class="mt-strip dy-strip" data-act="diary-show" title="和朋友一起看过的每一晚，只存在这台电脑">${icon("ticket", 16)}<b>票夹</b><small>${when}${latest.peers?.length ? "和" + esc(crowd(latest.peers)) : ""}看了《${esc(film(latest.title).name)}》</small></button>`;
      },
      get latest() { return latest; },
      heard(type) { if (type !== "diary.updated") return; peek(); if (!el.hidden && !opened) load(); },
      destroy() { clearInterval(beat); clearTimeout(typing); size.disconnect(); el.remove(); } };
  }
  global.YqkDiary = { create };
})(window);
