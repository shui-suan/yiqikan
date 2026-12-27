/* 播放器：用哪个来放片。找程序、确认和保存都在宿主那边，网页只知道名字和能做什么，拿不到程序路径。
 * 换了要重新打开一起看才生效，正在放的不打断。外部播放器的画面在它自己的窗口里，小面板当遥控，也陪着一起看。
 */
(function (global) {
  "use strict";
  const NAMES = { mpv: "mpv", vlc: "VLC", "mpc-hc": "MPC-HC", "mpc-be": "MPC-BE" };
  const DECODERS = [["auto-safe", "自动"], ["d3d11va", "强制硬解"], ["no", "软解"]];
  const LOOKS = 4, REST = 900;                             // 换了解码方式要等画面重新跑起来才知道结果，隔一会儿看一眼，最多几眼
  // 市场里的这几类要播放器配合才有效果
  const NEEDS = { audio: "audio_filter", subtitle: "subtitle_style", video: "embedded_video", danmaku: "danmaku", seekbar: "embedded_video", wavebar: "embedded_video", avatar: "hall" };

  /** st.player 是快照里的那份，旧版没有，当作自带的 mpv。redraw 重画设置页。 */
  function create({ st, client, icon, esc, showToast, redraw }) {
    let list = null, error = "", busy = "", denied = false, turn = 0, started = null;
    let decoder = null, unsure = false, look = 0;                                // decoder 是播放器说的 { mode, active }，unsure 是刚换过还没看准
    const can = name => st.player?.capabilities?.[name] !== false;
    const name = () => NAMES[st.player?.engine] || "播放器";
    const lacks = kind => NEEDS[kind] && !can(NEEDS[kind]) ? name() : "";
    /** 存着的是哪一条，也就是下次打开会用的。 */
    const next = () => list.saved === "bundled" ? "bundled" : list.candidates.find(c => c.selected)?.id || "";

    /** 打开设置页时查一次，不轮询。旧宿主不认识就整节不出现。 */
    async function load() {
      if (!st.player || denied) return;
      const mine = ++turn;
      error = "";
      try {
        const got = await client.request("window.players", {});
        if (mine !== turn) return;
        list = got;
        // 宿主只说正在用哪一种。第一次看到的保存项就是这次启动用的，之后改选也不变
        if (started === null) started = got.builtin_active ? "bundled" : got.candidates.find(c => c.selected && c.engine === got.active)?.id || "";
      } catch (err) {
        if (mine !== turn) return;
        if (err?.code === "BAD_REQUEST") denied = true;
        else error = err?.message || "没有查到电脑上的播放器";
      }
      redraw();
    }

    async function pick(choice) {
      if (choice === "reload") return load();
      if (busy || !list || choice !== "browse" && choice === next()) return;
      busy = choice;
      redraw();
      try {
        const got = await client.request("window.choose_player", { choice });      // 要不要用由系统窗口确认，取消就当没点过
        if (got?.saved) await load();
      } catch (err) {
        showToast("warn", err?.message || "没能换成这个播放器，还用原来的");
        if (err?.code === "BAD_REQUEST") await load();
      } finally { busy = ""; redraw(); }
    }

    // ------------------------------------------------ 硬件解码：选了马上生效，写在下面的是播放器实际在用的
    const decodes = () => st.player?.capabilities?.hwdec === true;
    function decoding() {
      if (!decoder) return "正在读取…";
      if (unsure) return "正在切换…";
      const { mode, active } = decoder, tip = "画面发绿、花屏时换「软解」试试。";
      if (!st.playback.loaded) return "放片时这里会写明实际用的是哪种。" + tip;
      if (!active) return "还看不出这部实际用的是哪种。";
      if (active !== "no") return "这部正在硬解，由显卡来（" + active.toUpperCase() + "）。" + tip;
      return mode === "d3d11va" ? "显卡解不了这部，已经退回软解。" : "这部正在软解，由处理器来。";
    }
    /** 设置页开着时只改这一小块，不重画整页，正在选的下拉框和焦点都不动。 */
    function paintDecoder() {
      const box = document.querySelector(".yqk-hwdec");
      if (!box) return false;
      for (const b of box.querySelectorAll("button")) { const on = b.dataset.value === decoder?.mode; b.classList.toggle("on", on); b.setAttribute("aria-pressed", String(on)); }
      const line = box.querySelector("small"), text = decoding();
      if (line.textContent !== text) line.textContent = text;
      return true;
    }
    /** 打开设置页时看一眼。传 mode 就是换成它，换完再看几眼：驱动解不了会自己退回软解。 */
    async function decode(mode) {
      if (!decodes() || mode && mode === decoder?.mode) return;
      const mine = ++look;
      if (mode) { decoder = { mode, active: null }; unsure = st.playback.loaded; paintDecoder(); }
      try {
        const got = await client.request("control.hwdec", mode ? { mode } : {});
        if (mine !== look) return;
        decoder = got;
        paintDecoder();
        for (let i = 1; i <= LOOKS && st.playback.loaded && (mode && i < 3 || !decoder.active); i++) {
          await new Promise(done => setTimeout(done, REST));
          if (mine !== look || !document.querySelector(".yqk-hwdec")) return;
          const now = await client.request("control.hwdec", {});
          if (mine !== look) return;
          decoder = now;
          unsure = Boolean(mode) && !now.active && i < LOOKS;
          paintDecoder();
        }
      } catch (err) {
        if (mine !== look) return;
        if (err?.code === "BAD_REQUEST") { decoder = null; document.querySelector(".yqk-hwdec")?.remove(); return; }
        showToast("warn", err?.message || "没能换成这种解码方式");
        decoder = null;
        if (mode) return decode();
      } finally { if (mine === look) { unsure = false; paintDecoder(); } }
    }

    function rows() {
      const seen = {}, out = [{ id: "bundled", label: "内置 mpv", ok: list.bundled, note: list.bundled ? "功能最全" : "还没装，运行 Setup.cmd 输入 0 装回来" }];
      for (const c of list.candidates) {
        const n = seen[c.label] = (seen[c.label] || 0) + 1, own = c.engine === "mpv";
        out.push({ id: c.id, ok: c.supported, label: (own ? "电脑里的 mpv" : c.label) + (n > 1 ? " " + n : ""),
          note: !c.supported ? "认得出来，暂时还用不了" : own ? "功能一样全" : "画面在它自己的窗口，只放本机影片" });
      }
      return out;
    }
    /** 设置页的一节。没有播放器信息就返回空的。 */
    function section() {
      if (!st.player || denied && !decodes()) return "";
      let body = "";
      if (denied) { /* 查不了电脑上的播放器，解码方式照样能换 */ }
      else if (error) body = '<small class="yqk-pref-hint" role="status">' + esc(error) + '，现在用的不受影响。</small><button type="button" class="yqk-btn plain sm" data-act="engine-pick" data-value="reload">再找一次</button>';
      else if (!list) body = '<small class="yqk-pref-hint" role="status">正在看电脑上有哪些播放器…</small>';
      else {
        const to = next(), all = rows(), goal = all.find(r => r.id === to), kind = to === "bundled" ? "mpv" : list.candidates.find(c => c.id === to)?.engine, hints = [];
        if (list.fallback) hints.push("上次选的没能打开，这次先用内置 mpv。");
        if (goal && to !== started) hints.push("关掉一起看再打开，就换成" + (/^[A-Z]/.test(goal.label) ? " " : "") + goal.label + "。现在放的不受影响。");
        if (kind && kind !== "mpv") hints.push("用 " + NAMES[kind] + " 时，一起看是旁边的小面板。房间同步、片单、聊天、书签、校准和睡前定时照常，网址、弹幕和放映厅要用 mpv。朋友不用换成一样的。");
        body = '<div class="yqk-engine" role="radiogroup" aria-label="播放器">' + all.map(r =>
            '<button type="button" role="radio" aria-checked="' + (r.id === to) + '" data-act="engine-pick" data-value="' + esc(r.id) + '"' + (r.ok && !busy ? "" : " disabled") + '>' +
              '<span><strong>' + esc(r.label) + '</strong><small>' + esc(r.note) + '</small></span>' +
              (r.id === started ? '<em>正在用</em>' : r.id === to ? '<em class="next">重启后用</em>' : "") + '</button>').join("") + '</div>' +
          '<button type="button" class="yqk-btn plain wide" data-act="engine-pick" data-value="browse"' + (busy ? " disabled" : "") + '>' + icon("folder", 14) + '选电脑里别的播放器…</button>' +
          hints.map(h => '<small class="yqk-pref-hint" role="status">' + esc(h) + '</small>').join("");
      }
      const hard = !decodes() ? "" : '<div class="yqk-hwdec" role="group" aria-label="解码方式"><span>解码方式</span><div class="yqk-seg">' + DECODERS.map(([v, t]) =>
        '<button type="button" class="' + (decoder?.mode === v ? "on" : "") + '" aria-pressed="' + (decoder?.mode === v) + '" data-act="hwdec" data-value="' + v + '">' + t + '</button>').join("") +
        '</div><small class="yqk-pref-hint" role="status">' + esc(decoding()) + '</small></div>';
      return '<div class="yqk-pref-group"><div class="yqk-pref-title">播放器</div>' + body + hard + '</div>';
    }
    return { can, name, lacks, load, pick, section, decode, companion: () => !can("embedded_video") };
  }
  global.YqkEngine = { create };
})(window);
