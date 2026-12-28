// yiqikan 桥侧边栏逻辑（仅通过 background.js 通信；所有文本走 textContent 防 XSS）

import { fmtTime, QUEUE_PAGE_LIMIT } from "./protocol.js";
import { mediaInput, TAB_PATTERNS, tabPreview } from "./pages.js";

const elStatusDot = document.getElementById("status-dot");
const elStatusMsg = document.getElementById("status-msg");
const btnReconnect = document.getElementById("btn-reconnect");
const diagnosis = document.getElementById("diagnosis");
const btnCurrent = document.getElementById("btn-current");
const btnCollect = document.getElementById("btn-collect");
const btnRefresh = document.getElementById("btn-refresh-tabs");

const elTrustCard = document.getElementById("trust-card");
const elTrustDesc = document.getElementById("trust-desc");
const btnTrustAllow = document.getElementById("btn-trust-allow");
const btnTrustCancel = document.getElementById("btn-trust-cancel");

const elTabTitle = document.getElementById("tab-title");
const btnTabOpen = document.getElementById("btn-tab-open");
const btnTabQueue = document.getElementById("btn-tab-queue");
const btnTabRoom = document.getElementById("btn-tab-room");
const btnSeries = document.getElementById("btn-series");
const seriesPreview = document.getElementById("series-preview");
const seriesList = document.getElementById("series-list");
const seriesAll = document.getElementById("series-all");
const seriesQueue = document.getElementById("btn-series-queue");
const seriesRoom = document.getElementById("btn-series-room");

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
let activeTab = null;
let tabRevision = 0;
let pendingAction = "";
let preview = null;

const themeKey = "yqk_panel_theme";
const modes = ["auto", "light", "dark"];
const systemDark = matchMedia("(prefers-color-scheme: dark)");
let mode = "auto";
function applyTheme(name) {
  mode = modes.includes(name) ? name : "auto";
  document.documentElement.dataset.theme = mode === "auto" ? (systemDark.matches ? "dark" : "light") : mode;
  for (const value of modes) {
    document.getElementById("theme-" + value).setAttribute("aria-pressed", String(mode === value));
  }
}
applyTheme(mode);
systemDark.addEventListener("change", () => applyTheme(mode));
chrome.storage.local.get(themeKey).then(data => applyTheme(data[themeKey])).catch(() => {});
chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes[themeKey]) applyTheme(changes[themeKey].newValue);
});
for (const value of modes) {
  document.getElementById("theme-" + value).addEventListener("click", () => {
    applyTheme(value);
    chrome.storage.local.set({ [themeKey]: value }).catch(() => {
      showToast({ level: "warn", text: "外观已切换，这次未能保存偏好" });
    });
  });
}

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
  const revision = ++tabRevision;
  let tab;
  try {
    [tab] = await chrome.tabs.query({ active: true, currentWindow: true, url: TAB_PATTERNS });
  } catch {
    tab = null;
  }
  if (revision !== tabRevision) return;
  const next = tabPreview(tab);
  if (!preview?.tabs && next?.key !== activeTab?.key) clearPreview();
  activeTab = next;
  renderSendControls();
}

