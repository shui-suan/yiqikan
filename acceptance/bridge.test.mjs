// 使用真实扩展后台与 Python 片单。模拟浏览器、原生消息通道和播放器响应。
import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { spawnSync } from "node:child_process";

const adapter = fileURLToPath(new URL("./queue_adapter.py", import.meta.url));
const watch = "https://www.youtube.com/watch?v=abcdefghijk";
const size = obj => Buffer.byteLength(JSON.stringify(obj), "utf8");
const offline = (id, uri = watch) => ({id, uri, kind: "url", title: id, start_pos: 10});
const storageKey = "yqk_offline_queue";
let instance = 0;

async function browser(t, initial = [], player = () => ({status: "loaded"}), omitIndex = false) {
  const dir = mkdtempSync(join(tmpdir(), "yqk-accept-"));
  t.after(() => {
    rmSync(dir, {recursive: true, force: true});
    delete globalThis.chrome;
  });
  const data = {[storageKey]: structuredClone(initial)};
  const requests = [], responses = [];
  function queue(req) {
    const proc = spawnSync(process.env.YQK_PYTHON || "python", ["-B", adapter, dir], {
      input: JSON.stringify(req), encoding: "utf8", windowsHide: true, timeout: 10000
    });
    assert.equal(proc.status, 0, proc.stderr || proc.error?.message);
    return JSON.parse(proc.stdout);
  }
  function answer(req) {
    requests.push(structuredClone(req));
    const res = {v: 1, kind: "res", id: req.id, ok: true, data: {}, error: null};
    if (req.type === "hello") {
      const page = queue({...req, type: "queue.list", payload: {}}).data;
      res.data = {mode: "standby", mpv_running: false, snapshot: {queue: page}};
    } else if (req.type === "open" || req.type === "queue.select") {
      res.data = player(req);
      if (res.data.error) Object.assign(res, {ok: false, error: res.data.error, data: null});
    } else if (req.type.startsWith("queue.")) {
      Object.assign(res, queue(req));
      if (omitIndex && res.error) delete res.error.index;
    } else {
      assert.equal(req.type, "subscribe");
    }
    responses.push(res);
    return res;
  }
  const event = () => ({addListener(fn) { this.listener = fn; }});
  const input = event();
  globalThis.chrome = {
    contextMenus: {onClicked: event()}, commands: {onCommand: event()},
    runtime: {
      onMessage: input, onInstalled: event(), onStartup: event(),
      sendMessage: async () => {},
      sendNativeMessage(name, req, cb) { cb(answer(req)); },
      connectNative() {
        const onMessage = event();
        return {onMessage, onDisconnect: event(), disconnect() {},
          postMessage(req) {
            const res = answer(req);
            queueMicrotask(() => onMessage.listener(res));
          }};
      },
    },
    storage: {local: {
      get: async key => ({[key]: structuredClone(data[key])}),
      set: async values => Object.assign(data, structuredClone(values))
    }},
  };
  const background = process.env.YQK_EXTENSION
    ? pathToFileURL(join(process.env.YQK_EXTENSION, "background.js"))
    : new URL("../extension/background.js", import.meta.url);
  background.searchParams.set("accept", String(++instance));
  await import(background.href);
  const call = (cmd, args = {}) => new Promise((resolve, reject) => {
    if (!input.listener({cmd, ...args}, {}, resolve)) reject(new Error("指令未受理 " + cmd));
  });
  const state = async () => (await call("ui.get_state")).state;
  return {requests, responses, call, state, queue, data};
}

test("待机时打开侧边栏不点播，并发握手只发送一次", async t => {
  const b = await browser(t);
  const [state] = await Promise.all([b.state(), b.state()]);
  assert.equal(state.hostStatus, "standby");
  assert.equal(state.snapshot.mpv_running, false);
  assert.deepEqual(b.requests.map(r => r.type), ["hello", "subscribe"]);
});

test("静默收片只发 queue.add，同一视频保留两个进度，重试不重复写入", async t => {
  const b = await browser(t);
  for (const timestamp of ["15", "1m35s"]) {
    assert.equal((await b.call("ui.queue_add_url", {url: watch + "&t=" + timestamp})).ok, true);
  }
  assert.deepEqual(b.requests.map(r => r.type), ["queue.add", "queue.add"]);
  const firstId = b.responses[0].data.ids[0];
  const retry = b.queue(b.requests[0]);
  assert.deepEqual(retry.data.ids, [firstId]);
  assert.equal(retry.data.rev, b.responses[1].data.rev);
  const rows = (await b.state()).snapshot.queue.items;
  assert.deepEqual(rows.map(x => x.start_pos), [15, 95]);
  assert.deepEqual(rows.map(x => x.uri), [watch, watch]);
  assert.notEqual(rows[0].id, rows[1].id);
});

