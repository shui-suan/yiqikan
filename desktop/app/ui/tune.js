/* 只动自己这边的几样小工具：声音早晚、夜里小声看、本机音轨、画面比例和旋转、截图、逐帧、循环一段。
 * 比例、旋转和截图在「画面」里，声音的几样和音轨放一起，逐帧和循环在「倍速」里。
 * 现在是多少都由播放器说了算，这里只发「加减多少、换成哪个」，再把回来的数写上。换了片就作废，重新问。
 */
(function (global) {
  "use strict";
  const ASPECTS = [["original", "原样"], ["16:9", "16:9"], ["4:3", "4:3"], ["21:9", "21:9"]];
  const TURNS = [[0, "不转"], [90, "90°"], [180, "180°"], [270, "270°"]];
  const MOODS = [["original", "原画"], ["night", "深夜暖影"], ["film", "复古胶片"], ["mono", "黑白默片"]];
  const LATE = 10, SHORT = .1;                             // 声音最多错开几秒，循环最短几秒，后端也查
  const FOLLOWING = "跟着房间时用不了，先点「自己看」";

  /** st 是主界面的状态，notice(字) 在画面上闪一句，placed() 弹层高矮变了，voices() 重新读一遍音轨。 */
  function create({ st, client, track, fmt, icon, notice, showToast, placed, slider, paint, refreshed, saveClip, voices = () => {} }) {
    let entry = null, turn = 0, stepping = false;
    let sound = null, delay = 0, loud = null, line = Promise.resolve();          // 声音：弹层里的那块、播放器说的数、排着队的加减
    let picture = null, view = null, shielded = false;
    let play = null, a = null, b = null, looping = false, looped = null, band = null, drawn = "";
    let seen = { pos: 0, at: 0 };                                                // 进度一秒才报一次，中间自己接着数

    const able = name => st.player?.capabilities?.[name] === true;
    const ready = () => { const pb = st.playback; return pb.loaded && pb.ready !== false && Number.isInteger(pb.entry); };
    const tied = () => Boolean(st.room.active && st.room.following);             // 跟着房间放，逐帧和循环会带偏大家
    const can = { delay: () => able("audio_delay") && ready(), view: () => able("video_view") && ready(),
      loud: () => able("loudness") && ready(), out: () => able("audio_devices") && st.playback.loaded, voice: () => able("audio_file") && ready(), shot: () => able("screenshot") && ready() && st.playback.has_video !== false,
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
      loud = null;
      host.innerHTML = (can.voice() ? '<button type="button" class="yqk-btn quiet" data-tune="voice">加载本机音轨…</button>' : "") +
        (can.loud() ? '<section><div class="tool-row"><span>夜里小声看</span><button type="button" class="yqk-btn sm" data-tune="loud" aria-pressed="false">…</button></div><small>爆炸、片头曲这类突然的大声会压下来，说话声不变。</small></section>' : "") +
        (can.delay() ? `<section><div class="tool-row"><span>声音早晚</span><button type="button" class="yqk-btn sm plain" data-tune="delay" data-value="0">归零</button></div>
        <div class="tool-sub-shift" role="group" aria-label="声音早晚">${nudge(-.1)}${nudge(-.05)}<output>…</output>${nudge(.05)}${nudge(.1)}</div>
        <small>蓝牙耳机里人说话比嘴型慢，就往减调。只改自己这边。</small></section>` : "") +
        (can.out() ? '<section><div class="tool-row"><span>声音从哪儿出来</span></div><div class="tool-sub-tracks" data-tune="outs" role="group" aria-label="声音从哪儿出来"><small>正在找设备…</small></div><small>只改一起看，Windows 的默认设备不动。</small></section>' : "");
      if (can.out()) outs();
      if (can.delay()) shift();
      if (can.loud()) hush();
    }
    function paintSound() {
      const night = sound?.isConnected && sound.querySelector("[data-tune=loud]");
      if (night && loud != null) { say(night, loud ? "已开启" : "开启"); set(night, "aria-pressed", loud); }
      const out = sound?.isConnected && sound.querySelector("output");
      if (!out) return;
      say(out, delay ? (delay > 0 ? "晚 " : "早 ") + Number(Math.abs(delay).toFixed(3)) + " 秒" : "0 秒");
      for (const el of sound.querySelectorAll("[data-tune=delay]")) set(el, "aria-disabled", Number(el.dataset.value) ? Math.abs(delay + Number(el.dataset.value)) > LATE + 1e-6 : !delay);
    }
    const drop = what => { if (sound?.isConnected) { sound.querySelector(`[data-tune=${what}]`)?.closest("section").remove(); placed(); } };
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
          if (step == null) drop("delay");                  // 读不到就别摆一排按了没用的
        }
      });
    }

    /** 夜里小声看。不给 on 就是问一声现在开没开：它跟着播放器走，换片不变，关掉一起看才还原。 */
    async function hush(on) {
      const asked = st.playback.entry;
      try {
        const got = await ask("loudness", on == null ? {} : { enabled: on });
        if (got?.entry !== st.playback.entry) return;
        loud = got.enabled === true;
        paintSound();
        if (on != null) notice(loud ? "突然的大声会压下来" : "声音照原样放");
      } catch (err) {
        if (asked !== st.playback.entry) return;
        if (on != null) return fail(err);
        drop("loud");
      }
    }
    /** 声音从哪个设备出来。标识只在这次连接里有效，不记；拔掉了就重新问一遍。 */
    async function outs(name) {
      const box = () => sound?.isConnected && sound.querySelector("[data-tune=outs]");
      try {
        const got = await client.request("control.audio_devices", name == null ? {} : { name }), list = Array.isArray(got?.devices) ? got.devices : [], host = box();
        if (host) {
          const held = host.contains(document.activeElement);
          host.replaceChildren(...list.map(d => { const b = document.createElement("button"); b.type = "button"; b.className = "yqk-btn quiet"; b.dataset.tune = "out"; b.dataset.value = d.name; b.textContent = d.label; b.setAttribute("aria-pressed", String(d.current === true)); return b; }));
          if (held) host.querySelector("[aria-pressed=true]")?.focus({ preventScroll: true });
          placed();
        }
        if (name != null) notice("声音换到「" + (list.find(d => d.current)?.label || "新设备") + "」了");
      } catch (err) {
        if (err?.code === "AUDIO_DEVICE_GONE") { notice("这个设备刚被拔掉"); return outs(); }
        if (name != null) return fail(err);
        drop("outs");
      }
    }
    /** 另外下载的配音、评论音轨。文件在系统窗口里挑，路径不经过网页。 */
    async function voice() {
      try {
        const got = await client.request("window.open_audio", {});
        if (got?.audio !== true) return;
        notice("换成本机音轨了，只有自己听得到");
        voices();
      } catch (err) { fail(err); }
    }

    // ------------------------------------------------ 截图：播放器里的原画面，没有字幕、弹幕和界面
    let snapping = false;
    async function snap(save) {
      if (snapping || !can.shot()) return;
      snapping = true;
      const copy = !save && st.shotClipboard === true;
      try {
        const got = await client.request("control.screenshot", copy ? { clipboard: true } : {});
        if (copy) notice("这一帧复制好了，去粘贴吧");
        else showToast("ok", "这一帧存进了数据文件夹的 screenshots：" + got.filename);
      } catch (err) { showToast(/^(BUSY|NO_VIDEO|STALE)/.test(err?.code) ? "warn" : "error", err?.message || "没能截下这一帧"); }
      finally { snapping = false; }
    }

    // ------------------------------------------------ 本次调色与单片构图
    const edits = new Map();
    let adjusting = false;
    const hasLevels = () => Boolean(picture?.isConnected && view?.tuning);
    function ranges(box, list) {
      box.innerHTML = list.map(args => slider(...args)).join("");
      box.querySelectorAll("input").forEach((el, i) => { el.dataset.grade = list[i][0]; });
    }
    const four = (what, title, list) => `<div class="tune-row"><span>${title}</span><div class="tool-seg" role="group" aria-label="画面${title}">${list.map(([v, t]) =>
      `<button type="button" class="yqk-btn sm" data-tune="${what}" data-value="${v}" aria-pressed="false">${t}</button>`).join("")}</div></div>`;
    function shield() {
      const button = picture.parentNode.querySelector('[data-act="shield"]');
      if (!button) return;
      shielded = Boolean(st.playback.shield);
      button.disabled = !ready() || st.playback.has_video === false;
      set(button, "aria-pressed", shielded);
      button.title = (shielded ? "关闭" : "开启") + "胆小鬼护盾（X），只改变自己的画幅和音量";
    }
    function openPicture(host) {
      picture = host;
      view = null;
      const panel = host.parentNode;
      panel.querySelector(".tune-moods")?.remove();
      panel.querySelector('[data-act="shield"]')?.remove();
      if (able("shield")) {
        panel.querySelector("[data-action=close]").insertAdjacentHTML("beforebegin",
          `<button type="button" class="yqk-btn sm tune-shield" data-act="shield" aria-keyshortcuts="X">${icon("shield", 15)}胆小鬼护盾<kbd>X</kbd></button>`);
        shield();
      }
      const colors = host.parentNode.querySelector(".tune-colors");
      colors.hidden = true;
      host.innerHTML = (can.view() ? four("aspect", "比例", ASPECTS) + four("rotation", "旋转", TURNS) +
        '<div class="tune-crop" hidden></div><small class="tune-tip">只改自己这边，换片后还原。</small>' : "") +
        (can.shot() ? `<div class="tune-row"><span>截图</span><div class="tool-seg" role="group" aria-label="截这一帧">${st.shotClipboard === true ? '<button type="button" class="yqk-btn sm" data-tune="copy" title="复制这一帧（S）">复制</button>' : ""}<button type="button" class="yqk-btn sm" data-tune="save" title="存成 PNG 图片（Shift + S）">存成图片</button></div></div><small>截的是原画面，不带字幕和弹幕。</small>` : "");
      if (can.view()) edit("read");
    }
    function grade(input) {
      const name = input.dataset.grade;
      if (["contrast", "saturation", "gamma"].includes(name)) custom();
      edit(name, +input.value / (input.dataset.unit === "%" ? 100 : 1));
    }
    function custom() {
      if (!hasLevels() || !view.tuning.mood) return;
      view = { ...view, tuning: { ...view.tuning, mood: "custom" } };
      paintMood();
    }
    function paintMood() {
      const panel = picture.parentNode, { preset, mood } = view.tuning;
      for (const el of panel.querySelectorAll("[data-tune=mood]")) set(el, "aria-pressed", el.dataset.value === mood);
      const hint = panel.querySelector(".tune-colors + .tool-row small");
      say(hint, (mood === "custom" ? "自定义 · " : "") + (preset ? "调色叠加在预设上" : "调色仅在本次运行生效"));
    }
    // 小步拖动时，每个滑杆只排最后一个值。还原等正在写的那一笔落定后再发。
    async function edit(key, value) {
      if (key === "reset") edits.clear();
      if (key === "mood") {
        for (const field of ["contrast", "saturation", "gamma"]) edits.delete(field);
      }
      edits.set(key, value);
      if (adjusting) return;
      adjusting = true;
      try {
        while (edits.size) {
          const [field, n] = edits.entries().next().value;
          edits.delete(field);
          await look(field === "read" ? undefined : { [field]: n });
        }
      } finally { adjusting = false; }
    }
    async function look(change) {
      const mine = ++turn, asked = st.playback.entry;
      if (change && view && ("aspect" in change || "rotation" in change)) {
        view = { ...view, ...change };
        paintPicture();
      }
      try {
        const got = await ask("video_view", change);
        if (mine !== turn || got?.entry !== st.playback.entry) return;
        view = got;
        if ((change?.reset || change?.mood) && got.tuning) st.playback.brightness = got.tuning.brightness;
        paintPicture();
      } catch (err) {
        if (asked !== st.playback.entry) return;
        fail(err);
        if (change && mine === turn) await look();
      }
    }
    function paintPicture() {
      if (!picture?.isConnected || !view) return;
      for (const el of picture.querySelectorAll("[data-tune=aspect], [data-tune=rotation]")) set(el, "aria-pressed", String(view[el.dataset.tune]) === el.dataset.value);
      if (!view.tuning) return;
      const panel = picture.parentNode, colors = panel.querySelector(".tune-colors"), crop = picture.querySelector(".tune-crop");
      const opening = colors.hidden;
      if (opening) {
        if (view.tuning.mood) panel.firstElementChild.insertAdjacentHTML("afterend",
          `<div class="tune-moods" role="group" aria-label="画面氛围" tabindex="-1">${MOODS.map(([v,t]) =>
            `<button type="button" class="yqk-btn" data-tune="mood" data-value="${v}" aria-pressed="false">${t}</button>`).join("")}</div>`);
        ranges(colors, [["contrast", "对比度", -100, 100, 0], ["saturation", "饱和度", -100, 100, 0], ["gamma", "伽马", -100, 100, 0]]);
        ranges(crop, [["panscan", "裁黑边", 0, 100, 0, "%"], ["zoom", "缩放", 50, 300, 100, "%"]]);
        colors.hidden = crop.hidden = false;
        say(picture.querySelector(".tune-tip"), "裁边或放大会切去部分画面。换片还原构图。");
      }
      paintMood();
      for (const el of panel.querySelectorAll("input[data-grade]")) {
        const name = el.dataset.grade;
        if (edits.has(name)) continue;
        el.value = Math.round(view.tuning[name] * (el.dataset.unit ? 100 : 1));
        paint(el);
      }
      refreshed();
      if (opening) placed();
    }

    // ------------------------------------------------ 逐帧和循环
    function openPlay(host) {
      play = host;
      const frame = can.frame(), loop = can.loop();
      host.innerHTML = (frame ? `<div class="tune-row"><span>逐帧</span><div class="tune-frame"><button type="button" class="yqk-btn sm plain" data-tune="frame" data-value="-1" title="退一帧（,）" aria-label="退一帧">${icon("back", 14)}</button><output></output><button type="button" class="yqk-btn sm plain" data-tune="frame" data-value="1" title="进一帧（.）" aria-label="进一帧">${icon("right", 14)}</button></div></div>` : "") +
        (loop ? `<div class="tune-row"><span>循环</span><div class="tune-loop"><button type="button" class="yqk-btn sm plain" data-tune="a" title="从现在这里开始（[）"></button><button type="button" class="yqk-btn sm plain" data-tune="b" title="到现在这里为止（]）"></button><button type="button" class="yqk-btn sm quiet icon" data-tune="clear" title="不循环了（\\）" aria-label="不循环了">${icon("close", 13)}</button></div></div>` : "") +
        (loop && saveClip ? '<button type="button" class="yqk-btn sm plain" data-tune="save-clip" hidden>' + icon("flag", 14) + '存为片段书签</button>' : "") +
        (frame || loop ? "<small></small>" : "");
      paintPlay();
      if (loop) ring();
    }
    function paintPlay() {
      if (!play?.isConnected) return;
      const off = tied(), out = play.querySelector(".tune-frame output"), note = play.querySelector("small");
      if (out) say(out, st.playback.paused ? fine(st.playback.pos, 2) : fmt(st.playback.pos));
      for (const el of play.querySelectorAll("[data-tune]:not([data-tune=save-clip])")) set(el, "aria-disabled", off || el.dataset.tune === "clear" && a == null);
      const save = play.querySelector("[data-tune=save-clip]");
      if (save) {
        const hide = off || !looping || a == null || b == null;
        if (save.hidden !== hide) { save.hidden = hide; placed(); }
      }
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
    // A bookmark can start a loop while the speed menu is closed.
    function fromClip(clip) {
      if (clip.entry !== st.playback.entry || tied()) return;
      a = clip.pos;
      b = clip.end_pos;
      looped = clip.entry;
      looping = true;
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
        if (b != null && b + 1e-9 < a + SHORT) b = null;
        if (b == null) {
          notice("循环从 " + fine(a) + " 开始");
          if (looping) { looping = false; ring({ clear: true }, a); }
          return paintLoop();
        }
      } else {
        if (a == null) return notice("先定起点，再定终点");
        if (at + 1e-9 < a + SHORT) return notice("终点要在起点后面");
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
        edits.clear();
        looping = false;
        delay = 0;
        loud = null;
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
      if (picture?.isConnected && able("shield")) {
        const changed = shielded !== Boolean(pb.shield);
        shield();
        if (changed && can.view()) edit("read");
      }
      paintPlay();
    }
    function click(target) {
      const { tune, value } = target.dataset;
      if (target.getAttribute("aria-disabled") === "true") { if (tied() && play?.contains(target)) notice(FOLLOWING); return; }
      if (tune === "delay") shift(Number(value));
      else if (tune === "loud") { if (loud != null) hush(!loud); }
      else if (tune === "voice") voice();
      else if (tune === "out") outs(value);
      else if (tune === "copy" || tune === "save") snap(tune === "save");
      else if (tune === "mood") edit("mood", value);
      else if (tune === "aspect") edit("aspect", value);
      else if (tune === "rotation") edit("rotation", Number(value));
      else if (tune === "frame") step(Number(value));
      else if (tune === "save-clip") {
        if (looping && !tied() && looped === st.playback.entry && a != null && b != null) saveClip(a, b);
      }
      else loop(tune);
    }
    /** 认的是键的位置，中文输入法下也一样。返回真表示这里接了。 */
    function key(e) {
      if (e.code === "KeyS" && can.shot()) { if (!e.repeat) snap(e.shiftKey); return true; }
      if (e.shiftKey) return false;
      const n = { Comma: -1, Period: 1 }[e.code], which = { BracketLeft: "a", BracketRight: "b", Backslash: "clear" }[e.code];
      if (n && can.frame()) step(n);
      else if (which && can.loop()) { if (!e.repeat) loop(which); }
      else return false;
      return true;
    }
    return { can, openSound, openPicture, openPlay, watch, click, key, hasLevels, grade, custom, restore: () => edit("reset", true),
      fromClip, close() { sound = picture = play = null; } };
  }
  global.YqkTune = { create };
})(window);
