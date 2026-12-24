// node tools/bench_explode.cjs [ac70c40]
// 可选参数是本地对照提交。只替换特效模块，统一在无窗口 Edge 预览相同片单。
// taskMs 与 styleMs 是每次指针更新的渲染主线程耗时，后者包含在前者中。不是显卡帧率。
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require(require.resolve("playwright-core", {
  paths: [__dirname, path.join(process.env.TEMP || ".", "yiqikan-ui-gpt-playwright")],
}));
const repo = path.resolve(__dirname, "..");
const preview = pathToFileURL(path.join(repo, "desktop/app/ui/preview.html")).href;
const baseline = process.argv[2];
const frames = 48;
const effects = ["burst", "slash", "glass", "hole", "scan", "flip"];

async function measure(browser, effect, revision) {
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, reducedMotion: "no-preference" });
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Performance.enable");
  const metrics = async () => Object.fromEntries((await cdp.send("Performance.getMetrics")).metrics.map(m => [m.name, m.value]));
  const memory = async () => {
    await cdp.send("HeapProfiler.collectGarbage");
    await cdp.send("HeapProfiler.collectGarbage");
    const { nodes } = await cdp.send("Memory.getDOMCounters");
    const { usedSize, embedderHeapUsedSize } = await cdp.send("Runtime.getHeapUsage");
    return { nodes, bytes: usedSize + embedderHeapUsedSize };
  };
  // 固定同一组随机切片。每次使用新页面，不读取正在使用的播放器数据。
  await page.addInitScript(() => {
    let seed = 483;
    Math.random = () => (seed = seed * 16807 % 2147483647) / 2147483647;
  });
  await page.route(/^https?:/, route => route.abort());
  if (revision) {
    await page.route(/\/ui\/explode(-fx)?\.(js|css)$/, route => {
      const file = path.basename(route.request().url());
      const body = execFileSync("git", ["show", revision + ":desktop/app/ui/" + file], { cwd: repo });
      return route.fulfill({ body, contentType: file.endsWith(".js") ? "application/javascript" : "text/css" });
    });
  }
  await page.goto(preview);
  await page.waitForSelector("#yqk-chat-input");
  await page.click("[data-preset=solo]");
  await page.waitForSelector("#yqk-deck-title");
  await page.evaluate(id => {
    localStorage.setItem("yqk.boom.fx", id);
    const row = document.querySelector("#yqk-shell .yqk-row");
    for (let i = 0; i < 30; i++) row.parentElement.append(row.cloneNode(true));
    for (let el = row.parentElement; el; el = el.parentElement) {
      if (el.scrollHeight > el.clientHeight + 40) { el.scrollTop = 57; break; }
    }
  }, effect);
  await page.waitForTimeout(250);
  const box = await page.locator("#yqk-deck-title").boundingBox();
  const start = await memory();
  await page.mouse.click(box.x + 5, box.y + 5, { button: "middle" });
  await page.waitForFunction(id => !!document.querySelector(".yqk-boom.ready.fx-" + id), effect);
  await page.waitForTimeout(400);
  const before = await metrics();
  await page.evaluate(count => new Promise(done => {
    const root = document.querySelector(".yqk-boom");
    const card = root.querySelector(".boom-card"), at = card.getBoundingClientRect();
    window.layerRef = new WeakRef(root);
    let i = 0;
    function move() {
      if (i === count) return done();
      const e = new PointerEvent("pointermove", { bubbles: true,
        clientX: at.x + 12 + (at.width - 24) * i / count, clientY: at.y + at.height / 2 });
      window.eventRef = new WeakRef(e);
      card.dispatchEvent(e);
      i++;
      requestAnimationFrame(move);
    }
    requestAnimationFrame(move);
  }), frames);
  const after = await metrics();
  const perFrame = key => +((after[key] - before[key]) * 1000 / frames).toFixed(2);
  await page.keyboard.press("Escape");
  await page.waitForFunction(() => !document.querySelector(".yqk-boom"));
  // 倒放的超时保护为 1200ms，待其结束后再区分延迟清理与强引用。
  await page.waitForTimeout(1400);
  const end = await memory();
  const kept = await page.evaluate(() => ({ event: !!eventRef.deref(), layer: !!layerRef.deref() }));
  await page.close();
  console.log(JSON.stringify({ effect, revision: revision || "working", taskMs: perFrame("TaskDuration"),
    styleMs: perFrame("RecalcStyleDuration"), extraNodes: end.nodes - start.nodes,
    heapDeltaKiB: Math.round((end.bytes - start.bytes) / 1024), kept }));
  if (!revision) assert.deepEqual(kept, { event: false, layer: false }, effect + " 关闭后仍保留事件或拆解层");
}

(async () => {
  if (baseline) assert.match(baseline, /^[0-9a-f]{7,40}$/i);
  const browser = await chromium.launch({ channel: "msedge", headless: true,
    args: ["--disable-background-networking", "--disable-extensions", "--no-first-run"] });
  try {
    for (const id of effects) {
      if (baseline) await measure(browser, id, baseline);
      await measure(browser, id);
    }
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
