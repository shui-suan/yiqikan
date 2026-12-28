// yiqikan 桥浏览器扩展后台（Manifest V3 Service Worker）
// 原则：零常驻网页注入，默认 100% 保留网页左键/中键原行为；
// 打开侧边栏只进入 standby 待机态查看/整理片单，不自动拉起 mpv。

import {
  CLIENT_NAME,
  MAX_FRAME_BYTES,
  MAX_TITLE_LEN,
  NATIVE_HOST_NAME,
  QUEUE_PAGE_LIMIT,
  SAFE_BATCH_BYTES,
  extractHost,
  isSupportedHttpUrl,
  makeRequest,
  nextClientItemId,
  takeQueueAddBatch,
  validateFrameBudget,
} from "./protocol.js";
import { mediaInput, TAB_PATTERNS, tabPreview } from "./pages.js";

const MENU_PLAY_LINK = "yqk_play_link";
const MENU_QUEUE_LINK = "yqk_queue_link";
const MENU_PLAY_PAGE = "yqk_play_page";
const MENU_QUEUE_PAGE = "yqk_queue_page";
const STORAGE_OFFLINE_QUEUE = "yqk_offline_queue";

const REQUEST_TIMEOUT_MS = 8000;
const OPEN_TIMEOUT_MS = 50000; // 涵盖 mpv 冷启动（最多 20s）+ yt-dlp 加载（最多 25s）及余量

let nativePort = null;
let bridgeReady = false;
let handshakePromise = null; // 并发握手单飞
let migratePromise = null;   // 并发离线迁移单飞
let offlineLockChain = Promise.resolve(); // 浏览器本地暂存串行互斥

let hostStatus = "idle"; // "idle" | "connecting" | "standby" | "connected" | "missing" | "error"
let hostMessage = "播放器待机 · 可先整理片单";
let snapshot = defaultSnapshot();
let pendingTrust = null; // { kind: "open"|"select", host, ... }
let lastToast = null;

const pendingRequests = new Map(); // id -> { resolve, reject, timer }

function emptyQueuePage() {
  return {
    rev: 0,
    total: 0,
    offset: 0,
    limit: QUEUE_PAGE_LIMIT,
    has_more: false,
    items: [],
  };
}

function defaultSnapshot() {
  return {
    mode: "standby",
    mpv_running: false,
    playback: {
      title: "",
      paused: true,
      pos: null,
      dur: null,
      rate: 1.0,
      buffering: false,
      item_id: null,
    },
    queue: emptyQueuePage(),
    current_id: null,
    driver: "mpv",
    plugins: [],
  };
}

function normalizeQueuePage(raw) {
  if (raw && typeof raw === "object" && Array.isArray(raw.items)) {
    const items = raw.items;
    const total = typeof raw.total === "number" ? raw.total : items.length;
    const offset = typeof raw.offset === "number" ? raw.offset : 0;
    const limit = typeof raw.limit === "number" ? raw.limit : QUEUE_PAGE_LIMIT;
    const hasMore = typeof raw.has_more === "boolean" ? raw.has_more : offset + items.length < total;
    return {
      rev: typeof raw.rev === "number" ? raw.rev : 0,
      total,
      offset,
      limit,
      has_more: hasMore,
      items,
    };
  }
  if (Array.isArray(raw)) {
    return {
      rev: 0,
      total: raw.length,
      offset: 0,
      limit: QUEUE_PAGE_LIMIT,
      has_more: false,
      items: raw,
    };
  }
  return emptyQueuePage();
}

function applySnapshotPayload(payload) {
  if (!payload || typeof payload !== "object") return;
  const base = defaultSnapshot();
  snapshot = {
    ...base,
    ...snapshot,
    ...payload,
    playback: { ...base.playback, ...(payload.playback || {}) },
    queue: payload.queue !== undefined ? normalizeQueuePage(payload.queue) : snapshot.queue,
    plugins: Array.isArray(payload.plugins) ? payload.plugins : snapshot.plugins,
  };
  if (snapshot.mpv_running || snapshot.mode === "live") {
    hostStatus = "connected";
    hostMessage = "已连接本机播放器";
  } else if (bridgeReady) {
    hostStatus = "standby";
    hostMessage = "播放器待机 · 可先整理片单";
  }
}

function activeRoom() {
  if (!bridgeReady || !nativePort || !snapshot.mpv_running) return null;
  const ui = snapshot.plugins.find((p) => p.plugin_id === "sync" && p.enabled)?.ui;
  if (!ui?.connected || typeof ui.room_session !== "string" || !ui.room_session) return null;
  return {
    name: ui.room || "当前房间", session: ui.room_session,
    canControl: ui.can_control ?? (ui.control_mode !== "host" || ui.is_host === true),
    personal: ui.private === true,
  };
}

function checkRoom(session) {
  if (!session || activeRoom()?.session !== session) {
    throw { code: "STALE_ROOM", message: "房间连接已改变，请确认当前房间后重试" };
  }
}

// ------------------------------------------------------------ 初始化与菜单
function registerContextMenus() {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: MENU_PLAY_LINK,
      title: "用一起看立即播放",
      contexts: ["link"],
      targetUrlPatterns: ["http://*/*", "https://*/*"],
    });
    chrome.contextMenus.create({
      id: MENU_QUEUE_LINK,
      title: "静默加入稍后看",
      contexts: ["link"],
      targetUrlPatterns: ["http://*/*", "https://*/*"],
    });
    chrome.contextMenus.create({
      id: MENU_PLAY_PAGE,
      title: "用一起看从当前进度播放",
      contexts: ["page", "video"],
      documentUrlPatterns: ["http://*/*", "https://*/*"],
    });
    chrome.contextMenus.create({
      id: MENU_QUEUE_PAGE,
      title: "将当前页加入稍后看",
      contexts: ["page", "video"],
      documentUrlPatterns: ["http://*/*", "https://*/*"],
    });
  });
}

