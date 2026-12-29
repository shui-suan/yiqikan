/* node --test acceptance/laser.cjs
 * 后台 Edge。用正式放映窗的 Q 入口和正式画布，模拟 mpv 含黑边的画框及迟到的透明层。 */
const { test, before, after } = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require(require.resolve("playwright-core", {
  paths: [__dirname, path.join(process.env.TEMP || ".", "yiqikan-ui-gpt-playwright")],
}));
let browser;
before(async () => {
  browser = await chromium.launch({ channel: "msedge", headless: true, args: ["--disable-background-networking", "--disable-extensions"] });
});
after(async () => { await browser?.close(); });

async function open(t) {
  const p = await browser.newPage({ viewport: { width: 1220, height: 721 }, reducedMotion: "reduce" });
  const errors = [];
  p.on("pageerror", e => errors.push(e.message));
  t.after(async () => { await p.close(); assert.deepEqual(errors, []); });
  p.setDefaultTimeout(5000);
  await p.addInitScript(() => localStorage.setItem("yqk.hall", JSON.stringify({ room: "off", told: true, met: true })));
  await p.goto(pathToFileURL(path.join(__dirname, "../desktop/app/ui/preview.html")).href + "#hall", { timeout: 15000 });
  await p.waitForFunction(() => window.YqkPreview?.app.hall?.view === "off" && YqkPreview.app.getState().room.laser);
  await p.evaluate(() => {
    const { app, mock } = YqkPreview, ask = mock.request;
    window.st = app.getState();
    window.slot = document.querySelector("#video-slot");
    window.send = (data = {}, name = "room.laser") => mock.hostEvent("plugin.event", {
      plugin_id: "sync", name, data: { by: st.room.members.find(m => !m.me).name,
        room_session: st.room.session, room_item_id: st.room.currentItemId, op: "move", pts: [[.25,.5]], ...data },
    });
    window.sent = [];
    mock.request = (type, d) => {
      if (d?.action === "room.laser") { sent.push(d.args); return Promise.resolve({ sent: true }); }
      return ask.call(mock, type, d);
    };
    window.canvas = () => document.querySelector(".yqk-laser");
    window.track = (u, v) => {
      const b = slot.getBoundingClientRect();
      mock.hostEvent("window.track", { x: (b.left + u * b.width) / innerWidth, y: (b.top + v * b.height) / innerHeight });
    };
  });
  return p;
}

test("激光笔 · 同一内容跨宽高比、负边距及不同起点，黑边与画外不能发点", async t => {
  const p = await open(t);
  assert.deepEqual(await p.evaluate(() => {
    const { point, geometry } = YqkLaser;
    const r = { left: 30, top: 25, width: 1000, height: 500 };
    const fit = rect => geometry(r, rect, 4 / 3);
    return [
      point(fit(), { x: 50, y: 180 }),
      point(fit(), { x: 530, y: 275 }),
      point(fit("0,0.1,1,0.8"), { x: 280, y: 275 }),
      point(fit("0.1,0,0.8,1"), { x: 330, y: 275 }),
      point(fit("-0.5,0,2,1"), { x: 30, y: 275 }),
      point(fit("-0.5,0,2,1"), { x: 27, y: 275 }),
      point(fit("0,0.1,1,0.8"), { x: 280, y: 50 }),
      point(geometry({ ...r, width: 0 }, "", 1), { x: 30, y: 25 }),
    ];
  }), [null, [.5,.5], [.25,.5], [.25,.5], [.25,.5], null, null, null]);
});

test("激光笔 · 关掉放映厅按住 Q，按影片投影，松手和失焦停止跟踪，不挪画面", async t => {
  const p = await open(t);
  const slot = p.locator("#video-slot"), old = await slot.boundingBox();
  await p.evaluate(() => {
    track(.4,.5);
    YqkPreview.mock.hostEvent("playback.updated", { ...st.playback, video_rect: "0.2,0,0.8,1" });
  });
  await p.keyboard.down("q");
  await p.waitForFunction(() => canvas()?.dataset.pens === "1");
  assert.deepEqual(await p.evaluate(() => sent[0].pts), [[.25,.5]]);
  await p.evaluate(() => { for (let i = 0; i < 70; i++) track(.41 + i / 200,.42); });
  await p.waitForFunction(() => sent.length > 1);
  assert.ok(await p.evaluate(() => sent.every(m => m.pts.length > 0 && m.pts.length <= 12 &&
    m.room_session === st.room.session && m.room_item_id === st.room.currentItemId)));
  assert.deepEqual(await slot.boundingBox(), old);
  await p.keyboard.up("q");
  await p.waitForFunction(() => sent.at(-1)?.op === "end" && canvas().hidden && !document.querySelector(".laser-pen"));
  await p.keyboard.down("q");
  await p.waitForFunction(() => !!document.querySelector(".laser-pen"));
  await p.evaluate(() => window.dispatchEvent(new Event("blur")));
  await p.waitForFunction(() => canvas().hidden && !document.querySelector(".laser-pen"));
  await p.keyboard.up("q");
});

test("激光笔 · 拒绝过期、越界、自己的回声和陌生人，断线丢尾两秒熄灭", async t => {
  const p = await open(t);
  await p.evaluate(() => {
    for (const m of [{ room_session: "old" }, { room_item_id: "old" }, { by: st.room.me }, { by: "unknown" },
      { pts: [[2,0]] }, { pts: [[.1, NaN]] }, { pts: Array(13).fill([0,0]) }]) send(m);
  });
  assert.equal(await p.evaluate(() => !!canvas()), false);
  await p.evaluate(() => { st.playback.video_rect = "0.2,0,0.8,1"; send(); });
  await p.waitForFunction(() => canvas()?.dataset.pens === "1");
  assert.ok(await p.evaluate(() => {
    const c = canvas();
    return c.getContext("2d").getImageData(.4*c.width,.5*c.height,1,1).data[3] > 100 && getComputedStyle(c).pointerEvents === "none";
  }));
  await p.waitForFunction(() => canvas().hidden, null, { timeout: 3800 });
  await p.evaluate(() => send({ a: "point", from: st.room.members.find(m => !m.me).name, on: true }, "room.act"));
  await p.waitForFunction(() => !canvas().hidden);
  await p.evaluate(() => { st.room.following = false; YqkPreview.app.hall.update(); });
  await p.waitForFunction(() => canvas().hidden);
  await p.keyboard.press("q");
  assert.equal(await p.evaluate(() => sent.length), 0);
});

test("激光笔 · 透明层冷启动只唤起一次，连发与松手、心跳按序到达", async t => {
  const p = await open(t);
  await p.evaluate(() => {
    const { app, mock } = YqkPreview, ask = mock.request;
    const line = window.fakeLayer = new BroadcastChannel("yqk.hall");
    window.arrived = [];
    window.opens = 0;
    line.onmessage = ({ data }) => {
      if (data.t === "who") line.postMessage({ t: "hello" });
      if (["pulse", "laser", "dub"].includes(data.t)) arrived.push(data.end ? "end" : data.t);
    };
    mock.hall = "layer";
    mock.request = (type, d) => {
      if (type !== "window.hall") return ask(type, d);
      opens++;
      return new Promise(ok => setTimeout(() => ok({ layer: true, fresh: true }), 120));
    };
    send(); app.hall.lend({ t: "pulse" }); app.hall.lend({ t: "dub" }); send(); send({ op: "end", pts: undefined });
  });
  await p.waitForFunction(() => arrived.includes("end"));
  assert.deepEqual(await p.evaluate(() => [opens, arrived]), [1, ["laser", "pulse", "dub", "laser", "end"]]);
});
