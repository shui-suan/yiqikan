// node --test acceptance/diary-moments.cjs
const assert = require("node:assert/strict");
const { test, before, after } = require("node:test");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require(require.resolve("playwright-core", {
  paths: [__dirname, path.join(process.env.TEMP || ".", "yiqikan-ui-gpt-playwright")],
}));
const preview = pathToFileURL(path.resolve(__dirname, "../desktop/app/ui/preview.html")).href;
let browser;
before(async () => { browser = await chromium.launch({ channel: "msedge", headless: true }); });
after(async () => browser?.close());

async function ticket(t, { narrow = false, missing = false } = {}) {
  const p = await browser.newPage({ viewport: { width: narrow ? 355 : 1050, height: 780 }, reducedMotion: "reduce" });
  const errors = [];
  t.after(async () => { await p.close(); assert.deepEqual(errors, []); });
  p.setDefaultTimeout(5000);
  p.on("pageerror", e => errors.push(e.message));
  await p.route(/^https?:/, r => { errors.push("unexpected network"); return r.abort(); });
  await p.goto(preview, { timeout: 15000 });
  await p.locator('[data-preset="solo"]').click();
  await p.addStyleTag({ content: ".preview-ribbon { display:none }" });
  await p.evaluate(missing => {
    const mock = YqkPreview.mock, request = mock.request.bind(mock);
    mock.setEngine("mpv");
    mock.hostEvent("window.presentation", { role: "panel", docked: "right", player_visible: false, panel_visible: true, wide: true });
    window.calls = [];
    mock.request = (kind, args) => { calls.push([kind, args]); return request(kind, args); };
    const c = document.createElement("canvas");
    c.width = 96; c.height = 64;
    const g = c.getContext("2d"); g.fillStyle = "#070eea"; g.fillRect(0, 0, 96, 64);
    window.photo = c.toDataURL("image/jpeg");
    window.row = { id:"d_a12345678901234567890123", title:"海上日出", date:"2026-12-30", ended_at:1798587600,
      kind:"file", peers:["小船"], marks:{ resonance:1, high:1 }, duration_s:77, film_s:130, missing,
      moments:[{ kind:"high", pos:4.25 }, { kind:"resonance", pos:87, peers:["小船"] }] };
    window.fill = img => mock.setDiary([row], img ? { [row.id]:img } : {});
    fill();
  }, missing);
  await p.locator(".dy-strip").filter({ hasText: "海上日出" }).click();
  await p.locator(".dy-day.has").waitFor();
  return p;
}
const act = (p, op) => p.locator(`#yqk-diary [data-act=diary-${op}]`).first().click();
const visits = p => p.evaluate(() => calls.filter(([cmd]) => cmd === "diary.revisit").map(c => c[1]));
const blue = async (p, selector) => p.waitForFunction(sel => {
  const c = document.querySelector(sel + " canvas[data-art]");
  if (!c?.width) return false;
  const [r,g,b] = c.getContext("2d").getImageData(c.width / 2, c.height / 2, 1, 1).data;
  return b > 200 && r < 20 && g < 40;
}, selector);

test("文字票先显示，迟到的剧照补上月历、票墙和详情，只读取一次", async t => {
  const p = await ticket(t);
  assert.equal(await p.evaluate(() => calls.filter(c => c[0] === "diary.poster").length), 0);
  await p.evaluate(() => fill(photo));
  await blue(p, ".dy-day.has");
  await blue(p, ".dy-night");
  await p.locator("[data-act=diary-view][data-id=wall]").click();
  await blue(p, ".dy-wall");
  await act(p, "open");
  await blue(p, ".dy-full");
  assert.equal(await p.evaluate(() => calls.filter(c => c[0] === "diary.poster").length), 1);
});

