// node --test acceptance/together.cjs  （后台 Edge，使用预览端，不启动播放器）
// 成员状态、心跳同频和票夹。规则以房间服务器和播放端为准，这里看页面照着做得对不对。
const assert = require("node:assert/strict");
const { test, before, after } = require("node:test");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require(require.resolve("playwright-core", {
  paths: [__dirname, path.join(process.env.TEMP || ".", "yiqikan-ui-gpt-playwright")],
}));
const app = path.resolve(__dirname, "../desktop/app"), preview = pathToFileURL(path.join(app, "ui/preview.html")).href;
let browser;
before(async () => {
  browser = await chromium.launch({ channel: "msedge", headless: true,
    args: ["--disable-background-networking", "--disable-extensions", "--no-first-run"] });
});
after(async () => { await browser?.close(); });

/** role 是哪个窗口；hall 是不是坐进放映厅；preset 是演示场景。 */
function check(name, { role = "player", hall = false, preset = "room", size = { width: 1200, height: 720 }, clock = false, calm = false }, body) {
  test(name, async t => {
    const c = await browser.newContext({ viewport: size, locale: "zh-CN", reducedMotion: calm ? "reduce" : "no-preference" }), p = await c.newPage(), errors = [];
    p.setDefaultTimeout(4000);
    t.after(async () => { await c.close(); assert.deepEqual(errors, []); });
    p.on("pageerror", e => errors.push(e.message));
    await p.route(/^https?:/, r => { errors.push("不应访问网络"); return r.abort(); });
    if (clock) await p.clock.install({ time: new Date("2026-12-30T21:00:00") });
    await p.goto(preview + (hall ? "#hall" : ""), { timeout: 15000 });
    await p.locator(`[data-preset="${preset}"]`).click();
    await p.addStyleTag({ content: ".preview-ribbon { display: none }" });
    await p.evaluate(role => {
      const { mock, app } = YqkPreview, ask = mock.request;
      mock.setEngine("mpv");
      window.sent = [];                                    // 发给房间和播放端的
      mock.request = (type, d) => { sent.push([d?.action || type, d?.args || d]); return window.refuse?.(type, d) ? Promise.reject(window.refuse(type, d)) : ask.call(mock, type, d); };
      window.of = kind => sent.filter(s => s[0] === kind).map(s => s[1]);
      window.st = app.getState();
      window.said = () => document.querySelector("#yqk-toast")?.innerText || "";
      window.quietly = () => document.querySelectorAll("#yqk-toast button").forEach(b => b.click());
      if (role !== "combined") mock.hostEvent("window.presentation", { role, docked: "right", player_visible: role === "player", panel_visible: true, wide: true });
    }, role);
    const settle = ms => clock ? p.clock.runFor(ms) : p.waitForTimeout(ms);
    await settle(400);
    await p.evaluate(() => quietly());
    await body(p, settle);
  });
}
const PEERS = ".yqk-peers", CHIP = "#yqk-company";

// The demo starts with the room occupied. Switch to an empty room without
// handing the mock bridge any local filenames except in its private reply.
const emptyVisit = async p => p.evaluate(() => {
  const { mock } = YqkPreview, request = mock.request.bind(mock);
  const members = [{ name: "小明", me: true }, { name: "阿屿" }];
  window.hint = { room_session: "visit",
    candidate: { source: "queue", id: "it_1122334455", title: "星夜 E05", next_title: "星夜 E06", episode: 6, by: "阿屿" } };
  window.roomEvent = data => mock.hostEvent("plugin.event", { plugin_id: "sync", name: "room.state", data });
  mock.request = (type, args) => {
    if (type === "diary.reunion") {
      sent.push([type, args]);
      return Promise.resolve(structuredClone(hint));
    }
    return request(type, args);
  };
  roomEvent({ active: true, connecting: false, me: "小明", current_id: null, room_session: "visit", members });
});

check("老朋友的下一集留在本机，点开后变更候选就撤回，不触发任何播放或分享", { role: "panel", size: { width: 330, height: 720 } }, async p => {
  await emptyVisit(p);
  await p.waitForSelector(".yqk-reunion");
  assert.match(await p.innerText(".yqk-reunion"), /星夜 E05/);
  assert.equal(await p.locator("#yqk-room-members .yqk-reunion").count(), 0);
  await p.evaluate(() => YqkPreview.mock.hostEvent("diary.reunion", hint));
  assert.equal(await p.locator(".yqk-reunion").count(), 1);
  await p.click("[data-act=reunion-review]");
  await p.waitForSelector("[data-act=reunion-play]");
  assert.match(await p.innerText(".yqk-reunion"), /星夜 E06/);
  await p.evaluate(() => { hint.candidate.id = "it_1234567890"; });
  await p.click("[data-act=reunion-play]");
  await p.waitForSelector(".yqk-reunion", { state: "detached" });
  assert.equal(await p.evaluate(() => sent.some(([op]) => ["room.add", "room.share", "room.select", "queue.select", "history.resume"].includes(op))), false);
  assert.equal(await p.evaluate(() => sent.some(([,d]) => /星夜/.test(JSON.stringify(d)))), false);
});

check("重逢提示在成员离开、票夹更新或选定影片后收起，过期事件不能带回", { role: "panel" }, async p => {
  await emptyVisit(p);
  await p.waitForSelector(".yqk-reunion");
  await p.evaluate(() => {
    roomEvent({ members: [{ name: "小明", me: true }] });
    YqkPreview.mock.hostEvent("diary.reunion", hint);
  });
  assert.equal(await p.locator(".yqk-reunion").count(), 0);
  await p.evaluate(() => roomEvent({ members: [{ name: "小明", me: true }, { name: "阿屿" }] }));
  await p.waitForSelector(".yqk-reunion");
  await p.evaluate(() => {
    roomEvent({ current_id: "1" });
    YqkPreview.mock.hostEvent("diary.reunion", hint);
  });
  assert.equal(await p.locator(".yqk-reunion").count(), 0);
  await p.evaluate(() => roomEvent({ current_id: null }));
  await p.waitForSelector(".yqk-reunion");
  await p.evaluate(() => {
    YqkPreview.mock.hostEvent("diary.updated", { revision: 11 });
    YqkPreview.mock.hostEvent("diary.reunion", hint);
  });
  assert.equal(await p.locator(".yqk-reunion").count(), 0);
});

