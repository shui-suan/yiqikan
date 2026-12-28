// Real extension service worker. No browser profile, network, registration or player.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
import test from "node:test";

const ext = process.env.YQK_EXTENSION ? pathToFileURL(resolve(process.env.YQK_EXTENSION) + "/")
  : new URL("../extension/", import.meta.url);
const { mediaInput, publicPage, tabKey, tabPreview } = await import(new URL("pages.js", ext));
const bv = "https://www.bilibili.com/video/BV17Ky6zqETA/";
const live = "https://live.bilibili.com/123";
const yt = "https://www.youtube.com/watch?v=abcdefghijk";
const episode = "https://www.bilibili.com/bangumi/play/ep123";
const ytLive = "https://www.youtube.com/@%E7%8C%AB/live";
const twitch = "https://www.twitch.tv/sample_channel";
const replay = "https://www.twitch.tv/videos/123456";
const list = "PLabcdefghijklmnop";
const playlist = "https://www.youtube.com/playlist?list=" + list;
const collection = "https://space.bilibili.com/12/lists/34?type=season";
const session = "session-before";
let seq = 0;

test("公开播放页只保留站点、视频标识与分 P，合集独立识别", () => {
  for (const [url, video, series] of [
    [bv + "?spm=private&p=004&t=89#private", bv + "?p=4", bv + "?p=4"],
    [bv + "index_4.html?token=private", bv + "?p=4", bv + "?p=4"],
    [bv + "p4", bv + "?p=4", bv + "?p=4"],
    ["https://m.bilibili.com/bangumi/play/EP123/?token=private", episode, episode],
    ["https://live.bilibili.com/h5/123?token=private", live],
    ["https://player.bilibili.com/player.html?bvid=BV17Ky6zqETA&page=4", bv + "?p=4", bv + "?p=4"],
    ["https://live.bilibili.com/blanc/123/?token=private", live],
    [collection + "&auth=private", undefined, collection],
    ["https://space.bilibili.com/12/channel/collectiondetail?sid=34", undefined, collection],
    ["https://www.bilibili.com/list/12?sid=34&type=season&bvid=BV17Ky6zqETA&p=2", bv + "?p=2", collection],
    ["https://www.bilibili.com/medialist/play/12?business=space_collection&business_id=34", undefined, collection],
    [yt + "&list=" + list + "&index=3&token=private", yt, playlist],
    ["https://youtu.be/abcdefghijk?list=" + list, yt, playlist],
    ["https://m.youtube.com/shorts/abcdefghijk?si=private", yt, ""],
    ["https://m.youtube.com/@猫/live/?si=private", ytLive],
    ["https://m.twitch.tv/Sample_Channel/?token=private", twitch],
    [replay + "/?token=private", replay],
    [playlist, undefined, playlist],
  ]) {
    const page = publicPage(url);
    assert.equal(page.video, video, url);
    assert.equal(page.series, series, url);
    assert.doesNotMatch(JSON.stringify(page), /private/);
  }
  assert.equal(publicPage(yt + "&list=WL").series, "");
  assert.equal(publicPage("https://www.youtube.com/live/abcdefghijk").live, true);
  for (const channel of [ytLive, twitch, "https://youtube.com/channel/UCabcdefghijklmnopqrstuv/live",
    "https://youtube.com/c/MyChannel/live", "https://youtube.com/user/channel/live"]) {
    assert.equal(publicPage(channel).live, true, channel);
  }
  for (const url of [bv + "?p=2&p=9", bv + "?p=0", playlist + "&list=WL",
    bv + "?p=2&page=3", "https://www.twitch.tv/Directory", "https://www.twitch.tv/settings",
    "https://www.twitch.tv/videos/0", "https://www.twitch.tv/user/clip/private", "https://b23.tv/abcd",
    "https://www.twitch.tv.evil/sample", "https://youtube.com/@name%2flive", "https://youtube.com/user/../live",
    "https://www.twitch.tv/%2E%2E/sample", "https://www.twitch.tv:443/sample",
    "https://www.youtube.com/playlist?list=WL", "file:///secret", "https://127.0.0.1/v.m3u8",
    "https://user:pw@live.bilibili.com/123", "https://live.bilibili.com.evil.com/123",
    "https://live.bilibili.com:8080/123", "https://live.bilibili.com/record/123",
    "https://www.youtube.com/watch?v=abcdefghijk&v=anotherFilm", bv.padEnd(2001, "x")]) {
    assert.equal(publicPage(url), null, url.slice(0, 90));
  }
});

