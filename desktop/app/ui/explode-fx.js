/* 中键拆解的几种特效。这里只写动作：怎么切、散件去哪、卡片从哪来。抄界面、播放和倒放在 explode.js。
 *
 * 每种特效：
 *   cut(c)       可选。返回一组多边形，把界面切成块；没有就按控件拆成散件
 *   part(p, c)   一块散件的动作 [关键帧, 时间]。最后一帧就是悬停时的样子
 *   twin(p, c)   可选。每块散件多配一个同样大小的空框 [类名, 关键帧, 时间]
 *   card(k, c)   一张卡片的入场。终点永远是平放在自己的格子里，不用写
 *   marks(c)     光效 [类名, 内联样式, 关键帧, 时间, 内容]。类名带 under 的垫在卡片下面，带 once 的收场时不重放
 *   hits(c)      命中的时刻 [毫秒, 力度, 方向角]，整个画面跟着震。rumble 是 [开始, 结束, 力度]，越来越抖
 *   bits(c)      火花和碎屑，画在一张画布上
 * 收场时全部倒放，所以第一帧必须是原样。全程要在 1.2 秒内走完。
 *
 * 力量感来自节奏，不是距离：先收一下，命中时停一拍，再一下子冲出去；卡片落地要砸，不要滑。
 */
