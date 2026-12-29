// node --test acceptance/roll.cjs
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
const winner = p => p.locator(".yqk-roll").getAttribute("data-id");
async function draw(p) {
  await button(p, "queue-roll").click();
  await p.locator(".yqk-roll-title").waitFor();
  return winner(p);
}
async function roomPage(t) {
  const p = await open(t, "room");
  await p.evaluate(async () => {
    for (const id of ["1", "2"]) await mock.request("plugin.call", {
      plugin_id: "sync", action: "room.add",
      args: { room_session: st.room.session, input: "https://video" + id + ".example.org/movie" }
    });
    YqkPreview.app.openBrowse();
  });
  await button(p, "list-room").click();
  return p;
}
test("个人抽签只抽未播，连续两次不重复，确认排片才改顺序", async t => {
  const p = await open(t, "solo");
  const [a,b,c] = await p.evaluate(() => ids());
  const first = await draw(p);
  assert([a,c].includes(first));
  await button(p, "roll-again").click();
  assert.notEqual(await winner(p), first);
  assert.deepEqual(await p.evaluate(() => [ids(),st.playback.item_id]), [[a,b,c],b]);
  if (await winner(p) === c) {
    assert(await button(p, "roll-next").isDisabled());
    await button(p, "roll-again").click();
  }
  assert.equal(await winner(p), a);
  await button(p, "roll-next").click();
  await p.waitForFunction(id => ids()[1] === id, a);
  assert.deepEqual(await p.evaluate(() => [ids(),st.playback.item_id]), [[b,a,c],b]);
});
test("待看片不足两部时隐藏，选中后可立即播放；长片名按纯文本呈现", async t => {
  const p = await open(t, "home-resume");
  await p.evaluate(async () => {
    const q = st.queue.items.map((x,i)=>({...x,played:i>0}));
    mock.setLocal({queue:q});
    await YqkPreview.app.refresh();
  });
  assert.equal(await button(p, "queue-roll").count(), 0);
  await p.evaluate(async () => {
    mock.setLocal({queue:st.queue.items.map((x,i)=>({...x,played:i===0,title:"<i>今晚的电影</i>" + "海".repeat(45)}))});
    await YqkPreview.app.refresh();
  });
  const id = await draw(p);
  assert.notEqual(id, await p.evaluate(() => ids()[0]));
  assert((await p.locator(".yqk-roll-title").textContent()).includes("<i>"));
  assert.equal(await p.locator(".yqk-roll-title i").count(),0);
  await button(p,"roll-play").click();
  await p.waitForFunction(id => st.playback.loaded && st.playback.item_id === id, id);
});
test("跨页抽签能抽到末页，已过期确认不能误操作", async t => {
  const p = await open(t,"home-resume");
  await p.evaluate(async () => {
    const q = Array.from({length:300}, (_,i)=>({...st.queue.items[0],id:"id"+i,title:"第"+i+"集",played:i<298}));
    mock.setLocal({queue:q});
    await YqkPreview.app.refresh();
  });
  assert.equal(await p.evaluate(() => ids().length),50);
  const first = await draw(p);
  await button(p,"roll-again").click();
  assert.deepEqual([first, await winner(p)].sort(),["id298","id299"]);
  await p.evaluate(() => mock.request("queue.move", {id:ids()[0],to:55}));
  await p.locator("#yqk-drawer").filter({hasText:"片单或正在播放的影片变了"}).waitFor();
  assert.equal(await button(p,"roll-play").count(),0);
});
test("无控权允许抽签与重抽，动态禁用播放和排片，换房作废",async t => {
  const p=await roomPage(t);
  const initial=await p.evaluate(()=>st.room.playlist.map(x=>x.id));
  assert.notEqual(await draw(p),initial[0]);
  assert(await button(p,"roll-play").isEnabled());
  await p.evaluate(()=>room({can_control:false}));
  assert(await button(p,"roll-play").isDisabled());
  assert(await button(p,"roll-next").isDisabled());
  const first=await winner(p);
  await button(p,"roll-again").click();
  assert.notEqual(await winner(p),first);
  assert.deepEqual(await p.evaluate(()=>st.room.playlist.map(x=>x.id)),initial);
  await p.evaluate(()=>room({room_session:"changed",can_control:true}));
  assert.equal(await button(p,"roll-play").count(),0);
});
test("房间抽签复用排到下一部和同步播放，不改个人片单",async t=>{
  const p=await roomPage(t);
  const initial=await p.evaluate(()=>ids());
  const [a,b,c]=await p.evaluate(()=>st.room.playlist.map(x=>x.id));
  if(await draw(p)===b)await button(p,"roll-again").click();
  assert.equal(await winner(p),c);
  await button(p,"roll-next").click();
  await p.waitForFunction(id=>st.room.playlist[1].id===id,c);
  assert.deepEqual(await p.evaluate(()=>[st.room.currentItemId,ids()]),[a,initial]);
  const picked=await draw(p);
  await button(p,"roll-play").click();
  await p.waitForFunction(id=>st.room.currentItemId===id,picked);
  assert.deepEqual(await p.evaluate(()=>ids()),initial);
});
