/* 普通放映窗和全屏激光笔。房间只收到影片坐标，透明层只收到本机画框、笔号、点阵。 */
(function (global) {
  "use strict";
  const LIFE = 2000;
  const valid = p => Array.isArray(p) && p.length === 2 && p.every(n => Number.isFinite(n) && n >= 0 && n <= 1);

  // slot 是播放器窗口。mpv 报告的 osd-dimensions 包含黑边、比例覆盖与裁切缩放；
  // 旧宿主没有画框时，按最近收到的影片比例居中适配。
  function geometry({ left, top, width, height }, videoRect, aspect) {
    if (!(width > 0 && height > 0)) return null;
    const parts = typeof videoRect === "string" ? videoRect.split(",").map(Number) : [];
    let [x, y, w, h] = parts;
    if (parts.length !== 4 || !parts.every(Number.isFinite) || !(w > 0 && h > 0)) {
      if (!(aspect > 0)) return null;
      w = Math.min(1, height * aspect / width);
      h = Math.min(1, width / aspect / height);
      x = (1 - w) / 2;
      y = (1 - h) / 2;
    }
    return { left, top, width, height, x: x * width, y: y * height, w: w * width, h: h * height };
  }
  function point(rect, at) {
    if (!rect || !at) return null;
    const x = at.x - rect.left, y = at.y - rect.top;
    if (x < 0 || y < 0 || x > rect.width || y > rect.height) return null;
    const p = [(x - rect.x) / rect.w, (y - rect.y) / rect.h];
    return valid(p) ? p.map(n => +n.toFixed(5)) : null;
  }

  function stage(root) {
    const pen = document.createElement("canvas"), ink = pen.getContext("2d"), strokes = new Map();
    pen.className = "yqk-laser";
    pen.hidden = true;
    pen.setAttribute("aria-hidden", "true");
    root.append(pen);
    let frame = 0, rect;
    const colors = ["#ff395e", "#00d8e2", "#ff9b20", "#9b64ff", "#22dd90", "#ff65c1"];
    function clear() {
      cancelAnimationFrame(frame);
      frame = 0;
      strokes.clear();
      pen.hidden = true;
      pen.dataset.pens = "0";
      pen.width = 1;                  // 松手释放高分屏的整帧缓存
    }
    function paint() {
      frame = 0;
      const t = performance.now();
      for (const [id, path] of strokes) {
        while (path.length && t - path[0].time >= LIFE) path.shift();
        if (!path.length) strokes.delete(id);
      }
      if (!strokes.size) return clear();
      pen.dataset.pens = String(strokes.size);
      const { left, top, width, height, x, y, w, h } = rect;
      const k = Math.min(devicePixelRatio || 1, 2, 2560 / width, 1600 / height);
      const pw = Math.max(1, Math.round(width * k)), ph = Math.max(1, Math.round(height * k));
      if (pen.width !== pw) pen.width = pw;
      if (pen.height !== ph) pen.height = ph;
      Object.assign(pen.style, { left: left + "px", top: top + "px", width: width + "px", height: height + "px" });
      pen.hidden = false;
      ink.save();
      ink.scale(pw / width, ph / height);
      ink.clearRect(0, 0, width, height);
      ink.beginPath(); ink.rect(x, y, w, h); ink.clip();
      ink.lineJoin = ink.lineCap = "round";
      for (const [id, path] of strokes) {
        const color = colors[id % colors.length];
        // 以时间段合并线条，避免每个点单独光晕模糊。
        let i = 0;
        while (i < path.length - 1) {
          const a = path[i], alpha = 1 - (t - a.time) / LIFE;
          ink.beginPath(); ink.moveTo(x + w * a.u, y + h * a.v);
          do {
            const b = path[++i];
            ink.lineTo(x + w * b.u, y + h * b.v);
          } while (i < path.length - 1 && path[i].time - a.time < 130);
          ink.strokeStyle = color;
          ink.lineWidth = 10; ink.globalAlpha = alpha * .23; ink.stroke();
          ink.lineWidth = 4; ink.globalAlpha = alpha; ink.stroke();
          ink.strokeStyle = "#fff"; ink.lineWidth = 1.5; ink.globalAlpha = alpha * .94; ink.stroke();
        }
        const tip = path.at(-1), px = x + w * tip.u, py = y + h * tip.v;
        const dot = (r, c, a) => {
          ink.fillStyle = c;
          ink.globalAlpha = a * Math.min(1, (LIFE - t + tip.time) / 600);
          ink.beginPath(); ink.arc(px, py, r, 0, 2 * Math.PI); ink.fill();
        };
        dot(13, color, .19); dot(8, color, .48); dot(5, color, 1); dot(3, "#fff", 1);
      }
      ink.restore();
      frame = requestAnimationFrame(paint);
    }
    function tell(msg) {
      if (msg.reset) return clear();
      if (!Number.isInteger(msg.id) || msg.id < 0 || msg.id > 50) return;
      if (msg.end) {
        strokes.delete(msg.id);
        if (!strokes.size) clear();
        return;
      }
      if (!msg.rect || !Array.isArray(msg.pts) || !msg.pts.length || msg.pts.length > 12 || !msg.pts.every(valid)) return;
      // 冷启动透明层可能要等一会儿，队列中已经淡完的笔迹不能再闪回来。
      const remaining = msg.until - Date.now();
      if (!(remaining > 0)) return;
      rect = msg.rect;
      const path = strokes.get(msg.id) || [], time = performance.now() + Math.min(0, remaining - LIFE);
      for (const [u, v] of msg.pts) path.push({ u, v, time });
      if (path.length > 480) path.splice(0, path.length - 480);
      strokes.set(msg.id, path);
      if (!frame) frame = requestAnimationFrame(paint);
    }
    return { pen, tell, destroy() { clear(); pen.remove(); } };
  }

  function create({ st, shell, slot, track, lend, call, visible, aspect, me }) {
    let own, held, scene, dead = false, seen = 0;
    const room = () => st.room;
    const measured = () => geometry(slot.getBoundingClientRect(), st.playback.video_rect, aspect());
    function live() {
      const r = room(), p = st.playback;
      return r.active && r.laser && r.following && r.session && r.currentItemId != null && r.members.length > 1 &&
        !r.loading && !r.waiting && !r.connecting && !p.buffering && p.loaded && p.ready !== false && p.has_video !== false &&
        !st.pip && !st.companion && st.connected && st.role !== "panel" && st.playerVisible !== false && !document.hidden && visible();
    }
    async function show(data) {
      const message = { t: "laser", until: Date.now() + LIFE, ...data };
      if (await lend(message) || dead) return;
      if (!own) { own = stage(document.body); own.pen.classList.add("in-page"); }
      own.tell(message);
    }
    function sync() {
      const r = room(), key = live() ? [r.session, r.currentItemId, r.clock?.rev, st.playback.entry] : null;
      if (!key || !scene || !key.every((v, i) => v === scene[i])) {
        end();
        if (seen > performance.now()) show({ reset: true });
        scene = key; seen = 0;
      } else if (st.locked) end();
    }
    function send(op, pts) {
      const r = room();
      if (held.room_session !== r.session || held.room_item_id !== String(r.currentItemId)) return;
      call("room.laser", { room_session: held.room_session, room_item_id: held.room_item_id, op, ...(pts ? { pts } : {}) }).catch(() => {});
    }
    function flush() {
      sync();
      if (!held || !held.last) return;
      const t = performance.now(), batch = held.batch;
      if (!batch.length && t - held.sent < 360) return;
      if (!batch.length) {
        const rect = measured();
        if (!rect) return lift();
        show({ id: 0, pts: [held.last], rect });
      }
      const pts = batch.length > 12 ? Array.from({ length: 12 }, (_, i) => batch[Math.ceil((i + 1) * batch.length / 12) - 1]) : batch;
      send("move", batch.length ? pts : [held.last]);
      held.batch = [];
      held.sent = t;
    }
    function lift() {
      if (!held?.last) return;
      held.last = null;
      held.batch = [];
      show({ id: 0, end: true });
      if (held.sent != null) send("end");
      held.sent = null;
    }
    function end() {
      if (!held) return;
      lift();
      clearInterval(held.timer);
      held = null;
      shell.classList.remove("laser-pen");
      track(false);
    }
    function move(at) {
      if (!held) return;
      sync();
      if (!held) return;
      const rect = measured(), p = point(rect, at);
      if (!p) return lift();
      if (held.last && p[0] === held.last[0] && p[1] === held.last[1]) return;
      held.last = p;
      if (held.batch.length < 60) held.batch.push(p); else held.batch[59] = p;
      show({ id: 0, pts: [p], rect });
      if (held.sent == null) flush();
    }
    function key(e) {
      sync();
      if (!scene || st.locked) return false;
      e.preventDefault();
      if (e.repeat || held) return true;
      shell.classList.add("laser-pen");
      const stroke = held = { room_session: room().session, room_item_id: String(room().currentItemId), batch: [], timer: setInterval(flush, 60) };
      track(true, false).then(at => { if (held === stroke) move(at); });
      return true;
    }
    function heard(d) {
      const r = room();
      if (!d || d.by === me() || d.room_session !== r.session || d.room_item_id !== String(r.currentItemId)) return;
      const id = r.members.findIndex(m => m.name === d.by) + 1;
      if (!id) return;
      if (d.op === "end") { if (seen > performance.now()) show({ id, end: true }); return; }
      if (d.op !== "move" || !Array.isArray(d.pts) || !d.pts.length || d.pts.length > 12 || !d.pts.every(valid)) return;
      sync();
      const rect = scene && measured();
      if (!rect) return;
      seen = performance.now() + LIFE;
      show({ id, pts: d.pts, rect });
    }
    return { sync, key, end, move, heard, get holding() { return !!held; }, destroy() { end(); dead = true; own?.destroy(); } };
  }

  global.YqkLaser = { create, geometry, point };
  if (document.documentElement.hasAttribute("data-hall-layer")) {
    const line = new BroadcastChannel("yqk.hall"), layer = stage(document.body);
    line.onmessage = e => { if (e.data?.t === "laser") layer.tell(e.data); };
  }
})(window);