function setupSidePanelBehavior() {
  if (chrome.sidePanel && chrome.sidePanel.setPanelBehavior) {
    chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});
  }
}

chrome.runtime.onInstalled.addListener(() => {
  registerContextMenus();
  setupSidePanelBehavior();
});

chrome.runtime.onStartup.addListener(() => {
  setupSidePanelBehavior();
});

// ------------------------------------------------------------ 离线暂存队列（串行锁防竞态丢片）
function withOfflineQueueLock(fn) {
  const next = offlineLockChain.then(fn, fn);
  offlineLockChain = next.catch(() => {});
  return next;
}

async function readOfflineQueueRaw() {
  const res = await chrome.storage.local.get(STORAGE_OFFLINE_QUEUE);
  return Array.isArray(res[STORAGE_OFFLINE_QUEUE]) ? res[STORAGE_OFFLINE_QUEUE] : [];
}

async function writeOfflineQueueRaw(items) {
  await chrome.storage.local.set({ [STORAGE_OFFLINE_QUEUE]: items });
}

function appendOfflineItems(items) {
  return withOfflineQueueLock(async () => {
    const list = await readOfflineQueueRaw();
    const ids = new Set(list.map(x => x.id));
    list.push(...items.filter(x => !ids.has(x.id)));
    await writeOfflineQueueRaw(list);
    return list;
  });
}

function removeOfflineItemsByIds(idSet) {
  return withOfflineQueueLock(async () => {
    const list = await readOfflineQueueRaw();
    const remain = list.filter((x) => !idSet.has(x.id));
    if (remain.length !== list.length) {
      await writeOfflineQueueRaw(remain);
    }
    return remain;
  });
}

function markOfflineItemsRejected(reasonById) {
  return withOfflineQueueLock(async () => {
    const list = await readOfflineQueueRaw();
    let changed = false;
    for (const it of list) {
      if (reasonById.has(it.id)) {
        it.invalidReason = reasonById.get(it.id);
        changed = true;
      }
    }
    if (changed) {
      await writeOfflineQueueRaw(list);
    }
    return list;
  });
}

function clearRejectedOfflineLocked() {
  return withOfflineQueueLock(async () => {
    const list = await readOfflineQueueRaw();
    const remain = list.filter((x) => !(x && x.invalidReason));
    if (remain.length !== list.length) {
      await writeOfflineQueueRaw(remain);
    }
    return remain;
  });
}

function clearOfflineQueueLocked() {
  return withOfflineQueueLock(async () => {
    await writeOfflineQueueRaw([]);
    return [];
  });
}

// ------------------------------------------------------------ 状态广播
async function buildUiState() {
  const offlineQueue = await readOfflineQueueRaw();
  return {
    hostStatus,
    hostMessage,
    bridgeReady,
    room: activeRoom(),
    snapshot,
    offlineQueue,
    pendingTrust: pendingTrust
      ? { kind: pendingTrust.kind, host: pendingTrust.host, title: pendingTrust.title || pendingTrust.url || "" }
      : null,
    lastToast,
  };
}

async function broadcastState() {
  const state = await buildUiState();
  chrome.runtime.sendMessage({ kind: "ui.state", state }).catch(() => {});
}

function pushToast(level, text) {
  lastToast = { level, text, ts: Date.now() };
  chrome.runtime.sendMessage({ kind: "ui.toast", toast: lastToast }).catch(() => {});
}

// ------------------------------------------------------------ Native Messaging
function rejectAllPending(code, message) {
  for (const [id, entry] of pendingRequests.entries()) {
    clearTimeout(entry.timer);
    entry.reject({ code, message });
    pendingRequests.delete(id);
  }
}

function classifyDisconnectError(rawErr) {
  const msg = String(rawErr || "");
  if (/not found|forbidden|找不到|未找到|未安装|禁止访问/i.test(msg)) {
    return {
      status: "missing",
      code: "HOST_MISSING",
      text: "未检测到本机桥",
    };
  }
  return {
    status: "idle",
    code: "DISCONNECTED",
    text: "本机桥已断开",
  };
}

function handleNativeMessage(msg) {
  if (!msg || typeof msg !== "object") return;

  if (msg.kind === "res" && typeof msg.id === "string") {
    const entry = pendingRequests.get(msg.id);
    if (!entry) return;
    clearTimeout(entry.timer);
    pendingRequests.delete(msg.id);
    if (msg.ok) {
      entry.resolve(msg.data || {});
    } else {
      const err = msg.error || { code: "INTERNAL_ERROR", message: "桥返回未知错误" };
      entry.reject(err);
    }
    return;
  }

  if (msg.kind === "evt" && typeof msg.type === "string") {
    const payload = msg.payload || {};
    if (msg.type === "state.snapshot") {
      applySnapshotPayload(payload);
      broadcastState();
    } else if (msg.type === "playback.updated") {
      snapshot = {
        ...snapshot,
        mode: "live",
        mpv_running: true,
        playback: { ...snapshot.playback, ...payload },
      };
      if (bridgeReady) {
        hostStatus = "connected";
        hostMessage = "已连接本机播放器";
      }
      broadcastState();
    } else if (msg.type === "queue.updated") {
      const page = normalizeQueuePage(payload);
      snapshot = {
        ...snapshot,
        queue: page,
        current_id: payload.current_id !== undefined ? payload.current_id : snapshot.current_id,
      };
      broadcastState();
    } else if (msg.type === "plugin.event") {
      if (payload.plugin_id === "sync" && payload.name === "room_updated") {
        snapshot = { ...snapshot, plugins: snapshot.plugins.map((p) =>
          p.plugin_id === "sync" ? { ...p, ui: payload.data } : p) };
        broadcastState();
      }
    } else if (msg.type === "ui.toast") {
      pushToast(payload.level || "info", payload.text || "");
    }
    // 未知事件类型按协议 v1 静默忽略
  }
}

