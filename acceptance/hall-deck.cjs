// node --test acceptance/hall-deck.cjs  （后台 Edge，使用预览端，不启动播放器）
const assert = require("node:assert/strict");
const { test, before, after } = require("node:test");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require(require.resolve("playwright-core", {
  paths: [__dirname, path.join(process.env.TEMP || ".", "yiqikan-ui-gpt-playwright")],
}));
const preview = pathToFileURL(path.resolve(__dirname, "../desktop/app/ui/preview.html")).href + "#hall";
let browser;
before(async () => {
  browser = await chromium.launch({ channel: "msedge", headless: true,
    args: ["--disable-background-networking", "--disable-extensions", "--no-first-run"] });
});
after(async () => { await browser?.close(); });

function check(name, body, viewport = { width: 1250, height: 766 }, deviceScaleFactor = 1) {
  test(name, async t => {
    // 预览页从带内嵌侧栏的单窗开始，小尺寸下要先切到独立放映窗再缩窄。
    const p = await browser.newPage({ viewport: { width: 1250, height: 766 }, locale: "zh-CN", deviceScaleFactor });
    p.setDefaultTimeout(4000);
    const errors = [];
    t.after(async () => { await p.close(); assert.deepEqual(errors, []); });
    p.on("pageerror", e => errors.push(e.message));
    await p.route(/^https?:/, route => { errors.push("不应访问网络"); return route.abort(); });
    await p.goto(preview);
    await p.waitForFunction(() => window.YqkPreview?.app.hall?.view === "room"
      && YqkPreview.app.hall.stage.actors.size > 1);
    await p.addStyleTag({ content: ".preview-ribbon { display:none }" });
    await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation",
      { role: "player", docked: "right", player_visible: true, panel_visible: true, wide: true }));
    await p.waitForSelector("#yqk-shell.hall-room.cinema.role-player");
    await p.setViewportSize(viewport);
    await p.mouse.move(viewport.width / 2, viewport.height / 3);
    // 从单窗切到双窗有过渡，等透明层和最后一次座位坐标上报。
    await p.waitForFunction(() => {
      const hall = document.querySelector(".hall");
      return hall?.offsetWidth === innerWidth && YqkPreview.app.hall.stage.actors.get("阿屿")?.spot;
    });
    await p.waitForTimeout(350);
    await body(p);
  });
}

// 测实际挖孔，而不是只检查底栏容器（容器可能横跨座位）。
const holes = p => p.evaluate(() => {
  const rect = el => el?.getBoundingClientRect().toJSON();
  const visible = el => el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true });
  const hole = id => {
    const el = document.getElementById(id), box = el.getBoundingClientRect();
    const owner = el.closest("[data-hall-hole]");
    if (!owner || !visible(el) || !el.contains(document.elementFromPoint(
      box.x + box.width / 2, box.y + box.height / 2))) return null;
    return rect(owner);
  };
  return {
    left: hole("yqk-btn-toggle"), right: hole("yqk-btn-fs"), track: hole("yqk-seek"),
    floor: Array.from(document.querySelectorAll("[data-hall-hole]")).filter(visible)
      .map(rect).find(r => r.width > innerWidth * .8 && r.height > 0 && r.bottom >= innerHeight - 6),
    screen: rect(document.getElementById("video-slot")),
  };
});

for (const viewport of [{ width: 1250, height: 766 }, { width: 650, height: 460 }]) {
  check(viewport.width + " 宽：两侧按钮可点，中间能摸头，底部可以拖进度", async p => {
    const { left, right, track, screen } = await holes(p);
    assert(left && right && track, "检查播放、全屏和进度条的透明层挖孔与点击命中");
    assert(left.left >= 0 && right.right <= viewport.width + 1 && left.right < right.left,
      "按钮牌应分居两侧，留出座位");
    for (const plate of [left, right]) {
      const above = plate.bottom <= screen.top + screen.height * .35;
      assert(plate.top >= screen.bottom - 1 || (viewport.width <= 650 && above), "按钮不能压住字幕");
    }
    assert(track.width > viewport.width * .8 && track.bottom >= viewport.height - 6
      && track.top >= Math.max(left.bottom, right.bottom) - 2, "灯带在按钮下方");
    const x = (left.right + right.left) / 2, y = left.y + left.height / 2;
    assert.equal(await p.evaluate(([x,y]) => !!document.elementFromPoint(x,y)?.closest("#yqk-deck"),
      [x,y]), false, "按钮牌之间不能被空白底栏截走点击");
    const { head, paused } = await p.evaluate(() => {
      const b = document.querySelector(".hall").getBoundingClientRect();
      const [x, y] = YqkPreview.app.hall.stage.actors.get("阿屿").spot.head;
      return { head: [b.left + x, b.top + y], paused: YqkPreview.app.getState().playback.paused };
    });
    await p.mouse.click(...head);
    await p.waitForFunction(() => {
      const act = YqkPreview.app.hall.stage.actors.get("小明").act;
      return act?.id === "pat" && act.target.name === "阿屿";
    });
    await p.waitForTimeout(320);
    assert.equal(await p.evaluate(() => YqkPreview.app.getState().playback.paused), paused);
  }, viewport);
}

