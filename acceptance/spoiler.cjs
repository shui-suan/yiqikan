// node --test acceptance/spoiler.cjs   本地双端状态模拟，不接入真实房间。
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
  await p.waitForFunction(() => st.room.active && st.room.spoiler && st.room.following && st.room.currentItemId != null);
  return p;
}


const input = "#yqk-chat-input", lock = "[data-act=spoiler-compose]", box = "#yqk-messages";
async function send(p, text) { await p.fill(input, text); await p.press(input, "Enter"); }
const sealed = ".sp-card:not(.opened)", open = ".sp-card.opened";
test("聊天锁可选三种时间，命令不回落到聊天，提前拆封只走本机 op", async t => {
  const p = await room(t, true);
  await p.click(lock);
  // 面板最窄时，开关、时间和单位也排在一行里。
  for (const w of [324, 380]) {
    await p.setViewportSize({width:w, height:720});
    const [tops, spill] = await p.evaluate(() => {
      const row = document.querySelector(".sp-compose"), mid = [...row.children].map(e => e.getBoundingClientRect()).filter(r => r.width).map(r => r.top + r.height / 2);
      return [Math.max(...mid) - Math.min(...mid), row.scrollWidth - row.clientWidth];
    });
    assert(tops < 2 && spill <= 0, w + "：" + [tops, spill]);
  }
  await p.setViewportSize({width:320, height:720});
  await p.selectOption(".sp-compose select","at");
  await p.fill(".sp-compose input","01:23");
  await send(p,"灯塔上有两只鸟");
  await p.waitForSelector(sealed);
  assert(!(await p.innerHTML(box)).includes("两只鸟"));
  assert((await p.innerText(sealed)).includes("01:23"));
  assert(await p.locator(sealed + " .sp-stamp > svg").evaluate(e => { const r = e.getBoundingClientRect(); return r.width === r.height && r.width >= 20; }), "封蜡是圆的");
  assert(await p.evaluate(() => document.querySelector(".sp-compose").hidden));
  await p.click('[data-act=spoiler-open]');
  await p.waitForSelector(open);
  assert((await p.innerText(open)).includes("两只鸟"));
  await send(p,"/spoiler +30s 下一班船");
  await p.waitForSelector(sealed);
  await send(p,"/spoiler end 再见");
  await p.waitForFunction(()=>document.querySelectorAll(".sp-card").length===3);
  const calls = await p.evaluate(()=>sent.filter(x=>x[0]==="room.spoiler").map(x=>x[1]));
  assert(calls.some(x=>x.op==="send" && x.at===83) && calls.some(x=>x.after===30) && calls.some(x=>x.end===true));
  assert(!await p.evaluate(()=>sent.some(x=>x[0]==="room.chat")));
  assert(await p.evaluate(()=>["#yqk-chat-form","#yqk-messages"].every(s=>document.querySelector(s).scrollWidth<=document.querySelector(s).clientWidth+1)));
});

test("打板后的公共时间与散场由后端拆封，重放密封包不覆盖已开内容", async t => {
  const p=await room(t);
  await p.evaluate(()=>{window.emitSeal=data=>eventIn("room.spoiler",{room_session:st.room.session,room_item_id:String(st.room.currentItemId),by:"<小橘>",id:"aa55bb66ee445566",at:42,opened:false,...data});emitSeal({text:"不可见的正文"});});
  await p.waitForSelector(sealed);
  assert(!(await p.innerHTML(box)).includes("不可见"));
  await p.evaluate(()=>{emitSeal({opened:true,text:"海边 <i>脚印</i>"});emitSeal({});});
  // 拆封的动画只演一次，聊天重画后不再演。
  assert.equal(await p.locator(open+".fresh").count(),1);
  await p.evaluate(()=>update({chat:[...st.room.chat]}));
  await p.locator('[data-tab="list"]').click();
  await p.locator('[data-tab="room"]').click();
  await p.waitForSelector(open);
  assert.equal(await p.locator(".fresh").count(),0);
  assert((await p.innerText(open)).includes("<i>脚印</i>"));
  assert.equal(await p.locator(open+" i").count(),0);
  await p.click(lock);
  await p.fill(input,"只写给上一部的草稿");
  await p.evaluate(()=>{update({current_id:777}); emitSeal({room_item_id:"888",opened:true,text:"错误影片"});});
  assert.equal(await p.locator(".sp-card").count(),0);
  assert.equal(await p.inputValue(input),"");
  assert.equal(await p.getAttribute(lock,"aria-pressed"),"false");
  await p.evaluate(()=>{emitSeal({id:"ffeeddccbbaa9988",at:null});update({active:false,connected:false});});
  assert.equal(await p.locator(".sp-card").count(),0);
});

test("旧房间和误输指令安全保留草稿，普通聊天仍可发", async t => {
  const p=await room(t);
  for(const raw of ["/spoiler 00:88 密封", "/SPOILER +0s 密封","/spoiler end "+"花".repeat(121),"/spoiler end <b>"]) {
    await send(p,raw);
    assert.equal(await p.inputValue(input),raw);
  }
  await p.evaluate(()=>update({spoiler:false}));
  assert.equal(await p.isVisible(lock),false);
  await send(p,"/spoiler 00:50 只给新房间");
  assert((await p.inputValue(input)).includes("只给新房间"));
  await send(p,"晚安");
  await p.waitForFunction(()=>sent.some(x=>x[0]==="room.chat"));
  assert.deepEqual(await p.evaluate(()=>sent.filter(x=>x[0]==="room.chat").map(x=>x[1].text)),["晚安"]);
});

test("房间实播到点后原地揭晓，不把正文混入普通消息", async t => {
  const p=await room(t,true);
  await send(p,"/spoiler 01:00 看夕阳");
  await p.waitForSelector(sealed);
  await p.evaluate(()=>YqkPreview.mock.request("control.seek",{mode:"absolute",scope:"room",pos:61}));
  await p.waitForSelector(open);
  assert((await p.innerText(open)).includes("看夕阳"));
  assert(!await p.evaluate(()=>st.room.chat.some(m=>m.text==="看夕阳")));
});
