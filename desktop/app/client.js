// 桌面入口。网页只负责界面和请求，文件路径、管道和令牌由宿主管理。
(() => {
  "use strict";
  const root = document.getElementById("app");
  const status = root.querySelector("#startup p");
  const retry = root.querySelector("#startup button");
  const host = window.chrome?.webview;
  if (!host || location.origin !== "https://ui.yiqikan.example") {
    status.textContent = "请从桌面程序 Yiqikan.exe 启动。只想看界面演示，可单独打开 ui 文件夹里的 preview.html。";
    return;
  }
  if (!window.YqkUI || !window.YqkIcons || !window.YqkControls) {
    status.textContent = "界面文件不完整，请重新解压整个文件夹。";
    return;
  }

  const pending = new Map();
  const listeners = new Set();
  let ui, nextID = 0, online = false, fullscreen = false, startupTimer;
  let videoUpdate = () => {};
  let role = new URLSearchParams(location.search).get("role") || "combined";
  function preferences(changes = {}) {
    const end = changes.end ?? localStorage.getItem("yqk.end");
    const follow = changes.follow ?? localStorage.getItem("yqk.follow");
    return { end: ["stay", "next", "compact"].includes(end) ? end : "stay",
      follow: ["ready", "manual", "always"].includes(follow) ? follow : "ready" };
  }
  function syncPrefs() {
    if (online) send("desktop.preferences", preferences()).catch(e => toast(e.message, "warn"));
  }
  window.addEventListener("storage", e => {
    if (e.key === "yqk.end" || e.key === "yqk.follow") {
      syncPrefs();
      emit("window.preferences", preferences());
    }
  });
  const emit = (type, payload) => {
    for (const fn of listeners) fn({ type, payload });
  };
  const toast = (text, level = "info") => emit("ui.toast", { text, level });
  const failure = (code, message) => Object.assign(new Error(message), { code });

  function settle(id, result, err) {
    const entry = pending.get(id);
    if (!entry) return;
    pending.delete(id);
    clearTimeout(entry.timer);
    if (err) entry.reject(err);
    else entry.resolve(result);
  }

  function send(type, payload = {}, files) {
    return new Promise((resolve, reject) => {
      const id = ++nextID;
      const msg = { id, type, payload };
      const entry = { resolve, reject, type };
      pending.set(id, entry);
      // 系统文件对话框的等待时长取决于用户。其余请求超时后不自动重放。
      if (!["window.open_files", "window.open_subtitle", "window.open_substitute", "window.save_text",
        "window.choose_player", "window.open_replay", "window.save_replay", "window.open_list", "window.save_list", "window.open_folder",
        "window.open_audio", "window.open_playlist", "window.open_library", "window.save_ticket"].includes(type)) {
        entry.timer = setTimeout(() => settle(id, null,
          failure("TIMEOUT", "等待本机响应超时，请先查看播放和片单状态。")),
          { "window.snapshot": 80, "window.light": 2000, "window.track": 2000 }[type] || 50000);
      }
      try {
        if (files) host.postMessageWithAdditionalObjects(msg, files);
        else host.postMessage(msg);
      } catch {
        settle(id, null, failure("SEND_FAILED", "没有成功发送给桌面程序，请重新打开一起看。"));
      }
    });
  }

  // 兼容本机桥的同步插件事件和桌面端使用的字段。
  function roomState(data) {
    if (!data) return data;
    const r = { ...data };
    if (typeof r.private === "boolean" && typeof r.following !== "boolean") {
      r.following = !!(r.connected ?? r.active) && !r.private;
    }
    if (Array.isArray(r.members)) {
      r.members = r.members.map(m => ({ ...m, me: m.me ?? m.name === r.me,
        private_viewing: m.status === "away", missing: m.status === "missing",
        loading: m.status === "loading" || m.status === "buffering" }));
    }
    if ("current" in r) r.current_id = r.current ? String(r.current.id) : null;
    if ("missing" in r) r.missing_file = r.missing?.label || "";
    if (r.connected) {
      r.sync_text = r.missing ? "本机缺片" : r.untrusted ? "等待授权" :
        !r.current ? "等待选片" : r.members?.some(m => m.missing || m.loading) ? "等待成员" : "";
    }
    if (r.connected === false || r.active === false) r.chat = [];
    return r;
  }

  const sync = (action, args = {}) => send("plugin.call", { plugin_id: "sync", action, args });
  function roomList(page) {
    return { ...page, current_id: page.current_id == null ? null : String(page.current_id),
      items: page.items.map(item => ({ ...item, id: String(item.id), title: item.title || item.label })) };
  }

  async function roomRequest(action, args) {
    if (action === "room.playlist" || action === "playlist") return roomList(await sync(action, args));
    if (action === "room.add" || action === "add") {
      checkUrl(args?.input);
      args = { input: args.input, play: !!args.play, to: args.to ?? args.index,
        room_session: args.room_session ?? ui.getState().room.session ?? null };
    }
    if (["room.select", "room.remove", "room.move", "room.collect", "room.trash_restore",
         "room.trash_purge"].includes(action)) args = { ...args, id: Number(args.id) };
    // Only the native client handles the optional follow-up room.share.
    const wire = action === "room.create" && args?.mode === "relay"
      ? { mode: "relay", name: args.name, room: args.room, external: args.external, code: args.code } : args;
    const result = roomState(await sync(action, wire));
    if (action === "room.create" || action === "room.join") {
      if (!result.connected) throw failure("NOT_IN_ROOM", "房间还没有连接成功。");
      const info = await sync("invitation");
      result.invite = info.invitation;
      result.mapping = info.mapping || null;
      if (action === "room.create" && args.share_current) {
        try {
          // Confirm the film picked before the connection started. Never fall
          // back to the latest mpv path, even if one window changed films.
          await sync("room.share", { entry: args.share_entry ?? null,
            room_session: result.room_session ?? null, play_now: true });
        } catch (err) {
          result.following = false;
          setTimeout(() => toast("已建房，分享失败。" + err.message, "warn"), 0);
        }
      }
    }
    return result;
  }

  function playback(pb, items) {
    const item = items?.find(item => item.id === pb.item_id);
    const loaded = !pb.loading && (pb.loaded ?? !!(pb.title || pb.item_id || pb.dur > 0));
    return { ...pb, loaded, kind: pb.kind || item?.kind || "",
      source_hint: pb.source_hint || item?.source_hint || "" };
  }

  function snapshot(s) {
    const out = { ...s };
    if (s.playback) out.playback = playback(s.playback, s.queue?.items);
    if (s.plugins) out.plugins = s.plugins.map(p =>
      p.plugin_id === "sync" ? { ...p, ui: roomState(p.ui) } : p);
    return out;
  }

  function checkUrl(input) {
    if (typeof input !== "string" || !/^https?:\/\//i.test(input)) {
      throw failure("INVALID_MEDIA", "请粘贴完整的 HTTP 或 HTTPS 链接。本地影片请使用文件选择器。");
    }
    if (input.length > 2000) throw failure("INVALID_MEDIA", "链接超过 2000 个字符，无法播放。请尝试原视频页面链接。");
  }

  async function request(type, payload = {}) {
    // The panel must remain reachable even while the playback bridge reconnects.
    if (type === "window.panel_visible" || type === "window.state" || type === "window.go" ||
        /^window\.(?:open_update|update_(?:auto|start|install|cancel)|components|component_(?:install|cancel|remove))$/.test(type) ||      // 更新和组件归宿主管
        type === "window.players" || type === "window.choose_player") return send(type, payload);      // 播放器没起来时也能换一个
    if (["window.fullscreen", "window.wide", "window.pip"].includes(type)) {
      const state = await send(type, { on: !!payload.enabled });
      return { enabled: state[type.slice(7)] };
    }
    if (type === "window.copy_text") {
      await navigator.clipboard.writeText(payload.text);
      return {};
    }
    if (type === "window.copy_ticket" || type === "window.save_ticket") return send(type, payload);
    if (type === "window.copy_image") {
      const raw = Uint8Array.from(atob(payload.png), c => c.charCodeAt(0));
      await navigator.clipboard.write([new ClipboardItem({ "image/png": new Blob([raw], { type: "image/png" }) })]);
      return {};
    }
    if (!online) throw failure("PLAYER_UNAVAILABLE", "播放器尚未连接，请稍后重试。");
    if (type === "window.preferences") {
      const prefs = preferences(payload);
      await send("desktop.preferences", prefs);
      localStorage.setItem("yqk.end", prefs.end);
      localStorage.setItem("yqk.follow", prefs.follow);
      return prefs;
    }
    if (type.startsWith("trash.") || type.startsWith("queue.trash.")) {
      const result = await send(type.startsWith("trash.") ? "queue." + type : type, { ...payload, paged: true });
      if (!type.endsWith(".list")) emit("trash.updated", result);
      return result;
    }
    if (type === "open") checkUrl(payload.input);
    if (type === "link.add" && payload.target === "room") {
      const { drawer, room } = ui.getState();
      if (!payload.room_session || drawer?.session !== payload.room_session || !room.active ||
          room.connecting || room.session !== payload.room_session) throw failure("STALE_ROOM", "请重新确认当前房间");
      if (room.canControl === false) throw failure("FORBIDDEN", "当前仅房主可批量分享");
    }
    if (type === "queue.add") payload.items.forEach(item => checkUrl(item.input));
    if (type === "plugin.call" && payload.plugin_id === "sync") return roomRequest(payload.action, payload.args);
    if (ui && (/^control\.(?:seek|pause|toggle_pause|play|rate|live_edge)$/.test(type) ||
        (type === "control.boost" && payload.rate != null))) {
      const { playback: pb, room } = ui.getState();
      // mpv and either WebView can advance independently of this UI. Keep
      // late controls on this file and this room, including a pending unlock.
      payload = { ...payload, entry: pb.entry ?? null,
        room_session: room.active ? room.session ?? null : null,
        room_item_id: room.active && room.currentItemId != null ? String(room.currentItemId) : null };
      if (room.active && (!room.following || room.canControl === false) && !payload.scope &&
          type !== "control.boost" && type !== "control.live_edge") payload.scope = "personal";
    }
    const res = await send(type, payload);
    if (type === "queue.remove" || type === "queue.clear") {
      send("queue.trash.list", { paged: true }).then(page => emit("trash.updated", page)).catch(() => {});
    }
    if (type === "hello") {
      const s = snapshot(res.snapshot);
      const r = s.plugins?.find(p => p.plugin_id === "sync")?.ui;
      if (r?.connected) {
        const [invite, list, chat] = await Promise.all([
          r.has_invitation === false ? null : sync("invitation").catch(() => null), sync("playlist"), sync("chat_log")
        ]);
        r.invite = invite?.invitation || "";
        r.mapping = invite?.mapping || null;
        r.playlist = roomList(list).items;
        r.playlistTotal = list.total;
        r.playlistRev = list.rev;
        r.waitingSample = list.waiting_sample;
        r.chat = chat.entries;
      }
      return { ...res, snapshot: s };
    }
    if (type === "control.sub_visibility") {
      emit("playback.updated", { ...ui.getState().playback, sub_visible: !!payload.visible });
    }
    return res;
  }

  let layoutKey = "", shrinkTimer, pendingLayout = "";
  const client = {
    get role() { return role; },
    hall: "layer",            // 宿主能在画面上面贴一层透明网页，见 ui/hall.js
    preferences,
    request,
    panelCommand: name => send("window." + name).catch(e => toast(e.message, "error")),
    setWindowMode(on, height, delay) {
      // Only the panel owns the visibility of the separate playback window.
      // Its own HTML stays compact even while the other page renders video.
      if (role === "player") return;
      // A short-lived idle report during a load isn't a request to close
      // the player. Manual transitions never use the delayed path.
      if (delay && on && layoutKey === "player" &&
          (!ui?.getState().playback.ended || preferences().end !== "compact")) return;
      const key = on ? "panel" : "player";
      if (delay && pendingLayout === key) return;
      clearTimeout(shrinkTimer);
      pendingLayout = "";
      if (layoutKey === key) return;
      const resize = () => {
        pendingLayout = "";
        layoutKey = key;
        // The host paints this under the page, so a growing panel never flashes dark.
        const background = getComputedStyle(document.body).backgroundColor;
        return send("window.compact", { on, height, background }).catch(e => {
          if (layoutKey === key) layoutKey = "";
          toast(e.message, "error");
        });
      };
      // 切片时 mpv 可能短暂报告空闲，避免窗口先收后放。
      if (delay && (layoutKey === "player" || !layoutKey)) {
        pendingLayout = key;
        shrinkTimer = setTimeout(() => {
          pendingLayout = "";
          const state = ui.getState();
          if (!online || state.playback.loading || state.room.loading ||
              state.view === "player" && state.playback.loaded) return;
          resize();
        }, 450);
      } else return resize();
    },
    onEvent(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
  };

  // 仅在几何位置、可见性或缩放改变时通知宿主。空状态、正在加载和错误页都需露出网页。
  function followVideo(slot) {
    let frame = 0, last = "", transitioning = false, needsReveal = true, covered = "";
    let placed = Promise.resolve();
    const drawn = new Set();                // 宿主已经收到的按钮图
    function recalc() {
      frame = 0;
      const { x, y, width, height } = slot.getBoundingClientRect();
      const state = ui.getState();
      const pb = state.playback;
      const visible = online && !document.hidden && pb.has_video !== false &&
        width > 1 && height > 1 && pb.loaded;
      const rect = { x, y, width, height, dpr: window.devicePixelRatio, visible: !!visible,
        drop_blocked: !!state.drawer || !!(state.locked && pb.loaded),
        cover: !!visible && (transitioning || !!slot.firstElementChild) };
      // mpv has its own HWND. Clip only the visible controls, keeping video geometry stable.
      rect.holes = [];
      rect.floats = [];
      const over = el => {
        const b = el.getBoundingClientRect();
        return b.width && b.height && b.left < x + width && b.right > x && b.top < y + height && b.bottom > y ? b : null;
      };
      if (visible && !rect.cover) {
        const shell = root.querySelector("#yqk-shell");
        const cinema = shell.classList.contains("cinema"), closing = shell.classList.contains("tucking");
        const edge = { "yqk-header": "top", "yqk-deck": "bottom" };
        const selector = cinema
          ? "#yqk-header,#yqk-deck,#yqk-side,#yqk-tools,#yqk-meter,#yqk-boost,#yqk-toast,#yqk-stage-banner"
          : (role === "player" ? "#yqk-side," : "") + "#yqk-tools,#yqk-meter,#yqk-boost";
        // 后排的锁和拉耳始终由幕布上的网页绘制。文字展开后可能伸进银幕，
        // 只裁掉重叠的那一小块，不要在木牌上再贴一份宿主按钮。
        const rear = shell.classList.contains("hall-room");
        for (const el of shell.querySelectorAll("[data-float]")) {
          if (el.dataset.float === "ear") {
            if (closing) continue;      // 和上下栏一起退场
            // 木牌本身已经展开文字。保留读屏标签，避免再弹系统白框。
            if (rear && el.title) el.removeAttribute("title");
          }
          const b = over(el);
          if (!b) continue;
          if (rear) {
            rect.holes.push({ x: b.left, y: b.top, width: b.width, height: b.height, radius: 0 });
            continue;
          }
          const f = window.YqkFloats?.face(el, rect.dpr);
          if (f) rect.floats.push(f);
        }
        for (const el of shell.querySelectorAll(selector + ",[data-video-hole]")) {
          if (el.hasAttribute("data-await-paint")) continue;
          if (cinema && closing && edge[el.id]) continue;
          const b = over(el);
          if (b) {
            rect.holes.push({ x: b.left, y: b.top, width: b.width, height: b.height,
              radius: Math.min(parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0, b.width / 2, b.height / 2), edge: cinema ? edge[el.id] : undefined });
          }
        }
      }
      // 贴上去的按钮永远在最上层。网页里有东西盖到它的位置时，让它先退开。
      const under = f => {
        const b = document.getElementById(f.id).getBoundingClientRect();
        return rect.holes.some(h => h.x < b.right && h.x + h.width > b.left && h.y < b.bottom && h.y + h.height > b.top);
      };
      rect.floats = rect.floats.filter(f => !under(f));
      if (!online) covered = "";            // 重新连上以后再说一遍
      else if (visible && !rect.cover) {
        // 顶栏和播控压在画面上时，字幕往里让。它们一开始收就放回去。
        const [top, bottom] = ["top", "bottom"].map(side => {
          const b = rect.holes.find(h => h.edge === side);
          const deep = !b ? 0 : side === "top" ? b.y + b.height - y : y + height - b.y;
          return Math.min(600, Math.max(0, Math.round(deep / height * 1000))) / 1000;
        });
        if (covered !== top + "|" + bottom) {
          // 刚打开还没有东西压着时不用说
          if (covered || top || bottom) send("control.subtitle_room", { top, bottom, smooth: !window.YqkMotion?.off() }).catch(() => {});
          covered = top + "|" + bottom;
        }
      }
      const key = JSON.stringify(rect);
      if (key === last) return placed;
      const reveal = rect.visible && needsReveal;
      needsReveal = !rect.visible || rect.cover;
      last = key;
      // 普通布局变化不等待重绘，首次露出和过渡收尾才需要宿主的显示回执。
      if (!rect.cover && !reveal) delete rect.cover;
      const fresh = rect.floats.map(f => f.face).filter(face => !drawn.has(face));
      if (fresh.length) rect.faces = Object.fromEntries(fresh.map(face => [drawn.add(face) && face, window.YqkFloats.images(face)]));
      placed = send("window.video", rect).catch(e => {
        for (const face of fresh) drawn.delete(face);
        if (last === key) { last = ""; needsReveal = true; toast(e.message, "error"); }
      });
      return placed;
    }
    client.setVideoCover = on => {
      transitioning = on;
      cancelAnimationFrame(frame);
      return recalc();
    };
    videoUpdate = () => { if (!frame && !transitioning) frame = requestAnimationFrame(recalc); };
    const resize = new ResizeObserver(videoUpdate);
    for (const id of ["video-slot", "yqk-header", "yqk-stage-banner", "yqk-toast", "yqk-deck", "yqk-side", "yqk-side-ear", "yqk-tools", "yqk-meter", "yqk-boost"]) {
      const el = document.getElementById(id);
      if (el) resize.observe(el);
    }
    root.addEventListener("yqk-layout", videoUpdate);
    root.addEventListener("transitionend", e => {
      if (e.target.hasAttribute("data-video-hole")) videoUpdate();
    });
    new MutationObserver(videoUpdate).observe(slot, { childList: true });
    window.addEventListener("resize", videoUpdate);
    document.addEventListener("visibilitychange", videoUpdate);
    videoUpdate();
  }

  function windowState(state) {
    const wasOnline = online;
    online = !!state.bridge;
    if (state.role) role = state.role;
    // 以宿主实际显示状态为准。放映窗收起后，仍需在面板边缘把它拉回来。
    root.classList.toggle("paired-panel", role === "panel" && state.player_visible === true &&
      (state.docked === "left" || state.docked === "right"));
    if (online && !wasOnline) syncPrefs();
    if (!ui && online) {
      clearTimeout(startupTimer);
      ui = window.YqkUI.mount(root, client);
      window.YqkComments?.mount(root, client, ui);
      if (role !== "panel" && document.getElementById("video-slot")) followVideo(document.getElementById("video-slot"));
    } else if (ui && online !== wasOnline) {
      if (!online) {
        clearTimeout(shrinkTimer);
        pendingLayout = "";
        for (const [id, item] of pending) {
          if (!item.type.startsWith("window.")) {
            settle(id, null, failure("PLAYER_UNAVAILABLE", "本机播放器已断开。"));
          }
        }
      }
      emit("connection.state", { connected: online, reason: "本机播放器断开了，正在等待重新连接。" });
    }
    if (ui) emit("window.presentation", state);
    if (fullscreen !== state.fullscreen) {
      fullscreen = !!state.fullscreen;
      emit("window.fullscreen_changed", { enabled: fullscreen });
    }
    videoUpdate();
  }

  function bridgeEvent(type, data) {
    const st = ui.getState();
    if (type === "state.snapshot") data = snapshot(data);
    if (type === "plugin.event" && data.plugin_id === "sync") {
      const name = { room_updated: "room.state", playlist_updated: "room.playlist", trash_updated: "room.trash", chat: "room.chat" }[data.name] || data.name;
      data = { ...data, name, data: name === "room.state" ? roomState(data.data) :
        name === "room.playlist" ? roomList(data.data) : data.data };
    }
    if (type === "playback.updated") {
      data = playback(data, st.queue.items);
      emit(type, data);
      videoUpdate();
      return;
    }
    emit(type, data);
  }

  host.addEventListener("message", ({ data: m }) => {
    if (!m || typeof m !== "object") return;
    if (!m.event) {
      const err = m.ok ? null : Object.assign(new Error(m.error?.message || "操作未完成"), m.error);
      settle(m.id, m.data, err);
      return;
    }
    const p = m.payload || {};
    if (m.type === "window.state") return windowState(p);
    if (!ui) return;
    if (m.type === "window.player_closed") {
      if (role !== "player") {
        // The native close can arrive after player_visible=false already switched
        // the empty panel to home. Don't deduplicate the next reopen.
        clearTimeout(shrinkTimer);
        pendingLayout = "";
        // Dual hides the player natively. Combined still needs window.compact.
        layoutKey = role === "panel" ? "panel" : "";
        ui.openBrowse();
      }
      return;
    }
    if (m.type === "window.go") {
      if (role === "panel") ui.go(p.to);
      return;
    }
    if (m.type === "window.float") {
      const el = document.getElementById(p.id);
      if (el?.hasAttribute("data-float")) el.click();
      return;
    }
    if (m.type === "window.key") {
      emit("window.key", p);
      if (p.key === "click") document.activeElement?.blur();
      if (p.key === "chat") document.getElementById("yqk-chat-input")?.focus();
    } else if (online || m.type === "ui.toast" || /^window\.(?:update|component)_progress$/.test(m.type)) {
      bridgeEvent(m.type, p);
    }
  });

  async function dropFiles(files, mode, to) {
    if (!online) return toast("请等待播放器重新连接。", "warn");
    try {
      const state = ui.getState();
      const result = await send("window.drop", mode === "folder" ? { mode } : { mode, to, entry: state.playback.entry,
        room_session: mode === "room" ? state.room.session ?? null : undefined }, files);
      // 目录一律由宿主追加到我的片单。即使网页没认出目录，也先按宿主确认的结果提示。
      if (result.folder === true) return ui.folderImported(result);
      if (result.playlist === true) return ui.folderImported(result, "这份播放列表");
      if (result.audio === true) {
        toast("换成本机音轨了，只有自己听得到");
        return ui.voiceLoaded();
      }
      if (mode === "folder") return toast("无法确认导入结果，请检查我的片单", "warn");
      if (result.subtitle) return toast("已加载本地字幕，仅自己可见");
      if (mode === "room") return toast("已加入房间片单");
      if (mode === "queue") {
        toast("已加入我的片单");
        return;
      }
      if (result.opened?.status !== "loaded") return toast("播放器未确认加载。", "error");
      if (ui.getState().drawer?.type === "open") ui.closeDrawer();
      await ui.refresh();
    } catch (err) {
      if (/PLAYLIST/.test(err?.code)) return ui.listFailed(err);
      toast(err.message, "error");
    }
  }

  // 只处理用户主动粘贴的内容。输入框、聊天和正在确认的请求保持原状。
  const editing = e => e.target?.isContentEditable || e.target?.closest?.("input,textarea,select");
  const { mediaUrl, imageName, readDropLink, shared } = window.YqkLinks;
  const able = name => ui.getState().player?.capabilities?.[name] === true;
  /** 整段分享文案：取出网址填进链接窗口，放不放、加到哪照旧由人点。 */
  async function openShared(text) {
    try {
      if (window.YqkLinks.multiple(text)) {
        if (text.length > 16384) return toast("分享文案过长，请分批粘贴", "warn");
        const result = await request("link.preview", { text });
        if (!ui.getState().drawer) {
          ui.openUrlWithValue(result.items[0].url);
          window.YqkLinks.showBatch(document.getElementById("yqk-url-input"), result);
        }
        return;
      }
      const { url } = await request("link.extract", { text });
      if (!ui.getState().drawer) ui.openUrlWithValue(url);
    } catch (err) { toast(err.message, "warn"); }
  }
  window.addEventListener("paste", e => {
    if (!online || !ui || e.defaultPrevented || editing(e) || ui.getState().drawer) return;
    const text = e.clipboardData?.getData("text/plain").trim() || "";
    if (/^YQK4-/i.test(text) && !ui.getState().room.active) ui.openJoinWithInvite(text);
    else if (able("share_text") && shared(text)) openShared(text);
    else if (mediaUrl(text)) ui.openUrlWithValue(text);
    else return;
    e.preventDefault();
  });

  // 内部拖放由片单处理。外部投放只有命中房间区域才会分享。
  const dropTypes = ["Files", "text/uri-list", "text/plain", "text/html", "text/x-moz-url"];
  let dragging = false;
  function endDrop() {
    if (dragging) ui.setDropState({ active: false });
    dragging = false;
  }
  function dropTarget(e) {
    const target = ui.resolveDropTarget?.(e.clientX, e.clientY);
    if (target?.mode) return target;
    return {mode: ui.resolveDropMode(e.clientX, e.clientY)};
  }
  function updateDrop(e) {
    const types = Array.from(e.dataTransfer.types);
    if (types.includes("application/x-yiqikan-item") || e.defaultPrevented) return;
    if (editing(e) && !types.includes("Files")) { endDrop(); return; }
    e.preventDefault();
    if (!online || !ui || ui.getState().drawer || (ui.getState().locked && ui.getState().playback.loaded) ||
        !types.some(t => dropTypes.includes(t))) {
      e.dataTransfer.dropEffect = "none";
      return;
    }
    e.dataTransfer.dropEffect = ["link", "linkMove"].includes(e.dataTransfer.effectAllowed) ? "link" : "copy";
    if (!dragging) ui.setDropState({ active: true });
    dragging = true;
    const target = dropTarget(e);
    if (target.mode === "none") e.dataTransfer.dropEffect = "none";
    ui.setDropState({ active: true, side: target.list ? "" : target.mode, index: target.index });
  }
  window.addEventListener("dragenter", updateDrop);
  window.addEventListener("dragover", updateDrop);
  window.addEventListener("dragleave", e => { if (!e.relatedTarget) endDrop(); });
  window.addEventListener("dragend", endDrop);
  window.addEventListener("blur", endDrop);
  window.addEventListener("drop", async e => {
    if (e.defaultPrevented || e.dataTransfer.types.includes("application/x-yiqikan-item")) return;
    const files = Array.from(e.dataTransfer.files);
    if (editing(e) && !files.length) { endDrop(); return; }
    e.preventDefault();
    if (!ui || !online || (ui.getState().locked && ui.getState().playback.loaded) || ui.getState().drawer) return endDrop();
    const {mode, index: to} = dropTarget(e);
    // 过了这一刻就读不到拖来的内容了，先记下来
    const text = e.dataTransfer.getData("text/plain").trim();
    const entries = Array.from(e.dataTransfer.items || []).filter(it => it.kind !== "string");
    const folder = entries.some(it => it.webkitGetAsEntry?.()?.isDirectory);
    endDrop();
    if (mode === "none") return;
    if (folder) {
      if (!able("folder_import")) return toast("当前版本不能导入文件夹", "warn");
      if (files.length > 1 || entries.length > 1) return toast("请单独拖入一个视频文件夹", "warn");
      if (!files.length) return ui.askFolder();
      return dropFiles(files, "folder");
    }
    if (files.some(f => /\.(srt|ssa|ass|vtt|lrc)$/i.test(f.name))) return dropFiles(files, "subtitle");
    if (mode === "room" && !ui.getState().room.active) return toast("请先加入房间", "warn");
    const { url, cover, preview } = readDropLink(e.dataTransfer);
    if (url) {
      if (mode === "room") {
        try {
          await roomRequest("room.add", { input: url, play: false, to });
          toast("已加入房间片单");
        } catch (err) { toast(err.message, "error"); }
        return;
      }
      if (mode === "queue" && Number.isInteger(to)) {
        try {
          await request("queue.add", {items: [{input: url}], to});
          toast("已加入我的片单");
        } catch (err) { toast(err.message, "error"); }
        return;
      }
      const ok = await ui.dropUrl(url, mode);
      if (ok && mode === "queue") toast("已加入我的片单");
      return;
    }
    if (!files.length && able("share_text") && shared(text)) return openShared(text);
    if (preview) return toast("只收到 B 站预览地址，请拖动分 P 标题或复制该分 P 的网页链接。", "warn");
    if (cover || (files.length && files.every(f => f.type.startsWith("image/") || imageName.test(f.name)))) {
      return toast("只收到封面图片，请拖动视频标题或复制视频链接。", "warn");
    }
    if (files.length) return dropFiles(files, mode, to);
    toast("请拖入视频文件或完整的 HTTP / HTTPS 链接。", "warn");
  });
  window.addEventListener("keydown", e => {
    if (!ui || e.isComposing || ui.isSwitching() || ui.getState().drawer || !document.getElementById("yqk-tools").hidden ||
        (e.key === "Escape" && (ui.getState().pip || ui.hall?.open))) return;
    if (e.key === "F11" || (e.key === "Escape" && fullscreen)) {
      e.preventDefault();
      if (!e.repeat) request("window.fullscreen", { enabled: !fullscreen }).catch(err => toast(err.message, "error"));
    }
  }, true);

  function start() {
    retry.hidden = true;
    status.textContent = "正在连接本机播放器…";
    clearTimeout(startupTimer);
    startupTimer = setTimeout(() => {
      if (ui) return;
      status.textContent = "暂时连不上本机播放器，请检查解压是否完整，再重新连接。";
      retry.hidden = false;
    }, 35000);
    send("window.state").then(windowState).catch(err => {
      if (!ui) { status.textContent = err.message; retry.hidden = false; }
    });
  }
  retry.addEventListener("click", start);
  start();
})();
