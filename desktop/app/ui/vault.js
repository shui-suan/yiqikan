// WebDAV 只在宿主原生窗登录。页面持有的目录、显示名与临时 ID 随抽屉关闭释放。
(function (global) {
  "use strict";
  function size(bytes) {
    if (!Number.isFinite(bytes) || bytes < 0) return "视频";
    if (bytes < 1024) return bytes + " B";
    const unit = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), 4);
    return (bytes / 1024 ** unit).toFixed(1) + " " + ["B", "KB", "MB", "GB", "TB"][unit];
  }

  const errors = {
    BUSY: "另一个窗口正在读取片库，稍后再试。", FORBIDDEN: "没有房间控权，可以只在本机播放。",
    STALE_ROOM: "房间已更换，请重新选择。", STALE_MEDIA: "影片已更换，请重新选择。",
    DAV_ADDRESS: "请核对 WebDAV 地址和私网许可。", DAV_AUTH: "请核对账号、密码和目录权限。",
    DAV_HTTP: "请核对 HTTP 许可，建议优先使用 HTTPS。", DAV_TLS: "证书校验失败，请检查服务端证书。",
    DAV_REDIRECT: "不跟随跳转。使用 AList 时请打开服务端代理。",
    DAV_RANGE: "服务器不支持分段读取，请检查片库代理设置。",
    DAV_FORMAT: "暂不支持这种视频格式，请换一部。", DAV_LIMIT: "目录过大，请连接更小的子目录。",
    DAV_MISSING: "目录已变更，请刷新后再选。", DAV_CLOSED: "连接已关闭，请重新连接片库。",
    QUEUE_FULL: "我的片单空间不足，请少选几部。", STORAGE_BUSY: "片单正在保存，请稍后重试。"
  };

  function mount(root, { st, client, icon, done, hold }) {
    let page, selected, target, busy = false, connected = false, closed = false;
    let levels = [];  // 仅用于返回上层与恢复分页，不拼接路径
    const picks = new Map(); // 当前目录的临时 ID → 在筛选结果中的位置
    let multi = false, timer, viewId = 0, updating = false;
    const room = st.room;
    const current = () => !closed && root.isConnected;
    const joinable = () => room.active && !room.connecting && !!room.session;
    const canShare = () => joinable() && room.canControl !== false;
    const canMatch = () => joinable() && room.missingId && !room.loading && String(room.currentItemId) === room.missingId;
    const scope = () => JSON.stringify([room.session, room.currentItemId, room.missingId, room.canControl, room.connecting, room.loading, st.playback.entry]);
    root.innerHTML = '<div class="dav-title"><b>' + icon("lock", 15) + '私有片库</b>' +
      '<button type="button" class="yqk-btn quiet sm" data-dav="leave" hidden>断开</button>' +
      '<button type="button" class="yqk-btn quiet sm icon" aria-label="关闭" data-act="drawer-close">' + icon("close", 15) + '</button></div>' +
      '<div class="dav-status" role="status"></div>' +
      '<div class="dav-tools" hidden><input type="search" class="yqk-input" placeholder="筛选此目录" aria-label="筛选此目录" autocomplete="off" maxlength="96">' +
      '<select class="yqk-input" aria-label="排序方式"><option value="name">名称 ↑</option><option value="reverse">名称 ↓</option>' +
      '<option value="large">大文件优先</option><option value="small">小文件优先</option></select>' +
      '<button class="yqk-btn plain sm" type="button" data-dav="multi">多选</button></div>' +
      '<div class="dav-body"></div><div class="dav-controls"></div>';
    const tools = root.querySelector(".dav-tools"), search = tools.querySelector("input"), order = tools.querySelector("select");
    const body = root.querySelector(".dav-body"), footer = root.querySelector(".dav-controls");
    const status = root.querySelector(".dav-status"), leave = root.querySelector("[data-dav=leave]");
    const action = (kind, text, style, glyph) => {
      const btn = document.createElement("button");
      btn.className = "yqk-btn sm " + (style || "plain");
      btn.type = "button";
      btn.dataset.dav = kind;
      if (glyph) btn.innerHTML = icon(glyph, 14);
      btn.append(text);
      return btn;
    };
    function prompt(text) { status.textContent = text || ""; }
    function home() {
      body.innerHTML = '<div class="dav-home">' + icon("folder", 32) + '<h3>连接你的片库</h3>' +
        '<p>浏览 NAS 或 AList 上的 WebDAV 目录，直接播放，无需把影片下载到本机。</p>' +
        '<p>在系统窗口输入地址和账号。片库只读，登录信息只在本次连接中使用。</p></div>';
      footer.append(action("connect", "连接 WebDAV…", "primary wide", "link"));
    }
    function draw() {
      leave.hidden = !connected;
      tools.hidden = !connected || !page?.snapshot;
      tools.querySelector("button").textContent = multi ? "完成" : "多选";
      body.replaceChildren();
      footer.replaceChildren();
      if (!connected) return home();
      if (!page) {
        footer.append(action("root", "重新读取目录", "plain wide", "refresh"));
        return;
      }
      const header = document.createElement("div");
      header.className = "dav-path";
      const up = action("up", "", "icon quiet", "back");
      up.title = "上一级";
      up.setAttribute("aria-label", up.title);
      up.hidden = page.parent == null;
      const reload = action("refresh", "", "icon quiet", "refresh");
      reload.title = "刷新目录";
      reload.setAttribute("aria-label", reload.title);
      const title = document.createElement("b");
      title.textContent = title.title = levels.at(-1)?.name || "全部文件";
      header.append(up, title, document.createTextNode(page.total + " 项"), reload);
      const list = document.createElement("div");
      list.className = "dav-files";
      if (!page.items.length) list.textContent = search.value ? "没有匹配项，试试其他片名。" : "这里还没有可播放的视频或子目录。";
      for (const [i, item] of page.items.entries()) {
        const row = action("file", "", "quiet");
        row.dataset.row = i;
        if (multi && !item.folder) row.classList.add("dav-check");
        row.innerHTML = icon(item.folder ? "folder" : "film", 16) + '<span></span><small></small>';
        row.querySelector("span").textContent = row.title = item.name;
        row.querySelector("small").textContent = item.folder ? "目录" : size(item.size);
        list.append(row);
      }
      body.append(header, list);
      if (page.total > 40) {
        const pages = document.createElement("div");
        pages.className = "dav-pages";
        const prev = action("prev", "上一页", "quiet"), next = action("next", "下一页", "quiet");
        prev.disabled = !page.offset;
        next.disabled = page.offset + page.items.length >= page.total;
        pages.append(prev, Math.floor(page.offset / 40) + 1 + " / " + Math.ceil(page.total / 40), next);
        body.append(pages);
      }
      decision();
    }
    function decision(mode) {
      footer.replaceChildren();
      for (const btn of body.querySelectorAll("[data-row]"))
        btn.setAttribute("aria-pressed", String(multi ? picks.has(page.items[Number(btn.dataset.row)].id) : page.items[Number(btn.dataset.row)] === selected));
      if (mode === "leave") {
        footer.append("断开会停止本机片库播放，并移除片单中的临时片库条目。", action("cancel", "取消"), action("disconnect", "确认断开", "primary"));
      } else if (multi) {
        const movies = page.items.filter(x => !x.folder);
        const all = action("page", movies.length && movies.every(x => picks.has(x.id)) ? "取消本页" : "全选本页", "quiet");
        all.disabled = !movies.length;
        const reset = action("reset", "清空已选", "quiet");
        reset.disabled = !picks.size;
        const add = action("add", "加入我的片单");
        const play = action("start", room.active ? "加入并自己看" : "加入并播放", "primary");
        add.disabled = play.disabled = !picks.size;
        const count = document.createElement("div");
        count.className = "dav-count";
        count.append("已选 " + picks.size + " / 200", all, reset);
        footer.append(count, add, play);
        const tip = document.createElement("p");
        tip.textContent = "按列表顺序加入。断开片库后自动移除。";
        footer.append(tip);
      } else if (selected) {
        const title = document.createElement("strong");
        title.textContent = title.title = selected.name;
        footer.append(title);
        if (mode === "confirm") {
          const tip = document.createElement("p");
          tip.textContent = "将切换房间影片。只发送占位名，朋友需自行匹配片源。";
          footer.append(tip, action("cancel", "取消"), action("share", "确认切片", "primary", "users"));
        } else {
          footer.append(action("play", room.active ? "自己看" : "播放", room.active ? "plain" : "primary wide", "play"));
          if (page.snapshot) footer.append(action("add", "加入片单"));
          if (canMatch()) footer.append(action("match", "匹配缺片", "primary"));
          if (canShare()) footer.append(action("confirm", "一起看…", canMatch() ? "plain" : "primary"));
        }
      } else {
        footer.append(canMatch() ? "选中自己的版本，点「匹配缺片」跟上房间。" : "片库影片只在本次连接内加入我的片单。");
      }
    }
    function clear() { selected = target = null; }
    function resetView() {
      clearTimeout(timer);
      ++viewId;
      updating = multi = false;
      picks.clear();
      search.value = "";
      order.value = "name";
    }
    // The bridge already holds the complete directory. No extra server request.
    function filter(offset = 0, keep = false) {
      clearTimeout(timer);
      const id = ++viewId;
      updating = true;
      clear();
      if (!keep) picks.clear();
      decision();
      timer = setTimeout(async () => {
        try {
          const result = await client.request("library.view", {
            snapshot: page.snapshot, query: search.value, sort: order.value, offset
          });
          if (current() && id === viewId) {
            page = result;
            prompt("");
            draw();
          }
        } catch (err) {
          if (!current() || id !== viewId) return;
          resetView();
          if (err?.code === "DAV_CLOSED") { connected = false; page = null; levels = []; }
          else page = null;
          draw();
          prompt(errors[err?.code] || "筛选未完成，请重新读取。");
        } finally {
          if (id === viewId) updating = false;
        }
      }, keep ? 0 : 110);
    }
    search.addEventListener("input", e => { if (!e.isComposing) filter(); });
    search.addEventListener("compositionend", () => filter());
    order.addEventListener("change", () => filter());
    function changed() {
      if (closed || busy || !selected || target === scope()) return;
      clear();
      decision();
      prompt("播放或房间状态已变化，请重新选择。");
    }
    async function run(op, task) {
      if (busy || !current()) return;
      busy = true;
      tools.inert = true;
      root.setAttribute("aria-busy", "true");
      prompt(op);
      try {
        const message = await task();
        if (current()) prompt(message || "");
      } catch (err) {
        if (!current()) return;
        clear();
        if (err?.code === "DAV_CLOSED") { resetView(); connected = false; page = null; levels = []; }
        draw();
        prompt(errors[err?.code] || "暂时无法读取，请检查片库地址、网络和服务状态。");
      } finally {
        busy = false;
        tools.inert = false;
        if (current()) { root.removeAttribute("aria-busy"); changed(); }
      }
    }
    async function browse(folder = "", offset = 0, trail = []) {
      let result;
      if (offset && page?.folder !== folder) {
        // 上一层要先重新枚举，后端只保留当前目录的分页快照。
        result = await client.request("library.browse", { folder, offset: 0 });
        if (!current()) return;
        offset = Math.max(0, Math.min(offset, Math.floor((result.total - 1) / 40) * 40));
      }
      if (!result || offset) result = await client.request("library.browse", { folder, offset });
      if (!current()) return;
      resetView();
      page = result;
      levels = trail;
      clear();
      draw();
    }
    function load() {
      return run("正在查看连接状态…", async () => {
        const res = await client.request("library.status", {});
        if (!current()) return;
        connected = !!res.connected;
        if (connected) await browse();
        else draw();
      });
    }
    function click(e) {
      const btn = e.target.closest("[data-dav]");
      if (!btn || busy || updating || btn.disabled || !current()) return;
      const what = btn.dataset.dav;
      prompt("");
      if (what === "connect") return run("请在系统窗口中连接…", async () => {
        const result = await client.request("window.open_library", {});
        if (!current() || result.cancelled) return;
        connected = true;
        page = result;
        draw();
      });
      if (what === "leave" && (st.playback.loaded || page?.snapshot)) { clear(); return decision("leave"); }
      if (what === "cancel") return decision();
      if (what === "leave" || what === "disconnect") return run("正在断开…", async () => {
        await client.request("library.disconnect", {});
        if (!current()) return;
        resetView();
        connected = false;
        page = null;
        levels = [];
        clear();
        draw();
      });
      if (what === "root") return load();
      if (!page) return;
      if (what === "multi") {
        multi = !multi;
        picks.clear();
        clear();
        const list = body.querySelector(".dav-files"), pos = list.scrollTop;
        draw();
        body.querySelector(".dav-files").scrollTop = pos;
        return;
      }
      if (what === "reset") { picks.clear(); return decision(); }
      if (what === "page") {
        const all = page.items.every(x => x.folder || picks.has(x.id));
        for (const [i, row] of page.items.entries()) {
          if (row.folder) continue;
          if (all) picks.delete(row.id);
          else if (picks.size < 200) picks.set(row.id, page.offset + i);
          else prompt("一次最多选 200 部。");
        }
        return decision();
      }
      if (what === "add" || what === "start") {
        if (what === "start" && hold()) return;
        const ids = multi ? [...picks.keys()].sort((a,b) => picks.get(a) - picks.get(b)) : [selected.id];
        const before = scope();
        return run("正在加入我的片单…", async () => {
          const res = await client.request("library.add", { snapshot:page.snapshot, ids });
          if (!current()) return;
          if (what === "start" && before === scope()) {
            const played = await client.request("queue.select", { id:res.ids[0] });
            if (current()) done("play", played.item_id);
            return;
          }
          clear();
          picks.clear();
          decision();
          return what === "start" ? "已加入片单，当前播放有变，未切片。" :
            res.added ? "已加入 " + res.added + " 部，断开片库后自动移除。" : "所选影片已在我的片单里。";
        });
      }
      const open = (...args) => run("正在读取目录…", () => browse(...args));
      if (what === "up") return open(page.parent || "", levels.at(-1)?.offset || 0, levels.slice(0, -1));
      if (what === "refresh") return open(page.folder, 0, levels);
      if (what === "prev" || what === "next") {
        const offset = page.offset + (what === "next" ? 40 : -40);
        return page.snapshot ? filter(offset, true) : open(page.folder, offset, levels);
      }
      if (what === "file") {
        const item = page.items[Number(btn.dataset.row)];
        if (!item) return;
        if (item.folder) return open(item.id, 0, [...levels, { name: item.name, offset: page.offset }]);
        if (multi) {
          if (picks.has(item.id)) picks.delete(item.id);
          else if (picks.size < 200) picks.set(item.id, page.offset + Number(btn.dataset.row));
          else prompt("一次最多选 200 部。");
          return decision();
        }
        selected = item;
        target = scope();
        return decision();
      }
      if (!selected || target !== scope()) return changed();
      if (what === "confirm" && canShare()) return decision("confirm");
      if (what !== "play" && !(what === "share" && canShare()) && !(what === "match" && canMatch())) return;
      if (hold()) return;
      const args = { id: selected.id };
      if (what !== "play") args.room_session = room.session;
      if (what === "match") args.room_item_id = room.missingId;
      return run("正在打开影片…", async () => {
        await client.request("library." + what, args);
        if (current()) done(what);
      });
    }
    root.addEventListener("click", click);
    load();
    function disconnected() {
      resetView();
      clear();
      connected = false;
      page = null;
      levels = [];
      prompt("");
      draw();
    }
    return { changed, disconnected, destroy() {
      closed = true;
      resetView();
      root.removeEventListener("click", click);
      root.replaceChildren();
      levels = [];
      page = null;
      clear();
    } };
  }
  global.YqkVault = { mount };
})(window);
