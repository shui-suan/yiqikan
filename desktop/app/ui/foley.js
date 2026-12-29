/* 影院拟音。只让放映页发声，透明画布和双窗小面板不再跟着响一次。 */
(function (global) {
  "use strict";

  // 每种动作只合成一份短的单声道 PCM，所有分量共用淡入和衰减包络。
  const lengths = new Map(Object.entries({
    clap: .32, popcorn: .34, shock: .28, heart: .37, cheer: .52, beat: .36, gold: .76, count: .17, bell: .86, bingo: .54,
  }));
  function make(ctx, kind) {
    const rate = ctx.sampleRate, size = Math.ceil(rate * lengths.get(kind));
    const buffer = ctx.createBuffer(1, size, rate), out = buffer.getChannelData(0);
    const tau = 2 * Math.PI;
    function drop(at, hz, end, decay, amount, attack = .006) {
      let phase = 0;
      for (let i = Math.floor(at * rate), start = i; i < size; i++) {
        const t = (i - start) / rate;
        phase += tau * (end + (hz - end) * Math.exp(-3 * t / decay)) / rate;
        out[i] += Math.sin(phase) * amount * Math.min(1, t / attack) * Math.exp(-t / decay);
      }
    }
    // 两个不同截止频率的低通相减，留下掌声和人群里柔软的沙沙声。
    function noise(at, attack, decay, gain, low, high) {
      const lo = 1 - Math.exp(-tau * low / rate), hi = 1 - Math.exp(-tau * high / rate);
      let a = 0, b = 0;
      for (let i = Math.floor(at * rate), start = i; i < size; i++) {
        const x = Math.random() * 2 - 1, t = (i - start) / rate;
        a += lo * (x - a);
        b += hi * (x - b);
        out[i] += (b - a) * gain * Math.min(1, t / attack) * Math.exp(-t / decay);
      }
    }
    switch (kind) {
      case "clap":
        for (const at of [0, .018, .13, .161]) noise(at, .003, .042, 1.45, 430, 3200);
        break;
      case "popcorn":
        drop(0, 210, 785, .041, .76);
        drop(.12, 320, 1080, .035, .52);
        drop(.195, 430, 870, .03, .38);
        break;
      case "shock":
        noise(0, .05, .093, 1.3, 620, 1900);
        drop(.02, 720, 175, .07, .37, .02);
        break;
      case "heart":
        drop(0, 106, 68, .058, .66);
        drop(.132, 405, 685, .066, .38, .018);
        break;
      case "cheer":
        noise(0, .108, .155, 1.8, 270, 1560);
        for (let j = 0; j < 7; j++) drop(j * .013, 240 + j * 9, 545 + j * 23, .126, .126, .063);
        break;
      case "beat":
        drop(0, 123, 65, .057, .82);
        drop(.17, 108, 64, .048, .6);
        break;
      case "count":
        drop(0, 870, 790, .036, .46);
        break;
      case "bell":
        // 轻敲金属铃。短起音、非整数泛音，尾部自然收住。
        drop(0, 836, 835, .214, .38);
        drop(0, 1679, 1679, .105, .14);
        drop(.003, 2318, 2315, .073, .07);
        break;
      case "bingo":
        drop(0, 418, 926, .057, .43);
        drop(.075, 758, 1222, .119, .32);
        noise(.045, .012, .068, .32, 1300, 4100);
        break;
      case "gold":
        for (const [f, level] of [[533, .34], [801, .2], [1069, .1]]) drop(.08, f, f, .226, level, .048);
        break;
    }
    for (let i = 0; i < size; i++) out[i] = Math.tanh(out[i]) * Math.min(1, (size - i - 1) / (.02 * rate));
    return buffer;
  }

  function create({ st, shell, icon, save }) {
    const abort = new AbortController(), { signal } = abort;
    const active = new Set(), last = new Map(), clips = new Map();
    let ctx, bus, idle, scene, armed = false, ready = false, enabled = true, volume = 35, preview = null;
    const owner = () => st.role === "combined" || (st.companion ? st.role === "panel" :
      st.role === "player" && st.playerVisible !== false);
    const level = () => ready && enabled ? (preview ?? volume) / 100 * .12 : 0;
    const quiet = () => !owner() || document.hidden || !st.connected || st.playback.muted ||
      st.playback.volume === 0 || st.playback.shield || st.playback.replacing || st.playback.loading;
    const currentScene = () => JSON.stringify([st.room.session, st.room.currentItemId, st.playback.entry]);
    function changed() {
      if (ctx && (quiet() || scene !== currentScene())) release();
    }
    // 接收远端动作、页面初始化或合成事件都不能替代本窗口的实际交互。
    function unlock(e) { if (e.isTrusted && !document.hidden) armed = true; }
    for (const type of ["pointerdown", "keydown"]) document.addEventListener(type, unlock, { capture: true, signal });
    function release() {
      clearTimeout(idle);
      for (const source of active) {
        try { source.stop(); source.disconnect(); } catch (_) { /* 已结束 */ }
      }
      active.clear();
      clips.clear();
      const old = ctx;
      ctx = bus = null;
      try { old?.close().catch(() => {}); } catch (_) { /* 设备已断开 */ }
    }
    function updateGain() {
      if (!level()) { release(); return; }
      try { if (bus) bus.gain.setTargetAtTime(level(), ctx.currentTime, .01); }
      catch (_) { release(); }
    }
    document.addEventListener("visibilitychange", () => { if (document.hidden) release(); }, { signal });
    function play(kind) {
      if (signal.aborted || !armed || !level() || !lengths.has(kind)) return;
      changed();
      if (quiet() || active.size >= 2) return;
      const now = performance.now();
      if (now - (last.get(kind) ?? -Infinity) < 800) return;
      last.set(kind, now);
      try {
        if (ctx?.state === "closed") release();
        if (!ctx) {
          scene = currentScene();
          ctx = new AudioContext();
          bus = ctx.createGain();
          bus.gain.value = level();
          bus.connect(ctx.destination);
        }
        clearTimeout(idle);
        idle = setTimeout(release, 16000);
        const current = ctx;
        const start = () => {
          if (current !== ctx || current.state !== "running" || performance.now() - now > 180 ||
              scene !== currentScene() || quiet() || active.size >= 2 || !level()) return;
          if (!clips.has(kind)) clips.set(kind, make(current, kind));
          const src = current.createBufferSource();
          src.buffer = clips.get(kind);
          src.connect(bus);
          src.onended = () => { active.delete(src); src.disconnect(); };
          active.add(src);
          src.start();
        };
        if (ctx.state === "running") start();
        else ctx.resume().then(start).catch(() => { if (ctx === current) release(); });
      } catch (_) { release(); } // 无音频设备时，动作和心跳照常演。
    }

    function markup(where) {
      if (!ready) return "";
      return `<div data-foley="${where}" class="yqk-foley" role="group" aria-label="影院拟音">
        <button class="yqk-btn plain sm" type="button" data-foley-switch aria-label="影院拟音" aria-pressed="${enabled}" title="开关影院拟音">${icon(level() ? "sound" : "muted", 16)}影院拟音</button>
        <input class="yqk-range" style="--v:${volume}%" data-foley-volume aria-label="影院拟音音量" type="range" min="0" max="100" step="1" value="${volume}" ${enabled ? "" : "disabled"}>
        <output class="yqk-num">${enabled ? volume + "%" : "已关"}</output>
      </div>`;
    }
    function paint() {
      for (const el of shell.querySelectorAll("[data-foley]")) {
        const input = el.querySelector("input"), btn = el.querySelector("button");
        input.disabled = !enabled;
        input.value = preview ?? volume;
        input.style.setProperty("--v", input.value + "%");
        btn.setAttribute("aria-pressed", String(enabled));
        const sounding = String(!!level());
        if (btn.dataset.sounding !== sounding) {
          btn.dataset.sounding = sounding;
          btn.innerHTML = icon(level() ? "sound" : "muted", 16) + "影院拟音";
        }
        el.querySelector("output").textContent = enabled ? input.value + "%" : "已关";
      }
      updateGain();
    }
    shell.addEventListener("click", async e => {
      if (!e.target.closest("[data-foley-switch]")) return;
      if (enabled) release();
      if (!await save({ foley_enabled: !enabled })) paint();
    }, { signal });
    shell.addEventListener("input", e => {
      if (!e.target.matches("[data-foley-volume]")) return;
      preview = e.target.valueAsNumber;
      paint();
    }, { signal });
    shell.addEventListener("change", async e => {
      if (!e.target.matches("[data-foley-volume]")) return;
      const v = e.target.valueAsNumber;
      preview = null;
      if (!await save({ foley_volume: v })) paint();
    }, { signal });
    return {
      play, markup, changed, get ready() { return ready; },
      apply(prefs) {
        if (typeof prefs.foley_enabled !== "boolean" || !Number.isInteger(prefs.foley_volume) ||
            prefs.foley_volume < 0 || prefs.foley_volume > 100) return;
        ready = true;
        enabled = prefs.foley_enabled;
        volume = prefs.foley_volume;
        paint();
      },
      destroy() { abort.abort(); release(); },
    };
  }

  global.YqkFoley = { create };
})(window);
