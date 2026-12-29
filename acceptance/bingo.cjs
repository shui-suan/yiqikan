// node --test acceptance/bingo.cjs   只用预览房间，不开网络。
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
    args:["--disable-background-networking", "--disable-extensions", "--no-first-run"] });
});
after(async () => { await browser?.close(); });

const open = "[data-act=drawer-bingo]", start = "[data-bg=start]", stop = "[data-bg=stop]";
const cell = n => '[data-bg-cell="' + n + '"]';
async function room(t, narrow = false) {
  const p = await browser.newPage({ viewport:{width:narrow ? 300 : 1160, height:720},
    reducedMotion:narrow ? "reduce" : "no-preference" });
  const errors = [];
  p.setDefaultTimeout(3500);
  t.after(async () => { await p.close(); assert.deepEqual(errors, []); });
  p.on("pageerror", e => errors.push(e.message));
  await p.route(/^https?:/, r => { errors.push("不应访问网络"); return r.abort(); });
  await p.goto(pathToFileURL(path.resolve(__dirname, "../desktop/app/ui/preview.html")).href, { timeout:15000 });
  await p.click("[data-preset=room]");
  await p.addStyleTag({ content:".preview-ribbon { display: none }" });
  await p.evaluate(narrow => {
    const { mock, app } = YqkPreview, request = mock.request.bind(mock);
    if (narrow) mock.hostEvent("window.presentation", { role:"panel", player_visible:false, panel_visible:true, docked:"right" });
    window.st = app.getState();
    window.sent = [];
    window.update = data => mock.hostEvent("plugin.event", { plugin_id:"sync", name:"room.state", data });
    mock.request = (type, d) => {
      if (d?.action === "room.bingo") sent.push(d.args);
      return request(type, d);
    };
  }, narrow);
  await p.waitForFunction(() => st.room.active && st.room.party && st.room.currentItemId != null);
  assert.equal(await p.locator(".bg-grid").count(), 0);
  await p.click(open);
  await p.waitForSelector(".bg-grid");
  return p;
}

test("四套题库各抽九格，不重样，改格时保留草稿并拦截隐私和越界输入", async t => {
  const p = await room(t, true);
  const read = () => p.locator(".bg-word").allTextContents();
  for (const theme of ["daily", "drama", "horror", "anime"]) {
    await p.selectOption(".bg-theme", theme);
    const before = await read();
    assert.equal(new Set(before).size, 9);
    await p.click("[data-bg=shuffle]");
    const after = await read();
    assert.notDeepEqual(before, after);
    assert.equal(new Set(after).size, 9);
  }
  const before = await read(), tall = () => p.locator(".bg-cell").evaluateAll(all => all.map(e => Math.round(e.getBoundingClientRect().height)));
  const flat = await tall();
  await p.click("[data-bg=edit]");
  assert.deepEqual(await tall(), flat, "点改格子时格子不长高");
  for (const bad of ["", "星".repeat(17), "第一行\n第二行", "<img>", "https://a.b", "abc／d", "口令", "123456789", before[1]]) {
    await p.fill(cell(0), bad);
    assert(await p.isDisabled(start), bad);
  }
  const good = "星".repeat(16);
  await p.fill(cell(0), good);
  assert(await p.locator(cell(0)).evaluate(e => e.scrollHeight <= e.clientHeight), "十六个字都露在外面");
  await p.evaluate(() => update({ active:true }));
  assert.equal(await p.inputValue(cell(0)), good);
  await p.click("[data-bg=edit]");
  assert.deepEqual(await read(), [good, ...before.slice(1)]);
  await p.click(start);
  await p.waitForSelector(".bg-grid.live");
  assert(await p.evaluate(() => sent.length === 1 && sent[0].theme === "anime" &&
    sent[0].room_session === st.room.session && sent[0].room_item_id === String(st.room.currentItemId)));
  assert(await p.evaluate(() => [".bg-body", ".bg-grid", ".bg-peer", ".bg-cell"].every(s => {
    const el = document.querySelector(s);
    return el.scrollWidth <= el.clientWidth + 1;
  })));
});