check("双窗中放映窗不重复查票、不重复弹出本机重逢提示", {}, async p => {
  await emptyVisit(p);
  await p.evaluate(() => YqkPreview.mock.hostEvent("diary.reunion", hint));
  assert.equal(await p.locator(".yqk-reunion").count(), 0);
  assert.equal(await p.evaluate(() => of("diary.reunion").length), 0);
});

check("自建中继隐藏凭据，换节点或换邀请要重新确认，旧桥不开放入口", { role: "panel", preset: "empty", size: { width: 320, height: 720 } }, async p => {
  const invite = ["YQK4-relay", "[::1]:19090", "1".repeat(32), "x".repeat(43), "y".repeat(43), "eQ"].join(" ");
  await p.evaluate(text => YqkPreview.app.openJoinWithInvite(text), invite);
  await p.waitForSelector(".yqk-relay-check");
  assert.match(await p.innerText(".yqk-relay-check"), /\[::1\]:19090/);
  assert.equal(await p.getAttribute("#yqk-join-invite", "type"), "password");
  assert.equal(await p.getAttribute("#yqk-join-invite", "value"), null);
  const go = p.locator("#yqk-form-join [type=submit]");
  assert.equal(await go.isEnabled(), false);
  await p.check("#yqk-relay-consent");
  assert.equal(await go.isEnabled(), true);
  await p.fill("#yqk-join-invite", invite.replace("19090", "19091"));
  assert.equal(await go.isEnabled(), false);
  assert.equal(await p.isChecked("#yqk-relay-consent"), false);
  await p.fill("#yqk-join-invite", invite.replace("[::1]", "<svg/onload=alert()>"));
  assert.equal(await go.isEnabled(), false);
  assert.equal(await p.locator(".yqk-relay-check svg").count(), 0);
  assert.equal(await p.evaluate(() => YqkNetwork.markup(false).includes('value="relay"')), false);
  await p.fill("#yqk-join-invite", "YQK4-lan test");
  assert.equal(await go.isEnabled(), true);
  assert.equal(await p.evaluate(() => of("room.join").length), 0);
  assert.equal(await p.evaluate(() => JSON.stringify(localStorage).includes("YQK4-relay")), false);
});

// -------------------------------------------------------------------------------- 成员在干什么
check("新旧两种说法都认得，顶栏、成员列表和名牌上是同一套话，自己不算", { role: "combined" }, async p => {
  const read = (m, online) => p.evaluate(([m, online]) => { const r = YqkPresence.read(m, online); return [r.state, r.text, r.stuck]; }, [m, online]);
  assert.deepEqual(await read({ activity: "buffering", status: "watching" }), ["buffering", "缓冲中", 2], "新字段说了就听新的");
  assert.deepEqual(await read({ status: "buffering" }), ["buffering", "缓冲中", 2]);
  assert.deepEqual(await read({ activity: "以后才有的", missing: true }), ["missing", "缺片", 3], "认不出的当没说");
  assert.deepEqual([await read({ activity: "loading" }, true), await read({ activity: "loading" }, false)].map(r => r[1]), ["解析中", "打开中"]);
  assert.deepEqual(await read({ activity: "rewinding", lag_s: 12.4 }), ["away", "落后 12 秒", 0]);
  assert.equal((await read({ activity: "rewinding", lag_s: -200 }))[1], "超前 3:20");
  assert.equal((await read({ activity: "rewinding", lag_s: NaN }))[1], "自己看");
  assert.deepEqual(await read({ status: "watching" }), ["watching", "", 0]);
  const peers = () => p.locator(PEERS).innerText().then(t => t.replace(/\s+/g, ""));
  assert.match(await peers(), /2人$/);
  for (const [activity, lag, text] of [["buffering", null, "阿屿缓冲中"], ["missing", null, "阿屿缺片"], ["rewinding", 12, "阿屿落后12秒"], ["ready", null, "2人"]]) {
    await p.evaluate(([a, l]) => YqkPreview.mock.setActivity("阿屿", a, l), [activity, lag]);
    assert((await peers()).endsWith(text), activity + " " + await peers());
  }
  await p.evaluate(() => YqkPreview.mock.setActivity("小明", "missing"));
  assert.match(await peers(), /2人$/, "自己怎么了不用别人告诉");
  await p.evaluate(() => YqkPreview.mock.setActivity("阿屿", "rewinding", 12));
  const row = p.locator(".yqk-member", { hasText: "阿屿" });
  assert.match((await row.innerText()).replace(/\s+/g, " "), /落后 12 秒/);
  await p.evaluate(() => { YqkPreview.mock.setActivity("阿屿", "paused"); });
  assert.match(await row.innerText(), /自己停着/);
});

check("朋友卡住过一会儿才提，写清多久，能点「等一下」，好了说一声再走", { clock: true }, async (p, settle) => {
  const chip = p.locator(CHIP), text = () => chip.innerText().then(t => t.replace(/\s+/g, " ").trim());
  const act = (...a) => p.evaluate(a => YqkPreview.mock.setActivity(...a), a);
  await act("阿屿", "buffering");
  await settle(1200);
  assert.equal(await chip.isVisible(), false, "一闪而过的不提");
  await settle(500);
  assert.match(await text(), /阿屿 缓冲中 1 秒 等一下$/);
  assert(await chip.evaluate(e => e.hasAttribute("data-video-hole") && getComputedStyle(e).translate === "none"), "画面上的框只能淡入");
  await settle(6000);
  assert.match(await text(), /缓冲中 ?[67] 秒/);
  const at = await chip.boundingBox();
  await p.locator(CHIP + " button").click();
  assert.equal(await p.evaluate(() => of("room.pause_wait").length), 1);
  await p.evaluate(() => YqkPreview.mock.request("control.play", { scope: "room" }));
  await act("阿屿", "ready");
  await settle(60);
  assert.match(await text(), /阿屿 好了$/, "已经在放了就只说一声");
  assert.equal((await chip.boundingBox()).x, at.x);
  await settle(1500);
  assert.equal(await chip.isVisible(), false);
  await act("阿屿", "missing");
  await settle(1700);
  assert.match(await text(), /阿屿 缺片$/, "缺片等也没用，不给「等一下」");
  await act("阿屿", "ready");
  await settle(3000);
  await act("阿屿", "buffering");
  await settle(900);
  await act("阿屿", "ready");
  await settle(3000);
  assert.equal(await chip.isVisible(), false, "没到时候就好了，当没发生过");
});

