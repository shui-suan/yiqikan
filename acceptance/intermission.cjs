// node --test acceptance/intermission.cjs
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
    window.ring = extra => emit("room.bell", {
      room_session:st.room.session,room_item_id:String(st.room.currentItemId),id:"1111111111111111",by:"阿屿",...extra
    });
    mock.hostEvent("window.pointer",{active:true,bottom:true});
  });
  return p;
}

const top = "#yqk-intermission", panel = "[data-rest-place=panel]", hall = "[data-rest-place=hall]";

test("放映厅快捷入口发起休息，暂停、本人回来、清脆单响、手动续播", async t => {
  const p = await room(t);
  await p.click("#yqk-btn-hall");
  await p.click(hall+" [data-rest=open]");
  await p.click(hall+" [data-rest=food]");
  await p.click(hall+" [data-minutes='5']");
  await p.keyboard.press("Escape");
  await p.waitForFunction(() => st.room.clock.paused && st.room.intermission?.total_ms===300000);
  await p.waitForSelector(top+" [data-rest=back]");
  assert.match(await p.innerText(top), /拿外卖/);
  // 底色跟着剩下的时间往回收，顶上和面板里一样多；人回来就撤掉。
  const sand = sel => p.locator(sel).evaluate(e => e.style.getPropertyValue("--rest")), first = Number(await sand(top));
  assert(first > .98 && first <= 1, String(first));
  await p.waitForFunction(v => document.querySelector("#yqk-intermission").style.getPropertyValue("--rest") < v, first);
  assert.equal(await sand(panel+" .br-line"), await sand(top));
  assert.equal(await p.locator(top).evaluate(e=>e.hasAttribute("data-video-hole") && getComputedStyle(e).transform==="none"), true);
  await p.click(top+" [data-rest=back]");
  await p.waitForFunction(() => !st.room.intermission && st.room.clock.paused && heard.length);
  assert.equal(await sand(top), "");
  assert.equal(await p.evaluate(() => heard.length===1 && heard[0][0]===860 && heard[0][1]===0 && heard[0][2]>.05 && heard[0][2]<.8), true);
  await p.click(top+" [data-act=room-go-on]");
  await p.waitForFunction(() => !st.room.clock.paused && document.querySelector("#yqk-intermission").hidden);
});

test("朋友休息只显示倒计时，过期等服务器摇铃，过时或重复回执不重响", async t => {
  const p = await room(t);
  await p.keyboard.press("Shift");
  await p.evaluate(() => update({intermission:{id:"1111111111111111",by:"阿屿",kind:"stretch",remaining_ms:430,total_ms:120000}}));
  await p.waitForFunction(() => document.querySelector("#yqk-intermission time")?.textContent === "00:00");
  assert.equal(await p.locator("[data-rest=back]").count(), 0);
  await p.evaluate(() => { ring({room_item_id:"old"}); ring({room_session:"old"}); ring({id:"late"}); });
  assert.equal(await p.evaluate(() => heard.length),0);
  await p.evaluate(() => { ring({}); update({intermission:null}); });
  await p.waitForFunction(() => heard.length);
  assert.match(await p.innerText(top), /休息时间到/);
  await p.waitForTimeout(900);
  await p.evaluate(() => ring({}));
  assert.equal(await p.evaluate(() => heard.length),1);
  await p.evaluate(() => update({current_id:"next"}));
  await p.locator(top).waitFor({state:"hidden"});
});

test("无控权时说明只发状态，关拟音静默，老服不显示两项入口", async t => {
  const p = await room(t);
  await p.evaluate(async () => {
    await mock.request("desktop.preferences", {foley_enabled:false});
    update({can_control:false, is_host:false});
  });
  await p.click(panel+" [data-rest=open]");
  assert.match(await p.innerText(panel),/不暂停/);
  await p.evaluate(() => {
    update({intermission:{id:"1111111111111111",by:"阿屿",kind:"wc",remaining_ms:5000,total_ms:120000}});
    ring({}); update({intermission:null});
  });
  assert.equal(await p.evaluate(() => heard.length),0);
  await p.evaluate(() => update({party:false}));
  assert.equal(await p.locator(".yqk-party").count(),0);
  assert.equal(await p.locator(top).isVisible(),false);
});
