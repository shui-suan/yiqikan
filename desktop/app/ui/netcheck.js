/* 连接诊断：和房间之间快不快、稳不稳、自动对齐了几次。只问自己这台电脑，不往房间发。
 * 打开时每秒看一次，关上就停。复制的摘要由后端按固定字段写，没有地址、邀请码和片名。
 */
(function (global) {
  "use strict";
  const CALM = { normal: "good", sampling: "", waiting: "", latency: "warn", jitter: "warn", buffering: "warn", stale: "warn", offline: "bad" };
  const STATE = { connected: "已连上", connecting: "正在连接", reconnecting: "正在重连", offline: "没连上" };

  function create({ st, client, icon, showToast }) {
    let box = null, timer = 0, asking = false, data = null;
    const on = () => st.player?.capabilities?.room_diagnostics === true && st.room.active;
    // 掉线时旧会话已经作废，不带
    const ask = more => client.request("plugin.call", { plugin_id: "sync", action: "room.diagnostics", args: { ...(st.connected && st.room.session && !st.room.connecting ? { room_session: st.room.session } : {}), ...more } });
    async function look() {
      if (asking || !box?.isConnected) return;
      asking = true;
      try { data = await ask(); }
      catch (err) { if (err?.code !== "STALE_ROOM") data = { status: "offline", advice_code: "offline", advice: err?.message || "没有读到诊断信息" }; }
      finally { asking = false; }
      paint();
    }
    const ms = v => typeof v === "number" ? Math.round(v) + " ms" : "—", n = v => typeof v === "number" ? v + " 次" : "—";
    function open(host) {
      box = host;
      box.innerHTML = `<p class="net-say"><i></i><b></b><span></span></p>
        <dl class="net-rows">${["往返延迟", "忽快忽慢", "缓冲", "重连", "自动对齐"].map(t => `<div><dt>${t}</dt><dd class="yqk-num">—</dd></div>`).join("")}</dl>
        <button type="button" class="yqk-btn sm plain" data-net="copy">${icon("copy", 14)}复制诊断摘要</button>
        <small>摘要里没有地址、邀请码、昵称和片名，可以放心发给别人看。</small>`;
      data = null;
      look();
      clearInterval(timer);
      timer = setInterval(look, 1000);
    }
    /** 只改字，不重画，数字在跳也不闪。 */
    function paint() {
      if (!box?.isConnected || !data) return;
      const set = (el, text) => { if (el.textContent !== text) el.textContent = text; };
      const say = box.querySelector(".net-say"), rows = box.querySelectorAll("dd"), fixed = data.corrections;
      say.dataset.tone = CALM[data.advice_code] ?? "";
      set(say.querySelector("b"), [global.YqkNetwork?.relayText(st.room.relayStatus), STATE[data.status] || STATE.offline].filter(Boolean).join(" · "));
      set(say.querySelector("span"), data.advice || "");
      [ms(data.rtt_ms), ms(data.jitter_ms), n(data.stalls) + (data.buffering ? "，正在缓冲" : ""), n(data.reconnects),
        n(fixed) + (fixed ? "（跳 " + data.seek_corrections + "，调速 " + data.rate_corrections + "）" : "")].forEach((t, i) => set(rows[i], t));
    }
    async function click() {
      try {
        const got = await ask({ export: true });
        await client.request("window.copy_text", { text: got.text });
        showToast("ok", "诊断摘要已复制");
      } catch (err) { showToast("warn", err?.message || "没能复制，请再试一次"); }
    }
    function close() { box = null; clearInterval(timer); }
    return { on, open, click, close, destroy: close };
  }
  global.YqkNetcheck = { create };
})(window);
