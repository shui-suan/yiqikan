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
      if (type !== "window.open_files") {
        entry.timer = setTimeout(() => settle(id, null,
          failure("TIMEOUT", "等待本机响应超时，请先查看播放和片单状态。")), 50000);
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
    if (action === "room.select" || action === "room.remove") args = { ...args, id: Number(args.id) };
    const result = roomState(await sync(action, args));
    if (action === "room.create" || action === "room.join") {
      if (!result.connected) throw failure("NOT_IN_ROOM", "房间还没有连接成功。");
      const info = await sync("invitation");
      result.invite = info.invitation;
      result.mapping = info.mapping || null;
      if (action === "room.create" && args.share_current) {
        try {
          await sync("room.share", { play_now: true });
        } catch (err) {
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
    if (["window.fullscreen", "window.wide", "window.pip"].includes(type)) {
      const state = await send(type, { on: !!payload.enabled });
      return { enabled: state[type.slice(7)] };
    }
    if (type === "window.copy_text") {
      await navigator.clipboard.writeText(payload.text);
      return {};
    }
    if (!online) throw failure("PLAYER_UNAVAILABLE", "播放器尚未连接，请稍后重试。");
    if (type === "open") checkUrl(payload.input);
    if (type === "queue.add") payload.items.forEach(item => checkUrl(item.input));
    if (type === "plugin.call" && payload.plugin_id === "sync") return roomRequest(payload.action, payload.args);
    const res = await send(type, payload);
    if (type === "hello") {
      const s = snapshot(res.snapshot);
      const r = s.plugins?.find(p => p.plugin_id === "sync")?.ui;
      if (r?.connected) {
        const [invite, list, chat] = await Promise.all([
          sync("invitation").catch(() => null), sync("playlist"), sync("chat_log")
        ]);
        r.invite = invite?.invitation || "";
        r.mapping = invite?.mapping || null;
        r.playlist = roomList(list).items;
        r.chat = chat.entries;
      }
      return { ...res, snapshot: s };
    }
    if (type === "control.sub_visibility") {
      emit("playback.updated", { ...ui.getState().playback, sub_visible: !!payload.visible });
    }
    return res;
  }

  const client = {
    request,
    onEvent(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
  };

  // 仅在几何位置、可见性或缩放改变时通知宿主。空状态、正在加载和错误页都需露出网页。
  function followVideo(slot) {
    let frame = 0, last = "";
    function recalc() {
      frame = 0;
      const { x, y, width, height } = slot.getBoundingClientRect();
      const visible = online && !document.hidden && !slot.firstElementChild &&
        width > 1 && height > 1 && ui.getState().playback.loaded;
      const rect = { x, y, width, height, dpr: window.devicePixelRatio, visible: !!visible };
      // mpv has its own HWND. Clip only the visible controls, keeping video geometry stable.
      rect.holes = [];
      if (visible) {
        const shell = root.querySelector("#yqk-shell");
        const selector = shell.classList.contains("cinema")
          ? "#yqk-header,#yqk-deck,#yqk-side,#yqk-tools,#yqk-meter,#yqk-boost,#yqk-toast,#yqk-stage-banner"
          : "#yqk-tools,#yqk-meter,#yqk-boost";
        for (const el of shell.querySelectorAll(selector)) {
          const b = el.getBoundingClientRect();
          if (b.width && b.height && b.left < x + width && b.top < y + height &&
              b.right > x && b.bottom > y) {
            rect.holes.push({ x: b.left, y: b.top, width: b.width, height: b.height,
              radius: parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0 });
          }
        }
      }
      const key = JSON.stringify(rect);
      if (key === last) return;
      last = key;
      send("window.video", rect).catch(e => { last = ""; toast(e.message, "error"); });
    }
    videoUpdate = () => { if (!frame) frame = requestAnimationFrame(recalc); };
    const resize = new ResizeObserver(videoUpdate);
    for (const id of ["video-slot", "yqk-header", "yqk-stage-banner", "yqk-toast", "yqk-deck", "yqk-side", "yqk-tools", "yqk-meter", "yqk-boost"]) {
      resize.observe(document.getElementById(id));
    }
    root.addEventListener("yqk-layout", videoUpdate);
    new MutationObserver(videoUpdate).observe(slot, { childList: true });
    window.addEventListener("resize", videoUpdate);
    document.addEventListener("visibilitychange", videoUpdate);
    videoUpdate();
  }

  function windowState(state) {
    const wasOnline = online;
    online = !!state.bridge;
    if (!ui && online) {
      clearTimeout(startupTimer);
      ui = window.YqkUI.mount(root, client);
      followVideo(document.getElementById("video-slot"));
    } else if (ui && online !== wasOnline) {
      if (!online) {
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

  function clickAction(name) {
    const buttons = root.querySelectorAll('[data-act="' + name + '"]');
    for (const button of buttons) {
      if (button.getClientRects().length) { button.click(); return; }
    }
  }

  function bridgeEvent(type, data) {
    const st = ui.getState();
    if (type === "state.snapshot") data = snapshot(data);
    if (type === "plugin.event" && data.plugin_id === "sync") {
      const name = { room_updated: "room.state", playlist_updated: "room.playlist", chat: "room.chat" }[data.name] || data.name;
      data = { ...data, name, data: name === "room.state" ? roomState(data.data) :
        name === "room.playlist" ? roomList(data.data) : data.data };
    }
    if (type === "playback.updated") {
      data = playback(data, st.queue.items);
      const firstLoad = !st.playback.loaded && data.loaded;
      emit(type, data);
      // 从命令行打开的影片也要进入播放界面。普通进度更新不能把用户从首页拉走。
      if (firstLoad && st.view === "home" && !st.drawer) clickAction("go-player");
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
    if (m.type === "window.key") {
      emit("window.key", p);
      if (p.key === "click") document.activeElement?.blur();
      if (p.key === "chat") document.getElementById("yqk-chat-input")?.focus();
    } else if (online || m.type === "ui.toast") {
      bridgeEvent(m.type, p);
    }
  });

  async function dropFiles(files) {
    if (!online) return toast("请等待播放器重新连接。", "warn");
    try {
      const result = await send("window.drop", { mode: "play" }, files);
      if (result.opened?.status !== "loaded") return toast("播放器未确认加载。", "error");
      if (ui.getState().drawer?.type === "open") ui.closeDrawer();
      await ui.refresh();
    } catch (err) { toast(err.message, "error"); }
  }

  window.addEventListener("dragover", e => e.preventDefault());
  window.addEventListener("drop", e => {
    e.preventDefault();
    const files = Array.from(e.dataTransfer.files);
    if (ui && files.length) dropFiles(files);
  });
  window.addEventListener("keydown", e => {
    if (!ui || e.isComposing || ui.getState().drawer || !document.getElementById("yqk-tools").hidden ||
        (e.key === "Escape" && ui.getState().pip)) return;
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