test("普通入队和立即播放均在发送前拒绝超长网址", async t => {
  const b = await browser(t);
  for (const length of [2001, 50000, 70000]) {
    for (const cmd of ["ui.queue_add_url", "ui.open_url"]) {
      const result = await b.call(cmd, {url: watch.padEnd(length, "x")});
      assert.equal(result.ok, false);
      assert.equal(result.code, "INVALID_MEDIA");
    }
  }
  assert.equal(b.requests.length, 0);
});

test("历史超限记录保留并可单独删除，下一条正常收录", async t => {
  const b = await browser(t, [offline("bad", watch.padEnd(70000, "x")), offline("good")]);
  const state = await b.state();
  assert.equal(state.snapshot.queue.total, 1);
  assert.equal(state.offlineQueue.length, 1);
  assert.ok(state.offlineQueue[0].invalidReason);
  assert.ok(b.requests.every(r => size(r) <= 49152));
  await b.call("ui.offline_remove", {id: "bad"});
  assert.equal((await b.state()).offlineQueue.length, 0);
  assert.equal(b.queue({id: "read", type: "queue.list", payload: {}}).data.total, 1);
});

test("后端规范化后才发现网址超限时，合法的同批条目仍能迁移", async t => {
  // 输入仅 250 多个字符。Python 将中文查询参数转为百分号编码后超过 2000。
  const bad = offline("bad", "https://example.org/?q=" + "影".repeat(230));
  const b = await browser(t, [offline("first"), bad, offline("last", watch + "&t=50")]);
  const state = await b.state();
  const rejected = b.responses.find(r => r.error);
  assert.equal(rejected.error.index, 1);
  assert.equal(rejected.error.code, "INVALID_MEDIA");
  assert.deepEqual(state.offlineQueue.map(x => x.id), ["bad"]);
  assert.ok(state.offlineQueue[0].invalidReason);
  assert.equal(state.snapshot.queue.total, 2);
  assert.deepEqual(state.snapshot.queue.items.map(x => x.title), ["first", "last"]);
});

test("兼容不带错误下标的回复，逐条重试只隔离有问题的链接", async t => {
  const bad = offline("bad", "https://example.org/?q=" + "影".repeat(230));
  const b = await browser(t, [offline("first"), bad, offline("last")], undefined, true);
  const state = await b.state();
  assert.deepEqual(state.offlineQueue.map(x => x.id), ["bad"]);
  assert.ok(state.offlineQueue[0].invalidReason);
  assert.deepEqual(state.snapshot.queue.items.map(x => x.title), ["first", "last"]);
  assert.deepEqual(b.requests.filter(r => r.type === "queue.add").map(r => r.payload.items.length),
    [3, 1, 1, 1]);
});

test("片单已满时保留待迁移记录，腾出空间并重连后可以入队", async t => {
  const original = [offline("later1"), offline("later2")];
  const b = await browser(t, original);
  const ids = [];
  for (let i = 0; i < 20; ++i) {
    const items = Array.from({length: 50}, (_, k) => ({input: "https://example.org/" + (i * 50 + k)}));
    const result = b.queue({id: "prepare" + i, type: "queue.add", payload: {items}});
    assert.equal(result.ok, true);
    ids.push(...result.data.ids);
  }
  const full = await b.state();
  assert.equal(full.snapshot.queue.total, 1000);
  assert.deepEqual(full.offlineQueue, original);
  const rejected = b.responses.find(r => r.error);
  assert.equal(rejected.error.code, "BAD_REQUEST");
  assert.equal(rejected.error.index, undefined);
  for (const id of ids.slice(0, 2)) {
    assert.ok(b.queue({id: "remove", type: "queue.remove", payload: {id}}).ok);
  }
  const retry = await b.call("ui.reconnect");
  assert.equal(retry.ok, true);
  assert.deepEqual(retry.state.offlineQueue, []);
  const page = b.queue({id: "verify", type: "queue.list", payload: {offset: 998}}).data;
  assert.equal(page.total, 1000);
  assert.deepEqual(page.items.map(x => x.title), ["later1", "later2"]);
});

test("连接本机后清空本机片单，不应顺带删除尚未迁移的暂存项", async t => {
  const b = await browser(t);
  assert.ok(b.queue({id: "seed", type: "queue.add", payload: {items: [{input: watch}]}}).ok);
  const state = await b.state();
  assert.equal(state.snapshot.queue.total, 1);
  // 模拟另一笔暂存写入晚于界面的最后一次刷新。清空前用户只看到本机的 1 条。
  const pending = offline("pending");
  b.data[storageKey] = [pending];
  assert.ok((await b.call("ui.queue_clear")).ok);
  const page = b.queue({id: "read", type: "queue.list", payload: {}}).data;
  assert.equal(page.total, 0);
  assert.deepEqual(b.data[storageKey], [pending]);
});

