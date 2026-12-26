/* 捏人：按一份配方画出整张行走图。
 *
 * 每格 48×48，3 列 12 行，排法和尺寸见 docs/AVATAR.md。零件从后往前叠，每层自己描边，
 * 叠完就是一格完整的画。演出时只换格子，不再拆胳膊拆头，所以不会穿模。
 * 自带的八个形象也是配方，和自己捏的走同一条路。
 */
(function (global) {
  "use strict";
  const W = 48, H = 48, MID = 24;
  const { abs, min, max, round, cbrt, hypot, atan2, sin, cos, PI } = Math;
  const clamp = (v, a, b) => max(a, min(b, v));

  // ---------------------------------------------------------------- 颜色
  // 用 OKLCH 配明暗：暗部往蓝紫偏，亮部往黄偏，随便选什么颜色都不会脏。
  const pack = (r, g, b) => (255 << 24 | b << 16 | g << 8 | r) >>> 0;
  function toLch(hex) {
    const [r, g, b] = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255).map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4);
    const l = cbrt(.4122214708 * r + .5363325363 * g + .0514459929 * b), m = cbrt(.2119034982 * r + .6806995451 * g + .1073969566 * b), s = cbrt(.0883024619 * r + .2817188376 * g + .6299787005 * b);
    const A = 1.9779984951 * l - 2.428592205 * m + .4505937099 * s, B = .0259040371 * l + .7827717662 * m - .808675766 * s;
    return [.2104542553 * l + .793617785 * m - .0040720468 * s, hypot(A, B), atan2(B, A) * 180 / PI];
  }
  function lch(L, c, h) {
    for (; ; c *= .92) {
      const a = c * cos(h * PI / 180), b = c * sin(h * PI / 180);
      const l = (L + .3963377774 * a + .2158037573 * b) ** 3, m = (L - .1055613458 * a - .0638541728 * b) ** 3, s = (L - .0894841775 * a - 1.291485548 * b) ** 3;
      const v = [4.0767416621 * l - 3.3077115913 * m + .2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - .3413193965 * s, -.0041960863 * l - .7034186147 * m + 1.707614701 * s];
      if (c > .004 && v.some(x => x < -.001 || x > 1.001)) continue;
      return pack(...v.map(x => { x = clamp(x, 0, 1); return round(255 * (x <= .0031308 ? 12.92 * x : 1.055 * x ** (1 / 2.4) - .055)); }));
    }
  }
  const toward = (h, to, by) => { const d = ((to - h + 540) % 360) - 180; return h + clamp(d, -by, by); };
  function ramp(hex) {
    const [L, c, h] = toLch(hex), cool = max(c, .018), tint = c < .02 ? 285 : h;
    return {
      shine: lch(L + (1 - L) * .7, c * .5, toward(h, 90, 14)), light: lch(L + (1 - L) * .34, c * .9, toward(h, 90, 10)), base: lch(L, c, h),
      dark: lch(L * .83, cool * 1.06, toward(tint, 285, 12)), deep: lch(L * .66, cool * 1.08, toward(tint, 285, 20)), line: lch(L * .3 + .12, min(cool * 1.1, .085), toward(tint, 285, 30)),
    };
  }
  const hslHex = (h, s, l) => { const f = n => { const k = (n + h / 30) % 12; return round(255 * (l - s * min(l, 1 - l) * max(-1, min(k - 3, 9 - k, 1)))).toString(16).padStart(2, "0"); }; return "#" + f(0) + f(8) + f(4); };
  const hex = h => pack(...[1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16)));
  const WHITE = hex("#ffffff"), INK = hex("#2c2236");

  // ---------------------------------------------------------------- 一层画
  class Layer {
    constructor() { this.d = new Uint32Array(W * H); }
    at(x, y) { return x < 0 || y < 0 || x >= W || y >= H ? 0 : this.d[y * W + x]; }
    set(x, y, c) { if (x >= 0 && y >= 0 && x < W && y < H) this.d[y * W + x] = c; return this; }
    bar(y, x0, x1, c) { for (let x = x0; x <= x1; x++) this.set(x, y, c); return this; }
    box(x, y, w, h, c) { for (let j = 0; j < h; j++) this.bar(y + j, x, x + w - 1, c); return this; }
    /** 左右对称的一摞横条，list 是每行的半宽。 */
    wide(y, list, c, mid = MID) { list.forEach((n, i) => { if (n) this.bar(y + i, mid - n, mid + n - 1, c); }); return this; }
    /** 一行一段 [从, 到]。 */
    runs(y, list, c) { list.forEach((r, i) => { if (r) this.bar(y + i, r[0], r[1], c); }); return this; }
    /** 用字符画。map 把字符换成颜色，点和空格不画。 */
    text(x, y, rows, map) { rows.forEach((row, j) => { for (let i = 0; i < row.length; i++) { const c = map[row[i]]; if (c) this.set(x + i, y + j, c); } }); return this; }
    /** 只改已经画过的点。 */
    tint(x, y, c) { if (this.at(x, y)) this.set(x, y, c); return this; }
    flip() { const n = new Layer(); for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) n.d[y * W + W - 1 - x] = this.d[y * W + x]; return n; }
    /** 左边画好了，右边照着镜子来一份。 */
    both() { const n = this.flip(); for (let i = 0; i < n.d.length; i++) if (n.d[i] && !this.d[i]) this.d[i] = n.d[i]; return this; }
    /** 把另一层叠上来，先在它外面描一圈边。 */
    add(o, line, dx = 0, dy = 0) {
      if (line) for (let y = 0; y < H; y++) for (let x = 0; x < W; x++)
        if (!o.d[y * W + x] && (o.at(x - 1, y) || o.at(x + 1, y) || o.at(x, y - 1) || o.at(x, y + 1))) this.set(x + dx, y + dy, line);
      for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) { const c = o.d[y * W + x]; if (c) this.set(x + dx, y + dy, c); }
      return this;
    }
  }
  /** 折线状的胳膊：三点粗，手是另一个颜色。 */
  function limb(pts, sleeve, hand, cuff = 0) {
    const l = new Layer(), path = [];
    for (let i = 1; i < pts.length; i++) {
      const [x0, y0] = pts[i - 1], [x1, y1] = pts[i], n = max(1, abs(x1 - x0), abs(y1 - y0));
      for (let j = i > 1 ? 1 : 0; j <= n; j++) path.push([round(x0 + (x1 - x0) * j / n), round(y0 + (y1 - y0) * j / n)]);
    }
    const skin = path.length - 3 - cuff;
    path.forEach(([x, y], i) => { for (let a = -1; a < 2; a++) for (let b = -1; b < 2; b++) l.set(x + a, y + b, i >= skin ? hand.base : a > 0 ? sleeve.dark : sleeve.base); });
    if (!cuff && path.length > 4) { const [x, y] = path[skin - 1]; for (let a = -1; a < 2; a++) for (let b = -1; b < 2; b++) if (l.at(x + a, y + b) !== hand.base) l.set(x + a, y + b, sleeve.light); }
    return l;
  }

  // ---------------------------------------------------------------- 头
  // 坐标都是格子里的点。头顶在第 8 行，下巴在第 30 行，脚底第 46 行，两眼在第 20–25 行。
  const CAP = [6, 9, 11, 12, 13, 13, 14, 14, 14, 14, 14, 14, 14, 14, 14];
  const FACE = [6, 9, 10, 11, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 11, 10, 8, 5];
  const L = 99;                                            // 鬓角：长度由发型决定
  const pair = a => [...a, ...a.slice().reverse()];
  /** 刘海每一列盖到第几行，从左到右 28 列。 */
  const BANGS = {
    soft: [L, L, L, 23, 22, 21, 20, 19, 18, 16, 17, 18, 19, 20, 21, 20, 19, 19, 20, 21, 21, 20, 20, 21, 22, L, L, L],
    straight: pair([L, L, L, 21, 19, 20, 20, 20, 19, 20, 20, 20, 20, 19]),
    messy: [L, L, 23, 21, 19, 20, 21, 20, 18, 19, 21, 22, 20, 18, 19, 21, 22, 21, 19, 18, 20, 21, 20, 19, 21, 23, L, L],
    part: pair([L, L, L, L, 24, 22, 21, 19, 18, 17, 16, 15, 14, 13]),
    none: pair([L, L, 17, 15, 14, 13, 13, 12, 12, 12, 12, 12, 12, 12]),
  };
  const LOCK = { short: 25, bob: 31, long: 36, twin: 28, pony: 27, bun: 26, fluffy: 30 };

  /** 头发上的一圈高光和发丝。bottom 是每一列的下沿。 */
  function shadeHair(l, q, top, bottom, x0) {
    const n = bottom.length, mid = (n - 1) / 2;
    for (let i = 0; i < n; i++) {
      const x = x0 + i, u = abs(i - mid) / mid, y = top + 4 + round(u * u * 5), notch = bottom[i] < (bottom[i - 1] ?? L) && bottom[i] <= (bottom[i + 1] ?? L);
      if (notch && u < .92) for (let j = 0; j < 5; j++) l.tint(x, bottom[i] - j, q.dark);
      if (u > .84) for (let j = y; j < 40; j++) l.tint(x, j, q.dark);
      if (u < .8 && i % 7 !== 3) { l.tint(x, y, q.light); if (i % 7 !== 2) l.tint(x, y + 1, i % 7 > 4 || i % 7 === 0 ? q.shine : q.light); if (i % 3 === 0) l.tint(x, y + 2, q.light); }
      if (bottom[i] < 40) l.tint(x, bottom[i], q.dark);
    }
  }
  function bangsFront(q, r) {
    const l = new Layer(), list = BANGS[r.bangs], lock = LOCK[r.hair];
    const bottom = list.map((v, i) => v === L ? lock - (i === 0 || i === 27 ? 3 : i === 1 || i === 26 ? 1 : 0) : v);
    for (let i = 0; i < 28; i++) {
      const x = MID - 14 + i;
      for (let y = 8; y <= bottom[i]; y++) if ((CAP[y - 8] ?? 14) >= abs(x + .5 - MID)) l.set(x, y, q.base);
    }
    shadeHair(l, q, 8, bottom, MID - 14);
    return l;
  }
  /** 从背后看的头发，也当作正面时头后面那一层。 */
  const NAPE = {
    short: [14, 14, 14, 13, 13, 12, 10, 7], bob: [14, 14, 14, 14, 14, 14, 14, 14, 13], fluffy: [15, 15, 15, 15, 15, 15, 14, 13],
    long: [14, 14, 14, 14, 14, 14, 14, 14, 14, 13, 13, 13, 13, 13, 12, 12, 11, 9], twin: [14, 14, 13, 12, 10, 7], pony: [14, 13, 12, 10, 8], bun: [14, 13, 12, 10, 8],
  };
  function hairBack(q, r) {
    const l = new Layer(), low = NAPE[r.hair], all = [...CAP, ...low], end = 8 + all.length;
    l.wide(8, all, q.base);
    const bottom = Array.from({ length: 28 }, (_, i) => { let y = end - 1; while (y > 8 && !l.at(MID - 14 + i, y)) y--; return y; });
    // 发尾剪出参差
    bottom.forEach((y, i) => { if ((i * 5 + 2) % 7 < 3 && i > 1 && i < 26) { l.set(MID - 14 + i, y, 0); bottom[i]--; } });
    shadeHair(l, q, 8, bottom.map((v, i) => v + (i % 7 === 3 ? 0 : 1)), MID - 14);
    for (const i of [6, 11, 17, 22]) for (let y = 23; y <= bottom[i] - 1; y++) if ((y + i) % 5 < 4) l.tint(MID - 14 + i, y, q.dark);
    l.tint(23, 9, q.dark).tint(24, 10, q.dark).tint(23, 11, q.dark);        // 发旋
    return l;
  }
  /** 侧脸朝左。 */
  const SIDE_CAP = [[17, 29], [14, 32], [13, 34], [12, 35], [11, 36], [11, 37], [10, 37], [10, 38], [10, 38], [10, 38], [10, 38], [10, 38], [10, 38], [10, 38], [11, 38], [11, 38], [12, 38]];
  const SIDE_BANGS = { soft: [23, 22, 21, 20, 20, 19, 19, 20, 21, 22, 23, 24], straight: [21, 20, 20, 20, 19, 20, 20, 20, 21, 23, 24, 25], messy: [22, 20, 21, 22, 20, 19, 21, 22, 20, 21, 23, 24], part: [15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26], none: [12, 12, 13, 13, 14, 14, 15, 16, 17, 18, 20, 23] };
  const SIDE_LOW = { short: 28, bob: 32, long: 40, twin: 28, pony: 27, bun: 27, fluffy: 31 };
  function hairSide(q, r) {
    const l = new Layer(), low = SIDE_LOW[r.hair], bangs = SIDE_BANGS[r.bangs];
    l.runs(8, SIDE_CAP, q.base);
    for (let y = 25; y <= low; y++) { const cut = max(0, y - low + 3); l.bar(y, 23 + (y > 28 ? 2 : 0), 38 - cut - (r.hair === "short" ? (y - 24) : 0), q.base); }
    bangs.forEach((v, i) => { for (let y = v + 1; y < 33; y++) l.set(10 + i, y, 0); });
    for (let y = 26; y < 33; y++) l.set(22, y, 0);
    for (let i = 0; i < 29; i++) {
      const u = abs(i - 14) / 14, y = 12 + round(u * u * 5), x = 10 + i;
      if (u < .82 && i % 7 !== 3) { l.tint(x, y, q.light); if (i % 7 !== 2) l.tint(x, y + 1, i % 7 > 4 ? q.shine : q.light); if (i % 3 === 0) l.tint(x, y + 2, q.light); }
    }
    bangs.forEach((v, i) => l.tint(10 + i, v, q.dark));
    for (const x of [26, 30, 34]) for (let y = 21; y < low; y++) if ((x + y) % 6 < 5) l.tint(x, y, q.dark);
    for (let y = 16; y < 40; y++) { let x = 47; while (x > 30 && !l.at(x, y)) x--; if (x > 30) l.tint(x, y, q.dark); }
    return l;
  }

  /** 轮廓别太光滑：两鬓翘一点，碎刘海顶上有根呆毛。 */
  function tufts(q, r, view) {
    const l = new Layer(), side = view === "side";
    if (r.hair === "short" || r.hair === "fluffy") {
      if (side) l.runs(r.hair === "short" ? 23 : 26, [[37, 39], [37, 40], [36, 40], [36, 39]], q.base);
      else { l.runs(22, [[9, 11], [8, 11], [7, 11], [8, 12], [9, 12]], q.base).runs(24, [[7, 7]], q.dark); if (r.hair === "fluffy") l.runs(15, [[9, 10], [8, 10], [8, 10], [9, 10]], q.base).runs(28, [[8, 12], [8, 12], [9, 12]], q.base); l.both(); }
    }
    if (r.bangs === "messy") l.runs(4, side ? [[20, 23], [19, 20], [20, 21], [21, 23], [22, 25]] : [[25, 29], [24, 25], [23, 24], [22, 24], [22, 26]], q.base).tint(side ? 20 : 28, 4, q.light);
    return l;
  }
  // 双马尾、单马尾、丸子：画左边，照镜子补右边
  const TAIL = [[7, 10], [5, 10], [4, 10], [3, 9], [3, 9], [2, 8], [2, 8], [2, 8], [2, 8], [2, 8], [2, 8], [2, 7], [2, 7], [2, 7], [3, 7], [3, 7], [3, 7], [3, 7], [4, 7], [4, 6], [4, 6], [5, 6], [5, 5]];
  const PONY = [[21, 26], [20, 27], [19, 28], [19, 28], [19, 28], [19, 28], [19, 28], [19, 28], [19, 28], [20, 28], [20, 28], [20, 27], [20, 27], [20, 27], [21, 27], [21, 27], [21, 26], [21, 26], [22, 26], [22, 25], [23, 25], [23, 24]];
  function strandy(l, q, side) {
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) if (l.at(x, y)) {
      if (side > 0 ? !l.at(x + 1, y) : !l.at(x - 1, y)) l.set(x, y, q.light);
      else if ((x * 3 + (y >> 2)) % 5 === 0) l.set(x, y, q.dark);
    }
    return l;
  }
  const bow = (x, y, a) => new Layer().text(x, y, ["ll.ll", "bbdbb", "bb.bb"], { l: a.light, b: a.base, d: a.dark });

  // ---------------------------------------------------------------- 五官
  const EYES = {                                           // 左眼，右眼照镜子，高光两只都在左上
    open: [".LLLL", "LLDDD", ".WDDD", ".WDII", ".WIII", "..iii"],
    happy: ["..LL.", ".L..L", "L...."], tight: ["LL...", "..LL.", "LL..."], sleep: ["L....", ".LLLL"],
    shock: [".LLL.", "LWWWL", "LWDWL", "LWWWL", ".LLL."], half: ["LLLLL", ".WDDD", ".WIII", "..iii"],
    round: [".DDD.", "DWWDD", "DWDDD", "DDDID", ".III."], melt: [".LLL.", "L...L"],
  };
  const EYE_ROW = { open: 20, happy: 22, tight: 21, sleep: 23, shock: 21, half: 22, round: 20, melt: 22 };
  const MOUTH = {
    smile: [27, 22, ["m..m", ".mm."]], laugh: [26, 21, ["mmmmmm", "mrrrrm", ".mttm.", "..mm.."]], o: [27, 22, [".mm.", "mrrm", ".mm."]], big: [26, 21, [".mmmm.", "mrrrrm", "mrrrrm", ".mttm."]],
    wavy: [27, 21, [".m.m..", "m.m.mm"]], cat: [26, 21, ["m.mm.m", ".m..m."]], chew: [27, 22, ["mmmm"]], none: [27, 22, []],
  };
  function faceFront(q, mood) {
    const l = new Layer(), skin = q.skin;
    l.wide(12, FACE, skin.base);
    l.bar(29, 17, 18, skin.dark).bar(29, 29, 30, skin.dark).bar(30, 20, 27, skin.dark).bar(31, 21, 26, skin.dark);
    return l;
  }
  /** 五官单独一层，画在刘海下面。 */
  function features(q, mood, dx = 0) {
    if (q.animal && mood.eyes === "open") mood = { ...mood, eyes: "round" };
    const l = new Layer(), e = EYES[mood.eyes], y = EYE_ROW[mood.eyes], c = { L: q.lash, W: WHITE, D: q.eye.deep, I: q.eye.base, i: q.eye.light };
    const two = mood.wink ? EYES.happy : e, y2 = mood.wink ? EYE_ROW.happy : y, straight = mood.eyes === "round";      // 圆眼两只一样，高光都在左上
    l.text(15 + dx, y, e, c);
    l.text(28 + dx, y2, straight ? two : two.map(r => [...r].reverse().join("")), c);
    if (mood.eyes === "open") { l.set(17 + dx, 22, WHITE).set(28 + dx, 22, WHITE); l.set(18 + dx, 24, q.eye.light).set(30 + dx, 24, q.eye.light); }
    if (mood.eyes === "half") l.set(17 + dx, 23, WHITE).set(28 + dx, 23, WHITE);
    const [my, mx, rows] = MOUTH[q.animal && mood.mouth === "smile" ? "cat" : mood.mouth];
    l.text(mx + dx, my, rows, { m: q.lip, r: q.tongue, t: q.tongue2 });
    if (q.animal && mood.eyes !== "shock") l.bar(25, 23 + dx, 24 + dx, q.tongue2);
    if (mood.blush) for (const x of [13, 32]) { l.bar(26, x + dx, x + 2 + dx, q.blush); if (mood.blush > 1) l.bar(27, x + dx, x + 2 + dx, q.blush); }
    if (mood.tears != null) for (const x of [16, 30]) for (let j = 25; j < 32; j++) if ((j + mood.tears) % 4) l.bar(j, x + dx, x + 1 + dx, (j + mood.tears) % 4 === 1 ? WHITE : q.tear);
    return l;
  }
  function faceSide(q, mood) {
    const l = new Layer(), skin = q.skin;
    l.runs(12, [[16, 28], [14, 30], [13, 32], [12, 33], [12, 33], [11, 33], [11, 33], [11, 33], [11, 33], [11, 33], [11, 33], [11, 33], [11, 33], [10, 33], [11, 33], [12, 32], [12, 31], [13, 30], [15, 27]], skin.base);
    l.bar(30, 18, 27, skin.dark).bar(29, 24, 30, skin.dark);
    const c = { L: q.lash, W: WHITE, D: q.eye.deep, I: q.eye.base, i: q.eye.light };
    if (mood.eyes === "open") { l.text(13, 20, ["LLLL.", "DDDLL", "DDDW.", "IDDW.", "IIIW.", "iii.."], c); l.set(13, 22, WHITE); }
    else l.text(13, EYE_ROW[mood.eyes], EYES[mood.eyes].map(r => [...r].reverse().join("")), c);
    if (q.animal) { l.bar(25, 10, 11, q.tongue2).text(11, 26, [".mm", "m.."], { m: q.lip }); }
    else l.text(12, 27, mood.mouth === "laugh" ? ["mmmm", "rrrm", ".mm."] : ["mm.", "..m"], { m: q.lip, r: q.tongue });
    if (mood.blush) l.bar(26, 17, 19, q.blush);
    return l;
  }

  // ---------------------------------------------------------------- 头上戴的
  const EARS = {
    cat: [[14, 14], [13, 15], [12, 16], [12, 17], [11, 18], [11, 18], [11, 18], [11, 18]],
    fox: [[12, 12], [12, 13], [11, 15], [11, 16], [11, 17], [10, 18], [10, 18], [11, 18], [11, 18]],
    bunny: [[15, 17], [14, 18], [14, 18], [14, 18], [14, 18], [14, 18], [14, 18], [15, 19], [15, 19], [15, 19]],
    bear: [[13, 15], [11, 17], [10, 17], [10, 17], [10, 17], [11, 16]],
  };
  const EAR_ROW = { cat: 3, fox: 2, bunny: 0, bear: 5 };
  const INNER = { cat: [[14, 14], [14, 15], [13, 15], [13, 16]], fox: [[13, 14], [13, 15], [12, 16], [12, 16]], bunny: [[16, 16], [16, 16], [16, 16], [16, 17], [16, 17], [16, 17]], bear: [[12, 14], [12, 15], [12, 15]] };
  /** 一对耳朵。back 时看不到里面。 */
  function ears(kind, q, inner, back, flop = 0) {
    const l = new Layer(), y = EAR_ROW[kind];
    l.runs(y, EARS[kind], q.base);
    EARS[kind].forEach((r, i) => l.set(r[1], y + i, q.dark));
    if (kind === "fox") l.runs(y, EARS.fox.slice(0, 3), q.deep);
    if (!back) l.runs(y + (kind === "bear" ? 2 : 2 + (kind !== "bunny")), INNER[kind], inner);
    l.both();
    if (kind === "bunny" && flop) { for (let i = 0; i < 5; i++) l.bar(i, 28, 35, 0); l.runs(3, [[31, 36], [30, 38], [30, 38], [35, 38], [36, 38], [36, 37]], q.base).bar(5, 31, 34, q.dark); }
    return l;
  }
  const SIDE_EAR = { cat: [[24, 24], [23, 25], [22, 26], [22, 27], [21, 28], [21, 28], [21, 28]], fox: [[24, 24], [24, 25], [23, 27], [22, 28], [22, 29], [21, 29], [21, 29], [21, 29]], bunny: [[25, 27], [24, 28], [24, 28], [24, 28], [24, 28], [24, 28], [24, 28], [24, 28], [24, 28], [24, 28]], bear: [[23, 26], [21, 28], [21, 28], [21, 28], [21, 28]] };
  function earSide(kind, q, inner) {
    const l = new Layer(), y = EAR_ROW[kind];
    l.runs(y, SIDE_EAR[kind], q.base);
    SIDE_EAR[kind].forEach((r, i) => l.set(r[1], y + i, q.dark));
    if (kind === "fox") l.runs(y, SIDE_EAR.fox.slice(0, 3), q.deep);
    l.runs(y + 3, SIDE_EAR[kind].slice(3, 6).map(([a, b]) => [a + 1, a + max(1, (b - a) >> 1)]), inner);
    return l;
  }
  // 兜帽：正面开一个口，露出刘海和脸
  const HOOD = [7, 10, 12, 13, 14, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 14, 14, 13, 12];
  const OPEN = [0, 0, 0, 0, 7, 9, 10, 11, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 11, 10, 9, 7];
  function hoodFront(q) {
    const l = new Layer().wide(7, HOOD, q.base);
    for (let i = 0; i < HOOD.length; i++) { l.tint(MID - HOOD[i], 7 + i, q.dark).tint(MID + HOOD[i] - 1, 7 + i, q.dark); if (OPEN[i]) l.bar(7 + i, MID - OPEN[i], MID + OPEN[i] - 1, 0); }
    for (let i = 4; i < 20; i++) l.tint(MID - OPEN[i] - 1, 7 + i, q.dark).tint(MID + OPEN[i], 7 + i, q.dark);
    for (let x = 17; x < 31; x++) l.tint(x, 9, q.light);
    return l;
  }
  function hoodBack(q) {
    const l = new Layer().wide(7, HOOD, q.base);
    for (let i = 0; i < HOOD.length; i++) for (let j = 0; j < (i > 15 ? 3 : 2); j++) l.tint(MID - HOOD[i] + j, 7 + i, q.dark).tint(MID + HOOD[i] - 1 - j, 7 + i, q.dark);
    for (let y = 10; y < 29; y++) if (y % 4) l.tint(23, y, q.dark);
    for (let x = 16; x < 31; x++) l.tint(x, 9 + (abs(x - 23.5) > 5), q.light);
    l.wide(29, [11, 9], q.dark);
    return l;
  }
  function hoodSide(q) {
    const l = new Layer().runs(7, [[17, 30], [14, 33], [13, 35], [12, 36], [12, 37], [11, 38], [11, 39], [12, 39], [13, 39], [14, 39], [15, 39], [16, 39], [17, 39], [18, 39], [19, 39], [20, 39], [20, 39], [20, 39], [20, 38], [19, 38], [18, 37], [17, 36], [16, 34], [15, 32]], q.base);
    for (let y = 7; y < 31; y++) { let x = 47; while (x > 20 && !l.at(x, y)) x--; l.tint(x, y, q.dark).tint(x - 1, y, q.dark); x = 0; while (x < 40 && !l.at(x, y)) x++; if (y > 10) l.tint(x, y, q.dark); }
    for (let x = 17; x < 30; x++) l.tint(x, 9, q.light);
    return l;
  }
  function capFront(q, a) {                                // 鸭舌帽
    const l = new Layer().wide(6, [7, 10, 12, 13, 14, 14, 15, 15], q.base);
    for (let i = 0; i < 8; i++) l.tint(23, 6 + i, q.dark);
    l.bar(8, 15, 20, q.light).bar(9, 14, 18, q.light);
    l.box(21, 9, 6, 4, a.base).bar(9, 21, 26, a.light);
    l.wide(14, [15, 14, 13], q.dark).wide(14, [13], q.base);
    return l;
  }
  function capBack(q, a) {
    const l = new Layer().wide(6, [7, 10, 12, 13, 14, 14, 15, 15, 15, 15], q.base);
    for (let i = 0; i < 6; i++) l.tint(23, 6 + i, q.dark);
    l.bar(8, 15, 20, q.light).bar(9, 14, 18, q.light).wide(15, [15], q.dark);
    l.runs(12, [[20, 27], [19, 28], [19, 28]], 0).bar(15, 18, 29, a.base).bar(15, 23, 24, a.light);
    return l;
  }
  function capSide(q) {
    const l = new Layer().runs(6, [[18, 30], [15, 33], [13, 35], [12, 36], [11, 37], [10, 38], [10, 38], [10, 38], [3, 38], [4, 24], [8, 20]], q.base);
    l.bar(8, 17, 24, q.light).bar(9, 15, 21, q.light).bar(15, 4, 24, q.dark).bar(16, 8, 20, q.dark).bar(14, 25, 38, q.dark);
    return l;
  }
  function phones(q, view) {
    const l = new Layer(), d = q;
    if (view === "side") return l.box(23, 7, 3, 11, d.dark).box(21, 18, 8, 9, d.base).box(20, 19, 10, 7, d.base).box(22, 20, 5, 5, d.light).box(23, 21, 3, 3, d.dark);
    l.wide(5, [7, 11], d.base).runs(7, [[11, 13], [9, 11], [9, 10], [8, 9], [8, 9], [8, 9], [8, 9], [8, 9], [8, 9], [8, 9], [8, 9]], d.base);
    l.box(6, 18, 5, 8, d.base).box(5, 19, 6, 6, d.base).box(6, 20, 2, 3, d.light).box(10, 18, 1, 8, d.dark);
    for (let x = 18; x < 24; x++) l.tint(x, 5, d.light);
    return l.both();
  }
  const beret = (q, view) => {
    const l = new Layer(), s = view === "side" ? 1 : view === "back" ? 1 : -1;
    l.runs(3, [[23, 24], [23, 24], [15, 31], [12, 34], [10, 36], [9, 37], [9, 38], [10, 38], [12, 36]], q.base);
    l.bar(6, 15, 22, q.light).bar(7, 13, 19, q.light).bar(10, 11, 37, q.dark).bar(11, 13, 36, q.dark);
    return s < 0 ? l : l.flip();
  };
  const GLASS = [".ggggg.", "g.....g", "g....wg", "g...w.g", "g.....g", "g.....g", "g.....g", ".ggggg."];

  // ---------------------------------------------------------------- 衣服
  // 上身第 31–41 行，腿第 41–46 行。返回 { torso, legs, sleeve, cuff }
  function clothes(q, r, view) {
    const l = new Layer(), a = q.cloth, b = q.accent, back = view === "back", side = view === "side", kind = r.wear, white = q.white;
    let sleeve = a, cuff = 0, pants = q.pants, shoe = q.shoe, skirt = null, sock = null;
    const shape = side ? [3, 4, 5, 5, 5, 5, 5, 5, 5, 5, 5] : [4, 6, 7, 7, 7, 7, 7, 7, 8, 8, 8], mid = side ? 25 : MID;
    const fill = (c, from = 0, to = 11) => l.wide(31 + from, shape.slice(from, to), c, mid);
    const edge = c => { for (let y = 32; y < 42; y++) l.tint(mid + shape[y - 31] - 1, y, c).tint(mid + shape[y - 31] - 2, y, c); };
    if (kind === "hoodie") {
      fill(a.base); edge(a.dark);
      if (back) { l.wide(31, [7, 8, 8, 7, 5], a.base).wide(35, [4], a.dark).bar(31, 18, 29, a.light); }
      else if (!side) { l.wide(31, [7, 7], a.light).wide(33, [3], a.dark).box(22, 33, 1, 3, white.base).box(25, 33, 1, 3, white.base).box(19, 38, 10, 3, a.dark).bar(38, 20, 27, a.base); }
      else l.bar(31, 21, 29, a.light).bar(32, 22, 30, a.light);
    } else if (kind === "sailor") {
      fill(white.base); edge(white.dark); sleeve = white; skirt = a; sock = q.dark;
      if (back) l.wide(31, [6, 7, 7, 7, 6], a.base).bar(34, 18, 29, white.base).bar(31, 19, 28, a.light);
      else if (side) l.bar(31, 21, 28, a.base).bar(32, 21, 29, a.base).bar(33, 24, 29, a.base).box(20, 34, 2, 3, b.base);
      else l.wide(31, [6, 7], a.base).bar(33, 17, 20, a.base).bar(33, 27, 30, a.base).bar(34, 18, 20, a.base).bar(34, 27, 29, a.base).text(20, 34, ["bb..bb", "bblbbb".slice(0, 6), "b.bb.b"], { b: b.base, l: b.light });
    } else if (kind === "tee") {
      fill(a.base); edge(a.dark); cuff = 3; l.wide(36, side ? [5, 5] : [7, 7], white.base, mid);
    } else if (kind === "jacket") {
      fill(a.base); edge(a.dark);
      if (!back && !side) { l.box(21, 31, 6, 11, white.base).bar(31, 20, 27, a.light).bar(32, 20, 20, a.light).bar(32, 27, 27, a.light).box(21, 36, 6, 1, b.base); l.set(20, 36, b.base); }
      if (back) l.bar(31, 18, 29, a.light).bar(35, 18, 29, b.base);
      if (side) l.box(20, 32, 2, 10, white.base).bar(31, 22, 28, a.light);
    } else if (kind === "dress") {
      fill(a.base); edge(a.dark); skirt = a; cuff = 3; sock = white;
      if (!side) l.wide(31, [5, 6], white.base).wide(33, [back ? 0 : 3], white.base).bar(38, 17, 30, b.base);
      else l.bar(31, 22, 28, white.base).bar(32, 21, 28, white.base).bar(38, 20, 29, b.base);
    } else {                                               // 浴衣
      fill(a.base); edge(a.dark); skirt = a;
      if (!side) for (const [x, y] of [[18, 35], [28, 34], [21, 41], [27, 40]]) l.tint(x, y, a.shine).tint(x + 1, y, a.light);
      if (!back && !side) for (let i = 0; i < 6; i++) l.bar(31 + i, 20 + i, 21 + i, white.base).bar(31 + i, 27 - (i < 3 ? i : 3), 28 - (i < 3 ? i : 3), white.base);
      for (let y = 37; y < 40; y++) l.wide(y, [shape[y - 31]], y === 38 ? b.light : b.base, mid);
      if (back) l.box(19, 35, 10, 5, b.base).box(23, 35, 2, 5, b.dark).bar(35, 20, 27, b.light);
    }
    return { torso: l, sleeve, cuff, pants, shoe, skirt, sock, mid };
  }
  /** 腿。step 是迈哪只脚，0 站着。 */
  function legs(q, wear, view, step) {
    const l = new Layer(), { pants, shoe, skirt, sock } = wear, bare = skirt ? q.skin : pants;
    const leg = (x, w, up, dim) => {
      l.box(x, 41, w, 6 - up, dim ? bare.dark : bare.base);
      if (sock) l.box(x, 43 - (up > 1), w, 3, dim ? sock.dark : sock.base);
      l.box(x - (view === "side"), 45 - up, w + (view === "side"), 2, dim ? shoe.dark : shoe.base);
    };
    if (view === "side") {
      if (!step) leg(22, 6, 0); else { leg(step > 0 ? 26 : 19, 5, 1, true); leg(step > 0 ? 19 : 26, 5, 0); }
    } else { leg(17, 5, step < 0 ? 2 : 0); leg(26, 5, step > 0 ? 2 : 0); }
    if (skirt) {
      const hem = view === "side" ? [5, 6, 7, 7] : [8, 9, 10, 10], mid = wear.mid, s = new Layer().wide(40, hem, skirt.base, mid);
      for (let y = 40; y < 44; y++) for (let x = mid - 10; x < mid + 10; x++) if ((x - mid + 40) % 4 === 1) s.tint(x, y, skirt.dark);
      l.skirt = s;
    }
    return l;
  }

  // ---------------------------------------------------------------- 拼一格
  const REST = { eyes: "open", mouth: "smile", blush: 1 };
  const HANDS = { rest: [[16, 34], [14, 37], [14, 41]] };
  const other = pts => pts.map(([x, y]) => [W - 1 - x, y]);
  /** pose：view、step、mood、left/right（胳膊折线）、head/body 位移、prop（最后画的东西）。 */
  function cell(q, r, pose) {
    const { view = "front", step = 0, head = [0, 0], body = 0 } = pose, out = new Layer(), mood = { ...REST, ...pose.mood };
    const back = view === "back", side = view === "side", wear = q.animal ? null : clothes(q, r, view), hx = head[0], hy = head[1] + body;
    const sleeve = q.animal ? q.skin : wear.sleeve, cuff = q.animal ? 0 : wear.cuff, hand = q.animal ? q.paw : q.skin, armLine = q.animal ? q.skin.line : sleeve.line;
    const arm = pts => out.add(limb(pts, sleeve, hand, cuff), armLine, 0, body);
    const hair = q.hair, hooded = r.top === "hood" || r.top === "bunnyhood";
    // 头后面的头发
    if (!q.animal && !back && !hooded) {
      if (r.hair === "twin") {
        const t = strandy(new Layer().runs(13, TAIL, hair.base), hair, -1);
        if (side) out.add(strandy(new Layer().runs(14, TAIL.map(([a, b]) => [a + 26, b + 27]), hair.base), hair, 1), hair.line, hx, hy); else out.add(t.both(), hair.line, hx, hy);
      } else if (r.hair === "pony") out.add(strandy(new Layer().runs(side ? 11 : 9, PONY.map(([a, b]) => side ? [a + 16, b + 16] : [a + 13, b + 12]), hair.base), hair, 1), hair.line, hx, hy);
      else if (!side) { const l = new Layer().wide(20, [14, 14, 14, ...NAPE[r.hair]], hair.dark); out.add(l, hair.line, hx, hy); }
      if (r.hair === "bun") out.add(strandy(side ? new Layer().runs(3, [[25, 29], [23, 31], [23, 31], [23, 31], [23, 31], [24, 30], [25, 29]], hair.base) : new Layer().runs(4, [[11, 14], [9, 16], [8, 17], [8, 17], [8, 17], [9, 16], [10, 15]], hair.base).both(), hair, 1), hair.line, hx, hy);
    }
    if (q.animal && !back) out.add(side ? new Layer().runs(30, [[36, 38], [36, 39], [36, 39], [35, 38], [34, 37], [32, 36], [30, 35], [29, 34]], q.skin.base) : new Layer().runs(31, [[36, 38], [36, 39], [36, 39], [35, 38], [34, 38], [33, 37], [31, 36], [29, 35]], q.skin.base), q.skin.line, 0, body);
    // 身体
    if (q.animal) animalBody(out, q, view, step, body);
    else {
      const low = legs(q, wear, view, step);
      out.add(low, wear.skirt ? q.skin.line : wear.pants.line);
      out.add(wear.torso, armLine, 0, body);
      if (low.skirt) out.add(low.skirt, wear.skirt.line, 0, body);
    }
    if (side && !pose.right) arm(step ? [[25, 34], [25 - step * 3, 38], [25 - step * 5, 40]] : [[25, 34], [25, 37], [24, 41]]);
    else if (!side) {
      const swing = step * 1, l = pose.left || HANDS.rest.map(([x, y], i) => [x, y - (i === 2 ? max(0, swing) * 2 : 0)]), rr = pose.right || other(HANDS.rest.map(([x, y], i) => [x, y - (i === 2 ? max(0, -swing) * 2 : 0)]));
      if (!pose.over) { arm(l); arm(rr); }
    }
    // 头
    if (back) {
      if (q.animal) { out.add(headAnimal(q, view, mood), q.skin.line, hx, hy); }
      else if (hooded) { hoodEars(out, q, r, true, hx, hy); out.add(hoodBack(q.cloth), q.cloth.line, hx, hy); }
      else {
        if (r.hair === "bun") out.add(strandy(new Layer().runs(4, [[11, 14], [9, 16], [8, 17], [8, 17], [8, 17], [9, 16], [10, 15]], hair.base).both(), hair, 1), hair.line, hx, hy);
        if (r.top !== "cap" && r.top !== "beret") out.add(tufts(hair, r, view), hair.line, hx, hy);
        out.add(hairBack(hair, r), hair.line, hx, hy);
        if (r.hair === "twin") { out.add(strandy(new Layer().runs(13, TAIL, hair.base), hair, -1).both(), hair.line, hx, hy); for (const x of [7, 36]) out.add(bow(x, 12, q.accent), q.accent.line, hx, hy); }
        if (r.hair === "pony") { out.add(strandy(new Layer().runs(13, PONY, hair.base), hair, 1), hair.line, hx, hy); out.add(bow(21, 12, q.accent), q.accent.line, hx, hy); }
      }
    } else if (q.animal) out.add(headAnimal(q, view, mood), q.skin.line, hx, hy);
    else {
      const face = side ? faceSide(q, mood) : faceFront(q, mood), top = side ? hairSide(hair, r) : bangsFront(hair, r);
      if (!side) face.add(features(q, mood));
      for (let x = 0; x < W; x++) for (let y = 12; y < 27; y++) if (top.at(x, y) && !top.at(x, y + 1) && face.at(x, y + 1) === q.skin.base) face.set(x, y + 1, q.skin.dark);
      if (!side && !hooded) { const e = new Layer().box(10, 21, 2, 4, q.skin.base).set(11, 22, q.skin.dark); if (r.hair === "short" && r.bangs === "none") out.add(e.both(), q.skin.line, hx, hy); }
      out.add(face, q.skin.line, hx, hy);
      if (r.glass) out.add(side ? new Layer().text(11, 19, GLASS, q.lens).bar(22, 18, 26, q.lens.g) : new Layer().text(14, 19, GLASS, q.lens).text(27, 19, GLASS, q.lens).bar(22, 21, 26, q.lens.g), 0, hx, hy);
      if (hooded) {
        const inner = side ? new Layer() : top;
        if (side) { const s = hairSide(hair, { ...r, hair: "short" }); for (let y = 0; y < H; y++) for (let x = 23; x < W; x++) s.set(x, y, 0); inner.add(s); }
        out.add(inner, hair.line, hx, hy);
        hoodEars(out, q, r, false, hx, hy, side);
        out.add(side ? hoodSide(q.cloth) : hoodFront(q.cloth), q.cloth.line, hx, hy);
      } else {
        if (r.top !== "cap" && r.top !== "beret") out.add(tufts(hair, r, view), hair.line, hx, hy);
        out.add(top, hair.line, hx, hy);
        if (r.hair === "twin") { if (side) out.add(bow(34, 12, q.accent), q.accent.line, hx, hy); else for (const x of [7, 36]) out.add(bow(x, 12, q.accent), q.accent.line, hx, hy); }
        if (r.hair === "pony" && side) out.add(bow(34, 10, q.accent), q.accent.line, hx, hy);
      }
    }
    if (!q.animal && !hooded) headwear(out, q, r, view, hx, hy);
    if (pose.over) { if (pose.left) arm(pose.left); if (pose.right) arm(pose.right); }
    if (pose.prop) pose.prop(out, q, body);
    return out;
  }
  function hoodEars(out, q, r, back, hx, hy, side) {
    const kind = r.top === "hood" ? "cat" : "bunny";
    out.add(side ? earSide(kind, q.cloth, q.accent.base) : ears(kind, q.cloth, q.accent.base, back, 1), q.cloth.line, hx, hy + (kind === "cat" ? -1 : 0));
  }
  function headwear(out, q, r, view, hx, hy) {
    const side = view === "side", back = view === "back", t = r.top, put = (l, line) => out.add(l, line, hx, hy);
    if (EARS[t]) put(side ? earSide(t, q.hair, q.inner) : ears(t, q.hair, q.inner, back, 1), q.hair.line);
    else if (t === "cap") put(side ? capSide(q.cloth) : back ? capBack(q.cloth, q.accent) : capFront(q.cloth, q.accent), q.cloth.line);
    else if (t === "phones") put(phones(q.accent, view), q.accent.line);
    else if (t === "beret") put(beret(q.cloth, view), q.cloth.line);
    else if (t === "bow") put(new Layer().text(back ? 11 : side ? 24 : 28, 6, ["ll...ll", "lbbdbbl", "bbbdbbb", "bb.d.bb"], { l: q.accent.light, b: q.accent.base, d: q.accent.dark }), q.accent.line);
    else if (t === "pin" && !back) put(new Layer().text(side ? 20 : 31, 15, ["aa..", ".aaa", "aa.."], { a: q.accent.base }), 0);
  }

  // ---------------------------------------------------------------- 动物：猫、狗、熊、兔用同一个身子
  function headAnimal(q, view, mood) {
    const l = new Layer(), f = q.skin, side = view === "side", back = view === "back";
    const e = side ? earSide(q.animal, f, q.inner) : ears(q.animal, f, q.inner, back, 0), head = new Layer();
    if (side) {
      head.runs(9, [[18, 30], [15, 33], [13, 35], [12, 36], [11, 37], [11, 37], [10, 38], [10, 38], [10, 38], [10, 38], [10, 38], [10, 38], [10, 38], [9, 38], [9, 38], [9, 38], [10, 37], [12, 35], [15, 32]], f.base);
      for (let y = 9; y < 31; y++) { let x = 47; while (x > 20 && !head.at(x, y)) x--; head.tint(x, y, f.dark); }
    } else {
      head.wide(9, [7, 10, 12, 13, 14, 14, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 14, 14, 13, 11, 8], f.base);
      head.wide(28, [11, 8], f.dark).wide(28, [8], f.base);
    }
    if (back) { head.bar(11, 20, 21, f.dark).bar(11, 26, 27, f.dark).bar(13, 22, 25, f.dark); }
    else if (q.patch) { if (side) head.runs(9, [[22, 29], [22, 31], [23, 32], [24, 32]], q.patch); else head.runs(9, [[25, 30], [25, 33], [26, 35], [27, 36], [28, 37], [30, 37]], q.patch); }
    if (back && q.patch) head.runs(9, [[17, 22], [14, 22], [12, 21], [11, 20], [10, 19], [10, 17]], q.patch);
    l.add(e, f.line).add(head, f.line);
    if (!back) { if (side) { const s = faceSide(q, mood), only = new Layer(); for (let i = 0; i < s.d.length; i++) if (s.d[i] !== f.base && s.d[i] !== f.dark) only.d[i] = s.d[i]; l.add(only, 0, 0, 0); } else l.add(features(q, mood), 0, 0, 0); }
    return l;
  }
  function animalBody(out, q, view, step, body) {
    const f = q.skin, side = view === "side", l = new Layer(), leg = new Layer();
    if (side) { if (step) leg.box(step > 0 ? 26 : 19, 42, 5, 4, f.dark).box(step > 0 ? 18 : 25, 42, 6, 5, f.base); else leg.box(20, 42, 9, 5, f.base); }
    else leg.box(17, 42, 5, step < 0 ? 3 : 5, f.base).box(26, 42, 5, step > 0 ? 3 : 5, f.base);
    out.add(leg, f.line);
    l.wide(31, side ? [4, 6, 6, 7, 7, 7, 7, 7, 7, 7, 7, 6] : [5, 7, 8, 8, 9, 9, 9, 9, 9, 9, 9, 8], f.base, side ? 25 : MID);
    for (let y = 32; y < 43; y++) l.tint((side ? 25 : MID) + 7, y, f.dark);
    if (view === "back") l.runs(34, [[23, 24], [22, 25], [22, 25], [22, 25], [22, 25], [22, 25], [22, 25], [22, 25]], f.dark);
    out.add(l, f.line, 0, body);
    const s = new Layer(), a = q.accent;                   // 围巾
    s.wide(30, side ? [8, 9, 9, 8] : [10, 11, 11, 10], a.base, side ? 24 : MID).wide(33, side ? [8] : [10], a.dark, side ? 24 : MID).wide(31, side ? [9] : [11], a.light, side ? 24 : MID);
    if (view === "front") s.box(28, 33, 4, 5, a.base).box(31, 33, 1, 5, a.dark).bar(37, 28, 31, a.light);
    if (view === "back") s.box(16, 33, 4, 6, a.base).box(16, 33, 1, 6, a.dark).bar(38, 16, 19, a.light);
    out.add(s, a.line, 0, body);
  }

  // ---------------------------------------------------------------- 十二行
  const heartRows = [["pp.pp", "ppppp", ".ppp.", "..p.."], ["ww..pp.", "wpp.ppp", "ppppppp", ".ppppp.", "..ppp..", "...p..."], [".ww...pp.", "wwpp.pppp", "wpppppppp", "ppppppppp", ".ppppppp.", "..ppppp..", "...ppp...", "....p...."]];
  const stick = (x, y, tilt, up = 11) => (out, q) => {
    const l = new Layer(), glow = q.glow;
    for (let i = 0; i < up; i++) { const px = x + round(tilt * i / 4); l.box(px, y - i, 3, 1, i < 2 ? q.dark.base : glow.base); if (i > 1) l.set(px + 1, y - i, WHITE); }
    out.add(l, glow.dark);
  };
  function bucket(out, q, body) {
    const l = new Layer(), corn = hex("#ffe9a8"), corn2 = hex("#f3c45f"), red = hex("#df4a43"), shade = hex("#b5323b");
    l.text(15, 32 + body, ["..cc.ccc..", ".cccycccc.", "ccyccccycc"], { c: corn, y: corn2 });
    for (let j = 0; j < 8; j++) for (let x = 15 + (j > 4); x < 25 - (j > 4); x++) l.set(x, 35 + j + body, (x - 15 >> 1) % 2 ? WHITE : x > 22 ? shade : red);
    out.add(l, hex("#5a2430"));
  }
  /** 每行三格。顺序：前、左、右、后、大笑、鼓掌、打call、比心、爆米花、震惊、不敢看、哭。 */
  function poses(q) {
    const walk = view => [-1, 0, 1].map(step => ({ view, step, body: step ? -1 : 0 }));
    const glad = { eyes: "happy", mouth: "laugh", blush: 2 }, up = (dx, dy) => [[15, 33], [9, 31], [7 + dx, 22 + dy]];
    return [
      walk("front"), walk("side"), null, walk("back"),
      [0, 1, 2].map(i => ({ mood: glad, body: -i, head: [0, i === 1 ? 1 : 0], over: true, left: [[16, 34], [13, 38], [20, 38]], right: other([[16, 34], [13, 37], [15, 35 - i]]) })),
      [0, 1, 2].map(i => ({ mood: glad, body: i === 2 ? -1 : 0, over: true, left: [[16, 34], [13, 37], [17 + i * 2, 34 - (i > 0)]], right: other([[16, 34], [13, 37], [17 + i * 2, 34 - (i > 0)]]) })),
      [-1, 0, 1].map(i => ({ view: "back", head: [i, 0], body: i ? 0 : -1, left: up(i, i ? 0 : -2), right: other(up(-i, i ? 0 : -2)), prop: (out, c) => { stick(5 + i, i ? 20 : 18, i * 1.3)(out, c); stick(40 + i, i ? 20 : 18, i * 1.3)(out, c); } })),
      [0, 1, 2].map(i => ({ mood: { eyes: "happy", mouth: "smile", blush: 2 }, body: i ? -1 : 0, over: true, left: [[16, 34], [13, 38], [18 - (i > 1), 37 - i]], right: other([[16, 34], [13, 38], [18 - (i > 1), 37 - i]]),
        prop: (out, c, b) => { const l = new Layer(), w = heartRows[i][0].length; l.text(MID - (w >> 1), 38 - heartRows[i].length - (i > 1) + b, heartRows[i], { p: hex("#ff6f91"), w: hex("#ffd3de") }); out.add(l, hex("#a82f58")); } })),
      [0, 1, 2].map(i => ({ mood: i === 2 ? { eyes: "happy", mouth: "o", blush: 2 } : { eyes: i ? "half" : "open", mouth: "chew", blush: 1 }, over: false, left: [[16, 34], [13, 37], [15, 40]], right: other([[16, 34], [13, 37 - i], [18, 38]]),
        prop: (out, c, b) => { bucket(out, c, b); out.add(limb(other([[17, 35], [13, 37 - i * 2], [[21, 33], [18, 31], [20, 30]][i]]), q.animal ? q.skin : c.sleeve || c.cloth, q.animal ? q.paw : c.skin), (q.animal ? q.skin : c.cloth).line); } })),
      [0, 1, 2].map(i => ({ mood: { eyes: "shock", mouth: "big", blush: 0 }, body: i ? 0 : -1, head: [i ? i * 2 - 3 : 0, i ? 0 : -1], over: true, left: [[16, 34], [11, 33], [10, 27 - (i ? 0 : 2)]], right: other([[16, 34], [11, 33], [10, 27 - (i ? 0 : 2)]]) })),
      [0, 1, 2].map(i => ({ mood: { eyes: i === 2 ? "open" : "tight", mouth: "wavy", blush: 1 }, body: 1, head: [i === 1 ? 1 : 0, 0], over: true, left: [[16, 34], [12, 32], [17, i === 2 ? 28 : 24]], right: other([[16, 34], [12, 32], [17, 24]]) })),
      [0, 1, 2].map(i => ({ mood: { eyes: "sleep", mouth: "wavy", blush: 2, tears: i }, body: i === 1 ? 1 : 0, over: true, left: [[16, 34], [12, 33], [i === 0 ? 16 : 14, i === 0 ? 25 : 30]], right: other([[16, 34], [12, 33], [i === 2 ? 16 : 14, i === 2 ? 25 : 30]]) })),
    ];
  }

  /** 自带形象多画三格，不进导出的图：被摸头眯起眼、眨眼、打盹。 */
  const extras = () => [
    { mood: { eyes: "melt", mouth: "smile", blush: 2 }, body: 1, over: true, left: [[16, 34], [13, 38], [18, 39]], right: other([[16, 34], [13, 38], [18, 39]]) },
    { mood: { eyes: "sleep", mouth: "smile", blush: 1 } }, { mood: { eyes: "sleep", mouth: "o", blush: 1 }, body: 1, head: [1, 1] },
  ];

  // ---------------------------------------------------------------- 配方
  const HAIRS = { short: "短发", bob: "波波头", long: "长发", twin: "双马尾", pony: "马尾", bun: "丸子头", fluffy: "蓬蓬头" };
  const FRINGE = { soft: "斜刘海", straight: "齐刘海", messy: "碎刘海", part: "中分", none: "露额头" };
  const TOPS = { "": "不戴", cat: "猫耳", fox: "狐耳", bunny: "兔耳", bear: "熊耳", hood: "猫耳兜帽", bunnyhood: "兔耳兜帽", cap: "鸭舌帽", phones: "耳机", beret: "贝雷帽", bow: "蝴蝶结", pin: "发卡" };
  const WEAR = { hoodie: "帽衫", sailor: "水手服", tee: "条纹T恤", jacket: "外套", dress: "连衣裙", yukata: "浴衣" };
  const BODY = { "": "人", cat: "猫", bear: "熊", bunny: "兔子", fox: "狐狸" };
  const SKINS = ["#ffe6d8", "#fbd3bb", "#e9b08d", "#b97a58", "#8a5540"];

  /** 自带的八个。hue 只管衣服和饰品的颜色。 */
  const PRESETS = {
    cat: { hair: "short", bangs: "soft", top: "hood", wear: "hoodie", hairColor: "#7a4e3b", eye: "#c9772f", clothSoft: true },
    megane: { hair: "short", bangs: "messy", glass: true, wear: "jacket", hairColor: "#3a3f5c", eye: "#4b7fc9" },
    mochi: { body: "cat", hairColor: "#fbf6ee", patch: "#f3b670", eye: "#3f8f7a" },
    phones: { hair: "short", bangs: "messy", top: "phones", wear: "hoodie", hairColor: "#b9bccd", eye: "#3f9d8c" },
    twin: { hair: "twin", bangs: "straight", wear: "sailor", hairColor: "#6b4a86", eye: "#b1488f" },
    bunny: { hair: "bob", bangs: "soft", top: "bunnyhood", wear: "hoodie", hairColor: "#9a7660", eye: "#5b7fd0", clothSoft: true },
    fox: { hair: "long", bangs: "part", top: "fox", wear: "yukata", hairColor: "#e08a45", eye: "#c2602c" },
    cap: { hair: "fluffy", bangs: "none", top: "cap", wear: "tee", hairColor: "#4a3a3a", eye: "#5d8a3c", skin: "#f3c7a6" },
  };
  function preset(kind, hue) {
    const p = PRESETS[kind];
    return { body: "", hair: "short", bangs: "soft", top: "", glass: false, wear: "hoodie", skin: SKINS[0], ...p, cloth: p.clothSoft ? hslHex(hue, .5, .88) : hslHex(hue, .5, .56), accent: hslHex(p.clothSoft ? hue : (hue + 180) % 360, .72, p.clothSoft ? .66 : .7) };
  }
  function colors(r) {
    const animal = r.body || "", skin = ramp(animal ? r.hairColor : r.skin), cloth = ramp(r.cloth), accent = ramp(r.accent);
    if (!animal) { const [l, c, h] = toLch(r.skin); skin.dark = lch(l * .89, c * 1.75 + .02, h - 14); skin.line = lch(l * .47, .075, 25); }
    return { animal, skin, hair: ramp(r.hairColor), eye: ramp(r.eye), cloth, accent, white: ramp("#f7f6fb"), dark: ramp("#3c3a52"), pants: ramp("#4a4c6b"), shoe: ramp("#e8e3ea"), glow: ramp(r.accent), paw: animal ? { base: ramp(r.hairColor).light } : null,
      patch: r.patch ? hex(r.patch) : 0, lens: { g: hex("#c98b4b"), w: hex("#eaf6ff") }, inner: hex("#ffb3b8"), lash: hex("#33243a"), lip: hex("#9c4a4d"), tongue: hex("#8e2f45"), tongue2: hex("#f28b96"), blush: hex("#ff9f9b"), tear: hex("#7cc7ff") };
  }
  // 调色时衣柜同时展示八张脸。只画正面中帧，避免每个滑块事件重做 288 帧。
  function portrait(r) {
    const q = colors(r);
    if (!q.animal) q.sleeve = clothes(q, r, "front").sleeve;
    return cell(q,r,poses(q)[0][1]).d;
  }
  /** 画出整张，返回 144×576 的 ImageData 像素（Uint32，小端 RGBA）。more 时最下面多一行，只给本机用。 */
  function build(r, more = false) {
    const q = colors(r), rows = poses(q);
    if (more) rows.push(extras());
    const sheet = new Uint32Array(W * 3 * H * rows.length);
    if (!q.animal) q.sleeve = clothes(q, r, "front").sleeve;
    rows.forEach((row, j) => {
      const cells = j === 2 ? rows[1].map((p, i) => cell(q, r, rows[1][2 - i]).flip()) : row.map(p => cell(q, r, p));
      cells.forEach((c, i) => { for (let y = 0; y < H; y++) sheet.set(c.d.subarray(y * W, y * W + W), (j * H + y) * W * 3 + i * W); });
    });
    return { w: W * 3, h: H * rows.length, rows: rows.length, d: sheet };
  }

  global.YqkDoll = { W, H, build, portrait, preset, PRESETS, HAIRS, FRINGE, TOPS, WEAR, BODY, SKINS, hslHex };
})(typeof window !== "undefined" ? window : globalThis);