function openNativePort() {
  if (nativePort) return nativePort;
  hostStatus = "connecting";
  hostMessage = "正在连接本机桥…";
  const port = chrome.runtime.connectNative(NATIVE_HOST_NAME);
  nativePort = port;

  port.onMessage.addListener((msg) => {
    if (nativePort === port) handleNativeMessage(msg);
  });
  port.onDisconnect.addListener(() => {
    if (nativePort !== port) return;
    const errText = chrome.runtime.lastError ? chrome.runtime.lastError.message : "";
    const info = classifyDisconnectError(errText);
    nativePort = null;
    bridgeReady = false;
    handshakePromise = null;
    hostStatus = info.status;
    hostMessage = info.text;
    rejectAllPending(info.code, info.text);
    broadcastState();
  });

  return port;
}

function sendRawRequest(type, payload = {}, timeoutMs = REQUEST_TIMEOUT_MS, maxBytes = MAX_FRAME_BYTES) {
  return new Promise((resolve, reject) => {
    const req = makeRequest(type, payload);
    const budget = validateFrameBudget(req, maxBytes);
    if (!budget.ok) {
      reject({ code: budget.code, message: budget.message });
      return;
    }
    let port;
    try {
      port = openNativePort();
    } catch (e) {
      hostStatus = "missing";
      hostMessage = "未检测到本机桥";
      reject({ code: "HOST_MISSING", message: hostMessage });
      return;
    }
    const timer = setTimeout(() => {
      pendingRequests.delete(req.id);
      reject({ code: "TIMEOUT", message: `本机桥响应超时（${type}）` });
    }, timeoutMs);

    pendingRequests.set(req.id, { resolve, reject, timer });
    try {
      port.postMessage(req);
    } catch (e) {
      clearTimeout(timer);
      pendingRequests.delete(req.id);
      reject({ code: "SEND_FAILED", message: `发送请求失败：${e.message || e}` });
    }
  });
}

function sendOneShotNative(type, payload = {}, timeoutMs = REQUEST_TIMEOUT_MS, maxBytes = MAX_FRAME_BYTES) {
  return new Promise((resolve, reject) => {
    const req = makeRequest(type, payload);
    const budget = validateFrameBudget(req, maxBytes);
    if (!budget.ok) {
      reject({ code: budget.code, message: budget.message });
      return;
    }
    const timer = setTimeout(() => {
      reject({ code: "TIMEOUT", message: `本机桥响应超时（${type}）` });
    }, timeoutMs);
    try {
      chrome.runtime.sendNativeMessage(NATIVE_HOST_NAME, req, (resp) => {
        clearTimeout(timer);
        if (chrome.runtime.lastError) {
          const info = classifyDisconnectError(chrome.runtime.lastError.message);
          if (info.status === "missing") {
            hostStatus = "missing";
            hostMessage = info.text;
          }
          reject({ code: info.code, message: info.text });
          return;
        }
        if (resp && resp.ok) {
          resolve(resp.data || {});
        } else {
          const err = (resp && resp.error) || { code: "INTERNAL_ERROR", message: "桥返回未知错误" };
          reject(err);
        }
      });
    } catch (e) {
      clearTimeout(timer);
      reject({ code: "HOST_MISSING", message: `无法连接本机桥：${e.message || e}` });
    }
  });
}

/**
 * 离线暂存队列幂等迁移（单飞 + 按实际 UTF-8 字节数 <= 48 KB 动态切批 + 按已成功条目 ID 差集删除；
 * 遇超限/非法单条保留在离线列表并标注 invalidReason 提示用户，绝不丢弃也不阻断其余条目）。
 */
