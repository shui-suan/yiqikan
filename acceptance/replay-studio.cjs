// Offline Edge + shipped Python validator. No browser profile, movie or site is needed.
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const { before, after, test } = require("node:test");
const { pathToFileURL } = require("node:url");
const { chromium } = require(require.resolve("playwright-core", {
  paths: [__dirname, path.join(process.env.TEMP || ".", "yiqikan-ui-gpt-playwright")],
}));

const root = path.resolve(__dirname, "..");
const pageUrl = pathToFileURL(path.join(root, "tools", "replay_studio.html")).href;
const sampleDir = process.env.YQK_STUDIO_SAMPLE_DIR;
const quiz = { kind: "quiz", at: 2, text: "谁会先举起小旗？", options: ["橘猫", "白猫"], answer: 1, reveal_at: 6 };
const note = { kind: "note", at: 3, text: "看窗边的小爪子", unlock_at: 5 };
const highlight = { kind: "highlight", at: 1, text: "第一排的两位观众 ✨" };
const prompt = { kind: "pause_prompt", at: 7, text: "猜对了吗？" };
const ticket = events => JSON.stringify({ format: "yiqikan.replay", version: 1, events });
const sample = [highlight, quiz, note, prompt];

function python(source, input) {
  const result = spawnSync(process.env.YQK_PYTHON || "python", ["-I", "-B", "-X", "utf8", "-c", `
import json, sys
sys.path.insert(0, 'scripts/yiqikan')
from yqk import replay_format as fmt
from yqk.replay import Replay
data = json.load(sys.stdin)
${source}
`], { cwd: root, input: JSON.stringify(input), encoding: "utf8", windowsHide: true, timeout: 15000 });
  assert.ifError(result.error);
  assert.equal(result.status, 0, result.stderr);
  return JSON.parse(result.stdout);
}

let browser;
before(async () => {
  browser = await chromium.launch({ channel: "msedge", headless: true,
    args: ["--disable-background-networking", "--disable-extensions", "--no-first-run"] });
});
after(async () => { await browser?.close(); });

function studio(name, fn) {
  test(name, { timeout: 45000 }, async t => {
    const page = await browser.newPage({ viewport: { width: 1366, height: 800 }, locale: "zh-CN" });
    const problems = [];
    t.after(async () => {
      await page.close();
      assert.deepEqual(problems, []);
    });
    page.setDefaultTimeout(4500);
    page.on("pageerror", e => problems.push(e.message));
    page.on("dialog", d => {
      if (d.type() !== "confirm") problems.push(d.type());
      return d.accept();
    });
    page.on("popup", () => problems.push("意外打开新窗口"));
    await page.route(/^https?:/, route => {
      problems.push("意外发送网络请求");
      return route.abort();
    });
    await page.goto(pageUrl);
    await fn(page);
  });
}

async function upload(page, text, expected = "ok", selector = "#ticketFile") {
  const seq = await page.locator("#status").getAttribute("data-seq");
  await page.setInputFiles(selector, {
    name: "本机私密片名.yqk-replay.json", mimeType: "application/json", buffer: Buffer.from(text)
  });
  await page.waitForFunction(old => {
    const status = document.getElementById("status");
    return status.getAttribute("data-seq") !== old && ["error", "ok"].includes(status.dataset.state);
  }, seq);
  const status = page.locator("#status");
  assert.equal(await status.getAttribute("data-state"), expected, await status.textContent());
}

async function download(page) {
  const [file] = await Promise.all([page.waitForEvent("download"), page.click("#export")]);
  assert.match(file.suggestedFilename(), /\.yqk-replay\.json$/);
  assert.doesNotMatch(file.suggestedFilename(), /私密片名/);
  const text = fs.readFileSync(await file.path(), "utf8");
  assert.doesNotMatch(text, /私密片名|file:|blob:/);
  return text;
}

async function drop(page, raw, zone = "#stage", expected = "ok") {
  const seq = await page.locator("#status").getAttribute("data-seq");
  await page.locator(zone).evaluate((el, source) => {
    const dataTransfer = new DataTransfer();
    dataTransfer.items.add(new File([source], "本机私密片名.yqk-replay.json", { type: "application/json" }));
    el.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer }));
  }, raw);
  await page.waitForFunction(([old, state]) => {
    const { seq, state: current } = document.querySelector("#status").dataset;
    return seq !== old && current === state;
  }, [seq, expected]);
}

async function checkShift(page, wanted) {
  const text = await download(page);
  assert.deepEqual(python('print(json.dumps(fmt.loads(data)["events"]))', text), wanted);
  return text;
}

