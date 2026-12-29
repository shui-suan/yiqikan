/* 排片只调顺序。整理的范围和撤销凭证由本机片单提供，不在分页列表里猜。 */
(function (global) {
  "use strict";
  function create({ st, client, esc, icon, syncCall, showToast, dropToast, openDrawer, closeDrawer, renderDrawer, fetchTrashQuietly }) {
    let pending = false, undo = null;
    const anchor = room => room ? st.room.currentItemId :
      (st.playback.loaded && !st.room.following && !st.room.replay ? st.playback.item_id ?? null : null);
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
    return { entry, rows, body, press };
  }
  global.YqkOrganize = { create };
})(window);