test("频道末尾斜杠不改变公开标识，标签预览无私人参数、标题、凭据或原始地址", () => {
  for (const canonical of [ytLive, twitch, replay, live, "https://www.youtube.com/channel/UCabcdefghijklmnopqrstuv/live",
    "https://www.youtube.com/c/MyChannel/live", "https://www.youtube.com/user/name/live"]) {
    const tab = { id: 22, url: canonical + "/?token=private&session=private#private",
      title: "private", cookie: "private", headers: "private" };
    const item = tabPreview(tab);
    assert.equal(item.video, canonical);
    assert.equal(item.key, tabKey({ id: 22, url: canonical }));
    assert.doesNotMatch(JSON.stringify(item), /private|token|cookie|headers|title|"url"/i);
  }
  for (const url of ["https://user:pw@live.bilibili.com/123", "https://foo.test/private", "https://twitch.tv/settings"]) {
    assert.equal(tabPreview({ id: 2, url }), null);
  }
});

test("分享文案只取一条公开标识，拒绝嵌套、多链接和私密文案，独立直链原样保留", () => {
  for (const [raw, url, pos] of [
    ["private BV17Ky6zqETA?p=004。", bv + "?p=4", 0],
    ["private\n" + bv + "?x=private&amp;page=3&amp;t=20\nprivate", bv + "?p=3", 20],
    ["【private】b23.tv/FAke7?share=private，快来看", "https://b23.tv/FAke7", 0],
    ["private https://youtu.be/abcdefghijk?t=1m5s&si=private", yt, 65],
    ["private https://youtube.com/@猫/live#t=45", ytLive, 0],
    ["private twitch.tv/Sample_Channel?t=9", twitch, 0],
    ["private twitch.tv/videos/123456?t=2m3s", replay, 123],
  ]) {
    const item = mediaInput(raw);
    assert.deepEqual([item.ok, item.url, item.startPos], [true, url, pos]);
    assert.doesNotMatch(JSON.stringify(item), /private/);
  }
  const signed = "https://example.org/v.m3u8?x=%2f123&x=2&sign=abc%2B";
  assert.equal(mediaInput(signed).url, signed);
  for (const text of ["private " + signed, "private https://127.0.0.1/file", "private https://u:p@twitch.tv/foo",
    "https://example.org/?next=https://b23.tv/abc", "https://u:p@twitch.tv/foo", "private https://b23.tv.evil/abc",
    "private https://example.org/?next=https://b23.tv/abc", "private https://b23.tv/../abc",
    "private " + bv + " " + twitch, "private BV17Ky6zqETA BV17Ky6zqETB", "private " + bv + "?p=2&p=4",
    "private " + twitch + "\u202e", "private " + twitch + "?x=" + "a".repeat(2000),
    "private " + "a".repeat(8192) + " " + twitch, "file:///private/BV17Ky6zqETA"]) {
    const item = mediaInput(text);
    assert.equal(item.ok, false, text.slice(0, 80));
    assert.doesNotMatch(JSON.stringify(item), /private/);
  }
});

test("没有新增常驻网页脚本、跨站权限、Cookie 或网络拦截", () => {
  const mf = JSON.parse(readFileSync(new URL("manifest.json", ext), "utf8"));
  assert.deepEqual(mf.permissions.slice().sort(),
    ["activeTab", "contextMenus", "nativeMessaging", "scripting", "sidePanel", "storage", "tabs"]);
  for (const field of ["content_scripts", "host_permissions", "optional_host_permissions", "externally_connectable"])
    assert.equal(mf[field], undefined);
});