async function add(page, event) {
  await page.click("[data-kind='" + event.kind + "']");
  await page.fill("#at", String(event.at));
  await page.fill("#text", event.text);
  if (event.kind === "quiz") {
    const choices = page.locator("#options input[type=text]");
    while (await choices.count() < event.options.length) await page.click("#addOption");
    for (const [i, label] of event.options.entries()) await choices.nth(i).fill(label);
    await page.locator("#options input[type=radio]").nth(event.answer).check();
    await page.fill("#revealAt", String(event.reveal_at));
  }
  if (event.unlock_at) {
    await page.check("#unlockToggle");
    await page.fill("#unlockAt", String(event.unlock_at));
  }
  await page.click("#save");
}

studio("按乱序编排四类事件，真实 Python 回放引擎作答、延迟解锁并导回执", async page => {
  for (const e of [note, quiz, prompt, highlight]) await add(page, e);
  const text = await download(page);
  const [events, receipt] = python(`
doc = fmt.loads(data)
rp = Replay(doc)
rp.tick(0)
assert [e["kind"] for e in rp.tick(1)] == ["highlight"]
question, = rp.tick(2)
assert question["kind"] == "quiz" and "answer" not in question
rp.answer(question["id"], 1)
assert rp.tick(3.5) == []
rp.react("我也发现了", highlight=True)
assert [e["kind"] for e in rp.tick(5)] == ["note"]
revealed, = rp.tick(6)
assert revealed["answer"] == revealed["choice"] == 1
assert [e["kind"] for e in rp.tick(7)] == ["pause_prompt"]
print(json.dumps([doc["events"], fmt.dumps(rp.receipt())]))
`, text);
  assert.deepEqual(events, sample);
  if (sampleDir) {
    fs.writeFileSync(path.join(sampleDir, "工坊实测.yqk-replay.json"), text);
    fs.writeFileSync(path.join(sampleDir, "工坊回执.yqk-replay.json"), receipt);
  }
  await upload(page, receipt, "ok", "#receiptFile");
  const compare = await page.locator("#compare").innerText();
  assert.match(compare, /我也发现了/);
  assert.match(compare, /我选了 B · 白猫/);
  assert.match(compare, /答对了/);
  assert.deepEqual(JSON.parse(await download(page)).events, sample);
});

studio("从桌面书签生成草稿，拖入后补猜题、平移、再导出并由 Python 播放", async page => {
  const draft = python("print(json.dumps(fmt.dumps(fmt.build([], data, include_notes=True))))", [
    { pos: 1, highlight: true, note: highlight.text }, { pos: 7, note: "https://example.test/private" },
  ]);
  const hidden = { kind: "note", at: 7, text: "书签" };
  await drop(page, draft);
  await drop(page, ticket([{ ...highlight, text: "<script>" }]), "#timeline", "error");
  await checkShift(page, [highlight, hidden]);
  await add(page, quiz);
  await add(page, note);
  await page.click("#shiftToggle");
  await page.fill("#shiftInput", "+2.375");
  assert.match(await page.innerText("#shiftSpan"), /00:03\.375.+00:09\.375/);
  await page.press("#shiftInput", "Enter");
  const actual = await checkShift(page, [
    { ...highlight, at: 3.375 }, { ...quiz, at: 4.375, reveal_at: 8.375 },
    { ...note, at: 5.375, unlock_at: 7.375 }, { ...hidden, at: 9.375 },
  ]);
  assert.deepEqual(python(`
rp = Replay(fmt.loads(data))
rp.tick(0)
rp.tick(3.375)
question, = rp.tick(4.375)
assert "answer" not in question and question["kind"] == "quiz"
assert rp.tick(7.374) == []
print(json.dumps([rp.tick(7.375)[0]["text"], rp.tick(8.375)[0]["answer"]]))
`, actual), [note.text, 1]);
  if (sampleDir) fs.writeFileSync(path.join(sampleDir, "书签加猜题.yqk-replay.json"), actual);
  await page.click("#undo");
  await checkShift(page, [highlight, quiz, note, hidden]);
});

