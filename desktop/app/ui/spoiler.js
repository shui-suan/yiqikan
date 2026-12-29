// Only the local bridge can open a capsule. Keep sealed rows out of chat, OSD and hall speech.
(function (global) {
  "use strict";
  const prefix = /^[/／]spoiler/i;
  const help = "用 /spoiler 01:23 内容、/spoiler +30s 内容 或 /spoiler end 内容";
  function when(token) {
    if (/^end$/i.test(token)) return { end: true };
    const plus = /^\+(\d{1,5})s$/i.exec(token);
    if (plus && +plus[1] >= 1 && +plus[1] <= 86400) return { after: +plus[1] };
    if (/^(?:\d{1,2}:)?\d{1,2}:[0-5]\d$/.test(token)) {
      const parts = token.split(":").map(Number);
      if (parts.length === 2 || parts[1] < 60) {
        const at = parts.reduce((a, n) => a * 60 + n, 0);
        if (at > 0 && at <= 86400) return { at };
      }
    }
    throw Error(help);
  }
  function create({ st, side, call, esc, icon, fmtTime, render, foley, latest, discard }) {
    const room = st.room, rows = new Map(), lock = '[data-act="spoiler-compose"]';
    const find = s => side.querySelector(s);
    const supported = () => st.connected && room.active && !room.connecting && room.session && room.spoiler &&
      room.currentItemId != null && !room.clock?.live && !(room.following && st.playback.live);
    const canSend = () => supported() && room.following && !room.missingId && !room.waiting;
    const binding = () => ({room_session:room.session, room_item_id:String(room.currentItemId)});
    const matches = v => supported() && v.room_session === room.session && v.room_item_id === String(room.currentItemId);
    const input = () => find("#yqk-chat-input");
    const mark = Symbol("capsule");
    let scene = "", editing = false, dead = false, revision = 0;
    let option = "after", at = "01:23", after = "30";
    function composer() {
      return '<div class="sp-compose" hidden><label>' + icon("lock", 14) + '防剧透</label>' +
        '<select aria-label="拆封条件"><option value="after">再看几秒</option><option value="at">指定进度</option>' +
        '<option value="end">片尾散场</option></select><input aria-label="拆封时间" autocomplete="off" maxlength="8">' +
        '<span></span></div>';
    }
    function button() {
      return '<button type="button" class="yqk-btn icon sm" data-act="spoiler-compose" aria-label="防剧透" title="防剧透 · 设置拆封时间" hidden>' +
        icon("lock", 15) + '</button>';
    }
    function paint() {
      const row = find(".sp-compose"), btn = find(lock), text = input();
      if (!row || !btn || !text) return;
      const command = prefix.test(text.value.trimStart());
      btn.hidden = !editing && !canSend();
      btn.setAttribute("aria-pressed", String(editing || command));
      const dub = find("[data-act=dub-compose]");
      if (dub) dub.disabled = editing || command;
      row.hidden = !editing || command;
      text.placeholder = editing ? "封进胶囊，最多 120 字" : "发条消息…";
      if (row.hidden) return;
      const select = row.querySelector("select"), field = row.querySelector("input");
      select.value = option;
      field.hidden = option === "end";
      field.inputMode = option === "after" ? "numeric" : "text";
      if (field !== document.activeElement) field.value = option === "after" ? after : at;
      row.querySelector("span").textContent = option === "after" ? "秒后拆" : option === "at" ? "时拆" : "播完揭晓";
    }
    function mount() {
      const row = find(".sp-compose");
      row.querySelector("select").onchange = e => { option = e.target.value; paint(); };
      row.querySelector("input").oninput = e => {
        if (option === "after") after = e.target.value; else at = e.target.value;
      };
      input().addEventListener("input", paint);
      paint();
    }
    function toggle() {
      const el = input();
      if (!el || (!editing && !canSend())) return;
      editing = !editing;
      revision++;
      paint();
      el.focus();
    }
    async function send(raw) {
      let text = raw.trim(), timing;
      if (!canSend()) throw Error("请在支持防剧透的点播房间跟看同一部影片，内容未发送");
      if (prefix.test(text)) {
        const parts = /^[/／]spoiler\s+(\S+)\s+(.+)$/iu.exec(text);
        if (!parts) throw Error(help);
        timing = when(parts[1]);
        text = parts[2].trim();
      } else timing = when(option === "after" ? "+" + after.trim() + "s" : option === "at" ? at.trim() : "end");
      if (!text || [...text].length > 120 || /[\p{Cc}\p{Cf}\p{Zl}\p{Zp}<>]/u.test(text))
        throw Error("请写 1–120 个字的单行纯文字");
      const rev = revision, result = await call("room.spoiler", { op:"send", ...binding(), ...timing, text });
      if (!result?.sent) throw Error("胶囊未送出，请稍后再试");
      if (rev === revision && input()?.value === raw) editing = false;
    }
    function card(row, fresh = false) {
      const title = row.at == null ? "片尾散场" : fmtTime(Math.ceil(row.at));
      return '<div class="sp-card' + (row.opened ? ' opened' : '') + (fresh ? ' fresh' : '') + '" data-capsule="' + esc(row.id) + '">' +
        '<div class="sp-stamp">' + icon(row.opened ? "unlock" : "lock", 13) +
        '<span>' + (row.opened ? "已拆封 · " + title : (row.at == null ? "片尾散场时" : "看到 " + title) + " 自动拆封") + '</span>' +
        (row.opened ? '' : '<button type="button" class="yqk-btn plain sm" data-act="spoiler-open" data-id="' +
          esc(row.id) + '" title="只在自己这里打开">提前拆封</button>') + '</div>' +
        (row.opened ? '<div class="yqk-msg-text">' + esc(row.line) + '</div>' : '') + '</div>';
    }
    function html(message) {
      if (!message[mark]) return null;
      const row = message[mark];
      return '<div class="yqk-msg sp-msg' + (row.by === room.me ? ' is-mine' : '') + '">' +
        '<div class="yqk-msg-body"><div class="yqk-msg-sender"><strong>' + esc(row.by) +
        '</strong><span>的防剧透胶囊</span></div>' + card(row) + '</div></div>';
    }
    function receive(data, quiet = false) {
      if (dead || !data || !matches(data) || typeof data.id !== "string" || !/^[a-f0-9]{16}$/.test(data.id) || typeof data.by !== "string" ||
          !(data.at === null || Number.isFinite(data.at) && data.at >= 0)) return;
      const opened = data.opened === true && typeof data.text === "string", old = rows.get(data.id);
      // Never copy a sealed payload verbatim, even if a future client sends extra fields.
      if (old) {
        if (old.opened || !opened) return;
        old.line = data.text;
        old.opened = true;
        const el = find('[data-capsule="' + old.id + '"]');
        if (el) {
          const box = el.closest(".yqk-messages"), follow = latest(box), before = el.offsetHeight;
          const above = el.getBoundingClientRect().bottom < box.getBoundingClientRect().top;
          const parent = el.parentElement;
          el.outerHTML = card(old, !quiet);
          if (follow) box.scrollTop = box.scrollHeight;
          else if (above) box.scrollTop += parent.lastElementChild.offsetHeight - before;
        }
        if (!quiet) foley.play("popcorn");
        return;
      }
      const row = { id:data.id, by:data.by, at:data.at, opened, line:opened ? data.text : "" };
      rows.set(row.id, row);
      if (rows.size > 300) rows.delete(rows.keys().next().value);
      const entry = { [mark]:row, ts:data.ts };
      room.chat.push(entry);
      if (room.chat.length > 300) room.chat.shift();
      render(entry);
    }
    function merge(chat) {
      const saved = room.chat.filter(m => m[mark]);
      if (!saved.length) return chat.slice(-300);
      return chat.concat(saved).sort((a,b) => (a.ts || 0) - (b.ts || 0)).slice(-300);
    }
    function changed() {
      const next = supported() ? JSON.stringify(binding()) : "";
      if (scene !== next) {
        // A locked draft belongs to one movie. Never let it fall back to normal chat.
        if (scene) {
          const text = input(), sensitive = v => editing || prefix.test(v.trimStart());
          if (text && sensitive(text.value)) text.value = "";
          discard(sensitive);
          editing = false;
        }
        scene = next;
        revision++;
        rows.clear();
        if (room.chat.some(m => m[mark])) room.chat = room.chat.filter(m => !m[mark]);
        if (scene) {
          const token = scene;
          call("room.spoiler", {op:"list", ...binding()}).then(data => {
            if (scene === token && Array.isArray(data?.items)) for (const item of data.items) receive(item, true);
          }).catch(() => {}); // Old or reconnecting peers may not have this snapshot.
        }
      }
      paint();
    }
    async function open(id) {
      if (!rows.has(id) || rows.get(id).opened || !supported()) return;
      await call("room.spoiler", {op:"open", ...binding(), id});
    }
    return { button, composer, mount, toggle, paint, send, open, receive, merge, changed, html,
      handles: text => editing || prefix.test(text.trimStart()),
      clearDraft() { editing = false; revision++; },
      destroy() { dead = true; rows.clear(); } };
  }
  global.YqkSpoiler = { create };
})(window);