function migrateOfflineQueueIfNeeded() {
  if (migratePromise) return migratePromise;
  migratePromise = (async () => {
    let totalMigrated = 0;
    let totalRejected = 0;
    while (true) {
      const current = await withOfflineQueueLock(() => readOfflineQueueRaw());
      const eligible = current.filter((it) => !it.invalidReason);
      if (!eligible.length) break;

      const { batch, wireItems, rejected } = takeQueueAddBatch(eligible, (it) => ({
        input: it.uri,
        client_item_id: it.id,
        title: String(it.title || "").slice(0, MAX_TITLE_LEN),
        start_pos: it.start_pos || 0,
        driver: "auto",
      }));

      if (rejected.length > 0) {
        const reasonMap = new Map(rejected.map((r) => [r.item.id, r.reason]));
        await markOfflineItemsRejected(reasonMap);
        totalRejected += rejected.length;
      }

      if (!batch.length) {
        // 本轮剩余条目均被标记 invalidReason，继续下一轮（或自然结束）
        continue;
      }

      try {
        await sendRawRequest(
          "queue.add",
          {
            items: wireItems,
            select: false,
          },
          REQUEST_TIMEOUT_MS,
          SAFE_BATCH_BYTES
        );
      } catch (err) {
        const hasValidIndex =
          err && Number.isInteger(err.index) && err.index >= 0 && err.index < batch.length;
        const isContentError =
          err &&
          (err.code === "INVALID_MEDIA" ||
            err.code === "MESSAGE_TOO_LARGE" ||
            err.code === "FILE_NOT_FOUND");

        // 1) 后端返回了有效 error.index（含带 index 的 BAD_REQUEST）：仅隔离该单条，其余合法项继续迁移
        if (hasValidIndex && (isContentError || err.code === "BAD_REQUEST")) {
          const badItem = batch[err.index];
          await markOfflineItemsRejected(
            new Map([[badItem.id, err.message || "条目校验失败，无法迁移"]])
          );
          totalRejected += 1;
          continue;
        }

        // 2) 未提供 index 的明确单条内容错误：单条直接隔离，多条降级逐条提交，绝不误伤同批合法条目
        if (isContentError) {
          if (batch.length === 1) {
            await markOfflineItemsRejected(
              new Map([[batch[0].id, err.message || "条目校验失败，无法迁移"]])
            );
            totalRejected += 1;
            continue;
          }
          let abortedByTransport = false;
          for (let idx = 0; idx < batch.length; idx += 1) {
            const singleRaw = batch[idx];
            const singleWire = wireItems[idx];
            try {
              await sendRawRequest(
                "queue.add",
                { items: [singleWire], select: false },
                REQUEST_TIMEOUT_MS,
                SAFE_BATCH_BYTES
              );
              await removeOfflineItemsByIds(new Set([singleRaw.id]));
              totalMigrated += 1;
            } catch (singleErr) {
              const singleContentErr =
                singleErr &&
                (singleErr.code === "INVALID_MEDIA" ||
                  singleErr.code === "MESSAGE_TOO_LARGE" ||
                  singleErr.code === "FILE_NOT_FOUND" ||
                  (singleErr.code === "BAD_REQUEST" && Number.isInteger(singleErr.index)));
              if (singleContentErr) {
                await markOfflineItemsRejected(
                  new Map([[singleRaw.id, singleErr.message || "条目校验失败，无法迁移"]])
                );
                totalRejected += 1;
              } else {
                abortedByTransport = true;
                break;
              }
            }
          }
          if (abortedByTransport) break;
          continue;
        }
        // 容量已满（无 index 的 BAD_REQUEST）或网络断开/超时：保留合法暂存项，不永久标错
        break;
      }
      const migratedIds = new Set(batch.map((it) => it.id));
      await removeOfflineItemsByIds(migratedIds);
      totalMigrated += batch.length;
    }
    if (totalMigrated > 0) {
      const page = await sendRawRequest("queue.list", { offset: 0, limit: QUEUE_PAGE_LIMIT }).catch(() => null);
      if (page) {
        snapshot = { ...snapshot, queue: normalizeQueuePage(page) };
      }
    }
    if (totalRejected > 0 && totalMigrated > 0) {
      pushToast("warn", `已同步 ${totalMigrated} 条；另有 ${totalRejected} 条因超限保留在暂存列表中，请手动检查`);
    } else if (totalRejected > 0) {
      pushToast("error", `有 ${totalRejected} 条暂存记录因网址过长或体积超限未同步，已保留在列表中供清理`);
    } else if (totalMigrated > 0) {
      pushToast("info", `已将 ${totalMigrated} 条浏览器暂存片单同步到本机队列`);
    }
  })().finally(() => {
    migratePromise = null;
  });
  return migratePromise;
}

/**
 * 并发握手单飞：共用同一次 hello，不会因连续触发导致重复握手和重复迁移。
 * 协议约定：hello 在 mpv 未启动时只进入 standby 待机态，不自动拉起 mpv。
 */
function ensureBridgeHandshake() {
  if (nativePort && bridgeReady) return Promise.resolve(true);
  if (handshakePromise) return handshakePromise;

  handshakePromise = (async () => {
    const data = await sendRawRequest("hello", {
      client: CLIENT_NAME,
      capabilities: ["sidepanel"],
    });
    bridgeReady = true;
    const mpvRunning = Boolean(data.mpv_running || data.mode === "live");
    hostStatus = mpvRunning ? "connected" : "standby";
    hostMessage = mpvRunning
      ? "已连接本机播放器"
      : "播放器待机 · 可先整理片单";
    if (data.snapshot && typeof data.snapshot === "object") {
      applySnapshotPayload({
        ...data.snapshot,
        mode: data.mode || data.snapshot.mode || (mpvRunning ? "live" : "standby"),
        mpv_running: mpvRunning,
      });
    } else {
      snapshot = { ...snapshot, mode: mpvRunning ? "live" : "standby", mpv_running: mpvRunning };
    }
    await sendRawRequest("subscribe", {
      topics: ["playback", "queue", "plugins", "toast"],
    }).catch(() => {});
    await migrateOfflineQueueIfNeeded();
    await broadcastState();
    return true;
  })().catch(err => {
    if (hostStatus === "connecting") {
      hostStatus = "error";
      hostMessage = "本机桥没有响应";
    }
    throw err;
  }).finally(() => {
    handshakePromise = null;
  });

  return handshakePromise;
}

async function callBridge(type, payload = {}, timeoutMs = REQUEST_TIMEOUT_MS) {
  await ensureBridgeHandshake();
  return sendRawRequest(type, payload, timeoutMs);
}

// ------------------------------------------------------------ 按需读取目标视频秒数（精准单目标暂停）
async function probeTabVideo(tabId) {
  if (typeof tabId !== "number") return { hasVideo: false, pos: 0, paused: true, probeId: null };
  const probeId = nextClientItemId("probe");
  try {
    const results = await chrome.scripting.executeScript({
      target: { tabId },
      args: [probeId],
      func: (pid) => {
        const videos = [];
        const collect = (root) => {
          if (!root || !root.querySelectorAll) return;
          for (const v of root.querySelectorAll("video")) videos.push(v);
          for (const el of root.querySelectorAll("*")) {
            if (el.shadowRoot) {
              for (const sv of el.shadowRoot.querySelectorAll("video")) videos.push(sv);
            }
          }
        };
        collect(document);
        let best = null;
        let bestArea = -1;
        for (const v of videos) {
          if (v.readyState < 1) continue;
          const rect = v.getBoundingClientRect();
          const area = Math.max(0, rect.width) * Math.max(0, rect.height);
          if (area > bestArea) {
            bestArea = area;
            best = v;
          }
        }
        if (!best) return { hasVideo: false, pos: 0, paused: true, probeId: null };

        // 仅在扩展隔离 world 中缓存目标元素弱引用，零修改网页 DOM
        const store = (globalThis.__yqkProbedVideos = globalThis.__yqkProbedVideos || new Map());
        if (store.size > 20) {
          const oldestKey = store.keys().next().value;
          store.delete(oldestKey);
        }
        store.set(pid, typeof WeakRef === "function" ? new WeakRef(best) : best);

        const pos = Number.isFinite(best.currentTime) && best.currentTime > 0 ? best.currentTime : 0;
        return {
          hasVideo: true,
          pos: Math.round(pos * 1000) / 1000,
          paused: Boolean(best.paused),
          probeId: pid,
        };
      },
    });
    return (results && results[0] && results[0].result) || { hasVideo: false, pos: 0, paused: true, probeId: null };
  } catch {
    return { hasVideo: false, pos: 0, paused: true, probeId: null };
  }
}