studio("平移在零点和七天处整体止步，保留毫秒间隔，微调不累计误差", async page => {
  const q = { ...quiz, at: .001, reveal_at: .002 };
  const n = { ...note, at: 604799.998, unlock_at: 604799.999 };
  await upload(page, ticket([q, n]));
  await page.click("#shiftToggle");
  await page.click('[data-ms="-1000"]');
  await checkShift(page, [{ ...q, at: 0, reveal_at: .001 }, { ...n, at: 604799.997, unlock_at: 604799.998 }]);
  await page.click('[data-ms="-100"]');
  assert.match(await page.innerText("#status"), /开头/);
  await page.fill("#shiftInput", "1");
  assert.match(await page.innerText("#shiftInfo"), /0\.002 秒/);
  await page.click("#shiftApply");
  await checkShift(page, [{ ...q, at: .002, reveal_at: .003 }, { ...n, at: 604799.999, unlock_at: 604800 }]);
  await page.click('[data-ms="100"]');
  assert.match(await page.innerText("#status"), /上限/);
  await page.fill("#shiftInput", "−0.001");
  await page.click("#shiftApply");
  await checkShift(page, [q, n]);
  for (const invalid of ["", "Infinity", "NaN", "+0", "-.0005", "-1e-3", "0x2", "1:20"]) {
    await page.fill("#shiftInput", invalid);
    assert.ok(await page.isDisabled("#shiftApply"), invalid);
  }
  await upload(page, ticket(sample));
  await page.click("#shiftToggle");
  for (let i = 0; i < 4; i++) {
    await page.click('[data-ms="100"]');
    await page.click('[data-ms="-100"]');
  }
  await checkShift(page, sample);
});

studio("平移不覆盖编辑区和回执，跟进已选事件，窄屏不挤出控件", async page => {
  await upload(page, ticket(sample));
  await page.click("#events [data-edit='1']");
  await page.click("#shiftToggle");
  await page.fill("#text", "还在写");
  await page.click('[data-ms="1000"]');
  assert.match(await page.innerText("#status"), /保存或重置/);
  assert.equal(await page.inputValue("#text"), "还在写");
  await page.click("#cancel");
  await upload(page, ticket(sample), "ok", "#receiptFile");
  await page.click('[data-ms="1000"]');
  assert.match(await page.innerText("#status"), /收起回执/);
  await page.click("#closeCompare");
  await page.click("#events [data-edit='1']");
  await page.click('[data-ms="1000"]');
  assert.equal(await page.inputValue("#at"), "00:03.000");
  assert.equal(await page.inputValue("#revealAt"), "00:07.000");
  await page.click("#undo");
  assert.equal(await page.inputValue("#at"), "00:02.000");
  await page.click("#addOption");
  await page.click('[data-ms="1000"]');
  assert.equal(await page.locator("#options input[type=text]").count(), 3);
  assert.match(await page.innerText("#status"), /保存或重置/);
  await page.click("#cancel");
  await page.setViewportSize({ width: 340, height: 740 });
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await checkShift(page, sample);
});

studio("六个选项与长 Unicode 文本导出后仍保留序号、毫秒和字符", async page => {
  const q = { ...quiz, at: 1.001, text: "🏳️‍🌈 100%「好的」", reveal_at: 2.002,
    options: ["一", "二", "三", "四", "五", "🐱".repeat(60)], answer: 5 };
  await add(page, q);
  const actual = python('print(json.dumps(fmt.loads(data)["events"]))', await download(page));
  assert.deepEqual(actual, [q]);
});

studio("玩家生成的最大边界文件可以回读，超大文件和 201 条事件不覆盖现有草稿", async page => {
  const max = Array.from({ length: 200 }, (_, n) => ({
    ...highlight, at: n === 199 ? 604800 : n, text: n === 0 ? "👀".repeat(120) : "事件 " + n
  }));
  const raw = "\ufeff" + ticket(max);
  const padded = raw + " ".repeat(65536 - Buffer.byteLength(raw));
  await upload(page, padded);
  await upload(page, padded + " ", "error");
  await upload(page, ticket([...max, prompt]), "error");
  const output = await download(page);
  assert.deepEqual(python('print(json.dumps(fmt.loads(data)["events"]))', output), max);
});

