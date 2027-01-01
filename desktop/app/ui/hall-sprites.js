/* Pixel seats share one atlas per costume. Only a full pose is drawn.
 * No external image URLs. The bridge verifies any custom PNG before use. */
(function (global) {
  "use strict";
  const { YqkDoll: Doll, YqkCast: Cast } = global;
  const poses = Cast.WHEEL;
  const builtins = new Map();
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const valid = art => typeof art === "string" && /^[0-9a-f]{32}$/.test(art);
  function fromCanvas(img, rows, pixels) {
    const w = img.width / 3, h = img.height / rows;
    const present = [], tops = Array(rows).fill(h);        // tops：每个动作三格里，最高的点在第几行
    for (let i = 0; i < rows * 3; ++i) {
      let found = false;
      for (let y = 0; !found && y < h; ++y) {
        const start = (Math.floor(i / 3) * h + y) * img.width + (i % 3) * w;
        for (let x = 0; x < w; x++) if (pixels[start + x] >>> 24) { found = true; break; }
        if (found) tops[Math.floor(i / 3)] = Math.min(tops[Math.floor(i / 3)], y);
      }
      present.push(found);
    }
    return { img, w, h, rows, present, tops, pixels, extra: rows > 12 };
  }
  /** more：多画眯眼、眨眼、打盹三格，只给自带的形象在本机演。 */
  function compose(recipe, more) {
    const value = Doll.build(recipe, more), img = document.createElement("canvas");
    img.width = value.w; img.height = value.h;
    img.getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(value.d.buffer), value.w, value.h), 0, 0);
    return fromCanvas(img, value.rows, value.d);
  }
  function portrait(canvas,look) {
    const id = look.kind + "/" + Math.round(look.hue);
    if (canvas.dataset.portrait === id) return;
    const data = Doll.portrait(Doll.preset(look.kind,look.hue));
    canvas.width = Doll.W; canvas.height = Doll.H;
    canvas.getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(data.buffer), Doll.W, Doll.H), 0, 0);
    canvas.dataset.portrait = id;
  }
  function preset(look) {
    const kind = look && Object.hasOwn(Doll.PRESETS, look.kind) ? look.kind : "cat";
    const hue = Number.isFinite(look?.hue) ? clamp(Math.round(look.hue), 0, 360) : 25;
    const key = kind + hue;
    if (!builtins.has(key)) {
      if (builtins.size >= 20) builtins.delete(builtins.keys().next().value);
      builtins.set(key, compose(Doll.preset(kind, hue), true));
    }
    return builtins.get(key);
  }
  async function decode(png) {
    if (typeof png !== "string" || png.length > 54616 || !png.startsWith("iVBORw0KGgo")) throw new Error("形象数据格式不对");
    const image = new Image();
    image.src = "data:image/png;base64," + png;
    await image.decode();
    const rows = image.height * 2 < 5 * image.width ? 4 : 12;
    if (image.width % 3 || image.height % rows || image.width < 72 || image.width > 288 ||
        image.height < 24 * rows || image.height > 128 * rows) throw new Error("请检查形象尺寸");
    const img = document.createElement("canvas");
    img.width = image.width; img.height = image.height;
    const g = img.getContext("2d", {willReadFrequently:true});
    g.drawImage(image, 0, 0);
    return fromCanvas(img, rows, new Uint32Array(g.getImageData(0, 0, img.width, img.height).data.buffer));
  }
  function cell(s, row, col = 1) {
    const i = row * 3 + col;
    if (s.present[i]) return i;
    if (s.present[row * 3 + 1]) return row * 3 + 1;
    if (s.present[1]) return 1;
    return Math.max(0, s.present.indexOf(true));
  }

  // ---------------------------------------------------------------- 画多大
  const figures = new WeakMap(), blown = new WeakMap();
  /** 站着的时候占多大。正面、背面一起量，耳朵和尾巴都算，foot 是脚底下空着几行。 */
  function figure(s) {
    let f = figures.get(s);
    if (f) return f;
    let l = s.w, r = 0, t = s.h, b = 0;
    for (const i of [1, 10]) if (s.present[i]) {
      const from = (Math.floor(i / 3) * s.h * 3 + i % 3) * s.w;
      for (let y = 0; y < s.h; y++) for (let x = 0; x < s.w; x++) if (s.pixels[from + y * s.w * 3 + x] >>> 24) { l = Math.min(l, x); r = Math.max(r, x); t = Math.min(t, y); b = Math.max(b, y); }
    }
    f = { w: Math.max(8, r - l + 1), h: Math.max(12, b - t + 1), foot: s.h - 1 - b };
    figures.set(s, f);
    return f;
  }
  /** 自带的和照着它画的都是 48 格一档，到处按整数倍放。站起来有 57 格以上的是更细的一档，按下面的规矩放。 */
  const fine = s => figure(s).h >= 57;
  /** 想放 r 倍，实际放几倍：差不到 slack 就取整数倍，点最清楚；差多了照准的来，免得同一排人忽高忽矮。 */
  const snap = (r, slack = .1) => { const n = Math.max(1, Math.round(r)); return Math.abs(n / r - 1) <= slack ? n : r; };
  /** 放 z 倍时从哪张图上取这一格。不是整数倍就先按整数倍放大一份存着，再从它缩下来，每个点才一样大。 */
  function source(s, index, z) {
    const whole = Math.abs(z - Math.round(z)) < .01;
    if (whole || z < 1) return { img: s.img, x: index % 3 * s.w, y: Math.floor(index / 3) * s.h, w: s.w, h: s.h, soft: !whole };
    const n = Math.ceil(z), key = n * 64 + index;
    if (!blown.has(s)) blown.set(s, new Map());
    const kept = blown.get(s);
    if (!kept.has(key)) {
      const c = document.createElement("canvas"), g = c.getContext("2d");
      c.width = s.w * n; c.height = s.h * n;
      g.imageSmoothingEnabled = false;
      g.drawImage(s.img, index % 3 * s.w, Math.floor(index / 3) * s.h, s.w, s.h, 0, 0, c.width, c.height);
      kept.set(key, c);
    }
    const img = kept.get(key);
    return { img, x: 0, y: 0, w: img.width, h: img.height, soft: true };
  }
  /** 画一格，(x, y) 是左上角，一格占 k。 */
  function stamp(g, s, index, x, y, k) {
    const t = g.getTransform(), p = source(s, index, k * Math.hypot(t.a, t.b));
    g.imageSmoothingEnabled = p.soft;
    g.drawImage(p.img, p.x, p.y, p.w, p.h, x, y, s.w * k, s.h * k);
  }

  /** 画到 side 见方的地方：只按整数倍放大，放不下就取上半身。g 可以带缩放。
   *  耳朵、帽尖顶得高的，取图往上让几行，别把头顶切平。返回让了几行。 */
  function paint(g, sprite, index, cx, cy, side) {
    const { img, w, h } = sprite, k = g.getTransform().a || 1, room = side * k;
    if (fine(sprite)) return bust(g, sprite, index, cx, cy, side, k);
    const cw = Math.min(w, Math.max(16, Math.round(w * .78))), ch = Math.min(h, Math.round(h * .78)), n = Math.max(1, Math.floor(room / Math.max(cw, ch) + .08));
    const dx = cw * n / k, dy = ch * n / k, at = v => Math.round(v * k) / k;
    const row = Math.floor(index / 3), skip = Math.round((h - ch) * .3), top = Math.min(skip, sprite.tops[row]);
    g.imageSmoothingEnabled = false;
    g.drawImage(img, index % 3 * w + Math.floor((w - cw) / 2), row * h + top, cw, ch, at(cx - dx / 2), at(cy - dy / 2), dx, dy);
    return skip - top;
  }
  /** 更细的形象做小图：从头顶取到腰，差不多占全身的四分之三，正好装满。 */
  function bust(g, s, index, cx, cy, side, k) {
    const room = side * k, f = figure(s), z = snap(room / (f.h * .74), .17), n = Math.min(Math.round(f.h * .78), Math.round(room / z)), p = source(s, index, z), q = p.w / s.w;
    const top = Math.max(0, s.tops[Math.floor(index / 3)] - 1), left = Math.floor((s.w - n) / 2), x0 = Math.max(0, left), x1 = Math.min(s.w, left + n), high = Math.min(n, s.h - top), at = v => Math.round(v * k) / k;
    g.imageSmoothingEnabled = p.soft;
    g.drawImage(p.img, p.x + x0 * q, p.y + top * q, (x1 - x0) * q, high * q, at(cx - n * z / k / 2) + (x0 - left) * z / k, at(cy - n * z / k / 2), (x1 - x0) * z / k, high * z / k);
    return 0;
  }
  function preview(canvas, sprite, row = 0, col = 1) {
    const n = canvas.width = canvas.height = Math.max(sprite.w, sprite.h), i = cell(sprite, row, col);
    canvas.getContext("2d").drawImage(sprite.img, i % 3 * sprite.w, Math.floor(i / 3) * sprite.h, sprite.w, sprite.h, (n - sprite.w) >> 1, n - sprite.h, sprite.w, sprite.h);
  }
  /** 按屏幕像素的整数倍显示，点才一样大。room 是最多能占的页面像素。 */
  function crisp(canvas, room) {
    const k = global.devicePixelRatio || 1, n = Math.max(1, Math.floor(room * k / Math.max(canvas.width, canvas.height) + .04));
    canvas.style.width = canvas.width * n / k + "px"; canvas.style.height = canvas.height * n / k + "px";
  }
  function stage(wake) {
    const sprites = new Map(), seats = new WeakMap();
    function sheetFor(m) {
      const remote = sprites.get(m.art)?.ready;
      if (remote) return remote;
      // Keep an active preset alive even in rooms larger than the small LRU.
      let sheet = seats.get(m.look);
      if (!sheet) { sheet = preset(m.look); seats.set(m.look,sheet); }
      return sheet;
    }
    let allowed = new Set(), active = true;
    function reset(keys) {
      allowed = new Set(keys.filter(valid));
      for (const key of sprites.keys()) if (!allowed.has(key)) sprites.delete(key);
    }
    function receive({ art, png }) {
      if (!allowed.has(art) || sprites.has(art)) return;
      const handle = {};
      sprites.set(art, handle);
      decode(png).then(sprite => {
        if (handle !== sprites.get(art)) return;
        handle.ready = sprite;
        wake(.25);
      }).catch(() => { if (handle === sprites.get(art)) sprites.delete(art); });
    }
    return { reset, receive, sheetFor, get active(){return active;}, set active(v){active=!!v;} };
  }
  // Return false when a four-way sheet has no matching action. The wheel
  // then uses the original action icon, never eight identical thumbnails.
  // step picks one of the three frames, for icons that move.
  function reaction(g,sprite,id,cx,cy,side,step) {
    const row = poses.indexOf(id) + 4;
    if (!sprite || row < 4) return false;
    let cellIndex = [...(step === undefined ? [] : [step]),1,2,0].map(c => row*3+c).find(n=>sprite.present[n]);
    if (cellIndex === undefined) return false;
    g.save();
    if (id === "cheer") {                                  // seen from behind on stage: as an icon show the face and two glow sticks
      const c = global.YqkPixel.sprite("cheer"), k = g.getTransform().a || 1, n = Math.max(1,Math.floor(side*k/37 + .08)) / k, at = v => Math.round(v*k)/k;
      const lift = paint(g,sprite,cell(sprite,0),cx,cy,side);
      g.drawImage(c, at(cx - c.width*n/2), at(cy + (lift + (step === undefined ? 5 : 4 + step))*n), c.width*n, c.height*n);
    } else paint(g,sprite,cellIndex,cx,cy,side);
    g.restore();
    return true;
  }
  global.YqkSprites = { ACTS: poses, preset, preview, portrait, crisp, compose, decode, stage, valid, cell, reaction, figure, fine, snap, source, stamp };
})(window);