function renderSendControls() {
  const page = activeTab;
  const room = currentState?.room;
  const busy = Boolean(pendingAction);
  const tabs = Boolean(preview?.tabs);
  btnCurrent.disabled = btnCollect.disabled = btnRefresh.disabled = busy;
  btnCurrent.setAttribute("aria-pressed", String(!tabs));
  btnCollect.setAttribute("aria-pressed", String(tabs));
  btnCollect.textContent = pendingAction === "ui.tabs_collect" ? "正在收集…" : "收集本窗口";
  document.getElementById("current-page").hidden = tabs;
  btnRefresh.hidden = !tabs;
  elTabTitle.textContent = page?.label || "当前页没有可投送的视频";
  document.getElementById("tab-source").hidden = Boolean(page);
  const snap = currentState?.snapshot;
  const caps = currentState?.bridgeReady && snap?.mpv_running ? snap.player?.capabilities : null;
  const localOnly = caps?.online_video === false;
  const missing = currentState?.hostStatus === "missing";
  btnManualPlay.disabled = localOnly || missing;
  btnTabOpen.hidden = !page?.video;
  btnTabOpen.disabled = localOnly || busy || missing || !page?.video;
  btnTabQueue.disabled = busy || !page?.video;
  btnTabRoom.disabled = busy || !page?.video || !room;
  document.getElementById("tab-actions").hidden = !page?.video || Boolean(preview);
  const hint = document.getElementById("room-hint");
  hint.textContent = "";
  if (room) {
    hint.textContent = "房间「" + room.name + "」 · " + (room.canControl === false
      ? "仅房主可控制房间播放，你仍可加入片单。要一起控制，请房主切换到「全员控」。"
      : "加入片单不会切换播放");
  } else if (snap?.mpv_running && currentState.bridgeReady) {
    hint.textContent = "在一起看中加入房间，就能分享给朋友。";
  }
  if (localOnly) hint.textContent += " 播放网页视频请切回 mpv。";
  btnSeries.hidden = !page?.series || caps?.series === false;
  btnSeries.disabled = busy || missing;
  btnSeries.textContent = pendingAction === "ui.series_resolve" ? "正在读取公开分集…"
    : preview ? "收起选集" : (page?.series?.startsWith("https://www.youtube.com/") ? "选集 · YouTube 播放列表" : "选集 · B站分 P / 番剧 / 合集");
  btnSeries.setAttribute("aria-expanded", String(Boolean(preview)));
  seriesPreview.hidden = !preview;
  if (preview) {
    const count = preview.indices.size;
    const total = preview.items.length;
    const sameRoom = room && room.session === preview.room_session;
    const max = tabs ? Math.min(QUEUE_PAGE_LIMIT, total) : total;
    document.getElementById("select-all").hidden = !total;
    document.getElementById("selection-actions").hidden = !total;
    document.getElementById("all-text").textContent = total > max ? "前 " + max + " 项" : "全选";
    document.getElementById("series-count").textContent = total
      ? "已选 " + count + " / " + total + (tabs ? " 项" : " 集") : "没有找到播放页";
    const selectionHint = document.getElementById("series-hint");
    selectionHint.textContent = !total
      ? "在本窗口打开 B 站、YouTube 或 Twitch 视频后重新收集。合集页请切回「当前网页」选集。"
      : room && !sameRoom ? "房间连接已改变，要发到房间请" + (tabs ? "重新收集" : "重新选集")
      : tabs ? "按标签顺序加入，仅使用公开播放页标识。" + (total > max ? "每次最多 " + max + " 项。" : "")
      : "按列表顺序加入，不会立即播放";
    if (total && preview.hasCollections && !(room && !sameRoom)) {
      selectionHint.textContent += "合集请在对应网页点「选集」。";
    }
    seriesQueue.disabled = busy || !count || count > max;
    seriesRoom.disabled = busy || !count || count > max || !sameRoom;
    seriesAll.checked = count > 0 && count === max && preview.items.slice(0, max).every(row => preview.indices.has(row.index));
    seriesAll.indeterminate = count > 0 && !seriesAll.checked;
    seriesAll.disabled = busy;
    seriesList.inert = busy;
  }
}

function clearPreview() {
  preview = null;
  seriesList.replaceChildren();
}

function showPreview(result) {
  clearPreview();
  preview = { ...result, indices: new Set() };
  for (const row of result.items) {
    const label = document.createElement("label");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.addEventListener("change", () => {
      if (box.checked && preview.tabs && preview.indices.size >= QUEUE_PAGE_LIMIT) {
        box.checked = false;
        showToast({ level: "warn", text: "一次最多勾选 " + QUEUE_PAGE_LIMIT + " 项" });
        return;
      }
      if (box.checked) preview.indices.add(row.index);
      else preview.indices.delete(row.index);
      renderSendControls();
    });
    const title = document.createElement("span");
    title.textContent = preview.tabs ? row.label : row.index + ". " + row.title;
    const duration = document.createElement("small");
    duration.textContent = row.duration ? fmtTime(row.duration) : "";
    label.append(box, title, duration);
    seriesList.append(label);
  }
  seriesList.scrollTop = 0;
}

