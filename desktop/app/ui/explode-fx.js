/* 中键拆解的几种特效。这里只写动作：怎么切、散件去哪、卡片从哪来。抄界面、播放和倒放在 explode.js。
 *
 * 每种特效：
 *   cut(c)       可选。返回一组多边形，把界面切成块；没有就按控件拆成散件
 *   part(p, c)   一块散件的动作 [关键帧, 时间]。最后一帧就是悬停时的样子
 *   twin(p, c)   可选。每块散件多配一个同样大小的空框 [类名, 关键帧, 时间]
 *   card(k, c)   一张卡片的入场。终点永远是平放在自己的格子里，不用写
 *   marks(c)     点击处的光效 [类名, 内联样式, 关键帧, 时间, 内容]
 * 收场时全部倒放，所以第一帧必须是原样。全程要在 1.2 秒内走完。
 */
(function (global) {
  "use strict";
  const FAST = "cubic-bezier(0.12, 0.8, 0.3, 1)", SOFT = "cubic-bezier(0.3, 0, 0.15, 1)";
  const SPRING = "cubic-bezier(0.18, 1.3, 0.4, 1)", FALL = "cubic-bezier(0.5, 0.05, 0.9, 0.55)";
  const rand = (a, b) => a + Math.random() * (b - a);
  const sign = () => Math.random() < 0.5 ? -1 : 1;
  const px = v => v.toFixed(1) + "px";
  const at = (x, y, z) => `translate3d(${px(x)}, ${px(y)}, ${px(z || 0)}) `;
  // 散件的姿势：挪开 x、y、z，再接自己的转动。副本和原位的偏差（p.dx）一并补上。
  const pose = (p, x, y, z, more) => at(p.dx + x, p.dy + y, z) + (more || "") + p.own;

  // 多边形留下 nx·x + ny·y <= d 的那一半
  function half(poly, nx, ny, d) {
    const out = [], side = ([x, y]) => nx * x + ny * y - d;
    poly.forEach((a, i) => {
      const b = poly[(i + 1) % poly.length], u = side(a), v = side(b);
      if (u <= 0) out.push(a);
      if ((u < 0 && v > 0) || (u > 0 && v < 0)) out.push([a[0] + (b[0] - a[0]) * u / (u - v), a[1] + (b[1] - a[1]) * u / (u - v)]);
    });
    return out;
  }
  const inside = (poly, c) => half(half(half(half(poly, -1, 0, 0), 1, 0, c.W), 0, -1, 0), 0, 1, c.H);
  const ring = (c, delay, peak) => ["boom-ring", { left: px(c.x), top: px(c.y) },
    [{ transform: "scale(0.02)", opacity: 0 }, { opacity: peak, offset: 0.04 }, { transform: "scale(1)", opacity: 0 }], { duration: 620, delay, easing: FAST }];
  const flash = c => ["boom-flash", { left: px(c.x), top: px(c.y) },
    [{ transform: "scale(0.02)", opacity: 0 }, { opacity: 0.9, offset: 0.05 }, { transform: "scale(1)", opacity: 0 }], { duration: 420, easing: FAST }];

  const burst = {
    name: "爆炸",
    // 停在窗口四周悬着，不飞出去：卡片在中间，散件围一圈
    part(p, c) {
      const vx = p.cx - c.x, vy = p.cy - c.y, d = Math.hypot(vx, vy);
      const a = d > 6 ? Math.atan2(vy, vx) + rand(-0.35, 0.35) : rand(0, 6.28);
      const far = (rand(120, 260) + 160 * (1 - Math.min(1, d / c.reach))) * c.size;
      const stay = (v, max) => Math.max(max * -0.02, Math.min(max * 1.02, v));
      const tx = stay(c.x + vx * 1.35 + Math.cos(a) * far, c.W) - p.cx, ty = stay(c.y + vy * 1.35 + Math.sin(a) * far, c.H) - p.cy;
      const axis = `rotate3d(${rand(-1, 1).toFixed(2)}, ${rand(-1, 1).toFixed(2)}, ${rand(-0.5, 0.5).toFixed(2)}, `, turn = rand(24, 68) * sign();
      return [[
        { transform: pose(p, 0, 0, 0, axis + "0deg)"), opacity: p.opacity, easing: FAST },
        { transform: pose(p, tx * 0.9, ty * 0.9, rand(30, 170) * c.size, `${axis}${(turn * 0.7).toFixed(1)}deg)`), opacity: p.opacity, offset: 0.5, easing: SOFT },
        { transform: pose(p, tx, ty, -rand(60, 380) * c.size, `${axis}${turn.toFixed(1)}deg)`), opacity: p.opacity * (c.narrow ? rand(0.15, 0.34) : rand(0.3, 0.6)) },
      ], { duration: 900, delay: Math.min(110, d / 9) }];
    },
    card: (k, c) => [[
      { transform: at(c.x - k.cx, c.y - k.cy, -260) + `rotate(${rand(-50, 50).toFixed(0)}deg) scale(0.12)`, opacity: 0 },
      { opacity: 1, offset: 0.4 },
    ], { duration: 560, delay: 230 + k.i * 28, easing: SPRING }],
    marks: c => [ring(c, 0, 0.9), ring(c, 90, 0.4), flash(c)],
  };

  // 三刀划过，界面沿刀口错开，停一拍再散
  const slash = {
    name: "斩击",
    cut(c) {
      const keep = (v, max) => Math.max(max * 0.28, Math.min(max * 0.72, v)), m = sign();
      c.qx = keep(c.x, c.W);
      c.qy = keep(c.y, c.H);
      c.lines = [[-0.42, 0], [0.62, -0.1], [-1.12, 0.12]].map(([a, off]) => {
        const dx = Math.cos(a) * m, dy = Math.sin(a), x = c.qx + off * c.W * m, y = c.qy;
        return { dx, dy, nx: -dy, ny: dx, x, y, d: -dy * x + dx * y };
      });
      let pieces = [{ poly: [[0, 0], [c.W, 0], [c.W, c.H], [0, c.H]], sides: [] }];
      for (const l of c.lines) pieces = pieces.flatMap(({ poly, sides }) => [
        { poly: half(poly, l.nx, l.ny, l.d), sides: [...sides, -1] }, { poly: half(poly, -l.nx, -l.ny, -l.d), sides: [...sides, 1] }]);
      return pieces;
    },
    part(p, c) {
      let sx = 0, sy = 0;
      c.lines.forEach((l, i) => {
        const slip = [20, 13, 9][i] * p.sides[i];
        sx += l.dx * slip;
        sy += l.dy * slip;
      });
      const vx = p.cx - c.qx, vy = p.cy - c.qy, d = Math.hypot(vx, vy) || 1, far = 0.2 * c.reach + 40, turn = rand(4, 11) * sign();
      return [[
        { transform: pose(p, 0, 0, 0, "rotate(0deg)"), opacity: 1 },
        { transform: pose(p, 0, 0, 0, "rotate(0deg)"), opacity: 1, offset: 0.16, easing: FAST },
        { transform: pose(p, sx, sy, 0, "rotate(0deg)"), opacity: 1, offset: 0.34 },
        { transform: pose(p, sx * 1.2, sy * 1.2, 0, "rotate(0deg)"), opacity: 1, offset: 0.44, easing: FAST },
        { transform: pose(p, vx / d * far, vy / d * far, -140, `rotate(${turn.toFixed(1)}deg)`), opacity: c.narrow ? 0.22 : 0.42 },
      ], { duration: 980 }];
    },
    // 从主刀口里弹出来：先是刀口上的一条线，再撑开成卡片
    card(k, c) {
      const l = c.lines[0], off = l.nx * k.cx + l.ny * k.cy - l.d;
      return [[
        { transform: at(-l.nx * off, -l.ny * off) + `rotate(${(Math.atan(l.dy / l.dx) * 57.3).toFixed(1)}deg) scale(1.1, 0.01)`, opacity: 0 },
        { opacity: 1, offset: 0.12 },
      ], { duration: 520, delay: 400 + k.i * 22, easing: SPRING }];
    },
    marks: c => c.lines.map((l, i) => ["boom-slash", { left: px(l.x), top: px(l.y), width: px(c.reach * 2), marginLeft: px(-c.reach), rotate: Math.atan2(l.dy, l.dx).toFixed(3) + "rad" }, [
      { transform: "translateX(-60%) scale(0.1, 1)", opacity: 0 },
      { opacity: 1, offset: 0.05, easing: FAST },
      { transform: "translateX(0) scale(1, 1)", opacity: 1, offset: 0.45 },
      { transform: "translateX(0) scale(1, 0.05)", opacity: 0 },
    ], { duration: 330, delay: i * 65 }]),
  };

  // 从点下的地方裂开。中间的碎片往下掉，靠边的留在框上
  const glass = {
    name: "碎屏",
    cut(c) {
      const n = c.narrow ? 8 : 10, turn = rand(0, 6.28), out = [];
      const spokes = Array.from({ length: n }, (_, i) => {
        const a = turn + (i + rand(-0.26, 0.26)) / n * 6.283;
        return [0.13, 0.37, 3].map(r => { const far = r * c.reach * (r < 1 ? rand(0.75, 1.25) : 1); return [c.x + Math.cos(a) * far, c.y + Math.sin(a) * far]; });
      });
      spokes.forEach((a, i) => {
        const b = spokes[(i + 1) % n];
        out.push({ poly: [[c.x, c.y], a[0], b[0]], ring: 0 }, { poly: [a[0], a[1], b[1], b[0]], ring: 1 }, { poly: [a[1], a[2], b[2], b[1]], ring: 2 });
      });
      return c.shards = out.map(s => Object.assign(s, { poly: inside(s.poly, c) }));
    },
    part(p, c) {
      const vx = p.cx - c.x, vy = p.cy - c.y, d = Math.hypot(vx, vy) || 1, ux = vx / d, uy = vy / d;
      const axis = `rotate3d(${rand(-1, 1).toFixed(2)}, ${rand(-1, 1).toFixed(2)}, ${rand(-0.4, 0.4).toFixed(2)}, `, still = { transform: pose(p, 0, 0, 0, axis + "0deg)"), opacity: 1 };
      const jolt = { transform: pose(p, ux * 5, uy * 5, 0, axis + "3deg)"), opacity: 1, offset: 0.14 }, delay = Math.min(130, d / 6);
      if (p.ring === 2) return [[still, { ...jolt, easing: SOFT },
        { transform: pose(p, ux * 0.035 * c.reach, uy * 0.035 * c.reach, -50, `rotate(${(rand(1, 4) * sign()).toFixed(1)}deg)`), opacity: c.narrow ? 0.3 : 0.5 }], { duration: 800, delay }];
      const fall = c.H - p.cy + p.h, turn = rand(60, 170) * sign();
      return [[still, { ...jolt, easing: FALL },
        { opacity: 1, offset: 0.8 },
        { transform: pose(p, ux * rand(40, 130), fall, rand(0, 260), `${axis}${turn.toFixed(0)}deg)`), opacity: 0 }], { duration: 900, delay: delay + rand(0, 70) }];
    },
    card: k => [[
      { transform: at(0, 40, -900), opacity: 0 },
      { opacity: 1, offset: 0.5 },
    ], { duration: 560, delay: 300 + k.i * 24, easing: "cubic-bezier(0.16, 0.9, 0.3, 1)" }],
    marks: c => [["boom-crack", {}, [{ opacity: 0 }, { opacity: 1, offset: 0.04 }, { opacity: 1, offset: 0.4 }, { opacity: 0 }], { duration: 460 },
      `<svg width="${c.W}" height="${c.H}">` + c.shards.map(s => `<polygon points="${s.poly.map(v => v.map(n => n.toFixed(1)).join()).join(" ")}"/>`).join("") + "</svg>"], flash(c)],
  };

  // 全部卷进点下的地方，再甩出来：散件绕成一圈，卡片落到中间
  const swirl = (r, a, turn, steps, end) => Array.from({ length: steps + 1 }, (_, i) => {
    const t = i / steps, far = r * Math.pow(1 - t, 1.25), b = a + turn * t * t;
    return { x: Math.cos(b) * far, y: Math.sin(b) * far, k: 1 - t * (1 - end), deg: turn * t * t * 57.3, t };
  });
  const hole = {
    name: "黑洞",
    part(p, c) {
      const vx = p.cx - c.x, vy = p.cy - c.y, d = Math.hypot(vx, vy), a = Math.atan2(vy, vx), rest = rand(0, 6.283);
      const ox = c.W / 2 + Math.cos(rest) * c.W * rand(0.4, 0.5) - p.cx, oy = c.H / 2 + Math.sin(rest) * c.H * rand(0.4, 0.5) - p.cy;
      const small = Math.min(0.5, rand(46, 92) * c.size / Math.max(p.w, p.h));
      return [[
        ...swirl(d, a, 2.6, 7, 0.03).map(s => ({ transform: pose(p, s.x - vx, s.y - vy, 0, `rotate(${s.deg.toFixed(1)}deg) scale(${s.k.toFixed(3)})`), opacity: p.opacity, offset: s.t * 0.56 })),
        { transform: pose(p, c.x - p.cx, c.y - p.cy, 0, "rotate(149deg) scale(0.03)"), opacity: 0, offset: 0.6, easing: FAST },
        { transform: pose(p, ox, oy, -60, `rotate(${rand(180, 420).toFixed(0)}deg) scale(${small.toFixed(3)})`), opacity: p.opacity * (c.narrow ? 0.35 : 0.55) },
      ], { duration: 1000, delay: Math.min(120, d / c.reach * 150) }];
    },
    card(k, c) {
      const vx = k.cx - c.x, vy = k.cy - c.y;
      return [swirl(Math.hypot(vx, vy), Math.atan2(vy, vx), -2.2, 8, 0.03).reverse().map(s => (
        { transform: at(s.x - vx, s.y - vy) + `rotate(${s.deg.toFixed(1)}deg) scale(${s.k.toFixed(3)})`, opacity: s.t === 1 ? 0 : 1, offset: 1 - s.t })),
      { duration: 520, delay: 500 + k.i * 20, easing: "cubic-bezier(0.2, 0.7, 0.3, 1)" }];
    },
    marks: c => [["boom-hole", { left: px(c.x), top: px(c.y) }, [
      { transform: "rotate(0deg) scale(0)", opacity: 0, easing: FAST },
      { opacity: 1, offset: 0.05 },
      { transform: `rotate(260deg) scale(${c.size})`, opacity: 1, offset: 0.4 },
      { transform: `rotate(520deg) scale(${c.size * 1.12})`, opacity: 1, offset: 0.66, easing: SOFT },
      { transform: "rotate(700deg) scale(0)", opacity: 0 }], { duration: 980 }]],
  };

  // 两道光从点下的地方向左右扫，扫过的控件压成一条线，留下线框
  const SWEEP = 460, late = (x, c) => Math.abs(x - c.x) / Math.max(c.x, c.W - c.x) * SWEEP;
  const scan = {
    name: "扫描",
    hull: { duration: 300, delay: 160 },
    part: (p, c) => [[
      { transform: pose(p, 0, 0, 0, "scale(1, 1)"), opacity: p.opacity, easing: SOFT },
      { transform: pose(p, 0, 0, 0, "scale(1.02, 0.03)"), opacity: p.opacity, offset: 0.6 },
      { transform: pose(p, 0, 0, 0, "scale(0.2, 0.01)"), opacity: 0 }], { duration: 300, delay: late(p.cx, c) }],
    twin: (p, c) => ["boom-wire", [
      { transform: at(0, 0, 0), opacity: 0 },
      { opacity: 1, offset: 0.25 },
      { transform: at(0, 0, -rand(20, 200)), opacity: c.narrow ? 0.28 : rand(0.3, 0.6) }], { duration: 520, delay: late(p.cx, c) + 40, easing: SOFT }],
    card: (k, c) => [[
      { clipPath: "inset(-30px 50% -30px 50%)", transform: at(0, 0), opacity: 0 },
      { opacity: 1, offset: 0.1 },
      { clipPath: "inset(-30px -30px -30px -30px)" }], { duration: 420, delay: 190 + late(k.cx, c), easing: SOFT }],
    marks: c => [-1, 1].map(s => ["boom-beam" + (s < 0 ? " left" : ""), { left: px(c.x) }, [
      { transform: "translateX(0)", opacity: 0 },
      { opacity: 1, offset: 0.03 },
      { opacity: 1, offset: 0.85 },
      { transform: `translateX(${px(s * Math.max(c.x, c.W - c.x))})`, opacity: 0 }], { duration: SWEEP }]),
  };

  // 界面分成方块，从点下的地方一圈圈翻过去，露出背面
  const spread = (x, y, c) => Math.hypot(x - c.x, y - c.y) / c.reach * 430;
  const flip = {
    name: "翻牌",
    cut(c) {
      const cols = Math.max(3, Math.min(8, Math.round(c.W / 175))), rows = Math.max(3, Math.min(6, Math.round(c.H / 165))), out = [];
      const cx = i => Math.round(c.W * i / cols), cy = i => Math.round(c.H * i / rows);
      for (let i = 0; i < cols * rows; i++) {
        const a = i % cols, b = Math.floor(i / cols);
        out.push({ poly: [[cx(a), cy(b)], [cx(a + 1), cy(b)], [cx(a + 1), cy(b + 1)], [cx(a), cy(b + 1)]] });
      }
      return out;
    },
    turn(p, c, from) {
      const vx = p.cx - c.x, vy = p.cy - c.y, d = Math.hypot(vx, vy) || 1, axis = `rotate3d(${(-vy / d).toFixed(3)}, ${(vx / d).toFixed(3)}, 0, `;
      const go = (z, deg) => at(0, 0, z) + axis + (from + deg) + "deg)";
      return [[
        { transform: go(0, 0), easing: "cubic-bezier(0.4, 0, 0.7, 0.6)" },
        { transform: go(90, 100), offset: 0.45, easing: "cubic-bezier(0.2, 0.6, 0.3, 1)" },
        { transform: go(-30, 194), offset: 0.8, easing: "ease-out" },
        { transform: go(-40, 180) }], { duration: 560, delay: spread(p.cx, p.cy, c) }];
    },
    part: (p, c) => flip.turn(p, c, 0),
    twin: (p, c) => ["boom-back", ...flip.turn(p, c, -180)],
    card: (k, c) => [[
      { transform: at(0, 0, 60) + "rotateY(-105deg)", opacity: 0 },
      { opacity: 1, offset: 0.15 },
      { transform: at(0, 0, 30) + "rotateY(12deg)", opacity: 1, offset: 0.7 }], { duration: 520, delay: 230 + spread(k.cx, k.cy, c), easing: "ease-out" }],
    marks: () => [],
  };

  const EFFECTS = { burst, slash, glass, hole, scan, flip }, RANDOM = "random", KEY = "yqk.boom.fx";
  const names = [...Object.entries(EFFECTS).map(([id, fx]) => [id, fx.name]), [RANDOM, "随机"]];
  let last = "";
  const api = global.YqkExplodeFx = {
    /** 能选的特效 [[id, 名字]]，最后一个是「随机」。 */
    names,
    get choice() {
      let id = null;
      try { id = localStorage.getItem(KEY); } catch (e) {}
      return names.some(one => one[0] === id) ? id : "burst";
    },
    set choice(id) { if (names.some(one => one[0] === id)) try { localStorage.setItem(KEY, id); } catch (e) {} },
    /** 换成下一种，存下来。 */
    next() { api.choice = names[(names.findIndex(one => one[0] === api.choice) + 1) % names.length][0]; },
    /** 这一次用哪种。随机时不和上一次重样。 */
    take() {
      const all = Object.keys(EFFECTS), rest = all.filter(id => id !== last), id = api.choice;
      last = id === RANDOM ? rest[Math.floor(Math.random() * rest.length)] : id;
      return Object.assign({ id: last }, EFFECTS[last]);
    },
  };
})(window);
