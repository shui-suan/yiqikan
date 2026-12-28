// Exercise the real panel and MV3 worker in an isolated headless browser.
// All web pages and Native Messaging responses are fixtures. No registration.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test } = require("node:test");
const { chromium } = require(require.resolve("playwright-core", {
  paths: [__dirname, path.join(os.tmpdir(), "yiqikan-ui-gpt-playwright")],
}));

function fakePort() {
  self.requests = [];
  self.scenario = "connected";
  chrome.runtime.connectNative = () => {
    if (self.scenario === "missing") throw new Error("No host installed");
    const event = () => ({ addListener(fn) { this.notify = fn; } });
    const onMessage = event();
    return {
      onMessage, onDisconnect: event(), disconnect() {},
      postMessage(req) {
        self.requests.push(req);
        const standby = self.scenario === "standby";
        const watching = { title: "海边的放映室", pos: 745, dur: 3180, paused: false };
        const queue = { items: [
          { id: "1", title: "海边的放映室", kind: "file", dur: 3180 },
          { id: "2", title: "B站 · BV17Ky6zqETA P1", source_hint: "Bilibili", start_pos: 210 },
        ] };
        const ui = { connected: !standby, room_session: "test-room", room: "周五放映厅", can_control: self.scenario !== "guest" };
        const snapshot = { playback: watching, queue, current_id: "1", plugins: [
          { plugin_id: "sync", enabled: true, name: "同步房间", ui },
          { plugin_id: "danmaku", enabled: false, name: "B站弹幕" },
        ] };
        const data = req.type === "hello" ? { mode: standby ? "standby" : "live", snapshot }
          : req.type === "browser.series.tabs" ? { submitted: req.payload.urls.length } : {};
        queueMicrotask(() => onMessage.notify({ kind: "res", id: req.id, ok: true, data }));
      },
    };
  };
}

