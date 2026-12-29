// 浏览器拖一张 B 站卡片会同时给出封面、预览流、主页和具体分 P。
// 仅解析这一次拖放里的链接，不访问网页、读取剪贴板或猜测视频编号。
(function (global) {
  "use strict";
  const imageName = /\.(?:jpe?g|png|gif|webp|avif|bmp|svg)(?:@.*)?$/i;
  const biliHost = /(^|\.)bilibili\.com$/i;
  const mediaUrl = text => /^https?:\/\/[^\s]+$/i.test(text) && URL.canParse(text);

  function biliVideo(text) {
    if (!mediaUrl(text)) return null;
    const u = new URL(text);
    if (!biliHost.test(u.hostname) || u.username || u.password) return null;
    const params = new URLSearchParams(u.search.replace(/&amp;/gi, "&"));
    const match = /^\/video\/(BV[\da-z]{10}|av\d+)(?:\/(?:index_(\d+)\.html|p(\d+)))?\/?$/i.exec(u.pathname);
    let id = match?.[1];
    if ((u.hostname === "player.bilibili.com" && u.pathname === "/player.html") || u.pathname.startsWith("/list/")) {
      const bv = params.get("bvid"), aid = params.get("aid");
      if (/^BV[\da-z]{10}$/i.test(bv)) id = bv;
      else if (/^\d+$/.test(aid)) id = "av" + aid;
    }
    if (!id) return null;
    id = /^bv/i.test(id) ? "BV" + id.slice(2) : id.toLowerCase();
    const raw = params.get("p") ?? params.get("page") ?? match?.[2] ?? match?.[3];
    const part = /^\d+$/.test(raw) && Number.isSafeInteger(+raw) && +raw > 0 ? +raw : null;
    const base = "https://www.bilibili.com/video/" + id + "/";
    return { base, part, url: part > 1 ? base + "?p=" + part : base };
  }

  function readDropLink(data) {
    let cover = false, preview = false, first = "", video = null, fallback = "";
    function consider(raw) {
      let url = raw.trim();
      if (url.startsWith("//")) url = "https:" + url;
      if (!mediaUrl(url)) return;
      const { hostname, pathname } = new URL(url);
      if (imageName.test(pathname) || (/(^|\.)hdslb\.com$/i.test(hostname) && pathname.startsWith("/bfs/"))) {
        cover = true;
        return;
      }
      if (/(^|\.)(?:bilivideo\.(?:cn|com)|bilivideo\.net|hdslb\.com)$/i.test(hostname) ||
          (biliHost.test(hostname) && /^\/(?:preview|x\/player|x\/web-interface)(?:\/|$)/i.test(pathname))) {
        preview = true;
        return;
      }
      // 一旦确定主链接，只允许同一个 BV/av 补上缺失的分 P。不能用推荐卡替换原片，
      // 也不能改写其他网站的签名参数、转义或顺序。
      const item = biliVideo(url);
      if (video) {
        if (!video.part && item?.part && item.base === video.base) video = item;
        return;
      }
      if (first) return;
      if (item) video = item;
      else if (biliHost.test(hostname) && !/^\/bangumi\/play\/(?:ep|ss)\d+/i.test(pathname)) fallback ||= url;
      else first = url;
    }
    for (const type of ["text/uri-list", "text/x-moz-url", "text/plain"]) {
      const text = data.getData(type);
      if (!text || text.length > 256 * 1024) continue;
      const lines = text.split(/\r\n?|\n/);
      for (let i = 0; i < lines.length; i += type === "text/x-moz-url" ? 2 : 1) consider(lines[i]);
      if (type === "text/plain") {
        const match = text.trim().match(/\s(https?:\/\/(?:(?:www\.|m\.)?bilibili\.com\/(?:video|bangumi\/play)|b23\.tv)\/\S+)$/i);
        if (match) consider(match[1]);
      }
    }
    if (first) return { url: first };
    // 只在惰性模板里读锚点，不插入页面，不加载图片、视频或执行脚本。
    const html = data.getData("text/html");
    if (!video?.part && html && html.length <= 256 * 1024) {
      const template = document.createElement("template");
      template.innerHTML = html;
      for (const anchor of template.content.querySelectorAll("a[href]")) {
        let href = anchor.getAttribute("href").trim();
        if (/^\/video\/(?:BV[\da-z]{10}|av\d+)(?:[/?#]|$)/i.test(href)) href = "https://www.bilibili.com" + href;
        else if (video && /^\?(?:p|page)=\d+(?:[&#]|$)/.test(href)) href = video.base + href;
        consider(href);
        if (first || video?.part) break;
      }
      cover ||= !!template.content.querySelector("img");
    }
    return { url: video?.url || first || (!preview && fallback), cover, preview };
  }

  /** 像不像一段分享文案：不是单独一个网址，里面夹着链接，或者写着一个 BV 号。认不认得出由本机后端说了算，这里不取。 */
  // Only choose the request here. The local bridge is the only URL parser for a batch.
  function multiple(text) {
    let count = 0;
    for (const word of text.split(/[\s"'<>“”‘’【】《》「」『』，。！？（）、；：…]|[,;](?=https?:\/\/|BV[\da-z]{10}\b|b23\.tv\/)/i)) {
      if (/https?:\/\/|(?:^|[^\w./@%=&?-])(?:(?:b23\.tv|(?:www\.|m\.)?(?:bilibili\.com|youtu\.be|youtube\.com|twitch\.tv))\/|BV[\da-z]{10}(?!\w))/i.test(word.replace(/^\(?\d{1,3}[.):]/, "")) && ++count > 1) return true;
    }
    return false;
  }
  const shared = text => !/^YQK\d-/i.test(text) && (multiple(text) || text.length <= 8192 && !mediaUrl(text) &&
    /https?:\/\/|(?:^|[^\w.@-])(?:b23\.tv|(?:www\.|m\.)?(?:bilibili\.com|youtu\.be|youtube\.com|twitch\.tv))\/|(?:^|[^\w./@\\%=&?])BV[\da-z]{10}(?!\w)/i.test(text));

  const previews = new WeakMap();
  function showBatch(input, preview) { previews.get(input)?.(preview); }
  function batch(input, client, say, preview) {
    const { token, room_session, items, duplicates, skipped, can_share } = preview;
    const form = input.form;
    input.value = "";
    input.dispatchEvent(new Event("input", { bubbles: true }));
    const panel = document.createElement("section");
    panel.className = "link-batch";
    panel.innerHTML = '<div class="links-head"><strong></strong><button type="button" class="yqk-btn quiet sm"></button></div>' +
      '<div class="links-list" role="group" aria-label="可加入的链接"></div>' +
      '<div class="yqk-drawer-note"></div><div class="yqk-drawer-foot">' +
      '<button type="button" class="yqk-btn primary sm wide" data-links="personal">加入我的片单</button>' +
      '<button type="button" class="yqk-btn plain sm wide" data-links="room">加入房间</button></div>';
    const list = panel.querySelector(".links-list"), all = panel.querySelector(".links-head button");
    const buttons = panel.querySelectorAll("[data-links]"), room = buttons[1];
    const roomHere = room_session && form.querySelector('[data-act="url-room"]');
    room.hidden = !roomHere;
    const parts = ["仅加入片单，不会播放。"];
    if (roomHere) parts.push(can_share ? "选「加入房间」会分享勾选的网址。" : "当前仅房主可批量分享。");
    if (duplicates) parts.push("已合并 " + duplicates + " 条重复。");
    if (skipped) parts.push("已跳过 " + skipped + " 条不支持的链接。");
    panel.querySelector(".yqk-drawer-note").textContent = parts.join("");
    const checks = items.map(it => {
      const row = document.createElement("label");
      const checkbox = document.createElement("input"), info = document.createElement("span");
      checkbox.type = "checkbox"; checkbox.checked = true;
      const url = new URL(it.url), blocked = it.short ? "短链 · 播放时展开" : !it.trusted ? "播放前需确认" : "";
      const path = document.createElement("b"), meta = document.createElement("small");
      path.textContent = url.searchParams.get("v") || url.pathname.replace(/^\/(?:(?:video|bangumi\/play|videos)\/)?/, "").replace(/\/$/, "") +
        (url.searchParams.has("p") ? " · P" + url.searchParams.get("p") : "");
      path.title = it.url;
      meta.textContent = [url.hostname.replace(/^www\./, ""), it.start_pos ? "从 " + it.start_pos + " 秒起" : "", blocked].filter(Boolean).join(" · ");
      info.append(path, meta); row.append(checkbox, info); list.append(row);
      return checkbox;
    });
    const selected = () => items.filter((_, i) => checks[i].checked).map(it => it.index);
    let busy = false, stale = false;
    function paint() {
      const count = selected().length;
      panel.querySelector("strong").textContent = "已选 " + count + " / " + items.length + " 条链接";
      all.textContent = count === items.length ? "清空" : "全选";
      all.disabled = input.readOnly = busy;
      checks.forEach(c => { c.disabled = busy; });
      buttons.forEach(b => { b.disabled = busy || !count || stale || b === room && !can_share; });
    }
    all.onclick = () => { const on = selected().length !== items.length; checks.forEach(c => { c.checked = on; }); paint(); };
    list.onchange = paint;
    for (const button of buttons) button.onclick = async () => {
      if (busy || button.disabled) return;
      const target = button.dataset.links, indices = selected();
      busy = true; paint(); say("正在加入…");
      try {
        const result = await client.request("link.add", { token, indices, target, ...(target === "room" ? { room_session } : {}) });
        if (!panel.isConnected) return;
        say(target === "room" ? "已向房间提交 " + indices.length + " 条链接" :
          result.added ? "我的片单新增 " + result.added + " 条" : "所选链接已在我的片单中");
        checks.forEach(c => { c.checked = false; });
      } catch (err) {
        stale = err?.code === "STALE_LIST" || err?.code === "STALE_ROOM";
        if (panel.isConnected) say(stale ? "预览或房间已变化，请重新粘贴" : err?.message || "未能加入片单", true);
      } finally { busy = false; paint(); }
    };
    form.append(panel);
    paint();
  }

  /** 让一个链接框也收整段文案。粘贴时就把网址取出来写回框里，照旧要人确认。
   * on() 宿主认不认，say(字, 是不是没成) 在框边说一声。返回的函数在提交前叫：给出网址，取不出来给空的。
   */
  function accept(input, { client, on, say }) {
    let turn = 0;
    const list = input.id === "yqk-url-input";
    if (list) {
      input.placeholder = "粘贴网址、BV 号或多条链接（最多 50 条）";
      previews.set(input, result => batch(input, client, say, result));
    }
    async function take(raw = input.value) {
      const text = raw.trim();
      if (!on() || !shared(text)) return text;
      const mine = ++turn, was = input.value;
      say("正在取出链接…");
      try {
        if (list && multiple(text)) {
          if (text.length > 16384) throw new Error("分享文案过长，请分批粘贴");
          const result = await client.request("link.preview", { text });
          if (mine === turn && input.value === was && input.isConnected) showBatch(input, result);
          return "";
        }
        const { url } = await client.request("link.extract", { text });
        if (mine !== turn || input.value !== was) return "";                       // 等的时候又改过，不去盖掉
        input.value = url;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        say("已经从文案里取出链接");
        return url;
      } catch (err) {
        if (mine === turn) say(err?.message || "没有认出链接，请单独粘贴网址", true);
        return "";
      }
    }
    input.addEventListener("input", () => {
      ++turn;
      if (list) input.form.querySelector(".link-batch")?.remove();
      say("");
    });
    input.addEventListener("paste", e => {
      const raw = e.clipboardData?.getData("text/plain") || "";                    // 单行框会把换行吞掉，标题和网址就粘在一起了，所以自己收
      if (input.readOnly || !on() || !shared(raw.trim())) return;
      e.preventDefault();
      input.value = raw.replace(/\s+/g, " ").trim();
      input.dispatchEvent(new Event("input", { bubbles: true }));
      take(raw);
    });
    return take;
  }

  global.YqkLinks = { mediaUrl, imageName, biliVideo, readDropLink, shared, accept, multiple, showBatch };
})(window);
