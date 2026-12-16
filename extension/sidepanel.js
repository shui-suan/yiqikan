// yiqikan 桥侧边栏逻辑（仅通过 background.js 通信；所有文本走 textContent 防 XSS）

import { fmtTime, isSupportedHttpUrl } from "./protocol.js";

const elStatusDot = document.getElementById("status-dot");
const elStatusMsg = document.getElementById("status-msg");
const btnReconnect = document.getElementById("btn-reconnect");

const elTrustCard = document.getElementById("trust-card");
const elTrustDesc = document.getElementById("trust-desc");
const btnTrustAllow = document.getElementById("btn-trust-allow");
const btnTrustCancel = document.getElementById("btn-trust-cancel");

const elTabTitle = document.getElementById("tab-title");
const btnTabOpen = document.getElementById("btn-tab-open");
const btnTabQueue = document.getElementById("btn-tab-queue");

const elDriverBadge = document.getElementById("driver-badge");
const elPlayTitle = document.getElementById("play-title");
const elSeekBar = document.getElementById("seek-bar");
const btnTogglePause = document.getElementById("btn-toggle-pause");
const elPlayTime = document.getElementById("play-time");

const elQueueCount = document.getElementById("queue-count");
const btnQueueClear = document.getElementById("btn-queue-clear");
const elOfflineBanner = document.getElementById("offline-banner");
const manualForm = document.getElementById("manual-form");
const inputManualUrl = document.getElementById("manual-url");
const btnManualPlay = document.getElementById("btn-manual-play");
const elQueueList = document.getElementById("queue-list");
const btnQueueMore = document.getElementById("btn-queue-more");
const elQueueEmpty = document.getElementById("queue-empty");

const elPluginsCard = document.getElementById("plugins-card");
const elPluginList = document.getElementById("plugin-list");
const elToast = document.getElementById("toast");

let currentState = null;
let seekingDrag = false;
let toastTimer = null;

function sendBg(payload) {
  return chrome.runtime.sendMessage(payload);
}

function showToast(toast) {
  if (!toast || !toast.text) return;
  elToast.textContent = toast.text;
  elToast.className = `toast ${toast.level || "info"}`;
  elToast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    elToast.hidden = true;
  }, 4500);
}

async function refreshActiveTabPreview() {
  try {
    const tabs = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
    const tab = tabs && tabs[0];
    if (tab && isSupportedHttpUrl(tab.url || "")) {
      elTabTitle.textContent = tab.title || tab.url;
      btnTabOpen.disabled = false;
      btnTabQueue.disabled = false;
    } else {
      elTabTitle.textContent = "当前标签页不是视频网页";
      btnTabOpen.disabled = true;
      btnTabQueue.disabled = true;
    }
  } catch {
    elTabTitle.textContent = "无法读取当前标签页";
    btnTabOpen.disabled = true;
    btnTabQueue.disabled = true;
  }
}

