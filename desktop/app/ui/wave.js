/* 波浪进度条：两股丝线互相缠绕、起伏，中间填深色，尽头用竖线封口。
 * 只在画面上看得见、正在播放、刚跳转或鼠标靠近时逐帧画，约 40 帧。其余时候慢慢平静，然后完全停下。
 * 画布铺在进度条现有的 27px 里，不接收鼠标，不改变播控栏高度。
 */
(function (global) {
  "use strict";
  const FRAME = 20;              // 画完一帧先歇这么久再对齐屏幕，高刷屏上也只有约 40 帧
  const CALM = { play: 0.78, near: 1, idle: 0.42, stall: 1, pause: 0.04 };
  const TAU = Math.PI * 2;
  const mix = (a, b, k) => a + (b - a) * k;
  const smooth = k => { k = Math.min(1, Math.max(0, k)); return k * k * (3 - 2 * k); };

  // bars 是滑条，它们的 --v 和 --buf 就是要画的位置。own(el) 返回这条是不是个人进度。
  // resting() 为真时只画一张静止的波形，市场里的小卡片用。
  function create(stack, bars, own, resting) {
    const canvas = document.createElement("canvas");
    canvas.className = "yqk-wave";
    canvas.setAttribute("aria-hidden", "true");
    const probe = document.createElement("i");
    probe.className = "yqk-wave-ink";
    probe.hidden = true;
    const ctx = canvas.getContext("2d");
    const lanes = bars.map(el => ({ el, kick: 0, kickFor: 0, lost: null, ink: null }));
    let look = null, raf = 0, timer = 0, last = 0, phase = 0, energy = CALM.pause, heat = 0;
    let playing = false, stalled = false, inkAt = 0, width = 0, height = 0, dpr = 1;
    let restingFrame = null;
    // 鼠标靠近：lift 是展开程度，aim 是鼠标的横坐标，两者都慢半拍跟上。
    const zone = stack.closest(".yqk-deck, .mk-bars, .mk-card") || stack;
    let close = false, lift = 0, aim = 0, aimTo = 0;
    const bump = (x, wide) => lift * Math.exp(-(((x - aim) / wide) ** 2));

    const still = () => !global.YqkMotion || global.YqkMotion.off() || Boolean(resting?.());
    const shown = () => canvas.isConnected && canvas.checkVisibility({ opacityProperty: true, visibilityProperty: true });
    const percent = (el, name) => (parseFloat(el.style.getPropertyValue(name)) || 0) / 100;

    // 颜色写在样式里，跟着主题和插件参数变。这里只取算好的结果。
    function readInk(now) {
      if (now - inkAt < 600 && lanes[0].ink) return;
      inkAt = now;
      for (const lane of lanes) {
        probe.classList.toggle("is-own", own(lane.el));
        probe.classList.toggle("is-muted", lane.el.disabled);
        const css = getComputedStyle(probe);
        lane.ink = { line: css.color, fill: css.backgroundColor, high: css.borderTopColor,
          lost: css.outlineColor, rail: css.textDecorationColor, buffer: css.columnRuleColor };
      }
    }

    // 一段丝线。from、to 是像素，amp 是起伏上限，seed 让每条的形状不同。
    function strand(from, to, mid, amp, seed, lane, opt) {
      const { color, fill, high, tangle, tip, most } = opt, length = to - from;
      if (length < 1) return;
      const step = 4, count = Math.max(2, Math.ceil(length / step));
      const front = to - lane.kickFor * 520;       // 跳转后从尽头往回传的一阵波
      const a = [], b = [], loose = Array.from({ length: Math.round(tangle * 3) }, () => []);
      for (let i = 0; i <= count; i++) {
        const x = from + length * i / count, d = x - from;
        const ends = (tip ? smooth(d / 70) : mix(0.12, 1, smooth(d / 46))) * mix(0.12, 1, smooth((to - x) / 46));
        const hit = lane.kick * Math.exp(-(((x - front) / 90) ** 2)) * 0.9;
        const swell = 0.72 + 0.28 * Math.sin(x / 88 - phase * 0.37 + seed);      // 一条上总有几处高、几处低
        const h = Math.min(most, amp * ends * Math.min(1.25, swell + hit) * (1 + 0.16 * lift + 0.55 * bump(x, 64)));
        const p = x / 27 - phase + seed;
        const twist = 1.15 * Math.sin(x / 95 + phase * 0.31 + seed * 2);
        a.push(x, mid + h * Math.sin(p));
        b.push(x, mid + h * (0.84 * Math.sin(p + Math.PI * 0.8 + twist) + 0.16 * Math.sin(x / 13 + phase * 1.7)));
        loose.forEach((pts, n) => pts.push(x, mid + h * (0.95 - n * 0.12) *
          Math.sin(x / (19 + n * 7) + phase * (n % 2 ? -0.9 : 1.35) + seed * 3 + n * 2.1 + twist)));
      }
      const trace = pts => { for (let i = 0; i < pts.length; i += 2) i ? ctx.lineTo(pts[i], pts[i + 1]) : ctx.moveTo(pts[0], pts[1]); };
      ctx.beginPath();
      trace(a);
      for (let i = b.length - 2; i >= 0; i -= 2) ctx.lineTo(b[i], b[i + 1]);
      ctx.closePath();
      ctx.globalAlpha = tip ? 1 : 0.5;
      ctx.fillStyle = fill;
      ctx.fill();
      ctx.globalAlpha = 1;
      const line = (pts, w, style, alpha) => {
        ctx.beginPath();
        trace(pts);
        ctx.lineWidth = w;
        ctx.strokeStyle = style;
        ctx.globalAlpha = alpha;
        ctx.stroke();
        ctx.globalAlpha = 1;
      };
      loose.forEach(pts => line(pts, 0.9, color, 0.5));
      line(b, 1.5 + 0.4 * lift, color, 0.85);
      line(a, 2 + 0.5 * lift, color, 1);
      // 高光沿着丝线流动
      const shine = ctx.createLinearGradient(from, 0, to, 0), at = (phase * 0.045 + seed) % 1;
      const n = Math.max(1, Math.round(length / 260));
      for (let i = 0; i <= n * 4; i++) {
        const k = i / (n * 4);
        shine.addColorStop(k, Math.cos((k * n - at) * TAU) > 0.4 ? high : "transparent");
      }
      line(a, 1.1, shine, 0.95);
    }

    // 个人进度是一条粗细变化的飘带，往左淡出。
    function ribbon(from, to, mid, amp, lane, ink) {
      const length = to - from;
      if (length < 1) return;
      const count = Math.max(2, Math.ceil(length / 4)), top = [], bottom = [];
      const front = to - lane.kickFor * 520;
      for (let i = 0; i <= count; i++) {
        const x = from + length * i / count;
        const hit = lane.kick * Math.exp(-(((x - front) / 90) ** 2));
        const ends = smooth((x - from) / 60) * mix(0.35, 1, smooth((to - x) / 40));
        const y = mid + amp * ends * (0.6 + hit) * Math.sin(x / 34 - phase + 1) * 0.75;
        const w = 0.8 + ends * (0.9 + 1.2 * (0.5 + 0.5 * Math.sin(x / 41 + phase * 0.8)) + hit);
        top.push(x, y - w);
        bottom.push(x, y + w);
      }
      ctx.beginPath();
      for (let i = 0; i < top.length; i += 2) i ? ctx.lineTo(top[i], top[i + 1]) : ctx.moveTo(top[0], top[1]);
      for (let i = bottom.length - 2; i >= 0; i -= 2) ctx.lineTo(bottom[i], bottom[i + 1]);
      ctx.closePath();
      const paint = ctx.createLinearGradient(from, 0, to, 0), n = Math.max(1, Math.round(length / 200));
      paint.addColorStop(0, "transparent");
      for (let i = 1; i <= n * 3; i++) {
        const k = i / (n * 3);
        paint.addColorStop(k, Math.cos((k * n - phase * 0.05) * TAU) > 0.55 ? ink.high : i < 2 ? ink.fill : ink.line);
      }
      ctx.fillStyle = paint;
      ctx.fill();
    }

    // 还没播到的那根细线。鼠标靠近时变粗，指着的地方像被拨了一下，轻轻荡开。
    // start、stop 是整根线的两头，画其中一截时弧度也要接得上。
    function rail(from, to, mid, color, wide, start, stop, tall) {
      if (to <= from) return;
      const y = x => mid + tall * smooth((x - start) / 24) * smooth((stop - x) / 24) * bump(x, 44) * Math.sin((x - aim) / 8.5 - phase * 1.5);
      ctx.beginPath();
      ctx.moveTo(from, y(from));
      if (tall) for (let x = Math.max(from, aim - 110); x < Math.min(to, aim + 110); x += 3) ctx.lineTo(x, y(x));
      ctx.lineTo(to, y(to));
      ctx.lineWidth = wide;
      ctx.strokeStyle = color;
      ctx.stroke();
    }

    function draw(now, resting = false) {
      const box = stack.getBoundingClientRect();
      const ratio = global.devicePixelRatio || 1;
      if (box.width !== width || box.height !== height || ratio !== dpr) {
        width = box.width; height = box.height; dpr = ratio;
        canvas.width = Math.round(width * dpr);
        canvas.height = Math.round(height * dpr);
      }
      readInk(now);
      const rows = lanes.filter(lane => lane.el.offsetWidth);
      // 暂停后仍有播放心跳。画面没变时保留上一帧，但缓冲推进、房间另一条轨道
      // 移动、窗口缩放、配色改变时仍须更新。播放时不计算这个标记。
      if (resting) {
        const frame = JSON.stringify([width, height, dpr, energy, lift, lift && Math.round(aim), rows.map(({ el, ink, lost }) =>
          [el.id, own(el), el.offsetTop, el.offsetWidth, el.offsetHeight,
            percent(el, "--v"), percent(el, "--buf"), ink, lost?.now])]);
        if (frame === restingFrame) return;
        restingFrame = frame;
      } else restingFrame = null;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, height);
      ctx.lineJoin = ctx.lineCap = "round";
      for (const lane of rows) {
        const r = lane.el.getBoundingClientRect(), pad = lane.el.id === "yqk-seek-public" ? 4.5 : 5.5;     // 滑块半宽

        const left = r.left - box.left + pad, room = r.width - pad * 2, mid = r.top - box.top + r.height / 2;
        const to = left + room * percent(lane.el, "--v"), loaded = left + room * percent(lane.el, "--buf");
        // 地面灯带收窄时保留波峰和游标，不把它们画到画布或相邻轨道外。
        const clearance = Math.min(mid, height - mid);
        const most = Math.min(rows.length > 1 ? 6 : 12.5, clearance - .5);
        const limit = Math.min(rows.length > 1 ? 5 : 10.5, most - .5);
        const amp = limit * look.sway * mix(0.45, 1.05, energy), ink = lane.ink;
        const tail = left + room;
        const tall = lift < 0.02 ? 0 : rows.length > 1 ? 1.6 : 4;
        rail(Math.max(to, loaded), tail, mid, ink.rail, mix(1.2, 2.6, lift), to, tail, tall);
        rail(to, Math.min(loaded, tail), mid, ink.buffer, mix(2, 3, lift), to, tail, tall);
        // 往回跳，失去的一段先留着变红。往前跳，新增的一段先发亮再接上。
        const edge = lane.lost ? left + room * lane.lost.now / 100 : to, end = Math.min(edge, to);
        if (edge !== to) {
          strand(end, Math.max(edge, to), mid, amp * 0.9, 4, lane,
            { color: edge < to ? ink.high : ink.lost, fill: edge < to ? ink.fill : ink.lost, high: ink.high, tangle: 0, tip: false, most });
        }
        if (rows.length > 1 && own(lane.el)) ribbon(left, end, mid, amp, lane, ink);
        else strand(left, end, mid, amp, 0.6, lane, { color: ink.line, fill: ink.fill, high: ink.high, tangle: look.tangle, tip: true, most });
        if (heat > 0.02 && !lane.lost) {
          ctx.save();
          ctx.globalCompositeOperation = "source-atop";
          ctx.globalAlpha = heat * (0.86 + 0.12 * Math.sin(phase * 1.6));
          ctx.fillStyle = ink.lost;
          ctx.fillRect(left, r.top - box.top - 6, to - left, r.height + 12);
          ctx.restore();
        }
        const cap = Math.min(2 * most, rows.length > 1 ? 9 + lift : 14 + 6 * lift), thick = 2 + lift;
        ctx.fillStyle = ink.high;
        ctx.fillRect(to - thick / 2, mid - cap / 2, thick, cap);
      }
    }

    function tick(now) {
      raf = 0;
      if (!look || document.hidden || !shown()) return;      // 下一次进度上报会再叫醒
      if (still()) {
        energy = CALM.play;
        heat = 0;
        lift = close ? 1 : 0;
        aim = aimTo;
        for (const lane of lanes) { lane.kick = 0; lane.lost = null; }
        draw(now, true);
        return;
      }
      const dt = Math.min(0.1, (now - last) / 1000);
      last = now;
      if (close && !zone.matches(":hover")) close = false;     // 播控栏在鼠标底下收起时收不到离开事件
      const goal = stalled ? CALM.stall : playing ? (close ? CALM.near : CALM.play) : close ? CALM.idle : CALM.pause;
      lift += ((close ? 1 : 0) - lift) * Math.min(1, dt * (close ? 11 : 6));
      if (!close && lift < 0.02) lift = 0;
      aim += (aimTo - aim) * Math.min(1, dt * 16);
      let busy = playing || stalled || close || lift > 0 || Math.abs(energy - goal) > 0.01;
      energy += (goal - energy) * Math.min(1, dt * (goal > energy ? 6 : 1.4));
      heat += ((stalled ? 1 : 0) - heat) * Math.min(1, dt * 4);
      busy = busy || heat > 0.02;
      for (const lane of lanes) {
        if (lane.kick > 0) {
          lane.kickFor += dt;
          lane.kick = Math.max(0, lane.kick - dt / 1.5);
          busy = true;
        }
        if (lane.lost && !lane.lost.held) {
          lane.lost.age += dt;
          const k = lane.lost.age / look.trail;
          lane.lost.now = mix(lane.lost.from, lane.lost.to, smooth((k - 0.35) / 0.65));
          if (k >= 1) lane.lost = null;
          busy = true;
        }
      }
      const kick = Math.max(...lanes.map(lane => lane.kick));
      if (busy) phase += dt * look.speed * (1.1 + 5.2 * energy + 5 * kick);
      else energy = goal;
      draw(now, !busy);
      if (busy) timer = setTimeout(() => { timer = 0; raf = requestAnimationFrame(tick); }, FRAME);
    }

    // 减少动态效果时只画一张静止的波形，位置变了才重画。
    function wake() {
      if (!look || raf || timer || document.hidden) return;
      last = performance.now() - FRAME;
      raf = requestAnimationFrame(tick);
    }
    function stop() {
      cancelAnimationFrame(raf);
      clearTimeout(timer);
      raf = timer = 0;
    }
    return {
      wake,
      // 鼠标靠近时给横坐标，离开给 null。
      near(x) {
        if (x != null) {
          if (!close && lift < 0.05) aim = x;
          aimTo = x;
        }
        close = x != null;
        wake();
      },
      set(values) {
        look = values;
        inkAt = -Infinity;
        restingFrame = null;
        if (!look) {
          stop();
          canvas.remove();
          probe.remove();
          for (const lane of lanes) { lane.kick = 0; lane.lost = null; }
        } else {
          if (!canvas.isConnected) stack.append(probe, canvas);
          wake();
        }
      },
      state(next) { playing = next.playing; stalled = next.stalled; wake(); },
      // 按住拖动时，原位置一直留着，松手再收。
      hold(el, at) {
        const lane = lanes.find(item => item.el === el);
        if (look && lane && look.trail > 0 && !still()) lane.lost = at == null ? null : { now: at, held: true };
        wake();
      },
      jump(el, from, to) {
        const lane = lanes.find(item => item.el === el);
        if (!look || !lane || still()) return;
        lane.kick = 1;
        lane.kickFor = 0;
        energy = 1;
        lane.lost = look.trail > 0 ? { from, to, now: from, age: 0 } : null;
        wake();
      },
      destroy() {
        stop();
        look = null;
        canvas.remove();
        probe.remove();
      }
    };
  }

  global.YqkWave = { create };
})(window);
