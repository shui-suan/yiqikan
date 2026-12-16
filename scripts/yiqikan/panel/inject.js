// yiqikan：注入到面板窗口里每个页面的脚本（运行在隔离的 JS 环境里，网页自己的脚本碰不到这里的变量）
// 1. 在本地面板页：把页面发来的消息转给伴随程序
// 2. 在 B站 / YouTube 等外部网站：底部工具条、视频链接上的「一起看」、静音网页里的视频、阻止弹出新窗口
(function () {
  'use strict';
  if (window.top !== window) return;
  var BIND = '__YQK_BIND__';
  var PANEL_BASE = '__YQK_PANEL_BASE__';
  var queue = [];
  var flushing = false;

  function rawSend(text) {
    var fn = globalThis[BIND];
    if (typeof fn !== 'function') return false;
    fn(text);
    return true;
  }
  function flush() {
    if (flushing) return;
    flushing = true;
    var tries = 0;
    (function step() {
      while (queue.length && rawSend(queue[0])) queue.shift();
      if (queue.length && tries++ < 60) setTimeout(step, 50); else flushing = false;
    })();
  }
  function send(obj) {
    queue.push(JSON.stringify(obj));
    flush();
  }

  // ---------------------------------------------------------------- panel page
  if (location.href.indexOf(PANEL_BASE) === 0) {
    window.addEventListener('message', function (e) {
      if (e.source === window && e.data && e.data.__yqk === 1 && e.data.msg && typeof e.data.msg === 'object') {
        send(e.data.msg);
      }
    });
    return;
  }

  // ------------------------------------------------------------ external sites
  function videoUrl(href) {
    var u;
    try { u = new URL(href, location.href); } catch (err) { return null; }
    var h = u.hostname.toLowerCase();
    var m;
    if (h === 'b23.tv') return u.origin + u.pathname;
    if (/(^|\.)bilibili\.com$/.test(h)) {
      m = u.pathname.match(/^\/video\/(BV[0-9A-Za-z]{10}|av\d+)/i);
      if (m) {
        var p = u.searchParams.get('p');
        return 'https://www.bilibili.com/video/' + m[1] + '/' + (p && p !== '1' ? '?p=' + p : '');
      }
      m = u.pathname.match(/^\/bangumi\/play\/((?:ep|ss)\d+)/i);
      if (m) return 'https://www.bilibili.com/bangumi/play/' + m[1];
      return null;
    }
    if (h === 'youtu.be') {
      var id = u.pathname.slice(1).split('/')[0];
      return id ? 'https://www.youtube.com/watch?v=' + id : null;
    }
    if (/(^|\.)youtube\.com$/.test(h)) {
      if (u.pathname === '/watch' && u.searchParams.get('v')) return 'https://www.youtube.com/watch?v=' + u.searchParams.get('v');
      m = u.pathname.match(/^\/(?:shorts|live)\/([\w-]{6,})/);
      if (m) return 'https://www.youtube.com/watch?v=' + m[1];
    }
    return null;
  }
  // test hooks; this isolated world is invisible to the page's own scripts
  globalThis.__yqkVideoUrl = videoUrl;
  globalThis.__yqkTest = {
    add: function (url, play) { addVideo(url, play); },
    open: function (where) { send({ cmd: 'open', where: where }); },
    raw: function (obj) { send(obj); }
  };

  // keep every link inside this window (the panel is a single window)
  document.addEventListener('click', function (e) {
    if (e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    var a = e.target && e.target.closest ? e.target.closest('a[href]') : null;
    if (!a) return;
    var t = (a.getAttribute('target') || '').toLowerCase();
    if (t && t !== '_self' && t !== '_top' && t !== '_parent') {
      var href = a.href;
      if (!/^https?:/i.test(href)) return;
      e.preventDefault();
      e.stopPropagation();
      location.href = href;
    }
  }, true);

  // videos inside web pages stay muted and paused: mpv plays the video
  var allowPage = false;
  function tame(v) {
    if (allowPage || !v) return;
    try {
      v.muted = true;
      if (!v.paused) v.pause();
    } catch (err) { /* ignore */ }
  }
  document.addEventListener('play', function (e) {
    if (e.target && (e.target.tagName === 'VIDEO' || e.target.tagName === 'AUDIO')) tame(e.target);
  }, true);
  setInterval(function () {
    if (allowPage) return;
    var list = document.querySelectorAll('video,audio');
    for (var i = 0; i < list.length; i++) tame(list[i]);
  }, 1000);

  // ------------------------------------------------------------------ toolbar
  var bar = null, ui = {}, pill = null, pillTimer = null, mini = { connected: false, seats: [] };
  var SEAT_COLORS = ['#FF9DB7', '#8FD3FF', '#B9F27C', '#FFB86B', '#C9A7FF', '#7FE0D0', '#FF8F8F'];
  function colorOf(name) {
    var h = 0;
    for (var i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0;
    return SEAT_COLORS[h % SEAT_COLORS.length];
  }

  var CSS = [
    ':host{all:initial}',
    '.bar{position:fixed;left:0;right:0;bottom:0;height:46px;z-index:2147483647;display:flex;align-items:center;gap:6px;',
    'padding:0 10px;background:#221E2C;color:#ECE7F3;border-top:1px solid #352F44;',
    'font:13px "Microsoft YaHei UI","PingFang SC",system-ui,sans-serif;-webkit-font-smoothing:antialiased}',
    'button{all:unset;box-sizing:border-box;cursor:pointer;padding:6px 11px;border-radius:8px;color:#9D96AD;',
    'white-space:nowrap;font-size:13px;flex:none;transition:background-color .15s,color .15s}',
    'button:hover{background:#352F44;color:#ECE7F3}',
    'button:focus-visible{outline:2px solid #F4C96B;outline-offset:2px}',
    'button.main{background:#F4C96B;color:#2A2110;font-weight:600}button.main:hover{background:#ffd987}',
    'button.line{border:1px solid #352F44;color:#ECE7F3}',
    'button[disabled]{opacity:.35;cursor:default;background:transparent}',
    'button.main[disabled]{background:#F4C96B}',
    '.room{flex:1;min-width:0;display:flex;align-items:center;gap:8px;overflow:hidden;color:#9D96AD;font-size:12px;padding:0 6px}',
    '.room b{color:#ECE7F3;font-weight:600;white-space:nowrap;font-family:Bahnschrift,"Segoe UI",sans-serif;font-size:14px}',
    '.dots{display:flex;gap:4px;flex:none}',
    '.dot{width:9px;height:9px;border-radius:50%;border:2px solid var(--c);box-sizing:border-box}',
    '.dot.ready{background:var(--c)}',
    '.dot.away{border-style:dashed;opacity:.5}',
    '.title{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}',
    '.sep{width:1px;height:20px;background:#352F44;flex:none;margin:0 2px}',
    '@media (max-width:720px){.title{display:none}}',
    '@media (max-width:560px){.room b{display:none}}',
    '.pill{position:fixed;z-index:2147483647;display:none;gap:4px;padding:4px;border-radius:10px;',
    'background:rgba(34,30,44,.96);border:1px solid #352F44;box-shadow:0 6px 18px rgba(0,0,0,.35)}',
    '.pill button{padding:4px 9px;font-size:12px}',
    '.toast{position:fixed;left:50%;bottom:58px;transform:translateX(-50%);z-index:2147483647;padding:8px 14px;border-radius:10px;',
    'background:#221E2C;border:1px solid #352F44;color:#ECE7F3;font:13px "Microsoft YaHei UI",system-ui,sans-serif;display:none}'
  ].join('');

  function btn(text, title, onClick, cls) {
    var b = document.createElement('button');
    b.textContent = text;
    if (title) b.title = title;
    if (cls) b.className = cls;
    b.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); onClick(); });
    return b;
  }

  function toast(text) {
    if (!ui.toast) return;
    ui.toast.textContent = text;
    ui.toast.style.display = 'block';
    clearTimeout(ui.toastTimer);
    ui.toastTimer = setTimeout(function () { ui.toast.style.display = 'none'; }, 2400);
  }

  function addVideo(url, play) {
    if (!url) return;
    if (!mini.connected) { toast('还没加入房间，先在房间面板里加入'); return; }
    send({ cmd: 'add', url: url, play: !!play });
    toast(play ? '已发给房间，大家一起从头看' : '已加入片单');
  }

  function build() {
    if (bar || !document.body) return;
    bar = document.createElement('div');
    bar.id = 'yiqikan-toolbar';
    var root = bar.attachShadow({ mode: 'closed' });
    var style = document.createElement('style');
    style.textContent = CSS;
    root.appendChild(style);
    var wrap = document.createElement('div');
    wrap.className = 'bar';
    wrap.appendChild(btn('收起', '收起这个浏览窗口', function () { send({ cmd: 'browse_hide' }); }));
    wrap.appendChild(el('span', 'sep'));
    wrap.appendChild(btn('B站', '', function () { send({ cmd: 'open', where: 'bilibili' }); }));
    wrap.appendChild(btn('YouTube', '', function () { send({ cmd: 'open', where: 'youtube' }); }));
    ui.room = el('span', 'room');
    wrap.appendChild(ui.room);
    ui.allow = btn('网页静音', '网页里的视频：静音（mpv 负责播放）或允许播放', function () {
      allowPage = !allowPage;
      ui.allow.textContent = allowPage ? '网页有声' : '网页静音';
      if (!allowPage) document.querySelectorAll('video,audio').forEach(tame);
    });
    ui.add = btn('加入片单', '加到片单末尾', function () { addVideo(videoUrl(location.href), false); }, 'line');
    ui.play = btn('一起看', '把这个视频发给房间，大家一起从头看', function () { addVideo(videoUrl(location.href), true); }, 'main');
    wrap.appendChild(ui.allow);
    wrap.appendChild(ui.add);
    wrap.appendChild(ui.play);
    root.appendChild(wrap);

    pill = document.createElement('div');
    pill.className = 'pill';
    pill.appendChild(btn('一起看', '', function () { addVideo(pill.dataset.url, true); hidePill(); }, 'main'));
    pill.appendChild(btn('加入片单', '', function () { addVideo(pill.dataset.url, false); hidePill(); }));
    pill.addEventListener('mouseenter', function () { clearTimeout(pillTimer); });
    pill.addEventListener('mouseleave', function () { schedHide(); });
    root.appendChild(pill);

    ui.toast = document.createElement('div');
    ui.toast.className = 'toast';
    root.appendChild(ui.toast);

    document.documentElement.appendChild(bar);
    refresh();
  }

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  function hidePill() { if (pill) pill.style.display = 'none'; }
  function schedHide() { clearTimeout(pillTimer); pillTimer = setTimeout(hidePill, 600); }

  document.addEventListener('mouseover', function (e) {
    if (!pill) return;
    var a = e.target && e.target.closest ? e.target.closest('a[href]') : null;
    var url = a ? videoUrl(a.href) : null;
    if (!url || url === videoUrl(location.href)) { schedHide(); return; }
    var r = a.getBoundingClientRect();
    if (r.width < 40 || r.height < 16) { schedHide(); return; }
    clearTimeout(pillTimer);
    pill.dataset.url = url;
    pill.style.left = Math.max(4, r.left + 4) + 'px';
    pill.style.top = Math.max(4, r.top + 4) + 'px';
    pill.style.display = 'flex';
  }, true);

  var lastHref = '';
  function refresh() {
    if (!bar) return;
    var v = videoUrl(location.href);
    ui.play.disabled = !v;
    ui.add.disabled = !v;
    ui.room.textContent = '';
    if (!mini.connected) {
      ui.room.appendChild(el('span', 'title', '还没加入房间'));
      return;
    }
    ui.room.appendChild(el('b', '', mini.room || ''));
    var dots = el('span', 'dots');
    (mini.seats || []).forEach(function (s) {
      var d = el('span', 'dot' + (s.ready ? ' ready' : '') + (s.here ? '' : ' away'));
      d.style.setProperty('--c', colorOf(s.name));
      d.title = s.name + (s.ready ? '：已准备' : '：还没准备');
      dots.appendChild(d);
    });
    ui.room.appendChild(dots);
    if (mini.title) ui.room.appendChild(el('span', 'title', '正在放 ' + mini.title));
  }
  setInterval(function () {
    if (location.href !== lastHref) {
      lastHref = location.href;
      refresh();
      maybeScrollToComments();
    }
  }, 500);

  // the companion pushes room info here (evaluated in this isolated world)
  globalThis.__yqkToolbar = function (data) {
    if (data && typeof data === 'object') {
      mini = data;
      refresh();
      if (data.toast) toast(data.toast);
    }
  };

  // "评论" in the panel opens the video page with #yqk-comments
  var scrolled = false;
  function maybeScrollToComments() {
    if (scrolled || location.hash.indexOf('yqk-comments') < 0) return;
    scrolled = true;
    var tries = 0;
    (function step() {
      var el = document.querySelector('#commentapp, bili-comments, #comment, .comment-container, ytd-comments#comments, #comments');
      if (el) {
        el.scrollIntoView({ block: 'start' });
        if (tries > 4) return;
      } else {
        window.scrollBy(0, Math.round(window.innerHeight * 0.8));
      }
      if (tries++ < 12) setTimeout(step, 700);
    })();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', build);
  } else {
    build();
  }
  send({ cmd: 'toolbar_hello' });
})();
