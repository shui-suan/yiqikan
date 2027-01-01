/* 大画面选片共用的几样：海报、像素小人、弹簧、抽签的走法、房间放到哪了、很轻的提示音。 */
(function (global) {
  "use strict";
  const { floor, round, ceil, min, max, abs, sin, cos, PI, hypot, pow } = Math;
  const clamp = (v, a = 0, b = 1) => max(a, min(b, v)), lerp = (a, b, t) => a + (b - a) * t;
  const COLORS = ["#ff6a26", "#3f8cff", "#ff4f93", "#12a577", "#8a5cf6", "#dc9a00", "#0fa3b8", "#e5484d"];       // 席位的颜色，编号和信号里的 color 一致
  const FONT = '"Noto Sans SC","Microsoft YaHei UI","Microsoft YaHei",sans-serif', NUM = 'Bahnschrift,"Segoe UI",sans-serif';
  /** 一人一个颜色，照名字定：每家的成员顺序不一样，按顺序给会对不上。撞色了往后让一个。 */
  function tone(members, name) {
    const used = new Set();
    for (const n of [...new Set([...(members || []).map(m => m.name), name])].sort()) {
      let c = hash(n) % COLORS.length;
      while (used.has(c) && used.size < COLORS.length) c = (c + 1) % COLORS.length;
      if (n === name) return COLORS[c];
      used.add(c);
    }
  }
  const canvas = (w, h) => { const c = document.createElement("canvas"); c.width = w; c.height = h; return c; };
  const seeded = n => () => (n = (n * 16807) % 2147483647) / 2147483647;
  const hash = text => { let n = 7; for (const c of text) n = (n * 131 + c.codePointAt(0)) % 2147483629; return n + 1; };

  /** 弹簧：k 越大越紧，d 越小越弹。 */
  class Spring {
    constructor(x = 0, k = 170, d = 18) { this.x = this.to = x; this.v = 0; this.k = k; this.d = d; }
    step(dt) { const n = ceil(dt / .008), h = dt / n; for (let i = 0; i < n; i++) { this.v += ((this.to - this.x) * this.k - this.v * this.d) * h; this.x += this.v * h; } return this.x; }
    set(x) { this.x = this.to = x; this.v = 0; return this; }
  }

  // ---------------------------------------------------------------- 片名：只留认得出来的那一截，集数单独拿出来
  const TAG = /\s*[[【(（](?=[^\]】)）]*(?:\d{3,4}[pi]\b|[xh]\.?26[45]|hevc|\bavc\b|\baac\b|flac|\d+ ?bit|\bweb|\bbd|内嵌|内封|[简繁][体中日繁]|\bch[st]\b|\bjp[st]c\b|\b[0-9a-f]{8}\b))[^\]】)）]*[\]】)）]/gi;
  const RIP = /(?!^)[\s_-]+(?:(?:19|20)\d{2}[\s_-]+)?(?:\d{3,4}[pi]|blu-?ray|web-?(?:dl|rip)|bd-?rip|hd-?rip|uhd|remux)\b.*$/i;
  function brief(name) {
    const bare = name.replace(/\.(?:mkv|mp4|m4v|webm|avi|mov|wmv|flv|m2ts|ts|rmvb)$/i, "");
    const cut = (/\s/.test(bare) || bare.split(".").length < 3 ? bare : bare.replace(/\./g, " ")).replace(TAG, "").replace(RIP, "").replace(/^\[(?!第?\d+[话集回]?\])[^\]]*\]\s*(?=[^\s[]|\[[^\]]*\]\s*\[)/, "").trim();
    return cut.length > 1 ? cut : bare;
  }
  const EPISODE = [/[\s\-_·]*第\s*(\d{1,4})\s*[话話集回期]\s*/, /[\s\-_.]*\bS\d{1,2}\s*E(\d{1,3})\b\s*/i, /[\s\-_.]*\b(?:EP|E)\.?\s*(\d{1,3})\b\s*/i, /[\s\-_]+\[?(\d{2,3})(?:v\d)?\]?$/];
  const PART = /^P(\d{1,4}) · (?:.+ · )?([^·]+)$/;              // B 站分 P 查到的名字：P2 · 长镜头 · 镜头背后
  /** 「葬送的旅人 第 09 话」分成片名和 09。分不出来就没有集数。 */
  function split(name) {
    const text = brief(name), p = PART.exec(text);
    if (p) return { name: p[2].trim(), ep: p[1], part: true };
    for (const r of EPISODE) { const m = r.exec(text), rest = m && (text.slice(0, m.index) + " " + text.slice(m.index + m[0].length)).replace(/\s+/g, " ").replace(/^[\s\-_·:：]+|[\s\-_·:：]+$/g, ""); if (rest) return { name: rest, ep: m[1] }; }
    return { name: text, ep: "" };
  }

  /** 是哪部剧的：集数前面那一截。只写了第几话、看不出剧名的，都当成同一部。 */
  function series(name) {
    const text = brief(name), p = PART.exec(text);
    if (p) return p[2].trim();
    for (const r of EPISODE) { const m = r.exec(text); if (m) return text.slice(0, m.index).replace(/[\s\-_·:：.]+$/, ""); }
    return /^\d{1,4}$/.test(text) ? "" : text;
  }

  // ---------------------------------------------------------------- 海报：片名决定画什么、什么颜色，同一部剧每集一个样，只换数字
  const W = 240, H = 340;
  const INKS = [["#0b1636", "#3b5fa0", "#f3c6a0", "#fff"], ["#e2341f", "#ffae66", "#fff2da", "#fff"], ["#053338", "#11987b", "#c8ffe9", "#fff"], ["#f6b52a", "#ffd56a", "#1d2130", "#1d2130"], ["#0b74c4", "#86dcf3", "#ffffff", "#fff"], ["#3a0712", "#a21f39", "#ffd166", "#ffe9cf"], ["#271758", "#7657ec", "#ffb3e0", "#fff"], ["#f0ebdf", "#ff6a3d", "#1c2333", "#1c2333"], ["#0f2219", "#3f7d4e", "#f0e28a", "#fff"], ["#141821", "#39445c", "#ff6a26", "#fff"]];
  const SCENES = [
    (g, c, r) => { fade(g, c[0], c[1]); disc(g, W * (.45 + r() * .3), 216, 58 + r() * 12, c[2]); for (let j = 0; j < 3; j++) { g.fillStyle = shade(c[0], .9 - j * .28); g.beginPath(); g.moveTo(0, H); const y = 254 + j * 27, a = 9 + r() * 9, f = 30 + r() * 24, q = r() * 9; for (let x = 0; x <= W; x += 4) g.lineTo(x, y + sin(x / f + q) * a + sin(x / 17 + q) * 3); g.lineTo(W, H); g.fill(); } },
    (g, c, r) => { fade(g, c[0], c[1]); disc(g, W / 2 + (r() - .5) * 50, 222, 64, c[2]); g.fillStyle = shade(c[0], .62); g.fillRect(0, 246, W, H); g.fillStyle = c[2]; for (let i = 0; i < 17; i++) { const w = 22 + r() * 96; g.globalAlpha = .75 - i * .038; g.fillRect(W / 2 - w / 2 + (r() - .5) * 70, 254 + i * 5.2, w, 2); } g.globalAlpha = 1; },
    (g, c, r) => { g.fillStyle = c[0]; g.fillRect(0, 0, W, H); const left = r() < .5; for (let i = 0; i < 6; i++) { g.fillStyle = i % 2 ? c[0] : i % 4 ? c[2] : c[1]; g.beginPath(); g.arc(left ? 0 : W, H, 194 - i * 32, 0, 7); g.fill(); } },
    (g, c, r) => { fade(g, c[1], c[0]); g.save(); g.translate(W / 2, H * .72); g.rotate(-.62 + r() * .2); for (let i = -6; i < 7; i++) { g.fillStyle = i % 3 ? c[2] : c[0]; g.globalAlpha = i % 3 ? .16 + r() * .22 : .5; g.fillRect(i * 38, -330, 14 + r() * 18, 700); } g.restore(); g.globalAlpha = 1; },
    (g, c, r) => { fade(g, c[0], shade(c[1], .8)); const lit = floor(r() * 24); for (let j = 0; j < 6; j++) for (let i = 0; i < 4; i++) { const n = j * 4 + i; g.fillStyle = n === lit || r() < .12 ? c[2] : c[1]; g.globalAlpha = n === lit ? 1 : .26 + r() * .34; g.beginPath(); g.roundRect(20 + i * 52, 152 + j * 46, 40, 34, 7); g.fill(); } g.globalAlpha = 1; },
    (g, c, r) => { fade(g, c[0], c[1]); for (let i = 0; i < 5; i++) { g.globalAlpha = .3 + r() * .3; g.fillStyle = i % 2 ? c[2] : c[1]; g.beginPath(); g.arc(40 + r() * 170, 190 + r() * 110, 34 + r() * 46, 0, 7); g.fill(); } g.globalAlpha = 1; g.strokeStyle = c[2]; g.lineWidth = 2; g.beginPath(); g.ellipse(W / 2, 236, 124, 40, -.3, 0, 7); g.stroke(); },
    (g, c, r) => { g.fillStyle = c[1]; g.fillRect(0, 0, W, H); const x = W * (.3 + r() * .4), n = 14; g.fillStyle = c[0]; for (let i = 0; i < n; i++) { const a = PI + i / n * PI; g.globalAlpha = .75; g.beginPath(); g.moveTo(x, 300); g.lineTo(x + cos(a) * 480, 300 + sin(a) * 480); g.lineTo(x + cos(a + PI / n * .52) * 480, 300 + sin(a + PI / n * .52) * 480); g.fill(); } g.globalAlpha = 1; g.fillStyle = c[0]; g.fillRect(0, 298, W, 60); disc(g, x, 300, 44, c[2]); g.fillStyle = c[0]; g.fillRect(0, 300, W, 60); },
    (g, c, r) => { fade(g, c[1], c[0]); for (let j = 0; j < 6; j++) { g.fillStyle = j % 2 ? c[2] : shade(c[0], 1.25); g.globalAlpha = j % 2 ? .22 : .7; g.beginPath(); g.moveTo(0, H); for (let x = 0; x <= W; x += 4) g.lineTo(x, 182 + j * 26 + sin(x / 26 + j * 1.3 + r()) * 10); g.lineTo(W, H); g.fill(); } g.globalAlpha = 1; },
  ];
  const fade = (g, a, b) => { const q = g.createLinearGradient(0, 0, 0, H); q.addColorStop(0, a); q.addColorStop(1, b); g.fillStyle = q; g.fillRect(0, 0, W, H); };
  const disc = (g, x, y, r, c) => { g.fillStyle = c; for (const [k, a] of [[1.5, .08], [1.25, .12], [1, 1]]) { g.globalAlpha = a; g.beginPath(); g.arc(x, y, r * k, 0, 7); g.fill(); } g.globalAlpha = 1; };
  const shade = (hex, k) => "#" + [1, 3, 5].map(i => clamp(round(parseInt(hex.slice(i, i + 2), 16) * k), 0, 255).toString(16).padStart(2, "0")).join("");
  function wrap(g, text, room) {
    const out = [""], bits = text.match(/[A-Za-z0-9'’&.:!?-]+\s*|\s+|./gu) || [];
    for (const b of bits) { const line = out.at(-1) + b; if (!out.at(-1) || g.measureText(line.trimEnd()).width <= room) out[out.length - 1] = line; else out.push(b.trimStart()); }
    return out.map(l => l.trimEnd()).filter(Boolean);
  }
  /** 片名写在 y 往下 high 这么高的地方，字能多大就多大。放不下的省略。 */
  function headline(g, name, y, high, size) {
    let lines = [];
    for (; ; size -= 3) { g.font = `900 ${size}px ${FONT}`; lines = wrap(g, name, W - 34); if (size < 19 || lines.length * size * 1.14 <= high && lines.every(l => g.measureText(l).width <= W - 34)) break; }
    if (lines.length * size * 1.14 > high) { lines = lines.slice(0, max(1, floor(high / size / 1.14))); lines[lines.length - 1] = lines.at(-1).slice(0, -1) + "…"; }
    if (lines.length > 1 && !/[A-Za-z]/.test(name) && !lines.at(-1).endsWith("…")) { const all = [...name], per = ceil(all.length / lines.length); lines = lines.map((_, i) => all.slice(i * per, i * per + per).join("")); }       // 每行字数匀一点，不落单
    g.textBaseline = "alphabetic"; g.textAlign = "left"; lines.forEach((l, i) => g.fillText(l, 17, y + size * .92 + i * size * 1.14));
  }
  let grain = null;
  const printed = new Map(), dressed = new WeakMap();
  /** 480×680 的一张。没有封面就按片名现排，同一个片名每次都一样；有封面就把图放上去。 */
  function poster(title, cover) {
    if (cover) { let made = dressed.get(cover); if (!made) dressed.set(cover, made = new Map()); if (!made.has(title)) made.set(title, dress(title, cover)); return made.get(title); }
    if (printed.has(title)) { const c = printed.get(title); printed.delete(title); printed.set(title, c); return c; }
    const { name, ep } = split(title), n = hash(name), r = seeded(n), c = INKS[n % INKS.length], out = canvas(W * 2, H * 2), g = out.getContext("2d");
    g.scale(2, 2);
    SCENES[floor(n / 11) % SCENES.length](g, c, r);
    g.fillStyle = c[3]; headline(g, name, 16, 124, 62);
    if (ep) { g.font = `700 ${ep.length > 2 ? 66 : 84}px ${NUM}`; g.textAlign = "right"; g.fillText(ep, W - 15, H - 18); }
    if (!grain) { grain = canvas(W, H); const q = grain.getContext("2d"), d = q.createImageData(W, H), s = seeded(5); for (let i = 0; i < d.data.length; i += 4) { d.data[i] = d.data[i + 1] = d.data[i + 2] = s() < .5 ? 0 : 255; d.data[i + 3] = 9; } q.putImageData(d, 0, 0); }
    g.drawImage(grain, 0, 0, W, H);
    if (printed.size >= 40) printed.delete(printed.keys().next().value);
    printed.set(title, out);
    return out;
  }

  const drawn = new Map(), inkOf = title => INKS[hash(split(title).name) % INKS.length];
  /** 不带字的那张画，给放不下片名的小格子。颜色和构图跟海报是同一张。 */
  function art(title) {
    const { name } = split(title);
    if (drawn.has(name)) return drawn.get(name);
    const n = hash(name), out = canvas(W, H), g = out.getContext("2d");
    SCENES[floor(n / 11) % SCENES.length](g, INKS[n % INKS.length], seeded(n));
    if (drawn.size >= 80) drawn.delete(drawn.keys().next().value);
    drawn.set(name, out);
    return out;
  }

  /** 有真封面的：上面放图，下面从封面里取个颜色打底写片名，和现排的一样大。 */
  function dress(title, cover) {
    const { name, ep } = split(title), out = canvas(W * 2, H * 2), g = out.getContext("2d"), high = 186, tiny = canvas(8, 8), q = tiny.getContext("2d", { willReadFrequently: true });
    q.drawImage(cover, 0, 0, 8, 8);
    const d = q.getImageData(0, 4, 8, 4).data, sum = [0, 0, 0]; for (let i = 0; i < d.length; i++) if (i % 4 < 3) sum[i % 4] += d[i] / (d.length / 4) / 255;
    const top = max(...sum), low = min(...sum), gap = top - low, [r, v, b] = sum, hue = !gap ? 0 : top === r ? (v - b) / gap * 60 : top === v ? 120 + (b - r) / gap * 60 : 240 + (r - v) / gap * 60, base = `${round((hue + 360) % 360)} ${round(clamp(gap / max(.01, top) * .9, .06, .62) * 100)}%`;
    g.scale(2, 2); g.fillStyle = `hsl(${base} 17%)`; g.fillRect(0, 0, W, H);
    const w = cover.naturalWidth, h = cover.naturalHeight, z = max(W / w, high / h); g.imageSmoothingQuality = "high"; g.drawImage(cover, (w - W / z) / 2, (h - high / z) / 2, W / z, high / z, 0, 0, W, high);
    const f = g.createLinearGradient(0, high - 46, 0, high); f.addColorStop(0, `hsl(${base} 17% / 0)`); f.addColorStop(1, `hsl(${base} 17%)`); g.fillStyle = f; g.fillRect(0, high - 46, W, 47);
    g.fillStyle = "#fff"; headline(g, name, high + 6, ep ? 84 : 118, 44);
    if (ep) { g.font = `700 ${ep.length > 2 ? 44 : 54}px ${NUM}`; g.textAlign = "right"; g.fillStyle = `hsl(${base} 72%)`; g.fillText(ep, W - 15, H - 15); }
    return out;
  }
  /** 把这部的海报画进一格。封面刚取到时慢慢换上，不突然跳一下。 */
  function card(g, title, cover, x, y, w, h, calm) {
    const k = !cover ? 0 : calm ? 1 : clamp((performance.now() - cover.born) / 400), a = g.globalAlpha;
    if (k < 1) g.drawImage(poster(title), x, y, w, h);
    if (k) { g.globalAlpha = a * k; g.drawImage(poster(title, cover), x, y, w, h); g.globalAlpha = a; }
  }

  // ---------------------------------------------------------------- 小人：和放映厅同一套行走图
  const ROW = { front: 0, left: 1, right: 2, back: 3, laugh: 4, clap: 5, heart: 7, shock: 9, cry: 11 };
  /** 自带的形象。自己做的那身由放映厅给，见 hall.js 的 figure。 */
  const sheet = m => global.YqkSprites.preset(global.YqkCast.lookOf(m?.name || "", m?.look));
  const boxes = new WeakMap();
  /** 一格里人实际占哪块。自己画的图大小、留白都不一样，量过脚才踩得到地，头也不会被裁掉。 */
  function bounds(s) {
    let b = boxes.get(s); if (b) return b;
    const i = global.YqkSprites.cell(s, 0), x0 = i % 3 * s.w, y0 = floor(i / 3) * s.h, rows = [];
    for (let y = 0; y < s.h; y++) { let a = -1, z = -1; for (let x = 0; x < s.w; x++) if (s.pixels[(y0 + y) * s.img.width + x0 + x] >>> 24 > 60) { if (a < 0) a = x; z = x; } rows.push(a < 0 ? null : [a, z + 1]); }
    const top = max(0, rows.findIndex(Boolean)), low = rows.findLastIndex(Boolean) + 1 || s.h, h = low - top, crown = rows.slice(top, top + ceil(h * .4)).filter(Boolean), left = min(s.w, ...crown.map(r => r[0])), right = max(0, ...crown.map(r => r[1]));
    let chin = h * .6;                                     // 头占几行。更细的形象头身比不一样，找脖子：全身三成半到六成之间最窄的那行
    if (h >= 57) for (let y = ceil(h * .35), slim = Infinity; y < h * .6; y++) { const r = rows[top + y], w = r ? r[1] - r[0] : Infinity; if (w < slim) { slim = w; chin = y + 2; } }
    b = right > left ? { top, low, h, chin, head: right - left, mid: (left + right) / 2 } : { top, low, h, chin, head: s.w, mid: s.w / 2 };
    boxes.set(s, b); return b;
  }
  /** 要画成 high 这么高，每格放几个像素。按屏幕像素的整数倍放，点才一样大。48 格一档的都按同一个倍数，站一起才像一个画风；更细的差不到一成也取整，差多了才照实际身高算。
   * d 是一个页面像素合几个屏幕像素，least 是最少占默认身高的几成。 */
  function fit(s, high, d, least = 0) {
    const h = bounds(s).h, r = max(high * d, 45 * least) / (h > 33 && h < 57 ? 45 : h), n = floor(r);
    if (h >= 57) return global.YqkSprites.snap(r) / d;
    return (r < .72 ? r : n < 1 ? 1 : r * r > n * (n + 1) ? n + 1 : n) / d;
  }
  const tall = (s, k) => bounds(s).h * k;
  /** 脚底在 (x, y)，k 是每格几个像素。sx、sy 是落地时压扁拉长。 */
  function doll(g, s, row, step, x, y, k, sx = 1, sy = 1) {
    const p = global.YqkSprites.source(s, global.YqkSprites.cell(s, ROW[row], step), k * g.getTransform().d);
    g.save(); g.translate(x, y); g.scale(sx, sy); g.imageSmoothingEnabled = p.soft;       // 不是整数倍才糊一点，不然有的点大有的点小
    g.drawImage(p.img, p.x, p.y, p.w, p.h, -s.w / 2 * k, -(bounds(s).low - .5) * k, s.w * k, s.h * k); g.restore();
  }
  /** 只露脸，画进 (x, y) 起 w×h 的小窗：从头顶到下巴正好装下，下面的由调用的人裁掉。 */
  function bust(g, s, x, y, w, h) {
    const b = bounds(s), k = min((h - 1) / min(b.chin, b.head * 1.5), w / b.head), p = global.YqkSprites.source(s, global.YqkSprites.cell(s, 0), k * g.getTransform().d);
    g.save(); g.imageSmoothingEnabled = p.soft; g.drawImage(p.img, p.x, p.y, p.w, p.h, x + w / 2 - b.mid * k, y + 1 - b.top * k, s.w * k, s.h * k); g.restore();
  }

  /** 服务器给的抽签结果演到第几毫秒时亮着哪一个。越走越慢，最后正好停在中的那个。 */
  function drawAt(result, ms) {
    const n = result.weights.length;
    if (!result.duration_ms) return { step: result.steps, at: result.winner - 1, over: true };
    const p = clamp(ms / result.duration_ms), step = floor(result.steps * (1 - pow(1 - p, 2.7)) + 1e-6);
    return p >= 1 ? { step: result.steps, at: result.winner - 1, over: true } : { step, at: (result.seed % n + step) % n, over: false };
  }

  /** 房间里放到哪了。换片时编号先到，时钟晚一步，这中间的「放完了」说的是上一部：编号换了而时钟还是刚才那个，就先不算数。 */
  function reel(st) {
    let airing, stale, beat;
    const tick = () => st.room.clock?.rev ?? st.room.clock, current = () => String(st.room.currentItemId ?? ""), settled = () => tick() !== stale, finished = () => st.room.clock?.ended === true && settled();
    return { current, settled, finished, free: () => !current() || finished(),
      follow() { const t = tick(); if (airing !== current()) { stale = airing !== undefined && t === beat ? t : undefined; airing = current(); } beat = t; },
      reset() { airing = stale = beat = undefined; } };
  }

  const was = new WeakMap();
  /** 换一段网页，一样就不动；换了也把焦点还给同一个按钮。 */
  function put(node, html) {
    if (was.get(node) === html) return;
    const held = node.contains(document.activeElement) ? document.activeElement.dataset : null; was.set(node, html); node.innerHTML = html;
    if (held?.act) node.querySelector(`[data-act="${CSS.escape(held.act)}"]${held.id ? `[data-id="${CSS.escape(held.id)}"]` : ""}`)?.focus({ preventScroll: true });
  }

  // ---------------------------------------------------------------- 提示音：现场合成，很轻，能关
  const KEY = "yqk.show.sound";
  const Sound = {
    ctx: null,
    get on() { try { return localStorage.getItem(KEY) !== "off"; } catch (_) { return true; } },
    set on(v) { try { localStorage.setItem(KEY, v ? "on" : "off"); } catch (_) { /* 只是记住习惯 */ } },
    async wake() {
      if (!this.on) return;
      try {
        if (!this.ctx || this.ctx.state === "closed") this.ctx = new AudioContext();
        // 快速收起时，close() 会让仍在等待的 resume() 拒绝。旧请求不应操作新开的上下文。
        if (this.ctx.state !== "running") await this.ctx.resume();
      } catch (_) { /* 音频已关闭或设备不可用，保持静默 */ }
    },
    tone(f, at, len, vol, slide = 1) { const c = this.ctx; if (!c || !this.on || c.state !== "running") return; const o = c.createOscillator(), v = c.createGain(), t = c.currentTime + at; o.frequency.setValueAtTime(f, t); if (slide !== 1) o.frequency.exponentialRampToValueAtTime(f * slide, t + len); v.gain.setValueAtTime(0, t); v.gain.linearRampToValueAtTime(vol, t + .006); v.gain.exponentialRampToValueAtTime(.0001, t + len); o.connect(v).connect(c.destination); o.start(t); o.stop(t + len + .02); },
    tick(k = 0) { this.tone(1500 + k * 500, 0, .035, .035); }, pop() { this.tone(420, 0, .12, .05, 1.9); }, ding() { [784, 1175, 1568].forEach((f, i) => this.tone(f, i * .07, .8, .04)); }, go() { this.tone(180, 0, .5, .055, 2.4); [523, 784].forEach((f, i) => this.tone(f, .08 + i * .06, .6, .035)); }, ping() { this.tone(980, 0, .22, .035, 1.25); },
    /** 心跳：低低的两下。同频：四个音叠上去。 */
    thump(k = 1) { for (const [at, v] of [[0, 1], [.17, .7]]) this.tone(104, at, .17, (.05 + .02 * k) * v, .58); }, chord() { [523, 659, 784, 1047].forEach((f, i) => this.tone(f, .4 + i * .05, 1.1, .026)); },
    close() { this.ctx?.close().catch(() => {}); this.ctx = null; },
  };
  global.YqkKit = { COLORS, tone, Spring, canvas, poster, art, inkOf, card, reel, put, brief, split, series, hash, sheet, bounds, fit, tall, doll, bust, drawAt, Sound, clamp, lerp, hypot, abs, FONT, NUM, POSTER: { W, H } };
})(window);
