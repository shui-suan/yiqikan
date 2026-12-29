/* ============================================================================
 * 一起看（Yiqikan）桌面主界面（ui.js · Test14）
 * ----------------------------------------------------------------------------
 * 导出：window.YqkUI.mount(root, client) ->
 *       { unmount, refresh, closeDrawer, getState, setTheme, openBrowse, openPlayer }
 *
 * 核心原则（详见 desktop/app/ui/README.md）：
 * 1. 浏览界面、播放状态、房间状态相互独立：切视图绝不暂停或改写房间进度；
 * 2. 未加载影片时不呈现黑屏与灰掉的播控栏，左主区自动作为单人首页或房间大厅；
 * 3. 房间入口在顶栏，窄窗下方可打开文件、粘贴或加入片单；
 * 4. 聊天区复用同一节点，切换大厅和放映时保留聊天草稿与焦点；
 * 5. 零模拟数据、零硬编码本机路径；保留全部稳定 DOM ID 供 client.js / controls.js 挂接。
 * ========================================================================== */
(function (global) {
  "use strict";

  const SPEEDS = [0.75, 1, 1.25, 1.5, 2];
  const QUEUE_PAGE_LIMIT = 50;
  const SEEK_STEPS = [3, 5, 10, 15];
  const THEME_MODES = ["auto", "light", "dark"];
  const THEME_LABELS = { auto: "外观：自动（播片压暗）", light: "外观：浅色", dark: "外观：深色" };
  const END_MODES = ["stay", "compact", "next"];
  const FOLLOW_MODES = ["ready", "always", "manual"];

  function readStoredPrefs(client) {
    if (client && typeof client.preferences === "function") {
      try {
        const p = client.preferences();
        if (p && typeof p === "object") {
          return {
            end: END_MODES.indexOf(p.end) >= 0 ? p.end : "stay",
            follow: FOLLOW_MODES.indexOf(p.follow) >= 0 ? p.follow : "ready",
          };
        }
      } catch (e) {}
    }
    let end = "stay", follow = "ready";
    try {
      const e = global.localStorage.getItem("yqk.end");
      const f = global.localStorage.getItem("yqk.follow");
      if (END_MODES.indexOf(e) >= 0) end = e;
      if (FOLLOW_MODES.indexOf(f) >= 0) follow = f;
    } catch (e2) {}
    return { end: end, follow: follow };
  }

  function normalizeTrashPage(raw) {
    const obj = raw && typeof raw === "object" ? raw : {};
    const items = Array.isArray(obj.items) ? obj.items.slice() : [];
    const total = typeof obj.total === "number" ? obj.total : items.length;
    return { items, total, rev: obj.rev ?? null, offset: obj.offset ?? 0 };
  }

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
    if (item.kind === "file") return "本地";
    const hint = String(item.host || item.source_hint || "").toLowerCase();
    if (hint.indexOf("bili") >= 0) return "B站";
    if (hint.indexOf("you") >= 0) return "YouTube";
    return item.host ? String(item.host) : (item.kind === "url" ? "在线" : "");
  }

  // 本机显示名只用在自己看得到的播放界面。分享和散场小票仍读原来的 title。
  const playbackLabel = pb => pb.local_title || pb.title || "";

  /** 旧宿主和房间可能只给代号。列表露出前四位，悬停时显示完整代号。 */
  const alias = name => /^#[0-9a-f]{16}$/.test(name) ? "本机影片 " + name.slice(0, 5) : name;

  function itemLabel(item) {
    if (!item) return "未命名影片";
    const title = alias(item.title || item.label || item.name);
    if (title && !/^https?:\/\//i.test(title)) return title;
    return item.host || extractHost(item.uri || title) || "未命名影片";
  }

  function trashLabel(item) {
    if (!item) return "未命名影片";
    return alias(item.title || item.label || item.name) || "未命名影片";
  }

  function extractHost(urlText) {
    try {
      return new URL(String(urlText || "")).hostname.toLowerCase();
    } catch (e) {
      return "";
    }
  }

  function normalizeQueuePage(raw) {
    if (Array.isArray(raw)) {
      return {
        rev: null,
        total: raw.length,
        offset: 0,
        limit: QUEUE_PAGE_LIMIT,
        has_more: false,
        items: raw.slice(),
      };
    }
    const obj = raw && typeof raw === "object" ? raw : {};
    const items = Array.isArray(obj.items) ? obj.items.slice() : [];
    const total = typeof obj.total === "number" ? obj.total : items.length;
    const offset = typeof obj.offset === "number" ? obj.offset : 0;
    const limit = typeof obj.limit === "number" ? obj.limit : QUEUE_PAGE_LIMIT;
    const hasMore = typeof obj.has_more === "boolean" ? obj.has_more : offset + items.length < total;
    return { rev: obj.rev ?? null, total: total, offset: offset, limit: limit, has_more: hasMore, items: items,
      waiting_sample: obj.waiting_sample, warning: typeof obj.warning === "string" ? obj.warning : "" };
  }

  // 后台补名随首页一起送来。只有版本连续、首页顺序没变，才可留下已加载的后几页。
  function keepTitlePages(page, rows, total, rev) {
    const update = page?.title_update;
    if (!update || update.id == null || typeof update.title !== "string" || !update.title ||
        !Number.isSafeInteger(rev) || (page.rev !== rev && page.rev !== rev + 1) ||
        page.offset !== 0 || page.total !== total || !page.items?.length || page.items.length >= rows.length ||
        page.items.some((it, i) => String(it.id) !== String(rows[i].id))) return page;
    const items = page.items.concat(rows.slice(page.items.length));
    const i = items.findIndex(it => String(it.id) === String(update.id));
    if (i >= page.items.length && items[i].kind === "url") {
      items[i] = { ...items[i], title: update.title };
      if ("label" in items[i]) items[i].label = update.title;
    }
    return { ...page, items, has_more: items.length < total };
  }

  function normalizeHistoryState(raw) {
    const enabled = raw && typeof raw === "object" && typeof raw.enabled === "boolean" ? raw.enabled : true;
    const arr = Array.isArray(raw) ? raw : (raw && Array.isArray(raw.items) ? raw.items : []);
    const items = arr
      .filter(function (x) { return x && typeof x === "object" && (x.id || x.item_id || x.title); })
      .map(function (x) {
        return {
          id: String(x.id || x.item_id || ""),
          item_id: x.item_id ? String(x.item_id) : "",
          title: String(x.title || x.name || "未命名影片"),
          kind: x.kind || "",
          host: x.host || "",
          source_hint: x.source_hint || x.host || "",
          pos: typeof x.pos === "number" && x.pos >= 0 ? x.pos : 0,
          dur: typeof x.dur === "number" && x.dur > 0 ? x.dur : 0,
          updated: x.updated || x.updated_at || 0,
          done: Boolean(x.done),
        };
      });
    return { enabled: enabled, items: items };
  }

  function readStoredTheme() {
    try {
      const saved = global.localStorage.getItem("yqk-theme");
      if (THEME_MODES.indexOf(saved) >= 0) return saved;
    } catch (e) {}
    return "auto";
  }

  function readInitialRole(client) {
    const allowed = ["combined", "player", "panel"];
    try {
      const sp = new URLSearchParams(global.location && global.location.search ? global.location.search : "");
      const qRole = sp.get("role");
      if (allowed.indexOf(qRole) >= 0) return qRole;
    } catch (e) {}
    if (client && allowed.indexOf(client.role) >= 0) return client.role;
    return "combined";
  }

  function createEmptyState(client) {
    const role = readInitialRole(client);
    return {
      connected: false,
      connectionError: "",
      role: role,            // "combined" | "player" | "panel"
      docked: "right",       // "right" | "left" | "none"
      playerVisible: null, // 等宿主确认显隐，旧版和预览页继续照常绘制
      panelVisible: true,
      playerExpanded: false,
      playedOpen: { room: false, personal: false },
      prefs: { ...readStoredPrefs(client), seek_step: 5, rewind_seen: false, ready: false },
      updates: null,
      components: false,                                   // 宿主管不管组件下载。旧宿主没有这个字段
      view: role === "player" ? "player" : "home", // "home"（选片/房间大厅） | "player"（大画面放映）
      theme: readStoredTheme(),
      sideTab: "room",       // "room" | "list"
      listScope: "personal", // "personal" | "room"
      folded: true,
      userFolded: false,
      historyExpanded: false,
      fullscreen: false,
      maximized: false,
      wide: false,
      pip: false,
      locked: false,
      sleep: null,           // 睡前定时，后端给的完整状态
      drawer: null,          // null | { type: "open"|"url"|"trust"|"create"|"join"|"invite"|"share"|"leave"|"disable_sync"|"plugins"|"settings"|"trash", ... }
      toast: null,
      loadingLabel: "",
      lastLoadError: "",
      draggingSeek: false,
      dragPos: 0,
      draggingPublicSeek: false,
      dragPublicPos: 0,
      currentId: null,
      queue: normalizeQueuePage(null),
      trash: {
        scope: "personal",
        personal: { items: [], total: 0 },
        room: { items: [], total: 0 },
        confirmClear: false,
      },
      historyEnabled: true,
      history: [],
      plugins: [],
      playback: {
        loaded: false,
        loading: false,
        ready: true,
        has_video: true,
        title: "",
        local_title: "",
        kind: "",
        source_hint: "",
        paused: true,
        pos: 0,
        dur: 0,
        rate: 1.0,
        buffering: false,
        sub_visible: true,
        item_id: null,
        volume: 100,
        muted: false,
        brightness: 0,
        height: null,
        vid: null,
      },
      room: {
        active: false,
        connecting: false,
        waiting: false,
        loading: false,
        title: "",
        following: false,
        controlMode: "free", // "free" | "host"
        isHost: false,
        canControl: true,
        owner: "",
        trashCount: 0,
        name: "",
        me: "",
        invite: "",
        transport: "",
        hosting: false,
        mapping: null,
        ready: false,
        osdChat: true,
        hall: false,           // 房间服务器会不会转发动作和形象
        art: false,            // 房间支持按需取得自定义像素图
        latencyMs: null,
        syncText: "",
        missingFile: "",
        missingId: null,          // 缺的那一条能不能自己选文件顶上，能就是它的编号
        canPick: false, substitute: false, offered: false,
        canAlign: false, sourceOffset: 0,
        untrusted: null,
        failed: null,
        currentItemId: null,
        catchup: null,
        replay: false,
        boost: false,
        clock: null,
        members: [],
        playlist: [],
        playlistTotal: 0,
        playlistRev: null,
        chat: [],
      },
    };
  }

  function mount(root, client) {
    if (!root) throw new Error("YqkUI.mount 需要有效的 root 元素");
    if (!client || typeof client.request !== "function" || typeof client.onEvent !== "function") {
      throw new Error("YqkUI.mount 需要提供包含 request 和 onEvent 的 client");
    }

    const icons = global.YqkIcons;
    const icon = icons.icon;
    const logo = icons.logo;
    const avatar = icons.avatar, presenceOf = global.YqkPresence;
    /** 房间里正在放的是不是网上的片子：卡在开头时，网上的叫解析，本机的叫打开。 */
    const roomOnline = () => (st.room.playlist || []).find(it => String(it.id) === String(st.room.currentItemId))?.kind === "url";

    const motion = global.YqkMotion || {
      off: () => true, enter() {}, pop() {}, collapse() { return null; }, swap(box, change) { change(); }
    };

    const st = createEmptyState(client);
    let destroyed = false;
    let toastTimer = null;
    // Keep the signed URL in a short-lived closure, never on the toast, DOM or disk.
    let retryOpen = null;
    let loadAttempt = 0;
    let drawerKey = "";
    let drawerKind = "";
    let sideTabShown = "";
    let navHtml = "";
    const trashSeen = {};
    let marketView = null;
    let vaultView = null;
    let libraryView = null, seriesView = null, ballotView = null, bingoView = null, updateView = null, groupNames = [];
    const ability = name => st.player?.capabilities?.[name] === true;            // 旧宿主没写的当作没有
    const findButton = global.YqkLibrary ?
      '<button type="button" class="yqk-btn quiet icon sm" data-act="drawer-library" aria-label="搜索和筛选我的片单" title="搜索和筛选我的片单 (Ctrl+F)">' + icon("search", 15) + '</button>' : "";
    let headerContent = "";
    let landingHtml = "";
    let membersHtml = "";
    let listRender = null;
    let sideListHtml = "";
    let chatMounted = false;
    let chatDraft = "";
    let displayedChat = null;
    let unread = 0;
    let chatSession = 0;
    let unsubEvents = null;
    let historyRevision = 0;
    let readyTimeout = null;
    let endTimer, panelPinned = false;
    let readyTimedOut = false;
    let flipGhost = null;
    let flipTimer = null;
    let flipSeq = 0;
    let dragBackdrop = null;
    let dragBackdropSeq = 0;
    let snapTimer = null;
    let tabHoverTimer = null;
    let tabHoverScope = "";
    let dropState = { active: false, side: "", scope: "personal", index: undefined };
    let dropRenderKey = "";
    let internalDrag = null;

    // -------------------------------------------------------- 一次性稳定骨架
    // 单一空间结构：#yqk-landing、#video-slot、#yqk-deck 同在左主舞台 #yqk-stage 内，
    // #yqk-side 在窄窗下方和放映右侧切换，两种布局共用同一聊天框和 #video-slot。
    root.innerHTML =
      '<div class="yqk-shell folded" id="yqk-shell">' +
        '<header class="yqk-header" id="yqk-header"></header>' +
        '<main class="yqk-main" id="yqk-main">' +
          '<section class="yqk-stage" id="yqk-stage">' +
            '<section class="yqk-landing" id="yqk-landing"></section>' +
            '<div id="video-slot" aria-label="视频播放区域" hidden></div>' +
            '<button type="button" class="yqk-dock-ear yqk-side-ear" id="yqk-side-ear" data-act="toggle-fold" data-float="ear" hidden></button>' +
            '<div class="yqk-drop-zone" id="yqk-drop-zone" data-video-hole hidden></div>' +
            '<div class="yqk-deck" id="yqk-deck" hidden></div>' +
          '</section>' +
          '<aside class="yqk-side" id="yqk-side">' +
            '<nav class="yqk-nav" id="yqk-nav"></nav>' +
            '<section class="yqk-drawer" id="yqk-drawer" hidden></section>' +
            '<div id="yqk-notices">' +
              '<div class="yqk-stage-banner" id="yqk-stage-banner" data-video-hole hidden></div>' +
              '<div class="yqk-toast-bar" id="yqk-toast" role="status" data-video-hole hidden></div>' +
            '</div>' +
            '<div class="yqk-side-body" id="yqk-side-body"></div>' +
          '</aside>' +
        '</main>' +
        '<footer id="yqk-quick" hidden></footer>' +
        '<button type="button" class="yqk-dock-ear" id="yqk-dock-ear" data-act="toggle-player-win" hidden></button>' +
        '<div class="yqk-trash-drop" id="yqk-trash-drop" data-video-hole hidden>' +
          icon("trash", 16) + '<span>拖到这里移入回收站</span>' +
        '</div>' +
      '</div>';
    const quick = root.querySelector("#yqk-quick");
    const elDockEar = root.querySelector("#yqk-dock-ear");
    const elSideEar = root.querySelector("#yqk-side-ear");
    const elTrashDrop = root.querySelector("#yqk-trash-drop");

    const elShell = root.querySelector("#yqk-shell");
    const elHeader = root.querySelector("#yqk-header");
    const notices = root.querySelector("#yqk-notices");
    const elToast = root.querySelector("#yqk-toast");
    const elMain = root.querySelector("#yqk-main");
    const elStage = root.querySelector("#yqk-stage");
    const elStageBanner = root.querySelector("#yqk-stage-banner");
    const elLanding = root.querySelector("#yqk-landing");
    const elVideoSlot = root.querySelector("#video-slot");
    const elDropZone = root.querySelector("#yqk-drop-zone");
    const elDeck = root.querySelector("#yqk-deck");
    const elSide = root.querySelector("#yqk-side");
    const elNav = root.querySelector("#yqk-nav");
    const elDrawer = root.querySelector("#yqk-drawer");
    const elSideBody = root.querySelector("#yqk-side-body");

    // -------------------------------------------------------- 精简播控栏稳定 DOM（绝不重建 #yqk-seek）
    elDeck.innerHTML =
      '<div class="yqk-titleline">' +
        '<div class="yqk-movie-meta">' +
          '<button type="button" class="yqk-btn quiet sm yqk-open" data-act="drawer-open" title="添加或打开影片">' +
            icon("plus", 15) + '<span>打开影片</span></button>' +
          '<span class="yqk-movie-title" id="yqk-deck-title"></span>' +
          '<span class="yqk-tag warn" id="yqk-deck-buf" hidden>缓冲中</span>' +
        '</div>' +
        '<div id="yqk-deck-right" data-hall-hole style="display:flex;align-items:center;gap:8px;flex:none;"></div>' +
      '</div>' +
      '<div class="yqk-seek-stack" data-hall-hole>' +
        '<div class="yqk-seek-public-row" id="yqk-seek-public-row" hidden>' +
          '<input type="range" id="yqk-seek-public" class="yqk-range" min="0" max="100" step="1" value="0" style="--v:0%" aria-label="房间公共进度">' +
        '</div>' +
        '<div class="yqk-seek-wrap">' +
          '<div class="yqk-seek-track-box">' +
            '<input type="range" id="yqk-seek" class="yqk-range" min="0" max="100" step="1" value="0" style="--v:0%" disabled aria-label="播放进度">' +
            '<span id="yqk-seek-room" hidden></span>' +
          '</div>' +
        '</div>' +
        '<i class="yqk-live-line" aria-hidden="true"></i>' +
      '</div>' +
      '<div class="yqk-transport">' +
        '<div class="yqk-play-group" data-hall-hole>' +
          '<button type="button" class="yqk-btn icon" id="yqk-btn-toggle" data-act="ctrl-toggle" title="播放 / 暂停（空格）" disabled>' + icon("play", 20) + '</button>' +
          '<button type="button" class="yqk-btn icon" id="yqk-btn-back10" data-act="ctrl-back10" title="后退 5 秒（←）" aria-label="后退 5 秒" disabled>' + icon("b5", 19) + '</button>' +
          '<button type="button" class="yqk-btn icon" id="yqk-btn-fwd10" data-act="ctrl-fwd10" title="前进 5 秒（→）" aria-label="前进 5 秒" disabled>' + icon("f5", 19) + '</button>' +
          '<button type="button" class="yqk-btn quiet sm" id="yqk-btn-next" data-tool="next" hidden>' + icon("next", 16) + '<span>下一集</span></button>' +
          '<span class="yqk-stamp yqk-num"><strong id="yqk-time-cur">--:--</strong> / <span id="yqk-time-dur">--:--</span>' +
            '<span id="yqk-time-room" hidden></span></span>' +
          '<span class="yqk-live" id="yqk-live" role="status" hidden><i></i><b></b></span>' +
          '<button type="button" class="yqk-btn quiet sm" id="yqk-btn-live" data-act="ctrl-live" hidden></button>' +
        '</div>' +
        '<div class="yqk-play-group" data-hall-hole>' +
          '<button type="button" class="yqk-btn quiet sm yqk-num" id="yqk-btn-rate" data-act="ctrl-rate" title="选择播放速度" disabled>1×</button>' +
          '<button type="button" class="yqk-btn icon" id="yqk-btn-sub" data-act="ctrl-sub" title="弹幕设置" hidden><span class="yqk-han">弹</span></button>' +
          (client.hall ? '<button type="button" class="yqk-btn icon" id="yqk-btn-hall" data-tool="hall" aria-label="放映厅" title="放映厅：和朋友坐在一起看（H 换座位）">' + icon("seat", 19) + '</button>' : "") +
          '<button type="button" class="yqk-btn icon" id="yqk-btn-fs" data-act="ctrl-fullscreen" title="全屏（F）">' + icon("full", 18) + '</button>' +
        '</div>' +
      '</div>';

    const elDeckTitle = elDeck.querySelector("#yqk-deck-title");
    const elDeckBuf = elDeck.querySelector("#yqk-deck-buf");
    const elDeckRight = elDeck.querySelector("#yqk-deck-right");
    const elSeekPublicRow = elDeck.querySelector("#yqk-seek-public-row");
    const elSeekPublic = elDeck.querySelector("#yqk-seek-public");
    const elSeek = elDeck.querySelector("#yqk-seek");
    const elBtnToggle = elDeck.querySelector("#yqk-btn-toggle");
    const elBtnBack10 = elDeck.querySelector("#yqk-btn-back10");
    const elBtnFwd10 = elDeck.querySelector("#yqk-btn-fwd10");
    const elTimeCur = elDeck.querySelector("#yqk-time-cur");
    const elTimeDur = elDeck.querySelector("#yqk-time-dur");
    const elSeekRoom = elDeck.querySelector("#yqk-seek-room");
    const elTimeRoom = elDeck.querySelector("#yqk-time-room");
    const elBtnRate = elDeck.querySelector("#yqk-btn-rate");
    const elLive = elDeck.querySelector("#yqk-live");
    const elBtnLive = elDeck.querySelector("#yqk-btn-live");
    const elBtnSub = elDeck.querySelector("#yqk-btn-sub");
    const elBtnFs = elDeck.querySelector("#yqk-btn-fs");
    let lastDeckRightKey = "";
    let lastTogglePaused = null;
    let lastFsState = null;
    let lastBuffer = "";
    let liveKept = false, rejoin = null;                    // 直播之后还在加载，仍按直播显示；rejoin 是自己点的那一次重连
    let lastDockEarKey = "";
    let lastSideEarKey = "";

    let hall = null;
    const engine = global.YqkEngine
      ? global.YqkEngine.create({ st, client, icon, esc, showToast, redraw() { if (st.drawer?.type === "settings") renderDrawer(true); } })
      : { can: () => true, name: () => "mpv", lacks: () => "", load() {}, pick() {}, decode() {}, section: () => "", companion: () => false };
    const langs = global.YqkLangs?.create({ st, client, esc, showToast, redraw() { if (st.drawer?.type === "settings") renderDrawer(true); } });
    const tools = global.YqkControls
      ? global.YqkControls.mount(elShell, st, client, { icon, showToast, dropToast, togglePlugin, handleAction, controlGuard, updateSideButton: renderSideEar, redrawMini: () => renderLanding(), fmtTime, hall: () => hall })
      : { update: function () {}, event: function () {}, key: function () { return false; }, toggleSide: function () { return false; }, show: function () {}, destroy: function () {} };

    const organizer = global.YqkOrganize.create({ st, client, esc, icon, syncCall, showToast, dropToast,
      openDrawer, closeDrawer, renderDrawer, fetchTrashQuietly, itemLabel, playPersonal: requestQueueSelect,
      playRoom: id => handleAction("pick-room", { dataset: { id } }) });
    const footprints = global.YqkFootprints?.create({ st, input: elSeek, marks: tools.marks, replay: tools.replay });

    // 悬停时说清楚松手会跳到哪、影响谁。
    const bar = global.YqkSeekbar ? global.YqkSeekbar.mount({
      shell: elShell, stack: elDeck.querySelector(".yqk-seek-stack"), tracks: [elSeek, elSeekPublic],
      notifyLayout,
      preview: {
        entry() {
          const pb = st.playback;
          if (!st.connected || !showPlayerStage() || st.playerVisible === false || st.locked || st.pip ||
              st.drawer || document.hidden || !pb.loaded || !pb.ready || !pb.has_video || pb.buffering ||
              pb.loading || pb.replacing || !Number.isFinite(pb.dur) || pb.dur <= 0) return null;
          return Number.isSafeInteger(pb.entry) ? pb.entry : null;
        },
        duration: () => st.playback.dur,
        request: (entry, pos) => client.request("playback.preview", { entry, pos })
      },
      marker: (el, at, width) => el === elSeek && (seekGesture ? seekGesture.hit : footprints?.near(at, width)),
      time(el, sec, e, hit) {
        if (!st.room.active) return fmtTime(sec);
        const mine = el === elSeek && (hit || isPrivateInRoom() || !canControlRoom() || (st.draggingSeek ? seekGesture?.personal : e.shiftKey));
        return fmtTime(sec) + (mine ? " · 仅自己" : " · 全房间");
      },
      note: (el, at) => tools.chapters?.near(at) || ""
    }) : { follow() {}, hold() {}, drag() {}, release() {}, state() {}, hide() {}, apply() {}, destroy() {} };

    // 后排把片名和同步信号搬到顶栏。复用原控件（包括评论入口），离座时原样放回。
    const titleLine = elDeck.querySelector(".yqk-titleline");
    const movieMeta = titleLine.querySelector(".yqk-movie-meta");
    const plates = elDeck.querySelectorAll(".yqk-play-group,.yqk-seek-stack");
    let rearSeats = false, low = false;
    function placeTitle() {
      const top = rearSeats && showPlayerStage();
      const topStatus = top && (low || !!elDeckRight.querySelector(".yqk-sync-pill"));
      if (top && movieMeta.parentNode !== elHeader) elHeader.insertBefore(movieMeta, elHeader.lastElementChild);
      if (!top && movieMeta.parentNode !== titleLine) titleLine.prepend(movieMeta);
      if (topStatus && elDeckRight.parentNode !== elHeader) elHeader.insertBefore(elDeckRight, elHeader.lastElementChild);
      if (!topStatus && elDeckRight.parentNode !== titleLine) titleLine.append(elDeckRight);
      elDeckRight.toggleAttribute("data-hall-hole", !topStatus);
      elDeckRight.toggleAttribute("data-video-hole", top && !topStatus);
    }
    const seating = new MutationObserver(() => {
      const next = elShell.classList.contains("hall-room");
      const short = next && elShell.classList.contains("hall-low");
      if (next === rearSeats && short === low) return;
      if (next !== rearSeats) {
        bar.hide();
        // 高处的按钮牌可能与原生视频相交，透明舞台和 mpv 需要分别让出点击区域。
        for (const part of plates) part.toggleAttribute("data-video-hole", next);
      }
      rearSeats = next;
      low = short;
      placeTitle();
      notifyLayout();
    });
    if (client.hall) seating.observe(elShell, { attributes: true, attributeFilter: ["class"] });

    function notifyLayout() {
      elShell.dispatchEvent(new Event("yqk-layout", { bubbles: true }));
    }

    function prefersReducedMotion() {
      try {
        return Boolean(global.matchMedia && global.matchMedia("(prefers-reduced-motion: reduce)").matches);
      } catch (e) {
        return false;
      }
    }

    // -------------------------------------------------------- 第二阶段：截帧平滑过渡（大画面 ↔ 小窗）
    function cancelTransition() {
      ++flipSeq;
      clearTimeout(flipTimer);
      if (!flipGhost) return;
      flipGhost.remove();
      flipGhost = null;
      if (client.setVideoCover) client.setVideoCover(false);
    }

    async function requestSnapshot() {
      const snap = await Promise.race([
        client.request("window.snapshot", { max_width: 960 }).catch(() => null),
        new Promise(resolve => setTimeout(resolve, 80)),
      ]);
      return snap && /^data:image\/jpeg;base64,/.test(snap.url) ? snap : null;
    }

    function clearDragBackdrop() {
      ++dragBackdropSeq;
      if (dragBackdrop) dragBackdrop.remove();
      dragBackdrop = null;
    }

    async function showDragBackdrop() {
      clearDragBackdrop();
      if (elVideoSlot.hidden || !st.playback.loaded || !st.playback.has_video) return;
      const seq = dragBackdropSeq;
      const snap = await requestSnapshot();
      if (!snap || destroyed || seq !== dragBackdropSeq || !dropState.active) return;
      // 跟分裂区放在同一层级，避免图片遮挡投放按钮或触发首帧遮盖。
      const img = document.createElement("img");
      img.alt = "";
      img.src = snap.url;
      img.className = "yqk-drag-backdrop";
      for (const name of ["Left", "Top", "Width", "Height"]) {
        img.style[name.toLowerCase()] = elVideoSlot["offset" + name] + "px";
      }
      elVideoSlot.after(img);
      dragBackdrop = img;
    }

    // -------------------------------------------------------- 中键拆解：主要界面悬成卡片，点一张切过去
    // 抽屉各属于哪个界面。双窗口时这些界面都开在面板里。
    const PAGE_OF = { plugins: "market", settings: "settings", trash: "trash", open: "add", url: "link",
      join: "room", create: "room", invite: "invite", library: "search", series: "link", ballot: "room", bingo: "room" };
    const WITHIN = { link: "add", invite: "room", search: "list" };

    function screenNow() {
      const form = PAGE_OF[st.drawer?.type];
      if (form) return form;
      if (showPlayerStage()) return "player";
      if (st.room.active) return st.listScope === "room" ? "room" : "list";
      return st.historyExpanded && st.historyEnabled && st.history.length ? "history" : "list";
    }

    /** 所有能摆成卡片的界面。extra 是默认不摆的；when 说明现在为什么没有它，只在自定义时列出。 */
    function listScreens() {
      const pb = st.playback, room = st.room, now = screenNow();
      const all = [], beside = st.docked === "none" ? "" : st.docked === "left" ? "left" : "right";
      const add = (id, name, title, note, more) => all.push(Object.assign({ id, icon: name, title, note, here: id === now || id === WITHIN[now],
        // 双窗口时，放映窗只有放映，其余都在面板里。side 是另一扇窗口所在的方向。
        side: st.role === "player" && id !== "player" ? beside
          : st.role === "panel" && id === "player" ? (beside && (beside === "left" ? "right" : "left")) : undefined }, more));
      if (!st.companion) add("player", "cinema", st.role === "combined" ? "大画面" : "放映窗", pb.loaded ? playbackLabel(pb) || "正在播放" : "还没有影片",
        pb.loaded ? { still: true, lines: [pb.live ? playedText() : (pb.paused ? "已暂停 · " : "") + playedText()],
          pct: pb.dur > 0 ? Math.min(100, pb.pos / pb.dur * 100) : 0 }
          : st.role === "combined" && !hasStageMedia() ? { when: "有影片时出现" } : null);
      const names = (items, tail) => items.slice(0, 3).map(it => itemLabel(it) + (tail ? tail(it) : ""));
      const fresh = st.queue.items.filter(it => !it.played);
      add("list", "list", "我的片单", st.queue.total ? st.queue.total + " 部" : "还是空的",
        { lines: names(fresh.length ? fresh : st.queue.items) });
      if (room.active) {
        const said = room.chat.filter(m => m && m.name && m.text).slice(-1)[0];
        add("room", "users", room.name || "放映室", room.members.length + " 人在房间",
          { faces: room.members.map(m => m.name), lines: said ? [said.name + "：" + said.text] : [] });
      } else {
        add("room", "users", "房间", "加入或创建", isPluginEnabled("sync") || !st.plugins.length
          ? { lines: ["和朋友同步看"] } : { when: "启用同看后出现" });
      }
      add("history", "history", "最近看过", "仅存本机", !room.active && st.historyEnabled && st.history.length
        ? { lines: names(st.history, h => h.done ? "" : " · " + fmtTime(h.pos)) }
        : { when: room.active ? "不在房间时出现" : "有记录后出现" });
      if (ability("diary")) add("diary", "ticket", "票夹", "和朋友看过的每一晚", { extra: true, lines: ["只存在这台电脑"] });
      add("add", "plus", "添加影片", "本地文件或链接", { lines: ["也可以直接拖进窗口"] });
      const on = st.plugins.filter(p => p.enabled);
      add("market", "plug", "插件市场", on.length ? "已启用 " + on.length + " 个内置插件" : "", { lines: on.slice(0, 3).map(p => p.name || p.plugin_id) });
      add("trash", "trash", "回收站", st.trash.personal.total ? st.trash.personal.total + " 项" : "是空的",
        { lines: st.trash.personal.total ? names(st.trash.personal.items) : ["移出片单的影片会留在这里"] });
      add("settings", "settings", "偏好设置", THEME_LABELS[st.theme], { lines: ["播完行为、窗口位置"] });
      if (global.YqkLibrary) add("search", "search", "搜索片单", "片名、来源、看没看过", { extra: true, lines: ["Ctrl+F 也能打开"] });
      add("link", "link", "粘贴链接", "网页或直链", { extra: true, lines: ["B 站等视频网址"] });
      add("invite", "adduser", "邀请朋友", "复制邀请给朋友", room.active ? { extra: true } : { extra: true, when: "进房间后出现" });
      return all;
    }

    async function openScreen(id) {
      if (st.role === "player") {
        if (id === "player") return;
        try { await client.request("window.go", { to: id }); }
        catch (err) { showToast("error", (err && err.message) || "没有切换过去"); }
        return;
      }
      // 双窗只唤起另一扇窗，面板上的编辑内容原样保留。
      if (id === "player" && st.role === "panel") return handleAction("go-player");
      // 确认保存或放弃后继续完整的跳转，不能只记住“关闭市场”这一步。
      if (id !== "market" && marketView && marketView.guardLeave(() => openScreen(id))) return;
      if (id === "player") {
        if (st.drawer) closeDrawer();
        return handleAction("go-player");
      }
      if (id === "diary") { if (st.drawer) await handleAction("drawer-close"); return st.drawer ? undefined : diary?.open(); }
      if (id === "invite" && !st.room.active) id = "room";
      const form = { market: ["plugins", "drawer-plugins"], settings: ["settings", "drawer-settings"],
        trash: ["trash", "drawer-trash"], add: ["open", "drawer-open"], link: ["url", "drawer-url"],
        invite: ["invite", "drawer-invite"], search: ["library", "drawer-library"] }[id];
      if (form) {
        if (st.drawer?.type !== form[0]) await handleAction(form[1]);
        return windowResize;
      }
      if (st.drawer && screenNow() !== id) await handleAction("drawer-close");
      if (st.drawer) return;                                // 插件设置还没保存，先让人确认
      if (id === "room" && !st.room.active) await handleAction("drawer-room");
      else if (id === "room" && showPlayerStage()) {
        st.sideTab = "room";
        st.userFolded = false;
        renderAll();
      } else {
        if (showPlayerStage()) await handleAction("go-home");
        st.listScope = id === "room" ? "room" : "personal";
        const past = id === "history";
        if (past !== st.historyExpanded && (past || !st.room.active)) {
          st.historyExpanded = past;
          if (past) fetchHistoryQuietly(50);
        }
        renderAll();
      }
      return windowResize;
    }

    const boom = global.YqkExplode ? global.YqkExplode.mount({ shell: elShell, slot: elVideoSlot, st, client, motion, icon, avatar,
      snapshot: requestSnapshot, screens: listScreens, go: openScreen,
      changed: () => { if (st.drawer?.type === "settings") renderDrawer(true); },
      cover: on => hall?.hide(on),
    }) : { active: false, toggle() {}, abort() {}, destroy() {} };

    const foley = global.YqkFoley.create({ st, shell: elShell, icon, save: savePreferences });
    // 放映厅：画面上坐着的小人。client.hall 说明有没有盖在画面上的透明层，没说就不开。
    if (client.hall && global.YqkHall) hall = global.YqkHall.mount({ restMenu: () => rest.markup("hall"), foley, shell: elShell, stage: elStage, slot: elVideoSlot, deck: elDeck, st, client, showToast,
      call: syncCall, snapshot: requestSnapshot, playing: showPlayerStage, loading: filmLoading, flipping: () => Boolean(flipGhost),
      gesture: p => tools.event("window.gesture", p), openMenu: () => tools.show("hall"),
      openMarket: () => { tools.close(); global.YqkMarket?.open("avatars"); openScreen("market"); }, tonight: () => metro?.tonight() || "", beats: () => pulse?.count || 0, online: roomOnline, covered: () => Boolean(metro?.visible || spot?.visible || social?.visible || diary?.visible), dressed: () => queueMicrotask(() => { metro?.redress(); spot?.redress(); social?.redress(); }) });

    function explodeAt(x, y, edit) {
      if (st.locked && showPlayerStage()) return tools.lockedHint?.();
      if (!dropState.active && !internalDrag && !st.draggingSeek) boom.toggle(x, y, edit);
    }

    let compactByChoice = false;
    async function transitionView(nextView, manual = true) {
      if (st.view === nextView) return;
      clearTimeout(endTimer);
      const canFlip = Boolean(
        !boom.active && st.playback.loaded &&
        st.playback.ready && st.playback.has_video !== false &&
        !elVideoSlot.hidden &&
        !prefersReducedMotion()
      );
      const fromRect = canFlip ? elVideoSlot.getBoundingClientRect() : null;
      const validFrom = fromRect && fromRect.width > 16 && fromRect.height > 16;

      const applyLayout = function () {
        compactByChoice = manual && nextView === "home";
        if (nextView === "home") st.playerExpanded = false;
        st.view = nextView;
        renderAll();
      };

      if (!validFrom) {
        cancelTransition();
        applyLayout();
        return;
      }

      cancelTransition();
      const seq = flipSeq;
      // 只用宿主返回的本影片画面，切片或断线后丢弃迟到的截图。
      const snap = await requestSnapshot();
      if (destroyed || seq !== flipSeq) return;
      if (!snap) {
        applyLayout();
        return;
      }

      const ghost = document.createElement("div");
      ghost.className = "yqk-flip-ghost";
      ghost.setAttribute("data-video-hole", "");
      ghost.style.left = fromRect.left + "px";
      ghost.style.top = fromRect.top + "px";
      ghost.style.width = fromRect.width + "px";
      ghost.style.height = fromRect.height + "px";
      const img = document.createElement("img");
      img.alt = "";
      img.src = snap.url;
      ghost.appendChild(img);
      document.body.appendChild(ghost);
      flipGhost = ghost;

      // 先将画面一次摆到终点并遮盖。只移动网页里的静帧，不逐帧调整原生窗口。
      if (client.setVideoCover) client.setVideoCover(true);
      applyLayout();
      if (windowResize) {
        await windowResize;
        await new Promise(resolve => requestAnimationFrame(resolve));
        if (destroyed || seq !== flipSeq) return;
        if (client.setVideoCover) client.setVideoCover(true);
      }
      const toRect = elVideoSlot.getBoundingClientRect();
      if (toRect.width < 16 || toRect.height < 16) {
        cancelTransition();
        return;
      }
      requestAnimationFrame(function () {
        if (destroyed || seq !== flipSeq) return;
        ghost.style.left = toRect.left + "px";
        ghost.style.top = toRect.top + "px";
        ghost.style.width = toRect.width + "px";
        ghost.style.height = toRect.height + "px";
      });

      flipTimer = setTimeout(async function () {
        if (destroyed || seq !== flipSeq) return;
        if (client.setVideoCover) {
          await Promise.race([client.setVideoCover(false), new Promise(resolve => setTimeout(resolve, 350))]);
        }
        if (destroyed || seq !== flipSeq) return;
        ghost.remove();
        flipGhost = null;
        hall?.update();
      }, 230);
    }

    // -------------------------------------------------------- 拖放分区与列表精准插入线
    function clearDropIndicators(keepTabScope) {
      if (!keepTabScope || tabHoverScope !== keepTabScope) {
        clearTimeout(tabHoverTimer);
        tabHoverTimer = null;
        tabHoverScope = "";
      }
      const marks = root.querySelectorAll(".yqk-insert-before,.yqk-insert-after,.is-drop-target,.is-drop-tab");
      for (let i = 0; i < marks.length; i += 1) {
        marks[i].classList.remove("yqk-insert-before", "yqk-insert-after", "is-drop-target", "is-drop-tab");
      }
      elTrashDrop.classList.remove("is-over");
      root.querySelectorAll(".yqk-trash-btn.is-over").forEach(btn => btn.classList.remove("is-over"));
    }

    function canDropToRoom() {
      return Boolean(st.room.active && !st.room.connecting);
    }

    function findListInsertion(clientX, clientY) {
      // 只取鼠标下实际可见的列表，避免滚出视口的行、遮罩下方的标签截获松手。
      const hit = document.elementFromPoint(clientX, clientY);
      if (!hit || !root.contains(hit)) return null;
      const tab = hit.closest('[data-act="list-room"],[data-act="list-personal"]');
      if (tab) {
        const scope = tab.dataset.act === "list-room" ? "room" : "personal";
        if (scope === "room" && !canDropToRoom()) return null;
        return { scope, tabEl: tab };
      }
      const box = hit.closest("[data-list-scope]");
      if (!box) return null;
      const scope = box.dataset.listScope === "room" ? "room" : "personal";
      if (scope === "room" && !canDropToRoom()) return null;
      const rows = box.querySelectorAll(".yqk-row[data-row-id]");
      if (!rows.length) return { scope, boxEl: box, index: 0 };
      const idxOf = function (rowEl, fallback) {
        const n = Number(rowEl.dataset.origIdx);
        return Number.isInteger(n) && n >= 0 ? n : fallback;
      };
      for (let k = 0; k < rows.length; k += 1) {
        const rr = rows[k].getBoundingClientRect();
        if (clientY < rr.top + rr.height / 2) {
          return { scope, boxEl: box, rowEl: rows[k], position: "before", index: idxOf(rows[k], k) };
        }
      }
      const lastRow = rows[rows.length - 1];
      return { scope, boxEl: box, rowEl: lastRow, position: "after", index: idxOf(lastRow, rows.length - 1) + 1 };
    }

    function paintListInsertion(info) {
      clearDropIndicators(info && info.tabEl ? info.scope : "");
      if (!info) return;
      if (info.tabEl) {
        info.tabEl.classList.add("is-drop-tab");
        if (st.listScope !== info.scope && tabHoverScope !== info.scope) {
          tabHoverScope = info.scope;
          tabHoverTimer = setTimeout(function () {
            if ((internalDrag || dropState.active) && tabHoverScope === info.scope) {
              st.listScope = info.scope;
              renderLanding();
              renderSideBody();
            }
          }, 350);
        }
        return;
      }
      if (info.rowEl) {
        info.rowEl.classList.add(info.position === "before" ? "yqk-insert-before" : "yqk-insert-after");
      } else if (info.boxEl) {
        info.boxEl.classList.add("is-drop-target");
      }
    }

    function renderTrashDropBar() {
      const show = Boolean(internalDrag && internalDrag.kind === "playlist" && internalDrag.scope !== "history");
      if (show) {
        elShell.dataset.trashSource = internalDrag.scope;
        elTrashDrop.querySelector("span").textContent = internalDrag.scope === "room"
          ? "拖到这里移入房间回收站" : "拖到这里移入个人回收站";
      } else delete elShell.dataset.trashSource;
      elTrashDrop.hidden = !show;
      elTrashDrop.classList.toggle("is-open", show);
      if (!show) elTrashDrop.classList.remove("is-over");
    }

    function renderDropZone() {
      renderTrashDropBar();
      if (!dropState.active) {
        elDropZone.classList.remove("is-open");
        elDropZone.hidden = true;
        dropRenderKey = "";
        clearDropIndicators();
        return;
      }
      const isRoomTarget = dropState.scope === "room" && st.room.active;
      const isInternalRoom = Boolean(internalDrag && internalDrag.kind === "playlist" && internalDrag.scope === "room");
      const offerRoom = !isRoomTarget && canDropToRoom();
      const key = isInternalRoom ? "fromroom" : isRoomTarget ? "room" : offerRoom ? "share" : "personal";
      // 窄面板中的片单只占上半屏，投放层必须相对整个面板定位。
      const parent = showPlayerStage() ? elStage : elShell;
      if (elDropZone.parentElement !== parent) parent.append(elDropZone);
      elDropZone.hidden = false;
      if (key !== dropRenderKey) {
        dropRenderKey = key;
        elDropZone.classList.toggle("has-room-target", offerRoom);
        const playText = isRoomTarget ? "一起播放" : "立即播放";
        const queueText = isInternalRoom ? "收藏到我的片单" : (isRoomTarget ? "加入房间片单" : "加入我的片单");
        const queueSub = isInternalRoom ? "仅自己可见" : (isRoomTarget ? "同步给同房成员" : "仅自己可见");
        elDropZone.innerHTML =
          '<div class="yqk-drop-half" data-drop-mode="play">' +
            icon("play", 16) +
            '<span>' + playText + '</span>' +
          '</div>' +
          '<div class="yqk-drop-half" data-drop-mode="queue">' +
            icon("plus", 16) +
            '<span>' + queueText + '</span>' +
            '<small>' + queueSub + '</small>' +
          '</div>' +
          (offerRoom ? '<div class="yqk-drop-half" data-drop-mode="room">' +
            icon("users", 15) + '<span>加入房间片单</span>' +
            '<small>所有成员可见</small></div>' : "");
      }
      const halves = elDropZone.querySelectorAll("[data-drop-mode]");
      for (let i = 0; i < halves.length; i += 1) {
        halves[i].classList.toggle("is-hot", halves[i].dataset.dropMode === dropState.side && dropState.index === undefined);
      }
      elDropZone.classList.add("is-open");
    }

    function setDropState(next) {
      const n = next || {};
      const wasActive = dropState.active;
      dropState = {
        active: Boolean(n.active),
        side: ["play", "queue", "room"].includes(n.side) ? n.side : "",
        scope: n.scope === "room" && st.room.active ? "room" : "personal",
        index: Number.isInteger(n.index) ? n.index : undefined,
      };
      if (!dropState.active) {
        clearDragBackdrop();
        clearDropIndicators();
      }
      renderDropZone();
      if (wasActive !== dropState.active) notifyLayout();
    }

    function dropCellAt(x, y) {
      if (!dropState.active || elDropZone.hidden) return "";
      const hit = document.elementFromPoint(x, y);
      if (!hit || !elDropZone.contains(hit)) return "";
      const mode = hit.closest("[data-drop-mode]")?.dataset.dropMode;
      if (!mode || (mode === "room" && !canDropToRoom())) return "none";
      return mode;
    }

    function resolveDropMode(clientX, clientY) {
      const cell = dropCellAt(clientX, clientY);
      if (cell) return cell;
      if (trashTargetAt(clientX, clientY)) return "none";
      // 仅画面保留外部文件的左右投放手势，面板空白处默认存入私人片单。
      if (!elVideoSlot.hidden) {
        const r = elVideoSlot.getBoundingClientRect();
        if (clientX >= r.left && clientX < r.right && clientY >= r.top && clientY < r.bottom)
          return clientX >= r.left + r.width / 2 ? "queue" : "play";
      }
      return "queue";
    }

    function resolveDropTarget(clientX, clientY) {
      const cell = dropCellAt(clientX, clientY);
      if (cell) {
        clearDropIndicators();
        return { mode: cell };
      }
      const listHit = findListInsertion(clientX, clientY);
      if (listHit) {
        paintListInsertion(listHit);
        return {
          mode: listHit.scope === "room" ? "room" : "queue", list: true,
          index: Number.isInteger(listHit.index) ? listHit.index : undefined,
        };
      }
      clearDropIndicators();
      // 3. 兜底回到投放模式判定
      return { mode: resolveDropMode(clientX, clientY) };
    }

    elSide.addEventListener("transitionend", function (e) {
      if (e.target === elSide && e.propertyName === "width") notifyLayout();
    });

    function canControlRoom() {
      return !st.room.active || st.room.canControl !== false;
    }

    function canManageRoomTrash() {
      return Boolean(st.room.active && (st.room.isHost || st.room.hosting));
    }

    // A click and its release can straddle a new file, another room or a
    // change in control rights. Never promote a pending personal action.
    function controlGuard(companion) {
      const entry = st.playback.entry;
      const { active, session, currentItemId, following } = st.room;
      const canControl = canControlRoom();
      return () => !destroyed && st.connected && st.playback.loaded && entry === st.playback.entry &&
        !st.locked && !st.drawer && (companion ? st.companion : showPlayerStage()) && st.room.active === active &&
        (!active || (session === st.room.session && currentItemId === st.room.currentItemId &&
          following === st.room.following && canControl === canControlRoom()));
    }

    let seekGesture = null;
    function beginSeekDrag(track, e) {
      if (track.disabled || st.locked || (e && e.button !== 0)) return;
      const publicTrack = track === elSeekPublic, companion = track === coSeek;
      if (publicTrack && !canControlRoom()) return;
      // Keep the pointer id and the original Shift modifier through the compatibility mousedown.
      if (e?.type === "mousedown" && seekGesture?.track === track && !seekGesture.ending) return;
      if (seekGesture) clearSeek(seekGesture);
      const spot = track === elSeek && e && bar.coordinate?.(track, e.clientX);
      const hit = spot && footprints?.near(spot.at, spot.width);
      seekGesture = { track, publicTrack, companion, valid: controlGuard(companion),
        personal: Boolean(e?.shiftKey || hit), hit, startX: e?.clientX, startY: e?.clientY, pointerId: e?.pointerId };
      if (companion) return;
      if (publicTrack) {
        st.draggingPublicSeek = true;
        st.dragPublicPos = Number(track.value) || 0;
      } else {
        st.draggingSeek = true;
        st.dragPos = Number(track.value) || 0;
      }
      bar.hold(track);
    }
    function clearSeek(current) {
      seekGesture = null;
      st.draggingSeek = st.draggingPublicSeek = false;
      if (current.companion) updateLandingTime();
      else {
        bar.release(current.track);
        renderTimes();
      }
    }
    // 足迹附近的单击精确落在记录的秒数。拖动仍能自由选点，但不把个人手势升成全房跳转。
    function movedFromTick(e) {
      const g = seekGesture;
      if (g?.hit && e && !g.ending && (g.pointerId == null || e.pointerId == null || g.pointerId === e.pointerId) &&
          Math.hypot(e.clientX - g.startX, e.clientY - g.startY) >= 5) g.hit = null;
    }
    function endSeekDrag(e) {
      const current = seekGesture;
      if (!current || (e?.pointerId != null && current.pointerId != null && e.pointerId !== current.pointerId)) return;
      if (!e || e.type === "pointercancel" || e.type === "blur") current.cancelled = true;
      if (current.ending) return;
      movedFromTick(e);
      current.ending = true;
      // Chromium may deliver change *after* pointerup and lostpointercapture,
      // or never deliver it at all when the thumb didn't move.
      setTimeout(() => {
        if (destroyed || seekGesture !== current) return;
        if (current.hit && !current.cancelled && (e.type === "pointerup" || e.type === "mouseup")) finishMainSeek();
        else clearSeek(current);
      }, 0);
    }
    function finishSeekDrag(track) {
      const g = seekGesture;
      const publicTrack = track === elSeekPublic;
      if (g && g.track !== track) return null;
      seekGesture = null;
      st.draggingSeek = st.draggingPublicSeek = false;
      if (st.locked || !st.playback.loaded || (publicTrack && (elSeekPublicRow.hidden || !canControlRoom())) ||
          (g && (g.cancelled || !g.valid()))) {
        if (track === coSeek) { updateLandingTime(); return null; }
        bar.release(track);
        renderDeck();
        return null;
      }
      return g || {};
    }
    elSeek.addEventListener("input", function () {
      if (st.locked) { renderDeck(); return; }
      if (!seekGesture) beginSeekDrag(elSeek);
      st.draggingSeek = true;
      st.dragPos = Number(elSeek.value) || 0;
      const dur = Number(st.playback.dur) || 0;
      const p = dur > 0 ? Math.max(0, Math.min(100, (st.dragPos / dur) * 100)) : 0;
      elSeek.style.setProperty("--v", p.toFixed(2) + "%");
      bar.drag(elSeek, p);
      elTimeCur.textContent = fmtTime(st.dragPos);
    });
    elSeek.addEventListener("change", finishMainSeek);
    elSeek.addEventListener("keydown", e => {
      if (seekGesture || !e.ctrlKey || e.shiftKey || e.altKey || e.metaKey || !["ArrowLeft", "ArrowRight"].includes(e.key)) return;
      e.preventDefault();
      if (e.repeat || elSeek.disabled || !controlGuard(false)()) return;
      const hit = footprints?.step(e.key === "ArrowLeft" ? -1 : 1);
      if (!hit) return;
      beginSeekDrag(elSeek);
      seekGesture.hit = hit;
      seekGesture.personal = true;
      finishMainSeek();
      showToast("info", fmtTime(hit.pos) + " · " + hit.label);
    });
    async function finishMainSeek() {
      const gesture = finishSeekDrag(elSeek);
      if (!gesture) return;
      const target = gesture.hit?.pos ?? (Number(elSeek.value) || 0);
      bar.release(elSeek, { pos: target, pct: target / (Number(st.playback.dur) || 1) * 100 });
      const personalOnly = st.room.active && (isPrivateInRoom() || gesture.personal || !canControlRoom());
      try {
        const payload = { pos: target, mode: "absolute" };
        // A preceding room.private can still be in flight. Let the backend
        // resolve the main track after it, reserving explicit room seeks for the public track.
        if (personalOnly) payload.scope = "personal";
        const from = st.playback.pos;
        await client.request("control.seek", payload);
        tools.jump?.seeked(from, target);
      } catch (err) {
        showToast("error", (err && err.message) || "跳转失败");
      }
    }

    elSeekPublic.addEventListener("input", function () {
      if (st.locked || !canControlRoom()) { renderDeck(); return; }
      if (!seekGesture) beginSeekDrag(elSeekPublic);
      st.draggingPublicSeek = true;
      st.dragPublicPos = Number(elSeekPublic.value) || 0;
      const dur = Number(st.playback.dur) || 0;
      const p = dur > 0 ? Math.max(0, Math.min(100, (st.dragPublicPos / dur) * 100)) : 0;
      elSeekPublic.style.setProperty("--v", p.toFixed(2) + "%");
      bar.drag(elSeekPublic, p);
      elTimeRoom.hidden = false;
      elTimeRoom.textContent = " · 房间 " + fmtTime(st.dragPublicPos);
    });
    elSeekPublic.addEventListener("change", async function () {
      if (!finishSeekDrag(elSeekPublic)) return;
      const target = Number(elSeekPublic.value) || 0;
      bar.release(elSeekPublic, { pos: target, pct: target / (Number(st.playback.dur) || 1) * 100 });
      try {
        await client.request("control.seek", { pos: target, mode: "absolute", scope: "room" });
      } catch (err) {
        showToast("error", (err && err.message) || "修改房间进度失败");
      }
    });
    const seekEvents = new AbortController();
    const seekCapture = { capture: true, signal: seekEvents.signal };
    for (const event of ["pointerup", "mouseup", "pointercancel"]) window.addEventListener(event, endSeekDrag, seekCapture);
    window.addEventListener("blur", endSeekDrag, { signal: seekEvents.signal });
    document.addEventListener("visibilitychange", () => { if (document.hidden) endSeekDrag(); }, seekCapture);
    // A native video window can receive the release instead of WebView2.
    window.addEventListener("pointermove", e => {
      movedFromTick(e);
      if (seekGesture && e.pointerType === "mouse" && !(e.buttons & 1)) endSeekDrag(e);
    }, seekCapture);

    // -------------------------------------------------------- 主题、偏好与辅助判断
    function hasStageMedia() {
      return Boolean(st.playback.loaded || st.loadingLabel);
    }

    function wantPlayerStage() {
      if (st.companion) return false;                       // 画面在外部播放器自己的窗口里
      return st.view === "player" && (st.playback.loaded || st.playback.replacing || (st.role === "panel" && st.playerExpanded));
    }

    function showPlayerStage() {
      if (st.role === "panel") return false;
      if (st.role === "player") return true;
      return wantPlayerStage();
    }

    function showMiniVideo() {
      if (st.role !== "combined") return false;
      return st.view === "home" && Boolean(st.playback.loaded);
    }

    function applyTheme() {
      const docEl = document.documentElement;
      docEl.dataset.theme = st.theme;
      const shouldDim = showPlayerStage();
      docEl.classList.toggle("yqk-dim", shouldDim);
      elShell.dataset.role = st.role;
      elShell.dataset.docked = st.docked;
      elShell.classList.toggle("role-panel", st.role === "panel");
      elShell.classList.toggle("role-player", st.role === "player");
      elShell.classList.toggle("is-playing", shouldDim);
      elShell.classList.toggle("compact", !shouldDim);
    }

    // 主题记一份在本机页面里，下次打开先用它，免得连上播放器前闪一下默认颜色。
    // 是否启用始终以本机桥发来的为准。
    function applyTint(raw) {
      if (!global.YqkAppearance) return;
      const values = global.YqkAppearance.theme(document.documentElement, raw);
      try {
        if (values) global.localStorage.setItem("yqk-tint", JSON.stringify(values));
        else global.localStorage.removeItem("yqk-tint");
      } catch (e) {}
    }
    function applyAppearance(look) {
      bar.apply(look);
      applyTint(look.theme);
    }
    try { applyTint(JSON.parse(global.localStorage.getItem("yqk-tint"))); } catch (e) {}

    function setTheme(mode) {
      if (THEME_MODES.indexOf(mode) < 0) return;
      st.theme = mode;
      try { global.localStorage.setItem("yqk-theme", mode); } catch (e) {}
      applyTheme();
      renderHeader();
      if (st.drawer && st.drawer.type === "settings") renderDrawer(true);
    }

    // 两个窗口各有一份页面，任一边换了外观，另一边立即跟上。
    function syncTheme(e) {
      if (e.key !== "yqk-theme" || !e.newValue || e.newValue === st.theme || THEME_MODES.indexOf(e.newValue) < 0) return;
      st.theme = e.newValue;
      applyTheme();
      renderHeader();
      if (st.drawer && st.drawer.type === "settings") renderDrawer(true);
    }
    window.addEventListener("storage", syncTheme);

    function cycleTheme() {
      const next = THEME_MODES[(THEME_MODES.indexOf(st.theme) + 1) % THEME_MODES.length];
      setTheme(next);
      showToast("info", THEME_LABELS[next]);
    }

    function applyControlPreferences(next) {
      if (destroyed || !SEEK_STEPS.includes(next?.seek_step) || typeof next.rewind_seen !== "boolean") return false;
      foley.apply(next);
      const step = next.seek_step, changed = st.prefs.seek_step !== step;
      if (!changed && st.prefs.ready && st.prefs.rewind_seen === next.rewind_seen) return true;
      Object.assign(st.prefs, { seek_step: step, rewind_seen: next.rewind_seen, ready: true });
      if (changed) {
        for (const [btn, dir, text, key] of [[elBtnBack10, "b", "后退", "←"], [elBtnFwd10, "f", "前进", "→"]]) {
          btn.title = text + " " + step + " 秒（" + key + "）";
          btn.setAttribute("aria-label", text + " " + step + " 秒");
          btn.innerHTML = icon(dir + step, 19);
        }
        if (!showPlayerStage() && st.playback.loaded) renderLanding();
        tools.event("preferences.updated", next);
      }
      if (st.drawer?.type === "settings" || st.drawer?.type === "keys") renderDrawer(true);
      refreshRewindHint();
      return true;
    }

    async function savePreferences(changes) {
      if ("seek_step" in changes || "rewind_seen" in changes || "foley_enabled" in changes || "foley_volume" in changes) {
        try {
          if (applyControlPreferences(await client.request("desktop.preferences", changes))) return true;
        } catch (err) {
          showToast("error", err?.message || "播放偏好保存失败");
          return false;
        }
        showToast("warn", "当前播放组件不支持这项偏好");
        return false;
      }
      const next = {
        end: END_MODES.indexOf(changes.end) >= 0 ? changes.end : st.prefs.end,
        follow: FOLLOW_MODES.indexOf(changes.follow) >= 0 ? changes.follow : st.prefs.follow,
      };
      Object.assign(st.prefs, next);
      try {
        global.localStorage.setItem("yqk.end", next.end);
        global.localStorage.setItem("yqk.follow", next.follow);
      } catch (e) {}
      if (st.drawer && st.drawer.type === "settings") renderDrawer(true);
      try {
        const res = await client.request("window.preferences", next);
        if (res && typeof res === "object") {
          Object.assign(st.prefs, {
            end: END_MODES.indexOf(res.end) >= 0 ? res.end : next.end,
            follow: FOLLOW_MODES.indexOf(res.follow) >= 0 ? res.follow : next.follow,
          });
          if (st.drawer && st.drawer.type === "settings") renderDrawer(true);
        }
      } catch (err) {
        // 离线预览或旧宿主未实现 window.preferences 时保持本机保存
      }
    }

    async function fetchTrashQuietly(scope) {
      if (!st.connected) return;
      const target = scope === "room" ? "room" : "personal";
      if (target === "room" && !st.room.active) return;
      const previous = st.trash[target];
      try {
        const res = target === "room"
          ? await syncCall("room.trash_list", { offset: 0, limit: 50 })
          : await client.request("trash.list", { offset: 0, limit: 50 });
        if (destroyed || !res || previous !== st.trash[target]) return;
        const page = normalizeTrashPage(res);
        if (page.rev != null && page.rev === previous.rev && page.total === previous.total) return;
        st.trash[target] = page;
        if (target === "room") st.room.trashCount = page.total;
        if (st.drawer && st.drawer.type === "trash") renderDrawer(true);
        if (!showPlayerStage()) renderLanding();
        renderSideBody();
      } catch (e) {}
    }

    /** 提示条上还是这一句才收，换成别的了就不动。 */
    function dropToast(act) {
      if (st.toast?.action?.act !== act) return;
      clearTimeout(toastTimer);
      st.toast = null;
      renderToast();
    }
    function discardRetry() {
      retryOpen = null;
      dropToast("retry-open");
    }

    function offerRetry(err, fallback, retry) {
      // Another window or the room selected a different file. Never resurrect
      // an obsolete address by offering to retry a superseded request.
      if (err?.interrupted) return;
      const message = err?.message || fallback;
      if (["MISSING_YTDLP", "SERIES_TOOL"].includes(err?.code) && parts?.on()) {
        if (st.drawer?.type === "url") closeDrawer();
        return showToast("warn", "打开网页视频还缺一个解析组件，装上就能放", FIX);
      }
      if (!st.connected || !["LOAD_FAILED", "LOAD_TIMEOUT", "FILE_NOT_FOUND"].includes(err?.code)) {
        showToast("error", message);
        return;
      }
      if (st.drawer?.type === "url") closeDrawer();
      retryOpen = retry;
      showToast("error", message, { act: "retry-open", label: "重试" });
    }

    function showToast(level, text, action) {
      if (!text) return;
      if (action?.act !== "retry-open") retryOpen = null;
      const replaced = !elToast.hidden;
      st.toast = { level: level || "info", text: String(text), action: action || null };
      renderToast();
      if (replaced) motion.enter(elToast.querySelector(".yqk-toast-msg"));
      clearTimeout(toastTimer);
      toastTimer = setTimeout(function () {
        st.toast = null;
        retryOpen = null;
        renderToast();
      }, retryOpen ? 20000 : action ? 5000 : 3800);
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

    let windowResize;
    function syncWindow() {
      if (!client.setWindowMode || !st.connected || st.role === "player") return;
      const compact = !wantPlayerStage();
      if (compact && !compactByChoice && (st.playback.loading || (st.room.loading && st.room.following))) return;
      let height = 700;
      if (st.drawer) {
        height = ({ url: 360, leave: 360, trust: 416, join: 460, create: 565, settings: 560, keys: 620, trash: 520 })[st.drawer.type] || 620;
      } else if (!st.room.active && !st.historyExpanded) {
        height = Math.min(700, Math.max(416, 210 + st.queue.items.length * 52 +
          (st.playback.loaded ? 164 : st.history.length ? 130 : 0)));
      }
      // The detached panel must fit chat and playlists even when launched empty.
      // Only an explicit native resize should override its steady default.
      windowResize = client.setWindowMode(compact, st.role === "panel" ? 680 : height,
        compact && !compactByChoice && !st.playback.loaded && !st.drawer);
    }

    // 提示留在片单与成员之间。侧栏关闭时改用浮层，不占用画面尺寸。
    function placeNotices() {
      // 放映窗的侧栏只是一张浮卡，提示不跟进去。
      const floating = st.role === "player" || elShell.classList.contains("cinema")
        ? !elShell.classList.contains("peek") && !st.drawer
        : st.folded || Boolean(elShell.querySelector(":is(#yqk-metro,#yqk-spot,#yqk-social,#yqk-diary):not([hidden])"));      // 大画面盖着片单时，提示得浮到它上面才看得见
      if (floating && notices.parentElement !== elShell) elShell.append(notices);
      if (!floating && notices.parentElement !== elSide) elSideBody.before(notices);
    }
    elShell.addEventListener("yqk-layout", placeNotices);

    function syncSideVisibility() {
      const shouldOpen = st.drawer || (st.role === "player" ? false : (showPlayerStage() ? !st.userFolded : st.room.active));
      st.folded = !shouldOpen;
      elShell.classList.toggle("folded", st.folded);
      elShell.classList.toggle("has-form", !!st.drawer);
      elShell.classList.toggle("in-room", !!st.room.active);
      placeNotices();
      renderDockEar();
      renderSideEar();
    }

    // 放映窗只管放映：功能页都开在旁边的面板里，不在这边再摆一份。
    // 全屏看不到面板，本机确认（信任、退出、分享）和粘贴进来的链接也得就地处理，这些在画面上出一张浮卡。
    function openDrawer(drawer) {
      if (st.role === "player" && !st.fullscreen && !drawer.value && !drawer.invite && PAGE_OF[drawer.type]) {
        return openScreen(PAGE_OF[drawer.type]);
      }
      // 只允许把链接发到打开输入框时所在的房间。
      if (drawer.type === "url") drawer.session = st.room.active ? st.room.session : null;
      st.drawer = drawer;
      syncWindow();
      syncSideVisibility();
      renderDrawer(true);
      renderNav();
      if (drawer.type === "settings") { engine.load(); engine.decode(); langs?.load(); }
      if (drawer.type === "url" || drawer.type === "join") {
        elDrawer.querySelector(drawer.type === "url" ? "#yqk-url-input" : "#yqk-join-invite")?.focus();
      }
      tools.update();
      notifyLayout();
    }

    /** 投票选片的状态换了：开新的一轮叫一声，开牌时放映厅里一起打 call。 */
    function takeBallot(next) {
      const old = st.room.ballot;
      if (JSON.stringify(old || null) === JSON.stringify(next)) return;
      st.room.ballot = next;
      ballotView?.changed();
      if (!old || !next || old.round === next.round && old.phase === next.phase) return;
      if (next.phase === "open" && old.phase !== "open" && next.eligible && !ballotView && st.role !== "player")
        showToast("info", "房主开了一轮投票选片", { act: "drawer-ballot", label: "去塞一部" });
      if (next.phase === "revealed" && next.winner != null) hall?.party();
    }

    // 今晚专线：整张线路图盖在画面上，片子一放就收。单人片单不掺和
    const covers = global.YqkCovers?.create({ st, client, changed() { metro?.refreshArt(); social?.refreshArt(); } });
    const cinema = { st, client, covers, figure: m => hall?.figure(m), call: syncCall, icon, esc, label: it => { const name = itemLabel(it); return name === "（隐藏的文件名）" ? "本地影片" : name; }, time: fmtTime, notify: showToast, shell: elShell, laid: notifyLayout,
      play: id => handleAction("pick-room", { dataset: { id } }),
      roll: () => client.request("control.play", { scope: "room" }).catch(() => showToast("info", "下一部准备好了，点一下播放就开场")),
      drives: () => st.role !== "panel" || Boolean(st.companion),
      async reach() { if (st.role !== "panel" || st.companion || !st.playback.loaded) return false; if (!wantPlayerStage()) await handleAction("go-player"); return true; },
      area() {                                               // 固定着的播控留在外面，浮在画面上的盖住
        const stage = showPlayerStage(), r = (stage ? elStage : root.querySelector(".yqk-main")).getBoundingClientRect(), d = elDeck.getBoundingClientRect();
        const low = stage && d.height > 20 && !elShell.matches(".cinema,.hall-room") ? d.top : r.bottom;
        return { left: r.left, top: r.top, width: r.width, height: Math.max(0, low - r.top) };
      } };
    /** 大画面收起时不一下子跳回影片：先用同色的幕布接住，取一张影片现在的样子垫在下面，再慢慢淡过去。外框不挪。 */
    cinema.fade = el => {
      if (destroyed || el.hidden || document.hidden || prefersReducedMotion()) return;
      const place = (node, r, dx = 0, dy = 0) => { node.style.cssText += `left:${r.left - dx}px;top:${r.top - dy}px;width:${r.width}px;height:${r.height}px;`; };
      const box = document.createElement("div"), film = document.createElement("i"), veil = document.createElement("i"), r = el.getBoundingClientRect(), slot = elVideoSlot.getBoundingClientRect();
      box.className = "yqk-curtain"; box.dataset.videoHole = ""; box.setAttribute("aria-hidden", "true");
      place(box, r); place(film, slot, r.left, r.top); veil.style.cssText = `inset:0;background:${getComputedStyle(el).backgroundColor}`;
      box.append(film, veil); elShell.append(box);
      (slot.width > 40 ? requestSnapshot() : Promise.resolve(null)).then(snap => {
        if (snap) film.style.backgroundImage = `url(${snap.url})`;
        return veil.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 380, easing: "ease-in-out", fill: "forwards" }).finished;
      }).catch(() => { /* 中途被拿掉就算了 */ }).finally(() => { box.remove(); if (!destroyed) notifyLayout(); });
    };
    const metro = global.YqkMetro?.create(cinema);
    const spot = global.YqkSpot?.create({ ...cinema, snapshot: requestSnapshot,
      drives: () => st.role === "combined" || st.companion || (st.role === "player" ? st.playerVisible !== false : st.playerVisible === false),
      clear() {
        metro?.close(); social?.close(); diary?.close(); tools.close();
        if (st.toast?.level === "info" && /^(坐进放映厅了|按 H 坐进放映厅)/.test(st.toast.text)) dropToast();
      },
      redraw() { if (!destroyed) renderSideBody(); }
    });
    // 散场短评和接龙：都由人自己点开，别的大画面一开就让位
    const social = global.YqkSocial?.create({ ...cinema, taken: () => Boolean(metro?.visible || spot?.visible),
      here: () => st.role === "combined" || Boolean(st.companion) || (st.role === "player" ? st.playerVisible !== false : st.playerVisible === false),
      clear() { metro?.close(); spot?.close(); diary?.close(); tools.close(); }, hush: dropToast, minded: () => Boolean(ending?.minds),
      redraw() { if (!destroyed) renderSideBody(); }
    });
    // 票夹：和朋友一起看过的每一晚。在哪个窗口点开就在哪个窗口看
    const diary = global.YqkDiary?.create({ ...cinema, able: () => ability("diary"),
      revisit: moment => requestHistoryResume(null, { moment }), taken: () => Boolean(metro?.visible || spot?.visible || social?.visible),
      clear() { metro?.close(); spot?.close(); social?.close(); tools.close(); }, redraw() { if (!destroyed && !showPlayerStage()) renderLanding(); } });
    // 朋友卡住时画面左上角那一条。坐在放映厅里时名牌上已经写着，不重复说
    let lid = 48;
    const presence = global.YqkPresence?.create({ st, shell: elShell, icon, esc, avatar, laid: notifyLayout, online: roomOnline, can: () => canControlRoom(), still: () => st.playback.paused,
      here: () => st.room.active && !st.room.connecting && showPlayerStage() && !st.companion && !st.pip && st.playerVisible !== false && st.playback.loaded &&
        !elShell.classList.contains("hall-room") && !liveRoom?.notice() && !(metro?.visible || spot?.visible || social?.visible || diary?.visible),
      spot() {                                               // 鼠标一过来顶栏就滑出来，先把它的位置留好，小条才不会从手底下溜走。陪看票的卡片也在这个角，往下让
        const s = elStage.getBoundingClientRect(), c = root.querySelector("#yqk-cues"), low = c && !c.hidden ? c.getBoundingClientRect().bottom : 0;
        lid = elHeader.offsetHeight || lid;
        return { left: s.left + 14, top: Math.max(s.top, lid, low) + 14 };
      } });
    // 心跳：按 E 让朋友那边的画面边上亮一下，差不多同时按就是同频
    const shield = global.YqkShield.create({ st, client, shell: elShell, slot: elVideoSlot, icon,
      notify: showToast, layout: notifyLayout, stage: showPlayerStage });
    const pulse = global.YqkPulse?.create({ st, foley, call: syncCall, notify: showToast, shell: elShell, icon,
      resonated: (event, peers, me) => footprints?.beat(event, peers, me),
      answered() { if (st.toast?.level === "info" && st.toast.text.endsWith("发来一下心跳，按 E 回一个")) dropToast(); },
      seen: () => showPlayerStage() && !st.companion && st.playerVisible !== false && !document.hidden,
      layer: msg => hall ? hall.lend(msg) : false, pair: names => hall?.pair(names),
      screen() {                                             // 顶栏和播控压着的那一截不算
        const s = elVideoSlot.getBoundingClientRect(), h = elHeader.getBoundingClientRect(), d = elDeck.getBoundingClientRect();
        const top = h.height && h.top <= s.top && h.bottom > s.top ? h.bottom : s.top, low = d.height > 20 && d.bottom >= s.bottom - 1 && d.top > top + 60 ? Math.min(d.top, s.bottom) : s.bottom;
        return s.width > 80 && low - top > 80 ? { x: Math.round(s.left), y: Math.round(top), w: Math.round(s.width), h: Math.round(low - top) } : null;
      } });
    const capsules = global.YqkSpoiler.create({ st, side: elSideBody, call: syncCall, esc, icon, fmtTime,
      render: renderChatMessagesOnly, foley, latest: nearChatEnd,
      discard: sensitive => { if (sensitive(chatDraft)) chatDraft = ""; } });
    const liveRoom = global.YqkLiveRoom.create({
      st, shell: elShell, slot: elVideoSlot, deck: elDeck, header: elHeader, call: syncCall, notify: showToast, esc, laid: notifyLayout,
      layer: msg => client.hall === "layer" && hall ? hall.lend(msg) : false,
      here: () => showPlayerStage() && !st.companion && !st.pip && st.role !== "panel" && st.playerVisible !== false &&
        st.playback.loaded && st.playback.has_video !== false && !(metro?.visible || spot?.visible || social?.visible || diary?.visible)
    });
    const reunion = global.YqkPresence?.reunion?.({ st, client, esc, notify: showToast,
      select: requestQueueSelect, resume: requestHistoryResume, fetchHistory: fetchHistoryQuietly,
      closed: () => destroyed, redraw() {
        if (!destroyed) showPlayerStage() ? renderSideBody() : renderLanding();
      } });
    const paintBeat = () => { const slot = elSideBody.querySelector("#yqk-beat-slot"); if (slot) global.YqkKit.put(slot, pulse?.button || ""); };
    const opening = global.YqkCountdown.create({
      st, shell: elShell, slot: elVideoSlot, foley, call: syncCall, notify: showToast, laid: notifyLayout,
      here: () => st.room.following && showPlayerStage() && st.playback.loaded && !st.companion && !st.pip &&
        st.role !== "panel" && st.playerVisible !== false && !(metro?.visible || spot?.visible || social?.visible || diary?.visible)
    });
    const rest = global.YqkIntermission.create({
      opening,
      st, shell: elShell, slot: elVideoSlot, header: elHeader, esc, icon, foley,
      call: syncCall, notify: showToast, laid: notifyLayout,
      here: () => showPlayerStage() && !st.companion && !st.pip && st.role !== "panel" && st.playerVisible !== false &&
        !liveRoom.notice() && !(metro?.visible || spot?.visible || social?.visible || diary?.visible),
      redraw() { if (!destroyed) renderSideBody(); }
    });
    function roomShows() {
      const chaining = social?.chaining, busy = metro?.live() || spot?.busy;
      const fast = !metro?.live() && spot?.strip();
      const line = !spot?.busy && metro?.strip(true);
      const relay = busy ? "" : social?.chainStrip(), idle = chaining ? [relay] : [fast, line, relay].filter(Boolean);
      return (social?.glowStrip() || "") + (chaining ? "" : social?.doneStrip() || "") + (idle.length > 1 ? '<div class="yqk-show-pair">' + idle.join("") + '</div>' : idle.join(""));
    }
    // 放完以后的小卡：接着放、重播、收起，或者跟大家玩一轮。画面在哪个窗口就由哪个窗口摆
    const playlist = () => st.room.playlist || [], inRoomNow = id => playlist().find(it => String(it.id) === String(id));
    const ending = global.YqkEnding?.create({ st, client, icon, esc, covers, shell: elShell, laid: notifyLayout, notify: showToast,
      here: () => showPlayerStage() && !st.companion && !st.pip && (st.role !== "player" || st.playerVisible !== false),
      busy: () => Boolean(metro?.visible || spot?.visible || social?.visible || diary?.visible || boom.active),
      name() {
        const it = st.room.active && st.room.following ? inRoomNow(st.room.currentItemId) : st.queue.items.find(x => x.id === st.playback.item_id);
        return it ? cinema.label(it) : st.playback.title || st.playback.local_title || "这部";
      },
      after() {
        const at = st.queue.items.findIndex(it => it.id === st.playback.item_id), it = at < 0 ? null : st.queue.items[at + 1];
        return it ? { id: it.id, title: itemLabel(it) } : null;
      },
      together() {
        if (st.room.canControl === false || metro?.live() || spot?.busy) return null;
        const list = playlist(), at = list.findIndex(it => String(it.id) === String(st.room.currentItemId)), it = spot?.next ? inRoomNow(spot.next) : at < 0 ? null : list[at + 1];
        return it ? { id: it.id, title: cinema.label(it) } : null;
      },
      shows() {
        if (metro?.live() || spot?.busy || social?.chaining) return [];
        const own = Boolean(st.room.isHost || st.room.hosting);
        return [social?.writable && ["social-glow", "说一句", "pen"], own && spot?.strip() && ["spot-open", "打光选下一部", "lamp"], own && social?.chainStrip() && ["social-start", "接龙", "link"]].filter(Boolean);
      },
      episode: () => tools.episode,
      place() {                                              // 右下角，播控的上面。坐在放映厅里就贴着银幕
        const r = (elShell.classList.contains("hall-room") ? elVideoSlot : elStage).getBoundingClientRect(), d = elDeck.getBoundingClientRect();
        const low = d.height > 20 && d.top > r.top + 40 ? Math.min(r.bottom, d.top) : r.bottom, high = low - r.top, gap = high < 190 ? 8 : 16;
        return [innerWidth - r.right + gap + 2, innerHeight - low + gap, r.width - 36, high];
      },
      act: { play: id => requestQueueSelect(id), next: id => spot?.advance(id), pick: () => handleAction(showPlayerStage() && st.role === "combined" ? "go-home" : "drawer-open"),
        fold() { transitionView("home", false); fetchHistoryQuietly(50); } },
    });
    /** 播完收起：先数三秒，卡片上说清楚，点了「留在这部」就不收。 */
    function foldWatch() {
      clearTimeout(endTimer);
      if (destroyed || st.prefs.end !== "compact" || !st.playback.ended || !wantPlayerStage()) return;
      if (ending?.folding() && st.connected && !st.drawer) { transitionView("home", false); fetchHistoryQuietly(50); return; }
      endTimer = setTimeout(foldWatch, 150);
    }
    function showsChanged() {
      if (destroyed) return;
      covers?.check();
      metro?.changed();
      spot?.changed();
      ending?.changed();
      st.lingering = Boolean(ending?.lingering);
      social?.changed();
      pulse?.changed();
      foley.changed();
      liveRoom.changed();
      rest.paint();
      paintBeat();
      presence?.changed();
    }
    const placeMetro = () => { metro?.place(); spot?.place(); social?.place(); ending?.place(); diary?.place(); presence?.place(); liveRoom.place(); rest.place(); opening.place(); };
    elShell.addEventListener("yqk-layout", placeMetro);
    // 应用内更新和组件下载。都是宿主在做，页面只报进度
    const updater = global.YqkUpdater?.create({ st, client, icon, leave: () => closeDrawer() });
    const parts = global.YqkParts?.create({ st, client });
    const FIX = { act: "drawer-parts", label: "去装上" };
    function paintUpdate() {
      const btn = root.querySelector("#yqk-quick [data-act=open-update]"), word = btn?.querySelector("span"), text = updater?.label();
      if (!word || !text || word.textContent === text) return;
      word.textContent = text;
      btn.classList.toggle("going", text !== "更新");       // 面板窄的时候平时只留图标，下载中换成数字
    }
    /** 专线走了一步：发车和轮到自己动手时叫一声。放完了图会自己摊开，不用叫。 */
    function takeCoop(next) {
      const old = st.room.coop;
      if (JSON.stringify(old || null) === JSON.stringify(next)) return;
      st.room.coop = next;                                   // 图等整份房间状态落好了再动，见 applySyncState 里那句 changed
      if (!old || !next || old.round === next.round) return;
      if (next.phase === "watching" && /fork|blind/.test(next.path.at(-1).kind)) hall?.party();
      const kind = next.phase === "choosing" ? next.layers[next.level - 1].kind : "", own = Boolean(st.room.isHost || st.room.hosting), first = old.phase === "idle" || old.phase === "finished";
      // 只在看得见的那个窗口说一次。放完了图会自己摊开，除非放映窗收着
      const shut = st.role === "panel" && !st.companion && st.playerVisible === false, here = st.role === "combined" || st.companion || (st.role === "player" ? st.playerVisible !== false : shut);
      if (own || next.me == null || !here || !st.room.following || metro?.visible || st.room.clock?.ended && !shut || !kind) return;
      if (first) showToast("info", "房主排好了今晚专线", { act: "metro-open", label: "看看" });
      else if (kind === "fork") showToast("info", "先选下一站，放完接着看", { act: "metro-open", label: "去站台" });
      else if (kind === "blind") showToast("info", "盲盒可以塞了，开之前谁也看不到", { act: "metro-open", label: "塞一部" });
    }
    /** 旧版的放映路线换成了今晚专线。房主还是旧版时，说一声这边投不了。 */
    let oldRoute = false;
    function takeSpire(next) {
      const on = next?.phase === "choosing" || next?.phase === "watching";
      if (on && !oldRoute && st.role !== "player") showToast("info", "房主开的是旧版放映路线，这边参加不了。大家更新后可以一起坐今晚专线");
      oldRoute = on;
    }

    /** 打开朋友给的片单文件。先摆出来挑，确认了才加进自己的片单。 */
    async function openList() {
      try {
        const got = await client.request("window.open_list", {});
        if (!got?.cancelled) openDrawer({ type: "series", list: got });
      } catch (err) { showToast("warn", err?.message || "没能打开这个片单文件"); }
    }

    function closeDrawer() {
      st.drawer = null;
      syncWindow();
      drawerKey = "";
      renderDrawer(true);
      syncSideVisibility();
      renderNav();
      tools.update();
      notifyLayout();
    }

    // -------------------------------------------------------- 状态同步与应用
    function setRoomPage(page) {
      page = keepTitlePages(page, st.room.playlist, st.room.playlistTotal, st.room.playlistRev);
      st.room.playlist = page.items.slice();
      st.room.playlistTotal = typeof page.total === "number" ? page.total : page.items.length;
      st.room.playlistRev = page.rev ?? null;
      st.room.waitingSample = page.waiting_sample;
      if (page.current_id !== undefined) st.room.currentItemId = page.current_id;
      queueMicrotask(showsChanged);
    }

    function applySyncState(data) {
      if (!data || typeof data !== "object") return;
      const r = st.room;
      const wasActive = r.active;
      const previousSession = r.session;
      if (typeof data.active === "boolean") r.active = data.active;
      if (typeof data.connected === "boolean") r.active = data.connected;
      if ("room_session" in data || !r.active) r.session = data.room_session || null;
      if (previousSession && previousSession !== r.session) {
        r.laser = r.dub = r.spoiler = false;
        r.autoWait = null;
        r.spotlight = null;
        if (st.toast?.action?.scope === "room") {
          st.toast = null;
          renderToast();
        }
        if (st.trash.scope === "room") st.trash.confirmClear = false;
        if (internalDrag) onRowDragEnd();
      }
      if (typeof data.connecting === "boolean") r.connecting = data.connecting;
      if ("relay_available" in data) r.relayAvailable = data.relay_available === true;
      if ("relay_status" in data || !r.active) r.relayStatus = data.relay_status || null;
      if ("lan_discovery" in data) r.lanDiscovery = data.lan_discovery === true;
      if ("discoverable" in data || !r.active) r.discoverable = r.active && data.discoverable === true;
      // 网络重连期间保留同一间房的入口、聊天草稿和窗口布局。
      if (wasActive && !r.active && r.connecting) {
        r.active = true;
        reunion?.changed();
        return;
      }
      if (wasActive !== r.active) discardRetry();
      if (typeof data.loading === "boolean") r.loading = data.loading;
      if (typeof data.waiting === "boolean") r.waiting = data.waiting;
      if (typeof data.title === "string") r.title = data.title;
      if (typeof data.following === "boolean") {
        r.following = data.following;
      } else if (typeof data.private === "boolean") {
        r.following = Boolean(r.active) && !data.private;
      }
      if (r.waiting) r.following = false;
      if (r.catchup && r.catchup.active && r.following) st.sideTab = "room";
      if ("catchup" in data) r.catchup = data.catchup;
      if ("replay" in data) r.replay = !!data.replay;
      if ("boost" in data) r.boost = !!data.boost;
      if ("playback" in data) r.clock = data.playback;
      if (!r.active || r.following) { r.catchup = null; r.replay = false; r.boost = false; }
      if (typeof data.room === "string") r.name = data.room;
      if (typeof data.name === "string") r.name = data.name;
      if (typeof data.me === "string") r.me = data.me;
      if (typeof data.invite === "string") r.invite = data.invite;
      if ("transport" in data) r.transport = data.transport || "";
      if ("hosting" in data) r.hosting = !!data.hosting;
      if ("mapping" in data) r.mapping = data.mapping;
      if (typeof data.control_mode === "string") r.controlMode = data.control_mode === "host" ? "host" : "free";
      if (typeof data.is_host === "boolean") {
        r.isHost = data.is_host;
      } else if ("hosting" in data) {
        r.isHost = !!data.hosting;
      }
      if (typeof data.can_control === "boolean") {
        r.canControl = data.can_control;
      } else {
        r.canControl = r.controlMode !== "host" || r.isHost || r.hosting;
      }
      if (typeof data.owner === "string") r.owner = data.owner;
      if (typeof data.trash_count === "number") r.trashCount = Math.max(0, data.trash_count);
      if (typeof data.ready === "boolean") r.ready = data.ready;
      if (typeof data.osd_chat === "boolean") r.osdChat = data.osd_chat;
      if (typeof data.hall === "boolean") r.hall = data.hall;
      if (typeof data.art === "boolean") r.art = data.art;
      if (typeof data.pulse === "boolean") r.pulse = data.pulse;
      if (typeof data.laser === "boolean") r.laser = data.laser;
      if (typeof data.spoiler === "boolean") r.spoiler = data.spoiler;
      if (typeof data.dub === "boolean") r.dub = data.dub;
      if ("auto_wait" in data) r.autoWait = data.auto_wait || null;
      if (data.latency_ms !== undefined) r.latencyMs = data.latency_ms;
      if (typeof data.sync_text === "string") r.syncText = data.sync_text;
      if (data.missing_file !== undefined) r.missingFile = data.missing_file || "";
      if ("missing" in data) r.missingId = data.missing && data.current?.kind === "file" && String(data.missing.id) === String(data.current.id) ? String(data.missing.id) : null;
      // 旧版后端没有这两个字段，入口就不出现
      if ("substitute" in data) { r.canPick = true; r.substitute = !!data.substitute; }
      if (typeof data.episode_available === "boolean") r.offered = data.episode_available;
      queueMicrotask(lookOffer);
      if ("nitro" in data) r.nitro = data.nitro || null;
      if ("ballot" in data) takeBallot(data.ballot || null);
      if ("spire" in data) takeSpire(data.spire || null);
      if ("coop" in data) takeCoop(data.coop || null);
      if ("spotlight" in data) {
        const last = r.spotlight;
        r.spotlight = data.spotlight || null;
        if (r.spotlight?.phase === "open" && last?.round !== r.spotlight.round &&
            !spot?.calm() && !r.isHost && st.role !== "player")
          showToast("info", "大家正在打光选下一部", { act: "spot-open", label: "去打光" });
      }
      if ("afterglow" in data) r.afterglow = data.afterglow || null;
      if ("chain" in data) r.chain = data.chain || null;
      queueMicrotask(showsChanged);
      if ("source_offset" in data) { r.canAlign = true; r.sourceOffset = Number(data.source_offset) || 0; }
      if ("untrusted" in data) r.untrusted = data.untrusted;
      if ("failed" in data) r.failed = data.failed;
      if (!r.active || r.session !== previousSession || ("current_id" in data && data.current_id !== r.currentItemId)) {
        r.bingo = r.intermission = r.countdown = null;
        if (!r.active || r.session !== previousSession) r.countdownAvailable = false;
        if (!r.active || r.session !== previousSession) r.party = false;
      }
      if (data.current_id !== undefined) r.currentItemId = data.current_id;
      if (r.active && "party" in data) r.party = data.party === true;
      if (r.active && "countdown_available" in data) r.countdownAvailable = data.countdown_available === true;
      if ("countdown" in data) r.countdown = r.countdownAvailable && data.countdown || null;
      if ("bingo" in data) r.bingo = r.party && data.bingo || null;
      if ("intermission" in data) r.intermission = r.party && data.intermission || null;
      if (Array.isArray(data.members)) r.members = data.members.slice();
      if (Array.isArray(data.playlist)) setRoomPage({
        items: data.playlist, total: data.playlistTotal ?? data.count, rev: data.playlistRev, waiting_sample: data.waitingSample,
      });
      if (Array.isArray(data.items)) setRoomPage(data);
      if (Array.isArray(data.chat)) r.chat = capsules.merge(data.chat);

      if (r.loading && r.following) clearTimeout(endTimer);
      if (st.playback.replacing && !st.playback.loading && !st.playback.loaded &&
          (!r.active || r.failed || r.missingFile || r.untrusted || r.waiting || r.currentItemId == null)) {
        st.playback.replacing = false;
        st.view = "home";
      }
      if (!wasActive && r.active) {
        st.userFolded = false;
        st.sideTab = "room";
        st.listScope = "room";
        fetchTrashQuietly("room");
      }
      if (!r.active) {
        r.loading = false;
        r.waiting = false;
        r.hall = false;
        r.art = r.pulse = r.laser = r.dub = r.spoiler = false;
        capsules.clearDraft();
        r.autoWait = null;
        r.title = "";
        chatDraft = "";
        chatSession++;
        displayedChat = null;
        listRender = null;
        membersHtml = sideListHtml = "";
        r.chat = [];
        unread = 0;
        r.following = false;
        r.missingFile = "";
        r.missingId = null;
        r.canPick = r.substitute = r.canAlign = r.offered = false;
        r.nitro = null;
        if (r.ballot) takeBallot(null);
        r.spotlight = r.coop = r.afterglow = null;
        oldRoute = false;
        r.chain = null;
        r.sourceOffset = 0;
        r.untrusted = r.failed = null;
        r.catchup = null;
        r.replay = false;
        r.boost = false;
        r.clock = null;
        r.controlMode = "free";
        r.isHost = false;
        r.canControl = true;
        r.owner = "";
        r.trashCount = 0;
        st.trash.room = { items: [], total: 0 };
        if (st.trash.scope === "room") st.trash.scope = "personal";
        if (!r.connecting) { r.invite = ""; r.mapping = null; }
        r.members = [];
        setRoomPage({ items: [] });
        r.currentItemId = null;
        st.listScope = "personal";
        if (st.sideTab === "room") st.sideTab = "list";
      }
      opening.changed();
      rest.changed();
      global.YqkBingo?.sound(r, foley);
      bingoView?.changed();
      reunion?.changed();
      refreshRewindHint();
    }

    function syncReadyTimer() {
      const waitingFrame = Boolean(st.playback.loaded && st.playback.has_video && st.playback.ready === false && !readyTimedOut);
      if (waitingFrame && !readyTimeout) {
        readyTimeout = setTimeout(function () {
          readyTimeout = null;
          readyTimedOut = true;
          renderVideoSlot();
          renderDeck();
          hall?.update();
          notifyLayout();
        }, 10000);
      } else if (!waitingFrame && readyTimeout) {
        clearTimeout(readyTimeout);
        readyTimeout = null;
      }
    }

    function applyPlayback(pb) {
      if (marketView) marketView.clockTick();
      if (!pb || typeof pb !== "object") return;
      const prev = st.playback;
      const hasContent = Boolean(
        pb.loaded === true ||
        (pb.title && String(pb.title).trim()) ||
        (typeof pb.dur === "number" && pb.dur > 0) ||
        pb.item_id
      );
      const nextLoaded = pb.loaded !== undefined ? Boolean(pb.loaded) : hasContent;
      const nextLoading = pb.loading !== undefined ? Boolean(pb.loading) : false;
      // 房间换片可能先报告旧片卸载，再报告新片加载，期间不折叠画面。
      const replacing = wantPlayerStage() && (nextLoading || (!nextLoaded && st.room.loading && st.room.following));
      // 只在用户偏好设为「播完收起」时才处理真正的片尾边沿；默认停留或连播时不强制缩窗。
      if (!pb.ended || !nextLoaded || nextLoading || pb.item_id !== prev.item_id) clearTimeout(endTimer);
      if (st.prefs.end === "compact" && pb.ended && !pb.live && !prev.ended && nextLoaded && !nextLoading && wantPlayerStage()) queueMicrotask(foldWatch);
      const nextReady = pb.ready !== false;
      if (!nextLoaded || (pb.item_id !== undefined && pb.item_id !== prev.item_id)) {
        cancelTransition();
        clearDragBackdrop();
        clearTimeout(readyTimeout);
        readyTimeout = null;
        readyTimedOut = false;
      }
      if (pb.ready === false && prev.ready !== false) readyTimedOut = false;
      if (pb.ready === true || !nextLoaded) readyTimedOut = false;
      st.playback = {
        volume: pb.volume !== undefined ? pb.volume : prev.volume,
        muted: pb.muted !== undefined ? pb.muted : prev.muted,
        brightness: pb.brightness !== undefined ? pb.brightness : prev.brightness,
        height: pb.height !== undefined ? pb.height : prev.height,
        vid: pb.vid !== undefined ? pb.vid : prev.vid,
        loaded: nextLoaded,
        loading: nextLoading,
        replacing: replacing,
        ended: !!pb.ended,
        ending_next: pb.ending_next || null,                   // 自动连播前数的几秒，没有就是没在数
        audio_stalled: pb.audio_stalled === true,
        shield: pb.shield === true,
        ready: nextReady,
        has_video: pb.has_video !== false,
        video_rect: typeof pb.video_rect === "string" ? pb.video_rect : "",
        title: pb.title !== undefined ? String(pb.title || "") : prev.title,
        // 快照和心跳都带本片的显示名。换片、卸载或字段缺失时绝不沿用上一部。
        local_title: nextLoaded && !nextLoading && typeof pb.local_title === "string" &&
          !/[\\/]/.test(pb.local_title) ? pb.local_title : "",
        // 后端只在放本机影片时才说种类。换了片就别沿用上一部的
        kind: pb.kind !== undefined ? pb.kind : pb.entry === undefined || pb.entry === prev.entry ? prev.kind : "",
        source_hint: pb.source_hint !== undefined ? pb.source_hint : prev.source_hint,
        paused: pb.paused !== undefined ? Boolean(pb.paused) : prev.paused,
        pos: pb.pos !== undefined ? pb.pos : prev.pos,
        dur: pb.dur !== undefined ? pb.dur : prev.dur,
        live: nextLoaded && (pb.live !== undefined ? pb.live === true : prev.live === true),
        rate: typeof pb.rate === "number" && pb.rate > 0 ? pb.rate : prev.rate,
        buffering: pb.buffering !== undefined ? Boolean(pb.buffering) : prev.buffering,
        buffered_until: typeof pb.buffered_until === "number" ? pb.buffered_until : null,
        sub_visible: pb.sub_visible !== undefined ? Boolean(pb.sub_visible) : prev.sub_visible,
        entry: pb.entry !== undefined ? pb.entry : prev.entry,
        danmaku_track: pb.danmaku_track !== undefined ? Boolean(pb.danmaku_track) : prev.danmaku_track,
        item_id: pb.item_id !== undefined ? pb.item_id : prev.item_id,
      };
      foley.changed();
      if (prev.entry !== st.playback.entry || prev.vid !== st.playback.vid || prev.item_id !== st.playback.item_id ||
          !nextLoaded || nextLoading) bar.hide();
      // 重开直播源要几秒，暂停久了或断流以后后端也会自己重开。画面出来之前还不知道新的一路是不是直播，
      // 先停在「正在连接」，别闪回点播的样子。
      const opening = nextLoading || replacing || (nextLoaded && !nextReady);
      liveKept = st.playback.live || (liveKept && opening);
      if (rejoin && !opening && nextLoaded && st.playback.entry !== rejoin.entry) endRejoin();
      if (st.playback.loaded) {
        st.lastLoadError = "";
      }
      syncReadyTimer();
    }

    // -------------------------------------------------------- 直播：没有时长，也没有共同的进度
    function endRejoin() {
      if (!rejoin) return;
      clearTimeout(rejoin.timer);
      rejoin = null;
    }
    function renderLive() {
      const pb = st.playback, live = pb.live || liveKept;
      elShell.classList.toggle("is-live", live);
      elLive.hidden = elBtnLive.hidden = !live;
      if (!live) { delete elDeck.dataset.live; return; }
      const linking = Boolean(rejoin || !pb.loaded || pb.ready === false), over = !linking && pb.ended;
      const state = linking ? "linking" : over ? "over" : pb.paused ? "paused" : "on";
      const waiting = !over && pb.paused && st.room.active && st.room.following;      // 房间暂停着，谁也回不到最新
      if (elDeck.dataset.live !== state) {
        elDeck.dataset.live = state;
        elLive.lastElementChild.textContent = { linking: "正在连接", over: "直播已结束", paused: "直播 · 已暂停", on: "直播" }[state];
      }
      const label = over ? "重新连接" : "回到最新";
      if (elBtnLive.textContent !== label) elBtnLive.textContent = label;
      elBtnLive.disabled = linking || waiting || st.room.connecting || !st.connected;
      elBtnLive.title = waiting ? "房间暂停着，继续播放后会回到最新" : over ? "再连一次，看看是不是又开播了" : "跳到最新画面（End），只影响自己";
    }
    async function goLive() {
      const pb = st.playback;
      if (!pb.loaded || !pb.live || st.locked || rejoin) return;
      const mine = rejoin = { entry: pb.entry };
      mine.timer = setTimeout(() => { if (rejoin === mine) { endRejoin(); renderDeck(); } }, 20000);
      renderDeck();
      try { await client.request("control.live_edge", {}); }
      catch (err) {
        if (rejoin === mine) endRejoin();
        renderDeck();
        showToast(err?.code === "LIVE_PAUSED" ? "info" : "error", err?.message || "没能回到最新画面");
      }
    }

    function applyHistory(raw, full = false) {
      historyRevision++;
      const norm = normalizeHistoryState(raw);
      st.historyEnabled = norm.enabled;
      st.historyWarning = typeof raw?.warning === "string" ? raw.warning : "";
      st.history = norm.enabled ? norm.items : [];
      if (!st.history.length) st.historyExpanded = false;
      else if (!full && st.historyExpanded && st.history.length === 20) fetchHistoryQuietly(50);
    }

    function applySnapshot(snap) {
      if (!snap || typeof snap !== "object") return;
      if (snap.playback) applyPlayback(snap.playback);
      st.player = snap.player?.capabilities ? snap.player : null;                               // 旧宿主没有，按自带的 mpv 处理
      const apart = engine.companion();
      if (st.companion !== undefined && st.companion !== apart) chatMounted = false;            // 换了播放器，聊天区上面那排开关跟着变
      st.companion = apart;
      st.sleep = snap.sleep && typeof snap.sleep.active === "boolean" ? snap.sleep : null;      // 旧后端没有睡前定时
      if (snap.queue !== undefined) st.queue = normalizeQueuePage(snap.queue);
      if (snap.current_id !== undefined) st.currentId = snap.current_id;
      applyHistory(snap.history || { enabled: false, items: [] });
      queueMicrotask(() => { if (!destroyed) diary?.peek(); });
      if (Array.isArray(snap.plugins)) {
        st.plugins = snap.plugins.slice();
        const syncPlg = pluginById("sync");
        if (syncPlg && syncPlg.ui) applySyncState(syncPlg.ui);
        if (syncPlg && !syncPlg.enabled) applySyncState({ active: false, connecting: false });
      }
      if (snap.room && typeof snap.room === "object") {
        applySyncState(snap.room);
      }
      if (snap.appearance && typeof snap.appearance === "object") applyAppearance(snap.appearance);
    }

    async function fetchHistoryQuietly(limit) {
      if (!st.connected || !st.historyEnabled) return;
      try {
        const revision = ++historyRevision;
        const res = await client.request("history.list", { limit: limit || 50 });
        if (res && st.connected && !destroyed && revision === historyRevision) {
          applyHistory(res, true);
          if (!showPlayerStage()) renderLanding();
        }
      } catch (e) {
        // 后端尚未实现观看历史接口时静默降级，不打扰用户
      }
    }

    async function loadInitialState() {
      try {
        const res = await client.request("hello", {
          client: "yiqikan-desktop-ui/0.2.0",
          capabilities: ["desktop"],
        });
        st.connected = true;
        st.connectionError = "";
        client.request("desktop.preferences", {}).then(applyControlPreferences).catch(() => {});
        if (res && res.snapshot) {
          applySnapshot(res.snapshot);
        } else if (res) {
          applySnapshot(res);
        }
        // 核心准则：仅当已有影片在播时才进入放映视图；已进房但无片时留在房间大厅
        if (st.playback.loaded && !compactByChoice) {
          st.view = "player";
          if (st.room.active) st.sideTab = "room";
        } else {
          st.view = "home";
          if (st.room.active) {
            st.sideTab = "room";
            st.listScope = "room";
          }
        }
        renderAll();
        fetchTrashQuietly("personal");
        if (st.room.active) fetchTrashQuietly("room");
        client.request("window.state", {}).then(function (ws) {
          if (destroyed || !ws || typeof ws !== "object") return;
          let changed = false;
          if (ws.role && ["combined", "player", "panel"].indexOf(ws.role) >= 0 && ws.role !== st.role) {
            st.role = ws.role;
            changed = true;
          }
          placeSeam(ws);
          if (ws.docked && ["right", "left", "none"].indexOf(ws.docked) >= 0 && ws.docked !== st.docked) {
            st.docked = ws.docked;
            changed = true;
          }
          if (typeof ws.player_visible === "boolean" && ws.player_visible !== st.playerVisible) {
            st.playerVisible = ws.player_visible;
            changed = true;
          }
          if (typeof ws.panel_visible === "boolean" && ws.panel_visible !== st.panelVisible) {
            st.panelVisible = ws.panel_visible;
            changed = true;
          }
          if (changed) renderAll();
        }).catch(function () {});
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
      if (type === "window.gesture" && payload.kind === "middle") {
        const r = elVideoSlot.getBoundingClientRect();
        explodeAt(r.left + r.width * payload.x, r.top + r.height * payload.y);
        return;
      }
      if (type === "plugin.event" && payload?.name === "room.dub" && payload.plugin_id === "sync") return liveRoom.heard(payload.data);
      if (type === "plugin.event" && payload?.name === "room.pulse" && payload.plugin_id === "sync") return pulse?.heard(payload.data);
      if (hall && hall.event(type, payload)) return;
      if (type.indexOf("window.") === 0) tools.event(type, payload);

      if (type === "state.snapshot") {
        st.connected = true;
        st.connectionError = "";
        applySnapshot(payload);
        renderAll();
      } else if (type === "playback.updated") {
        const wasLoaded = st.playback.loaded;
        const wasLoading = st.playback.loading;
        const previous = st.playback;
        const previousItem = previous.item_id;
        applyPlayback(payload);
        if (st.room.countdownAvailable && (previous.paused !== st.playback.paused || previous.ready !== st.playback.ready ||
            previous.buffering !== st.playback.buffering || previous.ended !== st.playback.ended)) {
          rest.paint();
          if (st.sideTab === "room") renderSideBody();
        }
        if (previous.shield !== st.playback.shield) shield.sync();
        if (previous.ended !== st.playback.ended || previous.ready !== st.playback.ready || wasLoaded !== st.playback.loaded || previousItem !== st.playback.item_id || st.playback.ended && JSON.stringify(previous.ending_next || null) !== JSON.stringify(st.playback.ending_next)) queueMicrotask(showsChanged);
        else if (st.room.spotlight) spot?.tick();
        if (st.playback.loading || (!wasLoaded && st.playback.loaded) ||
            (st.playback.item_id && previousItem !== st.playback.item_id)) discardRetry();
        if (!wasLoaded && st.playback.loaded && st.view === "home" && !st.room.waiting &&
            !(st.room.following && compactByChoice) && (!st.drawer || st.room.following)) {
          // 仅主动点播或已选择跟随的成员展开，保留用户手动收起的视图。
          st.view = "player";
          renderAll();
          return;
        }
        if (wasLoaded !== st.playback.loaded || wasLoading !== st.playback.loading) {
          if (!st.playback.loaded && !st.loadingLabel && !st.playback.replacing && !(st.role === "panel" && st.playerExpanded)) {
            st.view = "home";
          }
          renderAll();
          return;
        }
        // 收起时仍接收完整心跳并处理换片、片尾、错误。再次显示会由 window.state
        // 用最新进度重绘，后台不必反复改写不可见的播控和标题。
        if (st.role === "player" && st.playerVisible === false && previousItem === st.playback.item_id) return;
        // 一秒一次的心跳通常只改进度。两页都保留完整状态，只有可见的轨道或
        // 播报时间需要刷新。个人暂停时公共时钟仍在走，不能只比较个人位置。
        const next = st.playback;
        if (next.loaded && !st.loadingLabel &&
            Object.keys(next).every(k => k === "pos" || k === "buffered_until" || Object.is(next[k], previous[k]))) {
          if (showPlayerStage()) { renderTimes(); moveSideSeen(); }
          else if (next.pos !== previous.pos) updateLandingTime();
          if (next.pos !== previous.pos) tools.tick?.();
          // A paused seek can arrive as a position-only update. The hall
          // must resample that frame without polling during normal pauses.
          if (next.paused && next.pos !== previous.pos) hall?.update();
          return;
        }
        renderDeck();
        renderVideoSlot();
        renderHeader();
        moveSideSeen();
        if (previous.ended !== next.ended && (next.live || previous.live) || Boolean(previous.audio_stalled) !== Boolean(next.audio_stalled)) renderStageBanner();
        if (!showPlayerStage()) {
          if (previous.live !== next.live) renderLanding();
          updateLandingPlaybackText();
        }
        hall?.update();
      } else if (type === "sleep.updated") {
        if (st.sleep && typeof payload?.active === "boolean") { st.sleep = payload; tools.sleepChanged(); }
      } else if (type === "bookmark.updated") {
        tools.marks?.updated(payload?.entry);
      } else if (type === "replay.updated" || type === "replay.cue") {
        tools.replay?.event(type, payload);
      } else if (type === "appearance.updated") {
        applyAppearance(payload || {});
      } else if (type === "queue.updated") {
        st.queue = normalizeQueuePage(keepTitlePages(payload, st.queue.items, st.queue.total, st.queue.rev));
        const share = st.drawer;
        if (share?.type === "share" && share.kind === "url" && share.item_id) {
          const item = st.queue.items.find(it => it.id === share.item_id);
          if (item && itemLabel(item) !== share.title) {
            share.title = itemLabel(item);
            elDrawer.querySelector(".yqk-info-card strong").textContent = share.title;
          }
        }
        libraryView?.changed();
        if (payload.current_id !== undefined) st.currentId = payload.current_id;
        if (st.drawer?.type === "roll") renderDrawer(false);
        renderSideBody();
        if (!showPlayerStage()) renderLanding();
      } else if (type === "library.disconnected") {
        vaultView?.disconnected();
      } else if (type === "diary.reunion") {
        reunion?.receive(payload);
      } else if (type === "diary.updated") {
        reunion?.forget();
        diary?.heard(type);
      } else if (type === "history.updated") {
        applyHistory(payload);
        if (!showPlayerStage()) renderLanding();
      } else if (type === "trash.updated") {
        st.trash.personal = normalizeTrashPage(payload);
        libraryView?.changed();
        if (st.drawer && st.drawer.type === "trash") renderDrawer(true);
        if (!showPlayerStage()) renderLanding();
        renderSideBody();
      } else if (type === "preferences.updated") {
        applyControlPreferences(payload);
      } else if (type === "window.preferences") {
        const nextEnd = END_MODES.indexOf(payload.end) >= 0 ? payload.end : st.prefs.end;
        const nextFollow = FOLLOW_MODES.indexOf(payload.follow) >= 0 ? payload.follow : st.prefs.follow;
        Object.assign(st.prefs, { end: nextEnd, follow: nextFollow });
        try {
          global.localStorage.setItem("yqk.end", nextEnd);
          global.localStorage.setItem("yqk.follow", nextFollow);
        } catch (e) {}
        if (st.drawer && st.drawer.type === "settings") renderDrawer(true);
      } else if (type === "window.presentation" || type === "window.state") {
        let changed = false;
        if (payload.role && ["combined", "player", "panel"].indexOf(payload.role) >= 0 && payload.role !== st.role) {
          st.role = payload.role;
          changed = true;
        }
        if ("components" in payload) st.components = payload.components === true;
        if ("screenshot_clipboard" in payload) st.shotClipboard = payload.screenshot_clipboard === true;
        if ("updates" in payload) {
          const old = st.updates;
          st.updates = payload.updates;
          updater?.changed();
          if (old?.available !== st.updates?.available || old?.enabled !== st.updates?.enabled) {
            renderHeader();
            // The release check may finish after the settings drawer opens.
            if (st.drawer?.type === "settings") renderDrawer(true);
          }
        }
        placeSeam(payload);
        if (payload.docked && ["right", "left", "none"].indexOf(payload.docked) >= 0 && payload.docked !== st.docked) {
          st.docked = payload.docked;
          changed = true;
        }
        if ((st.role === "player" && payload.player_visible === false) ||
            (st.role === "panel" && payload.panel_visible === false) ||
            (st.role !== "panel" && payload.pip)) {
          boom.abort();
          endSeekDrag();
        }
        if (typeof payload.player_visible === "boolean" && payload.player_visible !== st.playerVisible) {
          st.playerVisible = payload.player_visible;
          if (!payload.player_visible && st.role === "panel" && st.playerExpanded) {
            st.playerExpanded = false;
            if (!st.playback.loaded) st.view = "home";
          }
          changed = true;
        }
        if (typeof payload.panel_visible === "boolean" && payload.panel_visible !== st.panelVisible) {
          st.panelVisible = payload.panel_visible;
          changed = true;
        }
        if (changed) renderAll();
        else shield.sync();
      } else if (type === "plugin.event" && payload.plugin_id === "market") {
        if (marketView) marketView.changed(payload.data);
      } else if (type === "plugin.event" && payload.plugin_id === "danmaku" && payload.name === "settings") {
        // Keep edits in the open popover intact. The next open sees both windows' changes.
        const dm = pluginById("danmaku");
        if (dm && dm.enabled && payload.data?.settings) dm.ui = payload.data;
      } else if (type === "window.update_progress") {
        st.updates = payload;                              // 一秒来好几次，只改数字
        updater?.changed();
        paintUpdate();
      } else if (type === "window.component_progress") {
        parts?.took(payload);
      } else if (type === "ui.toast") {
        // 房间广播可能晚于删除回执。保留发起者的撤销入口，仍及时展示警告和错误。
        if (st.toast?.action?.act === "undo-trash" && (!payload.level || payload.level === "info")) return;
        // 私有片库使用房间占位条目，原本的 /rescan 找不到远端片源。
        if (ability("webdav") && /^找不到文件：私有片库影片 · [0-9a-f]{4} 。把它放进媒体文件夹（media_dirs）后输入 \/rescan$/.test(payload.text))
          return showToast("info", "朋友从私有片库分享了影片，请匹配你自己的片源。");
        if (ability("webdav") && payload.text === "这个只有你自己在看，没有分享到房间。/share 分享给大家，/back 回到房间的视频")
          return showToast("info", "正在自己看，房间里的影片没有变化。");
        if (/输入 \/rescan$/.test(payload.text)) return;       // 这句是给命令行看的。缺哪部、怎么办，横幅上都有
        showToast(payload.level || "info", payload.text || "", /需要 Deno/.test(payload.text) && parts?.on() ? FIX : undefined);
      } else if (type === "window.drag") {
        if (payload.active) boom.abort();
        const active = Boolean(payload.active) && !st.drawer && !st.locked;
        setDropState({
          active: active,
          side: payload.side || "",
          scope: "personal",
          index: Number.isInteger(payload.index) ? payload.index : undefined,
        });
        if (active) showDragBackdrop();
      } else if (type === "connection.state") {
        const wasDisconnected = !st.connected;
        st.connected = Boolean(payload.connected);
        if (!st.connected) reunion?.forget();
        st.connectionError = st.connected ? "" : (payload.reason || "与本机桥的连接已断开");
        renderStageBanner();
        renderHeader();
        if (st.connected && wasDisconnected) {
          historyRevision++;
          showToast("ok", "已重新连接");
          loadInitialState();
        } else if (!st.connected) {
          boom.abort();
          loadAttempt++;
          discardRetry();
          cancelTransition();
          clearDragBackdrop();
          setDropState({ active: false });
          st.loadingLabel = "";
          readyTimedOut = false;
          if (readyTimeout) { clearTimeout(readyTimeout); readyTimeout = null; }
          st.toast = null;
          renderToast();
        }
      } else if (type === "window.fullscreen_changed") {
        st.fullscreen = Boolean(payload.enabled);
        renderHeader();
        renderDeck();
        renderSideEar();
      } else if (type === "plugin.event" && payload.plugin_id === "sync") {
        const name = payload.name;
        const data = payload.data || {};
        if (name === "room.state") {
          applySyncState(data);
          renderAll();
        } else if (name === "room.members") {
          if (Array.isArray(data.members)) st.room.members = data.members.slice();
          reunion?.changed();
          if (!showPlayerStage() && elLanding.querySelector(".yqk-reunion")) renderLanding();
          renderHeader();
          renderSideBody();
          hall?.update();
          presence?.changed();
        } else if (name === "room.playlist") {
          if (Array.isArray(data.items)) setRoomPage(data);
          if (st.drawer?.type === "roll") renderDrawer(false);
          renderStageBanner();
          renderSideBody();
          if (!showPlayerStage()) renderLanding();
        } else if (name === "coop_signal") {
          metro?.signal(data);
        } else if (name === "spotlight_signal") {
          spot?.signal(data);
        } else if (name === "room.bell") {
          rest.bell(data);
        } else if (name === "room.spoiler") {
          capsules.receive(data);
        } else if (name === "room.chat") {
          if (!st.room.active) return;
          st.room.chat.push(data);
          if (st.room.chat.length > 300) st.room.chat.shift();
          renderChatMessagesOnly(data);
        } else if (name === "room.missing_file") {
          st.room.missingFile = data.name || "当前房间视频";
          renderStageBanner();
        } else if (name === "room.trash") {
          const page = normalizeTrashPage(data);
          st.trash.room = page;
          st.room.trashCount = page.total;
          if (st.drawer && st.drawer.type === "trash") renderDrawer(true);
          if (!showPlayerStage()) renderLanding();
          renderSideBody();
        } else if (name === "room.disconnected") {
          st.room.syncText = "重连中…";
          reunion?.forget();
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
      const previousView = st.view;
      if (tools.replay?.hold()) return false;               // 陪看的反应还没带走，先提醒一次
      const attempt = ++loadAttempt;
      discardRetry();
      cancelTransition();
      clearDragBackdrop();
      st.view = "player";
      st.loadingLabel = o.title || extractHost(cleanInput) || "影片";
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
        if (destroyed || attempt !== loadAttempt) return false;
        st.loadingLabel = "";
        if (data && data.status === "loaded") {
          st.currentId = data.item_id || null;
          st.playback.loaded = true;
          if (st.room.active) {
            st.room.following = false;
          }
          if (st.drawer && (st.drawer.type === "trust" || st.drawer.type === "url" || st.drawer.type === "open")) {
            closeDrawer();
          }
          renderAll();
          return true;
        }
        st.view = previousView;
        st.lastLoadError = "播放器未确认加载完成";
        showToast("error", st.lastLoadError);
        renderAll();
        return false;
      } catch (err) {
        if (destroyed || attempt !== loadAttempt) return false;
        st.loadingLabel = "";
        st.view = previousView;
        if (err && err.code === "UNTRUSTED_DOMAIN") {
          const host = err.host || extractHost(cleanInput) || "未知网站";
          openDrawer({
            type: "trust",
            kind: "open",
            host: host,
            input: cleanInput,
            title: o.title || "",
            start_pos: payload.start_pos,
            message: err.message || ("网站 " + host + " 不在信任列表里，确认后放行本次播放"),
          });
          renderAll();
          return false;
        }
        offerRetry(err, "加载失败", () => requestOpen(cleanInput, {
          title: payload.title, start_pos: payload.start_pos, add_to_queue: payload.add_to_queue
        }));
        renderAll();
        return false;
      }
    }

    async function requestQueueSelect(id, opts) {
      const o = opts || {};
      const item = st.queue.items.find(function (x) { return x.id === id; }) || o.item;
      const previousView = st.view;
      if (tools.replay?.hold()) return false;               // 陪看的反应还没带走，先提醒一次
      const attempt = ++loadAttempt;
      discardRetry();
      cancelTransition();
      clearDragBackdrop();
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
        if (destroyed || attempt !== loadAttempt) return false;
        st.loadingLabel = "";
        if (data && data.status === "loaded") {
          st.currentId = data.item_id === undefined ? id : data.item_id;
          st.playback.loaded = true;
          if (st.room.active) {
            st.room.following = false;
          }
          if (st.drawer && st.drawer.type === "trust") closeDrawer();
          renderAll();
          return true;
        }
        st.view = previousView;
        st.lastLoadError = "播放器未确认加载完成";
        showToast("error", st.lastLoadError);
        renderAll();
        return false;
      } catch (err) {
        if (destroyed || attempt !== loadAttempt) return false;
        st.loadingLabel = "";
        st.view = previousView;
        if (err && err.code === "UNTRUSTED_DOMAIN") {
          const host = err.host || item?.host || (item && extractHost(item.uri)) || "未知网站";
          openDrawer({
            type: "trust",
            kind: "select",
            id: id,
            host: host,
            title: item ? itemLabel(item) : "",
            message: err.message || ("网站 " + host + " 不在信任列表里，确认后放行本次播放"),
          });
          renderAll();
          return false;
        }
        offerRetry(err, "切换播放失败", () => requestQueueSelect(id));
        renderAll();
        return false;
      }
    }

    async function requestHistoryResume(historyId, opts) {
      const o = opts || {};
      const entry = o.moment ? { title: "重温这一刻" } : st.history.find(function (h) { return h.id === historyId; });
      if (!entry) return false;
      if (tools.replay?.hold()) return false;               // 陪看的反应还没带走，先提醒一次
      const attempt = ++loadAttempt;
      discardRetry();
      cancelTransition();
      clearDragBackdrop();
      const prevView = st.view;
      st.loadingLabel = entry.title || "继续观看";
      st.lastLoadError = "";
      if (!st.playback.loaded) st.view = "player";
      renderAll();
      const payload = { id: entry.id, trust_once: Boolean(o.trust_once) };
      if (payload.trust_once && o.trust_host) {
        payload.trust_host = String(o.trust_host).trim().toLowerCase();
      }
      try {
        const data = o.moment ? await client.request("diary.revisit", { ...o.moment, confirm: true })
                              : await client.request("history.resume", payload);
        if (destroyed || attempt !== loadAttempt) return false;
        st.loadingLabel = "";
        if (data && data.status === "loaded") {
          st.currentId = data.item_id || null;
          st.playback.loaded = true;
          st.view = "player";
          if (st.room.active) st.room.following = false;
          if (st.drawer && st.drawer.type === "trust") closeDrawer();
          renderAll();
          return true;
        }
        st.view = prevView;
        if (o.moment && data?.available === false) showToast("warn", "原片已不在片单或最近看过里");
        else showToast("error", "播放器未确认加载完成");
        renderAll();
        return false;
      } catch (err) {
        if (destroyed || attempt !== loadAttempt) return false;
        st.loadingLabel = "";
        if (o.moment) {
          st.view = prevView;
          showToast("warn", err?.message || "暂时无法重温这一刻");
          renderAll();
          return false;
        }
        if (err && err.code === "UNTRUSTED_DOMAIN") {
          st.view = prevView;
          const host = err.host || entry.host || "未知网站";
          openDrawer({
            type: "trust",
            kind: "history",
            id: entry.id,
            host: host,
            title: entry.title,
            message: err.message || ("网站 " + host + " 不在信任列表里，确认后放行本次播放"),
          });
          renderAll();
          return false;
        }
        // 失败时保留原列表和房间同步状态，不强制踢离
        st.view = prevView;
        offerRetry(err, "续播失败，请确认文件仍在原位置", () => requestHistoryResume(historyId));
        renderAll();
        return false;
      }
    }

    function finishUrlAdd(scope) {
      st.listScope = scope;
      st.sideTab = "list";
      closeDrawer();
      renderAll();
      showToast("ok", scope === "room" ? "已加入房间片单" : "已加入我的片单");
    }

    async function requestQueueAdd(input, title) {
      const drawer = st.drawer;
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
        if (!destroyed && drawer?.type === "url" && drawer === st.drawer) finishUrlAdd("personal");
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
        if (res.subtitle) {
          if (st.drawer && st.drawer.type === "open") closeDrawer();
          showToast("success", "已加载本地字幕，仅自己可见");
          return;
        }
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
        }
      } catch (err) {
        showToast("error", (err && err.message) || "打开文件选择器失败");
      }
    }

    /** 一整季放在同一个文件夹里，一次加进自己的片单。只加，不开始播放。选文件夹的窗口在宿主那边，路径不经过网页。 */
    function folderImported({ added, duplicates }, from = "这个文件夹") {
      showToast(added ? "ok" : "info", added ? "我的片单加了 " + added + " 部" + (duplicates ? "，另外 " + duplicates + " 部本来就在里面" : "") : from + "里的影片都已经在片单里了");
    }
    /** 别的播放器存的 M3U 清单。只收清单旁边和下级文件夹里的本机视频，有一行不对就整份不加。 */
    const WRONG_LIST = { HLS_PLAYLIST: "这是在线视频的播放清单，不用下载。直接粘贴那个网址就能看", INVALID_PLAYLIST: "这份列表里有打不开的影片，一部都没加。它只能指向列表旁边或下级文件夹里的本机视频",
      PLAYLIST_TOO_LARGE: "这份列表太长了，一次最多 200 部，拆开再导" };
    const listFailed = err => showToast("warn", WRONG_LIST[err?.code] || err?.message || "没能导入这份播放列表", err?.code === "HLS_PLAYLIST" && engine.can("online_video") ? { act: "drawer-url", label: "粘贴链接" } : undefined);
    async function pickPlaylist() {
      try {
        const got = await client.request("window.open_playlist", {});
        if (!got || got.cancelled) return;
        if (st.drawer?.type === "open") closeDrawer();
        folderImported(got, "这份播放列表");
      } catch (err) { listFailed(err); }
    }
    let choosingFolder = false;
    async function pickFolder() {
      if (choosingFolder) return;
      choosingFolder = true;
      try {
        const got = await client.request("window.open_folder", {});
        if (!got || got.cancelled) return;
        if (st.drawer?.type === "open") closeDrawer();
        folderImported(got);
      } catch (err) {
        showToast("warn", (err && err.message) || "没能导入这个文件夹，请再试一次");
      } finally { choosingFolder = false; }
    }

    async function syncCall(action, args) {
      // A WebView request can arrive after the other window has changed rooms.
      if (/^room\.(?:add|chat|act|look|art_get|art_put|remove|select|move|collect|trash_(?:restore|purge|clear))$/.test(action)) {
        args = { room_session: st.room.session ?? null, ...args };
      }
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
        showToast("ok", "邀请已复制");
      } catch (e) {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          try {
            await navigator.clipboard.writeText(text);
            showToast("ok", "邀请已复制");
            return;
          } catch (e2) {}
        }
        showToast("warn", "自动复制失败，请手动选中复制");
      }
    }

    // -------------------------------------------------------- 局部渲染函数
    function renderToast() {
      if (!st.toast) {
        elToast.hidden = true;
        elToast.textContent = "";
        return;
      }
      const act = st.toast.action;
      elToast.hidden = false;
      elToast.className = "yqk-toast-bar " + (st.toast.level || "info");
      elToast.innerHTML =
        '<div class="yqk-toast-msg">' +
          icon(st.toast.level === "error" || st.toast.level === "warn" ? "alert" : "check", 14) +
          '<span>' + esc(st.toast.text) + '</span>' +
        '</div>' +
        '<div class="yqk-toast-ops">' +
          (act
            ? '<button type="button" class="yqk-btn plain sm" data-act="' + esc(act.act) + '" data-id="' + esc(act.id || "") + '" data-scope="' + esc(act.scope || "") + '">' +
                (act.act.startsWith("undo") ? icon("undo", 13) : "") + esc(act.label || "撤销") + '</button>'
            : "") +
          '<button type="button" class="yqk-btn icon sm quiet" data-act="dismiss-toast" aria-label="关闭提示">' +
            icon("close", 14) +
          '</button>' +
        '</div>';
    }

    function themeIconName() {
      if (st.theme === "light") return "sun";
      if (st.theme === "dark") return "moon";
      return "contrast";
    }

    // Reuse the title bar. No extra video hole or overlay on top of the picture.
    const hint = document.createElement("div");
    hint.className = "yqk-rewind-space";
    hint.innerHTML = '<div id="yqk-rewind-hint" role="status" hidden>' +
      '<span><span class="rewind-long">漏听一句？按住 </span><kbd>Shift</kbd> 拖<span class="rewind-long">进度条或点足迹，</span><span class="rewind-short">动 · </span>只回看自己<span class="rewind-long">的进度</span></span>' +
      '<button class="yqk-btn sm" type="button" data-act="rewind-ack">知道了</button></div>';
    const tip = hint.firstElementChild;
    let savingHint = false, wasReplaying = false, promptedSession;
    async function acknowledgeRewind() {
      if (savingHint || st.prefs.rewind_seen) return;
      savingHint = true;
      tip.hidden = true;
      hint.remove();
      await savePreferences({ rewind_seen: true });
      savingHint = false;
      refreshRewindHint();
    }
    function refreshRewindHint() {
      if (destroyed || !st.prefs.ready) return;
      const r = st.room, pb = st.playback;
      const used = r.active && r.replay && !wasReplaying;
      wasReplaying = r.active && r.replay;
      if (st.prefs.rewind_seen) promptedSession = undefined;
      if (used && !savingHint && !st.prefs.rewind_seen && st.role !== "panel") {
        acknowledgeRewind();
        return;
      }
      const show = !savingHint && !st.prefs.rewind_seen && r.active && r.following &&
        !r.connecting && !r.waiting && !r.loading && r.currentItemId != null && !pb.live &&
        pb.loaded && pb.ready && !pb.loading && !pb.ended && pb.dur > 0 &&
        showPlayerStage() && !st.companion && st.playerVisible !== false && !st.pip;
      if (!show) {
        if (!tip.hidden) { tip.hidden = true; hint.remove(); }
        return;
      }
      if (!hint.parentElement) elHeader.firstElementChild?.after(hint);
      tip.hidden = false;
      if (promptedSession !== r.session) {
        promptedSession = r.session;
        tools.event("window.pointer", { active: true, bottom: false, top: true });
      }
    }

    function renderHeader() {
      const inPlayer = showPlayerStage();
      const inRoom = st.room.active;
      const following = st.room.following;
      const syncEnabled = isPluginEnabled("sync") || !st.plugins.length;

      // 顶栏左：未播或独立播放器窗为品牌标识，一体窗播片中为「← 选片」（仅切视图，不改播放与房间状态）
      const leftHtml =
        '<div class="yqk-header-group">' +
          (inPlayer && st.role !== "player"
            ? '<button type="button" class="yqk-logo" data-act="go-home" title="返回选片（不中断当前播放）">' +
                icon("back", 17) + '<span>选片</span></button>'
            : '<button type="button" class="yqk-logo" data-act="go-home" title="一起看">' +
                logo(22) + '<span>一起看</span></button>') +
          (inRoom
            ? '<span class="yqk-crumb-sep">/</span><span class="yqk-crumb-room">' + esc(st.room.name || "放映室") + '</span>'
            : "") +
        '</div>';

      // 顶栏右：全应用唯一的房间入口 + 轻量外观与侧栏开关
      // 面板就在旁边时，房间、邀请和退出都在它上面，放映窗不重复摆
      const beside = st.role === "player" && st.panelVisible !== false && !st.fullscreen;
      const leaveHtml = beside ? "" :
        '<button type="button" class="yqk-btn sm" data-act="drawer-leave" title="退出房间">' + (inPlayer ? "退出房间" : "退出") + '</button>';
      let rightRoomHtml = "";
      if (inRoom && st.room.connecting) {
        rightRoomHtml = '<span class="yqk-connecting" role="status">重连中</span>' + leaveHtml;
      } else if (inRoom) {
        // 有人卡住或者走开了，头像上套个圈，人数那儿换成他怎么了
        const online = roomOnline(), top = presenceOf.worst(st.room.members, online);
        const stack = st.room.members.slice(0, 3).map(function (m) {
          const now = m.me ? null : presenceOf.read(m, online), ring = now?.stuck ? " is-stuck" : now?.state === "away" ? " is-away" : "";
          return ring ? avatar(m.name, 22).replace('class="yqk-avatar', 'class="yqk-avatar' + ring) : avatar(m.name, 22);
        }).join("");
        rightRoomHtml =
          '<div class="yqk-peers">' +
            '<div class="yqk-peer-stack">' + stack + '</div>' +
            (top
              ? '<span class="yqk-who ' + (top.stuck ? top.state === "missing" ? "warn" : "busy" : top.state === "away" ? "away" : "") + '">' +
                  '<b>' + esc(top.same > 1 ? top.same + " 人" : top.name) + '</b>' + top.text + '</span>'
              : '<span class="yqk-num">' + st.room.members.length + ' 人</span>') +
          '</div>' +
          (beside ? "" : '<button type="button" class="yqk-btn sm" data-act="drawer-invite">邀请</button>') +
          (following && st.playback.loaded
            ? '<button type="button" class="yqk-btn sm" data-act="mode-solo" title="独自浏览或回看，不影响朋友">自己看</button>'
            : "") + leaveHtml;
      } else if (!beside) {
        rightRoomHtml =
          '<button type="button" class="yqk-btn sm" data-act="drawer-room" aria-controls="yqk-drawer" title="加入或创建房间"' +
          (!syncEnabled ? " disabled" : "") + '>' + icon("users", 15) + '房间</button>';
      }

      quick.hidden = inPlayer;
      if (!inPlayer) {
        // 面板只有三百多像素宽。进了房，地方都让给房间名，标志先收起来。
        const name = esc(st.room.name || "放映室");
        const top = '<div class="panel-grip" title="按住拖动窗口">' + icon("grip", 13) +
          (inRoom ? '<span title="' + name + '">' + name + '</span></div>' : logo(19) + '<span>一起看</span></div>') +
          '<div class="panel-room">' + rightRoomHtml + '</div>' +
          (client.panelCommand ? '<div class="panel-caption">' +
            '<button type="button" class="yqk-btn icon sm" data-act="win-pin" title="' + (panelPinned ? '取消面板置顶' : '面板置顶') + '" aria-label="面板置顶" aria-pressed="' + panelPinned + '"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M13 3l8 8-3 1-4 4-1 4-9-9 4-1 4-4zM9 15l-6 6"/></svg></button>' +
            '<button type="button" class="yqk-btn icon sm" data-act="win-min" title="最小化" aria-label="最小化"><svg width="12" height="12"><path d="M1 6h10" stroke="currentColor"/></svg></button>' +
            '<button type="button" class="yqk-btn icon sm" data-act="win-close" title="退出一起看" aria-label="退出一起看">' + icon("close", 14) + '</button></div>' : '');
        if (headerContent !== top) {
          headerContent = top;
          elHeader.innerHTML = top;
        }
        const update = st.updates?.enabled && st.role !== "player" ? st.updates.available : null;
        const net = engine.can("online_video"), kit = st.theme + net;
        if (quick.dataset.theme !== kit) {
          quick.dataset.theme = kit;
          quick.innerHTML =
            '<button type="button" class="yqk-btn sm" data-act="pick-file-play" title="打开本地影片">' + icon("folder", 15) + '打开文件</button>' +
            (net ? '<button type="button" class="yqk-btn sm" data-act="drawer-url" title="粘贴视频链接（Ctrl+V）">' + icon("link", 14) + '链接</button>' : "") +
            '<button type="button" class="yqk-btn sm" data-act="pick-file-queue" aria-label="存片单" title="添加本地文件到我的片单">' + icon("plus", 14) + '<span>存片单</span></button>' +
            '<button type="button" class="yqk-btn icon sm" data-act="cycle-theme" title="' + esc(THEME_LABELS[st.theme]) + '">' + icon(themeIconName(), 15) + '</button>' +
            '<button type="button" class="yqk-btn icon sm" data-act="drawer-settings" title="偏好设置">' + icon("settings", 15) + '</button>' +
            '<button type="button" class="yqk-btn icon sm" data-act="drawer-plugins" title="插件设置">' + icon("plug", 15) + '</button>';
        }
        // A late release check must not replace the button under the user's keyboard focus.
        const previous = quick.querySelector("[data-act=open-update]");
        if ((previous?.dataset.value || null) !== update) {
          previous?.remove();
          if (update) {
            const label = esc("更新到 " + update + (updater?.can() ? "" : " · 在 GitHub 查看版本说明和下载"));
            quick.insertAdjacentHTML("beforeend",
              '<button type="button" class="yqk-btn sm primary" data-act="open-update" data-value="' + esc(update) +
              '" title="' + label + '" aria-label="' + label + '">' + icon("download", 15) + '<span>更新</span></button>');
          }
        }
        paintUpdate();
        return;
      }
      quick.replaceChildren();
      delete quick.dataset.theme;
      // 双窗口放映窗顶栏不重复放外观/设置/插件（面板底栏已有）；侧栏折叠统一改到画面侧边拉耳
      const extraToolsHtml = st.role === "player"
        ? ""
        : '<span class="yqk-sep"></span>' +
          '<button type="button" class="yqk-btn icon sm" data-act="cycle-theme" title="' + esc(THEME_LABELS[st.theme]) + '">' +
            icon(themeIconName(), 16) +
          '</button>' +
          '<button type="button" class="yqk-btn icon sm" data-act="drawer-settings" title="偏好设置">' +
            icon("settings", 16) +
          '</button>' +
          '<button type="button" class="yqk-btn icon sm" data-act="drawer-plugins" title="插件设置">' +
            icon("plug", 16) +
          '</button>';
      const rightHtml =
        '<div class="yqk-header-group">' +
          rightRoomHtml +
          extraToolsHtml +
        '</div>';

      const content = leftHtml + rightHtml;
      if (content !== headerContent) {
        headerContent = content;
        elHeader.innerHTML = content;
        if (rearSeats) placeTitle();
        refreshRewindHint();
      }
    }

    // -------------------------------------------------------- 统一片单组件（大厅与侧栏共用，按 played 上下分组）
    function isItemPlayed(it) {
      return Boolean(it && it.played);
    }

    function moreButton(action, scope, count, total) {
      if (count >= total) return "";
      return '<button type="button" class="yqk-btn plain sm yqk-load-more" data-act="' +
        action + '" data-scope="' + scope + '">加载更多（' + count + ' / ' + total + '）</button>';
    }

    function buildUnifiedPlaylistHtml(items, scope, opts) {
      // List updates replace their item array. A latency or chat event must
      // not rebuild hundreds of rows, remove focus or interrupt a drag.
      const compact = !!opts?.compact;
      const total = scope === "room" ? st.room.playlistTotal : st.queue.total;
      const key = [items, scope, compact, total, st.playedOpen[scope], st.room.active,
        st.room.following, st.room.currentItemId, st.room.clock?.paused, st.currentId, spot?.next,
        st.room.canControl, st.room.connecting, st.playback.item_id,
        st.playback.loaded, st.playback.paused, st.playback.ended];
      if (!listRender || key.some((value, i) => value !== listRender.key[i])) {
        listRender = {key, html:buildRowGroups(items, scope, compact, total)};
      }
      return listRender.html;
    }

    function buildRowGroups(items, scope, compact, total) {
      const showRoom = scope === "room";
      const inRoom = st.room.active;

      if (!items.length) {
        return (
          '<div class="yqk-list-empty" data-list-scope="' + (showRoom ? "room" : "personal") + '">' +
            icon("list", 22) +
            '<span>' + (showRoom ? "房间片单还是空的，从「我的片单」拖入或分享一部" : "片单还是空的") + '</span>' +
          '</div>'
        );
      }

      const playNext = organizer.rows(scope, items);
      const unplayedList = [];
      const playedList = [];
      items.forEach(function (it, idx) {
        const isCur = showRoom
          ? (st.room.currentItemId != null && String(st.room.currentItemId) === String(it.id))
          : (!st.room.following && st.currentId === it.id && st.playback.loaded);
        const played = !isCur && isItemPlayed(it);
        const entry = { it: it, idx: idx, isCur: isCur, played: played };
        if (played) playedList.push(entry);
        else unplayedList.push(entry);
      });

      const renderRow = function (entry, displayPos) {
        const it = entry.it;
        const isCur = entry.isCur;
        const played = entry.played;
        const state = isCur ? "current" : played ? "played" : "new";
        const stateLabel = isCur
          ? (showRoom ? (st.room.clock && st.room.clock.paused === false ? "播放中" : "当前") : (st.playback.paused || st.playback.ended ? "当前" : "播放中"))
          : played ? "已播放" : "未播放";
        const stateAttr = showRoom
          ? 'data-room-state="' + state + '"'
          : 'data-item-state="' + state + '"';
        const metaParts = [];
        if (showRoom && spot?.next === String(it.id)) metaParts.push("下一部");
        const src = it.temporary ? "私有片库 · 临时" : sourceLabel(it);
        if (src) metaParts.push(src);
        if (showRoom && it.by) metaParts.push(it.by);
        if (typeof it.start_pos === "number" && it.start_pos > 0) metaParts.push("自 " + fmtTime(it.start_pos));
        const durText = typeof it.dur === "number" && it.dur > 0 ? fmtTime(it.dur) : "";
        // 看到哪了：正在放的跟着走，看过一半的停在断点。没开始的不画。
        const seen = isCur ? (sameAsPlaying(it, showRoom) ? playedPercent() : "") : it.dur > 0 && it.start_pos > 0 ? Math.min(100, it.start_pos / it.dur * 100).toFixed(1) + "%" : "";
        const rowCls = "yqk-row" + (isCur ? " chosen" : "") + (played ? " is-played" : "");
        const name = itemLabel(it), full = name.startsWith("本机影片 #") ? it.name : name;

        return (
          '<div class="' + rowCls + '" draggable="true" data-drag-scope="' + (showRoom ? "room" : "personal") + '" data-row-id="' + esc(it.id) + '" data-orig-idx="' + entry.idx + '">' +
            '<span class="yqk-row-grip" aria-hidden="true">' + icon("grip", 12) + '</span>' +
            (!compact ? '<span class="yqk-row-idx yqk-num">' + (isCur ? "▶" : String(displayPos + 1).padStart(2, "0")) + '</span>' : "") +
            '<button type="button" class="yqk-row-pick" data-act="' + (showRoom ? "pick-room" : "pick-personal") + '" data-scope="' + (showRoom ? "room" : "personal") + '" data-id="' + esc(it.id) + '">' +
              '<span class="yqk-row-main">' +
                '<span class="yqk-row-title" title="' + esc(full) + '">' + (compact && isCur ? "▶ " : "") + esc(name) + '</span>' +
                (metaParts.length ? '<span class="yqk-row-meta">' + esc(metaParts.join(" · ")) + '</span>' : "") +
              '</span>' +
              '<span class="yqk-room-progress" ' + stateAttr + '>' + stateLabel + '</span>' +
              (durText ? '<span class="yqk-row-dur yqk-num">' + durText + '</span>' : "") +
            '</button>' +
            '<div class="yqk-row-actions">' +
              playNext(it.id, entry.idx) +
              (!showRoom && inRoom && !it.temporary
                ? '<button type="button" class="yqk-btn icon sm quiet" data-act="drawer-share-item" data-id="' + esc(it.id) + '" title="分享到房间">' + icon("share", 14) + '</button>'
                : "") +
              '<button type="button" class="yqk-btn icon sm danger-quiet" data-act="' + (showRoom ? "rm-room-item" : "rm-personal-item") + '" data-id="' + esc(it.id) + '" title="移入回收站">' + icon("trash", 14) + '</button>' +
            '</div>' +
            (seen ? '<i class="yqk-row-seen" aria-hidden="true"><i style="width:' + seen + '"></i></i>' : "") +
          '</div>'
        );
      };

      const scopeKey = showRoom ? "room" : "personal";
      const isPlayedOpen = playedList.length > 0 && st.playedOpen[scopeKey];
      const groupTitle = unplayedList.some(entry => entry.isCur) ? "当前与未播放" : "未播放";
      const partial = items.length < total;
      const count = n => partial ? "已加载 " + n : n;
      const listAttr = ' data-list-scope="' + scopeKey + '"';
      const html =
        '<div class="yqk-group-label"' + listAttr + '><span>' + groupTitle + '</span><span class="yqk-num">' + count(unplayedList.length) + '</span></div>' +
        (unplayedList.length
          ? '<div class="yqk-rows"' + listAttr + '>' + unplayedList.map(renderRow).join("") + '</div>'
          : '<div class="yqk-group-empty"' + listAttr + '>' + (partial ? "已加载的影片都看过了" : "没有未播放的影片") + '</div>') +
        (playedList.length
          ? '<button type="button" class="yqk-group-toggle" data-act="toggle-played" data-scope="' + scopeKey + '"' + listAttr + ' aria-expanded="' + isPlayedOpen + '">' +
              '<span>已播放<span class="yqk-num">' + count(playedList.length) + '</span></span>' +
              icon(isPlayedOpen ? "down" : "right", 13) +
            '</button>' +
            '<div class="yqk-rows yqk-played-rows"' + listAttr + (isPlayedOpen ? "" : " hidden") + '>' +
              playedList.map(renderRow).join("") +
            '</div>'
          : '<div class="yqk-group-label"' + listAttr + '><span>已播放</span><span class="yqk-num">' + count(0) + '</span></div>');

      return html + moreButton(showRoom ? "room-more" : "queue-more", scope, items.length, total);
    }

    function miniLabel() {
      const together = st.room.active && st.room.following;
      if (st.companion) return (st.playback.ended ? "已播完" : together ? "房间正在放映" : "正在播放") + " · " + engine.name();
      if (st.playback.live) return st.playback.ended ? "直播已结束" : together ? "房间正在看直播" : "正在看直播";
      return st.playback.ended ? "已播完" : together ? "房间正在放映" : "正在播放";
    }
    function playedText() {
      const pb = st.playback;
      return pb.live ? (pb.paused ? "已暂停" : "直播中") : pb.dur ? fmtTime(pb.pos) + " / " + fmtTime(pb.dur) : "正在播放";
    }

    function playedPercent() {
      const { pos, dur } = st.playback;
      return (dur > 0 ? Math.max(0, Math.min(100, pos / dur * 100)) : 0).toFixed(1) + "%";
    }
    // 片单里标着「当前」的那条，是不是本机正在放的这一部。自己看别的时，房间那条的进度本机不知道。
    const sameAsPlaying = (it, room) => st.playback.loaded && st.playback.dur > 0 &&
      (room ? st.room.following && !st.room.waiting : String(st.playback.item_id) === String(it.id));
    // 侧栏里的片单看得见才动它。独立放映窗平时没有侧栏。
    const moveSideSeen = () => { if (st.sideTab === "list" && st.role !== "player" && !st.folded) moveSeen(elSideBody); };
    function moveSeen(box) {
      const line = box.querySelector(".yqk-row.chosen > .yqk-row-seen > i"), now = playedPercent();
      if (line && parseFloat(line.style.width) !== parseFloat(now)) line.style.width = now;      // 没变就不写，静止时界面不重排
    }

    // 只在数量真的增加时提示一次，重绘不算。
    function noticeTrash(box, scope, count) {
      if (count > trashSeen[scope]) motion.pop(box.querySelector(".yqk-trash-btn .yqk-mini-badge"));
      trashSeen[scope] = count;
    }

    // 外部播放器没有放映窗，进度条放在小面板里。节点一直是同一个，拖着的时候重画也不会断。
    const coSeek = document.createElement("input");
    Object.assign(coSeek, { type: "range", min: 0, max: 1, step: 0.1, className: "yqk-co-seek" });
    coSeek.setAttribute("aria-label", "播放进度");
    for (const track of [elSeek, elSeekPublic, coSeek]) {
      // Native range key handling ignores Shift and would seek the whole room in 1 s / 0.1 s steps.
      track.addEventListener("keydown", e => {
        if (e.defaultPrevented || e.ctrlKey || e.altKey || e.metaKey || !["ArrowLeft", "ArrowRight"].includes(e.key)) return;
        e.preventDefault();
        if (!track.disabled && !seekGesture && !st.drawer && !spot?.visible && !metro?.visible && !social?.visible && !diary?.visible) {
          tools.key(e, { publicTrack: track === elSeekPublic, companion: track === coSeek });
        }
      });
      for (const event of ["pointerdown", "mousedown"]) track.addEventListener(event, e => beginSeekDrag(track, e));
      for (const event of ["blur", "lostpointercapture"]) track.addEventListener(event, e => {
        if (seekGesture?.track === track) endSeekDrag(e);
      });
    }
    function paintCoSeek() {
      if (!st.companion) return;
      const { pos, dur } = st.playback, own = st.room.active && (isPrivateInRoom() || !canControlRoom());
      if (!seekGesture?.companion) { coSeek.max = dur || 1; coSeek.value = pos || 0; }
      coSeek.style.setProperty("--at", (coSeek.value / coSeek.max * 100).toFixed(1) + "%");
      const hint = !st.room.active ? "" : own ? "只影响自己" : "带着大家一起跳，按住 Shift 只动自己";
      if (coSeek.title !== hint) coSeek.title = hint;
    }
    coSeek.addEventListener("input", () => {
      if (!seekGesture) beginSeekDrag(coSeek);
      updateLandingTime();
    });
    coSeek.addEventListener("change", async () => {
      const gesture = finishSeekDrag(coSeek);
      if (!gesture) return;
      const payload = { pos: Number(coSeek.value), mode: "absolute" };
      if (st.room.active && (gesture.personal || isPrivateInRoom() || !canControlRoom())) payload.scope = "personal";
      coSeek.blur();
      const from = st.playback.pos;
      try { await client.request("control.seek", payload); tools.jump?.seeked(from, payload.pos); }
      catch (err) { showToast("error", err?.message || "跳转失败"); paintCoSeek(); }
    });

    function updateLandingTime() {
      const sub = elLanding.querySelector(".yqk-hero-sub");
      if (sub && st.playback.loaded) {
        const time = seekGesture?.companion ? fmtTime(Number(coSeek.value)) + " / " + fmtTime(st.playback.dur) : playedText();
        if (sub.textContent !== time) sub.textContent = time;
        paintCoSeek();
        const rail = elLanding.querySelector(".is-panel-only > .yqk-progress-rail > i");
        if (rail) rail.style.width = playedPercent();
        moveSeen(elLanding);
      }
    }

    function updateLandingPlaybackText() {
      updateLandingTime();
      const label = elLanding.querySelector(".yqk-mini-bar .yqk-kicker");
      if (label) label.textContent = miniLabel();
      const titleEl = elLanding.querySelector(".yqk-hero-title");
      if (titleEl && st.playback.loaded) {
        titleEl.title = playbackLabel(st.playback);
        titleEl.textContent = titleEl.title || "当前影片";
      }
      const miniToggle = elLanding.querySelector("#yqk-mini-toggle");
      const glyph = st.playback.paused ? "play" : "pause";
      if (miniToggle && miniToggle.dataset.glyph !== glyph) {
        miniToggle.dataset.glyph = glyph;
        miniToggle.innerHTML = icon(glyph, 14);
        motion.pop(miniToggle.firstElementChild);
      }
    }

    // 后台补片名会让整列重画。焦点只交还给同一片单、同一条目的同一个按钮
    const holdFocus = box => box.contains(document.activeElement) ? document.activeElement.dataset : null;
    function giveBack(box, held) { if (held?.act && held.scope && held.id) box.querySelector(`[data-act="${CSS.escape(held.act)}"][data-scope="${CSS.escape(held.scope)}"][data-id="${CSS.escape(held.id)}"]`)?.focus({ preventScroll: true }); }

    function renderLanding() {
      syncWindow();
      const visible = !showPlayerStage();
      if (!showMiniVideo() && elVideoSlot.parentElement !== elStage) {
        elDeck.before(elVideoSlot);
      }
      elLanding.hidden = !visible;
      if (!visible) {
        landingHtml = "";
        elLanding.replaceChildren();
        return;
      }

      const inRoom = st.room.active;
      const scope = inRoom ? st.listScope : "personal";
      const items = scope === "room" ? st.room.playlist : st.queue.items;
      const blocks = [];
      const trashCount = scope === "room"
        ? Math.max(st.room.trashCount || 0, st.trash.room.total || 0)
        : (st.trash.personal.total || 0);

      const resumable = st.historyEnabled ? st.history.find(function (h) { return !h.done && h.pos > 0; }) : null;
      const hasHistory = !inRoom && st.historyEnabled && st.history.length > 0;
      // 1. 若正在播放：单窗口切回选片时带右侧小窗槽；双窗口面板页仅显示精简播报与放映窗开关
      if (st.playback.loaded) {
        const isPanelOnly = st.role === "panel";
        const playerOpen = wantPlayerStage();
        const glyph = st.playback.paused ? "play" : "pause", live = st.playback.live;
        const skip = (forward, cls) => {
          if (live) return "";
          const step = st.prefs.seek_step, title = (forward ? "前进 " : "后退 ") + step + " 秒";
          return '<button type="button" class="yqk-btn quiet ' + cls + 'yqk-num" data-act="ctrl-' + (forward ? "fwd10" : "back10") +
            '" title="' + title + '" aria-label="' + title + '">' + (forward ? "+" : "-") + step + '</button>';
        };
        const bed = '<button type="button" class="yqk-btn quiet sm yqk-sleep-chip" data-act="sleep-cancel" title="睡前定时，点一下取消"' + (tools.sleepLabel() ? "" : " hidden") + '>' + icon("sleep", 14) + '<span class="yqk-num">' + tools.sleepLabel() + '</span></button>';
        const tool = (kind, glyph, hint) => '<button type="button" class="yqk-btn icon quiet sm" data-tool="' + kind + '" title="' + hint + '" aria-label="' + hint + '">' + icon(glyph, 15) + '</button>';
        const latest = live && !st.playback.ended ? '<button type="button" class="yqk-btn quiet sm" data-act="ctrl-live" title="跳到最新画面，只影响自己">回到最新</button>' : "";
        blocks.push(
          '<section class="yqk-mini-bar' + (isPanelOnly ? " is-panel-only" : "") + '">' +
            '<div class="yqk-mini-meta">' +
              '<span class="yqk-kicker">' + miniLabel() + '</span>' +
              '<div class="yqk-hero-title" title="' + esc(playbackLabel(st.playback)) + '">' + esc(playbackLabel(st.playback) || "当前影片") + '</div>' +
              '<div class="yqk-hero-sub yqk-num">' +
                playedText() +
              '</div>' +
              (st.companion && st.playback.dur > 0 ? '<div class="yqk-co-slot"></div>' : "") +
              '<div class="yqk-mini-actions">' +
                (isPanelOnly
                  ? (st.companion ? "" : playerOpen
                      ? '<button type="button" class="yqk-btn plain sm" data-act="go-home">收起放映窗</button>'
                      : '<button type="button" class="yqk-btn primary sm" data-act="go-player">' + icon("play", 14) + '显示放映窗</button>') +
                    skip(false, "sm ") +
                    '<button type="button" class="yqk-btn icon quiet sm" id="yqk-mini-toggle" data-glyph="' + glyph + '" data-act="ctrl-toggle" title="播放 / 暂停" aria-label="播放 / 暂停">' + icon(glyph, 14) + '</button>' +
                    skip(true, "sm ") + latest +
                    (tools.nextChip?.() ? '<button type="button" class="yqk-btn quiet sm" data-tool="next" title="下一集：' + esc(tools.nextChip()) + '">' + icon("next", 14) + '下一集</button>' : "") + bed +
                    (st.companion ? '<span class="yqk-co-tools">' + (tools.marks?.on() ? tool("marks", "flag", "书签") : "") +
                      (tools.align?.on() ? tool("align", "clap", "片源校准" + (tools.align.chip() ? "，" + tools.align.chip() : "")) : "") +
                      (ability("audio_delay") || ability("audio_tracks") ? tool("audio", "wave", !ability("audio_tracks") ? "声音早晚" : ability("audio_delay") ? "音轨和声音早晚" : "音轨") : "") + tool("sleep", "sleep", "睡前定时") + '<button type="button" class="yqk-btn quiet sm yqk-num yqk-nitro" data-nitro hidden></button></span>' : "")
                  : '<button type="button" class="yqk-btn primary sm" data-act="go-player">' + icon("play", 14) + '回到大画面</button>') +
              '</div>' +
            '</div>' +
            (isPanelOnly
              ? (st.playback.dur > 0 && !st.companion ? '<div class="yqk-progress-rail" aria-hidden="true"><i style="width:' + playedPercent() + '"></i></div>' : "")
              : '<div class="yqk-mini-slot-shell">' +
                  '<div class="yqk-mini-spacer"></div>' +
                  '<div class="yqk-mini-dock-ctrl">' +
                    skip(false, "") +
                    '<button type="button" class="yqk-btn quiet" id="yqk-mini-toggle" data-glyph="' + glyph + '" data-act="ctrl-toggle" title="播放 / 暂停">' + icon(glyph, 14) + '</button>' +
                    skip(true, "") + latest +
                  '</div>' +
                '</div>') +
          '</section>'
        );
      } else if (!inRoom && resumable) {
        // 2. 无正在播放且未进房、存在未看完（done: false）的本机历史时：展示「继续观看」
        const pct = resumable.dur > 0 ? Math.max(0, Math.min(100, (resumable.pos / resumable.dur) * 100)) : 0;
        blocks.push(
          '<section class="yqk-resume" id="yqk-resume">' +
            '<div class="yqk-resume-card">' +
              '<div class="yqk-resume-info">' +
                '<span class="yqk-kicker">继续观看</span>' +
                '<div class="yqk-hero-title" title="' + esc(resumable.title) + '">' + esc(resumable.title) + '</div>' +
                '<div class="yqk-resume-progress yqk-num">' +
                  '<span>' + fmtTime(resumable.pos) + (resumable.dur > 0 ? " / " + fmtTime(resumable.dur) : "") + '</span>' +
                  (resumable.dur > 0 ? '<div class="yqk-progress-rail"><i style="width:' + pct.toFixed(1) + '%"></i></div>' : "") +
                '</div>' +
              '</div>' +
              '<div class="yqk-resume-actions">' +
                '<button type="button" class="yqk-btn primary" data-act="history-resume" data-id="' + esc(resumable.id) + '">' + icon("play", 15) + '继续播放</button>' +
              '</div>' +
            '</div>' +
          '</section>'
        );
      }
      // 和朋友看过的，收在票夹里。没有票就没有这一条
      if (!inRoom) { const past = diary?.strip(); if (past) blocks.push(past); }
      // 只剩一条、全部看完或正在小窗播放时也可以清理本机记录。
      if (hasHistory && st.historyExpanded) {
        blocks.push(
          '<div class="yqk-history-more">' +
          '<div class="yqk-history-head">' +
            '<span>最近看过（仅存本机）</span>' +
            '<button type="button" class="yqk-btn quiet sm" data-act="history-clear">清除记录</button>' +
          '</div>' +
          '<div class="yqk-rows">' +
            st.history.map(function (h) {
              const stateText = h.done ? "已看完" : ("看到 " + fmtTime(h.pos));
              return (
                '<div class="yqk-row" draggable="true" data-drag-scope="history" data-row-id="' + esc(h.id) + '">' +
                  '<button type="button" class="yqk-row-pick" data-act="history-resume" data-id="' + esc(h.id) + '">' +
                    '<span class="yqk-row-main">' +
                      '<span class="yqk-row-title">' + esc(h.title) + '</span>' +
                      '<span class="yqk-row-meta yqk-num">' + esc(sourceLabel(h)) + ' · ' + stateText + '</span>' +
                    '</span>' +
                    (h.dur > 0 ? '<span class="yqk-row-dur yqk-num">' + fmtTime(h.dur) + '</span>' : "") +
                  '</button>' +
                  '<div class="yqk-row-actions">' +
                    '<button type="button" class="yqk-btn icon sm danger-quiet" data-act="history-remove" data-id="' + esc(h.id) + '" title="移除记录">' + icon("trash", 14) + '</button>' +
                  '</div>' +
                '</div>'
              );
            }).join("") +
          '</div>' +
        '</div>'
        );
      }

      if (scope === "personal") {
        const warnings = new Set([st.queue.warning, st.historyWarning].filter(Boolean));
        for (const warning of warnings) {
          blocks.push('<div role="status" class="yqk-storage-warning">' + esc(warning) + '</div>');
        }
      }

      // 3. 冷启动极简引导（未进房 + 无可续播 + 无片单 + 未播放）或 统一片单区
      if (!inRoom && !st.playback.loaded && !hasHistory && !st.queue.items.length) {
        const trashTotal = st.trash.personal.total || 0;
        blocks.push(
          '<section class="yqk-empty-hero">' +
            '<button class="panel-pick" type="button" data-act="pick-file-play" title="选择本地影片">' +
              '<span class="panel-mark">' + icon("film", 28) + '</span>' +
              '<h1>拖入影片</h1><span>直接播放，或留到稍后看</span>' +
            '</button>' +
            (engine.can("online_video") ? '<p><kbd>Ctrl</kbd> + <kbd>V</kbd> ' + (ability("share_text") ? "粘贴网址、分享文案或房间邀请" : "粘贴视频网址或房间邀请") + '</p>'
              : '<p>画面会在 ' + esc(engine.name()) + ' 里打开。请从这里选片，别在播放器里换</p>') +
            ((ability("folder_import") || ability("webdav")) ? '<div class="dav-shortcuts">' +
              (ability("folder_import") ? '<button type="button" class="yqk-btn plain sm" data-act="pick-folder" title="一整季放在同一个文件夹里，一次加进我的片单">' + icon("list", 14) + '导入整个文件夹…</button>' : "") +
              (ability("webdav") && global.YqkVault ? '<button type="button" class="yqk-btn plain sm" data-act="drawer-vault" title="连接 WebDAV 或 AList">' + icon("lock", 14) + '私有片库</button>' : "") + '</div>' : "") +
            organizer.entry() +
            (trashTotal > 0
              ? '<button type="button" class="yqk-btn quiet sm yqk-empty-trash" data-act="drawer-trash" data-scope="personal">' +
                  icon("trash", 13) + '回收站中有 ' + trashTotal + ' 部已移出影片</button>'
              : "") +
          '</section>'
        );
      } else {
        const tabsHtml = inRoom
          ? '<div class="yqk-scope-tabs">' +
              '<button type="button" class="yqk-scope-tab ' + (scope === "room" ? "on" : "") + '" data-act="list-room">房间片单<span class="yqk-scope-count yqk-num">' + st.room.playlistTotal + '</span></button>' +
              '<button type="button" class="yqk-scope-tab ' + (scope === "personal" ? "on" : "") + '" data-act="list-personal">我的片单<span class="yqk-scope-count yqk-num">' + st.queue.total + '</span></button>' +
            '</div>'
          : '<div class="yqk-scope-tabs">' +
              '<span class="yqk-scope-tab on">我的片单<span class="yqk-scope-count yqk-num">' + st.queue.total + '</span></span>' +
            '</div>';

        blocks.push(
          '<section class="yqk-list-section">' +
            '<div class="yqk-list-head">' +
              tabsHtml +
              '<div class="yqk-list-head-ops">' +
                organizer.rollEntry(scope) +
                (scope === "personal" ? findButton : "") +
                (scope === "room" && st.room.ballot?.phase === "open"
                  ? '<button type="button" class="yqk-btn sm lit" data-act="drawer-ballot">' + icon("vote", 14) + '投票中</button>' : "") +
                (hasHistory
                  ? '<button type="button" class="yqk-btn quiet sm" data-act="toggle-history" aria-expanded="' + st.historyExpanded + '">' + (st.historyExpanded ? "收起记录" : "最近看过") + '</button>'
                  : "") +
                (scope === "personal" ? organizer.entry() : "") +
                (scope === "room" && st.room.ballot && st.room.ballot.phase !== "open"
                  ? '<button type="button" class="yqk-btn icon sm quiet" data-act="drawer-ballot" aria-label="投票选片" title="投票选片 · 每人提名一部">' + icon("vote", 14) + '</button>' : "") +
                '<button type="button" class="yqk-btn icon sm quiet yqk-trash-btn" data-act="drawer-trash" data-scope="' + scope + '" title="' + (scope === "room" ? "房间回收站" : "回收站") + '">' +
                  icon("trash", 14) +
                  (trashCount > 0 ? '<span class="yqk-mini-badge yqk-num">' + trashCount + '</span>' : "") +
                '</button>' +
                ((scope === "personal" && ability("folder_import")) || ability("webdav") ? '<button type="button" class="yqk-btn icon sm quiet" data-act="drawer-open" title="添加影片，能一次导入整个文件夹" aria-label="添加影片">' + icon("plus", 15) + '</button>' : "") +
              '</div>' +
            '</div>' +
            (inRoom && scope === "room" ? reunion?.strip() || "" : "") +
            buildUnifiedPlaylistHtml(items, scope, { compact: false }) +
            '<div class="yqk-drop-hint">拖动条目排序或跨栏分享 · 拖入文件或按 Ctrl+V</div>' +
          '</section>'
        );
      }

      const miniBar = showMiniVideo() ? blocks.shift() : "";
      const rest = (st.loadingLabel ? '<div class="panel-loading" role="status"><i class="yqk-spinner sm" aria-hidden="true"></i><span>正在打开 ' + esc(st.loadingLabel) + '</span></div>' : '') + blocks.join("");
      const html = '<div class="yqk-landing-wrap">' + (miniBar
        ? miniBar + '<div class="yqk-mini-list" data-scope="' + scope + '">' + rest + '</div>'
        : rest) + '</div>';
      if (html !== landingHtml) {
        landingHtml = html;
        const held = holdFocus(elLanding);
        const filter = st.historyExpanded && global.YqkLibrary?.historyFilter?.(elLanding, icon);
        const top = elLanding.querySelector('.yqk-mini-list[data-scope="' + scope + '"]')?.scrollTop;
        motion.swap(elLanding, () => {
          elLanding.innerHTML = html;
          if (filter) filter(st.history);
          const list = top && elLanding.querySelector(".yqk-mini-list");
          if (list) list.scrollTop = top;
          giveBack(elLanding, held);
        }, !!internalDrag || dropState.active);
        noticeTrash(elLanding, scope, trashCount);
      }
      const slot = elLanding.querySelector(".yqk-co-slot");
      if (slot && !slot.firstChild) { slot.append(coSeek); paintCoSeek(); }
      // 复用真实节点并跟随布局，侧栏、横幅、滚动和 DPI 变化无需猜测坐标。
      const dock = miniBar && elLanding.querySelector(".yqk-mini-spacer");
      if (dock && elVideoSlot.parentElement !== dock) dock.append(elVideoSlot);
    }

    /** 内容没变就不重写，免得手正按着的按钮被换掉，那一下白点。 */
    function fillBanner(cls, html) {
      elStageBanner.hidden = false;
      elStageBanner.className = cls;
      if (elStageBanner.firstElementChild?.yqkHtml === html) return;
      elStageBanner.innerHTML = html;
      elStageBanner.firstElementChild.yqkHtml = html;
    }
    function renderStageBanner() {
      // 无论在播片还是在房间大厅，断线/陌生域名/失败/缺片/偏离房间都统一在这条横幅呈现
      if (!st.connected) {
        elStageBanner.hidden = false;
        elStageBanner.className = "yqk-stage-banner danger";
        elStageBanner.innerHTML =
          '<div class="yqk-banner-left">' + icon("alert", 15) + '<span>' + esc(st.connectionError || "与本机播放器连接已断开") + '</span></div>' +
          '<div class="yqk-banner-actions">' +
            '<button type="button" class="yqk-btn danger sm" data-act="reconnect">' + icon("refresh", 13) + '重新连接</button>' +
          '</div>';
        return;
      }
      if (st.room.active && st.room.connecting) {
        elStageBanner.hidden = false;
        elStageBanner.className = "yqk-stage-banner warn";
        elStageBanner.textContent = "连接中断，正在重新连接房间…";
        return;
      }
      if (st.playback.live && st.playback.ended) {
        elStageBanner.hidden = false;
        elStageBanner.className = "yqk-stage-banner";
        elStageBanner.innerHTML = '<div class="yqk-banner-left">' + icon("signal", 14) + '<span><strong>直播已结束</strong> · 画面停在最后一刻</span></div>' +
          '<button type="button" class="yqk-btn plain sm" data-act="ctrl-live">重新连接</button>';
        return;
      }
      if (st.room.active && st.room.waiting && st.room.currentItemId != null) {
        const current = st.room.playlist.find(it => String(it.id) === String(st.room.currentItemId));
        elStageBanner.hidden = false;
        elStageBanner.className = "yqk-stage-banner waiting";
        elStageBanner.innerHTML =
          '<div class="yqk-banner-left">' + icon("film", 15) + '<span>房间选片 · ' +
          esc(st.room.title || (current && itemLabel(current)) || "当前影片") + '</span></div>' +
          '<button type="button" class="yqk-btn primary sm" data-act="room-back">加入同看</button>';
        return;
      }
      if (isPrivateInRoom() && !st.playback.loaded && st.room.currentItemId != null) {
        elStageBanner.hidden = false;
        elStageBanner.className = "yqk-stage-banner private";
        elStageBanner.innerHTML =
          '<div class="yqk-banner-left">已暂停跟随房间</div>' +
          '<button type="button" class="yqk-btn primary sm" data-act="room-back">回到房间进度</button>';
        return;
      }
      if (isPrivateInRoom() && st.playback.loaded) {
        const chase = st.room.catchup;
        // 有播控栏且没有侧栏时，追赶、等待和回房只在播控栏显示。
        if ((chase || st.room.replay) && showPlayerStage() && (st.role === "player" || st.folded)) {
          elStageBanner.hidden = true;
          elStageBanner.replaceChildren();
          return;
        }
        elStageBanner.hidden = false;
        if (chase) {
          if (chase.direction === "ahead") {
            const waiting = Boolean(chase.active || chase.waiting);
            const act = waiting ? "cancel-catchup" : "room-wait-sync";
            if (!elStageBanner.classList.contains("is-ahead") || !elStageBanner.querySelector('[data-act="' + act + '"]')) {
              elStageBanner.className = "yqk-stage-banner private yqk-catchup is-ahead";
              elStageBanner.innerHTML =
                '<div class="yqk-banner-left">' + icon("clock", 14) + '<span><strong></strong><span></span></span></div>' +
                '<div class="yqk-banner-actions"><button type="button" class="yqk-btn primary sm" data-act="' +
                act + '">' + (waiting ? "取消等待" : "暂停等房间") + '</button>' +
                '<button type="button" class="yqk-btn plain sm" data-act="room-back">立即同步</button></div>';
            }
            elStageBanner.querySelector("strong").textContent = waiting ? "等待房间追上" : "领先房间";
            elStageBanner.querySelector("strong + span").textContent = " · 领先 " + Math.round(chase.gap || 0) + " 秒" +
              (waiting ? " · 追上后自动继续" : "");
            return;
          }
          const act = chase.active ? "cancel-catchup" : "room-catchup";
          if (elStageBanner.classList.contains("is-ahead") || !elStageBanner.querySelector('[data-act="' + act + '"]')) {
            elStageBanner.className = "yqk-stage-banner private yqk-catchup";
            elStageBanner.innerHTML =
              '<div class="yqk-banner-left">' + icon("lock", 14) + '<span><strong></strong><span></span></span></div>' +
              '<div class="yqk-banner-actions"><button type="button" class="yqk-btn primary sm" data-act="' +
              act + '">' + (chase.active ? "取消追赶" : "智能追赶") + '</button>' +
              '<button type="button" class="yqk-btn plain sm" data-act="room-back">立即同步</button></div>';
          }
          elStageBanner.querySelector("strong").textContent = st.room.boost ? "手动变速" : chase.suspended ? "追赶已暂停" :
            chase.active ? (chase.paused ? "追至暂停处" : "追赶中") : "自己看";
          elStageBanner.querySelector("strong + span").textContent = st.room.boost ? " · 松开后重算进度" : " · 落后 " + chase.gap + " 秒" +
            (chase.suspended ? "" : " · " + chase.rate + "× · " +
              (chase.limited ? "片尾前可能追不上" : "约 " + chase.eta + " 秒追上"));
          return;
        }
        if (st.room.replay) {
          if (!elStageBanner.querySelector(".yqk-replay")) {
            elStageBanner.className = "yqk-stage-banner private";
            elStageBanner.innerHTML =
              '<div class="yqk-banner-left yqk-replay">' + icon("lock", 14) +
                '<span><strong>自己看</strong> · 上轨为房间进度</span></div>' +
              '<div class="yqk-banner-actions"><button type="button" class="yqk-btn primary sm" data-act="room-back">回到房间进度</button></div>';
          }
          return;
        }
        fillBanner("yqk-stage-banner private",
          '<div class="yqk-banner-left">' +
            icon("lock", 14) +
            '<span><strong>只有你在看</strong> · 朋友看不到你当前影片</span>' +
          '</div>' +
          '<div class="yqk-banner-actions">' +
            '<button type="button" class="yqk-btn plain sm" data-act="drawer-share-current">' + icon("share", 13) + '分享到房间</button>' +
            '<button type="button" class="yqk-btn primary sm" data-act="room-back">回到房间</button>' +
          '</div>');
        return;
      }
      if (st.room.active && st.room.untrusted) {
        const pending = st.room.untrusted;
        fillBanner("yqk-stage-banner warn yqk-room-confirm",
          '<div class="yqk-banner-left">' + icon("shield", 15) +
            '<span>房间影片来自 <strong>' + esc(pending.host || "未知网站") + '</strong></span></div>' +
          '<div class="yqk-banner-actions">' +
            '<button type="button" class="yqk-btn plain sm" data-act="mode-solo">暂不播放</button>' +
            '<button type="button" class="yqk-btn primary sm" data-act="room-trust" data-id="' +
              esc(String(pending.id)) + '" data-confirm="' + esc(pending.confirmation || "") + '">仅允许本条</button></div>');
        return;
      }
      if (st.room.active && st.room.failed) {
        fillBanner("yqk-stage-banner warn",
          '<div class="yqk-banner-left">' + icon("alert", 15) + '<span>房间影片加载失败，请检查链接是否过期或需要登录</span></div>' +
          '<div class="yqk-banner-actions"><button type="button" class="yqk-btn plain sm" data-act="room-back">重新加载</button></div>');
        return;
      }
      if (st.room.active && st.room.missingFile && offer?.token && offer.key === offerKey()) {
        fillBanner("yqk-stage-banner yqk-offer",
          '<div class="yqk-banner-left">' + icon("folder", 15) +
            '<span>上次那个文件夹里有 <strong>第 ' + offer.episode + ' 集</strong>' + (offer.title ? '<small title="' + esc(offer.title) + '">' + esc(offer.title) + '</small>' : "") + '</span></div>' +
          '<div class="yqk-banner-actions">' +
            '<button type="button" class="yqk-btn plain sm" data-act="room-substitute" title="选一个别的版本，朋友看不到文件名"' + (picking || offer.busy ? " disabled" : "") + '>换一个…</button>' +
            '<button type="button" class="yqk-btn primary sm" data-act="room-episode" title="用你自己的这一集跟着房间放，朋友看不到文件名"' + (picking || offer.busy ? " disabled" : "") + '>' + icon("play", 13) + (offer.busy ? "正在打开" : "放这一集") + '</button>' +
          '</div>');
        return;
      }
      if (st.room.active && st.room.missingFile) {
        fillBanner("yqk-stage-banner warn",
          '<div class="yqk-banner-left">' +
            icon("alert", 15) +
            '<span>本机未找到房间影片：' + esc(st.room.missingFile) + '</span>' +
          '</div>' +
          '<div class="yqk-banner-actions">' +
            '<button type="button" class="yqk-btn plain sm" data-act="room-rescan">' + icon("refresh", 13) + '重新扫描</button>' +
            (st.room.canPick && st.room.missingId && !st.room.loading
              ? '<button type="button" class="yqk-btn primary sm" data-act="room-substitute" title="选一个你自己的版本，朋友看不到文件名"' + (picking ? " disabled" : "") + '>' + icon("folder", 13) + '选择本机视频…</button>' : "") +
            (st.room.missingId && !st.room.loading && ability("webdav") && global.YqkVault
              ? '<button type="button" class="yqk-btn plain sm" data-act="drawer-vault" title="匹配私有片库里的版本">' + icon("lock", 13) + '从片库选</button>' : "") +
          '</div>');
        return;
      }
      // 声音设备没反应时画面会跟着停住。恢复了自己撤掉，点过「知道了」这一部就不再提
      if (st.playback.audio_stalled && st.playback.loaded && deafTo !== st.playback.entry) {
        elStageBanner.hidden = false;
        elStageBanner.className = "yqk-stage-banner warn";
        const html = '<div class="yqk-banner-left">' + icon("muted", 15) + '<span>画面停住了，可能是声音设备没有反应</span></div>' +
          '<div class="yqk-banner-actions"><button type="button" class="yqk-btn primary sm" data-act="audio-outs">换个设备</button><button type="button" class="yqk-btn quiet sm" data-act="audio-known">知道了</button></div>';
        if (!elStageBanner.querySelector("[data-act=audio-outs]")) elStageBanner.innerHTML = html;
        return;
      }
      elStageBanner.hidden = true;
      if (elStageBanner.querySelector("[data-act=audio-outs]")) elStageBanner.replaceChildren();
    }

    let deafTo = null;
    /** 缺片时用自己手上的版本顶上。文件由宿主弹窗挑，网页拿不到路径。挑的时候房间换了片，后端会拒绝旧的那次。 */
    let picking = false;
    async function pickSubstitute() {
      const ids = { room_session: st.room.session, room_item_id: st.room.missingId };
      if (picking || !ids.room_item_id) return;
      picking = true;
      renderStageBanner();
      try {
        const got = await client.request("window.open_substitute", ids);
        if (got?.substitute) showToast("ok", "正在打开你选的片源，开头对不上可以打板校准");
      } catch (err) {
        showToast("warn", err?.code === "BAD_REQUEST" ? "这个版本还不能选本机视频，请更新一起看"
          : /^STALE_/.test(err?.code) ? "房间已经换了影片，刚才选的没有用上" : err?.message || "没能打开这个文件，请换一个再试");
      } finally {
        picking = false;
        renderStageBanner();
      }
    }

    // 按集续配：上回自己挑过版本，下一集多半就在同一个文件夹里。找没找到由本机说了算，网页只拿到第几集和一张一次性的票
    let offer = null;
    const offerKey = () => st.room.active && st.room.missingId && !st.room.loading ? st.room.session + "/" + st.room.missingId : "";
    async function lookOffer() {
      const key = !destroyed && st.room.offered ? offerKey() : "";
      if (!key) { if (offer) { offer = null; renderStageBanner(); } return; }
      if (offer?.key === key) return;
      const mine = offer = { key };
      try {
        const c = (await syncCall("room.episode_candidate", { room_session: st.room.session, room_item_id: st.room.missingId }))?.candidate;
        if (offer !== mine || offerKey() !== key || typeof c?.token !== "string" || !Number.isInteger(c.episode)) return;
        Object.assign(mine, { token: c.token, episode: c.episode, title: typeof c.local_title === "string" ? c.local_title.slice(0, 160) : "" });
        renderStageBanner();
      } catch (_) { /* 问不到就当没有，原来那几个按钮都还在 */ }
    }
    async function takeOffer() {
      const mine = offer;
      if (!mine?.token || mine.busy || mine.key !== offerKey()) return;
      mine.busy = true;
      renderStageBanner();
      try {
        const got = await syncCall("room.match_episode", { room_session: st.room.session, room_item_id: st.room.missingId, token: mine.token });
        if (got?.substitute) showToast("ok", "正在打开第 " + mine.episode + " 集");
      } catch (err) {
        showToast("warn", /^STALE_/.test(err?.code) ? "刚才找到的那一集用不上了，可以自己选一个" : err?.message || "没能打开这一集，可以自己选一个");
      } finally {
        if (offer === mine) offer = { key: mine.key };        // 票只能用一次，用不上就回到自己选
        renderStageBanner();
      }
    }

    /** 画面还没出来。等太久就放行，免得一直挡着。 */
    function filmLoading() {
      const p = st.playback;
      return Boolean(st.loadingLabel || p.replacing || (p.loaded && p.has_video && p.ready === false && !readyTimedOut));
    }

    function renderVideoSlot() {
      const fullVisible = showPlayerStage();
      const miniVisible = showMiniVideo();
      const visible = fullVisible || miniVisible;
      elStage.classList.toggle("has-mini-video", miniVisible);
      elVideoSlot.hidden = !visible;
      if (!visible) {
        if (elVideoSlot.firstChild) elVideoSlot.innerHTML = "";
        return;
      }
      if (filmLoading()) {
        const label = st.loadingLabel || playbackLabel(st.playback) || "影片";
        const now = elVideoSlot.querySelector(".yqk-slot-empty.is-loading");
        if (now && now.dataset.label === label && now.classList.contains("is-mini") === miniVisible) return;
        elVideoSlot.innerHTML =
          '<div class="yqk-slot-empty is-loading' + (miniVisible ? " is-mini" : "") + '" data-label="' + esc(label) + '">' +
            '<i class="yqk-spinner" aria-hidden="true"></i>' +
            '<strong>正在加载：' + esc(label) + '</strong>' +
            (!miniVisible ? '<span>等待播放器首帧就绪…</span>' : "") +
          '</div>';
        return;
      }
      if (st.playback.loaded && st.playback.has_video === false) {
        elVideoSlot.innerHTML =
          '<div class="yqk-slot-empty">' +
            icon("wave", miniVisible ? 22 : 34) +
            '<strong>' + esc(playbackLabel(st.playback) || "正在播放音频") + '</strong>' +
            (!miniVisible ? '<span>纯音频播放中</span>' : "") +
          '</div>';
        return;
      }
      if (st.role === "player" && !st.playback.loaded) {
        if (elVideoSlot.querySelector(".yqk-slot-empty.is-idle")) return;
        elVideoSlot.innerHTML =
          '<div class="yqk-slot-empty is-idle" data-video-hole>' +
            icon("film", 34) +
            '<strong>拖入影片开始播放</strong>' +
            '<span>将本地视频、链接或面板里的片单拖到这里</span>' +
            '<button type="button" class="yqk-btn plain sm" data-act="pick-file-play">' + icon("folder", 15) + '打开本地文件</button>' +
          '</div>';
        return;
      }
      if (typeof client.renderPreviewCanvas === "function") {
        client.renderPreviewCanvas(elVideoSlot, st);
      } else if (elVideoSlot.firstChild) {
        elVideoSlot.innerHTML = "";
      }
    }

    function currentRoomRate() {
      const clock = st.room.clock;
      return clock && typeof clock.rate === "number" && clock.rate > 0 ? clock.rate : 1;
    }

    function formatRoomRate(roomRate = currentRoomRate()) {
      return Math.abs(roomRate - 1) >= 0.01 ? " · " + roomRate.toFixed(2).replace(/\.?0+$/, "") + "×" : "";
    }

    function renderTimes() {
      refreshRewindHint();
      footprints?.sync();
      const pb = st.playback;
      const hasDur = pb.loaded && typeof pb.dur === "number" && pb.dur > 0;
      const shownPos = st.draggingSeek ? st.dragPos : (typeof pb.pos === "number" ? pb.pos : 0);
      const pct = hasDur ? Math.max(0, Math.min(100, (shownPos / pb.dur) * 100)) : 0;
      const clock = st.room.clock;
      const roomRate = currentRoomRate();
      if (!st.draggingSeek) {
        const position = String(Math.floor(shownPos));
        if (elSeek.value !== position) elSeek.value = position;
        elSeek.style.setProperty("--v", pct.toFixed(2) + "%");
        if (hasDur) bar.follow(elSeek, { pos: shownPos, pct, key: pb.entry ?? pb.item_id, rate: pb.paused ? 0 : pb.rate || 1 });
      }
      // 缓冲属于本机正在看的画面，所以只画在自己的进度条上。
      const buffer = hasDur && pb.buffered_until > pb.pos ? Math.min(100, pb.buffered_until / pb.dur * 100).toFixed(1) + "%" : "0%";
      if (buffer !== lastBuffer) elSeek.style.setProperty("--buf", lastBuffer = buffer);
      const cur = pb.loaded ? fmtTime(shownPos) : "--:--";
      const dur = hasDur ? fmtTime(pb.dur) : "--:--";
      if (elTimeCur.textContent !== cur) elTimeCur.textContent = cur;
      if (elTimeDur.textContent !== dur) elTimeDur.textContent = dur;

      const roomPos = hasDur && isPrivateInRoom() && st.room.replay && clock && typeof clock.pos === "number"
        ? Math.max(0, Math.min(pb.dur, clock.pos + (clock.paused ? 0 : Math.max(0, Date.now() / 1000 - clock.ts) * roomRate)))
        : null;
      const showDual = roomPos !== null;
      if (elSeekRoom.hidden === showDual) elSeekRoom.hidden = !showDual;
      if (elTimeRoom.hidden === showDual) elTimeRoom.hidden = !showDual;
      if (elSeekPublicRow.hidden === showDual) elSeekPublicRow.hidden = !showDual;
      if (showDual) {
        const canRoom = canControlRoom();
        elSeekRoom.style.left = (roomPos / pb.dur * 100).toFixed(2) + "%";
        const marker = "房间进度 " + fmtTime(roomPos);
        if (elSeekRoom.title !== marker) elSeekRoom.title = marker;

        elSeekPublicRow.classList.toggle("readonly", !canRoom);
        elSeekPublic.disabled = !canRoom || st.locked;
        const max = String(Math.floor(pb.dur));
        if (elSeekPublic.max !== max) elSeekPublic.max = max;
        const pubShown = st.draggingPublicSeek ? st.dragPublicPos : roomPos;
        const pubPct = Math.max(0, Math.min(100, (pubShown / pb.dur) * 100));
        const label = "房间进度 " + fmtTime(pubShown) + (canRoom ? "（拖动修改全房进度）" : "（仅房主可调）");
        if (elSeekPublic.getAttribute("aria-label") !== label) elSeekPublic.setAttribute("aria-label", label);
        if (!st.draggingPublicSeek) {
          const position = String(Math.floor(pubShown));
          if (elSeekPublic.value !== position) elSeekPublic.value = position;
          elSeekPublic.style.setProperty("--v", pubPct.toFixed(2) + "%");
          bar.follow(elSeekPublic, { pos: pubShown, pct: pubPct, key: pb.entry ?? pb.item_id, rate: clock.paused ? 0 : roomRate });
          const time = " · 房间 " + fmtTime(pubShown) + formatRoomRate(roomRate);
          if (elTimeRoom.textContent !== time) elTimeRoom.textContent = time;
        }
      }
    }

    function renderDeck() {
      const visible = showPlayerStage() && (st.playback.loaded || st.playback.replacing);
      elDeck.hidden = !visible;

      const pb = st.playback;
      const hasDur = pb.loaded && typeof pb.dur === "number" && pb.dur > 0;
      const danmakuEnabled = isPluginEnabled("danmaku");

      elDeckTitle.textContent = pb.loaded ? playbackLabel(pb) : (st.loadingLabel || "");
      const stalled = Boolean(pb.loaded && pb.buffering);
      bar.state({ playing: Boolean(visible && pb.loaded && !pb.paused && !pb.ended), stalled: stalled && visible });
      elDeckBuf.hidden = !(pb.loaded && (pb.buffering || (pb.has_video && pb.ready === false && readyTimedOut)));

      // 播控栏右侧：区分同看 / 仅房主可控 / 自己看（直接放「回到房间」主按钮，不再用底部浮层遮视频）
      const inRoom = st.room.active;
      const showSync = inRoom && st.room.following;
      const canRoom = canControlRoom();
      const personalScope = Boolean(inRoom && (isPrivateInRoom() || !canRoom));
      const roomRateTag = formatRoomRate();
      const syncDesc = st.room.syncText || (st.room.members.length > 1 ? "已同步" : "等待成员");
      const latency = typeof st.room.latencyMs === "number" ? " · " + Math.round(st.room.latencyMs) + " ms" : "";
      const chase = st.room.catchup;
      let rightKey = "none";
      let rightHtml = "";
      if (showSync && !canRoom) {
        rightKey = "locked|" + syncDesc + latency + roomRateTag;
        rightHtml = '<span class="yqk-scope-pill is-locked yqk-num" title="房主开启了仅房主可控，播放与拖动仅影响自己">' +
          icon("lock", 12) + esc("仅房主可控" + roomRateTag) + '</span>';
      } else if (showSync) {
        rightKey = "sync|" + syncDesc + latency + roomRateTag + "|" + st.room.members.length;
        const net = tools.net?.on(), tag = net ? "button" : "span";
        rightKey += "|" + net;
        rightHtml = '<' + tag + (net ? ' type="button" data-tool="net" title="点开看连接诊断"' : "") + ' class="yqk-sync-pill ' + (st.room.members.length > 1 ? "" : "muted") + ' yqk-num">' +
          icon("signal", 13) + esc(syncDesc + roomRateTag + latency) + '</' + tag + '>';
      } else if (visible && isPrivateInRoom() && !st.room.waiting) {
        const inlineChase = Boolean(chase && (st.role === "player" || st.folded));
        const chaseKind = !inlineChase ? "" : chase.direction === "ahead"
          ? ((chase.active || chase.waiting) ? "cancel-wait" : "wait")
          : (chase.active ? "cancel-chase" : "chase");
        const hasRoomTarget = Boolean(st.room.currentItemId != null || st.room.replay);
        rightKey = "personal|" + chaseKind + "|" + hasRoomTarget + "|" + roomRateTag;
        const chaseBtn = !inlineChase ? ""
          : chaseKind === "cancel-wait" ? '<button type="button" class="yqk-btn plain sm yqk-deck-back" data-act="cancel-catchup">取消等待</button>'
          : chaseKind === "wait" ? '<button type="button" class="yqk-btn plain sm yqk-deck-back" data-act="room-wait-sync">等房间</button>'
          : chaseKind === "cancel-chase" ? '<button type="button" class="yqk-btn plain sm yqk-deck-back" data-act="cancel-catchup">取消追赶</button>'
          : '<button type="button" class="yqk-btn plain sm yqk-deck-back" data-act="room-catchup">追赶</button>';
        rightHtml =
          '<span class="yqk-scope-pill is-personal yqk-num" title="当前拖动仅影响个人进度">' + icon("lock", 12) + '自己看' +
            (inlineChase ? '<span class="yqk-chase-gap"></span><span class="yqk-chase-eta"></span>' : "") + '</span>' +
          chaseBtn +
          (hasRoomTarget
            ? '<button type="button" class="yqk-btn primary sm yqk-deck-back" data-act="room-back">回到房间</button>'
            : "");
      }
      const align = tools.align?.chip() || "";      // 房间暂停或在放映厅里没有同步标，校准的小标照样要有
      if (align) {
        rightKey += "|" + align;
        rightHtml = '<button type="button" class="yqk-btn plain sm yqk-deck-back yqk-num" data-tool="align" title="我的片源和房间的时间差，点开校准">' + esc(align) + '</button>' + rightHtml;
      }
      if (rightKey !== lastDeckRightKey) {
        lastDeckRightKey = rightKey;
        elDeckRight.innerHTML = rightHtml;
        if (rearSeats) placeTitle();
      }
      const elGap = elDeckRight.querySelector(".yqk-chase-gap");
      if (elGap && chase) {
        // 侧栏收起后，横幅里的差距和预计时间在这里看。
        const gap = " · " + (chase.direction === "ahead" ? "领先 " : "落后 ") + Math.round(chase.gap || 0) + " 秒";
        const eta = chase.direction !== "ahead" && chase.active && !chase.suspended && !st.room.boost
          ? (chase.limited ? " · 片尾前可能追不上" : " · 约 " + chase.eta + " 秒追上") : "";
        const elEta = elGap.nextElementSibling;
        if (elGap.textContent !== gap) elGap.textContent = gap;
        if (elEta.textContent !== eta) elEta.textContent = eta;
      }

      // 两条进度和房间位置标记共用播控栏的固定高度。
      elDeck.classList.toggle("is-personal-scope", personalScope);
      elSeek.disabled = !hasDur;
      if (!hasDur || !visible || st.locked) bar.hide();
      elSeek.setAttribute("aria-label", inRoom
        ? (personalScope ? "个人进度（仅调整自己）" : "房间公共进度（按住 Shift 拖动仅调个人进度）")
        : "拖动调整播放进度");
      elSeek.max = String(hasDur ? Math.floor(pb.dur) : 100);
      renderTimes();
      renderLive();

      elBtnToggle.disabled = !pb.loaded;
      const over = pb.loaded && pb.ended && !pb.live, glyph = over ? "again" : pb.paused ? "play" : "pause";
      if (lastTogglePaused !== glyph) {
        elBtnToggle.innerHTML = icon(glyph, 20);
        elBtnToggle.title = over ? "重播（空格）" : "播放 / 暂停（空格）";
        elBtnToggle.setAttribute("aria-label", over ? "重播" : "播放 / 暂停");
        if (lastTogglePaused !== null && visible) motion.pop(elBtnToggle.firstElementChild);
        lastTogglePaused = glyph;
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
        elBtnFs.innerHTML = icon(st.fullscreen ? "small" : "full", 18);
      }
    }

    function renderNav() {
      // 选片页左边已有片单，插件只保留顶栏入口。
      const inPlayer = showPlayerStage();
      elSideBody.hidden = !inPlayer && !st.room.active;
      const wasShown = !elNav.hidden;
      elNav.hidden = !inPlayer || !st.room.active;
      if (!st.room.active) st.sideTab = "list";
      if (elNav.hidden) return;
      const tabs = [["room", "users", "放映室"], ["list", "list", "片单"]];
      if (!tabs.some(function (t) { return t[0] === st.sideTab; })) {
        st.sideTab = tabs[0][0];
      }
      const html = tabs.map(function (t) {
        return (
          '<button type="button" data-act="side-tab" data-tab="' + t[0] + '" class="' + (st.sideTab === t[0] ? "selected" : "") + '">' +
            icon(t[1], 15) + t[2] +
          '</button>'
        );
      }).join("");
      if (html === navHtml) return;
      navHtml = html;
      motion.swap(elNav, () => { elNav.innerHTML = html; }, !wasShown);
    }

    // -------------------------------------------------------- 统一右侧表单抽屉
    function buildDrawerHtml(d) {
      if (!d) return "";
      const head = function (title) {
        return (
          '<div class="yqk-drawer-head">' +
            '<h3>' + esc(title) + '</h3>' +
            '<button type="button" class="yqk-btn icon sm quiet" data-act="drawer-close" aria-label="关闭">' + icon("close", 15) + '</button>' +
          '</div>'
        );
      };

      if (d.type === "tidy") return head("整理我的片单") + organizer.body(d);
      if (d.type === "roll") return head("随手抽一部") + organizer.rollBody(d);
      if (d.type === "vault") return '<section class="yqk-vault" aria-label="私有片库"></section>';
      if (d.type === "open") {
        return (
          head("添加影片") +
          '<div style="display:flex;flex-direction:column;gap:6px;">' +
            '<button type="button" class="yqk-btn primary wide" data-act="pick-file-play">' + icon("folder", 15) + '打开本地影片</button>' +
            '<button type="button" class="yqk-btn plain wide" data-act="pick-file-queue">' + icon("plus", 15) + '添加本地文件到片单</button>' +
            (ability("folder_import") ? '<button type="button" class="yqk-btn plain wide" data-act="pick-folder" title="一整季放在同一个文件夹里，一次加进我的片单">' + icon("list", 15) + '导入整个文件夹…</button>' : "") +
            (ability("playlist_import") ? '<button type="button" class="yqk-btn plain wide" data-act="pick-playlist" title="别的播放器存的 M3U、M3U8 播放列表，照原来的顺序加进我的片单">' + icon("ticket", 15) + '导入播放列表（M3U）…</button>' : "") +
            (ability("webdav") && global.YqkVault ? '<button type="button" class="yqk-btn plain wide" data-act="drawer-vault">' + icon("lock", 15) + '私有片库 · WebDAV</button>' : "") +
            (engine.can("online_video") ? '<button type="button" class="yqk-btn plain wide" data-act="drawer-url">' + icon("link", 15) + '粘贴视频链接</button>' : "") +
          '</div>'
        );
      }

      if (d.type === "url") {
        return (
          head(d.queueOnly ? "添加视频链接" : "粘贴视频链接") +
          '<form id="yqk-form-url">' +
            '<div class="yqk-field">' +
              '<label for="yqk-url-input">' + (ability("share_text") ? "视频网址、分享文案或 BV 号" : "视频网址（http / https）") + '</label>' +
              '<input id="yqk-url-input" class="yqk-input" type="' + (ability("share_text") ? "text" : "url") + '" inputmode="url" placeholder="https://www.bilibili.com/video/..." spellcheck="false" autocomplete="off" value="' + esc(d.value || "") + '" required>' +
              '<small class="yqk-url-said" role="status"></small>' +
            '</div>' +
            '<div class="yqk-field yqk-bili-part" hidden>' +
              '<label for="yqk-url-part">B 站分 P</label>' +
              '<input id="yqk-url-part" class="yqk-input yqk-num" type="number" min="1" max="9007199254740991" step="1" required disabled>' +
              '<span>按视频页的分集编号填写</span>' +
            '</div>' +
            (ability("series") ? '<button type="button" class="yqk-btn plain wide" data-act="url-series">' + icon("list", 15) + '选集…</button>' +
              '<div class="yqk-drawer-note">分 P、番剧、合集和播放列表，可以一次挑好几集。</div>' : "") +
            (d.session ?
              '<button type="button" class="yqk-btn lit wide" data-act="url-room" aria-describedby="yqk-url-note">' +
                icon("users", 16) + '加入房间片单</button>' +
              '<div id="yqk-url-note" class="yqk-drawer-note">房间成员会收到完整网址，不会自动播放。</div>' : "") +
            '<div class="yqk-drawer-foot">' +
              (d.queueOnly ? "" : '<button type="button" class="yqk-btn plain sm wide" data-act="url-queue">加入我的片单</button>') +
              '<button type="submit" class="yqk-btn primary sm wide">' +
                (d.queueOnly ? "加入我的片单" : d.session ? "仅自己播放" : "立即播放") + '</button>' +
            '</div>' +
          '</form>'
        );
      }

      if (d.type === "trust") {
        return (
          head("陌生网站确认") +
          '<div class="yqk-info-card">' +
            '<strong>' + esc(d.host) + '</strong>' +
            '<small>' + esc(d.message || "该域名不在信任列表，仅在确认后放行本次播放") + '</small>' +
          '</div>' +
          '<div class="yqk-drawer-foot">' +
            '<button type="button" class="yqk-btn plain sm" data-act="trust-cancel">取消</button>' +
            '<button type="button" class="yqk-btn primary sm" data-act="trust-confirm">' + icon("shield", 14) + '本次允许</button>' +
          '</div>'
        );
      }

      if (d.type === "create" || d.type === "join") {
        const create = d.type === "create";
        return (
          '<div class="yqk-drawer-head">' +
            '<div class="yqk-seg yqk-room-tabs" role="group" aria-label="房间">' +
              '<button type="button" data-act="drawer-join" aria-controls="yqk-form-join" aria-pressed="' + !create + '" class="' + (!create ? "on" : "") + '">加入房间</button>' +
              '<button type="button" data-act="drawer-create" aria-controls="yqk-form-create" aria-pressed="' + create + '" class="' + (create ? "on" : "") + '">创建房间</button>' +
            '</div>' +
            '<button type="button" class="yqk-btn icon sm quiet" data-act="drawer-close" aria-label="关闭">' + icon("close", 15) + '</button>' +
          '</div>' +
          '<form id="yqk-form-create"' + (create ? "" : " hidden") + '>' +
            '<div class="yqk-field">' +
              '<label for="yqk-create-nick">我的昵称</label>' +
              '<input id="yqk-create-nick" class="yqk-input" maxlength="32" placeholder="显示给朋友的名字" value="' + esc(st.room.me || "") + '" required>' +
            '</div>' +
            '<div class="yqk-field">' +
              '<label for="yqk-create-room">房间名称</label>' +
              '<input id="yqk-create-room" class="yqk-input" maxlength="64" placeholder="例如：周五放映室" value="' + esc(st.room.name || "放映室") + '">' +
            '</div>' +
            global.YqkNetwork.markup(st.room.relayAvailable) +
            (st.playback.loaded && Number.isSafeInteger(st.playback.entry)
              ? '<label class="yqk-check"><input id="yqk-create-share" type="checkbox" data-entry="' +
                st.playback.entry + '"><span>创建后分享《' + esc(st.playback.title || "当前影片") + '》' +
                (st.playback.kind === "url" ? "（含完整网址）" : "") + '</span></label>'
              : "") +
            '<p class="yqk-form-alert" role="alert"></p>' +
            '<div class="yqk-drawer-foot">' +
              '<button type="button" class="yqk-btn quiet sm" data-act="drawer-close">取消</button>' +
              '<button type="submit" class="yqk-btn primary sm">' + icon("adduser", 14) + '创建并生成邀请</button>' +
            '</div>' +
          '</form>' +
          '<form id="yqk-form-join"' + (create ? " hidden" : "") + '>' +
            '<div class="yqk-field">' +
              '<label for="yqk-join-nick">我的昵称</label>' +
              '<input id="yqk-join-nick" class="yqk-input" maxlength="32" placeholder="显示给朋友的名字" value="' + esc(st.room.me || "") + '" required>' +
            '</div>' +
            '<div class="yqk-field">' +
              '<label for="yqk-join-invite">房间邀请</label>' +
              '<input id="yqk-join-invite" class="yqk-input yqk-mono" maxlength="1024" placeholder="粘贴 YQK4- 开头的邀请" autocomplete="off" spellcheck="false" required>' +
            '</div>' +
            '<p class="yqk-form-alert" role="alert"></p>' +
            '<div class="yqk-drawer-foot">' +
              '<button type="button" class="yqk-btn quiet sm" data-act="drawer-close">取消</button>' +
              '<button type="submit" class="yqk-btn primary sm">' + icon("users", 14) + '加入</button>' +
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
          const existing = st.room.invite ? (st.room.invite.split(" ")[1] || "") : "";
          return head(existing ? "修改外部地址" : "本地监听已启动") + local +
            '<p class="yqk-drawer-note">在穿透工具中指向上述本地端口并启动 TCP 隧道，再把外部地址填回下方。</p>' +
            '<form id="yqk-form-mapping"><label class="yqk-field"><span>外部地址与端口</span>' +
            '<input class="yqk-input yqk-mono" name="external" required maxlength="270" autocomplete="off" spellcheck="false" ' +
            'placeholder="watch.example.com:18999" value="' + esc(existing) + '"></label>' +
            '<div class="yqk-drawer-foot"><button type="button" class="yqk-btn quiet sm" data-act="' +
            (existing ? 'drawer-invite">取消' : 'drawer-close">稍后填写') + '</button>' +
            '<button type="submit" class="yqk-btn primary sm">' + (existing ? "更新邀请" : "生成邀请") + '</button></div></form>';
        }
        return (
          head("邀请朋友") +
          '<div class="yqk-info-card">' +
            '<strong>' + esc(st.room.name || "放映室") + '</strong>' +
            '<small>' + esc((global.YqkNetwork && global.YqkNetwork.modes[st.room.transport]) || "房间") +
              ' · ' + st.room.members.length + ' 人在线</small>' +
          '</div>' +
          (map ? local + '<button type="button" class="yqk-btn plain sm" data-act="edit-external" style="margin-bottom:8px;">修改外部地址</button>' : "") +
          (st.room.transport === "server"
            ? '<p class="yqk-drawer-note">邀请含独立服务端连接码，请仅私发给可信朋友。</p>' : "") +
          (st.room.invite
            ? '<div class="yqk-invite-box"><span class="yqk-mono">' + (st.room.transport === "relay" || st.room.invite.startsWith("YQK4-relay") ? "已隐藏中继邀请，请仅复制给可信朋友。" : esc(st.room.invite)) + '</span></div>'
            : '<p class="yqk-drawer-note">暂无可复制的本机邀请。</p>') +
          '<div class="yqk-drawer-foot">' +
            '<button type="button" class="yqk-btn quiet sm" data-act="drawer-close">关闭</button>' +
            (st.room.invite ? '<button type="button" class="yqk-btn primary sm" data-act="copy-invite">' + icon("copy", 14) + '复制邀请</button>' : "") +
          '</div>'
        );
      }

      if (d.type === "share") {
        const isFile = d.kind === "file";
        return (
          head("分享到房间") +
          '<div class="yqk-info-card">' +
            '<strong>' + esc(d.title || "当前影片") + '</strong>' +
            '<small>' + esc(d.source || (isFile ? "本地" : "在线")) + '</small>' +
          '</div>' +
          '<p class="yqk-drawer-note">' +
            (isFile ? "只发送匹配信息，不上传文件或暴露本机路径。" : "房间成员将收到完整网址，请避免分享含私密凭证的链接。") +
          '</p>' +
          '<div class="yqk-drawer-foot">' +
            '<button type="button" class="yqk-btn quiet sm" data-act="share-cancel">取消</button>' +
            '<button type="button" class="yqk-btn plain sm" data-act="share-queue">加入房间片单</button>' +
            '<button type="button" class="yqk-btn primary sm" data-act="share-now">' + icon("play", 13) + '一起播放</button>' +
          '</div>'
        );
      }

      if (d.type === "leave" || d.type === "disable_sync") {
        const isDisable = d.type === "disable_sync";
        return (
          head(isDisable ? "关闭同步观影？" : "离开房间？") +
          '<p class="yqk-drawer-note">' +
            (st.room.hosting ? "你创建的房间将关闭。" : "断开房间同步。") +
            '个人片单会完整保留。' +
          '</p>' +
          '<div class="yqk-drawer-foot">' +
            '<button type="button" class="yqk-btn quiet sm" data-act="drawer-close">取消</button>' +
            '<button type="button" class="yqk-btn danger sm" data-act="' + (isDisable ? "confirm-disable-sync" : "confirm-leave") + '">确认离开</button>' +
          '</div>'
        );
      }

      if (d.type === "library") return '<section class="yqk-library" aria-label="检索个人影片"></section>';
      if (d.type === "bingo") return '<section class="yqk-library yqk-bingo" aria-label="看片宾果"></section>';
      if (d.type === "ballot") return '<section class="yqk-library yqk-ballot" aria-label="投票选片"></section>';
      if (d.type === "update") return '<section class="yqk-library yqk-update" aria-label="更新一起看"></section>';
      if (d.type === "series") return '<section class="yqk-library yqk-series" aria-label="选集"></section>';

      if (d.type === "plugins") {
        return global.YqkMarket ? '<section class="yqk-market" aria-label="插件市场"></section>'
          : head("内置插件") + buildPluginsListHtml();
      }

      if (d.type === "settings") {
        const endOpts = [
          ["stay", "保持画面"],
          ["compact", "自动收起"],
          ["next", "播下一部"],
        ];
        const followOpts = [
          ["ready", "准备后跟播"],
          ["always", "总是跟播"],
          ["manual", "手动确认"],
        ];
        const dockOpts = [
          ["right", "贴右侧"],
          ["left", "贴左侧"],
          ["none", "自由悬浮"],
        ];
        const themeOpts = [
          ["auto", "跟随系统"],
          ["light", "浅色"],
          ["dark", "深色"],
        ];
        const seg = function (act, cur, list) {
          return '<div class="yqk-seg">' + list.map(function (it) {
            return '<button type="button" class="' + (cur === it[0] ? "on" : "") + '" data-act="' + act + '" data-value="' + it[0] + '">' + it[1] + '</button>';
          }).join("") + '</div>';
        };
        return (
          head("偏好设置") +
          '<div class="yqk-pref-list">' +
            engine.section() + (langs?.section() || "") +
            '<div class="yqk-pref-group">' +
              '<div class="yqk-pref-title">快进 / 后退步长</div>' +
              seg("pref-step", String(st.prefs.seek_step), SEEK_STEPS.map(n => [String(n), n + " 秒"])) +
              '<small class="yqk-pref-hint">方向键 ← / → 和播控按钮同步生效。按住 Shift 只调自己的进度。</small>' +
              (st.prefs.rewind_seen ? '<button type="button" class="yqk-btn plain wide" data-act="pref-rewind-reset">重看私看提示</button>' : "") +
            '</div>' +
            (foley.ready
              ? '<div class="yqk-pref-group">' + foley.markup("prefs") +
                  '<small class="yqk-pref-hint">放映厅动作、心跳和同频的轻音效，只调自己听见的声音。</small></div>'
              : "") +
            '<div class="yqk-pref-group">' +
              '<div class="yqk-pref-title">播放结束后</div>' +
              seg("pref-end", st.prefs.end, endOpts) +
              '<small class="yqk-pref-hint">' + (st.companion ? esc(engine.name()) + " 的窗口由它自己管，这里只决定放完要不要接着放下一部。" : "选择「保持画面」时，播完最后一帧不会自动缩回小面板。") + '</small>' +
            '</div>' +
            '<div class="yqk-pref-group">' +
              '<div class="yqk-pref-title">房间开播时</div>' +
              seg("pref-follow", st.prefs.follow, followOpts) +
              '<small class="yqk-pref-hint">决定朋友发起播放时，你是否自动跟随展开画面。</small>' +
            '</div>' +
            (st.role !== "combined" && !st.companion
              ? '<div class="yqk-pref-group">' +
                  '<div class="yqk-pref-title">控制面板位置</div>' +
                  seg("pref-dock", st.docked, dockOpts) +
                  '<small class="yqk-pref-hint">控制独立小面板吸附在播放器左侧、右侧或自由悬浮。</small>' +
                '</div>'
              : "") +
            '<div class="yqk-pref-group">' +
              '<div class="yqk-pref-title">界面外观</div>' +
              seg("pref-theme", st.theme, themeOpts) +
            '</div>' +
            (st.updates
              ? '<div class="yqk-pref-group">' +
                  '<div class="yqk-pref-title">自动检查更新 · ' + esc(st.updates.current) + '</div>' +
                  seg("pref-updates", st.updates.enabled ? "on" : "off", [["on", "开启"], ["off", "关闭"]]) +
                  (updater?.can() && st.updates.enabled && st.updates.available
                    ? '<button type="button" class="yqk-btn plain wide" data-act="open-update" data-value="' + esc(st.updates.available) + '">' + icon("download", 14) + '更新到 ' + esc(st.updates.available) + '</button>' : "") +
                  '<small class="yqk-pref-hint">从 GitHub 检查公开版本，含预览版。有新版时在面板右下角提示，不会自动下载。</small>' +
                '</div>'
              : "") +
            (global.YqkKeys
              ? '<div class="yqk-pref-group">' +
                  '<div class="yqk-pref-title">快捷键和手势</div>' +
                  '<button type="button" class="yqk-btn plain wide" data-act="drawer-keys">' + icon("list", 14) + '看看都能怎么操作</button>' +
                  (st.companion ? "" : '<small class="yqk-pref-hint">放映窗里按 ? 随时能打开。</small>') +
                '</div>'
              : "") +
            (global.YqkExplode
              ? '<div class="yqk-pref-group">' +
                  '<div class="yqk-pref-title">中键切换界面</div>' +
                  seg("pref-boom", global.YqkExplodeFx.choice, global.YqkExplodeFx.names) +
                  '<button type="button" class="yqk-btn plain wide" data-act="boom-edit">' + icon("grip", 14) + '选择常用界面和顺序</button>' +
                  '<small class="yqk-pref-hint">在画面或空白处按鼠标中键，这些界面会悬成卡片供你切换。上面选拆开时的特效。</small>' +
                '</div>'
              : "") +
          '</div>' +
          '<div class="yqk-drawer-foot">' +
            '<button type="button" class="yqk-btn quiet sm" data-act="reset-layout" title="恢复默认窗口尺寸">恢复默认尺寸</button>' +
            '<button type="button" class="yqk-btn plain sm" data-act="drawer-plugins">' + icon("plug", 14) + '插件管理</button>' +
            '<button type="button" class="yqk-btn quiet sm" data-act="drawer-close">完成</button>' +
          '</div>'
        );
      }

      if (d.type === "keys") {
        return head("快捷键和手势") + '<p class="yqk-drawer-note">放映窗里按 ? 随时能打开。</p>' + global.YqkKeys.html({ seekStep: st.prefs.seek_step, seats: hall ? hall.enabled : isPluginEnabled("hall"), single: st.role === "combined" });
      }

      if (d.type === "trash") {
        const inRoom = st.room.active;
        const scope = inRoom && st.trash.scope === "room" ? "room" : "personal";
        const bucket = scope === "room" ? st.trash.room : st.trash.personal;
        const items = bucket.items || [];
        const pTotal = st.trash.personal.total || 0;
        const rTotal = Math.max(st.room.trashCount || 0, st.trash.room.total || 0);
        const canPurge = scope === "personal" || canManageRoomTrash();

        const tabs = inRoom
          ? '<div class="yqk-seg yqk-trash-tabs">' +
              '<button type="button" class="' + (scope === "personal" ? "on" : "") + '" data-act="trash-scope-personal">我的回收站<span class="yqk-num"> ' + pTotal + '</span></button>' +
              '<button type="button" class="' + (scope === "room" ? "on" : "") + '" data-act="trash-scope-room">房间回收站<span class="yqk-num"> ' + rTotal + '</span></button>' +
            '</div>'
          : "";

        const bodyHtml = !items.length
          ? '<div class="yqk-list-empty yqk-trash-empty" data-scope="' + scope + '">' + icon("trash", 22) + '<span>' + (scope === "room" ? "房间回收站是空的" : "回收站是空的") + '</span></div>'
          : '<div class="yqk-trash-list" data-scope="' + scope + '">' + items.map(function (it) {
              const meta = [];
              const src = sourceLabel(it);
              if (src) meta.push(src);
              if (scope === "room" && it.by) meta.push(it.by);
              if (typeof it.dur === "number" && it.dur > 0) meta.push(fmtTime(it.dur));
              return (
                '<div class="yqk-trash-row" draggable="true" data-trash-scope="' + scope + '" data-trash-id="' + esc(it.id) + '">' +
                  '<span class="yqk-row-grip" aria-hidden="true">' + icon("grip", 12) + '</span>' +
                  '<div class="yqk-trash-main">' +
                    '<div class="yqk-trash-title">' + esc(trashLabel(it)) + '</div>' +
                    (meta.length ? '<div class="yqk-trash-meta yqk-num">' + esc(meta.join(" · ")) + '</div>' : "") +
                  '</div>' +
                  '<div class="yqk-trash-ops">' +
                    '<button type="button" class="yqk-btn plain sm" data-act="trash-restore" data-scope="' + scope + '" data-id="' + esc(it.id) + '" title="恢复到片单">' + icon("undo", 13) + '恢复</button>' +
                    (canPurge
                      ? '<button type="button" class="yqk-btn icon sm danger-quiet" data-act="trash-purge" data-scope="' + scope + '" data-id="' + esc(it.id) + '" title="永久删除">' + icon("close", 13) + '</button>'
                      : "") +
                  '</div>' +
                '</div>'
              );
            }).join("") + moreButton("trash-more", scope, items.length, bucket.total) + '</div>';

        const footHtml = items.length && canPurge
          ? (st.trash.confirmClear
              ? '<div class="yqk-drawer-foot yqk-confirm-bar">' +
                  '<span>确认永久清空' + (scope === "room" ? "房间" : "") + '回收站？</span>' +
                  '<button type="button" class="yqk-btn quiet sm" data-act="trash-clear-cancel">取消</button>' +
                  '<button type="button" class="yqk-btn danger sm" data-act="trash-clear-confirm" data-scope="' + scope + '">确认清空</button>' +
                '</div>'
              : '<div class="yqk-drawer-foot">' +
                  '<button type="button" class="yqk-btn danger-quiet sm" data-act="trash-clear-ask">清空回收站</button>' +
                  '<button type="button" class="yqk-btn quiet sm" data-act="drawer-close">关闭</button>' +
                '</div>')
          : '<div class="yqk-drawer-foot">' +
              (!canPurge && items.length ? '<span class="yqk-trash-perm">仅房主可永久删除或清空</span>' : "") +
              '<button type="button" class="yqk-btn quiet sm" data-act="drawer-close">关闭</button>' +
            '</div>';

        return (
          head("回收站") +
          tabs +
          (scope === "personal" && global.YqkLibrary && st.trash.personal.total > 0
            ? '<button type="button" class="yqk-btn quiet sm" data-act="drawer-library" data-scope="trash">' +
              icon("search", 14) + '搜索全部 ' + st.trash.personal.total + ' 条记录</button>' : "") +
          '<p class="yqk-drawer-note">移出片单不会删除本机文件。可直接将条目拖回片单或点击恢复。</p>' +
          bodyHtml +
          footHtml
        );
      }

      return "";
    }

    function renderDrawer(force) {
      if (vaultView) {
        if (st.drawer?.type === "vault") return vaultView.changed();
        vaultView.destroy();
        vaultView = null;
        elDrawer.classList.remove("library-drawer");
      }
      if (bingoView) {
        if (st.drawer?.type === "bingo") return;
        bingoView.destroy();
        bingoView = null;
        elDrawer.classList.remove("library-drawer");
      }
      if (ballotView) {
        if (st.drawer?.type === "ballot") return;
        ballotView.destroy();
        ballotView = null;
        elDrawer.classList.remove("library-drawer");
      }
      if (updateView) {
        if (st.drawer?.type === "update") return;
        updateView.destroy();
        updateView = null;
        elDrawer.classList.remove("library-drawer");
      }
      if (seriesView) {
        if (st.drawer?.type === "series" && st.drawer === seriesView.of) return;
        seriesView.destroy();
        seriesView = null;
        elDrawer.classList.remove("library-drawer");
      }
      if (libraryView) {
        if (st.drawer?.type === "library") return;
        libraryView.destroy();
        libraryView = null;
        elDrawer.classList.remove("library-drawer");
      }
      if (marketView) {
        if (st.drawer?.type === "plugins") {
          marketView.builtinsChanged();
          return;
        }
        marketView.destroy();
        marketView = null;
        elDrawer.classList.remove("market-drawer");
      }
      if (!st.drawer) {
        elDrawer.hidden = true;
        elDrawer.innerHTML = "";
        drawerKey = "";
        drawerKind = "";
        return;
      }
      // 房间状态或主题变化时保留输入、焦点和进行中的提交。
      if (!force && drawerKind === "url" && st.drawer.type === "url") {
        const share = elDrawer.querySelector("[data-act=url-room]");
        if (share && !share.disabled && st.drawer.session !== st.room.session) {
          share.disabled = true;
          elDrawer.querySelector("#yqk-url-note").textContent = "房间已变更，请重新打开链接窗口再分享。";
        }
        return;
      }
      if (!force && ["create", "join"].includes(st.drawer.type) && elDrawer.querySelector(".yqk-room-tabs")) return;
      const nextKey = JSON.stringify([
        st.drawer.type === "roll" ? organizer.rollKey(st.drawer.scope) : null,
        st.drawer.type, st.drawer.id, st.drawer.host, st.drawer.type === "share" ? st.drawer.item_id : st.drawer.title, st.drawer.queueOnly, st.drawer.edit,
        !!st.room.invite, st.prefs.end, st.prefs.follow, st.prefs.seek_step, st.prefs.rewind_seen, st.theme, st.role, st.docked,
        st.trash.scope, st.trash.personal.total, st.trash.room.total, st.trash.confirmClear,
        st.room.controlMode, st.room.isHost, st.room.discoverable, st.room.session,
      ]);
      if (!force && nextKey === drawerKey && !elDrawer.hidden) return;
      drawerKey = nextKey;
      // 首次打开由样式播放。同一抽屉刷新时只移动变化的条目，换成另一种抽屉才重新进场。
      const kind = st.drawer.type === "create" ? "join" : st.drawer.type;
      const same = drawerKind === kind;
      const turned = drawerKind && !same;
      drawerKind = kind;
      elDrawer.hidden = false;
      elDrawer.className = "yqk-drawer" + (st.drawer.type === "trust" ? " warn" : "");
      const listTop = same && elDrawer.querySelector('.yqk-trash-list[data-scope="' + st.trash.scope + '"]')?.scrollTop;
      motion.swap(elDrawer, () => {
        elDrawer.innerHTML = buildDrawerHtml(st.drawer);
        const list = listTop && elDrawer.querySelector(".yqk-trash-list");
        if (list) list.scrollTop = listTop;
      }, !same || !!internalDrag);
      if (turned) {
        elDrawer.scrollTop = 0;                            // 换了一页，从头看起
        motion.enter(elDrawer, { y: -6 });
      }
      if (st.drawer.type === "bingo" && global.YqkBingo) {
        elDrawer.classList.add("library-drawer");
        bingoView = global.YqkBingo.mount(elDrawer.querySelector(".yqk-bingo"), {
          st, call: syncCall, notify: showToast, icon, close: closeDrawer
        });
        return;
      }
      if (st.drawer.type === "ballot" && global.YqkBallot) {
        elDrawer.classList.add("library-drawer");
        ballotView = global.YqkBallot.mount(elDrawer.querySelector(".yqk-ballot"), { st, client, icon, call: syncCall, notify: showToast });
        return;
      }
      if (st.drawer.type === "update" && updater) {
        elDrawer.classList.add("library-drawer");
        updateView = updater.mount(elDrawer.querySelector(".yqk-update"));
        return;
      }
      if (st.drawer.type === "series" && global.YqkSeries) {
        elDrawer.classList.add("library-drawer");
        seriesView = Object.assign(global.YqkSeries.mount(elDrawer.querySelector(".yqk-series"), {
          client, esc, icon, st, source: st.drawer, groups: groupNames, notify: showToast,
          done(text) { closeDrawer(); showToast("ok", text); }
        }), { of: st.drawer });
        return;
      }
      if (st.drawer.type === "vault" && global.YqkVault) {
        elDrawer.classList.add("library-drawer");
        vaultView = global.YqkVault.mount(elDrawer.querySelector(".yqk-vault"), {
          client, st, icon, hold: () => tools.replay?.hold(),
          done(what, itemId) {
            closeDrawer();
            if (what === "play") {
              st.currentId = itemId || null;
              handleAction("go-player");
            }
            else showToast("ok", what === "match" ? "已匹配，正在跟上房间" : "已提交影片，等待房间切换");
          }
        });
        return;
      }
      if (st.drawer.type === "library" && global.YqkLibrary) {
        elDrawer.classList.add("library-drawer");
        libraryView = global.YqkLibrary.mount(elDrawer.querySelector(".yqk-library"), {
          client, esc, icon, trash: !!st.drawer.trash, current: () => st.currentId,
          labels: ability("queue_labels"), lists: ability("public_lists"), notify: showToast, seen(names) { groupNames = names; }, openList,
          play(item) { closeDrawer(); return requestQueueSelect(item.id, { item }); },
          remove: id => removePlaylistItemWithUndo("personal", id),
          restore: id => restoreTrashItem("personal", id)
        });
        return;
      }
      if (st.drawer.type === "plugins" && global.YqkMarket) {
        elDrawer.classList.add("market-drawer");
        marketView = global.YqkMarket.mount(elDrawer.querySelector(".yqk-market"), {
          client, esc, builtin: buildPluginsListHtml, enabled: isPluginEnabled, togglePlugin,
          chooseAvatar: hall?.chooseMarket, wearing: hall?.worn, lacks: engine.lacks, parts: parts?.on() ? parts : null,
          closeIcon: icon("close", 15), focusId: st.drawer.focusId
        });
        return;
      }
      bindDrawerForms(elDrawer);
    }

    function bindDrawerForms(container) {
      for (const pick of container.querySelectorAll("[data-lang]")) pick.addEventListener("change", () => langs.act(pick.dataset.lang, pick.value));
      const urlForm = container.querySelector("#yqk-form-url");
      if (urlForm) {
        const input = urlForm.querySelector("#yqk-url-input"), part = urlForm.querySelector("#yqk-url-part");
        const updatePart = () => {
          const item = global.YqkLinks.biliVideo(input.value.trim());
          part.parentElement.hidden = part.disabled = !item;
          part.value = item ? String(item.part || 1) : "";
        };
        input.addEventListener("input", updatePart);
        const said = urlForm.querySelector(".yqk-url-said"), say = (text, bad) => { said.textContent = text; said.classList.toggle("bad", Boolean(bad)); };
        const take = global.YqkLinks.accept(input, { client, on: () => ability("share_text"), say });
        // 普通网址当场就能用，只有整段文案才要等后端取一下
        urlForm.link = () => {
          const text = input.value.trim(), fine = url => {
            if (!url || /^https?:\/\/\S+$/i.test(url) && URL.canParse(url)) return url;
            say("没有认出链接，请粘贴完整的网址", true);
            input.focus();
            return "";
          };
          return ability("share_text") && global.YqkLinks.shared(text) ? take().then(fine) : ability("share_text") ? fine(text) : text;
        };
        part.addEventListener("input", () => {
          const item = global.YqkLinks.biliVideo(input.value.trim());
          if (!item || !part.validity.valid || input.readOnly) return;
          const n = part.valueAsNumber;
          input.value = item.base + (n > 1 ? "?p=" + n : "");
        });
        updatePart();
        urlForm.addEventListener("submit", async function (e) {
          e.preventDefault();
          if (urlForm.ariaBusy === "true") return;
          let val = urlForm.link();
          if (val.then) val = await val;
          if (!val || !urlForm.isConnected) return;
          if (st.drawer && st.drawer.queueOnly) {
            await requestQueueAdd(val);
          } else {
            await requestOpen(val);
          }
        });
      }
      const mapForm = container.querySelector("#yqk-form-mapping");
      if (mapForm) {
        global.YqkNetwork.checkEndpoint(mapForm.elements.external);
        mapForm.addEventListener("submit", async function (e) {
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
            showToast("ok", "邀请已生成");
          } catch (err) {
            showToast("error", (err && err.message) || "请检查外部地址和端口");
          } finally { submit.disabled = false; }
        });
      }
      const nearby = st.room.lanDiscovery && global.YqkNearby;
      if (nearby && st.drawer.type === "invite" && st.room.discoverable && st.room.hosting)
        nearby.invite(container, { st, client, icon, call: syncCall });
      const createForm = container.querySelector("#yqk-form-create");
      if (createForm) {
        let offers;
        // Keep both drafts in this drawer only. Defer network enumeration until creation is chosen.
        const selectRoomForm = function (create) {
          if (container.querySelector('form [type="submit"][aria-busy="true"]')) return;
          const join = container.querySelector("#yqk-form-join");
          const nick = container.querySelector(create ? "#yqk-create-nick" : "#yqk-join-nick");
          nick.value = container.querySelector(create ? "#yqk-join-nick" : "#yqk-create-nick").value;
          st.drawer.type = create ? "create" : "join";
          join.hidden = create;
          createForm.hidden = !create;
          if (create && !createForm.dataset.bound) {
            global.YqkNetwork.bind(createForm, client);
            if (nearby) offers = nearby.host(createForm);
            createForm.dataset.bound = "1";
          }
          motion.swap(container.querySelector(".yqk-room-tabs"), () => {
            container.querySelectorAll(".yqk-room-tabs button").forEach(function (button) {
              const on = button.dataset.act === "drawer-" + st.drawer.type;
              button.classList.toggle("on", on);
              button.setAttribute("aria-pressed", String(on));
            });
          });
          motion.enter(create ? createForm : join);
          container.scrollTop = 0;
          (create ? nick : container.querySelector("#yqk-join-invite")).focus();
          syncWindow();
        };
        container.querySelector(".yqk-room-tabs").addEventListener("click", function (e) {
          const tab = e.target.closest("button");
          if (tab && tab.getAttribute("aria-pressed") !== "true") selectRoomForm(tab.dataset.act === "drawer-create");
        });
        if (!createForm.hidden) selectRoomForm(true);
        createForm.addEventListener("submit", async function (e) {
          e.preventDefault();
          const nick = ((container.querySelector("#yqk-create-nick") || {}).value || "").trim();
          const roomName = ((container.querySelector("#yqk-create-room") || {}).value || "").trim() || "放映室";
          const shareBox = container.querySelector("#yqk-create-share");
          const shareCur = Boolean(shareBox?.checked);
          const shareEntry = shareCur ? Number(shareBox.dataset.entry) : null;
          if (!nick) {
            showToast("warn", "请填写昵称");
            return;
          }
          const submit = createForm.querySelector('[type="submit"]');
          if (submit.disabled) return;
          const settings = global.YqkNetwork.read(createForm);
          if (["lan", "vpn"].includes(settings.mode) && offers?.()) settings.discoverable = true;
          submit.disabled = true;
          const label = submit.lastChild.textContent;
          submit.classList.add("yqk-connecting");
          submit.setAttribute("aria-busy", "true");
          submit.lastChild.textContent = "连接中…";
          try {
            const res = await syncCall("room.create", Object.assign({}, settings, { name: nick, room: roomName,
              share_current: shareCur, share_entry: shareEntry }));
            createForm.reset();
            applySyncState(Object.assign({ active: true, me: nick, name: roomName, following: shareCur }, res || {}));
            // 仅在已有影片播放或分享当前片时留在放映视图；无片时留在房间大厅
            if (!st.playback.loaded) st.view = "home";
            st.sideTab = "room";
            st.listScope = "room";
            openDrawer({ type: "invite" });
            renderAll();
          } catch (err) {
            if (!global.YqkNetwork.explain(createForm, err)) showToast("error", (err && err.message) || "创建房间失败");
          } finally {
            submit.disabled = false;
            submit.classList.remove("yqk-connecting");
            submit.removeAttribute("aria-busy");
            submit.lastChild.textContent = label;
          }
        });
      }
      const joinForm = container.querySelector("#yqk-form-join");
      if (joinForm) {
        const scan = nearby && nearby.join(joinForm, { call: syncCall, icon });
        if (st.drawer.invite) joinForm.querySelector("#yqk-join-invite").value = st.drawer.invite;
        const confirmed = global.YqkNetwork.bindInvitation(joinForm, st.room.relayAvailable);
        joinForm.addEventListener("submit", async function (e) {
          e.preventDefault();
          if (!confirmed() || joinForm.querySelector('[type="submit"]').disabled) return;
          const local = scan ? scan.read() : null;
          if (local === false) return;
          const nick = ((container.querySelector("#yqk-join-nick") || {}).value || "").trim();
          const invite = ((container.querySelector("#yqk-join-invite") || {}).value || "").trim();
          if (!nick || (!invite && !local)) {
            showToast("warn", "请填写昵称并粘贴邀请");
            return;
          }
          const submit = joinForm.querySelector('[type="submit"]');
          if (submit.disabled) return;
          submit.disabled = true;
          const label = submit.lastChild.textContent;
          submit.classList.add("yqk-connecting");
          submit.setAttribute("aria-busy", "true");
          submit.lastChild.textContent = "连接中…";
          try {
            const res = local ? await syncCall("room.lan_join", { name: nick, ...local }) :
              await syncCall("room.join", { name: nick, invite: invite });
            joinForm.reset();
            applySyncState(Object.assign({ active: true, me: nick, following: true }, res || {}));
            if (!st.playback.loaded) st.view = "home";
            st.sideTab = "room";
            st.listScope = "room";
            closeDrawer();
            renderAll();
          } catch (err) {
            if (local) scan.failed(err);
            else if (!global.YqkNetwork.explain(joinForm, err)) showToast("error", (err && err.message) || "加入房间失败，请核对邀请和网络");
          } finally {
            submit.disabled = false;
            submit.classList.remove("yqk-connecting");
            submit.removeAttribute("aria-busy");
            submit.lastChild.textContent = label;
            confirmed();
          }
        });
      }
    }

    // -------------------------------------------------------- 侧栏成员、聊天、片单与插件
    function chatMessageHtml(m) {
      const capsule = capsules.html(m);
      if (capsule) return capsule;
      if (m.kind === "sys" || m.kind === "error") {
        return '<div class="yqk-msg sys">' + esc(m.text) + '</div>';
      }
      let time = m.time || "";
      if (!time && Number.isFinite(m.ts)) {
        const date = new Date(m.ts * 1000);
        if (Number.isFinite(date.valueOf())) time = date.toTimeString().slice(0, 5);
      }
      return '<div class="yqk-msg' + (m.from && m.from === st.room.me ? " is-mine" : "") + '">' + avatar(m.from || "?", 26) +
        '<div class="yqk-msg-body">' +
          '<div class="yqk-msg-sender"><strong>' + esc(m.from || "成员") + '</strong><span class="yqk-num">' + esc(time) + '</span></div>' +
          '<div class="yqk-msg-text">' + esc(m.text || "") + '</div>' +
        '</div></div>';
    }

    function showUnread(count) {
      unread = Math.min(300, count);
      const button = elSideBody.querySelector("[data-act=chat-latest]");
      if (!button) return;
      button.hidden = !unread;
      button.textContent = unread ? (unread > 99 ? "99+" : unread) + " 条新消息 ↓" : "";
    }

    function nearChatEnd(box) {
      return box.scrollHeight - box.clientHeight - box.scrollTop <= 8;
    }

    function renderChatMessagesOnly(entry) {
      const list = st.room.chat;
      if (!chatMounted || (!entry && displayedChat === list)) return;
      const box = elSideBody.querySelector("#yqk-messages");
      if (!box) return;
      const follow = nearChatEnd(box);
      let added = null;
      if (entry && displayedChat === list && list.length > 1) {
        // Keep old nodes in place so a selection and the reading position
        // survive a new message, even after reaching the in-memory limit.
        if (box.childElementCount === list.length) {
          const first = box.firstElementChild;
          const delta = follow ? 0 : first.nextElementSibling.offsetTop - first.offsetTop;
          first.remove();
          if (!follow) box.scrollTop -= delta;
        }
        box.insertAdjacentHTML("beforeend", chatMessageHtml(entry));
        added = box.lastElementChild;
        if (!follow) showUnread(unread + 1);
      } else {
        displayedChat = list;
        box.innerHTML = list.length ? list.map(chatMessageHtml).join("")
          : '<div class="yqk-msg sys">房间已就绪</div>';
        showUnread(0);
      }
      if (follow) box.scrollTop = box.scrollHeight;
      // 先滚到底再播放，位移不会算进滚动高度。正在往上翻时不打扰。
      if (follow && added) motion.enter(added, { y: 6 });
    }

    function memberStateHtml(m) {
      const now = presenceOf.read(m, roomOnline());
      if (m.shield === true && !now.stuck && !now.lag)
        return '<span class="yqk-member-state shielded">' + icon("shield", 12) + '护盾中</span>';
      if (now.state === "stopped") return '<span class="yqk-member-state muted">自己停着</span>';
      if (now.lag) return '<span class="yqk-member-state private">' + icon("lock", 12) + now.text + '</span>';
      const s = m.activity === "ready" ? m.status || "ready" : m.activity ? now.state : m.status || "";
      const lag = typeof m.lag === "number" && Math.abs(m.lag) >= 0.3
        ? " (" + (m.lag > 0 ? "+" : "") + m.lag.toFixed(1) + "s)"
        : "";
      if (s === "missing" || m.missing) {
        return '<span class="yqk-member-state warn">' + icon("alert", 12) + '缺文件</span>';
      }
      if (s === "buffering") {
        const waitBtn = !m.me && !liveRoom.notice() && canControlRoom()
          ? '<button type="button" class="yqk-btn plain xs yqk-wait-btn" data-act="room-pause-wait" title="暂停房间等待对方缓冲">等一下</button>'
          : "";
        return '<span class="yqk-member-ops">' + waitBtn + '<span class="yqk-member-state buffering">缓冲中…</span></span>';
      }
      if (s === "loading" || m.loading) {
        return '<span class="yqk-member-state muted">' + (roomOnline() ? "解析中…" : "加载中…") + '</span>';
      }
      if (s === "catching_up") {
        const rateTxt = typeof m.rate === "number" && m.rate > 1 ? " " + m.rate.toFixed(2).replace(/\.?0+$/, "") + "×" : "";
        return '<span class="yqk-member-state catching">' + icon("clock", 12) + '追赶中' + esc(rateTxt || lag) + '</span>';
      }
      if (s === "away" || m.private_viewing) {
        return '<span class="yqk-member-state private">' + icon("lock", 12) + '自己看</span>';
      }
      if (s === "waiting") {
        return '<span class="yqk-member-state waiting">待加入</span>';
      }
      if (s === "watching") {
        return '<span class="yqk-member-state watching">' + icon("play", 11) + '同看中' + esc(lag) + '</span>';
      }
      if (s === "ready" || m.ready) {
        return '<span class="yqk-member-state">' + icon("check", 13) + '已准备' + esc(lag) + '</span>';
      }
      return '<span class="yqk-member-state muted">在线</span>';
    }

    function buildRoomMembersInner() {
      const amHost = Boolean(st.room.isHost || st.room.hosting);
      const isHostMode = st.room.controlMode === "host";
      const canExpandFromMember = st.role === "panel";
      const membersHtml = st.room.members.map(function (m) {
        const isOwner = Boolean(m.is_host || m.host || (st.room.owner && m.name === st.room.owner) || (m.me && amHost));
        const meClickable = canExpandFromMember && m.me;
        return (
          (meClickable
            ? '<button type="button" class="yqk-member is-me-action" data-act="open-player-win" title="点击展开放映窗">'
            : '<div class="yqk-member">') +
            '<span class="yqk-member-id">' +
              avatar(m.name || "?", 22) +
              '<span class="yqk-member-name">' + esc(m.name || "成员") + (m.me ? "（你）" : "") + '</span>' +
              (isOwner ? '<span class="yqk-crown" title="房主">' + icon("crown", 12) + '</span>' : "") +
            '</span>' +
            memberStateHtml(m) +
          (meClickable ? '</button>' : '</div>')
        );
      }).join("");

      const hostCtrlHtml = amHost
        ? '<button type="button" class="yqk-btn sm ' + (isHostMode ? "lit" : "plain") + '" data-act="room-control-mode" title="切换全员可控或仅房主可控">' +
            icon(isHostMode ? "lock" : "unlock", 12) + (isHostMode ? "仅房主" : "全员控") + '</button>'
        : (isHostMode ? '<span class="yqk-host-badge" title="房主开启了仅房主可控">' + icon("lock", 11) + '房主控</span>' : "");

      return (
        '<div class="yqk-room-top">' +
          '<span class="yqk-room-title">房间成员（' + st.room.members.length + '）' + (st.role === "panel" && tools.net?.on() ? '<button type="button" class="yqk-btn icon quiet sm" data-tool="net" title="连接诊断" aria-label="连接诊断">' + icon("signal", 13) + '</button>' : "") + '</span>' +
          '<div class="yqk-room-top-ops">' +
            hostCtrlHtml +
            '<button type="button" class="yqk-btn sm ' + (st.room.ready ? "ok" : "plain") + '" data-act="room-ready">' +
              (st.room.ready ? "已准备" : "点我准备") +
            '</button>' +
          '</div>' +
        '</div>' +
        (st.room.relayStatus ? '<span class="yqk-relay-status" role="status">' + esc(global.YqkNetwork.relayText(st.room.relayStatus)) + '</span>' : "") +
        liveRoom.strip() + '<div class="yqk-member-list">' + membersHtml + '</div>' + (showPlayerStage() ? reunion?.strip() || "" : "") + roomShows() + rest.markup("panel")
      );
    }

    function buildPluginsListHtml() {
      const list = st.plugins;
      if (!list.length) return '<p class="yqk-drawer-note">尚未收到本机插件状态</p>';
      const descMap = {
        sync: "与朋友同步播控、聊天与共享片单",
        hall: "沙发座位、个人形象、动作与激光笔。停用后不再收发互动",
        danmaku: "自动加载 B 站视频弹幕",
        panel: "兼容旧版浏览器伴侣面板",
      };
      const signs = { sync: "users", hall: "seat", danmaku: "chat", panel: "panel" };
      return list.map(function (p) {
        return (
          '<div class="yqk-plugin-row">' +
            '<span class="mk-symbol" aria-hidden="true">' + icon(signs[p.plugin_id] || "plug", 19) + '</span>' +
            '<div><strong>' + esc(p.name || p.plugin_id) + '</strong><small>' + esc(descMap[p.plugin_id] || "") + '</small></div>' +
            '<button type="button" class="yqk-switch" data-act="toggle-plugin" aria-label="' + esc(p.name || p.plugin_id) + '" aria-pressed="' + !!p.enabled + '" data-id="' + esc(p.plugin_id) + '">' +
              '<span class="yqk-toggle ' + (p.enabled ? "yes" : "") + '"><i></i></span>' +
            '</button>' +
          '</div>'
        );
      }).join("");
    }

    function renderSideBody() {
      capsules.changed();
      // 大厅态有房时固定展示成员与聊天；放映态按 sideTab 展示
      if (!showPlayerStage() && !st.room.active) {
        chatMounted = false;
        sideTabShown = "";
        elSideBody.replaceChildren();
        return;
      }
      const activeTab = (!showPlayerStage() && st.room.active) ? "room" : st.sideTab;
      if (sideTabShown && sideTabShown !== activeTab) motion.enter(elSideBody);
      sideTabShown = activeTab;

      // 保持聊天框稳定不销毁（跨大厅 ↔ 放映切换不断输入焦点与草稿）
      if (activeTab === "room" && st.room.active && chatMounted && elSideBody.querySelector("#yqk-messages")) {
        const memBox = elSideBody.querySelector("#yqk-room-members");
        const html = buildRoomMembersInner();
        if (memBox && html !== membersHtml) {
          const top = memBox.querySelector(".yqk-member-list").scrollTop;
          membersHtml = html;
          memBox.innerHTML = html;
          memBox.querySelector(".yqk-member-list").scrollTop = top;
        }
        const osdToggle = elSideBody.querySelector("#yqk-osd-toggle");
        if (osdToggle) osdToggle.className = "yqk-toggle" + (st.room.osdChat ? " yes" : "");
        renderChatMessagesOnly();
        return;
      }

      if (chatMounted && st.room.active) chatDraft = elSideBody.querySelector("#yqk-chat-input")?.value || "";
      chatMounted = false;
      displayedChat = null;

      if (activeTab === "room" && st.room.active) {
        membersHtml = buildRoomMembersInner();
        sideListHtml = "";
        elSideBody.innerHTML =
          '<section class="yqk-room-members" id="yqk-room-members">' + membersHtml + '</section>' +
          '<div class="yqk-chat-head">' +
            '<span>房间聊天</span>' +
            '<button type="button" class="yqk-switch" data-act="dub-toggle" title="只在本机显示或隐藏现场配音" aria-label="显示现场配音" hidden>' +
              '配音<span class="yqk-toggle"><i></i></span></button>' +
            '<button type="button" class="yqk-chat-latest" data-act="chat-latest" hidden></button>' +
            (engine.can("danmaku") ? '<button type="button" class="yqk-switch" data-act="room-osd-chat">' +
              '<span>画面弹幕</span><span id="yqk-osd-toggle" class="yqk-toggle ' + (st.room.osdChat ? "yes" : "") + '"><i></i></span>' +
            '</button>' : "") +
          '</div>' +
          '<div class="yqk-messages" id="yqk-messages" role="log" aria-label="房间聊天"></div>' +
          (client.hall ? '<div class="hall-quick" id="yqk-hall-quick" role="group" aria-label="做动作" hidden></div>' : "") +
          capsules.composer() +
          '<form class="yqk-chat-form" id="yqk-chat-form">' +
            '<input id="yqk-chat-input" type="text" maxlength="500" placeholder="发条消息…" autocomplete="off">' +
            capsules.button() +
            '<button type="button" data-act="dub-compose" class="yqk-btn icon sm" hidden title="现场配音 · /dub 台词（最多 40 字）" aria-label="现场配音">' + icon("captions", 15) + '</button>' +
            '<span id="yqk-beat-slot"></span>' +
            '<button type="submit" class="yqk-btn icon sm" title="发送">' + icon("send", 15) + '</button>' +
          '</form>';
        chatMounted = true;
        const messages = elSideBody.querySelector("#yqk-messages");
        messages.addEventListener("scroll", () => {
          if (unread && messages.isConnected && nearChatEnd(messages)) showUnread(0);
        }, {passive:true});
        const inputEl = elSideBody.querySelector("#yqk-chat-input");
        inputEl.value = chatDraft;
        capsules.mount();
        inputEl.addEventListener("input", liveRoom.chat);
        liveRoom.chat();
        let composing = false, pending = false;
        inputEl.addEventListener("compositionstart", () => { composing = true; });
        inputEl.addEventListener("compositionend", () => { composing = false; });
        renderChatMessagesOnly();
        paintBeat();

        const chatForm = elSideBody.querySelector("#yqk-chat-form");
        if (chatForm) {
          chatForm.addEventListener("submit", async function (e) {
            e.preventDefault();
            if (composing || pending || !st.room.active) return;
            const draft = inputEl.value, text = draft.trim(), session = chatSession;
            if (!text) return;
            pending = true;
            try {
              if (capsules.handles(draft)) await capsules.send(draft);
              else await liveRoom.send(draft);
              if (destroyed || session !== chatSession) return;
              const field = elSideBody.querySelector("#yqk-chat-input");
              if (field && field.value === draft && !composing) field.value = "";
              if (chatDraft === draft) chatDraft = "";
              liveRoom.chat();
              capsules.paint();
            } catch (err) {
              if (!destroyed && session === chatSession) showToast("error", err.message || "发送失败");
            } finally {
              pending = false;
            }
          });
        }
        return;
      }

      if (activeTab === "list") {
        const showRoom = st.room.active && st.listScope === "room";
        const rows = showRoom ? st.room.playlist : st.queue.items;
        const trashCount = showRoom
          ? Math.max(st.room.trashCount || 0, st.trash.room.total || 0)
          : (st.trash.personal.total || 0);
        const headHtml =
          '<div class="yqk-list-head">' +
            (st.room.active
              ? '<div class="yqk-scope-tabs">' +
                  '<button type="button" class="yqk-scope-tab ' + (showRoom ? "on" : "") + '" data-act="list-room">房间<span class="yqk-scope-count yqk-num">' + st.room.playlistTotal + '</span></button>' +
                  '<button type="button" class="yqk-scope-tab ' + (!showRoom ? "on" : "") + '" data-act="list-personal">我的<span class="yqk-scope-count yqk-num">' + st.queue.total + '</span></button>' +
                '</div>'
              : '<div class="yqk-scope-tabs"><span class="yqk-scope-tab on">我的片单<span class="yqk-scope-count yqk-num">' + st.queue.total + '</span></span></div>') +
            '<div class="yqk-list-head-ops">' +
              organizer.rollEntry(showRoom ? "room" : "personal") +
              (showRoom ? (spot?.busy ? "" : metro?.strip() || "") : findButton) +
              (!showRoom ? organizer.entry() : "") +
              '<button type="button" class="yqk-btn icon sm quiet yqk-trash-btn" data-act="drawer-trash" data-scope="' + (showRoom ? "room" : "personal") + '" title="' + (showRoom ? "房间回收站" : "回收站") + '">' +
                icon("trash", 14) +
                (trashCount > 0 ? '<span class="yqk-mini-badge yqk-num">' + trashCount + '</span>' : "") +
              '</button>' +
              '<button type="button" class="yqk-btn icon sm" data-act="drawer-open" title="添加影片">' + icon("plus", 15) + '</button>' +
            '</div>' +
          '</div>';
        const html = '<div class="yqk-side-scroll" data-scope="' + st.listScope + '">' +
            headHtml +
            (showRoom && !metro?.live() ? spot?.strip() || "" : "") +
            buildUnifiedPlaylistHtml(rows, showRoom ? "room" : "personal", { compact: true }) +
          '</div>';
        const current = elSideBody.querySelector(".yqk-side-scroll");
        if (!current || html !== sideListHtml) {
          const top = current?.dataset.scope === st.listScope ? current.scrollTop : 0;
          sideListHtml = html;
          const held = holdFocus(elSideBody);
          motion.swap(elSideBody, () => {
            elSideBody.innerHTML = html;
            giveBack(elSideBody, held);
            elSideBody.firstElementChild.scrollTop = top;
          }, !current || !!internalDrag || dropState.active);
          noticeTrash(elSideBody, showRoom ? "room" : "personal", trashCount);
        }
        return;
      }

      elSideBody.innerHTML = "";
    }

    // 放映窗有标题栏、面板没有，照宿主给的差值挪一下，两扇窗的拉耳才在同一高度。
    function placeSeam(state) {
      if (st.role !== "panel" || !Number.isFinite(state.seam)) return;
      const offset = state.seam + "px";
      if (elShell.style.getPropertyValue("--seam") !== offset) elShell.style.setProperty("--seam", offset);
    }

    function renderDockEar() {
      const show = Boolean(st.role === "panel" && !st.companion && (st.docked === "right" || st.docked === "left"));
      if (!show) {
        if (lastDockEarKey !== "off") {
          lastDockEarKey = "off";
          elDockEar.hidden = true;
        }
        return;
      }
      const side = st.docked === "right" ? "left" : "right";
      const open = wantPlayerStage();
      // 箭头朝向物理推拉方向：展开时指向放映窗侧（推回/收起放映窗），收起时反向拉出
      const arrow = side === "left" ? (open ? "back" : "right") : (open ? "right" : "back");
      const label = open ? "收起放映窗" : "展开放映窗";
      const key = side + "|" + open;
      if (key === lastDockEarKey) return;
      lastDockEarKey = key;
      elDockEar.hidden = false;
      elDockEar.dataset.side = side;
      elDockEar.title = label;
      elDockEar.setAttribute("aria-label", label);
      elDockEar.setAttribute("aria-expanded", String(open));
      const tipHtml = '<span class="yqk-ear-tip" aria-hidden="true">' + label + '</span>';
      elDockEar.innerHTML = side === "left" ? (icon(arrow, 14) + tipHtml) : (tipHtml + icon(arrow, 14));
    }

    function renderSideEar() {
      // 放映窗空着时也要留着它，不然面板收起后就叫不回来了。
      const show = Boolean(showPlayerStage() && !st.fullscreen && !st.pip &&
        (st.role === "player" || (st.role === "combined" && !elDeck.hidden)));
      const side = st.role === "player" && st.docked === "left" ? "left" : "right";
      const expanded = st.role === "player"
        ? st.panelVisible !== false
        : (elShell.classList.contains("cinema") ? (!!st.drawer || elShell.classList.contains("peek")) : !st.folded);
      const key = show && side + "|" + expanded + "|" + st.role;
      if (key === lastSideEarKey) return;
      lastSideEarKey = key;
      elSideEar.hidden = !show;
      if (show) {
        // 展开时箭头指向侧边栏一侧（向右/左推回），收起时反向拉出；与接缝对面拉耳相向防误认
        const arrow = side === "right" ? (expanded ? "right" : "back") : (expanded ? "back" : "right");
        const label = (expanded ? "收起" : "展开") + (st.role === "player" ? "侧边栏" : "侧栏");
        Object.assign(elSideEar.dataset, { side, icon: arrow, label });
        elSideEar.classList.toggle("lit", expanded);
        elSideEar.title = label;
        elSideEar.setAttribute("aria-label", label);
        elSideEar.setAttribute("aria-expanded", String(expanded));
        const tipHtml = '<span class="yqk-ear-tip" aria-hidden="true">' + label + '</span>';
        elSideEar.innerHTML = side === "left" ? (icon(arrow, 14) + tipHtml) : (tipHtml + icon(arrow, 14));
      }
      notifyLayout();
    }

    function renderAll() {
      foley.changed();
      if (wantPlayerStage()) compactByChoice = false;
      applyTheme();
      syncSideVisibility();
      renderToast();
      renderHeader();
      renderStageBanner();
      renderLanding();
      renderVideoSlot();
      renderDeck();
      renderNav();
      renderDrawer(false);
      renderSideBody();
      rest.paint();
      hall?.update();
      shield.sync();
      notifyLayout();
    }

    // -------------------------------------------------------- 交互动作路由
    function animateRowRemove(triggerEl, commitFn) {
      const row = triggerEl && triggerEl.closest ? triggerEl.closest(".yqk-row") : null;
      // 当前项和载入中的选择要立即提交，避免在收行动画期间提前播完或开始出声。
      const closing = row && !row.classList.contains("chosen") && !st.loadingLabel && !st.playback.loading && !st.room.loading
        ? motion.collapse(row) : null;
      if (!closing) {
        commitFn();
        return;
      }
      row.classList.add("is-removing");
      // 移出成功后列表会重建。失败，或迟迟没有新列表时，把这一行放回来。
      const restore = function () {
        closing.cancel();
        row.classList.remove("is-removing");
      };
      setTimeout(async function () {
        if (await commitFn() === false) restore();
        else setTimeout(restore, 1500);
      }, 180);
    }

    async function removePlaylistItemWithUndo(scope, itemId, session = st.room.session) {
      const targetScope = scope === "room" ? "room" : "personal";
      try {
        const res = targetScope === "room"
          ? await syncCall("room.remove", { id: itemId, room_session: session ?? null })
          : await client.request("queue.remove", { id: itemId });
        if (targetScope === "room" && session !== st.room.session) return;
        const trashId = (res && (res.trash_id || (res.trash && res.trash.id))) || itemId;
        fetchTrashQuietly(targetScope);
        showToast("info", targetScope === "room" ? "已移入房间回收站" : "已移入回收站", {
          act: "undo-trash",
          id: String(trashId),
          scope: targetScope,
          label: "撤销",
        });
        return true;
      } catch (err) {
        showToast("error", (err && err.message) || "移出失败");
        renderAll();
        return false;
      }
    }

    async function restoreTrashItem(scope, trashId, silentToast) {
      const targetScope = scope === "room" ? "room" : "personal";
      try {
        if (targetScope === "room") {
          await syncCall("room.trash_restore", { id: trashId });
        } else {
          await client.request("trash.restore", { id: trashId });
        }
        await fetchTrashQuietly(targetScope);
        if (!silentToast) showToast("ok", targetScope === "room" ? "已恢复到房间片单" : "已恢复到我的片单");
        return true;
      } catch (err) {
        showToast("error", (err && err.message) || "恢复失败");
        return false;
      }
    }

    async function loadMore(scope, trash, button) {
      // Byte limits can shorten any page. Count actual rows, and never splice
      // an older request onto a newer list after a reorder, deletion or leave.
      const room = scope === "room";
      const currentRows = () => trash ? st.trash[scope].items : room ? st.room.playlist : st.queue.items;
      const rows = currentRows();
      const valid = () => !destroyed && st.connected && (!room || st.room.active) && rows === currentRows();
      const previous = trash ? st.trash[scope] : room ?
        { total: st.room.playlistTotal, rev: st.room.playlistRev } : st.queue;
      if (button.disabled || !valid() || rows.length >= previous.total) return;
      const read = async offset => {
        const args = { offset, limit: QUEUE_PAGE_LIMIT };
        const result = room
          ? await syncCall(trash ? "room.trash_list" : "room.playlist", args)
          : await client.request(trash ? "trash.list" : "queue.list", args);
        return trash ? normalizeTrashPage(result) : normalizeQueuePage(result);
      };
      button.disabled = true;
      try {
        let page = await read(rows.length);
        if (!valid()) return;
        const changed = page.offset !== rows.length || previous.total !== page.total ||
          (previous.rev != null && page.rev !== previous.rev);
        if (changed) {
          // A second process may have rewritten the private store without an event.
          page = await read(0);
          if (!valid()) return;
        } else {
          if (!page.items.length) throw new Error("没有读到下一页，请稍后再试");
          page = { ...page, items: rows.concat(page.items), offset: 0 };
        }
        const inSide = elSideBody.contains(button);
        const scroller = () => trash ? elDrawer.querySelector(".yqk-trash-list") || elDrawer :
          inSide ? elSideBody.querySelector(".yqk-side-scroll") :
          elLanding.querySelector(".yqk-mini-list") || elLanding;
        const top = changed ? 0 : scroller()?.scrollTop || 0;
        if (trash) {
          st.trash[scope] = page;
          if (room) st.room.trashCount = page.total;
          if (st.drawer?.type === "trash" && st.trash.scope === scope) renderDrawer(true);
        } else {
          if (room) setRoomPage(page);
          else st.queue = page;
          if (!showPlayerStage()) renderLanding();
          renderSideBody();
        }
        const box = scroller();
        if (box && (trash ? st.trash.scope === scope : st.listScope === scope)) box.scrollTop = top;
        if (changed) showToast("info", "列表已更新，已返回第一页");
      } catch (err) {
        if (valid()) showToast("error", err.message || "加载更多失败");
      } finally {
        button.disabled = false;
      }
    }

    async function handleAction(act, target) {
      if (marketView && act.startsWith("drawer-") && marketView.guardLeave(() => handleAction(act, target))) return;
      const id = target && target.dataset ? target.dataset.id : "";
      const scopeAttr = target && target.dataset ? target.dataset.scope : "";
      const valAttr = target && target.dataset ? target.dataset.value : "";
      if (act === "shield") return shield.toggle();
      if (act === "rewind-ack") return acknowledgeRewind();
      if (act === "queue-roll" || act.startsWith("roll-") || act === "play-next" || act === "queue-tidy" || act.startsWith("tidy-"))
        return organizer.press(act, id, scopeAttr);
      if (act.startsWith("spot-")) {
        dropToast(act);
        return spot?.press(act.slice(5), id);
      }
      if (act.startsWith("ending-")) return ending?.press(act.slice(7));
      if (act.startsWith("reunion-")) return reunion?.press(act.slice(8));
      if (act.startsWith("diary-")) return diary?.press(act.slice(6), id);
      if (act.startsWith("social-")) {
        dropToast(act);
        return social?.press(act.slice(7), id);
      }
      if (act.startsWith("metro-")) {
        dropToast(act);
        return metro?.press(act.slice(6), id);
      }

      switch (act) {
        case "win-pin": {
          const result = await client.panelCommand("panel_pin");
          if (result && !destroyed) {
            panelPinned = !!result.pinned;
            if (target) {
              target.setAttribute("aria-pressed", String(panelPinned));
              target.title = panelPinned ? "取消面板置顶" : "面板置顶";
            }
          }
          return;
        }
        case "win-min":
        case "win-close":
          if (client.panelCommand) client.panelCommand(act === "win-min" ? "minimize" : "close");
          return;
        case "retry-open": {
          const retry = retryOpen;
          discardRetry();
          if (retry && st.connected && !st.loadingLabel) await retry();
          return;
        }
        case "dismiss-toast":
          clearTimeout(toastTimer);
          retryOpen = null;
          st.toast = null;
          renderToast();
          return;
        case "cycle-theme":
          cycleTheme();
          return;
        case "go-home":
          // 仅切换视图，绝不暂停或改写房间进度；从播片回列表时走截帧平滑缩进小窗并刷新历史
          st.playerExpanded = false;
          await transitionView("home");
          fetchHistoryQuietly(50);
          return;
        case "go-player":
          if (!hasStageMedia() && st.role !== "panel") return;
          if (st.role === "panel") st.playerExpanded = true;
          await transitionView("player");
          return;
        case "toggle-player-win":
          if (st.role !== "panel") return;
          if (wantPlayerStage()) {
            st.playerExpanded = false;
            await transitionView("home", true);
          } else {
            st.playerExpanded = true;
            compactByChoice = false;
            st.view = "player";
            renderAll();
          }
          return;
        case "open-player-win":
          if (st.role !== "panel") return;
          st.playerExpanded = true;
          compactByChoice = false;
          st.view = "player";
          renderAll();
          return;
        case "toggle-played": {
          const tScope = scopeAttr === "room" ? "room" : "personal";
          st.playedOpen[tScope] = !st.playedOpen[tScope];
          renderLanding();
          renderSideBody();
          return;
        }
        case "toggle-fold":
          if (st.role === "player") {
            // The native panel and an in-progress input in this window are independent.
            const on = !st.panelVisible;
            try {
              const res = await client.request("window.panel_visible", { on });
              st.panelVisible = typeof res?.panel_visible === "boolean" ? res.panel_visible : on;
              renderSideEar();
              renderHeader();
            } catch (err) {
              showToast("error", (err && err.message) || "切换侧边栏失败");
            }
            return;
          }
          if (st.drawer) return handleAction("drawer-close");
          if (tools.toggleSide()) return;
          st.userFolded = !st.userFolded;
          syncSideVisibility();
          renderStageBanner();
          renderDeck();
          renderHeader();
          notifyLayout();
          return;
        case "side-tab":
          st.sideTab = (target && target.dataset.tab) || "list";
          renderNav();
          renderSideBody();
          return;
        case "list-personal":
          st.listScope = "personal";
          renderLanding();
          renderSideBody();
          return;
        case "list-room":
          st.listScope = "room";
          renderLanding();
          renderSideBody();
          return;

        // 抽屉入口
        case "drawer-close":
          closeDrawer();
          return;
        case "drawer-open":
          openDrawer({ type: "open" });
          return;
        case "drawer-vault":
          if (ability("webdav") && global.YqkVault) openDrawer({ type: "vault" });
          return;
        case "drawer-url":
          openDrawer({ type: "url", queueOnly: false });
          return;
        case "drawer-url-queue":
          openDrawer({ type: "url", queueOnly: true });
          return;
        case "drawer-room":
          if (st.drawer?.type === "join" || st.drawer?.type === "create") closeDrawer();
          else openDrawer({ type: "join" });
          return;
        case "drawer-invite":
          openDrawer({ type: "invite" });
          return;
        case "drawer-parts":
          global.YqkMarket?.open("parts");
          await openScreen("market");
          return;
        case "drawer-plugins":
          if (st.drawer && st.drawer.type === "plugins") { closeDrawer(); return; }
          openDrawer({ type: "plugins" });
          return;
        case "drawer-keys":
          openDrawer({ type: "keys" });
          return;
        case "drawer-settings":
          if (st.drawer && st.drawer.type === "settings") { closeDrawer(); return; }
          openDrawer({ type: "settings" });
          return;
        case "drawer-bingo":
          if (global.YqkBingo && st.room.party && st.room.currentItemId != null) openDrawer({ type: "bingo" });
          break;
        case "drawer-ballot":
          if (global.YqkBallot && st.room.ballot) openDrawer({ type: "ballot" });
          return;
        case "drawer-library":
          if (global.YqkLibrary) openDrawer({ type: "library", trash: scopeAttr === "trash" });
          return;
        case "drawer-trash": {
          const nextScope = scopeAttr === "room" && st.room.active ? "room" : "personal";
          if (st.drawer && st.drawer.type === "trash" && st.trash.scope === nextScope) {
            closeDrawer();
            return;
          }
          st.trash.scope = nextScope;
          st.trash.confirmClear = false;
          openDrawer({ type: "trash" });
          fetchTrashQuietly("personal");
          if (st.room.active) fetchTrashQuietly("room");
          return;
        }
        case "trash-scope-personal":
          st.trash.scope = "personal";
          st.trash.confirmClear = false;
          renderDrawer(true);
          fetchTrashQuietly("personal");
          return;
        case "trash-scope-room":
          if (!st.room.active) return;
          st.trash.scope = "room";
          st.trash.confirmClear = false;
          renderDrawer(true);
          fetchTrashQuietly("room");
          return;
        case "trash-restore":
          await restoreTrashItem(scopeAttr || st.trash.scope, id, false);
          return;
        case "undo-mark":
          st.toast = null;
          renderToast();
          tools.marks?.undo();
          return;
        case "undo-trash":
          st.toast = null;
          renderToast();
          await restoreTrashItem(scopeAttr || "personal", id, false);
          return;
        case "trash-purge": {
          const tScope = scopeAttr === "room" ? "room" : "personal";
          if (tScope === "room" && !canManageRoomTrash()) return;
          try {
            if (tScope === "room") await syncCall("room.trash_purge", { id: id });
            else await client.request("trash.purge", { id: id });
            await fetchTrashQuietly(tScope);
          } catch (err) {
            showToast("error", (err && err.message) || "永久删除失败");
          }
          return;
        }
        case "trash-clear-ask":
          st.trash.confirmClear = true;
          renderDrawer(true);
          return;
        case "trash-clear-cancel":
          st.trash.confirmClear = false;
          renderDrawer(true);
          return;
        case "trash-clear-confirm": {
          const tScope = scopeAttr === "room" ? "room" : "personal";
          if (tScope === "room" && !canManageRoomTrash()) return;
          st.trash.confirmClear = false;
          try {
            if (tScope === "room") await syncCall("room.trash_clear", {});
            else await client.request("trash.clear", {});
            st.trash[tScope] = { items: [], total: 0 };
            if (tScope === "room") st.room.trashCount = 0;
            renderDrawer(true);
            if (!showPlayerStage()) renderLanding();
            renderSideBody();
            showToast("ok", tScope === "room" ? "房间回收站已清空" : "回收站已清空");
          } catch (err) {
            showToast("error", (err && err.message) || "清空回收站失败");
          }
          return;
        }
        case "pref-step":
          if (SEEK_STEPS.some(n => String(n) === valAttr) && st.prefs.seek_step !== Number(valAttr)) {
            await savePreferences({ seek_step: Number(valAttr) });
          }
          return;
        case "pref-rewind-reset":
          if (st.prefs.rewind_seen && await savePreferences({ rewind_seen: false })) {
            showToast("ok", "下次在房间同步播放时会再提示一次");
          }
          return;
        case "pref-end":
          await savePreferences({ end: valAttr });
          return;
        case "pref-follow":
          await savePreferences({ follow: valAttr });
          return;
        case "pref-updates":
        case "open-update":
          if (!st.updates || target.disabled) return;
          if (act === "open-update" && updater?.can()) return openDrawer({ type: "update" });
          target.disabled = true;
          try {
            if (act === "open-update") await client.request("window.open_update", { version: valAttr });
            else await client.request("window.update_auto", { enabled: valAttr === "on" });
          } catch (err) {
            showToast("error", err.message || "更新操作失败，请稍后再试。");
          } finally {
            target.disabled = false;
          }
          return;
        case "pref-theme":
          setTheme(valAttr);
          return;
        case "lang-forget":
          await langs.act("forget");
          return;
        case "replay-save":
          await tools.replay?.save();
          return;
        case "engine-pick":
          await engine.pick(valAttr);
          return;
        case "hwdec":
          await engine.decode(valAttr);
          return;
        case "pref-dock": {
          if (["right", "left", "none"].indexOf(valAttr) < 0) return;
          st.docked = valAttr;
          applyTheme();
          if (st.drawer && st.drawer.type === "settings") renderDrawer(true);
          try {
            await client.request("window.panel_dock", { side: valAttr });
          } catch (err) {
            // 旧宿主或预览未实现时静默忽略
          }
          return;
        }
        case "reset-layout":
          try {
            await client.request("window.layout_reset", {});
            showToast("ok", "已恢复默认窗口尺寸");
          } catch (err) {
            if (err?.code === "STORAGE_ERROR") showToast("warn", err.message);
            else showToast("info", "当前环境未启用自定义窗口记忆");
          }
          return;
        case "pref-boom":
          global.YqkExplodeFx.choice = valAttr;
          renderDrawer(true);
          return;
        case "boom-edit": {
          const r = elShell.getBoundingClientRect();
          explodeAt(r.left + r.width / 2, r.top + r.height / 2, true);
          return;
        }
        case "edit-external":
          openDrawer({ type: "invite", edit: true });
          return;
        case "drawer-leave":
          openDrawer({ type: "leave" });
          return;

        // 文件与片单
        case "pick-file-play":
          await pickLocalFile(true);
          return;
        case "pick-file-queue":
          await pickLocalFile(false);
          return;
        case "pick-folder":
          await pickFolder();
          return;
        case "pick-playlist":
          await pickPlaylist();
          return;
        case "next-episode":
          await tools.episode?.go();
          return;
        case "url-room": {
          const d = st.drawer;
          const input = elDrawer.querySelector("#yqk-url-input");
          if (d?.type !== "url" || !input || target.disabled) return;
          const part = input.form.querySelector("#yqk-url-part");
          if (!part.reportValidity()) return;
          let url = input.form.link();
          if (url.then) { target.disabled = true; url = await url; target.disabled = false; }
          if (st.drawer !== d) return;
          if (!url && input.value.trim()) return;              // 没认出来，框下面已经写了原因
          if (!/^https?:\/\/\S+$/i.test(url) || !URL.canParse(url)) {
            input.focus();
            showToast("warn", "请粘贴完整的 HTTP 或 HTTPS 视频网址");
            return;
          }
          if (!d.session || d.session !== st.room.session || !st.room.active || st.room.connecting) {
            showToast("warn", "请确认当前房间后重新打开链接窗口");
            return;
          }
          const form = input.form;
          const note = form.querySelector("#yqk-url-note");
          const hint = note.textContent;
          note.textContent = "正在加入房间片单…";
          form.ariaBusy = "true";
          input.readOnly = part.readOnly = true;
          for (const button of form.querySelectorAll("button")) button.disabled = true;
          try {
            await syncCall("room.add", { input: url, play: false, room_session: d.session });
            if (destroyed || st.drawer !== d || d.session !== st.room.session) return;
            finishUrlAdd("room");
          } catch (err) {
            if (!destroyed && st.drawer === d) showToast("error", err.message || "加入房间片单失败");
          } finally {
            note.textContent = hint;
            form.ariaBusy = "false";
            input.readOnly = part.readOnly = false;
            for (const button of form.querySelectorAll("button")) button.disabled = false;
            if (!destroyed && st.drawer === d) renderDrawer(false);
          }
          return;
        }
        case "url-series": {
          const input = root.querySelector("#yqk-url-input"), d = st.drawer;
          let value = input?.value.trim() ? input.form.link() : "";
          if (value.then) value = await value;
          if (st.drawer !== d || !value && input?.value.trim()) return;
          if (value && !/^https?:\/\//i.test(value)) return showToast("warn", "请粘贴完整的网址，以 http 或 https 开头");
          openDrawer({ type: "series", url: value });
          return;
        }
        case "url-queue": {
          const input = root.querySelector("#yqk-url-input");
          if (!input.form.querySelector("#yqk-url-part").reportValidity()) return;
          let url = input.value.trim() ? input.form.link() : "";
          if (url.then) url = await url;
          if (!url && input.value.trim() || !input.isConnected) return;
          await requestQueueAdd(url);
          return;
        }
        case "pick-personal":
          await requestQueueSelect(id);
          return;
        case "rm-personal-item":
          animateRowRemove(target, function () {
            return removePlaylistItemWithUndo("personal", id);
          });
          return;
        case "queue-clear":
          try {
            await client.request("queue.clear", {});
            if (st.drawer?.type === "tidy") closeDrawer();
          } catch (err) {
            showToast("error", (err && err.message) || "清空片单失败");
          }
          return;
        case "room-more":
        case "queue-more":
        case "trash-more":
          await loadMore(scopeAttr, act === "trash-more", target);
          return;

        // 观看历史与续播
        case "toggle-history":
          st.historyExpanded = !st.historyExpanded;
          renderLanding();
          if (st.historyExpanded) fetchHistoryQuietly(50);
          return;
        case "history-resume":
          await requestHistoryResume(id);
          return;
        case "history-remove":
          animateRowRemove(target, async function () {
            try {
              const res = await client.request("history.remove", { id: id });
              if (res && Array.isArray(res.items)) {
                applyHistory(Object.assign({ enabled: st.historyEnabled }, res));
              } else {
                st.history = st.history.filter(function (h) { return h.id !== id; });
              }
              renderLanding();
            } catch (err) {
              showToast("error", (err && err.message) || "移除记录失败");
              renderLanding();
              return false;
            }
          });
          return;
        case "history-clear":
          try {
            const res = await client.request("history.clear", {});
            if (res && Array.isArray(res.items)) {
              applyHistory(Object.assign({ enabled: st.historyEnabled }, res));
            } else {
              st.history = [];
            }
            st.historyExpanded = false;
            renderLanding();
          } catch (err) {
            showToast("error", (err && err.message) || "清除记录失败");
          }
          return;

        // 陌生域名确认
        case "trust-cancel":
          closeDrawer();
          return;
        case "trust-confirm": {
          const d = st.drawer;
          if (!d || d.type !== "trust") return;
          closeDrawer();
          if (d.kind === "select") {
            await requestQueueSelect(d.id, { trust_once: true, trust_host: d.host });
          } else if (d.kind === "history") {
            await requestHistoryResume(d.id, { trust_once: true, trust_host: d.host });
          } else {
            await requestOpen(d.input, { title: d.title, start_pos: d.start_pos, trust_once: true, trust_host: d.host });
          }
          return;
        }

        // 播控
        case "ctrl-toggle":
          if (!st.playback.loaded || st.locked) return;
          try { await client.request("control.toggle_pause", {}); }
          catch (err) { showToast("error", (err && err.message) || "暂停/播放失败"); }
          return;
        case "ctrl-live": return goLive();
        case "audio-outs": return tools.show("audio");
        case "audio-known": deafTo = st.playback.entry; return renderStageBanner();
        case "sleep-cancel":
          if (!st.sleep?.active) return;
          try {
            st.sleep = await client.request("sleep.cancel", { rev: st.sleep.rev });
            showToast("info", "已取消睡前定时");
          } catch (err) {
            showToast("error", err?.code === "STALE_TIMER" ? "定时刚被另一扇窗改过，请看清楚再取消" : err?.message || "没能取消定时");
          }
          tools.sleepChanged();
          return;
        // 正在看片就弹在画面上，否则用抽屉。再按一次收起
        case "open-keys":
          if (st.drawer?.type === "keys") closeDrawer();
          else if (showPlayerStage() && !st.drawer) tools.show("keys");
          else openDrawer({ type: "keys" });
          return;
        case "ctrl-back10":
        case "ctrl-fwd10":
          if (!st.playback.loaded || st.playback.live || st.locked) return;
          try {
            const payload = { pos: (act === "ctrl-back10" ? -1 : 1) * st.prefs.seek_step, mode: "relative" };
            if (st.room.active && (isPrivateInRoom() || !canControlRoom())) payload.scope = "personal";
            await client.request("control.seek", payload);
          } catch (err) { showToast("error", (err && err.message) || "跳转失败"); }
          return;
        case "ctrl-rate":
          if (!st.playback.loaded || st.playback.live || st.locked) return;
          if (tools.show) { tools.show("rate"); return; }
          try {
            const idx = SPEEDS.findIndex(function (s) { return Math.abs(s - st.playback.rate) < 0.05; });
            const nextRate = SPEEDS[(idx + 1) % SPEEDS.length];
            await client.request("control.rate", { rate: nextRate });
          } catch (err) { showToast("error", (err && err.message) || "调节倍速失败"); }
          return;
        case "ctrl-sub":
          if (tools.show) { tools.show("danmaku"); return; }
          try {
            await client.request("control.sub_visibility", { visible: !st.playback.sub_visible });
          } catch (err) { showToast("error", (err && err.message) || "切换弹幕失败"); }
          return;
        case "ctrl-fullscreen":
          try {
            const nextFs = !st.fullscreen;
            const res = await client.request("window.fullscreen", { enabled: nextFs });
            st.fullscreen = res && typeof res.enabled === "boolean" ? res.enabled : nextFs;
            renderDeck();
          } catch (err) { showToast("error", (err && err.message) || "切换全屏失败"); }
          return;

        // 房间操作
        case "mode-solo":
          if (!st.room.active || !st.room.following) return;
          try {
            const res = await syncCall("room.private", {});
            applySyncState(res || {});
            renderAll();
          } catch (err) {
            showToast("error", (err && err.message) || "未能切换到自己看");
          }
          return;
        case "room-back":
          if (!st.room.active) return;
          try {
            const res = await syncCall("room.back", {});
            compactByChoice = false;
            applySyncState(Object.assign({ following: true }, res || {}));
            if (st.playback.loaded) st.view = "player";
            renderAll();
            const seekWrap = elDeck.querySelector(".yqk-seek-wrap");
            if (seekWrap) {
              seekWrap.classList.add("is-snapping");
              clearTimeout(snapTimer);
              snapTimer = setTimeout(function () { seekWrap.classList.remove("is-snapping"); }, 320);
            }
          } catch (err) {
            showToast("error", (err && err.message) || "回到房间失败");
          }
          return;
        case "room-trust":
          if (!st.room.active || !st.room.untrusted) return;
          try {
            const res = await syncCall("room.trust", {
              id: Number(target.dataset.id),
              host: st.room.untrusted.host,
              confirmation: target.dataset.confirm || "",
            });
            applySyncState(res || {});
            renderAll();
          } catch (err) {
            showToast("error", (err && err.message) || "允许播放失败");
          }
          return;
        case "room-catchup":
        case "cancel-catchup":
          if (!st.room.active) return;
          try {
            const start = act === "room-catchup";
            const res = await syncCall(start ? "room.catchup" : "room.cancel_catchup",
              start ? { id: st.room.currentItemId } : {});
            applySyncState(res || {});
            renderAll();
          } catch (err) {
            showToast("error", (err && err.message) || "追赶操作失败");
          }
          return;
        case "room-wait-sync":
          if (!st.room.active) return;
          try {
            const res = await syncCall("room.wait_sync", { id: st.room.currentItemId });
            applySyncState(res || {});
            renderAll();
          } catch (err) {
            showToast("error", (err && err.message) || "等待房间同步失败");
          }
          return;
        case "room-pause-wait":
          if (!st.room.active || !canControlRoom()) return;
          try {
            await syncCall("room.pause_wait", {});
            showToast("info", "已暂停房间，等待朋友缓冲");
          } catch (err) {
            showToast("error", (err && err.message) || "暂停等待失败");
          }
          return;
        case "room-control-mode": {
          if (!st.room.active || !(st.room.isHost || st.room.hosting)) return;
          const nextMode = st.room.controlMode === "host" ? "free" : "host";
          try {
            const res = await syncCall("room.control_mode", { mode: nextMode });
            applySyncState(Object.assign({ control_mode: nextMode }, res || {}));
            renderAll();
            showToast("ok", nextMode === "host" ? "已切换为仅房主可控" : "已恢复全员可控");
          } catch (err) {
            showToast("error", (err && err.message) || "切换控权模式失败");
          }
          return;
        }
        case "room-rescan":
          try {
            await syncCall("room.rescan", {});
            showToast("info", "正在重新扫描本地媒体文件夹…");
          } catch (err) { showToast("error", (err && err.message) || "重新扫描失败"); }
          return;
        case "room-episode":
          return takeOffer();
        case "room-go-on":                                    // 朋友好了，接着一起放
          if (!st.room.active || !canControlRoom()) return;
          return client.request("control.play", { scope: "room" }).catch(err => showToast("warn", err?.message || "没能接着放"));
        case "room-substitute":
          await pickSubstitute();
          return;
        case "copy-invite":
          await copyInviteText(st.room.invite);
          return;
        case "confirm-leave":
          try {
            await syncCall("room.leave", {});
            applySyncState({ active: false, connecting: false });
            closeDrawer();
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
            st.room.members.forEach(function (m) { if (m.me) m.ready = nextReady; });
            renderSideBody();
          } catch (err) {
            showToast("error", (err && err.message) || "切换准备状态失败");
          }
          return;
        case "chat-latest": {
          const box = elSideBody.querySelector("#yqk-messages");
          if (box) box.scrollTop = box.scrollHeight;
          showUnread(0);
          return;
        }
        case "spoiler-compose": return capsules.toggle();
        case "spoiler-open": return capsules.open(id);
        case "dub-compose": return liveRoom.compose();
        case "dub-toggle": return liveRoom.toggle();
        case "autowait-toggle": return liveRoom.control(false);
        case "autowait-resume": return liveRoom.control(true);
        case "room-osd-chat":
          try {
            const nextOsd = !st.room.osdChat;
            await syncCall("room.osd_chat", { enabled: nextOsd });
            st.room.osdChat = nextOsd;
            renderSideBody();
          } catch (err) {
            showToast("error", (err && err.message) || "切换画面弹幕失败");
          }
          return;

        // 分享到房间
        case "drawer-share-current":
          openDrawer({
            type: "share",
            entry: st.playback.entry ?? null,
            session: st.room.session,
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
            session: st.room.session,
            title: item.kind === "file" ? alias(item.name) || "本机影片" : itemLabel(item),
            kind: item.kind,
            source: sourceLabel(item),
          });
          return;
        }
        case "share-cancel":
          closeDrawer();
          return;
        case "share-queue":
        case "share-now": {
          const d = st.drawer;
          if (!d || d.type !== "share") return;
          const playNow = act === "share-now";
          try {
            const picked = "entry" in d ? { entry: d.entry } : { item_id: d.item_id };
            const res = await syncCall("room.share", { ...picked, room_session: d.session ?? null, play_now: playNow });
            applySyncState(Object.assign(playNow ? { following: true } : {}, res || {}));
            closeDrawer();
            st.listScope = "room";
            if (playNow) st.view = "player";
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
            st.view = "player";
            st.sideTab = "room";
            renderAll();
          } catch (err) {
            showToast("error", (err && err.message) || "切换房间影片失败");
          }
          return;
        case "rm-room-item": {
          const session = st.room.session;
          animateRowRemove(target, function () {
            return session === st.room.session ? removePlaylistItemWithUndo("room", id, session) : false;
          });
          return;
        }

        // 插件开关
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
        if (st.drawer && st.drawer.type === "plugins") renderDrawer(true);
        renderAll();
      } catch (err) {
        showToast("error", (err && err.message) || "切换插件失败");
      }
    }

    // -------------------------------------------------------- 事件代理、片单拖拽与键盘保护
    elVideoSlot.addEventListener("click", function () {
      if (showMiniVideo()) handleAction("go-player");
    });

    // 应用内与跨窗口片单/回收站条目拖拽（遵循 TEST14_HOST_API.md 的 application/x-yiqikan-item 协议）
    function hasCrossWindowItem(e) {
      const types = e && e.dataTransfer && e.dataTransfer.types;
      if (!types) return false;
      for (let i = 0; i < types.length; i += 1) {
        if (types[i] === "application/x-yiqikan-item") return true;
      }
      return false;
    }

    function readCrossWindowItem(e) {
      if (!e || !e.dataTransfer) return null;
      try {
        const raw = e.dataTransfer.getData("application/x-yiqikan-item");
        if (!raw || raw.length > 512) return null;
        const parsed = JSON.parse(raw);
        if (!parsed || !["room", "queue", "history"].includes(parsed.scope)) return null;
        const id = parsed.scope === "room" && Number.isSafeInteger(parsed.id) && parsed.id > 0
          ? String(parsed.id) : parsed.id;
        if (typeof id !== "string" || !/^[A-Za-z0-9_.-]{1,128}$/.test(id)) return null;
        return { kind: "playlist", id: id, scope: parsed.scope === "queue" ? "personal" : parsed.scope,
          crossWindow: true, session: st.room.session };
      } catch (err) {
        return null;
      }
    }

    function onRowDragStart(e) {
      if (st.locked) return;
      const trashRow = e.target.closest && e.target.closest(".yqk-trash-row[data-trash-id]");
      if (trashRow && root.contains(trashRow)) {
        const scope = trashRow.dataset.trashScope === "room" ? "room" : "personal";
        internalDrag = { kind: "trash", id: trashRow.dataset.trashId, scope: scope };
        if (e.dataTransfer) {
          e.dataTransfer.effectAllowed = "move";
          e.dataTransfer.setData("application/x-yiqikan-trash", JSON.stringify({ scope: scope === "room" ? "room" : "queue", id: trashRow.dataset.trashId }));
        }
        return;
      }
      if (st.drawer) return;
      const row = e.target.closest && e.target.closest(".yqk-row[data-row-id]");
      if (!row || !root.contains(row)) return;
      const rawScope = row.dataset.dragScope;
      const scope = rawScope === "room" ? "room" : rawScope === "history" ? "history" : "personal";
      const wireScope = scope === "room" ? "room" : scope === "history" ? "history" : "queue";
      internalDrag = { kind: "playlist", id: row.dataset.rowId, scope: scope, session: st.room.session };
      row.classList.add("is-dragging");
      if (e.dataTransfer) {
        e.dataTransfer.effectAllowed = "copyMove";
        e.dataTransfer.setData("application/x-yiqikan-item", JSON.stringify({ scope: wireScope, id: row.dataset.rowId }));
      }
      setDropState({ active: true, side: "", scope: scope === "room" ? "room" : "personal" });
    }

    function onRowDragEnd() {
      root.querySelectorAll(".is-dragging").forEach(function (el) { el.classList.remove("is-dragging"); });
      clearDropIndicators();
      elTrashDrop.classList.remove("is-over");
      if (!internalDrag) return;
      internalDrag = null;
      setDropState({ active: false });
    }

    function trashTargetAt(x, y) {
      const target = document.elementFromPoint(x, y)?.closest("#yqk-trash-drop,.yqk-trash-btn");
      return target && root.contains(target) ? target : null;
    }

    function acceptsTrash(target, item) {
      return item && !item.crossWindow && item.kind === "playlist" &&
        (item.scope === "personal" || item.scope === "room") &&
        (target === elTrashDrop || target.dataset.scope === item.scope);
    }

    function itemDropMode(x, y) {
      const cell = dropCellAt(x, y);
      if (cell) return cell;
      if (!elVideoSlot.hidden) {
        const r = elVideoSlot.getBoundingClientRect();
        if (x >= r.left && x < r.right && y >= r.top && y < r.bottom) return "play";
      }
      return "";
    }

    function onRootDragOver(e) {
      const crossItem = !internalDrag && hasCrossWindowItem(e);
      if (!internalDrag && !crossItem) return;
      e.preventDefault();
      if (st.locked || (st.drawer && internalDrag?.kind !== "trash")) {
        if (e.dataTransfer) e.dataTransfer.dropEffect = "none";
        return;
      }
      const x = e.clientX;
      const y = e.clientY;
      // 仅接受本窗口原片单的条目，跨窗口载荷和历史条目不能触发删除。
      const trash = trashTargetAt(x, y);
      const cell = dropCellAt(x, y);
      if (trash || cell) {
        clearDropIndicators();
        if (trash) {
          if (acceptsTrash(trash, internalDrag)) trash.classList.add("is-over");
          else if (e.dataTransfer) e.dataTransfer.dropEffect = "none";
        }
        if (cell !== dropState.side) {
          dropState.side = cell;
          renderDropZone();
        }
        return;
      }

      // 3. 片单插入线与跨标签悬停切换
      const listHit = findListInsertion(x, y);
      if (listHit) {
        paintListInsertion(listHit);
        if (dropState.side !== "") {
          dropState.side = "";
          renderDropZone();
        }
        return;
      }
      clearDropIndicators();

      // 4. 兜底播放区
      if (crossItem || (internalDrag && internalDrag.kind === "playlist")) {
        const side = itemDropMode(x, y);
        if (side !== dropState.side) {
          dropState.side = side;
          renderDropZone();
        }
      }
    }

    async function onRootDrop(e) {
      const dragged = internalDrag || readCrossWindowItem(e);
      if (!dragged && !hasCrossWindowItem(e)) return;
      e.preventDefault();
      e.stopPropagation();
      if (!dragged || st.locked || (st.drawer && dragged.kind !== "trash")) {
        onRowDragEnd();
        setDropState({ active: false });
        return;
      }
      const x = e.clientX;
      const y = e.clientY;
      const overTrash = trashTargetAt(x, y);
      const overZone = dropCellAt(x, y);
      const listHit = (!overTrash && !overZone) ? findListInsertion(x, y) : null;
      const mode = (!overTrash && !listHit) ? itemDropMode(x, y) : "";

      internalDrag = null;
      root.querySelectorAll(".is-dragging").forEach(function (el) { el.classList.remove("is-dragging"); });
      clearDropIndicators();
      elTrashDrop.classList.remove("is-over");
      setDropState({ active: false });

      // 1. 拖入底部回收站
      if (overTrash) {
        if (acceptsTrash(overTrash, dragged)) await removePlaylistItemWithUndo(dragged.scope, dragged.id);
        return;
      }

      // 2. 从回收站拖回片单直接恢复
      if (dragged.kind === "trash") {
        if (listHit && listHit.scope === dragged.scope) {
          await restoreTrashItem(dragged.scope, dragged.id, false);
        }
        return;
      }

      // 2.5 历史记录拖入播放区直接续播
      if (dragged.scope === "history") {
        if (mode === "play") {
          await requestHistoryResume(dragged.id);
        }
        return;
      }

      // 3. 落到片单缝隙或片单标签
      if (listHit) {
        if (dragged.scope === listHit.scope) {
          // 同列表精确排序
          const list = dragged.scope === "room" ? st.room.playlist : st.queue.items;
          const fromIdx = list.findIndex(function (it) { return String(it.id) === String(dragged.id); });
          if (fromIdx < 0 || !listHit.rowEl) return;
          // 视觉上相邻的两行在原片单中可能隔着已播放条目。原位松手不能改变连播顺序。
          const anchor = listHit.rowEl;
          const neighbor = listHit.position === "before" ? anchor.previousElementSibling : anchor.nextElementSibling;
          if ([anchor, neighbor].some(row => row && row.dataset.rowId === String(dragged.id))) return;
          const rawIdx = Number.isInteger(listHit.index) ? listHit.index : list.length;
          const to = fromIdx < rawIdx ? Math.max(0, rawIdx - 1) : Math.min(list.length - 1, rawIdx);
          if (to === fromIdx) return;
          try {
            if (dragged.scope === "room") {
              await syncCall("room.move", { id: dragged.id, to: to });
            } else {
              await client.request("queue.move", { id: dragged.id, to: to });
            }
          } catch (err) {
            showToast("error", (err && err.message) || "调整顺序失败");
          }
          return;
        }
        // 个人 → 房间：直接分享到目标位置
        if (dragged.scope === "personal" && listHit.scope === "room" && canDropToRoom()) {
          try {
            const args = { id: dragged.id, item_id: dragged.id, play_now: false, room_session: dragged.session ?? null };
            if (Number.isInteger(listHit.index)) args.to = listHit.index;
            await syncCall("room.share", args);
            st.listScope = "room";
            renderAll();
            showToast("ok", "已分享到房间片单");
          } catch (err) {
            showToast("error", (err && err.message) || "分享到房间片单失败");
          }
          return;
        }
        // 房间 → 个人：直接收藏到我的片单
        if (dragged.scope === "room" && listHit.scope === "personal") {
          try {
            const args = { id: dragged.id };
            if (Number.isInteger(listHit.index)) args.to = listHit.index;
            await syncCall("room.collect", args);
            showToast("ok", "已收藏到我的片单");
          } catch (err) {
            showToast("error", (err && err.message) || "收藏到我的片单失败");
          }
          return;
        }
        return;
      }

      // 4. 落到播放区 / 分裂落点区
      if (dragged.scope === "room") {
        if (mode === "play") {
          await handleAction("pick-room", { dataset: { id: dragged.id } });
        } else if (mode === "queue") {
          try {
            await syncCall("room.collect", { id: dragged.id });
            showToast("ok", "已收藏到我的片单");
          } catch (err) {
            showToast("error", (err && err.message) || "收藏到我的片单失败");
          }
        }
        return;
      }
      if (mode === "room" && canDropToRoom()) {
        try {
          await syncCall("room.share", { id: dragged.id, item_id: dragged.id, play_now: false, room_session: dragged.session ?? null });
          st.listScope = "room";
          renderAll();
          showToast("ok", "已分享到房间片单");
        } catch (err) {
          showToast("error", (err && err.message) || "分享到房间片单失败");
        }
        return;
      }
      if (mode === "play") {
        await requestQueueSelect(dragged.id);
      }
    }

    root.addEventListener("dragstart", onRowDragStart);
    root.addEventListener("dragend", onRowDragEnd);
    root.addEventListener("dragover", onRootDragOver);
    root.addEventListener("drop", onRootDrop);

    function onRootClick(e) {
      const target = e.target.closest("[data-act]");
      if (!target || !root.contains(target)) return;
      handleAction(target.dataset.act, target);
    }

    function movePanel(e) {
      if (e.button === 0 && !showPlayerStage() && !e.target.closest("button") && client.panelCommand) {
        e.preventDefault();
        client.panelCommand("panel_move");
      }
    }
    elHeader.addEventListener("mousedown", movePanel);

    function onKeyDown(e) {
      if (destroyed || e.defaultPrevented || e.isComposing) return;
      if (CSS.supports("selector(:open)") && document.querySelector("select:open")) return;      // 下拉框正展开着，按键都归它
      if (marketView && marketView.key(e)) return;
      if (global.YqkLibrary && !st.locked && e.ctrlKey && !e.altKey && !e.shiftKey &&
          e.key.toLowerCase() === "f" && (!st.drawer || libraryView || st.drawer.type === "trash")) {
        if (!libraryView && document.activeElement?.matches("input, textarea, select, [contenteditable='true']")) return;
        e.preventDefault();
        if (libraryView) libraryView.focus();
        else openDrawer({ type: "library", trash: st.drawer?.type === "trash" && st.trash.scope === "personal" });
        return;
      }
      if (e.key === "Escape" && st.drawer) {
        closeDrawer();
        return;
      }
      if (spot?.visible) {
        if (e.key === "Escape") spot.close();
        // 让 Enter / 空格留给候选按钮，方向键不会隔着整幅选片画布拖动进度。
        return;
      }
      if (e.key === "Escape" && metro?.visible) return metro.close();
      if (e.key === "Escape" && social?.visible) return social.close();
      if (e.key === "Escape" && diary?.visible) return diary.back();
      if (diary?.visible) return;                            // 票夹开着，按键不去动片子
      if (e.key === "Escape" && ending?.visible) return ending.press("close");
      const active = document.activeElement;
      if (active && active.matches("input, textarea, select, [contenteditable='true']")) {
        return;
      }
      if ((e.key === "?" || e.key === "？") && !e.ctrlKey && !e.altKey && !e.metaKey && !st.locked && global.YqkKeys) {
        e.preventDefault();
        if (!e.repeat) handleAction("open-keys");
        return;
      }
      if (e.ctrlKey || e.altKey || e.metaKey || st.drawer) return;
      if (!showPlayerStage()) {
        // 伴侣模式只有小面板，下一集按钮和 N 仍共用当前影片的续播凭据。
        if (st.companion && st.role === "panel" && e.key.toLowerCase() === "n" && !spot?.visible && !metro?.visible) tools.key(e);
        return;
      }

      if (hall && hall.key(e)) return;
      if (pulse?.key(e)) return;
      if (!e.shiftKey && e.key.toLowerCase() === "x" && !metro?.visible && !social?.visible) {
        e.preventDefault();
        if (!e.repeat) shield.toggle();
        return;
      }
      if (tools.key(e)) return;
      if (st.locked) return;
      if (e.key === " ") {
        if (active && active.tagName === "BUTTON") return;
        e.preventDefault();
        if (!e.repeat) handleAction("ctrl-toggle");
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        handleAction("ctrl-back10");
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        handleAction("ctrl-fwd10");
      } else if (e.key === "f" || e.key === "F") {
        e.preventDefault();
        if (!e.repeat) handleAction("ctrl-fullscreen");
      }
    }

    // 面板上的定时小标，每秒最多改一次字。
    elShell.addEventListener("yqk-sleep", () => {
      const chip = elLanding.querySelector(".yqk-sleep-chip"), text = tools.sleepLabel();
      if (!chip) return;
      if (chip.hidden === !!text) chip.hidden = !text;
      if (chip.lastElementChild.textContent !== text) chip.lastElementChild.textContent = text;
    });
    root.addEventListener("click", onRootClick);
    document.addEventListener("keydown", onKeyDown);
    // 按下中键默认会进入自动滚动，拦掉。松开才算一次，拆开后整层都在 body 上，所以听 document。
    const ours = e => e.button === 1 && (boom.active || root.contains(e.target));
    const middleDown = e => { if (ours(e)) e.preventDefault(); };
    const middleUp = e => {
      if (!ours(e)) return;
      e.preventDefault();
      explodeAt(e.clientX, e.clientY);
    };
    document.addEventListener("mousedown", middleDown);
    document.addEventListener("auxclick", middleUp);

    // -------------------------------------------------------- 启动：先订阅，再 hello
    unsubEvents = client.onEvent(handleEvent);
    renderAll();
    loadInitialState();

    return {
      unmount: function () {
        destroyed = true;
        boom.destroy();
        seating.disconnect();
        hall?.destroy();
        document.removeEventListener("mousedown", middleDown);
        document.removeEventListener("auxclick", middleUp);
        cancelTransition();
        clearDragBackdrop();
        tools.destroy();
        bar.destroy();
        window.removeEventListener("storage", syncTheme);
        if (marketView) marketView.destroy();
        if (libraryView) libraryView.destroy();
        vaultView?.destroy();
        if (seriesView) seriesView.destroy();
        opening.destroy();
        rest.destroy();
        bingoView?.destroy();
        if (ballotView) ballotView.destroy();
        metro?.destroy();
        social?.destroy();
        capsules.destroy();
        liveRoom.destroy();
        shield.destroy();
        pulse?.destroy();
        foley.destroy();
        presence?.destroy();
        diary?.destroy();
        ending?.destroy();
        spot?.destroy();
        covers?.destroy();
        elShell.removeEventListener("yqk-layout", placeMetro);
        if (updateView) updateView.destroy();
        clearTimeout(endTimer);
        retryOpen = null;
        clearTimeout(toastTimer);
        clearTimeout(readyTimeout);
        clearTimeout(snapTimer);
        clearTimeout(tabHoverTimer);
        elShell.removeEventListener("yqk-layout", placeNotices);
        root.removeEventListener("click", onRootClick);
        elHeader.removeEventListener("mousedown", movePanel);
        root.removeEventListener("dragstart", onRowDragStart);
        root.removeEventListener("dragend", onRowDragEnd);
        root.removeEventListener("dragover", onRootDragOver);
        root.removeEventListener("drop", onRootDrop);
        document.removeEventListener("keydown", onKeyDown);
        seekEvents.abort();
        if (typeof unsubEvents === "function") unsubEvents();
        root.innerHTML = "";
      },
      refresh: loadInitialState,
      isSwitching: () => boom.active,
      get hall() { return hall; },
      closeDrawer: closeDrawer,
      setTheme: setTheme,
      setDropState: setDropState,
      resolveDropMode: resolveDropMode,
      resolveDropTarget: resolveDropTarget,
      openBrowse: function () { handleAction("go-home"); },
      openPlayer: function () { handleAction("go-player"); },
      // 从放映窗选了面板里的界面：内容从放映窗那侧滑进来。
      go: async function (id) {
        boom.abort();
        await openScreen(id);
        motion.enter(elMain, { x: st.docked === "left" ? 30 : st.docked === "right" ? -30 : 0, ms: 280 });
      },
      openJoinWithInvite: function (inviteText) { openDrawer({ type: "join", invite: inviteText || "" }); },
      dropUrl: function (url, mode) { return mode === "queue" ? requestQueueAdd(url) : requestOpen(url); },
      folderImported,
      listFailed,
      voiceLoaded: () => tools.voices?.(),
      /** WebView 认出目录却没有提供 File 对象时，仍能从系统窗口选一次。 */
      askFolder: function () { showToast("info", "整个文件夹要从系统窗口里选一次", { act: "pick-folder", label: "选文件夹…" }); },
      openUrlWithValue: function (urlText) { openDrawer({ type: "url", queueOnly: false, value: urlText || "" }); },
      getState: function () { return st; },
    };
  }

  global.YqkUI = { mount: mount };
})(window);
