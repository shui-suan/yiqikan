/* 片源校准：自己的片源和房间差几秒，只在这台电脑上补，朋友那边不变，也不往房间发。
 * 偏移由后端算、后端生效，这里只说「加减几秒、设成几秒、归零、打板」。打板时的进度也由后端现取。
 */
(function (global) {
  "use strict";
  const LIMIT = 600;
  const tidy = n => Number(n.toFixed(3));
  // 小标和提示写到 0.1 秒就够，精确到毫秒的数在输入框里
  const signed = n => (n > 0 ? "+" : "−") + Math.abs(n).toFixed(1);
  const nudge = n => {
    const hint = "我的画面" + (n > 0 ? "快进 " + n : "倒退 " + -n) + " 秒";
    return `<button type="button" class="yqk-btn sm plain" data-align="${n}" title="${hint}" aria-label="${hint}">${n < 0 ? "−" : "+"}${Math.abs(n)}</button>`;
  };
  const CLAP = '<svg class="clap" viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 10.5h17V20h-17z"/><path class="arm" d="M3.5 10.5V6.8h17v3.7zM8 6.8l2.6 3.7M13.2 6.8l2.6 3.7"/></svg>';

  /** st 是主界面的状态。notice(字) 在画面上闪一句。 */
  function create({ st, client, notice, showToast }) {
    let box = null, busy = false, going = 0, adding = 0;      // going 是正在发的加减，adding 是攒着还没发的
    const value = () => st.room.sourceOffset || 0;
    const apart = () => Math.abs(value()) >= .05;             // 再小看不出来，同步本身就有这点出入

    /** 在房间里看着（或自己回看）房间这一部点播时才用得上。旧版后端不给 source_offset，就不露面。 */
    function on() {
      const r = st.room, pb = st.playback;
      return Boolean(r.active && r.canAlign && r.currentItemId != null && !r.waiting && !r.loading && (r.following || r.replay) &&
        pb.loaded && pb.ready !== false && !pb.live && pb.dur > 0 && Number.isInteger(pb.entry));
    }
    /** 播控栏上的小标。没有偏移、用的也是原片时不占地方。 */
    const chip = () => !on() ? "" : apart() ? "片源 " + signed(value()) + " 秒" : st.room.substitute ? "替代片源" : "";

    async function send(how) {
      const r = st.room, session = r.session;
      const data = await client.request("plugin.call", { plugin_id: "sync", action: "room.source_offset",
        args: { room_session: session, room_item_id: String(r.currentItemId), entry: st.playback.entry, ...how } });
      // 先用回执里的数，不等下一次心跳
      if (st.room.session === session && typeof data?.source_offset === "number") st.room.sourceOffset = data.source_offset;
    }
    async function run(how, told) {
      if (busy || !on()) return false;
      busy = true;
      paint();
      try {
        for (let left = how.step ? 3 : 0; ; left--) {
          try { await send(how); break; }
          catch (err) {                                      // 上一下跳转还没落稳，等一等。没生效过，重发不会加两次
            if (err?.code !== "BUSY" || !left) throw err;
            await new Promise(done => setTimeout(done, 300));
          }
        }
        told?.();
        return true;
      } catch (err) {
        showToast(/^(BUSY|STALE_)/.test(err?.code) ? "warn" : "error", err?.message || "没有校准成功，请再试一次");
        return false;
      } finally { busy = false; paint(); }
    }
    // 连着点几下只发一次总数，画面不用一下一下地找位置
    async function step(n) {
      const room = tidy(value() + going + adding + n);
      if (Math.abs(room) > LIMIT) return;
      adding = tidy(adding + n);
      paint();
      if (busy) return;
      while (adding) {
        going = adding;
        adding = 0;
        const ok = await run({ step: going });
        going = 0;
        if (!ok) adding = 0;
      }
      paint();
    }
    const act = what => {
      if (what === "slate") return run({ calibrate: true }, () => {
        const clap = box?.querySelector(".clap");
        if (clap) { clap.classList.remove("clapped"); void clap.getBoundingClientRect(); clap.classList.add("clapped"); }
        notice(apart() ? "打板！我的片源 " + signed(value()) + " 秒" : "打板！和房间一样");
      });
      if (what === "0") return value() ? run({ reset: true }) : false;
      return step(Number(what));
    };
    function submit() {
      const input = box.querySelector("input"), n = input.value === "" ? NaN : tidy(Number(input.value));
      if (!(Math.abs(n) <= LIMIT)) { showToast("warn", "请填 −600 到 600 之间的秒数"); return input.select(); }
      if (n !== value()) run({ offset: n });
    }

    function open(host) {
      box = host;
      box.innerHTML = `<div class="tool-row"><span>和房间的时间差</span><button type="button" class="yqk-btn sm plain" data-align="0">归零</button></div>
        <form class="align-set" novalidate>${nudge(-1)}${nudge(-.1)}<label><input type="number" step="0.001" min="-${LIMIT}" max="${LIMIT}" aria-label="我的片源和房间差几秒" autocomplete="off"><span>秒</span></label>${nudge(.1)}${nudge(1)}</form>
        <small>画面比朋友慢就加，快就减。</small>
        <div class="align-slate"><ol><li data-ok="room">请朋友停在一个好认的镜头</li><li data-ok="mine">按住 Shift，把进度拖到同一幕</li></ol>
          <button type="button" class="yqk-btn primary sm" data-align="slate">${CLAP}<span>打板对齐房间画面</span></button></div>
        <small class="align-note"></small>`;
      paint();
    }
    /** 原地改字，不重画，拖进度时也不闪。正在填的数不去动它。 */
    function paint() {
      if (!box?.isConnected) { box = null; return; }
      const r = st.room, now = tidy(value() + going + adding), input = box.querySelector("input"), text = String(now);
      if (document.activeElement !== input && input.value !== text) input.value = text;
      const set = (el, name, yes) => { if (el.getAttribute(name) !== String(yes)) el.setAttribute(name, String(yes)); };
      for (const b of box.querySelectorAll("[data-align]")) {
        const what = b.dataset.align;
        set(b, "aria-disabled", what === "slate" ? busy || !r.replay : what === "0" ? !now : Math.abs(now + Number(what)) > LIMIT);
      }
      set(box.querySelector('[data-ok="room"]'), "data-done", Boolean(r.clock?.paused));
      set(box.querySelector('[data-ok="mine"]'), "data-done", Boolean(r.replay));
      const note = (r.substitute ? "正在放你选的替代片源，朋友看不到文件名。" : "") + "只校准自己这边。中间有删减的，过了那段要重新打板。";
      const foot = box.querySelector(".align-note");
      if (foot.textContent !== note) foot.textContent = note;
    }
    return { on, chip, open, paint, act, submit, busy: () => busy, close() { box = null; } };
  }
  global.YqkAlign = { create };
})(window);