check("鼠标伸过去时顶栏滑出来，小条不溜走，按着的按钮不会被换掉", { clock: true }, async (p, settle) => {
  await p.mouse.move(600, 300);
  await settle(4000);
  assert(await p.locator("#yqk-shell.idle").count(), "播控先收着");
  await p.evaluate(() => YqkPreview.mock.setActivity("阿屿", "buffering"));
  await settle(1700);
  const chip = p.locator(CHIP), at = await chip.boundingBox(), b = await p.locator(CHIP + " button").boundingBox();
  await p.mouse.move(600, 4);
  await settle(400);
  const bar = await p.locator("#yqk-header").boundingBox();
  assert(bar?.height > 30, "顶栏出来了");
  assert.deepEqual(await chip.boundingBox(), at);
  assert(at.y >= bar.y + bar.height, "也不压着顶栏");
  await p.mouse.move(b.x + b.width / 2, b.y + b.height / 2);
  await p.mouse.down();
  await settle(2300);                                      // 秒数跳了两下
  assert.match(await chip.innerText(), /4 秒/);
  assert.deepEqual(await chip.boundingBox(), at, "跳秒数时宽窄也不变");
  await p.mouse.up();
  assert.equal(await p.evaluate(() => of("room.pause_wait").length), 1);
});

check("点过「等一下」，朋友好了小条上就递「接着放」，本来就停着的不多嘴", { clock: true }, async (p, settle) => {
  const chip = p.locator(CHIP), text = () => chip.innerText().then(t => t.replace(/\s+/g, " ").trim()), paused = () => p.evaluate(() => st.playback.paused);
  const act = (...a) => p.evaluate(a => YqkPreview.mock.setActivity(...a), a);
  await act("阿屿", "buffering");
  await settle(1700);
  await p.locator(CHIP + " button").click();
  await settle(1100);
  assert.equal(await paused(), true);
  assert.match(await text(), /阿屿 缓冲中 \d 秒 停着等$/, "已经停了就不再给「等一下」");
  await act("阿屿", "ready");
  await settle(60);
  assert.match(await text(), /阿屿 好了 接着放$/);
  await settle(6000);
  assert.match(await text(), /接着放$/, "等人点，不急着走");
  await p.evaluate(() => { window.go = document.querySelector("#yqk-company button"); });
  await p.locator(CHIP + " button").click();
  assert(await p.evaluate(() => go.isConnected || !st.playback.paused));
  assert.deepEqual(await p.evaluate(() => of("control.play").map(a => a.scope)), ["room"]);
  assert.equal(await paused(), false);
  await settle(1500);
  assert.equal(await chip.isVisible(), false);
  await p.evaluate(() => YqkPreview.mock.request("control.pause", { scope: "room" }));
  await act("阿屿", "loading");
  await settle(1700);
  assert.match(await text(), /解析中|打开中/);
  assert.equal(await p.locator(CHIP + " button").count(), 0, "大家自己停的，跟他没关系");
  await act("阿屿", "ready");
  await settle(1500);
  assert.match(await text().catch(() => "好了"), /好了$/);
  await settle(1500);
  assert.equal(await chip.isVisible(), false);
});

check("坐在放映厅里时写在椅背名牌上，左上角不重复说", { hall: true }, async p => {
  await p.waitForFunction(() => YqkPreview.app.hall?.view === "room" && YqkPreview.app.hall.stage.actors.size > 1);
  await p.evaluate(() => YqkPreview.mock.setActivity("阿屿", "rewinding", 12));
  await p.waitForFunction(() => YqkPreview.app.hall.stage.actors.get("阿屿")?.note === "阿屿 · 落后 12 秒");
  await p.evaluate(() => YqkPreview.mock.setActivity("阿屿", "buffering"));
  await p.waitForFunction(() => { const m = YqkPreview.app.hall.stage.actors.get("阿屿"); return m?.note === "阿屿 · 缓冲中" && m.brief === "缓冲中"; });
  await p.waitForTimeout(1900);
  assert.equal(await p.locator(CHIP).isVisible(), false);
  // 靠近看的时候小人平时藏在画面底下，打瞌睡的 z 也别自己飘出来
  await p.evaluate(() => { quietly(); YqkPreview.app.hall.setView("front"); for (const m of YqkPreview.app.hall.stage.actors.values()) { m.fidget = 1e3; m.glance = null; } });      // 别自己探头张望
  await p.waitForFunction(() => YqkPreview.app.hall.view === "front" && YqkPreview.app.hall.stage.actors.get("阿屿")?.peek < .1);
  // Rendering on a busy private desktop caps dt at 60 ms. Wait for existing
  // particles to leave, then watch a full doze cycle for any new ones.
  await p.waitForFunction(() => document.querySelector(".hall-air").hidden, null, { timeout: 7000 });
  for (let i = 0; i < 12; i++) { assert(await p.evaluate(() => document.querySelector(".hall-air").hidden)); await p.waitForTimeout(130); }
});