check("播控收起后只留灯带，唤醒后银幕与座位不移动", async p => {
  const seats = () => p.evaluate(() => {
    const b = document.querySelector(".hall").getBoundingClientRect();
    return [...YqkPreview.app.hall.stage.actors.values()].map(a => b.top + a.spot.top[1]);
  });
  const awake = await holes(p), initial = await seats();
  await p.waitForSelector("#yqk-shell.cinema.idle", { timeout: 5500 });
  await p.waitForTimeout(350);
  const idle = await holes(p), resting = await seats();
  assert.equal(idle.left, null);
  assert.equal(idle.right, null);
  assert(idle.floor && idle.floor.height <= 6, "收起后保留约 3 像素高的地面灯带挖孔");
  await p.mouse.move(120, 220);
  await p.waitForTimeout(150);
  assert.equal(await p.locator("#yqk-shell.cinema.idle").count(), 1, "在银幕中间动不叫醒播控");
  await p.mouse.move(120, 766 - 40);
  await p.waitForSelector("#yqk-shell.cinema:not(.idle)");
  await p.waitForTimeout(350);
  const back = await holes(p);
  assert(back.left && back.right);
  assert.deepEqual(idle.screen, awake.screen);
  assert.deepEqual(back.screen, awake.screen);
  for (const positions of [initial, await seats()]) {
    assert(positions.every((y,i) => Math.abs(y - resting[i]) < 10), "座位不能随播控升降");
    assert(Math.min(...positions) >= awake.screen.bottom - awake.screen.height * .04,
      "观众头顶不应进入字幕区");
  }
});

check("个人回看时房间进度在上、个人进度在下，追赶和回房可用", async p => {
  const film = await p.locator("#video-slot").boundingBox();
  assert.equal(await p.isVisible("#yqk-seek-public"), false);
  await p.locator("[data-act=mode-solo]:visible").first().click();
  await p.evaluate(() => YqkPreview.mock.hostEvent("plugin.event", {
    plugin_id: "sync", name: "room.state",
    data: { following: false, replay: true, catchup: { direction: "behind", gap: 5, rate: 1.25, eta: 20 } },
  }));
  await p.waitForSelector("#yqk-seek-public");
  await p.waitForSelector("#yqk-deck-right [data-act=room-catchup]");
  const pub = await p.locator("#yqk-seek-public").boundingBox();
  const mine = await p.locator("#yqk-seek").boundingBox();
  assert(pub.y + pub.height <= mine.y + 1 && mine.y + mine.height >= p.viewportSize().height - 7);
  assert.deepEqual(await p.locator("#video-slot").boundingBox(), film);
  await p.locator("[data-act=room-back]:visible").click();
  await p.waitForSelector("#yqk-seek-public", { state: "hidden" });
});

