/* 跳得远了，给十秒反悔。跳片头、点书签、拖进度条共用一条提示，写明跳到哪、带没带上大家。
 * 能不能撤、撤回哪里由后端说了算：朋友后来又跳到别处，旧的那次就作废，不会把他的位置盖掉。
 */
(function (global) {
  "use strict";
  const KEY = "yqk.intro", FAR = 15;                        // 挪动不到 15 秒的不算，±5 秒按几下不用提示
  const LATE = 300, SHORT = 600;                            // 只在开头五分钟、片长超过十分钟时露出「跳片头」

  /** root 是那条提示，laid() 是它露面或收起了。intro() 现在正在片头里就给出正片从哪开始，past() 片头已经放过了，都按影片自己标的章节。 */
  function create({ st, client, fmt, root, notice, showToast, laid, intro = () => null, past = () => false }) {
    const read = () => { try { return localStorage.getItem(KEY) || ""; } catch (_) { return ""; } }, sane = n => Number.isInteger(n) && n >= 1 && n <= 600;
    const smart = () => st.player?.capabilities?.chapters === true;              // 旧宿主不认章节，只能按秒跳
    let seconds = sane(Number(read())) ? Number(read()) : 90, own = sane(Number(read())), turn = 0, undo = null, until = 0, timer = 0, box = null, busy = false;
    const words = root.querySelector("span"), button = root.querySelector("button");
    const on = () => { const pb = st.playback; return st.player?.capabilities?.seek_undo === true && pb.loaded && pb.ready !== false && !pb.live && pb.dur > 0 && Number.isInteger(pb.entry); };
    const auto = () => smart() && !own, far = () => auto() ? 90 : seconds;
    const early = () => on() && !st.playback.ended && (auto() && intro() != null || st.playback.dur > SHORT && st.playback.pos < LATE && !(auto() && past()));
    const together = () => st.room.active && st.room.following && !st.room.waiting && !st.room.loading && st.room.canControl !== false;

    function hide() {
      turn++;
      undo = null;
      clearInterval(timer);
      if (root.hidden) return;
      root.hidden = true;
      laid();
    }
    function show(got, text) {
      undo = got;
      until = performance.now() + got.remaining_ms;
      if (words.textContent !== text) words.textContent = text;
      button.disabled = got.pending;
      clearInterval(timer);
      timer = setInterval(count, 250);
      root.hidden = false;
      count();
    }
    function count() {
      const left = until - performance.now();
      if (left <= 0) return hide();
      const label = "撤销 " + Math.ceil(left / 1000);
      if (button.textContent !== label) button.textContent = label;
      laid();                                              // 顺便看看要不要给进度条的预览让位
    }
    /** 刚跳完，问一下还能不能撤。大家一起跳的要等房间确认，先把提示摆出来。 */
    async function ask(to, first, name = "") {
      const entry = st.playback.entry, mine = ++turn;
      const text = got => "跳到 " + fmt(to) + (got.scope === "room" ? "，大家一起" : st.room.active ? "，只有你" : "") + (name && " · " + name);
      for (let i = 0; i < 6 && mine === turn; i++) {
        let got = i ? null : first;
        if (!got) try { got = (await client.request("control.seek_state", { entry })).undo; } catch (_) { return; }      // 问不到就算了，跳转本身是成的
        if (mine !== turn || entry !== st.playback.entry) return;
        if (!got) return hide();
        show(got, text(got));
        if (!got.pending) return;
        await new Promise(done => setTimeout(done, 400));
      }
    }
    /** 页面上每次跳转成功后叫一声。from、to 是秒。 */
    const seeked = (from, to) => on() && Math.abs(to - from) >= FAR ? ask(to) : undefined;
    /** 跳章节这类，后端已经把怎么撤一起带回来了，多近都给反悔。 */
    const landed = (to, first, name) => on() && first ? ask(to, first, name) : notice("跳到 " + (name || fmt(to)));

    async function back() {
      if (!undo || undo.pending || busy) return;
      const { undo_id } = undo;
      busy = button.disabled = true;
      try {
        await client.request("control.undo_seek", { entry: st.playback.entry, undo_id });
        hide();
        notice("回到刚才那里了");
      } catch (err) {
        if (err?.code === "BUSY") { button.disabled = false; return; }
        hide();
        showToast("warn", err?.code === "STALE_SEEK" ? "撤不回去了，进度后来又变过" : err?.message || "没能撤回");
      } finally { busy = false; }
    }
    async function skip(scope) {
      if (busy || !on()) return;
      const { entry, pos } = st.playback, r = st.room, room = r.active ? { room_session: r.session, room_item_id: String(r.currentItemId) } : {};
      busy = true;
      try {
        const got = await client.request("control.skip_intro", { entry, seconds: far(), ...(smart() ? { smart: auto() } : {}), ...(r.active ? { scope: scope || "personal" } : {}), ...room });
        if (entry !== st.playback.entry) return;
        // 大家一起跳又没找到片头时，回来的是房间的时间，换算成自己这边的
        const to = typeof got?.target !== "number" ? pos + far() : got.target + (scope === "room" && !got.chapter ? r.sourceOffset || 0 : 0);
        if (got?.undo) ask(to, got.undo, got.chapter ? "正片" : ""); else notice(got?.chapter ? "跳到正片 " + fmt(to) : "跳过 " + far() + " 秒");
        return true;
      } catch (err) { showToast("warn", err?.message || "没能跳过去"); }
      finally { busy = false; }
    }

    // ------------------------------------------------ 弹层
    const PICKS = [60, 90, 120];
    function open(host) { box = host; paint(); }
    function paint() {
      if (!box?.isConnected) { box = null; return; }
      const pick = (v, text, lit) => `<button type="button" class="yqk-btn sm plain" data-intro="${v}" aria-pressed="${lit}">${text}</button>`;
      box.innerHTML = `<div class="tool-seg" role="group" aria-label="跳过多久">${smart() ? pick("auto", "自动", !own) : ""}${PICKS.map(n => pick(n, n + " 秒", !auto() && n === seconds)).join("")}</div>
        <label class="intro-own">自定<input type="number" name="intro" min="1" max="600" step="1" value="${far()}" aria-label="跳过几秒">秒</label>
        <div class="replay-big">${st.room.active ? (together() ? '<button type="button" class="yqk-btn sm primary" data-intro="room">大家一起跳</button>' : "") + '<button type="button" class="yqk-btn sm plain" data-intro="me">只有我跳</button>'
          : '<button type="button" class="yqk-btn sm primary" data-intro="me">跳过去</button>'}</div>
        <small></small>`;
      explain();
    }
    /** 片头是影片自己标的才认得出来，说清楚这回会跳到哪。 */
    function explain() {
      const line = box?.querySelector("small"), end = intro();
      const text = (!auto() ? "从现在的位置往后跳。" : end != null ? "这部标了片头，跳到正片 " + fmt(end) + "。" : "片子标了片头就跳到正片，没标就往后跳 90 秒。") + "跳错了十秒内能撤销。";
      if (line && line.textContent !== text) line.textContent = text;
    }
    /** 传 "auto" 就是跟着影片标的片头走。 */
    function set(n) {
      if (n !== "auto" && !sane(n)) return false;
      own = n !== "auto";
      if (own) seconds = n;
      try { localStorage.setItem(KEY, String(n)); } catch (_) { /* 只是记住习惯 */ }
      return true;
    }
    /** 返回真表示跳了，弹层可以收起。 */
    async function click(target) {
      const what = target.dataset.intro;
      if (what === "auto" || Number(what)) { set(Number(what) || what); paint(); return false; }
      const field = box?.querySelector("[name=intro]");
      if (field && (!auto() || field.value !== field.defaultValue) && !set(Number(field.value))) { showToast("warn", "请填 1 到 600 秒"); return false; }
      return skip(what === "room" ? "room" : "personal");
    }
    button.addEventListener("click", () => { button.blur(); back(); });
    let entry = null;
    return { on, early, seeked, landed, skip, open, click, hide,
      /** 按钮上的说明。found 是正在片头里，按下去就到正片。 */
      tip() { const end = auto() ? intro() : null; return { found: end != null, text: (end != null ? "跳到正片 " + fmt(end) : auto() ? "跳过片头" : "往后跳 " + seconds + " 秒") + "，跳错了能撤销" }; },
      typing(input) { if (set(Number(input.value))) { for (const b of box.querySelectorAll(".tool-seg [data-intro]")) b.setAttribute("aria-pressed", String(Number(b.dataset.intro) === seconds)); explain(); } },
      watch() { if (st.playback.entry !== entry) { entry = st.playback.entry; hide(); } if (box) explain(); },
      close() { box = null; }, destroy() { clearInterval(timer); } };
  }
  global.YqkJump = { create };
})(window);
