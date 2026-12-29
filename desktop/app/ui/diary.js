/* 票夹：和朋友一起看过的每一晚。一部片子一张票，月历上看哪天看了什么，票根墙上一张张翻，点开是那晚大家说过的话。
 *
 * 内容都在这台电脑上，由播放端收（diary.*），不进房间。列表里只有票面，短评、接龙、专线这些点开一张才去要。
 * 从哪个窗口点开就在哪个窗口看，不去盖正在放的片子。片名、昵称、短评都来自外面，只当文字放。
 */
(function (global) {
  "use strict";
  const { tone, canvas, art, inkOf, fit, bounds, doll, sheet, split, put, clamp } = global.YqkKit;
  const WEEK = "一二三四五六日", MOODS = { love: "喜欢", laugh: "笑了", moved: "感动", wow: "惊喜", think: "回味", calm: "平静" };
  const FACE = { love: "heart", laugh: "laugh", moved: "cry", wow: "shock", think: "front", calm: "clap" }, KEY = "yqk.diary.view";
  const two = n => String(n).padStart(2, "0");
  /** "2026-12-28" 拆成数。写坏了的当没有。 */
  const day = text => { const m = /^(\d{4})-(\d\d)-(\d\d)$/.exec(text || ""); return m ? { y: +m[1], m: +m[2], d: +m[3], w: (new Date(+m[1], m[2] - 1, +m[3]).getDay() + 6) % 7 } : null; };
  const lasted = sec => { const m = Math.round((sec || 0) / 60); return m < 1 ? "不到 1 分钟" : m < 60 ? m + " 分钟" : Math.floor(m / 60) + " 小时" + (m % 60 ? " " + m % 60 + " 分" : ""); };
  const clock = sec => { const s = Math.max(0, Math.floor(sec || 0)), h = Math.floor(s / 3600); return (h ? h + ":" + two(Math.floor(s / 60) % 60) : two(Math.floor(s / 60))) + ":" + two(s % 60); };

  /** able() 说播放端会不会收票；area() 是能盖住的那块；taken() 说别的大画面开着；redraw() 让首页的入口重画。 */
  function create({ st, client, icon, esc, notify, shell, area, laid, figure, fade, clear, taken, able, redraw, revisit }) {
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
    let period = "", recap = null, choice = null, detailSeq = 0, dirty = false;
    const moments = it => (it?.moments || []).filter(m => Number.isFinite(m?.pos) && m.pos >= 0 && ["high", "resonance"].includes(m.kind)).slice(0, 60);
    const canRevisit = () => !!revisit && st.player?.capabilities?.diary_revisit === true;
    const recapAble = () => st.player?.capabilities?.diary_recap === true;
    try { if (localStorage.getItem(KEY) === "wall") view = "wall"; } catch (_) { /* 只是记住习惯 */ }

    // ---------------------------------------------------------------- 取
    const whole = m => /^\d{4}-\d\d$/.test(m || "") ? m : null;
    // 月历跨到次日 05:00 才换晚。历史票直接沿用播放端保存的日期。
    const tonight = () => { const d = new Date(); if (d.getHours() < 5) d.setDate(d.getDate() - 1); return d; };
    const thisMonth = () => { const d = tonight(); return d.getFullYear() + "-" + two(d.getMonth() + 1); };
    const sane = it => it && typeof it.id === "string" && day(it.date) && typeof it.title === "string";
    const rows = got => (Array.isArray(got?.items) ? got.items : []).filter(sane);
    function take(got, list = rows(got)) {
      enabled = got?.enabled !== false;
      months = (Array.isArray(got?.months) ? got.months : []).filter(m => whole(m?.month)).sort((a, b) => a.month < b.month ? -1 : 1);
      items = [...new Map(list.map(it => [it.id, it])).values()].sort((a, b) => (b.ended_at || 0) - (a.ended_at || 0) || (a.date < b.date ? 1 : -1));
      more = Boolean(got?.has_more);
      stats = got?.stats || null;
      if (!query) month = whole(got?.month) || month || thisMonth();
      if (!items.some(it => it.date === picked)) picked = items[0]?.date || "";
    }
    async function load(want = {}) {
      const mine = ++seq;
      loading = true; failed = ""; paint();
      try {
        const what = query ? { query } : want.month || month ? { month: want.month || month } : {};
        let got = await client.request("diary.list", what), list = rows(got), seen = got?.items?.length || 0;
        if (mine !== seq) return;
        if (want.month) month = want.month;
        take(got);
        // 一条消息装不下的分几次要。先摆出来的不等，后到的补上
        while (got?.has_more && seen && seen < 500) {
          paint();
          got = await client.request("diary.list", { ...what, offset: seen });
          if (mine !== seq) return;
          if (!got?.items?.length) break;
          seen += got.items.length;
          take(got, list = list.concat(rows(got)));
        }
      } catch (err) { if (mine === seq) failed = err?.message || "票夹没能打开"; }
      finally { if (mine === seq) { loading = false; paint(); } }
    }
    // 用所选月份所在的年份；整年统计交给播放端，不用分页的票面猜。
    async function review(unit) {
      if (!recapAble() || !month || opened || query || el.hidden || !["month", "year"].includes(unit)) return;
      const mine = ++seq, value = unit === "year" ? month.slice(0, 4) : month;
      clearTimeout(typing);
      period = unit; recap = null; loading = true; failed = ""; paint();
      try {
        const got = await client.request("diary.recap", { period, value });
        if (mine !== seq) return;
        if (got?.period !== unit || got.value !== value || !Number.isInteger(got.stats?.sessions)) throw new Error("回顾还没准备好");
        recap = got;
      } catch (err) { if (mine === seq) failed = err?.message || "没能读取回顾"; }
      finally { if (mine === seq) { loading = false; paint(); } }
    }
    /** 首页那一条只要最近的一张。 */
    async function peek() {
      if (!able()) { latest = null; return; }
      try { const got = await client.request("diary.list", { limit: 1 }), it = (got?.items || []).find(sane); latest = it || null; redraw(); } catch (_) { /* 首页少一条，不打扰 */ }
    }
    const pictures = new Map(), waiting = new Set(), queue = [];
    let pumping = false, generation = 0;
    const rowFor = id => full?.id === id ? full : items.find(x => x.id === id);
    // Only request an archived photo near the viewport. Never keep a negative
    // cache entry while the bridge may still be extracting the first frame.
    const nearby = new IntersectionObserver(entries => {
      for (const { target: c, isIntersecting } of entries) {
        if (!isIntersecting || el.hidden || !el.contains(c)) continue;
        const id = c.dataset.art;
        nearby.unobserve(c);
        if (pictures.has(id)) { artOn(c); continue; }
        if (waiting.has(id) || !rowFor(id)?.poster) continue;
        waiting.add(id); queue.push(id);
      }
      pump();
    }, { root: $(".dy-body"), rootMargin: "140px" });
    const decoding = new Map();
    function loadStill(id) {
      if (pictures.has(id)) return Promise.resolve(pictures.get(id));
      if (!decoding.has(id)) {
        const request = client.request("diary.poster", { id }).then(async got => {
          if (got?.id !== id || typeof got.image !== "string" || got.image.length > 43715 ||
              !/^data:image\/jpeg;base64,\/9j\/[A-Za-z0-9+/]+={0,2}$/.test(got.image)) return null;
          const img = new Image(); img.src = got.image; await img.decode();
          return img;
        }).catch(() => null).finally(() => decoding.delete(id));
        decoding.set(id, request);
      }
      return decoding.get(id);
    }
    async function pump() {
      if (pumping) return;
      pumping = true;
      while (queue.length && !el.hidden) {
        const id = queue.shift(), stamp = generation;
        try {
          const img = await loadStill(id);
          if (!img || stamp !== generation || !waiting.has(id) || !rowFor(id)?.poster || el.hidden) continue;
          if (pictures.size >= 96) pictures.delete(pictures.keys().next().value);
          pictures.set(id, img);
          for (const c of el.querySelectorAll(`canvas[data-art="${CSS.escape(id)}"]`)) artOn(c);
        } catch (_) { /* 文字票面照常可用 */ }
        finally { if (stamp === generation) waiting.delete(id); }
      }
      pumping = false;
    }

    /** 有剧照的票，票根跟着剧照走：挑画面里最成片的那种颜色，深浅由样式定，白字总看得清。灰片子就是灰的。 */
    const hues = new WeakMap();
    function hueOf(img) {
      if (hues.has(img)) return hues.get(img);
      const g = canvas(24, 16).getContext("2d", { willReadFrequently: true }), bins = Array.from({ length: 12 }, () => [0, 0, 0]);
      g.drawImage(img, 0, 0, 24, 16);
      const d = g.getImageData(0, 0, 24, 16).data;
      for (let i = 0; i < d.length; i += 4) {
        const [r, v, b] = [d[i], d[i + 1], d[i + 2]].map(n => (n /= 255) <= .04045 ? n / 12.92 : ((n + .055) / 1.055) ** 2.4);
        const l = Math.cbrt(.4122 * r + .5363 * v + .0515 * b), m = Math.cbrt(.2119 * r + .6807 * v + .1074 * b), s = Math.cbrt(.0883 * r + .2817 * v + .63 * b);
        const x = 1.978 * l - 2.4286 * m + .4506 * s, y = .0259 * l + .7828 * m - .8087 * s, c = Math.hypot(x, y);
        const bin = bins[Math.floor((Math.atan2(y, x) / Math.PI + 1) * 6) % 12];
        bin[0] += c; bin[1] += x * c; bin[2] += y * c;
      }
      const [sum, x, y] = bins.reduce((a, b) => b[0] > a[0] ? b : a), got = sum / 384 < .008 ? "0.012 260" : `${Math.min(.16, Math.max(.07, Math.hypot(x, y) / sum * 1.4)).toFixed(3)} ${((Math.atan2(y, x) * 180 / Math.PI + 360) % 360).toFixed(0)}`;
      hues.set(img, got);
      return got;
    }
    function artOn(c) {
      const it = rowFor(c.dataset.art); if (!it) return;
      const img = it.poster && pictures.get(it.id), d = Math.min(global.devicePixelRatio || 1, 2), w = c.clientWidth || 90, h = c.clientHeight || 90, key = [w, h, d, img ? 1 : 0, it.title].join();
      if (it.poster && !img && !waiting.has(it.id)) nearby.observe(c);
      const card = img && c.closest(".dy-full, .dy-ticket");
      if (card) { card.style.setProperty("--deep", `oklch(.52 ${hueOf(img)})`); card.style.setProperty("--c", `oklch(.6 ${hueOf(img)})`); }
      if (c.dataset.drawn === key) return;
      const blend = img && !quiet.matches && c.dataset.drawn && c.width === Math.round(w * d) && c.height === Math.round(h * d);
      c.dataset.drawn = key;
      if (!blend) { c.width = Math.round(w * d); c.height = Math.round(h * d); }
      const g = c.getContext("2d"), src = img || art(it.title), sw = img ? img.naturalWidth : 240, sh = img ? img.naturalHeight : 340, z = Math.max(c.width / sw, c.height / sh);
      g.imageSmoothingQuality = "high";
      const draw = () => g.drawImage(src, (sw - c.width / z) / 2, (sh - c.height / z) * (img ? .4 : .82), c.width / z, c.height / z, 0, 0, c.width, c.height);
      if (!blend) return draw();
      // Blend in place so there is no blank canvas between the type card and the still.
      const start = performance.now();
      function step(t) {
        if (!c.isConnected || c.dataset.drawn !== key || el.hidden) return;
        g.globalAlpha = Math.min(1, Math.max(0, (t - start) / 160));
        draw();
        if (g.globalAlpha < 1) requestAnimationFrame(step);
        g.globalAlpha = 1;
      }
      requestAnimationFrame(step);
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
    function hour(it) {
      if (!(it.ended_at > 0)) return "";
      const t = new Date(it.ended_at * 1000), night = day(it.date);
      if (!Number.isFinite(t.getTime()) || !night) return "";
      const next = new Date(night.y, night.m - 1, night.d + 1);
      const late = t.getHours() < 5 && t.toDateString() === next.toDateString();
      return (late ? "次日 " : "") + two(t.getHours()) + ":" + two(t.getMinutes());
    }

    /** 一张票。撕口的齿和虚线是样式画的，歪多少照编号定，每次打开都一样。 */
    function ticket(it, plain) {
      const { name, ep } = film(it.title), ink = inkOf(it.title), tilt = ((it.id.charCodeAt(it.id.length - 1) || 0) % 5 - 2) * .34;
      return `<button type="button" class="dy-ticket" data-act="diary-open" data-id="${esc(it.id)}" style="--c:${ink[1]};--tilt:${tilt}deg"><span class="dy-paper"><canvas data-art="${esc(it.id)}" aria-hidden="true"></canvas>
        <span class="dy-face"><small>${plain ? hour(it) && hour(it) + " 散场" : dateOf(it)}</small><b>${esc(name)}</b>${ep ? `<em>${esc(ep)}</em>` : ""}<span class="dy-with">${(it.peers || []).slice(0, 3).map(n => person(String(n), "front", 26)).join("")}<span>${it.peers?.length ? "和" + esc(crowd(it.peers)) : ""}</span></span><span class="dy-marks"><i>${lasted(it.duration_s)}</i>${badges(it)}</span></span></span></button>`;
    }
    function calendar() {
      const [y, m] = month.split("-").map(Number), first = (new Date(y, m - 1, 1).getDay() + 6) % 7, days = new Date(y, m, 0).getDate(), now = tonight(), today = now.getFullYear() === y && now.getMonth() + 1 === m ? now.getDate() : 0;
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
      const marks = moments(it), long = it.film_s > 0 ? it.film_s : Math.max(...marks.map(m => m.pos), 1) * 1.04;
      const said = m => m.kind === "resonance" ? "和" + crowd((m.peers || []).filter(n => peers.includes(n))).replace(/^$/, "朋友") + "同频" : m.note ? "高能：" + String(m.note).slice(0, 80) : "高能";
      const section = (title, html, cls = "") => html ? `<section class="${cls}"><h4>${title}</h4>${html}</section>` : "";
      return `<article class="dy-full" style="--c:${ink[1]};--deep:${ink[0]}">
        <div class="dy-big"><div class="dy-main"><canvas data-art="${esc(it.id)}" aria-hidden="true"></canvas><div class="dy-face"><small>${esc([hour(it) && hour(it) + " 散场", it.room].filter(Boolean).join(" · "))}</small><h3>${esc(name)}</h3>${ep ? `<em>${esc(ep)}</em>` : ""}<div class="dy-with">${peers.slice(0, 5).map((n, i) => person(n, i % 2 ? "left" : "front", 52)).join("")}<span>${peers.length ? "和" + esc(crowd(peers)) : "自己看的"}<small>${peers.length ? "一起" : ""}看了 ${lasted(it.duration_s)}</small></span></div></div></div>
          <div class="dy-stub"><small>${t.y} 年 ${t.m} 月</small><b>${t.d}</b><small>周${WEEK[t.w]} · ${["单人场", "双人场"][peers.length] || peers.length + 1 + " 人场"}</small>${count(it, "resonance") ? `<u>${icon("beat", 14)}同频 ×${count(it, "resonance")}</u>` : ""}</div></div>
        ${full ? "" : '<p class="dy-wait" role="status">正在翻这一晚…</p>'}
        ${section("那晚的几个瞬间", marks.length ? `<div class="dy-line">${marks.map((m, i) =>
          `<i class="is-${m.kind}" style="left:${(clamp(m.pos / long) * 100).toFixed(2)}%" title="${clock(m.pos)} ${esc(said(m))}">${canRevisit() ? btn("moment", "", "", ` data-id="${i}" tabindex="-1" aria-label="重温 ${clock(m.pos)}"`) : ""}</i>`).join("")}</div>
          <ul class="dy-when">${marks.map((m, i) => {
            const label = `<b>${clock(m.pos)}</b>${esc(said(m))}`;
            return `<li class="is-${m.kind}">${canRevisit() ? btn("moment", label, "", ` data-id="${i}" data-kind="${m.kind}" title="在这台电脑重温"`) : label}</li>`;
          }).join("")}</ul><div class="dy-rewind dy-ops" aria-live="polite"></div>` : "")}
        ${section("散场时说的", cards.length ? `<div class="dy-said">${cards.map(c => `<blockquote data-mood="${Object.hasOwn(MOODS, c.mood) ? c.mood : "calm"}"><p>${esc(c.text.slice(0, 80))}</p><footer>${person(String(c.by || ""), FACE[c.mood] || "front", 40)}<span><b>${esc(String(c.by || "").slice(0, 32))}</b>${MOODS[c.mood] || ""}</span></footer></blockquote>`).join("")}</div>` : "")}
        ${section("接龙", relay.length ? `<ol class="dy-relay">${relay.map(r => `<li style="--c:${tone(pal, String(r.by || ""))}"><b>${esc(film(r.title).name)}</b><small>${esc(String(r.by || "").slice(0, 32))}接的</small></li>`).join("")}</ol>` : "")}
        ${section("今晚专线", rode.length ? `<ol class="dy-ride">${rode.map(x => `<li><b>${esc(film(x).name)}</b></li>`).join("")}${missed.slice(0, 6).map(x => `<li class="missed"><b>${esc(film(x).name)}</b><small>没坐到</small></li>`).join("")}</ol>` : "")}
        <div class="dy-ops dy-exports">
          ${btn("copy", icon("copy", 15) + "复制成纪念", "big", ' title="复制文字，不含昵称、房间名和网址"')}
          ${btn("save-png", icon("download", 15) + "存成票图", "dy-image", full ? "" : " disabled")}
          ${btn("copy-png", icon("ticket", 15) + "复制票图", "dy-image", full ? "" : " disabled")}
          ${btn("tear", sure ? "确定撕掉？" : "撕掉这张", sure ? "sure" : "")}
          <small>票图含片名和可用的剧照，不含昵称、短评和备注。</small>
        </div></article>`;
    }

    function recapCard() {
      if (!recap) return '<p role="status" class="dy-wait">正在整理票根…</p>';
      const { stats: s, top, labels, value, markdown } = recap;
      if (!s.sessions) return empty(period === "year" ? "这一年还没有票" : "这个月还没有票", "回到票夹，翻到别的月份看看");
      const [y, m] = value.split("-"), n = v => Number.isFinite(v) && v > 0 ? Math.round(v) : 0;
      const when = y + " 年" + (m ? " " + Number(m) + " 月" : "");
      const tags = (Array.isArray(labels) ? labels : []).slice(0, 2).map(t => `<span>${esc(String(t))}</span>`).join("");
      const shared = !s.shared_sessions ? "这些场次都是自己看的" : s.shared_sessions === s.sessions
        ? `这 ${s.sessions} 场都有朋友一起看` : `和朋友看了 ${n(s.shared_sessions)} 场 · ${lasted(n(s.shared_seconds))}`;
      const peak = top?.title && n(top.resonance_count) ? `<div class="dy-peak">${icon("film", 19)}<span><small>同频最多</small><b>${esc(String(top.title))}</b></span><strong>${n(top.resonance_count)} 次</strong></div>` : "";
      return `<article class="dy-recap" aria-label="${when}观影回顾">
        <div class="dy-sky"><div>${when} · 观影回顾</div><h3>${lasted(n(s.seconds))}</h3><div>${shared}</div>
          <div class="dy-tags">${tags}</div>
          <svg class="dy-land" viewBox="0 0 480 200" aria-hidden="true">
            <path fill="#fff9e0" d="M250 45l1 5 5 1-5 1-1 5-1-5-5-1 5-1zM291 22l1 3 3 1-3 1-1 3-1-3-3-1 3-1zM429 40l1 3 3 1-3 1-1 3-1-3-3-1 3-1z"/>
            <circle cx="312" cy="64" r="1.5" fill="#fff9e0"/><circle cx="403" cy="17" r="1" fill="#fff9e0"/>
            <circle cx="374" cy="87" r="48" fill="#fff4be"/>
            <path fill="currentColor" opacity=".4" d="M0 200Q110 181 148 147T244 122Q266 125 304 99T373 110Q428 145 480 86V200Z"/>
            <path fill="currentColor" d="M0 197Q120 186 206 163T352 151Q430 96 480 100V200H0Z"/>
            <path fill="currentColor" d="M378 150v-28l19-13 19 13v28zM426 125l10-31 10 31zM442 121l12-44 12 44z"/>
            <path fill="#ffde83" d="M386 125h7v8h-7zM400 125h7v8h-7z"/>
          </svg>
        </div>
        <div class="dy-counts">${[[s.nights, "晚"], [s.sessions, "场"], [s.resonance_count, "次同频"]].map(([v, unit]) => `<span><b>${n(v)}</b>${unit}</span>`).join("")}</div>
        ${peak}
        <div class="dy-ops">${btn("recap-copy", icon("copy", 15) + "复制回顾", "big", typeof markdown === "string" && markdown.trim() ? "" : " disabled")}<small>Markdown 格式 · 不含昵称和本机文件名</small></div>
      </article>`;
    }
    function bar() {
      if (period) return btn("back", icon("back", 16) + "回到票夹", "dy-back") +
        `<span class="dy-period">${[["month", "月度"], ["year", "年度"]].map(([id, word]) => btn("period", word, "", ` data-id="${id}" aria-pressed="${period === id}"`)).join("")}</span>`;
      if (opened) return btn("back", icon("back", 16) + "回到票夹", "dy-back");
      if (query) return `<b class="dy-found">${loading ? "正在找" : `找到 ${items.length}${more ? "+" : ""} 张`}</b>`;
      const at = months.findIndex(m => m.month === month), prev = months.filter(m => m.month < month).at(-1), next = months.find(m => m.month > month) || (month < thisMonth() ? { month: thisMonth(), nights: 0 } : null), [y, m] = (month || thisMonth()).split("-").map(Number);
      const go = (to, pic, word) => btn("month", icon(pic, 16), "ico", to ? ` data-id="${to.month}" title="${+to.month.slice(5)} 月${to.nights ? "，" + to.nights + " 晚" : ""}" aria-label="${word}"` : ` disabled aria-label="${word}"`);
      const s = stats || {}, figures = [[s.nights || (at >= 0 ? months[at].nights : 0), "晚"], [s.films, "部"], s.seconds >= 3600 ? [Math.round(s.seconds / 3600), "小时"] : [Math.ceil((s.seconds || 0) / 60), "分钟"], [s.resonance, "次同频"]].filter(([n]) => n > 0);
      return `<span class="dy-month">${go(prev, "back", "上一个月")}<b>${y === new Date().getFullYear() ? "" : y + " 年 "}${m} 月</b>${go(next, "right", "下一个月")}</span><span class="dy-stats">${figures.map(([n, word]) => `<span><b>${n}</b>${word}</span>`).join("")}</span>`;
    }
    function body() {
      if (failed) return empty("没能打开", esc(failed), btn("again", "再试一次", "big"));
      if (period) return recapCard();
      if (opened && (full || items.some(it => it.id === opened))) return inside();
      if (query) return items.length ? `<div class="dy-wall">${items.map(it => ticket(it)).join("")}</div>` : loading ? "" : empty("没找到", "试试片名里的一两个字，或者朋友的名字");
      if (!months.length && !items.length) return loading ? "" : empty("还没有票", enabled ? "看完会自动收票。凌晨 5 点前散场，记在前一晚。" : "自动收票关着。打开以后，看完一部就会多一张。");
      if (view === "wall") return items.length ? `<div class="dy-wall">${items.map(it => ticket(it)).join("")}</div>${more ? '<p class="dy-more">这个月太多了，剩下的可以搜片名找</p>' : ""}` : empty("这个月还没一起看过", "翻到别的月份看看");
      return `<div class="dy-split">${calendar()}${night()}</div>`;
    }
    let shown = "";
    function paint() {
      if (el.hidden) return;
      $(".dy-find").hidden = Boolean(period);
      put($(".dy-views"), (opened || period ? "" : [["month", "calendar", "月历"], ["wall", "ticket", "票根"]].map(([id, pic, name]) => btn("view", icon(pic, 16), "ico", ` data-id="${id}" aria-pressed="${view === id && !query}" title="${name}" aria-label="${name}"`)).join("")) + btn("close", icon("close", 17), "ico", ' title="收起来 (Esc)" aria-label="收起来"'));
      put($(".dy-bar"), bar());
      const box = $(".dy-body"), what = [opened, query ? "find" : view, month, period].join("/"), top = box.scrollTop;
      nearby.disconnect();
      put(box, body());
      box.classList.toggle("wait", loading && !opened);
      if (what !== shown) { shown = what; box.scrollTop = 0; } else box.scrollTop = top;
      const report = recapAble() && month && !query && !failed && months.length ? btn("recap", icon("film", 15) + "观影回顾", "dy-review", loading ? " disabled" : "") : "";
      put($(".dy-foot"), opened || period ? "" : `<button type="button" class="dy-keep" data-act="diary-keep" role="switch" aria-checked="${enabled}"><span class="yqk-toggle ${enabled ? "yes" : ""}"><i></i></span>看完自动收进来</button>${report}`);
      dress();
      drawChoice();
    }

    // ---------------------------------------------------------------- 开、关、按
    function open(id) {
      clear?.();
      cut(area());                                           // 先定宽窄再露出来，搜索框才不会当着面缩一下
      el.hidden = false; opened = period = ""; full = recap = null; sure = false; failed = ""; query = find.value = "";
      place(); paint(); laid();
      load().then(() => { if (id) show(id); });
      clearInterval(beat);
      if (!quiet.matches) beat = setInterval(() => { step++; for (const c of el.querySelectorAll("canvas[data-who]")) figureOn(c); }, 190);
    }
    function close() {
      if (el.hidden) return;
      fade?.(el);
      el.hidden = true; seq++; clearInterval(beat); clearTimeout(typing); beat = 0; opened = period = ""; full = recap = null; choice = null; detailSeq++;
      generation++; nearby.disconnect(); queue.length = 0; waiting.clear(); pictures.clear();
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
    async function show(id, refresh = false) {
      if (!refresh) { choice = null; opened = id; full = null; sure = false; paint(); }
      const mine = ++detailSeq;
      try {
        const got = await client.request("diary.get", { id });
        if (opened !== id || mine !== detailSeq) return;
        if (!sane(got) || got.id !== id) throw new Error("这张票打不开了");
        full = got; paint();
      } catch (err) {
        if (opened !== id || mine !== detailSeq) return;
        opened = ""; choice = full = null; notify("warn", err?.message || "这张票打不开了"); load();
      }
    }
    function drawChoice() {
      const out = $(".dy-rewind");
      if (!out) return;
      const prompt = choice && choice.id === opened, marks = prompt ? moments(full) : [];
      for (const b of el.querySelectorAll('[data-act="diary-moment"]')) { const m = marks[b.dataset.id]; b.parentElement.classList.toggle("on", !!m && m.pos === choice.pos && m.kind === choice.kind); }
      put(out, !prompt ? "" : choice.message ? `<small>${esc(choice.message)}</small>` :
        `<span>${st.room.active ? "只在自己这边播放" : "在本机找到原片"}</span>${btn("revisit", "从 " + clock(choice.pos) + " 重温", "big")}${btn("stay", "取消")}`);
    }
    async function pickMoment(index) {
      const m = moments(full)[index];
      if (!canRevisit() || !m || choice?.busy) return;
      const args = { id: opened, pos: m.pos, kind: m.kind };
      const picked = choice = { ...args, message: "正在本机找原片…" };
      drawChoice();
      try {
        const result = await client.request("diary.revisit", args);
        picked.message = result?.available === true ? "" : "我的片单和最近看过里找不到原片了";
      } catch (_) { picked.message = "暂时找不到原片，稍后再试试"; }
      if (choice !== picked || opened !== picked.id) return;
      drawChoice();
      $(".dy-rewind")?.scrollIntoView({ block: "nearest" });
    }
    let exporting = false;
    async function exportTicket(copy) {
      if (exporting || !full || full.id !== opened || el.hidden) return;
      const ticket = full, mine = detailSeq, current = () => mine === detailSeq && full === ticket && !el.hidden;
      exporting = true;
      const buttons = el.querySelectorAll(".dy-image");
      buttons.forEach(b => { b.disabled = true; });
      try {
        const still = ticket.poster ? await loadStill(ticket.id) : null;
        if (!current()) return;
        const png = await global.YqkTicket.render(ticket, still);
        if (!current()) return;
        const reply = await client.request(copy ? "window.copy_ticket" : "window.save_ticket", { png });
        if (!current() || reply?.cancelled) return;
        if (copy ? reply?.clipboard : reply?.saved) notify("ok", copy ? "票图已复制" : "票图已保存");
        else notify("warn", "票图导出失败，请重试");
      } catch (_) {
        if (current()) notify("warn", copy ? "没能复制票图，可以试试存成票图" : "没能存成票图，请换个文件夹再试");
      } finally {
        buttons.forEach(b => { b.disabled = false; });
        exporting = false;
      }
    }

    async function press(op, id) {
      if (op === "moment") { if (sure) { sure = false; paint(); } return pickMoment(id); }
      if (op === "revisit") {
        if (!choice || choice.id !== opened || choice.message || choice.busy || !canRevisit()) return;
        const picked = choice;
        picked.busy = true; picked.message = "正在打开原片…"; drawChoice();
        const ok = await revisit({ id: opened, pos: picked.pos, kind: picked.kind });
        if (choice === picked) { choice = null; if (ok) close(); else drawChoice(); }
        return;
      }
      if (choice) { choice = null; drawChoice(); }
      if (op === "stay") return;
      if (op !== "tear" && sure) { sure = false; if (op !== "back" && op !== "close") paint(); }
      if (op === "show") return open(id);
      if (op === "close") return close();
      if (op === "recap") return review("month");
      if (op === "period" && period && id !== period) return review(id);
      if (op === "again" && period) return review(period);
      if (op === "back" && period) { period = ""; recap = null; return load(); }
      if (op === "recap-copy" && recapAble() && typeof recap?.markdown === "string" && recap.markdown.trim()) {
        // 只复制播放端生成的脱敏内容，票面片名可能是本机文件名。
        try { await client.request("window.copy_text", { text: recap.markdown }); notify("ok", "已复制脱敏回顾"); }
        catch (err) { notify("warn", err?.message || "没能复制回顾"); }
        return;
      }
      if (op === "back") { opened = ""; full = null; if (dirty) { dirty = false; return load(); } return paint(); }
      if (op === "again") return load();
      if (op === "view") { view = id; try { localStorage.setItem(KEY, id); } catch (_) { /* 只是记住习惯 */ } if (query) { query = find.value = ""; return load(); } return paint(); }
      if (op === "month" && whole(id)) { month = id; picked = ""; items = []; stats = null; return load({ month: id }); }
      if (op === "day") { if (id === picked) { const list = items.filter(it => it.date === id); if (list.length === 1) return show(list[0].id); } picked = id; return paint(); }
      if (op === "open") return show(id);
      if (op === "save-png" || op === "copy-png") return exportTicket(op === "copy-png");
      if (op === "copy") {
        try { const got = await client.request("diary.export", { id: opened }); await client.request("window.copy_text", { text: String(got?.markdown || "") }); notify("ok", "复制好了，里面没有昵称和房间名"); }
        catch (err) { notify("warn", err?.message || "没能复制"); }
        return;
      }
      if (op === "tear") {
        if (!sure) { sure = true; return paint(); }
        const gone = opened, big = el.querySelector(".dy-big");
        detailSeq++;
        try { await client.request("diary.delete", { id: gone }); } catch (err) { sure = false; paint(); return notify("warn", err?.message || "没能撕掉"); }
        sure = false;
        if (big && !quiet.matches) { big.classList.add("torn"); await new Promise(done => setTimeout(done, 460)); }
        if (opened === gone) { opened = ""; full = null; }
        pictures.delete(gone); waiting.delete(gone);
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
        if (e.target === find && find.value) { clearTimeout(typing); query = find.value = ""; load(); } else if (opened || period) press("back"); else close();
      } else if (!opened && !query && e.target !== find && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
        const b = el.querySelector(`[data-act="diary-month"]:${e.key === "ArrowLeft" ? "first" : "last"}-of-type:not(:disabled)`);
        e.stopPropagation(); if (b) { e.preventDefault(); press("month", b.dataset.id); }
      } else e.stopPropagation();                            // 在这儿打字、按键都不去动片子
    });
    const size = new ResizeObserver(() => place());
    size.observe(shell);

    return { open, close, place, press, peek, get visible() { return !el.hidden; },
      /** Esc 一层层退：先从一张票退回票夹，再收起来。 */
      back() { if (opened || period) press("back"); else close(); },
      /** 首页上的一条。没有票的时候不出来。 */
      strip() {
        if (!able() || !latest) return "";
        const t = day(latest.date), now = new Date(), ago = Math.round((new Date(now.getFullYear(), now.getMonth(), now.getDate()) - new Date(t.y, t.m - 1, t.d)) / 864e5);
        const when = ago < 1 ? "今天" : ago === 1 ? "昨晚" : ago < 7 ? ago + " 天前" : `${t.m} 月 ${t.d} 日`;
        return `<button type="button" class="mt-strip dy-strip" data-act="diary-show" title="和朋友一起看过的每一晚，只存在这台电脑">${icon("ticket", 16)}<b>票夹</b><small>${when}${latest.peers?.length ? "和" + esc(crowd(latest.peers)) : ""}看了《${esc(film(latest.title).name)}》</small></button>`;
      },
      get latest() { return latest; },
      heard(type) {
        if (type !== "diary.updated") return;
        peek();
        if (!el.hidden) {
          if (opened) { dirty = true; if (!sure) show(opened, true); }
          else if (period) review(period);
          else load();
        } },
      destroy() { clearInterval(beat); clearTimeout(typing); size.disconnect(); generation++; nearby.disconnect(); queue.length = 0; pictures.clear(); el.remove(); } };
  }
  global.YqkDiary = { create };
})(window);
