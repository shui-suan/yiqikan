/* 放映厅的舞台：影厅、沙发、小人、幕布、激光笔、动作轮盘。只管画，不认识房间。
 *
 * hall.js 用 tell({ t: "…" }) 告诉它发生了什么。正式版里它在盖住画面的透明层里（hall.html），
 * 预览和测试时就在页面里，两边是同一份代码。
 *
 * 从下往上：back 墙、银幕的余光和幕布（画面那块镂空）、row 沙发和人、air 粒子和激光笔，最后是文字。
 * 页面自己的东西（上下栏、菜单、锁）由 holes 和 bars 指明，那些地方每一层都挖空。
 * 坐后排时银幕归银幕：小人、话、按钮都在下面的观众席里。短暂的动作最多碰到画面底边一点点，别挡字幕。
 * 没人动的时候每秒只画二十来下呼吸，画面暂停一会儿就完全停下。
 */
(function (global) {
  "use strict";
  const C = global.YqkCast;
  const { css, mix, hsl, clamp, lerp, ease, ACTS, WHEEL, REST } = C;
  const X = global.YqkPixel;
  const { sin, cos, abs, min, max, round, floor, ceil, random, PI } = Math;
  const TAU = PI * 2;
  const el = (tag, name, parent) => { const n = document.createElement(tag); if (name) n.className = name; if (parent) parent.append(n); return n; };
  const WARM = [1, .86, .7], AMBER = [255, 190, 118], RING = { out: 134, in: 50, size: 300 };

  function mount(root, opts = {}) {
    const report = opts.report || (() => {});
    const box = el("div", "hall", root);
    box.setAttribute("aria-hidden", "true");
    const cBack = el("canvas", "hall-back", box), cRoom = document.createElement("canvas");
    const card = el("div", "hall-card", box);
    const cRow = el("canvas", "hall-row", box), cAir = el("canvas", "hall-air", box);
    const tags = el("div", "hall-tags", box);
    const wheelBox = el("div", "hall-wheel", box), cWheel = el("canvas", "", wheelBox), wheelText = el("div", "", wheelBox);
    const ticket = el("div", "hall-ticket", box);
    // airShown starts false. Without a first effect there is no visibility
    // transition to hide this canvas on the first frame.
    cAir.hidden = wheelBox.hidden = ticket.hidden = card.hidden = true;
    const g = cRow.getContext("2d"), a = cAir.getContext("2d"), b = cBack.getContext("2d");

    // ---------------------------------------------------------------- 状态
    const S = { w: 0, h: 0, pic: { x: 0, y: 0, w: 0, h: 0 }, view: "room", holes: [], bars: { top: 0, bottom: 0 }, floor: 0, house: 0, open: 1, warm: false, calm: false, live: true, playing: false };
    const smooth = { house: 0, open: 1, view: 0, floor: 0, warm: 0 };
    const blinds = new Map();                              // 按钮牌和地面灯带的孔：编号 → 在哪、现在卷开多高
    const bars = { top: { high: 0, seen: 0, now: 0 }, bottom: { high: 0, seen: 0, now: 0 } };     // 页面的上下栏露出了多少
    let k = 1, R = 40, pitch = 0, bandTop = 0, seatY = 0;
    let P = 3, u = 3, slots = 46, Q = 2;                   // 像素画风：一格几个屏幕像素、合几个页面像素，座位隔几格；布景的格子细一档，一格 Q 个屏幕像素
    const pixels = global.YqkSprites.stage(() => wake(.25)), scene = X.backdrop(), cast = X.troupe(global.YqkSprites);
    const dots = () => pixels.active;
    const actors = new Map();                              // 名字 → 小人，按座位顺序
    let seats = [];
    const slideTime = .22;
    let slide = 0;
    const bits = [];                                       // 粒子
    const lasers = new Map();
    let focus = null, gaze = null;                         // 大家正看着哪；我指着进度条的哪儿
    let raf = 0, timer = 0, last = 0, lively = 0, dead = false, still = 0;
    const beat = () => Date.now() / 1000 * 1.05;           // 应援棒的拍子：各家时钟差不多，就挥得整齐

    // ---------------------------------------------------------------- 银幕的光
    const COLS = 12, ROWS = 5;
    const glow = new Float32Array(COLS * ROWS * 3).fill(46), want = new Float32Array(glow.length).fill(46);
    let wallDirty = true, backDirty = true, lightAt = 0;
    const tiny = document.createElement("canvas");
    tiny.width = COLS; tiny.height = ROWS;
    const tinyG = tiny.getContext("2d"), tinyData = tinyG.createImageData(COLS, ROWS);
    function setLight(rgb) {
      if (!rgb || rgb.length !== want.length) return;
      want.set(rgb);
      wake();
    }
    /** x 处往上看到的银幕是什么颜色、多亮、亮的地方偏哪边。 */
    function lightAtX(x) {
      const u = clamp((x - S.pic.x) / (S.pic.w || 1), 0, 1) * (COLS - 1);
      let r = 0, gg = 0, b = 0, sum = 0, side = 0, total = 0;
      for (let j = 1; j < ROWS; j++) for (let i = 0; i < COLS; i++) {
        const o = (j * COLS + i) * 3, d = abs(i - u), w = Math.exp(-d * d / 7) * (.5 + j * .3);
        r += glow[o] * w; gg += glow[o + 1] * w; b += glow[o + 2] * w; sum += w;
        const y = glow[o] * .3 + glow[o + 1] * .59 + glow[o + 2] * .11;
        side += (i - u) * y; total += y;
      }
      r /= sum; gg /= sum; b /= sum;
      const y = (r * .3 + gg * .59 + b * .11) / 255, top = max(r, gg, b, 1);
      const gain = min(255 / top, 1.25 + 60 / top), light = { rim: [r * gain, gg * gain, b * gain], power: clamp(.36 + pow(y, .7) * .95, .36, .98), dx: clamp(side / (total || 1) / 5, -1, 1), y };
      // 台口的暖灯带从背后勾一道边。影片越暗它占得越多，深色头发不会和暗处糊成一片；影片亮起来就让给影片
      const near = smooth.warm * (1 - smooth.house) * (1 - smooth.view), cozy = near * clamp(.72 - y * 1.7, .1, .72);
      if (cozy) { light.rim = mix(light.rim, AMBER, cozy); light.power = max(light.power, lerp(light.power, .74, near)); }
      return light;
    }
    const pow = Math.pow;

    // ---------------------------------------------------------------- 尺寸
    function fit() {
      const w = box.clientWidth, h = box.clientHeight, d = opts.dpr ? opts.dpr() : global.devicePixelRatio || 1;
      if (!w || !h) return;
      if (w !== S.w || h !== S.h) slide = 0;
      S.w = w; S.h = h; k = d;
      place();
      size(cAir, w, h);
      size(cBack, w, h);
      cRoom.width = round(w / 4); cRoom.height = round(h / 4);
      wallDirty = true;
      wake();
    }
    function size(canvas, w, h) {
      const cw = max(1, round(w * k)), ch = max(1, round(h * k));
      if (canvas.width !== cw || canvas.height !== ch) { canvas.width = cw; canvas.height = ch; }
      canvas.style.width = w + "px"; canvas.style.height = h + "px";
    }
    function place() {
      const n = max(1, seats.length), f = X.fit(S.w * k, S.h * k, n), dot = dots();
      const base = clamp(S.h * (S.view === "room" ? .0415 : .046), 16, 84);
      P = f.p; u = P / k; slots = f.pitch; Q = X.grain(P);
      box.style.setProperty("--u", u + "px");
      R = dot ? 14 * u : min(base, S.w * .9 / (n * 2.86 + .9));
      pitch = dot ? slots * u : R * 2.86;
      sit();
      const band = min(S.h, round(R * 7 + 130));
      if (bandTop !== S.h - band || cRow.width !== round(S.w * k)) {
        bandTop = S.h - band;
        size(cRow, S.w, band);
        cRow.style.top = bandTop + "px";
      }
      // 贴近看时分坐左右两角，中间留给字幕
      const left = Math.ceil(n / 2), tight = dot ? min(pitch, 42 * u) : R * 2.45;
      seats.forEach((name, i) => {
        const m = actors.get(name);
        if (!m) return;
        m.back = S.w / 2 + (i - (n - 1) / 2) * pitch;
        m.front = i < left ? R * 1.75 + i * tight : S.w - R * 1.75 - (n - 1 - i) * tight;
      });
      wallDirty = true;
      hung = "";
    }

    /** 坐后排时整排座位踩着地面灯带。 */
    function sit() { seatY = S.h - smooth.floor - (dots() ? 15 * u : R * 1.2); }
    const rear = () => S.view === "room";
    /** 小东西最高飘到哪。坐后排时只能碰到画面底边的 4%。 */
    const sill = () => rear() ? S.pic.y + S.pic.h * .96 : -1e9;
    /** 坐后排时，座位旁边的墙还有多宽。话和喊出来的字都挂在那里。 */
    const beside = () => max(20, 11 * u), wall = () => rear() ? S.w / 2 - seats.length * pitch / 2 - beside() - 14 : 0;
    const outer = m => m.x < S.w / 2 - 2 ? -1 : 1;         // 哪边是靠墙的那边

    // ---------------------------------------------------------------- 影厅和幕布
    let hung = "", drape = null, curtain = "";             // 像素影厅现在是按什么尺寸搭的、幕布画的是哪一刻
    const top = () => round(S.h * k) - ceil(S.h * k / Q) * Q;                    // 布景从底边对齐，最上面一行可能露半格
    function hang() {
      const p = S.pic, key = [S.w, S.h, k, P, p.x, p.y, p.w, p.h, seats.length].join();
      if (hung === key) return;
      hung = key; curtain = "";
      scene.layout(ceil(S.w * k / Q), ceil(S.h * k / Q), { x: p.x * k / Q, y: (p.y * k - top()) / Q, w: p.w * k / Q, h: p.h * k / Q }, (seats.length * slots + 6) * P / Q, P / Q);
    }
    function pixelBack(t) {
      const p = S.pic, w = ceil(S.w * k / Q) * Q, h = ceil(S.h * k / Q) * Q, now = [smooth.open, S.open !== smooth.open ? t : "", lit].join();
      hang();
      if (curtain !== now) { curtain = now; drape = scene.drawDrape(smooth.open, smooth.house, t, S.open !== smooth.open); }
      b.setTransform(1, 0, 0, 1, 0, 0);
      b.imageSmoothingEnabled = false;
      b.globalCompositeOperation = "copy";
      b.drawImage(mural, 0, top(), w, h);
      b.globalCompositeOperation = "destination-out";
      b.fillRect(round(p.x * k), round(p.y * k), round(p.w * k), round(p.h * k));
      b.globalCompositeOperation = "source-over";
      b.drawImage(drape, 0, top(), w, h);
      b.setTransform(k, 0, 0, k, 0, 0);
      carve(b, 0);
    }
    let mural = null, lit = 0;
    /** 墙和光只画四分之一大，铺上去时再放大：本来就是糊的。 */
    function drawWalls() {
      if (dots()) { hang(); mural = scene.drawWall(glow, COLS, ROWS, smooth.house, smooth.warm); lit++; return; }
      const c = cRoom.getContext("2d"), w = cRoom.width, h = cRoom.height, s = w / S.w, p = S.pic;
      const house = smooth.house;
      for (let i = 0; i < COLS * ROWS; i++) {
        tinyData.data[i * 4] = glow[i * 3]; tinyData.data[i * 4 + 1] = glow[i * 3 + 1]; tinyData.data[i * 4 + 2] = glow[i * 3 + 2]; tinyData.data[i * 4 + 3] = 255;
      }
      tinyG.putImageData(tinyData, 0, 0);
      c.globalCompositeOperation = "source-over";
      c.globalAlpha = 1;
      const wall = c.createLinearGradient(0, 0, 0, h);
      wall.addColorStop(0, css(mix([9, 9, 14], [74, 48, 40], house * .8)));
      wall.addColorStop(.75, css(mix([6, 6, 10], [54, 34, 32], house * .8)));
      wall.addColorStop(1, css(mix([4, 4, 7], [34, 21, 22], house * .8)));
      c.fillStyle = wall;
      c.fillRect(0, 0, w, h);
      // 银幕的余光：把画面缩成几个色块再放大，自然就糊开了
      const x = p.x * s, y = p.y * s, pw = p.w * s, ph = p.h * s;
      c.save();
      c.globalCompositeOperation = "lighter";
      c.imageSmoothingEnabled = true;
      c.imageSmoothingQuality = "high";
      c.filter = "blur(" + max(4, pw * .035).toFixed(1) + "px)";
      c.globalAlpha = .62 * (1 - house * .5);
      c.drawImage(tiny, x - pw * .045, y - ph * .06, pw * 1.09, ph * 1.12);
      c.globalAlpha = .28 * (1 - house * .5);
      c.drawImage(tiny, x - pw * .16, y - ph * .2, pw * 1.32, ph * 1.4);
      // 地面的倒影
      c.globalAlpha = .34 * (1 - house * .5);
      c.translate(0, y + ph);
      c.scale(1, -1);
      c.drawImage(tiny, 0, ROWS - 2, COLS, 2, x - pw * .03, -(h - y - ph) * 1.1, pw * 1.06, (h - y - ph) * 1.1);
      c.restore();
      const fall = c.createRadialGradient(w / 2, y + ph * .5, ph * .55, w / 2, y + ph * .55, w * .62);
      fall.addColorStop(0, "rgba(0,0,0,0)"); fall.addColorStop(1, "rgba(0,0,0," + (.72 - .4 * house).toFixed(2) + ")");
      c.fillStyle = fall;
      c.fillRect(0, 0, w, h);
      if (house > .02) for (const u of [.045, .955]) {     // 壁灯
        const lx = w * u, ly = h * .3, lamp = c.createRadialGradient(lx, ly, 0, lx, ly, h * .4);
        lamp.addColorStop(0, "rgba(255,196,128," + (.5 * house).toFixed(3) + ")"); lamp.addColorStop(1, "rgba(255,170,100,0)");
        c.fillStyle = lamp;
        c.fillRect(0, 0, w, h);
      }
    }

    function drawDrape(c, t) {
      const o = smooth.open, p = S.pic, rest = max(0, p.x * .66), edge = max(0, p.x * .06);
      const full = p.x + p.w / 2 + 6 - edge, wide = lerp(full, rest, ease(o)), top = 0, high = p.y + p.h + (S.h - p.y - p.h) * .34;
      if (wide < 1) return;
      const moving = S.open !== o;
      const bright = .24 + .56 * smooth.house, wave = moving ? sin(t * 7) * 3 : 0;
      for (const dir of [1, -1]) {
        c.save();
        if (dir < 0) { c.translate(S.w, 0); c.scale(-1, 1); }
        const light = lightAtX(dir > 0 ? p.x : p.x + p.w);
        const folds = 9, grad = c.createLinearGradient(edge, 0, edge + wide, 0);
        for (let i = 0; i <= folds * 4; i++) {
          const u = i / (folds * 4), f = .5 + .5 * sin(u * folds * TAU + .8), near = pow(u, 3) * light.power * .5;
          grad.addColorStop(u, css(mix(mix([20, 5, 10], [150, 30, 44], (.12 + .88 * f) * bright * 1.15), light.rim, near * f * .55)));
        }
        c.fillStyle = grad;
        c.beginPath();
        c.moveTo(edge, top);
        c.lineTo(edge + wide, top);
        c.bezierCurveTo(edge + wide - 4 + wave, top + high * .35, edge + wide + wave * 1.5, top + high * .7, edge + wide + wave, high);
        for (let i = folds; i > 0; i--) {                  // 下摆的小波浪
          const x1 = edge + wide * i / folds, x0 = edge + wide * (i - 1) / folds;
          c.quadraticCurveTo((x0 + x1) / 2, high + min(14, wide / folds * .4), x0, high);
        }
        c.closePath();
        c.fill();
        const shade = c.createLinearGradient(0, top, 0, high);
        shade.addColorStop(0, "rgba(0,0,0,.62)"); shade.addColorStop(.16, "rgba(0,0,0,.1)"); shade.addColorStop(.8, "rgba(0,0,0,.05)"); shade.addColorStop(1, "rgba(0,0,0,.45)");
        c.fillStyle = shade;
        c.fill();
        c.restore();
      }
    }
    /** 墙、画面的洞、幕布。画面合着幕时，幕布盖住洞。 */
    function drawBack(t) {
      const on = S.view === "room" || !!flying;
      if (cBack.hidden === on) cBack.hidden = !on;
      if (S.view !== "room" || !(backDirty || S.open !== smooth.open)) return;
      if (dots() && !mural) return;
      backDirty = false;
      if (dots()) return pixelBack(t);
      const p = S.pic;
      b.setTransform(k, 0, 0, k, 0, 0);
      b.globalCompositeOperation = "copy";
      b.imageSmoothingQuality = "high";
      b.drawImage(cRoom, 0, 0, S.w, S.h);
      b.globalCompositeOperation = "destination-out";
      b.beginPath(); b.roundRect(p.x, p.y, p.w, p.h, 3); b.fill();
      b.globalCompositeOperation = "source-over";
      drawDrape(b, t);
      carve(b, 0);
    }
    /** 露出页面自己的东西。几块叠在一起也只算一块。 */
    function carve(c, top) {
      if (!S.holes.length && !blinds.size && !bars.top.now && !bars.bottom.now) return;
      c.save();
      c.globalCompositeOperation = "destination-out";
      c.globalAlpha = 1;
      c.fillStyle = "#000";
      c.beginPath();
      for (const h of S.holes) c.roundRect(h.x, h.y - top, h.w, h.h, h.r || 0);
      for (const q of blinds.values()) if (q.now) c.rect(q.x, q.foot - q.now - top, q.w, q.now);
      if (bars.top.now) c.rect(0, -top, S.w, bars.top.now);
      if (bars.bottom.now) c.rect(0, S.h - bars.bottom.now - top, S.w, bars.bottom.now + 1);
      c.fill();
      c.restore();
    }

    // ---------------------------------------------------------------- 换座位：画面的静帧从旧位置飞到新位置
    let flying = null;
    /** url 先盖住现在的画面，盖好了回一声 still；再说 to 就飞过去；什么都不说就撤掉。 */
    async function setFly(msg) {
      if (msg.url) {
        if (flying) flying.img.remove();
        const mine = flying = { img: el("img", "hall-fly") };
        put(mine.img, msg.from);
        mine.from = msg.from;
        mine.img.src = msg.url;
        box.insertBefore(mine.img, cRow);
        try { await mine.img.decode(); } catch (e) { void e; }
        if (flying === mine) requestAnimationFrame(() => requestAnimationFrame(() => report({ t: "still" })));
      } else if (msg.to && flying) {
        const from = flying.from, to = msg.to, time = { duration: msg.ms, easing: "cubic-bezier(.32, .9, .24, 1)", fill: "both" };
        put(flying.img, to);
        flying.img.animate([{ transform: `translate(${from.x - to.x}px, ${from.y - to.y}px) scale(${from.w / to.w}, ${from.h / to.h})` }, { transform: "none" }], time);
        cBack.animate([{ opacity: msg.room ? 0 : 1 }, { opacity: msg.room ? 1 : 0 }], time);
        wake(msg.ms / 1000 + .2);
      } else if (flying) {
        flying.img.remove();
        flying = null;
        for (const anim of cBack.getAnimations()) anim.cancel();
        wake(.2);
      }
    }
    const put = (node, r) => { node.style.cssText = `left:${r.x}px;top:${r.y}px;width:${r.w}px;height:${r.h}px`; };

    // ---------------------------------------------------------------- 粒子
    function add(p) {
      if (S.calm || bits.length >= 260) return null;
      const bit = { t: 0, life: 1, vx: 0, vy: 0, g: 0, spin: 0, rot: 0, size: R * .4, ...p };
      bits.push(bit);
      return bit;
    }
    /** 头顶飘字从哪开始。正在说话就从气泡上面冒，别被气泡挡住。 */
    const above = m => min(m.py - R * 1.9, m.tag && m.tagY ? m.tagY - R * .45 : 1e9);
    const word = (m, text, more) => add({ kind: "text", text, x: m.px + (random() - .5) * R * 1.4, y: above(m), vx: (random() - .5) * R * 1.4, vy: -R * (1.3 + random()),
      g: R * .6, life: 1.1 + random() * .4, rot: (random() - .5) * .5, size: R * (.52 + random() * .22), color: m.paint.name, ...more });
    /** 坐后排时，字和爱心从两个脑袋中间的空档往上冒，靠自己这边一点，两个人一起笑也不叠字。side 是哪一边。 */
    const nook = (m, side, more) => ({ x: m.px + side * pitch * (dots() ? .4 : .5), y: m.py - R * .3, vx: 0, vy: -R * 1.45, ...more });
    const love = (m, side, more) => add({ kind: "heart", x: m.px + (random() - .5) * R * 1.6, y: m.py - R * 2.5, vx: (random() - .5) * R, vy: -R * (1.2 + random()), life: 1.5, size: R * (.3 + random() * .2), color: [255, 118, 144], rot: (random() - .5) * .5,
      ...more, ...(rear() ? nook(m, side, { x: m.px + side * pitch * (.38 + random() * .2), y: m.py - R * random() * .6, vy: -R * (1 + random() * .6) }) : {}) });
    /** 撒纸屑。坐后排时从两边墙脚往上喷，再贴着墙飘下来，不盖画面。 */
    function confetti(n) {
      const wide = S.pic.x, edge = rear() && wide > 24;
      for (let i = 0; i < n; i++) {
        const p = add({ kind: "paper", edge, x: random() * S.w, y: -10 - random() * S.h * .2, vx: (random() - .5) * 60, vy: 90 + random() * 120, g: 60, life: 2.6 + random(), spin: (random() - .5) * 6, flip: 5 + random() * 7, size: R * .24, color: hsl(random() * 360, .8, .66) });
        if (!p || !edge) continue;
        const from = wide * (.3 + random() * .25), to = wide * random();
        Object.assign(p, { x: from, y: S.h - 70, vx: (to - from) / 1.6, vy: -S.h * (.75 + random() * .75), g: S.h * .95, drag: .35, life: 2 + random() });
        if (i % 2) { p.x = S.w - from; p.vx = -p.vx; }
      }
    }
    function heart(c, s) {
      c.beginPath();
      c.moveTo(0, s * .34);
      c.bezierCurveTo(-s * .95, -s * .28, -s * .5, -s * .95, 0, -s * .42);
      c.bezierCurveTo(s * .5, -s * .95, s * .95, -s * .28, 0, s * .34);
    }
    function burst(x, y, n, color, reach = R) {
      for (let i = 0; i < n; i++) {
        const q = i / n * TAU + random() * .4;
        add({ kind: "ray", x: x + cos(q) * reach * .35, y: y + sin(q) * reach * .35, vx: cos(q) * reach * 3.2, vy: sin(q) * reach * 3.2, life: .32, rot: q, size: reach * .34, color, drag: 7 });
      }
    }
    /** 坐后排时，小东西飘到 4% 那条线就看不见了。half 是它半个身子有多高。 */
    const veil = (p, y, half) => rear() && p.kind !== "text" && p.kind !== "paper" && !p.path ? clamp((y - half - sill()) / (R * .3), 0, 1) : 1;
    function drawBit(p) {
      const spent = p.t / p.life, pop = min(1, p.t / .1);
      let x = p.x, y = p.y, fade = p.fade === false ? 1 : 1 - ease((spent - .6) / .4);
      if (p.edge && x > S.pic.x - 3 * u && x < S.pic.x + S.pic.w + 3 * u && y < S.pic.y + S.pic.h) return;
      if (!dots()) fade *= veil(p, y, p.size * .5);
      if (!fade) return;
      a.save();
      a.globalAlpha = fade;
      if (p.kind === "text" && p.board && rear()) {        // 挂在墙上的那句，位置每次现算，座位多一个少一个都跟着走
        x = S.w / 2 + p.board * (seats.length * pitch / 2 + beside() + p.wide * p.size / 2);
        y = seatY - (dots() ? 21 * u : R * 1.4);
      } else if (p.kind === "text" && rear()) {
        y = max(y, sill() + p.size * .7);
      } else if (p.kind === "text") {
        // Actors move when the control bar appears. Keep reactions above the
        // current heads, including a third friend joining an existing chorus.
        const half = Math.min(S.w / 2, p.size * (.5 * p.text.length + .34));
        x = clamp(x, half, S.w - half);
        const row = seatY - bars.bottom.now - R * (p.shout ? 4.7 : 3.1);
        y = min(y, row - p.size*.6);
        for (const m of actors.values()) {
          if (!m.spot || gone(m) || abs(m.x-x) > half+R*1.15) continue;
          y = min(y, m.spot.top[1] - p.size*.8 - (p.shout ? R*1.2 : 0));
        }
        y = max(bars.top.now + p.size*.7, y);
      }
      if (dots()) { a.restore(); return drawDot(p, x, y, fade); }
      a.translate(x, y);
      a.rotate(p.rot);
      if (p.kind === "text") {
        a.scale(pop, pop);
        a.font = "800 " + p.size.toFixed(1) + "px " + (p.font || '"Microsoft YaHei UI", "Microsoft YaHei", sans-serif');
        a.textAlign = "center"; a.textBaseline = "middle";
        a.lineJoin = "round"; a.lineWidth = p.size * .2; a.strokeStyle = "rgba(12,12,18,.72)";
        a.strokeText(p.text, 0, 0);
        a.fillStyle = css(p.color);
        a.fillText(p.text, 0, 0);
      } else if (p.kind === "heart") {
        a.scale(pop, pop);
        heart(a, p.size);
        a.lineWidth = p.size * .16; a.strokeStyle = "rgba(20,8,14,.5)"; a.stroke();
        a.fillStyle = css(p.color); a.fill();
      } else if (p.kind === "ray") {
        a.strokeStyle = css(p.color); a.lineCap = "round"; a.lineWidth = max(1.4, R * .07 * (1 - spent));
        a.beginPath(); a.moveTo(0, 0); a.lineTo(p.size * (1 - spent), 0); a.stroke();
      } else if (p.kind === "corn") {
        const s = p.size;
        a.fillStyle = "#e9c878"; a.beginPath(); a.arc(s * .1, s * .14, s * .62, 0, TAU); a.fill();
        a.fillStyle = "#fff4d2"; for (const [x, y, r] of [[-.34, -.1, .5], [.3, -.22, .5], [0, .26, .42]]) { a.beginPath(); a.arc(x * s, y * s, r * s, 0, TAU); a.fill(); }
      } else if (p.kind === "tear") {
        a.fillStyle = "rgba(150,208,255,.95)"; a.beginPath(); a.ellipse(0, 0, p.size * .5, p.size * .8, 0, 0, TAU); a.fill();
      } else if (p.kind === "paper") {
        a.scale(1, cos(p.t * p.flip));
        a.fillStyle = css(p.color); a.fillRect(-p.size / 2, -p.size / 4, p.size, p.size / 2);
      }
      a.restore();
    }
    /** 像素画风的粒子：小图整数倍放大，不转不糊，淡出分几级。 */
    function drawDot(p, x, y, fade) {
      let c, q = P;
      if (p.kind === "paper") {
        const flat = abs(cos(p.t * p.flip)) < .5;
        a.save(); a.setTransform(1, 0, 0, 1, 0, 0); a.globalAlpha = ceil(fade * 4) / 4; a.fillStyle = css(p.color);
        a.fillRect(round(x * k / P) * P, round(y * k / P) * P, flat ? P * 2 : P, flat ? P : P * 2); a.restore();
        return;
      }
      if (p.kind === "text") {
        if (p.text === "z") c = X.sprite("z");
        else if (p.text === "！") c = X.sprite("bang");
        else { c = X.text(p.text, p.color); q = max(1, round(p.size * k * 1.25 / X.GLYPH)); }
      } else if (p.kind === "heart") c = X.sprite(p.size < R * .34 ? "heart0" : p.size < R * .55 ? "heart1" : "heart2");
      else if (p.kind === "corn") c = X.sprite(p.size > R * .17 ? "corn1" : "corn0");
      else if (p.kind === "tear") c = X.sprite("tear");
      else c = X.sprite(p.kind === "note" ? "note" : p.t < p.life * .55 ? "star" : "dot", p.color);
      const w = c.width * q, h = c.height * q;
      if (!(fade *= veil(p, y, h / 2 / k))) return;
      a.save();
      a.setTransform(1, 0, 0, 1, 0, 0);
      a.imageSmoothingEnabled = false;
      a.globalAlpha = ceil(clamp(fade, 0, 1) * 4) / 4;
      const pop = p.kind === "text" && p.t < .07 ? q * 2 : 0;       // 冒出来那一下先矮两格
      a.drawImage(c, round(x * k - w / 2), round(y * k - h / 2) + pop, w, h);
      a.restore();
    }
    function stepBits(dt) {
      for (let i = bits.length - 1; i >= 0; i--) {
        const p = bits[i];
        p.t += dt;
        if (p.path) {                                      // 丢出去的东西：按时到，落点跟着人走
          const u = clamp(p.t / p.path.time, 0, 1), to = p.path.to();
          p.x = lerp(p.path.x, to[0], u); p.y = lerp(p.path.y, to[1], u) - sin(u * PI) * p.path.arc;
          p.rot += p.spin * dt;
          if (u >= 1) { const hit = p.path.hit; p.path = null; p.t = p.life * .45; p.vx = (random() - .5) * R * 5; p.vy = -R * (2 + random() * 3); p.g = R * 26; if (hit) hit(); }
        } else {
          if (p.drag) { p.vx -= p.vx * p.drag * dt; p.vy -= p.vy * p.drag * dt; }
          p.vy += p.g * dt; p.x += p.vx * dt; p.y += p.vy * dt; p.rot += p.spin * dt;
        }
        if (p.t >= p.life) bits.splice(i, 1);
      }
    }

    // ---------------------------------------------------------------- 小人
    function create(info) {
      return { name: info.name, body: C.createBody(), look: null, paint: null, state: "watch", act: null, x: 0, back: 0, front: 0, px: 0, py: 0,
        phase: random() * 9, fidget: 4 + random() * 9, glance: null, talk: 0, blush: 0, peek: 0, walk: null, spot: null, tag: null, npc: !!info.npc, idle: 0, nap: 0, press: 0, sway: 0, mess: 0 };
    }
    const leavers = [];                                    // 走掉的人：从别人身后走出去，座位马上让出来
    function setSeats(list) {
      const next = new Map(list.map(i => [i.name, !!i.npc])), first = !seats.length;
      const changed = seats.length !== list.length ||
        list.some((v, i) => v.name !== seats[i] || actors.get(v.name)?.npc !== !!v.npc);
      const oldRadius = R;
      // A vacated slot must be free *before* its neighbours close the gap.
      // A short sparkle remains at the seat, never the departed user's image.
      for (const [name, m] of actors) if (next.get(name) !== m.npc) {
        if (dots() && S.view === "room" && !S.calm && m.spot && !m.npc && leavers.length < 6) leavers.push({ m, t: 0, x: m.x, to: m.x < S.w / 2 ? -pitch : S.w + pitch });
        else if (m.spot && !S.calm) burst(...m.spot.head, 8, m.paint.glow, R * .7);
        drop(m);
      }
      list.forEach((info, i) => {
        let m = actors.get(info.name);
        const fresh = !m;
        if (!m) actors.set(info.name, m = create(info));
        m.art = global.YqkSprites.valid(info.look?.art) ? info.look.art : "";
        const look = C.lookOf(info.name, info.look), key = look.kind + look.hue + m.art;
        if (m.key !== key) {
          m.look = look; m.paint = C.paint(look);
          if (m.key) { m.body.kick("squash", 5); burst(m.px, m.py - R, 10, m.paint.glow, R * 1.2); }
          m.key = key;
        }
        m.me = !!info.me; m.npc = !!info.npc; m.ghost = !!info.ghost;
        if (m.state !== info.state) m.since = 0;
        m.state = info.state || "watch";
        m.shield = info.shield === true && !m.npc;
        if (!m.shield && m.act?.shield) m.act = null;
        m.note = info.note || ""; m.brief = info.brief || "";
        m.order = i;
        if (fresh) m.walk = first || S.calm ? null : { t: 0, time: .78 };
        if (changed) m.start = fresh || m.walk?.t < 0 ? null : m.x;
      });
      seats = list.map(i => i.name);
      place();
      // All incumbents use the same interpolation. Skip the slide when a
      // resize has enlarged the sprites or a new ordering crosses old slots.
      if (changed) {
        let last = -Infinity;
        slide = first || S.calm || oldRadius < R ? 0 : slideTime;
        for (const name of seats) {
          const m = actors.get(name);
          if (m.start == null) continue;
          if (m.start <= last) slide = 0;
          last = m.start;
        }
        for (const m of actors.values()) {
          if (m.start == null && m.walk) m.walk.t = -slide;
          if (m.start == null || !slide) m.x = lerp(m.back, m.front, smooth.view);
          if (m.walk) { m.walk.from = m.x < S.w / 2 ? -R * 3 : S.w + R * 3; if (dots() && S.view === "room") m.walk.time = clamp(abs(m.x - m.walk.from) / (92 * u), .8, 2.6); }
        }
      }
      wake(1);
    }
    function drop(m) { if (m.tag) m.tag.remove(); actors.delete(m.name); lasers.get(m.name)?.tag?.remove(); lasers.delete(m.name); lures.delete(m.name); }

    const gone = m => m.state === "away" || actors.get(m.name) !== m;
    function neighbor(m) {
      let best = null;
      for (const o of actors.values()) if (o !== m && !gone(o) && (!best || abs(o.x - m.x) < abs(best.x - m.x))) best = o;
      return best;
    }
    const STROKE = .3;                                     // 摸一下多久（秒）
    function perform(name, id, to) {
      const m = actors.get(name), act = ACTS[id];
      if (!m || !Object.hasOwn(ACTS, id) || gone(m)) return;
      const target = to && to !== name ? actors.get(to) : null, near = neighbor(m);
      const toward = o => Math.sign(o.x - m.x) || 1;
      if (id === "pat" && target && !S.calm && m.act?.id === "pat" && m.act.target === target && m.act.t > .4) {      // 手没拿开，接着摸
        m.act.t = .4 + (m.act.t - .4) % STROKE;
        react(target, m, "petted");
        wake(act.dur);
        return;
      }
      m.act = { id, t: 0, target: target && !gone(target) ? target : null, side: near ? toward(near) : m.x < S.w / 2 ? 1 : -1, dir: target ? toward(target) : near ? toward(near) : 1, seen: {} };
      m.idle = 0; m.nap = 0;
      if (S.calm) { const e = m.act; setTimeout(() => { if (m.act === e) { m.act = null; wake(); } }, 1800); }
      if (id === "shock") m.body.kick("y", 9);
      // 别人听到动静会看一眼
      if (["laugh", "shock", "clap", "cry"].includes(id)) for (const o of actors.values())
        if (o !== m && !o.act && !gone(o) && random() < (o === near ? .9 : .4)) o.glance = { at: m, t: -.15 - random() * .35, for: .9 + random() * .6 };
      // A targeted return throw is part of a relay, not a coincidental reaction.
      if (!(id === "popcorn" && target)) together(m, id);
      wake(act.dur);
    }

    // One headline at a time, above the confetti. Refresh the counter instead
    // of stacking the previous recipient's score across the new one.
    let headline = null;
    /** who 是这句话说的几个人。坐后排时挂到离他们近的那面墙上，墙太窄就在他们的名牌上亮 brief。 */
    function shout(text, who, size, color, brief) {
      if (S.calm) return;
      const at = { text, x: who.reduce((s, o) => s + o.px, 0) / who.length, y: min(...who.map(o => o.py)) - R * 3.5, vy: -R * .5, size, color, t: 0, board: 0 };
      if (rear()) {
        const room = wall(), wide = [...text].reduce((s, c) => s + (c > "\u2000" ? 1 : .55), .3) * 1.25;       // 几个字宽
        const near = at.x < S.w / 2 - 2 ? -1 : 1, taken = side => [...actors.values()].some(o => o.tag && o.wing === side), side = taken(near) && !taken(-near) ? -near : near;
        at.size = min(max(size, 16), R * 1.2, room / wide);
        if (at.size * 1.25 < 20 || taken(side)) {
          for (const o of who) note(o, brief, 1900);
          if (headline) headline.life = 0;                 // 墙上那句旧的收掉，别两处都喊
          return;
        }
        Object.assign(at, { board: side, wide, vy: 0 });
      }
      if (headline && bits.includes(headline)) return void Object.assign(headline, at);
      if (bits.length >= 260) bits.shift();
      headline = add({ kind: "text", life: 1.8, shout: true, ...at });
    }

    // 差不多同时做了同一个动作，就算默契
    const recent = [];
    let chorus = null;
    function together(m, id) {
      const now = performance.now();
      while (recent.length && now - recent[0].at > 1600) recent.shift();
      const same = recent.filter(r => r.id === id && r.m !== m && !gone(r.m) && !r.m.npc && !m.npc);
      recent.push({ id, m, at: now });
      if (!same.length || ACTS[id].hidden) return;
      const who = [m, ...new Set(same.map(r => r.m))], more = chorus && chorus.id === id && now - chorus.at < 1800;      // 又多了一个人：改刚才那句，不另喊一句
      shout(who.length > 2 ? "全场默契×" + who.length : "默契", who, more ? min(R * (.56 + .05 * who.length), S.w / 9) : R * .6, [255, 226, 160], who.length > 2 ? "默契×" + who.length : "默契！");
      if (!more && rear()) for (const o of who) burst(o.px, o.py - R * 1.5, 8, [255, 222, 150], R * 1.5);
      else if (!more) burst(who.reduce((s, o) => s + o.px, 0) / who.length, min(...who.map(o => o.py)) - R * 3.9, 14, [255, 222, 150], R * 1.5);
      chorus = { id, at: now };
      if (who.length > 2) confetti(more ? 24 : 56);
    }

    /** 爆米花一个传一个。人数由房间服务器数，这里等丢到了再喊。 */
    function setRelay(msg) {
      const m = actors.get(msg.to);
      if (!m || S.calm) return;
      setTimeout(() => {
        if (dead || !S.live || gone(m) || S.calm) return;
        chorus = null;
        const n = msg.relay, big = min(1.5, .8 + n * .07);
        shout("接力×" + n, [m], R * big, [255, 214, 120], "接力×" + n);
        burst(m.px, m.py - R * (rear() ? 1.5 : 3), 10 + min(14, n * 2), [255, 222, 150], R * (1 + big * .5));
        if (n >= 5) for (let i = 0; i < 24; i++) add({ kind: "corn", x: m.px + (random() - .5) * R * 5, y: rear() ? sill() + random() * R * .8 : m.py - R * 4 - random() * R * 3, vx: (random() - .5) * R * 2, vy: R * random(), g: R * 9, life: 1.5 + random() * .6, size: R * .2, spin: 5 });
        wake(2);
      }, 1150);
    }

    /** 动作进行到某一刻时冒出来的东西。 */
    function effects(m, e, was) {
      const t = e.t, hit = (key, at) => { if (was < at && t >= at && !e.seen[key]) return (e.seen[key] = true); };
      const every = (gap, from, to) => t > from && t < to && Math.floor(t / gap) !== Math.floor(was / gap);
      const spot = m.spot;
      if (!spot) return;
      if (e.id === "laugh" && every(.24, .1, 2.1)) {       // 左一声右一声，字不叠在一起
        const n = e.seen.ha = (e.seen.ha || 0) + 1, side = m.thin && rear() ? -outer(m) : n % 2 ? 1 : -1;      // 表情泡在外侧，字就都走里侧
        word(m, m.paint.animal ? "喵" : "哈", rear() ? nook(m, side, { vy: -R * (1.3 + random() * .4), rot: 0 }) : { x: m.px + side * R * (.62 + random() * .2), vx: side * R * (.45 + random() * .3), vy: -R * 2.1, rot: side * (.05 + random() * .2) });
      }
      if (e.id === "clap" && every(TAU / 22, .2, 2.1)) burst((spot.left[0] + spot.right[0]) / 2, (spot.left[1] + spot.right[1]) / 2 - R * .1, 6, [255, 236, 190], R * .8);
      if (e.id === "shock" && hit("bang", .05)) { add({ kind: "text", text: "！", x: m.px + R * .2, y: m.py - R * 2.7, vy: -R * .5, life: 1.3, size: R * 1.25, color: [255, 226, 120], ...(rear() ? nook(m, m.thin ? -outer(m) : outer(m), { y: m.py - R * .9, vy: -R * .4 }) : {}) }); burst(m.px, m.py - R * 1.4, 12, [255, 236, 190], R * 1.5); }
      if (e.id === "cry" && every(.13, .4, 3.1)) for (const s of [-1, 1]) add({ kind: "tear", x: spot.head[0] + s * R * .55, y: spot.head[1] + R * .1, vx: s * R * (1.6 + random()), vy: -R * (1.6 + random() * 1.4), g: R * 13, life: .75, size: R * .16 });
      if (e.id === "heart") {
        if (e.target) {
          if (hit("fly", .7)) send(m, e.target, "heart", { size: R * .62, time: .75, arc: R * 1.6 }, () => { e.target.blush = 2.4; react(e.target, m, "petted"); burst(e.target.px, e.target.py - R * 1.6, 10, [255, 150, 170]); });
        } else if (every(.32, .55, 2.2)) love(m, (e.seen.love = -(e.seen.love || 1)));
      }
      if (e.id === "popcorn") {
        if (e.target) { if (hit("throw", .6)) for (let i = 0; i < 6; i++) send(m, e.target, "corn", { size: R * .19, time: .5 + i * .045, arc: R * (rear() ? .8 + random() * .6 : 1.1 + random() * .8), late: i }, i ? null : () => react(e.target, m, "bonk")); }
        else if (every(.74, .3, 2.8)) for (let i = 0; i < 2; i++) add({ kind: "corn", x: m.px + (random() - .5) * R * .6, y: m.py - R * .7, vx: (random() - .5) * R * 5, vy: -R * (2.4 + random() * 2), g: R * 20, life: .9, size: R * .15, spin: 6 });
      }
      if (e.id === "pat" && e.target && !gone(e.target) && dots() && t > .3 && t < 2 && floor(t / STROKE) !== floor(was / STROKE)) stroke(e.target, m);
      if (e.id === "pat" && e.target && !gone(e.target)) {
        if (hit("start", .25)) react(e.target, m, "petted");
        if (every(.42, .5, 1.9)) love(e.target, e.dir, { x: e.target.px + (random() - .5) * R, y: e.target.py - R * 2.1, vy: -R * 1.1, vx: (random() - .5) * R * .6, life: 1.2, size: R * .24, color: [255, 128, 150] });
        if (e.target.paint.animal && hit("purr", .8)) word(e.target, "咕噜", { size: R * .46, ...(rear() ? nook(e.target, e.dir) : {}) });      // 胳膊从那边来，字走这边
      }
      if (e.id === "hide" && every(.5, .3, 1.7)) add({ kind: "tear", x: spot.head[0] + (random() < .5 ? -1 : 1) * R * 1.1, y: spot.head[1] - R * .3, vx: 0, vy: R * .6, life: .7, size: R * .17 });
    }
    /** 又摸了一下。几个人一起摸就一起数，停三秒重新数。 */
    function stroke(m, hand) {
      const now = performance.now();
      if (!m.pats || now - m.pats.at > 3000) m.pats = { n: 0, bit: null };
      const c = m.pats, side = m.x > S.w / 2 ? -1 : 1;
      c.n++; c.at = now;
      if (c.n >= 15) m.mess = last + 2.6;                  // 摸太久，头发炸起来了
      if (c.n < 5) return;
      const count = "摸摸×" + c.n;
      if (rear()) note(m, count, 1600, "#ffbccd");         // 坐后排写在名牌上，靠近看时飘在头旁边
      else {
        if (!c.bit || !bits.includes(c.bit)) c.bit = add({ kind: "text", text: "", x: 0, y: 0, vy: 0, life: 1.5, size: R * .5, color: [255, 190, 205] });
        if (c.bit) Object.assign(c.bit, { text: count, x: m.px + side * R * 2.5, y: m.tag ? above(m) : m.py - R * 1.5, t: .08 });
      }
      if (c.n % 20) return;
      for (let i = 0; i < 10; i++) add({ kind: "heart", x: m.px + (i % 2 ? 1 : -1) * R * (.7 + random() * .6), y: m.py - R * (1.2 + random() * .8), vx: (i % 2 ? 1 : -1) * R * (.6 + random() * 2.4), vy: -R * (rear() ? 1 + random() * 1.4 : 2 + random() * 2.5), g: R * 3, life: 1.3, size: R * (.28 + random() * .4), color: [255, 118, 144] });
      const away = m.x < hand.x ? -1 : 1;                  // 爱心往两边散，字走没有胳膊的那边
      word(m, m.paint.animal ? "呼噜呼噜" : c.n > 20 ? "要秃啦" : "嘿嘿", { rot: 0, size: R * .62, life: 1.6, ...(rear() ? nook(m, away, { x: m.px + away * pitch * .56, vy: -R }) : { x: m.px, vx: 0 }) });
    }
    function send(m, target, kind, { size, time, arc }, hit) {
      const from = target.x < m.x ? m.spot.left : m.spot.right;
      const dx = kind === "corn" ? (random() - .5) * R * .5 : 0;
      // Pick one landing point per grain. Randomizing on each frame looked like jitter.
      add({ kind, size, life: time + .7, spin: kind === "corn" ? 9 : 0, color: [255, 118, 144],
        path: { x: from[0], y: from[1], time, arc, hit: hit && (() => { if (!gone(target) && actors.get(target.name) === target) hit(); }), to: () => target.spot ? [target.spot.head[0] + dx, target.spot.head[1] - R * .5] : [target.px, target.py - R] } });
    }
    function react(m, from, id) {
      if (id === "petted" && m.act?.id === "petted") { m.act.t = min(m.act.t, .5); return; }
      if (gone(m) || (m.act && !ACTS[m.act.id].hidden)) return;
      m.act = { id, t: 0, target: null, side: Math.sign(from.x - m.x) || 1, dir: Math.sign(from.x - m.x) || 1, seen: {} };
      m.nap = 0; m.idle = 0;
      wake(ACTS[id].dur);
    }

    const BUCKET = C.props.bucket(), REMOTE = C.props.remote();
    function stepActor(m, t, dt) {
      // Hold a single hide pose, without replaying the action or its effects on each room tick.
      if (m.shield && !m.act && !m.walk)
        m.act = { id: "hide", shield: true, t: ACTS.hide.at, side: 1, dir: 1, seen: {} };
      const p = { ...REST }, house = smooth.house;
      let mood = { eyes: "open", mouth: "smile", blush: m.blush > 0 ? min(1, m.blush) : 0 };
      m.blush = max(0, m.blush - dt);
      if (m.mess && t > m.mess) {                          // 甩甩头，头发顺回去
        m.mess = 0;
        if (m.spot) burst(m.spot.top[0], m.spot.top[1] + R * .3, 7, m.paint.glow, R * .9);
      }
      m.idle += dt; m.since = (m.since || 0) + dt;
      const assigned = lerp(m.back, m.front, smooth.view);
      m.x = slide && m.start != null ? lerp(assigned, m.start, ease(slide / slideTime)) : assigned;
      p.lit = lerp(.13, .92, house);
      // 平时：看银幕中间，有激光点就看激光点
      const eye = focus && t < focus.until ? focus : { x: S.w / 2, y: S.pic.y + S.pic.h * .5 };
      p.gh = clamp((eye.x - m.x) / (S.w * .62), -1, 1) * (focus ? 1 : .55);
      p.pitch = -.1 - clamp((m.py - eye.y) / S.h, 0, 1) * (focus ? .3 : .08);
      if (house > .45) {                                   // 亮着灯的时候转过身来聊天
        const talk = ease((house - .45) / .3), near = m.x < S.w / 2 ? 1 : -1;
        p.gb = near * 2.75 * talk; p.gh = near * (.22 + .16 * sin(t * .5 + m.phase)) * talk; p.pitch = .02;
        Object.assign(p, { ls: .62, lf: .72, lu: -.34, rs: -.62, rf: .72, ru: -.34 });
      }
      if (gaze && rear() && !m.act && t > gaze.at + m.phase % 1 * .16) {        // 有人在挑进度：一起往那儿看，各人反应快慢不一
        const far = clamp((S.w * gaze.x - m.x) / (R * 2.2), -1, 1);
        p.gb = 0; p.gh = far; p.pitch = .16; m.nap = 0;
      }
      if (!S.calm) {
        p.y += .022 * sin(t * 1.75 + m.phase);
        p.squash += .009 * sin(t * 1.75 + m.phase + .6);
        p.roll += .018 * sin(t * .6 + m.phase * 2);
        if (m.paint.animal) mood.wag = .14 * sin(t * 1.9 + m.phase) + .05 * sin(t * 4.3);
      }
      if (m.glance) {
        const q = m.glance;
        q.t += dt;
        const e = C.span(q.t, 0, .2, q.for, q.for + .3), d = Math.sign(q.at.x - m.x) || 1;
        p.gb = lerp(p.gb, d * .5, e); p.gh = lerp(p.gh, d * 1.45, e); p.lit = max(p.lit, .32 * e);
        // 两个人正好对上眼
        if (e > .6 && q.at.glance && q.at.glance.at === m && !q.met && !m.npc) { q.met = q.at.glance.met = true; m.blush = q.at.blush = 1.6; q.for += .5; q.at.glance.for += .5; }
        if (q.t > q.for + .3 || gone(q.at)) m.glance = null;
      } else if (!m.act && !S.calm && S.playing && house < .3) {
        m.fidget -= dt;
        if (m.fidget < 0) {
          m.fidget = 9 + random() * 16;
          const near = neighbor(m);
          if (near && abs(near.x - m.x) < pitch * 1.6 && random() < .6) {
            m.glance = { at: near, t: 0, for: .7 + random() * .8 };
            if (!near.glance && !near.act && random() < .55) near.glance = { at: m, t: -.35, for: 1.1 };
          } else m.body.kick("y", 1.1 + random());
        }
      }
      if (m.state === "doze" || m.nap > 0) {
        const n = m.nap > 0 ? ease(m.nap / 1.5) : ease(m.since / 2.5);
        p.pitch = lerp(p.pitch, .42 + .05 * sin(t * 1.1), n); p.roll += .2 * n * (m.x < S.w / 2 ? 1 : -1); p.y -= .14 * n; p.gh *= 1 - n;
        mood.eyes = "sleep";
        if (!S.calm && n > .7 && m.peek > .4 && Math.floor(t / 1.3 + m.phase) !== Math.floor((t - dt) / 1.3 + m.phase))
          add({ kind: "text", text: "z", x: m.px + R * (rear() ? 1.15 : .7), y: m.py - R * (rear() ? .8 : 1.8), vx: R * .4, vy: -R * .7, life: 1.9, size: R * .5, color: m.paint.name, rot: .15 });
      }
      if (m.talk > 0) {
        m.talk -= dt;
        p.lit = max(p.lit, .5); p.y += .04 * abs(sin(t * 9));
        mood.mouth = sin(t * 17) > 0 ? "o" : "smile";
      }
      const lure = m.act || m.walk || m.state !== "watch" ? null : lureOf(m), own = lures.get(m.name);
      m.cozy = max(0, (m.cozy || 0) - dt);
      if (lure) hunt(m, lure, p, t, dt);
      else {
        m.hunt = null; m.hope = 0;
        if (own && !own.to && !m.act) { p.gb = 0; p.gh = clamp((own.x - m.x) / (R * 1.5), -1.1, 1.1); }      // 拿笔的人看着自己的光点
      }
      // 团子：追激光点，没事就睡，被吵醒会伸懒腰
      if (m.npc && !m.act && !lure) {
        if (focus && t < focus.until) {
          m.nap = 0; m.idle = 0;
          p.lit = max(p.lit, .42); p.gh = clamp((focus.x - m.x) / (S.w * .3), -1.25, 1.25); p.pitch = -.3;
          if (focus.y > S.pic.y + S.pic.h * .45 && abs(focus.x - m.x) < R * 6) {
            const s = Math.sign(focus.x - m.x) || 1, paw = .5 + .5 * sin(t * 15);
            p.y += .2; p.rs = clamp((focus.x - m.x) / R, -1.4, 1.4); p.rf = .1; p.ru = 1.5 + .5 * paw; p.lean += s * .1;
          }
        } else if (m.idle > 45 && S.playing) m.nap = min(2, m.nap + dt);
      }
      let peek = S.view === "room" || lure?.to === m.name ? 1 : m.talk > 0 || m.glance || m.pen ? .55 : house > .4 ? 1 : 0;
      if (m.act) {
        const e = m.act, act = ACTS[e.id], was = e.t;
        if (S.calm || e.shield) { const x = act.run(act.at, p, { ...e, beat: .25, to: e.target }) || {}; mood = { ...mood, ...x }; }
        else {
          e.t += dt;
          if (e.target) e.dir = Math.sign(e.target.x - m.x) || 1;
          mood = { ...mood, ...(act.run(e.t, p, { side: e.side, dir: e.dir, to: e.target, beat: beat() }) || {}) };
          effects(m, e, was);
          if (e.t >= act.dur) m.act = null;
        }
        if (act.prop === "bucket") mood.lap = BUCKET;
        else if (act.prop) mood.hold = { r: act.prop === "remote" ? REMOTE : C.props.stick(m.paint.glow) };
        if (e.id === "pat" && reaches(m, e) && !S.calm) {
          const q = C.span(e.t, 0, .32, 1.85, 2.25), h = e.target.spot.top;
          m.hold = m.hold || [m.px + R * .8 * e.dir, m.py + R * .3];
          const gx = lerp(m.px + R * .8 * e.dir, h[0] + sin(e.t * 13) * R * .34, q), gy = lerp(m.py + R * .3, h[1] + R * .16, q);
          m.hold = [lerp(m.hold[0], gx, min(1, dt * 22)), lerp(m.hold[1], gy, min(1, dt * 22))];
          mood.reach = { hand: e.dir > 0 ? "r" : "l", x: m.hold[0], y: m.hold[1] };
        } else m.hold = null;
        peek = 1;
      } else m.hold = null;
      m.peek += (peek - m.peek) * min(1, dt * (peek > m.peek ? 11 : 4));
      if (m.walk) {                                        // 座位让出来再探头
        const w = m.walk;
        w.t = w.t < 0 ? -slide : w.t + dt;
        const v = ease(w.t / w.time);
        if (dots() && S.view === "room") { p.x = p.y = p.lean = 0; } else {
        p.x = (w.from < m.x ? -.10 : .10) * (1 - v);
        const go = 1 - abs(v * 2 - 1);
        p.y += -.5 * min(1, (1 - v) * 4) + .13 * abs(sin(w.t * 11)) * min(1, go * 4);
        p.lean = (w.from < m.x ? 1 : -1) * .3 * min(1, go * 3); p.gh = (w.from < m.x ? 1 : -1) * 1.3 * min(1, go * 3);
        }
        m.body.jump({ x: p.x });
        if (w.t >= w.time) {
          m.walk = null;
          if (!m.npc && !m.act) perform(m.name, "wave");
        }
      }
      if (m.state === "away") { p.y -= 3.4 * ease(m.since / .8); }
      m.mood = mood;
      if (S.calm) { m.body.jump(p); return false; }
      const busy = m.body.step(p, dt);
      return busy && (m.act && !m.act.shield || m.glance || m.walk || m.talk > 0 || m.since < 1.5) || slide > 0 || abs(peek - m.peek) > .01 || m.mess > 0;
    }

    // ---------------------------------------------------------------- 沙发
    function drawSofa(x0, x1, y, light) {
      const house = smooth.house, base = [104, 34, 48], lit = .16 + .6 * house;
      const tone = (c, q = 1) => mix(mix([11, 9, 14], light.rim, .03), c, lit * q);
      const slab = (x, top, w, r, q) => {
        const h = S.h - bandTop - top + 20;
        const path = new Path2D();
        path.roundRect(x, top, w, h, [r, r, 0, 0]);
        g.fillStyle = css(mix(tone(base, q), light.rim, .72 * light.power * (1 - house * .6))); g.fill(path);
        g.save(); g.translate(0, max(1.2, R * .045)); g.fillStyle = css(tone(base, q)); g.fill(path); g.restore();
        return path;
      };
      const arm = R * .62;
      slab(x0 - arm, y + R * .34, arm * 1.5, R * .3, .8);
      slab(x1 - arm * .5, y + R * .34, arm * 1.5, R * .3, .8);
      g.fillStyle = css(tone(base, .45)); g.fillRect(x0, y + R * .42, x1 - x0, S.h - bandTop - y);      // 座位之间的缝后面垫一块，尾巴不会从缝里露出来
      seats.forEach((name, i) => {
        const m = actors.get(name), x = x0 + (i * (x1 - x0)) / seats.length, w = (x1 - x0) / seats.length;
        const path = slab(x + R * .035, y, w - R * .07, R * .46, 1);
        g.save();
        g.clip(path);
        const shade = g.createLinearGradient(0, y, 0, y + R * 1.5);
        shade.addColorStop(0, "rgba(0,0,0,0)"); shade.addColorStop(1, "rgba(0,0,0,.42)");
        g.fillStyle = shade; g.fillRect(x, y, w, R * 3);
        g.restore();
        if (!m) return;
        const said = sign(m), text = said ? said.text : m.note || m.name, fs = clamp(R * .4, 11, 22);
        g.font = "600 " + fs.toFixed(1) + 'px "Microsoft YaHei UI", "Microsoft YaHei", sans-serif';
        g.textAlign = "center"; g.textBaseline = "middle";
        g.fillStyle = said ? said.color : css(mix(m.paint.name, [255, 255, 255], .12), (m.me ? .92 : .72) * (.7 + .3 * house));
        g.fillText(short(text, w - R * .5), x + w / 2, y + R * .66);
      });
    }
    const cuts = new Map();
    function short(text, w) {
      const key = g.font + "|" + round(w) + "|" + text;
      if (cuts.has(key)) return cuts.get(key);
      if (cuts.size > 200) cuts.clear();
      let out = text;
      while (out.length > 1 && g.measureText(out + (out === text ? "" : "…")).width > w) out = out.slice(0, -1);
      if (out !== text) out += "…";
      cuts.set(key, out);
      return out;
    }

    const DUST = 18;
    /** 灯带前面的浮尘：几粒暖色小点慢慢往上飘，忽明忽暗。位置只看时间，不用一粒粒记。画在人的后面，只在台口和座位之间，不会到画面上去。 */
    function drawDust(now) {
      const low = (seatY - bandTop) * k + 5 * P, high = (S.pic.y + S.pic.h - bandTop) * k + 8 * P, tall = (low - high) / P, wide = S.w * k / P;
      if (tall < 10) return;
      g.setTransform(1, 0, 0, 1, 0, 0);
      for (let i = 0; i < DUST; i++) {
        const a = i * .618 % 1, far = (now * (.9 + i * .732 % 1) / tall + i * .4142) % 1, glow = sin(far * PI) * (.2 + .32 * (.5 + .5 * sin(now * (.6 + a) + i * 2.4))) * smooth.warm * (1 - smooth.house * .5);
        if (glow < .03) continue;
        g.fillStyle = css([255, 214, 152], glow);
        g.fillRect(round((a * wide + sin(now * .21 + i * 1.9) * 5 + wide) % wide) * P, round(low / P - far * tall) * P, P, P);
      }
      g.setTransform(k, 0, 0, k, 0, 0);
    }
    const useSprite = m => pixels.active || !!m.art;
    const reaches = (m, e) => e.target?.spot && !gone(e.target) && !useSprite(m) &&
      !useSprite(e.target) && Math.abs(m.x - e.target.x) <= R * 2.95;
    function drawRow(now, dt) {
      g.setTransform(k, 0, 0, k, 0, 0);
      g.clearRect(0, 0, S.w, cRow.height / k);
      const list = [...actors.values()].sort((x, y) => (x.act && x.act.id === "pat") - (y.act && y.act.id === "pat"));
      const lift = bars.bottom.now, front = smooth.view, env = { k, P, slots, t: now, beat: beat(), calm: S.calm, dt, house: smooth.house, warm: smooth.warm * (1 - smooth.house) * (1 - smooth.view) };
      if (smooth.warm && !S.calm && rear()) drawDust(now);
      const sprite = (m, x, feet, light) => { g.save(); g.setTransform(1, 0, 0, 1, 0, 0); if (m.ghost) { g.globalAlpha = .6; feet += S.calm ? 0 : 1.6 * u * sin(now * 1.5); } const at = cast.actor(g, m, pixels.sheetFor(m), x, feet - bandTop, { ...env, light }); g.restore(); return at; };
      for (const m of list) { m.press = 0; m.hands = 0; m.drag = 0; m.mid = S.w / 2; }
      for (const m of list) {                              // 先算每只手按到哪了，脑袋才能同时被压扁
        const e = m.act;
        if (e?.id !== "pat" || !e.target || gone(e.target) || !(useSprite(m) || useSprite(e.target))) continue;
        e.near = S.calm ? 1 : C.span(e.t, .05, .3, 2.02, 2.26); e.stack = e.target.hands++;
        // 鼠标在动就按住了来回揉，停着就一下一下地拍
        e.step = S.calm ? X.PAT[1] : e.rub != null && now - e.moved < .3 ? X.RUB : X.PAT[floor(e.t / STROKE * 5) % 5];
        if (e.near > .7) { e.target.press = max(e.target.press, e.step[1]); if (e.rub != null) e.target.drag = e.rub * 3; }
      }
      for (const m of list) if (m.press) m.press += m.deep = min(4, 2 * (m.hands - 1));      // 手越多，脑袋按得越扁
      for (const m of list) m.sway += (m.drag - m.sway) * min(1, dt * 22);
      for (let i = leavers.length - 1; i >= 0; i--) {
        const q = leavers[i], far = abs(q.to - q.x), time = clamp(far / (92 * u), .8, 2.6);
        q.t += dt;
        if (q.t >= time) { leavers.splice(i, 1); continue; }
        const x = lerp(q.x, q.to, q.t / time);
        Object.assign(q.m, { act: null, talk: 0, press: 0, face: q.to > q.x ? 2 : 1, walk: { t: q.t, time: 99, from: q.to > q.x ? -1e6 : 1e6 }, state: "watch" });
        sprite(q.m, x, seatY - lift + 6 * u, lightAtX(x));
        busyWalk = true;
      }
      for (const m of [...list].sort((x, y) => !!y.walk - !!x.walk)) {
        if (m.walk?.t < 0) continue;
        if (useSprite(m)) {
          const rise = m.act && dots() ? (X.RISE[m.act.id] || 0) : smooth.house > .45 && dots() ? 3 : 0;
          m.rise = (m.rise || 0) + (rise * (1 - front) - (m.rise || 0)) * (S.calm ? 1 : min(1, dt * 15));
          let x = m.x, feet = lerp(seatY + 12 * u, S.h + lerp(50, 9, m.peek) * u, front) - m.rise * u - lift;
          if (m.walk && dots() && S.view === "room") {     // 从过道走进来，走到座位再坐下
            const v = clamp(m.walk.t / m.walk.time, 0, 1), sit = ease((v - .86) / .14);
            x = lerp(m.walk.from, m.x, min(1, v / .9)); feet -= 6 * u * (1 - sit) - 7 * u * sin(sit * PI) * -1;
          } else if (m.walk) feet += 34 * u * (1 - ease(m.walk.t / m.walk.time));
          if (m.state === "away") feet += 46 * u * ease(m.since / .8);
          const light = lightAtX(x);
          for (const o of list) if (o.act?.id === "cheer" && !S.calm) { const near = max(0, 1 - abs(o.x - x) / (pitch * 1.7)); light.rim = mix(light.rim, o.paint.glow, .7 * near); light.power = max(light.power, .9 * near); }
          const at = sprite(m, x, feet, light), out = q => [q[0] / k, q[1] / k + bandTop];
          m.spot = { head: out(at.head), top: out(at.top), crown: out(at.crown), left: out(at.left), right: out(at.right) };
          m.thin = at.thin;
          m.px = m.spot.head[0]; m.py = m.spot.head[1] + 13 * u;
          continue;
        }
        const y = seatY - lift - R * .42 + front * R * lerp(3.05, .75, m.peek), light = lightAtX(m.x);
        if (smooth.house > .01) light.amb = [0, 1, 2].map(i => lerp(1, WARM[i] * 1.04, smooth.house)); else light.amb = [1, 1, 1];
        light.power *= 1 - .45 * smooth.house;
        // 灯棒照亮自己和旁边的人
        for (const o of actors.values()) if (o.act && o.act.id === "cheer" && !S.calm) { const near = max(0, 1 - abs(o.x - m.x) / (pitch * 1.7)); light.rim = mix(light.rim, o.paint.glow, .7 * near); light.power = max(light.power, .85 * near); }
        m.px = m.x + m.body.now.x * R; m.py = y - m.body.now.y * R;
        const mood = m.mood || {};
        const shift = mood.reach ? { ...mood, reach: { ...mood.reach, y: mood.reach.y - bandTop } } : mood;
        const at = C.draw(g, m.paint, m.body, shift, m.x, y - bandTop, R, light);
        const out = q => [q[0] / k, q[1] / k + bandTop];
        m.spot = { head: out(at.head), top: out(at.top), left: out(at.left), right: out(at.right) };
      }
      for (const m of list) if (m.spot && useSprite(m)) { drawPen(m, dt); if (m.hunt?.out > 0) drawPaw(m, m.hunt); }
      for (const m of list) if (m.act?.near && m.act.target?.spot && !reaches(m, m.act)) drawHand(m, m.act);
      for (const [name, l] of lures) if (l.over && dots()) drawHover(actors.get(name), actors.get(l.over), l, now);
      if (seats.length && dots() && front < .98) pixelSofa(seatY - lift + front * 30 * u, env);
      for (const m of list) if (m.spot && useSprite(m) && m.act && !S.calm && (m.thin || m.act.id === "wave" || m.act.id === "remote")) {
        const e = m.act, side = rear() ? outer(m) : 0, c = X.balloon(e.id, side), up = e.t < .06 ? -4 : e.t < .12 ? 1 : floor(now * 3) % 2, left = ACTS[e.id].dur - e.t;
        if (left < .12) continue;
        g.save(); g.setTransform(1, 0, 0, 1, 0, 0); g.imageSmoothingEnabled = false;
        g.drawImage(c, round(m.spot.top[0] * k) + (side > 0 ? 12 : side ? -31 : 5) * P, round((m.spot.top[1] - bandTop) * k) - ((side ? 2 : 15) + up) * P, c.width * P, c.height * P);
        g.restore();
      }
      if (seats.length) {
        const half = seats.length * pitch / 2, down = seatY - lift - bandTop + front * R * 3.2;
        if (!dots() && front < .98) drawSofa(S.w / 2 - half, S.w / 2 + half, down, lightAtX(S.w / 2));
      }
      carve(g, bandTop);
    }

    let busyWalk = false;
    /** 画一只手，(x, y) 是落点，单位是格。手和人一样受银幕的光，在暗处不会亮得像贴上去的。tail 是往下接多长的手腕。 */
    function putHand(m, kind, x, y, { flip = false, alpha = 1, tail = 0 } = {}) {
      const light = lightAtX(x * P / k), house = smooth.house, amb = [.47, .45, .6].map((v, i) => lerp(lerp(v + light.rim[i] / 255 * .3 * light.power, 1, .72), [1.04, .97, .9][i], house * .9));
      const own = m.gloves || (m.gloves = {}), c = X.relight(X.handOf(kind, m.paint), own[kind] || (own[kind] = {}), amb, light.rim, light.power * .45), [ax, ay] = X.GRIP[kind];
      g.save();
      g.setTransform(1, 0, 0, 1, 0, 0);
      g.imageSmoothingEnabled = false;
      g.globalAlpha = alpha;
      g.translate(round(x) * P, round(y) * P);
      if (flip) g.scale(-1, 1);
      g.drawImage(c, -ax * P, -ay * P, c.width * P, c.height * P);
      if (tail > 0) g.drawImage(c, 0, c.height - 1, c.width, 1, -ax * P, (c.height - ay) * P, c.width * P, round(tail) * P);
      g.restore();
    }
    const cell = (x, y) => [x / u, (y - bandTop) / u];     // 页面坐标 → 第几格
    /** 摸头的手：从摸的人脸旁边飘过去，摸完再飘回来。几只手一起摸就错开摞着。 */
    function drawHand(m, e) {
      const t = e.target, flip = m.x < t.x, side = flip ? -1 : 1, [dy] = e.step, stack = min(e.stack, 3), a = ease(e.near);
      const rub = e.rub != null ? e.rub * 7 : sin(e.t * 5.2) * 1.6, [tx, ty] = cell(...(t.spot.crown || t.spot.top)), [mx, my] = m.spot ? cell(...m.spot.top) : [tx + side * 24, ty + 12];
      const x = lerp(mx - side * 13, tx + rub + side * stack * 3, a), y = lerp(my + 7, ty + dy + (t.deep || 0) - t.press - 6 - stack * 3, a) - sin(a * PI) * 2;
      putHand(m, "pat", x, y, { flip, alpha: ceil(min(1, e.near * 2.5) * 4) / 4 });
    }
    /** 光点停在头上，手先悬着等。按下左键就换成真的在揉的那只。 */
    function drawHover(m, t, l, now) {
      if (!m || !t?.spot || m.act?.id === "pat" && m.act.near && m.act.target === t) return;
      const [tx, ty] = cell(...(t.spot.crown || t.spot.top)), [lx] = cell(l.x, 0), y = ty - 8 + (t.cozy > 0 ? 2 : 0) + (S.calm ? 0 : sin(now * 5));
      putHand(m, "pat", clamp(lx, tx - 6, tx + 6), max(y, cell(0, sill())[1]), { flip: m.x < t.x, alpha: min(1, ceil((now - l.overAt) / .03) / 4) });
    }
    /** 椅背上沿在第几格。贴近看时没有椅子，手从屏幕底边伸上来。 */
    const ledge = () => cell(0, rear() ? seatY - bars.bottom.now : S.h)[1];
    /** 扑光点的爪子：从椅背后面冒出来，和摸头的手一样单独飘着，不拖胳膊。 */
    function drawPaw(m, h) {
      const q = ease(h.out);
      putHand(m, "grab", cell(m.x, 0)[0] + lerp(Math.sign(h.aim[0]) * 13, h.aim[0], q), lerp(ledge() + 7, h.aim[1], q), { flip: h.aim[0] < 0 });
    }
    /** 谁在用激光笔，谁就举着一支小的，笔尖是他光点的颜色。 */
    function drawPen(m, dt) {
      const l = lasers.get(m.name), own = lures.get(m.name), tip = l?.on ? l.line[l.line.length - 1] : own && !own.over ? own : null;
      const to = tip && !m.act ? 1 : 0;
      m.pen = S.calm ? to : (m.pen || 0) + clamp(to - (m.pen || 0), -dt * 7, dt * 7);
      if (!m.pen) return;
      if (tip) m.penAt = tip.x < m.x ? -1 : 1;
      const line = ledge(), y = lerp(line + 2, line - 15, ease(m.pen));
      putHand(m, "pen", cell(m.x, 0)[0] + (m.penAt || 1) * 17, y, { flip: m.penAt < 0, tail: line + 8 - y });
    }
    /** 一人一张座椅，名牌钉在靠背上。字用普通字体按屏幕像素写，再小也清楚。 */
    function pixelSofa(y, env) {
      const n = seats.length, y0 = round((y - bandTop) * k), x0 = round(S.w * k / 2 - n * slots * P / 2);
      g.save();
      g.setTransform(1, 0, 0, 1, 0, 0);
      g.imageSmoothingEnabled = false;
      seats.forEach((name, i) => {
        const m = actors.get(name), wide = slots * P, s = X.seat(floor(wide / Q), !!m?.me, P / Q), x = x0 + i * wide + ((wide - s.w * Q) >> 1), light = lightAtX((x + wide / 2) / k), house = env.house;
        const amb = [.36, .33, .46].map((v, j) => lerp(v + light.rim[j] / 255 * .26 * light.power, [1, .9, .82][j], house * .9));
        g.drawImage(X.relight(s, (m || S).chair || ((m || S).chair = {}), amb, light.rim, light.power * lerp(.9, .3, house)), x, y0, s.w * Q, s.h * Q);
        if (!m) return;
        const fs = max(11 * k, round(P * 5.2)), p = s.plate, said = sign(m), mid = y0 + (p.y + p.h / 2) * Q + max(1, round(fs * .06));
        g.font = "600 " + fs + 'px "Microsoft YaHei UI", "Microsoft YaHei", sans-serif';
        g.textAlign = "center"; g.textBaseline = "middle";
        if (said || m.tag && m.wing) { g.fillStyle = "#4a2a14"; g.fillRect(x + (p.x + 1) * Q, y0 + (p.y + 1) * Q, (p.w - 2) * Q, (p.h - 2) * Q); }      // 正在说话的，名牌亮着
        if (!said) {
          // 名字和近况一起写不下就只写近况，人看样子就认得出
          const wide = (p.w - 3) * Q, brief = m.note && m.brief && g.measureText(m.note).width > wide;
          g.fillStyle = brief ? "#ffcf7a" : m.me || m.tag && m.wing ? "#ffdf9c" : "#efe4dc";
          g.fillText(short(brief ? m.brief : m.note || m.name, wide), x + (p.x + p.w / 2) * Q, mid);
          return;
        }
        const room = (p.w - 5) * Q, more = max(0, g.measureText(said.text).width - room), age = (performance.now() - said.at) / 1000;
        g.save();
        g.beginPath(); g.rect(x + (p.x + 1) * Q, y0 + p.y * Q, (p.w - 2) * Q, p.h * Q); g.clip();
        g.fillStyle = said.color;
        if (more) { g.textAlign = "left"; g.fillText(said.text, round(x + (p.x + 2.5) * Q - (S.calm ? min(more, floor(age / 1.5) * room) : clamp((age - .7) * WALK * fs, 0, more))), mid); }
        else g.fillText(said.text, x + (p.x + p.w / 2) * Q, mid);
        g.restore();
      });
      g.restore();
    }

    const WALK = 5;                                        // 名牌上的字每秒走过几个
    const sign = m => m.sign && performance.now() - m.sign.at < m.sign.for ? m.sign : (m.sign = null);
    /** 在他自己椅背的名牌上亮一句话，长了就走字。返回要亮多久。 */
    function note(m, text, ms, color = "#ffdf9c") {
      const wide = [...text].reduce((s, c) => s + (c > "\u2000" ? 1 : .55), 0);
      m.sign = { text, color, at: performance.now(), for: max(ms, S.calm ? ceil(wide / 6) * 1500 : 1700 + max(0, wide - 6) / WALK * 1000) };
      wake(m.sign.for / 1000);
      return m.sign.for;
    }

    // ---------------------------------------------------------------- 激光笔
    const FADE = 1.25;
    function clearPoints() {
      if (!lasers.size && !lures.size) return;
      for (const l of lasers.values()) l.tag?.remove();
      lasers.clear();
      lures.clear();
      focus = null;
      wake(.05);
    }
    function setPoint(msg) {
      let l = lasers.get(msg.from);
      if (!l && msg.on === false) return;
      const m = actors.get(msg.from), now = performance.now() / 1000;
      if (!l) lasers.set(msg.from, l = { pts: [], line: [], on: false, color: [255, 90, 80], tag: null });
      if (m) l.color = m.paint.glow;
      if (msg.on === false) { l.on = false; l.stroke = null; }
      else {
        if (!l.on) l.stroke = {};
        l.on = true;
        const n = msg.pts.length, gap = msg.mine ? 0 : .08 / n, from = max(now, l.next || 0);
        msg.pts.forEach((p, i) => l.pts.push({ x: S.pic.x + p[0] * S.pic.w, y: S.pic.y + p[1] * S.pic.h, at: msg.mine ? now : from + gap * i, stroke: l.stroke }));
        l.next = min(now + .3, from + gap * n);
        l.heard = now;
      }
      if (!l.tag && !msg.mine) { l.tag = el("span", "hall-point", tags); l.tag.textContent = msg.from; l.tag.style.setProperty("--tint", css(l.color)); }
      wake(1);
    }
    function drawLasers(now) {
      let any = false;
      for (const [name, l] of lasers) {
        while (l.pts.length && l.pts[0].at <= now) l.line.push(l.pts.shift());
        if (l.on && now - l.heard > 1.1) l.on = false;
        while (l.line.length > 1 && now - l.line[0].at > FADE) l.line.shift();
        const tip = l.line[l.line.length - 1];
        if (!tip && l.pts.length) { any = true; continue; }      // 刚收到，还没轮到第一个点
        if (!tip || (!l.on && now - tip.at > FADE)) { if (l.tag) l.tag.remove(); lasers.delete(name); continue; }
        any = true;
        a.save();
        a.globalCompositeOperation = "lighter";
        a.lineCap = "butt";
        for (const [w, c, o] of [[R * .3, l.color, .28], [R * .13, l.color, .85], [R * .055, [255, 255, 255], .9]]) {
          for (let i = 1; i < l.line.length; i++) {        // 每段都在中点相接，转弯处才不会一节一节的
            const p = l.line[i - 1], q = l.line[i], b = l.line[i - 2], n = l.line[i + 1];
            if (p.stroke !== q.stroke) continue;
            const fade = 1 - clamp((now - q.at) / FADE, 0, 1), joined = b && b.stroke === p.stroke;
            a.strokeStyle = css(c, o * fade); a.lineWidth = max(1, w * (.35 + .65 * fade));
            a.beginPath();
            joined ? a.moveTo((b.x + p.x) / 2, (b.y + p.y) / 2) : a.moveTo(p.x, p.y);
            a.quadraticCurveTo(p.x, p.y, (p.x + q.x) / 2, (p.y + q.y) / 2);
            if (!n || n.stroke !== q.stroke) a.lineTo(q.x, q.y);
            a.stroke();
          }
        }
        if (l.on) {
          const r = R * (.42 + .04 * sin(now * 22)), dot = a.createRadialGradient(tip.x, tip.y, 0, tip.x, tip.y, r);
          dot.addColorStop(0, "#fff"); dot.addColorStop(.22, css(mix(l.color, [255, 255, 255], .5))); dot.addColorStop(.45, css(l.color, .55)); dot.addColorStop(1, css(l.color, 0));
          a.fillStyle = dot; a.fillRect(tip.x - r, tip.y - r, r * 2, r * 2);
          focus = { x: tip.x, y: tip.y, until: performance.now() / 1000 + .35 };
        }
        // 明亮背景也能看清。点一下就放开的笔只短暂停留，不遮住细节。
        const fade = l.on ? 1 : 1 - clamp((now - tip.at) / .45, 0, 1);
        if (fade > 0) {
          a.globalCompositeOperation = "source-over";
          a.globalAlpha = fade;
          a.beginPath(); a.arc(tip.x, tip.y, clamp(R * .22, 4.5, 11), 0, Math.PI * 2);
          a.lineWidth = 3.5; a.strokeStyle = "rgba(12,10,24,.78)"; a.stroke();
          a.lineWidth = 1.5; a.strokeStyle = "#fff"; a.stroke();
        }
        a.restore();
        if (l.tag) l.tag.style.transform = `translate(${round(tip.x + R * .4)}px,${round(tip.y + R * .3)}px)`;
      }
      return any;
    }

    // ---------------------------------------------------------------- 逗猫的红点
    // 激光笔滑到座位这边就变成它。谁在逗 → 红点：自己的跟着鼠标走，朋友逗人时在那人身边自己转。
    const lures = new Map(), REACH = 25;                   // 够得着几格
    const lureOf = m => { let best = null; for (const [from, l] of lures) if (from !== m.name && (!best || abs(l.x - m.x) < abs(best.x - m.x))) best = l; return best; };
    function setLure(msg) {
      const now = performance.now() / 1000;
      let l = lures.get(msg.from);
      if (!msg.on) { if (l && !l.to) lures.delete(msg.from); return wake(.6); }
      if (!l || l.to) lures.set(msg.from, l = { px: msg.x, py: msg.y, speed: 0, trail: [], over: "", overAt: 0 });
      l.x = msg.x; l.y = msg.y;
      if (l.over !== (msg.over || "")) {
        l.over = msg.over || ""; l.overAt = now;
        const m = actors.get(l.over);
        if (m && dots() && taught < 2) { taught++; note(m, "按住左键揉", 2200); }
      }
      wake(.6);
    }
    let taught = 0;
    /** 朋友在逗谁：不知道他鼠标在哪，就让红点在那个人身边来回晃。 */
    function setTease(msg) {
      const m = actors.get(msg.to), now = performance.now() / 1000, l = lures.get(msg.from);
      if (!m || !m.spot || gone(m) || !actors.has(msg.from) || S.calm) return;
      if (l && l.to === msg.to) l.until = now + 2.2;
      else lures.set(msg.from, { to: msg.to, x: m.x, y: m.spot.head[1], px: m.x, py: m.spot.head[1], speed: 0, trail: [], over: "", since: now, until: now + 2.2 });
      wake(2.3);
    }
    function stepLures(now, dt) {
      for (const [from, l] of lures) {
        if (l.to) {
          const m = actors.get(l.to), q = now - l.since;
          if (!m?.spot || gone(m) || now > l.until) { lures.delete(from); continue; }
          l.x = m.x + sin(q * 2.5) * 20 * u; l.y = m.spot.head[1] + (5 + 6 * sin(q * 4.3 + 1)) * u;
        }
        l.speed += (Math.hypot(l.x - l.px, l.y - l.py) / dt / u - l.speed) * min(1, dt * 14);
        l.px = l.x; l.py = l.y;
        l.trail.push([l.x, l.y, now]);
        while (now - l.trail[0][2] > .15) l.trail.shift();
      }
      return lures.size > 0;
    }
    /** 盯着红点看。够得着就压低身子扭两下，伸爪去拍。人也会伸手抓，只是没那么起劲。 */
    function hunt(m, l, p, t, dt) {
      const h = m.hunt || (m.hunt = { t: -1, out: 0, wait: .2 + random() * .5 }), dx = (l.x - m.x) / u, far = abs(dx), way = Math.sign(dx) || 1, eager = m.paint.animal;
      m.nap = 0; m.idle = 0; m.glance = null;
      p.lit = max(p.lit, .55); p.pitch = .05;
      p.gb = far < 10 ? way * 2.4 : 0; p.gh = far < 10 ? 0 : way * 1.1;
      if (S.calm) return;
      if (l.over === m.name) {                             // 手停在头上：转过脸来等着。小动物等急了会自己蹭
        h.t = -1; h.out = 0; h.wait = .4;
        const was = m.hope || 0;
        m.hope = was + dt;
        if (!eager || m.hope < .55) return;
        m.cozy = .15; p.y += .1 + .07 * sin(t * 8); p.lean += .1 * sin(t * 4);
        if (floor(m.hope / 1.1) !== floor(was / 1.1)) love(m, outer(m), { size: R * .26 });
        return;
      }
      m.hope = 0;
      p.lean += clamp(dx / 60, -.22, .22);
      if (h.t < 0) {
        h.wait = far < REACH && l.speed < 80 ? h.wait - dt : max(h.wait, .16);
        if (h.wait < 0) { h.t = 0; h.aim = null; }
        return;
      }
      const was = h.t;
      h.t += dt;
      if (h.t < .28) { p.squash += .13; p.y -= .08; p.lean += .17 * sin(h.t * 45); return; }      // 蓄力
      if (!h.aim) {                                        // 看准了就不改了，红点跑得快就扑空
        const low = ledge(), [, y] = cell(0, l.y), [, top] = cell(...m.spot.top);
        h.aim = [clamp(dx, -REACH, REACH), clamp(y, max(top + 3, cell(0, sill())[1] + 6), max(top + 4, low - 3))];
        m.body.kick("y", eager ? 3 : 1.6);
        if (!dots()) { p.rs = clamp(dx / 14, -1.4, 1.4); p.ru = 1.7; }
      }
      h.out = C.span(h.t, .28, .4, .64, .84);
      p.lean += Math.sign(h.aim[0]) * .24 * h.out;
      if (was < .42 && h.t >= .42) swat(m, l, h);
      if (h.t > .84) Object.assign(h, { t: -1, out: 0, wait: eager ? .25 + random() * .65 : 1.2 + random() * 1.6 });
    }
    /** 拍下去的那一下。五秒里连着抓到就数着。 */
    function swat(m, l, h) {
      const [x, y] = cell(l.x, l.y), [mx] = cell(m.x, 0), now = performance.now();
      if (Math.hypot(x - mx - h.aim[0], y - h.aim[1]) > 9) { if (random() < .4) word(m, "？", { rot: 0, size: R * .55, life: .9, ...(rear() ? nook(m, outer(m)) : {}) }); return; }
      const c = m.caught && now - m.caught.at < 5000 ? m.caught : (m.caught = { n: 0 });
      c.n++; c.at = now;
      burst(l.x, l.y, 5, [255, 214, 150], R * 1.15);
      m.body.kick("squash", 3);
      note(m, c.n > 1 ? "抓到×" + c.n : "抓到啦", 1500, "#ffbccd");
      if (m.paint.animal && c.n % 3 === 0) word(m, "喵！", { rot: 0, size: R * .56, ...(rear() ? nook(m, outer(m)) : {}) });
    }
    function drawLures(now) {
      for (const l of lures.values()) {
        if (l.over && dots()) continue;
        const px = n => max(1, round(n * P)), at = (x, y, n, c) => { a.fillStyle = c; a.fillRect((round(x / u - n / 2) * P) / k, (round(y / u - n / 2) * P) / k, px(n) / k, px(n) / k); };
        const halo = 9 * u * (1 + .08 * sin(now * 19)), glowing = a.createRadialGradient(l.x, l.y, 0, l.x, l.y, halo);
        glowing.addColorStop(0, "rgba(255,70,60,.55)"); glowing.addColorStop(1, "rgba(255,40,40,0)");
        a.fillStyle = glowing; a.fillRect(l.x - halo, l.y - halo, halo * 2, halo * 2);
        for (const [x, y, when] of l.trail) at(x, y, 2, `rgba(255,60,56,${(.5 * (1 - (now - when) / .15)).toFixed(2)})`);
        at(l.x, l.y, 4, "#ff3d3a"); at(l.x, l.y, 2, "#ffe9e4");
      }
    }

    // ---------------------------------------------------------------- 气泡
    const HANG = 150;                                      // 墙上少于这么宽就不挂
    /** 墙上那句话的上沿：中间跟头一样高，又不压到最下面那排按钮。 */
    const shelf = tall => min(seatY - (dots() ? 21 * u : R * 1.4) - tall / 2, S.h - PLATES - tall);
    const print = () => dots() ? max(14, u * 4.2) : 14;    // 字号，和 hall.css 里的 .hall-say 一致
    /** 那面墙还能挂多宽的话。自己看时右下角多一块「回到房间」的牌子，它占的地方要扣掉。 */
    function berth(side) {
      const from = seats.length * pitch / 2 + beside(), tall = print() * 3.9, top = shelf(tall);
      let room = wall();
      for (const q of blinds.values()) {
        const near = side < 0 ? S.w / 2 - q.x - q.w : q.x - S.w / 2;
        if (q.to && near > 0 && q.foot - q.to < top + tall - 4 && q.foot > top + 4) room = min(room, near - from - 12);
      }
      return room;
    }
    /** 坐后排时话挂在两边墙上，跟头一样高，不进画面。墙太窄就在自己的名牌上走字。 */
    function say(name, text) {
      const m = actors.get(name);
      if (!m || gone(m)) return;
      const cut = [...String(text)], line = cut.length > 42 ? cut.slice(0, 41).join("") + "…" : String(text);
      let time = clamp(1600 + cut.length * 130, 2400, 6500);
      m.nap = 0; m.idle = 0;
      for (const o of actors.values()) if (o !== m && !o.act && !gone(o) && !S.calm && random() < .5) o.glance = { at: m, t: -random() * .3, for: .8 };
      m.talk = S.calm ? 0 : min(2.2, .5 + cut.length * .07);
      if (m.tag) m.tag.remove();
      m.tag = null; m.wing = 0;
      const on = side => [...actors.values()].find(o => o.tag && o.wing === side);
      const need = ([...line].reduce((n, c) => n + (c > "\u2000" ? 1 : .55), 1.6)) * print() + 4;      // 不换行要多宽
      const fits = side => wall() >= HANG && berth(side) >= min(HANG, need);
      let side = outer(m);
      if (rear()) {
        if (on(side) && !on(-side) && fits(-side)) side = -side;
        if (!fits(side) && fits(-side) && !on(-side)) side = -side;       // 自己这边让牌子占了，借对面空着的墙
        if (!fits(side)) { note(m, line, time); return; }
      }
      const tag = el("div", "hall-say", tags);
      tag.textContent = line;
      if (rear()) {
        const edge = o => seats.indexOf(o.name) === (o.wing < 0 ? 0 : seats.length - 1);
        m.wing = side;
        const old = on(side);
        if (old) { note(old, old.words, 1800); old.tag.remove(); old.tag = null; old.wing = 0; }      // 两面墙都满了：早说的那句搬到他自己的名牌上
        m.words = line;
        if (!edge(m)) tag.textContent = short(name, 8 * 14) + "：" + line;       // 中间隔着人，写上是谁说的
        tag.classList.add(m.wing < 0 ? "to-r" : "to-l");
        tag.style.maxWidth = `min(23em, ${floor(berth(side))}px)`;
      }
      m.tag = tag;
      tag.style.setProperty("--tint", css(m.paint.name));
      const css1 = getComputedStyle(tag);
      if (dots() && tag.offsetHeight > parseFloat(css1.fontSize) * 3.2) {       // 两行时按字的宽度收窄，别留一大块空
        const words = document.createRange();
        words.selectNodeContents(tag);
        tag.style.width = ceil(words.getBoundingClientRect().width + 2 * parseFloat(css1.paddingLeft)) + 1 + "px";
      }
      Object.assign(m, { said: performance.now(), tagW: tag.offsetWidth, tagH: tag.offsetHeight });
      placeTags();
      void tag.offsetWidth;
      tag.classList.add("move");
      setTimeout(() => { tag.classList.add("out"); setTimeout(() => { tag.remove(); if (m.tag === tag) { m.tag = null; m.wing = 0; wake(.05); } }, 260); }, time);
      wake(2);
    }
    /** 话还挂着，牌子冒出来了：挤不下的搬到自己的名牌上。 */
    function clearWalls() {
      for (const m of actors.values()) if (m.tag && m.wing && berth(m.wing) < m.tagW - 2) {
        note(m, m.words, 1800);
        m.tag.remove(); m.tag = null; m.wing = 0;
      }
    }
    // 提示避开字幕和座位名，靠近看时留在自己一侧的角落。坐后排时挂在自己那边的墙上，墙太窄就写在自己的名牌上。
    const reply = el("div", "hall-pass", tags);
    reply.hidden = true;
    el("kbd", "", reply).textContent = "5";
    el("span", "", reply).textContent = "回传";
    function placeReply() {
      const p = [...actors.values()].find(m => m.me);
      const left = p && p.x < S.w / 2, own = left ? -1 : 1, side = rear() && berth(own) < 84 && berth(-own) >= 84 ? -own : own;
      const x = rear() ? S.w / 2 + side * (seats.length * pitch / 2 + beside() + 38) : (left ? 52 : S.w - 52);
      const y = rear() ? max(PLATES, S.h - seatY) : bars.bottom.now + 10 + 3.9 * R;
      const pos = round(clamp(x, 48, S.w - 48)) + "," + round(S.h - y);
      if (reply.dataset.at === pos) return;
      reply.dataset.at = pos;
      reply.style.transform = "translate(" + pos.split(",").join("px,") + "px) translate(-50%,-100%)";
    }
    const PLATES = 60;                                     // 按钮牌从窗口底边起最高到这儿，墙上的东西别压着它
    function placeTags() {
      if (!reply.hidden) placeReply();
      const taken = [];                                    // 刚说的贴着头顶，早说的往上让
      const put2 = (m, x, y) => { const key = x + "," + y, fresh = m.tag.dataset.at !== key; if (fresh) { m.tag.dataset.at = key; m.tag.style.transform = `translate(${x}px,${y}px)`; } return fresh; };
      for (const m of [...actors.values()].filter(m => m.tag).sort((p, q) => q.said - p.said)) {
        if (m.wing) {
          const from = seats.length * pitch / 2 + beside(), y = shelf(m.tagH);
          m.tagY = 0;
          put2(m, round((m.wing < 0 ? S.w / 2 - from - m.tagW : S.w / 2 + from) * k) / k, round(y * k) / k);
          continue;
        }
        const w = m.tagW, h = m.tagH, x = round(clamp(m.px - w / 2, 8, max(8, S.w - w - 8)) * k) / k, gap = dots() ? 4 * u : 8;
        let y = round((m.py - (dots() ? R * 1.65 + 4 * u : R * 2.4)) * k) / k - h;
        for (const o of taken) if (x < o.x + o.w + 6 && o.x < x + w + 6 && y < o.y + o.h + gap && o.y < y + h + gap) y = o.y - h - gap;
        taken.push({ x, y, w, h });
        m.tagY = y;
        if (put2(m, x, y)) m.tag.style.setProperty("--nib", round(clamp(m.px - x - w / 2, 16 - w / 2, w / 2 - 16) * k) / k + "px");
      }
    }

    // ---------------------------------------------------------------- 动作轮盘
    /** 轮盘上画的就是自己的小人在做这个动作。 */
    const actIcon = (id, look) => C.pose(id, look, round(92 * k));
    let wheel = null;
    function setWheel(msg) {
      if (!msg.on) {
        if (!wheel) return;
        const chosen = msg.pick != null ? msg.pick : -1;
        wheel = null;
        wheelBox.dataset.pick = chosen;
        wheelBox.classList.remove("in");
        setTimeout(() => { if (!wheel) wheelBox.hidden = true; }, 160);
        return;
      }
      const look = C.lookOf(msg.me, msg.look), fresh = !wheel;
      const m = RING.size / 2 + 4;
      wheel = { x: clamp(msg.x, m, max(m, S.w - m)), y: clamp(msg.y, m, max(m, S.h - m)), hot: msg.hot, look, heat: wheel ? wheel.heat : WHEEL.map(() => 0), to: msg.to || "", grow: wheel ? wheel.grow : S.calm ? 1 : 0, t: wheel ? wheel.t : 0 };
      if (fresh) {
        size(cWheel, RING.size, RING.size);
        wheelBox.hidden = false;
        wheelBox.style.transform = `translate(${round(wheel.x - RING.size / 2)}px,${round(wheel.y - RING.size / 2)}px)`;
        void wheelBox.offsetWidth;
        wheelBox.classList.add("in");
      }
      wheel.art = msg.look?.art;
      const hot = WHEEL[wheel.hot];
      wheelText.innerHTML = "";
      el("b", "", wheelText).textContent = hot ? ACTS[hot].name : "做动作";
      el("small", "", wheelText).textContent = wheel.to ? "对 " + wheel.to : hot ? "按键 " + (wheel.hot + 1) : "移过去选";
      wake(.4);
      drawWheel(1);
    }
    function drawWheel(dt) {
      if (!wheel) return false;
      const c = cWheel.getContext("2d"), n = WHEEL.length, mid = RING.size / 2;
      let moving = false;
      if (dots()) return dotWheel(c, dt);
      c.setTransform(k, 0, 0, k, 0, 0);
      c.clearRect(0, 0, RING.size, RING.size);
      c.translate(mid, mid);
      const tint = C.paint(wheel.look).glow;
      const sheet = useSprite(wheel) && pixels.sheetFor(wheel);
      WHEEL.forEach((id, i) => {
        const goal = wheel.hot === i ? 1 : 0;
        if (abs(goal - wheel.heat[i]) > .01) { wheel.heat[i] += (goal - wheel.heat[i]) * min(1, dt * 20); moving = true; } else wheel.heat[i] = goal;
        const h = wheel.heat[i], from = (i - .5) / n * TAU - PI / 2 + .018, to = (i + .5) / n * TAU - PI / 2 - .018, out = RING.out + 9 * h;
        c.beginPath(); c.arc(0, 0, out, from, to); c.arc(0, 0, RING.in + 6, to, from, true); c.closePath();
        c.fillStyle = css(mix([24, 25, 32], tint, .42 * h), .86 + .08 * h); c.fill();
        c.lineWidth = 1; c.strokeStyle = h > .1 ? css(mix(tint, [255, 255, 255], .3), .9 * h) : "rgba(255,255,255,.12)"; c.stroke();
        const q = i / n * TAU - PI / 2, r = 91 + 6 * h, s = 80 + 14 * h;
        if (!global.YqkSprites.reaction(c, sheet, id, cos(q) * r, sin(q) * r, 74))
          c.drawImage(actIcon(id, wheel.look), cos(q) * r - s / 2, sin(q) * r - s / 2 - 2, s, s);
        const kx = cos(from + .13) * (out - 11), ky = sin(from + .13) * (out - 11);
        c.font = "600 10px Bahnschrift, sans-serif"; c.textAlign = "center"; c.textBaseline = "middle"; c.fillStyle = "rgba(255,255,255," + (.42 + .5 * h) + ")";
        c.fillText(i + 1, kx, ky);
      });
      c.beginPath(); c.arc(0, 0, RING.in, 0, TAU); c.fillStyle = "rgba(18,19,25,.94)"; c.fill();
      c.lineWidth = 1; c.strokeStyle = "rgba(255,255,255,.14)"; c.stroke();
      return moving;
    }

    /** 像素画风的轮盘：八块牌子从中间转着散开，指到的那块往外跳，里面的小人就演给你看。 */
    function dotWheel(c, dt) {
      // 一格只能是整数个像素。缩放是 125%、175% 时除不尽，就多给几格，牌子在页面上还是那么大，不会挤到一起
      const n = WHEEL.length, q = max(1, floor(2 * k + .25)), z = 2 * k / q, half = round(RING.size * k / 2), side = round(18 * z) * 2, sheet = pixels.sheetFor(wheel);
      wheel.grow = min(1, wheel.grow + min(dt, .05) / .2); wheel.t += min(dt, .05);
      const open = 1 - pow(1 - wheel.grow, 3), far = min(53 * z * q, half - (side / 2 + 3) * q);
      c.setTransform(1, 0, 0, 1, 0, 0);
      c.imageSmoothingEnabled = false;
      c.clearRect(0, 0, cWheel.width, cWheel.height);
      const mid = X.plate(round(23 * z) * 2, round(14 * z) * 2);
      c.drawImage(mid, half - mid.width / 2 * q, half - mid.height / 2 * q, mid.width * q, mid.height * q);
      WHEEL.forEach((id, i) => {
        const hot = wheel.hot === i, angle = i / n * TAU - PI / 2 - (1 - open) * 1.1, r = far * open + (hot ? 3 * q : 0);
        const x = half + round((cos(angle) * r) / q) * q, y = half + round((sin(angle) * r) / q) * q, x0 = x - side / 2 * q, y0 = y - side / 2 * q;
        c.drawImage(X.plate(side, side, hot), x0, y0, side * q, side * q);
        c.save();
        c.beginPath(); c.rect(x0 + 2 * q, y0 + 2 * q, (side - 4) * q, (side - 4) * q); c.clip();
        const step = hot && !S.calm ? [0, 1, 2, 1][floor(wheel.t * 7) % 4] : undefined;
        if (!global.YqkSprites.reaction(c, sheet, id, x, y + ({ popcorn: -3, heart: -1 }[id] || 1) * q, (side + 1) * q, step)) { const face = X.art[id], s = 2 * q; c.drawImage(face, x - round(face.width / 2) * s, y - round(face.height / 2) * s, face.width * s, face.height * s); }
        c.restore();
        c.fillStyle = hot ? "#ffcf6e" : "#8d6440"; c.fillRect(x0 + q, y0 + 2 * q, 8 * q, 7 * q); c.fillRect(x0 + 2 * q, y0 + q, 7 * q, 8 * q);
        c.font = "700 " + round(7 * q) + "px Bahnschrift, sans-serif"; c.textAlign = "center"; c.textBaseline = "middle"; c.fillStyle = hot ? "#3a1626" : "#ffeccc";
        c.fillText(i + 1, x0 + 5 * q, y0 + 5.4 * q);
      });
      return wheel.grow < 1 || wheel.hot >= 0 && !S.calm;
    }

    // ---------------------------------------------------------------- 幕布上的字、散场小票
    function setCard(msg) {
      if (msg.title) {
        card.innerHTML = "";
        const sign = el("div", "hall-sign", card);
        el("small", "", sign).textContent = msg.label || "即将放映";
        film(el("strong", "", sign), msg.title);
        put(card, S.pic);
      }
      showCard();
    }
    /** 幕布合上了才有字，一拉开就淡掉。 */
    function showCard() {
      const seen = S.view === "room" && card.firstChild ? 1 - clamp((smooth.open - .02) / .16, 0, 1) : 0;
      if (card.hidden === !seen && card.style.opacity === String(seen)) return;
      card.hidden = !seen;
      card.style.opacity = seen;
    }
    /** 写片名。「第 12 话」和空格隔开的短词整块换行，长句照常断。 */
    function film(node, title) {
      for (const part of String(title).split(/(第\s*[\d零一二三四五六七八九十百]+\s*[话話集季期回章部幕]|\s+)/)) if (part) (part.trim() && part.length < 13 ? el("span", "whole", node) : node).append(part);
    }
    function setTicket(msg) {
      ticket.hidden = !msg.title;
      ticket.innerHTML = "";
      if (!msg.title) return;
      el("small", "", ticket).textContent = "散场小票 · " + msg.when;
      film(el("strong", "", ticket), msg.title);
      if (dots() && S.view === "room" && S.pic.h > 340) photo(el("canvas", "", ticket), S.pic.h > 460);
      const who = el("p", "", ticket);
      who.textContent = msg.people;
      const list = el("ul", "", ticket);
      for (const [n, label] of msg.counts) { const li = el("li", "", list); el("b", "", li).textContent = n; el("span", "", li).textContent = label; }
      if (msg.moment) el("em", "", ticket).textContent = msg.moment;
      el("div", "hall-ticket-hint", ticket).textContent = "按 C 复制成图片，点一下收起";
      ticket.style.left = round(S.pic.x + (S.pic.w - ticket.offsetWidth) / 2) + "px";
      ticket.style.top = round(S.pic.y + max(8, (S.pic.h - ticket.offsetHeight) * .46)) + "px";
      ticket.classList.remove("in");
      void ticket.offsetWidth;
      ticket.classList.add("in");
      if (!S.calm) for (let i = 0; i < 70; i++) add({ kind: "paper", x: random() * S.w, y: -10 - random() * S.h * .4, vx: (random() - .5) * 70, vy: 80 + random() * 130, g: 50, life: 3 + random() * 1.4, spin: (random() - .5) * 6, flip: 5 + random() * 7, size: R * .24, color: hsl(random() * 360, .8, .66) });
      wake(3);
    }

    /** 小票画成一张图，好贴到聊天里。版式照着页面上排好的来，一字一字量位置。 */
    function printTicket() {
      if (ticket.hidden) return;
      const hint = ticket.querySelector(".hall-ticket-hint"), r0 = ticket.getBoundingClientRect(), z = max(2, ceil(k)), w = ticket.offsetWidth, h = ticket.offsetHeight - hint.offsetHeight - 4, c = X.canvas(w * z, h * z), p = c.getContext("2d");
      const at = node => { const r = node.getBoundingClientRect(); return [r.left - r0.left, r.top - r0.top, r.width, r.height]; };
      p.scale(z, z);
      p.fillStyle = "#f7f0e2";
      if (dots()) {
        p.fillRect(6, 0, w - 12, h); p.fillRect(0, 6, w, h - 12); p.fillRect(3, 3, w - 6, h - 6);
        p.fillStyle = "#dcc9a6"; for (let y = 6; y < h - 9; y += 15) { p.fillRect(6, y, 3, 6); p.fillRect(w - 9, y, 3, 6); }
      } else { p.beginPath(); p.roundRect(0, 0, w, h, 6); p.fill(); }
      p.strokeStyle = "#cbb79b"; p.setLineDash([3, 3]);
      for (const node of ticket.querySelectorAll("ul, em")) if (node.offsetHeight) { const [x, y, bw] = at(node); p.beginPath(); p.moveTo(x, round(y) + .5); p.lineTo(x + bw, round(y) + .5); p.stroke(); }
      const shot = ticket.querySelector("canvas");
      if (shot) { const [x, y, bw, bh] = at(shot); p.fillStyle = "#cbb79b"; p.fillRect(x - 4, y - 4, bw + 8, bh + 8); p.fillStyle = "#fffaf0"; p.fillRect(x - 3, y - 3, bw + 6, bh + 6); p.imageSmoothingEnabled = false; p.drawImage(shot, x, y, bw, bh); }
      const walk = document.createTreeWalker(ticket, NodeFilter.SHOW_TEXT), range = document.createRange();
      let tail = null;                                     // 片名写到哪了，截断时在这里补省略号
      p.textBaseline = "middle";
      for (let n; (n = walk.nextNode());) {
        const from = n.parentElement, cs = getComputedStyle(from), low = (from.closest("strong") || from).getBoundingClientRect().bottom + 2;
        if (from === hint) continue;
        p.font = `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`; p.fillStyle = cs.color; p.letterSpacing = cs.letterSpacing === "normal" ? "0px" : cs.letterSpacing;
        let line = null, i = 0;
        const put2 = () => { if (line) p.fillText(line.text, line.x - r0.left, line.y - r0.top); line = null; };
        for (const ch of n.data) {
          range.setStart(n, i); range.setEnd(n, i += ch.length);
          const b = range.getClientRects()[0];
          if (!b || !b.width) continue;
          if (b.bottom > low) {                            // 片名太长，第三行起不显示
            if (line) line.text = line.text.slice(0, -1) + "…"; else if (tail) p.fillText("…", tail.x, tail.y);
            tail = null;
            break;
          }
          tail = { x: b.right - r0.left, y: b.top + b.height / 2 - r0.top };
          if (line && abs(b.top + b.height / 2 - line.y) > 4) put2();
          line = line || { text: "", x: b.left, y: b.top + b.height / 2 };
          line.text += ch;
        }
        put2();
      }
      report({ t: "print", png: c.toDataURL("image/png").split(",")[1] });
    }
    /** 散场合影：背景是最后一幕的颜色，大家穿着今天的衣服，每人摆一个姿势。人多就站两排，自己站前排。 */
    function photo(c, big) {
      const all = seats.map(name => actors.get(name)).filter(m => m && !gone(m)).sort((x, y) => !!y.me - !!x.me).slice(0, 8), n = all.length;
      const q = max(1, round((big ? 2 : 1) * k)), w = floor(288 * k / q), front = n > 3 ? ceil(n / 2) : n, rows = [all.slice(front), all.slice(0, front)], up = n > 3 ? 21 : 0, h = 58 + up;
      const half = rows[0].length === front ? .5 : 0, gap = min(46, floor((w - 44) / max(1, front - 1 + half)));          // 前后排人数一样就错开半个身位
      const paper = X.canvas(w, h), p = paper.getContext("2d");
      p.imageSmoothingEnabled = false;
      for (let j = 0; j < ROWS; j++) for (let i = 0; i < COLS; i++) {
        const o = (j * COLS + i) * 3;
        p.fillStyle = css([0, 1, 2].map(v => glow[o + v] * .82 + 22));
        p.fillRect(floor(i * w / COLS), floor(j * (h - 9) / ROWS), ceil(w / COLS) + 1, ceil((h - 9) / ROWS) + 1);
      }
      p.fillStyle = "#8a5636"; p.fillRect(0, h - 9, w, 9); p.fillStyle = "#c08a52"; p.fillRect(0, h - 9, w, 1);
      c.width = w * q; c.height = h * q;
      c.style.width = w * q / k + "px"; c.style.height = h * q / k + "px";
      const out = c.getContext("2d"), { figure, fine, snap, stamp } = global.YqkSprites;
      out.imageSmoothingEnabled = false;
      out.drawImage(paper, 0, 0, c.width, c.height);
      let i = 0;
      rows.forEach((list, back) => {
        [...list].sort((x, y) => x.order - y.order).forEach((m, j) => {
          const sheet = pixels.sheetFor(m), row = 4 + [3, 0, 1, 0][i++ % 4], full = sheet.present[row * 3 + 1], at = full ? row * 3 + 1 + j % 2 : global.YqkSprites.cell(sheet, 0), z = fine(sheet) ? snap(45 * q / figure(sheet).h) / q : max(1, round(48 / sheet.h));
          const x = round(w / 2 + (j - (list.length - 1) / 2 + (back ? -half : half) / 2) * gap - sheet.w * z / 2), y = h - 3 - sheet.h * z - (back ? 0 : up);
          if (back) { out.fillStyle = "rgba(40,18,24,.4)"; out.fillRect((x + round(sheet.w * z / 2) - 10) * q, (h - 5) * q, 20 * q, 2 * q); }
          stamp(out, sheet, at, x * q, round(y * q), z * q);
        });
      });
    }

    // ---------------------------------------------------------------- 循环
    let airShown = false, spotsAt = 0, spotsKey = "";
    function frame(stamp) {
      raf = 0;
      if (dead || !S.live) return;
      const now = stamp / 1000;
      if (last && now - last < .0068) { raf = requestAnimationFrame(frame); return; }     // 高刷屏上每秒最多画一百多次
      const dt = clamp(now - (last || now - .016), .001, .06);
      last = now;
      lively = max(0, lively - dt);
      let busy = lively > 0;
      const go = (key, rate) => {
        const to = key === "view" ? (S.view === "front" ? 1 : 0) : +S[key], d = to - smooth[key];
        if (abs(d) < .0015) { smooth[key] = to; return false; }
        smooth[key] = S.calm ? to : smooth[key] + d * min(1, dt * rate);
        return true;
      };
      const house = go("house", 2.6), cozy = go("warm", 3), open = step("open", S.calm ? 1 : dt / 1.15);
      busy = go("view", 6) || house || cozy || open || busy;
      for (const key of ["top", "bottom"]) {               // 和宿主拉开画面的节奏一样：170 毫秒，两头慢
        const q = bars[key], to = S.bars[key] > 0 ? 1 : 0;
        if (to) q.high = S.bars[key];
        if (q.seen !== to) q.seen = S.calm ? to : to > q.seen ? min(1, q.seen + dt / .17) : max(0, q.seen - dt / .17);
        const now2 = round(q.high * q.seen * q.seen * (3 - 2 * q.seen));
        if (now2 === q.now) continue;
        if (key === "bottom" && to && !q.now && !S.calm) for (const m of actors.values()) m.body.kick("y", 2.2 + random());   // 被顶起来，弹一下
        q.now = now2;
        backDirty = busy = true;
      }
      if (smooth.floor !== S.floor) {                      // 灯带多出一条，座位跟着让一点
        const d = S.floor - smooth.floor;
        smooth.floor = S.calm || abs(d) < .5 ? S.floor : smooth.floor + d * min(1, dt * 16);
        sit();
        busy = true;
      }
      for (const [id, q] of blinds) {
        if (q.t < 1) { q.t = S.calm ? 1 : min(1, q.t + dt / .16); q.now = round(lerp(q.from, q.to, ease(q.t))); backDirty = busy = true; }
        else if (!q.to) blinds.delete(id);
      }
      let shine = false;
      for (let i = 0; i < glow.length; i++) { const d = want[i] - glow[i]; if (abs(d) > .8) { glow[i] += d * min(1, dt * 5.5); shine = true; } }
      if (S.view === "room" && (shine || house || cozy || wallDirty) && (now - lightAt > .045 || wallDirty)) {
        lightAt = now;
        wallDirty = false;
        backDirty = true;
        drawWalls();
      }
      drawBack(now);
      showCard();
      slide = S.calm ? 0 : max(0, slide - dt);
      busy = stepLures(now, dt) || busy;
      for (const m of [...actors.values()]) busy = stepActor(m, now, dt) || busy;
      busyWalk = false;
      drawRow(now, dt);
      busy = busyWalk || busy;
      stepBits(dt);
      const pens = [...lasers.values()].some(l => l.line.length || l.pts.length), air = bits.length > 0 || pens || lures.size > 0;
      if (air || airShown) {
        a.setTransform(k, 0, 0, k, 0, 0);
        a.clearRect(0, 0, S.w, S.h);
        if (airShown !== air) cAir.hidden = !air;
        airShown = air;
        if (air) {
          drawLasers(now);
          drawLures(now);
          let score = null;                                // 字压在爱心和纸屑上面，喊出来的那句最后画
          for (const words of [false, true]) for (const bit of bits) {
            if (bit.shout) score = bit;
            else if ((bit.kind === "text") === words) drawBit(bit);
          }
          if (score) drawBit(score);
          carve(a, 0);
          busy = true;
        }
      }
      busy = drawWheel(dt) || busy;
      placeTags();
      if (now - spotsAt > .25) {
        const list = [...actors.values()].filter(m => m.spot && !gone(m)).map(m => ({ name: m.name, npc: m.npc, x: round(m.spot.head[0]), y: round(m.spot.head[1]), r: round(R * 1.15) }));
        const key = JSON.stringify(list);
        spotsAt = now;
        if (key !== spotsKey) { spotsKey = key; report({ t: "spots", list }); }
      }
      if (busy) { still = 0; raf = requestAnimationFrame(frame); }
      else rest(now, shine);
    }
    function step(key, d) {
      const to = S[key], v = smooth[key];
      if (v === to) return false;
      smooth[key] = v < to ? min(to, v + d) : max(to, v - d);
      return true;
    }
    /** 没有动作时只剩呼吸和银幕光，慢慢画。暂停时灯亮了，大家还会聊一会儿，再久就停下。 */
    function rest(now, shine) {
      // 暂停后只剩呼吸和摆尾时逐渐降帧。用实际经过的时间计时，别让较低的帧率拖长 20 秒。
      if (S.playing || shine) still = 0;
      else if (!still) still = now;
      const idle = still ? now - still : 0;
      if (S.calm ? !shine : idle >= 20) { last = 0; return; }
      const wait = S.calm ? 90 : idle > 8 ? 180 : idle > 2 ? 110 : 38;
      timer = setTimeout(() => { timer = 0; raf = raf || requestAnimationFrame(frame); }, wait);
    }
    function wake(sec = 0) {
      lively = max(lively, sec);
      still = 0;
      if (dead || raf || !S.live) return;
      clearTimeout(timer);
      timer = 0;
      raf = requestAnimationFrame(frame);
    }

    /** 按钮牌和灯带的孔有编号：像卷帘一样从下往上开、从上往下合，不会一下子跳出来。 */
    function unroll(list, snap) {
      S.holes = list.filter(h => !h.id);
      const here = new Set();
      for (const h of list) if (h.id) {
        here.add(h.id);
        const q = blinds.get(h.id) || { now: 0, to: 0, t: 1 };
        blinds.set(h.id, Object.assign(q, { x: h.x, w: h.w, foot: h.y + h.h }));
        if (q.to !== h.h) Object.assign(q, snap ? { now: h.h, to: h.h, t: 1 } : { from: q.now, to: h.h, t: 0 });
      }
      for (const [id, q] of blinds) if (!here.has(id) && q.to) Object.assign(q, { from: q.now, to: 0, t: 0 });
    }

    // ---------------------------------------------------------------- 外面说的话
    let boxAt = "", audience;
    const hear = {
      wardrobe(m) {
        if (pixels.active !== m.pixel) {                    // 换画风：座位、墙、幕布都按新的来
          pixels.active = m.pixel;
          mural = null; leavers.length = 0; backDirty = true;
          if (S.w) place();
        }
        box.classList.toggle("dots", m.pixel);
        pixels.reset(m.items.map(item => item.art));
        for (const item of m.items) pixels.receive(item);
        wake(.25);
      },
      scene(m) {
        if (m.calm || (m.view && m.view !== S.view)) slide = 0;
        const was = [S.view, S.pic.x, S.pic.y, S.pic.w, S.pic.h].join();
        for (const key of ["pic", "view", "bars", "floor", "house", "open", "warm", "calm", "playing"]) if (key in m) S[key] = m[key];
        if (m.holes) { unroll(m.holes, m.snap); clearWalls(); }
        if (m.snap) for (const key of ["house", "open", "floor", "warm"]) smooth[key] = +S[key];
        if (m.snap) smooth.view = S.view === "front" ? 1 : 0;
        if (m.box) {
          const at = [m.box.x, m.box.y, m.box.w, m.box.h].join();
          if (at !== boxAt) { boxAt = at; put(box, m.box); fit(); }
        }
        if (S.view !== "room") gaze = null;
        sit();
        if (was !== [S.view, S.pic.x, S.pic.y, S.pic.w, S.pic.h].join()) {
          if (headline?.board) headline.life = 0;          // 座位正在挪，墙上那句先收掉，免得有人从字上滑过去
          place();
          if (!card.hidden) put(card, S.pic);
        }
        backDirty = true;
        box.classList.toggle("calm", S.calm);
        wake(.2);
      },
      live(m) {
        S.live = m.on;
        box.classList.toggle("off", !m.on);
        if (m.on) { last = 0; wake(.3); } else { cancelAnimationFrame(raf); clearTimeout(timer); raf = timer = 0; }
      },
      seats(m) {
        if (m.scope !== audience) {
          audience = m.scope;
          clearPoints();
          focus = null;
          for (const actor of [...actors.values()]) drop(actor);
          seats = [];
          bits.length = recent.length = 0;
          chorus = headline = null;
          reply.hidden = true;
        }
        setSeats(m.list);
      },
      act: m => perform(m.from, m.a, m.to),
      /** 自己按着左键揉：手跟着鼠标左右走，来回一趟冒一颗心。x 是舞台里的坐标，空的就是松手了。 */
      rub(m) {
        const e = actors.get(m.from)?.act;
        if (e?.id !== "pat" || !e.target || S.calm) return;
        if (m.x == null) { e.rub = null; if (e.t < 1.7) e.t = 1.7 + e.t % STROKE; return; }
        const to = clamp((m.x - e.target.x) / (R * 1.1), -1, 1);
        if (e.rub == null) { e.way = 1; e.edge = to; } else if (abs(to - e.rub) > .015) e.moved = last;
        e.rub = to;
        if ((to - e.edge) * e.way > 0) e.edge = to;
        else if ((e.edge - to) * e.way > .4) {
          e.way = -e.way; e.edge = to;
          add({ kind: "heart", x: e.target.px + to * R * .9, y: e.target.py - R * 1.9, vx: to * R * 1.6, vy: -R * (1.3 + random()), life: 1, size: R * (.2 + random() * .26), color: [255, 118, 144] });
        }
        wake(.3);
      },
      /** 同频了：光碰到一起的时候，几个人互相看一眼，轻轻蹦一下。 */
      pair(m) {
        const list = m.names.map(name => actors.get(name)).filter(a => a && !gone(a));
        if (S.calm || list.length < 2) return;
        list.forEach((a, i) => { a.nap = a.idle = 0; a.glance = { at: list[(i + 1) % list.length], t: -.35, for: 1.5 }; });
        setTimeout(() => { if (dead) return; for (const a of list) a.body.kick("y", 2.2); wake(1.2); }, 420);
        wake(2.2);
      },
      relay: setRelay,
      "return-pass"(m) { reply.hidden = !m.on; if (m.on) placeReply(); },
      fly: setFly,
      point: setPoint,
      lure: setLure,
      tease: setTease,
      "clear-points": clearPoints,
      say: m => say(m.from, m.text),
      light: m => setLight(m.rgb),
      aim(m) { gaze = m.at == null || S.calm ? null : { x: m.at, at: gaze ? gaze.at : last + .12 }; wake(.3); },
      wheel: setWheel,
      card: setCard,
      ticket: setTicket,
      print: printTicket,
    };
    const watch = new ResizeObserver(fit);
    watch.observe(box);
    fit();
    return {
      box, tell(m) { if (!dead && Object.hasOwn(hear, m.t)) hear[m.t](m); },
      actors, state: S, smooth, icon: actIcon,
      destroy() { dead = true; watch.disconnect(); cancelAnimationFrame(raf); clearTimeout(timer); box.remove(); },
    };
  }

  global.YqkStage = { mount, COLS: 12, ROWS: 5, RING };

  // 透明层自己的页面：和放映页用频道说话。谁先打开都行，互相问一声就接上了。
  if (document.documentElement.hasAttribute("data-hall-layer")) {
    const line = new BroadcastChannel("yqk.hall"), hello = () => line.postMessage({ t: "hello" });
    const stage = mount(document.body, { report: msg => line.postMessage(msg) });
    line.onmessage = e => e.data.t === "who" ? hello() : stage.tell(e.data);
    hello();
  }
})(window);