studio("恶意和畸形输入同时被浏览器与 Python 拒绝，既有草稿和回执均不受影响", async page => {
  const labels = ["<img src=x onerror=alert(1)>", "&#x3C;svg", "javascript:alert(1)",
    "[详情](https://example.com)", "Ｃ：＼私密片名", "YQK1-123456", "https：／／x.test",
    "h\u200dttps://example.com", "ab\u202ecd", "\u0001", "\ud800", "长".repeat(121)];
  const bad = [
    ...labels.map(text => ticket([{ ...note, text }])),
    ticket([]), ticket([null]), ticket([{ ...highlight, command: "quit" }]),
    ticket([{ ...highlight, kind: "script" }]), ticket([{ ...highlight, at: true }]),
    ticket([{ ...highlight, at: -1 }]), ticket([{ ...note, unlock_at: 3.0001 }]),
    ticket([{ ...quiz, options: Array(7).fill("试") }]), ticket([{ ...quiz, answer: 2 }]),
    ticket([{ ...quiz, answer: false }]), ticket([{ ...quiz, options: ["甲", "乙".repeat(61)] }]),
    ticket(Array(5).fill(quiz)), ticket([quiz]).replace('"answer":1', '"answer":1.0'),
    ticket([quiz]).replace('"answer":1', '"answer":0,"\\u0061nswer":1'),
    ticket([quiz]).replace('"version":1', '"version":2,"version":1'),
    ticket([note]).replace('"events":', '"__proto__":{},"events":')
  ];
  assert.deepEqual(python(`
ok = []
for i, raw in enumerate(data):
    try:
        fmt.loads(raw)
        ok.append(i)
    except fmt.ReplayError:
        pass
print(json.dumps(ok))
`, bad), []);
  await upload(page, ticket(sample));
  for (const raw of bad) {
    try { await upload(page, raw, "error"); }
    catch (e) { throw new Error(raw + " " + e.message); }
  }
  await upload(page, Buffer.from([0xff, 0xfe, 0, 12]), "error");
  await upload(page, bad[0], "error", "#receiptFile");
  assert.deepEqual(JSON.parse(await download(page)).events, sample);
});

studio("离线预演按时间解锁吐槽和答案，拖动回看不会提前给出答案", async page => {
  await upload(page, ticket(sample));
  await page.click("#preview");
  const seek = async pos => page.locator("#seek").evaluate((el, n) => {
    el.value = n;
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }, pos);
  const overlay = page.locator("#overlay");
  await seek(2);
  assert.match(await overlay.innerText(), /谁会先举起小旗/);
  await overlay.locator("[data-choice='1']").click();
  await seek(3);
  assert.doesNotMatch(await overlay.innerText(), /答对|答案|看窗边的小爪子/);
  await seek(5);
  assert.match(await overlay.innerText(), /看窗边的小爪子/);
  await seek(6);
  assert.match(await overlay.innerText(), /答对|答案/);
  await seek(2.1);
  assert.doesNotMatch(await overlay.innerText(), /答对|答案|看窗边的小爪子/);
});

studio("载入本地 WebM，在播放位置打点，拖入票根保留视频，按片长限制平移，不导出文件名", async page => {
  const media = await page.evaluate(async () => {
    const canvas = document.createElement("canvas");
    canvas.width = 160;
    canvas.height = 90;
    const ctx = canvas.getContext("2d");
    const stream = canvas.captureStream(12);
    const recorder = new MediaRecorder(stream, { mimeType: "video/webm; codecs=vp8" });
    const data = new Promise(resolve => recorder.ondataavailable = e => resolve(e.data));
    recorder.start();
    for (let i = 0; i < 10; i++) {
      ctx.fillStyle = i % 2 ? "#900" : "#009";
      ctx.fillRect(0, 0, 160, 90);
      await new Promise(r => setTimeout(r, 90));
    }
    recorder.stop();
    const blob = await data;
    stream.getTracks().forEach(t => t.stop());
    return Array.from(new Uint8Array(await blob.arrayBuffer()));
  });
  await page.setInputFiles("#videoFile", {
    name: "私密片名.webm", mimeType: "video/webm", buffer: Buffer.from(media)
  });
  await page.waitForFunction(() => document.querySelector("#video").readyState >= 2);
  await page.click("#play");
  await page.waitForFunction(() => document.querySelector("#video").currentTime >= 0.25);
  const pos = await page.locator("#video").evaluate(async v => {
    v.pause();
    await new Promise(requestAnimationFrame);
    return v.currentTime;
  });
  await page.click("#stamp");
  await page.fill("#text", "就在这里");
  await page.click("#save");
  const [event] = python('print(json.dumps(fmt.loads(data)["events"]))', await download(page));
  assert.equal(event.text, "就在这里");
  assert.ok(Math.abs(pos - event.at) < 0.002, JSON.stringify({ pos, event }));
  await drop(page, ticket([{ ...quiz, at: .01, reveal_at: .05 }]));
  assert.ok(await page.isVisible("#video"));
  // Chromium can give MediaRecorder blobs an infinite duration until fully read.
  await page.evaluate(() => Object.defineProperty(document.querySelector("#video"), "duration", { value: .4567 }));
  await page.click("#shiftToggle");
  await page.click('[data-ms="1000"]');
  await checkShift(page, [{ ...quiz, at: .416, reveal_at: .456 }]);
  await drop(page, ticket(sample));
  await page.click("#shiftToggle");
  await page.click('[data-ms="-100"]');
  assert.match(await page.innerText("#status"), /比影片长/);
  await checkShift(page, sample);
});

