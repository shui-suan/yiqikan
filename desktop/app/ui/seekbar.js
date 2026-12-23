/* 进度条外观、跳转残影和悬停时间。
 * 外观完全由播放器绘制，外部只能提供下面几个有范围的数字，不接收样式、脚本或图片。
 * 所有变化都在播控栏现有的高度里完成，视频画面的位置和尺寸不受影响。
 */
(function (global) {
  "use strict";
  // 主界面和插件详情里的预览共用这一处。
  const paint = global.YqkAppearance.painter("bar-skin", {
    hue: [0, 360, "--bar-hue"], mine: [0, 360, "--bar-mine"], tint: [0, 1, "--bar-tint", v => v * 100 + "%"],
    height: [4, 10, "--bar-h", v => v + "px"], slant: [0, 45, "--bar-slant", v => -v + "deg"], trail: [0, 1.5]
  });
  // 波浪进度条。两种外观同时给出时以波浪为准。
  const paintWave = global.YqkAppearance.painter("bar-wave", {
    hue: [0, 360, "--wave-hue"], mine: [0, 360, "--wave-mine"], tint: [0, 1, "--wave-tint", v => v * 100 + "%"],
    sway: [0, 1], speed: [0.2, 2.5], tangle: [0, 1], trail: [0, 1.5]
  });
  const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));

  const still = () => !global.YqkMotion || global.YqkMotion.off();
  function run(el, id, frames, options) {
    if (!el.animate || still()) return;
    for (const old of el.getAnimations()) if (old.id === id) old.cancel();
    el.animate(frames, options).id = id;
  }

  // 跳过的一段先停一下，再收向新位置。
  function recede(el, from, to, seconds) {
    el.classList.toggle("is-gain", to > from);
    if (seconds > 0) run(el, "trail", [
      { "--yqk-trail": from + "%", offset: 0 },
      { "--yqk-trail": from + "%", offset: 0.35, easing: "cubic-bezier(0.4, 0, 0.2, 1)" },
      { "--yqk-trail": to + "%", offset: 1 }
    ], { duration: seconds * 1000 });
  }

  // 市场样张本身 inert，由外层接收靠近事件，预览不会拖动播放进度。
  const REACH = 12;
  function sense(stack, tracks, waves, signal) {
    const zone = stack.closest(".yqk-deck, .mk-bars") || stack;
    const leave = () => {
      if (!stack.classList.contains("is-near")) return;
      stack.classList.remove("is-near");
      waves?.near(null);
    };
    function sensePointer(e) {
      const box = stack.getBoundingClientRect();
      const away = Math.max(box.top - e.clientY, e.clientY - box.bottom, box.left - e.clientX, e.clientX - box.right);
      const dragging = (e.buttons & 1) && tracks.some(el => el.matches(":active"));
      if ((away > REACH && !dragging) || tracks.every(el => el.disabled || !el.offsetWidth)) return leave();
      if (!stack.classList.contains("is-near")) stack.classList.add("is-near");
      waves?.near(e.clientX - box.left);
    }
    zone.addEventListener("pointermove", sensePointer, { signal });
    zone.addEventListener("pointerup", sensePointer, { signal });
    zone.addEventListener("pointerleave", leave, { signal });
    zone.addEventListener("pointercancel", leave, { signal });
    global.addEventListener("blur", leave, { signal });
    return leave;
  }

  function mount({ shell, stack, tracks, time }) {
    let skin = null, wavy = false, quiet = 0, stalled = false;
    const waves = global.YqkWave?.create(stack, tracks, el => el === tracks[0] && Boolean(el.closest(".is-personal-scope")));
    const seen = new Map(), held = new Map();
    const abort = new AbortController();
    const tip = document.createElement("span");
    tip.className = "yqk-seek-tip yqk-num";
    tip.setAttribute("aria-hidden", "true");
    tip.hidden = true;
    // 松手会跳到哪：一根竖线，加上从现在到那里的一段。
    const aim = document.createElement("i"), span = document.createElement("i");
    aim.className = "yqk-seek-aim";
    span.className = "yqk-seek-span";
    stack.append(span, aim, tip);
    const leave = sense(stack, tracks, waves, abort.signal);
    let aimed = null;
    const thumbOf = el => el.id === "yqk-seek-public" ? 9 : 11;      // 与滑块的换算一致
    function point() {
      if (!aimed) return;
      const { el, at } = aimed, box = el.getBoundingClientRect(), base = stack.getBoundingClientRect(), thumb = thumbOf(el);
      if (el.disabled || box.width <= thumb || !(Number(el.max) > 0)) return hide();
      const x = k => box.left - base.left + thumb / 2 + k * (box.width - thumb);
      const text = time(el, Math.round(at * Number(el.max)), aimed);
      if (tip.textContent !== text) tip.textContent = text;
      tip.hidden = false;
      const half = tip.offsetWidth / 2;
      tip.style.left = clamp(x(at), half, Math.max(half, base.width - half)) + "px";
      const now = (parseFloat(el.style.getPropertyValue("--v")) || 0) / 100;
      const top = box.top - base.top + box.height / 2 + "px";
      Object.assign(aim.style, { left: x(at) + "px", top });
      const dot = skin ? 0 : thumb / 2, long = Math.max(0, Math.abs(at - now) * (box.width - thumb) - dot);     // 让开圆点
      Object.assign(span.style, { left: (at < now ? x(at) : x(now) + dot) + "px", width: long + "px", top });
      span.classList.toggle("is-back", at < now);
    }

    const leap = (el, from, to) => wavy ? waves.jump(el, from, to) : recede(el, from, to, skin.trail);

    // 正常走时、长时间没有上报和换片都不算跳转。
    function follow(el, { pos, pct, key, rate }) {
      const at = performance.now(), old = seen.get(el);
      seen.set(el, { pos, pct, key, at });
      if (wavy) waves.wake();
      if (aimed?.el === el) point();
      if (!skin || !old || old.key !== key || held.has(el) || at < quiet || at - old.at > 3000) return;
      const moved = pos - old.pos - rate * (at - old.at) / 1000;
      if (Math.abs(moved) < 2.5 + rate || Math.abs(pct - old.pct) < 0.3) return;
      quiet = at + 250;
      leap(el, old.pct, pct);
    }
    function hold(el) {
      const old = seen.get(el);
      if (!skin || !old || held.has(el)) return;
      held.set(el, old);
      if (wavy) waves.hold(el, old.pct);
      else if (skin.trail > 0) el.style.setProperty("--yqk-trail", old.pct + "%");
    }
    function drag(el, pct) {
      const from = held.get(el);
      if (from) el.classList.toggle("is-gain", pct > from.pct);
      if (wavy) waves.wake();
    }
    // 松手后等后端确认期间，旧位置的上报不再触发一次残影。
    function release(el, to) {
      const from = held.get(el);
      held.delete(el);
      if (aimed?.el === el) point();
      el.style.removeProperty("--yqk-trail");
      if (wavy) waves.hold(el, null);
      if (!from || !to || !skin) return;
      seen.set(el, { ...from, ...to, at: performance.now() });
      quiet = performance.now() + 1500;
      leap(el, from.pct, to.pct);
    }
    // 斜切样式卡住缓冲时扫一道光。刚跳转完的短暂加载不算。波浪样式一直泛红到恢复。
    function state(next) {
      const began = next.stalled && !stalled;
      stalled = next.stalled;
      if (waves) waves.state(next);
      if (!began || !skin || wavy || performance.now() < quiet + 1500) return;
      run(tracks[0], "wave", [{ "--yqk-wave": "-20%" }, { "--yqk-wave": "120%" }], { duration: 900, easing: "ease-out" });
    }

    function hide() {
      if (!aimed) return;
      tip.hidden = true;
      aimed = null;
      stack.classList.remove("is-aimed");
    }
    // Shift 可以在鼠标静止时改变跳转范围，拖动中则由按下时的手势决定。
    function modifier(e) {
      if (!aimed || e.key !== "Shift" || aimed.shiftKey === e.shiftKey) return;
      aimed.shiftKey = e.shiftKey;
      point();
    }
    const options = { signal: abort.signal };
    global.addEventListener("keydown", modifier, options);
    global.addEventListener("keyup", modifier, options);
    global.addEventListener("blur", hide, options);
    for (const el of tracks) {
      const target = e => {
        const box = el.getBoundingClientRect(), thumb = thumbOf(el);
        if (el.disabled || box.width <= thumb || !(Number(el.max) > 0)) return hide();
        const at = clamp((e.clientX - box.left - thumb / 2) / (box.width - thumb), 0, 1);
        aimed = { el, at, shiftKey: e.shiftKey };
        point();
        stack.classList.add("is-aimed");
      };
      el.addEventListener("pointermove", target, options);
      el.addEventListener("pointerdown", target, options);
      el.addEventListener("pointerleave", hide, options);
      el.addEventListener("pointercancel", hide, options);
    }

    return {
      follow, hold, drag, release, state,
      hide() { hide(); leave(); },
      apply(look) {
        const wave = waves ? paintWave(shell, look.wavebar) : null;
        wavy = Boolean(wave);
        skin = wave || paint(shell, look.seekbar);
        if (wave) paint(shell, null);
        if (waves) waves.set(wave);
        for (const el of tracks) {
          held.delete(el);
          el.classList.remove("is-gain");
          el.style.removeProperty("--yqk-trail");
        }
      },
      destroy() { abort.abort(); leave(); for (const el of [tip, aim, span]) el.remove(); if (waves) waves.destroy(); }
    };
  }

  // 插件详情里的样张：两条示例进度，不连播放器。第一条是主进度，第二条是房间里的个人进度。
  function sample(box) {
    const stack = box.querySelector(".yqk-seek-stack"), bars = Array.from(stack.querySelectorAll(".yqk-range"));
    const waves = global.YqkWave?.create(stack, bars, el => el === bars[1]);
    const abort = new AbortController();
    sense(stack, bars, waves, abort.signal);
    let skin = null, wavy = false;
    return {
      paint(kind, values) {
        const wave = waves ? paintWave(box, kind === "wavebar" ? values : null) : null;
        wavy = Boolean(wave);
        skin = wave || paint(box, kind === "seekbar" ? values : null);
        if (wave) paint(box, null);
        if (waves) {
          waves.set(wave);
          waves.state({ playing: wavy, stalled: false });
          setTimeout(waves.wake, 120);        // 详情页淡入的头一帧完全透明，波浪会当作看不见而停下
        }
        return Boolean(skin);
      },
      jump() {
        const from = parseFloat(bars[0].style.getPropertyValue("--v")), to = from > 50 ? 30 : 68;
        bars[0].style.setProperty("--v", to + "%");
        if (wavy) waves.jump(bars[0], from, to);
        else if (skin) recede(bars[0], from, to, skin.trail);
      },
      destroy() { abort.abort(); if (waves) waves.destroy(); }
    };
  }

  global.YqkSeekbar = { mount, paint, paintWave, recede, sample };
})(window);