check("悬停出现胶片预览，左右边缘不裁图，移开不跳转", async p => {
  // 只替换预览端没有的取帧接口，坐标换算、解码、布局仍走正式代码。
  await p.evaluate(() => {
    const { mock } = YqkPreview, request = mock.request.bind(mock);
    const canvas = document.createElement("canvas");
    canvas.width = 192; canvas.height = 108;
    const image = canvas.toDataURL("image/jpeg");
    window.seeks = [];
    mock.request = (type, data) => {
      if (type === "playback.preview") return Promise.resolve({ ...data, image });
      if (type === "control.seek") seeks.push(data);
      return request(type, data);
    };
  });
  const tip = p.locator(".yqk-seek-tip");
  for (const at of [.02, .98]) {
    const rail = await p.locator("#yqk-seek").boundingBox();
    await p.mouse.move(rail.x + rail.width * at, rail.y + rail.height / 2);
    await tip.locator("img").waitFor();
    const box = await tip.boundingBox();
    assert(box.x >= -1 && box.x + box.width <= p.viewportSize().width + 1 && box.y + box.height <= rail.y + 1,
      "预览留在窗口内、轨道上方");
    await p.mouse.move(300, 300);
    await tip.waitFor({ state: "hidden" });
  }
  assert.deepEqual(await p.evaluate(() => seeks), []);
});

check("默认、斜切、荒野进度都能指向和拖动，离开清除目标", async p => {
  await p.evaluate(() => {
    window.aims = [];
    document.getElementById("yqk-shell").addEventListener("yqk-aim", e => aims.push(e.detail));
  });
  const skins = [
    {},
    { seekbar: { hue: 128, mine: 45, tint: 1, height: 9, slant: 30, trail: .7 } },
    { wavebar: { hue: 146, mine: 48, tint: 1, sway: .95, speed: 1, tangle: .6, trail: 1 } },
  ];
  for (const skin of skins) {
    await p.evaluate(skin => {
      aims.length = 0;
      YqkPreview.mock.hostEvent("appearance.updated", { theme: null, seekbar: null, wavebar: null, ...skin });
    }, skin);
    const at = async fraction => {
      const b = await p.locator("#yqk-seek").boundingBox();
      await p.mouse.move(b.x + b.width * fraction, b.y + b.height / 2);
      await p.waitForFunction(f => Number.isFinite(aims.at(-1)) && Math.abs(aims.at(-1) - f) < .02, fraction);
    };
    await at(.2);
    await p.waitForSelector(".yqk-seek-tip");
    const row = await p.locator(".yqk-seek-stack").boundingBox();
    assert.equal(row.height, skin.wavebar ? 27 : 13);
    await p.mouse.down();
    await at(.8);
    await p.mouse.up();
    await p.mouse.move(300, 300);
    await p.waitForFunction(() => aims.at(-1) === null);
    await p.waitForSelector(".yqk-seek-tip", { state: "hidden" });
  }
});

check("H 切到前排恢复普通播放栏，再回后排恢复地面灯带", async p => {
  for (const view of ["front", "room"]) {
    await p.keyboard.press("h");
    await p.waitForFunction(view => YqkPreview.app.hall.view === view && !document.querySelector(".hall-fly"), view);
    await p.waitForTimeout(300);
    assert.equal(await p.locator("#yqk-shell.hall-room").count(), view === "room" ? 1 : 0);
    const seek = await p.locator("#yqk-seek").boundingBox();
    const play = await p.locator("#yqk-btn-toggle").boundingBox();
    assert.equal(seek.y > play.y, view === "room");
    assert.equal(await p.locator("#yqk-header #yqk-deck-title").count(), view === "room" ? 1 : 0);
    assert.equal(await p.locator("#yqk-deck-title").count(), 1);
    if (view === "front") {
      assert.equal(await p.locator("#video-slot").evaluate(el => el.style.margin), "");
    }
  }
});

check("最窄窗口八人坐满时，按钮、状态牌和提示不挡脸，菜单仍可用", async p => {
  await p.evaluate(() => YqkPreview.mock.hostEvent("plugin.event", {
    plugin_id: "sync", name: "room.state",
    data: { members: [{name:"小明", me:true}, ...["阿屿","云","松","澄","橘","麦","梅"].map(name => ({name}))] },
  }));
  await p.waitForFunction(() => {
    const actors = [...YqkPreview.app.hall.stage.actors.values()];
    return actors.length === 8 && actors.every(a => a.spot && !a.walk);
  }, undefined, { timeout: 8000 });
  await p.mouse.move(200, p.viewportSize().height - 30);
  const {left, right, screen} = await holes(p);
  assert(left && right && left.right < right.left, "提示未盖住按钮");
  assert(Math.max(left.bottom, right.bottom) < screen.top + screen.height * .35);
  const clear = await p.evaluate(() => {
    const b = document.querySelector(".hall").getBoundingClientRect();
    return [...YqkPreview.app.hall.stage.actors.values()].every(a => {
      const [x,y] = a.spot.head;
      return !document.elementFromPoint(x + b.left, y + b.top)?.closest("#yqk-deck");
    });
  });
  assert(clear);
  await p.locator("#yqk-btn-rate").click();
  const menu = await p.locator("#yqk-tools").boundingBox();
  assert(menu && menu.y >= right.bottom && menu.y + menu.height <= p.viewportSize().height);
  await p.keyboard.press("Escape");
  await p.locator("[data-act=mode-solo]:visible").first().click();
  await p.waitForSelector("#yqk-seek-public");
  const status = await p.locator("#yqk-deck-right").boundingBox();
  assert(status && status.y + status.height <= left.top);
  await p.locator("#yqk-deck-right [data-act=room-back]").click();
  await p.waitForSelector("#yqk-seek-public", { state: "hidden" });
}, { width: 480, height: 300 });