test("看见朋友进度，三连盖章和撤销只认房间快照，收起后再打开继续玩", async t => {
  const p = await room(t);
  await p.click(start);
  await p.waitForSelector(".bg-grid.live");
  for (const i of [0, 4, 8]) {
    await p.click(cell(i));
    await p.waitForSelector(cell(i) + '[aria-pressed=true]');
  }
  assert.match(await p.innerText(".bg-win"), /BINGO/);
  assert.equal(await p.locator(".bg-cell.linked").count(), 3);
  assert.ok(await p.locator(".bg-cell.linked").evaluateAll(els => els.every(el =>
    getComputedStyle(el, "::before").color === getComputedStyle(el).color)), "连线格的序号不能比字更淡");
  assert.equal(await p.locator(".bg-peer").count(), 2);
  await p.click(".yqk-bingo [data-act=drawer-close]");
  await p.click(open);
  await p.waitForSelector(".bg-win");
  await p.click(cell(4));
  await p.waitForSelector(cell(4) + "[aria-pressed=false]");
  assert.equal(await p.locator(".bg-win").count(), 0);
  await p.click(stop);
  assert.equal(await p.locator(".bg-grid.live").count(), 1);
  await p.click(stop);
  await p.waitForSelector(start);
  assert.equal(await p.locator(".bg-peer").count(), 0);
  assert.deepEqual(await p.evaluate(() => sent.map(c => c.op)), ["start", "mark", "mark", "mark", "mark", "stop"]);
});

test("横竖斜八种连线、重复包、只读权限和换片清场", async t => {
  const p = await room(t, true);
  const result = await p.evaluate(() => {
    const cells = Array.from({length:9}, (_, i) => "狗血桥段" + i);
    const b = { id:"f".repeat(16), by:"<朋友>", theme:"drama", cells, players:[] };
    const post = (mask, lines) => {
      b.players = [{ name:st.room.me, mask, lines }, { name:b.by, mask:7, lines:1 }];
      update({ is_host:false, hosting:false, bingo:structuredClone(b) });
    };
    post(0, 0);
    const wins = [];
    for (const m of [7,56,448,73,146,292,273,84,511]) {
      post(m, m === 511 ? 8 : 1);
      wins.push(document.querySelectorAll(".bg-cell.linked").length);
      post(0, 0);
    }
    return wins;
  });
  assert.deepEqual(result, [3,3,3,3,3,3,3,3,9]);
  assert.equal(await p.isVisible(stop), false);
  assert.equal(await p.innerText(".bg-peer.winner .bg-name"), "<朋友>");
  assert.equal(await p.locator(".bg-cell[aria-pressed=true]").count(), 0);
  await p.evaluate(() => update({current_id:"new-film", bingo:null}));
  assert.equal(await p.locator(".bg-grid.live").count(), 0);
  assert.equal(await p.evaluate(() => sent.length), 0);
});

test("拟音只在已有成员新连线时响一次，重放快照、跨局进场和老端静默", async t => {
  const p = await room(t);
  await p.click(".yqk-bingo [data-act=drawer-close]");
  const events = await p.evaluate(() => {
    const heard = [], sound = YqkBingo.sound;
    YqkBingo.sound = room => sound(room, {play:kind => heard.push(kind)});
    const b = { theme:"daily", id:"a".repeat(16), by:st.room.me, cells:Array.from({length:9}, (_, i) => "小事" + i) };
    const sync = (mask, lines) => {
      const players = [st.room.me, "另一人"].map(name => ({name, mask, lines}));
      update({bingo:{...b, players}});
    };
    sync(0, 0); sync(7, 1); sync(7, 1);
    b.id = "b".repeat(16);
    sync(63, 2); sync(63, 2);
    update({party:false,bingo:null});
    sync(511, 8);
    YqkBingo.sound = sound;
    return heard;
  });
  assert.deepEqual(events, ["bingo"]);
  assert.equal(await p.locator(open).count(), 0);
});