test("侧边栏能连续切换空白页、无合集直播、无视频合集、普通视频和断开的房间", async t => {
  const fields = new Map(), calls = [];
  const event = () => ({ addListener(fn) { this.fire = fn; } });
  const field = id => {
    if (!fields.has(id)) fields.set(id, {
      addEventListener(name, fn) { this[name] = fn; }, replaceChildren() {}, setAttribute() {},
    });
    return fields.get(id);
  };
  const tab = { id: 1 };
  const state = { room: { name: "演示", session } };
  const onActivated = event(), onMessage = event();
  const media = { addEventListener(name, fn) { this.fire = fn; }, matches: false };
  const saved = {};
  globalThis.matchMedia = () => media;
  globalThis.document = { getElementById: field, documentElement: { dataset: {} } };
  globalThis.chrome = {
    storage: { local: { get: async () => saved, set: async data => Object.assign(saved, data) }, onChanged: event() },
    tabs: { onActivated, onUpdated: event(), query: async () => [tab] },
    runtime: { onMessage, sendMessage: async msg => { calls.push(msg); return { ok: true, state }; } },
  };
  t.after(() => { delete globalThis.document; delete globalThis.chrome; delete globalThis.matchMedia; });
  await import(new URL("sidepanel.js", ext));
  await new Promise(resolve => setImmediate(resolve));
  const theme = () => document.documentElement.dataset.theme;
  assert.equal(theme(), "light");
  media.matches = true;
  media.fire();
  assert.equal(theme(), "dark");
  field("theme-light").click();
  media.fire();
  assert.equal(theme(), "light");
  assert.deepEqual(saved, { yqk_panel_theme: "light" });
  field("theme-auto").click();
  assert.equal(theme(), "dark");
  chrome.storage.onChanged.fire({ yqk_panel_theme: { newValue: "light" } }, "local");
  assert.equal(theme(), "light");
  for (const [url, video, series] of [
    [null, false, false], ["about:blank", false, false], [live, true, false],
    [playlist, false, true], [collection, false, true], [yt, true, false], [bv, true, true],
    ["https://www.youtube.com/live/abcdefghijk", true, false], [episode, true, true],
    [ytLive, true, false], [twitch, true, false], [replay, true, false], [live, true, false],
  ]) {
    tab.url = url;
    await onActivated.fire();
    assert.equal(field("tab-actions").hidden, !video, url);
    assert.equal(field("btn-tab-room").disabled, !video, url);
    assert.equal(field("btn-series").hidden, !series, url);
  }
  await field("btn-tab-room").click();
  assert.deepEqual(calls, [{ cmd: "ui.get_state" }, { cmd: "ui.room_current_tab", tabKey: tabKey(tab), room_session: session }]);
  const input = field("manual-url");
  input.setRangeText = text => { input.value = text; };
  input.paste({ preventDefault() {}, clipboardData: { getData: () => "private\n" + replay + "?t=23&token=private\nprivate" } });
  assert.match(field("manual-hint").textContent, /Twitch 回放.*0:23/);
  assert.equal(calls.length, 2);
  await field("manual-form").submit({ preventDefault() {} });
  assert.deepEqual(calls.at(-1), { cmd: "ui.queue_add_url", url: replay, start_pos: 23 });
  input.value = "private " + bv + " " + twitch;
  await field("btn-manual-play").click();
  assert.equal(calls.length, 3);
  tab.url = bv;
  await onActivated.fire();
  onMessage.fire({ kind: "ui.state", state: {
    bridgeReady: true, snapshot: { mpv_running: true, driver: "vlc",
      player: { capabilities: { series: false, online_video: false } } },
  } });
  assert.equal(field("btn-tab-open").disabled, true);
  assert.equal(field("btn-manual-play").disabled, true);
  assert.equal(field("btn-series").hidden, true);
  assert.equal(field("btn-tab-queue").disabled, false);
  function update(hostStatus, bridgeReady, room) {
    onMessage.fire({ kind: "ui.state", state: { hostStatus, room, bridgeReady,
      snapshot: { mpv_running: hostStatus === "connected", playback: { pos: 1, dur: 123 } } } });
  }
  update("missing", false);
  assert.match(field("diagnosis").textContent, /浏览器一键送片.*重连/);
  assert.equal(field("btn-tab-queue").disabled, false);
  assert.equal(field("btn-tab-open").disabled, true);
  update("standby", true);
  assert.match(field("status-msg").textContent, /一起看未启动/);
  assert.equal(field("btn-tab-queue").disabled, false);
  update("connected", true, { session, name: "周末", canControl: false });
  assert.match(field("room-hint").textContent, /房主.*仍可加入片单/);
  assert.equal(field("btn-tab-room").disabled, false);
  assert.equal(field("btn-toggle-pause").disabled, true);
  assert.equal(field("seek-bar").disabled, true);
  update("connected", true, { session, name: "周末", canControl: false, personal: true });
  assert.equal(field("btn-toggle-pause").disabled, false);
  assert.equal(field("seek-bar").disabled, false);
  onMessage.fire({ kind: "ui.state", state: {
    bridgeReady: true, snapshot: { mpv_running: true, playback: { live: true, title: "频道" } },
  } });
  assert.equal(field("seek-bar").hidden, true);
  assert.equal(field("play-time").textContent, "直播中");
  onMessage.fire({ kind: "ui.state", state: { room: null } });
  assert.equal(field("seek-bar").hidden, false);
  assert.equal(field("btn-series").hidden, false);
  assert.equal(field("btn-tab-room").disabled, true);
  assert.equal(field("btn-tab-queue").disabled, false);
});