function renderState(state) {
  if (!state) return;
  currentState = state;

  // 连接状态（区分 connected / standby / missing / idle）
  elStatusDot.className = `dot ${state.hostStatus || "idle"}`;
  elStatusMsg.textContent = state.hostMessage || "桥核心待机";

  // 陌生域名确认条
  const pt = state.pendingTrust;
  if (pt && pt.host) {
    elTrustCard.hidden = false;
    elTrustDesc.textContent = `域名 ${pt.host} 不在信任白名单中，是否允许本次交给 mpv 播放？`;
  } else {
    elTrustCard.hidden = true;
    elTrustDesc.textContent = "";
  }

  const snap = state.snapshot || {};
  const pb = snap.playback || {};
  const connected = Boolean(state.bridgeReady);
  const mpvRunning = Boolean(connected && (snap.mpv_running || snap.mode === "live"));

  // 正在播放卡片（standby 态不启 mpv，播控禁用）
  elDriverBadge.textContent = mpvRunning ? (snap.driver || "mpv") : "待机";
  elPlayTitle.textContent = mpvRunning
    ? (pb.title || "mpv 空闲中")
    : "mpv 未启动（点片单或右键播放时自动启动）";

  const hasDur = mpvRunning && typeof pb.dur === "number" && pb.dur > 0;
  const hasPos = mpvRunning && typeof pb.pos === "number" && pb.pos >= 0;
  btnTogglePause.disabled = !mpvRunning || (!pb.title && !hasPos);
  btnTogglePause.textContent = pb.paused ? "播放" : "暂停";

  elSeekBar.disabled = !mpvRunning || !hasDur;
  if (hasDur && !seekingDrag) {
    elSeekBar.max = String(Math.floor(pb.dur));
    elSeekBar.value = String(Math.min(Math.floor(pb.dur), Math.floor(pb.pos || 0)));
  } else if (!hasDur && !seekingDrag) {
    elSeekBar.max = "100";
    elSeekBar.value = "0";
  }
  elPlayTime.textContent = mpvRunning ? `${fmtTime(pb.pos)} / ${fmtTime(pb.dur)}` : "--:-- / --:--";

  // 个人待播队列（装桥后只认本机分页队列；若存在迁移失败保留的离线异常项，一并保留提示）
  const qPage = snap.queue && typeof snap.queue === "object" && Array.isArray(snap.queue.items)
    ? snap.queue
    : { items: Array.isArray(snap.queue) ? snap.queue : [], total: 0, has_more: false };
  const offlineItems = Array.isArray(state.offlineQueue) ? state.offlineQueue : [];
  const rejectedOffline = connected ? offlineItems.filter((x) => x && x.invalidReason) : [];
  const usingOffline = !connected && offlineItems.length > 0;
  const items = connected ? qPage.items : offlineItems;
  const totalCount = connected
    ? (typeof qPage.total === "number" ? Math.max(qPage.total, items.length) : items.length)
    : items.length;
  const hasMore = Boolean(connected && qPage.has_more && items.length < totalCount);

  if (usingOffline) {
    elOfflineBanner.hidden = false;
    elOfflineBanner.textContent = "未检测到本机桥：以下条目暂存于浏览器，装桥后自动同步到本机单一队列。";
  } else if (rejectedOffline.length > 0) {
    elOfflineBanner.hidden = false;
    elOfflineBanner.textContent = `有 ${rejectedOffline.length} 条历史暂存因网址过长或超限未同步，已保留在底部供手动删除。`;
  } else {
    elOfflineBanner.hidden = true;
  }
  elQueueCount.textContent = `(${totalCount})`;
  btnQueueClear.hidden = totalCount === 0;
  elQueueEmpty.hidden = totalCount > 0 || rejectedOffline.length > 0;
  btnQueueMore.hidden = !hasMore;
  if (hasMore) {
    btnQueueMore.textContent = `加载更多（已显示 ${items.length} / ${totalCount}）`;
  }

  elQueueList.replaceChildren();
  const renderList = connected ? items.concat(rejectedOffline) : items;
  for (const it of renderList) {
    const isRejected = Boolean(it && it.invalidReason);
    const li = document.createElement("li");
    const isCurrent = connected && !isRejected && snap.current_id && it.id === snap.current_id;
    li.className = isRejected ? "queue-item invalid" : (isCurrent ? "queue-item current" : "queue-item");

    const main = document.createElement("div");
    main.className = "queue-main";
    main.title = it.invalidReason || it.uri || it.name || "";

    const titleEl = document.createElement("div");
    titleEl.className = "queue-title";
    titleEl.textContent = (isCurrent ? "▶ " : "") + (it.title || it.name || it.uri || "未命名");

    const metaEl = document.createElement("div");
    metaEl.className = isRejected ? "queue-meta error-text" : "queue-meta tc";
    if (isRejected) {
      metaEl.textContent = `未同步：${it.invalidReason}`;
    } else {
      const metaParts = [];
      metaParts.push(it.kind === "file" ? "本地文件" : (it.source_hint || "网页"));
      if (typeof it.start_pos === "number" && it.start_pos > 0) {
        metaParts.push(`从 ${fmtTime(it.start_pos)}`);
      }
      if (typeof it.dur === "number" && it.dur > 0) {
        metaParts.push(fmtTime(it.dur));
      }
      metaEl.textContent = metaParts.join(" · ");
    }

    main.append(titleEl, metaEl);
    if (!isRejected) {
      main.addEventListener("click", () => {
        if (connected) {
          sendBg({ cmd: "ui.queue_select", id: it.id });
        } else if (it.uri) {
          sendBg({ cmd: "ui.open_url", url: it.uri, title: it.title || "", start_pos: it.start_pos || 0 });
        }
      });
    }

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "small quiet danger";
    delBtn.textContent = "删";
    delBtn.title = isRejected ? "清理该未同步条目" : "从个人队列移除";
    delBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      sendBg({ cmd: isRejected ? "ui.offline_remove" : "ui.queue_remove", id: it.id });
    });

    li.append(main, delBtn);
    elQueueList.append(li);
  }

  // 插件区（仅当核心下发插件列表时展开）
  const plugins = connected && Array.isArray(snap.plugins) ? snap.plugins : [];
  elPluginsCard.hidden = plugins.length === 0;
  elPluginList.replaceChildren();
  for (const p of plugins) {
    const li = document.createElement("li");
    li.className = "plugin-row";

    const nameSpan = document.createElement("span");
    nameSpan.className = "plugin-name";
    nameSpan.textContent = p.name || p.plugin_id;

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = p.enabled ? "small primary" : "small";
    toggleBtn.textContent = p.enabled ? "已开启" : "开启";
    toggleBtn.addEventListener("click", () => {
      sendBg({ cmd: "ui.plugin_toggle", plugin_id: p.plugin_id, enabled: !p.enabled });
    });

    li.append(nameSpan, toggleBtn);
    elPluginList.append(li);
  }
}

