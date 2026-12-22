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

  function mount({ shell, stack, tracks, time }) {
    let skin = null, wavy = false, quiet = 0, stalled = false;
    const waves = global.YqkWave?.create(stack, tracks, el => el === tracks[0] && Boolean(el.closest(".is-personal-scope")));
    const seen = new Map(), held = new Map();
    const abort = new AbortController();
    const tip = document.createElement("span");
    tip.className = "yqk-seek-tip yqk-num";
    tip.setAttribute("aria-hidden", "true");
    tip.hidden = true;
    stack.append(tip);

    const leap = (el, from, to) => wavy ? waves.jump(el, from, to) : recede(el, from, to, skin.trail);

    // 正常走时、长时间没有上报和换片都不算跳转。
    function follow(el, { pos, pct, key, rate }) {
      const at = performance.now(), old = seen.get(el);
      seen.set(el, { pos, pct, key, at });
      if (wavy) waves.wake();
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

    const hide = () => { tip.hidden = true; };
    for (const el of tracks) {
      const options = { signal: abort.signal };
      el.addEventListener("pointermove", e => {
        const max = Number(el.max);
        if (el.disabled || !(max > 0)) return hide();
        const box = el.getBoundingClientRect(), base = stack.getBoundingClientRect();
        const thumb = el.id === "yqk-seek-public" ? 9 : 11;     // 与滑块的换算一致
        const at = clamp((e.clientX - box.left - thumb / 2) / (box.width - thumb), 0, 1);
        const text = time(el, Math.round(at * max), e);
        if (tip.textContent !== text) tip.textContent = text;
        tip.hidden = false;
        const half = tip.offsetWidth / 2;
        tip.style.left = clamp(e.clientX - base.left, half, Math.max(half, base.width - half)) + "px";
      }, options);
      el.addEventListener("pointerleave", hide, options);
      el.addEventListener("pointercancel", hide, options);
    }

    return {
      follow, hold, drag, release, state, hide,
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
      destroy() { abort.abort(); tip.remove(); if (waves) waves.destroy(); }
    };
  }

  // 插件详情里的样张：两条示例进度，不连播放器。第一条是主进度，第二条是房间里的个人进度。
  function sample(box) {
    const stack = box.querySelector(".yqk-seek-stack"), bars = Array.from(stack.querySelectorAll(".yqk-range"));
    const waves = global.YqkWave?.create(stack, bars, el => el === bars[1]);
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
      destroy() { if (waves) waves.destroy(); }
    };
  }

  global.YqkSeekbar = { mount, paint, paintWave, recede, sample };
})(window);