async function worker(t, url) {
  const event = () => ({ addListener(fn) { this.fire = fn; } });
  const tab = { id: 1, url, title: "private", cookie: "private", headers: "private" };
  const input = event(), requests = [], states = [], onMessage = event(), onDisconnect = event();
  const options = { probes: 0, writes: 0 };
  const room = (room_session) => ({ connected: true, room_session, room: "周末" });
  const rows = [1, 2, 3].map(index => ({ index, title: "分集 " + index, duration: 20, cookie: "private" }));
  function answer(req) {
    requests.push(structuredClone(req));
    const payload = req.payload;
    let data = {}, error;
    switch (req.type) {
      case "hello":
        data = { mode: "live", snapshot: { plugins: [{ plugin_id: "sync", enabled: true, ui: room(session) }] } };
        break;
      case "subscribe": case "queue.add": break;
      case "open": data = { status: "loaded" }; break;
      case "browser.room.add": error = options.error; break;
      case "browser.series.tabs": error = options.error; data = { submitted: payload.urls.length }; break;
      case "browser.series.resolve": case "browser.series.page": {
        const offset = payload.offset || 0;
        data = { token: "preview", count: rows.length, offset, room_session: session,
          items: options.truncate ? [] : [rows[offset]], has_more: offset + 1 < rows.length };
        break;
      }
      case "browser.series.add": data = { added: payload.indices.length, submitted: payload.indices.length }; break;
      default: throw new Error("Unexpected request " + req.type);
    }
    return { kind: "res", id: req.id, ok: !error, data, error };
  }
  globalThis.chrome = {
    tabs: { query: async () => [tab] },
    scripting: { executeScript: async () => { options.probes++; return [{ result: { hasVideo: true, pos: 31 } }]; } },
    contextMenus: { onClicked: event() }, commands: { onCommand: event() },
    storage: { local: { get: async () => ({}), set: async () => { options.writes++; } } },
    runtime: {
      onMessage: input, onStartup: event(), onInstalled: event(),
      sendMessage: async msg => states.push(msg),
      sendNativeMessage(name, req, cb) { cb(answer(req)); },
      connectNative() {
        return { onMessage, onDisconnect, postMessage(req) {
          const response = answer(req);
          queueMicrotask(() => onMessage.fire(response));
        } };
      },
    },
  };
  t.after(() => { delete globalThis.chrome; });
  await import(new URL("background.js?browser-send=" + ++seq, ext));
  const call = (cmd, extra = {}) => new Promise(resolve => {
    input.fire({ cmd, tabKey: tabKey(tab), ...extra }, {}, resolve);
  });
  const changeRoom = id => onMessage.fire({ kind: "evt", type: "plugin.event",
    payload: { plugin_id: "sync", name: "room_updated", data: room(id) } });
  return { call, changeRoom, options, requests, states, tab, onDisconnect };
}