// -------------------------------------------------------------------------------- 按集续配
for (const role of ["panel", "player"]) check("上回挑过自己的版本，下一集点一下就接着放（" + (role === "panel" ? "面板" : "放映窗") + "）", { role, preset: "missing", size: role === "panel" ? { width: 360, height: 760 } : undefined }, async p => {
  const bar = p.locator("#yqk-stage-banner"), text = () => bar.innerText().then(t => t.replace(/\s+/g, " ").trim()), offer = (...a) => p.evaluate(a => YqkPreview.mock.setOffer(...a), a);
  assert.match(await text(), /未找到房间影片/);
  await offer(2, "海边的录像厅 02.mkv");
  await p.waitForSelector("[data-act=room-episode]");
  assert.match(await text(), /上次那个文件夹里有 第 2 集 ?海边的录像厅 02\.mkv 换一个… 放这一集/);
  assert(await p.evaluate(() => { const b = document.getElementById("yqk-stage-banner"); return b.scrollWidth <= b.clientWidth + 1; }), "长文件名不往外挤");
  const ids = await p.evaluate(() => ({ room_session: st.room.session, room_item_id: String(st.room.currentItemId) }));
  assert.deepEqual(await p.evaluate(() => of("room.episode_candidate")), [ids], "只带会话和条目，同一次只问一遍");
  // 房间一直在报状态，手底下的按钮不能换
  await p.evaluate(async () => { window.b = document.querySelector("[data-act=room-episode]"); for (let i = 0; i < 4; i++) { YqkPreview.mock.setActivity("阿屿", i % 2 ? "ready" : "buffering"); await new Promise(r => setTimeout(r, 30)); } });
  assert.equal(await p.evaluate(() => b.isConnected), true);
  // 票过期了：说清楚，回到自己选，不自己重试
  await p.evaluate(() => { window.refuse = (t, d) => d?.action === "room.match_episode" && { code: "STALE_MEDIA", message: "x" }; b.click(); });
  await p.waitForFunction(() => /用不上了/.test(said()));
  assert.match(await text(), /未找到房间影片.*选择本机视频/);
  assert.equal(await p.evaluate(() => of("room.episode_candidate").length), 1);
  await p.evaluate(() => { window.refuse = null; quietly(); });
  // 没给文件名时只说第几集；换了一集重新问
  await offer(null);
  await offer(3);
  await p.waitForSelector("[data-act=room-episode]");
  assert.match(await text(), /文件夹里有 第 3 集 换一个…/);
  await p.locator("[data-act=room-episode]").click();
  await p.waitForFunction(() => st.room.substitute && !st.room.missingFile && st.playback.loaded);
  assert.deepEqual(await p.evaluate(() => of("room.match_episode").at(-1)), { ...ids, token: "t2" });
  assert.equal(await p.locator("[data-act=room-episode]").isVisible(), false);
});

// -------------------------------------------------------------------------------- 心跳
const PULSE = ".yqk-pulse", tags = p => p.evaluate(() => [...document.querySelectorAll(".yqk-pulse b")].map(b => [b.textContent, b.className]));
/** 光在哪儿：上沿、两侧和正中间各有多亮。 */
const light = p => p.evaluate(() => {
  const c = document.querySelector(".yqk-pulse canvas"), g = c.getContext("2d"), sum = (x, y, w, h) => { const d = g.getImageData(x, y, w, h).data; let n = 0; for (let i = 3; i < d.length; i += 4) n += d[i]; return Math.round(n / (d.length / 4)); };
  const { width: w, height: h } = c;
  return { top: sum(w * .4, 0, w * .2, 4), left: sum(0, 0, 4, h), right: sum(w - 4, 0, 4, h), middle: sum(w * .25, h * .3, w * .5, h * .65) };
});

check("盲按不叫出播控，短按和蓄力分三档，按太密不算，打字时不抢", { clock: true }, async (p, settle) => {
  await p.mouse.move(600, 300);
  await settle(4000);
  assert(await p.locator("#yqk-shell.idle").count(), "播控先收着");
  await p.keyboard.press("e");
  await settle(60);
  assert.deepEqual(await p.evaluate(() => of("room.pulse").map(a => [a.kind, a.strength])), [["tap", 1]]);
  assert(await p.locator("#yqk-shell.idle").count(), "按 E 不把播控叫出来");
  assert.deepEqual((await tags(p)).map(t => t[0]), ["小明"], "自己的先亮，不等房间回话");
  await p.keyboard.press("e");
  await settle(20);
  assert.equal(await p.evaluate(() => of("room.pulse").length), 1, "连着猛按不算");
  await settle(1500);
  for (const [ms, strength] of [[600, 2], [1500, 3]]) {
    await p.keyboard.down("e");
    await settle(ms / 2);
    await p.keyboard.down("e");                            // 按住时系统会一直重复
    await settle(ms / 2);
    assert((await light(p)).left + (await light(p)).right > 0, "蓄力时自己那侧亮着");
    await p.keyboard.up("e");
    await settle(900);
    assert.deepEqual(await p.evaluate(() => { const a = of("room.pulse").at(-1); return [a.kind, a.strength, Object.keys(a).sort().join()]; }), ["hold", strength, "kind,room_session,strength"]);
  }
  assert.equal(await p.evaluate(() => of("room.pulse").length), 3);
  await p.keyboard.down("e");
  await settle(500);
  await p.evaluate(() => dispatchEvent(new Event("blur")));
  await p.keyboard.up("e");
  await settle(200);
  assert.equal(await p.evaluate(() => of("room.pulse").length), 3, "切走了就作罢");
});