async function pauseProbedVideo(tabId, probeId) {
  if (typeof tabId !== "number" || !probeId) return;
  try {
    await chrome.scripting.executeScript({
      target: { tabId },
      args: [probeId],
      func: (pid) => {
        const store = globalThis.__yqkProbedVideos;
        if (!store || !store.has(pid)) return;
        const ref = store.get(pid);
        store.delete(pid);
        const target = ref && typeof ref.deref === "function" ? ref.deref() : ref;
        if (target && target.isConnected && !target.paused) {
          target.pause();
        }
      },
    });
  } catch {
    // 页面已跳转或关闭则忽略
  }
}

// ------------------------------------------------------------ 核心用户动作
async function actionOpenMedia({
  url,
  title = "",
  startPos = 0,
  tabIdToPause = null,
  probeId = null,
  trustOnce = false,
  trustHost = "",
}) {
  const urlCheck = mediaInput(url);
  if (!urlCheck.ok) {
    pushToast("error", urlCheck.message);
    return { ok: false, code: urlCheck.code, message: urlCheck.message };
  }
  const cleanUrl = urlCheck.url;
  const finalPos = urlCheck.live ? 0 : (startPos > 0 ? startPos : urlCheck.startPos);
  const cleanTitle = String(urlCheck.label || title || "").slice(0, MAX_TITLE_LEN);
  const openPayload = {
    input: cleanUrl,
    title: cleanTitle,
    start_pos: finalPos,
    driver: "auto",
    add_to_queue: true,
    trust_once: Boolean(trustOnce),
  };
  const cleanTrustHost = typeof trustHost === "string" ? trustHost.trim().toLowerCase() : "";
  if (openPayload.trust_once && cleanTrustHost && cleanTrustHost !== "未知域名") {
    openPayload.trust_host = cleanTrustHost;
  }
  try {
    const data = await callBridge("open", openPayload, OPEN_TIMEOUT_MS);

    pendingTrust = null;
    // 严格遵守协议：仅在后端确认 mpv 完成 file-loaded（status === "loaded"）后，才暂停刚才选中的那一个网页视频
    if (data && data.status === "loaded") {
      snapshot = { ...snapshot, mode: "live", mpv_running: true };
      hostStatus = "connected";
      hostMessage = "已连接本机播放器";
      if (tabIdToPause !== null && probeId) {
        await pauseProbedVideo(tabIdToPause, probeId);
      }
      pushToast("info", finalPos > 0 ? `mpv 已加载，从 ${Math.floor(finalPos)} 秒续播` : "mpv 已加载并开始播放");
      await broadcastState();
      return { ok: true };
    }

    pushToast("warn", "桥未确认 mpv 加载完成，已保留原网页播放");
    await broadcastState();
    return { ok: false, message: "mpv 未确认加载完成" };
  } catch (err) {
    if (err && err.code === "UNTRUSTED_DOMAIN") {
      const host = err.host || extractHost(cleanUrl) || "未知域名";
      pendingTrust = {
        kind: "open",
        host,
        url: cleanUrl,
        title: cleanTitle,
        startPos: finalPos,
        tabIdToPause,
        probeId,
      };
      pushToast("warn", `陌生域名 ${host} 需要确认后才能交给 mpv 播放（请在侧边栏确认）`);
      await broadcastState();
      return { ok: false, code: "UNTRUSTED_DOMAIN", message: err.message || `陌生域名 ${host} 需要确认` };
    }
    const msg = err && err.message ? err.message : "mpv 加载失败，已保留原网页播放";
    pushToast("error", msg);
    await broadcastState();
    return { ok: false, message: msg };
  }
}

async function actionQueueSelect({ id, trustOnce = false, trustHost = "" }) {
  const selectPayload = { id, trust_once: Boolean(trustOnce) };
  const cleanTrustHost = typeof trustHost === "string" ? trustHost.trim().toLowerCase() : "";
  if (selectPayload.trust_once && cleanTrustHost && cleanTrustHost !== "未知域名") {
    selectPayload.trust_host = cleanTrustHost;
  }
  try {
    const data = await callBridge("queue.select", selectPayload, OPEN_TIMEOUT_MS);
    pendingTrust = null;
    if (data && data.status === "loaded") {
      snapshot = { ...snapshot, mode: "live", mpv_running: true };
      hostStatus = "connected";
      hostMessage = "已连接本机播放器";
      pushToast("info", "已切换并加载到 mpv");
      await broadcastState();
      return { ok: true };
    }
    pushToast("error", "桥未确认 mpv 加载完成，切换播放失败");
    await broadcastState();
    return { ok: false, code: "NOT_LOADED", message: "mpv 未确认加载完成" };
  } catch (err) {
    if (err && err.code === "UNTRUSTED_DOMAIN") {
      const host = err.host || "未知域名";
      pendingTrust = { kind: "select", host, id, title: err.title || "" };
      pushToast("warn", `陌生域名 ${host} 需要确认后再播放`);
      await broadcastState();
      return { ok: false, code: "UNTRUSTED_DOMAIN", message: err.message || `陌生域名 ${host} 需要确认` };
    }
    const msg = err && err.message ? err.message : "切换播放失败";
    pushToast("error", msg);
    await broadcastState();
    return { ok: false, message: msg };
  }
}

