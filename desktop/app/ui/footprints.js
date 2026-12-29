/* 只有自己的主时间轴显示足迹。画在原生滑块上方，命中仍交给滑块处理。 */
(function (global) {
  "use strict";

  function create({ st, input, marks, replay }) {
    const layer = document.createElement("span");
    layer.className = "yqk-footprints yqk-dots";
    layer.setAttribute("aria-hidden", "true");
    input.parentNode.append(layer);
    input.setAttribute("aria-keyshortcuts", "Control+ArrowLeft Control+ArrowRight");
    input.setAttribute("aria-description", "按 Ctrl 加左右方向键跳到前后足迹，只影响自己");
    let entry, session, film, duration = 0, shift = 0, beats = [], ticket = null;
    let points = [], dirty = false;
    const inside = pos => Number.isFinite(pos) && pos >= 0 && pos <= duration;

    function sync() {
      const p = st.playback, r = st.room;
      const seconds = p.loaded && p.ready !== false && !p.live && Number.isInteger(p.entry) &&
        Number.isFinite(p.dur) && p.dur > 0 ? p.dur : 0;
      const nextSession = r.active ? r.session : null;
      const offset = Number.isFinite(r.sourceOffset) ? r.sourceOffset : 0;
      if (entry !== p.entry || session !== nextSession || film !== r.currentItemId) {
        beats = [];
        entry = p.entry;
        session = nextSession;
        film = r.currentItemId;
        dirty = true;
      }
      if (!dirty && duration === seconds && shift === offset) return;
      duration = seconds;
      shift = offset;
      dirty = false;
      points = [];
      if (duration) {
        // 票上的时刻用陪看票偏移，朋友的心跳用房间打板偏移；书签本来就在本机时间轴上。
        if (ticket?.entry === entry && Array.isArray(ticket.markers)) {
          for (const at of ticket.markers.slice(0, 200)) {
            if (!Number.isFinite(at)) continue;
            const pos = Math.round((at + (ticket.offset || 0)) * 1000) / 1000;
            if (inside(pos)) points.push({ pos, kind: "replay", label: "陪看票" });
          }
        }
        for (const beat of beats) {
          const pos = Math.round((beat.pos + shift) * 1000) / 1000;
          if (inside(pos)) points.push({ pos, kind: "beat", label: beat.label });
        }
      }
      if (!points.length && !layer.childElementCount) return;
      layer.replaceChildren(...points.map(m => {
        const tick = document.createElement("i");
        tick.dataset.kind = m.kind;
        tick.style.setProperty("--at", (m.pos / duration).toFixed(6));
        return tick;
      }));
    }

    replay?.onMarkers(state => {
      const next = state?.loaded ? state : null;
      // 同一版票的答题、回执、走时都不必重画。
      if (next?.entry === ticket?.entry && next?.rev === ticket?.rev && next?.offset === ticket?.offset) return;
      ticket = next;
      dirty = true;
      sync();
    });

    function beat(event, peers, me) {
      sync();
      const r = st.room;
      if (!duration || !session || event.room_session !== session || film == null || peers.length !== 2 ||
          !r.following && !r.replay || r.waiting || r.missingId || r.failed || r.clock?.live ||
          st.playback.loading || st.playback.replacing || !Number.isFinite(event.pos) || event.pos < 0) return;
      const label = peers.includes(me) ? "和" + peers.find(n => n !== me) + "同频" : peers.join(" 和 ") + " 同频";
      if (beats.some(b => b.label === label && Math.abs(b.pos - event.pos) < .5)) return;
      beats.push({ pos: event.pos, label });
      if (beats.length > 60) beats.shift();
      dirty = true;
      sync();
    }

    // 与预览共用一份命中结果。相同位置只跳一次，多个来源同时显示。
    function near(at, width) {
      sync();
      if (!duration || width <= 0) return null;
      let hit = null, gap = 5 / width;
      for (const list of [marks?.points || [], points]) {
        for (const m of list) {
          if (!inside(m.pos)) continue;
          const delta = Math.abs(m.pos / duration - at);
          if (delta > gap) continue;
          if (hit && hit.pos === m.pos) {
            if (hit.label.length < 80) hit.label += " · " + m.label;
          } else {
            hit = { pos: m.pos, label: m.label };
            gap = delta;
          }
        }
      }
      return hit;
    }
    function step(direction) {
      sync();
      if (!duration) return null;
      let hit = null;
      for (const m of points.concat(marks?.points || [])) {
        if (!inside(m.pos) || (m.pos - st.playback.pos) * direction <= .05) continue;
        if (!hit || (hit.pos - m.pos) * direction > 0) hit = m;
      }
      return hit;
    }
    return { sync, near, step, beat };
  }
  global.YqkFootprints = { create };
})(window);