check("朋友按了从他那侧亮起，差不多同时按才同频，次数以房间为准，光不进画面中间", { clock: true }, async (p, settle) => {
  const beat = (...a) => p.evaluate(a => YqkPreview.mock.pulse(...a), a);
  await beat("阿屿", "tap", 1);
  await settle(120);
  assert.deepEqual(await tags(p), [["阿屿", "on-right"]]);
  let now = await light(p);
  assert(now.right > now.left && now.middle === 0, JSON.stringify(now));
  assert.match(await p.evaluate(() => said()), /阿屿 发来一下心跳，按 E 回一个/);
  await settle(3000);
  assert.equal(await p.locator(PULSE).isVisible(), false, "演完就撤");
  assert(!(await tags(p)).length);
  await p.keyboard.press("e");                             // 隔了 3 秒，不算同时
  await settle(100);
  assert.deepEqual(await tags(p), [["小明", "on-left"]]);
  await settle(700);
  await beat("阿屿", "hold", 2);
  await settle(120);
  assert.deepEqual((await tags(p)).sort(), [["小明同频", "on-left gold"], ["阿屿同频", "on-right gold"]]);
  await settle(460);
  now = await light(p);
  assert(now.top > 60, "在上沿碰到一起 " + JSON.stringify(now));
  assert(now.middle < 2, "中间不亮，字幕看得清 " + JSON.stringify(now));
  await settle(3000);
  await beat("阿屿", "tap", 1);
  await settle(300);
  await p.keyboard.press("e");
  await settle(150);
  assert.deepEqual((await tags(p)).map(t => t[0]).sort(), ["小明同频 ×2", "阿屿同频 ×2"]);
  // 不在房间里的人、别的房间的消息都不理
  await settle(3000);
  await p.evaluate(() => { for (const d of [{ by: "路人", strength: 1 }, { by: "阿屿", strength: 1, room_session: "别的房间" }, { strength: 1 }, null]) YqkPreview.mock.hostEvent("plugin.event", { plugin_id: "sync", name: "room.pulse", data: d }); });
  await settle(100);
  assert.deepEqual(await tags(p), []);
});

check("少动一点的设置下光不跑，只在原地亮一下", { clock: true, calm: true }, async (p, settle) => {
  await p.evaluate(() => { YqkPreview.mock.pulse("阿屿", "tap", 1); });
  await settle(120);
  assert((await light(p)).right > 0);
  await settle(300);
  assert.equal((await light(p)).top, 0);
});

check("旧房间只提示一次，自己看时不发，按了也不会误伤别的键", {}, async p => {
  await p.evaluate(() => { YqkPreview.mock.hostEvent("plugin.event", { plugin_id: "sync", name: "room.state", data: { active: true, pulse: false } }); });
  assert.equal(await p.locator("[data-beat]").count(), 0, "旧房间不摆那颗心");
  await p.keyboard.press("e");
  assert.match(await p.evaluate(() => said()), /房主那边还是旧版/);
  await p.evaluate(() => quietly());
  await p.keyboard.press("e");
  await p.waitForTimeout(80);
  assert.deepEqual([await p.evaluate(() => said().trim()), await p.evaluate(() => of("room.pulse").length)], ["", 0]);
  await p.evaluate(() => { YqkPreview.mock.hostEvent("plugin.event", { plugin_id: "sync", name: "room.state", data: { active: true, pulse: true, following: false, private: true } }); });
  await p.keyboard.press("e");
  assert.match(await p.evaluate(() => said()), /回到房间一起看的时候再按/);
  assert.equal(await p.evaluate(() => of("room.pulse").length), 0);
});

check("小面板里点那颗心也行，朋友按了心会亮，打字时按 E 只是打字", { role: "panel", size: { width: 360, height: 760 } }, async p => {
  const heart = p.locator("[data-beat]");
  await p.locator("#yqk-chat-input").pressSequentially("hey");
  assert.equal(await p.locator("#yqk-chat-input").inputValue(), "hey");
  assert.equal(await p.evaluate(() => of("room.pulse").length), 0);
  await heart.click();
  await p.waitForFunction(() => of("room.pulse").length === 1);
  assert(await heart.evaluate(b => b.classList.contains("beat")));
  await p.waitForTimeout(400);
  const b = await heart.boundingBox();
  await p.mouse.move(b.x + 8, b.y + 8);
  await p.mouse.down();
  await p.waitForTimeout(500);
  await p.mouse.move(20, 20);                              // 按着滑出去再松也算
  await p.mouse.up();
  assert.deepEqual(await p.evaluate(() => of("room.pulse").at(-1).kind), "hold");
  await heart.focus();
  await p.waitForTimeout(350);
  await p.keyboard.press("Enter");
  assert.equal(await p.evaluate(() => of("room.pulse").length), 3, "只用键盘也能发");
  await p.waitForTimeout(3000);
  await p.evaluate(() => YqkPreview.mock.pulse("阿屿", "tap", 1));
  await p.waitForFunction(() => document.querySelector("[data-beat]").classList.contains("beat"));
  assert.equal(await p.locator(PULSE).count(), 0, "这个窗口没有画面，不画光");
});

check("坐在放映厅里同频时互相看一眼，散场小票上记一笔，换片从头数", { hall: true }, async p => {
  await p.waitForFunction(() => YqkPreview.app.hall?.view === "room" && ["小明", "阿屿"].every(n => { const a = YqkPreview.app.hall.stage.actors.get(n); return a?.spot && !a.walk; }));
  await p.evaluate(() => { YqkPreview.mock.pulse("阿屿", "tap", 1); YqkPreview.mock.pulse("小明", "tap", 1); });
  await p.waitForFunction(() => ["小明", "阿屿"].every(n => YqkPreview.app.hall.stage.actors.get(n).glance));
  await p.evaluate(() => YqkPreview.mock.setEnded());
  await p.locator(".hall-ticket").waitFor({ state: "visible", timeout: 5000 });
  assert.match((await p.locator(".hall-ticket").innerText()).replace(/\s+/g, ""), /×1同频|同频×1/);
});

