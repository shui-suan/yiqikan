// node --test acceptance/foley.cjs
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
    args: ["--mute-audio", "--disable-background-networking", "--disable-extensions", "--no-first-run"] });
});
after(async () => { await browser?.close(); });

async function open(t, mode = "fake") {
  const p = await browser.newPage({ viewport: { width: 1220, height: 820 }, reducedMotion: "reduce" });
  p.setDefaultTimeout(5500);
  const errors = [];
  p.on("pageerror", e => errors.push(e.message));
  await p.route(/^https?:/, r => { errors.push("不应访问网络"); return r.abort(); });
  t.after(async () => { await p.close(); assert.deepEqual(errors, []); });
  await p.addInitScript(mode => {
    window.contexts = [];
    window.heard = [];
    window.voices = [];
    const Native = window.AudioContext;
    window.AudioContext = class {
      constructor() {
        contexts.push(this);
        if (mode === "missing") throw new Error("No device");
        if (mode === "real") {
          const ctx = new Native(), create = ctx.createBufferSource.bind(ctx);
          ctx.createBufferSource = () => {
            const src = create(), go = src.start.bind(src);
            src.start = (...args) => { heard.push(src.buffer.duration); go(...args); };
            return src;
          };
          return ctx;
        }
        this.state = mode === "rejected" ? "suspended" : "running";
        this.sampleRate = 48000;
      }
      close() { this.state = "closed"; return Promise.resolve(); }
      resume() { return Promise.reject(new Error("Cannot resume")); }
      createGain() {
        const gain = this.gain = { value: 0, setTargetAtTime(v) { this.value = v; } };
        return { connect() {}, gain };
      }
      createBuffer(channels, length) {
        const arr = new Float32Array(length);
        return { getChannelData: () => arr };
      }
      createBufferSource() {
        return {
          connect() {}, disconnect() {}, stop() { this.onended?.(); },
          start() {
            const arr = this.buffer.getChannelData(0);
            voices.push(this);
            heard.push({ ms: Math.round(arr.length / 48), gain: contexts.at(-1).gain.value,
              peak: arr.reduce((a, x) => Math.max(a, Math.abs(x)), 0), last: arr.at(-1) });
          },
        };
      }
    };
  }, mode);
  await p.goto(pathToFileURL(path.resolve(__dirname, "../desktop/app/ui/preview.html")).href + "#hall");
  await p.addStyleTag({ content: ".preview-ribbon { display: none }" });
  await p.waitForFunction(() => window.YqkPreview?.app.hall?.view === "room" && YqkPreview.app.getState().prefs.ready);
  await p.evaluate(() => {
    const { mock, app } = YqkPreview;
    window.mock = mock;
    window.st = app.getState();
    window.act = (a, extra = {}) => mock.hostEvent("plugin.event", { plugin_id: "sync", name: "room.act", data: { from: "阿屿", a, ...extra } });
    window.gold = () => mock.hostEvent("plugin.event", { plugin_id: "sync", name: "room.pulse", data: { by: "阿屿", resonance: true, strength: 1, peers: ["阿屿", "小明"] } });
    window.done = () => voices.splice(0).forEach(v => v.onended());
    window.prefs = changes => mock.request("desktop.preferences", changes);
    mock.hostEvent("window.pointer", { active: true, bottom: true });
  });
  return p;
}

test("专线与打光 · 唤醒途中收起，迟来的拒绝不影响下一次开场", async t => {
  const p = await open(t);
  const result = await p.evaluate(async () => {
    const { Sound } = YqkKit;
    Sound.on = true;
    const errors = [];
    window.addEventListener("unhandledrejection", e => errors.push(e.reason.name));
    window.AudioContext = class {
      state = "suspended";
      resume() { return new Promise((_, reject) => { this.fail = reject; }); }
      async close() { this.state = "closed"; }
    };
    Sound.wake();
    const old = Sound.ctx;
    Sound.close();
    Sound.wake();
    const next = Sound.ctx;
    old.fail(new DOMException("AudioContext is closed.", "InvalidStateError"));
    await new Promise(resolve => setTimeout(resolve, 50));
    const intact = next && old !== next && Sound.ctx === next;
    next.fail(new DOMException("No output", "NotAllowedError"));
    await new Promise(resolve => setTimeout(resolve, 50));
    Sound.close();
    return { intact, errors };
  });
  assert.deepEqual(result, { intact: true, errors: [] });
});

