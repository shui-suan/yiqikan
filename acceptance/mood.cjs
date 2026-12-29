// node --test acceptance/mood.cjs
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

const pick = name => '#yqk-tools [data-tune=mood][data-value="' + name + '"]';
const levels = { original: [0, 0, 0, 0], night: [-12, -8, -12, 6], film: [4, 14, -24, -6], mono: [0, 16, -100, -4] };
async function picture(t, legacy = false) {
  const page = await browser.newPage({ viewport: { width: 1100, height: 680 }, reducedMotion: "reduce" });
  const errors = [];
  page.setDefaultTimeout(5000);
  t.after(async () => { await page.close(); assert.deepEqual(errors, []); });
  page.on("pageerror", e => errors.push(e.message));
  await page.route(/^https?:/, r => { errors.push("不应访问网络"); return r.abort(); });
  await page.goto(pathToFileURL(path.resolve(__dirname, "../desktop/app/ui/preview.html")).href, {timeout: 15000});
  await page.click('[data-preset=room]');
  await page.addStyleTag({ content: ".preview-ribbon { display: none }" });
  await page.evaluate(({ levels, legacy }) => {
    const { mock, app } = YqkPreview, request = mock.request.bind(mock);
    mock.setEngine("mpv");
    window.calls = [];
    window.st = app.getState();
    const names = ["brightness", "contrast", "saturation", "gamma"];
    window.values = () => names.map(key => +document.querySelector("#adjust-" + key).value);
    const colors = { contrast: 0, saturation: 0, gamma: 0, brightness: 0, zoom: 1.25, panscan: .1, preset: true };
    if (!legacy) colors.mood = "original";
    window.colors = colors;
    mock.request = async (type, data = {}) => {
      if (type === "control.video_view") {
        const {entry, ...patch} = data;
        calls.push(patch);
        if (patch.mood || patch.reset) {
          if (window.rejectNext) { window.rejectNext = false; throw { message: "调色失败" }; }
          const mood = patch.mood || "original";
          for (const [i, key] of names.entries()) colors[key] = levels[mood][i];
          colors.mood = mood;
        } else for (const name of names) {
          if (name in patch) Object.assign(colors, { [name]: patch[name], mood: "custom" });
        }
        return {entry, aspect: "original", rotation: 0, tuning: {...colors}};
      }
      if (type === "control.brightness") Object.assign(colors, { brightness: data.value, mood: "custom" });
      if (type.startsWith("room.") || type.startsWith("market.")) calls.push(type);
      return request(type, data);
    };
    mock.hostEvent("window.pointer", { active:true, bottom:true });
  }, {levels, legacy});
  await page.click("#yqk-btn-brightness");
  await page.waitForSelector("#adjust-contrast");
  return page;
}

test("四种画面氛围一次提交，四根滑杆读回，构图和市场预设不动", async t => {
  const p = await picture(t);
  await p.waitForSelector(pick("original") + "[aria-pressed=true]");
  for (const mood of ["night", "film", "mono", "original"]) {
    await p.click(pick(mood));
    await p.waitForSelector(pick(mood) + "[aria-pressed=true]");
    assert.deepEqual(await p.evaluate(() => values()), levels[mood]);
    assert.deepEqual(await p.evaluate(() => [...document.querySelectorAll(".tune-crop input")].map(el => +el.value)), [10,125]);
    assert.match(await p.innerText("#yqk-tools"), /调色叠加在预设上/);
  }
  assert.deepEqual(await p.evaluate(() => calls), [{}, {mood:"night"}, {mood:"film"}, {mood:"mono"}, {mood:"original"}]);
});

test("手调四项均清除高亮；拒绝预设后保留原值，仍能还原", async t => {
  const p = await picture(t);
  for (const key of ["brightness", "contrast", "gamma", "saturation"]) {
    await p.click(pick("night"));
    await p.waitForSelector(pick("night") + "[aria-pressed=true]");
    await p.locator("#adjust-" + key).fill("40");
    await p.waitForFunction(k => colors[k] === 40, key);
    assert.equal(await p.locator(".tune-moods [aria-pressed=true]").count(), 0);
    assert.match(await p.innerText("#yqk-tools"), /自定义/);
  }
  await p.evaluate(() => window.rejectNext = true);
  await p.click(pick("film"));
  await p.waitForFunction(() => !rejectNext && calls.at(-2)?.mood === "film");
  assert.equal(await p.inputValue("#adjust-saturation"), "40");
  await p.click("#yqk-tools [data-action=reset]");
  await p.waitForSelector(pick("original") + "[aria-pressed=true]");
  assert.deepEqual(await p.evaluate(() => values()), levels.original);
});

test("昼夜主题较窄画面横向不溢出，旧桥保留单项调色", async t => {
  const p = await picture(t);
  await p.setViewportSize({ width: 704, height: 441 });
  for (const theme of ["dark", "light"]) {
    await p.evaluate(theme => document.documentElement.dataset.theme = theme, theme);
    await p.click(pick(theme === "dark" ? "night" : "film"));
    assert(await p.evaluate(() => ["#yqk-tools", ".tune-moods", ".tune-moods button"].every(selector =>
      [...document.querySelectorAll(selector)].every(el => el.scrollWidth <= el.clientWidth + 1))));
  }
  const old = await picture(t, true);
  assert.equal(await old.locator(".tune-moods").count(), 0);
  await old.locator("#adjust-contrast").fill("12");
  assert.deepEqual(await old.evaluate(() => calls), [{}, {contrast:12}]);
});
