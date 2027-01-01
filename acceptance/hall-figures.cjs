// node --test acceptance/hall-figures.cjs  （后台 Edge，使用预览端，不启动播放器）
// 更细的形象（站着 57 格以上）和 48 格的老形象同排：高矮、小图、合影、轮盘，还有放映厅的暖光。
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

// 现画一张 12 行的测试形象：大头、细身子、红脚，头顶一撮两格宽的绿呆毛。切掉头顶时绿色就没了。
const makeFigure = `window.makeFigure = (tall, rows = 12) => {
  const w = Math.round(tall * .36) * 2, h = tall + 2, c = document.createElement("canvas"), g = c.getContext("2d");
  c.width = w * 3; c.height = h * rows;
  for (let r = 0; r < rows; r++) for (let n = 0; n < 3; n++) {
    const x = n * w + w / 2, y = r * h + 1, box = (l, t, bw, bh, f) => { g.fillStyle = f; g.fillRect(Math.round(x + l * tall), y + Math.round(t * tall), Math.round(bw * tall), Math.round(bh * tall)); };
    box(-.25, .08, .5, .36, r === 3 || r === 6 ? "#7a4020" : "#b05a2c");
    if (r !== 3 && r !== 6) box(-.14, .2, .28, .2, "#fcc8a0");
    box(-.14, .44, .28, .5, "#4a6ab0");
    box(-.14, .92, .28, .08, "#c02030");
    if (r > 3) box(-.3 + n * .02, .5, .14, .1, "#fcc8a0");
    g.fillStyle = "#00ff40"; g.fillRect(x - 1, y, 2, Math.round(.08 * tall));
  }
  return c.toDataURL().split(",")[1];
};`;

async function open(t, { size = [1600, 900], dpr = 1, reduced = false, people = 4, tall = [] } = {}) {
  const context = await browser.newContext({ viewport: { width: size[0], height: size[1] }, deviceScaleFactor: dpr,
    locale: "zh-CN", reducedMotion: reduced ? "reduce" : "no-preference" });
  const p = await context.newPage(), errors = [];
  p.setDefaultTimeout(8000);
  t.after(async () => { await context.close(); assert.deepEqual(errors, []); });
  p.on("pageerror", e => errors.push(e.message));
  await p.route(/^https?:/, route => { errors.push("不应访问网络"); return route.abort(); });
  await p.addInitScript({ content: makeFigure });
  await p.goto(preview);
  await p.waitForFunction(() => window.YqkPreview?.app.hall?.view === "room");
  await p.addStyleTag({ content: ".preview-ribbon { display:none }" });
  await p.evaluate(([people, tall]) => {
    const { mock, app } = YqkPreview;
    window.stage = app.hall.stage;
    mock.setCoop({ people, host: true });
    mock.setWear(Object.fromEntries(tall.map((h, i) => [["阿屿", "老周", "团子"][i], makeFigure(h)])));
  }, [people, tall]);
  await p.waitForFunction(n => {
    const all = [...stage.actors.values()];
    return all.length >= n && all.every(m => m.spot && !m.walk && !m.act);
  }, people, { timeout: 15000 });
  return p;
}

