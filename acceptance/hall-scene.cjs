// node --test acceptance/hall-scene.cjs  （后台 Edge，使用预览端，不启动播放器）
// 放映厅的布景：幕布、木框、座椅、台灯和盆栽。重点是不挡银幕，合上时不露缝，各种窗口大小都对得齐。
const assert = require("node:assert/strict");
const { describe, test, before, after } = require("node:test");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require(require.resolve("playwright-core", {
  paths: [__dirname, path.join(process.env.TEMP || ".", "yiqikan-ui-gpt-playwright")],
}));
const preview = pathToFileURL(path.resolve(__dirname, "../desktop/app/ui/preview.html")).href + "#hall";
let browser;
before(async () => {
  browser = await chromium.launch({ channel: "msedge", headless: true,
    args: ["--disable-background-networking", "--disable-extensions", "--no-first-run"] });
});
after(async () => { await browser?.close(); });

async function open(t, { size = [1600, 900], dpr = 1, reduced = false, people = 4 } = {}) {
  const context = await browser.newContext({ viewport: { width: size[0], height: size[1] }, deviceScaleFactor: dpr,
    locale: "zh-CN", reducedMotion: reduced ? "reduce" : "no-preference" });
  const p = await context.newPage(), errors = [];
  p.setDefaultTimeout(8000);
  t.after(async () => { await context.close(); assert.deepEqual(errors, []); });
  p.on("pageerror", e => errors.push(e.message));
  await p.route(/^https?:/, route => { errors.push("不应访问网络"); return route.abort(); });
  await p.goto(preview);
  await p.waitForFunction(() => window.YqkPreview?.app.hall?.view === "room");
  await p.addStyleTag({ content: ".preview-ribbon { display:none }" });
  await p.evaluate(people => { window.stage = YqkPreview.app.hall.stage; YqkPreview.mock.setCoop({ people, host: true }); }, people);
  await p.waitForFunction(n => stage.actors.size >= n && [...stage.actors.values()].every(m => m.spot && !m.walk && !m.act), people, { timeout: 15000 });
  return p;
}
/** 灯光和幕布定在某一刻，等画好。 */
const hold = (p, house, open) => p.evaluate(([house, open]) => new Promise(done => {
  clearInterval(window.keep);
  const set = () => { stage.state.house = stage.smooth.house = house; stage.state.open = stage.smooth.open = open; stage.tell({ t: "light", rgb: Array.from({ length: 180 }, (_, i) => 30 + i % 7 * 20 + Math.random()) }); };
  set(); window.keep = setInterval(set, 30); setTimeout(done, 450);
}), [house, open]);

