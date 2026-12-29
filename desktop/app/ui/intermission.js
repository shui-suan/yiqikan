/* 中场休息。服务端负责唯一的结束时刻；这里的时钟只负责显示。 */
(function (global) {
  "use strict";
  const kinds = { water:"倒水", food:"拿外卖", wc:"去洗手间", stretch:"伸懒腰" };
  function create({ opening, st, shell, slot, header, esc, icon, foley, call, notify, laid, here, redraw }) {
    const r = st.room, bar = document.createElement("div");
    bar.id = "yqk-intermission";
    bar.dataset.videoHole = "";
    bar.hidden = true;
    shell.append(bar);
    const available = () => st.connected && r.active && r.party && r.currentItemId != null && !r.connecting;
    const active = () => available() && r.intermission || null;
    const clock = () => {
      const s = Math.max(0, Math.ceil((until - performance.now()) / 1000));
      return [Math.floor(s / 60), s % 60].map(v => String(v).padStart(2,"0")).join(":");
    };
    let where = "", kind = "water", scene, until = 0, timer, returned, expiry, playing, ringing, closed;
    function line() {
      const a = active();
      if (a && a.id !== ringing) {
        return '<span>' + esc(a.by === r.me ? "我" : a.by) + " · " + kinds[a.kind] +
          '</span><time class="yqk-num" data-rest-time>--:--</time>' +
          (a.by === r.me ? '<button type="button" data-rest="back">我回来了</button>' : "");
      }
      if (!returned) return "";
      const copy = returned.expired ? "休息时间到" : returned.by === r.me ? "欢迎回来" : returned.by + " 回来了";
      return "<span>" + esc(copy) + "</span>" +
        (r.clock?.paused && r.canControl !== false ? '<button type="button" data-act="room-go-on">继续播放</button>' : "");
    }
    function markup(at) {
      if (!available()) return opening.entry();
      const open = at === where, text = line(), game = r.bingo;
      const button = '<button type="button" class="yqk-btn plain sm" data-rest="open" aria-expanded="' + open + '">' +
        icon("cup",15) + "中场休息</button>";
      const bingo = at === "panel" ? '<button type="button" class="yqk-btn plain sm" data-act="drawer-bingo">' +
        icon("grid", 14) + (game ? "宾果进行中" : "看片宾果") + "</button>" : "";
      const pick = (key, label) => '<button type="button" data-rest="' + key + '" aria-pressed="' + (key === kind) + '">' + label + '</button>';
      return '<div class="yqk-party" data-rest-place="' + at + '">' +
        (text ? '<div class="br-line">' + icon(returned ? "bell" : "cup",16) + text + '</div>' : "") +
        '<div class="br-entries">' + (r.countdown || text ? "" : button) + bingo + opening.entry() + '</div>' +
        (!text && open ? '<div class="br-pick"><div>' + Object.entries(kinds).map(p=>pick(...p)).join("") +
          '</div><div class="br-minutes">' + [2,5,10].map(m => '<button type="button" data-rest="start" data-minutes="' +
            m + '">' + m + ' 分钟</button>').join("") + '</div><small>' +
          (r.canControl === false ? "只告诉大家，不暂停影片" : "选时长后暂停房间，回来时响铃提醒") + '</small></div>' : "") +
        "</div>";
    }
    function tick() {
      const text = clock(), all = active()?.total_ms;
      const left = all > 0 ? Math.min(1, Math.max(0, (until - performance.now()) / all)).toFixed(3) : 0;
      for (const el of shell.querySelectorAll("[data-rest-time]")) if (el.textContent !== text) {
        el.textContent = text;
        el.parentElement.style.setProperty("--rest", left);
      }
    }
    function place() {
      const text = line();
      const rect = text && here() && slot.getBoundingClientRect();
      if (!rect || rect.width < 190 || rect.height < 115) {
        if (!bar.hidden) { bar.hidden = true; laid(); }
        return;
      }
      const before = bar.style.cssText, changed = bar.hidden || bar.dataset.key !== text;
      if (changed) {
        bar.dataset.key = text;
        bar.innerHTML = icon(returned ? "bell" : "cup",16) + text;
        bar.style.removeProperty("--rest");
        bar.hidden = false;
        tick();
      }
      bar.style.maxWidth = Math.floor(rect.width - 20) + "px";
      bar.style.left = Math.round(rect.left + (rect.width - bar.offsetWidth) / 2) + "px";
      bar.style.top = Math.round(Math.max(rect.top, header.offsetHeight) + 10) + "px";
      if (changed || before !== bar.style.cssText) laid();
    }
    function paint() {
      if (closed) return;
      const host = shell.querySelector("[data-rest-menu]");
      if (host) {
        const html = markup("hall");
        if (host.dataset.key !== html) { host.dataset.key = html; host.innerHTML = html; }
      }
      tick();
      place();
    }
    function changed() {
      const a = active(), key = available() ? JSON.stringify([r.session, r.currentItemId]) : "";
      if (key !== scene || (a && a.id !== ringing) || (returned && playing && !r.clock?.paused)) {
        returned = null;
        ringing = "";
        clearTimeout(expiry);
        where = "";
      }
      playing = r.clock?.paused;
      scene = key;
      clearInterval(timer);
      if (r.countdown) where = "";
      if (a) {
        until = performance.now() + a.remaining_ms;
        timer = setInterval(tick, 250);
      }
      queueMicrotask(paint);
    }
    function bell(d) {
      const a = active();
      if (!a || a.id === ringing || d.id !== a.id || d.by !== a.by ||
          d.room_session !== r.session || d.room_item_id !== String(r.currentItemId)) return;
      ringing = a.id;
      returned = { by:a.by, expired:until - performance.now() < 500 };
      foley.play("bell");
      clearTimeout(expiry);
      expiry = setTimeout(() => { returned = null; redraw(); paint(); }, 6500);
      redraw();
      paint();
    }
    async function click(e) {
      const b = e.target.closest("[data-rest]");
      if (!b || !available()) return;
      const op = b.dataset.rest, at = b.closest("[data-rest-place]")?.dataset.restPlace;
      if (op === "open" || Object.hasOwn(kinds, op)) {
        if (op === "open") where = where === at ? "" : at;
        else kind = op;
        redraw();
        paint();
        b.closest(".yqk-party")?.scrollIntoView({block:"nearest"});
        const panel = shell.querySelector('[data-rest-place="' + at + '"]');
        panel?.querySelector(".br-pick")?.scrollIntoView({block:"nearest"});
        if (e.detail === 0) panel?.querySelector('[data-rest="' + op + '"]')?.focus();
        return;
      }
      const a = active();
      if (op === "start" ? a || !at || at !== where : op !== "back" || !a || a.by !== r.me) return;
      b.disabled = true;
      try {
        const args = a ? {op, id:a.id} : {op, minutes:Number(b.dataset.minutes), kind};
        await call("room.intermission", {room_session:r.session, room_item_id:String(r.currentItemId), ...args});
      } catch (err) { notify("warn", err.message || "房间已变化，请重试"); }
      finally { b.disabled = false; }
    }
    shell.addEventListener("click",click);
    return {
      changed, bell, markup, place, paint,
      destroy() {
        closed = true;
        shell.removeEventListener("click",click);
        clearTimeout(expiry);
        clearInterval(timer);
        bar.remove();
      }
    };
  }
  global.YqkIntermission = {create};
})(window);