test("影院拟音 · 真实交互前静默，六种事件轻响，同一种 800ms 内一次，最多两声", async t => {
  const p = await open(t);
  await p.evaluate(() => { document.dispatchEvent(new KeyboardEvent("keydown", { key: "Shift" })); act("clap"); gold(); });
  assert.equal(await p.evaluate(() => contexts.length), 0);
  await p.keyboard.press("Shift");
  const a = await p.evaluate(() => {
    act("clap"); act("clap"); act("popcorn"); act("shock");
    done(); act("clap"); act("shock"); act("heart");
    done(); act("cheer"); gold(); done(); gold();
    act("untrusted"); act("clap", { room_session: "other" });
    return heard;
  });
  assert.deepEqual(a.map(i => i.ms), [320, 340, 280, 370, 520, 760]);
  assert(a.every(c => c.gain > .04 && c.gain < .043 && c.peak > .05 && c.peak <= 1 && c.last === 0));
  await p.waitForTimeout(835);
  await p.evaluate(() => act("clap"));
  assert.equal(await p.evaluate(() => heard.length), 7);
});

test("影院拟音 · 设置与放映厅快捷同步，静音停掉余响，音量和影片独立", async t => {
  const p = await open(t);
  const volume = await p.evaluate(() => st.playback.volume);
  await p.click("#yqk-btn-hall");
  const hall = p.locator("[data-foley=hall]");
  assert.equal(await hall.locator("output").textContent(), "35%");
  await p.evaluate(() => act("heart"));
  await hall.locator("[data-foley-switch]").click();
  await p.waitForFunction(async () => !(await prefs({})).foley_enabled);
  assert.deepEqual(await p.evaluate(() => { gold(); return [contexts[0].state, heard.length]; }), ["closed", 1]);
  assert(await hall.locator("input").isDisabled());
  await p.keyboard.press("Escape");
  await p.locator("[data-act=drawer-settings]").first().evaluate(el => el.click());
  const setting = p.locator("[data-foley=prefs]");
  await setting.locator("[data-foley-switch]").click();
  const rail = () => setting.locator("input").evaluate(e => [e.classList.contains("yqk-range"), e.style.getPropertyValue("--v")]);
  assert.deepEqual(await rail(), [true, "35%"]);
  await setting.locator("input").fill("0");
  assert.deepEqual(await rail(), [true, "0%"]);
  await p.waitForFunction(async () => (await prefs({})).foley_volume === 0);
  assert.equal(await p.evaluate(() => { gold(); return heard.length; }), 1);
  await setting.locator("input").fill("100");
  await p.waitForFunction(async () => (await prefs({})).foley_volume === 100);
  assert.equal(await p.evaluate(() => { act("shock"); return heard.at(-1).gain; }), .12);
  assert.equal(await p.evaluate(() => st.playback.volume), volume);
  await p.evaluate(() => prefs({ foley_enabled: false, foley_volume: 20 }));
  assert.equal(await setting.locator("output").textContent(), "已关");
  assert.equal(await setting.locator("input").inputValue(), "20");
  assert.equal(await p.evaluate(() => Promise.all([{ foley_enabled: 0 }, { foley_volume: 101 }, { foley_volume: true }].map(x => prefs(x).then(() => false, () => true))).then(z => z.every(Boolean))), true);
});

test("影院拟音 · 双窗不重复播放，静音和迟到的动作忽略", async t => {
  const p = await open(t);
  await p.keyboard.press("Shift");
  assert.equal(await p.evaluate(() => {
    const role = st.role;
    st.role = "panel"; gold(); act("clap"); st.role = role;
    st.playback.muted = true; gold(); act("heart"); st.playback.muted = false;
    act("shock", { room_session: "other" }); return contexts.length;
  }), 0);
  await p.click("[data-hall-act=clap]");
  await p.waitForTimeout(130);
  assert.deepEqual(await p.evaluate(() => heard.map(i => i.ms)), [320]);
  assert.deepEqual(await p.evaluate(() => {
    const film = patch => mock.hostEvent("playback.updated", { ...st.playback, ...patch });
    film({ muted: true }); gold();
    const muted = contexts.at(-1).state;
    film({ muted: false }); act("popcorn");
    film({ entry: (Number(st.playback.entry) || 0) + 1 });
    const changed = contexts.at(-1).state;
    film({ shield: true }); act("heart");
    film({ shield: false, volume: 0 }); act("cheer");
    return [muted, changed, heard.map(i => i.ms)];
  }), ["closed", "closed", [320, 340]]);
});

test("影院拟音 · 无设备和上下文唤醒失败都静默降级", async t => {
  for (const mode of ["missing", "rejected"]) {
    const p = await open(t, mode);
    await p.keyboard.press("Shift");
    await p.evaluate(() => { act("clap"); gold(); });
    await p.waitForTimeout(70);
    assert(await p.evaluate(() => contexts.length > 0 && !heard.length));
  }
});

test("影院拟音 · 原生 Web Audio 生成可播放缓冲，浏览器静音运行", async t => {
  const p = await open(t, "real");
  await p.click("[data-hall-act=clap]");
  await p.waitForFunction(() => heard.length === 1);
  assert(Math.abs(await p.evaluate(() => heard[0]) - .32) < .001);
});