studio("整票平移后若超出规范化字节上限，仍能导出原稿", async page => {
  const many = Array.from({ length: 200 }, () => ({ ...highlight, at: 1, text: "猫".repeat(80) }));
  for (const e of many) {
    const spare = 65536 - Buffer.byteLength(ticket(many)) - 400; // 1 → 1.0 in Python.
    if (spare <= 2) break;
    e.text += "云".repeat(Math.min(40, Math.floor(spare / 3)));
  }
  await upload(page, ticket(many));
  await page.click("#shiftToggle");
  await page.fill("#shiftInput", "1000");
  await page.click("#shiftApply");
  assert.match(await page.innerText("#status"), /64 KiB/);
  await checkShift(page, many);
});

studio("四题同开与临界揭晓、毫秒舍入和规范化后的字节上限按 Python 处理", async page => {
  const questions = [0, 0.0005, 0.0015, 0.0025, 1].map((at, i) => ({
    ...quiz, text: "第 " + i + " 题", at, reveal_at: i === 4 ? 2 : 1,
  }));
  await upload(page, ticket(questions));
  const tooBig = Array.from({ length: 200 }, (_, at) => ({
    ...highlight, at, text: "兔".repeat(80),
  }));
  // Whole seconds acquire ".0" in the canonical Python serialization.
  for (const e of tooBig) {
    const remaining = 65536 - Buffer.byteLength(ticket(tooBig));
    if (remaining <= 100) break;
    e.text += "兔".repeat(Math.min(40, Math.floor(remaining / 3)));
  }
  const raw = ticket(tooBig);
  assert.ok(Buffer.byteLength(raw) <= 65536);
  const wanted = python(`
try:
    fmt.loads(data[1])
except fmt.ReplayError as e:
    assert "64 KiB" in str(e)
else:
    raise AssertionError("expected canonical size rejection")
print(json.dumps(fmt.loads(data[0])["events"]))
`, [ticket(questions), raw]);
  await upload(page, raw, "error");
  assert.deepEqual(JSON.parse(await download(page)).events, wanted);
});

studio("回执能认出错误答案，同秒同选项的两道题不臆断归属", async page => {
  const wrong = { kind: "note", at: 3, unlock_at: 6, text: "我选了 A · 橘猫" };
  const other = { ...quiz, text: "谁先鼓掌？", answer: 0 };
  await upload(page, ticket([quiz]));
  await upload(page, ticket([quiz, wrong]), "ok", "#receiptFile");
  assert.match(await page.locator("#compare").innerText(), /未答对/);
  await upload(page, ticket([quiz, other]));
  await upload(page, ticket([quiz, other, wrong]), "ok", "#receiptFile");
  const comparison = await page.locator("#compare").innerText();
  assert.match(comparison, /我选了 A/);
  assert.doesNotMatch(comparison, /答对/);
});

studio("点击播放后按 M 锁定当前点，继续播放时编辑、保存与撤销删除保持原打点", async page => {
  await page.click("#play");
  await page.waitForFunction(() => Number(document.getElementById("seek").value) > 0.1);
  await page.keyboard.press("m");
  assert.equal(await page.evaluate(() => document.activeElement.id), "text");
  const locked = await page.inputValue("#at");
  const sec = locked.split(":").map(Number).reduce((v, n) => 60 * v + n, 0);
  await page.keyboard.press("m");
  assert.equal(await page.inputValue("#text"), "m");
  await page.waitForFunction(n => Number(document.getElementById("seek").value) > n + 0.2, sec);
  assert.equal(await page.inputValue("#at"), locked);
  await page.keyboard.press("Control+Enter");
  await page.click("#play");
  await page.click("#events [data-edit='0']");
  await page.fill("#text", "改好了");
  await page.click("#save");
  await page.click("#events [data-delete='0']");
  assert.equal(await page.locator("#events [data-index]").count(), 0);
  await page.click("#undo");
  assert.deepEqual(JSON.parse(await download(page)).events, [{ kind: "note", at: sec, text: "改好了" }]);
});
