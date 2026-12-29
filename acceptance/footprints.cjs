// node --test acceptance/footprints.cjs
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

async function watch(t, preset = "room") {
  const p = await browser.newPage({ viewport: { width: 1100, height: 680 }, reducedMotion: "reduce" });
  const errors = [];
  p.setDefaultTimeout(4000);
  t.after(async () => { await p.close(); assert.deepEqual(errors, []); });
  p.on("pageerror", e => errors.push(e.message));
  await p.route(/^https?:/, r => { errors.push("不应访问网络"); return r.abort(); });
  await p.goto(pathToFileURL(path.resolve(__dirname, "../desktop/app/ui/preview.html")).href, {timeout: 15000});
  await p.locator('[data-preset="' + preset + '"]').click();
  await p.addStyleTag({ content: ".preview-ribbon { display: none }" });
  await p.evaluate(() => {
    const { mock, app } = YqkPreview, request = mock.request.bind(mock);
    mock.setEngine("mpv");
    window.st = app.getState();
    window.seeks = []; window.previews = [];
    window.onRoom = (name, data) => mock.hostEvent("plugin.event", {plugin_id:"sync", name, data});
    window.pulse = (pos, extra) => onRoom("room.pulse", {
      by:"阿屿", room_session:st.room.session, resonance:true, peers:[st.room.me, "阿屿"], pos, ...extra
    });
    mock.request = (type, d) => {
      if (type === "control.seek") seeks.push(d);
      if (type === "playback.preview") previews.push(d.pos);
      return request(type, d);
    };
    mock.hostEvent("window.pointer", { active:true, bottom:true });
  });
  await p.waitForFunction(() => st.playback.loaded && st.playback.dur > 0 && !document.querySelector("#yqk-seek").disabled);
  return p;
}

const tick = kind => '.yqk-footprints i[data-kind="' + kind + '"]';
async function hover(p, kind, pos, n = 0) {
  const dot = p.locator(tick(kind)).nth(n);
  await dot.waitFor({state:"visible"});
  const box = await p.locator("#yqk-seek").boundingBox(), mark = await dot.boundingBox();
  const at = pos / await p.evaluate(() => st.playback.dur);
  const x = mark.x + 1, y = box.y + box.height/2;
  assert(Math.abs(x - (box.x + 5.5 + (box.width - 11) * at)) < .8);
  assert.equal(await p.evaluate(([x,y]) => document.elementFromPoint(x,y)?.id, [x,y]), "yqk-seek");
  await p.mouse.move(x, y);
  const text = await p.locator(".yqk-seek-tip").innerText();
  return { x, y, text };
}

test("同频落在打板后的本机时刻；点按精准回看，房主也不拖全房", async t => {
  const p = await watch(t);
  const pos = await p.evaluate(() => {
    const at = Math.floor(st.playback.dur * .35) + .25;
    onRoom("room.state", { source_offset: 2.5 });
    pulse(at, {room_session:"expired"});
    pulse(at, {resonance:false});
    pulse(Infinity);
    pulse(at);
    pulse(at);
    return at + 2.5;
  });
  const {x, y, text} = await hover(p, "beat", pos);
  assert.match(text, /和阿屿同频/);
  assert.match(text, /仅自己/);
  assert.equal(await p.locator(tick("beat")).count(), 1);
  await p.waitForFunction(() => previews.length);
  assert.equal(await p.evaluate(() => previews.at(-1)), Math.floor(pos));
  await p.mouse.click(x, y);
  await p.waitForFunction(() => seeks.length && !st.room.following);
  assert.deepEqual(await p.evaluate(() => seeks), [{pos, mode:"absolute", scope:"personal"}]);
  await p.evaluate(() => onRoom("room.state", {current_id:"next-film"}));
  assert.equal(await p.locator(tick("beat")).count(), 0);
});

test("陪看票只标触发秒数，偏移、卸票和键盘回看", async t => {
  const p = await watch(t);
  const pos = await p.evaluate(async () => {
    const {mock} = YqkPreview;
    const at = Math.floor(st.playback.dur * .7) + .125;
    mock.setReplay([{kind:"note", text:"还没解锁的留言", at:2, unlock_at:at},
      {kind:"quiz", at, text:"答案呢", options:["甲","乙"], answer:0, reveal_at:at+5}]);
    const {rev, entry} = await mock.request("replay.get", {entry:st.playback.entry});
    await mock.request("replay.offset", {entry, rev, offset:-2});
    return at - 2;
  });
  const {text} = await hover(p, "replay", pos);
  assert.match(text, /陪看票/);
  assert.doesNotMatch(text, /留言|答案/);
  assert.equal(await p.locator(tick("replay")).count(), 1);
  const direction = await p.evaluate(pos => st.playback.pos > pos ? "Left" : "Right", pos);
  await p.locator("#yqk-seek").press("Control+Arrow"+direction);
  assert.deepEqual(await p.evaluate(() => seeks), [{pos, mode:"absolute", scope:"personal"}]);
  await p.evaluate(() => YqkPreview.mock.hostEvent("replay.updated", {entry:st.playback.entry, rev:100, loaded:false}));
  assert.equal(await p.locator(tick("replay")).count(), 0);
});

