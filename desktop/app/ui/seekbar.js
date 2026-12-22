/* 进度条外观、跳转残影和悬停时间。
 * 外观完全由播放器绘制，外部只能提供下面六个有范围的数字，不接收样式、脚本或图片。
 * 所有变化都在播控栏现有的高度里完成，视频画面的位置和尺寸不受影响。
 */
(function (global) {
  "use strict";
  const LIMITS = { hue: [0, 360], mine: [0, 360], tint: [0, 1], height: [4, 10], slant: [0, 45], trail: [0, 1.5] };
  const VARS = {
    hue: v => ["--bar-hue", v], mine: v => ["--bar-mine", v], tint: v => ["--bar-tint", v * 100 + "%"],
    height: v => ["--bar-h", v + "px"], slant: v => ["--bar-slant", -v + "deg"]
  };
  const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));

  // 缺项、类型不对时一律当作没有外观，回到默认进度条。
  function clean(raw) {
    if (!raw || typeof raw !== "object") return null;
    const out = {};
    for (const [key, [lo, hi]] of Object.entries(LIMITS)) {
      if (typeof raw[key] !== "number" || !Number.isFinite(raw[key])) return null;
      out[key] = clamp(raw[key], lo, hi);
    }
    return out;
  }

  // 主界面和插件详情里的预览共用这一处。
  function paint(el, raw) {
    const skin = clean(raw);
    el.classList.toggle("bar-skin", Boolean(skin));
    for (const [key, make] of Object.entries(VARS)) {
      const [name, value] = make(skin ? skin[key] : 0);
      if (skin) el.style.setProperty(name, String(value));
      else el.style.removeProperty(name);
    }
    return skin;
  }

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
    let skin = null, quiet = 0;
    const seen = new Map(), held = new Map();
    const abort = new AbortController();
    const tip = document.createElement("span");
    tip.className = "yqk-seek-tip yqk-num";
    tip.setAttribute("aria-hidden", "true");
    tip.hidden = true;
    stack.append(tip);

    // 正常走时、长时间没有上报和换片都不算跳转。
    function follow(el, { pos, pct, key, rate }) {
      const at = performance.now(), old = seen.get(el);
      seen.set(el, { pos, pct, key, at });
      if (!skin || !old || old.key !== key || held.has(el) || at < quiet || at - old.at > 3000) return;
      const moved = pos - old.pos - rate * (at - old.at) / 1000;
      if (Math.abs(moved) < 2.5 + rate || Math.abs(pct - old.pct) < 0.3) return;
      quiet = at + 250;
      recede(el, old.pct, pct, skin.trail);
    }
    function hold(el) {
      const old = seen.get(el);
      if (!skin || !old || held.has(el)) return;
      held.set(el, old);
      if (skin.trail > 0) el.style.setProperty("--yqk-trail", old.pct + "%");
    }
    function drag(el, pct) {
      const from = held.get(el);
      if (from) el.classList.toggle("is-gain", pct > from.pct);
    }
    // 松手后等后端确认期间，旧位置的上报不再触发一次残影。
    function release(el, to) {
      const from = held.get(el);
      held.delete(el);
      el.style.removeProperty("--yqk-trail");
      if (!from || !to || !skin) return;
      seen.set(el, { ...from, ...to, at: performance.now() });
      quiet = performance.now() + 1500;
      recede(el, from.pct, to.pct, skin.trail);
    }
    // 卡住缓冲时提醒一次。刚跳转完的短暂加载不算。
    function wave() {
      if (!skin || performance.now() < quiet + 1500) return;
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
      follow, hold, drag, release, wave, hide,
      apply(raw) {
        skin = paint(shell, raw);
        for (const el of tracks) {
          held.delete(el);
          el.classList.remove("is-gain");
          el.style.removeProperty("--yqk-trail");
        }
      },
      destroy() { abort.abort(); tip.remove(); }
    };
  }

  global.YqkSeekbar = { mount, paint, recede, LIMITS };
})(window);
