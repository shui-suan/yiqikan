/* 像素影厅：墙、幕布、沙发、小人的打光，还有飘出来的小玩意。
 *
 * 所有东西先画在「画格」上，一格等于 P 个屏幕像素。P 是整数，所以每个点一样大，边缘不糊。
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
  const LAMP = ["....ssssss....", "...ssssssss...", "...ssssssss...", "..sssssssttt..", "..ssssssstttt.", ".sssssssssttt.", ".ssssssssstttt", "ssssssssssttt.", "......gg......", "......gg......", "......gg......", ".....gggg.....", "....gggggg....",
    "wwwwwwwwwwwwww", "WWWWWWWWWWWWWW", ".kk........kk.", ".kk.c..... kk.", ".kk.ccc....kk.", ".kkcccccc..kk.", ".kkWWWWWWWWkk.", ".kk........kk.", ".kk........kk.", ".kk........kk.", ".kk........kk."];
  const PLANT = [".......l........", "..ll..ll...l....", ".lLll.lL..ll....", "..lLLllL.lLl.l..", "...lLLLllLl.ll..", ".ll.lLLlLL.lLl..", "llLl.lLLLllLl...", ".lLLllLLlLLl....", "...lLLLLLLl.ll..", ".lll.lLLLlllLll.", "lLLLlllLLlLLLl..", "..lLLLLLLLLl....", "....lLLLLl......", "......kLk.......", "...oooooooooo...", "...pppppppppO...", "...pppppppppO...", "....ppppppOO....", "....pppppppO....", "....ppppppOO....", ".....ppppOO....."];
  /** 光太强时往回收，免得颜色发荧光。 */
  const soft = v => v < .8 ? v : .8 + (v - .8) * .22;
  function backdrop() {
    const wall = canvas(1, 1), drape = canvas(1, 1), wg = wall.getContext("2d"), dg = drape.getContext("2d");
    let A = null, img = null, px = null, dimg = null, dpx = null;
    /** 尺寸变了：把底色、每个点离银幕多远、被哪一段银幕照到，一次算好。单位都是格。 */
    function layout(w, h, pic, span) {
      wall.width = drape.width = w; wall.height = drape.height = h;
      const c = canvas(w, h), g = c.getContext("2d", { willReadFrequently: true }), box = (x, y, bw, bh, f) => { g.fillStyle = f; g.fillRect(x, y, bw, bh); };
      const x0 = floor(pic.x), y0 = floor(pic.y), x1 = ceil(pic.x + pic.w), y1 = ceil(pic.y + pic.h), lip = y1 + 1, floorY = lip + 6;
      // 墙纸：竖条和小菱花
      box(0, 0, w, h, "#5a3350");
      for (let x = 0; x < w; x += 12) { box(x, 0, 1, h, "#4a2944"); box(x + 1, 0, 1, h, "#6b3f5e"); }
      for (let y = 6; y < floorY; y += 12) for (let x = 6; x < w; x += 12) { box(x, y - 1, 1, 3, "#8a5a72"); box(x - 1, y, 3, 1, "#8a5a72"); }
      // 银幕的木框
      box(x0 - 3, y0 - 3, x1 - x0 + 6, y1 - y0 + 5, "#2a1822"); box(x0 - 2, y0 - 2, x1 - x0 + 4, 1, "#a5713f"); box(x0 - 2, y0 - 2, 1, y1 - y0 + 3, "#8a5a34"); box(x1 + 1, y0 - 2, 1, y1 - y0 + 3, "#8a5a34");
      // 台口和地毯
      box(0, lip, w, 1, "#c08a52"); box(0, lip + 1, w, 3, "#8a5636"); box(0, lip + 4, w, 1, "#5b3526"); box(0, lip + 5, w, 1, "#2a1720");
      for (let x = 5; x < w; x += 17) box(x, lip + 1, 1, 3, "#6b4029");
      box(0, floorY, w, h - floorY, "#6a2b45");
      for (let y = floorY; y < h; y++) for (let x = 0; x < w; x++) {
        const u = x + (y % 16 < 8 ? 0 : 8), v = y % 8;
        if ((u % 16) - 8 === (v < 4 ? v - 4 : 4 - v) + 4 || (u % 16) - 8 === -((v < 4 ? v - 4 : 4 - v) + 4)) box(x, y, 1, 1, "#7f3a52");
      }
      box(0, floorY, w, 2, "#3a1628");
      // 沙发两头：小桌上的台灯、盆栽。放得下才放
      const things = [], put = (rows, map, x, y) => { rows.forEach((row, j) => [...row].forEach((ch, i) => { if (map[ch]) box(x + i, y + j, 1, 1, map[ch]); })); things.push([x, y, rows[0].length, rows.length]); };
      let lamp = null;
      const room = (w - span) / 2;
      if (room > 34) {
        const lx = round(w / 2 - span / 2 - min(26, room * .5)), ly = h - LAMP.length - 2;
        put(LAMP, { s: "#ffdf9e", t: "#f0b96a", g: "#b98643", w: "#a8683f", W: "#744328", k: "#5b3322", c: "#e9dcc4" }, lx, ly);
        lamp = [lx + 7, ly + 4];
        put(PLANT, { l: "#69a86a", L: "#3f7b57", k: "#6b4a30", o: "#e0a070", p: "#c67850", O: "#9a5238" }, round(w / 2 + span / 2 + min(26, room * .5)) - 14, h - PLANT.length - 1);
      }
      // 顶上的帘头，一荡一荡的，下面镶金边
      const drop = max(3, min(9, y0));
      for (let x = 0; x < w; x++) {
        const u = (x % 18) / 18, deep = round(drop - 2 + sin(u * PI) * 2.2), f = x % 6;
        box(x, 0, 1, deep, f < 1 ? "#6d1629" : f < 3 ? "#9c2238" : f < 5 ? "#b93347" : "#8a1c32"); box(x, 0, 1, 1, "#5a1022"); box(x, deep, 1, 1, "#e8b45c"); if (x % 3 === 1) box(x, deep + 1, 1, 1, "#b98240");
      }
      const alb = new Uint8Array(g.getImageData(0, 0, w, h).data.buffer), n = w * h, near = new Uint16Array(n), fall = new Uint8Array(n), warm = new Uint8Array(n), strip = new Uint8Array(n);
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
        const i = y * w + x, dx = x < x0 ? x0 - x : x > x1 ? x - x1 : 0, dy = y < y0 ? y0 - y : y > y1 ? y - y1 : 0, d = hypot(dx, dy * .8);
        if (!dx && !dy) { fall[i] = 0; continue; }
        // 银幕四条边排成一圈：上、右、下、左
        const u = clamp((x - x0) / max(1, x1 - x0), 0, .999), v = clamp((y - y0) / max(1, y1 - y0), 0, .999);
        near[i] = dy > dx * .6 ? (y > y1 ? 128 : 0) + floor(u * 64) : (x > x1 ? 64 : 192) + floor(v * 64);
        const streak = y > floorY ? .82 + .36 * ((x * 7 + (x >> 2) * 3) % 5) / 5 : 1;
        fall[i] = clamp(floor(exp(-d / (y > y1 ? 21 : 15)) * 15.5 * streak + BAYER[(y & 3) * 4 + (x & 3)]), 0, 16);
        if (lamp) { const e = hypot(x - lamp[0], (y - lamp[1]) * 1.1); warm[i] = clamp(floor(exp(-e / 26) * 15 + BAYER[(y & 3) * 4 + (x & 3)]), 0, 16); }
        else warm[i] = 0;
        // 台口下面藏着一条暖灯带，一段一盏，光往地毯上散。人正好站在它前面，深色头发才和背景分得开
        const down = y - floorY;
        if (down >= 0) strip[i] = clamp(floor(exp(-down / 15) * (.8 + .2 * cos((x - 13.5) / 17 * PI * 2) * exp(-down / 7)) * min(1, .4 + min(x, w - x) / (w * .18)) * 15.5 + BAYER[(y & 3) * 4 + (x & 3)]), 0, 16);
      }
      const shade = new Set();
      if (lamp) for (let y = 0; y < 8; y++) for (let x = 0; x < 14; x++) if (LAMP[y][x] === "s" || LAMP[y][x] === "t") shade.add((lamp[1] - 4 + y) * w + lamp[0] - 7 + x);
      A = { w, h, x0, y0, x1, y1, alb, near, fall, warm, strip, shade, bottom: lip + 5, edge: new Float32Array(256 * 3) };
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
      const { w, h, alb, near, fall, warm, strip, edge, x0, x1, y0, y1 } = A, amb = [lerp(.17, .8, house), lerp(.15, .66, house), lerp(.25, .6, house)], film = (1 - house * .55) * 2.1 / 16 / 255, lamp = (.1 + house * .9 + cozy * (1 - house) * .3) / 16, lip = cozy * (.52 - house * .3) / 16;
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
        if (x > x0 && x < x1 && y > y0 && y < y1) { x = x1 - 1; continue; }
        const i = y * w + x, a = i * 4, n = near[i] * 3, f = fall[i] * film, l = warm[i] * lamp + strip[i] * lip;
        const r = soft(amb[0] + edge[n] * f + l * 1.15), g = soft(amb[1] + edge[n + 1] * f + l * .78), b = soft(amb[2] + edge[n + 2] * f + l * .42);
        px[i] = 0xff000000 | min(255, alb[a + 2] * b) << 16 | min(255, alb[a + 1] * g) << 8 | min(255, alb[a] * r);
      }
      if (cozy) for (let x = 0; x < w; x++) {               // 灯带本身：一条暗暗的琥珀色，灯珠那儿稍亮
        const i = A.bottom * w + x, c = px[i], far = abs((x + 12) % 17 - 8.5), on = far < 2 ? [238, 180, 112] : far < 5 ? [206, 142, 84] : [172, 110, 64], a = cozy * (.7 + house * .2);
        px[i] = pack([c & 255, c >> 8 & 255, c >> 16 & 255].map((v, j) => lerp(v, on[j], a) | 0));
      }
      const glowing = lerp(.34 + cozy * .36, 1, house);
      for (const i of A.shade) { const a = i * 4; px[i] = pack([alb[a] * glowing, alb[a + 1] * glowing * lerp(.86, 1, house), alb[a + 2] * glowing * lerp(.7, 1, house)].map(v => v | 0)); }
      wg.putImageData(img, 0, 0);
      return wall;
    }
    // 幕布：五种红，褶子越收越密
    const VELVET = ["#4a0f20", "#74182c", "#a3263b", "#c83d4c", "#e0605f"].map(hex), GOLD = ["#8a5a2a", "#d9a04c", "#ffd98a"].map(hex);
    function drawDrape(open, house, t, moving) {
      const { w, h, edge, x0, x1, bottom } = A, half = ceil(w / 2) + 1, side = max(8, x0 * .74), tie = bottom * .64, amb = [lerp(.3, .98, house), lerp(.24, .84, house), lerp(.34, .8, house)];
      dpx.fill(0);
      for (let y = 0; y < bottom; y++) {
        // 上面先走，下摆拖在后面
        const lag = clamp(open * 1.22 - (y / bottom) * .22, 0, 1), o = ease(lag);
        const cinch = y < tie ? lerp(1, .46, ease(y / tie)) : lerp(.46, .72, Math.sqrt((y - tie) / (bottom - tie)));
        const sway = moving ? sin(y * .07 - t * 9) * 2.2 * sin(o * PI) : 0, wide = min(half, round(lerp(half, side * cinch, o) + sway)), folds = 6, hem = bottom - y;
        const top = clamp(1 - y / 10, 0, 1) * .5, low = clamp((y - bottom + 30) / 30, 0, 1) * .3;
        for (let x = 0; x < wide; x++) {
          const u = (x + .5) / wide * folds, v = u - floor(u);
          let tone = v < .16 ? 0 : v < .36 ? 1 : v < .62 ? 2 : v < .8 ? 3 : v < .94 ? 2 : 1;
          let c = VELVET[tone];
          if (hem < 5 && hem > 1) c = GOLD[tone > 2 ? 2 : tone > 0 ? 1 : 0];
          const rope = o > .97 && abs(y - tie) < 2;
          if (rope) c = GOLD[y < tie - .5 ? 2 : y < tie + .5 ? 1 : 0];
          const d = max(0, x0 - x), shine = o > .5 ? exp(-d / 12) * 1.25 * (1 - house * .5) / 255 * (tone > 1 ? 1 : .5) : 0, dim = 1 - top - low;
          for (const right of [0, 1]) {
            const X = right ? w - 1 - x : x, e = ((right ? 64 : 192) + floor(clamp((y - A.y0) / (A.y1 - A.y0), 0, .99) * 64)) * 3;
            dpx[y * w + X] = 0xff000000 | min(255, c[2] * dim * soft(amb[2] + edge[e + 2] * shine)) << 16 | min(255, c[1] * dim * soft(amb[1] + edge[e + 1] * shine)) << 8 | min(255, c[0] * dim * soft(amb[0] + edge[e] * shine));
          }
        }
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
  const SEAT = 23;                                         // 靠背露出来的高度
  const seatArt = new Map();
  /** 从背后看的一张座椅。w 是座位宽，格。 */
  function seat(w, me) {
    const key = w + (me ? "+" : "");
    if (seatArt.has(key)) return seatArt.get(key);
    const c = canvas(w, SEAT + 6), g = c.getContext("2d", { willReadFrequently: true }), box = (x, y, bw, bh, f) => { g.fillStyle = f; g.fillRect(x, y, bw, bh); };
    const C = { line: "#2d0c1c", deep: "#6a1a30", base: "#94273f", light: "#b83a4e", hi: "#d85f66" }, l = 2, r = w - 3;
    // 靠背：圆角、滚边、竖着的软包线
    for (let y = 0; y < SEAT + 6; y++) {
      const cut = [5, 3, 2, 1, 1][y] || 0;
      box(l + cut, y, r - l + 1 - cut * 2, 1, C.base);
      box(l + cut, y, 1, 1, C.light); box(r - cut, y, 1, 1, C.deep); box(r - cut - 1, y, 1, 1, C.deep);
    }
    box(l + 5, 0, r - l - 9, 1, C.hi); box(l + 3, 1, r - l - 5, 1, C.light); box(l + 3, 3, r - l - 6, 1, C.deep);
    for (let x = l + 7; x < r - 4; x += 8) for (let y = 4; y < SEAT + 6; y++) box(x, y, 1, 1, y % 2 ? C.deep : C.base);
    // 名牌：深色底、铜边，字在外面用普通字体写，才清楚
    const pw = min(w - 8, 36), px = round((w - pw) / 2), py = 4;
    box(px + 1, py, pw - 2, 11, me ? "#e9b45e" : "#8d6440"); box(px, py + 1, pw, 9, me ? "#e9b45e" : "#8d6440"); box(px + 1, py + 1, pw - 2, 9, "#261620"); box(px + 1, py + 1, pw - 2, 1, "#3a2430");
    // 扶手
    for (const x of [0, w - 2]) { box(x, 5, 2, SEAT, "#4a2030"); box(x, 5, 2, 1, "#8a5534"); box(x, 6, 2, 1, "#6b3d28"); }
    const done = partOf(c);
    done.plate = { x: px, y: py, w: pw, h: 11 };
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
      return sheets.fine(s) ? min(sheets.snap(45 * P / b.h), 48 * P / b.w) : clamp(round(42 * P / b.h), 1, max(1, floor(48 * P / b.w)));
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

  global.YqkPixel = { fit, FOOT, SEAT, GLYPH, RISE, PLAY, PAT, RUB, art, sprite, balloon, text, outline, relight, part, partOf, backdrop, plate, seat, handOf, GRIP, troupe, canvas, hex, BAYER };
})(window);
