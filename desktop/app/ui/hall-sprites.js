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
    const present = [];
    for (let i = 0; i < rows * 3; ++i) {
      let found = false;
      for (let y = 0; !found && y < h; ++y) {
        const start = (Math.floor(i / 3) * h + y) * img.width + (i % 3) * w;
        for (let x = 0; x < w; x++) if (pixels[start + x] >>> 24) { found = true; break; }
      }
      present.push(found);
    }
    return { img, w, h, rows, present };
  }
  function compose(recipe) {
    const value = Doll.build(recipe), img = document.createElement("canvas");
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
      builtins.set(key, compose(Doll.preset(kind, hue)));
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
  function paint(g, sprite, index, cx, bottom, side) {
    const { img, w, h } = sprite;
    const f = Math.min(side / w, side / h);
    const dx = Math.max(1, Math.round(w * f)), dy = Math.max(1, Math.round(h * f));
    g.imageSmoothingEnabled = false;
    g.drawImage(img, index % 3 * w, Math.floor(index / 3) * h, w, h, Math.round(cx - dx * .5), Math.round(bottom - dy), dx, dy);
  }
  function preview(canvas, sprite, row = 0, col = 1) {
    canvas.width = canvas.height = Math.max(sprite.w, sprite.h);
    paint(canvas.getContext("2d"), sprite, cell(sprite, row, col), canvas.width * .5, canvas.height, canvas.width);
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
    function rowOf(m, body) {
      const id = m.act?.id, step = poses.indexOf(id);
      if (step >= 0) return step + 4;
      if (m.walk) return (m.walk.from < m.x) !== !!m.walk.out ? 2 : 1;
      if (id === "pat" || m.glance?.at && m.glance.t > 0) return (m.act?.dir || (m.glance?.at?.x > m.x ? 1 : -1)) > 0 ? 2 : 1;
      if (id === "wave" || m.talk > 0 || Math.abs(body.gb) > 2.25) return 0;
      const turn = body.gb + body.gh * .82;
      if (Math.abs(turn) > .76) return turn < 0 ? 1 : 2;
      return 3;
    }
    function actor(g, m, x, y, r, pitch, light, calm) {
      const sheet = sheetFor(m), state = m.body.now;
      const row = rowOf(m, state);
      const time = m.walk?.t || m.act?.t || 0;
      const col = calm || (!m.walk && row < 4) ? 1 : [1, 0, 1, 2][Math.floor(time * 7) % 4];
      const index = cell(sheet, row, col), fallback = row >= 4 && index < 12;
      const scale = g.getTransform().a;
      // Stay inside this seat. A turn and a pat can't stretch arms across
      // a neighbour's face. The sofa covers only the bottom edge of the feet.
      const size = Math.max(1, Math.floor(Math.min(2.75 * r, pitch * .93) * scale));
      let cx = x + clamp(state.x + state.lean * .22, -.09, .09) * r;
      let feet = y + (.88 - clamp(state.y, -.20, .85)) * r;
      let alpha = 1;
      if (m.walk) {
        const f = clamp(m.walk.t / m.walk.time, 0, 1);
        const v = m.walk.out ? f : 1-f;
        feet += r * .9 * v; alpha *= 1-v;
      }
      if (m.state === "away") alpha *= 1 - clamp(m.since / .5, 0, 1);
      const height = size * sheet.h / Math.max(sheet.w, sheet.h);
      const width = size * sheet.w / Math.max(sheet.w, sheet.h);
      const mid = Math.round(cx * scale), base = Math.round(feet * scale);
      g.save();
      g.setTransform(1, 0, 0, 1, 0, 0);
      const lit = clamp(state.lit,0,1);
      g.globalAlpha = alpha * (calm || m.act ? 1 : clamp(.70 + .23 * lit + .13 * light.power, .65, 1));
      paint(g, sheet, index, mid, base, size);
      if (fallback || m.act?.id === "remote" || m.act?.id === "wave") {
        const fs = Math.round(clamp(r * .54, 9, 24) * scale);
        const label = fallback ? ["哈","啪","加油","♥","🍿","!","…","呜"][row-4] : m.act.id === "wave" ? "嗨" : "▶";
        g.font = "bold " + fs + "px Microsoft YaHei UI, sans-serif";
        const pad = fs*.45, bw = g.measureText(label).width + pad*2, cy = base-height-fs*.55;
        g.beginPath(); g.roundRect(mid-bw/2,cy-.8*fs,bw,1.6*fs,fs*.52);
        g.fillStyle="#282236ed"; g.fill();
        g.textBaseline="middle";g.textAlign="center";g.fillStyle="#ffdd9e";g.fillText(label,mid,cy);
      }
      g.restore();
      return { head:[mid,base-height*.61], top:[mid,base-height*.96],
        left:[mid-width*.29,base-height*.24], right:[mid+width*.29,base-height*.24] };
    }
    function paw(g,x,y,r,t,dir) {
      const a = Cast.span(t,0,.29,1.72,2.18);
      if (!a) return;
      const b = Math.abs(Math.sin((t-.25) * 7.5));
      g.save();
      g.globalAlpha = a;
      g.translate(x - dir * r * (.18 + (1-a)*.35),y-r*(.14+b*.34));
      g.rotate(-dir * (.22 + .17*b));
      const unit = Math.max(1, r / 24);
      g.scale(unit,unit);
      g.fillStyle = "#332542";
      g.beginPath();g.roundRect(-10,-9,20,17,7);g.fill();
      g.fillStyle = "#fff2d2";
      g.beginPath();g.roundRect(-9,-8,18,15,6);g.fill();
      g.fillStyle = "#ed8888";
      for (let i=0;i<4;i++) g.fillRect(-7+i*4,-6+(i===0||i===3?2:0),3,4);
      g.fillRect(-4,1,8,4);
      g.restore();
    }
    return { actor, paw, reset, receive, sheetFor, get active(){return active;}, set active(v){active=!!v;} };
  }
  // Return false when a four-way sheet has no matching action. The wheel
  // then uses the original action icon, never eight identical thumbnails.
  function reaction(g,sprite,id,cx,cy,side) {
    const row = poses.indexOf(id) + 4;
    if (!sprite || row < 4) return false;
    let cellIndex = [1,2,0].map(c => row*3+c).find(n=>sprite.present[n]);
    if (cellIndex === undefined) return false;
    g.save(); paint(g,sprite,cellIndex,cx,cy+side/2,side); g.restore();
    return true;
  }
  global.YqkSprites = { preset, preview, portrait, compose, decode, stage, valid, cell, reaction };
})(window);