test("点击我的片单只发 queue.add，保留点播进度，直播不注入、不续播", async t => {
  const { call, requests, tab, options } = await worker(t, bv + "?p=3&cookie=private");
  assert.equal((await call("ui.queue_current_tab")).ok, true);
  tab.url = live + "?t=60&auth=private";
  assert.equal((await call("ui.queue_current_tab")).ok, true);
  assert.equal(options.probes, 1);
  assert.deepEqual(requests.map(r => [r.type, r.payload.select, r.payload.items[0].input, r.payload.items[0].start_pos]),
    [["queue.add", false, bv + "?p=3", 31], ["queue.add", false, live, 0]]);
  assert.doesNotMatch(JSON.stringify(requests), /private|cookie|headers/i);
});

test("站点直播、回放与右键即播只交给本机规范链接，投送不授权播放", async t => {
  const { call, requests, tab, options } = await worker(t, twitch + "?token=private&t=123");
  await call("ui.get_state");
  for (const page of [twitch, ytLive, replay]) {
    tab.url = page + "?token=private&t=123";
    await call("ui.queue_current_tab");
    const item = requests.at(-1).payload.items[0];
    assert.deepEqual([item.input, item.start_pos], [page, page === replay ? 31 : 0]);
    assert.equal((await call("ui.room_current_tab", { room_session: session })).ok, true);
    assert.deepEqual(requests.at(-1).payload, { room_session: session, url: page });
  }
  assert.equal(options.probes, 1);
  await chrome.contextMenus.onClicked.fire({ menuItemId: "yqk_play_link", linkUrl: twitch + "?token=private&t=2", selectionText: "private" });
  const open = requests.at(-1).payload;
  assert.deepEqual([open.input, open.start_pos, open.trust_once], [twitch, 0, false]);
  assert.doesNotMatch(JSON.stringify(requests), /private|cookie|headers/i);
});

test("当前房间只收到所见页面的公开链接，切换标签、换房、掉线或拒绝均不补发", async t => {
  const { call, changeRoom, requests, tab, options, onDisconnect } = await worker(t, yt + "&list=" + list + "&t=55");
  const { state } = await call("ui.get_state");
  assert.equal(state.room.session, session);
  const send = (room_session, extra) => call("ui.room_current_tab", { room_session, ...extra });
  const previousTab = tabKey(tab);
  assert.equal((await send(session, { title: "private", headers: "private" })).ok, true);
  assert.deepEqual(requests.at(-1).payload, { room_session: session, url: yt });
  tab.url = live;
  assert.equal((await send(session, { tabKey: previousTab })).code, "STALE_TAB");
  assert.equal((await call("ui.open_current_tab", { tabKey: previousTab })).code, "STALE_TAB");
  changeRoom("new");
  assert.equal((await send(session)).code, "STALE_ROOM");
  options.error = { code: "NOT_IN_ROOM", message: "已掉线" };
  assert.equal((await send("new")).code, "NOT_IN_ROOM");
  onDisconnect.fire();
  assert.equal((await send("new")).code, "STALE_ROOM");
  assert.deepEqual(requests.map(r => r.type), ["hello", "subscribe", "browser.room.add", "browser.room.add"]);
  assert.doesNotMatch(JSON.stringify(requests), /private|cookie|headers|start_pos|list=|play_now/i);
  assert.deepEqual([options.writes, options.probes], [0, 0]);
});

