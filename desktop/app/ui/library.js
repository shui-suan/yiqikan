/* Local read-only projection of a personal playlist. Edits always use the original item id. */
(function (global) {
  "use strict";
  const limit = 30;
  const motion = global.YqkMotion || { enter() {}, swap(box, change) { change(); } };
  function mount(root, { client, icon, esc, play, remove, restore, trash, current }) {
    root.innerHTML = `<div class="lib-head">
      <div class="lib-tabs" role="group" aria-label="范围">
        <button type="button" data-lib="queue">我的片单</button>
        <button type="button" data-lib="trash">回收站</button>
      </div>
      <button type="button" class="yqk-btn quiet icon" aria-label="关闭搜索" title="关闭搜索 (Esc)" data-act="drawer-close">${icon("close", 15)}</button>
    </div>
    <label class="lib-find">${icon("search", 16)}
      <input type="search" aria-label="搜索我的片单" placeholder="搜索标题或网站" maxlength="128"
        autocomplete="off" autocapitalize="off" spellcheck="false">
    </label>
    <div class="lib-filters">
      <select aria-label="影片来源" name="kind"><option value="all">全部来源</option><option value="file">本地文件</option><option value="url">在线视频</option></select>
      <select aria-label="播放状态" name="status"><option value="all">全部状态</option><option value="unplayed">未播放</option><option value="played">已播放</option></select>
      <select aria-label="排列方式" name="sort"><option value="manual">片单顺序</option><option value="newest">最新在前</option><option value="oldest">最早在前</option><option value="title">标题顺序</option></select>
    </div>
    <div class="lib-meta">
      <span role="status" aria-live="polite"></span>
      <button type="button" class="yqk-btn sm quiet" data-lib="reset" hidden>重置</button>
    </div>
    <div class="lib-results" aria-label="检索结果"></div>
    <div class="lib-pages" hidden>
      <button type="button" class="yqk-btn sm quiet" data-lib="prev">上一页</button>
      <span class="yqk-num"></span>
      <button type="button" class="yqk-btn sm quiet" data-lib="next">下一页</button>
    </div>`;
    const $ = s => root.querySelector(s);
    const input = $("input"), list = $(".lib-results"), status = $('[role="status"]');
    const pages = $(".lib-pages");
    const button = k => $('[data-lib="' + k + '"]');
    const value = k => $('select[name="' + k + '"]').value;
    let closed = false, editing = false, composing = false, seq = 0, timer;
    let offset = 0, prev = [], rows = [], confirmId = null, revision = null, turn = 0;

    function header() {
      motion.swap($(".lib-tabs"), () => {
        button("queue").setAttribute("aria-pressed", String(!trash));
        button("trash").setAttribute("aria-pressed", String(trash));
      });
      input.setAttribute("aria-label", trash ? "搜索我的回收站" : "搜索我的片单");
      $('select[name="sort"] option').textContent = trash ? "移出顺序" : "片单顺序";
      button("reset").hidden = !input.value && value("kind") === "all" &&
        value("status") === "all" && value("sort") === "manual";
    }

    function row(item) {
      const { id, title, host, kind, played } = item;
      const now = !trash && id === current();
      const state = now ? "当前" : played ? "已播放" : "未播放";
      const stamp = item.time > 0 ? new Date(item.time * 1000) : null;
      const date = stamp && Number.isFinite(stamp.valueOf()) ?
        (stamp.getMonth() + 1) + "月" + stamp.getDate() + "日" : "";
      const meta = [state, kind === "url" ? (host || "在线") : "本地", date && date + (trash ? "移出" : "添加")];
      const label = esc(title);
      const main = `<span class="lib-row-text"><strong>${label}</strong><small>${esc(meta.filter(Boolean).join(" · "))}</small></span>`;
      const btn = (name, text, hint, extra = "") => `<button type="button" class="yqk-btn quiet sm ${extra}" data-lib="${name}"
        aria-label="${hint} ${label}" title="${hint}">${text}</button>`;
      let body;
      if (trash && confirmId === id) {
        body = `<span class="lib-row-text"><strong>永久删除这条记录？</strong><small>${label}</small></span>` +
          btn("cancel", "取消", "取消") + btn("confirm", "删除", "永久删除", "danger-quiet");
      } else if (trash) {
        body = main + btn("restore", "恢复", "恢复到片单") +
          btn("purge", icon("trash", 14), "永久删除", "icon");
      } else {
        body = `<button class="lib-play" type="button" data-lib="play" title="${label}" aria-label="在本机播放 ${label}">
          <span class="lib-index yqk-num">${now ? icon("play", 12) : item.index + 1}</span>${main}
        </button>` + btn("remove", icon("trash", 14), "移入回收站", "icon");
      }
      return `<div class="lib-row${now ? " current" : ""}" data-lib-id="${esc(id)}">${body}</div>`;
    }
    function render() {
      list.innerHTML = rows.length ? rows.map(row).join("") :
        `<p class="lib-empty">${button("reset").hidden ? (trash ? "回收站是空的" : "片单还是空的") : "没有符合条件的影片"}</p>`;
    }

    function refresh(first = false, delay = 65) {
      if (closed) return;
      if (first) { offset = 0; prev = []; revision = null; }
      const token = ++seq;
      clearTimeout(timer);
      header();
      confirmId = null;
      list.setAttribute("aria-busy", "true");
      pages.querySelectorAll("button").forEach(b => { b.disabled = true; });
      timer = setTimeout(async () => {
        if (composing || closed || token !== seq) return;
        try {
          const res = await client.request("queue.library", { query: input.value, kind: value("kind"),
            status: value("status"), sort: value("sort"), trash, offset, limit });
          if (closed || token !== seq) return;
          if (offset && (offset >= res.total || (revision !== null && res.rev !== revision))) {
            if (offset >= res.total) offset = prev.pop() || 0;
            if (offset >= res.total) { offset = 0; prev = []; }
            revision = res.rev;
            return refresh(false, 0);
          }
          revision = res.rev;
          rows = res.items;
          status.textContent = res.warning || (res.total === res.count ? `共 ${res.total} 部` : `找到 ${res.total} 部 · 共 ${res.count} 部`);
          pages.hidden = !offset && !res.has_more;
          button("prev").disabled = offset === 0;
          button("next").disabled = !res.has_more;
          pages.querySelector("span").textContent = `${offset + 1}–${offset + rows.length} / ${res.total}`;
          const top = list.scrollTop;
          motion.swap(list, () => {
            render();
            list.scrollTop = first ? 0 : top;
          }, !!turn);
          if (turn) motion.enter(list, { x: turn });
          turn = 0;
        } catch (err) {
          if (closed || token !== seq) return;
          rows = [];
          pages.hidden = true;
          status.textContent = err?.message || "读取片单失败";
          list.innerHTML = '<button type="button" class="yqk-btn sm" data-lib="retry">重新读取</button>';
        } finally {
          if (token === seq) list.removeAttribute("aria-busy");
        }
      }, delay);
    }

    input.addEventListener("compositionstart", () => { composing = true; ++seq; });
    input.addEventListener("compositionend", () => { composing = false; refresh(true, 70); });
    input.addEventListener("input", () => { if (!composing) refresh(true, 110); });
    input.addEventListener("keydown", e => {
      if (e.key !== "Enter" || e.isComposing || composing) return;
      e.preventDefault();
      refresh(true, 0);
    });
    root.addEventListener("change", e => { if (e.target.matches("select")) refresh(true, 0); });

    async function click(e) {
      const target = e.target.closest("[data-lib]");
      if (!target || target.disabled || editing || closed) return;
      const action = target.dataset.lib;
      if (action === "queue" || action === "trash") {
        if (trash !== (action === "trash")) turn = trash ? -10 : 10;
        trash = action === "trash";
        refresh(true, 0);
        return;
      }
      if (action === "reset") {
        input.value = "";
        root.querySelectorAll("select").forEach(s => { s.selectedIndex = 0; });
        refresh(true, 0);
        input.focus();
        return;
      }
      if (action === "retry") return refresh(false, 0);
      if (list.hasAttribute("aria-busy") || composing) return;
      if (action === "next" || action === "prev") {
        if (action === "next") { prev.push(offset); offset += rows.length; }
        else offset = prev.pop() || 0;
        list.scrollTop = 0;
        return refresh(false, 0);
      }
      const id = target.closest("[data-lib-id]")?.dataset.libId;
      const item = rows.find(r => r.id === id);
      if (!item) return;
      if (action === "play" && !trash) return play(item);
      if (action === "purge" || action === "cancel") {
        confirmId = action === "purge" ? id : null;
        render();
        if (confirmId) button("cancel")?.focus({ preventScroll: true });
        return;
      }
      editing = true;
      target.disabled = true;
      try {
        if (action === "restore" && trash) await restore(id);
        else if (action === "remove" && !trash) await remove(id);
        else if (action === "confirm" && trash && id === confirmId) await client.request("trash.purge", {id});
        refresh(false, 0);
      } catch (err) {
        if (!closed) status.textContent = err?.message || "更新片单失败";
      } finally {
        editing = false;
        target.disabled = false;
      }
    }
    root.addEventListener("click", click);
    refresh(true, 0);
    input.focus({ preventScroll: true });
    return { focus() { input.select(); }, changed() { refresh(); },
      destroy() { closed = true; ++seq; clearTimeout(timer); root.removeEventListener("click", click); } };
  }
  global.YqkLibrary = { mount };
})(window);