(function (global) {
  "use strict";
  const SOFT = "cubic-bezier(0.3, 0, 0.15, 1)", GATHER = "cubic-bezier(0.5, 0, 1, 0.8)";
  const HIT = "cubic-bezier(0.04, 0.82, 0.16, 1)";        // 一下子冲出去，再慢慢停
  const SLAM = "cubic-bezier(0.7, 0, 1, 0.55)";           // 越落越快，砸到底
  const rand = (a, b) => a + Math.random() * (b - a);
  const sign = () => Math.random() < 0.5 ? -1 : 1;
  const many = (n, make) => Array.from({ length: Math.round(n) }, (_, i) => make(i));
  const px = v => v.toFixed(1) + "px";
  const at = (x, y, z) => `translate3d(${px(x)}, ${px(y)}, ${px(z || 0)}) `;
  // 散件的姿势：挪开 x、y、z，再接自己的转动。副本和原位的偏差（p.dx）一并补上。
  const pose = (p, x, y, z, more) => at(p.dx + x, p.dy + y, z) + (more || "") + p.own;
  // 用毫秒写关键帧，几层动作才对得上同一次命中。
  const track = (total, frames, delay) => [frames.map(([ms, frame, easing]) => ({ ...frame, offset: ms / total, ...(easing ? { easing } : {}) })), { duration: total, delay: delay || 0 }];
  const tilt = () => `rotate3d(${rand(-1, 1).toFixed(2)}, ${rand(-1, 1).toFixed(2)}, ${rand(-0.5, 0.5).toFixed(2)}, `;
  // 离 (x, y) 多远、朝哪边
  const from = (p, x, y) => { const vx = p.cx - x, vy = p.cy - y, d = Math.hypot(vx, vy) || 1; return { vx, vy, d, ux: vx / d, uy: vy / d }; };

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

  // ------------------------------------------------------ 共用的光效
  const spot = (x, y) => ({ left: px(x), top: px(y) });
  const ring = (c, ms, big, peak) => ["boom-ring", spot(c.x, c.y), [{ transform: "scale(0.03)", opacity: 0 }, { opacity: peak || 1, offset: 0.03 },
    { transform: `scale(${(big * c.reach / 900).toFixed(2)})`, opacity: 0 }], { duration: 440, delay: ms, easing: HIT }];
  // 命中那一下从命中处迸出来的强光。只闪一次，收场时不重放，暗处看片不刺眼。
  const blink = (c, ms, big, x = c.x, y = c.y) => { const k = big * c.reach / 900; return ["boom-blink once", spot(x, y), [{ transform: `scale(${(k * 0.5).toFixed(2)})`, opacity: 0 },
    { transform: `scale(${k.toFixed(2)})`, opacity: 1, offset: 0.1 }, { opacity: 0.45, offset: 0.4 }, { transform: `scale(${(k * 1.25).toFixed(2)})`, opacity: 0 }], { duration: 130, delay: ms }]; };
  // 出手前把界面压暗，衬出后面那一下
  const dim = (ms, until, peak) => ["boom-dim under", {}, ...track(until + 110, [[0, { opacity: 0 }, SOFT], [ms, { opacity: peak }], [until, { opacity: peak }], [until + 110, { opacity: 0 }]])];
  // 火花：从一点朝四周迸
  const spray = (c, ms, n, fast, more) => many(n * (c.narrow ? 0.5 : 1), () => {
    const a = rand(0, 6.283), v = fast * (0.25 + Math.pow(Math.random(), 1.6) * 0.75) * c.size;
    return { ms: ms + rand(0, 24), x: c.x, y: c.y, vx: Math.cos(a) * v, vy: Math.sin(a) * v - 120, g: 900, drag: 4.2, life: rand(260, 620), size: rand(1.2, 3.4), ...more };
  });

  // 先往里一收，再炸开。大块的迎面飞过来
  const burst = {
    name: "爆炸",
    part(p, c) {
      const { vx, vy, d, ux, uy } = from(p, c.x, c.y);
      const a = d > 6 ? Math.atan2(vy, vx) + rand(-0.35, 0.35) : rand(0, 6.28);
      const far = (rand(120, 260) + 160 * (1 - Math.min(1, d / c.reach))) * c.size;
      // 停在窗口四周悬着，不飞出去：卡片在中间，散件围一圈
      const stay = (v, max) => Math.max(max * -0.02, Math.min(max * 1.02, v));
      const tx = stay(c.x + vx * 1.35 + Math.cos(a) * far, c.W) - p.cx, ty = stay(c.y + vy * 1.35 + Math.sin(a) * far, c.H) - p.cy;
      const axis = tilt(), turn = rand(30, 84) * sign(), pull = Math.min(30, d * 0.09), go = 104 + Math.min(60, d / 16);
      const lift = (Math.random() < 0.35 ? rand(260, 540) : rand(40, 200)) * c.size, o = p.opacity;
      return track(1000, [
        [0, { transform: pose(p, 0, 0, 0, axis + "0deg)"), opacity: o }, GATHER],
        [92, { transform: pose(p, -ux * pull, -uy * pull, 0, axis + "0deg)"), opacity: o }],
        [go, { transform: pose(p, -ux * pull, -uy * pull, 0, axis + "0deg)"), opacity: o }, HIT],
        [go + 330, { transform: pose(p, tx * 1.06, ty * 1.06, lift, `${axis}${(turn * 0.8).toFixed(1)}deg)`), opacity: o }, SOFT],
        [1000, { transform: pose(p, tx, ty, -rand(60, 380) * c.size, `${axis}${turn.toFixed(1)}deg)`), opacity: o * (c.narrow ? rand(0.15, 0.34) : rand(0.3, 0.6)) }],
      ]);
    },
    card(k, c) {
      const ox = c.x - k.cx, oy = c.y - k.cy;
      return track(500, [
        [0, { transform: at(ox, oy, -200) + `rotate(${rand(-70, 70).toFixed(0)}deg) scale(0.05)`, opacity: 0 }, HIT],
        [50, { opacity: 1 }],
        [250, { transform: at(-ox * 0.08, -oy * 0.08, 90) + `rotate(${rand(-5, 5).toFixed(1)}deg) scale(1.1)` }, GATHER],
        [350, { transform: at(0, 0, 0) + "rotate(0deg) scale(0.965)" }, SOFT],
      ], 170 + k.i * 16);
    },
    marks: c => [["boom-charge", spot(c.x, c.y), [{ transform: "scale(1.5)", opacity: 0 }, { opacity: 0.9, offset: 0.7 }, { transform: "scale(0.05)", opacity: 1, offset: 0.98 }, { transform: "scale(0.05)", opacity: 0 }], { duration: 106, easing: GATHER }],
      blink(c, 98, 1.5), ring(c, 104, 1.25), ring(c, 170, 0.8, 0.6)],
    hits: () => [[104, 20], [560, 5]],
    bits: c => [...spray(c, 104, 90, 3600), ...spray(c, 104, 26, 1500, { size: 6, g: 2200, drag: 2.4, life: 800, chip: true })],
  };

  // 两记快刀、一记重刀。每一刀界面都错开一截，重刀之后停一拍才崩开
  const CUTS = [60, 145, 265], SPLIT = 375;
  const slash = {
    name: "斩击",
    cut(c) {
      const keep = (v, max) => Math.max(max * 0.28, Math.min(max * 0.72, v)), m = sign();
      c.qx = keep(c.x, c.W);
      c.qy = keep(c.y, c.H);
      c.lines = [[0.62, -0.1], [-1.12, 0.12], [-0.42, 0]].map(([a, off]) => {
        const dx = Math.cos(a) * m, dy = Math.sin(a), x = c.qx + off * c.W * m, y = c.qy;
        return { dx, dy, nx: -dy, ny: dx, x, y, d: -dy * x + dx * y };
      });
      let pieces = [{ poly: [[0, 0], [c.W, 0], [c.W, c.H], [0, c.H]], sides: [] }];
      for (const l of c.lines) pieces = pieces.flatMap(({ poly, sides }) => [
        { poly: half(poly, l.nx, l.ny, l.d), sides: [...sides, -1] }, { poly: half(poly, -l.nx, -l.ny, -l.d), sides: [...sides, 1] }]);
      return pieces;
    },
    part(p, c) {
      const { ux, uy } = from(p, c.qx, c.qy), far = 0.25 * c.reach + 40, turn = rand(6, 15) * sign(), frames = [[0, { transform: pose(p, 0, 0, 0, "rotate(0deg)"), opacity: 1 }]];
      let x = 0, y = 0;
      c.lines.forEach((l, i) => {
        frames.push([CUTS[i] + 14, { transform: pose(p, x, y, 0, "rotate(0deg)"), opacity: 1 }, HIT]);
        const slip = [15, 15, 40][i] * p.sides[i] * c.size;
        x += l.dx * slip + l.nx * p.sides[i] * (i === 2 ? 9 : 2);
        y += l.dy * slip + l.ny * p.sides[i] * (i === 2 ? 9 : 2);
        frames.push([CUTS[i] + 58, { transform: pose(p, x, y, 0, "rotate(0deg)"), opacity: 1 }]);
      });
      return track(1080, [...frames,
        [SPLIT, { transform: pose(p, x * 1.06, y * 1.06, 0, "rotate(0deg)"), opacity: 1 }, HIT],
        [SPLIT + 340, { transform: pose(p, x + ux * far * 1.08, y + uy * far * 1.08, 110, `rotate(${(turn * 0.9).toFixed(1)}deg)`), opacity: 0.9 }, SOFT],
        [1080, { transform: pose(p, x + ux * far, y + uy * far, -140, `rotate(${turn.toFixed(1)}deg)`), opacity: c.narrow ? 0.22 : 0.42 }]]);
    },
    // 从重刀的刀口里弹出来：先是刀口上的一条线，再猛地撑开
    card(k, c) {
      const l = c.lines[2], off = l.nx * k.cx + l.ny * k.cy - l.d, lean = `rotate(${(Math.atan(l.dy / l.dx) * 57.3).toFixed(1)}deg)`;
      return track(470, [
        [0, { transform: at(-l.nx * off, -l.ny * off) + lean + " scale(1.5, 0.01)", opacity: 0 }, HIT],
        [30, { opacity: 1 }],
        [230, { transform: at(l.nx * off * 0.09, l.ny * off * 0.09) + "rotate(0deg) scale(1.03, 1.16)" }, GATHER],
        [330, { transform: at(0, 0) + "rotate(0deg) scale(1.01, 0.95)" }, SOFT]], SPLIT + 8 + k.i * 14);
    },
    marks: c => [dim(50, SPLIT, 0.45), ...c.lines.map((l, i) => ["boom-blade" + (i === 2 ? " heavy" : ""),
      { left: px(l.x), top: px(l.y), width: px(c.reach * 2.2), marginLeft: px(-c.reach * 1.1), rotate: Math.atan2(l.dy, l.dx).toFixed(3) + "rad" },
      ...track(i === 2 ? 300 : 210, [
        [0, { transform: "translateX(-62%) scale(0.2, 1)", opacity: 0 }],
        [6, { opacity: 1 }],
        [44, { transform: "translateX(0) scale(1, 1)", opacity: 1 }],
        [i === 2 ? 110 : 70, { transform: "translateX(0) scale(1, 0.9)", opacity: 1 }, SOFT],
        [i === 2 ? 300 : 210, { transform: "translateX(6%) scale(1, 0.02)", opacity: 0.2 }]], CUTS[i])]), blink(c, CUTS[2] + 16, 1.3, c.qx, c.qy)],
    hits: c => [...c.lines.map((l, i) => [CUTS[i] + 22, i === 2 ? 22 : 8, Math.atan2(l.dy, l.dx)]), [SPLIT + 210, 6]],
    // 火星顺着刀走的方向甩出去
    bits: c => c.lines.flatMap((l, i) => many((i === 2 ? 70 : 26) * (c.narrow ? 0.5 : 1), () => {
      const s = rand(-0.42, 0.42), v = rand(500, i === 2 ? 3200 : 2200) * c.size, a = rand(-0.3, 0.3);
      return { ms: CUTS[i] + (s + 0.5) * 40, x: l.x + l.dx * s * c.reach, y: l.y + l.dy * s * c.reach, vx: (l.dx + l.nx * a) * v, vy: (l.dy + l.ny * a) * v, g: 1100, drag: 3.6, life: rand(180, 520), size: rand(1.2, 3.2) };
    })),
  };

  // 第一拳砸出裂纹，绷住一拍；第二下玻璃迎面崩过来，再往下掉
  const CRACK = 24, BREAK = 205;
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
      const { d, ux, uy } = from(p, c.x, c.y), near = Math.exp(-d / (0.26 * c.reach)), axis = tilt(), still = { transform: pose(p, 0, 0, 0, axis + "0deg)"), opacity: 1 };
      const dent = { transform: pose(p, ux * 5, uy * 5, -130 * near, `${axis}${(3 + 9 * near).toFixed(1)}deg)`), opacity: 1 };
      const go = BREAK + Math.min(46, d / 18);
      const start = [[0, still], [CRACK, still, HIT], [CRACK + 60, dent], [go, dent, HIT]];
      if (p.ring === 2) return track(900, [...start,
        [go + 260, { transform: pose(p, ux * 0.075 * c.reach, uy * 0.075 * c.reach, 60, `rotate(${(rand(2, 6) * sign()).toFixed(1)}deg)`), opacity: 0.95 }, SOFT],
        [900, { transform: pose(p, ux * 0.045 * c.reach, uy * 0.045 * c.reach, -50, `rotate(${(rand(1, 5) * sign()).toFixed(1)}deg)`), opacity: c.narrow ? 0.3 : 0.5 }]]);
      const wide = rand(110, 330) * c.size, z = rand(220, 600) * c.size, turn = rand(90, 240) * sign();
      return track(1020, [...start,
        [go + 210, { transform: pose(p, ux * wide, uy * wide - 50, z, `${axis}${(turn * 0.35).toFixed(0)}deg)`), opacity: 1 }, SLAM],
        [900, { opacity: 1 }],
        [1020, { transform: pose(p, ux * wide * 1.4, c.H - p.cy + p.h, z, `${axis}${turn.toFixed(0)}deg)`), opacity: 0 }]]);
    },
    // 玻璃一碎，后面的卡片直冲到面前再顿住
    card: k => track(480, [
      [0, { transform: at(0, 30, -1500), opacity: 0 }, HIT],
      [70, { opacity: 1 }],
      [240, { transform: at(0, -6, 120) }, GATHER],
      [350, { transform: at(0, 2, -26) }, SOFT]], BREAK + 85 + k.i * 16),
    marks: c => {
      const lines = c.shards.map(s => `<polygon points="${s.poly.map(v => v.map(n => n.toFixed(1)).join()).join(" ")}"/>`).join("");
      const open = r => `circle(${px(r)} at ${px(c.x)} ${px(c.y)})`;
      return [["boom-crack", {}, ...track(420, [
        [0, { clipPath: open(0), opacity: 1 }], [CRACK, { clipPath: open(8), opacity: 1 }, HIT], [CRACK + 90, { clipPath: open(c.reach), opacity: 1 }], [BREAK, { clipPath: open(c.reach), opacity: 1 }], [420, { clipPath: open(c.reach), opacity: 0 }]]),
      `<svg width="${c.W}" height="${c.H}">${lines}</svg>`], blink(c, CRACK, 0.7), blink(c, BREAK, 1.1), ring(c, BREAK, 1.2, 0.8)];
    },
    hits: () => [[CRACK, 14], [BREAK, 21], [840, 5]],
    bits: c => [...spray(c, CRACK, 34, 2400), ...spray(c, BREAK, 80, 2600, { size: 7, g: 2600, drag: 2, life: 900, chip: true })],
  };

  // 越吸越快、越抖越凶，坍成一个点，安静一瞬，再轰出来
  const GONE = 470, BOOM = 545;
  const hole = {
    name: "黑洞",
    part(p, c) {
      const { vx, vy, d } = from(p, c.x, c.y), a = Math.atan2(vy, vx), rest = rand(0, 6.283), begin = Math.min(90, d / c.reach * 130), o = p.opacity;
      const ox = c.W / 2 + Math.cos(rest) * c.W * rand(0.4, 0.5) - p.cx, oy = c.H / 2 + Math.sin(rest) * c.H * rand(0.4, 0.5) - p.cy;
      const small = Math.min(0.5, rand(46, 92) * c.size / Math.max(p.w, p.h)), last = c.x - p.cx, down = c.y - p.cy;
      return track(1080, [[0, { transform: pose(p, 0, 0, 0, "rotate(0deg) scale(1, 1) rotate(0deg)"), opacity: o }],
        ...many(10, i => {
          // 朝着洞口的方向被扯长
          const t = i / 9, q = Math.pow(t, 2.3), r = d * (1 - q), b = a + 2.5 * q, k = 1 - 0.96 * q, long = 4 * q * (1 - q), at = b * 57.3;
          return [begin + (GONE - begin) * t, { transform: pose(p, Math.cos(b) * r - vx, Math.sin(b) * r - vy, 0,
            `rotate(${at.toFixed(1)}deg) scale(${(k * (1 + 0.9 * long)).toFixed(3)}, ${(k * (1 - 0.5 * long)).toFixed(3)}) rotate(${(-at + 143 * q).toFixed(1)}deg)`), opacity: o }];
        }),
        [GONE + 12, { opacity: 0 }],
        [BOOM, { transform: pose(p, last, down, 0, "rotate(0deg) scale(0.03, 0.03) rotate(143deg)"), opacity: 0 }, HIT],
        [BOOM + 30, { opacity: o }],
        [BOOM + 300, { transform: pose(p, ox * 1.05, oy * 1.05, 120, `rotate(0deg) scale(${(small * 1.5).toFixed(3)}, ${(small * 1.5).toFixed(3)}) rotate(300deg)`), opacity: o }, SOFT],
        [1080, { transform: pose(p, ox, oy, -60, `rotate(0deg) scale(${small.toFixed(3)}, ${small.toFixed(3)}) rotate(${rand(320, 420).toFixed(0)}deg)`), opacity: o * (c.narrow ? 0.35 : 0.55) }]]);
    },
    card(k, c) {
      const ox = c.x - k.cx, oy = c.y - k.cy;
      return track(470, [
        [0, { transform: at(ox, oy, 0) + "rotate(-220deg) scale(0.03)", opacity: 0 }, HIT],
        [30, { opacity: 1 }],
        [230, { transform: at(-ox * 0.1, -oy * 0.1, 110) + "rotate(6deg) scale(1.12)" }, GATHER],
        [340, { transform: at(0, 0, 0) + "rotate(0deg) scale(0.96)" }, SOFT]], BOOM + 6 + k.i * 12);
    },
    marks: c => [dim(420, BOOM, 0.72), ["boom-hole", spot(c.x, c.y), ...track(GONE + 40, [
      [0, { transform: "rotate(0deg) scale(0)", opacity: 0 }, HIT],
      [20, { opacity: 1 }],
      [130, { transform: `rotate(120deg) scale(${(1.1 * c.size).toFixed(2)})`, opacity: 1 }, GATHER],
      [GONE - 40, { transform: `rotate(900deg) scale(${(1.55 * c.size).toFixed(2)})`, opacity: 1 }, SLAM],
      [GONE + 40, { transform: "rotate(1200deg) scale(0)", opacity: 1 }]])], blink(c, BOOM - 4, 1.3), ring(c, BOOM, 1.4), ring(c, BOOM + 60, 0.9, 0.7)],
    rumble: [40, GONE + 20, 9],
    hits: () => [[BOOM, 24]],
    bits: c => [...many(c.narrow ? 36 : 80, () => ({ ms: rand(0, 330), x: c.x, y: c.y, r: rand(0.25, 0.7) * c.reach, a: rand(0, 6.283), life: rand(130, 240), size: rand(1, 2.6), sink: true })), ...spray(c, BOOM, 110, 4200)],
  };

  // 光在点下的地方劈开，越扫越快。扫过的控件被撞飞压扁，留下线框，撞到边框时整个一震
  const PARTED = 112, SWEEP = 390, POW = 1.6;
  const late = (x, c) => PARTED + SWEEP * Math.pow(Math.min(1, Math.abs(x - c.x) / Math.max(c.x, c.W - c.x)), 1 / POW);
  const side = (x, c) => x < c.x ? -1 : 1;
  const scan = {
    name: "扫描",
    hull: { duration: 300, delay: 200 },
    part(p, c) {
      const s = side(p.cx, c), hit = late(p.cx, c), total = hit + 210, o = p.opacity;
      return track(total, [
        [0, { transform: pose(p, 0, 0, 0, "scale(1, 1)"), opacity: o }],
        [hit - 14, { transform: pose(p, 0, 0, 0, "scale(1, 1)"), opacity: o }, HIT],
        [hit + 70, { transform: pose(p, s * 54 * c.size, 0, 0, "scale(1.25, 0.34)"), opacity: o }, GATHER],
        [hit + 150, { transform: pose(p, s * 130 * c.size, 0, 0, "scale(1.7, 0.02)"), opacity: o }],
        [total, { transform: pose(p, s * 210 * c.size, 0, 0, "scale(0.2, 0.01)"), opacity: 0 }]]);
    },
    twin(p, c) {
      const s = side(p.cx, c);
      return ["boom-wire", ...track(480, [
        [0, { transform: at(-s * 20, 0, 0), opacity: 0 }],
        [20, { transform: at(0, 0, 0), opacity: 1 }, HIT],
        [150, { transform: at(s * 34 * c.size, 0, 130), opacity: 1 }, SOFT],
        [480, { transform: at(0, 0, -rand(20, 200)), opacity: c.narrow ? 0.28 : rand(0.3, 0.6) }]], late(p.cx, c))];
    },
    card(k, c) {
      const s = side(k.cx, c);
      return track(430, [
        [0, { clipPath: "inset(-30px 60% -30px 40%)", transform: at(-s * 190 * c.size, 0) + `skewX(${-s * 24}deg) scale(1.2, 0.7)`, opacity: 0 }, HIT],
        [30, { opacity: 1 }],
        [190, { clipPath: "inset(-60px -60px -60px -60px)", transform: at(s * 20, 0) + `skewX(${s * 5}deg) scale(1.02, 1.05)` }, GATHER],
        [290, { transform: at(-s * 5, 0) + "skewX(0deg) scale(1, 0.985)" }, SOFT],
        [430, { clipPath: "inset(-60px -60px -60px -60px)" }]], late(k.cx, c) + 60);
    },
    marks: c => [["boom-core", { left: px(c.x) }, ...track(260, [
      [0, { transform: "scale(0.4, 0)", opacity: 1 }, HIT], [80, { transform: "scale(0.6, 1)", opacity: 1 }], [PARTED, { transform: "scale(0.4, 1)", opacity: 1 }, HIT], [PARTED + 30, { transform: "scale(3, 1)", opacity: 1 }, SOFT], [260, { transform: "scale(0, 1)", opacity: 0 }]])],
    blink(c, PARTED, 1.1), ...[-1, 1].map(s => ["boom-beam" + (s < 0 ? " left" : ""), { left: px(c.x) }, [
      ...many(9, i => ({ transform: `translateX(${px(s * Math.max(c.x, c.W - c.x) * Math.pow(i / 8, POW))})`, opacity: i ? 1 : 0, offset: i / 8 * 0.86 })),
      { transform: `translateX(${px(s * Math.max(c.x, c.W - c.x))})`, opacity: 0 }], { duration: SWEEP / 0.86, delay: PARTED }])],
    hits: () => [[PARTED, 12, 0], [PARTED + SWEEP, 17, 0]],
    bits: c => many(c.narrow ? 50 : 110, () => {
      const s = sign(), way = rand(0.02, 0.98), v = rand(400, 2400) * c.size;
      return { ms: PARTED + SWEEP * Math.pow(way, 1 / POW), x: c.x + s * Math.max(c.x, c.W - c.x) * way, y: rand(0, c.H), vx: s * v, vy: rand(-160, 160), g: 0, drag: 5, life: rand(140, 420), size: rand(1, 2.8) };
    }),
  };

  // 一巴掌拍在桌上：中间先凹下去，方块一圈圈震得跳起来，在半空翻面，再砸回去
  const SLAP = 64, spread = (x, y, c) => SLAP + Math.hypot(x - c.x, y - c.y) / c.reach * 330;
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
    turn(p, c, base) {
      const { d, ux, uy } = from(p, c.x, c.y), near = Math.exp(-d / (0.3 * c.reach)), up = spread(p.cx, p.cy, c), axis = `rotate3d(${(-uy).toFixed(3)}, ${ux.toFixed(3)}, 0, `;
      // 正反两面用同一组数，跳得多高只能由位置决定，不能随机
      const high = (110 + 190 * near) * c.size, go = (z, deg) => ({ transform: at(0, 0, z) + axis + (base + deg) + "deg)" });
      return track(up + 440, [
        [0, go(0, 0), SOFT],
        [SLAP, go(-150 * near, 0)],
        [up, go(-150 * near, 0), HIT],
        [up + 150, go(high, 104)],
        [up + 235, go(high * 0.92, 172), SLAM],
        [up + 335, go(-70, 180), "ease-out"],
        [up + 385, go(-28, 180), "ease-in"],
        [up + 440, go(-40, 180)]]);
    },
    part: (p, c) => flip.turn(p, c, 0),
    twin: (p, c) => ["boom-back", ...flip.turn(p, c, -180)],
    // 卡片跟着跳起来，翻一圈砸进格子
    card: (k, c) => track(480, [
      [0, { transform: at(0, 0, -160) + "rotateY(-190deg) scale(0.9)", opacity: 0 }, HIT],
      [70, { opacity: 1 }],
      [220, { transform: at(0, -16, 300) + "rotateY(-14deg) scale(1)", opacity: 1 }, SLAM],
      [325, { transform: at(0, 3, -34) + "rotateY(0deg) scale(1)" }, "ease-out"],
      [390, { transform: at(0, -1, 14) + "rotateY(0deg) scale(1)" }, "ease-in"]], spread(k.cx, k.cy, c) + 110),
    marks: c => [blink(c, SLAP - 4, 0.8), ring(c, SLAP, 1.3), ring(c, SLAP + 70, 0.9, 0.5)],
    hits: () => [[SLAP, 19, 1.571], [500, 7, 1.571], [660, 9, 1.571]],
    bits: c => spray(c, SLAP, 60, 2600),
  };

  // ------------------------------------------------------ 震动和火花
  /** 把几次命中合成一段镜头抖动：一上来最猛，很快收住。头尾都在原位。 */
  function quake(fx, c) {
    const list = fx.hits(c), END = Math.min(1160, Math.max(...list.map(h => h[0])) + 400), hits = list.map(([ms, power, way]) => ({ ms, power: power * c.size, way: way == null ? rand(0, 6.283) : way, spin: sign() }));
    const [r0, r1, rp] = fx.rumble || [0, 1, 0], frames = [];
    for (let ms = 0; ms <= END; ms += 14) {
      let x = 0, y = 0, deg = 0, zoom = 0;
      for (const h of hits) {
        const t = ms - h.ms;
        if (t < 0) continue;
        const left = h.power * Math.exp(-t / 85), main = left * Math.cos(t * 0.105), cross = left * 0.4 * Math.sin(t * 0.16);
        x += Math.cos(h.way) * main - Math.sin(h.way) * cross;
        y += Math.sin(h.way) * main + Math.cos(h.way) * cross;
        deg += h.spin * main * 0.022;
        zoom += h.power * 0.0021 * Math.exp(-t / 120);
      }
      if (ms > r0 && ms < r1) {
        const grow = rp * c.size * Math.pow((ms - r0) / (r1 - r0), 2);
        x += rand(-grow, grow);
        y += rand(-grow, grow);
      }
      const calm = Math.min(1, (END - ms) / 120);
      frames.push({ transform: `translate(${px(x * calm)}, ${px(y * calm)}) rotate(${(deg * calm).toFixed(3)}deg) scale(${(1 + zoom * calm).toFixed(4)})` });
    }
    frames[0].transform = frames[frames.length - 1].transform = "translate(0px, 0px) rotate(0deg) scale(1)";
    return [frames, { duration: END }];
  }

  /** 画出 ms 时刻的火花和碎屑。位置只由时间算出，倒放就是把时间倒着给。 */
  function paint(g, bits, ms, k, tone) {
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, g.canvas.width, g.canvas.height);
    g.setTransform(k, 0, 0, k, 0, 0);
    g.lineCap = "round";
    bits.forEach((b, i) => {
      const t = ms - b.ms;
      if (t <= 0 || t >= b.life) return;
      const left = 1 - t / b.life, spot = t => {
        if (b.sink) { const q = Math.pow(t / b.life, 2), a = b.a + 1.1 * q; return [b.x + Math.cos(a) * b.r * (1 - q), b.y + Math.sin(a) * b.r * (1 - q)]; }
        const s = t / 1000, slow = (1 - Math.exp(-b.drag * s)) / b.drag;
        return [b.x + b.vx * slow, b.y + b.vy * slow + b.g * s * s / 2];
      };
      const [x, y] = spot(t);
      g.globalAlpha = b.sink ? Math.min(1, t / 40) : Math.min(1, left * 2.2);
      g.fillStyle = g.strokeStyle = tone[i % tone.length];
      if (b.chip) {                                          // 碎片：边转边掉的小三角
        const r = b.size * (0.5 + (i % 5) * 0.3), a = i + t * 0.013 * (i % 2 ? 1 : -1), flat = Math.cos(t * 0.011 + i);
        g.beginPath();
        for (let n = 0; n < 3; n++) g.lineTo(x + Math.cos(a + n * 2.2) * r, y + Math.sin(a + n * 2.2) * r * flat);
        g.fill();
        return;
      }
      const [x0, y0] = spot(Math.max(0, t - 26));            // 火花：拖一截尾巴
      g.lineWidth = b.size * (b.sink ? 1 : 0.35 + left * 0.65);
      g.beginPath();
      g.moveTo(x0, y0);
      g.lineTo(x, y);
      g.stroke();
    });
    g.globalAlpha = 1;
  }

  const EFFECTS = { burst, slash, glass, hole, scan, flip }, RANDOM = "random", KEY = "yqk.boom.fx";
  const names = [...Object.entries(EFFECTS).map(([id, fx]) => [id, fx.name]), [RANDOM, "随机"]];
  let last = "";
  const api = global.YqkExplodeFx = {
    quake, paint,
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
    /** 每种光效和背板各一个，预热时先画一遍用。 */
    samples(c) {
      const seen = new Map();
      for (const fx of Object.values(EFFECTS)) {
        if (fx.cut) fx.cut(c);
        const p = { cx: 9, cy: 9, w: 9, h: 9, dx: 0, dy: 0, own: "", opacity: 1 };
        for (const [cls, style, , , html] of fx.marks(c)) seen.set(cls, [cls, style, html]);
        if (fx.twin) seen.set(fx.twin(p, c)[0], [fx.twin(p, c)[0], { width: "90px", height: "60px" }]);
      }
      return [...seen.values()];
    },
    /** 这一次用哪种。随机时不和上一次重样。 */
    take() {
      const all = Object.keys(EFFECTS), rest = all.filter(id => id !== last), id = api.choice;
      last = id === RANDOM ? rest[Math.floor(Math.random() * rest.length)] : id;
      return Object.assign({ id: last }, EFFECTS[last]);
    },
  };
})(window);