async function actionQueueAdd({ url, title = "", startPos = 0, insertNext = false }) {
  const urlCheck = mediaInput(url);
  if (!urlCheck.ok) {
    pushToast("error", urlCheck.message);
    return { ok: false, code: urlCheck.code, message: urlCheck.message };
  }
  const cleanUrl = urlCheck.url;
  const finalPos = urlCheck.live ? 0 : (startPos > 0 ? startPos : urlCheck.startPos);
  const cleanTitle = String(urlCheck.label || title || "").slice(0, MAX_TITLE_LEN);
  return addPersonalItems([{ input: cleanUrl, title: cleanTitle, start_pos: finalPos }], insertNext);
}

async function addPersonalItems(entries, insertNext = false) {
  const items = entries.map(entry => ({ ...entry, client_item_id: nextClientItemId("q"), driver: "auto" }));
  const reqPayload = { items, select: false, insert_next: Boolean(insertNext) };

  // 普通入队发送前先做最终 UTF-8 字节硬校验（严守 48 KB 安全预算 / 64 KB 上限）
  const budget = validateFrameBudget(makeRequest("queue.add", reqPayload), SAFE_BATCH_BYTES);
  if (!budget.ok) {
    const message = items.length > 1 ? "链接总长度超限，整批未发送，请少选几项" : budget.message;
    pushToast("error", message);
    return { ok: false, code: budget.code, message };
  }

  try {
    // 静默入队：桥已连接走长连接；桥未启动走一次性 Native Messaging 写 queue.json 即退，不拉起 mpv
    if (nativePort && bridgeReady) {
      await sendRawRequest("queue.add", reqPayload, REQUEST_TIMEOUT_MS, SAFE_BATCH_BYTES);
    } else {
      await sendOneShotNative("queue.add", reqPayload, REQUEST_TIMEOUT_MS, SAFE_BATCH_BYTES);
    }
    pushToast("info", items.length === 1 ? "已加入我的片单" : "已将 " + items.length + " 条视频加入我的片单");
    return { ok: true, mode: "bridge" };
  } catch (err) {
    if (err && err.code === "HOST_MISSING") {
      await appendOfflineItems(items.map(item => ({
        id: item.client_item_id,
        kind: "url",
        uri: item.input,
        title: item.title || item.input,
        start_pos: item.start_pos || 0,
        added_at: Math.floor(Date.now() / 1000),
      })));
      pushToast("warn", "未检测到本机桥，已暂存到浏览器稍后看（装桥后自动同步）");
      await broadcastState();
      return { ok: true, mode: "offline" };
    }
    const msg = err && err.message ? err.message : "加入稍后看失败";
    pushToast("error", msg);
    await broadcastState();
    return { ok: false, message: msg };
  }
}

async function actionQueueLoadMore() {
  const q = snapshot.queue || emptyQueuePage();
  if (!bridgeReady || !q.has_more) return { ok: true };
  const page = await callBridge("queue.list", {
    offset: q.items.length,
    limit: QUEUE_PAGE_LIMIT,
  });
  const normalized = normalizeQueuePage(page);
  // 若加载期间队列版本变化，重新拉首页保持一致；否则按 id 去重追加
  if (normalized.rev && q.rev && normalized.rev !== q.rev) {
    const first = await callBridge("queue.list", { offset: 0, limit: QUEUE_PAGE_LIMIT });
    snapshot = { ...snapshot, queue: normalizeQueuePage(first) };
  } else {
    const seen = new Set(q.items.map((x) => x.id));
    const merged = q.items.concat(normalized.items.filter((x) => !seen.has(x.id)));
    snapshot = {
      ...snapshot,
      queue: {
        rev: normalized.rev || q.rev,
        total: normalized.total,
        offset: 0,
        limit: normalized.limit,
        has_more: normalized.has_more && merged.length < normalized.total,
        items: merged,
      },
    };
  }
  await broadcastState();
  return { ok: true };
}

async function getActiveTab() {
  const tabs = await chrome.tabs.query({ active: true, lastFocusedWindow: true, url: TAB_PATTERNS });
  return tabs && tabs[0] ? tabs[0] : null;
}

// Bind collection and confirmation to the window that owns this panel. Never
// fall back to the last focused window, or to arbitrary URLs sent by the UI.
async function checkWindow(windowId) {
  const changed = { code: "STALE_WINDOW", message: "窗口已切换，请回到原窗口重新收集" };
  if (!Number.isInteger(windowId) || windowId < 0) throw changed;
  const win = await chrome.windows.get(windowId).catch(() => null);
  if (win?.id !== windowId || !win.focused || win.incognito) throw changed;
}

async function windowPages(windowId) {
  await checkWindow(windowId);
  const tabs = await chrome.tabs.query({ windowId, url: TAB_PATTERNS }).catch(() => null);
  if (!tabs) throw { code: "STALE_WINDOW", message: "无法读取此窗口，请重新收集" };
  const unique = new Map();
  let hasCollections = false;
  for (const tab of tabs.sort((a, b) => a.index - b.index)) {
    if (tab.windowId !== windowId) continue;
    const page = tabPreview(tab);
    // A collection by itself is never playable. It needs a separate selection.
    if (page?.series && !page.video) hasCollections = true;
    if (page?.video && !unique.has(page.video)) unique.set(page.video, page);
  }
  await checkWindow(windowId);
  return { pages: [...unique.values()], hasCollections };
}

async function collectTabs(windowId) {
  const { pages, hasCollections } = await windowPages(windowId);
  const items = pages.map(({ key, label }) => ({ key, label }));
  return { ok: true, items, hasCollections, room_session: activeRoom()?.session };
}

