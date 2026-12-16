// Desktop playback controls. Values come from mpv events, including changes made with its keys.
(() => {
  "use strict";
  const speeds = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4];
  const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));
  const defaults = { size: 46, area: 0.75, opacity: 0.85, duration: 9 };

  function mount(shell, st, client, { icon, showToast, togglePlugin, handleAction }) {
    const $ = sel => shell.querySelector(sel);
    const deck = $("#yqk-deck");
    const abort = new AbortController();
    const on = (node, name, fn, opts = {}) =>
      node.addEventListener(name, fn, { ...opts, signal: abort.signal });
    let menu = "", idleTimer, meterTimer, dragging = false, activeMode = "", soundIcon;
    let focusButton, qualityRequest = 0, hadPlayback = false;
    const plugin = () => st.plugins.find(p => p.plugin_id === "danmaku");
    const button = (name, glyph, hint) =>
      '<button type="button" class="yqk-btn icon" id="yqk-btn-' + name +
      '" data-tool="' + name + '" aria-label="' + hint + '" title="' + hint + '">' + icon(glyph, 19) + '</button>';
    const rate = $("#yqk-btn-rate");
    const sub = $("#yqk-btn-sub");
    rate.title = "选择播放速度";
    sub.title = "弹幕设置";
    sub.setAttribute("aria-label", sub.title);
    rate.insertAdjacentHTML("beforebegin",
      button("volume", "sound", "音量 · 滚轮调节 / M 静音") +
      button("brightness", "sun", "亮度 · Shift + 滚轮") +
      '<button type="button" data-tool="quality" id="yqk-btn-quality" class="yqk-btn quiet sm yqk-num" title="清晰度">清晰度</button>');
    sub.insertAdjacentHTML("afterend", button("pip", "mini", "画中画（P）") + button("wide", "cinema", "宽屏（W）"));
    shell.insertAdjacentHTML("beforeend",
      '<section id="yqk-tools" role="dialog" hidden></section>' +
      '<div id="yqk-meter" role="status" hidden></div>');
    const panel = $("#yqk-tools");
    const meter = $("#yqk-meter");
    const volume = $("#yqk-btn-volume");
    const brightness = $("#yqk-btn-brightness");
    const pip = $("#yqk-btn-pip");
    const wide = $("#yqk-btn-wide");
    const quality = $("#yqk-btn-quality");
    const layout = () => shell.dispatchEvent(new Event("yqk-layout", { bubbles: true }));
    const fail = err => showToast("error", err?.message || "暂时无法调节");
    const mode = (kind, enabled) => client.request("window." + kind, { enabled }).catch(fail);
    const controls = (kind, data) => client.request("control." + kind, data);
    const insideText = () => document.activeElement?.matches("textarea,input:not([type=range]),select,[contenteditable=true]");

    // Only hide during viewing. Explicit decisions and in-progress input always win.
    function wake() {
      clearTimeout(idleTimer);
      if (!activeMode) return;
      if (shell.classList.contains("idle")) {
        shell.classList.remove("idle");
        layout();
      }
      idleTimer = setTimeout(hide, 2500);
    }
    function updateSideButton() {
      const toggle = $('[data-act="toggle-fold"]');
      if (!toggle) return;
      const expanded = activeMode ? !!st.drawer || shell.classList.contains("peek") : !st.folded;
      const label = expanded ? "收起侧栏" : "展开侧栏";
      if (toggle.title !== label) toggle.title = label;
      toggle.classList.toggle("lit", expanded);
      toggle.setAttribute("aria-expanded", String(expanded));
    }
    function hide() {
      if (!activeMode || !st.playback.loaded || !st.connected) return;
      if (st.drawer || st.room.untrusted || dragging || menu || st.draggingSeek || insideText()) {
        idleTimer = setTimeout(hide, 600);
        return;
      }
      shell.classList.remove("peek");
      shell.classList.add("idle");
      updateSideButton();
      layout();
    }
    function update() {
      const pb = st.playback;
      const nextMode = st.view !== "player" ? "" : st.pip ? "pip" : st.fullscreen ? "full" :
        st.wide ? "wide" : "";
      if (nextMode !== activeMode) {
        activeMode = nextMode;
        close();
        shell.classList.remove("peek", "idle");
        shell.classList.toggle("cinema", !!activeMode);
        shell.classList.toggle("mini", !!st.pip);
        pip.title = st.pip ? "还原窗口（P）" : "画中画（P）";
        pip.setAttribute("aria-label", pip.title);
        pip.innerHTML = icon(st.pip ? "restore" : "mini", 19);
        wide.classList.toggle("lit", !!st.wide);
        wide.title = st.wide ? "退出宽屏（W）" : "宽屏（W）";
        wake();
        layout();
      }
      if (pb.loaded && !hadPlayback) wake();
      hadPlayback = pb.loaded;
      if (!pb.loaded || !st.connected || st.drawer || st.room.untrusted) {
        if (shell.classList.contains("idle")) wake();
        if (!pb.loaded && menu && menu !== "danmaku") close();
      }
      updateSideButton();
      const muted = pb.muted || pb.volume === 0;
      if (muted !== soundIcon) {
        volume.innerHTML = icon(muted ? "muted" : "sound", 19);
        soundIcon = muted;
      }
      volume.title = (pb.muted ? "静音" : "音量 " + Math.round(pb.volume ?? 100) + "%") + " · 滚轮调节 / M 静音";
      brightness.title = "画面亮度 " + (pb.brightness ?? 0) + " · Shift + 滚轮";
      quality.textContent = pb.height ? pb.height + "P" : "清晰度";
      for (const el of [quality, volume, brightness]) el.disabled = !pb.loaded;
      pip.disabled = !pb.loaded && !st.pip;
      if (menu === "volume" || menu === "brightness") refreshSlider();
      if (menu === "rate") {
        const c = st.room.catchup;
        const smart = panel.querySelector("[data-action=catchup]");
        if (smart) {
          const changed = smart.hidden !== !c;
          smart.hidden = !c;
          if (c) smart.textContent = c.active ? "取消追赶 · 手选倍速也会退出" :
            "智能追赶 · " + c.rate + "× · " + (c.limited ? "时间不足" : "约 " + c.eta + " 秒");
          if (changed) place();
        }
        for (const el of panel.querySelectorAll("[data-rate]"))
          el.setAttribute("aria-pressed", Math.abs(+el.dataset.rate - pb.rate) < .01);
      }
    }
    function event(type, p) {
      if (type === "window.presentation") {
        Object.assign(st, { maximized: !!p.maximized, wide: !!p.wide, pip: !!p.pip, fullscreen: !!p.fullscreen });
        update();
      } else if (type === "window.fullscreen_changed") {
        st.fullscreen = p.enabled;
        update();
      } else if (type === "window.pointer" && p.active) {
        wake();
      } else if (type === "window.key") {
        if (p.key === "click") close();
        if (p.key === "chat" && activeMode) { shell.classList.add("peek"); updateSideButton(); }
        if (p.key?.startsWith("wheel-")) step(p.key.includes("light") ? "brightness" : "volume", p.key.endsWith("up") ? 1 : -1);
        wake();
      }
    }
    function toggleSide() {
      if (!activeMode) return false;
      shell.classList.toggle("peek");
      updateSideButton();
      wake();
      layout();
      return true;
    }

    function place() {
      if (!menu) return;
      const r = focusButton.getBoundingClientRect();
      const bottom = Math.min(innerHeight - 60, Math.max(8, innerHeight - r.top + 9));
      panel.style.bottom = bottom + "px";
      panel.style.maxHeight = Math.max(60, innerHeight - bottom - 12) + "px";
      panel.style.left = clamp((r.left + r.right - panel.offsetWidth) / 2, 8, innerWidth - panel.offsetWidth - 8) + "px";
      layout();
    }
    function close() {
      if (!menu) return;
      ++qualityRequest;
      focusButton.setAttribute("aria-expanded", "false");
      panel.hidden = true;
      panel.replaceChildren();
      menu = "";
      wake();
      layout();
    }
    const option = (attr, text, checked) => '<button type="button" class="yqk-btn sm" ' + attr +
      ' aria-pressed="' + checked + '">' + text + '</button>';
    const slider = (name, title, min, max, value, unit = "", step = 1) =>
      '<label class="tool-range"><span>' + title + '</span><output>' + value + unit + '</output>' +
      '<input type="range" class="yqk-range" id="adjust-' + name + '" data-unit="' + unit +
      '" min="' + min + '" max="' + max + '" step="' + step + '" value="' + value + '"></label>';
    function paint(input) {
      const v = +input.value;
      input.previousElementSibling.value = v + input.dataset.unit;
      input.style.setProperty("--v", (v - input.min) * 100 / (input.max - input.min) + "%");
    }
    async function qualities() {
      const seq = ++qualityRequest;
      try {
        const data = await controls("qualities", {});
        if (seq !== qualityRequest) return;
        const tracks = data.tracks;
        const rows = $("#quality-rows");
        rows.textContent = "";
        if (tracks.length < 2) {
          const height = tracks[0]?.height || st.playback.height;
          rows.textContent = (height ? "原画 " + height + "P" : "当前片源") + " · 没有其他清晰度可选";
        } else {
          const selected = tracks.find(t => t.selected);
          const grouped = new Map();
          for (const t of tracks) {
            const group = t.height || "track" + t.id;
            const prior = grouped.get(group);
            if (!prior || t.selected || (!prior.selected && selected?.codec && t.codec === selected.codec &&
                prior.codec !== selected.codec)) grouped.set(group, t);
          }
          function draw(expanded) {
            rows.replaceChildren();
            const compact = grouped.size > 1 && grouped.size < tracks.length;
            for (const t of (expanded || !compact ? tracks : grouped.values())) {
              const choice = document.createElement("button");
              choice.type = "button";
              choice.className = "yqk-btn sm";
              choice.setAttribute("aria-pressed", t.selected);
              choice.dataset.height = t.height || "";
              const label = document.createElement("b");
              label.textContent = t.height ? t.height + "P" : "轨道 " + t.id;
              const info = document.createElement("small");
              info.textContent = [t.codec?.toUpperCase(), t.fps && t.fps + " fps",
                t.bitrate && Math.round(t.bitrate / 1000) + " kbps"].filter(Boolean).join(" · ") || "轨道 " + t.id;
              choice.append(label, info);
              choice.onclick = () => {
                close();
                if (!t.selected) controls("quality", { entry: data.entry, id: t.id }).catch(fail);
              };
              rows.append(choice);
            }
            if (compact) {
              const more = document.createElement("button");
              more.type = "button";
              more.className = "yqk-btn sm";
              more.textContent = expanded ? "收起其他编码" : "全部编码（" + tracks.length + " 条视频轨）";
              more.onclick = () => draw(!expanded);
              rows.append(more);
            }
            place();
          }
          draw(false);
        }
        place();
      } catch (err) { if (seq === qualityRequest) { close(); fail(err); } }
    }
    function danmaku() {
      const enabled = plugin()?.enabled;
      const d = { ...defaults, ...plugin()?.ui?.settings };
      return '<div class="tool-row"><span>自动加载 B 站弹幕</span>' +
        option('data-action="plugin"', enabled ? "已开启" : "开启", !!enabled) + '</div>' +
        (enabled ?
          slider("size", "字号", 20, 80, d.size) +
          slider("opacity", "不透明度", 10, 100, Math.round(d.opacity * 100), "%") +
          slider("area", "显示区域", 10, 100, Math.round(d.area * 100), "%") +
          slider("duration", "滚动时长", 4, 20, d.duration, " 秒", 0.5) +
          '<div class="tool-row"><button class="yqk-btn plain sm" data-action="defaults">恢复默认</button>' +
          '<button class="yqk-btn primary sm" data-action="apply">应用并保存</button></div>' :
          '<small>开启后可调整字号、透明度、显示区域和速度。</small>');
    }
    function show(kind, fresh = false) {
      if (st.view !== "player") return;
      const same = kind === menu;
      close();
      if (same && !fresh) return;
      menu = kind;
      focusButton = kind === "danmaku" ? sub : $("#yqk-btn-" + kind);
      focusButton.setAttribute("aria-expanded", "true");
      const titles = { volume: "音量", brightness: "画面亮度", rate: "播放速度", quality: "清晰度", danmaku: "弹幕设置" };
      let body;
      if (kind === "rate") {
        body = '<button type="button" data-action="catchup" hidden class="yqk-btn primary sm"></button>' +
          '<div class="tool-rates">' + speeds.map(n => option('data-rate="' + n + '"', n + "×",
          Math.abs(n - st.playback.rate) < .01)).join("") + '</div>';
      } else if (kind === "volume" || kind === "brightness") {
        const sound = kind === "volume";
        body = slider(kind, sound ? "播放器音量" : "视频亮度", sound ? 0 : -100, 100, 0, sound ? "%" : "") +
          '<div class="tool-row"><small>' + (sound ? "画面滚轮调节" : "Shift + 滚轮调节") +
          '</small><button class="yqk-btn sm plain" data-action="reset"></button></div>';
      } else if (kind === "quality") body = '<div id="quality-rows">正在读取片源…</div>';
      else body = danmaku();
      panel.innerHTML = '<div class="tool-row"><strong>' + titles[kind] +
        '</strong><button type="button" class="yqk-btn sm icon" data-action="close" aria-label="关闭设置">×</button></div>' + body;
      panel.setAttribute("aria-label", titles[kind]);
      panel.hidden = false;
      for (const input of panel.querySelectorAll("input")) paint(input);
      update();
      place();
      if (kind === "quality") qualities();
      wake();
    }

    // Coalesce fast wheel and slider updates while mpv is processing a previous one.
    const queued = {};
    const writing = new Set();
    function refreshSlider() {
      const input = panel.querySelector("input");
      if (!input) return;
      if (!dragging && !writing.has(menu)) {
        input.value = st.playback[menu] ?? (menu === "brightness" ? 0 : 100);
        paint(input);
      }
      panel.querySelector("[data-action=reset]").textContent =
        menu === "brightness" ? "重置" : st.playback.muted ? "取消静音" : "静音";
    }
    async function adjust(name, value) {
      queued[name] = value;
      if (writing.has(name)) return;
      writing.add(name);
      try {
        while (name in queued) {
          const value = queued[name];
          delete queued[name];
          await controls(name, { value });
        }
      } catch (err) { delete queued[name]; fail(err); }
      finally { writing.delete(name); }
    }
    let wheelValue, wheelName, wheelAt = -Infinity;
    function step(kind, dir) {
      if (!st.playback.loaded) return;
      const sound = kind === "volume";
      const current = kind === wheelName && performance.now() - wheelAt < 240 ?
        wheelValue : (st.playback[kind] ?? (sound ? 100 : 0));
      wheelName = kind;
      wheelAt = performance.now();
      wheelValue = clamp(Math.round(current + dir * 5), sound ? 0 : -100, 100);
      adjust(kind, wheelValue);
      if (menu === kind) {
        const input = panel.querySelector("input");
        input.value = wheelValue;
        paint(input);
      } else {
        meter.textContent = (sound ? "音量 " : "亮度 ") + wheelValue + (sound ? "%" : "");
        meter.hidden = false;
        clearTimeout(meterTimer);
        meterTimer = setTimeout(() => { meter.hidden = true; layout(); }, 950);
        layout();
      }
    }
    const mute = () => controls("mute", { muted: !st.playback.muted }).catch(fail);
    function key(e) {
      const k = e.key.toLowerCase();
      if (k === "p" || ((k === "escape" || k === "f") && st.pip)) {
        if (!e.repeat && !pip.disabled) mode("pip", !st.pip);
      } else if (!st.pip && (k === "w" || (k === "escape" && st.wide))) {
        if (!e.repeat) mode("wide", !st.wide);
      } else if (k === "m" && st.playback.loaded) {
        if (!e.repeat) mute();
      } else if (k === "arrowup" || k === "arrowdown") {
        step(e.shiftKey ? "brightness" : "volume", k === "arrowup" ? 1 : -1);
      } else return false;
      e.preventDefault();
      return true;
    }

    on(shell, "click", e => {
      const kind = e.target.closest("[data-tool]")?.dataset.tool;
      if (!kind) return;
      if (kind === "pip" || kind === "wide") mode(kind, !st[kind]);
      else show(kind);
    });
    on(panel, "input", e => {
      const input = e.target;
      if (input.type !== "range") return;
      paint(input);
      if (menu === "brightness" || menu === "volume") adjust(menu, +input.value);
    });
    on(panel, "click", async e => {
      const target = e.target.closest("button");
      if (!target) return;
      if (target.dataset.rate) {
        close();
        controls("rate", { rate: +target.dataset.rate }).catch(fail);
        return;
      }
      try {
        switch (target.dataset.action) {
          case "catchup":
            close();
            if (st.room.catchup) await handleAction(st.room.catchup.active ? "cancel-catchup" : "room-catchup");
            break;
          case "close": close(); break;
          case "reset":
            if (menu === "volume") mute();
            else adjust("brightness", 0);
            break;
          case "plugin":
            target.disabled = true;
            await togglePlugin("danmaku", !plugin()?.enabled);
            if (menu === "danmaku") show(menu, true);
            break;
          case "defaults":
            for (const [name, val] of Object.entries(defaults)) {
              const el = $("#adjust-" + name);
              el.value = el.dataset.unit === "%" ? val * 100 : val;
              paint(el);
            }
            break;
          case "apply": {
            target.disabled = true;
            const args = { size: +$("#adjust-size").value, area: $("#adjust-area").value / 100,
              opacity: $("#adjust-opacity").value / 100, duration: +$("#adjust-duration").value };
            const ui = await client.request("plugin.call", { plugin_id: "danmaku", action: "settings", args });
            if (plugin()) plugin().ui = ui;
            if (menu === "danmaku") close();
            showToast("ok", "已保存弹幕设置");
            break;
          }
        }
      } catch (err) { target.disabled = false; fail(err); }
    });
    on(shell, "wheel", e => {
      if (!e.deltaY || !st.playback.loaded || e.ctrlKey) return;
      const target = e.target.closest("[data-tool],#video-slot,#yqk-tools");
      if (!target) return;
      const kind = target === panel ? menu : target.id === "video-slot" ?
        (e.shiftKey ? "brightness" : "volume") : target.dataset.tool;
      if (!["volume", "brightness"].includes(kind)) return;
      e.preventDefault();
      step(kind, e.deltaY < 0 ? 1 : -1);
    }, { passive: false });
    on(document, "keydown", e => {
      if (menu && e.key === "Escape") {
        e.preventDefault();
        close();
        focusButton.focus({ preventScroll: true });
      }
      wake();
    }, { capture: true });
    on(document, "pointerdown", e => {
      if (menu && !panel.contains(e.target) && !focusButton.contains(e.target)) close();
      dragging = e.target.matches("input[type=range]");
      wake();
    }, { capture: true });
    for (const name of ["pointerup", "pointercancel", "blur"]) on(window, name, () => { dragging = false; wake(); });
    on(shell, "pointermove", wake);
    on(window, "resize", place);
    const size = new ResizeObserver(() => {
      if (deck.offsetHeight) shell.style.setProperty("--deck-h", deck.offsetHeight + "px");
      place();
    });
    size.observe(deck);
    return { event, update, updateSideButton, key, toggleSide, show, destroy() {
      size.disconnect();
      abort.abort();
      clearTimeout(idleTimer);
      clearTimeout(meterTimer);
      ++qualityRequest;
    } };
  }
  window.YqkControls = { mount };
})();