const inChrome = process.env.YQK_PANEL_BROWSER === "chrome";
test("无窗 " + (inChrome ? "Chrome" : "Edge") + " 加载扩展，核对真实标签过滤、主题持久化、勾选顺序和连接诊断", { timeout: 60000 }, async t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "yiqikan-tabs-"));
  const ext = path.join(dir, "extension");
  let context;
  t.after(async () => {
    await context?.close();
    assert.equal(path.dirname(fs.realpathSync(dir)), fs.realpathSync(os.tmpdir()));
    assert.match(path.basename(dir), /^yiqikan-tabs-[a-zA-Z0-9]{6}$/);
    fs.rmSync(dir, { recursive: true, force: true, maxRetries: 3 });
  });
  fs.cpSync(process.env.YQK_EXTENSION || path.resolve(__dirname, "../extension"), ext, { recursive: true });
  const manifestPath = path.join(ext, "manifest.json");
  const mf = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
  // Even if a worker restarts, the test extension cannot call a registered host.
  delete mf.key;
  mf.permissions = mf.permissions.filter(p => p !== "nativeMessaging");
  fs.writeFileSync(manifestPath, JSON.stringify(mf));
  context = await chromium.launchPersistentContext("", {
    channel: inChrome ? "chrome" : "msedge", headless: true, locale: "zh-CN", viewport: { width: 376, height: 1060 },
    ignoreDefaultArgs: ["--disable-extensions"],
    args: ["--disable-background-networking", "--no-first-run", "--no-default-browser-check", "--disable-gpu",
      ...(inChrome ? ["--enable-unsafe-extension-debugging"] : ["--disable-features=DisableLoadExtensionCommandLineSwitch",
        "--disable-extensions-except=" + ext, "--load-extension=" + ext])],
  });
  // Chrome ignores --load-extension. Only load our test copy over the
  // private Playwright pipe, in the fresh empty profile created above.
  if (inChrome) {
    const session = await context.browser().newBrowserCDPSession();
    try { await session.send("Extensions.loadUnpacked", { path: ext }); }
    finally { await session.detach(); }
  }
  context.setDefaultTimeout(5000);
  const errors = [];
  context.on("page", p => p.on("pageerror", e => errors.push(e.message)));
  await context.route(/^https?:/, route => route.fulfill({ contentType: "text/html", body: "<title>private</title>" }));
  const bg = context.serviceWorkers()[0] || await context.waitForEvent("serviceworker");
  await bg.evaluate(fakePort);
  const bv = "https://www.bilibili.com/video/BV17Ky6zqETA/";
  const yt = "https://www.youtube.com/watch?v=abcdefghijk";
  const live = "https://live.bilibili.com/54618";
  const replay = "https://www.twitch.tv/videos/126851";
  const channel = "https://www.youtube.com/@%E7%8C%AB/live";
  const sites = [bv + "?p=2&t=77&token=private", yt + "&list=PLabcdefghijklmnop&si=private", live,
    replay, channel + "/?token=private", "https://youtu.be/abcdefghijk", "https://www.youtube.com/playlist?list=PLabcdefghijklmnop",
    "https://example.org/private", "https://www.twitch.tv/settings", "https://live.bilibili.com.evil/1234"];
  const tabs = [];
  for (const url of sites) {
    const tab = await context.newPage();
    tabs.push(tab);
    await tab.goto(url);
  }
  const p = await context.newPage();
  const capture = async name => {
    assert.equal(await p.evaluate(() => Array.from(document.querySelectorAll("main, body, header, section"))
      .every(el => el.scrollWidth <= el.clientWidth)), true, name + " 横向溢出");
    if (!process.env.YQK_PANEL_QA) return;
    const out = path.resolve(process.env.YQK_PANEL_QA);
    fs.mkdirSync(out, { recursive: true });
    await p.screenshot({ path: path.join(out, name + ".png") });
  };
  const theme = color => p.waitForSelector('html[data-theme="' + color + '"]');
  await p.emulateMedia({ colorScheme: "dark" });
  await p.goto(new URL("sidepanel.html", bg.url()).href);
  await theme("dark");
  await p.emulateMedia({ colorScheme: "light" });
  await theme("light");
  await p.waitForSelector("#status-dot.connected");
  await p.click("#btn-collect");
  const boxes = p.locator("#series-list input");
  await boxes.first().waitFor();
  assert.equal(await boxes.count(), 5);
  assert.equal(await p.isDisabled("#btn-series-queue"), true);
  for (const index of [4, 0, 1]) await boxes.nth(index).check();
  assert.doesNotMatch(await p.textContent("body"), /private|cookie|token=/i);
  await p.click("#theme-light");
  await capture("01-light-collection");
  await p.click("#theme-dark");
  await theme("dark");
  await capture("02-dark-collection");
  await p.click("#btn-series-room");
  await p.waitForSelector("#series-preview[hidden]", { state: "attached" });
  const requests = await bg.evaluate(() => self.requests);
  assert.deepEqual(requests.map(req => req.type), ["hello", "subscribe", "browser.series.tabs"]);
  assert.deepEqual(requests.at(-1).payload, { urls: [bv + "?p=2", yt, channel], room_session: "test-room" });
  await p.reload();
  await theme("dark");
  await p.click("#theme-auto");
  await theme("light");
  await p.setViewportSize({ width: 320, height: 760 });
  await p.click("#btn-collect");
  await p.check("#series-all");
  await tabs[0].goto(bv + "?p=4");
  await p.click("#btn-series-queue");
  await p.waitForFunction(() => document.querySelector("#toast").textContent.includes("整批未发送"));
  await p.click("#btn-refresh-tabs");
  await p.check("#series-all");
  await p.click("#btn-series-queue");
  await p.waitForSelector("#series-preview[hidden]", { state: "attached" });
  const added = await bg.evaluate(() => self.requests.filter(req => req.type === "queue.add"));
  assert.equal(added.length, 1);
  assert.equal(added[0].payload.select, false);
  assert.deepEqual(added[0].payload.items.map(item => item.input), [bv + "?p=4", yt, live, replay, channel]);
  assert.doesNotMatch(JSON.stringify(added), /private|cookie|token=|start_pos/i);
  await bg.evaluate(() => { self.scenario = "guest"; });
  await p.click("#btn-reconnect");
  await p.waitForFunction(() => document.querySelector("#room-hint").textContent.includes("仅房主"));
  await p.click("#btn-collect");
  await boxes.first().check();
  assert.equal(await p.isDisabled("#btn-series-room"), false);
  assert.equal(await p.isDisabled("#btn-toggle-pause"), true);
  await p.waitForSelector("#toast", { state: "hidden", timeout: 6000 });
  await capture("04-guest");
  await p.click("#btn-current");
  for (const state of ["standby", "missing"]) {
    await bg.evaluate(value => { self.scenario = value; }, state);
    await p.click("#btn-reconnect");
    await p.waitForSelector("#status-dot." + state);
    await p.waitForSelector("#diagnosis");
    await p.waitForSelector("#toast", { state: "hidden", timeout: 6000 });
    await capture("03-" + state);
  }
  assert.deepEqual(errors, []);
});
