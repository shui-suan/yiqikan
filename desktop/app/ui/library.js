/* 自己的片单：搜索、筛选、分组和标签，都只在这台电脑上。改动一律用条目原来的编号。 */
(function (global) {
  "use strict";
  const limit = 30;
  const motion = global.YqkMotion || { enter() {}, swap(box, change) { change(); } };
  function mount(root, { client, icon, esc, play, remove, restore, trash, current, labels = false, lists = false, notify = () => {}, openList, seen }) {
    root.classList.toggle("has-labels", labels);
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
      ${labels ? '<select aria-label="分组" name="group"></select>' : ""}
      <select aria-label="影片来源" name="kind"><option value="all">全部来源</option><option value="file">本地文件</option><option value="url">在线视频</option></select>
      <select aria-label="播放状态" name="status"><option value="all">全部状态</option><option value="unplayed">未播放</option><option value="played">已播放</option></select>
      <select aria-label="排列方式" name="sort"><option value="manual">片单顺序</option><option value="newest">最新在前</option><option value="oldest">最早在前</option><option value="title">标题顺序</option></select>
    </div>
    <div class="lib-meta">
      <span role="status" aria-live="polite"></span>
      <span class="lib-more"><button type="button" class="yqk-btn sm quiet" data-lib="reset" hidden>重置</button>
      ${labels ? '<button type="button" class="yqk-btn sm quiet" data-lib="tidy" aria-pressed="false" title="勾几部，一起分组、贴标签或导出">整理</button>' : ""}
      ${lists ? '<button type="button" class="yqk-btn sm quiet" data-lib="import" title="打开朋友给的片单文件，挑几部加进来">导入</button><button type="button" class="yqk-btn sm quiet" data-lib="export" title="把片单里的公开网址存成文件，本机影片和私密链接会跳过">导出</button>' : ""}</span>
    </div>
    <div class="lib-tidy" hidden>
      <div class="ser-row"><b></b><button type="button" class="yqk-btn sm quiet" data-lib="all">本页全选</button><button type="button" class="yqk-btn sm quiet" data-lib="none">清空</button></div>
      <form class="ser-row" data-lib-form="group"><input class="yqk-input" name="setgroup" maxlength="32" list="lib-groups" aria-label="分组名" placeholder="分组名，空着就是移出分组" autocomplete="off"><button class="yqk-btn sm plain">设分组</button></form>
      <form class="ser-row" data-lib-form="tags"><input class="yqk-input" name="settags" maxlength="150" aria-label="标签" placeholder="标签用空格分开，会换掉原来的" autocomplete="off"><button class="yqk-btn sm plain">设标签</button></form>
      <datalist id="lib-groups"></datalist>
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
    let tidy = false, tag = "", names = [], namedSection;
    const grouped = () => field("group").selectedIndex > 0;
    const picked = new Map();                              // 整理时勾上的：编号 → 条目，翻页也留着
    const field = k => $('[name="' + k + '"]');

    function header() {
      motion.swap($(".lib-tabs"), () => {
        button("queue").setAttribute("aria-pressed", String(!trash));
        button("trash").setAttribute("aria-pressed", String(trash));
      });
      input.setAttribute("aria-label", trash ? "搜索我的回收站" : "搜索我的片单");
      $('select[name="sort"] option').textContent = trash ? "移出顺序" : "片单顺序";
      button("reset").hidden = !input.value && value("kind") === "all" &&
        value("status") === "all" && value("sort") === "manual" && !tag && (!labels || !grouped());
      for (const k of ["tidy", "import", "export"]) if (button(k)) button(k).hidden = trash;
      if (labels) {
        button("tidy").setAttribute("aria-pressed", String(tidy));
        button("tidy").textContent = tidy ? "完成" : "整理";
        $(".lib-tidy").hidden = !tidy;
      }
      if (lists) { button("export").textContent = tidy ? "导出选中的" : "导出"; button("export").disabled = tidy && !picked.size; }
    }
    /** 新桥首屏带整份摘要。旧桥仅累积看过的页，不在后台逐页读取。 */
    function setGroups(res) {
      const found = Array.isArray(res.groups) ? res.groups :
        [...new Set([...(namedSection === trash ? names : []), ...res.items.map(it => it.group).filter(Boolean)])];
      const next = found.slice().sort((a, b) => a.localeCompare(b, "zh-CN"));
      if (namedSection === trash && names.length === next.length && names.every((v, i) => v === next[i])) return;
      names = next;
      namedSection = trash;
      if (!trash) seen?.(names);
      const box = field("group"), old = grouped() ? box.value : null;
      box.replaceChildren(...[["*", "全部分组"], ["", "没分组"], ...names.map(n => [n, n])].map(([v, t]) => Object.assign(document.createElement("option"), { value: v, textContent: t })));
      box.selectedIndex = old === null ? 0 : ["", ...names].indexOf(old) + 1;
      $("#lib-groups").replaceChildren(...names.map(n => Object.assign(document.createElement("option"), { value: n })));
      header();
      return old !== null && !grouped();
    }
    function count() {
      if (!tidy) return;
      $(".lib-tidy b").textContent = picked.size ? "已选 " + picked.size + " 部" : "先勾几部";
      for (const b of root.querySelectorAll(".lib-tidy form button")) b.disabled = !picked.size;
      if (lists) button("export").disabled = !picked.size;
    }

    function row(item) {
      const { id, title, host, kind, played } = item;
      const now = !trash && id === current();
      const state = now ? "当前" : played ? "已播放" : "未播放";
      const stamp = item.time > 0 ? new Date(item.time * 1000) : null;
      const date = stamp && Number.isFinite(stamp.valueOf()) ?
        (stamp.getMonth() + 1) + "月" + stamp.getDate() + "日" : "";
      const meta = [labels && item.group, state, kind === "url" ? (host || "在线") : "本地", date && date + (trash ? "移出" : "添加")];
      const label = esc(title);
      const main = `<span class="lib-row-text"><strong>${label}</strong><small>${esc(meta.filter(Boolean).join(" · "))}</small></span>`;
      const btn = (name, text, hint, extra = "") => `<button type="button" class="yqk-btn quiet sm ${extra}" data-lib="${name}"
        aria-label="${hint} ${label}" title="${hint}">${text}</button>`;
      const chips = labels && item.tags?.length ? '<span class="lib-tags">' + item.tags.map(t => '<button type="button" data-lib="tag" data-tag="' + esc(t) + '" title="只看这个标签">' + esc(t) + '</button>').join("") + '</span>' : "";
      let body;
      if (tidy && !trash) {
        const on = picked.has(id);
        return `<div class="lib-row picking${on ? " picked" : ""}" data-lib-id="${esc(id)}"><button class="lib-play" type="button" role="checkbox" aria-checked="${on}" data-lib="pick" title="${label}"><i class="lib-tick" aria-hidden="true"></i>${main}</button>${chips}</div>`;
      }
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
      return `<div class="lib-row${now ? " current" : ""}" data-lib-id="${esc(id)}">${body}${chips}</div>`;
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
            status: value("status"), sort: value("sort"), trash, offset, limit,
            ...(labels ? { labels: true, ...(tag ? { tag } : {}), ...(grouped() ? { group: value("group") } : {}) } : {}) });
          if (closed || token !== seq) return;
          if (labels) {
            // 极少数超出单帧容量的摘要才需要续页，绝不混用不同版本。
            for (let n = 1; n <= 8 && res.groups_next === n; n++) {
              const part = await client.request("queue.library", { labels: true, trash, groups_page: n, limit: 1 });
              if (closed || token !== seq) return;
              if (part.rev !== res.rev) return refresh(true);
              res.groups = res.groups.concat(part.groups);
              res.groups_next = part.groups_next;
            }
            if (setGroups(res)) return refresh(true, 0);
          }
          if (offset && (offset >= res.total || (revision !== null && res.rev !== revision))) {
            if (offset >= res.total) offset = prev.pop() || 0;
            if (offset >= res.total) { offset = 0; prev = []; }
            revision = res.rev;
            return refresh(false, 0);
          }
          revision = res.rev;
          rows = res.items;
          count();
          status.textContent = (tag ? "标签「" + tag + "」 · " : "") + (res.warning || (res.total === res.count ? `共 ${res.total} 部` : `找到 ${res.total} 部 · 共 ${res.count} 部`));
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
        tag = "";
        refresh(true, 0);
        input.focus();
        return;
      }
      if (action === "retry") return refresh(false, 0);
      if (action === "tidy") { tidy = !tidy; picked.clear(); header(); render(); count(); return; }
      if (action === "tag") { tag = target.dataset.tag; return refresh(true, 0); }
      if (action === "import") return openList();
      if (action === "none") { picked.clear(); render(); count(); return; }
      if (action === "export") {
        editing = true;
        try {
          const got = await client.request("window.save_list", tidy ? { ids: [...picked.keys()] } : {});
          if (got?.saved) notify("ok", `存好了 ${got.count} 部` + (got.skipped ? `，跳过 ${got.skipped} 部本机影片、私密或重复的链接` : ""));
        } catch (err) { notify("warn", err?.message || "没有存成，请再试一次"); }
        finally { editing = false; }
        return;
      }
      if (list.hasAttribute("aria-busy") || composing) return;
      if (action === "next" || action === "prev") {
        if (action === "next") { prev.push(offset); offset += rows.length; }
        else offset = prev.pop() || 0;
        list.scrollTop = 0;
        return refresh(false, 0);
      }
      if (action === "all") {
        const every = rows.every(r => picked.has(r.id));
        for (const r of rows) if (every) picked.delete(r.id); else if (picked.size < 200) picked.set(r.id, r);
        render(); count();
        return;
      }
      const id = target.closest("[data-lib-id]")?.dataset.libId;
      const item = rows.find(r => r.id === id);
      if (!item) return;
      if (action === "pick") {
        const keyed = target.matches(":focus-visible");
        if (picked.has(id)) picked.delete(id); else if (picked.size < 200) picked.set(id, item); else notify("warn", "一次最多整理 200 部");
        render(); count();
        if (picked.size === 1) { const [one] = picked.values(); field("setgroup").value = one.group || ""; field("settags").value = (one.tags || []).join(" "); }
        if (keyed) list.querySelector('[data-lib-id="' + CSS.escape(id) + '"] [data-lib=pick]')?.focus({ preventScroll: true });
        return;
      }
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
    /** 给勾上的几部设同一个分组或同一套标签。一次最多 50 部，多了分几批，中途片单变了就停下重读。 */
    async function submit(e) {
      const kind = e.target.dataset.libForm;
      if (!kind) return;
      e.preventDefault();
      if (editing || !picked.size) return;
      const ids = [...picked.keys()], tags = [...new Set(field("settags").value.split(/[\s,，、#]+/).filter(Boolean))], group = field("setgroup").value.trim();
      if (kind === "tags" && (tags.length > 8 || tags.some(t => [...t].length > 16))) return notify("warn", "最多 8 个标签，每个 16 个字以内");
      editing = true;
      try {
        for (let i = 0, rev = revision; i < ids.length; i += 50) rev = (await client.request("queue.labels", { ids: ids.slice(i, i + 50), rev, ...(kind === "group" ? { group } : { tags }) })).rev;
        notify("ok", kind === "group" ? (group ? `${ids.length} 部放进了「${group}」` : `${ids.length} 部移出了分组`) : tags.length ? `${ids.length} 部贴好了标签` : `清掉了 ${ids.length} 部的标签`);
        picked.clear();
      } catch (err) { notify("warn", err?.code === "STALE_QUEUE" ? "片单刚变过，已经重新读取，再点一次" : err?.message || "没有改成，请再试一次"); }
      finally { editing = false; if (!closed) refresh(false, 0); }
    }
    root.addEventListener("click", click);
    root.addEventListener("submit", submit);
    if (labels) field("group").append(Object.assign(document.createElement("option"), { value: "*", textContent: "全部分组" }));
    refresh(true, 0);
    input.focus({ preventScroll: true });
    return { focus() { input.select(); }, changed() { refresh(); },
      destroy() { closed = true; ++seq; clearTimeout(timer); root.removeEventListener("click", click); root.removeEventListener("submit", submit); } };
  }
  // The bridge already returns the entire 50-entry history on expansion.
  // Match only display strings. Search text never leaves this input's lifetime.
  function historyFilter(root, icon) {
    const old = root.querySelector(".hist-find input"), focused = old === document.activeElement;
    return items => {
      const block = root.querySelector(".yqk-history-more");
      if (!block) return;
      const bar = document.createElement("label");
      bar.className = "hist-find";
      bar.innerHTML = icon("search", 15) + '<input type="search" aria-label="搜索最近看过" placeholder="搜索片名或网站" maxlength="128" autocomplete="off" spellcheck="false"><span role="status"></span>';
      block.querySelector(".yqk-history-head").after(bar);
      const fold = s => s.normalize("NFKC").toLowerCase();
      const rows = block.querySelectorAll("[data-drag-scope=history]");
      const index = items.map(h => fold(h.title + " " + h.host));
      const input = bar.querySelector("input");
      function apply() {
        const terms = fold(input.value).split(/\s+/).filter(Boolean);
        let visible = 0;
        rows.forEach((row, i) => {
          row.hidden = !terms.every(word => index[i].includes(word));
          if (!row.hidden) visible++;
        });
        bar.querySelector("[role=status]").textContent = !terms.length ? "" : visible ? visible + " / " + rows.length : "没有匹配";
        block.querySelector("[data-act=history-clear]").hidden = !!terms.length;
      }
      input.addEventListener("input", e => { if (!e.isComposing) apply(); });
      input.addEventListener("compositionend", apply);
      if (old) {
        input.value = old.value;
        apply();
        if (focused) {
          input.focus({ preventScroll: true });
          input.setSelectionRange(old.selectionStart, old.selectionEnd);
        }
      }
    };
  }
  global.YqkLibrary = { mount, historyFilter };
})(window);