test("正式页面：没坐进放映厅时，心跳借透明层画，过几秒没人按就还回去", async t => {
  const c = await browser.newContext({ viewport: { width: 1100, height: 680 }, locale: "zh-CN" }), errors = [];
  t.after(async () => { await c.close(); assert.deepEqual(errors, []); });
  c.on("weberror", e => errors.push(e.error().message));
  await c.route(/^https?:/, r => {
    const u = new URL(r.request().url());
    if (u.origin !== "https://ui.yiqikan.example") { errors.push("不应访问网络 " + u.href); return r.abort(); }
    return r.fulfill({ path: path.join(app, u.pathname) });
  });
  await c.addInitScript({ path: path.join(app, "ui/mock-client.js") });
  await c.addInitScript(() => {
    if (!location.pathname.endsWith("index.html")) return;
    localStorage.setItem("yqk.hall", JSON.stringify({ room: "off", solo: "off", met: true, told: true }));
    const mock = YqkMockClient.create(), hear = [], post = d => setTimeout(() => hear.forEach(f => f({ data: JSON.parse(JSON.stringify(d)) })));
    const state = { bridge: true, player: true, role: "player", docked: "right", player_visible: true, panel_visible: true, wide: true, aspect: 16 / 9 };
    mock.hall = "layer";
    mock.loadPreset("room");
    window.host = { state, mock, asked: [], event: (type, payload) => post({ event: true, type, payload }) };
    mock.onEvent(e => e.type.startsWith("window.") || host.event(e.type, e.payload));
    window.chrome = { webview: { addEventListener: (name, f) => hear.push(f), async postMessage({ id, type, payload }) {
      host.asked.push([type, payload]);
      const fresh = !host.asked.slice(0, -1).some(a => a[0] === "window.hall");
      if (type === "window.hall" && payload.on && fresh) await openLayer();
      const mine = { "window.state": state, "window.compact": state, "window.hall": { layer: true, fresh }, "window.track": null, "window.video": null, "control.subtitle_room": {} };
      try { post({ id, ok: true, data: type in mine ? mine[type] : await mock.request(type, payload) }); }
      catch (e) { post({ id, ok: false, error: { code: e.code, message: e.message } }); }
    } } };
  });
  const p = await c.newPage(), layer = await c.newPage();
  p.setDefaultTimeout(8000); layer.setDefaultTimeout(8000);
  await p.exposeFunction("openLayer", async () => { await layer.goto("https://ui.yiqikan.example/hall.html"); });
  await p.goto("https://ui.yiqikan.example/index.html");
  await p.waitForSelector("#yqk-shell.role-player.in-room.cinema");
  const asked = () => p.evaluate(() => host.asked.filter(a => a[0] === "window.hall").map(a => a[1].on));
  assert.deepEqual(await asked(), [], "没用到就不开");
  await p.evaluate(() => host.mock.pulse("阿屿", "tap", 1));
  await layer.waitForFunction(() => document.querySelector(".yqk-pulse b")?.textContent === "阿屿");
  assert.equal(await p.locator(".yqk-pulse").count(), 0, "画在透明层，不在影片背后");
  assert.deepEqual(await layer.evaluate(() => { const r = document.querySelector(".yqk-pulse").getBoundingClientRect(); return [r.left, r.width]; }),
    await p.evaluate(() => { const r = document.getElementById("video-slot").getBoundingClientRect(); return [Math.round(r.left), Math.round(r.width)]; }));
  await p.keyboard.press("e");
  await p.waitForTimeout(300);
  assert.deepEqual(await asked(), [true], "接着按不用重开");
  await p.waitForFunction(() => host.asked.filter(a => a[0] === "window.hall").at(-1)[1].on === false, null, { timeout: 7000 });
  await p.evaluate(() => host.mock.pulse("阿屿", "tap", 1));
  await layer.waitForFunction(() => document.querySelector(".yqk-pulse b")?.textContent === "阿屿");
  assert.deepEqual(await asked(), [true, false, true]);
  // 小条两头是圆的。告诉宿主的圆角比半高还大的话，会被裁成一个扁椭圆
  await p.evaluate(() => host.mock.setActivity("阿屿", "buffering"));
  await p.waitForSelector("#yqk-company:not([hidden])");
  await p.waitForFunction(() => { const r = document.getElementById("yqk-company").getBoundingClientRect(), box = host.asked.filter(a => a[0] === "window.video").at(-1)[1], cut = box.holes.find(h => h.x === r.x && h.y === r.y); return cut && cut.radius === r.height / 2; });
});

// -------------------------------------------------------------------------------- 票夹
const DIARY = "#yqk-diary", press = (p, op, id) => p.locator(`${DIARY} [data-act="diary-${op}"]${id ? `[data-id="${id}"]` : ""}`).first().click();
const narrow = { role: "panel", preset: "solo", size: { width: 360, height: 780 }, clock: true };
const enter = async p => { await p.locator(".dy-strip").click(); await p.waitForFunction(() => document.querySelectorAll("#yqk-diary .dy-day.has").length > 0); };

check("首页那一条写着上次和谁看了什么，点开是月历，点那天出那晚的票", narrow, async (p, settle) => {
  assert.match((await p.locator(".dy-strip").innerText()).replace(/\s+/g, " "), /票夹 2 天前和阿屿看了《银河夜车》/);
  await enter(p);
  assert.equal(await p.evaluate(() => document.querySelector(".dy-cal .dy-day").style.gridColumn), "2", "2026 年 12 月 1 日是周二");
  assert.equal(await p.locator(".dy-day").count(), 31);
  assert.deepEqual(await p.locator(".dy-day.has").evaluateAll(l => l.map(b => b.dataset.id.slice(-2))), ["06", "13", "20", "26", "28"]);
  assert.match((await p.locator(".dy-stats").innerText()).replace(/\s+/g, ""), /^5晚7部8小时20次同频$/);
  assert.match(await p.locator(".dy-night h3").innerText(), /12 月 28 日 周一/, "先摊开最近的那晚");
  await press(p, "day", "2026-12-26");
  assert.deepEqual(await p.locator(".dy-night .dy-face > b").allInnerTexts(), ["海边的录像厅", "海边的录像厅", "海边的录像厅"]);
  assert.match(await p.locator(".dy-night .dy-ticket").first().innerText(), /次日 00:41 散场/, "过了零点还算前一晚，仍显示真实散场时间");
  assert.doesNotMatch(await p.locator(".dy-night .dy-ticket").last().innerText(), /次日/, "同晚的早场不加跨日标记");
  await press(p, "month", "2026-11");
  await p.waitForFunction(() => document.querySelectorAll(".dy-day").length === 30);
  assert.equal(await p.locator(".dy-day.has").count(), 3);
  await press(p, "month", "2026-09");                      // 十月没看过，直接跳到九月
  await p.waitForFunction(() => /9 月/.test(document.querySelector(".dy-month b").textContent));
  assert.equal(await p.locator(".dy-month button").first().isDisabled(), true);
  assert.equal(await p.locator(".dy-now").count(), 0);
  await settle(100);
});

