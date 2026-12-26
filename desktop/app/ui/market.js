/* Built-in marketplace UI. Only the local bridge knows installed packages.
 * All metadata is displayed as text. No external images, scripts or URLs. */
(function (global) {
  "use strict";
  const titles = { break: "健康", danmaku: "弹幕", seekbar: "进度条", wavebar: "进度条", theme: "主题", avatar: "形象" };
  const permissions = {
    "playback.clock": "累计本机观看时长", "ui.notice": "显示休息提醒", "danmaku.style": "调整本机弹幕样式",
    "ui.seekbar": "更换本机进度条外观", "ui.theme": "更换本机界面配色",
    "hall.avatar": "添加到放映厅衣柜"
  };
  const fields = {
    minutes: ["提醒间隔", 1, 180, 1, "分钟"], size: ["字号", 20, 80, 1, ""],
    area: ["显示区域", 10, 100, 1, "%"], duration: ["滚动时长", 4, 20, .5, "秒"],
    opacity: ["不透明度", 10, 100, 1, "%"],
    hue: ["主色", 0, 360, 1, "°"], mine: ["个人色", 0, 360, 1, "°"],
    tint: ["配色强度", 0, 100, 1, "%"], height: ["展开高度", 4, 10, .5, "像素"],
    sway: ["起伏幅度", 0, 100, 1, "%"], speed: ["流动速度", .2, 2.5, .1, "倍"], tangle: ["缭乱程度", 0, 100, 1, "%"],
    slant: ["斜切角度", 0, 45, 1, "°"], trail: ["残影时长", 0, 1.5, .05, "秒"],
    vivid: ["鲜艳程度", 0, 100, 1, "%"], base: ["底色", 0, 360, 1, "°"], wash: ["底色浓度", 0, 100, 1, "%"]
  };
  const paths = {
    break: '<path d="M4 9h13v5a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5Zm13 1h1.5a3 3 0 1 1 0 6H17M3 22h16M7 6V3m4 3V2m4 4V3"/>',
    danmaku: '<rect x="2.5" y="4" width="19" height="16" rx="4"/><path d="M6 9h6m3 0h3M6 13h2m3 0h7M6 16h8"/>',
    seekbar: '<path d="M6 5h15l-3 6H3Zm8 0-3 6M5 15.5h11L14.2 19H3.3Z"/>',
    wavebar: '<path d="M2.5 12c3.2-8 6.3-8 9.5 0s6.3 8 9.5 0"/><path d="M2.5 12c3.2 8 6.3 8 9.5 0s6.3-8 9.5 0"/>',
    theme: '<path d="M12 3a9 9 0 1 0 0 18c1.8 0 2.2-1.2 1.6-2.4-.7-1.4.2-2.9 1.9-2.9H18a3 3 0 0 0 3-3C21 7 17 3 12 3Z"/><path d="M7.5 11.5h.01M10 7.5h.01M15 7.5h.01"/>',
    avatar: '<path d="M4 10 3 3l6 3a12 12 0 0 1 6 0l6-3-1 7c4 7-2 11-8 11S0 17 4 10Z"/><path d="M8 12v2m8-2v2m-5 2h2"/>',
    refresh: '<path d="M20 11a8 8 0 1 0-1 5M20 5v6h-6"/>',
    import: '<path d="M12 15V3m-5 5 5-5 5 5M4 14v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/>',
    search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
    back: '<path d="m10 5-7 7 7 7M3 12h17"/>',
    check: '<path d="m4 12 5 5L20 6"/>',
    adjust: '<path d="M3 7h4m6 0h8M3 17h9m6 0h3"/><circle cx="10" cy="7" r="3"/><circle cx="15" cy="17" r="3"/>',
    right: '<path d="m9 5 7 7-7 7"/>',
    shield: '<path d="M12 2 4 5v6c0 5 4 9 8 11 4-2 8-6 8-11V5Zm-4 9 3 3 5-5"/>'
  };
  const glyph = (name, n = 16) => `<svg width="${n}" height="${n}" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"
    aria-hidden="true">${paths[name]}</svg>`;
  const newer = (ver, base) => {
    if (!base) return true;
    const a = ver.split(".").map(Number), b = base.split(".").map(Number);
    for (let i = 0; i < 3; ++i) if (a[i] !== b[i]) return a[i] > b[i];
    return false;
  };
  // 两种进度条外观共用一条进度条，同时只能启用一个。
  const barKinds = ["seekbar", "wavebar"];
  const occupied = (active, kind) => (barKinds.includes(kind) ? barKinds : [kind]).some(k => active[k]);
  const symbol = kind => `<span class="mk-symbol mk-${kind}">${glyph(kind, 21)}</span>`;
  const btn = (action, label, classes = "plain", extra = "") =>
    `<button type="button" class="yqk-btn sm ${classes}" data-mk="${action}" ${extra}>${label}</button>`;
  const choice = (key, label, selected) =>
    `<option value="${key}"${key === selected ? " selected" : ""}>${label}</option>`;
  const describe = obj => obj.permissions.map(k => permissions[k]).join(" · ");
  const scale = key => fields[key][4] === "%" ? 100 : 1;
  const formatted = (k, value) => Math.round(value * scale(k) * 100) / 100 + fields[k][4];
  // 配色强度为 0 时颜色跟随主题，不列出用不到的色相。
  const params = settings => Object.keys(fields)
    .filter(k => Object.hasOwn(settings, k) && !(settings.tint === 0 && (k === "hue" || k === "mine")))
    .map(k => fields[k][0] + " " + formatted(k, settings[k])).join(" · ");
  function compare(label, current, next) {
    if (!next || !Object.keys(next).length) return "";
    if (!current) return `<p class="mk-params"><b>${label}</b> ${params(next)}</p>`;
    const keys = Object.keys(fields).filter(k => Object.hasOwn(next, k));
    const diff = keys.filter(k => current[k] !== next[k]);
    const rows = diff.map(k => `<div class="mk-diff">
      <span>${fields[k][0]}</span><span>${formatted(k, current[k])}</span>
      <span aria-label="改为">→</span><strong>${formatted(k, next[k])}</strong></div>`);
    const same = keys.filter(k => !diff.includes(k)).map(k => fields[k][0] + " " + formatted(k, next[k]));
    return `<section class="mk-params"><b>${label}</b>${rows.join("")}
      ${same.length ? `<small>保持不变 · ${same.join(" · ")}</small>` : ""}</section>`;
  }
  const minutes = s => Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");

  function mount(root, { client, esc, builtin, enabled, togglePlugin, chooseAvatar, closeIcon, focusId }) {
    let tab = "all", category = "all", filter = "installed", query = "";
    let offset = 0, page, detail, preview, revision, busy = false, dead = false;
    let queryTimer, serial = 0, lastFocus, dirty = false, stale = false, draft, selectedTheme, sample;
    let nativeKey, hasDanmaku = enabled("danmaku"), hasHall = enabled("hall");
    let pendingLeave = null, returnFocus = null, confirmFocus = null;
    let refreshing = false, pendingCatalog = false, pendingState = null;
    let clockBox, clockPending, nextTick = 0;
    const request = (action, data = {}) => client.request("market." + action, data);
    const $ = selector => root.querySelector(selector);
    const motion = global.YqkMotion || { enter() {}, swap(box, change) { change(); } };
    root.innerHTML = `<div class="mk-bar">
      <button type="button" class="yqk-btn icon sm quiet" data-mk="back" aria-label="返回插件列表" hidden>${glyph("back")}</button>
      <h3>插件市场</h3>
      <button type="button" data-mk="import" class="yqk-btn quiet sm" title="导入本地 .yqk.json 插件">${glyph("import", 14)} 离线导入</button>
      <input type="file" accept=".json,application/json" hidden>
      <button type="button" data-mk="refresh" class="yqk-btn quiet icon sm" title="从 GitHub 刷新市场索引" aria-label="从 GitHub 刷新市场索引">${glyph("refresh")}</button>
      <button type="button" class="yqk-btn quiet icon sm" data-act="drawer-close" aria-label="关闭">${closeIcon}</button>
    </div>
    <div class="mk-nav" role="group" aria-label="插件页面">
      ${[["all", "发现"], ["installed", "已安装"], ["builtin", "内置"]].map(([key, name]) =>
        btn("tab", name, "quiet", `data-tab="${key}"`)).join("")}
    </div>
    <div class="mk-filters">
      <label class="mk-search">${glyph("search", 15)}<input type="search" aria-label="搜索插件或作者" aria-keyshortcuts="Control+F" maxlength="128" placeholder="搜索插件或作者"></label>
      <select aria-label="插件分类" class="mk-category"><option value="all">全部分类</option><option value="break">健康</option><option value="danmaku">弹幕</option><option value="seekbar">进度条</option><option value="theme">主题</option><option value="avatar">形象</option></select>
      <select aria-label="安装状态" class="mk-filter"><option value="installed">全部</option><option value="enabled">已启用</option><option value="disabled">已停用</option><option value="updates">可更新</option></select>
    </div>
    <div class="mk-status" role="status" aria-live="polite" hidden></div>
    <div class="mk-leave" role="group" aria-label="未保存的修改" hidden>
      <span>插件设置有未保存的修改</span>
      ${btn("keep-edit", "继续编辑", "plain")}
      ${btn("discard", "放弃修改", "quiet mk-remove")}
      ${btn("save-leave", "保存并离开", "mk-install")}
    </div>
    <div class="mk-content"></div>`;
    const content = $(".mk-content"), status = $(".mk-status");
    const prompt = $(".mk-leave");
    let notice = 0;
    const setStatus = (msg = "", error = false) => {
      if (dead) return;
      ++notice;
      status.textContent = msg;
      status.hidden = !msg;
      status.classList.toggle("mk-error", error);
    };
    function fail(err) {
      setStatus(err?.message || "未连接插件市场，请稍后重试", true);
    }
    function guardLeave(next) {
      if (!dirty || dead) return false;
      if (busy) return true;
      if (!pendingLeave) {
        pendingLeave = next;
        returnFocus = document.activeElement;
        status.hidden = true;
        prompt.hidden = false;
        $('[data-mk="save-leave"]').hidden = stale;
        content.inert = true;
      }
      $('[data-mk="keep-edit"]').focus({ preventScroll: true });
      return true;
    }
    function cancelLeave() {
      pendingLeave = null;
      prompt.hidden = true;
      status.hidden = !status.textContent;
      content.inert = false;
      if (returnFocus?.isConnected && root.contains(returnFocus)) returnFocus.focus({ preventScroll: true });
      returnFocus = null;
    }
    async function finishLeave(save) {
      const next = pendingLeave;
      if (!next) return;
      cancelLeave();
      if (save) {
        if (stale) return externalEdit();
        await click($('[data-mk="save"]') || $('[data-mk="grants"]'));
        if (dirty || dead) return;
      }
      dirty = false;
      await next();
    }
    function settingsFirst() {
      return detail && !preview && detail.compatible && !detail.damaged &&
        detail.installed === detail.manifest.version &&
        lastFocus?.action === "settings" && lastFocus.id === detail.manifest.id;
    }
    function chrome(subpage) {
      $(".mk-nav").hidden = subpage;
      $(".mk-filters").hidden = subpage || tab === "builtin";
      $(".mk-filter").hidden = tab !== "installed";
      $('[data-mk="back"]').hidden = !subpage;
      $('[data-mk="refresh"]').hidden = subpage || tab === "builtin";
      $('[data-mk="import"]').hidden = subpage || tab === "builtin";
      $("h3").textContent = !subpage ? "插件市场" : preview ? "确认离线包" :
        settingsFirst() ? detail.manifest.name : "插件详情";
      motion.swap($(".mk-nav"), () => root.querySelectorAll("[data-tab]").forEach(el =>
        el.setAttribute("aria-pressed", el.dataset.tab === tab)), subpage);
    }
    function showBuiltin() {
      const html = builtin();
      if (content.firstElementChild?.classList.contains("mk-native") && html === nativeKey) return;
      nativeKey = html;
      content.innerHTML = `<p class="mk-meta mk-native">随播放器提供，沿用本机设置。</p>${html}`;
    }
    function clockSlot(id, clock, editable = false) {
      if (id !== clock?.id) return "";
      return `<span class="mk-clock" data-clock="${esc(id)}">
        <span></span><time></time>${editable ? btn("reset-clock", "重新计时", "quiet") : ""}
        <progress aria-label="本轮实际观看时间"></progress></span>`;
    }
    function renderClock(value, fresh = false) {
      if (fresh) clockBox = $(".mk-clock");
      if (!clockBox || clockBox.dataset.clock !== value?.id || !value?.period) return;
      const reset = clockBox.querySelector("button");
      const idle = !value.elapsed && !value.counting;
      const label = clockBox.querySelector("span"), time = clockBox.querySelector("time");
      label.textContent = value.counting ? "计时中" : idle ? "等待播放" : "已暂停";
      time.textContent = idle ? `每 ${value.period / 60} 分钟` : "剩余 " + minutes(value.period - value.elapsed);
      const elapsed = `已观看 ${minutes(value.elapsed)} / ${minutes(value.period)}`;
      clockBox.title = elapsed;
      const bar = clockBox.querySelector("progress");
      bar.hidden = idle;
      bar.max = value.period;
      bar.value = value.elapsed;
      bar.setAttribute("aria-valuetext", elapsed);
      if (reset) reset.disabled = !value.elapsed || stale;
    }
    // Piggyback on visible playback reports. There is no background timer or
    // repeated list rendering, and the response never includes media metadata.
    async function clockTick() {
      if (!clockBox?.isConnected || clockPending || busy || stale || dead || document.hidden ||
          performance.now() < nextTick) return;
      nextTick = performance.now() + 900;
      const box = clockBox;
      clockPending = true;
      try {
        const value = await request("clock");
        if (dead || busy || stale || box !== clockBox || !value?.id) return;
        const previous = (detail || page).clock;
        if (!box.dataset.offline && previous?.id === value.id && previous.elapsed === value.elapsed &&
            previous.period === value.period && previous.counting === value.counting) return;
        delete box.dataset.offline;
        (detail || page).clock = value;
        renderClock(value);
      } catch (_) {
        // Ordinary operations report connection errors. Do not interrupt a
        // settings draft with a secondary error while the player reconnects.
        if (box.isConnected && box === clockBox) {
          box.dataset.offline = "true";
          box.querySelector("span").textContent = "等待连接";
        }
      } finally { clockPending = false; }
    }
    // A colour choice is local to the drawer. Only the explicit action beside it
    // can install, enable or edit that particular package.
    function selected(item) {
      return item?.presets?.find(p => p.id === selectedTheme) || item;
    }
    function presetStrip(presets, row, i) {
      if (!presets) return "";
      return `<div class="mk-presets" role="group" aria-label="选择内置主题">${presets.map(p => {
        const state = p.enabled ? "使用中" : p.installed ? "已停用" : "未安装";
        const label = esc(p.name) + " · " + state + (p.update ? " · 有更新" : "");
        return btn("preset", `<i>${p.enabled ? glyph("check", 12) : ""}</i>${esc(p.name)}`, "quiet",
          `data-i="${i}" data-preset="${esc(p.id)}" aria-pressed="${p.id === row.id}" title="${label}" aria-label="${label}"`);
      }).join("")}</div>`;
    }
    function listRow(item, i) {
      const row = selected(item), presets = item.presets;
      const needsDanmaku = row.enabled && row.kind === "danmaku" && !enabled("danmaku");
      const status = !row.compatible ? "不兼容" : needsDanmaku ? "需开弹幕" :
        row.enabled ? (row.kind === "avatar" ? "在衣柜" : "已启用") : "已停用";
      const name = esc(row.name), title = presets ? "内置主题" : name;
      const editable = row.installed && row.compatible && !page.damaged;
      const clock = clockSlot(row.id, page.clock);
      const source = presets ? name : esc(row.author) + " · v" + row.version;
      const info = row.installed ? source + " · " + status : (presets ? name + " · " : "") + describe(row);
      const action = (key, label, style, extra = "") =>
        btn(key, label, style, `data-i="${i}" aria-label="${label} ${name}" ${extra}`);
      let actions = "";
      if (editable) {
        actions = btn("settings", glyph("adjust", 14) + "设置", "mk-settings",
          `data-i="${i}" aria-label="${name}设置" title="设置${name}"`);
        const switchPreset = !row.enabled && presets?.some(p => p.enabled);
        if (row.needs_grant && !row.enabled) {
          actions += action("detail", "授权", "plain");
        } else if (!row.enabled && occupied(page.active, row.kind) && !switchPreset) {
          actions += action("detail", "切换", "plain");
        } else {
          actions += action("quick-toggle", row.enabled ? "停用" : switchPreset ? "切换" : "启用",
            row.enabled ? "plain" : "mk-update", `aria-pressed="${row.enabled}"`);
        }
      } else if (!row.installed && row.compatible && !page.damaged) {
        const install = !occupied(page.active, row.kind);
        if (install && ["avatar", "theme", ...barKinds].includes(row.kind)) actions += action("detail", "预览", "quiet");
        actions += action(install ? "quick" : "detail", install ? "安装" : "安装…", install ? "mk-install" : "plain");
      } else {
        actions = action("detail", row.compatible ? "查看详情" : "不兼容", "plain");
      }
      return `<article class="mk-row" data-market-id="${esc(row.id)}">
        <button type="button" data-mk="detail" data-i="${i}" class="mk-view" title="查看${name}详情">
          ${symbol(row.kind)}
          <span><strong>${title}${row.update ? '<em>有更新</em>' : ""}</strong>${clock || `<small>${info}</small>`}</span>
        </button>
        <div class="mk-actions">${actions}</div>
        ${presetStrip(presets, row, i)}
        ${!row.installed && !presets ? `<p>${esc(row.description)}</p>` : ""}
      </article>`;
    }
    function renderList(keepPosition) {
      const top = content.scrollTop;
      const focused = keepPosition && content.contains(document.activeElement) ? document.activeElement : null;
      const focusId = focused?.closest("[data-market-id]")?.dataset.marketId;
      const rows = page.items.map(listRow).join("");
      const footer = `<p class="mk-note">${glyph("shield", 14)}<span>插件只使用列出的权限。仅手动刷新时连接 GitHub。</span></p>`;
      const issue = page.blocked ? esc(page.blocked) : `插件存档损坏，已隔离异常记录。${btn("repair", "备份并修复")}`;
      content.innerHTML = (page.damaged ? `<div class="mk-warning">${issue}</div>` : "") +
        page.warnings.map(w => `<p class="mk-warning">${esc(w)}</p>`).join("") +
        (rows || `<div class="mk-empty">${query || category !== "all" ? "没有符合条件的插件" :
          tab === "installed" ? (filter === "updates" ? "已安装的插件均为最新兼容版本" : "没有符合条件的已安装插件") : "暂无可用插件"}
          ${btn("reset", "浏览全部", "quiet")}</div>`) +
        (offset || page.total > page.items.length ? `<div class="mk-pages">
          ${btn("prev", "上一页", "quiet", offset ? "" : "disabled")}<span>${offset + 1}–${offset + page.items.length} / ${page.total}</span>
          ${btn("next", "下一页", "quiet", offset + page.items.length < page.total ? "" : "disabled")}</div>` : "") + footer;
      gallery();
      for (const chip of content.querySelectorAll("[data-preset]")) {
        const preset = page.items[chip.dataset.i].presets.find(p => p.id === chip.dataset.preset);
        global.YqkAppearance?.theme(chip.querySelector("i"), preset.settings);
      }
      content.scrollTop = keepPosition ? top : 0;
      if (focusId) {
        const i = page.items.findIndex(item => item.id === focusId || item.presets?.some(p => p.id === focusId));
        const row = content.querySelectorAll(".mk-row")[i];
        const control = Array.from(row?.querySelectorAll("[data-mk]") || [])
          .find(el => el.dataset.mk === focused.dataset.mk && el.dataset.preset === focused.dataset.preset && !el.disabled);
        (control || row?.querySelector(".mk-view") || $(".mk-search input")).focus({ preventScroll: true });
      }
      renderClock(page.clock, true);
    }
    async function list(keepPosition = false) {
      clearTimeout(queryTimer);
      const seq = ++serial;
      detail = preview = null;
      dirty = stale = false;
      draft = null;
      chrome(false);
      if (tab === "builtin") return showBuiltin();
      if (!keepPosition) content.innerHTML = '<p class="mk-meta">正在读取本机索引…</p>';
      try {
        const data = await request("list", { query, category, offset, group_themes: true, filter: tab === "all" ? "all" : filter });
        if (dead || seq !== serial) return;
        if (!Array.isArray(data?.items)) throw new Error("请在桌面版中使用插件市场");
        if (!data.items.length && offset) { offset = 0; return list(); }
        page = data;
        revision = page.revision;
        renderList(keepPosition);
        return page;
      } catch (err) {
        if (seq !== serial || dead) return;
        content.innerHTML = btn("retry", "重试");
        fail(err);
      }
    }
    function slider(key, settings) {
      const [name, min, max, step, unit] = fields[key];
      const val = Math.round(settings[key] * scale(key) * 100) / 100;
      return `<label class="mk-slider${["hue", "mine", "base"].includes(key) ? " is-hue" : ""}"><span>${name}</span>
        <input type="range" name="${key}" min="${min}" max="${max}" step="${step}" value="${val}" aria-label="${name}" aria-valuetext="${val}${unit}">
        <output>${val}${unit}</output></label>`;
    }
    // Render only one previously verified PNG at a time. Never insert image
    // markup from a package or put the whole gallery in a single IPC frame.
    async function sheet(png) {
      if (typeof png !== "string" || !png.startsWith("iVBORw0KGgo") || png.length > 54616) throw new Error();
      const image = new Image();
      image.src = "data:image/png;base64," + png;
      await image.decode();
      const rows = image.height * 2 < image.width * 5 ? 4 : 12;
      return { image, rows, w: image.width / 3, h: image.height / rows };
    }
    function frame(canvas, sprite, row = 0, col = 1) {
      const { image, w, h } = sprite;
      const ctx = canvas.getContext("2d", { willReadFrequently: true });
      canvas.width = w;
      canvas.height = h;
      const draw = (r, c) => {
        ctx.clearRect(0, 0, w, h);
        ctx.drawImage(image, w * c, h * r, w, h, 0, 0, w, h);
        return ctx.getImageData(0, 0, w, h).data.some((v, i) => (i % 4 === 3) && v);
      };
      if (!draw(row, col) && !draw(row, 1)) draw(0, 1);
    }
    async function gallery() {
      for (const node of content.querySelectorAll(".mk-row .mk-avatar")) {
        if (dead || !node.isConnected) return;
        const row = page.items[node.closest("[data-i]").dataset.i];
        try {
          const d = await request("detail", { id: row.id, version: row.version });
          if (dead || !node.isConnected || d.sha256 !== row.sha256) continue;
          const canvas = document.createElement("canvas");
          frame(canvas, await sheet(d.manifest.png));
          if (!dead && node.isConnected) node.replaceChildren(canvas);
        } catch (_) { /* Keep the inline icon if the list has changed. */ }
      }
    }
    async function showFigure(box, obj) {
      try {
        const sprite = await sheet(obj.png);
        if (dead || !box.isConnected) return;
        const canvas = box.querySelector("canvas"), select = box.querySelector("select");
        if (sprite.rows > 4) {
          const poses = ["大笑", "鼓掌", "打 Call", "比心", "爆米花", "震惊", "不敢看", "哭"];
          for (const [i, name] of poses.entries()) select.add(new Option(name, String(i + 4)));
        }
        frame(canvas, sprite);
        box.querySelector("small").textContent = `${sprite.w} × ${sprite.h} 像素 · ${sprite.rows > 4 ? "含动作" : "四向"}`;
        let seq = 0;
        const play = () => {
          const current = ++seq, row = Number(select.value);
          frame(canvas, sprite, row);
          if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
          // The same frame table as the hall itself, so the mirror tells the truth.
          const pose = YqkPixel.PLAY[row < 4 ? "walk" : YqkSprites.ACTS[row - 4]], from = performance.now(), last = row < 4 ? .9 : 2.8;
          let shown = 1;
          const step = () => {
            if (current !== seq || dead || !box.isConnected) return;
            const t = (performance.now() - from) / 1000, col = t < last ? pose(t, t * 1.05) : 1;
            if (col !== shown) frame(canvas, sprite, row, shown = col);
            if (t < last) requestAnimationFrame(step);
          };
          requestAnimationFrame(step);
        };
        select.onchange = play;
        box.querySelector("button").onclick = play;
      } catch (_) {
        if (!dead && box.isConnected) box.textContent = "无法预览这张形象图";
      }
    }
    // 与播放器用同一套绘制，安装前就能看到效果，拖动参数时同步变化。
    function previewSlot(kind) {
      if (kind === "avatar") return `<div class="mk-figure">
        <button type="button" title="试动作" aria-label="试动作"><canvas aria-hidden="true"></canvas></button>
        <div><strong>试衣镜</strong><small></small>
        <select aria-label="形象朝向与动作"><option value="0">正面</option><option value="1">向左</option><option value="2">向右</option><option value="3">背面</option></select></div>
      </div><p class="mk-costume-note">安装后可在放映厅的衣柜里换上。只有穿进房间，朋友才能看到这张形象图。</p>`;
      if (kind === "theme" && global.YqkAppearance) return `<div class="mk-tint" inert aria-hidden="true">
        <b>周五放映室</b><span class="yqk-tag accent">同步中</span>
        <p>正在播放 <span>片名</span></p>
        <i class="mk-rail"></i>
        <span class="yqk-btn sm primary">继续播放</span><span class="yqk-btn sm plain">加入片单</span><em>自己看</em>
      </div><small class="mk-tint-note">当前是${getComputedStyle(root).colorScheme === "dark" ? "深色" : "浅色"}外观下的效果，另一种外观会自动换成对应的深浅。</small>`;
      if (!barKinds.includes(kind) || !global.YqkSeekbar) return "";
      return `<div class="mk-bars">
        <div class="yqk-seek-stack" inert aria-hidden="true">
          <div class="yqk-seek-public-row"><input type="range" class="yqk-range" style="--v:68%;--buf:84%"></div>
          <div class="yqk-seek-wrap"><input type="range" class="yqk-range" style="--v:42%"></div>
        </div>
        <div class="mk-section-head"><small></small>${btn("try", "试跳转", "quiet")}</div>
      </div>`;
    }
    function paintPreview(values) {
      const card = $(".mk-tint"), box = $(".mk-bars"), kind = detail?.manifest.kind;
      if (card) global.YqkAppearance.theme(card, values);
      if (!box) return;
      if (sample?.box !== box) {
        sample?.destroy();
        sample = Object.assign(global.YqkSeekbar.sample(box), { box });
      }
      sample.paint(kind, values);
      box.querySelector("small").textContent = (kind === "wavebar" ?
        "上面是主进度，下面是房间里的个人进度。播放时起伏，暂停后平静下来，卡顿时泛红。" :
        "粗条是主进度，细条是房间里的个人进度。平时收细，靠近时展开。") + (values.tint ? "" : "颜色跟随主题。");
    }
    function tryJump() {
      if ($(".mk-bars")) sample?.jump();
    }
    function editForm(d) {
      const m = d.manifest;
      const intervals = m.kind === "break" ? `<div class="mk-intervals" role="group" aria-label="常用提醒间隔">
        ${[25, 45, 60, 90].map(n => btn("interval", n + " 分钟", "quiet",
          `data-minutes="${n}" aria-pressed="${n === d.settings.minutes}"`)).join("")}</div>` : "";
      const perms = m.permissions.map(key => `<label><input type="checkbox" value="${key}" ${d.grants.includes(key) ? "checked" : ""}>${permissions[key]}</label>`);
      const controls = m.kind === "avatar" ? "" : `<div class="mk-section"><div class="mk-section-head"><h4>插件设置</h4>${btn("defaults", "恢复默认", "quiet")}</div>
        ${intervals}
        <div class="mk-values">${Object.keys(fields).filter(key => Object.hasOwn(d.settings, key)).map(key => slider(key, d.settings)).join("")}</div>
        <div class="mk-buttons">${btn("save", "保存设置", "plain", "disabled")}</div>
      </div>`;
      return `${controls}<div class="mk-section"><h4>本机权限</h4><div class="mk-grants">${perms.join("")}</div>
        <div class="mk-buttons">${btn("grants", "保存权限", "plain", "disabled")}<small>撤销权限会停用插件</small></div>
      </div>`;
    }
    // Keep the exact number from a local package until that specific slider
    // moves. A grant-only edit must not round a third party preset to UI steps.
    function editState() {
      if (!draft) return;
      for (const el of content.querySelectorAll("[data-minutes]")) {
        el.setAttribute("aria-pressed", Number(el.dataset.minutes) === draft.minutes);
      }
      const grants = Array.from(root.querySelectorAll(".mk-grants input:checked"), el => el.value);
      const permissionsChanged = grants.length !== detail.grants.length || grants.some(k => !detail.grants.includes(k));
      const settingsChanged = Object.keys(draft).some(k => draft[k] !== detail.settings[k]);
      const save = $('[data-mk="save"]'), apply = $('[data-mk="grants"]');
      const both = settingsChanged && permissionsChanged;
      if (save) save.textContent = both ? "保存设置和权限" : "保存设置";
      apply.textContent = both ? "保存设置和权限" : "保存权限";
      if (save) save.disabled = stale || !settingsChanged;
      apply.disabled = stale || !permissionsChanged;
      dirty = permissionsChanged || settingsChanged;
      for (const el of content.querySelectorAll('.mk-release,[data-mk="toggle"],[data-mk="latest"],[data-mk="rollback"],[data-mk="uninstall"]')) {
        el.disabled = stale || dirty;
      }
      if (dirty) content.querySelector(".mk-confirm")?.remove();
      return { grants, settings: draft };
    }
    function externalEdit() {
      if (pendingLeave) cancelLeave();
      stale = true;
      editState();
      for (const el of content.querySelectorAll("button, input, select")) el.disabled = true;
      setStatus(preview ? "插件已变更，请重新核对离线包。" : "插件已变更，重新读取会放弃本页修改。", true);
      status.insertAdjacentHTML("beforeend", btn("reload", "重新读取"));
    }
    function renderDetail() {
      const d = detail, obj = d.manifest;
      const current = obj.version === d.installed, update = newer(obj.version, d.installed);
      const versions = [...d.releases];
      if (!versions.some(r => r.version === obj.version)) versions.unshift({ version: obj.version, compatible: d.compatible });
      let action = "";
      if (!d.compatible) {
        action = `<span class="mk-warning">不兼容 · 需要 API ${obj.api.min}–${obj.api.max}，当前 ${d.api}</span>`;
      } else if (d.damaged) {
        action = `<span class="mk-warning">${esc(d.blocked || "请先返回列表修复插件存档")}</span>`;
      } else if (!d.installed) {
        action = btn("install", "允许并安装", "mk-install");
      } else if (current && preview) {
        action = btn("current", "同一版本已安装，查看设置", "plain");
      } else if (current) {
        if (d.update && !preview) action += btn("latest", "查看更新 " + d.update, "mk-install");
        if (obj.kind === "avatar" && d.enabled && chooseAvatar && enabled("hall"))
          action += btn("wear","穿上","mk-install");
        if (!d.needs_grant || d.enabled) action += btn("toggle", d.enabled ? "停用" : "启用", "plain");
        else action += '<small>授予本机权限后可启用</small>';
      } else if (update) {
        action = btn("update", "更新到 " + obj.version, "mk-install");
      } else if (preview) {
        action = btn("current", "查看已装版本", "plain");
      } else if (d.previous !== obj.version) {
        action = "<small>仅供查阅</small>";
      }
      const versionList = versions.map(r => choice(r.version, "v" + r.version + (r.compatible ? "" : " · 不兼容"), obj.version)).join("");
      const label = d.installed ? `已装 v${d.installed} · ${d.enabled ? "已启用" : "已停用"}` : "尚未安装";
      const compareSettings = d.installed && (update || obj.version === d.previous);
      const configLabel = compareSettings ? (update ? "更新后" : "回退后") : "默认设置";
      const canRollback = d.previous && versions.some(r => r.version === d.previous && r.compatible);
      const direct = settingsFirst();
      const sample = previewSlot(obj.kind);
      const editor = current && !preview && !d.damaged ?
        clockSlot(obj.id, d.clock, true) + (d.compatible ? editForm(d) : "") : "";
      content.innerHTML = `<div class="mk-detail">
        ${direct ? sample + editor : ""}
        <div class="mk-intro${direct ? " mk-section" : ""}">${symbol(obj.kind)}<div><strong>${esc(obj.name)}</strong>
          <small>${esc(obj.author)} · ${titles[obj.kind]} · ${d.source === "local" || preview ? "离线包" : "市场"}</small></div></div>
        <p>${esc(obj.description)}</p>
        <div class="mk-version">${!preview && versions.length > 1 ?
          `<select class="mk-release" aria-label="查看版本">${versionList}</select>` : `<span>v${obj.version}</span>`}
          <small>${label}</small></div>
        <p class="mk-changes">${esc(obj.changes)}</p>
        ${direct ? "" : sample}
        ${!current ? compare(configLabel, compareSettings ? d.installed_settings : null, d.settings) : ""}
        ${!current ? `<p class="mk-note">${glyph("shield")}<span>所需权限<br>${describe(obj)}</span></p>` : ""}
        ${d.active_other && !d.enabled ? `<p class="mk-warning">启用后会停用「${esc(d.active_other)}」</p>` : ""}
        ${obj.kind === "avatar" && !enabled("hall") ?
          `<div class="mk-warning mk-dependency">已停用放映厅。${btn("enable-hall", "开启放映厅", "plain")}</div>` : ""}
        ${obj.kind === "danmaku" && !enabled("danmaku") ?
          `<div class="mk-warning mk-dependency">开启后，播放 B 站视频时会向该站请求弹幕。${btn("enable-danmaku", "开启内置弹幕", "plain")}</div>` : ""}
        <div class="mk-buttons">${action}${d.installed && !current && !preview ? btn("current", "已装版本", "quiet") : ""}</div>
        ${direct ? "" : editor}
        ${d.installed && !d.damaged && !preview ? `<div class="mk-section mk-buttons">
          ${canRollback ? btn("rollback", "回退到 " + d.previous) : ""}
          ${btn("uninstall", "卸载", "quiet mk-remove")}</div>` : ""}
        <details class="mk-more"><summary>包信息</summary><p>${esc(obj.id)} · API ${obj.api.min}–${obj.api.max}</p><small>SHA-256<br>${esc(d.sha256)}</small></details>
      </div>`;
      draft = $(".mk-grants") ? { ...d.settings } : null;
      if (obj.kind === "avatar") showFigure($(".mk-figure"), obj);
      dirty = stale = false;
      paintPreview(d.settings);
      renderClock(d.clock, true);
    }
    async function show(id, version, keepPosition = false, raw = null) {
      clearTimeout(queryTimer);
      const seq = ++serial, top = content.scrollTop;
      const d = raw == null ? await request("detail", { id, version }) : await request("inspect", { package: raw });
      if (dead || seq !== serial) return;
      if (!d?.manifest) throw new Error("请在桌面版中查看插件");
      revision = d.revision;
      preview = raw;
      detail = d;
      chrome(true);
      renderDetail();
      content.scrollTop = keepPosition ? top : 0;
      if (!keepPosition) {
        motion.enter(content, { x: 10 });
        $('[data-mk="back"]').focus({ preventScroll: true });
      }
    }
    async function modify(action, args, message, leave = false) {
      const id = args.id || detail?.manifest.id;
      await request(action, { id, revision, ...args });
      if (dead) return;
      if (leave || !detail) await list(true);
      else await show(id, undefined, !preview && !["install", "update", "rollback"].includes(action));
      if (!status.classList.contains("mk-error")) setStatus(message);
    }
    async function change(fn) {
      if (busy || dead) return;
      busy = true;
      clearTimeout(queryTimer);
      root.setAttribute("aria-busy", "true");
      if (draft) content.inert = true;
      setStatus();
      try { await fn(); } catch (err) {
        if (detail && (stale || err?.code === "STALE" && (dirty || preview))) externalEdit();
        else {
          fail(err);
          if (["STALE", "DAMAGED"].includes(err?.code)) await list();
        }
      } finally {
        content.inert = !!pendingLeave;
        root.removeAttribute("aria-busy");
        busy = false;
        // Inert elements cannot receive focus while the request is in progress.
        const confirm = content.querySelector(".mk-confirm");
        if (confirm && !dead && !pendingLeave) {
          confirm.scrollIntoView({ block: "nearest" });
          confirm.querySelector("button").focus({ preventScroll: true });
        } else if (confirmFocus) {
          if (!dead && confirmFocus.isConnected) confirmFocus.focus();
          confirmFocus = null;
        }
        const state = pendingState, catalog = pendingCatalog;
        pendingState = null;
        pendingCatalog = false;
        if (state) changed(state);
        if (catalog && !detail && !busy && !dead && tab !== "builtin") list(true);
      }
    }
    function changed(update) {
      if (dead || tab === "builtin") return;
      if (update?.reason === "catalog") {
        // Browsing an installed version or inspecting a local file does not
        // depend on the catalog. Installing still verifies the pinned digest.
        if (refreshing) return;
        if (busy) pendingCatalog = true;
        else if (!detail) list(true);
        return;
      }
      if (busy) {
        // A peer may revoke a grant while our detail request is in flight.
        pendingState = update || {};
        return;
      }
      if (update?.revision != null && update.revision === revision &&
          (update.issue ?? null) === ((detail || page)?.issue ?? null)) return;
      if (dirty || preview) return externalEdit();
      if (detail) change(() => show(detail.manifest.id, undefined, true));
      else list(true);
    }
    async function refreshCatalog(button) {
      if (busy || dead || refreshing || detail || tab === "builtin") return;
      refreshing = button.disabled = true;
      button.setAttribute("aria-busy", "true");
      setStatus("正在从 GitHub 刷新，可继续使用本地插件…");
      const ticket = notice;
      try {
        const res = await request("refresh");
        if (dead || detail || tab === "builtin") return;
        if (busy) pendingCatalog = true;
        else {
          if (notice === ticket) {
            setStatus(`索引已刷新，共 ${res.count} 个插件`);
          }
          await list(true);
        }
      } catch (err) {
        if (!dead && !busy && !detail && tab !== "builtin" && notice === ticket) fail(err);
      } finally {
        refreshing = button.disabled = false;
        button.removeAttribute("aria-busy");
      }
    }
    async function importFile(file) {
      if (!/\.json$/i.test(file.name)) throw new Error("请选取插件 JSON 文件");
      if (!(file.size > 0 && file.size <= 58 * 1024)) throw new Error("插件包最大 8 KiB，形象包最大 58 KiB");
      let data;
      try { data = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer()); }
      catch (_) { throw new Error("请选取 UTF-8 编码的 JSON 文件"); }
      if (file.size > 8192) {
        let kind;
        try { kind = JSON.parse(data)?.kind; } catch (_) { /* The bridge rechecks the original text. */ }
        if (kind !== "avatar") throw new Error("普通插件包最大 8 KiB");
        if (new TextEncoder().encode(JSON.stringify(data)).length > 62 * 1024)
          throw new Error("形象包过大，请精简空白或重新打包");
      }
      if (!dead) await show(null, null, false, data);
    }
    function selectTab(next) {
      const order = Array.from(root.querySelectorAll(".mk-nav [data-tab]"), el => el.dataset.tab);
      const side = Math.sign(order.indexOf(next) - order.indexOf(tab));
      tab = next;
      selectedTheme = null;
      query = $('input[type="search"]').value = "";
      category = $(".mk-category").value = "all";
      filter = $(".mk-filter").value = "installed";
      offset = 0;
      const loading = list();
      if (side) motion.enter(content, { x: side * 10 });
      return loading;
    }
    async function back() {
      const loading = list();
      motion.enter(content, { x: -10 });
      await loading;
      if (lastFocus && !dead) {
        content.inert = false;
        const row = $(`[data-market-id="${lastFocus.id}"]`);
        (row?.querySelector(`[data-mk="${lastFocus.action}"]`) || row?.querySelector(".mk-view"))?.focus();
      }
    }
    function requestBack() {
      // Prompt before change() clears the current status, which can contain
      // the only way to reload a draft invalidated by the other window.
      if (!guardLeave(back)) change(back);
    }
    async function click(target) {
      const action = target.dataset.mk, obj = detail?.manifest;
      const row = selected(page?.items[target.dataset.i]);
      switch (action) {
        case "tab": return selectTab(target.dataset.tab);
        case "reset": return selectTab("all");
        case "reset-clock":
          detail.clock = await request("reset_clock", { id: obj.id, revision });
          renderClock(detail.clock);
          setStatus("已从本次休息后重新计时");
          return;
        case "enable-hall":
          await togglePlugin("hall", true);
          if (enabled("hall")) {
            if (!dirty) renderDetail();
            else $(".mk-dependency")?.remove();
            setStatus("已开启放映厅");
          }
          return;
        case "enable-danmaku":
          await togglePlugin("danmaku", true);
          if (enabled("danmaku")) {
            $(".mk-dependency")?.remove();
            setStatus("已开启内置弹幕");
          }
          return;
        case "discard": return finishLeave(false);
        case "save-leave": return finishLeave(true);
        case "prev": offset = Math.max(0, offset - page.page_size); return list();
        case "next": offset += page.items.length; return list();
        case "retry": return list();
        case "reload":
          try { await show(obj.id, undefined, true, preview); }
          catch (err) {
            if (err?.code !== "NOT_FOUND") throw err;
            await list();
          }
          return;
        case "import": return $('input[type="file"]').click();
        case "preset":
          selectedTheme = target.dataset.preset;
          renderList(true);
          $(`[data-preset="${selectedTheme}"]`)?.focus({ preventScroll: true });
          return;
        case "settings":
        case "detail": {
          lastFocus = { id: row.id, action };
          await show(row.id);
          const input = $(".mk-values input");
          if (action === "settings" && input) {
            const form = input.closest(".mk-section");
            if (form.getBoundingClientRect().bottom > content.getBoundingClientRect().bottom) {
              form.scrollIntoView({ block: "start" });
            }
            input.focus({ preventScroll: true });
          }
          return;
        }
        case "interval": {
          const input = $('.mk-values [name="minutes"]');
          input.value = target.dataset.minutes;
          input.dispatchEvent(new Event("input", { bubbles: true }));
          return;
        }
        case "latest": return show(obj.id, detail.update);
        case "current": return show(obj.id);
        case "quick": return modify("install", { id: row.id, version: row.version,
          grants: row.permissions, sha256: row.sha256 }, row.kind === "avatar" ? "已加入衣柜，在放映厅换上" : "已安装并启用");
        case "quick-toggle":
          await modify("toggle", { id: row.id, enabled: !row.enabled }, row.enabled ? "已停用" : "已启用");
          $(`[data-market-id="${row.id}"] [data-mk="quick-toggle"]`)?.focus({ preventScroll: true });
          return;
        case "install":
        case "update": {
          const args = { version: obj.version, sha256: detail.sha256 };
          if (action === "install") args.grants = obj.permissions;
          if (preview) args.package = preview;
          const installed = obj.kind === "avatar" ? "已加入衣柜，在放映厅换上" : "已安装并启用";
          return modify(action, args, action === "install" ? installed : "版本已更新");
        }
        case "toggle": return modify("toggle", { enabled: !detail.enabled }, detail.enabled ? "已停用" : "已启用");
        case "defaults":
          draft = { ...obj.defaults };
          for (const el of root.querySelectorAll(".mk-values input")) {
            const val = Math.round(draft[el.name] * scale(el.name) * 100) / 100;
            el.value = val;
            el.nextElementSibling.value = val + fields[el.name][4];
            el.setAttribute("aria-valuetext", el.nextElementSibling.value);
          }
          paintPreview(draft);
          editState();
          return;
        case "save":
        case "grants": {
          const edits = editState();
          if (stale || !dirty) return;
          return modify("configure", edits, edits.grants.length < obj.permissions.length ?
            "已保存，插件权限不足，已停用" : "设置和权限已保存在本机");
        }
        case "wear":
        case "repair":
        case "uninstall":
        case "rollback": {
          const label = { wear: "穿上「" + esc(obj?.name || "") + "」后，开启房间放映厅时会与同房成员分享这张图。", repair: "保留原始备份，跳过不可读的插件记录", uninstall: "卸载会移除本插件的设置和回退版本",
                          rollback: "将恢复上一版本和当时的设置，已撤销的权限不会恢复。" }[action];
          target.parentElement.querySelector(".mk-confirm")?.remove();
          const box = document.createElement("div");
          box.className = "mk-confirm";
          box.dataset.source = action;
          const diff = action === "rollback" ? compare("回退到 " + detail.previous, detail.installed_settings, detail.previous_settings) : "";
          box.innerHTML = `<span>${label}</span>${diff}${btn("cancel", "取消", "quiet")}${btn("confirm-" + action, "确认", "plain")}`;
          target.parentElement.append(box);
          box.scrollIntoView({block:"nearest"});
          return;
        }
        case "cancel": {
          const box = target.closest(".mk-confirm");
          confirmFocus = box.parentElement.querySelector(`[data-mk="${box.dataset.source}"]`);
          box.remove();
          return;
        }
        case "confirm-wear":
          if (obj?.kind === "avatar" && detail.enabled && chooseAvatar && enabled("hall")
              && await chooseAvatar(obj.id,revision)) {
            target.closest(".mk-confirm")?.remove();
            setStatus("已穿上「" + obj.name + "」。播放时按 H 进入放映厅");
          }
          return;
        case "confirm-uninstall": return modify("uninstall", {}, "已卸载", true);
        case "confirm-repair": return modify("repair", { confirm: true }, "已备份并修复", true);
        case "confirm-rollback": return modify("rollback", {}, "已回退到上一版本");
      }
    }
    // Consume files inside this drawer. They must never reach window.drop or
    // a room. The same read-only inspection is used by the system file picker.
    function dragPackage(e) {
      if (!Array.from(e.dataTransfer?.types || []).includes("Files")) return;
      e.preventDefault();
      e.stopPropagation();
      const allowed = !dead && !busy && !detail && tab !== "builtin";
      root.classList.toggle("is-importing", allowed && e.type !== "drop");
      if (e.type === "drop") {
        if (!allowed) return;
        const files = e.dataTransfer.files;
        if (files.length !== 1) return setStatus("每次请拖入一个插件 JSON 文件", true);
        const file = files[0];
        change(() => importFile(file));
      } else e.dataTransfer.dropEffect = allowed ? "copy" : "none";
    }
    for (const name of ["dragenter", "dragover", "drop"]) root.addEventListener(name, dragPackage);
    root.addEventListener("dragleave", e => {
      if (!root.contains(e.relatedTarget)) root.classList.remove("is-importing");
    });
    root.addEventListener("click", e => {
      const target = e.target.closest("[data-mk]");
      if (target?.dataset.mk === "refresh") return refreshCatalog(target);
      if (target?.dataset.mk === "back") return requestBack();
      if (target?.dataset.mk === "keep-edit") return cancelLeave();
      if (target?.dataset.mk === "try") return tryJump();
      if (target && !target.disabled) change(() => click(target));
    });
    root.addEventListener("change", e => {
      const el = e.target;
      if (el.type === "file") {
        const file = el.files[0];
        el.value = "";
        if (file) change(() => importFile(file));
      } else if (el.matches(".mk-release")) change(() => show(detail.manifest.id, el.value));
      else if (el.matches(".mk-category, .mk-filter")) {
        category = $(".mk-category").value;
        filter = $(".mk-filter").value;
        offset = 0;
        list();
      } else if (el.name === "trail") tryJump();
    });
    function searchChanged(el, composing) {
      if (dead || detail || tab === "builtin") return;
      query = el.value;
      offset = 0;
      ++serial;
      clearTimeout(queryTimer);
      if (!composing) queryTimer = setTimeout(list, 120);
    }
    root.addEventListener("input", e => {
      const el = e.target;
      if (el.type === "search") {
        searchChanged(el, e.isComposing);
      } else if (draft && el.type === "range" && el.closest(".mk-values")) {
        draft[el.name] = Number(el.value) / scale(el.name);
        el.nextElementSibling.value = el.value + fields[el.name][4];
        el.setAttribute("aria-valuetext", el.nextElementSibling.value);
        paintPreview(draft);
        editState();
      } else if (el.type === "checkbox" && el.closest(".mk-grants")) {
        editState();
      }
    });
    root.addEventListener("compositionend", e => {
      if (e.target.type === "search") searchChanged(e.target, false);
    });
    if (focusId) change(() => show(focusId));
    else list();
    return {
      clockTick,
      guardLeave,
      key(e) {
        if (dead || e.altKey || e.shiftKey || e.metaKey || e.isComposing) return false;
        const search = $(".mk-search input");
        if (e.key === "Escape" && pendingLeave) {
          cancelLeave();
        } else if (e.key === "Escape" && $(".mk-confirm")) {
          change(() => click($('.mk-confirm [data-mk="cancel"]')));
        } else if (e.ctrlKey && e.key.toLowerCase() === "s" && detail && draft) {
          if (dirty && !stale && !pendingLeave) change(() => click($('[data-mk="save"]') || $('[data-mk="grants"]')));
        } else if (e.ctrlKey && e.key.toLowerCase() === "f" && !detail && tab !== "builtin") {
          search.focus();
          search.select();
        } else if (e.key === "Enter" && e.target === search) {
          change(async () => {
            const data = await list();
            if (!dead && data?.items.length) await click($(".mk-view"));
          });
        } else if (e.key === "Escape" && detail) {
          requestBack();
        } else if (e.key === "Escape" && query) {
          search.value = "";
          search.dispatchEvent(new Event("input", { bubbles: true }));
          search.focus();
        } else return false;
        e.preventDefault();
        return true;
      },
      changed,
      builtinsChanged() {
        if (tab === "builtin" && !detail) return showBuiltin();
        if (hasHall !== enabled("hall")) {
          hasHall = enabled("hall");
          if (detail?.manifest.kind === "avatar" && !dirty && !stale) {
            const top = content.scrollTop;
            renderDetail();
            content.scrollTop = top;
          }
        }
        if (hasDanmaku !== enabled("danmaku")) {
          hasDanmaku = enabled("danmaku");
          if (!detail && page) renderList(true);
          else if (detail?.manifest.kind === "danmaku" && !dirty && !stale) {
            const top = content.scrollTop;
            renderDetail();
            content.scrollTop = top;
          }
        }
      },
      destroy() { dead = true; ++serial; clearTimeout(queryTimer); sample?.destroy(); }
    };
  }
  global.YqkMarket = { mount };
})(window);