describe("放映厅里的细形象", { concurrency: 4 }, () => {
  test("细形象站着和自带的差不到一成，老形象的倍数一点没变", async t => {
    const p = await open(t, { people: 2 });
    const rows = await p.evaluate(async () => {
      const S = YqkSprites, hall = YqkPixel.troupe(S), K = YqkKit, out = [];
      const old = [...Object.keys(YqkDoll.PRESETS).map(kind => S.preset({ kind, hue: 25 })), await S.decode(makeFigure(34)), await S.decode(makeFigure(46))];
      for (const s of old) {
        const f = S.figure(s);
        for (let P = 1; P <= 6; P++) out.push({ old: true, P, h: f.h, got: hall.zoom(s, P), want: Math.max(1, Math.min(Math.max(Math.round(42 * P / f.h), f.h <= 48 ? P : 1), Math.max(1, Math.floor(48 * P / f.w)))) });
        for (const d of [1, 1.25, 1.5, 2]) out.push({ old: true, P: d, h: f.h, got: K.fit(s, 90, d) * d, want: Math.round(K.fit(s, 90, d) * d) });
      }
      for (const tall of [57, 63, 72, 80, 88, 110]) {
        const s = await S.decode(makeFigure(tall)), f = S.figure(s);
        for (let P = 1; P <= 6; P++) out.push({ P, h: f.h, ratio: hall.zoom(s, P) * f.h / (45 * P), wide: hall.zoom(s, P) * f.w / P });
        for (const d of [1, 1.25, 1.5, 2]) for (const high of [41, 90]) out.push({ P: d, h: f.h, ratio: K.fit(s, high, d) * f.h / high, wide: 0 });
      }
      return out;
    });
    assert(rows.length > 150);
    for (const r of rows) {
      if (r.old) assert(Math.abs(r.got - r.want) < 1e-6, "老形象：" + JSON.stringify(r));
      else assert(r.ratio > .9 && r.ratio < 1.112 && r.wide < 48.01, "细形象：" + JSON.stringify(r));
    }
  });

  test("放大倍数不是整数时，压扁、拉长也不露接缝", async t => {
    const p = await open(t, { people: 2 });
    const holes = await p.evaluate(async () => {
      const S = YqkSprites, X = YqkPixel, hall = X.troupe(S), sheet = await S.decode(makeFigure(63)), out = [];
      for (const squash of [0, .3, -.14]) for (const P of [2, 5]) {
        const c = X.canvas(60 * P, 60 * P), g = c.getContext("2d"), q = hall.zoom(sheet, P);
        if (Number.isInteger(q)) throw Error("这个高度在 " + P + " 倍下应该不是整数倍");
        const at = hall.actor(g, { body: { now: { gb: 0, gh: 0, squash, y: 0, lean: 0, lit: 1 } }, face: 0 }, sheet, 30 * P, 57 * P,
          { k: 1, P, slots: 48, light: { rim: [0, 0, 0], power: 0 }, house: 0, t: 0, beat: 0, calm: true, dt: 0 });
        // 身子正中那条应该从头到脚都是实的
        const y0 = Math.ceil(at.head[1]), y1 = 57 * P - 3, d = g.getImageData(30 * P - 2, y0, 4, y1 - y0).data;
        let thin = 0;
        for (let i = 3; i < d.length; i += 4) if (d[i] < 250) thin++;
        out.push({ squash, P, thin, tall: (57 * P - at.top[1]) / P });
      }
      return out;
    });
    for (const r of holes) assert.equal(r.thin, 0, JSON.stringify(r));
    assert(holes[2].tall < holes[0].tall - 4 && holes[4].tall > holes[0].tall + 1, "该压扁的没压扁：" + JSON.stringify(holes));
  });

  test("聊天栏和轮盘的小图装得下，头顶不切", async t => {
    const p = await open(t, { people: 2 });
    const icons = await p.evaluate(async () => {
      const S = YqkSprites, out = [];
      for (const tall of [63, 88]) {
        const sheet = await S.decode(makeFigure(tall));
        for (const px of [36, 45, 54, 72]) for (const id of S.ACTS) {
          const c = document.createElement("canvas"), g = c.getContext("2d");
          c.width = c.height = px + 20;                    // 四边多留 10 点，画出格就看得见
          S.reaction(g, sheet, id, px / 2 + 10, px / 2 + 10, px);
          const d = g.getImageData(0, 0, c.width, c.width).data;
          let l = 99, r = -1, top = 99, low = -1, tip = false;
          for (let i = 0; i < d.length; i += 4) if (d[i + 3] > 20) {
            const x = i / 4 % c.width, y = Math.floor(i / 4 / c.width);
            l = Math.min(l, x); r = Math.max(r, x); top = Math.min(top, y); low = Math.max(low, y);
            if (d[i + 1] > 150 && d[i] < 110) tip = true;
          }
          out.push({ tall, px, id, l: l - 10, r: r - 10, top: top - 10, low: low - 10, tip });
        }
      }
      return out;
    });
    for (const i of icons) {
      assert(i.l >= -1 && i.top >= -1 && i.r <= i.px && i.low <= i.px, "画出格了：" + JSON.stringify(i));
      assert(i.tip, "头顶切掉了：" + JSON.stringify(i));
      assert(i.low - i.top > i.px * .72, "画得太小：" + JSON.stringify(i));
    }
  });

  for (const dpr of [1, 1.25, 1.5, 1.75]) test("系统缩放 " + dpr * 100 + "% 时，轮盘的牌子各是各的", async t => {
    const p = await open(t, { people: 2, dpr });
    await p.mouse.move(600, 760);
    await p.mouse.down({ button: "right" });
    await p.waitForSelector(".hall-wheel:not([hidden])");
    await p.waitForTimeout(500);
    const parts = await p.locator(".hall-wheel > canvas").evaluate(c => {
      const { width: w, height: h } = c, d = c.getContext("2d").getImageData(0, 0, w, h).data, seen = new Uint8Array(w * h), sizes = [];
      for (let i = 0; i < w * h; i++) if (!seen[i] && d[i * 4 + 3]) {
        const todo = [i]; let n = 0;
        seen[i] = 1;
        while (todo.length) {
          const j = todo.pop(), x = j % w;
          n++;
          for (const k of [x ? j - 1 : -1, x < w - 1 ? j + 1 : -1, j - w, j + w]) if (k >= 0 && k < w * h && !seen[k] && d[k * 4 + 3]) { seen[k] = 1; todo.push(k); }
        }
        if (n > 200) sizes.push(Math.round(Math.sqrt(n) / devicePixelRatio));
      }
      return sizes.sort((a, b) => a - b);
    });
    await p.mouse.up({ button: "right" });
    assert.equal(parts.length, 9, "八块牌子加中间一块，连在一起的有：" + parts);
    assert(parts.every(n => n > 60 && n < 80), "牌子在页面上的大小不对：" + parts);
  });

  for (const size of [[1920, 1080], [1100, 640]]) test("细形象坐着不进画面，站起来最多碰到底边的 4%：" + size.join("×"), async t => {
    const p = await open(t, { size, tall: [63, 88, 72] });
    const reach = await p.evaluate(async () => {
      const pic = stage.state.pic, names = ["阿屿", "老周", "团子"], low = {}, edge = pic.y + pic.h;
      const sit = Object.fromEntries(names.map(n => [n, edge - stage.actors.get(n).spot.top[1]]));
      for (const acts of [["laugh", "clap", "heart"], ["cheer", "popcorn", "laugh"]]) {      // 「震惊」会蹦一下，自带的也一样，不算
        names.forEach((from, i) => stage.tell({ t: "act", from, a: acts[i] }));
        for (const end = performance.now() + 900; performance.now() < end;) {
          await new Promise(requestAnimationFrame);
          for (const n of names) low[n] = Math.max(low[n] ?? -1e9, edge - stage.actors.get(n).spot.top[1]);
        }
      }
      return { sit, low, limit: pic.h * .04 };
    });
    for (const n of Object.keys(reach.sit)) {
      assert(reach.sit[n] <= 0, "坐着头顶进了画面：" + JSON.stringify(reach));
      assert(reach.low[n] > reach.sit[n] + 4 && reach.low[n] <= reach.limit, "站起来碰得太高：" + JSON.stringify(reach));
    }
  });

  test("散场合影里每个人都看得到头顶，也站得一样高", async t => {
    const p = await open(t, { tall: [63, 88, 72] });
    const photo = await p.evaluate(() => {
      stage.tell({ t: "ticket", title: "测试片", when: "今晚", people: "一起看完的", counts: [[1, "次大笑"]] });
      const c = document.querySelector(".hall-ticket canvas"), { width: w, height: h } = c, d = c.getContext("2d").getImageData(0, 0, w, h).data;
      const green = [], red = [];
      for (let i = 0; i < w * h; i++) {
        const [r, g, b] = d.subarray(i * 4, i * 4 + 3), x = i % w, y = Math.floor(i / w), list = g > 200 && r < 90 && b < 120 ? green : r > 150 && g < 60 && b < 80 ? red : null;
        if (!list) continue;
        const near = list.find(q => Math.abs(q.x - x) < w * .07 && Math.abs(q.y1 - y) < h * .2);
        if (near) { near.y0 = Math.min(near.y0, y); near.y1 = Math.max(near.y1, y); } else list.push({ x, y0: y, y1: y });
      }
      return { green, red, h };
    });
    assert.equal(photo.green.length, 3, "三个细形象的头顶都要在：" + JSON.stringify(photo));
    assert(photo.green.every(q => q.y0 > 1), "头顶贴到边了：" + JSON.stringify(photo));
  });

  test("暖光能开能关，关了就和以前一样，记得住", async t => {
    const p = await open(t, {});
    const lit = () => p.evaluate(() => {
      const c = document.querySelector(".hall-back"), k = devicePixelRatio, pic = stage.state.pic;
      const d = c.getContext("2d").getImageData(Math.round(c.width * .78), Math.round((pic.y + pic.h) * k) + 30, 60, 30).data;
      let r = 0, b = 0;
      for (let i = 0; i < d.length; i += 4) { r += d[i]; b += d[i + 2]; }
      return { r: r / (d.length / 4), b: b / (d.length / 4), on: stage.state.warm };
    });
    const button = p.locator("[data-hall-warm]"), menu = () => p.locator("#yqk-btn-hall").click();
    await p.mouse.move(800, 300);
    await menu();
    assert.equal(await button.getAttribute("aria-pressed"), "true");
    await p.waitForTimeout(500);
    const warm = await lit();
    await button.click();
    await p.waitForFunction(() => stage.smooth.warm === 0);
    await p.waitForTimeout(150);
    const plain = await lit();
    assert(warm.on === true && plain.on === false);
    assert(warm.r > plain.r + 6 && warm.r - plain.r > (warm.b - plain.b) * 1.5, "开了以后地毯要更亮更暖：" + JSON.stringify({ warm, plain }));
    assert.equal(await p.evaluate(() => JSON.parse(localStorage.getItem("yqk.hall")).warm), false);
    await button.click();
    await p.waitForFunction(() => stage.smooth.warm === 1);
    // 经典画风没有灯带，开关收起来，也不打暖光
    await p.locator("#yqk-tools").getByRole("button", { name: "经典画风" }).click();
    await p.waitForFunction(() => stage.state.warm === false && !document.querySelector("[data-hall-warm]")?.checkVisibility());
  });

  for (const reduced of [false, true]) test(reduced ? "减少动态时没有浮尘，灯还亮着" : "浮尘只在台口和座位之间，不飘到画面上", async t => {
    const p = await open(t, { reduced });
    await p.mouse.move(800, 300);
    const seen = await p.evaluate(async () => {
      const c = document.querySelector(".hall-row"), g = c.getContext("2d", { willReadFrequently: true }), k = devicePixelRatio, pic = stage.state.pic;
      const top = c.offsetTop, edge = Math.round((pic.y + pic.h - top) * k), wide = Math.round(c.width * .2), count = (y, h) => { const d = g.getImageData(0, y, wide, h).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i]) n++; return n; };
      let over = 0, under = 0;
      for (let i = 0; i < 24; i++) {
        await new Promise(done => setTimeout(done, 100));
        over += count(0, Math.max(1, edge));
        under += count(edge, Math.round(40 * parseFloat(getComputedStyle(document.querySelector(".hall")).getPropertyValue("--u")) * k));
      }
      return { over, under, warm: stage.smooth.warm };
    });
    assert.equal(seen.warm, 1);
    assert.equal(seen.over, 0, "飘到画面上了");
    if (reduced) assert.equal(seen.under, 0, "减少动态时不该有浮尘"); else assert(seen.under > 0, "一粒都没看到");
  });
});