test("只有手动选集读取公开列表，多页按实际数量推进，确认仅提交令牌与序号", async t => {
  const { call, changeRoom, requests, options } = await worker(t, yt + "&list=" + list + "&auth=private");
  await call("ui.get_state");
  assert.deepEqual(requests.map(r => r.type), ["hello", "subscribe"]);
  const page = await call("ui.series_resolve");
  assert.deepEqual(page.items.map(r => r.index), [1, 2, 3]);
  assert.doesNotMatch(JSON.stringify(page), /private/);
  assert.deepEqual(requests.slice(2).map(r => r.payload),
    [{ url: playlist }, { token: "preview", offset: 1 }, { token: "preview", offset: 2 }]);
  const selected = { token: page.token, indices: [1, 3], target: "room", room_session: page.room_session };
  assert.equal((await call("ui.series_add", { ...selected, indices: [] })).ok, false);
  assert.equal((await call("ui.series_add", { ...selected, url: "private" })).ok, true);
  assert.deepEqual(requests.at(-1).payload, selected);
  changeRoom("after");
  assert.equal((await call("ui.series_add", selected)).code, "STALE_ROOM");
  assert.equal((await call("ui.series_add", { ...selected, target: "personal" })).ok, true);
  assert.deepEqual(requests.at(-1).payload, { target: "personal", token: "preview", indices: [1, 3] });
  options.truncate = true;
  assert.equal((await call("ui.series_resolve")).code, "INVALID_LIST");
  assert.equal(requests.filter(r => r.type === "browser.series.add").length, 2);
  assert.doesNotMatch(JSON.stringify(requests), /private|cookie|headers/i);
  assert.deepEqual([options.probes, options.writes], [0, 0]);
});

function windowMock(urls) {
  const win = { id: 7, focused: true };
  const tabs = urls.map((url, index) => ({
    id: index + 10, index, windowId: win.id, url,
    get title() { throw new Error("不应读取网页标题"); },
    get cookie() { throw new Error("不应读取凭据"); },
  }));
  chrome.windows = { get: async id => id === win.id ? win : null };
  chrome.tabs.query = async query => {
    assert.equal(query.windowId, win.id);
    assert.ok(query.url.every(s => !s.includes("://*") && !s.includes("b23.tv")));
    return tabs.slice().reverse();
  };
  return { win, tabs };
}

test("收集只按窗口顺序列出公开播放页，去重保留分 P，个人与房间分别一次静默入队", async t => {
  const { call, requests, options } = await worker(t, live);
  const { tabs } = windowMock([
    yt + "&t=52&list=" + list + "&token=private#private", bv + "?p=2&cookie=private", bv, live,
    "https://youtu.be/abcdefghijk?t=1", collection, playlist, "https://b23.tv/secret", "file:///private",
    "https://example.org/v.mp4", "https://user:pw@live.bilibili.com/123", "https://twitch.tv/settings",
    "https://youtube.com.evil/watch?v=abcdefghijk", "https://www.youtube.com/watch?v=abcdefghijk&v=ABCDEFGHIJK",
    twitch, replay, ytLive,
  ]);
  tabs.at(-1).incognito = true;
  tabs.at(-2).windowId = 3;
  tabs.at(-3).pendingUrl = "https://private.local/";
  await call("ui.get_state");
  const result = await call("ui.tabs_collect", { windowId: 7 });
  assert.equal(result.room_session, session);
  assert.equal(result.hasCollections, true);
  assert.deepEqual(result.items.map(item => item.label), [yt, bv + "?p=2", bv, live].map(url => publicPage(url).label));
  assert.doesNotMatch(JSON.stringify(result), /secret|cookie|private|headers|title/i);
  assert.deepEqual(requests.map(r => r.type), ["hello", "subscribe"]);
  const keys = result.items.map(row => row.key);
  const selected = { windowId: 7, keys: [keys[0], keys[1], keys[3]], target: "personal", title: "private", play: true };
  assert.equal((await call("ui.tabs_add", selected)).ok, true);
  const personal = requests.at(-1);
  assert.equal(personal.type, "queue.add");
  assert.equal(personal.payload.select, false);
  assert.deepEqual(personal.payload.items.map(x => x.input), [yt, bv + "?p=2", live]);
  assert.equal((await call("ui.tabs_add", { ...selected, target: "room", room_session: session })).ok, true);
  assert.equal(requests.length, 4);
  assert.equal(requests.at(-1).type, "browser.series.tabs");
  assert.deepEqual(requests.at(-1).payload, { urls: [yt, bv + "?p=2", live], room_session: session });
  assert.doesNotMatch(JSON.stringify(requests), /secret|private|cookie|headers|start_pos|list=|play_now|tabKey|windowId/i);
  assert.deepEqual([options.probes, options.writes], [0, 0]);
});