async function addTabs({ windowId, keys, target, room_session }) {
  if (!["personal", "room"].includes(target) || !Array.isArray(keys) || !keys.length ||
      keys.length > QUEUE_PAGE_LIMIT || new Set(keys).size !== keys.length) {
    throw { code: "BAD_REQUEST", message: "一次可以勾选 1 到 " + QUEUE_PAGE_LIMIT + " 项" };
  }
  const { pages } = await windowPages(windowId);
  const byKey = new Map(pages.map(page => [page.key, page]));
  const chosen = keys.map(key => byKey.get(key));
  if (chosen.some(page => !page)) {
    throw { code: "STALE_TAB", message: "所选标签页已变动，整批未发送，请重新收集" };
  }
  if (target === "personal") {
    return addPersonalItems(chosen.map(page => ({ input: page.video, title: page.label })));
  }
  checkRoom(room_session);
  const { submitted } = await sendRawRequest("browser.series.tabs",
    { urls: chosen.map(page => page.video), room_session }, REQUEST_TIMEOUT_MS, SAFE_BATCH_BYTES).catch(err => {
      if (err.code !== "BAD_REQUEST") throw err;
      throw { code: err.code, message: "房间批量投送未受理，请更新一起看和扩展，或逐条加入" };
    });
  if (submitted !== chosen.length) {
    throw { code: "NOT_CONFIRMED", message: "未确认全部提交，请先核对房间片单" };
  }
  pushToast("info", "已提交 " + submitted + " 项，请在房间片单核对");
  return { ok: true };
}

async function handleCurrentTabAction(mode, msg = {}, tab = null) {
  tab = tab || await getActiveTab();
  if (!tab || !isSupportedHttpUrl(tab.url || "")) {
    pushToast("warn", "当前标签页不是可识别的网页视频");
    return { ok: false, message: "当前标签页不是有效网页" };
  }
  const page = tabPreview(tab);
  if ((mode === "room" || mode === "series" || msg.tabKey !== undefined) &&
      (!page || page.key !== msg.tabKey)) {
    throw { code: "STALE_TAB", message: "网页已改变，请核对当前页后重试" };
  }
  if (msg.tabKey !== undefined && tab.windowId !== undefined) await checkWindow(tab.windowId);
  if (mode === "series") {
    if (!page.series) throw { code: "SERIES_URL", message: "请打开支持选集的网页" };
    return resolveSeries(page.series);
  }
  if (mode === "room") {
    if (!page.video) throw { code: "INVALID_MEDIA", message: "请选择一个公开播放页" };
    checkRoom(msg.room_session);
    await sendRawRequest("browser.room.add", { url: page.video, room_session: msg.room_session });
    pushToast("info", "已提交到房间片单，结果以房间片单为准");
    return { ok: true };
  }
  if (!page?.video) {
    const message = page?.series ? "请在侧边栏打开「选集」" : "请打开 B 站、YouTube 或 Twitch 公开播放页，其他网址可手动粘贴";
    pushToast("warn", message);
    return { ok: false, code: "INVALID_MEDIA", message };
  }
  const probed = page?.live ? {} : await probeTabVideo(tab.id);
  const startPos = probed.pos || 0;
  if (mode === "open") {
    return actionOpenMedia({
      url: tab.url,
      startPos,
      tabIdToPause: probed.hasVideo && !probed.paused ? tab.id : null,
      probeId: probed.hasVideo && !probed.paused ? probed.probeId : null,
    });
  }
  return actionQueueAdd({ url: tab.url, startPos });
}

async function resolveSeries(url) {
  // The native preview is paginated by bytes as well as by row count.
  let page = await callBridge("browser.series.resolve", { url }, 20000);
  const { token, count, room_session } = page;
  const invalid = { code: "INVALID_LIST", message: "分集预览不完整，请重新选集" };
  if (!token || !Number.isInteger(count) || count < 1 || count > 200) throw invalid;
  const items = [];
  while (true) {
    if (page.token !== token || page.count !== count || page.room_session !== room_session ||
        page.offset !== items.length || !Array.isArray(page.items) || !page.items.length ||
        page.items.length > QUEUE_PAGE_LIMIT || items.length + page.items.length > count) throw invalid;
    for (const { index, title, duration } of page.items) {
      if (index !== items.length + 1) throw invalid;
      items.push({ index, title, duration });
    }
    if (!page.has_more) break;
    page = await sendRawRequest("browser.series.page", { token, offset: items.length });
  }
  if (items.length !== count) throw invalid;
  return { ok: true, token, room_session, items };
}

async function addSeries({ token, indices, target, room_session }) {
  if (!["room", "personal"].includes(target) || !Array.isArray(indices) || !indices.length ||
      indices.length > 200 || new Set(indices).size !== indices.length ||
      indices.some((x) => !Number.isInteger(x) || x < 1 || x > 200)) {
    throw { code: "BAD_REQUEST", message: "请勾选要加入的分集" };
  }
  const payload = { token, indices, target };
  if (target === "room") {
    checkRoom(room_session);
    payload.room_session = room_session;
  }
  const result = await sendRawRequest("browser.series.add", payload);
  pushToast("info", target === "room"
    ? "已向房间提交 " + result.submitted + " 集，结果以房间片单为准"
    : "我的片单新增 " + result.added + " 集，已跳过重复项");
  return { ok: true };
}

// ------------------------------------------------------------ 右键菜单 & 快捷键
chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId === MENU_PLAY_LINK && info.linkUrl) {
    await actionOpenMedia({ url: info.linkUrl });
  } else if (info.menuItemId === MENU_QUEUE_LINK && info.linkUrl) {
    await actionQueueAdd({ url: info.linkUrl });
  } else if (info.menuItemId === MENU_PLAY_PAGE && tab && tab.url) {
    await handleCurrentTabAction("open", {}, tab);
  } else if (info.menuItemId === MENU_QUEUE_PAGE && tab && tab.url) {
    await handleCurrentTabAction("queue", {}, tab);
  }
});

