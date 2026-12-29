// node --test acceptance/wave.cjs   本地双端状态模拟，不接入真实房间。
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

async function room(t, narrow = false) {
  const p = await browser.newPage({ viewport: {width: narrow ? 320 : 1160, height: 720}, reducedMotion: narrow ? "reduce" : "no-preference" });
  const errors = [];
  p.setDefaultTimeout(3500);
  t.after(async () => { await p.close(); assert.deepEqual(errors, []); });
  p.on("pageerror", e => errors.push(e.message));
  await p.route(/^https?:/, r => { errors.push("不应访问网络"); return r.abort(); });
  await p.goto(pathToFileURL(path.resolve(__dirname, "../desktop/app/ui/preview.html")).href, {timeout: 15000});
  await p.locator('[data-preset="room"]').click();
  await p.addStyleTag({ content: ".preview-ribbon { display: none }" });
  await p.evaluate(narrow => {
    const { mock, app } = YqkPreview, request = mock.request.bind(mock);
    mock.setEngine("mpv");
    if (narrow) mock.hostEvent("window.presentation", { role:"panel", player_visible:false, panel_visible:true, docked:"right" });
    window.st = app.getState();
    window.sent = [];
    window.eventIn = (name, data) => mock.hostEvent("plugin.event", {plugin_id:"sync", name, data});
    window.update = data => eventIn("room.state", data);
    window.dub = extras => eventIn("room.dub", { room_session: st.room.session, room_item_id:String(st.room.currentItemId),
      by:"小橘", text:"冰箱里有船票", ...extras });
    mock.request = (type, d) => {
      if (d?.action) sent.push([d.action, d.args]);
      if (d?.action === "room.dub" && window.throttle) return Promise.resolve({sent:false});
      return request(type, d);
    };
  }, narrow);
  await p.waitForFunction(() => st.room.active && st.room.dub && st.room.following && st.room.currentItemId != null);
  return p;
}

const display = "#yqk-dub [data-dub-line]", input = "#yqk-chat-input";
test("窄面板配音与聊天分流，失败留稿不向聊天退回", async t => {
  const p = await room(t, true);
  await p.click('[data-act="dub-compose"]');
  assert.equal(await p.inputValue(input), "/dub ");
  await p.fill(input, "/dub " + "船".repeat(41));
  await p.press(input, "Enter");
  assert.equal(await p.evaluate(() => sent.some(s => s[0] === "room.dub" || s[0] === "room.chat")), false);
  await p.fill(input, "/dub 今日有风");
  await p.evaluate(() => window.throttle = true);
  await p.press(input, "Enter");
  assert.equal(await p.inputValue(input), "/dub 今日有风");
  await p.evaluate(() => window.throttle = false);
  await p.press(input, "Enter");
  await p.waitForFunction(() => !document.querySelector("#yqk-chat-input").value);
  assert.equal(await p.evaluate(() => sent.filter(s => s[0] === "room.dub").at(-1)[1].text), "今日有风");
  await p.fill(input, "看海");
  await p.press(input, "Enter");
  assert.deepEqual(await p.evaluate(() => sent.filter(s => s[0] === "room.chat").map(s=>s[1].text)), ["看海"]);
  assert(await p.evaluate(() => ["#yqk-chat-form", ".yqk-chat-head"].every(s => {
    const el=document.querySelector(s); return el.scrollWidth <= el.clientWidth + 1;
  })));
});

test("配音只在当前片显示，重复台词重新计时，切走撤销，署名为纯文本", async t => {
  const p = await room(t);
  await p.evaluate(() => { dub({room_session:"other"}); dub({room_item_id:"stale"}); dub({text:"<img>"}); });
  assert.equal(await p.isVisible(display), false);
  await p.evaluate(() => dub({ by:"<b>海鸥</b>" }));
  await p.waitForSelector(display);
  assert.equal(await p.locator("#yqk-dub small").textContent(), "<b>海鸥</b> 配音");
  assert.equal(await p.locator("#yqk-dub b").count(), 0);
  await p.waitForTimeout(1400);
  await p.evaluate(() => dub({text:"又有一艘船"}));
  await p.waitForTimeout(1800);
  assert.equal(await p.locator(display).textContent(), "又有一艘船");
  assert.equal(await p.evaluate(()=>Number(getComputedStyle(document.querySelector("#yqk-dub")).opacity)), 1);
  await p.evaluate(() => update({following:false}));
  await p.waitForSelector(display, {state:"hidden"});
  await p.evaluate(() => dub({}));
  assert.equal(await p.isVisible(display), false);
});

test("旧端无新按钮，关闭配音即时清空，旧服 /dub 不泄漏聊天", async t => {
  const p = await room(t);
  await p.evaluate(() => dub({}));
  await p.waitForSelector(display);
  await p.evaluate(() => document.querySelector("[data-act=dub-toggle]").click());
  await p.waitForSelector(display, {state:"hidden"});
  await p.evaluate(() => { dub({}); update({dub:false, auto_wait:null, laser:false}); });
  assert.equal(await p.isVisible(display), false);
  assert.equal(await p.locator("[data-act=dub-toggle]:visible,[data-act=dub-compose]:visible,[data-act=autowait-toggle]:visible").count(), 0);
  await p.evaluate(() => {
    document.querySelector("#yqk-chat-input").value="/dub 这一句留着";
    document.querySelector("#yqk-chat-form").requestSubmit();
  });
  assert.equal(await p.evaluate(() => sent.some(s => ["room.dub","room.chat"].includes(s[0]))), false);
});

test("房主开关与接管交给服务端，直播、普通成员隐藏开关", async t => {
  const p = await room(t);
  const state = {enabled:true,waiting:["海鸥","夕阳"],remaining_ms:14300};
  await p.evaluate(() => update({is_host:true,hosting:false}));
  await p.evaluate(() => document.querySelector("[data-act=autowait-toggle]").click());
  assert.deepEqual(await p.evaluate(() => sent.find(s => s[0] === "room.auto_wait")[1]), await p.evaluate(() =>
    ({op:"set",enabled:true,room_item_id:String(st.room.currentItemId),room_session:st.room.session})));
  await p.evaluate(auto_wait => update({auto_wait,is_host:false,hosting:false}), state);
  await p.waitForSelector("#yqk-autowait");
  assert.match(await p.innerText("#yqk-autowait"), /海鸥 等 2 人/);
  assert.equal(await p.isVisible("#yqk-autowait button"), false);
  await p.evaluate(() => update({is_host:true}));
  await p.click("#yqk-autowait button");
  assert.equal(await p.evaluate(() => sent.filter(s=>s[0]==="room.auto_wait").at(-1)[1].op), "resume");
  await p.evaluate(() => update({auto_wait:{enabled:true,waiting:[],remaining_ms:0}, playback:{live:true}}));
  await p.waitForSelector("#yqk-autowait", {state:"hidden"});
  assert.equal(await p.isVisible("[data-act=autowait-toggle]"), false);
});