check("125% 缩放下固定控制栏，锁屏和解锁都不残留胶片或指向", async p => {
  await p.evaluate(() => {
    window.lastAim = null;
    document.getElementById("yqk-shell").addEventListener("yqk-aim", e => { lastAim = e.detail; });
    YqkPreview.mock.hostEvent("window.presentation",
      {role:"player", docked:"right", player_visible:true, panel_visible:true, wide:false});
  });
  // 固定顶栏显隐会改变舞台高度。CSS 类先切换，透明层下一帧才收到新画面坐标。
  const aligned = () => p.waitForFunction(() => {
    const { h, pic } = YqkPreview.app.hall.stage.state;
    const area = document.getElementById("yqk-stage").getBoundingClientRect();
    const video = document.getElementById("video-slot").getBoundingClientRect();
    return h === Math.round(area.height) && pic.w === Math.round(video.width) && pic.h === Math.round(video.height);
  });
  await p.waitForSelector("#yqk-shell.hall-room:not(.cinema)");
  await aligned();
  const {left,right,screen,track} = await holes(p);
  assert(left && right && track && left.top > screen.bottom && right.top > screen.bottom);
  await p.mouse.move(track.width * .35, track.y + track.height / 2);
  await p.waitForFunction(() => lastAim > .3 && !document.querySelector(".yqk-seek-tip").hidden);
  await p.keyboard.press("l");
  await p.waitForSelector("#yqk-shell.locked");
  await aligned();
  await p.mouse.move(170,210);
  await p.waitForFunction(() => lastAim === null && document.querySelector(".yqk-seek-tip").hidden);
  assert.equal((await holes(p)).floor, undefined);
  await p.keyboard.press("l");
  await p.waitForSelector("#yqk-shell.hall-room:not(.locked,.cinema)");
  await aligned();
  const back = await holes(p);
  assert(back.left && back.right && back.track);
  assert.deepEqual(back.screen, screen);
}, {width: 1250, height: 766}, 1.25);

check("荒野灯带为展开提前留位，靠近不再抬人或移动银幕", async p => {
  await p.evaluate(() => YqkPreview.mock.hostEvent("appearance.updated", {
    theme: null, seekbar: null,
    wavebar: { hue: 146, mine: 48, tint: 1, sway: .95, speed: 1, tangle: .6, trail: 1 },
  }));
  await p.waitForFunction(() => YqkPreview.app.hall.stage.state.floor >= 27);
  const screen = await p.locator("#video-slot").boundingBox();
  const rail = p.locator(".yqk-seek-stack");
  const low = await rail.boundingBox();
  assert.equal(low.height, 13);
  const floor = () => p.evaluate(() => YqkPreview.app.hall.stage.state.floor);
  const reserve = await floor();
  await p.mouse.move(low.x + low.width * .3, low.y + low.height / 2);
  await p.waitForFunction(() => document.querySelector(".yqk-seek-stack").offsetHeight === 27);
  assert.equal(await floor(), reserve);
  assert.deepEqual(await p.locator("#video-slot").boundingBox(), screen);
  await p.mouse.move(300, 300);
  await p.waitForFunction(() => document.querySelector(".yqk-seek-stack").offsetHeight === 13);
  assert.equal(await floor(), reserve);
  assert.deepEqual(await p.locator("#video-slot").boundingBox(), screen);
});
