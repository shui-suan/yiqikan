// node --test acceptance/organize.cjs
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

async function open(t, preset) {
  const p = await browser.newPage({ viewport: { width: 1320, height: 820 }, reducedMotion: "reduce" });
  p.setDefaultTimeout(5000);
  const errors = [];
  p.on("pageerror", e => errors.push(e.message));
  await p.route(/^https?:/, r => { errors.push("不应访问网络"); return r.abort(); });
  t.after(async () => { await p.close(); assert.deepEqual(errors, []); });
  await p.goto(pathToFileURL(path.resolve(__dirname, "../desktop/app/ui/preview.html")).href, { timeout: 15000 });
  await p.locator("[data-preset=" + preset + "]").click();
  await p.addStyleTag({ content: ".preview-ribbon { display: none }" });
  await p.evaluate(() => {
    const { mock, app } = YqkPreview;
    window.st = app.getState();
    window.mock = mock;
    window.ids = () => st.queue.items.map(x => x.id);
    window.room = data => mock.hostEvent("plugin.event", { plugin_id:"sync", name:"room.state", data });
    mock.hostEvent("window.pointer", { active:true, bottom:true });
  });
  await p.waitForFunction(() => st.prefs.ready && st.queue.items.length === 3);
  return p;
}
const button = (p, act) => p.locator("[data-act=" + act + "]:visible").first();
const next = (p, id) => p.locator(`[data-act=play-next][data-id="${id}"]:visible`).first();

test("个人片单 · 未播放时排到队首，已在第一位不可再排", async t => {
  const p = await open(t, "home-resume");
  const [a, b, c] = await p.evaluate(() => ids());
  assert(await next(p, a).isDisabled());
  await next(p, c).click();
  await p.waitForFunction(id => ids()[0] === id, c);
  assert.deepEqual(await p.evaluate(() => ids()), [c, a, b]);
  assert(await next(p, c).isDisabled());
  assert.equal(await p.evaluate(() => st.playback.loaded), false);
});

test("个人片单 · 跨过当前影片往后移，播放和下一部都禁用", async t => {
  const p = await open(t, "solo");
  const [a, b, c] = await p.evaluate(() => ids());
  assert(await next(p, b).isDisabled());
  assert(await next(p, c).isDisabled());
  await next(p, a).click();
  await p.waitForFunction(id => ids()[2] === id, c);
  assert.deepEqual(await p.evaluate(() => [ids(), st.playback.item_id]), [[b, a, c], b]);
  assert(await next(p, a).isDisabled());
});

test("整理 · 保留正在播放的副本，逐批确认并按原顺序撤销", async t => {
  const p = await open(t, "solo");
  await p.evaluate(async () => {
    const [a, b, c] = st.queue.items;
    mock.setLocal({ queue: [{...b, id:"early"}, {...a, played:true}, {...b, played:true}, c] });
    await YqkPreview.app.refresh();
  });
  const before = await p.evaluate(() => ids());
  for (const [mode, gone] of [["duplicates", "early"], ["played", before[1]]]) {
    await button(p, "queue-tidy").click();
    const choice = button(p, "tidy-" + mode);
    assert.equal(await choice.locator("strong").textContent(), "1");
    await choice.click();
    assert.deepEqual(await p.evaluate(() => ids()), before);
    await button(p, "tidy-confirm").click();
    await button(p, "tidy-undo").waitFor();
    assert.deepEqual(await p.evaluate(() => ids()), before.filter(x => x !== gone));
    await button(p, "tidy-undo").click();
    await p.waitForFunction(() => ids().length === 4);
    assert.deepEqual(await p.evaluate(() => ids()), before);
    assert.equal(await p.evaluate(() => st.playback.item_id), before[2]);
  }
});

test("整理 · 换片单后旧确认不能误删", async t => {
  const p = await open(t, "solo");
  await p.evaluate(() => mock.request("queue.add", { items:[{input:st.queue.items[1].uri}] }));
  await button(p, "queue-tidy").click();
  await button(p, "tidy-duplicates").click();
  await p.evaluate(() => mock.request("queue.move", {id:ids()[2], to:0}));
  const before = await p.evaluate(() => ids());
  await button(p, "tidy-confirm").click();
  await p.locator("#yqk-toast").filter({ hasText:"重新整理" }).waitFor();
  assert.deepEqual(await p.evaluate(() => ids()), before);
});

test("同看 · 顶栏提示确认后不再出现，切换权限时排片按钮同步禁用", async t => {
  const p = await open(t, "room");
  const tip = p.locator("#yqk-rewind-hint");
  await tip.waitFor();
  assert(await tip.evaluate(el => el.closest("#yqk-header") && el.getBoundingClientRect().bottom <= el.closest("#yqk-header").getBoundingClientRect().bottom));
  await button(p, "rewind-ack").click();
  await p.waitForFunction(() => st.prefs.rewind_seen);
  await p.evaluate(async () => {
    mock.loadPreset("room");
    await YqkPreview.app.refresh();
    YqkPreview.app.openBrowse();
    mock.hostEvent("plugin.event", {plugin_id:"sync", name:"room.playlist", data:{
      current_id:10, items:[10,11,12].map(id => ({id, kind:"file", title:"影片"+id})), total:3, offset:0, rev:50
    }});
  });
  await button(p, "list-room").click();
  await p.evaluate(() => room({connected:true,can_control:false}));
  await p.waitForFunction(() => st.room.canControl === false);
  assert(await next(p, 12).isDisabled());
  await p.evaluate(() => room({connected:true,can_control:true}));
  await p.waitForFunction(() => st.room.canControl);
  assert(await next(p, 10).isDisabled());
  assert(await next(p, 11).isDisabled());
  assert(await next(p, 12).isEnabled());
  assert.equal(await tip.count(), 0);
});

test("回看提示 · 独自播放、直播与缺片时不出现", async t => {
  const p = await open(t, "solo");
  for (const name of ["solo", "live", "missing"]) {
    await p.evaluate(async name => { mock.loadPreset(name); await YqkPreview.app.refresh(); }, name);
    assert.equal(await p.locator("#yqk-rewind-hint:visible").count(), 0);
  }
});