test("103 条长链接跨批次迁移和翻页，整帧不超过 48 KiB 且顺序不变", async t => {
  const initial = Array.from({length: 103}, (_, i) => ({
    ...offline("row" + i, "https://example.org/" + i + "/" + "a".repeat(1310)),
    title: "影".repeat(160) + i
  }));
  const b = await browser(t, initial);
  let state = await b.state();
  assert.equal(state.offlineQueue.length, 0);
  assert.equal(state.snapshot.queue.total, initial.length);
  while (state.snapshot.queue.has_more) {
    const n = state.snapshot.queue.items.length;
    assert.equal((await b.call("ui.queue_load_more")).ok, true);
    state = await b.state();
    assert.ok(state.snapshot.queue.items.length > n);
  }
  assert.deepEqual(state.snapshot.queue.items.map(x => x.title), initial.map(x => x.title));
  for (const req of b.requests.filter(r => r.type === "queue.add")) {
    assert.ok(size(req) <= 49152);
    assert.ok(req.payload.items.length <= 50);
  }
  for (const res of b.responses) assert.ok(size(res) <= 49152);
});

test("选择片单未确认加载时不能报告成功", async t => {
  const b = await browser(t, [], () => ({status: "pending"}));
  const result = await b.call("ui.queue_select", {id: "it_001"});
  assert.equal(result.ok, false);
  assert.equal(result.code, "NOT_LOADED");
  assert.equal((await b.state()).snapshot.mpv_running, false);
});

test("原网页只在加载确认后暂停主视频，失败时保留播放", async t => {
  let status = "pending";
  const b = await browser(t, [], () => ({status}));
  const video = width => ({readyState: 4, currentTime: 31, paused: false, isConnected: true,
    getBoundingClientRect: () => ({width, height: 90}), pause() {this.paused = true;}});
  const videos = [video(30), video(180)];
  globalThis.document = {querySelectorAll: q => q === "video" ? videos : []};
  t.after(() => { delete globalThis.document; delete globalThis.__yqkProbedVideos; });
  chrome.tabs = {query: async () => [{id: 7, url: watch + "&t=12"}]};
  chrome.scripting = {executeScript: async ({func, args}) => [{result: func(...args)}]};
  assert.equal((await b.call("ui.open_current_tab")).ok, false);
  assert.deepEqual(videos.map(x => x.paused), [false, false]);
  status = "loaded";
  assert.equal((await b.call("ui.open_current_tab")).ok, true);
  assert.equal(b.requests.at(-1).payload.start_pos, 31);
  assert.deepEqual(videos.map(x => x.paused), [false, true]);
});

test("陌生域名仅在确认后允许本次播放", async t => {
  const url = "https://example.org/movie";
  const b = await browser(t, [], req => req.payload.trust_once ? {status: "loaded"} :
    {error: {code: "UNTRUSTED_DOMAIN", host: "example.org"}});
  assert.equal((await b.call("ui.open_url", {url})).ok, false);
  assert.equal((await b.state()).pendingTrust.host, "example.org");
  assert.equal((await b.call("ui.confirm_trust_once")).ok, true);
  assert.equal((await b.call("ui.open_url", {url})).ok, false);
  assert.deepEqual(b.requests.filter(x => x.type === "open").map(x => x.payload.trust_once),
    [false, true, false]);
});

for (const type of ["open", "queue.select"]) {
  test(type + " 短链接换域名后重新确认，确认不跨请求沿用", async t => {
    let expected = "first.example";
    const b = await browser(t, [], ({payload}) => {
      if (payload.trust_once && payload.trust_host === expected) return {status: "loaded"};
      return {error: {code: "UNTRUSTED_DOMAIN", host: expected.toUpperCase()}};
    });
    const url = "https://b23.tv/sample";
    const start = () => type === "open"
      ? b.call("ui.open_url", {url, start_pos: 19})
      : b.call("ui.queue_select", {id: "it_42"});
    assert.equal((await start()).ok, false);
    assert.equal((await b.state()).pendingTrust.host.toLowerCase(), expected);
    expected = "second.example";
    assert.equal((await b.call("ui.confirm_trust_once")).ok, false);
    assert.equal((await b.state()).pendingTrust.host.toLowerCase(), expected);
    assert.equal((await b.call("ui.confirm_trust_once")).ok, true);
    assert.equal((await start()).ok, false);
    assert.equal((await b.call("ui.cancel_trust")).ok, true);
    assert.equal((await b.call("ui.confirm_trust_once")).ok, false);
    const payloads = b.requests.filter(x => x.type === type).map(x => x.payload);
    assert.deepEqual(payloads.map(p => p.trust_host),
      [undefined, "first.example", "second.example", undefined]);
    assert.deepEqual(payloads.map(p => p.trust_once), [false, true, true, false]);
    assert.ok(payloads.every(p => type === "open"
      ? p.input === url && p.start_pos === 19 : p.id === "it_42"));
  });
}
