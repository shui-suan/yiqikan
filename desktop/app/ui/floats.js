/* 画面上的悬浮按钮（两侧的锁、侧栏拉耳）长什么样。
 * 画面是 mpv 自己的窗口，网页盖不上去，挖洞又只有锯齿边。所以在这里画成带透明度的图，
 * 由宿主贴在画面上。尺寸、颜色和 controls.css 里 [data-float] 的样式保持一致。
 */
(function (global) {
  "use strict";
  const PAD = 10;                                            // 四周留给影子
  const SHAPE = { lock: { w: 38, h: 38, icon: 19 }, ear: { w: 16, h: 64, icon: 14 } };
  const done = new Map();                                    // 名字 → 两张图
  const sizes = new Map();
  let ruler;

  function measure(text, font) {
    const key = font + text;
    if (!sizes.has(key)) {
      ruler = ruler || document.createElement("canvas").getContext("2d");
      ruler.font = font;
      sizes.set(key, Math.ceil(ruler.measureText(text).width));
    }
    return sizes.get(key);
  }

  function outline(kind, side, x, y, w, h) {
    const path = new Path2D(), r = kind === "ear" ? 10 : h / 2;
    path.roundRect(x, y, w, h, kind !== "ear" ? r : side === "left" ? [0, r, r, 0] : [r, 0, 0, r]);
    return path;
  }

  function draw(f, hot) {
    const canvas = document.createElement("canvas"), k = f.dpr;
    canvas.width = Math.round(f.width * k);
    canvas.height = Math.round(f.height * k);
    const c = canvas.getContext("2d"), left = f.side === "left";
    c.scale(canvas.width / f.width, canvas.height / f.height);
    const { w, h, icon } = SHAPE[f.kind];
    const flush = f.kind === "ear" ? 0 : PAD;                // 拉耳紧贴窗口边
    const wide = hot ? w + f.text : w;
    const x = left ? flush : f.width - flush - wide;
    // 描边压在像素格上才利落。贴边的一侧多画出去一点，不留竖线。
    const line = 1 / k, out = f.kind === "ear" ? 2 : 0;
    const shape = outline(f.kind, f.side, x + line / 2 - (left ? out : 0), PAD + line / 2, wide - line + out, h - line);
    const rest = new Path2D();
    rest.rect(0, 0, f.width, f.height);
    rest.addPath(shape);
    c.save();
    c.clip(rest, "evenodd");                                 // 影子只落在按钮外面，玻璃本身保持通透
    c.shadowColor = "rgba(0, 0, 0, 0.42)";
    c.shadowBlur = 8 * k;
    c.shadowOffsetY = 1.5 * k;
    c.fill(shape);
    c.restore();
    c.fillStyle = hot ? "rgba(33, 35, 42, 0.92)" : "rgba(24, 25, 31, 0.6)";
    c.fill(shape);
    c.strokeStyle = f.on ? "rgba(255, 172, 112, 0.6)" : hot ? "rgba(255, 255, 255, 0.36)" : "rgba(255, 255, 255, 0.22)";
    c.lineWidth = line;
    c.stroke(shape);
    c.save();
    c.translate(left ? x + (w - icon) / 2 : x + wide - (w + icon) / 2, PAD + (h - icon) / 2);
    c.scale(icon / 24, icon / 24);
    c.strokeStyle = f.on ? "#ffac70" : hot ? "#fff" : "rgba(255, 255, 255, 0.92)";
    c.lineWidth = f.kind === "ear" ? 2.6 : 1.8;
    c.lineCap = c.lineJoin = "round";
    c.stroke(new Path2D(global.YqkIcons.path(f.icon)));
    c.restore();
    if (hot) {
      c.font = f.font;
      c.fillStyle = "#fff";
      c.textBaseline = "middle";
      c.textAlign = left ? "left" : "right";
      c.fillText(f.label, left ? x + w : x + wide - w, PAD + h / 2 + 0.5);
    }
    return canvas.toDataURL("image/png");
  }

  /** 按钮现在该贴在哪、用哪张图。el 上的 data-float 是形状，data-icon、data-label、data-side 是内容。 */
  function face(el, dpr) {
    const kind = el.dataset.float, shape = SHAPE[kind];
    if (!shape || !global.YqkIcons) return null;
    const side = el.dataset.side === "left" ? "left" : "right", label = el.dataset.label || "";
    const font = "500 12.5px " + getComputedStyle(el).fontFamily;
    const text = measure(label, font) + (kind === "ear" ? 10 : 15);
    const width = shape.w + text + (kind === "ear" ? PAD : PAD * 2), height = shape.h + PAD * 2;
    const on = el.getAttribute("aria-pressed") === "true", icon = el.dataset.icon;
    const name = [kind, side, icon, on, label, dpr].join("|");
    if (!done.has(name)) {
      const f = { kind, side, icon, on, label, font, text, width, height, dpr };
      done.set(name, [draw(f, false), draw(f, true)]);
    }
    const box = el.getBoundingClientRect(), flush = kind === "ear" ? 0 : PAD;
    return { id: el.id, face: name, title: el.getAttribute("aria-label") || label, width, height,
      x: side === "left" ? box.left - flush : box.right + flush - width, y: box.top + box.height / 2 - height / 2 };
  }

  global.YqkFloats = { face, images: name => done.get(name) };
})(window);
