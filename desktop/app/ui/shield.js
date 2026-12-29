// The bridge owns the originals. Neither WebView guesses which values to restore.
(function (global) {
  "use strict";
  function create({ st, client, shell, slot, icon, notify, layout, stage }) {
    const frame = document.createElement("div");
    frame.id = "yqk-shield";
    frame.hidden = true;
    // Only the fine edges and the button may carve out native video. The middle
    // of the sides stays free for the native lock and the panel handle.
    frame.innerHTML = ["top", "bottom", "nw", "ne", "sw", "se"].map(edge =>
      '<i class="rim-' + edge + '" aria-hidden="true" data-video-hole></i>').join("") +
      '<button type="button" data-act="shield" data-video-hole aria-label="关闭胆小鬼护盾" aria-keyshortcuts="X">' +
      icon("shield", 15) + '<b>护盾中</b><span>按<kbd>X</kbd>解除</span></button>';
    shell.appendChild(frame);
    let job = null, dead = false;
    const closed = () => st.role === "player" ? st.playerVisible === false : !stage();
    const available = () => st.connected && st.player?.capabilities?.shield && st.playback.entry != null &&
      st.playback.loaded && !st.companion && (st.playback.shield || st.playback.has_video !== false);
    function place() {
      if (frame.hidden) return;
      const r = slot.getBoundingClientRect();
      const rect = [r.left, r.top, r.width, r.height].map(Math.round);
      if (frame.dataset.rect === rect.join()) return;
      frame.dataset.rect = rect.join();
      frame.style.cssText = ["left", "top", "width", "height"].map((k, i) => k + ":" + rect[i] + "px").join(";");
      frame.classList.toggle("small", rect[2] < 460 || rect[3] < 265);
    }
    async function set(on, quiet) {
      const entry = st.playback.entry;
      if (job?.entry === entry) { job.next = on; return; }
      const run = job = { entry, next: on };
      try {
        do {
          on = run.next;
          await client.request("control.shield", { entry, enabled: on });
          if (dead || entry !== st.playback.entry) return;
          if (closed()) run.next = false;
        } while (on !== run.next);
      } catch (e) {
        if (!dead && entry === st.playback.entry && !quiet) notify(e?.message || "暂时无法切换护盾");
      } finally { if (job === run) job = null; }
    }
    function sync() {
      if (dead || st.role === "panel") return;
      const on = st.playback.shield;
      if (closed() && st.connected && (on || job?.next) && st.playback.entry != null) set(false, true);
      const visible = on && stage() && !closed() && !st.pip && !slot.hidden;
      if (frame.hidden === !visible) return;
      frame.hidden = !visible;
      place();
      layout();
    }
    function toggle() {
      if (!available() || st.locked || closed()) return;
      const on = job?.entry === st.playback.entry ? job.next : st.playback.shield;
      return set(!on, false);
    }
    const size = new ResizeObserver(place);
    size.observe(slot);
    shell.addEventListener("yqk-layout", place);
    return { sync, toggle, destroy() {
      dead = true; size.disconnect(); shell.removeEventListener("yqk-layout", place); frame.remove();
    } };
  }
  global.YqkShield = { create };
})(window);
