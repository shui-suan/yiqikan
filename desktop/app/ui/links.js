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

  global.YqkLinks = { mediaUrl, imageName, biliVideo, readDropLink };
})(window);
