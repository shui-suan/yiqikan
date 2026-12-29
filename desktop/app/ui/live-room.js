// 同看时的临时配音和等缓冲。只让房间时钟决定暂停、续播。
(function (global) {
  "use strict";
  const pref = "yqk.dub.visible", prefix = /^\/dub(?:\s+|$)/iu;
  function valid(text) {
    return typeof text === "string" && !!text.trim() && [...text].length <= 40 &&
      !/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}<>]/u.test(text);
  }
  function stage() {
    const box = document.createElement("div"), words = document.createElement("span"), name = document.createElement("small");
    words.dataset.dubLine = "";
    box.id = "yqk-dub";
    box.hidden = true;
    box.append(words, name);
    document.body.append(box);
    let timer = 0, shownUntil = 0;
    function clear() {
      clearTimeout(timer);
      box.hidden = true;
      name.textContent = words.textContent = "";
    }
    function tell(m) {
      if (!m.rect || !(m.until > Date.now()) || !valid(m.text)) return clear();
      const { x, bottom, width, size } = m.rect;
      Object.assign(box.style, { left: x + "px", width: width + "px", bottom: bottom + "px", fontSize: size + "px" });
      if (shownUntil !== m.until || box.hidden) {
        shownUntil = m.until;
        words.textContent = m.text;
        // 另一位朋友紧接着配音，重新计时。单纯挪动位置不重播动画。
        for (const animation of box.getAnimations()) animation.currentTime = 0;
      }
      name.textContent = String(m.by).slice(0, 48) + " 配音";
      box.hidden = false;
      clearTimeout(timer);
      timer = setTimeout(clear, Math.min(3000, m.until - Date.now()));
    }
    return { tell, close() { clear(); box.remove(); } };
  }

  function create({ st, shell, slot, deck, header, call, notify, esc, laid, layer, here }) {
    let enabled = true, own, cue, tick = 0, pending = false, closed = false, last = "";
    try { enabled = localStorage.getItem(pref) !== "off"; } catch (_) {}
    const r = st.room;
    const wait = document.createElement("div");
    wait.id = "yqk-autowait";
    wait.dataset.videoHole = "";
    wait.setAttribute("role", "status");
    wait.hidden = true;
    wait.innerHTML = '<i></i><span></span><button type="button" data-act="autowait-resume">不等了，继续放</button>';
    shell.append(wait);
    const host = () => r.isHost || r.hosting;
    const film = () => r.currentItemId == null ? null : String(r.currentItemId);
    const target = () => ({ room_session: r.session, room_item_id: film() });
    const ready = () => r.active && r.session && !r.connecting && st.connected;
    const together = () => ready() && r.dub && r.following && !r.missingId && !r.waiting && film() !== null;
    const available = () => ready() && r.autoWait && !r.clock?.live && !(r.following && st.playback.live);
    function notice() {
      const list = available() && r.autoWait.waiting;
      if (!list?.length) return "";
      return "正在等 " + list[0] + (list.length > 1 ? " 等 " + list.length + " 人" : "") + " 缓冲…";
    }
    function strip() {
      if (!available()) return "";
      const message = notice();
      if (!message && !host()) return "";
      const yes = !!r.autoWait.enabled;
      return '<div class="yqk-buffer-opt">' + (message ? '<span role="status">' + esc(message) + '</span>' +
        (host() ? '<button type="button" class="yqk-btn sm" data-act="autowait-resume">不等了，继续放</button>' : "") :
        '<button type="button" class="yqk-switch" data-act="autowait-toggle" aria-pressed="' + yes +
        '" title="有人持续缓冲时，全房暂停等一等，最多 15 秒">有人缓冲时等一下<span class="yqk-toggle' +
        (yes ? " yes" : "") + '"><i></i></span></button>') + '</div>';
    }
    async function control(resume) {
      if (!host() || !available()) return;
      try {
        await call("room.auto_wait", { ...target(), ...(resume ? { op: "resume" } : { op: "set", enabled: !r.autoWait.enabled }) });
      } catch (e) { notify("error", e.message || "房间状态已改变，请稍后再试"); }
    }
    function place() {
      const text = notice(), s = slot.getBoundingClientRect();
      if (!text || !here() || s.width < 200 || s.height < 110) {
        if (!wait.hidden) { wait.hidden = true; laid(); }
        return;
      }
      const before = wait.style.cssText;
      const changed = wait.hidden || wait.querySelector("span").textContent !== text || wait.querySelector("button").hidden === !!host();
      if (changed) {
        wait.querySelector("span").textContent = text;
        wait.querySelector("button").hidden = !host();
        wait.hidden = false;
      }
      wait.style.maxWidth = Math.floor(s.width - 20) + "px";
      wait.style.left = Math.round(s.left + (s.width - wait.offsetWidth) / 2) + "px";
      wait.style.top = Math.round(Math.max(s.top, header.offsetHeight) + 10) + "px";
      if (changed || before !== wait.style.cssText) laid();
    }

    // 只在台词显示的三秒内追踪播控位置。保留片底的两行字幕空间，不改字幕轨。
    function geometry() {
      const s = slot.getBoundingClientRect(), d = deck.getBoundingClientRect();
      if (s.width < 120 || s.height < 80) return null;
      const low = d.height > 20 && d.top > s.top && d.top < s.bottom ? d.top : s.bottom;
      const size = Math.max(13, Math.min(36, Math.round(Math.min(s.width / 29, s.height / 16))));
      const pad = st.playback.sub_visible ? Math.min(s.height * .22, size * 3.4) : 8;
      const edge = Math.max(s.top + size * 3.4, low - pad - 10);
      return { x: Math.round(s.left), width: Math.floor(s.width), bottom: Math.round(innerHeight - edge), size };
    }
    async function dispatch(msg) {
      pending = true;
      let sent = false;
      try { sent = await layer({ t: "dub", ...msg }); } catch (_) {}
      pending = false;
      if (closed || (msg.until && msg.until !== cue?.until)) {
        if (sent) layer({ t: "dub" });
        return;
      }
      if (!sent && msg.rect) own ||= stage();
      own?.tell(sent ? {} : msg);
    }
    function stop() {
      cancelAnimationFrame(tick);
      if (!cue) return;
      cue = null;
      last = "";
      own?.tell({});
      if (!pending) dispatch({});
    }
    function frame() {
      if (!cue || !together() || !here() || !enabled || cue.until <= Date.now() ||
          cue.room_session !== r.session || cue.room_item_id !== film() || cue.entry !== st.playback.entry) return stop();
      const rect = geometry(), key = JSON.stringify([rect, cue.until]);
      if (!pending && key !== last) { last = key; dispatch({ ...cue, rect }); }
      tick = requestAnimationFrame(frame);
    }
    function heard(d) {
      if (!enabled || !together() || !here() || d?.room_session !== r.session || d.room_item_id !== film() ||
          typeof d.by !== "string" || !valid(d.text)) return;
      cancelAnimationFrame(tick);
      cue = { ...target(), by: d.by, text: d.text, entry: st.playback.entry, until: Date.now() + 3000 };
      frame();
    }
    function chat() {
      const toggle = shell.querySelector("[data-act=dub-toggle]"), edit = shell.querySelector("[data-act=dub-compose]");
      if (!toggle || !edit) return;
      toggle.hidden = !r.dub;
      toggle.setAttribute("aria-pressed", String(enabled));
      toggle.querySelector(".yqk-toggle").classList.toggle("yes", enabled);
      edit.hidden = !together();
      edit.setAttribute("aria-pressed", String(prefix.test(shell.querySelector("#yqk-chat-input").value)));
    }
    function compose() {
      const el = shell.querySelector("#yqk-chat-input");
      if (!el || !together()) return;
      el.value = prefix.test(el.value) ? el.value.replace(prefix, "") : "/dub " + el.value;
      el.focus();
      el.setSelectionRange(el.value.length, el.value.length);
      chat();
    }
    function visibility(on) {
      enabled = on;
      if (!enabled) stop();
      chat();
    }
    const external = e => { if (e.key === pref) visibility(e.newValue !== "off"); };
    global.addEventListener("storage", external);
    return { strip, notice, place, heard, chat, compose, control,
      toggle() {
        visibility(!enabled);
        try { localStorage.setItem(pref, enabled ? "on" : "off"); } catch (_) {}
      },
      async send(raw) {
        const text = raw.trim();
        if (!prefix.test(text)) return call("room.chat", { text });
        if (!together()) throw Error("请回到支持现场配音的房间，一起看同一部影片");
        const line = text.replace(prefix, "");
        if (!valid(line)) throw Error("配音请写 1–40 个字，限单行纯文字");
        const result = await call("room.dub", { ...target(), text: line });
        if (result?.sent === false) throw Error("配音之间请留 3 秒，再试一次");
      },
      changed() { chat(); place(); if (cue && !together()) stop(); },
      destroy() { closed = true; stop(); own?.close(); wait.remove(); global.removeEventListener("storage", external); }
    };
  }
  global.YqkLiveRoom = { create };
  if (document.documentElement.hasAttribute("data-hall-layer")) {
    const bus = new BroadcastChannel("yqk.hall"), display = stage();
    bus.onmessage = e => { if (e.data?.t === "dub") display.tell(e.data); };
  }
})(window);