async function sendFromTab(cmd, extra = {}) {
  if (pendingAction) return;
  const key = activeTab?.key;
  pendingAction = cmd;
  renderSendControls();
  try {
    const tabs = cmd === "ui.tabs_collect" || cmd === "ui.tabs_add";
    if (cmd === "ui.tabs_collect") extra.windowId = (await chrome.windows.getCurrent()).id;
    const result = await sendBg(tabs ? { cmd, ...extra } : { cmd, tabKey: key, ...extra });
    if (!result?.ok) {
      if (result?.code === "STALE_LIST") clearPreview();
      if (result?.code === "STALE_TAB") await refreshActiveTabPreview();
      return;
    }
    if (cmd === "ui.tabs_collect") {
      showPreview({ tabs: true, windowId: extra.windowId, room_session: result.room_session, hasCollections: result.hasCollections,
        items: result.items.map((item, i) => ({ ...item, index: i + 1 })) });
    }
    if (cmd === "ui.series_resolve" && activeTab?.key === key) showPreview(result);
    if (cmd === "ui.series_add" || cmd === "ui.tabs_add") clearPreview();
  } catch {
    showToast({ level: "error", text: "连接中断，请核对片单后重试" });
  } finally {
    pendingAction = "";
    renderSendControls();
  }
}