chrome.commands.onCommand.addListener(async (command) => {
  if (command === "open-current-page") {
    await handleCurrentTabAction("open");
  } else if (command === "queue-current-page") {
    await handleCurrentTabAction("queue");
  }
});

// ------------------------------------------------------------ 侧边栏消息入口
chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg || typeof msg !== "object") return false;

  (async () => {
    try {
      switch (msg.cmd) {
        case "ui.get_state": {
          // 侧边栏打开时仅轻握手拉取 standby/live 状态与片单，不自动启动 mpv
          if (!bridgeReady && hostStatus !== "missing") {
            await ensureBridgeHandshake().catch(() => {});
          }
          sendResponse({ ok: true, state: await buildUiState() });
          return;
        }
        case "ui.reconnect": {
          if (nativePort) {
            rejectAllPending("DISCONNECTED", "已断开，请核对片单后重试");
            try { nativePort.disconnect(); } catch {}
            nativePort = null;
            bridgeReady = false;
            handshakePromise = null;
          }
          await ensureBridgeHandshake();
          sendResponse({ ok: true, state: await buildUiState() });
          return;
        }
        case "ui.open_current_tab": {
          sendResponse(await handleCurrentTabAction("open", msg));
          return;
        }
        case "ui.queue_current_tab": {
          sendResponse(await handleCurrentTabAction("queue", msg));
          return;
        }
        case "ui.room_current_tab": {
          sendResponse(await handleCurrentTabAction("room", msg));
          return;
        }
        case "ui.tabs_collect": {
          sendResponse(await collectTabs(msg.windowId));
          return;
        }
        case "ui.tabs_add": {
          sendResponse(await addTabs(msg));
          return;
        }
        case "ui.series_resolve": {
          sendResponse(await handleCurrentTabAction("series", msg));
          return;
        }
        case "ui.series_add": {
          sendResponse(await addSeries(msg));
          return;
        }
        case "ui.open_url": {
          sendResponse(
            await actionOpenMedia({
              url: msg.url || "",
              title: msg.title || "",
              startPos: Number(msg.start_pos) || 0,
            })
          );
          return;
        }
        case "ui.confirm_trust_once": {
          const pending = pendingTrust;
          if (!pending) {
            sendResponse({ ok: false, message: "没有待确认的陌生域名" });
            return;
          }
          pendingTrust = null;
          if (pending.kind === "select") {
            sendResponse(await actionQueueSelect({ id: pending.id, trustOnce: true, trustHost: pending.host }));
          } else {
            sendResponse(await actionOpenMedia({ ...pending, trustOnce: true, trustHost: pending.host }));
          }
          return;
        }
        case "ui.cancel_trust": {
          pendingTrust = null;
          await broadcastState();
          sendResponse({ ok: true });
          return;
        }
        case "ui.queue_add_url": {
          sendResponse(
            await actionQueueAdd({
              url: msg.url || "",
              title: msg.title || "",
              startPos: Number(msg.start_pos) || 0,
            })
          );
          return;
        }
        case "ui.queue_select": {
          sendResponse(await actionQueueSelect({ id: msg.id }));
          return;
        }
        case "ui.queue_load_more": {
          sendResponse(await actionQueueLoadMore());
          return;
        }
        case "ui.offline_remove": {
          await removeOfflineItemsByIds(new Set([msg.id]));
          await broadcastState();
          sendResponse({ ok: true });
          return;
        }
        case "ui.offline_clear_rejected": {
          await clearRejectedOfflineLocked();
          await broadcastState();
          sendResponse({ ok: true });
          return;
        }
        case "ui.queue_remove": {
          if (bridgeReady) {
            await callBridge("queue.remove", { id: msg.id });
          } else {
            await removeOfflineItemsByIds(new Set([msg.id]));
            await broadcastState();
          }
          sendResponse({ ok: true });
          return;
        }
        case "ui.queue_clear": {
          if (bridgeReady) {
            // 已连接本机桥时只清空本机片单，绝不误删尚未迁移的浏览器暂存记录
            await callBridge("queue.clear", {});
            snapshot = { ...snapshot, queue: emptyQueuePage(), current_id: null };
          } else {
            await clearOfflineQueueLocked();
          }
          await broadcastState();
          sendResponse({ ok: true });
          return;
        }
        case "ui.toggle_pause": {
          await callBridge("control.toggle_pause", {});
          sendResponse({ ok: true });
          return;
        }
        case "ui.seek": {
          await callBridge("control.seek", { pos: Math.max(0, Number(msg.pos) || 0), mode: "absolute" });
          sendResponse({ ok: true });
          return;
        }
        case "ui.plugin_toggle": {
          const result = await callBridge("plugin.toggle", {
            plugin_id: msg.plugin_id,
            enabled: Boolean(msg.enabled),
          });
          if (Array.isArray(result.plugins)) {
            snapshot = { ...snapshot, plugins: result.plugins };
            await broadcastState();
          }
          sendResponse({ ok: true });
          return;
        }
        default:
          sendResponse({ ok: false, message: `未知命令：${msg.cmd}` });
      }
    } catch (err) {
      const reason = {
        STALE_ROOM: "房间连接已变动，请核对房间后重新收集或选集",
        NOT_IN_ROOM: "请在一起看中加入房间，然后点「重连」",
        PLAYER_UNAVAILABLE: "请先打开一起看，然后点「重连」",
        HOST_MISSING: "请在一起看的「浏览器一键送片」中登记本机桥，再点「重连」",
        FORBIDDEN: "当前操作未获允许，请联系房主或使用我的片单",
        TIMEOUT: "本机桥响应超时，请先核对片单，再点「重连」",
      }[err?.code];
      const text = reason || err?.message || "操作未完成，请重连后再试";
      pushToast("error", text);
      await broadcastState();
      sendResponse({ ok: false, code: err?.code, message: text });
    }
  })();

  return true;
});