describe("放映厅的布景", { concurrency: 4 }, () => {
  test("布景的格子细一档，总是整数，不比画格大", async t => {
    const p = await open(t, { people: 2 });
    const rows = await p.evaluate(() => Array.from({ length: 16 }, (_, i) => [i + 1, YqkPixel.grain(i + 1)]));
    for (const [P, q] of rows) {
      assert(Number.isInteger(q) && q >= 1 && q <= P, `P ${P} → ${q}`);
      if (P > 2) assert(q < P && Math.abs(q - P * 45 / 63) <= .5, `P ${P} → ${q}`);
    }
  });

  for (const [size, dpr] of [[[1100, 640], 1], [[1600, 900], 1], [[1920, 1080], 1], [[2400, 860], 1], [[1280, 720], 1.5], [[1366, 768], 1.25]])
    test(`收好的幕布一点不挡银幕，合上就盖满：${size.join("×")} @${dpr}`, async t => {
      const p = await open(t, { size, dpr });
      const look = () => p.evaluate(() => {
        const c = stage.box.querySelector(".hall-back"), k = devicePixelRatio, q = stage.state.pic, at = stage.box.getBoundingClientRect(), holes = stage.state.holes.map(h => [h.x * k, h.y * k, (h.x + h.w) * k, (h.y + h.h) * k]);
        // 鼠标动一动就出来的按钮牌会在布景上开个洞，小窗口里它挂在顶上，不算幕布漏的
        for (const e of document.querySelectorAll(".yqk-play-group,.yqk-seek-stack,[data-float]")) { const r = e.getBoundingClientRect(); if (r.width) holes.push([(r.left - at.left) * k - 2, (r.top - at.top) * k - 2, (r.right - at.left) * k + 2, (r.bottom - at.top) * k + 2]); }
        const x = Math.round(q.x * k), y = Math.round(q.y * k), w = Math.round(q.w * k), h = Math.round(q.h * k), d = c.getContext("2d").getImageData(x, y, w, h).data;
        let see = 0, all = 0; for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) { if (holes.some(b => x + i >= b[0] - 1 && x + i <= b[2] && y + j >= b[1] - 1 && y + j <= b[3])) continue; all++; if (d[(j * w + i) * 4 + 3] < 255) see += d[(j * w + i) * 4 + 3] ? .001 : 1; }
        return { all, see, wide: w };
      });
      await hold(p, 0, 1);
      const on = await look();
      assert(on.all > on.wide * 100, "银幕太小");
      assert.equal(on.see, on.all, "幕布收好以后还有东西压在银幕上");
      await hold(p, .8, 0);
      const off = await look();
      assert.equal(off.see, 0, "幕布合上以后还露着 " + off.see + " 个点");
      await p.evaluate(() => clearInterval(window.keep));
    });

  test("窗口再怪也搭得起来，合上的幕布总能盖住银幕，左右一样宽", async t => {
    const p = await open(t, { people: 2 });
    const out = await p.evaluate(() => {
      const X = YqkPixel, glow = new Float32Array(180).fill(90), bad = [], s = X.backdrop(); let n = 0;
      for (const P of [1, 2, 3, 4, 5, 7]) for (const [w, h] of [[60, 40], [140, 260], [300, 120], [420, 260]]) for (const [fx, fy, fw] of [[.5, .5, .8], [.5, 0, 1], [.1, .2, .6], [.5, .06, .55]]) {
        const Q = X.grain(P), z = P / Q, W = Math.ceil(w * z), H = Math.ceil(h * z), pw = w * fw, ph = Math.min(pw * 9 / 16, h * .8), pic = { x: (w - pw) * fx * z, y: (h - ph) * fy * z, w: pw * z, h: ph * z }, name = [P, w, h, fx, fy, fw].join();
        s.layout(W, H, pic, 40 * z, z);
        for (const open of [0, .3, .55, .97, 1]) for (const moving of [false, true]) {
          const wall = s.drawWall(glow, 12, 5, open, 1), drape = s.drawDrape(open, .4, 1.3, moving), d = drape.getContext("2d").getImageData(0, 0, W, H).data, on = (x, y) => d[(y * W + x) * 4 + 3];
          n++; if (wall.width !== W || drape.height !== H) bad.push(name + " 大小不对");
          if (!open && !moving) { let gap = 0; for (let y = Math.ceil(pic.y); y < Math.floor(pic.y + pic.h); y++) for (let x = Math.ceil(pic.x); x < Math.floor(pic.x + pic.w); x++) if (on(x, y) < 255) gap++; if (gap) bad.push(name + " 合上露缝 " + gap); }
          if (open === 1 && fx === .5) { let over = 0, lop = 0; for (let y = Math.ceil(pic.y); y < Math.floor(pic.y + pic.h); y++) { let l = 0, r = 0; for (let x = 0; x < W; x++) if (on(x, y) === 255) x < W / 2 ? l++ : r++; if (Math.abs(l - r) > 2) lop++; for (let x = Math.ceil(pic.x) + 1; x < Math.floor(pic.x + pic.w) - 1; x++) if (on(x, y)) { if (pic.x > 11 * z) over++; } } if (over) bad.push(name + " 压住银幕 " + over); if (lop) bad.push(name + " 左右不一样宽 " + lop); }
        }
      }
      return { n, bad };
    });
    assert(out.n > 900);
    assert.deepEqual(out.bad.slice(0, 6), []);
  });

  test("座椅装得进座位，名牌在椅背里面，人挤的时候也一样", async t => {
    const p = await open(t, { people: 2 });
    const bad = await p.evaluate(() => {
      const X = YqkPixel, bad = [];
      for (let P = 1; P <= 8; P++) for (let slots = 26; slots <= 46; slots++) for (const me of [false, true]) {
        const Q = X.grain(P), s = X.seat(Math.floor(slots * P / Q), me, P / Q), q = s.plate, left = slots * P - s.w * Q;
        if (left < 0 || left >= Q || s.h * Q < X.SEAT * P) bad.push([P, slots, "大小", left]);
        if (q.x < 1 || q.y < 1 || q.x + q.w > s.w - 1 || q.y + q.h > s.h || q.w * Q < (slots - 10) * P * .94 && q.w * Q < 34 * P) bad.push([P, slots, "名牌", q.x, q.w, s.w]);
        const c = YqkPixel.canvas(s.w, s.h), g = c.getContext("2d"), m = g.createImageData(s.w, s.h); new Uint32Array(m.data.buffer).set(s.d);
        for (const x of [q.x + 1, q.x + q.w - 2]) if (!(m.data[(Math.round(q.y + q.h / 2) * s.w + x) * 4 + 3] === 255)) bad.push([P, slots, "名牌是空的"]);
      }
      return bad;
    });
    assert.deepEqual(bad.slice(0, 6), []);
  });

  test("台灯和盆栽只在放得下的时候摆，灯开着是暖的", async t => {
    const p = await open(t, { people: 2 });
    const out = await p.evaluate(() => {
      const X = YqkPixel, glow = new Float32Array(180).fill(20), s = X.backdrop(), z = 4 / 3, W = 640, H = 347, pic = { x: 60, y: 16, w: 520, h: 262 };
      const count = (span, house, cozy, test) => { s.layout(W, H, pic, span * z, z); const d = s.drawWall(glow, 12, 5, house, cozy).getContext("2d").getImageData(0, 300, W, H - 300).data; let n = 0; for (let i = 0; i < d.length; i += 4) if (test(d[i], d[i + 1], d[i + 2])) n++; return n; };
      const lamp = (r, g, b) => r > 215 && g > 165 && b < 200 && r > b + 45, leaf = (r, g, b) => g > r + 14 && g > b + 8;
      return { 有灯: count(190, 1, 1, lamp), 没灯: count(430, 1, 1, lamp), 有叶: count(190, 1, 1, leaf), 没叶: count(430, 1, 1, leaf), 暗场暖光: count(190, 0, 1, (r, g, b) => r > 130 && r > b * 1.7), 暗场冷光: count(190, 0, 0, (r, g, b) => r > 130 && r > b * 1.7) };
    });
    assert(out.有灯 > 120 && out.没灯 < 12, JSON.stringify(out));
    assert(out.有叶 > 120 && out.没叶 === 0, JSON.stringify(out));
    assert(out.暗场暖光 > out.暗场冷光 + 60, JSON.stringify(out));
  });

  test("戴兜帽的自带形象在 2K、4K 窗口里不缩一号", async t => {
    const p = await open(t, { size: [2560, 1440], people: 3 });
    const all = await p.evaluate(() => [...stage.actors.values()].map(m => ({ name: m.name, 高: stage.state.h - m.spot.top[1] })));
    const high = all.map(m => m.高);
    assert(Math.max(...high) / Math.min(...high) < 1.12, JSON.stringify(all));
  });

  test("减少动态时幕布直接开合，墙照样跟着银幕变", async t => {
    const p = await open(t, { reduced: true, people: 2 });
    const same = await p.evaluate(async () => {
      const wait = ms => new Promise(r => setTimeout(r, ms)), c = stage.box.querySelector(".hall-back"), g = c.getContext("2d"), take = () => g.getImageData(0, 0, 60, c.height).data.slice(), diff = (a, b) => a.reduce((n, v, i) => n + (Math.abs(v - b[i]) > 3), 0);
      stage.tell({ t: "light", rgb: Array(180).fill(30) }); await wait(1000); const dark = take();
      stage.tell({ t: "light", rgb: Array(180).fill(230) }); await wait(2600); const bright = take(); await wait(300); return { 变亮: diff(dark, bright), 静止: diff(bright, take()) };
    });
    assert(same.变亮 > 500 && same.静止 === 0, JSON.stringify(same));
  });
});