function renderState(state) {
  if (!state) return;
  currentState = state;
  renderSendControls();

  // 连接状态（区分 connected / standby / missing / idle）
  elStatusDot.className = `dot ${state.hostStatus || "idle"}`;
  elStatusMsg.textContent = state.hostStatus === "standby" ? "本机桥已连接 · 一起看未启动"
    : state.hostMessage || "正在检查本机桥…";
  const sync = state.snapshot?.plugins?.find(p => p.plugin_id === "sync");
  diagnosis.textContent = {
    missing: "在一起看「插件市场 → 组件 → 浏览器一键送片」点「连上」或「修复」，再点「重连」。个人片单可先暂存到浏览器。",
    standby: "可以先整理我的片单。要发到房间，请打开一起看并加入房间。",
    error: "请检查本机桥登记的安装目录，然后点「重连」。",
    idle: "请检查「浏览器一键送片」的连接状态，然后点「重连」。",
    connected: sync?.enabled === false ? "要使用房间片单，请先在下方开启「同步房间」。" : "",
  }[state.hostStatus] || "";
  diagnosis.hidden = !diagnosis.textContent;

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
  document.getElementById("now-card").hidden = !mpvRunning;

  // 正在播放卡片（standby 态不启 mpv，播控禁用）
  elDriverBadge.textContent = (state.room?.personal ? "自己看 · " : "") + (snap.driver || "mpv");
  elPlayTitle.textContent = mpvRunning
    ? (pb.title || "播放器空闲中")
    : "播放器未启动，可先整理片单";

  const live = mpvRunning && pb.live === true;
  const hasDur = mpvRunning && !live && typeof pb.dur === "number" && pb.dur > 0;
  const hasPos = mpvRunning && typeof pb.pos === "number" && pb.pos >= 0;
  const followOnly = state.room?.canControl === false && !state.room.personal;
  btnTogglePause.disabled = followOnly || !mpvRunning || (!pb.title && !hasPos);
  btnTogglePause.textContent = pb.paused ? "播放" : "暂停";

  elSeekBar.hidden = live;
  elSeekBar.disabled = followOnly || !hasDur;
  if (hasDur && !seekingDrag) {
    elSeekBar.max = String(Math.floor(pb.dur));
    elSeekBar.value = String(Math.min(Math.floor(pb.dur), Math.floor(pb.pos || 0)));
  } else if (!hasDur && !seekingDrag) {
    elSeekBar.max = "100";
    elSeekBar.value = "0";
  }
  elPlayTime.textContent = live ? "直播中" : mpvRunning ? `${fmtTime(pb.pos)} / ${fmtTime(pb.dur)}` : "--:-- / --:--";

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
    elOfflineBanner.textContent = "以下条目暂存在浏览器里，连上本机桥后自动同步。";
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
    if (!isRejected && mpvRunning && snap.player?.capabilities?.online_video === false && it.kind === "url") {
      main.title = "播放网页视频请切回 mpv";
      main.style.cursor = "default";
    } else if (!isRejected) {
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
    delBtn.textContent = "移除";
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
  btnReconnect.disabled = true;
  btnReconnect.textContent = "连接中…";
  try {
    const res = await sendBg({ cmd: "ui.reconnect" });
    if (res?.state) renderState(res.state);
  } catch {
    showToast({ level: "error", text: "扩展连接已断开，请重新打开侧边栏" });
  } finally {
    btnReconnect.disabled = false;
    btnReconnect.textContent = "重连";
  }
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

btnCurrent.addEventListener("click", () => {
  if (preview?.tabs) clearPreview();
  renderSendControls();
});
btnCollect.addEventListener("click", () => !preview?.tabs && sendFromTab("ui.tabs_collect"));
btnRefresh.addEventListener("click", () => sendFromTab("ui.tabs_collect"));
btnTabOpen.addEventListener("click", () => sendFromTab("ui.open_current_tab"));

btnTabQueue.addEventListener("click", () => sendFromTab("ui.queue_current_tab"));
btnTabRoom.addEventListener("click", () => sendFromTab("ui.room_current_tab", {
  room_session: currentState?.room?.session,
}));
btnSeries.addEventListener("click", () => {
  if (!preview) return sendFromTab("ui.series_resolve");
  clearPreview();
  renderSendControls();
});
seriesAll.addEventListener("change", () => {
  const items = preview.tabs ? preview.items.slice(0, QUEUE_PAGE_LIMIT) : preview.items;
  preview.indices = new Set(seriesAll.checked ? items.map((row) => row.index) : []);
  for (const [i, box] of seriesList.querySelectorAll("input").entries()) {
    box.checked = preview.indices.has(preview.items[i].index);
  }
  renderSendControls();
});
function sendSelection(target) {
  if (!preview) return;
  if (preview.tabs) return sendFromTab("ui.tabs_add", {
    windowId: preview.windowId, target,
    keys: preview.items.filter(item => preview.indices.has(item.index)).map(item => item.key),
    room_session: target === "room" ? preview.room_session : undefined,
  });
  return sendFromTab("ui.series_add", {
    token: preview.token, indices: [...preview.indices], target,
    room_session: target === "room" ? preview.room_session : undefined,
  });
}
seriesQueue.addEventListener("click", () => sendSelection("personal"));
seriesRoom.addEventListener("click", () => sendSelection("room"));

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

function previewManual() {
  const hint = document.getElementById("manual-hint");
  const item = mediaInput(inputManualUrl.value);
  hint.hidden = !inputManualUrl.value.trim();
  hint.textContent = !item.ok ? item.message : item.label
    ? item.label + (item.startPos ? " · 从 " + fmtTime(item.startPos) : "")
    : "通用网址将完整保存到个人片单，请先核对是否含私密参数";
  return item;
}

inputManualUrl.addEventListener("input", previewManual);
inputManualUrl.addEventListener("paste", (e) => {
  // A single-line input otherwise joins the title, URL and trailing prose.
  const text = e.clipboardData?.getData("text/plain");
  if (!text || !/[\r\n]/.test(text)) return;
  e.preventDefault();
  inputManualUrl.setRangeText(text.replace(/[\r\n]/g, " "), inputManualUrl.selectionStart, inputManualUrl.selectionEnd, "end");
  previewManual();
});

async function sendManual(cmd) {
  const original = inputManualUrl.value;
  const item = previewManual();
  if (!item.ok) return;
  const res = await sendBg({ cmd, url: item.url, start_pos: item.startPos });
  if (res?.ok && original === inputManualUrl.value) {
    inputManualUrl.value = "";
    previewManual();
  }
}

manualForm.addEventListener("submit", (e) => {
  e.preventDefault();
  return sendManual("ui.queue_add_url");
});
btnManualPlay.addEventListener("click", () => sendManual("ui.open_url"));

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
  if ("url" in changeInfo || changeInfo.status === "complete") refreshActiveTabPreview();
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