test("窄窗看票期间补图，取消无播放，确认只发送票号与原时刻", async t => {
  const p = await ticket(t, { narrow:true });
  await act(p, "open");
  await p.locator(".dy-when button").last().waitFor();
  await p.evaluate(() => fill(photo));
  const stub = () => p.locator(".dy-stub").evaluate(e => {
    const g = Object.assign(document.createElement("canvas"), { width:1, height:1 }).getContext("2d");
    g.fillStyle = getComputedStyle(e).backgroundColor; g.fillRect(0, 0, 1, 1);
    return [...g.getImageData(0, 0, 1, 1).data];
  });
  await blue(p, ".dy-full");
  const [red, green, sea] = await stub();
  assert.ok(sea > red + 60 && sea > green + 40, "票根跟着剧照走：" + [red, green, sea]);
  const chosen = () => p.evaluate(() => [".dy-line", ".dy-when"].flatMap(box => [...document.querySelectorAll(box + " .on")].map(e => e.className)));
  assert.deepEqual(await chosen(), []);
  await p.locator(".dy-when [data-kind=resonance]").click();
  await p.locator("[data-act=diary-stay]").waitFor();
  assert.deepEqual(await chosen(), ["is-resonance on", "is-resonance on"], "时间轴和下面的时刻一起标出选中的那个");
  await act(p, "stay");
  assert.deepEqual(await chosen(), []);
  assert.equal((await visits(p)).length, 1);
  await p.locator(".dy-when [data-kind=high]").click();
  await p.locator("[data-act=diary-revisit]").waitFor();
  assert.ok(await p.locator(".dy-body").evaluate(b => b.scrollWidth <= b.clientWidth));
  await act(p, "revisit");
  await p.locator("#yqk-diary").waitFor({ state:"hidden" });
  const id = await p.evaluate(() => row.id);
  assert.deepEqual(await visits(p), [{ id, kind:"resonance", pos:87 }, { id, kind:"high", pos:4.25 },
    { id, kind:"high", pos:4.25, confirm:true }]);
  assert.equal(await p.evaluate(() => calls.filter(([cmd]) => ["queue.select","control.seek","history.resume"].includes(cmd)).length), 0);
});

test("原片缺失时没有播放按钮，非法图片只保留文字海报", async t => {
  const p = await ticket(t, { missing:true });
  await p.evaluate(() => fill("data:image/svg+xml;base64,PHN2Zz48L3N2Zz4="));
  await p.waitForFunction(() => calls.some(([kind]) => kind === "diary.poster"));
  await act(p, "open");
  await p.locator(".dy-line button").first().click();
  await p.locator(".dy-rewind").filter({ hasText:"找不到原片" }).waitFor();
  assert.equal(await p.locator("[data-act=diary-revisit]").count(), 0);
  assert.equal(await p.locator(".dy-full canvas[data-art]").evaluate(c => c.dataset.drawn.split(",")[3]), "0");
  assert.equal((await visits(p)).length, 1);
});

test("换页后迟到的查询不重开票、不触发播放", async t => {
  const p = await ticket(t);
  await act(p, "open");
  await p.evaluate(() => {
    const m = YqkPreview.mock, ask = m.request;
    m.request = (kind,args) => kind === "diary.revisit" ? new Promise(done => { window.finish = done; }) : ask(kind,args);
  });
  await p.locator(".dy-when [data-kind=high]").click();
  await act(p, "back");
  await p.evaluate(() => finish({ available:true }));
  await act(p, "open");
  await p.locator(".dy-when button").first().waitFor();
  assert.equal(await p.locator("[data-act=diary-revisit]").count(), 0);
  assert.equal((await visits(p)).length, 0);
});

test("自动模式下播放窗变暗，票夹还是亮纸面，主色也用亮纸面那套", async t => {
  const p = await ticket(t);
  const look = (theme, role, tint = null) => p.evaluate(([theme, role, tint]) => {
    const { mock, app } = YqkPreview;
    app.setTheme(theme);
    mock.hostEvent("window.presentation", { role, docked:"right", player_visible:true, panel_visible:true, wide:true });
    mock.hostEvent("appearance.updated", { seekbar:null, theme:tint });
    const of = el => ["--yqk-accent", "--yqk-accent-text", "--yqk-danger"].map(k => getComputedStyle(el).getPropertyValue(k).trim());
    const el = document.querySelector("#yqk-diary");
    return { dim:document.documentElement.classList.contains("yqk-dim"), paper:getComputedStyle(el).getPropertyValue("--bg").trim(), ink:of(el), shell:of(document.documentElement) };
  }, [theme, role, tint]);
  for (const tint of [null, { hue:62, vivid:.95, base:52, wash:.9 }]) {
    const light = await look("light", "panel", tint), auto = await look("auto", "player", tint), dark = await look("dark", "player", tint);
    assert.equal(auto.dim, true);
    assert.deepEqual([auto.paper, auto.ink], [light.paper, light.ink]);
    assert.deepEqual(auto.shell, dark.shell);
    assert.notEqual(dark.paper, light.paper);
    assert.deepEqual(dark.ink, dark.shell);
  }
});
