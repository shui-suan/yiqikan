/* ============================================================================
 * 一起看（Yiqikan）桌面主界面（ui.js）
 * ----------------------------------------------------------------------------
 * 导出：window.YqkUI.mount(root, client) -> { unmount, refresh, getState }
 *
 * 约定（详见 desktop/app/ui/README.md）：
 * 1. 页面不内置任何模拟数据、虚构封面、上次进度或房主标记；
 * 2. 先 client.onEvent(handler) 订阅推送，再 client.request("hello", ...) 取初态；
 * 3. 画面占位元素固定为 #video-slot（稳定节点不重建），首页隐藏时随之隐藏；
 * 4. 普通模式控制条位于画面下方，沉浸布局与设置面板由 controls.js 和宿主窗口协作显示；
 * 5. 输入框聚焦时，空格与方向键绝不触发播放/跳转。
 * ========================================================================== */
(function (global) {
  "use strict";

  const QUEUE_PAGE_LIMIT = 50;

  function esc(text) {
    return String(text == null ? "" : text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtTime(sec) {
    if (typeof sec !== "number" || !Number.isFinite(sec) || sec < 0) return "--:--";
    const s = Math.floor(sec);
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    const pad = function (n) { return n < 10 ? "0" + n : String(n); };
    return h > 0 ? h + ":" + pad(m) + ":" + pad(r) : pad(m) + ":" + pad(r);
  }

  function sourceLabel(item) {
    if (!item) return "";
    if (item.kind === "file") return "本地影片";
    const hint = String(item.source_hint || "").toLowerCase();
    if (hint === "bilibili") return "哔哩哔哩";
    if (hint === "youtube") return "YouTube";
    if (item.uri) {
      try {
        const host = new URL(item.uri).hostname.toLowerCase();
        if (host.endsWith("bilibili.com") || host === "b23.tv") return "哔哩哔哩";
        if (host.endsWith("youtube.com") || host === "youtu.be") return "YouTube";
        return host;
      } catch (e) {
        return "网络视频";
      }
    }
    return "网络视频";
  }

  function itemLabel(item) {
    if (!item) return "未命名影片";
    if (item.title) return item.title;
    if (item.name) return item.name.startsWith("#") ? "已隐藏的本地影片" : item.name;
    return item.uri || "未命名影片";
  }

  function extractHost(url) {
    try {
      return new URL(String(url || "").trim()).hostname.toLowerCase();
    } catch (e) {
      return "";
    }
  }

  function icon(name, size) {
    return global.YqkIcons ? global.YqkIcons.icon(name, size) : "";
  }

  function logo(size) {
    return global.YqkIcons ? global.YqkIcons.logo(size) : "";
  }

  function avatar(name, size) {
    return global.YqkIcons ? global.YqkIcons.avatar(name, size) : "";
  }

  function normalizeQueuePage(raw) {
    if (raw && typeof raw === "object" && Array.isArray(raw.items)) {
      const items = raw.items;
      const total = typeof raw.total === "number" ? raw.total : items.length;
      const offset = typeof raw.offset === "number" ? raw.offset : 0;
      const limit = typeof raw.limit === "number" ? raw.limit : QUEUE_PAGE_LIMIT;
      return {
        rev: typeof raw.rev === "number" ? raw.rev : 0,
        total: total,
        offset: offset,
        limit: limit,
        has_more: typeof raw.has_more === "boolean" ? raw.has_more : offset + items.length < total,
        items: items.slice(),
      };
    }
    if (Array.isArray(raw)) {
      return { rev: 0, total: raw.length, offset: 0, limit: QUEUE_PAGE_LIMIT, has_more: false, items: raw.slice() };
    }
    return { rev: 0, total: 0, offset: 0, limit: QUEUE_PAGE_LIMIT, has_more: false, items: [] };
  }

  function createEmptyState() {
    return {
      connected: true,
      connectionError: "",
      view: "home", // "home" | "player"
      folded: false,
      fullscreen: false,
      sideTab: "list", // "room" | "list" | "plugins"
      listScope: "personal", // "personal" | "room"
      drawer: null, // { type, ... }
      toast: null, // { level, text }
      loadingLabel: "",
      lastLoadError: "",
      draggingSeek: false,
      dragPos: 0,

      playback: {
        loaded: false,
        title: "",
        kind: "",
        source_hint: "",
        paused: true,
        pos: null,
        dur: null,
        rate: 1.0,
        buffering: false,
        sub_visible: true,
        item_id: null,
      },
      queue: normalizeQueuePage(null),
      currentId: null,
      plugins: [],
      room: {
        active: false,
        connecting: false,
        following: false, // true = 房间同看；false = 留在房间里自己看
        name: "",
        me: "",
        invite: "",
        transport: "",
        hosting: false,
        ready: false,
        osdChat: true,
        latencyMs: null,
        syncText: "",
        missingFile: "",
        currentItemId: null,
        catchup: null,
        members: [],
        playlist: [],
        chat: [],
      },
    };
  }

  function mount(root, client) {
    if (!root) throw new Error("YqkUI.mount 需要有效的 root 元素");
    if (!client || typeof client.request !== "function" || typeof client.onEvent !== "function") {
      throw new Error("YqkUI.mount 需要提供包含 request 和 onEvent 的 client");
    }

    const st = createEmptyState();
    let destroyed = false;
    let toastTimer = null;
    let drawerKey = "";
    let chatMounted = false;
    let unsubEvents = null;

    // -------------------------------------------------------- 一次性稳定骨架
    root.innerHTML =
      '<div class="yqk-shell" id="yqk-shell">' +
        '<header class="yqk-header" id="yqk-header"></header>' +
        '<div class="yqk-toast-bar" id="yqk-toast" role="status" hidden></div>' +
        '<section class="yqk-landing" id="yqk-landing"></section>' +
        '<main class="yqk-main" id="yqk-main" hidden>' +
          '<section class="yqk-stage" id="yqk-stage">' +
            '<div class="yqk-stage-banner" id="yqk-stage-banner" hidden></div>' +
            '<div id="video-slot" aria-label="视频播放区域"></div>' +
            '<div class="yqk-deck" id="yqk-deck"></div>' +
          '</section>' +
          '<aside class="yqk-side" id="yqk-side">' +
            '<nav class="yqk-nav" id="yqk-nav"></nav>' +
            '<section class="yqk-drawer" id="yqk-drawer" hidden></section>' +
            '<div class="yqk-side-body" id="yqk-side-body"></div>' +
          '</aside>' +
        '</main>' +
      '</div>';

    const elShell = root.querySelector("#yqk-shell");
    const elHeader = root.querySelector("#yqk-header");
    const elToast = root.querySelector("#yqk-toast");
    const elLanding = root.querySelector("#yqk-landing");
    const elMain = root.querySelector("#yqk-main");
    const elStageBanner = root.querySelector("#yqk-stage-banner");
    const elVideoSlot = root.querySelector("#video-slot");
    const elDeck = root.querySelector("#yqk-deck");
    const elNav = root.querySelector("#yqk-nav");
    const elDrawer = root.querySelector("#yqk-drawer");
    const elSideBody = root.querySelector("#yqk-side-body");

    // -------------------------------------------------------- 播控栏稳定 DOM（绝不重建 #yqk-seek）
    elDeck.innerHTML =
      '<div class="yqk-titleline">' +
        '<div class="yqk-movie-meta">' +
          '<button type="button" class="yqk-btn plain sm yqk-open" data-act="drawer-open" title="打开影片">' +
            icon("folder", 16) + '<span>打开影片</span></button>' +
          '<span class="yqk-movie-title" id="yqk-deck-title">未播放影片</span>' +
          '<span class="yqk-tag warn" id="yqk-deck-buf" hidden>缓冲中</span>' +
        '</div>' +
        '<div id="yqk-deck-right" style="display:flex;align-items:center;gap:10px;flex:none;"></div>' +
      '</div>' +
      '<div class="yqk-seek-wrap">' +
        '<input type="range" id="yqk-seek" class="yqk-range" min="0" max="100" step="1" value="0" style="--v:0%" disabled aria-label="播放进度">' +
        '<span id="yqk-seek-room" hidden></span>' +
      '</div>' +
      '<div class="yqk-transport">' +
        '<div class="yqk-play-group">' +
          '<button type="button" class="yqk-btn icon" id="yqk-btn-toggle" data-act="ctrl-toggle" title="播放 / 暂停（空格）" disabled>' + icon("play", 22) + '</button>' +
          '<button type="button" class="yqk-btn icon" id="yqk-btn-back10" data-act="ctrl-back10" title="后退 10 秒" disabled>' + icon("b10", 21) + '</button>' +
          '<button type="button" class="yqk-btn icon" id="yqk-btn-fwd10" data-act="ctrl-fwd10" title="前进 10 秒" disabled>' + icon("f10", 21) + '</button>' +
          '<span class="yqk-stamp yqk-num"><strong id="yqk-time-cur">--:--</strong> / <span id="yqk-time-dur">--:--</span>' +
            '<span id="yqk-time-room" hidden></span></span>' +
        '</div>' +
        '<div class="yqk-play-group">' +
          '<button type="button" class="yqk-btn quiet sm yqk-num" id="yqk-btn-rate" data-act="ctrl-rate" title="切换播放速度" disabled>1×</button>' +
          '<button type="button" class="yqk-btn icon" id="yqk-btn-sub" data-act="ctrl-sub" title="显示 / 隐藏弹幕" hidden><span class="yqk-han">弹</span></button>' +
          '<button type="button" class="yqk-btn icon" id="yqk-btn-fs" data-act="ctrl-fullscreen" title="全屏（F）">' + icon("full", 19) + '</button>' +
        '</div>' +
      '</div>';

    const elDeckTitle = elDeck.querySelector("#yqk-deck-title");
    const elDeckBuf = elDeck.querySelector("#yqk-deck-buf");
    const elDeckRight = elDeck.querySelector("#yqk-deck-right");
    const elSeek = elDeck.querySelector("#yqk-seek");
    const elBtnToggle = elDeck.querySelector("#yqk-btn-toggle");
    const elBtnBack10 = elDeck.querySelector("#yqk-btn-back10");
    const elBtnFwd10 = elDeck.querySelector("#yqk-btn-fwd10");
    const elTimeCur = elDeck.querySelector("#yqk-time-cur");
    const elTimeDur = elDeck.querySelector("#yqk-time-dur");
    const elSeekRoom = elDeck.querySelector("#yqk-seek-room");
    const elTimeRoom = elDeck.querySelector("#yqk-time-room");
    const elBtnRate = elDeck.querySelector("#yqk-btn-rate");
    const elBtnSub = elDeck.querySelector("#yqk-btn-sub");
    const elBtnFs = elDeck.querySelector("#yqk-btn-fs");
    let lastDeckRightKey = "";
    let lastTogglePaused = null;
    let lastFsState = null;
    const tools = window.YqkControls.mount(elShell, st, client, { icon, showToast, togglePlugin, handleAction });

    function beginSeekDrag() {
      if (elSeek.disabled || st.locked) return;
      st.draggingSeek = true;
      st.dragPos = Number(elSeek.value) || 0;
    }
    function endSeekDrag() {
      st.draggingSeek = false;
    }
    elSeek.addEventListener("pointerdown", beginSeekDrag);
    elSeek.addEventListener("mousedown", beginSeekDrag);
    elSeek.addEventListener("input", function () {
      if (st.locked) { renderDeck(); return; }
      st.draggingSeek = true;
      st.dragPos = Number(elSeek.value) || 0;
      const dur = Number(st.playback.dur) || 0;
      const p = dur > 0 ? Math.max(0, Math.min(100, (st.dragPos / dur) * 100)) : 0;
      elSeek.style.setProperty("--v", p.toFixed(2) + "%");
      elTimeCur.textContent = fmtTime(st.dragPos);
    });
    elSeek.addEventListener("change", async function () {
      if (st.locked) { renderDeck(); return; }
      const target = Number(elSeek.value) || 0;
      st.draggingSeek = false;
      try {
        await client.request("control.seek", { pos: target, mode: "absolute" });
      } catch (err) {
        showToast("error", (err && err.message) || "跳转失败");
      }
    });
    window.addEventListener("pointerup", endSeekDrag);
    window.addEventListener("mouseup", endSeekDrag);
    window.addEventListener("pointercancel", endSeekDrag);

    // -------------------------------------------------------- 工具与反馈
    function showToast(level, text) {
      if (!text) return;
      st.toast = { level: level || "info", text: String(text) };
      renderToast();
      clearTimeout(toastTimer);
      toastTimer = setTimeout(function () {
        st.toast = null;
        renderToast();
      }, 4200);
    }

    function pluginById(id) {
      return st.plugins.find(function (p) { return p.plugin_id === id; }) || null;
    }

    function isPluginEnabled(id) {
      const p = pluginById(id);
      return p ? Boolean(p.enabled) : false;
    }

    function isPrivateInRoom() {
      return Boolean(st.room.active && !st.room.following);
    }

    function openDrawer(drawer) {
      st.drawer = drawer;
      if (st.view === "home") {
        // 首页时进入工作区侧栏或保持首页内嵌抽屉，确保表单永远可操作且不盖住 #video-slot
        renderLanding();
      } else {
        st.folded = false;
        elShell.classList.remove("folded");
      }
      renderDrawer(true);
      tools.update();
    }

    function closeDrawer() {
      st.drawer = null;
      drawerKey = "";
      renderDrawer(true);
      tools.updateSideButton();
      if (st.view === "home") renderLanding();
    }

    // -------------------------------------------------------- 状态同步与应用
    function applySyncState(data) {
      if (!data || typeof data !== "object") return;
      const r = st.room;
      if (typeof data.active === "boolean") r.active = data.active;
      if (typeof data.connected === "boolean") r.active = data.connected;
      if (typeof data.connecting === "boolean") r.connecting = data.connecting;
      if (typeof data.following === "boolean") {
        r.following = data.following;
      } else if (typeof data.private === "boolean") {
        r.following = Boolean(r.active) && !data.private;
      }
      if (r.catchup?.active && r.following) st.sideTab = "room";
      if ("catchup" in data) r.catchup = data.catchup;
      if ("replay" in data) r.replay = !!data.replay;
      if ("boost" in data) r.boost = !!data.boost;
      if ("playback" in data) r.clock = data.playback;
      if (!r.active || r.following) r.catchup = null;
      if (typeof data.room === "string") r.name = data.room;
      if (typeof data.name === "string") r.name = data.name;
      if (typeof data.me === "string") r.me = data.me;
      if (typeof data.invite === "string") r.invite = data.invite;
      if ("transport" in data) r.transport = data.transport || "";
      if ("hosting" in data) r.hosting = !!data.hosting;
      if ("mapping" in data) r.mapping = data.mapping;
      if (typeof data.ready === "boolean") r.ready = data.ready;
      if (typeof data.osd_chat === "boolean") r.osdChat = data.osd_chat;
      if (data.latency_ms !== undefined) r.latencyMs = data.latency_ms;
      if (typeof data.sync_text === "string") r.syncText = data.sync_text;
      if (data.missing_file !== undefined) r.missingFile = data.missing_file || "";
      if ("untrusted" in data) r.untrusted = data.untrusted;
      if ("failed" in data) r.failed = data.failed;
      if (data.current_id !== undefined) r.currentItemId = data.current_id;
      if (Array.isArray(data.members)) r.members = data.members.slice();
      if (Array.isArray(data.playlist)) r.playlist = data.playlist.slice();
      if (Array.isArray(data.items)) r.playlist = data.items.slice();
      if (Array.isArray(data.chat)) r.chat = data.chat.slice();
      if (!r.active) {
        r.following = false;
        r.missingFile = "";
        r.untrusted = r.failed = null;
        r.replay = r.boost = false;
        r.clock = null;
        if (!r.connecting) { r.invite = ""; r.mapping = null; }
        r.members = [];
        r.playlist = [];
        r.currentItemId = null;
      }
    }

    function applyPlayback(pb) {
      if (!pb || typeof pb !== "object") return;
      const prev = st.playback;
      const hasContent = Boolean(
        pb.loaded === true ||
        (pb.title && String(pb.title).trim()) ||
        (typeof pb.dur === "number" && pb.dur > 0) ||
        pb.item_id
      );
      st.playback = {
        volume: pb.volume ?? prev.volume ?? 100,
        muted: pb.muted ?? prev.muted ?? false,
        brightness: pb.brightness ?? prev.brightness ?? 0,
        height: pb.height ?? null, vid: pb.vid ?? null,
        loaded: pb.loaded !== undefined ? Boolean(pb.loaded) : hasContent,
        title: pb.title !== undefined ? String(pb.title || "") : prev.title,
        kind: pb.kind !== undefined ? pb.kind : prev.kind,
        source_hint: pb.source_hint !== undefined ? pb.source_hint : prev.source_hint,
        paused: pb.paused !== undefined ? Boolean(pb.paused) : prev.paused,
        pos: pb.pos !== undefined ? pb.pos : prev.pos,
        dur: pb.dur !== undefined ? pb.dur : prev.dur,
        rate: typeof pb.rate === "number" && pb.rate > 0 ? pb.rate : prev.rate,
        buffering: pb.buffering !== undefined ? Boolean(pb.buffering) : prev.buffering,
        sub_visible: pb.sub_visible !== undefined ? Boolean(pb.sub_visible) : prev.sub_visible,
        item_id: pb.item_id !== undefined ? pb.item_id : prev.item_id,
      };
      if (st.playback.loaded) {
        st.lastLoadError = "";
      }
    }

    function applySnapshot(snap) {
      if (!snap || typeof snap !== "object") return;
      if (snap.playback) applyPlayback(snap.playback);
      if (snap.queue !== undefined) st.queue = normalizeQueuePage(snap.queue);
      if (snap.current_id !== undefined) st.currentId = snap.current_id;
      if (Array.isArray(snap.plugins)) {
        st.plugins = snap.plugins.slice();
        const syncPlg = pluginById("sync");
        if (syncPlg && syncPlg.ui) applySyncState(syncPlg.ui);
        if (syncPlg && !syncPlg.enabled) applySyncState({ active: false });
      }
      if (snap.room && typeof snap.room === "object") {
        applySyncState(snap.room);
      }
    }

    async function loadInitialState() {
      try {
        const res = await client.request("hello", {
          client: "yiqikan-desktop-ui/0.1.0",
          capabilities: ["desktop"],
        });
        st.connected = true;
        st.connectionError = "";
        if (res && res.snapshot) {
          applySnapshot(res.snapshot);
        } else if (res) {
          applySnapshot(res);
        }
        // 如果宿主启动时已经在播放或已进房，直接切到播放视图；否则停在首页
        if (st.room.active || st.playback.loaded) {
          st.view = "player";
          if (st.room.active) st.sideTab = "room";
        }
        renderAll();
      } catch (err) {
        st.connected = false;
        st.connectionError = (err && err.message) || "无法连接到本机桥服务";
        showToast("error", st.connectionError);
        renderAll();
      }
    }

    // -------------------------------------------------------- 事件订阅处理
    function handleEvent(evt) {
      if (destroyed || !evt || typeof evt !== "object") return;
      const type = evt.type;
      const payload = evt.payload || {};
      if (type.startsWith("window.")) tools.event(type, payload);

      if (type === "state.snapshot") {
        st.connected = true;
        st.connectionError = "";
        applySnapshot(payload);
        renderAll();
      } else if (type === "playback.updated") {
        const wasLoaded = st.playback.loaded;
        applyPlayback(payload);
        renderDeck();
        renderVideoSlot();
        renderHeader();
        if (st.view === "home") {
          // 首页增量更新进度文本，绝不重绘首页表单（防止清空用户正在输入的昵称/焦点）
          if (wasLoaded === st.playback.loaded || st.drawer) {
            updateLandingPlaybackText();
          } else {
            renderLanding();
          }
        }
      } else if (type === "queue.updated") {
        st.queue = normalizeQueuePage(payload);
        if (payload.current_id !== undefined) st.currentId = payload.current_id;
        renderSideBody();
        if (st.view === "home") renderLanding();
      } else if (type === "ui.toast") {
        showToast(payload.level || "info", payload.text || "");
      } else if (type === "connection.state") {
        const wasDisconnected = !st.connected;
        st.connected = Boolean(payload.connected);
        st.connectionError = st.connected ? "" : (payload.reason || "与本机桥的连接已断开");
        renderStageBanner();
        renderHeader();
        if (st.connected && wasDisconnected) {
          showToast("ok", "已重新连接，正在同步状态…");
          loadInitialState();
        } else if (!st.connected) {
          showToast("error", st.connectionError);
        }
      } else if (type === "window.fullscreen_changed") {
        st.fullscreen = Boolean(payload.enabled);
        renderDeck();
      } else if (type === "plugin.event" && payload.plugin_id === "sync") {
        const name = payload.name;
        const data = payload.data || {};
        if (name === "room.state") {
          applySyncState(data);
          renderAll();
        } else if (name === "room.members") {
          if (Array.isArray(data.members)) st.room.members = data.members.slice();
          renderHeader();
          renderSideBody();
        } else if (name === "room.playlist") {
          if (Array.isArray(data.items)) st.room.playlist = data.items.slice();
          if (data.current_id !== undefined) st.room.currentItemId = data.current_id;
          renderSideBody();
        } else if (name === "room.chat") {
          st.room.chat.push(data);
          if (st.room.chat.length > 300) st.room.chat.shift();
          renderChatMessagesOnly();
        } else if (name === "room.missing_file") {
          st.room.missingFile = data.name || "当前房间视频";
          renderStageBanner();
        } else if (name === "room.disconnected") {
          st.room.syncText = "房间连接中断，正在重连…";
          renderDeck();
          renderStageBanner();
          showToast("warn", data.message || "与房间断开连接，正在重连");
        }
      }
    }

    // -------------------------------------------------------- 业务请求封装
    async function requestOpen(input, opts) {
      const o = opts || {};
      const cleanInput = String(input || "").trim();
      if (!cleanInput) {
        showToast("warn", "请输入视频网址或选择本地文件");
        return false;
      }
      st.view = "player";
      st.loadingLabel = o.title || cleanInput;
      st.lastLoadError = "";
      renderAll();

      const payload = {
        input: cleanInput,
        title: o.title || "",
        start_pos: typeof o.start_pos === "number" && o.start_pos > 0 ? o.start_pos : 0,
        driver: "mpv",
        add_to_queue: o.add_to_queue !== false,
        trust_once: Boolean(o.trust_once),
      };
      if (payload.trust_once && o.trust_host) {
        payload.trust_host = String(o.trust_host).trim().toLowerCase();
      }

      try {
        const data = await client.request("open", payload);
        st.loadingLabel = "";
        if (data && data.status === "loaded") {
          if (data.item_id) st.currentId = data.item_id;
          st.playback.loaded = true;
          if (st.room.active) {
            // 按验收标准：留在房间里另开私人视频时进入「只有你在看」态，不自动分享
            st.room.following = false;
            showToast("info", "已打开私人影片（只有你在看，朋友不受影响）");
          } else {
            showToast("ok", "影片已加载");
          }
          if (st.drawer && (st.drawer.type === "trust" || st.drawer.type === "url" || st.drawer.type === "open")) {
            closeDrawer();
          }
          renderAll();
          return true;
        }
        st.lastLoadError = "播放器未确认加载完成";
        showToast("error", st.lastLoadError);
        renderAll();
        return false;
      } catch (err) {
        st.loadingLabel = "";
        if (err && err.code === "UNTRUSTED_DOMAIN") {
          const host = err.host || extractHost(cleanInput) || "未知网站";
          openDrawer({
            type: "trust",
            kind: "open",
            host: host,
            input: cleanInput,
            title: o.title || "",
            start_pos: payload.start_pos,
            message: err.message || ("网站 " + host + " 不在信任列表里，需要确认后再播放"),
          });
          showToast("warn", "陌生网站 " + host + " 需要确认后才能播放");
          renderAll();
          return false;
        }
        st.lastLoadError = (err && err.message) || "加载失败";
        showToast("error", st.lastLoadError);
        renderAll();
        return false;
      }
    }

    async function requestQueueSelect(id, opts) {
      const o = opts || {};
      const item = st.queue.items.find(function (x) { return x.id === id; });
      st.view = "player";
      st.loadingLabel = item ? itemLabel(item) : "影片";
      st.lastLoadError = "";
      renderAll();

      const payload = { id: id, trust_once: Boolean(o.trust_once) };
      if (payload.trust_once && o.trust_host) {
        payload.trust_host = String(o.trust_host).trim().toLowerCase();
      }
      try {
        const data = await client.request("queue.select", payload);
        st.loadingLabel = "";
        if (data && data.status === "loaded") {
          st.currentId = id;
          st.playback.loaded = true;
          if (st.room.active) {
            st.room.following = false;
            showToast("info", "已切换到私人片单（只有你在看，房间影片不变）");
          }
          if (st.drawer && st.drawer.type === "trust") closeDrawer();
          renderAll();
          return true;
        }
        st.lastLoadError = "播放器未确认加载完成";
        showToast("error", st.lastLoadError);
        renderAll();
        return false;
      } catch (err) {
        st.loadingLabel = "";
        if (err && err.code === "UNTRUSTED_DOMAIN") {
          const host = err.host || (item && extractHost(item.uri)) || "未知网站";
          openDrawer({
            type: "trust",
            kind: "select",
            id: id,
            host: host,
            title: item ? itemLabel(item) : "",
            message: err.message || ("网站 " + host + " 不在信任列表里，需要确认后再播放"),
          });
          showToast("warn", "陌生网站 " + host + " 需要确认后再播放");
          renderAll();
          return false;
        }
        st.lastLoadError = (err && err.message) || "切换播放失败";
        showToast("error", st.lastLoadError);
        renderAll();
        return false;
      }
    }

    async function requestQueueAdd(input, title) {
      const clean = String(input || "").trim();
      if (!clean) {
        showToast("warn", "请输入视频网址或选择本地文件");
        return false;
      }
      try {
        await client.request("queue.add", {
          items: [{ input: clean, title: title || "", start_pos: 0, driver: "mpv" }],
          select: false,
        });
        showToast("ok", "已静默加入我的片单（当前播放不受影响）");
        closeDrawer();
        return true;
      } catch (err) {
        showToast("error", (err && err.message) || "加入片单失败");
        return false;
      }
    }

    async function pickLocalFile(playNow) {
      const mode = playNow ? "play" : "queue";
      try {
        const res = await client.request("window.open_files", { mode: mode });
        if (!res || res.cancelled) return;
        if (mode === "play") {
          if (!res.opened || res.opened.status !== "loaded") {
            showToast("error", "播放器没有确认加载这部影片");
            return;
          }
          if (st.drawer && st.drawer.type === "open") closeDrawer();
          st.view = "player";
          st.playback.loaded = true;
          await loadInitialState();
        } else {
          if (st.drawer && st.drawer.type === "open") closeDrawer();
          const n = typeof res.added === "number" ? res.added : 1;
          showToast("ok", "已加入我的片单，共 " + n + " 项");
        }
      } catch (err) {
        showToast("error", (err && err.message) || "打开文件选择器失败");
      }
    }

    async function syncCall(action, args) {
      return client.request("plugin.call", {
        plugin_id: "sync",
        action: action,
        args: args || {},
      });
    }

    async function copyInviteText(text) {
      if (!text) return;
      try {
        await client.request("window.copy_text", { text: text });
        showToast("ok", "邀请码已复制，私发给朋友即可");
      } catch (e) {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          try {
            await navigator.clipboard.writeText(text);
            showToast("ok", "邀请码已复制，私发给朋友即可");
            return;
          } catch (e2) {}
        }
        showToast("warn", "自动复制失败，请手动选中邀请码复制");
      }
    }

    // -------------------------------------------------------- 局部渲染函数
    function renderToast() {
      if (!st.toast) {
        elToast.hidden = true;
        return;
      }
      elToast.hidden = false;
      elToast.className = "yqk-toast-bar " + (st.toast.level || "info");
      elToast.innerHTML =
        '<div class="yqk-toast-msg">' +
          icon(st.toast.level === "error" || st.toast.level === "warn" ? "alert" : "check", 15) +
          '<span>' + esc(st.toast.text) + '</span>' +
        '</div>' +
        '<button type="button" class="yqk-btn icon sm quiet" data-act="dismiss-toast" aria-label="关闭提示">' +
          icon("close", 14) +
        '</button>';
    }

    let headerContent = "";
    function renderHeader() {
      const inHome = st.view === "home";
      const inRoom = st.room.active;
      const following = st.room.following;
      const syncEnabled = isPluginEnabled("sync") || !st.plugins.length;

      let centerHtml = "";
      if (!inHome) {
        centerHtml =
          '<div class="yqk-mode" role="tablist" aria-label="观看模式">' +
            '<button type="button" data-act="mode-solo" class="' + (!following ? "on" : "") + '">' +
              icon("user", 16) + '<span>自己看</span>' +
            '</button>' +
            '<button type="button" data-act="mode-room" class="' + (following ? "on" : "") + '"' +
              (!syncEnabled ? ' disabled title="请先在插件中开启同步观影"' : "") + '>' +
              icon("users", 17) + '<span>房间同看</span>' +
            '</button>' +
          '</div>';
      }

      let rightRoomHtml = "";
      if (inRoom) {
        const stack = st.room.members.slice(0, 3).map(function (m) { return avatar(m.name, 28); }).join("");
        rightRoomHtml =
          '<div class="yqk-peers">' +
            '<div class="yqk-peer-stack">' + stack + '</div>' +
            '<span>' + st.room.members.length + ' 人在线</span>' +
          '</div>' +
          '<button type="button" class="yqk-btn primary sm" data-act="drawer-invite">' +
            icon("adduser", 16) + '邀请朋友' +
          '</button>';
      } else {
        rightRoomHtml =
          '<button type="button" class="yqk-btn plain sm" data-act="drawer-join"' + (!syncEnabled ? " disabled" : "") + '>' +
            icon("users", 15) + '加入房间' +
          '</button>' +
          '<button type="button" class="yqk-btn primary sm" data-act="drawer-create"' + (!syncEnabled ? " disabled" : "") + '>' +
            icon("plus", 16) + '创建房间' +
          '</button>';
      }

      const content =
        '<div class="yqk-header-group">' +
          '<button type="button" class="yqk-logo" data-act="go-home" title="返回首页">' +
            logo(28) + '<strong>一起看</strong>' +
          '</button>' +
        '</div>' +
        centerHtml +
        '<div class="yqk-header-group">' +
          rightRoomHtml +
          (!inHome
            ? '<span class="yqk-sep"></span>' +
              '<button type="button" class="yqk-btn icon ' + (st.folded ? "" : "lit") + '" data-act="toggle-fold" title="' +
              (st.folded ? "展开侧栏" : "收起侧栏") + '">' +
              icon("panel", 19) +
              '</button>'
            : "") +
        '</div>';
      if (content !== headerContent) {
        headerContent = content;
        elHeader.innerHTML = content;
        tools.updateSideButton();
      }
    }

    function updateLandingPlaybackText() {
      const sub = elLanding.querySelector(".yqk-hero-sub");
      if (sub && st.playback.loaded) {
        sub.textContent = st.playback.dur
          ? "当前进度 " + fmtTime(st.playback.pos) + " / " + fmtTime(st.playback.dur)
          : "已就绪，点击回到放映画面";
      }
      const h1 = elLanding.querySelector(".yqk-hero h1");
      if (h1 && st.playback.loaded && st.playback.title) {
        h1.textContent = st.playback.title;
      }
    }

    function renderLanding() {
      if (st.view !== "home") {
        elLanding.hidden = true;
        return;
      }
      elLanding.hidden = false;
      // 建房、加入期间的状态推送会先于请求结果到达。保留正在编辑的表单，
      // 连接失败时只需修正错误字段，无需重新输入地址和昵称。
      if ((st.drawer?.type === "create" || st.drawer?.type === "join") &&
          elLanding.querySelector("#yqk-form-" + st.drawer.type)) {
        updateLandingPlaybackText();
        return;
      }

      if (st.drawer?.type === "invite" && st.room.mapping &&
          (!st.room.invite || st.drawer.edit) && elLanding.querySelector("#yqk-form-mapping")) return;
      const items = st.queue.items;
      const curItem = items.find(function (x) { return x.id === st.currentId; }) || items[0] || null;
      const hasPlaying = st.playback.loaded;
      const syncEnabled = isPluginEnabled("sync") || !st.plugins.length;

      let heroHtml = "";
      if (hasPlaying) {
        heroHtml =
          '<div class="yqk-hero">' +
            '<div class="yqk-hero-kicker">' + icon("film", 15) + '正在播放</div>' +
            '<h1>' + esc(st.playback.title || "当前影片") + '</h1>' +
            '<div class="yqk-hero-sub yqk-num">' +
              (st.playback.dur ? "当前进度 " + fmtTime(st.playback.pos) + " / " + fmtTime(st.playback.dur) : "已就绪，点击回到放映画面") +
            '</div>' +
            '<div class="yqk-hero-actions">' +
              '<button type="button" class="yqk-btn primary lg" data-act="go-player">' + icon("play", 17) + '回到播放界面</button>' +
              (st.room.active
                ? '<button type="button" class="yqk-btn plain lg" data-act="mode-room">' + icon("users", 17) + '回到房间同看</button>'
                : '<button type="button" class="yqk-btn plain lg" data-act="drawer-create"' + (!syncEnabled ? " disabled" : "") + '>' + icon("users", 17) + '创建房间一起看</button>') +
            '</div>' +
          '</div>';
      } else if (curItem) {
        heroHtml =
          '<div class="yqk-hero">' +
            '<div class="yqk-hero-kicker">' + icon("list", 15) + '待播片单就绪</div>' +
            '<h1>' + esc(itemLabel(curItem)) + '</h1>' +
            '<div class="yqk-hero-sub">' +
              esc(sourceLabel(curItem)) +
              (typeof curItem.dur === "number" && curItem.dur > 0 ? " · 时长 " + fmtTime(curItem.dur) : "") +
              (typeof curItem.start_pos === "number" && curItem.start_pos > 0 ? " · 起始位置 " + fmtTime(curItem.start_pos) : "") +
            '</div>' +
            '<div class="yqk-hero-actions">' +
              '<button type="button" class="yqk-btn primary lg" data-act="pick-personal" data-id="' + esc(curItem.id) + '">' +
                icon("play", 17) + '开始播放' +
              '</button>' +
              '<button type="button" class="yqk-btn plain lg" data-act="pick-file-play">' + icon("folder", 17) + '打开本地影片</button>' +
              '<button type="button" class="yqk-btn plain lg" data-act="drawer-url">' + icon("link", 17) + '粘贴视频链接</button>' +
            '</div>' +
          '</div>';
      } else {
        heroHtml =
          '<div class="yqk-hero">' +
            '<div class="yqk-hero-kicker">' + icon("film", 15) + '极简媒体桥 · 本地与在线随选</div>' +
            '<h1>选一部影片开始播放</h1>' +
            '<div class="yqk-hero-sub">支持本地电影与在线视频链接，无需建房即可独立使用；随时创建或加入房间与朋友同步观影。</div>' +
            '<div class="yqk-hero-actions">' +
              '<button type="button" class="yqk-btn primary lg" data-act="pick-file-play">' + icon("folder", 17) + '打开本地影片</button>' +
              '<button type="button" class="yqk-btn plain lg" data-act="drawer-url">' + icon("link", 17) + '粘贴视频链接</button>' +
              '<button type="button" class="yqk-btn outline lg" data-act="drawer-join"' + (!syncEnabled ? " disabled" : "") + '>' + icon("users", 17) + '加入朋友房间</button>' +
            '</div>' +
          '</div>';
      }

      let queueSection = "";
      if (items.length) {
        const cards = items.map(function (it) {
          const isCur = st.currentId && it.id === st.currentId;
          return (
            '<button type="button" class="yqk-media-card ' + (isCur ? "active" : "") + '" data-act="pick-personal" data-id="' + esc(it.id) + '">' +
              '<div class="yqk-media-badge-row">' +
                '<span class="yqk-tag ' + (isCur ? "accent" : "") + '">' + esc(sourceLabel(it)) + '</span>' +
                (typeof it.dur === "number" && it.dur > 0 ? '<span class="yqk-media-meta yqk-num">' + fmtTime(it.dur) + '</span>' : "") +
              '</div>' +
              '<div class="yqk-media-title">' + esc(itemLabel(it)) + '</div>' +
              '<div class="yqk-media-meta yqk-num">' +
                (typeof it.start_pos === "number" && it.start_pos > 0 ? "从 " + fmtTime(it.start_pos) + " 开始" : "点击立即在 mpv 播放") +
              '</div>' +
            '</button>'
          );
        }).join("");
        queueSection =
          '<div class="yqk-card-grid">' + cards + '</div>' +
          (st.queue.has_more
            ? '<div style="margin-top:12px;"><button type="button" class="yqk-btn plain sm" data-act="queue-more">加载更多（已显示 ' + items.length + ' / ' + st.queue.total + '）</button></div>'
            : "");
      } else {
        queueSection =
          '<div class="yqk-empty-box">' +
            icon("list", 28) +
            '<strong>我的片单还是空的</strong>' +
            '<span>可以在浏览器右键封面「静默加入稍后看」，或直接在这里添加本地文件与链接。</span>' +
            '<div style="display:flex;gap:8px;margin-top:4px;">' +
              '<button type="button" class="yqk-btn plain sm" data-act="pick-file-queue">' + icon("folder", 14) + '添加本地文件</button>' +
              '<button type="button" class="yqk-btn plain sm" data-act="drawer-url-queue">' + icon("link", 14) + '添加视频链接</button>' +
            '</div>' +
          '</div>';
      }

      const rightPanelHtml = st.drawer
        ? '<div class="yqk-home-panel" id="yqk-home-drawer">' + buildDrawerHtml(st.drawer) + '</div>'
        : '<div class="yqk-home-panel">' +
            '<div class="yqk-section-head"><h2>和朋友一起看</h2></div>' +
            (st.room.active
              ? '<div class="yqk-info-card"><strong>' + esc(st.room.name || "放映室") + '</strong><small>' + st.room.members.length + ' 人在线 · 个人片单与房间片单独立</small></div>' +
                '<div class="yqk-drawer-foot" style="justify-content:flex-start;">' +
                  '<button type="button" class="yqk-btn primary sm" data-act="mode-room">进入放映室</button>' +
                  '<button type="button" class="yqk-btn plain sm" data-act="drawer-invite">查看邀请</button>' +
                '</div>'
              : '<p class="yqk-drawer-note" style="margin-top:0;">创建放映室生成邀请发给朋友，或粘贴朋友的邀请直接加入。全程点击完成，无需输入命令行。</p>' +
                '<div class="yqk-drawer-foot" style="justify-content:flex-start;">' +
                  '<button type="button" class="yqk-btn primary sm" data-act="drawer-create"' + (!syncEnabled ? " disabled" : "") + '>创建房间</button>' +
                  '<button type="button" class="yqk-btn plain sm" data-act="drawer-join"' + (!syncEnabled ? " disabled" : "") + '>加入房间</button>' +
                '</div>') +
          '</div>';

      elLanding.innerHTML =
        heroHtml +
        '<div class="yqk-home-grid">' +
          '<section>' +
            '<div class="yqk-section-head">' +
              '<h2>我的片单 <span class="yqk-num" style="color:var(--yqk-text-muted);font-size:14px;">(' + st.queue.total + ')</span></h2>' +
              '<button type="button" class="yqk-btn quiet sm" data-act="go-player-list">在播放界面管理 ' + icon("right", 14) + '</button>' +
            '</div>' +
            queueSection +
          '</section>' +
          rightPanelHtml +
        '</div>';
      if (st.drawer) bindDrawerForms(elLanding);
    }

    function renderStageBanner() {
      if (st.view !== "player") {
        elStageBanner.hidden = true;
        return;
      }
      if (!st.connected) {
        elStageBanner.hidden = false;
        elStageBanner.className = "yqk-stage-banner danger";
        elStageBanner.innerHTML =
          '<div class="yqk-banner-left">' + icon("alert", 16) + '<span>' + esc(st.connectionError || "与本机桥连接已断开") + '</span></div>' +
          '<div class="yqk-banner-actions">' +
            '<button type="button" class="yqk-btn danger sm" data-act="reconnect">' + icon("refresh", 14) + '重新连接</button>' +
          '</div>';
        return;
      }
      if (isPrivateInRoom()) {
        elStageBanner.hidden = false;
        const chase = st.room.catchup;
        if (chase) {
          const act = chase.active ? "cancel-catchup" : "room-catchup";
          if (!elStageBanner.querySelector('[data-act="' + act + '"]')) {
            elStageBanner.className = "yqk-stage-banner private yqk-catchup";
            elStageBanner.innerHTML =
              '<div class="yqk-banner-left">' + icon("lock", 15) + '<span><strong></strong><span></span></span></div>' +
              '<div class="yqk-banner-actions"><button type="button" class="yqk-btn primary sm" data-act="' +
              act + '">' + (chase.active ? "取消追赶" : "智能追赶") + '</button>' +
              '<button type="button" class="yqk-btn plain sm" data-act="room-back">立即同步</button></div>';
          }
          elStageBanner.querySelector("strong").textContent = st.room.boost ? "手动变速" : chase.suspended ? "追赶已暂停" :
            chase.active ? (chase.paused ? "追至暂停处" : "追赶中") : "自己看";
          elStageBanner.querySelector("strong + span").textContent = st.room.boost ? " · 松开后重新计算追赶进度" : " · 落后 " + chase.gap + " 秒" +
            (chase.suspended ? "" : " · " + chase.rate + "× · " +
              (chase.limited ? "片尾前可能追不上" : "约 " + chase.eta + " 秒追上"));
          return;
        }
        if (st.room.replay) {
          // Same film as the room, just not on its clock (e.g. after holding for 2x).
          if (!elStageBanner.querySelector(".yqk-replay")) {
            elStageBanner.className = "yqk-stage-banner private";
            elStageBanner.innerHTML =
              '<div class="yqk-banner-left yqk-replay">' + icon("lock", 15) +
                '<span><strong>自己看</strong> · 和房间是同一部片，进度条上的白线是房间位置</span></div>' +
              '<div class="yqk-banner-actions"><button type="button" class="yqk-btn primary sm" data-act="room-back">' +
                '回到房间进度</button></div>';
          }
          return;
        }
        elStageBanner.className = "yqk-stage-banner private";
        elStageBanner.innerHTML =
          '<div class="yqk-banner-left">' +
            icon("lock", 15) +
            '<span><strong>只有你在看</strong> · 房间继续原片，朋友看不到你当前打开的内容</span>' +
          '</div>' +
          '<div class="yqk-banner-actions">' +
            (st.playback.loaded
              ? '<button type="button" class="yqk-btn primary sm" data-act="drawer-share-current">' + icon("share", 14) + '分享到房间</button>'
              : "") +
            '<button type="button" class="yqk-btn plain sm" data-act="room-back">回到房间 ' + icon("right", 13) + '</button>' +
          '</div>';
        return;
      }
      if (st.room.active && st.room.untrusted) {
        const pending = st.room.untrusted;
        elStageBanner.hidden = false;
        elStageBanner.className = "yqk-stage-banner warn yqk-room-confirm";
        elStageBanner.innerHTML =
          '<div class="yqk-banner-left">' + icon("shield", 16) +
            '<span>房间影片来自 <strong>' + esc(pending.host || "未知网站") + '</strong></span></div>' +
          '<div class="yqk-banner-actions">' +
            '<button type="button" class="yqk-btn plain sm" data-act="mode-solo">暂不播放</button>' +
            '<button type="button" class="yqk-btn primary sm" data-act="room-trust" data-id="' +
              esc(String(pending.id)) + '" data-confirm="' + esc(pending.confirmation || "") + '">仅允许本条</button></div>';
        return;
      }
      if (st.room.active && st.room.failed) {
        elStageBanner.hidden = false;
        elStageBanner.className = "yqk-stage-banner warn";
        elStageBanner.innerHTML =
          '<div class="yqk-banner-left">' + icon("alert", 16) + '<span>房间影片加载失败，请检查链接是否过期或需要登录。</span></div>' +
          '<div class="yqk-banner-actions"><button type="button" class="yqk-btn plain sm" data-act="room-back">重新加载</button></div>';
        return;
      }
      if (st.room.active && st.room.missingFile) {
        elStageBanner.hidden = false;
        elStageBanner.className = "yqk-stage-banner warn";
        elStageBanner.innerHTML =
          '<div class="yqk-banner-left">' +
            icon("alert", 16) +
            '<span>本机找不到房间影片：' + esc(st.room.missingFile) + '（请放入媒体文件夹或手动打开）</span>' +
          '</div>' +
          '<div class="yqk-banner-actions">' +
            '<button type="button" class="yqk-btn plain sm" data-act="room-rescan">' + icon("refresh", 14) + '重新扫描</button>' +
          '</div>';
        return;
      }
      elStageBanner.hidden = true;
    }

    function renderVideoSlot() {
      // 正式运行时 #video-slot 始终为稳定节点，避免重建破坏 ResizeObserver；
      // 仅在加载中、加载失败或未打开影片时给出内部文字状态。
      if (st.loadingLabel) {
        elVideoSlot.innerHTML =
          '<div class="yqk-slot-empty">' +
            icon("film", 34) +
            '<strong>正在加载：' + esc(st.loadingLabel) + '</strong>' +
            '<span>等待 mpv 确认加载完成…</span>' +
          '</div>';
        return;
      }
      if (st.room.active && st.room.following && !st.playback.loaded && (st.room.untrusted || st.room.failed)) {
        elVideoSlot.innerHTML = '<div class="yqk-slot-empty">' + icon("film", 34) + '<strong>' +
          (st.room.untrusted ? "等待你确认房间视频来源" : "房间影片加载失败") + '</strong></div>';
        return;
      }
      if (st.lastLoadError && !st.playback.loaded) {
        elVideoSlot.innerHTML =
          '<div class="yqk-slot-empty">' +
            icon("alert", 34) +
            '<strong>影片加载失败</strong>' +
            '<span>' + esc(st.lastLoadError) + '</span>' +
            '<button type="button" class="yqk-btn plain sm" data-act="drawer-open">换一部影片</button>' +
          '</div>';
        return;
      }
      if (!st.playback.loaded) {
        elVideoSlot.innerHTML =
          '<div class="yqk-slot-empty">' +
            icon("film", 34) +
            '<strong>尚未加载影片</strong>' +
            '<span>在下方点「打开影片」，或在右侧片单选择一项即可开始播放。</span>' +
          '</div>';
        return;
      }
      // 已加载：如果 client 提供模拟画布渲染器（仅 preview.html 注入），由其绘制；正式宿主保持透明/纯黑给 mpv 嵌入
      if (typeof client.renderPreviewCanvas === "function") {
        client.renderPreviewCanvas(elVideoSlot, st);
      } else if (elVideoSlot.firstChild) {
        elVideoSlot.innerHTML = "";
      }
    }

    function renderDeck() {
      const pb = st.playback;
      const hasDur = pb.loaded && typeof pb.dur === "number" && pb.dur > 0;
      const shownPos = st.draggingSeek ? st.dragPos : (typeof pb.pos === "number" ? pb.pos : 0);
      const pct = hasDur ? Math.max(0, Math.min(100, (shownPos / pb.dur) * 100)) : 0;
      const danmakuEnabled = isPluginEnabled("danmaku");

      elDeckTitle.textContent = pb.loaded
        ? (pb.title || "正在播放")
        : (st.loadingLabel ? "正在加载：" + st.loadingLabel : "未播放影片");
      elDeckBuf.hidden = !(pb.loaded && pb.buffering);

      // 仅在状态变更时更新右侧操作区，减少无意义重绘
      const rightMode = st.room.active && st.room.following
        ? "room"
        : (isPrivateInRoom() && pb.loaded ? (st.room.replay ? "replay" : "private") : (!st.room.active && (isPluginEnabled("sync") || !st.plugins.length) ? "solo" : "none"));
      const syncDesc = st.room.syncText || (st.room.members.length > 1 ? "已同步" : "等待朋友加入");
      const latency = typeof st.room.latencyMs === "number" ? " · " + Math.round(st.room.latencyMs) + " ms" : "";
      const rightKey = JSON.stringify([rightMode, st.room.ready, st.room.members.length, syncDesc, latency]);
      if (rightKey !== lastDeckRightKey) {
        lastDeckRightKey = rightKey;
        if (rightMode === "room") {
          elDeckRight.innerHTML =
            '<span class="yqk-sync-pill ' + (st.room.members.length > 1 ? "" : "muted") + ' yqk-num">' +
              icon("signal", 15) + esc(syncDesc + latency) +
            '</span>' +
            '<button type="button" class="yqk-btn sm ' + (st.room.ready ? "ok" : "plain") + '" data-act="room-ready">' +
              icon("check", 14) + (st.room.ready ? "已准备" : "点我准备") +
            '</button>';
        } else if (rightMode === "private") {
          elDeckRight.innerHTML =
            '<button type="button" class="yqk-btn primary sm" data-act="drawer-share-current">' +
              icon("share", 15) + '分享到房间' +
            '</button>';
        } else if (rightMode === "replay") {
          elDeckRight.innerHTML =
            '<button type="button" class="yqk-btn plain sm" data-act="room-back">' +
              icon("users", 15) + '回到房间进度' +
            '</button>';
        } else if (rightMode === "solo") {
          elDeckRight.innerHTML =
            '<button type="button" class="yqk-btn plain sm" data-act="drawer-create">' +
              icon("users", 15) + '邀请朋友一起看' +
            '</button>';
        } else {
          elDeckRight.innerHTML = "";
        }
      }

      // 进度滑块与时间（拖动/按住期间绝不重置滑块值和节点）
      elSeek.disabled = !hasDur;
      elSeek.max = String(hasDur ? Math.floor(pb.dur) : 100);
      if (!st.draggingSeek) {
        elSeek.value = String(Math.floor(shownPos));
        elSeek.style.setProperty("--v", pct.toFixed(2) + "%");
      }
      elTimeCur.textContent = pb.loaded ? fmtTime(shownPos) : "--:--";
      elTimeDur.textContent = hasDur ? fmtTime(pb.dur) : "--:--";

      // 在房间里自己回看或长按变速时，同一条进度条上再标出房间现在放到哪儿
      const clock = st.room.clock;
      const roomPos = hasDur && isPrivateInRoom() && st.room.replay && clock && typeof clock.pos === "number"
        ? Math.max(0, Math.min(pb.dur, clock.pos + (clock.paused ? 0 : Math.max(0, Date.now() / 1000 - clock.ts))))
        : null;
      elSeekRoom.hidden = elTimeRoom.hidden = roomPos === null;
      if (roomPos !== null) {
        elSeekRoom.style.left = (roomPos / pb.dur * 100).toFixed(2) + "%";
        elSeekRoom.title = "房间进度 " + fmtTime(roomPos);
        elTimeRoom.textContent = " · 房间 " + fmtTime(roomPos);
      }

      elBtnToggle.disabled = !pb.loaded;
      if (lastTogglePaused !== pb.paused) {
        lastTogglePaused = pb.paused;
        elBtnToggle.innerHTML = icon(pb.paused ? "play" : "pause", 22);
      }
      elBtnBack10.disabled = !hasDur;
      elBtnFwd10.disabled = !hasDur;

      const rateLabel = (Number(pb.rate) || 1).toFixed(2).replace(/\.?0+$/, "") + "×";
      elBtnRate.disabled = !pb.loaded;
      elBtnRate.textContent = rateLabel;

      elBtnSub.hidden = false;
      elBtnSub.classList.toggle("lit", danmakuEnabled && Boolean(pb.sub_visible));
      tools.update();

      if (lastFsState !== st.fullscreen) {
        lastFsState = st.fullscreen;
        elBtnFs.title = st.fullscreen ? "退出全屏（F）" : "全屏（F）";
        elBtnFs.innerHTML = icon(st.fullscreen ? "small" : "full", 19);
      }
    }

    function renderNav() {
      const tabs = [
        ["room", "users", "放映室"],
        ["list", "list", "片单"],
        ["plugins", "plug", "插件"],
      ];
      elNav.innerHTML = tabs.map(function (t) {
        return (
          '<button type="button" data-act="side-tab" data-tab="' + t[0] + '" class="' + (st.sideTab === t[0] ? "selected" : "") + '">' +
            icon(t[1], 17) + t[2] +
          '</button>'
        );
      }).join("");
    }

    function buildDrawerHtml(d) {
      if (!d) return "";
      const head = function (title) {
        return (
          '<div class="yqk-drawer-head">' +
            '<h3>' + esc(title) + '</h3>' +
            '<button type="button" class="yqk-btn icon sm quiet" data-act="drawer-close" aria-label="关闭">' + icon("close", 16) + '</button>' +
          '</div>'
        );
      };

      if (d.type === "open") {
        return (
          head("打开影片") +
          '<div style="display:flex;flex-direction:column;gap:8px;">' +
            '<button type="button" class="yqk-btn primary wide" data-act="pick-file-play">' + icon("folder", 16) + '选择本地影片立即播放</button>' +
            '<button type="button" class="yqk-btn plain wide" data-act="pick-file-queue">' + icon("plus", 16) + '选择本地影片加入我的片单</button>' +
            '<button type="button" class="yqk-btn plain wide" data-act="drawer-url">' + icon("link", 16) + '粘贴在线视频链接</button>' +
          '</div>' +
          '<p class="yqk-drawer-note">' +
            (st.room.active ? "当前在房间中：自己打开的影片默认仅自己可见，确认分享后才会发给朋友。" : "个人片单保存在本机，随时可切回观看。") +
          '</p>'
        );
      }

      if (d.type === "url") {
        return (
          head(d.queueOnly ? "添加视频链接到我的片单" : "粘贴视频链接") +
          '<form id="yqk-form-url">' +
            '<div class="yqk-field">' +
              '<label for="yqk-url-input">视频网址（http / https）</label>' +
              '<input id="yqk-url-input" class="yqk-input" type="url" placeholder="https://www.bilibili.com/video/..." spellcheck="false" autocomplete="off" value="' + esc(d.value || "") + '" required>' +
            '</div>' +
            '<p class="yqk-drawer-note">支持 B站、YouTube 等常见网址；陌生域名在首次播放前会请您确认。</p>' +
            '<div class="yqk-drawer-foot">' +
              '<button type="button" class="yqk-btn plain sm" data-act="url-queue">静默加入片单</button>' +
              '<button type="submit" class="yqk-btn primary sm">' + (d.queueOnly ? "加入片单" : "立即播放") + '</button>' +
            '</div>' +
          '</form>'
        );
      }

      if (d.type === "trust") {
        return (
          head("陌生网站需要确认") +
          '<div class="yqk-info-card">' +
            '<strong>' + esc(d.host) + '</strong>' +
            '<small>' + esc(d.message || "该域名不在信任白名单中，仅在您确认后放行本次播放。") + '</small>' +
          '</div>' +
          '<p class="yqk-drawer-note">仅允许这次播放。短链接指向其他网站时会重新询问。</p>' +
          '<div class="yqk-drawer-foot">' +
            '<button type="button" class="yqk-btn plain sm" data-act="trust-cancel">取消</button>' +
            '<button type="button" class="yqk-btn primary sm" data-act="trust-confirm">' + icon("shield", 15) + '本次允许播放</button>' +
          '</div>'
        );
      }

      if (d.type === "create") {
        return (
          head("创建放映室") +
          '<form id="yqk-form-create">' +
            '<div class="yqk-field">' +
              '<label for="yqk-create-nick">我的昵称</label>' +
              '<input id="yqk-create-nick" class="yqk-input" maxlength="32" placeholder="输入显示给朋友的昵称" value="' + esc(st.room.me || "") + '" required>' +
            '</div>' +
            '<div class="yqk-field">' +
              '<label for="yqk-create-room">房间名称</label>' +
              '<input id="yqk-create-room" class="yqk-input" maxlength="64" placeholder="例如：周五放映室" value="' + esc(st.room.name || "放映室") + '">' +
            '</div>' +
            global.YqkNetwork.markup() +
            (st.playback.loaded
              ? '<label class="yqk-check"><input id="yqk-create-share" type="checkbox">创建后同时分享当前影片《' + esc(st.playback.title) + '》</label>'
              : "") +
            '<div class="yqk-drawer-foot">' +
              '<button type="button" class="yqk-btn plain sm" data-act="drawer-close">取消</button>' +
              '<button type="submit" class="yqk-btn primary sm">' + icon("adduser", 15) + '创建并生成邀请</button>' +
            '</div>' +
          '</form>'
        );
      }

      if (d.type === "join") {
        return (
          head("加入放映室") +
          '<form id="yqk-form-join">' +
            '<div class="yqk-field">' +
              '<label for="yqk-join-nick">我的昵称</label>' +
              '<input id="yqk-join-nick" class="yqk-input" maxlength="32" placeholder="输入显示给朋友的昵称" value="' + esc(st.room.me || "") + '" required>' +
            '</div>' +
            '<div class="yqk-field">' +
              '<label for="yqk-join-invite">房间邀请</label>' +
              '<input id="yqk-join-invite" class="yqk-input yqk-mono" maxlength="1024" placeholder="粘贴朋友发来的完整邀请" autocomplete="off" required>' +
            '</div>' +
            '<p class="yqk-drawer-note">Test04 和 Test05 的邀请以 YQK4 开头。旧版邀请只适合可信局域网。</p>' +
            '<div class="yqk-drawer-foot">' +
              '<button type="button" class="yqk-btn plain sm" data-act="drawer-close">取消</button>' +
              '<button type="submit" class="yqk-btn primary sm">' + icon("users", 15) + '加入房间</button>' +
            '</div>' +
          '</form>'
        );
      }

      if (d.type === "invite") {
        const map = st.room.transport === "map" && st.room.hosting && st.room.mapping;
        const local = map ? '<div class="yqk-info-card net-listening">' +
          '<strong>正在监听 TCP</strong><code>' + esc(map.local) + '</code>' +
          '<small>' + esc(map.process) + ' · PID ' + esc(String(map.pid)) + '</small></div>' : "";
        if (map && (!st.room.invite || d.edit)) {
          const existing = st.room.invite?.split(" ")[1] || "";
          return head(existing ? "修改外部地址" : "本地房间已启动") + local +
            '<p class="yqk-drawer-note">在樱花穿透中选择上面的监听端口，启动 TCP 隧道。将分配的外部域名和端口粘贴到下方。</p>' +
            '<form id="yqk-form-mapping"><label class="yqk-field"><span>外部地址与端口</span>' +
            '<input class="yqk-input yqk-mono" name="external" required maxlength="270" autocomplete="off" spellcheck="false" ' +
            'placeholder="watch.example.com:18999" value="' + esc(existing) + '"></label>' +
            '<p class="yqk-drawer-note">关闭此栏后仍会监听。点「邀请朋友」可继续，退房时停止监听。</p>' +
            '<div class="yqk-drawer-foot"><button type="button" class="yqk-btn plain sm" data-act="' +
            (existing ? 'drawer-invite">取消' : 'drawer-close">稍后填写') + '</button>' +
            '<button type="submit" class="yqk-btn primary sm">' + (existing ? "更新邀请" : "生成邀请") + '</button></div></form>';
        }
        return (
          head("邀请朋友") +
          '<div class="yqk-info-card">' +
            '<strong>' + esc(st.room.name || "放映室") + '</strong>' +
            '<small>' + esc(global.YqkNetwork.modes[st.room.transport] || "房间") +
              ' · ' + st.room.members.length + ' 人在线 · 请私发完整邀请</small>' +
          '</div>' +
          (map ? local + '<p class="yqk-drawer-note">请保持 TCP 隧道运行。外部地址变动时可以在这里更新邀请。</p>' +
            '<button type="button" class="yqk-btn plain sm" data-act="edit-external">修改外部地址</button>' : "") +
          (st.room.transport === "server"
            ? '<p class="yqk-drawer-note">邀请包含独立服务端的连接码，仅发给可信朋友。</p>' : "") +
          (st.room.invite
            ? '<div class="yqk-invite-box"><span class="yqk-mono">' + esc(st.room.invite) + '</span>' +
              '<button type="button" class="yqk-btn icon sm" data-act="copy-invite" title="复制邀请">' + icon("copy", 15) + '</button></div>'
            : '<p class="yqk-drawer-note">当前房间暂无可复制的本机邀请码。</p>') +
          '<div class="yqk-drawer-foot">' +
            '<button type="button" class="yqk-btn plain sm" data-act="drawer-close">关闭</button>' +
            (st.room.invite ? '<button type="button" class="yqk-btn primary sm" data-act="copy-invite">' + icon("copy", 15) + '复制邀请</button>' : "") +
          '</div>'
        );
      }

      if (d.type === "share") {
        const isFile = d.kind === "file";
        return (
          head("分享到房间") +
          '<div class="yqk-info-card">' +
            '<strong>' + esc(d.title || "当前影片") + '</strong>' +
            '<small>' + esc(d.source || (isFile ? "本地影片" : "网络视频")) + '</small>' +
          '</div>' +
          '<p class="yqk-drawer-note">' +
            (isFile
              ? "将分享给「" + esc(st.room.name || "房间") + "」：只发送匹配信息，不上传文件也不暴露您的本地路径。"
              : "将分享给「" + esc(st.room.name || "房间") + "」：房间成员会收到完整网址，包括链接里的临时访问凭证。请确认该链接可以分享。") +
          '</p>' +
          '<div class="yqk-drawer-foot">' +
            '<button type="button" class="yqk-btn quiet sm" data-act="share-cancel">取消</button>' +
            '<button type="button" class="yqk-btn plain sm" data-act="share-queue">仅加入房间片单</button>' +
            '<button type="button" class="yqk-btn primary sm" data-act="share-now">' + icon("play", 14) + '一起播放</button>' +
          '</div>'
        );
      }

      if (d.type === "leave" || d.type === "disable_sync") {
        const isDisable = d.type === "disable_sync";
        return (
          head(isDisable ? "关闭同步观影插件？" : "离开当前放映室？") +
          '<p class="yqk-drawer-note">' +
            (isDisable ? "关闭后将离开当前房间并停用同步功能。" : "离开后将断开房间同步。") +
            (st.room.hosting ? "你创建的房间会关闭，朋友也将离开。" : "") +
            " <strong>您的个人待播片单和本地播放会完整保留。</strong>" +
          '</p>' +
          '<div class="yqk-drawer-foot">' +
            '<button type="button" class="yqk-btn plain sm" data-act="drawer-close">取消</button>' +
            '<button type="button" class="yqk-btn danger sm" data-act="' + (isDisable ? "confirm-disable-sync" : "confirm-leave") + '">确认离开</button>' +
          '</div>'
        );
      }

      return "";
    }

    function renderDrawer(force) {
      if (st.view === "home") {
        elDrawer.hidden = true;
        return;
      }
      if (!st.drawer) {
        elDrawer.hidden = true;
        elDrawer.innerHTML = "";
        drawerKey = "";
        return;
      }
      const nextKey = JSON.stringify([st.drawer.type, st.drawer.id, st.drawer.host, st.drawer.title, st.drawer.queueOnly, st.room.invite]);
      if (!force && nextKey === drawerKey && !elDrawer.hidden) return;
      drawerKey = nextKey;
      elDrawer.hidden = false;
      elDrawer.className = "yqk-drawer" + (st.drawer.type === "trust" ? " warn" : "");
      elDrawer.innerHTML = buildDrawerHtml(st.drawer);
      bindDrawerForms(elDrawer);
    }

    function bindDrawerForms(container) {
      const urlForm = container.querySelector("#yqk-form-url");
      if (urlForm) {
        urlForm.addEventListener("submit", async function (e) {
          e.preventDefault();
          const val = (container.querySelector("#yqk-url-input") || {}).value || "";
          if (st.drawer && st.drawer.queueOnly) {
            await requestQueueAdd(val);
          } else {
            await requestOpen(val);
          }
        });
      }
      const mapForm = container.querySelector("#yqk-form-mapping");
      if (mapForm) {
        mapForm.addEventListener("submit", async e => {
          e.preventDefault();
          const submit = mapForm.querySelector('[type="submit"]');
          if (submit.disabled) return;
          submit.disabled = true;
          const current = st.room.mapping;
          try {
            const res = await syncCall("room.set_external", { external: mapForm.elements.external.value.trim() });
            if (current !== st.room.mapping || !st.room.hosting) return;
            st.room.invite = res.invitation;
            if (mapForm.isConnected) openDrawer({ type: "invite" });
            showToast("ok", "邀请已生成，请私发给朋友");
          } catch (err) {
            showToast("error", err.message || "请检查外部地址和端口");
          } finally { submit.disabled = false; }
        });
      }
      const createForm = container.querySelector("#yqk-form-create");
      if (createForm) {
        global.YqkNetwork.bind(createForm, client);
        createForm.addEventListener("submit", async function (e) {
          e.preventDefault();
          const nick = ((container.querySelector("#yqk-create-nick") || {}).value || "").trim();
          const roomName = ((container.querySelector("#yqk-create-room") || {}).value || "").trim() || "放映室";
          const shareCur = Boolean((container.querySelector("#yqk-create-share") || {}).checked);
          if (!nick) {
            showToast("warn", "请先填写昵称");
            return;
          }
          const submit = createForm.querySelector('[type="submit"]');
          if (submit.disabled) return;
          const settings = global.YqkNetwork.read(createForm);
          submit.disabled = true;
          const label = submit.lastChild.textContent;
          submit.lastChild.textContent = "连接中…";
          try {
            const res = await syncCall("room.create", { ...settings, name: nick, room: roomName, share_current: shareCur });
            createForm.reset();
            applySyncState(Object.assign({ active: true, me: nick, name: roomName, following: shareCur }, res || {}));
            st.view = "player";
            st.sideTab = "room";
            openDrawer({ type: "invite" });
            showToast("ok", st.room.invite ? "房间已创建，复制邀请发给朋友吧" : "已启动本地监听，可以打开穿透工具了");
            renderAll();
          } catch (err) {
            showToast("error", (err && err.message) || "创建房间失败");
          } finally {
            submit.disabled = false;
            submit.lastChild.textContent = label;
          }
        });
      }
      const joinForm = container.querySelector("#yqk-form-join");
      if (joinForm) {
        joinForm.addEventListener("submit", async function (e) {
          e.preventDefault();
          const nick = ((container.querySelector("#yqk-join-nick") || {}).value || "").trim();
          const invite = ((container.querySelector("#yqk-join-invite") || {}).value || "").trim();
          if (!nick || !invite) {
            showToast("warn", "请填写昵称并粘贴完整邀请");
            return;
          }
          const submit = joinForm.querySelector('[type="submit"]');
          if (submit.disabled) return;
          submit.disabled = true;
          const label = submit.lastChild.textContent;
          submit.lastChild.textContent = "连接中…";
          try {
            const res = await syncCall("room.join", { name: nick, invite: invite });
            joinForm.reset();
            applySyncState(Object.assign({ active: true, me: nick, following: true }, res || {}));
            st.view = "player";
            st.sideTab = "room";
            closeDrawer();
            showToast("ok", "已加入房间");
            renderAll();
          } catch (err) {
            showToast("error", (err && err.message) || "加入房间失败，请核对邀请和网络");
          } finally {
            submit.disabled = false;
            submit.lastChild.textContent = label;
          }
        });
      }
    }

    function renderChatMessagesOnly() {
      const box = elSideBody.querySelector("#yqk-messages");
      if (!box) return;
      if (!st.room.chat.length) {
        box.innerHTML = '<div class="yqk-msg sys">房间已就绪，发句话打个招呼吧。</div>';
        return;
      }
      box.innerHTML = st.room.chat.map(function (m) {
        if (m.kind === "sys" || m.kind === "error") {
          return '<div class="yqk-msg sys">' + esc(m.text) + '</div>';
        }
        return (
          '<div class="yqk-msg">' +
            avatar(m.from || "?", 30) +
            '<div class="yqk-msg-body">' +
              '<div class="yqk-msg-sender"><strong>' + esc(m.from || "成员") + '</strong><span>' + esc(m.time || "") + '</span></div>' +
              '<div class="yqk-msg-text">' + esc(m.text || "") + '</div>' +
            '</div>' +
          '</div>'
        );
      }).join("");
      box.scrollTop = box.scrollHeight;
    }

    function memberStateHtml(m) {
      if (m.missing) return '<span class="yqk-member-state warn">' + icon("alert", 13) + '缺文件</span>';
      if (m.private_viewing) return '<span class="yqk-member-state private">' + icon("lock", 13) + '自己看</span>';
      if (m.loading) return '<span class="yqk-member-state muted">加载中…</span>';
      if (m.ready) {
        const lag = typeof m.lag === "number" && Math.abs(m.lag) >= 0.3 ? " (" + (m.lag > 0 ? "+" : "") + m.lag.toFixed(1) + "s)" : "";
        return '<span class="yqk-member-state">' + icon("check", 14) + '已准备' + esc(lag) + '</span>';
      }
      return '<span class="yqk-member-state muted">未准备</span>';
    }

    function renderSideBody() {
      if (st.view !== "player") return;

      // 放映室标签：若聊天容器已挂载且仍停在激活的放映室里，保留输入框不重绘，仅增量更新成员与聊天记录
      if (st.sideTab === "room" && st.room.active && chatMounted && elSideBody.querySelector("#yqk-messages")) {
        const memBox = elSideBody.querySelector("#yqk-room-members");
        if (memBox) memBox.innerHTML = buildRoomMembersInner();
        const osdToggle = elSideBody.querySelector("#yqk-osd-toggle");
        if (osdToggle) osdToggle.className = "yqk-toggle" + (st.room.osdChat ? " yes" : "");
        renderChatMessagesOnly();
        return;
      }

      chatMounted = false;

      if (st.sideTab === "room") {
        if (!st.room.active) {
          const syncEnabled = isPluginEnabled("sync") || !st.plugins.length;
          elSideBody.innerHTML =
            '<div class="yqk-void">' +
              icon("users", 42) +
              '<h3>' + (syncEnabled ? "和朋友一起看一部片" : "同步观影插件已关闭") + '</h3>' +
              '<p>' + (syncEnabled ? "创建房间把邀请发给朋友，或粘贴朋友发来的邀请直接加入。" : "当前处于单机模式，个人播放和片单均可正常使用；开启同步插件即可与朋友同看。") + '</p>' +
              '<div class="yqk-void-actions">' +
                (syncEnabled
                  ? '<button type="button" class="yqk-btn primary wide" data-act="drawer-create">' + icon("plus", 16) + '创建房间</button>' +
                    '<button type="button" class="yqk-btn plain wide" data-act="drawer-join">' + icon("users", 16) + '加入房间</button>'
                  : '<button type="button" class="yqk-btn primary wide" data-act="enable-sync">开启同步观影插件</button>') +
              '</div>' +
            '</div>';
          return;
        }

        elSideBody.innerHTML =
          '<section class="yqk-room-members" id="yqk-room-members">' + buildRoomMembersInner() + '</section>' +
          '<div class="yqk-chat-head">' +
            '<strong>房间聊天</strong>' +
            '<button type="button" class="yqk-switch" data-act="room-osd-chat">' +
              '<span>画面显示</span><span id="yqk-osd-toggle" class="yqk-toggle ' + (st.room.osdChat ? "yes" : "") + '"><i></i></span>' +
            '</button>' +
          '</div>' +
          '<div class="yqk-messages" id="yqk-messages"></div>' +
          '<form class="yqk-chat-form" id="yqk-chat-form">' +
            '<input id="yqk-chat-input" type="text" maxlength="500" placeholder="发条消息给房间成员…" autocomplete="off">' +
            '<button type="submit" class="yqk-btn primary icon sm" title="发送">' + icon("send", 15) + '</button>' +
          '</form>';
        chatMounted = true;
        renderChatMessagesOnly();

        const chatForm = elSideBody.querySelector("#yqk-chat-form");
        if (chatForm) {
          chatForm.addEventListener("submit", async function (e) {
            e.preventDefault();
            const inputEl = elSideBody.querySelector("#yqk-chat-input");
            const text = (inputEl && inputEl.value || "").trim();
            if (!text) return;
            inputEl.value = "";
            try {
              await syncCall("room.chat", { text: text });
            } catch (err) {
              inputEl.value = text;
              showToast("error", (err && err.message) || "发送聊天失败");
            }
          });
        }
        return;
      }

      if (st.sideTab === "list") {
        const showRoom = st.room.active && st.listScope === "room";
        const rows = showRoom ? st.room.playlist : st.queue.items;
        const rowsHtml = rows.length
          ? rows.map(function (it) {
              const isCur = showRoom
                ? (st.room.following && st.room.currentItemId === it.id)
                : (!st.room.following && st.currentId === it.id);
              const metaParts = [sourceLabel(it)];
              if (typeof it.start_pos === "number" && it.start_pos > 0) metaParts.push("从 " + fmtTime(it.start_pos));
              if (typeof it.dur === "number" && it.dur > 0) metaParts.push(fmtTime(it.dur));
              if (showRoom && it.by) metaParts.push("由 " + it.by + " 分享");
              return (
                '<div class="yqk-row ' + (isCur ? "chosen" : "") + '">' +
                  '<button type="button" class="yqk-row-pick" data-act="' + (showRoom ? "pick-room" : "pick-personal") + '" data-id="' + esc(it.id) + '">' +
                    '<span class="yqk-row-title">' + (isCur ? "▶ " : "") + esc(itemLabel(it)) + '</span>' +
                    '<span class="yqk-row-meta yqk-num">' + esc(metaParts.join(" · ")) + '</span>' +
                  '</button>' +
                  '<div class="yqk-row-actions">' +
                    (!showRoom && st.room.active
                      ? '<button type="button" class="yqk-btn icon sm quiet" data-act="drawer-share-item" data-id="' + esc(it.id) + '" title="分享到房间">' + icon("share", 14) + '</button>'
                      : "") +
                    '<button type="button" class="yqk-btn icon sm quiet" data-act="' + (showRoom ? "rm-room-item" : "rm-personal-item") + '" data-id="' + esc(it.id) + '" title="移出片单">' + icon("trash", 14) + '</button>' +
                  '</div>' +
                '</div>'
              );
            }).join("")
          : '<div class="yqk-empty-box" style="margin:auto 0;">' +
              '<strong>' + (showRoom ? "房间片单还是空的" : "我的片单还是空的") + '</strong>' +
              '<span>' + (showRoom ? "从「我的片单」点击分享图标，即可把影片主动分享给房间。" : "点击下方按钮添加本地文件或视频链接，不会打断当前播放。") + '</span>' +
            '</div>';

        elSideBody.innerHTML =
          '<div class="yqk-queue-wrap">' +
            '<div class="yqk-subtabs">' +
              '<div class="yqk-subtab-btns">' +
                '<button type="button" data-act="list-personal" class="' + (!showRoom ? "active" : "") + '">我的片单<span class="yqk-num">' + st.queue.total + '</span></button>' +
                (st.room.active
                  ? '<button type="button" data-act="list-room" class="' + (showRoom ? "active" : "") + '">房间片单<span class="yqk-num">' + st.room.playlist.length + '</span></button>'
                  : "") +
              '</div>' +
              (!showRoom && st.queue.total > 0
                ? '<button type="button" class="yqk-btn quiet sm" data-act="queue-clear">清空</button>'
                : "") +
            '</div>' +
            '<div class="yqk-rows">' +
              rowsHtml +
              (!showRoom && st.queue.has_more
                ? '<button type="button" class="yqk-btn plain sm wide" data-act="queue-more">加载更多（' + st.queue.items.length + ' / ' + st.queue.total + '）</button>'
                : "") +
            '</div>' +
            '<div class="yqk-queue-foot">' +
              icon(showRoom ? "users" : "lock", 14) +
              '<span>' + (showRoom ? "房间成员都能看到这份片单" : "仅自己可见，退房不清空，主动分享才进房间") + '</span>' +
            '</div>' +
            (!showRoom
              ? '<div style="display:flex;gap:8px;">' +
                  '<button type="button" class="yqk-btn outline sm" style="flex:1;" data-act="pick-file-queue">' + icon("folder", 14) + '加本地文件</button>' +
                  '<button type="button" class="yqk-btn outline sm" style="flex:1;" data-act="drawer-url-queue">' + icon("link", 14) + '加视频链接</button>' +
                '</div>'
              : "") +
          '</div>';
        return;
      }

      if (st.sideTab === "plugins") {
        const list = st.plugins.length
          ? st.plugins
          : [
              { plugin_id: "sync", name: "同步观影", desc: "和朋友同步播放、进度与聊天", enabled: false, unavailable: true },
              { plugin_id: "danmaku", name: "B 站弹幕", desc: "自动加载并渲染视频弹幕", enabled: false, unavailable: true },
              { plugin_id: "panel", name: "旧版伴侣面板", desc: "兼容独立的贴边网页窗口", enabled: false, unavailable: true },
            ];
        const descMap = {
          sync: "和朋友同步播放、进度、片单与实时聊天",
          danmaku: "自动获取 B 站弹幕并以字幕轨叠加到画面",
          panel: "旧版独立贴边网页面板（可选保留）",
        };
        const iconMap = { sync: "users", danmaku: "chat", panel: "panel" };
        elSideBody.innerHTML =
          '<div class="yqk-plugins-wrap">' +
            '<div class="yqk-section-head" style="margin-bottom:0;"><h2>功能插件</h2></div>' +
            list.map(function (p) {
              const pid = p.plugin_id;
              return (
                '<div class="yqk-plug-row">' +
                  '<div class="yqk-plug-icon ' + esc(pid) + '">' + icon(iconMap[pid] || "plug", 20) + '</div>' +
                  '<div class="yqk-plug-info">' +
                    '<strong>' + esc(p.name || pid) + '</strong>' +
                    '<p>' + esc(p.desc || descMap[pid] || "可选扩展功能") + '</p>' +
                  '</div>' +
                  '<button type="button" class="yqk-switch" data-act="toggle-plugin" data-id="' + esc(pid) + '"' + (p.unavailable ? " disabled" : "") + '>' +
                    '<span class="yqk-toggle ' + (p.enabled ? "yes" : "") + '"><i></i></span>' +
                  '</button>' +
                '</div>'
              );
            }).join("") +
            '<p class="yqk-drawer-note">关闭全部插件后，单机播放与个人待播片单依然完全可用。</p>' +
          '</div>';
      }
    }

    function buildRoomMembersInner() {
      const membersHtml = st.room.members.length
        ? st.room.members.map(function (m) {
            return (
              '<div class="yqk-member">' +
                avatar(m.name, 30) +
                '<div class="yqk-member-name">' + esc(m.name) + (m.me ? '<span class="yqk-member-me">（我）</span>' : "") + '</div>' +
                memberStateHtml(m) +
              '</div>'
            );
          }).join("")
        : '<div class="yqk-drawer-note" style="margin-top:0;">房间已开启，邀请朋友加入吧。</div>';

      return (
        '<div class="yqk-room-head">' +
          '<h3>' + esc(st.room.name || "放映室") + '</h3>' +
          '<button type="button" class="yqk-btn danger sm" data-act="drawer-leave">' + icon("leave", 13) + '退房</button>' +
        '</div>' +
        '<div class="yqk-room-quick">' +
          '<button type="button" class="yqk-btn sm ' + (st.room.ready ? "ok" : "plain") + '" style="flex:1;" data-act="room-ready">' +
            icon("check", 14) + (st.room.ready ? "已准备好" : "标记准备好") +
          '</button>' +
          '<button type="button" class="yqk-btn plain sm" data-act="drawer-invite">' + icon("copy", 13) + '邀请</button>' +
        '</div>' +
        '<div class="yqk-member-list">' + membersHtml + '</div>'
      );
    }

    function renderAll() {
      if (destroyed) return;
      elShell.classList.toggle("folded", st.folded);
      const isHome = st.view === "home";
      elMain.hidden = isHome;
      elLanding.hidden = !isHome;
      tools.update();

      renderToast();
      renderHeader();
      if (isHome) {
        if (elDrawer.childElementCount) {
          elDrawer.replaceChildren();
          drawerKey = "";
        }
        renderLanding();
      } else {
        if (elLanding.childElementCount) elLanding.replaceChildren();
        renderStageBanner();
        renderVideoSlot();
        renderDeck();
        renderNav();
        renderDrawer(false);
        renderSideBody();
      }
    }

    // -------------------------------------------------------- 点击动作分发
    async function handleAction(act, el) {
      const id = el && el.dataset ? el.dataset.id : "";
      switch (act) {
        case "dismiss-toast":
          st.toast = null;
          renderToast();
          return;
        case "go-home":
          st.view = "home";
          st.drawer = null;
          renderAll();
          return;
        case "go-player":
          st.view = "player";
          renderAll();
          return;
        case "go-player-list":
          st.view = "player";
          st.folded = false;
          st.sideTab = "list";
          st.listScope = "personal";
          renderAll();
          return;
        case "toggle-fold":
          if (st.drawer) {
            closeDrawer();
            if (elShell.classList.contains("cinema")) {
              elShell.classList.remove("peek");
              tools.updateSideButton();
              return;
            }
          }
          if (tools.toggleSide()) return;
          st.folded = !st.folded;
          elShell.classList.toggle("folded", st.folded);
          renderHeader();
          return;
        case "side-tab":
          st.sideTab = el.dataset.tab || "list";
          renderNav();
          renderSideBody();
          return;
        case "list-personal":
          st.listScope = "personal";
          renderSideBody();
          return;
        case "list-room":
          st.listScope = "room";
          renderSideBody();
          return;
        case "drawer-close":
          closeDrawer();
          return;
        case "drawer-open":
          openDrawer({ type: "open" });
          return;
        case "drawer-url":
          openDrawer({ type: "url", queueOnly: false });
          return;
        case "drawer-url-queue":
          openDrawer({ type: "url", queueOnly: true });
          return;
        case "url-queue": {
          const scope = st.view === "home" ? elLanding : elDrawer;
          const val = (scope.querySelector("#yqk-url-input") || {}).value || "";
          await requestQueueAdd(val);
          return;
        }
        case "pick-file-play":
          await pickLocalFile(true);
          return;
        case "pick-file-queue":
          await pickLocalFile(false);
          return;
        case "pick-personal":
          if (id) await requestQueueSelect(id);
          return;
        case "rm-personal-item":
          if (!id) return;
          try {
            await client.request("queue.remove", { id: id });
            showToast("info", "已从我的片单移除");
          } catch (err) {
            showToast("error", (err && err.message) || "移出片单失败");
          }
          return;
        case "queue-clear":
          try {
            await client.request("queue.clear", {});
            showToast("info", "已清空我的片单");
          } catch (err) {
            showToast("error", (err && err.message) || "清空失败");
          }
          return;
        case "queue-more":
          try {
            const page = await client.request("queue.list", { offset: st.queue.items.length, limit: QUEUE_PAGE_LIMIT });
            const norm = normalizeQueuePage(page);
            const seen = new Set(st.queue.items.map(function (x) { return x.id; }));
            const merged = st.queue.items.concat(norm.items.filter(function (x) { return !seen.has(x.id); }));
            st.queue = Object.assign({}, norm, { offset: 0, items: merged, has_more: norm.has_more && merged.length < norm.total });
            renderSideBody();
            if (st.view === "home") renderLanding();
          } catch (err) {
            showToast("error", (err && err.message) || "加载更多片单失败");
          }
          return;

        // 陌生域名单次确认（绑定最终 trust_host）
        case "trust-confirm": {
          const d = st.drawer;
          if (!d || d.type !== "trust") return;
          if (d.kind === "select") {
            await requestQueueSelect(d.id, { trust_once: true, trust_host: d.host });
          } else {
            await requestOpen(d.input, { title: d.title, start_pos: d.start_pos, trust_once: true, trust_host: d.host });
          }
          return;
        }
        case "trust-cancel":
          closeDrawer();
          showToast("info", "已取消播放陌生网站");
          return;

        // 播控
        case "ctrl-toggle":
          if (st.locked) { tools.lockedHint(); return; }
          try {
            await client.request("control.toggle_pause", {});
          } catch (err) {
            showToast("error", (err && err.message) || "暂停/播放失败");
          }
          return;
        case "ctrl-back10":
        case "ctrl-fwd10":
          if (st.locked) { tools.lockedHint(); return; }
          try {
            const delta = act === "ctrl-fwd10" ? 10 : -10;
            const target = Math.max(0, (Number(st.playback.pos) || 0) + delta);
            await client.request("control.seek", { pos: target, mode: "absolute" });
          } catch (err) {
            showToast("error", (err && err.message) || "跳转失败");
          }
          return;
        case "ctrl-rate":
        case "ctrl-sub":
          tools.show(act === "ctrl-rate" ? "rate" : "danmaku");
          return;
        case "ctrl-fullscreen":
          if (st.locked) { tools.lockedHint(); return; }
          try {
            const r = await client.request("window.fullscreen", { enabled: !st.fullscreen });
            if (r && typeof r.enabled === "boolean") st.fullscreen = r.enabled;
            else st.fullscreen = !st.fullscreen;
            renderDeck();
          } catch (err) {
            showToast("error", (err && err.message) || "全屏切换失败");
          }
          return;

        // 观看模式切换 & 房间操作（切到自己看须经后台 room.private 确认，未确认保持原模式）
        case "mode-solo":
          if (st.room.active && st.room.following) {
            try {
              const res = await syncCall("room.private", {});
              const confirmed = Boolean(
                res && (res.following === false || (res.private === true && res.following !== true))
              );
              if (!confirmed) {
                showToast("warn", "尚未确认退出同步，请先从我的片单打开另一部影片");
                return;
              }
              applySyncState(Object.assign({}, res, { following: false }));
              st.sideTab = "list";
              st.listScope = "personal";
              showToast("info", "已切到自己看：你现在只控制自己的播放器，朋友继续看原片");
              renderAll();
            } catch (err) {
              showToast("warn", (err && err.message) || "尚未切换，请从我的片单打开另一部影片或留在房间同看");
            }
          }
          return;
        case "mode-room":
          if (!st.room.active) {
            openDrawer({ type: "create" });
            return;
          }
          await handleAction(st.room.catchup ? "room-catchup" : "room-back");
          return;
        case "room-catchup":
        case "cancel-catchup": {
          const start = act === "room-catchup";
          try {
            const res = await syncCall(start ? "room.catchup" : "room.cancel_catchup",
              start ? { id: st.room.currentItemId } : {});
            applySyncState(res);
            st.view = "player";
            if (!start) showToast("info", "已取消追赶，继续自己看");
            renderAll();
          } catch (err) {
            showToast("warn", err.message || "暂时无法追赶，请稍后重试");
          }
          return;
        }
        case "room-trust": {
          const pending = st.room.untrusted;
          if (!pending || !pending.confirmation || el.dataset.confirm !== pending.confirmation ||
              String(pending.id) !== id || !st.room.following) return;
          el.disabled = true;
          try {
            const res = await syncCall("room.trust", { id: pending.id, host: pending.host,
              confirmation: pending.confirmation });
            applySyncState(res);
            showToast("info", "正在加载房间影片…");
            renderAll();
          } catch (err) {
            el.disabled = false;
            showToast("error", err.message || "请重新确认房间影片");
          }
          return;
        }
        case "room-back":
          try {
            const res = await syncCall("room.back", {});
            applySyncState(Object.assign({ following: true }, res || {}));
            st.view = "player";
            st.sideTab = "room";
            if (!st.room.untrusted && !st.room.failed) showToast("info", "正在跟随房间播放");
            renderAll();
          } catch (err) {
            showToast("error", (err && err.message) || "回到房间失败");
          }
          return;
        case "room-rescan":
          try {
            await syncCall("room.rescan", {});
            showToast("info", "正在重新扫描本地媒体文件夹…");
          } catch (err) {
            showToast("error", (err && err.message) || "重新扫描失败");
          }
          return;
        case "drawer-create":
          openDrawer({ type: "create" });
          return;
        case "drawer-join":
          openDrawer({ type: "join" });
          return;
        case "edit-external":
          openDrawer({ type: "invite", edit: true });
          return;
        case "drawer-invite":
          openDrawer({ type: "invite" });
          return;
        case "copy-invite":
          await copyInviteText(st.room.invite);
          return;
        case "drawer-leave":
          openDrawer({ type: "leave" });
          return;
        case "confirm-leave":
          try {
            await syncCall("room.leave", {});
            applySyncState({ active: false });
            closeDrawer();
            st.sideTab = "list";
            st.listScope = "personal";
            showToast("ok", "已离开房间，你的个人片单已完整保留");
            renderAll();
          } catch (err) {
            showToast("error", (err && err.message) || "离开房间失败");
          }
          return;
        case "room-ready":
          try {
            const nextReady = !st.room.ready;
            await syncCall("room.ready", { ready: nextReady });
            st.room.ready = nextReady;
            renderDeck();
            renderSideBody();
          } catch (err) {
            showToast("error", (err && err.message) || "切换准备状态失败");
          }
          return;
        case "room-osd-chat":
          try {
            const nextOsd = !st.room.osdChat;
            await syncCall("room.osd_chat", { enabled: nextOsd });
            st.room.osdChat = nextOsd;
            renderSideBody();
          } catch (err) {
            showToast("error", (err && err.message) || "切换画面聊天显示失败");
          }
          return;

        // 分享到房间确认流
        case "drawer-share-current":
          openDrawer({
            type: "share",
            item_id: st.currentId || "",
            title: st.playback.title || "当前影片",
            kind: st.playback.kind || "url",
            source: sourceLabel(st.playback),
          });
          return;
        case "drawer-share-item": {
          const item = st.queue.items.find(function (x) { return x.id === id; });
          if (!item) return;
          openDrawer({
            type: "share",
            item_id: item.id,
            title: itemLabel(item),
            kind: item.kind,
            source: sourceLabel(item),
          });
          return;
        }
        case "share-cancel":
          closeDrawer();
          showToast("info", "已取消分享，影片仍仅自己可见");
          return;
        case "share-queue":
        case "share-now": {
          const d = st.drawer;
          if (!d || d.type !== "share") return;
          const playNow = act === "share-now";
          try {
            const res = await syncCall("room.share", { item_id: d.item_id, play_now: playNow });
            applySyncState(Object.assign(playNow ? { following: true } : {}, res || {}));
            closeDrawer();
            st.sideTab = playNow ? "room" : "list";
            st.listScope = "room";
            showToast("ok", playNow ? "已分享到房间并开始一起播放" : "已加入房间片单");
            renderAll();
          } catch (err) {
            showToast("error", (err && err.message) || "分享失败");
          }
          return;
        }
        case "pick-room":
          try {
            const res = await syncCall("room.select", { id: id });
            applySyncState(Object.assign({ following: true }, res || {}));
            st.sideTab = "room";
            renderAll();
          } catch (err) {
            showToast("error", (err && err.message) || "切换房间影片失败");
          }
          return;
        case "rm-room-item":
          try {
            await syncCall("room.remove", { id: id });
            showToast("info", "已从房间片单移除");
          } catch (err) {
            showToast("error", (err && err.message) || "移出房间片单失败");
          }
          return;

        // 插件热开关
        case "enable-sync":
          await togglePlugin("sync", true);
          return;
        case "toggle-plugin": {
          const p = pluginById(id);
          if (!p) return;
          if (id === "sync" && p.enabled && st.room.active) {
            openDrawer({ type: "disable_sync" });
            return;
          }
          await togglePlugin(id, !p.enabled);
          return;
        }
        case "confirm-disable-sync":
          closeDrawer();
          await togglePlugin("sync", false);
          return;

        case "reconnect":
          await loadInitialState();
          return;
      }
    }

    async function togglePlugin(pid, enabled) {
      try {
        const res = await client.request("plugin.toggle", { plugin_id: pid, enabled: enabled });
        if (res && Array.isArray(res.plugins)) {
          st.plugins = res.plugins.slice();
        } else {
          const p = pluginById(pid);
          if (p) p.enabled = enabled;
        }
        if (pid === "sync" && !enabled) {
          applySyncState({ active: false });
          st.listScope = "personal";
        }
        showToast("ok", (enabled ? "已开启" : "已关闭") + "插件：" + ((pluginById(pid) || {}).name || pid));
        renderAll();
      } catch (err) {
        showToast("error", (err && err.message) || "切换插件状态失败");
      }
    }

    // -------------------------------------------------------- 事件代理与键盘焦点保护
    function onRootClick(e) {
      const target = e.target.closest("[data-act]");
      if (!target || !root.contains(target)) return;
      handleAction(target.dataset.act, target);
    }

    function onKeyDown(e) {
      if (destroyed || e.defaultPrevented || e.isComposing) return;
      if (e.key === "Escape" && st.drawer) {
        closeDrawer();
        return;
      }
      // 严守键盘焦点红线：输入框 / 文本域 / 下拉框 / 按钮聚焦时，空格与方向键绝不控制播放
      const active = document.activeElement;
      if (active && active.matches("input:not(#yqk-seek), textarea, select, [contenteditable='true']")) {
        return;
      }
      if (e.ctrlKey || e.altKey || e.metaKey || st.view !== "player" || st.drawer) return;

      if (tools.key(e)) return;
      if (e.key === " ") {
        if (active && active.tagName === "BUTTON") return;
        e.preventDefault();
        handleAction("ctrl-toggle");
      } else if (e.key === "f" || e.key === "F") {
        e.preventDefault();
        if (!e.repeat) handleAction("ctrl-fullscreen");
      }
    }

    root.addEventListener("click", onRootClick);
    document.addEventListener("keydown", onKeyDown);

    // -------------------------------------------------------- 启动：先订阅，再 hello
    unsubEvents = client.onEvent(handleEvent);
    renderAll();
    loadInitialState();

    return {
      unmount: function () {
        destroyed = true;
        tools.destroy();
        clearTimeout(toastTimer);
        root.removeEventListener("click", onRootClick);
        document.removeEventListener("keydown", onKeyDown);
        window.removeEventListener("pointerup", endSeekDrag);
        window.removeEventListener("mouseup", endSeekDrag);
        window.removeEventListener("pointercancel", endSeekDrag);
        if (typeof unsubEvents === "function") unsubEvents();
        root.innerHTML = "";
      },
      refresh: loadInitialState,
      closeDrawer: closeDrawer,
      getState: function () { return st; },
    };
  }

  global.YqkUI = { mount: mount };
})(window);
