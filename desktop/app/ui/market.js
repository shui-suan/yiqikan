/* Built-in marketplace UI. Only the local bridge knows installed packages.
 * All metadata is displayed as text. No external images, scripts or URLs. */
(function (global) {
  "use strict";
  const titles = { break: "健康", danmaku: "弹幕", seekbar: "进度条", wavebar: "进度条", theme: "主题", audio: "音效", subtitle: "字幕", video: "画面", avatar: "形象" };
  const permissions = {
    "playback.clock": "累计本机观看时长", "ui.notice": "显示休息提醒", "danmaku.style": "调整本机弹幕样式",
    "audio.filter": "调整本机播放的声音", "subtitle.style": "调整本机字幕样式", "ui.seekbar": "更换本机进度条外观", "ui.theme": "更换本机界面配色",
    "hall.avatar": "添加到放映厅衣柜", "video.color": "调整本机播放的画面颜色"
  };
  const fields = {
    minutes: ["提醒间隔", 1, 180, 1, "分钟"], size: ["字号", 20, 80, 1, ""],
    area: ["显示区域", 10, 100, 1, "%"], duration: ["滚动时长", 4, 20, .5, "秒"],
    opacity: ["不透明度", 10, 100, 1, "%"],
    hue: ["主色", 0, 360, 1, "°"], mine: ["个人色", 0, 360, 1, "°"],
    tint: ["配色强度", 0, 100, 1, "%"], height: ["展开高度", 4, 10, .5, "像素"],
    sway: ["起伏幅度", 0, 100, 1, "%"], speed: ["流动速度", .2, 2.5, .1, "倍"], tangle: ["缭乱程度", 0, 100, 1, "%"],
    slant: ["斜切角度", 0, 45, 1, "°"], trail: ["残影时长", 0, 1.5, .05, "秒"],
    compression: ["压低突响", 0, 100, 1, "%"], voice: ["人声", -4, 4, .5, " dB"], bass: ["低音", -6, 6, .5, " dB"], ceiling: ["最响到", -12, 0, .5, " dB"],
    outline: ["描边粗细", 0, 5, .1, ""], position: ["上下位置", 75, 100, 1, "%"], background: ["黑底浓度", 0, 100, 1, "%"],
    brightness: ["明暗", -30, 30, 1, ""], contrast: ["对比", -30, 30, 1, ""], saturation: ["鲜艳", -30, 30, 1, ""], gamma: ["暗处细节", -30, 30, 1, ""],
    vivid: ["鲜艳程度", 0, 100, 1, "%"], base: ["底色", 0, 360, 1, "°"], wash: ["底色浓度", 0, 100, 1, "%"]
  };
  const LIMITS = { subtitle: { size: [24, 72] } };          // 同名参数，不同类型的范围不一样
  const paths = {
    audio: '<path d="M4 10v4m4-8v12m4-15v18m4-14v10m4-7v4"/>',
    video: '<rect x="2.5" y="4.5" width="19" height="15" rx="3"/><path d="M2.5 16l5-5 4 4 3-3 7 5"/><circle cx="15.5" cy="9" r="1.4"/>',
    subtitle: '<rect x="2.5" y="4.5" width="19" height="15" rx="3"/><path d="M6.5 15.5h6m2.5 0h2.5M6.5 12h2.5m2.5 0h6"/>',
    break: '<path d="M4 9h13v5a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5Zm13 1h1.5a3 3 0 1 1 0 6H17M3 22h16M7 6V3m4 3V2m4 4V3"/>',
    danmaku: '<rect x="2.5" y="4" width="19" height="16" rx="4"/><path d="M6 9h6m3 0h3M6 13h2m3 0h7M6 16h8"/>',
    seekbar: '<path d="M6 5h15l-3 6H3Zm8 0-3 6M5 15.5h11L14.2 19H3.3Z"/>',
    wavebar: '<path d="M2.5 12c3.2-8 6.3-8 9.5 0s6.3 8 9.5 0"/><path d="M2.5 12c3.2 8 6.3 8 9.5 0s6.3-8 9.5 0"/>',
    theme: '<path d="M12 3a9 9 0 1 0 0 18c1.8 0 2.2-1.2 1.6-2.4-.7-1.4.2-2.9 1.9-2.9H18a3 3 0 0 0 3-3C21 7 17 3 12 3Z"/><path d="M7.5 11.5h.01M10 7.5h.01M15 7.5h.01"/>',
    avatar: '<path d="M4 10 3 3l6 3a12 12 0 0 1 6 0l6-3-1 7c4 7-2 11-8 11S0 17 4 10Z"/><path d="M8 12v2m8-2v2m-5 2h2"/>',
    refresh: '<path d="M20 11a8 8 0 1 0-1 5M20 5v6h-6"/>',
    import: '<path d="M13.5 3H6.5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2V9Zm0 0v6h6M12 12.5v5M9.5 15h5"/>',
    search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
    back: '<path d="m10 5-7 7 7 7M3 12h17"/>',
    check: '<path d="m4 12 5 5L20 6"/>',
    adjust: '<path d="M3 7h4m6 0h8M3 17h9m6 0h3"/><circle cx="10" cy="7" r="3"/><circle cx="15" cy="17" r="3"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    more: '<path d="M5.5 12h.01M12 12h.01M18.5 12h.01" stroke-width="2.6"/>',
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
  // 按用途分三页。外观的每个位置同时只用一款，两种进度条共用一个位置。形象可以装很多套。
  const VIEWS = [["appearance", "外观"], ["avatars", "形象"], ["features", "功能"]];
  const SHELVES = [["theme", "主题", "默认配色"], ["seekbar", "进度条", "默认样式"], ["video", "画面", "原画"], ["subtitle", "字幕", "默认样式"], ["danmaku", "弹幕", "默认样式"], ["audio", "音效", "原声"]];
  const FILTERS = [["all", "全部"], ["installed", "已安装"], ["updates", "有更新"]];
  const FEW = 7;                                           // 一个位置先摆几款，再多就收起来
  const barKinds = ["seekbar", "wavebar"];
  const slotOf = kind => kind === "wavebar" ? "seekbar" : kind;
  const viewOf = kind => kind === "avatar" ? "avatars" : kind === "break" ? "features" : "appearance";
  const HINT = "yqk.market.view";                          // 从衣柜来的，直接翻到形象那一页
  let lastView = "appearance";                             // 关掉再打开，还在原来那一页
  const symbol = kind => `<span class="mk-symbol mk-${kind}">${glyph(kind, 21)}</span>`;
  const btn = (action, label, classes = "plain", extra = "") =>
    `<button type="button" class="yqk-btn sm ${classes}" data-mk="${action}" ${extra}>${label}</button>`;
  const choice = (key, label, selected) =>
    `<option value="${key}"${key === selected ? " selected" : ""}>${label}</option>`;
  const describe = obj => obj.permissions.map(k => permissions[k]).join(" · ");
  // 按百分比显示的，多数存的是 0 到 1，字幕位置直接存百分数。
  const scale = key => fields[key][4] === "%" && key !== "position" ? 100 : 1;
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
  // 声音画成一排频段：左边低音，中间人声，右边高音。压得越狠越齐，虚线是最响能到哪。只是示意，不是测量。
  const BANDS = [.6, .8, .7, .5, .4, .54, .76, .62, .46, .32, .44, .28, .2, .24];
  function spectrum(v) {
    const roof = 1 + v.ceiling / 12 * .5;
    return `<span class="mk-roof" style="bottom:${(roof * 100).toFixed(1)}%"></span>` + BANDS.map((h, i) => {
      const lift = i < 4 ? v.bass / 6 * .34 : i < 9 ? v.voice / 4 * .26 : 0, x = .46 + (h - .46) * (1 - .72 * v.compression) + lift;
      return `<i${lift > 0 ? ' class="up"' : ""} style="height:${(Math.max(.07, Math.min(x, roof)) * 100).toFixed(1)}%"></i>`;
    }).join("");
  }
  // 字幕按画面高度的比例画，和 mpv 一样以 720 行为准。grow 是小样里放大几倍，不然看不清。
  function caption(el, v, high, grow = 1) {
    const at = n => (n / 720 * high * grow).toFixed(2) + "px";
    el.style.setProperty("--cap-size", at(v.size));
    el.style.setProperty("--cap-line", at(v.outline * 2));
    el.style.setProperty("--cap-up", ((100 - v.position) / 100 * high + 34 / 720 * high).toFixed(1) + "px");
    el.style.setProperty("--cap-back", v.background);
  }
  const RAW = { compression: 0, voice: 0, bass: 0, ceiling: 0 }, PLAIN = { size: 38, outline: 1.65, position: 100, background: 0 };
  const minutes = s => Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");

  function mount(root, { client, esc, builtin, enabled, togglePlugin, chooseAvatar, wearing, closeIcon, focusId, parts = null, lacks = () => "" }) {
    const views = parts ? [...VIEWS, ["parts", "组件"]] : VIEWS;      // 宿主管得了组件才有这一页
    let partsView = null, view = hinted(views) || (views.some(([key]) => key === lastView) ? lastView : "appearance"), filter = "all", query = "";
    let offset = 0, page, detail, preview, revision, busy = false, dead = false;
    let queryTimer, serial = 0, lastFocus, dirty = false, stale = false, draft, sample;
    let items = new Map(), picked = {}, room = 24;         // 这一页的全部条目、各位置点了还没装的那款、形象先摆多少
    const opened = new Set(), live = new Map();            // 展开的位置、会动的样张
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
      <button type="button" data-mk="find" class="yqk-btn quiet icon sm" title="搜索全部插件（Ctrl+F）" aria-label="搜索全部插件">${glyph("search")}</button>
      <button type="button" data-mk="import" class="yqk-btn quiet sm" title="导入本地 .yqk.json 插件" aria-label="离线导入">${glyph("import", 14)}<span>离线导入</span></button>
      <input type="file" accept=".json,application/json" hidden>
      <button type="button" data-mk="refresh" class="yqk-btn quiet icon sm" title="从 GitHub 刷新市场索引" aria-label="从 GitHub 刷新市场索引">${glyph("refresh")}</button>
      <button type="button" class="yqk-btn quiet icon sm" data-act="drawer-close" aria-label="关闭">${closeIcon}</button>
    </div>
    <div class="mk-nav" role="group" aria-label="插件分类">
      ${views.map(([key, name]) => btn("tab", name, "quiet", `data-tab="${key}"`)).join("")}
    </div>
    <div class="mk-jump" role="group" aria-label="跳到" hidden>
      ${SHELVES.map(([slot, title]) => btn("jump", title, "quiet", `data-slot="${slot}"`)).join("")}
    </div>
    <div class="mk-filters" hidden>
      <label class="mk-search">${glyph("search", 15)}<input type="search" aria-label="搜索插件或作者" aria-keyshortcuts="Control+F" maxlength="128" placeholder="搜索插件或作者"></label>
      ${btn("unfind", "取消", "quiet")}
      <div class="mk-chips" role="group" aria-label="筛选">${FILTERS.map(([key, name]) =>
        btn("filter", `${name}<small></small>`, "quiet", `data-filter="${key}"`)).join("")}</div>
    </div>
    <div class="mk-status" role="status" aria-live="polite" hidden></div>
    <div class="mk-leave" role="group" aria-label="未保存的修改" hidden>
      <span>插件设置有未保存的修改</span>
      ${btn("keep-edit", "继续编辑", "plain")}
      ${btn("discard", "放弃修改", "quiet mk-remove")}
      ${btn("save-leave", "保存并离开", "mk-install")}
    </div>
    <div class="mk-content"></div>`;
    const content = $(".mk-content"), status = $(".mk-status"), jumps = $(".mk-jump");
    const prompt = $(".mk-leave");
    let notice = 0, fade;
    // 浮在底边，不挤动列表。做成了的消息过一会儿自己收起，出错的留着。
    const setStatus = (msg = "", error = false, brief = false) => {
      if (dead) return;
      ++notice;
      clearTimeout(fade);
      status.textContent = msg;
      status.hidden = !msg;
      status.classList.toggle("mk-error", error);
      if (brief) fade = setTimeout(setStatus, 2600);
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
      $(".mk-nav").hidden = subpage || view === "search";
      $(".mk-filters").hidden = subpage || view !== "search";
      jumps.hidden = subpage || view !== "appearance";
      $('[data-mk="back"]').hidden = !subpage;
      $('[data-mk="find"]').hidden = subpage || view === "search";
      $('[data-mk="refresh"]').hidden = $('[data-mk="import"]').hidden = subpage || view === "parts";
      $("h3").textContent = !subpage ? "插件市场" : preview ? "确认离线包" :
        settingsFirst() ? detail.manifest.name : "插件详情";
      motion.swap($(".mk-nav"), () => root.querySelectorAll("[data-tab]").forEach(el =>
        el.setAttribute("aria-pressed", el.dataset.tab === view)), subpage);
    }
    // 自带的模块由主界面给出。只是开关变了就地改，滑块才会滑过去，焦点也不丢。
    function renderNative() {
      const box = $(".mk-native"), html = builtin();
      if (!box || box.childElementCount && html === nativeKey) return;
      nativeKey = html;
      const fresh = document.createElement("template");
      fresh.innerHTML = html;
      const was = [...box.querySelectorAll(".yqk-switch")], now = [...fresh.content.querySelectorAll(".yqk-switch")];
      if (!was.length || was.length !== now.length || was.some((el, i) => el.dataset.id !== now[i].dataset.id)) return void box.replaceChildren(fresh.content);
      was.forEach((el, i) => {
        el.setAttribute("aria-pressed", now[i].getAttribute("aria-pressed"));
        el.firstElementChild.className = now[i].firstElementChild.className;
      });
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
        const previous = (detail || page)?.clock;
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
    // ---------------------------------------------------------------- 三页和搜索
    // 服务端每次给 12 条。按页取齐再排，正在用的那款才不会落在后面看不见。
    async function pull(args, most = 264) {
      const rows = [];
      let data, at = 0;
      do {
        data = await request("list", { group_themes: true, ...args, offset: at });
        if (!Array.isArray(data?.items)) throw new Error("请在桌面版中使用插件市场");
        at += data.items.length;
        rows.push(...data.items.flatMap(item => item.presets ? item.presets.map(row => ({ ...row, bundled: true })) : item));
      } while (data.items.length && at < data.total && rows.length < most);
      return { ...data, items: rows, rest: Math.max(0, data.total - at) };
    }
    const reads = {
      // 旧后端不认识音效和字幕，那两组就不摆。
      appearance: () => Promise.all(SHELVES.map(([slot]) => pull({ section: "appearance", category: slot, settings: true }).catch(err => {
        if (err?.code === "BAD_REQUEST" && ["audio", "subtitle", "video"].includes(slot)) return null;
        throw err;
      }))),
      avatars: () => Promise.all([pull({ section: "avatars", filter: "installed", thumbnails: true }), pull({ section: "avatars", thumbnails: true }, room)]),
      features: () => Promise.all([pull({ section: "features" })]),
      search: () => Promise.all([request("list", { query, filter, offset, thumbnails: true })])
    };
    const nameOf = (row, says) => `data-id="${esc(row.id)}" aria-label="${esc(row.name)}，${says}" title="${esc(row.name)} · ${says}"`;
    const group = (title, note, body, more = "", slot = "") => `<section class="mk-shelf" aria-label="${title}"${slot ? ` data-shelf="${slot}"` : ""}>
      <div class="mk-section-head"><h4>${title}</h4><small>${note}</small>${more}</div>${body}</section>`;

    // 外观：一个位置一组，每格画的就是它真正的样子。点一下就换，没装的先在下面说明白再装。
    const looks = {
      theme: '<span class="mk-look mk-scheme" aria-hidden="true"><i></i><i></i><i></i></span>',
      seekbar: '<span class="mk-look mk-track" inert aria-hidden="true"><span class="yqk-seek-stack"><input type="range" class="yqk-range" style="--v:62%;--buf:84%"></span></span>',
      danmaku: '<span class="mk-look mk-film" aria-hidden="true"><b>前方高能</b><b>哈哈哈哈哈</b><b>来了来了</b></span>',
      subtitle: '<span class="mk-look mk-film mk-caption" aria-hidden="true"><b>那颗星星真亮</b></span>',
      audio: '<span class="mk-look mk-eq" aria-hidden="true"></span>',
      video: '<span class="mk-look mk-tone" aria-hidden="true"><i></i></span>'
    };
    function card(slot, row) {
      const state = !row.compatible ? "bad" : row.enabled ? "on" : !row.installed ? "new" : row.needs_grant ? "grant" : "off";
      const says = { bad: "不兼容", on: "正在用", new: "未安装", grant: "需要授权", off: "已安装" }[state] + (row.update ? "，有更新" : "");
      return `<div class="mk-card is-${slot}" data-market-id="${esc(row.id)}" data-keep="${esc(row.id + "@" + row.sha256)}" data-state="${state}"
          data-picked="${picked[slot] === row.id}" data-update="${!!row.update}">${looks[slot]}
        <button type="button" class="mk-pick" data-mk="pick" aria-pressed="${row.enabled}" ${nameOf(row, says)}><strong>${esc(row.name)}</strong></button>
        <span class="mk-flag" aria-hidden="true">${glyph("check", 11)}${glyph("plus", 11)}</span>
        <button type="button" class="mk-about" data-mk="detail" ${nameOf(row, "详情")}>${glyph("more", 14)}</button>
      </div>`;
    }
    function shelves() {
      return SHELVES.map(([slot, title, none], n) => {
        if (!page.parts[n]) return "";
        const rows = page.parts[n].items.slice().sort((a, b) => b.compatible - a.compatible || !!b.bundled - !!a.bundled || (a.bundled ? 0 : a.id < b.id ? -1 : 1));
        const now = rows.find(row => row.enabled), offered = rows.find(row => row.id === picked[slot] && !row.installed);
        const shown = opened.has(slot) ? rows : rows.filter((row, i) => i < FEW || row.installed || row === offered);
        const plain = `<div class="mk-card is-${slot} is-plain" data-keep="plain-${slot}" data-plain="${slot}" data-state="${now ? "off" : "on"}">${slot === "seekbar" ? '<span class="mk-look mk-track" aria-hidden="true"><i></i></span>' : looks[slot]}
          <button type="button" class="mk-pick" data-mk="plain" data-slot="${slot}" aria-pressed="${!now}" aria-label="${title}用默认的" title="换回${none}"><strong>${({ audio: "原声", video: "原画" })[slot] || "默认"}</strong></button>
          <span class="mk-flag" aria-hidden="true">${glyph("check", 11)}</span></div>`;
        const tune = now && !page.damaged ? btn("settings", glyph("adjust", 14) + "调整", "quiet mk-tune", `data-id="${esc(now.id)}" aria-label="调整${esc(now.name)}"`) : "";
        return group(title, now ? esc(now.name) : none, `<div class="mk-cards" role="group" aria-label="选择${title}">${plain}${shown.map(row => card(slot, row)).join("")}</div>` +
          (opened.has(slot) || rows.length > shown.length ? btn("expand", opened.has(slot) ? "收起" : `展开全部 ${rows.length} 款`, "quiet mk-expand", `data-slot="${slot}"`) : "") + (offered ? offer(offered) : "") +
          (now && lacks(slot) ? `<p class="mk-warning mk-dependency">现在用的是 ${lacks(slot)}，这套换回 mpv 后才生效。</p>` : now && slot === "danmaku" && !enabled("danmaku") ? `<p class="mk-warning mk-dependency">内置弹幕关着，这套样式先不生效。${btn("enable-danmaku", "开启内置弹幕", "plain")}</p>` : ""), tune, slot);
      }).join("");
    }
    const offer = row => `<div class="mk-offer" data-market-id="${esc(row.id)}"><p>${esc(row.description)}</p>
      <div class="mk-buttons"><small>${glyph("shield", 13)}${describe(row)}</small>
        ${btn("detail", "详情", "quiet", `data-id="${esc(row.id)}"`)}${btn("quick", "安装并使用", "mk-install", `data-id="${esc(row.id)}"`)}</div></div>`;

    // 形象：一格一套，点开是试衣镜。
    const face = row => /^iVBORw0KGgo[\w+/]+=*$/.test(row.thumbnail || "") ? `<img alt="" src="data:image/png;base64,${row.thumbnail}">` : glyph("avatar", 28);
    function tile(row, worn) {
      const state = !row.compatible ? "bad" : !row.installed ? "new" : !row.enabled ? "off" : worn === row.id ? "worn" : "on";
      const says = { bad: "不兼容", new: "未安装", off: row.needs_grant ? "需要授权" : "已停用", worn: "正在穿", on: "在衣柜里" }[state] + (row.update ? "，有更新" : "");
      return `<button type="button" class="mk-tile" data-mk="detail" data-market-id="${esc(row.id)}" data-keep="${esc(row.id + "@" + row.sha256)}" data-state="${state}" data-update="${!!row.update}"
        ${nameOf(row, says)}><span class="mk-face">${face(row)}</span><strong>${esc(row.name)}</strong></button>`;
    }
    function wardrobe() {
      const mine = page.parts[0].items, have = new Set(mine.map(row => row.id)), rest = page.parts[1].items.filter(row => !have.has(row.id));
      const worn = wearing?.() || "", limit = page.capacity?.avatars?.limit, tiles = rows => `<div class="mk-tiles">${rows.map(row => tile(row, worn)).join("")}</div>`;
      return group("衣柜里", mine.length ? mine.length + (limit ? " / " + limit : "") + " 套" : "",
          mine.length ? tiles(mine) : '<p class="mk-meta">还没有形象。点下面的头像看它动起来，喜欢就加进衣柜。</p>') +
        (rest.length ? group("还能加", "点开试动作", tiles(rest) + (page.parts[1].rest ? btn("more", "再看一些", "quiet mk-expand") : "")) : "") +
        (hasHall ? '<p class="mk-meta">播放时按 H 入座，点播控栏的沙发还能自己捏一个。</p>' : `<p class="mk-warning mk-dependency">放映厅关着，形象先用不上。${btn("enable-hall", "开启放映厅", "plain")}</p>`);
    }

    // 功能：自带的和装上的都是开关。
    function features() {
      const rows = page.parts[0].items;
      return group("自带", "随播放器提供", '<div class="mk-native" data-keep="native"></div>') +
        (rows.length ? group("扩展", "", rows.map(listRow).join("")) : "");
    }
    const flip = row => `<button type="button" class="yqk-switch" data-mk="quick-toggle" aria-pressed="${row.enabled}" ${nameOf(row, row.enabled ? "已启用" : "已停用")}>
      <span class="yqk-toggle${row.enabled ? " yes" : ""}"><i></i></span></button>`;
    function listRow(row) {
      const id = `data-id="${esc(row.id)}"`, name = esc(row.name), ready = row.installed && row.compatible && !page.damaged, slot = viewOf(row.kind) === "appearance";
      const state = !row.compatible ? "不兼容" : !row.installed ? "未安装" : row.needs_grant && !row.enabled ? "需要授权" : !row.enabled ? "已停用" :
        lacks(row.kind) ? "换回 mpv 后生效" : row.kind === "danmaku" && !enabled("danmaku") ? "需开弹幕" : row.kind === "avatar" ? "在衣柜" : slot ? "正在用" : "已启用";
      const clock = clockSlot(row.id, page.clock);
      const info = view === "search" ? titles[row.kind] + " · " + state : row.installed ? state + " · v" + row.version : describe(row);
      let actions;
      if (ready) {
        actions = row.kind === "avatar" ? "" : btn("settings", glyph("adjust", 15), "quiet icon mk-tune", `${id} aria-label="${name}设置" title="设置"`);
        if (row.needs_grant && !row.enabled) actions += btn("detail", "授权", "plain", `${id} aria-label="授权${name}"`);
        else if (view === "features") actions += flip(row);
        else actions += btn("quick-toggle", row.enabled ? "停用" : slot ? "使用" : "启用", row.enabled ? "plain" : "mk-update", `${id} aria-pressed="${row.enabled}" aria-label="${row.enabled ? "停用" : slot ? "使用" : "启用"}${name}"`);
      } else if (!row.installed && row.compatible && !page.damaged) actions = btn("quick", "安装", "mk-install", `${id} aria-label="安装${name}"`);
      else actions = btn("detail", "查看", "plain", `${id} aria-label="查看${name}"`);
      return `<article class="mk-row" data-market-id="${esc(row.id)}">
        <button type="button" class="mk-view" data-mk="detail" ${id} title="查看${name}详情">
          ${row.kind === "avatar" && row.thumbnail ? `<span class="mk-symbol mk-face">${face(row)}</span>` : symbol(row.kind)}
          <span><strong>${name}${row.update ? '<em>有更新</em>' : ""}</strong>${clock || `<small>${info}</small>`}</span>
        </button>
        <div class="mk-actions">${actions}</div>
        ${row.installed ? "" : `<p>${esc(row.description)}</p>`}
      </article>`;
    }
    function results() {
      const from = page.offset || 0;
      return (page.items.map(listRow).join("") || `<div class="mk-empty">${query ? "没有找到「" + esc(query) + "」" :
          filter === "updates" ? "装上的插件都是最新的" : filter === "installed" ? "还没有安装插件" : "暂无可用插件"}
          ${query || filter !== "all" ? btn("reset", "看全部", "quiet") : ""}</div>`) +
        (from || page.total > page.items.length ? `<div class="mk-pages">
          ${btn("prev", "上一页", "quiet", from ? "" : "disabled")}<span>${from + 1}–${from + page.items.length} / ${page.total}</span>
          ${btn("next", "下一页", "quiet", from + page.items.length < page.total ? "" : "disabled")}</div>` : "");
    }

    /** 换内容时，没变的格子留着原来那张：样子不用重画，开关会滑过去，焦点也还在。 */
    function repaint(html) {
      const fresh = document.createElement("template"), focused = content.contains(document.activeElement) ? document.activeElement : null;
      const at = focused && { mk: focused.dataset.mk, id: focused.dataset.id, slot: focused.dataset.slot };
      const kept = new Map(Array.from(content.querySelectorAll("[data-keep]"), el => [el.dataset.keep, el]));
      fresh.innerHTML = html;
      for (const el of fresh.content.querySelectorAll("[data-keep]")) {
        const old = kept.get(el.dataset.keep);
        if (!old || old.className.split(" ")[0] !== el.className.split(" ")[0]) continue;
        const copy = (from, to) => { for (const { name, value } of from.attributes) if (/^(data-(state|picked|update)|aria-.+|title)$/.test(name)) to.setAttribute(name, value); };
        copy(el, old);
        if (el.querySelector(".mk-pick")) copy(el.querySelector(".mk-pick"), old.querySelector(".mk-pick"));
        el.replaceWith(old);
      }
      content.replaceChildren(fresh.content);
      if (!focused || document.activeElement === focused) return;
      const same = Array.from(content.querySelectorAll("button:not(:disabled)")).filter(el => el.dataset.id === at.id && el.dataset.slot === at.slot);
      (focused.isConnected ? focused : same.find(el => el.dataset.mk === at.mk) || at.id && same[0] || $('[data-mk="find"]'))?.focus({ preventScroll: true });
    }
    // 主题的颜色列表里就有，进度条和弹幕要各问一次参数。
    async function dress() {
      const seq = serial;
      for (const [node, sample] of live) if (!node.isConnected) { sample.destroy(); live.delete(node); }
      for (const img of content.querySelectorAll(".mk-face img")) img.decode().then(() => crisp(img, img.naturalWidth, img.naturalHeight), () => img.replaceWith(symbolNode("avatar")));
      for (const [slot, draw] of [["audio", node => drawEq(node, RAW)], ["subtitle", node => caption(node, PLAIN, 44, 3.1)], ["video", node => tone(node, {})]]) {
        const node = content.querySelector(`[data-plain="${slot}"]:not([data-look])`);
        if (node) { node.dataset.look = "plain"; draw(node); }
      }
      for (const node of content.querySelectorAll(".mk-card[data-market-id]")) {
        const row = items.get(node.dataset.marketId);
        let settings = row.settings;
        try { settings ||= (await request("detail", { id: row.id, version: row.version }))?.settings; } catch (_) { continue; }
        if (dead || seq !== serial) return;
        const key = JSON.stringify(settings);
        if (!settings || !node.isConnected || node.dataset.look === key) continue;
        node.dataset.look = key;
        if (row.kind === "theme") global.YqkAppearance?.theme(node, settings);
        else if (row.kind === "audio") drawEq(node, settings);
        else if (row.kind === "subtitle") caption(node, settings, 44, 3.1);
        else if (row.kind === "video") tone(node, settings);
        else if (row.kind === "danmaku") {
          node.style.setProperty("--dm-size", settings.size);
          node.style.setProperty("--dm-opacity", settings.opacity);
          node.dataset.rows = Math.max(1, Math.min(3, Math.round(settings.area * 180 / settings.size)));      // 那块地方放得下几行
        }
        else if (global.YqkSeekbar) {
          if (!live.has(node)) live.set(node, global.YqkSeekbar.sample(node, true));
          live.get(node).paint(row.kind, settings);
        }
      }
    }
    // 画面调色用样式滤镜照着比划一下，暗处细节只能近似，真正的颜色以影片为准
    const tone = (node, { brightness = 0, contrast = 0, saturation = 0, gamma = 0 }) => node.style.setProperty("--tone", `brightness(${1 + brightness / 100 + gamma / 160}) contrast(${1 + contrast / 100 - gamma / 400}) saturate(${1 + saturation / 60})`);
    const drawEq = (node, v) => { node.querySelector(".mk-eq").innerHTML = spectrum(v); };
    const symbolNode = kind => { const box = document.createElement("template"); box.innerHTML = glyph(kind, 28); return box.content; };
    // 像素图按屏幕像素的整数倍放，点才一样大。
    function crisp(el, w, h) {
      const k = global.devicePixelRatio || 1, n = Math.max(1, Math.floor(el.parentElement.clientHeight * k / Math.max(w, h) + .04));
      el.style.width = w * n / k + "px";
      el.style.height = h * n / k + "px";
    }
    // 外观页组多了要往下翻，上面那排小标签点一下跳过去，翻到哪组哪个亮。
    // 靠底的组翻不到顶上，所以刚点的一直亮着，自己再翻才重新认。
    let aim = "";
    function follow() {
      if (jumps.hidden) return;
      const all = [...content.querySelectorAll("[data-shelf]")], top = content.getBoundingClientRect().top + 16;
      const end = content.scrollTop > 0 && content.scrollTop + content.clientHeight >= content.scrollHeight - 2;
      const now = aim || (end ? all.at(-1) : all.filter(el => el.getBoundingClientRect().top <= top).at(-1) || all[0])?.dataset.shelf;
      for (const el of jumps.children) {
        const on = String(el.dataset.slot === now);
        if (el.getAttribute("aria-current") !== on) el.setAttribute("aria-current", on);
      }
    }
    content.addEventListener("scroll", follow, { passive: true });
    for (const kind of ["wheel", "pointerdown", "keydown"]) content.addEventListener(kind, () => { aim = ""; }, { passive: true });
    function renderPage(keepPosition) {
      const top = content.scrollTop;
      items = new Map(page.parts.flatMap(part => part ? part.items : []).map(row => [row.id, row]));
      const issue = page.blocked ? esc(page.blocked) : `插件存档损坏，已隔离异常记录。${btn("repair", "备份并修复")}`;
      repaint((page.damaged ? `<div class="mk-warning">${issue}</div>` : "") +
        page.warnings.map(w => `<p class="mk-warning">${esc(w)}</p>`).join("") +
        { appearance: shelves, avatars: wardrobe, features, search: results }[view]() +
        `<p class="mk-note">${glyph("shield", 14)}<span>插件只使用列出的权限。仅手动刷新时连接 GitHub。</span></p>`);
      renderNative();
      const all = Object.values(page.sections || {}), sum = key => all.reduce((n, part) => n + part[key], 0);
      for (const el of root.querySelectorAll("[data-tab]")) el.dataset.update = !!page.sections?.[el.dataset.tab]?.updates;
      for (const el of root.querySelectorAll("[data-filter]")) {
        el.setAttribute("aria-pressed", el.dataset.filter === filter);
        el.querySelector("small").textContent = all.length ? sum({ all: "total", installed: "installed", updates: "updates" }[el.dataset.filter]) : "";
      }
      content.scrollTop = keepPosition ? top : 0;
      if (view === "appearance") SHELVES.forEach((_, n) => { jumps.children[n].hidden = !page.parts[n]; });
      if (!keepPosition) aim = "";
      follow();
      dress();
      renderClock(page.clock, true);
    }
    async function list(keepPosition = false) {
      clearTimeout(queryTimer);
      const seq = ++serial;
      detail = preview = null;
      dirty = stale = false;
      draft = null;
      chrome(false);
      partsView?.destroy();
      partsView = null;
      if (view === "parts") {                               // 组件不归插件桥管，播放器没连上也打得开
        partsView = parts.mount(content);
        return;
      }
      const slow = setTimeout(() => { if (seq === serial && !keepPosition) content.innerHTML = '<p class="mk-meta">正在读取本机索引…</p>'; }, 160);
      try {
        let parts;
        // 几次查询中间另一扇窗改了东西，就整页再取一遍，别把两个版本拼在一起。
        for (let n = 0; n < 3; ++n) {
          parts = await reads[view]();
          if (dead || seq !== serial) return;
          if (parts.every(part => !part || part.revision === parts[0]?.revision)) break;
        }
        if (!Array.isArray(parts[0]?.items)) throw new Error("请在桌面版中使用插件市场");
        if (view === "search" && !parts[0].items.length && offset) { offset = 0; return list(); }
        page = { ...parts[0], parts };
        revision = page.revision;
        renderPage(keepPosition);
        return page;
      } catch (err) {
        if (seq !== serial || dead) return;
        content.innerHTML = btn("retry", "重试");
        fail(err);
      } finally { clearTimeout(slow); }
    }
    function slider(key, settings, kind) {
      const [name, low, high, step, unit] = fields[key], [min, max] = LIMITS[kind]?.[key] || [low, high];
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
        crisp(canvas, sprite.w, sprite.h);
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
        <div><strong>试衣镜</strong><small></small><select aria-label="形象朝向与动作"><option value="0">正面</option><option value="1">向左</option><option value="2">向右</option><option value="3">背面</option></select>
        <small>点它再演一遍</small></div>
      </div>`;
      if (kind === "theme" && global.YqkAppearance) return `<div class="mk-tint" inert aria-hidden="true">
        <b>周五放映室</b><span class="yqk-tag accent">同步中</span>
        <p>正在播放 <span>片名</span></p>
        <i class="mk-rail"></i>
        <span class="yqk-btn sm primary">继续播放</span><span class="yqk-btn sm plain">加入片单</span><em>自己看</em>
      </div><small class="mk-tint-note">当前是${getComputedStyle(root).colorScheme === "dark" ? "深色" : "浅色"}外观下的效果，另一种外观会自动换成对应的深浅。</small>`;
      if (kind === "audio") return `<div class="mk-sound" aria-hidden="true"><div class="mk-eq"></div><div class="mk-eq-names"><span>低音</span><span>人声</span><span>高音</span></div></div>
        <small class="mk-tint-note">示意图，虚线是最响能到哪。只改这台电脑播放的声音，朋友听到的不变，系统音量也不动。</small>`;
      if (kind === "subtitle") return `<div class="mk-screen mk-caption" aria-hidden="true"><b>那颗星星真亮。<br>旁边的人也看见了吗？</b></div>
        <small class="mk-tint-note">画面下半截的样子，大小按比例。只改普通文字字幕，自带样式的字幕、图形字幕和弹幕保持原样。同时显示双语字幕时先不生效。</small>`;
      if (kind === "video") return `<div class="mk-tones" aria-hidden="true"><span class="mk-tone"><i></i><b>原画</b></span><span class="mk-tone is-new"><i></i><b>调过</b></span></div>
        <small class="mk-tint-note">示意图，真正的颜色以影片为准。只改这台电脑的画面，朋友看到的不变，弹幕和播控栏的亮度也不动。</small>`;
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
      const eq = $(".mk-sound .mk-eq"), screen = $(".mk-screen");
      if (eq) eq.innerHTML = spectrum(values);
      if ($(".mk-tone.is-new")) tone($(".mk-tone.is-new"), values);
      if (screen) caption(screen, values, (screen.clientHeight || 166) * 1.6);      // 只摆画面下面一大半，字才看得清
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
        <div class="mk-values">${Object.keys(fields).filter(key => Object.hasOwn(d.settings, key)).map(key => slider(key, d.settings, m.kind)).join("")}</div>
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
        action = d.can_activate ? btn("activate", viewOf(obj.kind) === "appearance" ? "允许并使用" : obj.kind === "avatar" ? "允许并放进衣柜" : "允许并启用", "mk-install") : btn("install", "允许并安装", "mk-install");
      } else if (current && preview) {
        action = btn("current", "同一版本已安装，查看设置", "plain");
      } else if (current) {
        if (d.update && !preview) action += btn("latest", "查看更新 " + d.update, "mk-install");
        if (obj.kind === "avatar" && d.enabled && chooseAvatar && enabled("hall"))
          action += btn("wear","穿上","mk-install");
        if (!d.needs_grant || d.enabled) action += btn("toggle", d.enabled ? "停用" : viewOf(obj.kind) === "appearance" ? "使用" : "启用", d.enabled ? "plain" : "mk-install");
        else action += d.can_activate ? btn("activate", viewOf(obj.kind) === "appearance" ? "允许并使用" : "允许并启用", "mk-install") : '<small>授予本机权限后可启用</small>';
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
      const direct = settingsFirst(), figure = obj.kind === "avatar";      // 形象先看样子，再看说明
      const sample = previewSlot(obj.kind);
      const editor = current && !preview && !d.damaged ?
        clockSlot(obj.id, d.clock, true) + (d.compatible ? editForm(d) : "") : "";
      content.innerHTML = `<div class="mk-detail">
        ${direct || figure ? sample : ""}${direct ? editor : ""}
        <div class="mk-intro${direct ? " mk-section" : ""}">${figure ? "" : symbol(obj.kind)}<div><strong>${esc(obj.name)}</strong>
          <small>${esc(obj.author)} · ${titles[obj.kind]} · ${d.source === "local" || preview ? "离线包" : "市场"}</small></div></div>
        <p>${esc(obj.description)}</p>
        <div class="mk-version">${!preview && versions.length > 1 ?
          `<select class="mk-release" aria-label="查看版本">${versionList}</select>` : `<span>v${obj.version}</span>`}
          <small>${label}</small></div>
        <p class="mk-changes">${esc(obj.changes)}</p>
        ${figure ? '<p class="mk-costume-note">安装后可在放映厅的衣柜里换上。只有穿进房间，朋友才能看到这张形象图。</p>' : ""}
        ${direct || figure ? "" : sample}
        ${!current ? compare(configLabel, compareSettings ? d.installed_settings : null, d.settings) : ""}
        ${!current || d.can_activate && d.needs_grant && !d.enabled ? `<p class="mk-note">${glyph("shield")}<span>所需权限<br>${describe(obj)}</span></p>` : ""}
        ${d.active_other && !d.enabled ? `<p class="mk-warning">使用后会换下「${esc(d.active_other)}」</p>` : ""}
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
      partsView?.destroy();
      partsView = null;
      chrome(true);
      renderDetail();
      content.scrollTop = keepPosition ? top : 0;
      if (!keepPosition) {
        motion.enter(content, { x: 10 });
        $('[data-mk="back"]').focus({ preventScroll: true });
      }
      if (!page && raw == null) view = viewOf(d.manifest.kind);      // 直接打开某个插件的，返回时到它那一页
    }
    async function modify(action, args, message, leave = false) {
      const id = args.id || detail?.manifest.id;
      await request(action, { id, revision, ...args });
      if (dead) return;
      if (leave || !detail) await list(true);
      else await show(id, undefined, !preview && !["install", "activate", "update", "rollback"].includes(action));
      if (!status.classList.contains("mk-error")) setStatus(message, false, true);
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
        if (catalog && !detail && !busy && !dead) list(true);
      }
    }
    function changed(update) {
      if (dead || partsView) return;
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
      if (busy || dead || refreshing || detail) return;
      refreshing = button.disabled = true;
      button.setAttribute("aria-busy", "true");
      setStatus("正在从 GitHub 刷新，可继续使用本地插件…");
      const ticket = notice;
      try {
        const res = await request("refresh");
        if (dead || detail) return;
        if (busy) pendingCatalog = true;
        else {
          if (notice === ticket) {
            setStatus(`索引已刷新，共 ${res.count} 个插件`, false, true);
          }
          await list(true);
        }
      } catch (err) {
        if (!dead && !busy && !detail && notice === ticket) fail(err);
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
      const order = views.map(([key]) => key), side = Math.sign(order.indexOf(next) - order.indexOf(view));
      view = next;
      if (next !== "search") lastView = next;
      query = $('input[type="search"]').value = "";
      filter = "all";
      offset = 0;
      picked = {};
      const loading = list();
      if (side && next !== "search") motion.enter(content, { x: side * 10 });
      return loading;
    }
    async function back() {
      const loading = list();
      motion.enter(content, { x: -10 });
      await loading;
      if (!lastFocus || dead) return;
      content.inert = false;
      content.scrollTop = lastFocus.top;
      const same = [...content.querySelectorAll("[data-id]")].filter(el => el.dataset.id === lastFocus.id);
      (same.find(el => el.dataset.mk === lastFocus.action) || same[0])?.focus();
    }
    function requestBack() {
      // Prompt before change() clears the current status, which can contain
      // the only way to reload a draft invalidated by the other window.
      if (!guardLeave(back)) change(back);
    }
    async function click(target) {
      const action = target.dataset.mk, obj = detail?.manifest;
      const row = items.get(target.dataset.id), slot = target.dataset.slot || row && slotOf(row.kind);
      switch (action) {
        case "tab": return selectTab(target.dataset.tab);
        case "find":
          await selectTab("search");
          confirmFocus = $(".mk-search input");
          return;
        case "unfind":
          await selectTab(lastView);
          confirmFocus = $('[data-mk="find"]');
          return;
        case "filter":
          filter = target.dataset.filter;
          offset = 0;
          return list();
        case "reset": return selectTab("search");
        case "jump": {
          const shelf = content.querySelector(`[data-shelf="${slot}"]`);
          if (!shelf) return;
          aim = slot;
          shelf.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
          if (target.matches(":focus-visible")) shelf.querySelector(".mk-pick")?.focus({ preventScroll: true });     // 键盘按下去的，焦点跟着进那一组
          return follow();
        }
        case "expand":
          if (!opened.delete(slot)) opened.add(slot);
          renderPage(true);
          $(`[data-mk="expand"][data-slot="${slot}"]`)?.scrollIntoView({ block: "nearest" });
          return;
        case "more":
          room += 24;
          return list(true);
        case "plain": {
          const now = [...items.values()].find(r => r.enabled && slotOf(r.kind) === slot);
          picked[slot] = null;
          return now ? modify("toggle", { id: now.id, enabled: false }, "已换回" + (({ audio: "原声", video: "原画" })[slot] || "默认")) : renderPage(true);
        }
        case "pick":
          if (row.installed && row.compatible && !row.needs_grant && !page.damaged) {
            picked[slot] = null;
            return row.enabled ? renderPage(true) : modify("toggle", { id: row.id, enabled: true }, `已换成「${row.name}」`);
          }
          if (!row.installed && row.compatible && !page.damaged) {
            picked[slot] = row.id;
            renderPage(true);
            $(".mk-offer")?.scrollIntoView({ block: "nearest" });
            return;
          }
          lastFocus = { id: row.id, action, top: content.scrollTop };
          return show(row.id);
        case "reset-clock":
          detail.clock = await request("reset_clock", { id: obj.id, revision });
          renderClock(detail.clock);
          setStatus("已从本次休息后重新计时", false, true);
          return;
        case "enable-hall":
          await togglePlugin("hall", true);
          if (enabled("hall")) {
            if (detail && !dirty) renderDetail();
            else $(".mk-dependency")?.remove();
            setStatus("已开启放映厅", false, true);
          }
          return;
        case "enable-danmaku":
          await togglePlugin("danmaku", true);
          if (enabled("danmaku")) {
            $(".mk-dependency")?.remove();
            setStatus("已开启内置弹幕", false, true);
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
        case "settings":
        case "detail": {
          lastFocus = { id: row.id, action, top: content.scrollTop };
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
        case "quick":
          picked[slot] = null;
          return modify("install", { id: row.id, version: row.version, grants: row.permissions, sha256: row.sha256 },
            row.kind === "avatar" ? "已加入衣柜，在放映厅换上" : viewOf(row.kind) === "appearance" ? `已安装，正在用「${row.name}」` : "已安装并启用");
        case "quick-toggle":
          return modify("toggle", { id: row.id, enabled: !row.enabled }, `「${row.name}」${row.enabled ? "已停用" : "已启用"}`);
        case "install":
        case "activate":                                   // 权限刚在这一页写明白了，点一下就装好并用上
        case "update": {
          const args = { version: obj.version, sha256: detail.sha256 };
          if (action !== "update") args.grants = obj.permissions;
          if (preview) {
            args.package = preview;
            view = lastView = viewOf(obj.kind);            // 导入的装好以后，返回就到它那一页
          }
          const installed = obj.kind === "avatar" ? "已加入衣柜，在放映厅换上" : "已安装并启用";
          return modify(action, args, action === "update" ? "版本已更新" : installed);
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
            setStatus("已穿上「" + obj.name + "」。播放时按 H 进入放映厅", false, true);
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
      const allowed = !dead && !busy && !detail;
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
      else if (el.name === "trail") tryJump();
    });
    function searchChanged(el, composing) {
      if (dead || detail || view !== "search") return;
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
    // 另一扇窗换了衣服，或者从衣柜点「去市场」。正在改设置时不打断。
    function outside(e) {
      if (dead || detail || busy) return;
      if (e.key === HINT && e.newValue) selectTab(hinted(views) || view);
      else if (e.key === "yqk.closet.v1" && view === "avatars") list(true);
    }
    global.addEventListener("storage", outside);
    if (focusId) change(() => show(focusId));
    else list();
    return {
      clockTick,
      guardLeave,
      key(e) {
        if (dead || e.altKey || e.shiftKey || e.metaKey || e.isComposing) return false;
        const search = $(".mk-search input"), cell = !e.ctrlKey && /^Arrow/.test(e.key) && e.target.closest?.(".mk-pick, .mk-tile");
        if (cell && root.contains(cell)) {                 // 方向键在格子之间走
          const all = [...cell.closest(".mk-cards, .mk-tiles").querySelectorAll(".mk-pick, .mk-tile")], wide = all.filter(el => el.getBoundingClientRect().top === all[0].getBoundingClientRect().top).length;
          const to = all[all.indexOf(cell) + { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -wide, ArrowDown: wide }[e.key]];
          if (!to) return false;
          to.focus();
          e.preventDefault();
          return true;
        }
        if (e.key === "Escape" && partsView?.back()) {
          // 正问着要不要装，先收起那一句
        } else if (e.key === "Escape" && pendingLeave) {
          cancelLeave();
        } else if (e.key === "Escape" && $(".mk-confirm")) {
          change(() => click($('.mk-confirm [data-mk="cancel"]')));
        } else if (e.ctrlKey && e.key.toLowerCase() === "s" && detail && draft) {
          if (dirty && !stale && !pendingLeave) change(() => click($('[data-mk="save"]') || $('[data-mk="grants"]')));
        } else if (e.ctrlKey && e.key.toLowerCase() === "f" && !detail) {
          if (view === "search") { search.focus(); search.select(); }
          else change(() => click($('[data-mk="find"]')));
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
        } else if (e.key === "Escape" && view === "search") {
          change(() => click($('[data-mk="unfind"]')));
        } else return false;
        e.preventDefault();
        return true;
      },
      changed,
      builtinsChanged() {
        if (partsView) return void (hasHall = enabled("hall"), hasDanmaku = enabled("danmaku"));
        if (!detail) renderNative();
        if (hasHall !== enabled("hall")) {
          hasHall = enabled("hall");
          if (!detail && page) renderPage(true);
          else if (detail?.manifest.kind === "avatar" && !dirty && !stale) {
            const top = content.scrollTop;
            renderDetail();
            content.scrollTop = top;
          }
        }
        if (hasDanmaku !== enabled("danmaku")) {
          hasDanmaku = enabled("danmaku");
          if (!detail && page) renderPage(true);
          else if (detail?.manifest.kind === "danmaku" && !dirty && !stale) {
            const top = content.scrollTop;
            renderDetail();
            content.scrollTop = top;
          }
        }
      },
      destroy() {
        dead = true;
        ++serial;
        clearTimeout(queryTimer);
        clearTimeout(fade);
        global.removeEventListener("storage", outside);
        partsView?.destroy();
        for (const one of [sample, ...live.values()]) one?.destroy();
      }
    };
  }
  function hinted(views) {
    try {
      const at = localStorage.getItem(HINT);
      if (at) localStorage.removeItem(HINT);
      return views.some(([key]) => key === at) && at;
    } catch (_) { return ""; }
  }
  global.YqkMarket = { mount, open: view => { try { localStorage.setItem(HINT, view); } catch (_) { /* 只是翻到哪一页，记不下来也不要紧 */ } } };
})(window);
