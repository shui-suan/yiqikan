/* 只动自己这边的几样小工具：声音早晚、画面比例和旋转、逐帧、循环一段。
 * 比例和旋转在「画面」里，声音早晚和音轨放一起，逐帧和循环在「倍速」里。
 * 现在是多少都由播放器说了算，这里只发「加减多少、换成哪个」，再把回来的数写上。换了片就作废，重新问。
 */
(function (global) {
  "use strict";
  const ASPECTS = [["original", "原样"], ["16:9", "16:9"], ["4:3", "4:3"], ["21:9", "21:9"]];
  const TURNS = [[0, "不转"], [90, "90°"], [180, "180°"], [270, "270°"]];
  const LATE = 10, SHORT = .1;                             // 声音最多错开几秒，循环最短几秒，后端也查
  const FOLLOWING = "跟着房间时用不了，先点「自己看」";

  /** st 是主界面的状态，notice(字) 在画面上闪一句，placed() 弹层高矮变了。 */
  function create({ st, client, track, fmt, icon, notice, showToast, placed }) {
    let entry = null, turn = 0, stepping = false;
    let sound = null, delay = 0, line = Promise.resolve();                       // 声音：弹层里的那块、播放器说的数、排着队的加减
    let picture = null, view = null;
    let play = null, a = null, b = null, looping = false, looped = null, band = null, drawn = "";
    let seen = { pos: 0, at: 0 };                                                // 进度一秒才报一次，中间自己接着数

    const able = name => st.player?.capabilities?.[name] === true;
    const ready = () => { const pb = st.playback; return pb.loaded && pb.ready !== false && Number.isInteger(pb.entry); };
    const tied = () => Boolean(st.room.active && st.room.following);             // 跟着房间放，逐帧和循环会带偏大家
    const can = { delay: () => able("audio_delay") && ready(), view: () => able("video_view") && ready(),
      frame: () => able("frame_step") && ready() && !st.playback.live && st.playback.dur > 0, loop: () => able("ab_loop") && ready() && !st.playback.live && st.playback.dur > 0 };
    const ask = (type, args = {}) => client.request("control." + type, { entry: st.playback.entry, ...args });
    const fail = err => showToast(/^(STALE|PERSONAL|NOT_SEEKABLE)/.test(err?.code) ? "warn" : "error", err?.message || "没有调成，请再试一次");
    const set = (el, name, yes) => { if (el.getAttribute(name) !== String(yes)) el.setAttribute(name, String(yes)); };
    const say = (el, text) => { if (el.textContent !== text) el.textContent = text; };
    const fine = (t, digits = 1) => fmt(t) + (t % 1).toFixed(3).slice(1, 2 + digits);
    function now() {
      const pb = st.playback, gone = pb.paused || pb.buffering ? 0 : Math.min(1.5, (performance.now() - seen.at) / 1000) * (pb.rate || 1);
      return Math.min(pb.dur || Infinity, seen.pos + gone);
    }

    // ------------------------------------------------ 声音早晚
    const nudge = n => {
      const hint = "声音" + (n < 0 ? "提前 " : "延后 ") + Math.abs(n) + " 秒";
      return `<button type="button" class="yqk-btn sm plain" data-tune="delay" data-value="${n}" title="${hint}" aria-label="${hint}">${n < 0 ? "−" : "+"}${Math.abs(n)}</button>`;
    };
    function openSound(host) {
      sound = host;
      host.innerHTML = can.delay() ? `<div class="tool-row"><span>声音早晚</span><button type="button" class="yqk-btn sm plain" data-tune="delay" data-value="0">归零</button></div>
        <div class="tool-sub-shift" role="group" aria-label="声音早晚">${nudge(-.1)}${nudge(-.05)}<output>…</output>${nudge(.05)}${nudge(.1)}</div>
        <small>蓝牙耳机里人说话比嘴型慢，就往减调。只改自己这边。</small>` : "";
      if (can.delay()) shift();
    }
    function paintSound() {
      const out = sound?.isConnected && sound.querySelector("output");
      if (!out) return;
      say(out, delay ? (delay > 0 ? "晚 " : "早 ") + Number(Math.abs(delay).toFixed(3)) + " 秒" : "0 秒");
      for (const el of sound.querySelectorAll("[data-tune]")) set(el, "aria-disabled", Number(el.dataset.value) ? Math.abs(delay + Number(el.dataset.value)) > LATE + 1e-6 : !delay);
    }
    /** 连着按几下，每一下都算数：按顺序发，由播放器在实际的数上加减。不给 step 就只是问一声。 */
    function shift(step) {
      const asked = st.playback.entry;
      return line = line.then(async () => {
        if (asked !== st.playback.entry) return;
        try {
          const got = await ask("audio_delay", step == null ? {} : step ? { step } : { reset: true });
          if (got?.entry !== st.playback.entry) return;
          delay = got.delay;
          paintSound();
        } catch (err) {
          if (asked !== st.playback.entry) return;
          fail(err);
          if (step == null && sound?.isConnected) { sound.replaceChildren(); placed(); }      // 读不到就别摆一排按了没用的
        }
      });
    }

    // ------------------------------------------------ 画面比例和旋转
    const four = (what, title, list) => `<div class="tune-row"><span>${title}</span><div class="tool-seg" role="group" aria-label="画面${title}">${list.map(([v, t]) =>
      `<button type="button" class="yqk-btn sm" data-tune="${what}" data-value="${v}" aria-pressed="false">${t}</button>`).join("")}</div></div>`;
    function openPicture(host) {
      picture = host;
      host.innerHTML = can.view() ? four("aspect", "比例", ASPECTS) + four("rotation", "旋转", TURNS) + "<small>只改自己这边，换片后还原。</small>" : "";
      if (can.view()) look();
    }
    async function look(change) {
      const mine = ++turn, asked = st.playback.entry;
      if (change && view) { view = { ...view, ...change }; paintPicture(); }                 // 先亮起来，回来的数再对一遍
      try {
        const got = await ask("video_view", change);
        if (mine !== turn || got?.entry !== st.playback.entry) return;
        view = { aspect: got.aspect, rotation: got.rotation };
        paintPicture();
      } catch (err) {
        if (asked !== st.playback.entry) return;
        fail(err);
        if (change && mine === turn) look();
      }
    }
    function paintPicture() {
      if (!picture?.isConnected || !view) return;
      for (const el of picture.querySelectorAll("[data-tune]")) set(el, "aria-pressed", String(view[el.dataset.tune]) === el.dataset.value);
    }

    // ------------------------------------------------ 逐帧和循环
    function openPlay(host) {
      play = host;
      const frame = can.frame(), loop = can.loop();
      host.innerHTML = (frame ? `<div class="tune-row"><span>逐帧</span><div class="tune-frame"><button type="button" class="yqk-btn sm plain" data-tune="frame" data-value="-1" title="退一帧（,）" aria-label="退一帧">${icon("back", 14)}</button><output></output><button type="button" class="yqk-btn sm plain" data-tune="frame" data-value="1" title="进一帧（.）" aria-label="进一帧">${icon("right", 14)}</button></div></div>` : "") +
        (loop ? `<div class="tune-row"><span>循环</span><div class="tune-loop"><button type="button" class="yqk-btn sm plain" data-tune="a" title="从现在这里开始（[）"></button><button type="button" class="yqk-btn sm plain" data-tune="b" title="到现在这里为止（]）"></button><button type="button" class="yqk-btn sm quiet icon" data-tune="clear" title="不循环了（\\）" aria-label="不循环了">${icon("close", 13)}</button></div></div>` : "") +
        (frame || loop ? "<small></small>" : "");
      paintPlay();
      if (loop) ring();
    }
    function paintPlay() {
      if (!play?.isConnected) return;
      const off = tied(), out = play.querySelector(".tune-frame output"), note = play.querySelector("small");
      if (out) say(out, st.playback.paused ? fine(st.playback.pos, 2) : fmt(st.playback.pos));
      for (const el of play.querySelectorAll("[data-tune]")) set(el, "aria-disabled", off || el.dataset.tune === "clear" && a == null);
      const from = play.querySelector("[data-tune=a]"), to = play.querySelector("[data-tune=b]");
      if (from) {
        say(from, a == null ? "起点" : fine(a));
        say(to, b == null ? "终点" : fine(b));
        set(from, "aria-pressed", a != null);
        set(to, "aria-pressed", b != null);
      }
      if (note) say(note, off ? FOLLOWING + "。" : a != null && b == null ? "放到想停的地方，点「终点」就开始循环。" : looping ? "正在循环这一段。换片或回到房间就停。" : from ? "停下来一帧帧看，或者圈一段反复放。" : "停下来一帧帧看。");
    }
    async function step(n) {
      if (stepping || !can.frame()) return;
      if (tied()) return notice("逐帧" + FOLLOWING);
      stepping = true;
      try { await ask("frame_step", { step: n }); }
      catch (err) { fail(err); }
      finally { stepping = false; }
    }
    /** 不带数就是问一声现在有没有在循环。from 是取消以后还留着的新起点。 */
    async function ring(args, from = null) {
      const asked = st.playback.entry;
      try {
        const got = await ask("ab_loop", args);
        if (got?.entry !== st.playback.entry) return;
        if (got.a != null || got.b != null || looping || args) { a = got.a ?? from; b = got.b; }      // 只圈了起点的还没告诉播放器，别冲掉
        looping = a != null && b != null;
        looped = looping ? asked : null;
      } catch (err) {
        if (asked !== st.playback.entry) return;
        if (args) fail(err);
        if (!looping) b = null;
      }
      paintLoop();
    }
    const paintLoop = () => { paintPlay(); mark(); };
    /** which 是 a、b 或 clear。圈好两头才发，播放器会从起点放起。 */
    function loop(which) {
      if (!can.loop()) return;
      if (tied()) return notice("循环" + FOLLOWING);
      if (which === "clear") {
        if (a == null) return;
        a = b = null;
        notice("不循环了");
        if (looping) { looping = false; paintLoop(); return ring({ clear: true }); }
        return paintLoop();
      }
      const at = Number(now().toFixed(3));
      if (which === "a") {
        a = at;
        if (b != null && b < a + SHORT) b = null;
        if (b == null) {
          notice("循环从 " + fine(a) + " 开始");
          if (looping) { looping = false; ring({ clear: true }, a); }
          return paintLoop();
        }
      } else {
        if (a == null) return notice("先定起点，再定终点");
        if (at < a + SHORT) return notice("终点要在起点后面");
        b = at;
      }
      notice("循环 " + fine(a) + " – " + fine(b));
      paintLoop();
      return ring({ a, b });
    }
    /** 进度条上把圈住的这段标出来，位置和滑块的换算一致。 */
    function mark() {
      const dur = st.playback.dur, next = a == null || !(dur > 0) ? "" : [a, b, dur].join();
      if (next === drawn) return;
      drawn = next;
      if (!band) {
        if (!next) return;
        track.append(band = Object.assign(document.createElement("span"), { className: "yqk-loop" }));
        band.setAttribute("aria-hidden", "true");
      }
      band.hidden = !next;
      if (!next) return;
      band.classList.toggle("half", b == null);
      band.style.setProperty("--a", (a / dur).toFixed(5));
      band.style.setProperty("--b", ((b ?? a) / dur).toFixed(5));
    }

    /** 播放状态每次更新都叫一声。 */
    function watch() {
      const pb = st.playback;
      if (pb.pos !== seen.pos || pb.paused) seen = { pos: pb.pos || 0, at: performance.now() };
      if (pb.entry !== entry) {
        entry = pb.entry;
        a = b = view = looped = null;
        looping = false;
        delay = 0;
        turn++;
        if (sound?.isConnected) openSound(sound);
        if (picture?.isConnected) openPicture(picture);
        if (play?.isConnected) openPlay(play);
        mark();
      } else if (looping && (tied() || st.room.catchup?.active || looped !== pb.entry)) {      // 回房间、追赶时播放器自己会取消
        a = b = null;
        looping = false;
        mark();
      }
      paintPlay();
    }
    function click(target) {
      const { tune, value } = target.dataset;
      if (target.getAttribute("aria-disabled") === "true") { if (tied() && play?.contains(target)) notice(FOLLOWING); return; }
      if (tune === "delay") shift(Number(value));
      else if (tune === "aspect") look({ aspect: value });
      else if (tune === "rotation") look({ rotation: Number(value) });
      else if (tune === "frame") step(Number(value));
      else loop(tune);
    }
    /** 认的是键的位置，中文输入法下也一样。返回真表示这里接了。 */
    function key(e) {
      if (e.shiftKey) return false;
      const n = { Comma: -1, Period: 1 }[e.code], which = { BracketLeft: "a", BracketRight: "b", Backslash: "clear" }[e.code];
      if (n && can.frame()) step(n);
      else if (which && can.loop()) { if (!e.repeat) loop(which); }
      else return false;
      return true;
    }
    return { can, openSound, openPicture, openPlay, watch, click, key, close() { sound = picture = play = null; } };
  }
  global.YqkTune = { create };
})(window);
