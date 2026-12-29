// node --test acceptance/skip.cjs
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

async function watch(t, preset = "solo") {
  const p = await browser.newPage({ viewport: { width: 1100, height: 680 }, reducedMotion: "reduce" });
  const errors = [];
  p.setDefaultTimeout(4000);
  t.after(async () => { await p.close(); assert.deepEqual(errors, []); });
  p.on("pageerror", e => errors.push(e.message));
  await p.route(/^https?:/, r => { errors.push("不应访问网络"); return r.abort(); });
  await p.goto(pathToFileURL(path.resolve(__dirname, "../desktop/app/ui/preview.html")).href, {timeout: 15000});
  await p.locator('[data-preset="' + preset + '"]').click();
  await p.addStyleTag({ content: ".preview-ribbon { display: none }" });
  await p.evaluate(async () => {
    const { mock, app } = YqkPreview;
    mock.setEngine("mpv");
    window.st = app.getState();
    window.seek = pos => mock.request("control.seek", { pos, mode:"absolute", scope: st.room.active ? "room" : "personal" });
    const request = mock.request.bind(mock);
    window.skips = [];
    mock.request = (type, d) => { if (type === "control.skip_intro") skips.push(d); return request(type, d); };
    await mock.request("control.pause");
    await seek(12);
    mock.setChapters([]);
    mock.hostEvent("window.pointer", { active:true, bottom:true });
  });
  await p.waitForFunction(() => st.playback.loaded && st.playback.dur > 90 && !document.querySelector("#yqk-btn-marks").hidden);
  return p;
}

const chip = "#yqk-series", personal = chip + " [data-skip=personal]", shared = chip + " [data-skip=room]";
async function open(p) {
  await p.click("#yqk-btn-marks");
  if (!(await p.locator(".series-setting").count())) await p.click('.book-tabs [data-action="chapters"]');
  await p.waitForSelector(".series-setting");
}
async function set(p, value) {
  await p.click('[data-series="' + value + '"]');
  await p.waitForFunction(n => document.querySelector(".series-setting b").textContent === n,
    ({ now: "00:12", 90: "01:30", clear: "未记" })[value]);
}

test("本剧记忆在下一集露出、点到正片再撤回，原生章节优先", async t => {
  const p = await watch(t);
  await open(p);
  await set(p, "now");
  await p.keyboard.press("Escape");
  await p.evaluate(async () => { await seek(3); YqkPreview.mock.setChapters([]); });
  await p.waitForSelector(personal);
  assert.match(await p.innerText(personal), /00:12/);
  const before = await p.locator("#video-slot").boundingBox();
  assert.equal(await p.locator(chip).evaluate(b => b.hasAttribute("data-video-hole") && getComputedStyle(b).transform === "none"), true);
  await p.click(personal);
  await p.waitForFunction(() => st.playback.pos === 12);
  assert.deepEqual(await p.locator("#video-slot").boundingBox(), before);
  await p.click("#yqk-undo button");
  await p.waitForFunction(() => st.playback.pos === 3);
  await p.evaluate(() => YqkPreview.mock.setChapters([[0,"前情"],[20,"OP"],[110,"正文"]]));
  await p.locator(chip).waitFor({ state:"hidden" });
  await p.waitForSelector(".yqk-chaps i", {state:"attached"});
  assert.equal(await p.locator(".series-setting").count(), 0);
  assert.equal(await p.evaluate(() => skips.length), 1);
});

test("片尾提前、这次不跳、下集仍生效，清除后不再出现", async t => {
  const p = await watch(t);
  await open(p);
  await set(p, 90);
  await p.fill("[name=outro]", "65");
  await p.click("[data-series=outro]");
  await p.waitForFunction(() => document.querySelector("[name=outro]")?.defaultValue === "65");
  await p.keyboard.press("Escape");
  await p.click(chip + " [data-skip=dismiss]");
  await p.locator(chip).waitFor({ state:"hidden" });
  await p.evaluate(async () => { YqkPreview.mock.setChapters([]); await seek(st.playback.dur - 50); });
  await p.waitForSelector(personal);
  assert.match(await p.innerText(personal), /跳过片尾/);
  await p.click(personal);
  await p.waitForFunction(() => st.playback.pos === st.playback.dur - 1);
  await open(p);
  await set(p, "clear");
  await p.keyboard.press("Escape");
  await p.evaluate(async () => { await seek(3); YqkPreview.mock.setChapters([]); });
  await p.waitForTimeout(100);
  assert.equal(await p.isVisible(chip), false);
});

test("个人跳转不拖全房；只有跟播且有控权才有一起跳", async t => {
  const p = await watch(t, "room");
  await open(p);
  await set(p, 90);
  await p.keyboard.press("Escape");
  await p.waitForSelector(personal);
  await p.waitForSelector(shared);
  await p.evaluate(() => YqkPreview.mock.hostEvent("plugin.event", {plugin_id:"sync",name:"room.state",data:{can_control:false}}));
  await p.locator(shared).waitFor({ state:"hidden" });
  await p.click(personal);
  await p.waitForFunction(() => st.playback.pos === 90 && !st.room.following);
  assert.equal(await p.evaluate(() => skips.at(-1).scope), "personal");
});


test("带房跳过必须点一起跳，不在记忆落盘时移动进度", async t => {
  const p = await watch(t, "room");
  await open(p);
  await set(p, 90);
  await p.keyboard.press("Escape");
  assert.equal(await p.evaluate(() => st.playback.pos), 12);
  await p.click(shared);
  await p.waitForFunction(() => st.playback.pos === 90 && st.room.following);
  assert.deepEqual(await p.evaluate(() => {
    const a = skips.at(-1);
    return [a.scope, a.remembered, a.room_session === st.room.session, a.room_item_id === String(st.room.currentItemId)];
  }), ["room", "intro", true, true]);
});
