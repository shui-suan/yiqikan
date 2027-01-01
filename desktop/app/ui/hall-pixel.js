/* 像素影厅：墙、幕布、沙发、小人的打光，还有飘出来的小玩意。
 *
 * 所有东西先画在「画格」上，一格等于 P 个屏幕像素。P 是整数，所以每个点一样大，边缘不糊。
 * 墙、幕布、座椅和摆设用细一档的格子（grain），一格也是整数个屏幕像素，和高清小人身上的点差不多大。
 * 明暗按点算：底色 ×（环境光 + 银幕颜色 × 远近），远近用 4×4 抖动分级，影片一变整个厅跟着变。
 * 小人每次只画一整格，外沿按银幕的颜色勾一道光。这里不认识房间，也不管动作从哪来。
 */
(function (global) {
  "use strict";
  const { abs, min, max, round, floor, ceil, sin, cos, exp, hypot, PI } = Math;
  const clamp = (v, a, b) => max(a, min(b, v)), lerp = (a, b, k) => a + (b - a) * k;
  const ease = k => { k = clamp(k, 0, 1); return k * k * (3 - 2 * k); };
  const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5].map(v => (v + .5) / 16);
  const hex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
  const pack = c => (255 << 24 | c[2] << 16 | c[1] << 8 | c[0]) >>> 0;
  function canvas(w, h) { const c = document.createElement("canvas"); c.width = max(1, w); c.height = max(1, h); return c; }

  /** 一格占几个屏幕像素、座位隔几格。人多了先缩小，再把座位挤一挤。w、h 是屏幕像素。窗口越大，小人占的比例越小，把地方留给画面。 */
  function fit(w, h, n) {
    let p = clamp(floor((h + 210) / 300), 1, 16);
    while (p > 1 && n * 34 * p > w * .94) p--;
    return { p, pitch: clamp(floor(w * .94 / p / max(1, n)), 26, 46) };
  }
  /** 坐后排时，银幕下沿到地面灯带之间留几格：刚好坐得下一排人，头顶不进画面。 */
  const FOOT = 48;

  // ---------------------------------------------------------------- 用字符画的小图
  const INK = "#2b1f33";
  const art = {};
  function icon(name, rows, map) {
    const w = max(...rows.map(r => r.length)), c = canvas(w, rows.length), g = c.getContext("2d");
    rows.forEach((row, y) => [...row].forEach((ch, x) => { if (map[ch]) { g.fillStyle = map[ch]; g.fillRect(x, y, 1, 1); } }));
    return (art[name] = c);
  }
  /** 外面描一圈深色边，在什么画面上都看得清。 */
  function outline(c, color = INK) {
    const o = canvas(c.width + 2, c.height + 2), g = o.getContext("2d");
    for (const [x, y] of [[0, 1], [2, 1], [1, 0], [1, 2]]) g.drawImage(c, x, y);
    g.globalCompositeOperation = "source-in"; g.fillStyle = color; g.fillRect(0, 0, o.width, o.height);
    g.globalCompositeOperation = "source-over"; g.drawImage(c, 1, 1);
    return o;
  }
  const PINK = { p: "#ff6f91", w: "#ffd9e2", d: "#d9446f" };
  icon("heart0", [".p.p.", "pwppp", "ppppp", ".ppd.", "..d.."], PINK);
  icon("heart1", [".pp.pp.", "pwwpppp", "pwppppp", "ppppppd", ".ppppd.", "..ppd..", "...d..."], PINK);
  icon("heart2", ["..pp...pp..", ".pwwp.pppp.", "pwwpppppppp", "pwppppppppp", "pppppppppdd", ".ppppppppd.", "..ppppppd..", "...ppppd...", "....ppd....", ".....d....."], PINK);
  icon("corn0", [".ww.", "wwwy", "ywww", ".yw."], { w: "#fff3d0", y: "#f0c566" });
  icon("corn1", ["..ww.", "wwwww", "wwyww", ".yww.", "..w.."], { w: "#fff6da", y: "#e9b955" });
  icon("tear", [".b.", "bbb", "bwb", ".b."], { b: "#6cc4ff", w: "#e4f6ff" });
  icon("star", ["..w..", "..w..", "wwwww", "..w..", "..w.."], { w: "#ffe9a8" });
  icon("dot", ["ww", "ww"], { w: "#ffe9a8" });
  icon("z", ["wwwww", "...w.", "..w..", ".w...", "wwwww"], { w: "#cfe0ff" });
  icon("note", ["..nnn", "..n.n", "..n.n", "..n..", "nnn..", "nnn.."], { n: "#ffd36b" });
  icon("bang", ["yyyy", "yyyy", "yyyy", "yyyy", ".yy.", ".yy.", ".yy.", "....", ".yy.", ".yy."], { y: "#ffdf5e" });
  icon("sweat", ["..b", ".bb", "bbb", "bwb", ".b."], { b: "#7fccff", w: "#ffffff" });
  // 表情泡里的图：只画了四个朝向的形象，做动作时靠它说明在干什么
  const FACE = { L: "#3a2740", r: "#c8405a", t: "#ff9aa8", b: "#5cb8ff", w: "#ffffff", p: "#ff6f91", y: "#ffd35c", o: "#e4574c", c: "#fff0c4", g: "#58d6a4", v: "#ff7fb0", k: "#8a6a4c", s: "#ffd9c4" };
  icon("laugh", [".LL.....LL.", "L..L...L..L", "...........", "..LLLLLLL..", "..LrrrrrL..", "...LtttL...", "....LLL...."], FACE);
  icon("clap", ["....y......", ".y..y..y...", "..y...y....", "...ss.ss...", "..sssssss..", ".sssssssss.", ".sssssssss.", "..sssssss..", "...LL.LL..."], FACE);
  icon("cheer", ["g.........v", "gg.......vv", ".gg.....vv.", "..gg...vv..", "...gg.vv...", "....L.L....", "....LLL....", "...ss.ss..."], FACE);
  icon("heart", ["..pp...pp..", ".pwpp.pppp.", ".pwppppppp.", ".ppppppppp.", "..ppppppp..", "...ppppp...", "....ppp....", ".....p....."], FACE);
  icon("popcorn", ["...cc.cc...", "..ccyccycc.", "..cyccyccc.", "..owwoowwo.", "..owwoowwo.", "...wwoowwo.", "...wwoowwo.", "...wwoowwo."], FACE);
  icon("shock", ["....oo.oo..", "....oo.oo..", "....oo.oo..", "....oo.oo..", "....oo.oo..", "...........", "....oo.oo..", "....oo.oo.."], FACE);
  icon("hide", ["LL.......LL", "..LL...LL..", "....L.L....", "..LL...LL..", "LL.......LL", "...........", "...L.L.L...", "..L.L.L.L.."], FACE);
  icon("cry", ["LLLL...LLLL", ".LL.....LL.", ".bb.....bb.", ".bb.LLL.bb.", ".bbL...Lbb.", ".bb.....bb.", "..b.....b.."], FACE);
  icon("wave", ["....s.s....", "..s.s.s.s..", "..s.s.s.s..", "..sssssss..", "s.sssssss..", "ssssssss...", ".sssssss...", "...sssss..."], FACE);
  icon("remote", ["..LL.......", "..LLLL.....", "..LLLLLL...", "..LLLLLLLL.", "..LLLLLLLL.", "..LLLLLL...", "..LLLL.....", "..LL......."], FACE);
  const bubble = new Map();
  /** 表情泡，和 RPG 里的一样。side 为 1 放在头的右边，-1 放在左边，尖角朝着头；不给就放在头顶。 */
  function balloon(id, side = 0) {
    const key = id + side;
    if (bubble.has(key)) return bubble.get(key);
    const c = canvas(19, 19), g = c.getContext("2d"), face = art[id] || art.shock, box = (x, y, w, h, f) => { g.fillStyle = f; g.fillRect(x, y, w, h); };
    box(2, 0, 15, 15, INK); box(1, 1, 17, 13, INK); box(0, 2, 19, 11, INK);
    box(2, 1, 15, 13, "#fffaf0"); box(1, 2, 17, 11, "#fffaf0"); box(2, 13, 15, 1, "#e3d5cf");
    if (!side) { box(7, 14, 5, 1, "#fffaf0"); box(6, 15, 7, 1, INK); box(7, 15, 5, 1, "#fffaf0"); box(7, 16, 5, 1, INK); box(8, 16, 3, 1, "#fffaf0"); box(8, 17, 3, 1, INK); box(9, 17, 1, 1, "#fffaf0"); box(9, 18, 1, 1, INK); }
    else [[3, 5], [2, 4], [1, 3], [0, 2]].forEach(([x, w], i) => { const at = side > 0 ? x : 19 - x - w; box(at, 14 + i, w, 1, INK); if (i < 3) box(side > 0 ? x + 1 : at, 14 + i, w - 1 - (i > 0), 1, "#fffaf0"); });
    g.drawImage(face, 4, round(7 - face.height / 2));
    bubble.set(key, c);
    return c;
  }

  const ready = new Map();
  /** 描好边的小图。给了颜色就整个染成那个颜色。 */
  function sprite(name, color) {
    const key = name + (color ? color.map(v => v >> 4).join() : "");
    if (ready.has(key)) return ready.get(key);
    let c = art[name];
    if (color) { c = canvas(c.width, c.height); const g = c.getContext("2d"); g.drawImage(art[name], 0, 0); g.globalCompositeOperation = "source-in"; g.fillStyle = "rgb(" + color.map(v => v | 0).join() + ")"; g.fillRect(0, 0, c.width, c.height); }
    c = outline(c);
    ready.set(key, c);
    return c;
  }

  // 点阵字：宋体 16 号自带点阵，一个半透明的点都没有，整数倍放大多少都不糊
  const words = new Map(), GLYPH = 16;
  function text(value, color, size = GLYPH) {
    const key = value + "|" + color + "|" + size;
    if (words.has(key)) return words.get(key);
    if (words.size > 160) words.clear();
    const probe = canvas(1, 1).getContext("2d"), font = size + 'px SimSun, NSimSun, "MS Gothic", "Microsoft YaHei", sans-serif';
    probe.font = font;
    const w = ceil(probe.measureText(value).width) + 1, c = canvas(w, size + 3), g = c.getContext("2d", { willReadFrequently: true });
    g.font = font; g.textBaseline = "alphabetic"; g.fillStyle = "#fff";
    g.fillText(value, 0, size); g.fillText(value, 1, size);                 // 横着错开一格，笔画粗一点
    const data = g.getImageData(0, 0, w, size + 3), [r, gg, b] = Array.isArray(color) ? color : hex(color);
    for (let i = 0; i < data.data.length; i += 4) { const on = data.data[i + 3] > 105, y = floor(i / 4 / w) / (size + 2), k = 1.12 - y * .3; data.data.set(on ? [min(255, r * k), min(255, gg * k), min(255, b * k), 255] : [0, 0, 0, 0], i); }
    g.putImageData(data, 0, 0);
    const done = outline(c, "#2a1730");
    words.set(key, done);
    return done;
  }

  // ---------------------------------------------------------------- 打光
  /** 哪些点会被银幕勾亮：头顶最亮，两边次之，往下渐弱。 */
  function rimOf(d, w, h) {
    const rim = new Uint8Array(w * h), on = (x, y) => x >= 0 && y >= 0 && x < w && y < h && d[y * w + x] >>> 24 > 127;
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (on(x, y)) {
      const up = !on(x, y - 1), side = !on(x - 1, y) || !on(x + 1, y), low = clamp(1.15 - y / h, .1, 1);
      rim[y * w + x] = up ? 255 * clamp(1.35 - y / h, .3, 1) : side ? 190 * low : !on(x, y - 2) ? 110 * low : 0;
    }
    return rim;
  }
  /** 一格小图上光。src 是 { w, h, d, rim }，结果写进 out（同样大小的画布，带缓存）。 */
  function relight(src, out, amb, rim, power) {
    const q = v => round(v * 48), key = [src.id, q(amb[0]), q(amb[1]), q(amb[2]), rim[0] >> 3, rim[1] >> 3, rim[2] >> 3, q(power)].join();
    if (out.key === key) return out.c;
    if (!out.c || out.c.width !== src.w || out.c.height !== src.h) {
      out.c = canvas(src.w, src.h); out.g = out.c.getContext("2d");
      out.img = out.g.createImageData(src.w, src.h); out.px = new Uint32Array(out.img.data.buffer);
    }
    out.key = key;
    const ar = amb[0] * 256, ag = amb[1] * 256, ab = amb[2] * 256, d = src.d, o = out.px;
    for (let i = 0; i < d.length; i++) {
      const c = d[i];
      if (c < 0x1000000) { o[i] = 0; continue; }
      let r = min(255, (c & 255) * ar >> 8), g = min(255, (c >> 8 & 255) * ag >> 8), b = min(255, (c >> 16 & 255) * ab >> 8);
      if (src.rim[i]) { const k = src.rim[i] / 255 * power; r += (rim[0] - r) * k; g += (rim[1] - g) * k; b += (rim[2] - b) * k; }
      o[i] = c & 0xff000000 | b << 16 | g << 8 | r;
    }
    out.g.putImageData(out.img, 0, 0);
    return out.c;
  }
  let ids = 0;
  const part = (d, w, h) => ({ id: ++ids, w, h, d, rim: rimOf(d, w, h) });
  const partOf = c => part(new Uint32Array(c.getContext("2d").getImageData(0, 0, c.width, c.height).data.buffer), c.width, c.height);

  // ---------------------------------------------------------------- 影厅
  // 布景自己有一套格子，比画格细一档，和高清小人身上的点差不多大。窗口小的时候两种一样大。
  const grain = p => p < 3 ? p : max(2, round(p * 45 / 63));
  const VELVET = ["#2c0b1c", "#471125", "#66182d", "#872236", "#a73141", "#c5494e", "#de7065"].map(hex), GOLD = ["#6b4322", "#a8713a", "#dca552", "#ffdf94"].map(hex);
  const WOOD = ["#26131a", "#4a2a20", "#6e4229", "#925b36", "#b67b48", "#dba667"];
  /** 固定的乱数：同样的格子每次都一样，木纹和褶子才不会一重画就变。 */
  const grit = (a, b = 0) => { const v = sin(a * 127.1 + b * 311.7) * 43758.5453; return v - floor(v); };
  const sheet = (w, h, draw) => { const c = canvas(w, h), g = c.getContext("2d", { willReadFrequently: true }); draw((x, y, bw, bh, f) => { g.fillStyle = f; g.fillRect(x, y, bw, bh); }, g); return c; };
  const stamp = (rows, map, x = 0, y = 0) => box => rows.forEach((row, j) => [...row].forEach((ch, i) => { if (map[ch]) box(x + i, y + j, 1, 1, map[ch]); }));

  /** 墙纸：两种深浅的宽条，条上错着排小花。 */
  const PAPER = sheet(28, 32, box => {
    box(0, 0, 28, 32, "#56304c"); box(0, 0, 14, 32, "#5c3551"); box(0, 0, 1, 32, "#4b2943"); box(1, 0, 1, 32, "#664059"); box(13, 0, 1, 32, "#664059"); box(14, 0, 1, 32, "#4b2943");
    const bloom = ["....a....", "...aba...", ".a.aba.a.", "aba.a.aba", ".ab.a.ba.", "..abaaa..", "...aba...", "....a....", "...aaa...", "....a...."];
    stamp(bloom, { a: "#6c435a", b: "#7f5567" }, 3, 3)(box); stamp(bloom, { a: "#663d54", b: "#744b5f" }, 17, 19)(box);
  });
  /** 地毯：斜格子只点出来，不画实线，交叉处一朵小花。 */
  const RUG = sheet(36, 20, box => {
    box(0, 0, 36, 20, "#642a43");
    for (let x = 0; x < 36; x++) for (const y of [x * 20 / 36, 20 - x * 20 / 36]) if (x % 2) box(x, floor(y) % 20, 1, 1, "#76374d");
    const rose = ["..a..", ".aba.", "abcba", ".aba.", "..a.."];
    for (const [x, y] of [[-2, -2], [34, -2], [-2, 18], [34, 18], [16, 8]]) stamp(rose, { a: "#74364c", b: "#874657", c: "#a7645f" }, x, y)(box);
    for (const [x, y] of [[18, 0], [0, 10]]) { box(x, y, 1, 1, "#8a4656"); box(x - 1, y, 1, 1, "#73344b"); box(x + 1, y, 1, 1, "#73344b"); }
  });
  /** 小圆桌上的台灯：百褶灯罩、黄铜灯座，旁边一只杯子，桌下搁两本书。 */
  const LAMP = sheet(26, 40, box => {
    const S = ["#d99a50", "#f0bb6c", "#ffd88c", "#ffebb4", "#fff8da"];
    for (let y = 0; y < 14; y++) {
      const half = 5.5 + y * .42 + (y > 10 ? .4 : 0), l = round(12 - half), r = round(12 + half);
      for (let x = l; x <= r; x++) {
        const u = abs(x - 12 + .5) / half, fan = ((x - 11.5) / half + 1) * 4.5, pleat = fan - floor(fan) < .34;
        box(x, y + 1, 1, 1, S[clamp(round(3.9 - u * 2.1 - abs(y - 9) * .09 - (pleat ? 1 : 0) - (x > 12 ? .35 : 0)), 0, 4)]);
      }
      if (!y) box(l + 1, 1, r - l - 1, 1, "#e0a457");
      if (y === 13) { box(l, 14, r - l + 1, 1, "#c98742"); box(l + 2, 14, 8, 1, "#eebb6a"); }
    }
    box(11, 0, 3, 1, "#e9b45e"); box(12, 0, 1, 1, "#fff0bf");
    stamp(["..ghg..", "...gG..", "..ghgG.", ".ghhgGG", ".ghggGG", "..ggGG.", "...gG..", "..ghgG.", ".ghhggGG"], { h: "#ffe09a", g: "#c99147", G: "#8a5a2c" }, 9, 15)(box);
    // 桌子
    box(1, 24, 24, 1, "#dba667"); box(0, 25, 26, 1, "#b67b48"); box(1, 26, 24, 1, "#6e4229"); box(4, 24, 9, 1, "#f0c588");
    box(3, 27, 20, 4, "#925b36"); box(3, 27, 20, 1, "#5a3423"); box(4, 28, 18, 1, "#a66d41"); box(12, 29, 2, 1, "#ffdf94"); box(3, 30, 20, 1, "#6e4229");
    for (const [x, d] of [[3, 1], [21, -1]]) { box(x, 31, 2, 9, "#7d4b2e"); box(x + (d > 0 ? 0 : 1), 31, 1, 9, d > 0 ? "#925b36" : "#57321f"); box(x + d, 38, 2, 2, "#6e4229"); }
    box(5, 36, 16, 1, "#925b36"); box(5, 37, 16, 1, "#57321f");
    box(7, 33, 9, 1, "#5f8f93"); box(7, 34, 9, 2, "#3f6a76"); box(8, 34, 1, 2, "#d9c9a4"); box(9, 32, 8, 1, "#d06a55"); box(15, 33, 2, 1, "#a8473f");
    // 杯子，冒一缕热气
    stamp(["..w.", ".w..", "..w.", "....", "mmmm.", "mnnmM", "mnnmM", ".mmM."], { w: "rgba(255,236,210,.5)", m: "#f2e4cd", n: "#f9f2e2", M: "#c9a88c" }, 19, 16)(box);
  });
  /** 大叶子盆栽：叶子一片片画，靠光的半边亮，背光的半边暗，叶脉浅一点。 */
  const PLANT = sheet(34, 48, box => {
    const leaf = (x, y, angle, long, wide, T) => {
      const ux = cos(angle), uy = sin(angle);
      for (let j = floor(y - long - 2); j < y + long + 2; j++) for (let i = floor(x - long - 2); i < x + long + 2; i++) {
        const dx = i + .5 - x, dy = j + .5 - y, a = (dx * ux + dy * uy) / long, b = dx * -uy + dy * ux - sin(clamp(a, 0, 1) * PI) * wide * .22 * Math.sign(ux || 1);
        if (a < 0 || a > 1) continue;
        const half = wide * Math.pow(sin(PI * Math.pow(a, .72)), .85); if (abs(b) > half) continue;
        const up = ux >= 0 ? b < 0 : b > 0, rib = abs(b) < .55 && a < .88, edge = half - abs(b) < 1.05;
        box(i, j, 1, 1, rib ? T[3] : up ? edge && a > .25 ? T[3] : T[2] : edge ? T[0] : T[1]);
      }
    };
    const back = ["#173a3a", "#1f4a42", "#2a5d49", "#3b7454"], mid = ["#1f4a42", "#2b6049", "#3f8257", "#6aa867"], lit = ["#2a5d49", "#3b7a52", "#5c9f5e", "#9acb76"];
    for (const [x0, y0, x1, y1] of [[17, 35, 9, 20], [17, 35, 25, 19], [17, 35, 16, 11], [16, 35, 6, 28], [18, 35, 28, 28]]) for (let t = 0; t <= 24; t++) { const k = t / 24; box(round(lerp(x0, x1, k) + sin(k * PI) * (x1 > x0 ? -1 : 1)), round(lerp(y0, y1, k)), 1, 1, t % 3 ? "#2f5b3f" : "#477a4a"); }
    leaf(15, 20, -2.1, 14, 3.6, back); leaf(19, 21, -.95, 15, 3.6, back); leaf(12, 30, -2.95, 12, 3.2, back); leaf(22, 30, -.15, 12, 3.2, back);
    leaf(16, 17, -1.72, 17, 4, mid); leaf(11, 23, -2.5, 12, 3.9, mid); leaf(23, 22, -.62, 12, 3.9, mid);
    leaf(13, 31, -2.72, 12.5, 3.5, lit); leaf(20, 31, -.42, 13.5, 3.6, lit); leaf(16, 32, -1.28, 15, 3.9, lit); leaf(18, 33, -1.95, 11, 3.2, lit);
    // 陶盆：上沿一圈，肚子收进去，两道花纹
    for (let y = 0; y < 13; y++) { const half = y < 3 ? 8.5 : 8 - (y - 3) * .28, l = round(17 - half), r = round(17 + half) - 1; for (let x = l; x <= r; x++) { const u = (x - 17 + .5) / half; box(x, 35 + y, 1, 1, y === 3 ? "#8a4a34" : ["#e9b088", "#d98e64", "#c27550", "#a05a40", "#7d4334"][clamp(round(1.3 + u * 2.1 + (y < 3 ? -.5 : 0) + (x === l ? -.6 : 0) + y * .05), 0, 4)]); } if (y === 7 || y === 9) for (let x = l + 1; x < r; x += 2) box(x, 35 + y, 1, 1, y === 7 ? "#f0c6a0" : "#8f4c38"); }
    box(9, 35, 16, 1, "#f2c7a2"); box(10, 34, 14, 1, "#3a2420");
  });

  /** 顶上帘头的一荡：布褶跟着弧线走，镶金边，两荡交接的地方垂一只流苏（在正中那一列）。high 是最深处几格。 */
  const swags = new Map();
  function swag(high) {
    if (swags.has(high)) return swags.get(high);
    const brim = [], c = sheet(34, high + 6, box => {
      for (let x = 0; x < 34; x++) {
        const u = (x + 17) % 34 / 34, arc = sin(u * PI), deep = round(high * (.5 + .5 * arc)) - 1, side = min(u, 1 - u) * 34;
        for (let y = 0; y < deep; y++) { const k = y / max(1, deep) * 2.6 + .35, q = k - floor(k), t = side < 3 ? [1, 4, 3][floor(side)] : 1.3 + 3.6 * (q < .4 ? ease(q / .4) : 1 - ease((q - .4) / .6)) + arc * .5 - (y < 2 ? 1.6 - y * .6 : 0); box(x, y, 1, 1, "rgb(" + VELVET[clamp(round(t), 0, 6)].join() + ")"); }
        box(x, deep, 1, 1, "#ffdf94"); box(x, deep + 1, 1, 1, x % 2 ? "#dca552" : "#a8713a"); if (x % 2) box(x, deep + 2, 1, 1, "#8a5a2c");
        brim[x] = deep + (x % 2 ? 3 : 2);
      }
      const y = brim[17] - 3; box(16, y - 1, 3, 2, "#ffdf94"); box(16, y + 1, 3, 1, "#a8713a"); box(16, y + 2, 1, 3, "#dca552"); box(17, y + 2, 1, 4, "#ffdf94"); box(18, y + 2, 1, 3, "#a8713a");
      for (const [x, n] of [[16, 5], [17, 6], [18, 5]]) brim[x] = max(brim[x], y + n);
    });
    c.brim = brim; swags.set(high, c); return c;
  }

  /** 幕布横着走一遍的明暗：n 道褶子，宽窄不一，靠银幕那边亮，缝很窄。main 是大褶，fine 是大褶里的小褶，够宽才画。 */
  const PLEAT = 96, pleatSets = new Map();
  function pleats(n) {
    if (pleatSets.has(n)) return pleatSets.get(n);
    const main = new Float32Array(n * PLEAT + 1), fine = new Float32Array(main.length), wide = Array.from({ length: n }, (_, i) => .76 + grit(i, 3) * .5), all = wide.reduce((a, b) => a + b), ends = []; let at = 0;
    for (const w of wide) ends.push(at += w / all * n * PLEAT);
    for (let i = 0, f = 0; i < main.length; i++) {
      while (f < n - 1 && i > ends[f]) f++;
      const from = f ? ends[f - 1] : 0, v = clamp((i - from) / (ends[f] - from), 0, 1), high = .74 + grit(f, 7) * .26;
      main[i] = (v < .34 ? ease(v / .34) : v < .5 ? 1 : 1 - .96 * ease((v - .5) / .5)) * high;
      const k = v * 3.4 + grit(f, 11) * 3, q = k - floor(k); fine[i] = (q < .3 ? ease(q / .3) : 1 - ease((q - .3) / .7)) - .5;
    }
    const set = { main, fine }; pleatSets.set(n, set); return set;
  }
  /** 光太强时往回收，免得颜色发荧光。 */
  const soft = v => v < .8 ? v : .8 + (v - .8) * .22;
  function backdrop() {
    const wall = canvas(1, 1), drape = canvas(1, 1), wg = wall.getContext("2d"), dg = drape.getContext("2d");
    let A = null, img = null, px = null, dimg = null, dpx = null;
    /** 尺寸变了：把底色、每个点离银幕多远、被哪一段银幕照到，一次算好。单位都是布景的格，z 是一个画格合几格。 */
    function layout(w, h, pic, span, z = 1) {
      wall.width = drape.width = w; wall.height = drape.height = h;
      const c = canvas(w, h), g = c.getContext("2d", { willReadFrequently: true }), box = (x, y, bw, bh, f) => { g.fillStyle = f; g.fillRect(x, y, bw, bh); }, lay = (t, x, y, bw, bh) => { g.save(); g.translate(x, y); g.fillStyle = g.createPattern(t, "repeat"); g.fillRect(0, 0, bw, bh); g.restore(); };
      const x0 = floor(pic.x), y0 = floor(pic.y), x1 = ceil(pic.x + pic.w), y1 = ceil(pic.y + pic.h), lip = y1 + 1, deck = round(6 * z), floorY = lip + deck, mid = round(w / 2);
      // 墙纸从正中往两边铺，两边才对称；下半截是护墙板
      lay(PAPER, mid - ceil(mid / 28) * 28 - 7, 0, w + 56, lip);
      const dado = lip - clamp(round((y1 - y0) * .2), 12, 46);
      box(0, dado, w, lip - dado, "#4d2831"); box(0, dado, w, 1, "#9a6146"); box(0, dado + 1, w, 1, "#734334"); box(0, dado + 2, w, 1, "#2f1621");
      for (let x = mid % 30 - 30; x < w; x += 30) { const top = dado + 6, high = lip - top - 3; if (high < 6) break; box(x + 3, top, 25, high, "#2f1621"); box(x + 4, top + 1, 24, high - 1, "#6d3e39"); box(x + 4, top + 1, 23, high - 2, "#552d33"); box(x + 6, top + 3, 19, high - 6, "#4a2530"); box(x + 6, top + 3, 19, 1, "#38192a"); }
      // 银幕的木框：外沿受光，里沿压暗，木纹顺着长边走，四角包铜
      const F = 5, ramp = [0, 5, 4, 3, 1], fx = x0 - F, fy = y0 - F, fw = x1 - x0 + F * 2, fh = y1 - y0 + F + 1;
      box(fx - 1, fy - 1, fw + 2, fh + 1, "#2c1626"); box(x0 - 1, y0 - 1, x1 - x0 + 2, y1 - y0 + 2, "#0b0609");
      for (let i = 0; i < F; i++) {
        const along = (n, s) => { const v = grit(floor((n + i * 5 + s * 7) / (7 + i * 2)), i + s); return clamp(ramp[i] - (i && v > .7 ? 1 : 0) + (i > 1 && v < .1 ? 1 : 0), 0, 5); };
        for (let x = fx + i; x < fx + fw - i; x++) box(x, fy + i, 1, 1, WOOD[along(x, 1)]);
        for (let y = fy + i; y < fy + fh; y++) { box(fx + i, y, 1, 1, WOOD[max(0, along(y, 2) - (i === 1 ? 1 : 0))]); box(fx + fw - 1 - i, y, 1, 1, WOOD[max(0, along(y, 3) - (i === 1 ? 2 : i === 2 ? 1 : 0))]); }
      }
      for (const [x, s] of [[fx, 1], [fx + fw - 1, -1]]) for (const y of [fy, lip - 8]) { const bl = (i, j, bw, bh, f) => box(s > 0 ? x + i : x - i - bw + 1, y + j, bw, bh, f); bl(0, 0, 5, 8, "#6b4322"); bl(1, 1, 4, 6, "#dca552"); bl(1, 1, 4, 1, "#ffdf94"); bl(4, 2, 1, 5, "#a8713a"); bl(2, 3, 1, 1, "#6b4322"); }
      // 台口：一块块木板，上沿受光
      box(0, lip, w, 1, "#d79f5f"); box(0, lip + 1, w, 1, "#a66b3f"); box(0, lip + 2, w, deck - 4, "#87522f"); box(0, floorY - 2, w, 1, "#4f2c22"); box(0, floorY - 1, w, 1, "#26131c");
      for (let y = lip + 2; y < floorY - 2; y++) for (let x = 0; x < w; x += 6) { const v = grit(floor(x / 6), y); if (v > .68) box(x, y, 6, 1, "#784729"); else if (v < .14) box(x, y, 5, 1, "#98603a"); }
      for (let x = mid % 29; x < w; x += 29) { box(x, lip + 1, 1, deck - 3, "#54301f"); box(x + 1, lip + 1, 1, deck - 3, "#a66b3f"); box(x - 3, lip + 3, 1, 1, "#4f2c22"); box(x + 4, lip + 3, 1, 1, "#4f2c22"); }
      lay(RUG, mid - ceil(mid / 36) * 36, floorY, w + 72, h - floorY);
      box(0, floorY, w, 1, "#2a1020"); box(0, floorY + 1, w, 1, "#3d172b"); box(0, floorY + 2, w, 1, "#512137");
      // 沙发两头：小桌上的台灯、盆栽。放得下才放
      const room = (w - span) / 2, aside = min(26 * z, room * .5); let lamp = null;
      if (room > 34 * z) {
        const lx = round(w / 2 - span / 2 - aside - 6), ly = h - LAMP.height - 1, tx = round(w / 2 + span / 2 + aside) - 16, ty = h - PLANT.height;
        for (const [x, y, n] of [[lx + 13, h - 3, 15], [tx + 17, h - 3, 13]]) for (let j = -2; j < 3; j++) { const half = round(n * Math.sqrt(1 - (j / 3) ** 2)); box(x - half, y + j, half * 2, 1, "rgba(24,6,18,.4)"); }
        g.drawImage(LAMP, lx, ly); g.drawImage(PLANT, tx, ty);
        lamp = [lx + 12, ly + 9];
      }
      const top = swag(clamp(y0 - 1, 4, round(9 * z))), shift = ((mid - 17) % 34 + 34) % 34 - 34, brim = new Uint8Array(w);
      lay(top, shift, 0, w + 34, top.height); for (let x = 0; x < w; x++) brim[x] = x < x0 || x > x1 ? top.brim[(x - shift) % 34] : min(top.brim[(x - shift) % 34], y0);      // 画面顶到最上面时，合上的幕布要盖住画面
      const alb = new Uint8Array(g.getImageData(0, 0, w, h).data.buffer), n = w * h, near = new Uint16Array(n), fall = new Uint8Array(n), warm = new Uint8Array(n), strip = new Uint8Array(n);
      const fade = new Float32Array(1024), beam = new Float32Array(1024), halo = new Float32Array(1024); for (let i = 0; i < 1024; i++) { fade[i] = exp(-i / (15 * z)) * 15.5; beam[i] = exp(-i / (21 * z)) * 15.5; halo[i] = exp(-i / (26 * z)) * 15; }
      for (let y = 0; y < h; y++) {
        const below = y > y1, dy = y < y0 ? y0 - y : below ? y - y1 : 0, table = below ? beam : fade, v = clamp((y - y0) / max(1, y1 - y0), 0, .999), down = y - floorY, glow = down >= 0 ? exp(-down / (15 * z)) * 15.5 : 0, bead = down >= 0 ? exp(-down / (7 * z)) * .2 : 0;
        for (let x = 0; x < w; x++) {
          const dx = x < x0 ? x0 - x : x > x1 ? x - x1 : 0; if (!dx && !dy) { x = x1; continue; }                // 银幕后面看不见，不用算
          const i = y * w + x, dot = BAYER[(y & 3) * 4 + (x & 3)];
          // 银幕四条边排成一圈：上、右、下、左
          near[i] = dy > dx * .6 ? (below ? 128 : 0) + floor(clamp((x - x0) / max(1, x1 - x0), 0, .999) * 64) : (x > x1 ? 64 : 192) + floor(v * 64);
          fall[i] = clamp(floor(table[min(1023, hypot(dx, dy * .8) | 0)] * (down > 0 ? .86 + .28 * grit(x >> 1, 5) : 1) + dot), 0, 16);
          if (lamp) warm[i] = clamp(floor(halo[min(1023, hypot(x - lamp[0], (y - lamp[1]) * 1.1) | 0)] + dot), 0, 16);
          // 台口下面藏着一条暖灯带，一段一盏，光往地毯上散。人正好站在它前面，深色头发才和背景分得开
          if (down >= 0) strip[i] = clamp(floor(glow * (.8 + bead * cos((x - mid) / (17 * z) * PI * 2)) * min(1, .4 + min(x, w - x) / (w * .18)) + dot), 0, 16);
        }
      }
      const shade = new Set();
      if (lamp) { const d = LAMP.getContext("2d").getImageData(0, 0, LAMP.width, 15).data; for (let i = 0; i < d.length / 4; i++) if (d[i * 4 + 3]) shade.add((lamp[1] - 9 + floor(i / LAMP.width)) * w + lamp[0] - 12 + i % LAMP.width); }
      A = { w, h, z, x0, y0, x1, y1, mid, alb, near, fall, warm, strip, shade, brim, bottom: floorY - 1, edge: new Float32Array(256 * 3) };
      img = wg.createImageData(w, h); px = new Uint32Array(img.data.buffer);
      dimg = dg.createImageData(w, h); dpx = new Uint32Array(dimg.data.buffer);
    }
    /** 银幕四条边现在是什么颜色。glow 是 12×5 个色块。 */
    function edges(glow, cols, rows) {
      const e = A.edge, at = (i, j, c) => glow[(clamp(j, 0, rows - 1) * cols + clamp(i, 0, cols - 1)) * 3 + c];
      const mixAt = (n, u, v, dx, dy) => {
        const x = u * (cols - 1), y = v * (rows - 1), i = floor(x), j = floor(y), fx = x - i, fy = y - j;
        for (let c = 0; c < 3; c++) {
          const near = lerp(lerp(at(i, j, c), at(i + 1, j, c), fx), lerp(at(i, j + 1, c), at(i + 1, j + 1, c), fx), fy);
          const deep = lerp(lerp(at(i + dx, j + dy, c), at(i + 1 + dx, j + dy, c), fx), lerp(at(i + dx, j + 1 + dy, c), at(i + 1 + dx, j + 1 + dy, c), fx), fy);
          e[n * 3 + c] = near * .62 + deep * .38;
        }
      };
      for (let i = 0; i < 64; i++) { const u = i / 63; mixAt(i, u, 0, 0, 1); mixAt(64 + i, 1, u, -2, 0); mixAt(128 + i, u, 1, 0, -1); mixAt(192 + i, 0, u, 2, 0); }
    }
    /** cozy 是暖光开了几成。 */
    function drawWall(glow, cols, rows, house, cozy = 0) {
      edges(glow, cols, rows);
      const { w, h, z, alb, near, fall, warm, strip, edge, x0, x1, y0, y1 } = A, amb = [lerp(.17, .8, house), lerp(.15, .66, house), lerp(.25, .6, house)], film = (1 - house * .55) * 2.1 / 16 / 255, lamp = (.1 + house * .9 + cozy * (1 - house) * .3) / 16, lip = cozy * (.52 - house * .3) / 16;
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
        if (x > x0 && x < x1 && y > y0 && y < y1) { x = x1 - 1; continue; }
        const i = y * w + x, a = i * 4, n = near[i] * 3, f = fall[i] * film, l = warm[i] * lamp + strip[i] * lip;
        const r = soft(amb[0] + edge[n] * f + l * 1.15), g = soft(amb[1] + edge[n + 1] * f + l * .78), b = soft(amb[2] + edge[n + 2] * f + l * .42);
        px[i] = 0xff000000 | min(255, alb[a + 2] * b) << 16 | min(255, alb[a + 1] * g) << 8 | min(255, alb[a] * r);
      }
      if (cozy) for (let x = 0; x < w; x++) {               // 灯带本身：一条暗暗的琥珀色，灯珠那儿稍亮
        const i = A.bottom * w + x, c = px[i], step = 17 * z, far = abs(((x - A.mid) % step + step * 1.5) % step - step / 2) / z, on = far < 1.6 ? [248, 200, 134] : far < 4.5 ? [212, 148, 88] : [172, 110, 64], a = cozy * (.7 + house * .2);
        px[i] = pack([c & 255, c >> 8 & 255, c >> 16 & 255].map((v, j) => lerp(v, on[j], a) | 0));
      }
      const glowing = lerp(.34 + cozy * .36, 1, house);
      for (const i of A.shade) { const a = i * 4; px[i] = pack([alb[a] * glowing, alb[a + 1] * glowing * lerp(.86, 1, house), alb[a + 2] * glowing * lerp(.7, 1, house)].map(v => v | 0)); }
      wg.putImageData(img, 0, 0);
      return wall;
    }
    const INKS = [...VELVET, ...GOLD], STEPS = 10, tints = [new Uint32Array(INKS.length * STEPS), new Uint32Array(INKS.length * STEPS)], lit = { key: "" };
    /** 幕布。每个点先定是第几档红，再按这一行的光查表上色。褶子拉开了才看得见里面的小褶，收拢时只留大的。 */
    function drawDrape(open, house, t, moving) {
      const { w, h, z, edge, x0, bottom } = A, half = ceil(w / 2) + 1, side = max(8 * z, x0 * .74), tie = round(bottom * .64), n = clamp(round(side / 6.5), 4, 9), { main } = pleats(n), full = pleats(n * 3), end = n * PLEAT, { brim } = A;
      const amb = [lerp(.3, .98, house), lerp(.24, .84, house), lerp(.34, .8, house)], tied = open > .97, level = new Uint8Array(half);
      if (open > .5) for (let x = 0; x < half; x++) level[x] = round(exp(-max(0, x0 - x) / (12 * z)) * (STEPS - 1));
      dpx.fill(0); lit.key = "";
      for (let y = 0; y < bottom; y++) {
        // 上面先走，下摆拖在后面
        const o = ease(clamp(open * 1.22 - (y / bottom) * .22, 0, 1)), cinch = y < tie ? lerp(1, .46, ease(y / tie)) : lerp(.46, .72, Math.sqrt((y - tie) / (bottom - tie)));
        const sway = moving ? sin(y * .07 / z - t * 9) * 2.2 * z * sin(o * PI) : 0, span = min(half, lerp(half, side * cinch, o) + sway), wide = round(span), row = floor(clamp((y - A.y0) / (A.y1 - A.y0), 0, .99) * 64);
        if (lit.key !== row) {                              // 这一行的光和上一行不一样了才重算
          lit.key = row;
          for (const right of [0, 1]) for (let s = 0; s < STEPS; s++) { const e = ((right ? 64 : 192) + row) * 3, shine = s / (STEPS - 1) * 1.25 * (1 - house * .5) / 255; INKS.forEach((c, k) => { const f = shine * (k > 2 ? 1 : .5); tints[right][s * INKS.length + k] = pack(c.map((v, j) => min(255, v * soft(amb[j] + edge[e + j] * f)) | 0)); }); }
        }
        // 收拢时只看得见大褶，拉开以后一道大褶散成三道，里面再带一点细纹
        const loose = ease(clamp((span / n - 10) / 26, 0, 1)), fold = span / n / 3, roomy = clamp((fold - 8) / 10, 0, 1) * 1.1, drift = (sin(y * .016 / z + .8) * 1.5 + sin(y * .043 / z) * .5) * z, shade = -2.6 * clamp(1 - y / (11 * z), 0, 1) - 1.1 * clamp((y - bottom + 26 * z) / (26 * z), 0, 1) - (tied ? y > tie ? 2.2 * exp(-(y - tie) / (7 * z)) : 1.1 * exp(-(tie - y) / (9 * z)) : 0);
        const at = y * w, scale = end / span;
        for (let x = 0; x < wide; x++) {
          const s = clamp((x + .5 + drift * min(1, x / 12, (wide - x) / 12)) * scale, 0, end), a = s | 0, c = s * 3 | 0, b = loose ? loose < 1 ? lerp(main[a], full.main[c], loose) : full.main[c] : main[a], foot = bottom - 1 - round((1 - b) * 1.5 * z);
          if (y > foot) continue;
          let k = clamp(round(.35 + b * 5.1 + (roomy ? full.fine[c] * roomy : 0) + shade), 0, 6);
          if (x === wide - 1) k = min(6, k + 1);
          if (foot - y < 5) k = foot - y < 1 ? (x & 1 ? 8 : 7) : foot - y < 2 ? 7 : foot - y < 4 ? 7 + clamp(round(b * 2.6), 0, 3) : 1;
          const q = level[x] * INKS.length + k;
          if (y >= brim[x]) dpx[at + x] = tints[0][q];
          if (y >= brim[w - 1 - x]) dpx[at + w - 1 - x] = tints[1][q];
        }
        for (let d = 0; d < 3 * z; d++) { const x = wide + d; if (x >= half || y >= bottom - 2 || open > .5 && x >= x0 - 1) break; const a = [96, 60, 30, 14][min(3, floor(d / z))] << 24 | 0x14060c; if (y >= brim[x]) dpx[at + x] = a; if (y >= brim[w - 1 - x]) dpx[at + w - 1 - x] = a; }     // 幕布在墙上落的影子
      }
      // 收好以后系一道金绳，垂一只流苏
      if (tied) {
        const wide = round(side * .46), put = (x, y, k) => { if (x < 0 || y < 0 || x >= half || y >= h) return; const q = level[x] * INKS.length + 7 + k; dpx[y * w + x] = tints[0][q]; dpx[y * w + w - 1 - x] = tints[1][q]; }, sag = x => tie - round(sin(clamp(x / wide, 0, 1) * PI * .8 + .3) * 1.6 * z) + round(1.5 * z), hang = round(wide * .62);
        for (let x = 0; x <= wide; x++) { const y = sag(x), twist = (x + 40) % 4; put(x, y - 1, twist < 2 ? 3 : 2); put(x, y, twist === 3 ? 1 : 2); put(x, y + 1, twist > 1 ? 1 : 0); }
        const y = sag(hang) + 2, long = round(8 * z); put(hang, y, 1); put(hang, y + 1, 2);
        for (let i = -1; i < 2; i++) { put(hang + i, y + 2, 3 - abs(i)); put(hang + i, y + 3, 1); }
        for (let j = 0; j < long; j++) for (let i = -2; i < 3; i++) if (abs(i) < 2 || j > 2 && j < long - (i & 1)) put(hang + i, y + 4 + j, j === long - 1 ? 0 : [1, 3, 1, 2, 0][i + 2]);
      }
      dg.putImageData(dimg, 0, 0);
      return drape;
    }
    return { layout, drawWall, drawDrape, get ready() { return !!A; } };
  }

  // ---------------------------------------------------------------- 铭牌：轮盘的格子、中间那块都用它
  const plates = new Map();
  /** 深色底、铜边、缺角。hot 是选中的样子。 */
  function plate(w, h, hot) {
    const key = [w, h, !!hot].join();
    if (plates.has(key)) return plates.get(key);
    const c = canvas(w, h), g = c.getContext("2d"), box = (x, y, bw, bh, f) => { g.fillStyle = f; g.fillRect(x, y, bw, bh); };
    const [ink, edge, base, top] = hot ? ["#2b1220", "#ffcf6e", "#6a2440", "#8c3650"] : ["#160c13", "#8d6440", "#261620", "#3a2430"];
    box(2, 0, w - 4, h, ink); box(0, 2, w, h - 4, ink); box(1, 1, w - 2, h - 2, ink);
    box(2, 1, w - 4, h - 2, edge); box(1, 2, w - 2, h - 4, edge);
    box(3, 2, w - 6, h - 4, base); box(2, 3, w - 4, h - 6, base); box(3, 2, w - 6, 1, top);
    plates.set(key, c);
    return c;
  }

  // ---------------------------------------------------------------- 沙发
  const SEAT = 23;                                         // 靠背露出来的高度，画格
  const seatArt = new Map();
  /** 从背后看的一张丝绒座椅。w 是座位宽，单位是布景的格，z 是一个画格合几格。 */
  function seat(w, me, z = 1) {
    const key = [w, !!me, z].join();
    if (seatArt.has(key)) return seatArt.get(key);
    const H = round((SEAT + 6) * z), c = canvas(w, H), g = c.getContext("2d", { willReadFrequently: true }), box = (x, y, bw, bh, f) => { g.fillStyle = f; g.fillRect(x, y, bw, bh); };
    const C = ["#2d0c1d", "#4b142a", "#6c1d35", "#8c2a40", "#ab3a4b", "#c85559", "#e58576"], l = round(2 * z), r = w - 1 - l, mid = (l + r + 1) / 2, curve = round(6 * z), rows = 7;
    // 靠背：顶上微微拱起，肩是圆的；一道滚边，下面是一条条竖着的软包
    for (let x = l; x <= r; x++) {
      const side = min(x - l, r - x), rise = round(1.3 * z * ((x + .5 - mid) / (mid - l)) ** 6), cut = side < curve ? round(curve - Math.sqrt(curve * curve - (curve - side - .5) ** 2)) : 0, top = max(rise, cut);
      const v = (x + .5 - l) / (r - l + 1) * rows, q = v - floor(v), puff = q < .36 ? ease(q / .36) : 1 - ease((q - .36) / .64);
      for (let y = top; y < H; y++) {
        const d = y - top;
        let k = d === 0 ? 6 : d === 1 ? 5 : d === 2 ? 3 : d === 3 ? 0 : 1.3 + puff * 3.2 - clamp((y - 6 * z) / (16 * z), 0, 1) * 1.1;
        if (side < 2) k = min(k, x < mid ? 4 - side : 1 + side); else if (d < 2 && side < curve * .6) k -= x < mid ? 0 : 1;
        box(x, y, 1, 1, C[clamp(round(k), 0, 6)]);
      }
    }
    // 名牌：深色珐琅底、铜边、四角铆钉，字在外面用普通字体写，才清楚
    const pw = min(w - round(8 * z), round(36 * z)), px = round((w - pw) / 2), py = round(4 * z), ph = round(11 * z), B = me ? ["#8a5a2c", "#e9b45e", "#ffe7a6"] : ["#5e3c26", "#a3744a", "#cf9f68"];
    box(px, py - 1, pw, ph + 2, "#2a0e1a"); box(px - 1, py, pw + 2, ph, "#2a0e1a");
    box(px + 1, py, pw - 2, ph, B[1]); box(px, py + 1, pw, ph - 2, B[1]); box(px + 1, py, pw - 2, 1, B[2]); box(px, py + 1, 1, ph - 3, B[2]); box(px + 1, py + ph - 1, pw - 2, 1, B[0]); box(px + pw - 1, py + 2, 1, ph - 3, B[0]);
    box(px + 1, py + 1, pw - 2, ph - 2, "#26131f"); box(px + 1, py + 1, pw - 2, 1, "#14080f"); box(px + 2, py + 2, pw - 4, 1, "#3a2030"); box(px + 2, py + ph - 2, pw - 3, 1, "#33202c");
    for (const x of [px + 2, px + pw - 3]) for (const y of [py + 2, py + ph - 3]) box(x, y, 1, 1, B[1]);
    // 扶手：木头的，前端圆圆的，上沿受光
    const arm = max(2, round(2.6 * z)), rest = round(5 * z);
    for (const s of [0, 1]) for (let i = 0; i < arm; i++) { const x = s ? w - 1 - i : i, top = rest + (i === arm - 1 || arm > 2 && !i && 0 ? 1 : 0); for (let y = top; y < H; y++) { const d = y - top; box(x, y, 1, 1, d === 0 ? "#dba667" : d === 1 ? "#b67b48" : d < 2 + z * 2 ? i === arm - 1 ? "#4a2a20" : "#7f4c2e" : i === arm - 1 ? C[0] : d === round(2 + z * 2) ? "#2c1620" : i ? C[1] : C[2]); } }
    const done = partOf(c);
    done.plate = { x: px, y: py, w: pw, h: ph };
    seatArt.set(key, done);
    return done;
  }

  // ---------------------------------------------------------------- 手
  // 都是单独飘着的一小只，不连胳膊。颜色取自那个人的皮肤（或毛）和袖子，一眼看得出是谁的。
  // s 皮肤、h 亮处、S 暗处和指缝、c C 袖子、w 袖边、p 肉垫、k 笔杆、g G 笔尖的光。
  const HANDS = {
    // 从斜上方搭在头上，袖口在右上角。从左边来的就镜像
    pat: ["...........LLLL..", ".........LLcccCL.", "........LwcccccCL", "....LLLLLwwcccCL.", "..LLsssssssswwL..", ".LshhssssssssL...", "LshhssssssssSL...", "LsssssssssssSL...", "LssSssSssSssSL...", "LssSssSssSssL....", ".LsSLsSLsSLsL....", "..LL.LL.LL.LL...."],
    patPaw: ["...........LLL...", ".........LLsssL..", "........LssssssL.", "....LLLLsssssSSL.", "..LLsssssssssSL..", ".LshhssssssssSL..", "LshhsssssssssSL..", "LssssssssssssSL..", "LsssSsssSsssSSL..", "LsssSsssSsssSL...", ".LssSsssSssSL....", "..LLLLLLLLLL....."],
    // 去抓光点的手。拿激光笔的那只从椅背后面举起来，最下面一行往下接一小截，被椅背挡住
    grab: ["....LL.LL....", "...LssLssLL..", "...LssLssLsL.", "...LssLssLsL.", ".LLLssSssSsL.", "LssLsssssssL.", "LsssssssssSL.", ".LssssssssSL.", "..LssssssSL..", "...LssssSL...", "...LwwwwwL...", "...LccccCL...", "....LLLLL...."],
    grabPaw: ["....LLLLL....", "..LLssLssLL..", ".LsppLLLppsL.", "LssppsssppssL", "LppsssPsssppL", "LppssPPPssppL", "LsssPPPPPsssL", "LsssPPPPPsssL", ".LsssPPPssSL.", ".LssssssssSL.", "..LLssssSLL..", "....LLLLL...."],
    pen: ["......G......", ".....LgL.....", ".....LkL.....", ".....LkL.....", "...LLLkLLL...", "..LsssksssL..", "..LsSssSssL..", "..LsSssSsSL..", "...LSSSSSL...", "...LwwwwwL...", "...LccccCL...", "...LccccCL...", "...LccccCL..."],
  };
  const GRIP = { pat: [7, 0], grab: [6, 5], pen: [6, 0] };  // 手上的哪一格算落点
  const hands = new Map();
  /** paint 是 YqkCast.paint 给的那份。返回能打光的一片，原图在 .c。 */
  function handOf(kind, { animal, fur, skin, sleeve, glow = [255, 110, 100] }) {
    const s = animal ? fur : skin, cloth = animal ? fur : sleeve, key = [kind, !!animal, ...s, ...cloth, ...glow].map(v => typeof v === "number" ? v >> 2 : v).join();
    if (hands.has(key)) return hands.get(key);
    if (hands.size > 60) hands.clear();
    const art = animal && HANDS[kind + "Paw"] || HANDS[kind], c = canvas(art[0].length, art.length), g = c.getContext("2d"), white = q => s.map(v => v + (255 - v) * q);
    const dim = animal ? s.map((v, i) => v * .8 + [0, 0, 8][i]) : [s[0] * .9, s[1] * .74, s[2] * .72], pad = [255, 150, 165];
    const map = { L: s.map((v, i) => v * .34 + [0, 0, 14][i]), s, h: white(.6), S: dim, c: cloth, C: animal ? dim : cloth.map(v => v * .72), w: animal ? s : [250, 246, 240], p: pad, P: pad, k: [74, 68, 98], g: glow, G: glow.map(v => v + (255 - v) * .7) };
    art.forEach((row, y) => [...row].forEach((ch, x) => { const v = map[ch]; if (v) { g.fillStyle = "rgb(" + v.map(n => n | 0).join() + ")"; g.fillRect(x, y, 1, 1); } }));
    const done = Object.assign(partOf(c), { c });
    hands.set(key, done);
    return done;
  }
  /** 一下一下地拍：手往下落多少格、脑袋压扁多少格。 */
  const PAT = [[0, 0], [4, 3], [6, 5], [4, 3], [1, 1]];
  const RUB = [5, 4];                                      // 按住来回揉的时候，手一直贴着

  // ---------------------------------------------------------------- 小人
  /** 每个动作怎么翻那三格。b 是全场共用的拍子。 */
  // 换格的顺序和快慢。市场预览直接用这张表，像素工坊的试播里有一份一样的。
  const PLAY = {
    walk: t => [0, 1, 2, 1][floor(t * 9) % 4],
    laugh: t => [0, 1, 2, 1][floor(t * 9) % 4], clap: t => [0, 1, 2, 1][floor(t * 11) % 4],
    cheer: (t, b) => { const w = sin(b * PI * 2); return w < -.35 ? 0 : w > .35 ? 2 : 1; },
    heart: t => t < .14 ? 0 : t < .28 ? 1 : floor((t - .28) * 2.4) % 2 ? 1 : 2, popcorn: t => [0, 0, 1, 2, 2, 1][floor(t * 6.5) % 6],
    shock: t => t < .32 ? 0 : 1 + floor(t * (t < 1.1 ? 16 : 5)) % 2, hide: t => t > 1.75 && t < 2.75 ? 2 : floor(t * 13) % 2, cry: t => [0, 1, 2, 1][floor(t * 5) % 4],
  };
  /** 站起来多高（格），免得手上的动作被沙发挡住。 */
  const RISE = { laugh: 8, clap: 8, cheer: 5, heart: 8, popcorn: 8, shock: 5, hide: 6, cry: 6, wave: 7, petted: 3, pat: 5, remote: 3, bonk: 2 };
  const RING = [3, 1, 0, 2];                               // 转身的顺序：背、左、正、右

  function troupe(sheets) {
    /** 一格画拆出来备用：点、外沿、上下左右留了多少空。 */
    function cellOf(s, index) {
      s.parts = s.parts || [];
      if (s.parts[index]) return s.parts[index];
      const d = new Uint32Array(s.w * s.h), x0 = index % 3 * s.w, y0 = floor(index / 3) * s.h, stride = s.w * 3;
      for (let y = 0; y < s.h; y++) d.set(s.pixels.subarray((y0 + y) * stride + x0, (y0 + y) * stride + x0 + s.w), y * s.w);
      const p = part(d, s.w, s.h);
      p.top = 0;
      while (p.top < s.h && !d.subarray(p.top * s.w, p.top * s.w + s.w).some(v => v >>> 24)) p.top++;
      p.crown = p.top;                                     // 手按下去碰到的头顶。更细的形象会翘呆毛，那一撮不算
      if (sheets.fine(s)) for (const wide = round(s.w * .1), mid = s.w >> 1; p.crown < p.top + s.h * .2; p.crown++) { let n = 0; for (let x = mid - wide; x < mid + wide; x++) if (d[p.crown * s.w + x] >>> 24) n++; if (n > wide * 1.6) break; }
      return (s.parts[index] = p);
    }
    /** 炸毛：头顶一撮一撮地拔尖，中间高两边低，再描一圈边。哪张形象都能炸。 */
    const SPIKE = [0, 2, 4, 6, 3, 1, 0, 3, 5, 2, 0, 1, 3, 6, 4, 2, 0, 2, 4, 2];
    function messy(c) {
      if (c.messy) return c.messy;
      const { w, h, d } = c, o = d.slice(), grown = [];
      for (let x = 0; x < w; x++) {
        let y = 0;
        while (y < h && !(d[y * w + x] >>> 24)) y++;
        const up = min(y, SPIKE[(x + 3) % SPIKE.length]);
        if (y > c.top + 11 || !up) continue;
        const line = d[y * w + x], fill = d[min(h - 1, y + 3) * w + x];
        for (let i = 0; i <= up; i++) { o[(y - up + i) * w + x] = i ? fill : line; grown.push([x, y - up + i, line]); }
      }
      for (const [x, y, line] of grown) for (const side of [-1, 1]) if (x + side >= 0 && x + side < w && !(o[y * w + x + side] >>> 24)) o[y * w + x + side] = line;
      const p = part(o, w, h);
      return (c.messy = p);
    }
    /** 别的尺寸的形象也坐得下：按站着的样子量身高。48 格一档的取整数倍，更细的站成 45 格高，和大家一般高。 */
    function zoom(s, P) {
      const b = sheets.figure(s);
      // 48 格以内的本来就是照画格画的，窗口再大也一格对一格，不能因为取整缩掉一号
      return sheets.fine(s) ? min(sheets.snap(45 * P / b.h), 48 * P / b.w) : clamp(max(round(42 * P / b.h), b.h <= 48 ? P : 1), 1, max(1, floor(48 * P / b.w)));
    }
    const pad = canvas(1, 1);
    /** 画一格。squash 大于 0 抽掉几行压扁，小于 0 多画几行拉长；fat 往两边鼓出几列。x 是中线，y 是脚底。 */
    function blit(g, c, x, y, q, top, squash = 0, fat = 0) {
      const w = c.width, h = c.height, n = ceil(q - .01), cuts = (n, a, b) => Array.from({ length: abs(n) }, (_, i) => floor(a + (b - a) * (i + .5) / abs(n)));
      const slice = (size, n, a, b) => {                   // [从哪, 多长, 画到哪]
        const out = []; let from = 0, at = 0;
        for (const cut of cuts(n, a, b)) { out.push([from, cut - from, at]); at += cut - from; from = n > 0 ? cut + 1 : cut; if (n < 0) { out.push([cut, 1, at]); at += 1; } }
        out.push([from, size - from, at]);
        return out;
      };
      const ys = slice(h, squash, top + 2, h * .8), xs = slice(w, -fat, w * .3, w * .7), W = w + fat, H = h - squash;
      const lay = (g, X, Y, q) => { for (const [sy, sh, dy] of ys) if (sh > 0) for (const [sx, sw, dx] of xs) if (sw > 0) g.drawImage(c, sx, sy, sw, sh, X + dx * q, Y + dy * q, sw * q, sh * q); };
      if (abs(n - q) < .01) lay(g, round(x - W * q / 2), round(y - H * q), q);
      else {                                               // 不是整数倍：先按整数倍拼好，再整张缩过去，点才一样大，接缝也不露
        if (pad.width < W * n || pad.height < H * n) { pad.width = max(pad.width, W * n); pad.height = max(pad.height, H * n); }
        const p = pad.getContext("2d");
        p.imageSmoothingEnabled = false;
        p.clearRect(0, 0, W * n, H * n);
        lay(p, 0, 0, n);
        g.imageSmoothingEnabled = true;
        g.drawImage(pad, 0, 0, W * n, H * n, x - W * q / 2, y - H * q, W * q, H * q);
        g.imageSmoothingEnabled = false;
      }
      return H * q;
    }
    const facing = (m, s) => {                             // 想朝哪边
      const n = m.body.now, id = m.act && m.act.id, turn = n.gb + n.gh * .82;
      if (m.press > 0 && !PLAY[id]) return 0;
      if (id === "cheer") return 3;
      if (id && (PLAY[id] || id === "wave" || id === "petted")) return 0;
      if (id === "pat") return m.act.dir > 0 ? 2 : 1;
      if (m.walk) return m.walk.t < m.walk.time * .8 ? (m.walk.from < m.x ? 2 : 1) : 3;
      if (m.talk > 0 || abs(turn) > 2.05) return 0;
      return abs(turn) > .7 ? (turn > 0 ? 2 : 1) : 3;
    };
    /** 不会一下子变脸：背面到正面要先经过侧面。 */
    function turn(m, want, dt, calm) {
      if (m.face == null || calm) { m.face = want; m.turning = 0; return; }
      if (m.face === want) { m.turning = 0; return; }
      m.turning = (m.turning || 0) + dt;
      if (m.turning < .07) return;
      m.turning = 0;
      const a = RING.indexOf(m.face), b = RING.indexOf(want), d = (b - a + 4) % 4, right = m.act ? m.act.side > 0 : m.x < (m.mid || 0);
      m.face = RING[(a + (d === 1 ? 1 : d === 3 ? 3 : right ? 3 : 1)) % 4];
    }
    /** env：k 屏幕像素比，P 一格几像素，light 银幕的光，house 场灯，t、beat、calm、dt。feet 是脚底（页面坐标，相对画布）。 */
    function actor(g, m, s, x, feet, env) {
      const { k, P, light, house, t, beat, calm, dt, warm = 0 } = env, q = zoom(s, P), big = sheets.figure(s), tall = sheets.fine(s) ? big.h / 45 : 1, n = m.body.now, id = m.act && m.act.id, act = sheets.ACTS.indexOf(id);
      turn(m, facing(m, s), dt, calm);
      const full = act >= 0 && s.present[(act + 4) * 3 + 1], ready = id === "cheer" || m.face === 0;
      let row = m.face, col = 1;
      if (full && ready) { row = act + 4; col = calm ? 1 : PLAY[id](m.act.t, beat); }
      else if (m.walk && m.walk.t >= 0) col = PLAY.walk(m.walk.t);
      else if (!calm && act >= 0) col = floor(m.act.t * 6) % 2 ? 0 : 2;            // 只画了四个朝向：原地踏两步
      if (!s.extra && row === 0 && (id === "petted" || m.press > 0 || m.cozy > 0) && s.present[13]) { row = 4; col = 1; }      // 别人画的没有眯眼那格，借大笑的
      if (s.extra && row === 0 && !m.act?.id?.match(/wave/)) {                      // 自带形象多三格：眯眼、眨眼、打盹
        if (id === "petted" || m.press > 0 || m.cozy > 0) { row = 12; col = 0; } else if (m.state === "doze" || m.nap > .6) { row = 12; col = 2; } else if (!calm && (t + m.phase * 3) % 3.7 < .12) { row = 12; col = 1; }
      }
      const mess = m.mess > t, flat = cellOf(s, sheets.cell(s, row, col)), c = mess ? messy(flat) : flat, idle = !m.act && !m.walk && !calm;
      const breathe = idle && sin(t * 1.9 + m.phase) > .25 ? 1 : 0, press = m.press || 0;
      const spare = max(0, floor((env.slots * P - big.w * q) / 2 / P)), sway = max(1, min(5, spare));      // 左右还空着几格：歪身、晃头、压扁都不出这个范围，碰不到邻座
      const squash = tall === 1 ? clamp(round(clamp(n.squash, -.14, .3) * 20) + breathe + round(press), -4, 9) : round(clamp(clamp(n.squash, -.14, .3) * 20 + press, -4, 9) * tall) + breathe, fat = press > 2.5 && spare ? 2 : 0;
      const hop = max(0, n.y - .05) * 13 - max(0, -n.y - .05) * 9, shake = mess && m.mess - t < .5 ? (floor(t * 22) % 2 ? 2 : -2) : 0, lean = clamp(clamp(n.lean * 9 + (n.x || 0) * 10, -3, 3) + (m.sway || 0) + shake, -sway, sway);
      const cx = round(x * k) + round(lean) * P, base = round(feet * k) - round(hop * P) + round(big.foot * q);
      const dark = [.47, .45, .6].map((v, i) => v + light.rim[i] / 255 * .3 * light.power + warm * [.1, .055, .01][i]), lit = clamp(n.lit, 0, 1);
      const amb = dark.map((v, i) => lerp(lerp(v, 1, lit), [1.04, .97, .9][i], house * .9));
      const pic = relight(c, m.lit || (m.lit = {}), amb, light.rim, light.power * lerp(.95, .45, max(lit * .6, house)));
      g.imageSmoothingEnabled = false;
      const high = blit(g, pic, cx, base, q, flat.top, squash, fat), headY = base - high + flat.top * q, hand = tall === 1 ? 11 * P : big.h * .46 * q;      // 手离脚底多高，火花和爆米花从这儿冒
      return { head: [cx, headY + 12 * P], top: [cx, headY], crown: [cx, headY + (flat.crown - flat.top) * q], left: [cx - 11 * P, base - hand], right: [cx + 11 * P, base - hand], thin: act >= 0 && !full };
    }
    return { actor, zoom, cellOf };
  }

  global.YqkPixel = { fit, grain, FOOT, SEAT, GLYPH, RISE, PLAY, PAT, RUB, art, sprite, balloon, text, outline, relight, part, partOf, backdrop, plate, seat, handOf, GRIP, troupe, canvas, hex, BAYER };
})(window);
