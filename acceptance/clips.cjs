// node --test acceptance/clips.cjs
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


const clip = ".mark-row.clip", save = "[data-tune=save-clip]", lane = ".yqk-clip-track i";
async function open(t, preset = "solo") {
  const p = await browser.newPage({ viewport: { width: 1160, height: 730 }, reducedMotion: "reduce" });
  const errors = [];
  p.setDefaultTimeout(4000);
  t.after(async () => { await p.close(); assert.deepEqual(errors, []); });
  p.on("pageerror", e => errors.push(e.message));
  await p.route(/^https?:/, r => { errors.push("不应访问网络"); return r.abort(); });
  await p.goto(pathToFileURL(path.resolve(__dirname, "../desktop/app/ui/preview.html")).href, { timeout: 15000 });
  await p.click("[data-preset=" + preset + "]");
  await p.addStyleTag({ content: ".preview-ribbon {display:none}" });
  await p.evaluate(async () => {
    const {mock, app} = YqkPreview;
    mock.setEngine("mpv");
    window.st = app.getState();
    window.ask = (k, a = {}) => mock.request(k, {entry:st.playback.entry, ...a});
    window.seek = pos => ask("control.seek", {pos, scope:"personal", mode:"absolute"});
    await ask("control.pause");
  });
  await p.waitForSelector("#yqk-btn-marks:not([hidden])");
  return p;
}

test("倍速菜单里完成 AB 才能保存，微轨与手柄互不干扰，重温可用反斜杠结束", async t => {
  const p = await open(t);
  await p.evaluate(() => seek(12));
  await p.click("#yqk-btn-rate");
  await p.click("[data-tune=a]");
  assert.equal(await p.isVisible(save), false);
  await p.evaluate(() => seek(26));
  await p.click("[data-tune=b]");
  await p.click(save);
  await p.waitForSelector(lane);
  await p.click(save);
  await p.click("[data-tune=clear]");
  await p.evaluate(() => seek(90));
  await p.click("#yqk-btn-marks");
  await p.waitForSelector(clip);
  assert.equal(await p.locator(clip).count(), 1);
  assert.equal(await p.innerText(clip+" b"), "00:12 – 00:26");
  const range = await p.locator(lane).evaluate(el => [
    ...["--a","--b"].map(v => Math.round(Number(el.style.getPropertyValue(v)) * st.playback.dur)),
    getComputedStyle(el).pointerEvents,
  ]);
  assert.deepEqual(range, [12,26,"none"]);
  await p.click("[data-mark-act=loop]");
  await p.waitForSelector(".yqk-loop:not([hidden])");
  const state = () => p.evaluate(async () => { const l = await ask("control.ab_loop"); return [l.a,l.b,st.playback.pos]; });
  assert.deepEqual(await state(), [12,26,12]);
  await p.keyboard.press("Backslash");
  await p.waitForSelector(".yqk-loop[hidden]", {state:"attached"});
  assert.deepEqual(await state(), [null,null,12]);
  assert(await p.isVisible(lane));
});

test("跟看片段第一次只为自己跳到 A，私看后才能循环", async t => {
  const p = await open(t, "room");
  await p.evaluate(() => ask("bookmark.add", {pos:12,end_pos:26}));
  await p.click("#yqk-btn-marks");
  assert.equal(await p.evaluate(() => st.room.following), true);
  await p.click("[data-mark-act=loop]");
  await p.waitForFunction(() => !st.room.following && document.querySelector("#yqk-meter")?.textContent.includes("朋友继续看"));
  const state = () => p.evaluate(async () => { const l = await ask("control.ab_loop"); return [l.a,l.b,st.playback.pos]; });
  assert.deepEqual(await state(), [null,null,12]);
  await p.click("[data-mark-act=loop]");
  await p.waitForSelector(".yqk-loop:not([hidden])");
  assert.deepEqual(await state(), [12,26,12]);
});

test("旧单点不出现循环键，片段编辑、删除和撤销保留起止点", async t => {
  const p = await open(t);
  await p.evaluate(async () => { await ask("bookmark.add", {pos:1}); await ask("bookmark.add", {pos:12.1,end_pos:12.3}); });
  await p.click("#yqk-btn-marks");
  await p.waitForSelector(clip);
  assert.equal(await p.locator(".mark-row:not(.clip) [data-mark-act=loop]").count(), 0);
  assert.equal(await p.innerText(clip+" b"), "00:12.1 – 00:12.3");
  await p.click(clip+" [data-mark-act=edit]");
  await p.fill(".mark-note input", "前方有彩蛋");
  await p.click(".mark-form .primary");
  await p.waitForFunction(() => document.querySelectorAll(".mark-row").length===2 && document.querySelector(".clip .mark-go span")?.textContent==="前方有彩蛋");
  await p.click(clip+" [data-mark-act=drop]");
  await p.waitForSelector(lane, {state:"detached"});
  await p.click("[data-act=undo-mark]");
  await p.waitForSelector(lane);
  if (!await p.isVisible(".marks-box")) await p.click("#yqk-btn-marks");
  assert.equal(await p.innerText(clip+" b"), "00:12.1 – 00:12.3");
  assert.equal(await p.innerText(clip+" .mark-go span"), "前方有彩蛋");
});
