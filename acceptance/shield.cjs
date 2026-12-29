// node --test acceptance/shield.cjs
const assert = require("node:assert/strict");
const { test, before, after } = require("node:test");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require(require.resolve("playwright-core", {
  paths: [__dirname, path.join(process.env.TEMP || ".", "yiqikan-ui-gpt-playwright")],
}));
let browser;
before(async () => {
  browser = await chromium.launch({ channel: "msedge", headless: true,
    args: ["--disable-background-networking", "--disable-extensions", "--no-first-run"] });
});
after(async () => { await browser?.close(); });


const badge = "#yqk-shield button";
async function room(t) {
  const page = await browser.newPage({ viewport: { width: 1200, height: 760 } });
  page.setDefaultTimeout(5000);
  const errors = [];
  t.after(async () => { await page.close(); assert.deepEqual(errors, []); });
  page.on("pageerror", e => errors.push(e.message));
  await page.goto(pathToFileURL(path.resolve(__dirname, "../desktop/app/ui/preview.html")).href, { timeout: 15000 });
  await page.click("[data-preset=room]");
  await page.addStyleTag({ content: ".preview-ribbon {display:none}" });
  await page.evaluate(() => {
    const { mock, app } = YqkPreview;
    mock.setEngine("mpv");
    window.st = app.getState();
    window.ask = (key, args = {}) => mock.request("control." + key, { entry: st.playback.entry, ...args });
    document.activeElement.blur();
  });
  await page.waitForFunction(() => st.player?.capabilities?.shield && st.playback.loaded && st.playback.entry != null);
  await page.evaluate(() => ask("volume", { value: 80 }));
  return page;
}
async function status(p, expected) {
  await p.locator(badge).waitFor({state: expected ? "visible" : "hidden"});
  assert.equal(await p.evaluate(() => !!st.playback.shield), expected);
}

test("X 缩小、降音量，长按不连发，角标解除，手调值不回滚", async t => {
  const p = await room(t);
  await p.keyboard.down("x");
  await status(p, true);
  await p.keyboard.down("x");
  await p.keyboard.up("x");
  assert.deepEqual(await p.evaluate(async () => [st.playback.volume, (await ask("video_view")).tuning.zoom]), [32, .65]);
  await p.click(badge);
  await status(p, false);
  assert.deepEqual(await p.evaluate(async () => [st.playback.volume, (await ask("video_view")).tuning.zoom]), [80, 1]);
  await p.keyboard.press("x");
  await status(p, true);
  await p.evaluate(async () => { await ask("volume", {value: 14}); await ask("video_view", {zoom:.96}); });
  await p.keyboard.press("x");
  await status(p, false);
  assert.deepEqual(await p.evaluate(async () => [st.playback.volume, (await ask("video_view")).tuning.zoom]), [14, .96]);
});

test("输入、组合键、换片和退房都不会把护盾带到下一部", async t => {
  const p = await room(t);
  await p.evaluate(() => document.body.appendChild(document.createElement("input")).focus());
  await p.keyboard.press("x");
  await p.evaluate(() => document.activeElement.remove());
  await p.keyboard.press("Alt+x");
  await status(p, false);
  await p.keyboard.press("x");
  await status(p, true);
  await p.evaluate(() => YqkPreview.mock.request("plugin.call", {plugin_id:"sync", action:"room.leave", args:{}}));
  await status(p, false);
  assert.equal(await p.evaluate(() => st.playback.volume), 80);
  await p.keyboard.press("x");
  await status(p, true);
  await p.evaluate(async () => {
    const m = YqkPreview.mock;
    const row = (await m.request("queue.list")).items.find(it => it.kind === "file");
    await m.request("queue.select", {id: row.id});
  });
  await status(p, false);
  assert.equal(await p.evaluate(() => st.playback.volume), 80);
});

test("快速切换时音量键从护盾后的值微调，不沿用开盾前的缓存", async t => {
  const p = await room(t);
  await p.evaluate(() => { performance.now = () => 101; });
  await p.keyboard.press("ArrowDown");
  await p.waitForFunction(() => st.playback.volume === 75);
  await p.keyboard.press("x");
  await status(p, true);
  await p.keyboard.press("ArrowDown");
  await p.waitForFunction(() => st.playback.volume === 25);
  await p.keyboard.press("x");
  await status(p, false);
  assert.equal(await p.evaluate(() => st.playback.volume), 25);
});
