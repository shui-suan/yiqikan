// node --test acceptance/countdown.cjs
const assert = require("node:assert/strict");
const { test, before, after } = require("node:test");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require(require.resolve("playwright-core", {
  paths: [__dirname, path.join(process.env.TEMP || ".", "yiqikan-ui-gpt-playwright")],
}));
let browser;
before(async () => {
  browser = await chromium.launch({ channel:"msedge", headless:true,
    args:["--mute-audio", "--disable-background-networking", "--disable-extensions", "--no-first-run"] });
});
after(async () => { await browser?.close(); });

async function room(t) {
  const p = await browser.newPage({viewport:{width:1220,height:820}, reducedMotion:"reduce"});
  const errors = [];
  p.setDefaultTimeout(5000);
  t.after(async () => { await p.close(); assert.deepEqual(errors, []); });
  p.on("pageerror", e => errors.push(e.message));
  await p.route(/^https?:/, r => { errors.push("不应访问网络"); return r.abort(); });
  await p.addInitScript(() => {
    window.heard = [];
    const Native = AudioContext;
    window.AudioContext = class extends Native {
      createBufferSource() {
        const src = super.createBufferSource(), start = src.start.bind(src);
        src.start = (...args) => {
          const v = src.buffer.getChannelData(0);
          heard.push([Math.round(src.buffer.duration*1000),v.at(-1),v.reduce((a,x)=>Math.max(a,Math.abs(x)),0)]);
          start(...args);
        };
        return src;
      }
    };
  });
  await p.goto(pathToFileURL(path.resolve(__dirname, "../desktop/app/ui/preview.html")).href + "#hall", {timeout:15000});
  await p.addStyleTag({content:".preview-ribbon {display:none}"});
  await p.waitForFunction(() => window.YqkPreview?.app.hall?.view === "room" && YqkPreview.app.getState().prefs.ready);
  await p.evaluate(() => {
    const { mock, app } = YqkPreview;
    window.mock = mock;
    window.st = app.getState();
    window.emit = (name,data) => mock.hostEvent("plugin.event", {plugin_id:"sync",name,data});
    window.update = data => emit("room.state", data);
    mock.hostEvent("window.pointer",{active:true,bottom:true});
  });
  return p;
}

const start = '[data-rest-place=panel] [data-count=start]', badge = '#yqk-countdown';
async function pause(p) {
  await p.evaluate(() => mock.request("control.pause",{scope:"room"}));
  await p.waitForSelector(start);
}
test("房间停在原帧，三拍各响一次，归零才起播", async t => {
  const p = await room(t);
  await pause(p);
  await p.click(start);
  for (const n of [3, 2, 1]) {
    await p.waitForFunction(n => document.querySelector("#yqk-countdown b").textContent===String(n), n);
    assert(await p.evaluate(() => st.room.clock.paused && st.playback.paused));
    assert(await p.locator(badge).evaluate(el => el.hasAttribute("data-video-hole") &&
      getComputedStyle(el).transform==="none" && el.offsetHeight>0));
  }
  await p.waitForFunction(() => !st.room.clock.paused && !st.playback.paused && !st.room.countdown);
  assert(await p.isHidden(badge));
  assert.deepEqual(await p.evaluate(()=>heard.filter(a=>a[0]===170).map(a=>a[1])),[0,0,0]);
});
test("取消后不会迟到起播，未授权、缓冲中或旧服没有入口", async t => {
  const p = await room(t);
  await pause(p);
  for (const args of [{can_control:false},{countdown_available:false},{auto_wait:{waiting:["好友"]}}]) {
    await p.evaluate(a => update(a), args);
    assert(await p.isHidden(start));
    await p.evaluate(()=>update({can_control:true,countdown_available:true,auto_wait:null}));
  }
  await p.click(start);
  await p.click(badge+" [data-count=cancel]");
  await p.waitForSelector(badge,{state:"hidden"});
  await p.waitForTimeout(3070);
  assert(await p.evaluate(()=>!st.room.countdown && st.playback.paused && st.room.clock.paused));
});
test("手动操作终止，旧状态包不重播音效，关闭拟音后静默", async t => {
  const p = await room(t);
  await pause(p);
  await p.evaluate(()=>mock.request("desktop.preferences",{foley_enabled:false}));
  await p.click(start);
  await p.waitForSelector(badge);
  await p.evaluate(()=>update({countdown:{...st.room.countdown,remaining_ms:1200}}));
  await p.waitForFunction(()=>document.querySelector("#yqk-countdown b").textContent==="2");
  await p.evaluate(()=>update({countdown:{...st.room.countdown,remaining_ms:2999}}));
  assert.equal(await p.textContent(badge+" b"),"2");
  await p.evaluate(()=>mock.request("control.play",{scope:"room"}));
  await p.waitForSelector(badge,{state:"hidden"});
  assert.deepEqual(await p.evaluate(()=>heard),[]);
});