check("一张票里有那晚的瞬间、短评、接龙和专线，复制不带昵称，撕掉要再点一下", narrow, async (p, settle) => {
  await enter(p);
  await press(p, "open", "d_2026122823");
  await p.waitForSelector(".dy-said");
  const text = (await p.locator(".dy-full").innerText()).replace(/\s+/g, "");
  for (const want of ["银河夜车", "和阿屿", "一起看了 1 小时 52 分", "双人场", "同频 ×5", "12:34 和阿屿同频", "30:12 高能：这里别眨眼", "最后那盏灯亮起来，我鼻子酸了", "灯塔以南"].map(t => t.replace(/ /g, ""))) assert(text.includes(want), want + " 不在：" + text);
  assert.equal(await p.locator(".dy-line i").count(), 6);
  await press(p, "copy");
  const copied = await p.evaluate(() => of("window.copy_text").at(-1).text);
  assert(copied.includes("最后那盏灯") && !/阿屿|小明|周五放映室/.test(copied), copied);
  await press(p, "tear");
  assert.equal(await p.evaluate(() => of("diary.delete").length), 0);
  assert.match(await p.locator('[data-act="diary-tear"]').innerText(), /确定撕掉/);
  await press(p, "tear");
  await p.waitForSelector(".dy-big.torn");
  await settle(700);
  assert.deepEqual(await p.evaluate(() => of("diary.delete")), [{ id: "d_2026122823" }]);
  await p.waitForFunction(() => !document.querySelector(".dy-full") && ![...document.querySelectorAll(".dy-day.has")].some(b => b.dataset.id === "2026-12-28"));
  await press(p, "open", "d_202612260");
  await p.waitForSelector(".dy-ride");
  assert.deepEqual(await p.locator(".dy-ride li").evaluateAll(l => l.map(x => x.className)), ["", "", "", "missed"]);
});

check("搜片名和朋友，两种看法记得住，Esc 一层层退，按键不去动片子", { ...narrow, role: "player", size: { width: 1200, height: 740 } }, async (p, settle) => {
  await p.evaluate(() => { const b = document.createElement("button"); b.dataset.act = "diary-show"; document.getElementById("yqk-shell").append(b); b.click(); b.remove(); });
  await p.waitForSelector(".dy-day.has");
  const paused = () => p.evaluate(() => st.playback.paused), was = await paused();
  await press(p, "view", "wall");
  assert.equal(await p.locator(".dy-wall .dy-ticket").count(), 7);
  assert.equal(await p.evaluate(() => localStorage.getItem("yqk.diary.view")), "wall");
  const find = p.locator(DIARY + " input");
  await find.fill("老周");
  await settle(400);
  await p.waitForFunction(() => /找到 5 张/.test(document.querySelector(".dy-found")?.textContent || ""));
  await find.fill("没有这部");
  await settle(400);
  await p.waitForFunction(() => /没找到/.test(document.querySelector(".dy-none b")?.textContent || ""));
  assert.deepEqual(await p.evaluate(() => of("diary.list").at(-1)), { query: "没有这部" });
  await p.keyboard.press("Escape");
  await p.waitForSelector(".dy-wall");
  assert.equal(await find.inputValue(), "", "先清掉要找的字");
  await p.locator(".dy-ticket").first().click();
  await p.waitForSelector(".dy-full");
  await p.keyboard.press("e");
  await p.keyboard.press("n");
  await p.keyboard.press("Escape");
  await p.waitForSelector(".dy-wall");
  await p.locator("h2", { hasText: "票夹" }).click();
  await p.keyboard.press("Space");
  assert.equal(await paused(), was);
  assert.equal(await p.evaluate(() => of("room.pulse").length), 0);
  await p.keyboard.press("Escape");
  await settle(600);
  assert.equal(await p.locator(DIARY).isVisible(), false);
});

check("小面板里平时只有一个放大镜，点开才是搜索框，搜完按 Esc 回到月历", narrow, async p => {
  await enter(p);
  const box = p.locator(".dy-find"), wide = () => box.evaluate(b => b.offsetWidth);
  assert.equal(await wide(), 34);
  await box.click();
  await p.waitForFunction(() => document.querySelector(".dy-find").offsetWidth > 120);
  await p.keyboard.type("老周");
  await p.clock.runFor(400);
  await p.waitForFunction(() => /找到 5 张/.test(document.querySelector(".dy-found")?.textContent || ""));
  assert(await p.evaluate(() => { const b = document.querySelector("#yqk-diary .dy-body"), r = document.querySelector("#yqk-diary .dy-opts").getBoundingClientRect(); return b.scrollWidth <= b.clientWidth && r.right <= innerWidth; }), "展开以后不往外挤");
  await p.keyboard.press("Escape");
  await p.waitForSelector(".dy-day.has");
  await p.locator(DIARY + " h2").click();
  await p.waitForFunction(() => document.querySelector(".dy-find").offsetWidth === 34);
});

