// yiqikan 房间面板：显示伴随程序推送的状态，把操作发回伴随程序
(function () {
  'use strict';
  var marker = new URLSearchParams(location.search).get('m') || '';
  // the companion finds this window by the marker in its title, then renames it
  document.title = marker ? '一起看 ' + marker : '一起看';

  var SEAT_COLORS = ['#FF9DB7', '#8FD3FF', '#B9F27C', '#FFB86B', '#C9A7FF', '#7FE0D0', '#FF8F8F'];
  var S = { state: null, chat: [], tab: 'chat', posAt: 0, formFilled: false };
  var $ = function (id) { return document.getElementById(id); };

  function send(msg) { window.postMessage({ __yqk: 1, msg: msg }, '*'); }

  function colorOf(name) {
    var h = 0;
    for (var i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0;
    return SEAT_COLORS[h % SEAT_COLORS.length];
  }

  function fmt(sec) {
    if (sec == null || isNaN(sec)) return '--:--';
    sec = Math.max(0, Math.floor(sec));
    var h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60;
    var ss = String(s).padStart(2, '0');
    return h ? h + ':' + String(m).padStart(2, '0') + ':' + ss : m + ':' + ss;
  }

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  function toast(text, isError) {
    var t = $('toast');
    t.textContent = text;
    t.classList.toggle('error', !!isError);
    t.classList.add('show');
    clearTimeout(toast.timer);
    toast.timer = setTimeout(function () { t.classList.remove('show'); }, isError ? 4200 : 2400);
  }

  // --------------------------------------------------------------- receiving
  window.__yqkRecv = function (data) {
    if (!data || typeof data !== 'object') return;
    if (data.type === 'state') {
      S.state = data;
      S.posAt = performance.now();
      render();
    } else if (data.type === 'chatlog') {
      S.chat = data.entries || [];
      renderChat(true);
    } else if (data.type === 'chat') {
      S.chat.push(data.entry);
      if (S.chat.length > 400) S.chat.splice(0, S.chat.length - 400);
      renderChat(false, data.entry);
    } else if (data.type === 'toast') {
      toast(data.text, data.error);
    }
  };

  // keep saying hello until the companion answers (the bridge may load a bit later)
  (function hello() {
    if (S.state) return;
    send({ cmd: 'hello' });
    setTimeout(hello, 600);
  })();

  // --------------------------------------------------------------- rendering
  function render() {
    var st = S.state;
    if (!st) return;
    var online = !!st.connected;
    document.body.classList.toggle('offline', !online);

    $('room-name').textContent = online ? st.room : (st.connecting ? st.room : '未加入');
    var conn = $('conn');
    conn.className = 'conn' + (online ? ' on' : (st.connecting ? ' wait' : ''));
    $('conn-text').textContent = online ? '已连接' : (st.connecting ? '正在连接…' : '未连接');
    $('btn-leave').hidden = !(online || st.connecting);
    $('btn-leave').textContent = online ? '离开房间' : '取消';

    $('join').hidden = online || st.connecting;
    $('screen').hidden = !online;
    $('tabs').hidden = !online;
    if (!online && S.tab !== 'chat') selectTab('chat');

    if (!S.formFilled && st.form) {
      S.formFilled = true;
      $('f-server').value = st.form.server || '';
      $('f-room').value = st.form.room || '';
      $('f-name').value = st.form.name || '';
      $('f-port').value = st.form.port || 8999;
      $('s-port').value = st.form.port || 8999;
    }
    $('join-msg').textContent = st.lastError || '';

    renderSeats();
    renderNow();
    renderList();
    renderServer();
    $('n-list').textContent = st.items.length ? String(st.items.length) : '';
    var dm = !(st.danmaku && st.danmaku.visible === false);
    $('btn-danmaku').setAttribute('aria-pressed', dm ? 'true' : 'false');
    $('btn-ready').setAttribute('aria-pressed', st.ready ? 'true' : 'false');
    $('btn-ready').textContent = st.ready ? '准备好了' : '还没准备';
  }

  function renderSeats() {
    var box = $('seats');
    box.textContent = '';
    var members = (S.state.connected && S.state.members) || [];
    members.forEach(function (m) {
      var seat = el('div', 'seat');
      seat.style.setProperty('--c', colorOf(m.name));
      if (m.ready) seat.classList.add('ready');
      if (m.me) seat.classList.add('me');
      if (m.loading) seat.classList.add('loading');
      else if (S.state.current != null && !m.here) seat.classList.add('away');
      seat.title = m.name + (m.me ? '（你）' : '') + '\n' + (m.ready ? '已准备' : '还没准备') + (m.where ? '\n' + m.where : '');
      seat.appendChild(el('span', 'chair'));
      seat.appendChild(el('span', 'who', m.name));
      var lag = '';
      if (typeof m.lag === 'number' && Math.abs(m.lag) >= 0.3) lag = (m.lag > 0 ? '快 ' : '慢 ') + Math.abs(m.lag).toFixed(1) + 's';
      seat.appendChild(el('span', 'lag tc' + (!lag && m.me ? ' you' : ''), lag || (m.me ? '你' : '')));
      box.appendChild(seat);
    });
    if (members.length === 1) box.appendChild(el('span', 'seats-note', '等朋友进来'));
  }

  function curPos() {
    var p = S.state && S.state.play;
    if (!p || p.pos == null) return null;
    if (p.paused) return p.pos;
    return p.pos + (performance.now() - S.posAt) / 1000;
  }

  function renderNow() {
    var p = S.state.play || {};
    var has = !!p.title;
    $('now-title').textContent = has ? p.title : '还没有在放的视频';
    $('now-title').title = p.title || '';
    var state = $('now-state');
    state.textContent = has ? (p.paused ? '暂停中' : '播放中') : '';
    state.className = 'now-state' + (p.paused ? ' paused' : '');
    $('now-note').textContent = p.note || (p.slowing ? '在放慢追进度' : '');
    var pos = curPos();
    $('now-time').textContent = has ? fmt(pos) + ' / ' + fmt(p.dur) : '';
    var pct = p.dur && pos != null ? Math.min(100, Math.max(0, pos / p.dur * 100)) : 0;
    $('beam-fill').style.width = pct + '%';
    $('beam-head').style.left = pct + '%';
    $('ico-play').hidden = !p.paused;
    $('ico-pause').hidden = !!p.paused;
  }
  setInterval(function () { if (S.state && S.state.connected) renderNow(); }, 250);

  function renderList() {
    var ol = $('playlist');
    ol.textContent = '';
    var items = S.state.items || [];
    items.forEach(function (it, i) {
      var li = el('li', it.current ? 'cur' : '');
      li.appendChild(el('span', 'n', String(i + 1)));
      var title = el('span', 'title', it.label);
      title.title = '双击播放：' + it.label;
      title.addEventListener('dblclick', function () { send({ cmd: 'select', id: it.id }); });
      li.appendChild(title);
      var acts = el('span', 'acts');
      [['播放', 'select'], ['上移', 'up'], ['下移', 'down'], ['删除', 'remove']].forEach(function (b) {
        if ((b[1] === 'up' && i === 0) || (b[1] === 'down' && i === items.length - 1)) return;
        if (b[1] === 'select' && it.current) return;
        var x = el('button', '', b[0]);
        x.addEventListener('click', function () {
          if (b[1] === 'select') send({ cmd: 'select', id: it.id });
          else if (b[1] === 'remove') send({ cmd: 'remove', id: it.id });
          else send({ cmd: 'move', id: it.id, to: b[1] === 'up' ? i - 1 : i + 1 });
        });
        acts.appendChild(x);
      });
      li.appendChild(acts);
      var meta = el('span', 'meta');
      if (it.current) meta.appendChild(el('span', '', '正在放  '));
      if (it.missing) meta.appendChild(el('span', 'miss', '你没有这个文件  '));
      if (it.by) {
        var by = el('span', '', it.by + ' 加的');
        by.style.color = colorOf(it.by);
        meta.appendChild(by);
      }
      li.appendChild(meta);
      ol.appendChild(li);
    });
    if (!items.length) ol.appendChild(el('li', 'empty', '片单是空的。粘贴一个网址，或者去 B站 挑一个。'));
    $('btn-clear').hidden = !items.length;
  }

  function renderServer() {
    var h = S.state.host || {};
    $('srv-running').hidden = !h.running;
    $('srv-stopped').hidden = !!h.running;
    if (!h.running) return;
    $('srv-port').textContent = h.port;
    $('srv-pw').textContent = h.password ? '房间设了密码，朋友加入时要填。' : '没有设密码，知道地址的人都能进来。';
    var ul = $('srv-addrs');
    ul.textContent = '';
    (h.addrs || []).forEach(function (a) {
      var li = el('li');
      li.appendChild(el('code', '', a.addr));
      li.appendChild(el('span', 'kind', a.kind));
      var b = el('button', 'small', '复制');
      b.addEventListener('click', function () { copy(a.addr); });
      li.appendChild(b);
      ul.appendChild(li);
    });
    if (!(h.addrs || []).length) ul.appendChild(el('li', 'hint', '没找到可用的网络地址。'));
  }

  function copy(text) {
    var done = function () { toast('已复制 ' + text); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, function () { legacyCopy(text); done(); });
    } else {
      legacyCopy(text);
      done();
    }
  }
  function legacyCopy(text) {
    var t = document.createElement('textarea');
    t.value = text;
    document.body.appendChild(t);
    t.select();
    try { document.execCommand('copy'); } catch (e) { /* ignore */ }
    t.remove();
  }

  function lineNode(e) {
    var kind = e.kind || 'sys';
    var d = el('div', 'line ' + (kind === 'me' ? 'chat' : kind));
    if (e.ts) {
      var t = new Date(e.ts * 1000);
      d.appendChild(el('span', 't tc', String(t.getHours()).padStart(2, '0') + ':' + String(t.getMinutes()).padStart(2, '0')));
    }
    if ((kind === 'chat' || kind === 'me') && e.from) {
      var n = el('span', 'name', e.from);
      n.style.color = colorOf(e.from);
      d.appendChild(n);
    }
    d.appendChild(document.createTextNode(e.text || ''));
    return d;
  }

  function renderChat(full, entry) {
    var log = $('chatlog');
    var atBottom = log.scrollTop + log.clientHeight >= log.scrollHeight - 30;
    if (full) {
      log.textContent = '';
      S.chat.forEach(function (e) { log.appendChild(lineNode(e)); });
    } else if (entry) {
      log.appendChild(lineNode(entry));
      while (log.childNodes.length > 400) log.removeChild(log.firstChild);
    }
    if (full || atBottom) log.scrollTop = log.scrollHeight;
  }

  // ------------------------------------------------------------------ tabs
  function selectTab(name) {
    S.tab = name;
    var btn = null;
    document.querySelectorAll('[data-tab]').forEach(function (x) {
      var on = x.dataset.tab === name;
      x.classList.toggle('on', on);
      if (on) btn = x;
    });
    document.querySelectorAll('.tab').forEach(function (t) { t.classList.toggle('on', t.id === 'tab-' + name); });
    moveInk(btn);
    if (name === 'chat' && S.state && S.state.connected) $('chat-input').focus();
  }
  function moveInk(btn) {
    var ink = $('tab-ink');
    if (!btn || !btn.offsetWidth) return;
    var w = Math.min(36, btn.offsetWidth - 16);
    ink.style.width = w + 'px';
    ink.style.transform = 'translateX(' + (btn.offsetLeft + (btn.offsetWidth - w) / 2) + 'px)';
  }
  document.querySelectorAll('[data-tab]').forEach(function (b) {
    b.addEventListener('click', function () { selectTab(b.dataset.tab); });
  });
  window.addEventListener('resize', function () { moveInk(document.querySelector('[data-tab].on')); });
  new MutationObserver(function () { moveInk(document.querySelector('[data-tab].on')); })
    .observe($('tabs'), { attributes: true, attributeFilter: ['hidden'] });

  // --------------------------------------------------------------- actions
  document.querySelectorAll('[data-open]').forEach(function (b) {
    b.addEventListener('click', function () { send({ cmd: 'open', where: b.dataset.open }); });
  });

  $('btn-join').addEventListener('click', function () {
    var server = $('f-server').value.trim();
    if (!server) { $('join-msg').textContent = '先填服务器地址。'; $('f-server').focus(); return; }
    $('join-msg').textContent = '';
    send({ cmd: 'connect', server: server, room: $('f-room').value.trim(), name: $('f-name').value.trim(),
           password: $('f-password').value });
  });
  $('btn-host').addEventListener('click', function () {
    send({ cmd: 'server_start', port: parseInt($('f-port').value, 10) || 8999, password: $('f-host-password').value,
           room: $('f-room').value.trim(), name: $('f-name').value.trim() });
  });
  $('btn-srv-start').addEventListener('click', function () {
    send({ cmd: 'server_start', port: parseInt($('s-port').value, 10) || 8999, password: $('s-password').value });
  });
  $('btn-srv-stop').addEventListener('click', function () { send({ cmd: 'server_stop' }); });
  $('btn-leave').addEventListener('click', function () { send({ cmd: 'disconnect' }); });
  $('btn-ready').addEventListener('click', function () { send({ cmd: 'ready' }); });
  $('btn-play').addEventListener('click', function () { send({ cmd: 'toggle_pause' }); });
  $('btn-prev').addEventListener('click', function () { send({ cmd: 'prev' }); });
  $('btn-next').addEventListener('click', function () { send({ cmd: 'next' }); });
  $('btn-danmaku').addEventListener('click', function () { send({ cmd: 'danmaku_toggle' }); });
  $('btn-clear').addEventListener('click', function () {
    if (confirm('清空片单？房间里所有人的片单都会清空。')) send({ cmd: 'clear' });
  });

  var beam = $('beam');
  function beamPos(e) {
    var r = beam.getBoundingClientRect();
    return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
  }
  beam.addEventListener('click', function (e) {
    var p = S.state && S.state.play;
    if (!p || !p.dur) return;
    send({ cmd: 'seek', pos: beamPos(e) * p.dur });
  });
  beam.addEventListener('mousemove', function (e) {
    var p = S.state && S.state.play;
    var tip = $('beam-tip');
    if (!p || !p.dur) { tip.hidden = true; return; }
    var f = beamPos(e);
    tip.textContent = fmt(f * p.dur);
    tip.style.left = (f * 100) + '%';
    tip.hidden = false;
  });
  beam.addEventListener('mouseleave', function () { $('beam-tip').hidden = true; });
  beam.addEventListener('keydown', function (e) {
    var pos = curPos();
    if (pos == null) return;
    if (e.key === 'ArrowRight') send({ cmd: 'seek', pos: pos + 10 });
    else if (e.key === 'ArrowLeft') send({ cmd: 'seek', pos: Math.max(0, pos - 10) });
    else return;
    e.preventDefault();
  });

  $('chat-form').addEventListener('submit', function (e) {
    e.preventDefault();
    var v = $('chat-input').value;
    if (v.trim()) send({ cmd: 'chat', text: v });
    $('chat-input').value = '';
  });
  function addFromBox(play) {
    var v = $('add-input').value.trim();
    if (!v) { $('add-input').focus(); return; }
    send({ cmd: 'add', url: v, play: play });
    $('add-input').value = '';
  }
  $('add-form').addEventListener('submit', function (e) { e.preventDefault(); addFromBox(true); });
  $('btn-add').addEventListener('click', function () { addFromBox(false); });
})();
