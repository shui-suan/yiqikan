/* 排片只调顺序。整理的范围和撤销凭证由本机片单提供，不在分页列表里猜。 */
(function (global) {
  "use strict";
  function create({ st, client, esc, icon, syncCall, showToast, dropToast, openDrawer, closeDrawer, renderDrawer, fetchTrashQuietly,
                    itemLabel, playPersonal, playRoom }) {
    let pending = false, undo = null;
    const anchor = room => room ? st.room.currentItemId :
      (st.playback.loaded && !st.room.following && !st.room.replay ? st.playback.item_id ?? null : null);
    const die = '<svg aria-hidden="true" viewBox="0 0 24 24" width="17" height="17" fill="currentColor">' +
      '<rect x="3" y="3" width="18" height="18" rx="5" stroke="currentColor" stroke-width="1.8" fill="none"/>' +
      '<circle cx="8" cy="8" r="1.5"/><circle cx="16" cy="8" r="1.5"/><circle cx="12" cy="12" r="1.5"/>' +
      '<circle cx="8" cy="16" r="1.5"/><circle cx="16" cy="16" r="1.5"/></svg>';
    function source(scope) {
      const room = scope === "room", r = st.room, q = st.queue;
      const cur = anchor(room);
      return { room, items: room ? r.playlist : q.items, total: room ? r.playlistTotal : q.total,
        sample: room ? r.waitingSample : q.waiting_sample, rev: room ? r.playlistRev : q.rev,
        current: cur == null ? null : String(cur), session: room ? r.session : null,
        blocked: room && (!r.active || r.connecting || !r.canControl) };
    }
    function available(src) {
      if (src.items.length < src.total && src.sample) return src.sample.filter(id => String(id) !== src.current).length >= 2;
      let count = 0;
      for (const item of src.items)
        if (!item.played && String(item.id) !== src.current && ++count === 2) return true;
      return false;
    }
    function rollEntry(scope) {
      return available(source(scope)) ? `<button type="button" class="yqk-btn quiet sm yqk-roll-draw"
        data-act="queue-roll" data-scope="${scope}" aria-label="随手抽一部" title="随手抽一部">${die}<span>随手抽一部</span></button>` : "";
    }
    function rollKey(scope) {
      const s = source(scope);
      return [s.rev, s.total, s.session, s.current, s.blocked];
    }
    function valid(d, src) {
      if (d.rev !== src.rev || d.total !== src.total || d.current !== src.current || d.session !== src.session) return false;
      // Some older / simulated sessions have no revision. Re-check the selected row and its slot.
      const row = src.items[d.offset];
      return (row ? !row.played && String(row.id) === d.id : src.rev != null && src.items.length < src.total);
    }
    async function draw(scope, previous) {
      const s = source(scope), before = st.drawer;
      if (!available(s)) return showToast("info", "至少要有两部待看的影片");
      let item, count, next, offset;
      if (s.items.length === s.total) {
        const picks = [];
        count = 0;
        s.items.forEach((it, i) => {
          if (it.played || String(it.id) === s.current) return;
          count++;
          if (String(it.id) !== previous) picks.push(i);
        });
        offset = picks[Math.floor(Math.random() * picks.length)];
        item = s.items[offset];
        next = offset === s.items.findIndex(x => String(x.id) === s.current) + 1;
      } else {
        // A large list can have over 20 pages. Sample the complete snapshot locally in one request.
        const roll = { current: s.current, previous: previous ?? null };
        const page = s.room ? await syncCall("room.playlist", { roll, room_session: s.session }) :
          await client.request("queue.list", { roll });
        if (st.drawer !== before || s.session !== source(scope).session) return;
        if (!page?.roll || page.rev !== s.rev || page.total !== s.total || page.items.length !== 1)
          return showToast("info", "片单已变化，请重新抽取");
        item = page.items[0];
        offset = page.offset;
        ({ count, next } = page.roll);
      }
      const d = { type: "roll", scope, count, next, offset, id: String(item.id), item,
        rev: s.rev, session: s.session, total: s.total, current: s.current };
      if (!valid(d, source(scope))) return showToast("info", "片单已变化，请重新抽取");
      openDrawer(d);
    }
    function rollBody(d) {
      const s = source(d.scope);
      if (!valid(d, s)) return '<p class="yqk-tidy-note" role="status">片单或正在播放的影片变了，请回片单重新抽取。</p>';
      const reason = s.blocked ? "没有控制权，只抽着玩" : d.next ? (s.current == null ? "已在队首" : "已是下一部") : "";
      const name = itemLabel(d.item), hidden = name === "（隐藏的文件名）";
      return `<div class="yqk-roll" data-id="${esc(d.id)}">
        <div class="yqk-roll-ticket" aria-live="polite">
          <small>${s.room ? "房间片单" : "我的片单"} · ${d.count} 部待看${hidden ? " · 片名已隐藏" : ""}</small>
          <strong class="yqk-roll-title">${hidden ? "片单第 " + (d.offset + 1) + " 部" : esc(name)}</strong>
        </div>
        <div class="yqk-roll-actions">
          <button class="yqk-btn primary" type="button" data-act="roll-play"${s.blocked ? " disabled" : ""}>${icon("play", 13)}立即播放</button>
          <button class="yqk-btn plain" type="button" data-act="roll-next"${reason ? " disabled" : ""}>${!s.blocked && d.next ? reason : "排到下一部"}</button>
        </div>
        <div class="yqk-roll-foot"><small>${s.blocked ? reason : "片单顺序没变"}</small>
          <button class="yqk-btn quiet sm" type="button" data-act="roll-again">${die}再抽一次</button>
        </div></div>`;
    }
    function rows(scope, items) {
      const room = scope === "room", current = anchor(room);
      const pos = current == null ? -1 : items.findIndex(x => String(x.id) === String(current));
      const next = current == null ? 0 : pos < 0 ? -1 : pos + 1;
      const blocked = room && (!st.room.canControl || st.room.connecting || !st.room.active);
      return (id, i) => {
        const why = blocked ? "暂无房间控制权" : i === pos ? "这部正在播放" :
          i === next ? (current == null ? "已在队首" : "已是下一部") : "";
        const title = why || (current == null ? "排到下一部 · 移到队首" : "排到下一部");
        return `<button type="button" class="yqk-btn quiet sm yqk-row-next" data-act="play-next" data-id="${esc(id)}"
          data-scope="${scope}" aria-label="${title}" title="${title}"${why ? " disabled" : ""}>
          <svg width="16" height="16" viewBox="0 0 18 18" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round">
            <path d="M2 4h14M2 9h6m-6 5h6"/><path d="M12 8v7l5-3.5z" fill="currentColor" stroke="none"/>
          </svg><span>下一部</span></button>`;
      };
    }
    function entry() {
      return st.queue.items.length || undo
        ? '<button type="button" class="yqk-btn quiet sm" data-act="queue-tidy" title="清理已播完、查重整理或清空片单">整理</button>' : "";
    }
    function body(d) {
      if (!d.plan) return '<p class="yqk-tidy-note" role="status">正在检查整份片单…</p>';
      const p = d.plan, mode = d.mode;
      if (mode) {
        const clear = mode === "clear", lost = p[mode + "_evict"];
        return `<div class="yqk-tidy">
          <strong>${clear ? "清空我的片单？" : "移入回收站 " + p[mode] + " 部" + (mode === "played" ? "已播完的影片？" : "重复影片？")}</strong>
          <p>${clear ? "包括当前条目。清空后需在回收站逐条恢复。" :
            (mode === "duplicates" ? "每组优先保留当前影片，否则保留最靠前的一部。同一片源的不同起播时间也算重复。" : "按「已播放」标记整理，包含看过一部分的影片，保留当前影片。") + "完成后可一键撤销。"}</p>
          <p>不删除原文件。临时片库条目只能在本次连接期间恢复。</p>
          ${lost ? `<p class="yqk-tidy-warn" role="alert">回收站空间不足，最早的 ${lost} 条旧记录将永久移除，撤销也无法找回。</p>` : ""}
          <div><button class="yqk-btn plain" type="button" data-act="tidy-back">返回</button>
          <button class="yqk-btn primary" type="button" data-act="${clear ? "queue-clear" : "tidy-confirm"}">${clear ? "确认清空" : "移入回收站"}</button></div></div>`;
      }
      function option(kind, name, sub, glyph) {
        return `<button type="button" class="yqk-tidy-option" data-act="tidy-${kind}" ${p[kind] ? "" : "disabled"}>
          ${icon(glyph, 18)}<span><b>${name}</b><small>${sub}</small></span><strong>${p[kind]}</strong></button>`;
      }
      return `<div class="yqk-tidy">
        ${option("played", "清理已播完", "按已播放标记整理，保留当前影片", "check")}
        ${option("duplicates", "查重整理", p.groups ? p.groups + " 组重复片源，优先保留当前影片" : "没有重复片源", "list")}
        <p>统计整份片单。确认后移入回收站，不删除原文件。</p>
        ${undo ? '<button type="button" class="yqk-btn plain sm" data-act="tidy-undo">' + icon("undo", 14) + '撤销上次整理</button>' : ""}
        ${st.queue.items.length ? '<button type="button" class="yqk-btn danger-quiet sm" data-act="tidy-clear">清空我的片单…</button>' : ""}</div>`;
    }
    async function preview() {
      const drawer = { type: "tidy" };
      openDrawer(drawer);
      drawer.plan = await client.request("queue.tidy", { op: "preview" });
      if (st.drawer === drawer) renderDrawer(true);
    }
    async function press(act, id, scope) {
      if (pending) return;
      const d = st.drawer;
      pending = true;
      try {
        if (act === "queue-roll") return await draw(scope);
        if (act.startsWith("roll-")) {
          if (d?.type !== "roll") return;
          const s = source(d.scope);
          if (!valid(d, s)) return closeDrawer();
          if (act === "roll-again") return await draw(d.scope, d.id);
          if (s.blocked) return;
          if (act === "roll-play") {
            closeDrawer();
            return await (s.room ? playRoom(d.id) : playPersonal(d.id, { item: d.item }));
          }
          if (act !== "roll-next" || d.next) return;
          closeDrawer();
          act = "play-next";
          id = d.id;
          scope = d.scope;
        }
        if (act === "play-next") {
          const room = scope === "room", current = anchor(room);
          if (room) {
            if (!st.room.active || st.room.connecting || !st.room.canControl) return;
            await syncCall("room.move", { id, after_current: current == null ? null : String(current) });
          } else {
            await client.request("queue.play_next", { id, current_id: current ?? null });
          }
          showToast("ok", room ? "已请求调整房间片单" : current == null ? "已移到队首" : "已排在当前影片之后");
        } else if (act === "queue-tidy") {
          await preview();
        } else if (act === "tidy-undo" && undo) {
          const result = await client.request("queue.tidy", { op: "undo", undo });
          undo = null;
          if (st.drawer === d && d?.type === "tidy") closeDrawer();
          showToast("ok", `已按原顺序恢复 ${result.count} 部影片`);
          fetchTrashQuietly("personal");
        } else if (d?.type === "tidy" && d.plan) {
          if (act === "tidy-confirm" && ["duplicates", "played"].includes(d.mode)) {
            const result = await client.request("queue.tidy", { op: "apply", token: d.plan.token, mode: d.mode });
            undo = result.undo;
            if (st.drawer === d) closeDrawer();
            showToast("ok", `已将 ${result.count} 部影片移入回收站`, { act: "tidy-undo", label: "撤销" });
            fetchTrashQuietly("personal");
          } else {
            d.mode = act === "tidy-back" ? null : act.slice(5);
            renderDrawer(true);
          }
        }
      } catch (err) {
        if (act === "tidy-undo" && err?.code === "STALE_QUEUE") { undo = null; dropToast(act); }
        if (st.drawer?.type === "tidy" && (act === "queue-tidy" || st.drawer === d)) closeDrawer();
        showToast("error", err?.message || "片单已变化，请重新整理");
      } finally { pending = false; }
    }
    return { entry, rows, body, press, rollEntry, rollKey, rollBody };
  }
  global.YqkOrganize = { create };
})(window);