check("票多了分几次要，先到的先摆；自己看的票不说双人场", narrow, async p => {
  await p.evaluate(() => {
    const { mock } = YqkPreview, one = { ended_at: 1798639200, duration_s: 4210, room: "", peers: [], marks: {}, film_s: 5400, afterglow: [], relay: [], metro: { rode: [], missed: [] }, moments: [] };
    mock.setDiaryPage(3);
    mock.setDiary([{ ...one, id: "d_solo", date: "2026-12-30", title: "一个人看的.mkv", kind: "file" }, ...Array.from({ length: 7 }, (_, i) => ({ ...one, id: "d_" + i, date: "2026-12-1" + i, ended_at: 1797000000 + i * 86400, title: "第几部 0" + i, kind: "url", peers: ["阿屿"] }))]);
  });
  await p.clock.runFor(100);
  await enter(p);
  await p.waitForFunction(() => document.querySelectorAll(".dy-day.has").length === 8);
  assert.deepEqual(await p.evaluate(() => of("diary.list").filter(a => a.limit !== 1).map(a => a.offset || 0)), [0, 3, 6]);
  assert.match((await p.locator(".dy-stats").innerText()).replace(/\s+/g, ""), /^8晚8部/);
  assert(!/和/.test(await p.locator(".dy-night .dy-with").innerText()));
  await p.locator(".dy-night .dy-ticket").click();
  await p.waitForSelector(".dy-full .dy-stub");
  assert.match(await p.locator(".dy-stub").innerText(), /单人场/);
  assert.match((await p.locator(".dy-big .dy-with").innerText()).replace(/\s+/g, " "), /^自己看的 看了 1 小时 10 分$/);
  await press(p, "back");
  await press(p, "day", "2026-12-16");
  await p.locator(".dy-night .dy-ticket").click();
  await p.waitForFunction(() => /双人场/.test(document.querySelector(".dy-stub")?.textContent || ""));
});

for (const role of ["panel", "player", "combined"]) check("票夹开着时提示看得见，也不压住搜索和收起（" + { panel: "面板", player: "放映窗", combined: "一个窗口" }[role] + "）", { role, size: role === "panel" ? { width: 360, height: 711 } : undefined }, async p => {
  await p.evaluate(() => { const b = document.createElement("button"); b.dataset.act = "diary-show"; b.style.position = "fixed"; document.getElementById("yqk-shell").append(b); b.click(); b.remove(); });
  await p.waitForSelector(".dy-day.has");
  await p.evaluate(() => YqkPreview.mock.hostEvent("ui.toast", { text: "找不到文件：（隐藏的文件名） 。把它放进媒体文件夹（media_dirs）后输入 /rescan", level: "error" }));
  assert.equal(await p.locator("#yqk-toast").isVisible(), false, "给命令行看的话不拿出来");
  await p.evaluate(() => YqkPreview.mock.hostEvent("ui.toast", { text: "小橘 继续播放", level: "info" }));
  await p.waitForFunction(() => /继续播放/.test(said()));
  await p.waitForTimeout(250);
  assert.deepEqual(await p.evaluate(() => {
    const t = document.getElementById("yqk-toast").getBoundingClientRect(), o = document.querySelector(".dy-opts").getBoundingClientRect(), top = document.elementFromPoint(t.x + t.width / 2, t.y + t.height / 2);
    return [Boolean(top.closest("#yqk-notices")), t.left < o.right && t.right > o.left && t.top < o.bottom && t.bottom > o.top, t.bottom <= innerHeight && t.right <= innerWidth];
  }), [true, false, true]);
  await press(p, "close");
  await p.waitForFunction(() => document.getElementById("yqk-diary").hidden);
  if (role === "panel") assert.equal(await p.evaluate(() => document.getElementById("yqk-notices").parentElement.id === "yqk-shell"), false, "收起来以后提示回到片单下面");
});

check("外面来的字只当文字，坏海报不用，关掉自动收票和失败都说得明白，旧播放端没有入口", narrow, async (p, settle) => {
  await p.evaluate(() => {
    window.hit = 0;
    const bad = '<img src=x onerror="hit++">', pic = "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=";
    YqkPreview.mock.setDiary([{ id: 'd_"><b>1', date: "2026-12-29", ended_at: 1798467000, title: bad + ".mkv", kind: "file", duration_s: 60, room: bad, peers: [bad, "很长很长很长很长很长很长很长很长很长很长的名字"], marks: { said: 1, resonance: -3 }, film_s: 0,
      afterglow: [{ by: bad, mood: "__proto__", text: bad }, null, { text: 5 }], relay: [{ title: bad, by: bad }], metro: { rode: [bad], missed: [7] }, moments: [{ pos: 10, kind: "high", note: bad }, { pos: -1 }, null] },
      { id: "没有日期", date: "昨天", title: "坏的", duration_s: 1, peers: [], marks: {} }], { 'd_"><b>1': pic });
  });
  await settle(100);
  await enter(p);
  assert.equal(await p.locator(".dy-ticket").count(), 1, "写坏的那张不摆");
  assert.match((await p.locator(".dy-stats").innerText()).replace(/\s+/g, ""), /^1晚1部1分钟$/, "看得短就说分钟");
  await p.locator(".dy-ticket").click();
  await p.waitForSelector(".dy-said");
  await settle(300);
  assert.deepEqual(await p.evaluate(() => [hit, document.querySelectorAll("#yqk-diary img").length, document.querySelectorAll(".dy-said blockquote").length]), [0, 0, 1]);
  assert.equal(await p.locator(".dy-said blockquote").getAttribute("data-mood"), "calm");
  assert(await p.evaluate(() => document.querySelector("#yqk-diary .dy-body").scrollWidth <= document.querySelector("#yqk-diary .dy-body").clientWidth), "长名字不把小面板撑宽");
  await press(p, "back");
  await press(p, "keep");
  await p.waitForFunction(() => document.querySelector(".dy-keep").getAttribute("aria-checked") === "false");
  assert.deepEqual(await p.evaluate(() => of("diary.prefs")), [{ enabled: false }]);
  await p.evaluate(() => { window.refuse = t => t === "diary.list" && { code: "STORAGE_ERROR", message: "读不了票夹，原文件还在" }; YqkPreview.mock.setDiary(null); });
  await p.waitForFunction(() => /读不了票夹/.test(document.querySelector(".dy-none p")?.textContent || ""));
  await p.evaluate(() => { window.refuse = null; });
  await press(p, "again");
  await p.waitForSelector(".dy-day.has");
  await press(p, "close");
  await p.evaluate(() => { YqkPreview.mock.setDiary([]); });
  await p.waitForFunction(() => !document.querySelector(".dy-strip"), null, { timeout: 3000 });
});
