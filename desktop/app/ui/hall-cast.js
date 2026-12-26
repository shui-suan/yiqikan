/* 放映厅里的小人：长什么样、怎么动。全部用 Canvas 现画，多大都清楚。
 *
 * 角色造型出自 Gemini 的设定图（猫耳兜帽、圆眼镜、红围巾白猫、耳机），另外几个照同样的比例补的。
 * 头是一颗椭球，五官、刘海、耳朵都记在球面上，再按转头的角度投影，所以能从背影一直转到正脸。
 * 动作只给出「此刻该在哪」，真正的位置由弹簧去追，任何两个动作之间都接得上。
 *
 * 长度单位是头的半径。身体的原点在两肩正中，y 向下。
 */
(function (global) {
  "use strict";
  const PI = Math.PI, { sin, cos, abs, min, max, round, hypot } = Math;
  const clamp = (v, a, b) => max(a, min(b, v));
  const lerp = (a, b, k) => a + (b - a) * k;
  const ease = k => { k = clamp(k, 0, 1); return k * k * (3 - 2 * k); };
  /** 从 a 到 b 逐渐升起，从 c 到 d 逐渐落下。 */
  const span = (t, a, b, c, d) => ease((t - a) / (b - a)) * (1 - ease((t - c) / (d - c)));

  // ---------------------------------------------------------------- 颜色
  const hex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
  const mix = (a, b, k) => [0, 1, 2].map(i => a[i] + (b[i] - a[i]) * k);
  const css = (c, a = 1) => "rgba(" + round(c[0]) + "," + round(c[1]) + "," + round(c[2]) + "," + +a.toFixed(3) + ")";
  function hsl(h, s, l) {
    const f = n => {
      const k = (n + h / 30) % 12;
      return 255 * (l - s * min(l, 1 - l) * max(-1, min(k - 3, 9 - k, 1)));
    };
    return [f(0), f(8), f(4)];
  }

  // ---------------------------------------------------------------- 角色
  // hue 是默认色相，可以自己调，衣服、饰品和名字跟着变。
  const CAST = {
    cat: { name: "猫耳兜帽", hue: 28, hair: "#6b4636", skin: "#fde0cd", hood: "#f6ead8", ears: "cat", bangs: "soft" },
    megane: { name: "圆眼镜", hue: 216, hair: "#2d2f3a", skin: "#fbdcc6", cut: "messy", bangs: "messy", glasses: true },
    mochi: { name: "团子", hue: 356, fur: "#f8f5f0", animal: true, scarf: true },
    phones: { name: "耳机", hue: 158, hair: "#a9abb6", skin: "#fce0cf", cut: "short", bangs: "messy", phones: true },
    twin: { name: "双马尾", hue: 322, hair: "#5b3f63", skin: "#fee3d4", cut: "bob", bangs: "straight", tails: true },
    bunny: { name: "兔耳兜帽", hue: 204, hair: "#8a6a55", skin: "#fee2d2", hood: "#eef1f7", ears: "bunny", bangs: "soft" },
    fox: { name: "狐耳", hue: 18, hair: "#d9853f", skin: "#fde0cc", cut: "long", bangs: "soft", ears: "fox" },
    cap: { name: "鸭舌帽", hue: 92, hair: "#3a3130", skin: "#f3cdb2", cut: "short", bangs: "none", cap: true },
  };
  const KINDS = Object.keys(CAST);

  /** 没挑过形象的人，按名字给一个固定的，谁看到的都一样。 */
  function lookOf(name, look) {
    if (look && Object.hasOwn(CAST, look.kind) && Number.isFinite(look.hue)) return look;
    let h = 2166136261;
    for (const ch of String(name)) h = Math.imul(h ^ ch.codePointAt(0), 16777619) >>> 0;
    const kind = KINDS[h % KINDS.length];
    return { kind, hue: (CAST[kind].hue + ((h >>> 8) % 7 - 3) * 14 + 360) % 360 };
  }

  function paint(look) {
    const c = CAST[look.kind], h = look.hue;
    const light = c.hood || c.animal;
    return {
      ...c,
      hair: hex(c.hair || "#3a3130"), skin: hex(c.fur || c.skin), fur: c.fur && hex(c.fur),
      cloth: c.animal ? hex(c.fur) : light ? hex(c.hood) : hsl(h, .36, .42),
      sleeve: c.animal ? hex(c.fur) : c.hood ? mix(hex(c.hood), hsl(h, .72, .62), .7) : hsl(h, .36, .42),
      trim: hsl(h, .7, .6), deep: hsl(h, .5, .32), glow: hsl(h, .95, .66), name: hsl(h, .8, .76),
      hood: c.hood && hex(c.hood),
    };
  }

  // ---------------------------------------------------------------- 弹簧
  // [刚度, 阻尼]。数值越大跟得越紧；阻尼偏小的会多晃一下。
  const FEEL = { x: [60, 13], y: [210, 17], lean: [120, 13], squash: [340, 17], gb: [70, 13], gh: [95, 14], pitch: [130, 15],
    roll: [130, 13], hand: [230, 20], lit: [40, 13], prop: [170, 16], reach: [150, 19] };

  const REST = { x: 0, y: 0, lean: 0, squash: 0, gb: 0, gh: 0, pitch: 0, roll: 0, lit: 0,
    ls: .5, lf: .55, lu: -1.15, rs: -.5, rf: .55, ru: -1.15, prop: 0 };
  const KIND_OF = { ls: "hand", lf: "hand", lu: "hand", rs: "hand", rf: "hand", ru: "hand" };

  function createBody() {
    const now = {}, vel = {};
    for (const k in REST) { now[k] = REST[k]; vel[k] = 0; }
    const flop = { x: 0, v: 0, y: 0, w: 0 };           // 马尾、长耳朵这些软的东西
    let last = 0;
    return {
      now, flop,
      jump(to) { for (const k in to) if (k in now) { now[k] = to[k]; vel[k] = 0; } },
      kick(k, v) { vel[k] += v; },
      /** 往目标走 dt 秒，返回还动得明不明显。 */
      step(to, dt) {
        let busy = 0;
        const n = max(1, Math.ceil(dt / .009)), h = dt / n;
        for (let i = 0; i < n; i++) {
          for (const k in REST) {
            const [stiff, damp] = FEEL[KIND_OF[k] || k];
            vel[k] += ((to[k] - now[k]) * stiff - vel[k] * damp) * h;
            now[k] += vel[k] * h;
          }
          const headX = now.x + now.lean * 1.1 + now.roll * .5 + sin(now.gb + now.gh) * .25;
          const push = (headX - last) / h;
          last = headX;
          flop.v += (-flop.x * 90 - flop.v * 7 - push * 5) * h;
          flop.x = clamp(flop.x + flop.v * h, -.9, .9);
          flop.w += (-flop.y * 110 - flop.w * 8 + vel.y * 9) * h;
          flop.y = clamp(flop.y + flop.w * h, -.6, .6);
        }
        for (const k in REST) busy = max(busy, abs(vel[k]), abs(to[k] - now[k]) * 3);
        return max(busy, abs(flop.v) * .4) > .05;
      },
    };
  }

  // ---------------------------------------------------------------- 画法
  /** 一次绘制用到的光。k 是衣服本色露出多少，其余时候只是一个带银幕反光的影子。 */
  function pen(g, light, lit) {
    const dark = mix([12, 13, 19], light.rim, .05);
    const tone = c => mix(dark, [0, 1, 2].map(i => c[i] * light.amb[i]), lit);
    const edge = mix(light.rim, [255, 255, 255], .12 * light.power);
    const lx = light.x, ly = light.y;
    const outline = lit > .3 ? .34 * (lit - .3) : 0;
    const layers = (color, run, k = 1) => {
      const base = tone(color), power = light.power * k;
      // 银幕在他们前面，光从头顶和肩头漏过来：先铺亮边，再往下错开盖上本色
      run(css(mix(base, edge, clamp(power, 0, 1))), 0, 0);
      run(css(mix(base, edge, clamp(power * .42, 0, 1))), lx * .5, ly * .5);
      run(css(base), lx, ly);
    };
    return {
      g, tone, lit,
      fill(path, color, k) {
        if (outline) {
          g.lineJoin = "round";
          g.lineWidth = .075;
          g.strokeStyle = css(mix(tone(color), [38, 26, 40], .62), min(1, outline * 4));
          g.stroke(path);
        }
        layers(color, (style, x, y) => {
          g.translate(x, y);
          g.fillStyle = style;
          g.fill(path);
          g.translate(-x, -y);
        }, k);
      },
      stroke(path, color, width, k) {
        g.lineCap = g.lineJoin = "round";
        if (outline) {
          g.lineWidth = width + .075;
          g.strokeStyle = css(mix(tone(color), [38, 26, 40], .62), min(1, outline * 4));
          g.stroke(path);
        }
        g.lineWidth = width;
        layers(color, (style, x, y) => {
          g.translate(x, y);
          g.strokeStyle = style;
          g.stroke(path);
          g.translate(-x, -y);
        }, k);
      },
      flat(path, color, a = 1) { if (!path) return; g.fillStyle = css(tone(color), a); g.fill(path); },
      line(path, color, width, a = 1) {
        g.lineCap = g.lineJoin = "round";
        g.lineWidth = width;
        g.strokeStyle = css(tone(color), a);
        g.stroke(path);
      },
    };
  }

  const ellipse = (x, y, rx, ry = rx, rot = 0) => { const p = new Path2D(); p.ellipse(x, y, rx, ry, rot, 0, 2 * PI); return p; };
  /** 过一串点的圆滑闭合曲线。 */
  function blob(pts) {
    const p = new Path2D(), n = pts.length, mid = i => [(pts[i % n][0] + pts[(i + 1) % n][0]) / 2, (pts[i % n][1] + pts[(i + 1) % n][1]) / 2];
    p.moveTo(...mid(n - 1));
    for (let i = 0; i < n; i++) p.quadraticCurveTo(pts[i][0], pts[i][1], ...mid(i));
    p.closePath();
    return p;
  }
  function poly(pts) {
    const p = new Path2D();
    pts.forEach((q, i) => (i ? p.lineTo(q[0], q[1]) : p.moveTo(q[0], q[1])));
    p.closePath();
    return p;
  }

  // ---------------------------------------------------------------- 头
  /** 球面上的点投到画面上。a 是绕竖轴的方位（正脸为 0，正数在他的左手边），e 是仰角。 */
  function skull(psi, pitch) {
    const cp = cos(pitch), sp = sin(pitch);
    const at = (a, e, r = 1) => {
      const s = sin(a) * cos(e) * r, f0 = cos(a) * cos(e) * r, u0 = sin(e) * r * .94;
      const f = f0 * cp + u0 * sp, u = u0 * cp - f0 * sp;
      return [s * cos(psi) + f * sin(psi), -u, f * cos(psi) - s * sin(psi)];
    };
    /** 转到背面去的点压在轮廓线上，这样一块脸会从边缘慢慢转进来。 */
    const mid = Math.atan2(sin(psi), cos(psi));
    const edge = (a, e, r = 1) => at(clamp(mid + a, -PI / 2, PI / 2) - mid, e, r);
    return { at, edge, mid, front: cos(psi) };
  }

  /** 球面上的一块：每行给仰角和左右各多宽。整块都在背面就是 null。 */
  function patch(head, rows, r) {
    const left = [], right = [];
    for (const [e, w] of rows) {
      if (abs(head.mid) - w >= PI / 2 - .02) continue;
      left.push(head.edge(-w, e, r));
      right.push(head.edge(w, e, r));
    }
    return left.length > 2 ? blob(left.concat(right.reverse())) : null;
  }

  const FACE = [[.7, .95], [.3, 1.12], [-.1, 1.12], [-.45, .98], [-.8, .72], [-1.12, .5]];
  // 刘海的下沿：方位、仰角
  const BANGS = {
    soft: [[-1.35, -.2], [-1.05, .12], [-.8, .02], [-.55, .3], [-.3, .16], [-.05, .36], [.2, .17], [.5, .33], [.78, .04], [1.05, .14], [1.35, -.2]],
    straight: [[-1.4, -.62], [-1.12, -.05], [-.95, .12], [-.6, .14], [-.3, .1], [0, .15], [.3, .1], [.6, .14], [.95, .12], [1.12, -.05], [1.4, -.62]],
    messy: [[-1.35, -.12], [-1.08, .2], [-.86, -.06], [-.62, .32], [-.4, .02], [-.16, .38], [.1, .06], [.36, .42], [.62, .05], [.9, .3], [1.12, -.02], [1.35, -.1]],
    none: [[-1.35, .05], [-1, .42], [-.5, .5], [0, .52], [.5, .5], [1, .42], [1.35, .05]],
  };

  function eyes(q, head, kind, look) {
    const g = q.g, ink = look.animal ? [58, 46, 44] : [52, 38, 42];
    for (const side of [-1, 1]) {
      const [x, y, z] = head.at(side * .43, look.animal ? -.04 : -.17, .99);
      if (z < .12) continue;
      g.save();
      g.translate(x, y);
      g.scale(clamp(z * 1.15, .2, 1), 1);
      const p = new Path2D();
      if (kind === "happy") { p.moveTo(-.18, .07); p.quadraticCurveTo(0, -.2, .18, .07); q.line(p, ink, .078); }
      else if (kind === "sleep") { p.moveTo(-.18, -.01); p.quadraticCurveTo(0, .15, .18, -.01); q.line(p, ink, .072); }
      else if (kind === "tight") {
        p.moveTo(side * .13, -.1); p.lineTo(side * -.1, .01); p.lineTo(side * .13, .12);
        q.line(p, ink, .07);
      } else if (kind === "shock") {
        q.flat(ellipse(0, 0, .2, .23), [255, 255, 255]);
        q.line(ellipse(0, 0, .2, .23), ink, .035);
        q.flat(ellipse(0, .01, .055), ink);
      } else {
        const h = look.animal ? .19 : .255, w = look.animal ? .125 : .165;
        q.flat(ellipse(0, 0, w, h), ink);
        if (!look.animal) q.flat(ellipse(0, .085, w * .8, h * .56), mix(look.trim, ink, .22));
        g.fillStyle = css([255, 255, 255], .35 + .6 * q.lit);
        g.fill(ellipse(-.045, -.095, .058, .072));
        g.fill(ellipse(.05, .1, .026, .03));
      }
      g.restore();
    }
  }

  function mouth(q, head, kind, look) {
    const [x, y, z] = head.at(0, look.animal ? -.33 : -.56, .97);
    if (z < .15) return;
    const g = q.g, ink = [96, 56, 56], p = new Path2D();
    g.save();
    g.translate(x, y);
    g.scale(clamp(z * 1.1, .25, 1), 1);
    if (kind === "laugh") {
      p.moveTo(-.19, -.06); p.quadraticCurveTo(0, -.1, .19, -.06); p.quadraticCurveTo(.16, .2, 0, .2); p.quadraticCurveTo(-.16, .2, -.19, -.06);
      q.flat(p, [150, 52, 60]);
      q.flat(ellipse(0, .12, .09, .055), [240, 128, 128]);
    } else if (kind === "o") q.flat(ellipse(0, .02, .07, .095), [140, 56, 62]);
    else if (kind === "wavy") { p.moveTo(-.13, .04); p.quadraticCurveTo(-.07, -.05, 0, .02); p.quadraticCurveTo(.07, .08, .13, 0); q.line(p, ink, .05); }
    else if (look.animal) { p.moveTo(-.15, -.01); p.quadraticCurveTo(-.08, .1, 0, 0); p.quadraticCurveTo(.08, .1, .15, -.01); q.line(p, ink, .045); }
    else { p.moveTo(-.09, -.01); p.quadraticCurveTo(0, .065, .09, -.01); q.line(p, ink, .045); }
    if (look.animal) q.flat(ellipse(0, -.05, .05, .035), [240, 150, 150]);
    g.restore();
  }

  /** 一只立在头顶的耳朵。a 是方位，朝前的一面看得到里面的粉色。 */
  function ear(q, head, side, look, flop) {
    const kind = look.ears || "cat", bunny = kind === "bunny", fox = kind === "fox";
    const [x, y, z] = head.at(side * (bunny ? 1.2 : PI / 2), bunny ? 1.02 : .82, 1.04);
    const g = q.g, front = head.front, wide = .42 + .58 * abs(front);
    const tip = bunny ? 1.12 : fox ? .74 : .56, base = bunny ? .24 : fox ? .4 : .36;
    const out = x / .8;                                    // 朝外斜
    g.save();
    g.translate(x, y + .1);
    g.rotate(clamp(out * (bunny ? .16 : .34), -.5, .5) + (bunny ? flop.x * .5 : flop.x * .12));
    g.scale(wide, 1);
    const p = new Path2D();
    if (bunny) {
      const b = flop.x * .5;
      p.moveTo(-base, .1); p.bezierCurveTo(-base * 1.5, -tip * .5, -base + b, -tip, b, -tip - .06);
      p.bezierCurveTo(base + b, -tip, base * 1.5, -tip * .5, base, .1); p.closePath();
    } else {
      p.moveTo(-base, .14); p.quadraticCurveTo(-base * .72, -tip * .62, -.05, -tip); p.quadraticCurveTo(0, -tip - .05, .05, -tip);
      p.quadraticCurveTo(base * .72, -tip * .62, base, .14); p.closePath();
    }
    const color = look.animal ? look.fur : look.hood ? (bunny ? look.hood : look.trim) : fox ? look.hair : look.trim;
    q.fill(p, color);
    if (front > .08) {
      g.save();
      g.translate(0, bunny ? -.06 : .02);
      g.scale(.56, .72);
      q.flat(p, look.animal || look.hood ? [246, 176, 172] : mix(look.hair, [255, 240, 225], .75), clamp(front * 2, 0, .9));
      g.restore();
    } else if (fox) {
      g.save(); g.clip(p); q.flat(poly([[-1, -tip * .5], [1, -tip * .5], [1, -2], [-1, -2]]), [70, 44, 38], .85); g.restore();
    }
    g.restore();
    return z;
  }

  function strands(cut, front, flop) {
    // 后脑勺的头发：从头顶绕一圈，下沿按发型长短分岔。front 为正时是正脸，只露两侧。
    const low = cut === "long" ? 1.55 : cut === "bob" ? .92 : cut === "messy" ? .82 : .74;
    const f = flop.x * .16, top = -1.06, pts = [[-.02, top]];
    pts.push([.62, top + .04], [1.02, -.62], [1.12, -.05], [cut === "long" ? 1.16 : 1.06, .42]);
    if (cut === "messy") pts.push([1.2, .62], [.86, .66], [.74, .98], [.44, .76], [.2, 1.02], [-.08, .78], [-.36, 1], [-.56, .72], [-.86, .92], [-.9, .6], [-1.2, .58]);
    else if (cut === "short") pts.push([1, .68], [.72, .72], [.5, .92], [.26, .78], [0, .94], [-.28, .78], [-.52, .9], [-.74, .7], [-1, .66]);
    else pts.push([1.08 + f, low * .8], [.92 + f, low], [.5 + f, low * .94], [.2 + f, low * 1.06], [-.12 + f, low * .95], [-.5 + f, low * 1.05], [-.92 + f, low], [-1.08 + f, low * .8]);
    pts.push([cut === "long" ? -1.16 : -1.06, .42], [-1.12, -.05], [-1.02, -.62], [-.62, top + .04]);
    return blob(pts);
  }

  function tail(q, head, side, look, flop) {
    const [x, y, z] = head.at(side * 1.75, .42, 1.06), g = q.g;
    const f = flop.x * 1.1, d = flop.y * .5, out = clamp(x, -1, 1) * .42;
    const p = new Path2D(), bx = x + out + f * .6, by = y + .62 - d, ex = x + out * .8 + f * 1.5, ey = y + 1.72 - d;
    p.moveTo(x - .1, y); p.bezierCurveTo(bx - .3, by - .42, ex - .34, ey - .7, ex, ey);
    p.bezierCurveTo(ex + .12, ey - .62, bx + .2, by - .3, x + .12, y); p.closePath();
    q.fill(p, look.hair);
    q.fill(ellipse(x, y, .17, .15), look.trim);
    return z;
  }

  function drawHead(q, look, now, flop, mood) {
    const g = q.g, psi = PI - (now.gb + now.gh), head = skull(psi, now.pitch), front = head.front;
    const late = [];                                       // 转到镜头这一侧的，最后画
    const layer = (draw, z) => (z > 0 ? late.push(draw) : draw());
    const skin = look.skin, face = patch(head, FACE, look.animal ? 1.1 : .975);

    if (look.tails) for (const s of [-1, 1]) layer(() => tail(q, head, s, look, flop), head.at(s * 1.75, .42)[2] + .3);
    if (look.ears && !look.hood) for (const s of [-1, 1]) if (front > 0) ear(q, head, s, look, flop);

    if (look.animal) {
      if (front > 0) for (const s of [-1, 1]) ear(q, head, s, look, flop);
      q.fill(blob([[0, -1], [.72, -.96], [1.14, -.42], [1.24, .22], [.96, .74], [.4, .9], [-.4, .9], [-.96, .74], [-1.24, .22], [-1.14, -.42], [-.72, -.96]]), look.fur);
      if (front <= 0) for (const s of [-1, 1]) ear(q, head, s, look, flop);
      if (face) {
        features(1.13);
        for (const s of [-1, 1]) for (const e of [-.2, -.36]) {
          const a = head.at(s * .82, e, 1.12), b = head.at(s * 1.18, e + .05, 1.62);
          if (a[2] < .1) continue;
          const p = new Path2D(); p.moveTo(a[0], a[1]); p.lineTo(b[0], b[1]);
          q.line(p, [150, 138, 134], .028, .8);
        }
      }
    } else if (look.hood) {
      if (front > 0) for (const s of [-1, 1]) ear(q, head, s, look, flop);
      q.fill(blob([[0, -1.2], [.78, -1.12], [1.22, -.55], [1.3, .1], [1.16, .68], [.98, 1.02], [.4, 1.08], [-.4, 1.08], [-.98, 1.02], [-1.16, .68], [-1.3, .1], [-1.22, -.55], [-.78, -1.12]]), look.hood);
      if (front <= 0) for (const s of [-1, 1]) ear(q, head, s, look, flop);
      // 兜帽的接缝，从后面看是一条弧
      const seam = new Path2D();
      let open = false;
      for (let e = 1.35; e > -.95; e -= .12) {
        const p = head.at(PI, e, 1.17);
        if (p[2] < .05) { open = false; continue; }
        open ? seam.lineTo(p[0], p[1]) : seam.moveTo(p[0], p[1]);
        open = true;
      }
      q.line(seam, look.deep, .035, .4);
      if (look.ears === "cat") for (const [a, e, r] of [[2.4, .66, .4], [-2.75, .1, .3]]) {
        const p = head.at(a, e, 1.12);
        if (p[2] > .1) q.flat(ellipse(p[0], p[1], r * clamp(p[2] * 1.2, .3, 1), r * .8, a), look.trim, .55);
      }
      if (face) {
        q.flat(patch(head, [[.86, .9], [.4, 1.24], [-.1, 1.28], [-.6, 1.1], [-1.05, .7]], 1.12), mix(look.hair, [30, 20, 26], .45));
        q.flat(face, skin);
        features(.98);
        bangs(1.02);
      }
    } else {
      const hair = strands(look.cut, front, flop);
      if (front <= 0) {
        // 背对着，先画脖子和耳朵，头发盖在上面
        for (const s of [-1, 1]) { const p = head.at(s * 1.5, -.2, 1.02); q.fill(ellipse(p[0], p[1], .15, .2), skin); }
        q.fill(hair, look.hair);
      } else q.fill(hair, look.hair);
      if (face) {
        q.flat(face, skin);
        features(.97);
      }
      bangs(1.05);
      shine();
      if (look.cut === "messy") for (const [x, a] of [[.06, .5], [-.14, -.35]]) {
        const p = new Path2D(); p.moveTo(x - .1, -1); p.quadraticCurveTo(x + a * .3, -1.42, x + a * .75 + flop.x * .3, -1.4); p.quadraticCurveTo(x + a * .45, -1.2, x + .12, -.98); p.closePath();
        q.fill(p, look.hair);
      }
      if (look.ears && front <= 0) for (const s of [-1, 1]) ear(q, head, s, look, flop);
    }

    if (look.cap) {
      if (front > .3) q.flat(ellipse(0, -.1, 1, .3), [30, 22, 26], .35);
      const crown = blob([[0, -1.24], [.66, -1.16], [1.08, -.7], [1.14, -.2], [.6, -.12], [-.6, -.12], [-1.14, -.2], [-1.08, -.7], [-.66, -1.16]]);
      q.fill(crown, mix(look.trim, look.cloth, .55));
      const btn = head.at(0, PI / 2, 1.2);
      q.flat(ellipse(btn[0], btn[1] + .04, .1, .06), look.deep);
      if (front > -.3) {                                   // 帽檐：正面是一道月牙，侧面往前伸
        const x = sin(head.mid) * .74, wide = .52 + .44 * abs(front), y = -.2 + .06 * max(0, front) - now.pitch * .5;
        const brim = new Path2D();
        brim.moveTo(x - wide, y - .02); brim.quadraticCurveTo(x, y - .12, x + wide, y - .02);
        brim.quadraticCurveTo(x + wide * .8, y + .26, x, y + .27); brim.quadraticCurveTo(x - wide * .8, y + .26, x - wide, y - .02); brim.closePath();
        q.fill(brim, look.deep);
      } else {                                             // 后面的调节扣
        const p = head.at(PI, -.02, 1.12);
        q.flat(ellipse(p[0], p[1] - .12, .26 * abs(front), .16), look.hair);
      }
    }
    if (look.phones) {
      const band = new Path2D(), k = abs(front);
      band.ellipse(0, -.1, max(.12, 1.12 * k), 1.12, 0, PI, 0);
      q.stroke(band, [52, 54, 64], .13);
      for (const s of [-1, 1]) {
        const p = head.at(s * PI / 2, -.12, 1.1);
        if (p[2] < -.35) continue;
        const cup = ellipse(p[0], p[1], .15 + .2 * (1 - k), .33);
        q.fill(cup, [44, 46, 56]);
        q.flat(ellipse(p[0] + s * front * .05, p[1], .05 + .13 * (1 - k), .2), look.glow);
      }
    }
    late.forEach(draw => draw());
    return head;

    function features(r) {
      const blush = mood.blush || 0;
      for (const s of [-1, 1]) {
        const p = head.at(s * .78, -.4, r);
        if (p[2] > .12) q.flat(ellipse(p[0], p[1], .17 * clamp(p[2] * 1.2, .2, 1), .1), [246, 136, 128], .42 + .4 * blush);
      }
      eyes(q, head, mood.eyes || "open", look);
      mouth(q, head, mood.mouth || "smile", look);
      if (look.glasses) for (const s of [-1, 1]) {
        const p = head.at(s * .43, -.13, 1.04), k = clamp(p[2] * 1.12, 0, 1);
        if (k < .1) continue;
        const rim = ellipse(p[0], p[1], .29 * k, .29);
        q.flat(rim, [220, 232, 255], .12);
        q.line(rim, [92, 78, 74], .05);
        const bridge = new Path2D(), m = head.at(0, -.1, 1.08);
        bridge.moveTo(p[0] - s * .26 * k * Math.sign(front || 1), p[1] - .04); bridge.lineTo(m[0], m[1]);
        q.line(bridge, [92, 78, 74], .045);
      }
    }
    function bangs(r) {
      const row = BANGS[look.bangs];
      if (!row || abs(head.mid) > PI / 2 + 1.3) return;
      const pts = row.map(([a, e]) => head.edge(a, e, r));
      const p = new Path2D(), top = [];
      for (const [a, e] of [[1.35, .5], [1.1, .95], [.5, 1.25], [0, 1.35], [-.5, 1.25], [-1.1, .95], [-1.35, .5]]) top.push(head.edge(a, e, r));
      pts.forEach((v, i) => {
        if (!i) return p.moveTo(v[0], v[1]);
        const u = pts[i - 1], mx = (u[0] + v[0]) / 2, my = (u[1] + v[1]) / 2;
        p.quadraticCurveTo(mx + (v[1] - u[1]) * .12, my - (v[0] - u[0]) * .12, v[0], v[1]);
      });
      const last = top[top.length - 1];
      top.forEach((v, i) => { const n = top[i + 1] || last; p.quadraticCurveTo(v[0], v[1], (v[0] + n[0]) / 2, (v[1] + n[1]) / 2); });
      p.closePath();
      q.flat(p, look.hair);
    }
    function shine() {
      if (q.lit < .2 || look.cap) return;
      const p = new Path2D();
      p.ellipse(0, -.16, .86, .66, 0, PI * 1.2, PI * 1.8);
      q.g.lineCap = "round";
      q.g.lineWidth = .1;
      q.g.strokeStyle = css(mix(q.tone(look.hair), [255, 255, 255], .5), .3 * q.lit);
      q.g.stroke(p);
    }
  }

  // ---------------------------------------------------------------- 身体
  /** 一条胳膊：肩、手的位置定了，肘往外垂。手很远时胳膊会像橡皮一样拉长。 */
  function limb(q, from, to, bend, color, skin, paw) {
    const dx = to[0] - from[0], dy = to[1] - from[1], len = hypot(dx, dy) || .001;
    const slack = max(0, 1.3 - len) * .62 + .06;
    const mx = (from[0] + to[0]) / 2 + bend * slack * abs(dy / len) + bend * .06, my = (from[1] + to[1]) / 2 + slack * abs(dx / len) * .9;
    const p = new Path2D();
    p.moveTo(from[0], from[1]);
    if (to[1] < -1.5 && abs(to[0]) < 1.1) p.quadraticCurveTo(bend * 2.35, -1.1, to[0], to[1]);      // 举过头顶：从脑袋外面绕上去，不横穿脸
    else if (len > 2.1) {                                       // 橡皮胳膊：先往上甩，再落到人家头上
      const lift = min(1.5, len * .28);
      p.bezierCurveTo(from[0] + dx * .2, min(from[1], to[1]) - lift, from[0] + dx * .8, min(from[1], to[1]) - lift, to[0], to[1]);
    } else p.quadraticCurveTo(mx, my, to[0], to[1]);
    q.stroke(p, color, .36);
    q.fill(ellipse(to[0], to[1], paw ? .22 : .19, paw ? .2 : .19), skin);
  }

  function body(q, look, now, head) {
    const w = .78 + .22 * abs(cos(now.gb));
    const p = blob([[0, -.2], [.42 * w, -.16], [.86 * w, .08], [1.05 * w, .5], [1.12 * w, 1.2], [1.12 * w, 2.5], [0, 2.6], [-1.12 * w, 2.5], [-1.12 * w, 1.2], [-1.05 * w, .5], [-.86 * w, .08], [-.42 * w, -.16]]);
    q.fill(p, look.cloth);
    q.flat(ellipse(head.x * .6, -.02, .84 * w, .24), mix(look.cloth, [20, 14, 26], .55), .5);      // 头在肩上的影子
    const away = cos(PI - now.gb) < 0;
    if (look.hood || look.animal) return;
    const collar = new Path2D();
    collar.ellipse(0, -.1, .46 * w, .2, 0, away ? .1 * PI : 0, away ? .9 * PI : PI);
    q.line(collar, look.trim, .09, .85);
  }

  /**
   * 画一个人。x、y 是两肩正中，r 是头的半径（像素）。
   * mood 给出表情和手里的东西；light 是银幕光；返回头顶、手的画面坐标，别的东西好挂上去。
   */
  function draw(g, look, bodyState, mood, x, y, r, light) {
    const now = bodyState.now, flop = bodyState.flop;
    const lx = clamp(light.dx || 0, -1, 1) * .045, ly = .075;
    g.save();
    g.translate(x + now.x * r, y - now.y * r);
    g.scale(r, r);
    g.rotate(now.lean * .5);
    g.scale(1 + now.squash * .5, 1 - now.squash);
    const q = pen(g, { rim: light.rim, amb: light.amb, power: light.power, x: lx, y: ly }, clamp(now.lit, 0, 1));
    const psi = PI - now.gb, cs = cos(psi), sn = sin(psi);
    const place = (s, f, u) => [s * cs + f * sn, -u, f * cs - s * sn];
    const head = { x: now.lean * .55 + sin(now.gb + now.gh) * .07, y: -.98 + now.pitch * .16 };
    const arms = [["l", 1, now.ls, now.lf, now.lu], ["r", -1, now.rs, now.rf, now.ru]].map(([id, side, s, f, u]) => {
      const shoulder = place(side * .8, 0, -.24), hand = mood.reach && mood.reach.hand === id
        ? [(mood.reach.x - x) / r - now.x, (mood.reach.y - y) / r + now.y, 1] : place(s, f, u);
      return { id, shoulder, hand, near: hand[2], bend: Math.sign(shoulder[0] || side) };
    });
    const drawArm = a => {
      limb(q, a.shoulder, a.hand, a.bend, look.sleeve, look.skin, look.animal);
      const thing = mood.hold && mood.hold[a.id];
      if (thing) thing(q, a.hand, now.prop);
    };
    if (look.animal) {                                     // 尾巴在身后
      const t = new Path2D(), w = flop.x * .5 + (mood.wag || 0), s = cs < 0 ? 1 : -1;
      t.moveTo(s * .7, 1.3); t.bezierCurveTo(s * 1.7, 1.4, s * (1.75 + w * .4), .5, s * (1.42 + w), .12);
      q.stroke(t, look.fur, .3);
    }
    const reaching = a => mood.reach && mood.reach.hand === a.id;
    // 银幕那一侧的胳膊先画，被身体和头挡住；靠镜头的最后画
    arms.filter(a => a.near <= 0 && !reaching(a)).forEach(drawArm);
    if (mood.lap && cs < 0) mood.lap(q, now.prop, cs);
    body(q, look, now, head);
    if (look.scarf) {
      q.fill(blob([[-.9, -.28], [0, -.44], [.9, -.28], [1, .02], [.5, .22], [-.5, .22], [-1, .02]]), look.trim);
      const e = new Path2D(), s = cs < 0 ? -1 : 1;
      e.moveTo(s * .42, .02); e.lineTo(s * .82, .02); e.lineTo(s * .86 + flop.x * .2, .8); e.lineTo(s * .44 + flop.x * .2, .84); e.closePath();
      q.fill(e, look.trim);
    }
    g.save();
    g.translate(head.x, head.y);
    g.rotate(now.roll + now.lean * .35);
    // 捂脸时手在头的那一侧：看得见脸就盖在脸上，背对着就被头挡住
    const shape = drawHead(q, look, now, flop, mood);
    g.restore();
    if (mood.lap && cs >= 0) mood.lap(q, now.prop, cs);
    arms.filter(a => a.near > 0 || reaching(a)).forEach(drawArm);
    const m = g.getTransform();
    g.restore();
    const at = (px, py) => { const p = new DOMPoint(px, py).matrixTransform(m); return [p.x, p.y]; };
    return { head: at(head.x, head.y), top: at(head.x, head.y - 1.15), left: at(...arms[0].hand), right: at(...arms[1].hand), front: shape.front };
  }

  // ---------------------------------------------------------------- 手里的东西
  const props = {
    stick: glow => (q, hand, k) => {
      const g = q.g, up = .95 * k;
      if (k < .05) return;
      g.save();
      g.translate(hand[0], hand[1]);
      g.rotate(clamp(hand[0] * .28, -.6, .6));
      const halo = g.createRadialGradient(0, -up * .6, .05, 0, -up * .6, 1.15);
      halo.addColorStop(0, css(glow, .42 * k)); halo.addColorStop(1, css(glow, 0));
      g.globalCompositeOperation = "lighter";
      g.fillStyle = halo;
      g.fillRect(-1.3, -2, 2.6, 2.6);
      g.globalCompositeOperation = "source-over";
      g.lineCap = "round";
      const rod = (w, c) => { g.lineWidth = w; g.strokeStyle = c; g.beginPath(); g.moveTo(0, -.14); g.lineTo(0, -up); g.stroke(); };
      rod(.2, css(glow)); rod(.09, "rgba(255,255,255,.95)");
      g.lineWidth = .15; g.strokeStyle = "#dfe2ec"; g.beginPath(); g.moveTo(0, .14); g.lineTo(0, -.1); g.stroke();
      g.restore();
    },
    remote: () => (q, hand, k) => {
      if (k < .05) return;
      const g = q.g, p = new Path2D();
      g.save();
      g.translate(hand[0], hand[1] - .16);
      g.rotate(.18);
      p.roundRect(-.13 * k, -.42 * k, .26 * k, .6 * k, .08 * k);
      q.fill(p, [60, 64, 78]);
      g.fillStyle = "#ff6a5a"; g.fill(ellipse(0, -.3 * k, .045));
      g.restore();
    },
    bucket: () => (q, k, cs) => {
      if (k < .05) return;
      const g = q.g, x = (cs < 0 ? 1 : -1) * 1.02, y = lerp(1.5, .3, k);
      g.save();
      g.translate(x, y);
      const puff = [[-.3, -.4], [-.1, -.52], [.14, -.5], [.32, -.38], [0, -.36]];
      for (const [a, b] of puff) q.fill(ellipse(a, b, .16), [255, 236, 178]);
      const cup = poly([[-.42, -.34], [.42, -.34], [.32, .62], [-.32, .62]]);
      q.fill(cup, [226, 74, 66]);
      g.save(); g.clip(cup);
      for (const s of [-.24, .08]) q.flat(poly([[s, -.4], [s + .16, -.4], [s + .13, .7], [s + .03, .7]]), [255, 244, 228]);
      g.restore();
      g.restore();
    },
  };

  // ---------------------------------------------------------------- 动作
  // run(t, p, c)：t 是开始后的秒数，改 p 里的目标。c.side 是旁边有人的方向，c.beat 是全场共用的拍子。
  // 返回表情；at 是最能代表这个动作的时刻，动作轮盘上的小图就画那一刻。
  const ACTS = {
    laugh: { name: "大笑", dur: 2.7, at: .72, run(t, p, c) {
      const e = span(t, 0, .16, 2.1, 2.7), b = abs(sin(t * 13));
      p.y += e * b * .2; p.squash += e * (.5 - b) * .1; p.lean += e * (c.side * .12 + .07 * sin(t * 6.5));
      p.gb = c.side * .75 * e; p.gh = c.side * 1.5 * e; p.pitch -= .22 * e; p.roll += e * (-c.side * .16 + .07 * sin(t * 13));
      p.lit = max(p.lit, .72 * e);
      p.ls = lerp(p.ls, .3, e); p.lf = lerp(p.lf, .62, e); p.lu = lerp(p.lu, -.55 + .1 * b, e);
      p.rs = lerp(p.rs, -.95, e); p.ru = lerp(p.ru, -.75 + .5 * abs(sin(t * 6.5)), e);
      return { eyes: "happy", mouth: "laugh", blush: .6 };
    } },
    hide: { name: "不敢看", dur: 3.4, at: 1, run(t, p, c) {
      const e = span(t, 0, .18, 2.8, 3.4), peek = span(t, 1.7, 2, 2.6, 2.9);
      p.y -= .42 * e; p.pitch += .2 * e; p.x += e * .025 * sin(t * 46) * (1 - peek); p.squash += .05 * e;
      p.gb = c.side * .25 * e; p.gh = c.side * lerp(1.1, .3, peek) * e; p.lit = max(p.lit, .6 * e);
      p.ls = lerp(p.ls, .36, e); p.lf = lerp(p.lf, .92, e); p.lu = lerp(p.lu, .92, e);
      p.rs = lerp(p.rs, -.36 - .3 * peek, e); p.rf = lerp(p.rf, .92, e); p.ru = lerp(p.ru, .92 - .42 * peek, e);
      return { eyes: "tight", mouth: "wavy" };
    } },
    clap: { name: "鼓掌", dur: 2.6, at: .86, run(t, p, c) {
      const e = span(t, 0, .2, 2.1, 2.6), o = .5 + .5 * cos(t * 22);
      p.y += e * (.12 + .07 * (1 - o)); p.lit = max(p.lit, .72 * e); p.roll += c.side * .05 * sin(t * 11) * e;
      p.gb = c.side * 1.85 * e; p.gh = c.side * .5 * e; p.pitch -= .1 * e;         // 转过半个身子来拍，不然手全被后脑勺挡住
      p.ls = lerp(p.ls, .1 + .4 * o, e); p.lf = lerp(p.lf, 1.02, e); p.lu = lerp(p.lu, .1 + .36 * o, e);
      p.rs = lerp(p.rs, -.1 - .4 * o, e); p.rf = lerp(p.rf, 1.02, e); p.ru = lerp(p.ru, -.04 - .16 * o, e);
      return { eyes: "happy", mouth: "laugh", blush: .3 };
    } },
    cheer: { name: "打 call", dur: 5, at: .9, prop: "stick", run(t, p, c) {
      const e = span(t, 0, .25, 4.4, 5), w = sin(c.beat * PI * 2);
      p.prop = e; p.y += e * (.14 + .09 * abs(w)); p.lean += .16 * w * e; p.roll += .1 * w * e; p.lit = max(p.lit, .55 * e);
      p.rs = lerp(p.rs, -.82 - .5 * w, e); p.rf = lerp(p.rf, .1, e); p.ru = lerp(p.ru, 1.75 - .16 * w * w, e);
      return { eyes: "happy", mouth: "laugh" };
    } },
    shock: { name: "震惊", dur: 2.3, at: .5, run(t, p, c) {
      const e = span(t, 0, .07, 1.7, 2.3), up = t < .55 ? sin(clamp(t / .55, 0, 1) * PI) : 0;
      p.y += .95 * up; p.squash += t < .09 ? .2 : t > .53 && t < .68 ? .16 : -.1 * up; p.lit = max(p.lit, .75 * e);
      p.gb = c.side * .8 * e; p.gh = c.side * 1.6 * e;
      p.ls = lerp(p.ls, .66, e); p.lf = lerp(p.lf, .62, e); p.lu = lerp(p.lu, .62, e);
      p.rs = lerp(p.rs, -.66, e); p.rf = lerp(p.rf, .62, e); p.ru = lerp(p.ru, .62, e);
      return { eyes: "shock", mouth: "o" };
    } },
    cry: { name: "哭了", dur: 3.8, at: 1.2, run(t, p, c) {
      const e = span(t, 0, .4, 3.2, 3.8), h = max(0, sin(t * 7.2)), w = sin(t * 4.2);
      p.y -= .12 * e; p.y += .07 * h * e; p.pitch += .3 * e; p.roll += .1 * e * c.side; p.lit = max(p.lit, .62 * e);
      p.gb = c.side * .85 * e; p.gh = c.side * 1.5 * e;
      p.ls = lerp(p.ls, .34 + .08 * w, e); p.lf = lerp(p.lf, .9, e); p.lu = lerp(p.lu, .7, e);
      p.rs = lerp(p.rs, -.34 + .08 * w, e); p.rf = lerp(p.rf, .9, e); p.ru = lerp(p.ru, w > 0 ? .7 : .4, e);
      return { eyes: "sleep", mouth: "wavy", blush: .8 };
    } },
    popcorn: { name: "爆米花", dur: 3.4, at: .62, prop: "bucket", run(t, p, c) {
      const e = span(t, 0, .25, 2.9, 3.4), n = t * 1.35 % 1, up = ease(n / .4) * (1 - ease((n - .62) / .38));
      p.prop = e; p.lit = max(p.lit, .6 * e);
      if (c.to) {                                          // 往人家头上丢
        const w = span(t, .3, .55, .62, .74);
        p.gb = c.dir * .5 * e; p.gh = c.dir * .9 * e; p.lean += c.dir * .14 * (ease((t - .62) / .12) * (1 - ease((t - 1) / .4)));
        p.rs = lerp(p.rs, -.9, e); p.rf = lerp(p.rf, .1 + .6 * (1 - w), e); p.ru = lerp(p.ru, lerp(-.2, 1.7, w), e);
        return { eyes: "happy", mouth: "smile" };
      }
      p.rs = lerp(p.rs, lerp(-.95, -.12, up), e); p.rf = lerp(p.rf, lerp(.2, .95, up), e); p.ru = lerp(p.ru, lerp(-.25, .5, up), e);
      p.gb = c.side * .35 * e; p.gh = c.side * .95 * e; p.squash += .03 * e * sin(t * 24) * (n > .5 ? 1 : 0);
      return { eyes: "happy", mouth: n > .3 && n < .55 ? "o" : "smile", blush: .3 };
    } },
    heart: { name: "比心", dur: 2.8, at: .8, run(t, p, c) {
      const e = span(t, 0, .24, 2.3, 2.8), w = sin(t * 5);
      p.y += .12 * e; p.lean += .1 * w * e; p.roll += .1 * w * e; p.lit = max(p.lit, .72 * e);
      p.gb = c.dir * (c.to ? .6 : 2.45) * e; p.gh = c.dir * (c.to ? 1.6 : .3) * e;      // 没有指定人就转过来，手势才看得见
      p.ls = lerp(p.ls, .16, e); p.lf = lerp(p.lf, .05, e); p.lu = lerp(p.lu, 2.12, e);
      p.rs = lerp(p.rs, -.16, e); p.rf = lerp(p.rf, .05, e); p.ru = lerp(p.ru, 2.12, e);
      return { eyes: "happy", mouth: "smile", blush: 1 };
    } },
    // 下面几个不在轮盘上：点人、进场、状态变化时用
    pat: { name: "摸头", dur: 2.3, at: .8, hidden: true, run(t, p, c) {
      const e = span(t, 0, .3, 1.9, 2.3);
      p.gb = c.dir * .6 * e; p.gh = c.dir * .95 * e; p.lean += c.dir * .12 * e; p.y += .16 * e; p.lit = max(p.lit, .62 * e);
      return { eyes: "happy", mouth: "smile", blush: .3 };
    } },
    wave: { name: "挥手", dur: 2.6, at: .7, hidden: true, run(t, p, c) {
      const e = span(t, 0, .25, 2.1, 2.6), w = sin(t * 13);
      p.y += .12 * e; p.gb = c.side * .35 * e; p.gh = c.side * 1.7 * e; p.lit = max(p.lit, .72 * e); p.roll += .06 * w * e;
      p.rs = lerp(p.rs, -1.5 - .26 * w, e); p.rf = lerp(p.rf, .1, e); p.ru = lerp(p.ru, 1.3, e);      // 手在头外边，不挡脸
      return { eyes: "happy", mouth: "laugh" };
    } },
    remote: { name: "遥控器", dur: 1.9, at: .8, hidden: true, prop: "remote", run(t, p) {
      const e = span(t, 0, .2, 1.45, 1.9);
      p.prop = e; p.y += .06 * e; p.lit = max(p.lit, .5 * e);
      p.rs = lerp(p.rs, -.92, e); p.rf = lerp(p.rf, .25, e); p.ru = lerp(p.ru, 1.3 - .1 * abs(sin(t * 9)), e);
      return {};
    } },
    petted: { name: "被摸头", dur: 2.1, at: .8, hidden: true, run(t, p, c) {
      const e = span(t, 0, .25, 1.7, 2.1);
      p.y -= .08 * e; p.squash += .05 * e * (1 + sin(t * 12)); p.roll += .1 * sin(t * 6) * e; p.pitch += .12 * e; p.lit = max(p.lit, .66 * e);
      p.gb = c.dir * .7 * e; p.gh = c.dir * 1.6 * e;
      return { eyes: "happy", mouth: "smile", blush: 1 };
    } },
    bonk: { name: "被砸到", dur: 1.7, at: .3, hidden: true, run(t, p, c) {
      const e = span(t, 0, .06, 1.2, 1.7);
      p.squash += t < .14 ? .16 : 0; p.roll += t < .2 ? -c.dir * .2 : 0; p.lit = max(p.lit, .5 * e);
      const turn = span(t, .3, .55, 1.2, 1.7);
      p.gb = c.dir * .4 * turn; p.gh = c.dir * 1.5 * turn;
      return { eyes: t < .3 ? "tight" : "open", mouth: "wavy" };
    } },
  };
  const WHEEL = ["laugh", "clap", "cheer", "heart", "popcorn", "shock", "hide", "cry"];

  const poses = new Map();
  /** 一张小图：这个人正在做这个动作，转过来看得见表情。near 越大脸越近。 */
  function pose(id, look, px, near = 1) {
    const key = [id, look.kind, look.hue, px, near].join();
    if (poses.has(key)) return poses.get(key);
    if (poses.size > 80) poses.clear();                    // 拖颜色时会画出很多张
    const c = document.createElement("canvas"), act = ACTS[id], colors = paint(look), body = createBody();
    c.width = c.height = px;
    let mood = {};
    body.jump({ ...REST, lit: 1, gb: 2.72, gh: .2 });
    for (let t = 0; t < act.at; t += 1 / 60) {
      const p = { ...REST, lit: 1 };
      mood = { eyes: "open", mouth: "smile", ...(act.run(t, p, { side: 1, dir: 1, beat: .22, to: null }) || {}) };
      p.gb = 2.72; p.gh = .2; p.lean *= .6;
      body.step(p, 1 / 60);
    }
    if (act.prop === "bucket") mood.lap = props.bucket(); else if (act.prop) mood.hold = { r: props[act.prop](colors.glow) };
    const g = c.getContext("2d"), r = px * near * (["clap", "heart", "cheer", "shock"].includes(id) ? .215 : .25);
    g.beginPath(); g.rect(0, 0, px, px * (near > 1 ? 1 : .92)); g.clip();
    draw(g, colors, body, mood, px * .5, px * (id === "shock" ? .95 : near > 1 ? .9 : .78), r, { rim: [255, 255, 255], amb: [1, 1, 1], power: .3, dx: 0 });
    poses.set(key, c);
    return c;
  }

  global.YqkCast = { CAST, KINDS, ACTS, WHEEL, REST, props, lookOf, paint, createBody, draw, css, mix, hsl, clamp, lerp, ease, span, pose };
})(typeof window !== "undefined" ? window : globalThis);