// ------------------------------------------------------------ 事件绑定
btnReconnect.addEventListener("click", async () => {
  const res = await sendBg({ cmd: "ui.reconnect" });
  if (res && res.state) renderState(res.state);
});

btnTrustAllow.addEventListener("click", () => {
  sendBg({ cmd: "ui.confirm_trust_once" });
});

btnTrustCancel.addEventListener("click", () => {
  sendBg({ cmd: "ui.cancel_trust" });
});

btnQueueMore.addEventListener("click", () => {
  sendBg({ cmd: "ui.queue_load_more" });
});

btnTabOpen.addEventListener("click", () => {
  sendBg({ cmd: "ui.open_current_tab" });
});

btnTabQueue.addEventListener("click", () => {
  sendBg({ cmd: "ui.queue_current_tab" });
});

btnTogglePause.addEventListener("click", () => {
  sendBg({ cmd: "ui.toggle_pause" });
});

elSeekBar.addEventListener("input", () => {
  seekingDrag = true;
  const dur = currentState && currentState.snapshot && currentState.snapshot.playback
    ? currentState.snapshot.playback.dur
    : null;
  elPlayTime.textContent = `${fmtTime(Number(elSeekBar.value))} / ${fmtTime(dur)}`;
});

elSeekBar.addEventListener("change", () => {
  seekingDrag = false;
  sendBg({ cmd: "ui.seek", pos: Number(elSeekBar.value) });
});

manualForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const url = inputManualUrl.value.trim();
  if (!url) return;
  const res = await sendBg({ cmd: "ui.queue_add_url", url });
  if (res && res.ok) inputManualUrl.value = "";
});

btnManualPlay.addEventListener("click", async () => {
  const url = inputManualUrl.value.trim();
  if (!url) return;
  const res = await sendBg({ cmd: "ui.open_url", url });
  if (res && res.ok) inputManualUrl.value = "";
});

btnQueueClear.addEventListener("click", () => {
  sendBg({ cmd: "ui.queue_clear" });
});

chrome.runtime.onMessage.addListener((msg) => {
  if (!msg || typeof msg !== "object") return;
  if (msg.kind === "ui.state" && msg.state) {
    renderState(msg.state);
  } else if (msg.kind === "ui.toast" && msg.toast) {
    showToast(msg.toast);
  }
});

chrome.tabs.onActivated.addListener(refreshActiveTabPreview);
chrome.tabs.onUpdated.addListener((_tabId, changeInfo) => {
  if (changeInfo.title || changeInfo.url) refreshActiveTabPreview();
});

// 初始化拉取状态
(async () => {
  await refreshActiveTabPreview();
  const res = await sendBg({ cmd: "ui.get_state" });
  if (res && res.state) {
    renderState(res.state);
    if (res.state.lastToast) showToast(res.state.lastToast);
  }
})();
