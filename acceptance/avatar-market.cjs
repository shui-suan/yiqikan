// Run the actual market drawer against isolated on-disk Python market state.
// Only the movie and surrounding room are supplied by the UI preview page.
const fs = require("node:fs");
const path = require("node:path");
const { spawn } = require("node:child_process");
const readline = require("node:readline");
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url");
const { chromium } = require(require.resolve("playwright-core", {
  paths: [__dirname, path.join(process.env.TEMP || ".", "yiqikan-ui-gpt-playwright")],
}));

const run = `
import json, sys, tempfile
sys.path.insert(0, 'scripts/yiqikan')
from yqk.market.service import Market
from yqk.common import BridgeError
with tempfile.TemporaryDirectory() as d:
    api = Market(d)
    for line in sys.stdin:
        method, payload = json.loads(line)
        if method == 'refresh':
            raise RuntimeError('network disabled in this test')
        try:
            result = dict(data=api.dispatch(method, payload)[0])
        except BridgeError as e:
            result = dict(error=e.code)
        print(json.dumps(result), flush=True)
`;

test("形象市场从真实索引预览、安装、撤销权限、重新授权和卸载", async t => {
  const backend = spawn(process.env.YQK_PYTHON || "python", ["-B", "-X", "utf8", "-u", "-c", run],
    { cwd: path.resolve(__dirname, ".."), stdio: ["pipe", "pipe", "inherit"], windowsHide: true });
  const done = new Promise(r => backend.once("exit", r));
  const pending = [];
  readline.createInterface({ input: backend.stdout }).on("line", line => pending.shift()(JSON.parse(line)));
  const request = async (action, data = {}) => {
    const res = await new Promise(resolve => {
      pending.push(resolve);
      backend.stdin.write(JSON.stringify([action, data]) + "\n");
    });
    if (res.error) throw new Error(res.error);
    return res.data;
  };
  t.after(async () => { backend.stdin.end(); assert.equal(await done, 0); });
  const browser = await chromium.launch({ channel: "msedge", headless: true,
    args: ["--disable-background-networking", "--disable-extensions", "--no-first-run"] });
  const p = await browser.newPage({ viewport: { width: 1280, height: 800 }, locale: "zh-CN" });
  p.setDefaultTimeout(5000);
  const errors = [];
  t.after(async () => { await browser.close(); assert.deepEqual(errors, []); });
  p.on("pageerror", e => errors.push(e.message));
  await p.route(/^https?:/, r => { errors.push("unexpected network"); return r.abort(); });
  // Compare the batch thumbnails to the actual idle poses, pixel for
  // pixel, using an independent decoder (the webview's PNG implementation).
  const portraits = offset => request("list", { section: "avatars", thumbnails: true, offset });
  const first = await portraits(0), second = await portraits(first.page_size);
  assert.deepEqual([first.total, first.page_size, first.offset, first.items.length], [15, 12, 0, 12]);
  assert.deepEqual([second.total, second.offset, second.items.length], [15, 12, 3]);
  const items = [...first.items, ...second.items];
  const quartet = ["tuanzi", "rongqiu", "fengtang", "mixiong"].map(name => "yiqikan." + name);
  const newcomers = ["capybara", "astronaut", "shiba", "redpanda", "penguin", "wizard"]
    .map(name => "yiqikan." + name).concat(quartet);
  assert.equal(new Set(items.map(item => item.id)).size, items.length);
  for (const id of newcomers) assert.ok(items.some(item => item.id === id), id);
  const catalog = JSON.parse(fs.readFileSync(path.resolve(__dirname, "../market/index.v3.json"))).releases;
  for (const item of items) {
    const sheet = catalog.find(r => r.manifest.id === item.id && r.manifest.version === item.version).manifest.png;
    assert.equal(item.png, undefined);
    assert.ok(await p.evaluate(async ([sheet, thumb]) => {
      const read = async png => {
        const image = new Image();
        image.src = "data:image/png;base64," + png;
        await image.decode();
        return image;
      };
      const [big, small] = await Promise.all([read(sheet), read(thumb)]);
      const w = big.width / 3, h = big.height / (2 * big.height < 5 * big.width ? 4 : 12);
      const scale = Math.min(1, 48 / Math.max(w, h));
      const tw = Math.round(w * scale), th = Math.round(h * scale);
      if (tw !== small.width || th !== small.height) return false;
      const canvas = document.createElement("canvas");
      canvas.width = w; canvas.height = h;
      const ctx = canvas.getContext("2d");
      ctx.drawImage(big, -w, 0);
      const expected = ctx.getImageData(0, 0, w, h).data;
      ctx.clearRect(0, 0, w, h);
      ctx.drawImage(small, 0, 0);
      const actual = ctx.getImageData(0, 0, tw, th).data;
      // The bridge samples at each output pixel's center. Canvas smoothing
      // or rounding the source coordinate would hide a one-pixel offset.
      return actual.some(v => v) && actual.every((v, i) => {
        const pixel = i >> 2;
        const x = Math.floor((pixel % tw + .5) * w / tw);
        const y = Math.floor((Math.floor(pixel / tw) + .5) * h / th);
        return v === expected[(y * w + x) * 4 + i % 4];
      });
    }, [sheet, item.thumbnail]), item.id);
  }
  await p.exposeFunction("localCatalog", request);
  await p.goto(pathToFileURL(path.resolve(__dirname, "../desktop/app/ui/preview.html")).href);
  await p.locator('[data-preset="solo"]').click();
  await p.evaluate(() => {
    const c = YqkPreview.mock, original = c.request.bind(c);
    c.request = (method, data) => method.startsWith("market.") ?
      window.localCatalog(method.slice(7), data) : original(method, data);
  });
  const id = "yiqikan.conductor", row = p.locator('[data-market-id="' + id + '"]');
  const action = name => p.locator('[data-mk="' + name + '"]:visible').first().click();
  const snap = async name => {
    await p.waitForFunction(() => document.querySelector(".mk-content").getAnimations().every(a => a.playState === "finished"));
    assert(await p.locator(".yqk-market").evaluate(m => m.scrollWidth <= m.clientWidth));
    if (process.env.YQK_FIGURE_SHOTS) {
      await p.locator(".yqk-market").screenshot({ animations: "disabled",
        path: path.join(process.env.YQK_FIGURE_SHOTS, name + ".png") });
    }
  };
  await p.locator('[data-act="drawer-plugins"]:visible').first().click();
  await p.locator('[data-tab="avatars"]').click();
  // 两页小图在同一货架上显示，解码完成后再核对顺序与显示比例。
  await p.waitForFunction(n => {
    const images = [...document.querySelectorAll(".mk-tile img")];
    return images.length === n && images.every(img => img.naturalWidth && img.style.width);
  }, items.length);
  assert.deepEqual(await p.locator(".mk-tile").evaluateAll(rows => rows.map(row => row.dataset.marketId)),
    items.map(item => item.id));
  const sizes = await p.locator(".mk-tile img").evaluateAll(all => all.map(img => parseFloat(img.style.width) / img.naturalWidth));
  assert.deepEqual(sizes, items.map(() => 1));
  assert.equal(await p.locator('.mk-shelf[aria-label="衣柜里"] .mk-tile').count(), 0);
  await snap("gallery");
  await action("find");
  await p.getByRole("searchbox", { name: "搜索插件或作者" }).fill("暖光四小只");
  await p.waitForFunction(() => {
    const rows = [...document.querySelectorAll(".mk-row[data-market-id]")];
    return rows.length === 4 && rows.every(r => r.querySelector("img")?.naturalWidth);
  });
  const found = await p.locator(".mk-row").evaluateAll(rows => rows.map(r => r.dataset.marketId));
  assert.deepEqual(found.sort(), quartet.slice().sort());
  await snap("warm-quartet");
  await action("unfind");
  // 会做动作的新形象逐帧对比试衣镜与放映厅。关闭环境光和插值，
  // 固定脚底，使画错格、少了一个像素或挪动一格也能被检测到。
  for (const id of newcomers) {
    await p.locator('[data-market-id="' + id + '"]').click();
    await p.waitForFunction(() => document.querySelector(".mk-figure select")?.options.length === 12);
    await snap(id);
    const { manifest } = await request("detail", { id });
    const counts = await p.evaluate(async png => {
      const S = YqkSprites, X = YqkPixel, stage = X.troupe(S), atlas = await S.decode(png);
      // 用试衣镜同样的方形画布，保持 63 格高的新形象和老形象均为原像素大小。
      const side = Math.max(atlas.w, atlas.h), P = atlas.h === 66 ? 63 / 45 : 1;
      const preview = X.canvas(side, side), live = X.canvas(side, side), g = live.getContext("2d");
      const seen = new Set();
      for (let row = 0; row < 12; row++) {
        const action = S.ACTS[row - 4], play = X.PLAY[action || "walk"];
        const times = new Map();
        for (let i = 0; i < 240; i++) times.set(play(i / 60, i / 60), i / 60);
        for (let col = 0; col < 3; col++) {
          const t = times.get(col);
          if (!Number.isFinite(t)) throw Error("未播放第 " + (row + 1) + " 行第 " + (col + 1) + " 格");
          const actor = { body: {now: {gb:0, gh:0, squash:0, y:0, lean:0, lit:1}},
            face: action ? (action === "cheer" ? 3 : 0) : row,
            act: action && {id: action, t}, walk: !action && {from: 1, t, time: 5} };
          g.clearRect(0, 0, side, side);
          const result = stage.actor(g, actor, atlas, side / 2, side - 1, {
            k:1, P, slots:48, light:{rim:[0,0,0], power:0}, house:0, t, beat:t, calm:false, dt:0
          });
          S.preview(preview, atlas, row, col);
          if (result.thin || live.toDataURL() !== preview.toDataURL())
            throw Error("放映厅渲染与原图不符，行 " + (row + 1) + "，格 " + (col + 1));
          seen.add(live.toDataURL());
        }
      }
      return [atlas.present.filter(Boolean).length, seen.size];
    }, manifest.png);
    assert.deepEqual(counts, [36, 36], id);
    await p.locator('[data-mk="back"]').click();
  }
  // 带动作的一套：比心从第 1 格抬手，之后只在 2、3 格之间换，和放映厅里一样
  await p.getByRole("button", { name: "山樱来信，未安装" }).click();
  await p.waitForFunction(() => document.querySelector(".mk-figure select")?.options.length === 12);
  const poses = await p.evaluate(async () => {
    const c = document.querySelector(".mk-figure canvas"), s = document.querySelector(".mk-figure select"), seen = [];
    s.value = "7"; s.onchange();
    for (const from = performance.now(); performance.now() - from < 2300;) {
      await new Promise(requestAnimationFrame);
      const now = c.toDataURL();
      if (seen.at(-1) !== now) seen.push(now);
    }
    return seen.map(v => seen.indexOf(v));
  });
  assert(new Set(poses).size === 3 && new Set(poses.slice(-4)).size === 2, "三格都用到，最后四次只剩两格来回：" + poses);
  await p.locator('[data-mk="back"]').click();
  await row.click();
  const sprite = p.locator(".mk-figure canvas");
  await p.waitForFunction(() => document.querySelector(".mk-figure canvas")?.width === 48);
  assert.equal((await request("avatars")).items.length, 0);
  const front = await sprite.evaluate(c => c.toDataURL());
  await p.selectOption(".mk-figure select", "3");
  await p.waitForTimeout(600);
  assert.notEqual(await sprite.evaluate(c => c.toDataURL()), front);
  await p.selectOption(".mk-figure select", "0");
  await p.waitForTimeout(600);
  await snap("fitting");
  await action("activate");                                // 说明和许可就在这一页，点一次就装好放进衣柜
  await p.waitForSelector(".mk-grants");
  assert.equal(await p.locator('[data-mk="defaults"]').count(), 0);
  assert.deepEqual((await request("avatars")).items.map(m => m.id), [id]);
  assert.equal((await request("avatar", { id })).png,
    JSON.parse(fs.readFileSync(path.resolve(__dirname, "../market/templates/avatar.yqk.json"))).png);
  const grant = p.locator(".mk-grants input");
  await grant.uncheck();
  await p.keyboard.press("Control+s");
  await p.waitForSelector(".mk-status:not([hidden])");
  assert.equal((await request("avatars")).items.length, 0);
  await grant.check();
  await action("grants");
  await p.waitForSelector('[data-mk="toggle"]');
  await action("toggle");
  await p.waitForFunction(() => document.querySelector('[data-mk="toggle"]')?.textContent === "停用");
  assert.equal((await request("avatars")).items.length, 1);
  await action("uninstall");
  // 装上的排进「衣柜里」
  await p.locator('.mk-confirm [data-mk="cancel"]').click();
  await p.locator('[data-mk="back"]').click();
  await p.locator('.mk-shelf[aria-label="衣柜里"] .mk-tile[data-state="on"]').waitFor();
  assert.equal(await p.evaluate(() => document.activeElement.dataset.id), id, "返回后焦点还在那一格");
  await snap("wardrobe");
  await row.click();
  await action("uninstall");
  await p.locator('.mk-confirm button:not([data-mk="cancel"])').click();
  await p.locator('.mk-shelf[aria-label="还能加"] [data-market-id="' + id + '"]').waitFor();
  assert.equal((await request("avatars")).items.length, 0);
});

