// node --test acceptance/recap.cjs。离线预览页，拦下复制请求，不读写系统剪贴板。
const assert = require("node:assert/strict");
const { test, before, after } = require("node:test");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require(require.resolve("playwright-core", {
  paths: [__dirname, path.join(process.env.TEMP || ".", "yiqikan-ui-gpt-playwright")],
}));
const preview = pathToFileURL(path.resolve(__dirname, "../desktop/app/ui/preview.html")).href;
let browser;
before(async () => {
  browser = await chromium.launch({ channel: "msedge", headless: true,
    args: ["--disable-background-networking", "--disable-extensions", "--no-first-run"] });
});
after(async () => { await browser?.close(); });

const press = (p, op, id) => p.locator(`#yqk-diary [data-act="diary-${op}"]${id ? `[data-id="${id}"]` : ""}`).click();
const box = "#yqk-diary";
async function screen(t, width, legacy = false) {
  const p = await browser.newPage({ viewport: { width, height: 730 }, locale: "zh-CN", reducedMotion: "reduce" }), errors = [];
  p.setDefaultTimeout(5000);
  t.after(async () => { await p.close(); assert.deepEqual(errors, []); });
  p.on("pageerror", e => errors.push(e.message));
  await p.route(/^https?:/, route => { errors.push("不应访问网络"); return route.abort(); });
  await p.goto(preview);
  await p.locator('[data-preset="solo"]').click();
  await p.addStyleTag({ content: ".preview-ribbon { display: none }" });
  await p.evaluate(width => {
    const { mock } = YqkPreview, request = mock.request.bind(mock);
    mock.setEngine("mpv");
    window.copies = []; window.reviews = [];
    mock.request = async (type, args) => {
      if (type === "window.copy_text") { copies.push(args.text); return { copied: true }; }
      if (type === "diary.recap") {
        reviews.push(args);
        if (window.reply) return reply(args);
      }
      return request(type, args);
    };
    mock.hostEvent("window.presentation", { role: width < 620 ? "panel" : "player", docked: "right", player_visible: width >= 620, panel_visible: true, wide: true });
  }, width);
  await p.waitForFunction(() => YqkPreview.app.getState().player?.capabilities?.diary);
  await p.evaluate(legacy => {
    const state = YqkPreview.app.getState();
    if (legacy) delete state.player.capabilities.diary_recap;
    const button = document.createElement("button");
    button.dataset.act = "diary-show";
    document.getElementById("yqk-shell").append(button);
    button.click(); button.remove();
  }, legacy);
  await p.waitForSelector(".dy-day.has");
  return p;
}
async function checkView(p, theme, name) {
  await p.evaluate(t => { document.documentElement.dataset.theme = t; }, theme);
  const card = p.locator(".dy-recap");
  await card.waitFor();
  assert(await p.locator(box).evaluate(el => [el, ...el.querySelectorAll(".dy-bar,.dy-body,.dy-recap,.dy-ops")].every(x => x.clientWidth >= x.scrollWidth)), "票夹没有横向溢出");
  if (process.env.YQK_RECAP_SHOTS) await p.locator(box).screenshot({ path: path.join(process.env.YQK_RECAP_SHOTS, name + "-模拟.png"), animations: "disabled" });
}

test("月度按选中的月份，年度取同年，回到原月份且不会启动播放", async t => {
  const p = await screen(t, 1060);
  const paused = () => p.evaluate(() => YqkPreview.app.getState().playback.paused), before = await paused();
  await press(p, "month", "2026-11");
  await press(p, "recap");
  await checkView(p, "light", "01-月度暖昼");
  assert.match(await p.locator(".dy-recap").innerText(), /2026 年 11 月/);
  await press(p, "period", "year");
  await checkView(p, "dark", "02-年度暮夜");
  assert.deepEqual(await p.evaluate(() => reviews), [{ period: "month", value: "2026-11" }, { period: "year", value: "2026" }]);
  assert.match(await p.locator(".dy-recap").innerText(), /浮空之城/);
  await p.keyboard.press("Escape");
  await p.waitForSelector(".dy-day.has");
  assert.match(await p.locator(".dy-month").innerText(), /11 月/);
  assert.equal(await paused(), before);
});

test("300px 面板回顾不溢出，片名与标签只当文字，复制只取后端给出的 Markdown", async t => {
  const p = await screen(t, 300);
  await press(p, "recap");
  await checkView(p, "dark", "03-窄窗月度");
  await p.evaluate(() => { window.reply = args => ({ ...args, stats: { sessions: 500, seconds: 500000, nights: 111, resonance_count: 15000 },
    labels: ["<em>夜猫子</em>"], top: { title: "<img src=x>" + "long".repeat(15), resonance_count: 12345 },
    markdown: "# 观影回顾\n- 同频 15000 次\n" }); });
  await press(p, "period", "year");
  await p.waitForFunction(() => document.querySelector(".dy-peak b")?.textContent.startsWith("<img"));
  assert.equal(await p.locator(".dy-recap :is(img,em)").count(), 0);
  assert(await p.locator(".dy-body").evaluate(el => el.scrollWidth <= el.clientWidth));
  await press(p, "recap-copy");
  assert.deepEqual(await p.evaluate(() => copies), ["# 观影回顾\n- 同频 15000 次\n"]);
});

test("迟到的月度回执不盖掉年度，空数据和失败不能复制旧内容", async t => {
  const p = await screen(t, 340);
  await p.evaluate(() => { window.reply = args => {
    if (args.period === "month") return new Promise(resolve => { window.late = () => resolve({ ...args, stats: { sessions: 13 }, markdown: "已过期" }); });
    return { ...args, stats: { sessions: 0 }, top: null, labels: [] };
  }; });
  await press(p, "recap");
  await press(p, "period", "year");
  await p.waitForSelector(".dy-none");
  await p.evaluate(() => { late(); window.reply = () => Promise.reject(new Error("读取失败")); });
  assert.match(await p.locator(".dy-none").innerText(), /这一年还没有票/);
  await press(p, "period", "month");
  await p.waitForSelector('[data-act="diary-again"]');
  assert.equal(await p.locator('[data-act="diary-recap-copy"]').count(), 0);
  await p.evaluate(() => { window.reply = null; });
  await press(p, "again");
  await p.waitForSelector(".dy-recap");
  await press(p, "back");
  await p.waitForSelector(".dy-day.has");
});

test("只有票夹能力的旧版不显示回顾入口，不发回顾请求", async t => {
  const p = await screen(t, 340, true);
  assert.equal(await p.locator('[data-act="diary-recap"]').count(), 0);
  assert.deepEqual(await p.evaluate(() => reviews), []);
});