test("收集后标签跳转、窗口失焦、切房、断线或拒绝都不跨窗重试或转存个人", async t => {
  const { call, requests, options, changeRoom, onDisconnect } = await worker(t, live);
  const { win, tabs } = windowMock([yt, bv]);
  await call("ui.get_state");
  const result = await call("ui.tabs_collect", { windowId: 7 });
  const keys = result.items.map(row => row.key);
  const add = args => call("ui.tabs_add", { keys, windowId: 7, room_session: result.room_session, target: "room", ...args });
  for (const bad of [[], [keys[0], keys[0]], Array.from({ length: 51 }, (_, i) => String(i))]) {
    assert.equal((await add({ keys: bad })).code, "BAD_REQUEST");
  }
  assert.equal((await add({ target: "wrong" })).code, "BAD_REQUEST");
  win.focused = false;
  assert.equal((await add()).code, "STALE_WINDOW");
  win.focused = true;
  const query = chrome.tabs.query;
  chrome.tabs.query = async filter => { win.focused = false; return query(filter); };
  assert.equal((await add()).code, "STALE_WINDOW");
  chrome.tabs.query = query;
  win.focused = true;
  tabs[1].url = bv + "?p=3";
  assert.equal((await add()).code, "STALE_TAB");
  assert.equal((await add({ target: "personal" })).code, "STALE_TAB");
  tabs[1].url = bv;
  changeRoom("after");
  assert.equal((await add()).code, "STALE_ROOM");
  assert.equal(requests.length, 2);
  options.error = { code: "FORBIDDEN", message: "房间拒绝" };
  assert.equal((await add({ room_session: "after" })).code, "FORBIDDEN");
  onDisconnect.fire();
  assert.equal((await add({ room_session: "after" })).code, "STALE_ROOM");
  assert.equal(requests.length, 3);
  assert.deepEqual([options.probes, options.writes], [0, 0]);
});

test("未登记本机桥只将勾选的公开标识一次暂存，绝不暂存房间请求", async t => {
  const { call, requests } = await worker(t, yt);
  windowMock([yt + "&token=private", live, twitch]);
  const result = await call("ui.tabs_collect", { windowId: 7 });
  const keys = result.items.slice(0, 2).map(row => row.key);
  const writes = [];
  chrome.storage.local.set = async data => writes.push(data);
  chrome.runtime.sendNativeMessage = (_, req, cb) => {
    chrome.runtime.lastError = { message: "Specified native messaging host not found" };
    cb();
    delete chrome.runtime.lastError;
  };
  assert.equal((await call("ui.tabs_add", { keys, windowId: 7, target: "personal" })).mode, "offline");
  assert.equal((await call("ui.tabs_add", { keys, windowId: 7, target: "room", room_session: session })).code, "STALE_ROOM");
  assert.equal(writes.length, 1);
  assert.deepEqual(writes[0].yqk_offline_queue.map(row => row.uri), [yt, live]);
  assert.doesNotMatch(JSON.stringify(writes), /token|private|cookie|headers/i);
  assert.equal(requests.length, 0);
});