test("高能与书签用纯文本，按住拖远不吸附也不拖全房", async t => {
  const p = await watch(t);
  const [a,b] = await p.evaluate(async () => {
    const {entry, dur} = st.playback;
    const a = Math.floor(dur * .18) + .25, b = Math.floor(dur * .63) + .5;
    await YqkPreview.mock.request("bookmark.add", {entry, pos:a, note:"<svg>字面量"});
    await YqkPreview.mock.request("bookmark.add", {entry, pos:b, highlight:true});
    return [a,b];
  });
  assert.match((await hover(p, "mark", a)).text, /<svg>字面量/);
  assert.equal(await p.locator(".yqk-seek-tip svg").count(), 0);
  const {x, y, text} = await hover(p, "hot", b);
  assert.match(text, /高能/);
  await p.mouse.down();
  await p.mouse.move(x - 60, y, {steps:4});
  await p.mouse.up();
  const [seek] = await p.evaluate(() => seeks);
  assert(seek.pos < b);
  assert.equal(seek.scope, "personal");
});

test("单人足迹和延迟陪看票重合只跳一次，跨片松手作废", async t => {
  const p = await watch(t, "solo");
  const pos = await p.evaluate(async () => {
    const {entry, dur} = st.playback, {mock} = YqkPreview;
    const pos = Math.round(dur * .47) + .125;
    await mock.request("control.pause");
    await mock.request("control.seek", {pos, mode:"absolute"});
    seeks.length = 0;
    await mock.request("bookmark.add", {entry, pos, highlight:true});
    mock.setReplay([{kind:"note", at:0, text:"秘密", unlock_at:pos}]);
    return pos;
  });
  const {x, y, text} = await hover(p, "hot", pos);
  assert.match(text, /高能 · 陪看票/);
  assert.doesNotMatch(text, /秘密/);
  await p.mouse.click(x, y);                       // 指针和原生滑块重合，不一定有 change
  await p.waitForFunction(() => seeks.length === 1);
  await p.mouse.down();
  await p.evaluate(() => YqkPreview.mock.hostEvent("playback.updated", {...st.playback, entry:st.playback.entry+1}));
  await p.mouse.up();
  await p.evaluate(() => new Promise(done => setTimeout(done, 20)));
  assert.deepEqual(await p.evaluate(() => seeks), [{pos, mode:"absolute"}]);
  assert.equal(await p.locator(tick("replay")).count(), 0);
});

test("同频只在个人进度，普通点击和公共轨保持原控制范围", async t => {
  const p = await watch(t);
  await p.evaluate(() => pulse(st.playback.dur * .37));
  const seek = await p.locator("#yqk-seek").boundingBox();
  await p.mouse.click(seek.x + seek.width * .65, seek.y + seek.height/2);
  await p.waitForFunction(() => seeks.length === 1);
  assert.equal(await p.evaluate(() => st.room.following), true);
  assert.equal(await p.evaluate(() => seeks[0].scope), undefined);
  await p.evaluate(async () => {
    await YqkPreview.mock.request("control.seek", {pos:st.playback.pos-1, mode:"absolute", scope:"personal"});
    seeks.length = 0;
  });
  const room = p.locator("#yqk-seek-public");
  await room.waitFor({state:"visible"});
  const box = await room.boundingBox(), x = box.x + 4.5 + (box.width - 9) * .37, y = box.y + box.height/2;
  await p.mouse.move(x, y);
  const label = await p.locator(".yqk-seek-tip").innerText();
  assert.doesNotMatch(label, /同频/);
  assert.match(label, /全房间/);
  await p.mouse.click(x, y);
  assert.equal(await p.evaluate(() => seeks[0].scope), "room");
});

test("窄窗暮夜两百个票点不截获指针，播放心跳不重画", async t => {
  const p = await watch(t, "solo");
  await p.setViewportSize({width:480, height:460});
  const pos = await p.evaluate(() => {
    document.documentElement.dataset.theme = "dark";
    const {mock} = YqkPreview;
    mock.hostEvent("window.presentation", {role:"player", player_visible:true, panel_visible:false});
    const events = Array.from({length:200}, (_, i) => ({kind:"note", text:"留到这时再说", at:Math.floor(st.playback.dur*(i+.5)/200)}));
    mock.setReplay(events);
    mock.hostEvent("window.pointer", {active:true,bottom:true});
    return events[100].at;
  });
  assert.equal(await p.locator(tick("replay")).count(), 200);
  const redraws = await p.evaluate(() => {
    const observer = new MutationObserver(() => {});
    observer.observe(document.querySelector(".yqk-dots"), {subtree:true, attributes:true, childList:true});
    for (let i=0; i<10; i++) YqkPreview.mock.hostEvent("playback.updated", {...st.playback,pos:i+1});
    const count = observer.takeRecords().length;
    observer.disconnect();
    return count;
  });
  assert.equal(redraws, 0);
  assert.match((await hover(p, "replay", pos, 100)).text, /陪看票/);
  const tip = await p.locator(".yqk-seek-tip").boundingBox();
  assert(tip.x >= 0 && tip.x + tip.width <= 480);
});