test("像素工坊整套换色、画笔镜像与撤销、导出行走图与安装包，重新打开可继续制作", async t => {
  const { execFileSync } = require("node:child_process");
  const tmp = fs.mkdtempSync(path.join(require("node:os").tmpdir(), "yiqikan-atelier-"));
  const browser = await chromium.launch({ channel:"msedge", headless:true,
    args:["--disable-background-networking", "--no-first-run"] });
  const p = await browser.newPage({ viewport:{width:1240,height:840},locale:"zh-CN" });
  p.setDefaultTimeout(3500);
  const errors = [];
  p.on("pageerror", e => errors.push(e.message));
  p.on("dialog", d => d.type() === "prompt" ? d.accept("32") : d.accept());
  t.after(async () => {
    await browser.close();
    for (const f of fs.readdirSync(tmp)) fs.unlinkSync(path.join(tmp,f));
    fs.rmdirSync(tmp);
    assert.deepEqual(errors,[]);
  });
  await p.route(/^https?:/, r => { errors.push("unexpected network"); return r.abort(); });
  await p.goto(pathToFileURL(path.resolve(__dirname, "../tools/avatar_studio.html")).href);
  await p.locator("#frames canvas").first().waitFor();
  const image = () => p.locator("#paint").evaluate(c=>c.toDataURL());
  const front = await image();
  const write = async (btn, filename) => {
    const result = p.waitForEvent("download");
    await p.click("#"+btn);
    const file = await result;
    const output = path.join(tmp,filename);
    await file.saveAs(output);
    return output;
  };
  for (const [width,height] of [[320,760],[790,830],[1230,860]]) {
    await p.setViewportSize({width,height});
    await p.waitForTimeout(110);
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    assert.equal(await p.locator("#frames button").count(),12);
  }
  // 试播和播放器里的换格一模一样
  await p.addScriptTag({ path: path.resolve(__dirname, "../desktop/app/ui/hall-pixel.js") });
  assert.deepEqual(await p.evaluate(() => {
    const off = [], names = ["laugh", "clap", "cheer", "heart", "popcorn", "shock", "hide", "cry"];
    for (let t = 0; t < 5; t += 1 / 60) {
      names.forEach((n, i) => { if (POSES[i](t, t * 1.05) !== YqkPixel.PLAY[n](t, t * 1.05)) off.push(n + t); });
      if (walk(t) !== YqkPixel.PLAY.walk(t)) off.push("walk" + t);
    }
    return off;
  }), []);
  const label = () => p.locator("#preview-label").textContent();
  await p.selectOption("#pose", "0");
  await p.click("#play");
  const turned = new Set();
  for (const from = Date.now(); Date.now() - from < 2600;) turned.add(await label());
  assert(turned.size >= 4 && await label() === "正面", [...turned].join());
  await p.locator("#hex").fill("#30CCAA");
  await p.locator("#hex").press("Tab");
  await p.click("#recolor");
  assert.notEqual(await image(),front);
  await p.click("#undo");
  assert.equal(await image(),front);
  await p.click("#redo");
  const dyed = await image();
  await p.click("#mirror");
  await p.locator("#paint").click({position:{x:3,y:3}});
  assert(await p.locator("#paint").evaluate(c=>{
    const ctx=c.getContext("2d");
    return [0,c.width-1].every(x=>ctx.getImageData(x,0,1,1).data[3]===255);
  }));
  await p.keyboard.press("Control+z");
  assert.equal(await image(),dyed);
  await p.locator("#name").fill("青叶号");
  await p.locator("#pid").fill("mine.station");
  const png = await write("png","dyed.png");
  const first = await write("pack","first.yqk.json");
  const data = JSON.parse(fs.readFileSync(first,"utf-8"));
  assert.equal(data.name, "青叶号");
  assert.deepEqual(data.permissions, ["hall.avatar"]);
  assert.equal(data.png,fs.readFileSync(png).toString("base64"));
  await p.click("#new");
  await p.waitForFunction(()=>document.querySelector("#paint").width===32);
  await p.click("#pack");
  assert(await p.locator("#message").isVisible());
  await p.locator("#file").setInputFiles(first);
  await p.waitForFunction(()=>document.querySelector("#name").value==="青叶号");
  assert.equal(await image(),dyed);
  await p.click("#copy");
  await p.selectOption("#choose","1");
  await p.click("#paste");
  await p.click("#fillrow");
  await p.locator("#version").fill("1.0.1");
  const second = await write("pack","second.yqk.json");
  execFileSync(process.env.YQK_PYTHON || "python",
    ["-B","-X","utf8","-c",`
import sys,tempfile,pathlib
sys.path.insert(0, 'scripts/yiqikan')
from yqk.avatar import inspect
from yqk.market.service import Market
with tempfile.TemporaryDirectory() as d:
    api = Market(d)
    for file,action,rows in zip(sys.argv[1:],('install','update'),(4,12)):
        data = pathlib.Path(file).read_bytes()
        info = api.dispatch('inspect',dict(package=data))[0]
        obj = info['manifest']
        api.dispatch(action,dict(id=obj['id'],version=obj['version'],grants=obj['permissions'],
                                package=data,revision=info['revision'],sha256=info['sha256']))
        worn = api.dispatch('avatar',dict(id='mine.station'))[0]
        assert inspect(worn['png'])['rows']==rows
`, first,second],{cwd:path.resolve(__dirname,".."),windowsHide:true});
});
