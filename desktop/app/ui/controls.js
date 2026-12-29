// Desktop playback controls. Values come from mpv events, including changes made with its keys.
(() => {
  "use strict";
  const speeds = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4];
  const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));
  const defaults = { size: 46, area: 0.75, opacity: 0.85, duration: 9 };

  function mount(shell, st, client, { icon, showToast, dropToast, togglePlugin, handleAction, controlGuard, updateSideButton, redrawMini = () => {}, fmtTime, hall = () => null }) {
    const $ = sel => shell.querySelector(sel);
    const deck = $("#yqk-deck");
    const abort = new AbortController();
    const on = (node, name, fn, opts = {}) =>
      node.addEventListener(name, fn, { ...opts, signal: abort.signal });
    let menu = "", idleTimer, lockTimer, meterTimer, volHoverTimer, dragging = false, activeMode = "", soundIcon;
    let holding = null, arrow = null, hintAt = 0, rateScope = "personal";
    let focusButton, qualityRequest = 0, hadPlayback = false;
    let subtitleEntry;
    let switching = null, switchTimer;      // 正在切换的清晰度，等 mpv 真正换过去
    const canControlRoom = () => !st.room.active || st.room.canControl !== false;
    const roomRateOf = () => {
      const r = st.room.clock && typeof st.room.clock.rate === "number" && st.room.clock.rate > 0 ? st.room.clock.rate : 1;
      return r;
    };
    const plugin = () => st.plugins.find(p => p.plugin_id === "danmaku");
    const button = (name, glyph, hint) =>
      '<button type="button" class="yqk-btn icon" id="yqk-btn-' + name +
      '" data-tool="' + name + '" aria-label="' + hint + '" title="' + hint + '">' + icon(glyph, 19) + '</button>';
    const rate = $("#yqk-btn-rate");
    const sub = $("#yqk-btn-sub");
    rate.title = "选择播放速度";
    sub.title = "弹幕与字幕 · J 选择字幕 · V 切换显示";
    sub.setAttribute("aria-label", sub.title);
    rate.insertAdjacentHTML("beforebegin",
      button("volume", "sound", "点击静音（M）· 悬停调节音量 · 画面右半边滚轮") +
      button("brightness", "sun", "亮度 · 画面左半边滚轮") +
      '<button type="button" data-tool="quality" id="yqk-btn-quality" class="yqk-btn quiet sm yqk-num" title="清晰度">清晰度</button>');
    rate.insertAdjacentHTML("afterend", button("sleep", "sleep", "睡前定时"));
    $("#yqk-btn-live").insertAdjacentHTML("afterend", button("marks", "flag", "书签 · 按 B 直接插眼") +      // 挨着时间放，记的就是这个时间
      '<span class="yqk-intro" id="yqk-btn-intro" hidden><button type="button" class="yqk-btn quiet sm" data-tool="intro-go">跳片头</button>' +
      '<button type="button" class="yqk-btn quiet sm" data-tool="intro" title="跳多久" aria-label="跳过片头，选跳多久">' + icon("down", 12) + '</button></span>' +
      '<button type="button" class="yqk-btn quiet sm yqk-num yqk-nitro" id="yqk-btn-nitro" data-nitro hidden></button>');      // 放左边，右边那块牌子不会伸到座位上
    sub.insertAdjacentHTML("afterend", button("pip", "mini", "画中画（P）") + button("wide", "cinema", "宽屏（W）"));
    // Keep overlays beside the slot. A child of the slot would hide the entire native video.
    // data-float：宿主照着样子贴在画面上，见 floats.js。
    const slot = $("#video-slot");
    slot.insertAdjacentHTML("afterend", '<div id="yqk-series" data-video-hole hidden></div>');
    const locks = ["lock", "lock-right"].map(name => {
      const el = document.createElement("button");
      el.type = "button";
      el.id = "yqk-btn-" + name;
      el.className = "yqk-edge-lock";
      el.dataset.tool = "lock";
      el.dataset.float = "lock";
      el.dataset.side = name === "lock" ? "left" : "right";
      slot.after(el);
      return el;
    });
    shell.insertAdjacentHTML("beforeend",
      '<section id="yqk-tools" role="dialog" hidden></section>' +
      '<div id="yqk-meter" role="status" hidden></div>' +
      '<div id="yqk-boost" role="status" hidden></div>' +
      '<div id="yqk-cues" aria-live="polite" hidden></div>' +
      '<div id="yqk-undo" role="status" data-video-hole hidden><span></span><button type="button" class="yqk-btn sm plain yqk-num"></button></div>');
    const panel = $("#yqk-tools");
    const meter = $("#yqk-meter");
    const boost = $("#yqk-boost");
    const volume = $("#yqk-btn-volume");
    const brightness = $("#yqk-btn-brightness");
    const pip = $("#yqk-btn-pip");
    const wide = $("#yqk-btn-wide");
    const quality = $("#yqk-btn-quality");
    const seat = $("#yqk-btn-hall");
    const bed = $("#yqk-btn-sleep");
    const timer = window.YqkSleep?.create({ st, client, got(state) { st.sleep = state; sleepChanged(); }, redraw() { bedShape = ""; paintSleep(); } });
    let bedShape = "", bedText = null;
    const flag = $("#yqk-btn-marks");
    flag.hidden = true;
    // 小旗按钮管三页：书签、章节、陪看票。有哪页才摆哪页。
    let book = "marks";
    const pages = () => [marks?.on() && "marks", chapters?.on() && "chapters", replay?.on() && "replay"].filter(Boolean);
    function booked() {
      flag.hidden = !marks?.on() && !chapters?.on();
      const tip = (chapters?.on() ? "书签和章节" : "书签") + " · 按 B 直接插眼";
      if (flag.title !== tip) { flag.title = tip; flag.setAttribute("aria-label", tip); }
      if (inBook(menu) && !pages().includes(menu)) close();
      else if (inBook(menu)) tabs();
      mini();
    }
    const marks = window.YqkMarks?.create({ st, client, fmt: fmtTime, icon, notice, showToast, track: $(".yqk-seek-track-box"), placed: () => place(), shown: () => booked(),
      jumped: (from, to) => jump?.seeked(from, to), loopStarted: clip => tune?.fromClip(clip) });
    const chapters = window.YqkChapters?.create({ st, client, chip: $("#yqk-series"), layout: () => layout(), next: () => episode, fmt: fmtTime, icon, notice, showToast, track: $(".yqk-seek-track-box"), placed: () => place(), shown() { booked(); opening(); },
      landed(from, to, undo, name) { if (jump) jump.landed(to, undo, name); else notice("跳到 " + (name || fmtTime(to))); } });
    const tune = window.YqkTune?.create({ st, client, fmt: fmtTime, icon, notice, showToast, track: $(".yqk-seek-track-box"), placed: () => place(), voices: () => readAudio(),
      saveClip: (a, b) => marks?.saveClip(a, b), slider: (...args) => slider(...args), paint, refreshed: () => refreshSlider() });
    const episode = window.YqkEpisode?.create({ st, client, button: $("#yqk-btn-next"), redraw: () => mini(), showToast, dropToast });
    const align = window.YqkAlign?.create({ st, client, notice, showToast });
    let low = false;                                       // 横幅是默契加速的那条
    const cues = $("#yqk-cues"), undoBar = $("#yqk-undo"), intro = $("#yqk-btn-intro");
    const replay = window.YqkReplay?.create({ st, client, fmt: fmtTime, icon, root: cues, notice, showToast, placed: () => place(), laid: placeCues,
      shown() { st.ghost = Boolean(replay?.loaded()); flag.classList.toggle("riding", st.ghost); hall()?.update(); },
      seen: () => st.role === "panel" ? Boolean(st.companion) : st.view === "player",
      speak: (kind, text) => Boolean(hall()?.ghost?.(kind, text)) });
    const jump = window.YqkJump?.create({ st, client, fmt: fmtTime, root: undoBar, notice, showToast, laid: placeUndo, intro: () => chapters?.intro() ?? null, past: () => Boolean(chapters?.past()) });
    const nitro = window.YqkNitro?.create({ st, client, icon, shell, showToast, party: () => hall()?.party?.(),
      banner(text) { if (holding) return; low = Boolean(text); boost.textContent = text; boost.hidden = !text; placeBoost(); layout(); } });
    const net = window.YqkNetcheck?.create({ st, client, icon, showToast });
    let audio = { entry: null, tracks: [] }, alone = false;
    const layout = () => shell.dispatchEvent(new Event("yqk-layout", { bubbles: true }));
    // window.video 可比同一帧的 WebView2 内容先到宿主。让新浮层在 mpv
    // 背后先画出来，再通知原生窗口和放映厅一起开孔。切页不重复遮住菜单。
    let revealId = 0;
    function revealTool(el) {
      if (!el.hidden) return;
      const id = el.dataset.awaitPaint = String(++revealId);
      el.hidden = false;
      requestAnimationFrame(() => requestAnimationFrame(() => {
        if (el.dataset.awaitPaint !== id) return;
        delete el.dataset.awaitPaint;
        if (el.isConnected && !el.hidden) layout();
      }));
    }
    const fail = err => showToast("error", err?.message || "暂时无法调节");
    const mode = (kind, enabled) => client.request("window." + kind, { enabled }).catch(fail);
    const controls = (kind, data) => client.request("control." + kind, data);
    const insideText = () => document.activeElement?.matches("textarea,input:not([type=range]),select,[contenteditable=true]");
    let lockWanted = false, canLock = false, wasVisible;
    try { lockWanted = localStorage.getItem("yqk-locked") === "1"; } catch {}

    // 两侧的锁和拉耳，过一会儿自己收，不管上下栏在不在。
    function sides() {
      clearTimeout(lockTimer);
      if (!canLock) return;
      if (!shell.classList.contains("show-locks")) {
        shell.classList.add("show-locks");
        layout();
      }
      lockTimer = setTimeout(() => {
        shell.classList.remove("show-locks");
        layout();
      }, 2500);
    }
    // Only hide during viewing. Explicit decisions and in-progress input always win.
    function wake() {
      clearTimeout(idleTimer);
      sides();
      if (!activeMode) return;
      if (!st.locked) untuck();
      if (!st.locked && shell.classList.contains("idle")) {
        shell.classList.remove("idle", "show-top");
        layout();
        // 顶栏和播控栏的方框立即到位，宿主按它挖洞，只让里面的内容滑入。
        const motion = window.YqkMotion;
        if (motion) for (const [bar, y] of [[$("#yqk-header"), -6], [deck, 6]]) {
          // 后排孔位固定，不能让透明的整排容器带着控件滑过座位。
          if (bar === deck && shell.classList.contains("hall-room")) continue;
          for (const el of bar.children) motion.enter(el, { y });
        }
      }
      idleTimer = setTimeout(hide, 2500);
    }
    /** 碰到上沿：收着的时候只露顶栏，进度条那一排不跟着出来。 */
    function peekTop() {
      if (st.locked || !shell.classList.contains("idle")) return st.locked ? sides() : wake();
      clearTimeout(idleTimer);
      untuck();
      if (!shell.classList.contains("show-top")) {
        shell.classList.add("show-top");
        layout();
        for (const el of $("#yqk-header").children) window.YqkMotion?.enter(el, { y: -6 });
      }
      idleTimer = setTimeout(hide, 2500);
    }
    /** 鼠标在画面上动：靠近下沿才叫出播控，两侧只露锁和拉耳，中间不打扰。旧宿主不报位置，动一下就算。 */
    function near(p) {
      if (!activeMode || p.bottom === undefined || p.bottom) wake();
      else if (p.top && !st.pip) peekTop();
      else if (p.left || p.right || st.locked) sides();
    }
    // 网页自己量的时候，和宿主用同一把尺
    const zone = (at, all, most, part) => all - at <= Math.min(most, all * part);
    const zones = e => ({ bottom: zone(e.clientY, innerHeight, 96, .25), top: zone(innerHeight - e.clientY, innerHeight, 56, .2),
      left: zone(innerWidth - e.clientX, innerWidth, 56, .2), right: zone(e.clientX, innerWidth, 56, .2) });
    const HANDS = "#yqk-header,#yqk-deck,#yqk-side,#yqk-tools,#yqk-side-ear,.yqk-edge-lock,#yqk-notices,.yqk-toast-bar";
    function over(e) {
      // 手在露出来的控件上，就一直留着
      if (e.pointerType !== "mouse" || (!shell.classList.contains("idle") && e.target.closest?.(HANDS))) wake();
      else near(zones(e));
    }
    // 上下栏收起：宿主先让画面把栏盖过去，盖严了再真正撤掉它们，中途动鼠标就原路退回。
    let tuckTimer = 0, tucked = null;
    function tuck(done) {
      clearTimeout(tuckTimer);
      const finish = () => {
        tucked = null;
        shell.classList.remove("tucking");
        done();
        layout();
      };
      const bare = shell.classList.contains("idle") && !shell.classList.contains("show-top");
      if (!activeMode || bare || !window.YqkMotion || window.YqkMotion.off()) return finish();
      tucked = finish;
      shell.classList.add("tucking");
      layout();
      tuckTimer = setTimeout(finish, 190);
    }
    function untuck() {
      if (!tucked) return;
      clearTimeout(tuckTimer);
      tucked = null;
      shell.classList.remove("tucking");
      layout();
    }
    function hide() {
      if (st.locked) return;
      if (!activeMode || !st.playback.loaded || !st.connected) return;
      // 鼠标还指着进度条时等预览回来。失焦会清掉 is-aimed，指针离开也不再等。
      const aiming = !st.pip && deck.querySelector(".yqk-seek-stack.is-aimed:hover");
      if (st.lingering || st.drawer || st.room.untrusted || dragging || menu || st.draggingSeek || st.draggingPublicSeek || aiming || insideText()) {
        idleTimer = setTimeout(hide, 600);
        return;
      }
      shell.classList.remove("peek");
      updateSideButton();
      tuck(() => {
        shell.classList.add("idle");
        shell.classList.remove("show-top");
      });
    }
    let occupants = 0, lingered = false;
    function update() {
      const pb = st.playback;
      if (lingered !== Boolean(st.lingering)) { lingered = Boolean(st.lingering); wake(); }      // 放完了自己亮起来，关掉小卡才照常收
      const count = st.room.active ? Math.max(2, st.room.members.length) : 2;
      if (occupants !== count) {
        occupants = count;
        if (shell.classList.contains("hall-room")) fitFloor();
      }
      if (!pb.loaded || st.view !== "player" || !st.connected || st.drawer ||
          (holding && (holding.entry !== pb.entry || holding.session !== st.room.session))) {
        cancelArrow();
        endHold();
      }
      const enableLocks = !deck.hidden && !!(pb.loaded || pb.replacing) && st.connected;
      if (canLock !== enableLocks) {
        canLock = enableLocks;
        paintLock();
        if (canLock) wake();
        else {
          clearTimeout(lockTimer);
          shell.classList.remove("show-locks");
        }
        layout();
      }
      // 面板页没有画面。它也收得到放映窗的全屏、铺满状态，但不能跟着换成影院排版。
      const nextMode = st.role === "panel" || st.view !== "player" ? "" : st.pip ? "pip" : st.fullscreen ? "full" :
        st.wide ? "wide" : "";
      if (nextMode !== activeMode) {
        activeMode = nextMode;
        close();
        untuck();
        shell.classList.remove("peek", "idle", "show-top");
        shell.classList.toggle("cinema", !!activeMode);
        shell.classList.toggle("mini", !!st.pip);
        pip.title = st.pip ? "还原窗口（P）" : "画中画（P）";
        pip.setAttribute("aria-label", pip.title);
        pip.innerHTML = icon(st.pip ? "restore" : "mini", 19);
        wake();
        layout();
      }
      // 放映窗平时就是铺满的，这个按钮用来把上下栏固定住。单窗口时仍是临时宽屏。
      const own = st.role === "player";
      const wideTitle = own ? (st.wide ? "固定上下栏（W）" : "自动收起上下栏（W）") : st.wide ? "退出宽屏（W）" : "宽屏（W）";
      if (wide.title !== wideTitle) {
        wide.title = wideTitle;
        wide.setAttribute("aria-label", wideTitle);
        wide.classList.toggle("lit", own ? !st.wide : !!st.wide);
        wide.innerHTML = icon(own ? "pin" : "cinema", 19);
      }
      wide.hidden = own && !!st.fullscreen;                 // 全屏时上下栏本来就会收起
      if (pb.loaded && !hadPlayback) wake();
      if ((menu === "subtitles" || menu === "audio") && subtitleEntry !== pb.entry) close();
      if (menu === "danmaku") {
        const visible = panel.querySelector("[data-action=overlay]");
        if (visible) {
          visible.hidden = !pb.danmaku_track;
          visible.textContent = pb.sub_visible ? "隐藏弹幕" : "显示弹幕";
        }
      }
      hadPlayback = pb.loaded;
      if (!pb.loaded || !st.connected || st.drawer || st.room.untrusted) {
        if (shell.classList.contains("idle") || tucked) wake();
        if (!pb.loaded && menu && menu !== "danmaku") close();
      }
      updateSideButton();
      const muted = pb.muted || pb.volume === 0;
      if (muted !== soundIcon) {
        volume.innerHTML = icon(muted ? "muted" : "sound", 19);
        soundIcon = muted;
      }
      volume.classList.toggle("is-muted", muted);
      volume.setAttribute("aria-pressed", String(muted));
      volume.title = (pb.muted ? "已静音 · 点击取消静音（M）" : "音量 " + Math.round(pb.volume ?? 100) + "% · 点击静音（M）") + " · 悬停调音量 / 右半边滚轮";
      brightness.title = "画面亮度 " + (pb.brightness ?? 0) + " · 左半边滚轮调亮度" + (tune?.can.view() ? " · 点击调色与构图" : "");
      if (switching && pb.entry !== switching.entry) stopSwitching();
      else if (switching && (pb.vid != null ? pb.vid === switching.id : pb.height === switching.height)) {
        const { label } = switching;
        stopSwitching();
        notice("已切换到 " + label);
      }
      quality.textContent = switching ? switching.label + "…" : pb.height ? pb.height + "P" : "清晰度";
      quality.setAttribute("aria-busy", String(!!switching));
      for (const el of [quality, volume, brightness]) el.disabled = !pb.loaded;
      pip.disabled = !pb.loaded && !st.pip;
      if (seat) {
        seat.hidden = !hall()?.enabled;
        seat.classList.toggle("lit", !seat.hidden && hall().choice !== "off");
        if (seat.hidden && menu === "hall") close();
      }
      paintSleep();
      marks?.watch();
      chapters?.watch();
      tune?.watch();
      mini();
      replay?.watch();
      jump?.watch();
      episode?.watch();
      nitro?.watch();
      opening();
      if (menu === "replay" && !replay.on() || menu === "net" && !net.on()) close();
      if (menu === "align" && !align.on() && !align.busy()) close();
      else align?.paint();
      if (menu === "align" && alone !== st.room.replay) { alone = st.room.replay; requestAnimationFrame(place); }      // 「回到房间」出现了，让开它
      const tab = align && panel.querySelector('.tool-caption-tabs [data-action="align"]');
      if (tab && tab.hidden === align.on()) tab.hidden = !align.on();
      if (menu === "volume" || menu === "brightness") refreshSlider();
      if (menu === "rate") {
        const c = st.room.catchup;
        const smart = panel.querySelector("[data-action=catchup]");
        if (smart) {
          const changed = smart.hidden !== !c;
          smart.hidden = !c;
          if (c) {
            if (c.direction === "ahead") {
              smart.textContent = c.waiting ? "取消等待房间 · 手选倍速也会退出" :
                "暂停等待房间追上 · 领先 " + c.gap + " 秒";
            } else {
              smart.textContent = c.active ? "取消追赶 · 手选倍速也会退出" :
                "智能追赶 · " + c.rate + "× · " + (c.limited ? "时间不足" : "约 " + c.eta + " 秒");
            }
          }
          if (changed) place();
        }
        const roomMode = st.room.active && rateScope === "room";
        const activeRate = roomMode ? roomRateOf() : pb.rate;
        const allowRoom = canControlRoom();
        for (const el of panel.querySelectorAll("[data-rate-scope]")) {
          el.setAttribute("aria-pressed", String(el.dataset.rateScope === rateScope));
        }
        for (const el of panel.querySelectorAll("[data-rate]")) {
          const val = +el.dataset.rate;
          el.disabled = roomMode && (!allowRoom || val > 2);
          el.setAttribute("aria-pressed", Math.abs(val - activeRate) < .01);
        }
        const meta = panel.querySelector(".tool-rate-meta");
        if (meta) {
          const rStr = roomRateOf().toFixed(2).replace(/\.?0+$/, "") + "×";
          meta.textContent = roomMode && !allowRoom
            ? "当前房间倍速 " + rStr + "（仅房主可调）"
            : "当前房间倍速 " + rStr + (roomMode ? " · 最高 2×" : " · 长按仅作用于本机");
        }
      }
      placeBoost();
    }
    function event(type, p) {
      if (type === "preferences.updated" && menu === "keys") show("keys", true);
      if (type === "window.presentation") {
        // 放映窗刚露面，让人先看见上下栏和按钮在哪
        const appeared = p.player_visible && !wasVisible;
        wasVisible = p.player_visible;
        if (appeared) wake();
        Object.assign(st, { maximized: !!p.maximized, wide: !!p.wide, pip: !!p.pip, fullscreen: !!p.fullscreen });
        update();
      } else if (type === "window.fullscreen_changed") {
        st.fullscreen = p.enabled;
        update();
      } else if (type === "window.pointer" && p.active) {
        near(p);
      } else if (type === "window.gesture") {
        gesture(p);
      } else if (type === "window.key") {
        if (p.key === "click") close();
        if (p.key === "chat" && activeMode && (st.role !== "player" || st.fullscreen)) { shell.classList.add("peek"); updateSideButton(); }
        wake();
      }
    }
    function toggleSide() {
      if (st.role === "player" || !activeMode) return false;
      shell.classList.toggle("peek");
      updateSideButton();
      wake();
      layout();
      return true;
    }

    // 睡前定时：按钮上写还剩多久，弹层开着时每秒只改数字。旧后端没有这一项，按钮就不出现。
    function paintSleep() {
      bed.hidden = !timer || !st.sleep;
      if (bed.hidden) { if (menu === "sleep") close(); return; }
      const text = timer.label();
      if (text !== bedText) {
        bedText = text;
        bed.classList.toggle("lit", !!text);
        bed.innerHTML = icon("sleep", 19) + (text ? '<span class="yqk-num">' + text + '</span>' : "");
      }
      const tip = timer.tip();
      if (bed.title !== tip) { bed.title = tip; bed.setAttribute("aria-label", tip); }
      if (menu !== "sleep") return;
      const box = panel.querySelector(".sleep-box"), shape = timer.shape(), at = document.activeElement;
      const fresh = shape !== bedShape && !box.contains(at?.closest("input"));
      if (fresh) {
        // 键盘操作的留在原来那一项上。鼠标点的不留，不然接着按空格想暂停，会又点一次。
        const held = box.contains(at), key = held && at.matches(":focus-visible") && at.dataset.sleep;
        bedShape = shape;
        box.innerHTML = timer.html();
        if (held) (key && box.querySelector(`[data-sleep="${key}"]`) || box).focus({ preventScroll: true });
      }
      if (timer.tick(box) || fresh) place();
    }
    function sleepChanged() {
      paintSleep();
      shell.dispatchEvent(new Event("yqk-sleep"));
    }
    function place() {
      if (!menu) return;
      panel.style.maxWidth = "";
      if (menu === "keys") {                               // 速查卡摆在画面正中，不压播控栏
        const s = $("#yqk-stage").getBoundingClientRect(), d = deck.getBoundingClientRect();
        const high = (d.height && d.top > s.top ? Math.min(s.bottom, d.top) : s.bottom) - s.top;
        panel.style.maxWidth = s.width - 24 + "px";
        panel.style.maxHeight = Math.max(120, high - 24) + "px";
        panel.style.bottom = "auto";
        panel.style.left = Math.round(s.left + (s.width - panel.offsetWidth) / 2) + "px";
        panel.style.top = Math.round(s.top + Math.max(12, (high - panel.offsetHeight) / 2)) + "px";
        return layout();
      }
      if (co() && !focusButton.isConnected && !(focusButton = anchor(menu))) return close();      // 小面板重画过，按钮换了新的
      const r = focusButton.getBoundingClientRect();
      const below = co() || shell.classList.contains("hall-room") && deck.classList.contains("raised") || r.bottom < innerHeight * .4;      // 顶栏上的往下开
      let above = r.top;
      if (menu === "align" && !below) {      // 校准时要拖进度条、看小标，弹层让到播控栏上面。窗口矮就只让开进度条
        const top = Math.min(...[deck, ...deck.querySelectorAll("#yqk-deck-right")].map(el => el.getBoundingClientRect()).filter(b => b.height).map(b => b.top));
        above = Math.min(above, panel.scrollHeight + 24 <= top ? top : $(".yqk-seek-stack").getBoundingClientRect().top);
      }
      const bottom = below ? 8 : Math.min(innerHeight - 60, Math.max(8, innerHeight - above + 9));
      panel.style.top = below ? r.bottom + 9 + "px" : "";
      panel.style.bottom = below ? "auto" : bottom + "px";
      panel.style.maxHeight = Math.max(60, innerHeight - bottom - (below ? r.bottom + 9 : 12)) + "px";
      panel.style.left = clamp((r.left + r.right - panel.offsetWidth) / 2, 8, innerWidth - panel.offsetWidth - 8) + "px";
      layout();
    }
    function close() {
      if (!menu) return;
      ++qualityRequest;
      focusButton?.setAttribute("aria-expanded", "false");
      panel.classList.remove("is-keys");
      panel.hidden = true;
      panel.replaceChildren();
      marks?.close();
      chapters?.close();
      tune?.close();
      align?.close();
      replay?.close();
      jump?.close();
      net?.close();
      menu = "";
      wake();
      layout();
    }
    const option = (attr, text, checked) => '<button type="button" class="yqk-btn sm" ' + attr +
      ' aria-pressed="' + checked + '">' + text + '</button>';
    const slider = (name, title, min, max, value, unit = "", step = 1) =>
      '<label class="tool-range"><span>' + title + '</span><output>' + value + unit + '</output>' +
      '<input type="range" class="yqk-range" id="adjust-' + name + '" data-unit="' + unit +
      '" min="' + min + '" max="' + max + '" step="' + step + '" value="' + value + '"></label>';
    function paint(input) {
      const v = +input.value;
      input.previousElementSibling.value = v + input.dataset.unit;
      input.style.setProperty("--v", (v - input.min) * 100 / (input.max - input.min) + "%");
    }
    function stopSwitching() {
      clearTimeout(switchTimer);
      switching = null;
    }
    function switchQuality(entry, track, label) {
      stopSwitching();
      const job = switching = { entry: st.playback.entry, id: track.id, height: track.height, label };
      const drop = () => { if (switching === job) { stopSwitching(); update(); } };
      switchTimer = setTimeout(drop, 20000);
      notice("正在切换到 " + label, 2500);
      update();
      controls("quality", { entry, id: track.id }).catch(err => { drop(); fail(err); });
    }
    async function qualities() {
      const seq = ++qualityRequest;
      try {
        const data = await controls("qualities", {});
        if (seq !== qualityRequest) return;
        const tracks = data.tracks;
        const rows = $("#quality-rows");
        rows.textContent = "";
        const resolution = t => t.height && Math.min(t.height, t.width || t.height);
        const best = tracks[0] && resolution(tracks[0]);
        const codec = t => ({ h264: "H.264", hevc: "HEVC", av1: "AV1" })[t.codec] || t.codec?.toUpperCase();
        if (data.bilibili) {
          const note = document.createElement("small");
          note.className = "quality-note";
          note.textContent = (best ? "本片最高 " + best + "P。" : "") +
            "可选画质取决于 B 站当前提供的片源和播放权限。";
          rows.before(note);
        }
        if (tracks.length < 2) {
          const description = tracks.length ? [best && best + "P", codec(tracks[0])].filter(Boolean).join(" · ") : "";
          rows.textContent = (description || "当前片源") + " · 没有其他清晰度可选";
        } else {
          const grouped = new Map();
          for (const t of tracks) {
            const group = resolution(t) || "track" + t.id;
            // Each group starts with its highest frame rate / bitrate. Keep a
            // manually selected encoding visible until the user changes it.
            if (!grouped.has(group) || t.selected) grouped.set(group, t);
          }
          function draw(expanded) {
            rows.replaceChildren();
            const compact = grouped.size > 1 && grouped.size < tracks.length;
            for (const t of (expanded || !compact ? tracks : grouped.values())) {
              const choice = document.createElement("button");
              choice.type = "button";
              choice.className = "yqk-btn sm";
              choice.setAttribute("aria-pressed", t.selected);
              choice.dataset.height = resolution(t) || "";
              if (best && t === tracks[0]) choice.dataset.best = "true";
              const label = document.createElement("b");
              label.textContent = t.height ? resolution(t) + "P" : "轨道 " + t.id;
              const info = document.createElement("small");
              info.textContent = [codec(t), t.fps && t.fps + " fps",
                t.bitrate && Math.round(t.bitrate / 1000) + " kbps"].filter(Boolean).join(" · ") || "轨道 " + t.id;
              choice.title = [t.width && t.height && t.width + " × " + t.height, info.textContent].filter(Boolean).join(" · ");
              choice.append(label, info);
              choice.onclick = () => {
                close();
                if (!t.selected) switchQuality(data.entry, t, label.textContent);
              };
              rows.append(choice);
            }
            if (compact) {
              const more = document.createElement("button");
              more.type = "button";
              more.className = "yqk-btn sm";
              more.textContent = expanded ? "收起其他编码" : "全部编码（" + tracks.length + " 条视频轨）";
              more.onclick = () => draw(!expanded);
              rows.append(more);
            }
            place();
          }
          draw(false);
        }
        place();
      } catch (err) { if (seq === qualityRequest) { close(); fail(err); } }
    }
    // 片源里写的是语言代码，两位三位的都有，换成中文名字。压制组常写的 chs、cht 不是标准代码，中文也只分简繁，单独认。
    const tongues = new Intl.DisplayNames(["zh-CN"], { type: "language", fallback: "none" });
    function tongue(code) {
      const lang = (code || "").toLowerCase().replace(/_/g, "-");
      if (!lang || lang === "und") return "";
      if (/^(cht|tc)$|^(zh|chi|zho)-(.*-)?(hant|tw|hk|mo)\b/.test(lang)) return "繁体中文";
      if (/^(chs|sc)$|^(zh|chi|zho)-/.test(lang)) return "简体中文";
      try { return { cn: "中文", jp: "日语", kr: "韩语" }[lang] || tongues.of(lang) || code; }
      catch { return code; }
    }
    function trackLabel(t) {
      const label = [tongue(t.language), (t.codec || "").toUpperCase(), t.external ? "外接" : ""].filter(Boolean);
      return t.id + " · " + (label.join(" · ") || "字幕轨");
    }
    // 只有桌面桥给出的纯文件名可在选轨行展示。切换消息和画面上的提示仍用轨号或语种。
    function localTrack(t) {
      const name = t.local_title;
      return typeof name === "string" && name && name.trim() === name && !name.endsWith(".") &&
        !/[\\/:*?"<>|\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/.test(name) &&
        Array.from(name).length <= 255 ? name : "";
    }
    function trackName(button, text, hint) {
      button.title = text + " · " + hint;
      // 长文件名保留尾部，方便分辨同一片源的语言后缀。
      const parts = Array.from(text), span = document.createElement("span");
      span.className = "tool-track-name";
      if (parts.length > 15) {
        span.append(Object.assign(document.createElement("span"), { textContent: parts.slice(0, -10).join("") }),
          parts.slice(-10).join(""));
      } else span.textContent = text;
      button.append(span);
    }
    // 打开字幕这组菜单时才问一次。单独加载的本机配音也要能认出文件名。
    async function readAudio(data) {
      if (st.player?.capabilities?.audio_tracks === false) return;                // 这种播放器查不到音轨
      const asked = st.playback.entry;
      try {
        const info = data || await client.request("control.audio_tracks", {});
        if (info?.entry !== st.playback.entry || !Array.isArray(info.tracks)) return;
        audio = info;
      } catch (err) {                                      // 旧版后端不认识这个请求，当作没有
        if (asked === st.playback.entry && err?.code !== "BAD_REQUEST" && menu === "audio") fail(err);
      }
      paintAudio();
    }
    function voices() {
      if (audio.entry !== st.playback.entry) return [];
      const { tracks } = audio;
      return tracks.length > 1 || (tracks.length === 1 && localTrack(tracks[0])) ? tracks : [];
    }
    function paintAudio() {
      const tab = panel.querySelector("[data-action=audio]"), host = panel.querySelector("#audio-list"), list = voices(), some = Boolean(list.length || tune?.can.delay());
      if (tab && tab.hidden === some) tab.hidden = !some;
      if (!host) return;
      if (!list.length) { host.innerHTML = "<small>这部片子只有一条音轨</small>"; return place(); }
      const names = list.map((t, i) => tongue(t.language) || "音轨 " + (i + 1));
      const files = list.map(localTrack);
      const at = host.contains(document.activeElement) && document.activeElement.dataset.voice;
      const local = list.some((t, i) => t.selected && files[i]);
      const hint = local ? "本机音轨仅这次加载。" : st.player?.capabilities?.track_preferences ? "这部片子下次还用这条。" : "换片后恢复默认。";
      host.innerHTML = '<div class="tool-sub-tracks" role="group" aria-label="音轨"></div><small>' + (st.room.active ? "只换自己这边的声音，" : "") + hint + '</small>';
      list.forEach((t, i) => {
        const b = document.createElement("button"), same = names.slice(0, i).filter(n => n === names[i]).length;      // 同一种语言有好几条时编上号
        b.type = "button";
        b.className = "yqk-btn sm";
        b.dataset.voice = String(t.id);
        b.dataset.name = names[i] + (same ? " " + (same + 1) : "");
        b.setAttribute("aria-pressed", String(t.selected));
        if (files[i]) {
          const n = files.slice(0, i).filter(file => file === files[i]).length;
          trackName(b, files[i] + (n ? " (" + (n + 1) + ")" : ""), b.dataset.name);
        } else b.append(Object.assign(document.createElement("span"), { textContent: b.dataset.name }));
        b.append(Object.assign(document.createElement("small"), { textContent: (t.codec || "").toUpperCase() }));
        host.firstElementChild.append(b);
      });
      if (at) host.querySelector('[data-voice="' + at + '"]')?.focus({ preventScroll: true });
      place();
    }
    let voicing = false;
    async function pickAudio(target) {
      const entry = subtitleEntry, { voice, name } = target.dataset;
      if (voicing || target.getAttribute("aria-pressed") === "true") return;
      voicing = true;
      try {
        const info = await client.request("control.audio_track", { entry, id: Number(voice) });
        if (entry !== st.playback.entry) return;
        await readAudio(info);
        notice("音轨 · " + name);
      } catch (err) { fail(err); if (entry === st.playback.entry) await readAudio(); }
      finally { voicing = false; }
    }
    const nudge = n => {
      const hint = "字幕" + (n < 0 ? "提前 " : "延后 ") + Math.abs(n) + " 秒";
      return '<button type="button" class="yqk-btn sm plain" data-shift="' + n + '" title="' + hint + '" aria-label="' + hint + '">' + (n < 0 ? "−" : "+") + Math.abs(n) + '</button>';
    };
    // 外挂字幕认错编码时换一种重读，只读一份临时的，不改原文件
    const CODES = [["auto", "自动认"], ["GB18030", "简体"], ["Big5", "繁体"], ["Shift-JIS", "日文"], ["UTF-8", "UTF-8"], ["UTF-16LE", "UTF-16"]];
    let recoding = false;
    async function readSubtitles(data, focusSelector) {
      const host = panel.querySelector("#subtitle-list");
      if (!host) return;
      const current = () => menu === "subtitles" && host.isConnected && subtitleEntry === st.playback.entry;
      try {
        const info = data || await client.request("control.subtitles");
        if (!current()) return;
        if (info.entry !== subtitleEntry) { close(); return; }
        const caps = st.player?.capabilities, remote = !!st.companion;
        const selected = info.tracks.find(t => t.selected), able = !remote && caps?.secondary_subtitle === true;
        const twice = able && !info.secondary_blocked && info.tracks.length > 1;
        host.innerHTML = (remote ? "" : '<button type="button" class="yqk-btn quiet" data-action="subtitle-open">加载本地字幕…</button>') +
          (info.tracks.length ? '<div class="tool-sub-tracks" aria-label="字幕轨道"></div>' :
            remote ? '<small>没有可选的内置字幕。可以在播放器里加载字幕文件。</small>' :
            '<small>也可直接拖入 SRT、ASS、SSA、VTT 或 LRC 字幕，仅自己可见。</small>') +
          (able && info.secondary_blocked ? '<small>弹幕占着画面上方的字幕位。想同时放两条字幕，先停用弹幕。</small>' : able && info.tracks.length === 1 ? '<small>再加载一份字幕，就能上下各放一条。</small>' : "") +
          (selected ? '<div class="tool-row"><span>显示字幕</span>' +
            option('data-action="subtitle-toggle"', info.visible ? "已显示" : "已隐藏", info.visible) + '</div>' +
            (!remote && selected.can_recode ? '<div class="tool-row"><span>字是乱码？</span><button type="button" class="yqk-btn sm plain" data-action="recode" aria-expanded="' + recoding + '">换编码</button></div>' +
              '<div class="tool-rates tool-codes" role="group" aria-label="字幕编码"' + (recoding ? "" : " hidden") + '>' + CODES.map(([code, name]) => option('data-encoding="' + code + '"', name, code.toLowerCase() === (selected.encoding || "").toLowerCase())).join("") + '</div>' : "") +
            (info.can_delay && (!remote || caps?.sub_delay === true) ? '<div class="tool-row"><span>字幕时间</span><button type="button" class="yqk-btn sm plain" data-shift="0">归零</button></div>' +
              '<div class="tool-sub-shift" role="group" aria-label="字幕时间">' + nudge(-.5) + nudge(-.1) + '<output></output>' + nudge(.1) + nudge(.5) + '</div>' +
              (remote ? '<small>加是晚一点出现，只调自己这边。</small>' : '<small>加是晚一点出现，不影响弹幕。</small>') : "") : "");
        for (const track of info.tracks) {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "yqk-btn sm";
          button.dataset.track = String(track.id);
          const file = !remote && track.external && localTrack(track);
          const name = file ? track.id + " · " + file : trackLabel(track);
          const label = name + (track.secondary && !twice ? " · 第二字幕" : "");
          if (file) trackName(button, label, trackLabel(track));
          else button.textContent = label;
          button.setAttribute("aria-pressed", String(track.selected));
          button.disabled = track.secondary;
          const line = document.createElement("div");
          line.className = "sub-line";
          line.append(button);
          if (twice && !track.selected) {                  // 主字幕在下面，这一条叠到画面上方
            const up = document.createElement("button");
            up.type = "button";
            up.className = "yqk-btn sm quiet";
            up.dataset.second = String(track.id);
            up.textContent = track.secondary ? "在上方" : "放上方";
            up.title = track.secondary ? "收起上方这条" : "同时放在画面上方";
            up.setAttribute("aria-label", up.title + "：" + name);
            up.setAttribute("aria-pressed", String(track.secondary));
            line.append(up);
          }
          host.querySelector(".tool-sub-tracks").append(line);
        }
        paintShift(host, info);
        place();
        if (focusSelector) host.querySelector(focusSelector)?.focus({preventScroll: true});
      } catch (err) {
        if (current()) { host.textContent = err.message || "无法读取字幕"; place(); }
      }
    }
    function paintShift(host, info) {
      const out = host.querySelector("output");
      if (!out) return;
      host.dataset.delay = String(info.delay);
      out.textContent = info.delay ? (info.delay > 0 ? "晚 " : "早 ") + Number(Math.abs(info.delay).toFixed(3)) + " 秒" : "0 秒";
      for (const b of host.querySelectorAll("[data-shift]")) {
        const spent = b.dataset.shift === "0" ? !info.delay : Math.abs(info.delay + Number(b.dataset.shift)) > 30;
        b.setAttribute("aria-disabled", String(spent));      // 不用 disabled，刚按过的那颗一禁用，键盘焦点就掉了
      }
    }
    // 连着按几下，每一下都算数。按顺序发给后端，由它在实际的值上加减，这里只改数字，不重画列表。
    let shifting = Promise.resolve();
    function shift(host, step) {
      const entry = subtitleEntry;
      return shifting = shifting.then(async () => {
        if (!host.isConnected || entry !== st.playback.entry) return;
        try { paintShift(host, await client.request("control.subtitle", step ? { entry, step } : { entry, reset: true })); }
        catch (err) { fail(err); if (host.isConnected) await readSubtitles(); }
      });
    }
    async function editSubtitles(target) {
      const host = target.closest("#subtitle-list");
      if (!host || host.hasAttribute("aria-busy")) return;
      const entry = subtitleEntry;
      let args, focus, second;
      if (target.dataset.second) {
        second = { id: target.getAttribute("aria-pressed") === "true" ? null : Number(target.dataset.second) };
        focus = '[data-second="' + target.dataset.second + '"]';
      } else if (target.dataset.track) {
        args = {id: Number(target.dataset.track)};
        focus = '[data-track="' + args.id + '"]';
      } else if (target.dataset.action === "subtitle-toggle") {
        args = {visible: target.getAttribute("aria-pressed") !== "true"};
        focus = "[data-action=subtitle-toggle]";
      } else if (target.dataset.action === "recode") {
        recoding = !recoding;
        target.setAttribute("aria-expanded", String(recoding));
        host.querySelector(".tool-codes").hidden = !recoding;
        return place();
      } else if (target.dataset.encoding) {
        args = {id: Number(host.querySelector("[data-track][aria-pressed=true]")?.dataset.track), encoding: target.dataset.encoding};
        focus = '[data-encoding="' + args.encoding + '"]';
      } else if ("shift" in target.dataset) {
        if (target.getAttribute("aria-disabled") !== "true") await shift(host, Number(target.dataset.shift));
        return;
      }
      host.setAttribute("aria-busy", "true");
      try {
        let info;
        if (second) info = await client.request("control.secondary_subtitle", {entry, ...second});
        else if (args) info = await client.request("control.subtitle", {entry, ...args});
        else if (target.dataset.action === "subtitle-open") {
          const result = await client.request("window.open_subtitle", {entry});
          if (result.cancelled) return;
          if (!result.subtitle) throw new Error("字幕未加载");
          focus = "[data-action=subtitle-open]";
        } else return;
        if (host.isConnected) await readSubtitles(info, focus);
        if (args?.encoding) notice("字幕重新读好了");
        if (second) notice(second.id == null ? "上方那条收起来了" : "上下各一条字幕");
      } catch (err) {                                      // 另一个窗口刚换过轨道，或者弹幕刚占上：看最新的，不替人再点
        if (/^(SUBTITLE_BUSY|STALE)/.test(err?.code) && host.isConnected) await readSubtitles();
        throw err;
      } finally { host.removeAttribute("aria-busy"); }
    }
    async function toggleVisibility() {
      const pb = st.playback;
      if (pb.danmaku_track) {
        const visible = !pb.sub_visible;
        await client.request("control.sub_visibility", {visible, entry: pb.entry, overlay: true});
        notice(visible ? "弹幕已显示" : "弹幕已隐藏");
        return;
      }
      const info = await client.request("control.subtitles");
      if (pb.entry !== st.playback.entry || info.entry !== pb.entry) return;
      if (!info.tracks.some(t => t.selected)) { show("subtitles", true); return; }
      const data = await client.request("control.subtitle", {entry: info.entry, visible: !info.visible});
      if (menu === "subtitles") await readSubtitles(data);
      notice(data.visible ? "字幕已显示" : "字幕已隐藏");
    }
    function danmaku() {
      const enabled = plugin()?.enabled;
      const d = { ...defaults, ...plugin()?.ui?.settings };
      return '<div class="tool-row"><span>自动加载 B 站弹幕</span>' +
        option('data-action="plugin"', enabled ? "已开启" : "开启", !!enabled) + '</div>' +
        '<button type="button" class="yqk-btn quiet sm" data-action="overlay" hidden></button>' +
        (enabled && plugin()?.ui?.preset ?
          '<div class="tool-row"><span>弹幕预设已接管样式</span><button type="button" class="yqk-btn plain sm" data-action="market">管理预设</button></div>' :
          enabled ?
          slider("size", "字号", 20, 80, d.size) +
          slider("opacity", "不透明度", 10, 100, Math.round(d.opacity * 100), "%") +
          slider("area", "显示区域", 10, 100, Math.round(d.area * 100), "%") +
          slider("duration", "滚动时长", 4, 20, d.duration, " 秒", 0.5) +
          '<div class="tool-row"><button class="yqk-btn plain sm" data-action="defaults">恢复默认</button>' +
          '<button class="yqk-btn primary sm" data-action="apply">应用并保存</button></div>' :
          '<small>开启后可调整字号、透明度、显示区域和速度。</small>');
    }
    /** 「跳片头」只在开头几分钟露面。 */
    function opening() {
      chapters?.updateChip();
      const skip = Boolean(jump?.early()) && !chapters?.hasIntro() && st.role !== "panel";
      if (intro.hidden === skip) intro.hidden = !skip;
      if (!skip) { if (menu === "intro") close(); return; }
      const go = intro.firstElementChild, { found, text } = jump.tip(), tip = st.room.active ? (found ? text.split("，")[0] : "跳过片头") + "，选自己跳还是大家一起跳" : text;
      if (go.title !== tip) { go.title = tip; go.setAttribute("aria-label", tip); }
      go.classList.toggle("lit", found);
    }
    /** 每秒一次的进度只走这里：题目的倒计时、片头按钮、弹层里写着的时刻。 */
    function tick() {
      marks?.watch();
      chapters?.watch();
      tune?.watch();
      replay?.watch();
      episode?.watch();
      opening();
    }
    /** 小面板上的书签、校准按钮该不该在，变了才请它重画。 */
    let miniKey = "|";
    function mini() {
      const key = [co() && st.companion ? [!!marks?.on(), !!align?.on(), align?.chip(), st.player?.capabilities?.subtitles].join() : "", chip()].join("|");
      if (key === miniKey) return;
      miniKey = key;
      if (co()) { redrawMini(); companionCaptions(); }
    }
    /** 小面板上的「下一集」。放映窗开着时看播控就行，放完了、或者画面在外部播放器里才摆。 */
    const chip = () => co() && episode?.offer && (st.companion || st.playback.ended) ? episode.offer.title : "";
    // 伴侣的小面板会整块换掉。只观察落地页的直接子节点，不监听进度和聊天。
    function companionCaptions() {
      if (!st.companion) return;
      const row = $(".yqk-co-tools");
      if (!row) return;
      const old = row.querySelector("[data-tool=subtitles]");
      if (st.player?.capabilities?.subtitles !== true) {
        old?.remove();
        if (menu === "subtitles") close();
        return;
      }
      if (old) return;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "yqk-btn icon quiet sm";
      btn.dataset.tool = "subtitles";
      btn.setAttribute("aria-expanded", String(menu === "subtitles"));
      btn.title = "字幕";
      btn.setAttribute("aria-label", btn.title);
      btn.innerHTML = icon("captions", 15);
      row.insertBefore(btn, row.querySelector("[data-tool=audio], [data-tool=sleep]"));
    }
    const landing = $("#yqk-landing");
    const captions = landing && new MutationObserver(companionCaptions);
    captions?.observe(landing, {childList: true});
    // 外部播放器没有放映窗，从小面板的按钮下面打开
    // 诊断在哪种播放器的小面板里都能看
    const co = () => st.role === "panel", inBook = kind => kind === "marks" || kind === "chapters" || kind === "replay";
    /** 书签弹层上面那排页签。只有一页时就写标题。 */
    function tabs() {
      const list = pages(), row = panel.querySelector(".book-tabs"), names = { marks: "书签", chapters: "章节", replay: "陪看票" };
      if (!row || row.dataset.pages === list.join()) return;
      row.dataset.pages = list.join();
      row.innerHTML = list.length > 1 ? '<div class="tool-seg tool-caption-tabs">' + list.map(kind => option('data-action="' + kind + '"', names[kind], kind === menu)).join("") + '</div>' : "<strong>" + names[menu] + "</strong>";
    }
    const anchor = kind => [...shell.querySelectorAll('[data-tool="' + (inBook(kind) ? "marks" : kind) + '"]')].find(b => b.offsetWidth);
    function show(kind, fresh = false) {
      if (co() ? !anchor(kind) : st.view !== "player" || (kind === "hall" && (!hall()?.enabled || seat?.hidden))) return;
      const same = kind === menu;
      close();
      if (same && !fresh || kind === "align" && !align?.on() || kind === "replay" && !replay?.on() || kind === "chapters" && !chapters?.on() || kind === "net" && !net?.on() || kind === "intro" && !jump?.on()) return;
      menu = kind;
      const textTracks = kind === "danmaku" || kind === "subtitles" || kind === "audio" || kind === "align";
      focusButton = co() || kind === "net" ? anchor(kind) : textTracks ? sub : inBook(kind) ? flag : $("#yqk-btn-" + kind);
      focusButton?.setAttribute("aria-expanded", "true");
      panel.classList.toggle("is-keys", kind === "keys");
      panel.classList.toggle("is-marks", inBook(kind));
      const titles = { keys: "快捷键和手势", sleep: "睡前定时", marks: "书签", chapters: "章节", subtitles: "字幕", audio: "声音", volume: "音量", brightness: tune?.can.view() ? "画面" : "画面亮度", rate: "播放速度", quality: "清晰度", danmaku: "弹幕设置", hall: "放映厅", align: "片源校准", replay: "陪看票", intro: "跳过片头", net: "连接诊断" };
      let body;
      if (kind === "sleep") { timer.clear(); bedShape = ""; body = '<div class="sleep-box" tabindex="-1"></div>'; }
      else if (["marks", "chapters", "replay", "intro", "net"].includes(kind)) body = '<div class="' + kind + '-box" tabindex="-1"></div>';
      else if (kind === "keys") body = window.YqkKeys.html({ seekStep: st.prefs.seek_step, seats: Boolean(hall()?.enabled), single: st.role === "combined" });
      else if (kind === "rate") {
        if (!st.room.active) rateScope = "personal";
        const scopeBar = st.room.active
          ? '<div class="tool-seg" role="group" aria-label="倍速范围">' +
              option('data-rate-scope="personal"', "个人倍速", rateScope === "personal") +
              option('data-rate-scope="room"', "房间倍速", rateScope === "room") +
            '</div>'
          : "";
        body = scopeBar +
          '<button type="button" data-action="catchup" hidden class="yqk-btn primary sm"></button>' +
          '<div class="tool-rates">' + speeds.map(n => option('data-rate="' + n + '"', n + "×",
          Math.abs(n - st.playback.rate) < .01)).join("") + '</div>' +
          (st.room.active ? '<small class="tool-rate-meta yqk-num"></small>' : "") + '<div class="play-box" tabindex="-1"></div>';
      } else if (kind === "volume" || kind === "brightness") {
        const sound = kind === "volume";
        body = slider(kind, sound ? "播放器音量" : "亮度", sound ? 0 : -100, 100, 0, sound ? "%" : "") +
          (sound ? "" : '<div class="tune-colors" hidden></div>') +
          '<div class="tool-row"><small>' + (sound ? "点击图标静音 · 右半边滚轮" : "在画面左半边滚动滚轮") +
          '</small><button class="yqk-btn sm plain" data-action="reset"></button></div>' + (sound ? "" : '<div class="picture-box" tabindex="-1"></div>');
      } else if (kind === "quality") body = '<div id="quality-rows">正在读取片源…</div>';
      else if (kind === "subtitles") {
        subtitleEntry = st.playback.entry;
        body = '<div id="subtitle-list">正在读取字幕…</div>';
      } else if (kind === "audio") {
        subtitleEntry = st.playback.entry;
        body = (st.player?.capabilities?.audio_tracks === false ? "" : '<div id="audio-list"></div>') + '<div class="sound-box" tabindex="-1"></div>';
      } else if (kind === "align") body = '<div class="align-box" tabindex="-1"></div>';
      else if (kind === "hall") body = hall().menu();
      else body = danmaku();
      if (kind === "marks" || kind === "chapters") book = kind;
      const title = inBook(kind) ? '<div class="book-tabs"></div>' :
        textTracks && !co() ? '<div class="tool-seg tool-caption-tabs">' +
        option('data-action="danmaku"', "弹幕", kind === "danmaku") +
        option('data-action="subtitles"', "字幕", kind === "subtitles") +
        option('data-action="audio" title="音轨和声音早晚"' + (voices().length || tune?.can.delay() ? "" : " hidden"), "声音", kind === "audio") +
        (align ? option('data-action="align" title="我的片源和房间差几秒"' + (align.on() ? "" : " hidden"), "校准", kind === "align") : "") + '</div>' : '<strong>' + titles[kind] + '</strong>';
      panel.innerHTML = '<div class="tool-row">' + title +
        '<button type="button" class="yqk-btn sm icon" data-action="close" aria-label="关闭设置">' + icon("close", 14) + '</button></div>' + body;
      panel.setAttribute("aria-label", textTracks && !co() ? "弹幕、字幕、声音和校准" : titles[kind]);
      tabs();
      revealTool(panel);
      if (kind === "hall") hall().bind(panel);
      else for (const input of panel.querySelectorAll("input[type=range]")) {
        input.dataset.initial = input.value;
        paint(input);
      }
      if (kind === "marks") marks.open(panel.querySelector(".marks-box"));
      if (kind === "chapters") chapters.open(panel.querySelector(".chapters-box"));
      if (kind === "rate") tune?.openPlay(panel.querySelector(".play-box"));
      if (kind === "brightness") tune?.openPicture(panel.querySelector(".picture-box"));
      if (kind === "audio") tune?.openSound(panel.querySelector(".sound-box"));
      if (kind === "align") align.open(panel.querySelector(".align-box"));
      if (kind === "replay") replay.open(panel.querySelector(".replay-box"));
      if (kind === "intro") jump.open(panel.querySelector(".intro-box"));
      if (kind === "net") net.open(panel.querySelector(".net-box"));
      update();
      place();
      if (kind === "quality") qualities();
      if (kind === "subtitles") readSubtitles();
      if (kind === "audio") paintAudio();
      if (textTracks && st.playback.loaded && (!co() || kind === "audio")) readAudio();
      wake();
    }

    // Coalesce fast wheel and slider updates while mpv is processing a previous one.
    const queued = {};
    const writing = new Set();
    function refreshSlider() {
      const input = panel.querySelector("input");
      if (!input) return;
      if (!dragging && !writing.has(menu)) {
        input.value = st.playback[menu] ?? (menu === "brightness" ? 0 : 100);
        paint(input);
      }
      panel.querySelector("[data-action=reset]").textContent =
        menu === "brightness" ? (tune?.hasLevels() ? "还原画面" : "重置") : st.playback.muted ? "取消静音" : "静音";
    }
    async function adjust(name, value) {
      if (name === "brightness") tune?.custom();
      queued[name] = value;
      if (writing.has(name)) return;
      writing.add(name);
      try {
        while (name in queued) {
          const value = queued[name];
          delete queued[name];
          await controls(name, { value });
        }
      } catch (err) { delete queued[name]; fail(err); }
      finally { writing.delete(name); }
    }
    let wheelValue, wheelName, wheelAt = -Infinity;
    function step(kind, dir) {
      if (!st.playback.loaded) return;
      const sound = kind === "volume";
      const cache = sound && st.playback.shield ? "shield-volume" : kind;
      const current = cache === wheelName && performance.now() - wheelAt < 240 ?
        wheelValue : (st.playback[kind] ?? (sound ? 100 : 0));
      wheelName = cache;
      wheelAt = performance.now();
      wheelValue = clamp(Math.round(current + dir * 5), sound ? 0 : -100, 100);
      adjust(kind, wheelValue);
      if (menu === kind) {
        const input = panel.querySelector("input");
        input.value = wheelValue;
        paint(input);
      } else {
        const level = sound ? wheelValue : (wheelValue + 100) / 2;
        meter.dataset.side = sound ? "right" : "left";
        meter.innerHTML = icon(sound ? (wheelValue ? "sound" : "muted") : "sun", 18) +
          '<span class="meter-bar"><i style="height:' + level + '%"></i></span><b>' + wheelValue + (sound ? "%" : "") + '</b>';
        flashMeter(950);
      }
    }
    // Brightness on the left half of the picture, volume on the right half. Centered for notices.
    function flashMeter(ms) {
      revealTool(meter);
      const r = slot.getBoundingClientRect(), side = meter.dataset.side;
      const w = meter.offsetWidth, h = meter.offsetHeight;
      const gap = Math.min(72, r.width / 12);          // 给画面两侧的锁和拉耳让出位置
      meter.style.left = (side === "left" ? r.left + gap : side === "right" ? r.right - gap - w : r.left + (r.width - w) / 2) + "px";
      meter.style.top = (side === "center" ? r.top + r.height * 0.3 - h / 2 : r.top + (r.height - h) / 2) + "px";
      clearTimeout(meterTimer);
      meterTimer = setTimeout(() => { meter.hidden = true; layout(); }, ms);
      layout();
    }
    function notice(text, ms = 1400) {
      if (co()) return showToast("ok", text);              // 小面板里没有画面可以贴
      meter.dataset.side = "center";
      meter.textContent = text;
      flashMeter(ms);
    }

    // ---------------------------------------------------------------- lock
    function paintLock() {
      st.locked = canLock && lockWanted;
      deck.inert = st.locked;
      if (st.locked && !shell.classList.contains("locked")) tuck(() => shell.classList.toggle("locked", st.locked));
      else if (!st.locked) {
        untuck();
        shell.classList.remove("locked");
      }
      for (const lock of locks) {
        lock.dataset.icon = st.locked ? "lock" : "unlock";
        lock.dataset.label = st.locked ? "解锁 L" : "锁定画面 L";
        lock.innerHTML = icon(lock.dataset.icon, 19);
        lock.title = st.locked ? "解锁画面操作（L）" : "锁定画面操作（L）";
        lock.setAttribute("aria-label", lock.title);
        lock.setAttribute("aria-pressed", String(st.locked));
      }
    }
    function setLocked(on) {
      if (!canLock) return;
      lockWanted = on;
      try { localStorage.setItem("yqk-locked", on ? "1" : "0"); } catch {}
      if (on) {
        endHold(); cancelArrow(); close(); st.draggingSeek = false;
        shell.classList.remove("peek");
        updateSideButton();
      }
      paintLock();
      layout();
      notice(on ? "已锁定 · 按 L 或点击画面两侧的锁解锁" : "已解锁");
      wake();
    }
    function lockedHint() {
      wake();
      if (performance.now() - hintAt < 1500) return;
      hintAt = performance.now();
      notice("已锁定 · 按 L 或点锁形按钮解锁");
    }

    // ---------------------------------------------------------------- long press
    // A temporary speed while the key or the mouse button is held. In a room the backend first
    // switches to watching alone, so the others are not dragged along.
    async function startHold(source, rate) {
      if (holding || !st.playback.loaded || st.locked) return;
      if (st.playback.live) { notice("直播不能变速 · 按 End 回到最新画面"); return; }
      const leaving = st.room.active && st.room.following;
      const pending = holding = { source, rate, entry: st.playback.entry, session: st.room.session };
      boost.textContent = (rate > 1 ? "▶▶ " + rate + "× 加速播放" : "▶ " + rate + "× 慢放") +
        (leaving ? " · 暂时离开房间进度" : "");
      boost.hidden = false;
      placeBoost();
      try {
        await client.request("control.boost", { rate });
      } catch (err) {
        if (holding === pending) endHold();
        fail(err);
      }
    }
    /** 陪看票的卡片贴在画面左上角，字幕在下面中间，挡不着。小面板里贴在播放条下面。 */
    function placeCues() {
      if (!cues.hidden) {
        const panelBar = co() && $(".yqk-mini-bar"), r = panelBar ? panelBar.getBoundingClientRect() : slot.getBoundingClientRect(), top = $("#yqk-header").getBoundingClientRect();
        const y = panelBar ? r.bottom + 8 : Math.max(r.top, activeMode ? top.height : 0) + 14, x = panelBar ? 12 : r.left + 14;
        const style = "left:" + Math.round(x) + "px;top:" + Math.round(y) + "px;width:" + Math.round(panelBar ? innerWidth - 24 : Math.max(210, Math.min(300, r.width * .42))) + "px";
        if (cues.style.cssText !== style) cues.style.cssText = style;
      }
      layout();
    }
    /** 撤销跳转的提示：播控栏上面靠左，不压中间的字幕。 */
    function placeUndo() {
      if (!undoBar.hidden) {
        const s = $("#yqk-stage").getBoundingClientRect(), d = deck.getBoundingClientRect(), raised = d.height && deck.classList.contains("raised");
        const bar = d.height ? d : deck.querySelector(".yqk-play-group").getBoundingClientRect();      // 放映厅里播控栏拆成两块牌子，自己没有高度
        const high = raised ? "top:" + Math.round(d.bottom + 10) + "px" : "bottom:" + Math.round(innerHeight - s.bottom + (bar.height && bar.top < s.bottom ? s.bottom - bar.top : 52) + 12) + "px";
        const at = side => co() ? "left:12px;bottom:64px" : (side ? "right:" + Math.round(innerWidth - s.right + 14) : "left:" + Math.round(s.left + 14)) + "px;" + high;
        const put = style => { if (undoBar.dataset.at !== style) { undoBar.dataset.at = style; undoBar.style.cssText = style; } };
        put(at(false));
        // 左边正显示画面预览，或者从书签、章节的弹层里点着跳，就挪到右边去。预览的画面伸在文字框外面，要一起算
        const tip = shell.querySelector(".yqk-seek-tip"), a = undoBar.getBoundingClientRect();
        const taken = [...(tip?.checkVisibility({ opacityProperty: true, visibilityProperty: true }) ? [tip, ...tip.querySelectorAll("*")] : []), ...(menu ? [panel] : [])];
        if (taken.map(el => el.getBoundingClientRect()).some(t => t.width && t.left < a.right + 8 && t.right > a.left - 8 && t.top < a.bottom + 8 && t.bottom > a.top - 8)) put(at(true));
      }
      layout();
    }
    // Top of the picture, under the room banner when there is one (it appears once we leave the room clock).
    function placeBoost() {
      if (boost.hidden) return;
      const r = slot.getBoundingClientRect();
      const banner = $("#yqk-stage-banner"), b = banner && !banner.hidden ? banner.getBoundingClientRect() : null;
      const top = Math.max(b && b.height && b.bottom > r.top && b.top < r.top + r.height / 2 ? b.bottom : r.top, low && activeMode ? $("#yqk-header").offsetHeight : 0);      // 手还在按钮上，顶栏也露着
      const left = Math.round(r.left + (r.width - boost.offsetWidth) / 2) + "px";
      const y = Math.round(top + Math.min(20, r.height / 12)) + "px";
      if (boost.style.left === left && boost.style.top === y) return;
      boost.style.left = left;
      boost.style.top = y;
      layout();
    }
    function endHold(source) {
      if (!holding || (source && holding.source !== source)) return;
      holding = null;
      boost.hidden = true;
      layout();
      client.request("control.boost", { rate: null }).catch(() => {});
    }
    function cancelArrow() {
      if (!arrow) return;
      clearTimeout(arrow.timer);
      arrow = null;
    }
    const seekBy = (delta, scope) => {
      const data = { pos: delta, mode: "relative" };
      if (scope) data.scope = scope;
      return client.request("control.seek", data).catch(fail);
    };

    // Clicks on the picture reach the page through the window (mpv owns that part of the screen).
    function gesture(p) {
      if (p.kind === "hold_end") { endHold("mouse"); return; }
      if (!["tap", "double", "hold_start", "wheel"].includes(p.kind)) return;       // 按下、右键归放映厅
      if (!st.playback.loaded || st.drawer) return;
      if (st.view !== "player") {
        if (!st.drawer && (p.kind === "tap" || p.kind === "double")) handleAction("go-player");
        return;
      }
      if (st.locked) { lockedHint(); return; }
      if (p.kind === "tap") {
        document.activeElement?.blur();
        if (menu) close();                  // a click next to an open panel only closes it
        else handleAction("ctrl-toggle");
      } else if (p.kind === "double") {
        if (st.pip) mode("pip", false);
        else handleAction("ctrl-fullscreen");
      } else if (p.kind === "hold_start") {
        startHold("mouse", 2);
      } else if (p.kind === "wheel" && !p.ctrl) {
        step(p.shift || p.x < 0.5 ? "brightness" : "volume", p.step > 0 ? 1 : -1);
      }
      wake();
    }
    const mute = () => controls("mute", { muted: !st.playback.muted }).catch(fail);
    function key(e, { publicTrack, companion } = {}) {
      const k = e.key.toLowerCase();
      if (k === "g" && !st.locked && nitro?.on()) {
        if (!e.repeat) nitro.press();
        e.preventDefault();
        return true;
      }
      if (k === "l") {
        if (!e.repeat) setLocked(!st.locked);
      } else if (st.locked && ([" ", "arrowleft", "arrowright", "arrowup", "arrowdown", "end", "pageup", "pagedown", "b", "f", "w", "p", "m", "j", "v", "s", "n"].includes(k) || /^(Comma|Period|Bracket|Backslash)/.test(e.code) && !e.shiftKey)) {
        if (!e.repeat) lockedHint();
      } else if (st.playback.live && (k === "arrowleft" || k === "arrowright" || k === "end")) {
        if (e.repeat) { /* 按着不放也只说一次 */ }
        else if (k === "end") handleAction("ctrl-live");
        else notice("直播不能快进快退 · 按 End 回到最新画面");
      } else if (k === "arrowleft" || k === "arrowright") {
        // Short press: configured seek step. Held for 350 ms: 2x (right) or 0.5x (left) until let go.
        if (!e.repeat && !arrow && st.playback.loaded) {
          const fast = k === "arrowright";
          const a = arrow = { key: k, dir: fast ? 1 : -1, held: false,
            scope: e.shiftKey ? "personal" : publicTrack ? "room" : null, valid: controlGuard(companion) };
          a.timer = setTimeout(() => {
            if (!a.valid()) return cancelArrow();
            a.held = true;
            startHold("key", fast ? 2 : 0.5);
          }, 350);
        }
      } else if (k === "p" || ((k === "escape" || k === "f") && st.pip)) {
        if (!e.repeat && !pip.disabled) mode("pip", !st.pip);
      } else if (!st.pip && (k === "w" || (k === "escape" && st.wide && st.role !== "player"))) {
        if (!e.repeat && !wide.hidden) mode("wide", !st.wide);
      } else if (k === "m" && st.playback.loaded) {
        if (!e.repeat) mute();
      } else if (k === "j" && st.playback.loaded) {
        if (!e.repeat) show("subtitles");
      } else if (k === "v" && st.playback.loaded) {
        if (!e.repeat) toggleVisibility().catch(fail);
      } else if (k === "b" && st.playback.loaded) {
        if (!e.repeat) marks?.quick(e.shiftKey);
      } else if (k === "n" && episode?.offer) {
        if (!e.repeat) episode.go();
      } else if ((k === "pageup" || k === "pagedown") && chapters?.numbered()) {
        if (!e.repeat) chapters.go(k === "pageup" ? "previous" : "next");
      } else if (st.playback.loaded && tune?.key(e)) {
        /* 逐帧和循环的键，tune.js 已经办了 */
      } else if (k === "arrowup" || k === "arrowdown") {
        step(e.shiftKey ? "brightness" : "volume", k === "arrowup" ? 1 : -1);
      } else return false;
      e.preventDefault();
      return true;
    }

    function scheduleVolumeClose() {
      clearTimeout(volHoverTimer);
      if (menu !== "volume") return;
      volHoverTimer = setTimeout(() => {
        if (menu === "volume" && !dragging && !volume.matches(":hover") && !panel.matches(":hover")) close();
      }, 260);
    }
    on(volume, "pointerenter", () => {
      clearTimeout(volHoverTimer);
      // 已经打开别的菜单时，路过不抢，点击才切换。
      if (st.playback.loaded && !st.locked && st.view === "player" && !menu) show("volume", true);
    });
    on(volume, "pointerleave", scheduleVolumeClose);
    on(panel, "pointerenter", () => clearTimeout(volHoverTimer));
    on(panel, "pointerleave", scheduleVolumeClose);

    on(shell, "click", e => {
      const kind = e.target.closest("[data-tool]")?.dataset.tool;
      if (!kind) return;
      if (kind === "pip" || kind === "wide") mode(kind, !st[kind]);
      else if (kind === "lock") setLocked(!st.locked);
      else if (kind === "volume") {
        if (st.playback.loaded && !st.locked) {
          mute();
          if (menu !== "volume") show("volume", true);
        }
      } else if (kind === "intro-go") {
        e.target.closest("button").blur();
        if (st.room.active) show("intro"); else jump.skip();
      } else if (kind === "next") {
        e.target.closest("button").blur();
        episode.go();
      } else show(kind !== "marks" ? kind : pages().includes(book) ? book : pages()[0] || kind);
    });
    /** 鼠标点过的按钮不留焦点，接着按空格照样是暂停。 */
    const ease = target => { if (!target.matches(":focus-visible")) target.closest("[tabindex='-1']")?.focus({ preventScroll: true }); };
    // 默契加速要按着：移开、切走、松手在窗口外都算松开
    on(shell, "pointerdown", e => {
      const b = e.button === 0 && e.target.closest("[data-nitro]");
      if (!b || !nitro.press()) return;
      e.preventDefault();
      try { b.setPointerCapture(e.pointerId); } catch (_) { /* 抓不住也有下面几条兜着 */ }
    });
    for (const name of ["pointerup", "pointercancel", "blur"]) on(window, name, () => nitro?.stop());
    on(document, "visibilitychange", () => { if (document.hidden) nitro?.stop(); });
    on(document, "keyup", e => { if (e.key.toLowerCase() === "g") nitro?.stop(); });
    on(panel, "input", e => {
      const input = e.target;
      if (menu === "sleep") return timer.typing(input.value);
      if (menu === "marks") return marks.typing(input.value);
      if (menu === "chapters") return;
      if (menu === "replay") return replay.typing(input);
      if (menu === "intro") return jump.typing(input);
      if (menu === "align") return;
      if (input.type !== "range" || menu === "hall") return;
      paint(input);
      if (input.dataset.grade) return tune.grade(input);
      if (menu === "brightness" || menu === "volume") adjust(menu, +input.value);
    });
    on(panel, "click", async e => {
      const target = e.target.closest("button");
      if (!target) return;
      if (target.dataset.sleep) { timer.act(target.dataset.sleep); return; }
      if (menu === "marks" && (target.dataset.mark || target.dataset.markAct)) { marks.click(target); return; }
      if (target.dataset.series) { ease(target); await chapters.save(target.dataset.series); return; }
      if (target.dataset.chapter) { ease(target); if (target.getAttribute("aria-disabled") !== "true") await chapters.go(target.dataset.chapter); return; }
      if (target.dataset.tune) {
        if (target.dataset.tune === "mood") { delete queued.brightness; wheelAt = -Infinity; }
        ease(target); tune.click(target); return;
      }
      if (target.dataset.voice) { await pickAudio(target); return; }
      if (target.dataset.replay) { replay.click(target); return; }
      if (target.dataset.intro) { if (await jump.click(target)) close(); return; }
      if (target.dataset.net) { net.click(); return; }
      if (target.dataset.align) {
        if (!target.matches(":focus-visible")) panel.querySelector(".align-box").focus({ preventScroll: true });
        if (target.getAttribute("aria-disabled") !== "true") await align.act(target.dataset.align);
        return;
      }
      if (target.dataset.rateScope) {
        rateScope = target.dataset.rateScope === "room" ? "room" : "personal";
        update();
        return;
      }
      if (target.dataset.rate) {
        if (target.disabled) return;
        cancelArrow();
        endHold();
        const chosenScope = st.room.active ? rateScope : "personal";
        close();
        controls("rate", st.room.active ? { rate: +target.dataset.rate, scope: chosenScope } : { rate: +target.dataset.rate }).catch(fail);
        return;
      }
      try {
        if (target.closest("#subtitle-list")) { await editSubtitles(target); return; }
        switch (target.dataset.action) {
          case "danmaku": case "subtitles": case "audio": case "align": case "marks": case "chapters": case "replay":
            if (menu !== target.dataset.action) show(target.dataset.action);
            break;
          case "overlay": await toggleVisibility(); break;
          case "catchup":
            close();
            if (st.room.catchup) {
              const c = st.room.catchup;
              if (c.direction === "ahead") {
                await handleAction(c.waiting ? "cancel-catchup" : "room-wait-sync");
              } else {
                await handleAction(c.active ? "cancel-catchup" : "room-catchup");
              }
            }
            break;
          case "close": close(); break;
          case "reset":
            if (menu === "volume") mute();
            else if (tune?.hasLevels()) {
              delete queued.brightness;
              wheelAt = -Infinity;
              tune.restore();
            }
            else adjust("brightness", 0);
            break;
          case "market":
            close();
            await handleAction("drawer-plugins");
            break;
          case "plugin":
            target.disabled = true;
            await togglePlugin("danmaku", !plugin()?.enabled);
            if (menu === "danmaku") show(menu, true);
            break;
          case "defaults":
            for (const [name, val] of Object.entries(defaults)) {
              const el = $("#adjust-" + name);
              el.value = el.dataset.unit === "%" ? val * 100 : val;
              // Reset is an explicit edit of all four fields.
              delete el.dataset.initial;
              paint(el);
            }
            break;
          case "apply": {
            target.disabled = true;
            // Other windows may have edited the same preferences since opening.
            const args = {};
            for (const name of Object.keys(defaults)) {
              const el = $("#adjust-" + name);
              if (el.value !== el.dataset.initial) args[name] = el.dataset.unit === "%" ? el.value / 100 : +el.value;
            }
            if (!Object.keys(args).length) { close(); break; }
            const ui = await client.request("plugin.call", { plugin_id: "danmaku", action: "settings", args });
            if (plugin()) plugin().ui = ui;
            if (menu === "danmaku") close();
            showToast("ok", "已保存弹幕设置");
            break;
          }
        }
      } catch (err) { target.disabled = false; fail(err); }
    });
    on(shell, "wheel", e => {
      if (!e.deltaY || !st.playback.loaded || e.ctrlKey) return;
      const target = e.target.closest("[data-tool],#video-slot,#yqk-tools");
      if (!target) return;
      if (st.locked) { e.preventDefault(); lockedHint(); return; }
      const half = slot.getBoundingClientRect();
      const kind = target === panel ? menu : target === slot ?
        (e.shiftKey || e.clientX < half.left + half.width / 2 ? "brightness" : "volume") : target.dataset.tool;
      if (!["volume", "brightness"].includes(kind)) return;
      e.preventDefault();
      step(kind, e.deltaY < 0 ? 1 : -1);
    }, { passive: false });
    on(document, "keydown", e => {
      if (menu && e.key === "Escape") {
        e.preventDefault();
        close();
        focusButton?.focus({ preventScroll: true });
      }
      if (e.key.toLowerCase() === "e" && st.room.active && !insideText()) return;      // 心跳是盲按的，别把播控叫出来
      wake();
    }, { capture: true });
    on(document, "pointerdown", e => {
      if (menu && !panel.contains(e.target) && !focusButton.contains(e.target) &&
          !(menu === "align" && e.target.closest('.yqk-seek-stack, .yqk-co-seek, [data-tool="align"]'))) close();      // 打板要边拖边对，别一碰进度条就收
      dragging = e.target.matches("input[type=range]");
      wake();
    }, { capture: true });
    for (const name of ["pointerup", "pointercancel", "blur"]) on(window, name, () => { dragging = false; wake(); });
    on(document, "keyup", e => {
      const k = e.key.toLowerCase();
      if (!arrow || k !== arrow.key) return;
      const a = arrow;
      cancelArrow();
      if (a.held) endHold("key");
      else if (a.valid()) seekBy(a.dir * st.prefs.seek_step, a.scope);
    }, { capture: true });
    // A key or button let go somewhere else must not leave the video running fast.
    const letGo = () => { cancelArrow(); endHold(); };
    on(window, "blur", letGo);
    on(document, "visibilitychange", () => { if (document.hidden) letGo(); });
    on(shell, "pointermove", over);
    on(window, "resize", place);
    const plates = deck.querySelectorAll(".yqk-play-group");
    function fitFloor() {
      if (!plates[0].offsetHeight) return;
      const stage = deck.parentElement, h = stage.clientHeight;
      const unit = parseFloat(shell.style.getPropertyValue("--hall-u")) ||
        window.YqkPixel.fit(stage.clientWidth * devicePixelRatio, h * devicePixelRatio, occupants).p / devicePixelRatio;
      const floor = stage.getBoundingClientRect().bottom - slot.getBoundingClientRect().bottom;
      // 椅背约 19 格，座间距至多 46 格。小人挤到墙角时，牌子移到上方。
      const side = (stage.clientWidth - occupants * 46 * unit) / 2;
      const gutter = parseFloat(getComputedStyle(deck).getPropertyValue("--gutter"));
      const crowd = side < Math.max(plates[0].offsetWidth, plates[1].offsetWidth) + gutter;
      const raised = floor < 66 || (crowd && unit * 19 < 56);
      deck.classList.toggle("raised", raised);
      shell.classList.toggle("hall-low", raised || floor < 103 || (crowd && unit * 19 < 100));
      deck.classList.toggle("short-floor", floor < 115);
      deck.style.setProperty("--room-height", h + "px");
      deck.style.setProperty("--lock-space", h < 360 ? "54px" : "0px");
      deck.style.setProperty("--film-w", clamp(Math.floor((floor - 58) * 16 / 9) + 20, 112, 192) + "px");
    }
    const size = new ResizeObserver(() => {
      if (!cues.hidden) placeCues();
      if (!undoBar.hidden) placeUndo();
      const hall = shell.classList.contains("hall-room");
      if (hall) fitFloor();
      else {
        deck.classList.remove("raised", "short-floor");
        shell.classList.remove("hall-low");
      }
      if (hall || deck.offsetHeight) shell.style.setProperty("--deck-h", deck.offsetHeight + "px");
      place();
      if (hall && !menu) layout();
    });
    size.observe(deck);
    // 后排的容器自身一直是零高，双轨、波浪展开和追赶文字会改变各块的孔位。
    if (client.hall) {
      size.observe(slot);
      for (const part of deck.querySelectorAll("[data-hall-hole]:not(.yqk-seek-tip)")) size.observe(part);
    }
    paintLock();
    on(panel, "submit", e => {
      e.preventDefault();
      if (e.target.dataset.replayForm) return replay.submit(e.target);
      if (e.target.matches(".mark-form")) return marks.submit();
      if (e.target.matches(".align-set")) { panel.querySelector(".align-box").focus({ preventScroll: true }); return align.submit(); }
      if (!e.target.matches(".sleep-own")) return;
      document.activeElement?.blur();
      timer.own(e.target);
    });
    return { event, update, tick, key, toggleSide, show, close, lockedHint, sleepChanged, sleepLabel: () => timer?.label() || "", marks, chapters, tune, align, replay, jump, episode, nextChip: chip, voices: () => { if (menu === "audio") readAudio(); }, net, nitro, destroy() {
      marks?.destroy();
      chapters?.destroy();
      replay?.destroy();
      jump?.destroy();
      episode?.close();
      nitro?.destroy();
      net?.destroy();
      letGo();
      size.disconnect();
      captions?.disconnect();
      abort.abort();
      clearTimeout(idleTimer);
      clearTimeout(lockTimer);
      clearTimeout(tuckTimer);
      clearTimeout(meterTimer);
      clearTimeout(volHoverTimer);
      stopSwitching();
      ++qualityRequest;
    } };
  }
  window.YqkControls = { mount };
})();
