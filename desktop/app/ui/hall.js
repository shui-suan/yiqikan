/* 放映厅：和朋友坐在一起看。
 *
 * 这里是「脑子」：谁坐哪儿、在做什么、灯和幕布、鼠标键盘，算好以后告诉舞台（hall-stage.js）去画。
 * 正式版的舞台在盖住画面的透明层里（hall.html），宿主把它贴在 mpv 画面上面，不收鼠标。
 * 预览页没有透明层，就画在本页最上面，两边是同一份代码。
 *
 * 影片始终由 mpv 画。坐后排只是给 #video-slot 四周让出边，不碰播放、同步和房间进度。
 * 动作经房间转发（room.act），不进聊天、不存盘。服务器太旧就只有自己看得到。
 */
(function (global) {
  "use strict";
  const KEY = "yqk.hall", VIEWS = ["room", "front", "off"];
  const KEEP = ["live", "scene", "wardrobe", "seats", "light", "card", "ticket"];          // 透明层重开时要补发的
  const CAT = { name: "团子", npc: true, look: { kind: "mochi", hue: 356 }, state: "watch" };
  // 页面里会盖在影厅上的东西。舞台在这些地方留空。坐后排时播控栏拆成了几块，各挖各的孔。
  const OVER = "#yqk-header,#yqk-deck,#yqk-side,#yqk-tools,#yqk-meter,#yqk-boost,[data-video-hole],[data-float],.hall-room [data-hall-hole]";
  // 坐后排时窗口最下面那条灯带多高：一条进度，或者自己看时的两条。收起后还留一线。和 controls.css 的 --strip 一致。
  const STRIP = { one: 13, two: 24, wave: 27, idle: 3 };
  // 聊天里说了这些，小人就跟着做。每台电脑各自认，不多发一条消息。
  const WORDS = [
    ["laugh", /哈{3,}|h{4,}|233|笑死|xswl|笑[不得]*活|😂|🤣/i], ["cry", /呜呜|哭了|泪目|55{2,}|[tq]_[tq]|qaq|qwq|😭|😢/i],
    ["shock", /[?？]{3,}|[!！]{4,}|卧槽|我[去靠][!！]|吓死|啊{4,}|😱|😨/], ["hide", /不敢看|别过来|好可怕|害怕|救命/],
    ["cheer", /打\s*call|冲[啊鸭呀!！]|加油|好耶|燃起来|🎉/i], ["heart", /❤|♥|💕|😍|🥰|爱了|awsl|贴贴|么么|磕到/i],
    ["clap", /666|👏|👍|厉害|牛[啊哇逼批]|神回|鼓掌/], ["popcorn", /吃瓜|爆米花|🍿/], ["wave", /^(嗨|哈喽|hi|hello|来了|晚上好|大家好|拜拜|晚安|886)[~～!！。]*$/i],
  ];
  const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));
  const wait = ms => new Promise(done => setTimeout(done, ms));
  const now = () => performance.now();

  function load() {
    let d = {};
    try { d = JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) { void e; }
    const pick = (v, or) => VIEWS.includes(v) ? v : or;
    const look = d.look && global.YqkCast.KINDS.includes(d.look.kind) && d.look.hue >= 0 && d.look.hue <= 360 ? { kind: d.look.kind, hue: +d.look.hue } : null;
    // 有朋友在就坐进放映厅。自己看时默认不打扰，按 H 再进来。
    return { room: pick(d.room, "room"), solo: pick(d.solo, "off"), look, warm: d.warm !== false, met: !!d.met, told: !!d.told };
  }

  function mount({ restMenu, foley, shell, stage, slot, deck, st, client, call, snapshot, playing, loading, flipping = () => false, showToast, gesture, openMenu, openMarket, tonight = () => "", beats = () => 0, online = () => false, covered = () => false, dressed = () => {} }) {
    const { ACTS, WHEEL, lookOf } = global.YqkCast, RING = global.YqkStage.RING;
    const prefs = load(), abort = new AbortController(), quiet = global.matchMedia("(prefers-reduced-motion: reduce)");
    const on = (node, name, fn, more) => node.addEventListener(name, fn, { signal: abort.signal, ...more });
    let dead = false, applied = "off", box = { x: 0, y: 0, w: 0, h: 0 }, pic = null, aspect = 16 / 9;
    let hidden = false, busy = false, snap = true, spots = [], frame = 0;
    const save = () => { try { localStorage.setItem(KEY, JSON.stringify(prefs)); } catch (e) { void e; } };

    // ---------------------------------------------------------------- 跟舞台说话
    const kept = new Map(), keys = new Map();
    let line = null, local = null, stillDone = null;
    let audience, audienceID = 0;
    function tell(msg) {
      if (msg.t === "act" && applied !== "off" && !hidden && !covered()) foley?.play(msg.a);
      if (KEEP.includes(msg.t)) {                          // 状态没变就不重复说
        const key = JSON.stringify(msg);
        if (keys.get(msg.t) === key) return;
        keys.set(msg.t, key);
        kept.set(msg.t, msg);
      }
      if (local) local.tell(msg);
      else if (line && line.ready) line.postMessage(msg);
    }
    function hear(m) {
      if (m.t === "hello") {
        line.ready = true;
        for (const kind of KEEP) if (kept.has(kind)) line.postMessage(kept.get(kind));
        if (line.met) line.met();
      } else if (m.t === "spots") spots = m.list;
      else if (m.t === "still" && stillDone) stillDone();
      else if (m.t === "print") client.request("window.copy_image", { png: m.png }).then(() => showToast("ok", "小票已复制成图片，去聊天窗口粘贴就行"), () => showToast("warn", "没有复制上，点一下放映窗再按 C"));
    }
    let scale = 0;
    /** 舞台准备好了才算完。透明层用到了才开，久不用宿主会收走，下次重新开；开不出来就画在本页。 */
    async function link() {
      if (local) return;
      let got = null;
      scale = global.devicePixelRatio;
      if (client.hall === "layer") try { got = await client.request("window.hall", { on: true, dpr: scale }); } catch (e) { void e; }
      if (dead) return;
      if (!got || !got.layer) {
        local = global.YqkStage.mount(document.body, { report: hear });
        local.box.classList.add("in-page");
        for (const kind of KEEP) if (kept.has(kind)) local.tell(kept.get(kind));
        return;
      }
      if (!line) {
        line = new BroadcastChannel("yqk.hall");
        line.onmessage = e => { if (!dead) hear(e.data); };
      }
      if (line.ready && !got.fresh) return;
      line.ready = false;
      const met = new Promise(done => { line.met = done; });
      line.postMessage({ t: "who" });
      await Promise.race([met, wait(2500)]);
    }

    let lent = 0, opening = null;
    function acquire() {
      return opening ||= link().finally(() => { opening = null; });
    }
    /** 心跳、激光笔按需借透明层。启动期间按原顺序交付，避免松手后又补画第一笔。 */
    async function lend(msg) {
      const out = Boolean(lent);
      clearTimeout(lent);
      lent = setTimeout(() => { lent = 0; if (!dead && applied === "off" && !busy && line) client.request("window.hall", { on: false }).catch(() => {}); }, 4000);
      if (opening || applied === "off" && !out) await acquire();
      if (dead || local || !line?.ready) return false;
      line.postMessage(msg);
      return true;
    }

    // ---------------------------------------------------------------- 现在该是什么样
    const inRoom = () => st.room.active && st.room.members.length > 0;
    const choice = () => prefs[st.room.active ? "room" : "solo"];
    const available = () => st.player?.capabilities?.hall !== false && !!(st.plugins.find(p => p.plugin_id === "hall")?.enabled ?? (client.hall === "page"));
    // 打光和专线里的小人也穿这一身：图还是形象柜去取，这里多留一份给网页自己画
    const wear = global.YqkSprites.stage(() => dressed()), wornBy = new Map();
    let wornIn = "";
    const closet = global.YqkCloset.mount({
      st, client, call, openMarket,
      tell(msg) {
        tell(msg);
        if (msg.t !== "wardrobe") return;
        wear.reset(msg.items.map(i => i.art));
        for (const item of msg.items) wear.receive(item);
        dressed();
      },
      enabled: available, choice, setSeat: setView,
      base: () => prefs.look || null, notify: showToast, signal: abort.signal,
      redraw: () => { quick(); sync(); },
    });
    const myName = () => (inRoom() && (st.room.me || st.room.members.find(m => m.me)?.name)) || "我";
    // 自己没挑过时，用房间里记着的那个，和朋友看到的一样。
    const myLook = () => {
      const l = lookOf(myName(), prefs.look || (inRoom() && st.room.members.find(m => m.me)?.look));
      return { kind: l.kind, hue: l.hue, ...(closet.mine ? { art: closet.mine } : {}) };
    };
    /** 这人现在的样子。朋友刚换了一身、图还没到时先留着原来那身，不闪成别的；没做过形象、取不到图的用自带的。 */
    function figure(m) {
      const room = st.room.active ? st.room.session || "" : "", me = m.me ?? m.name === st.room.me, look = lookOf(m.name, me ? myLook() : m.look), plain = global.YqkSprites.preset(look), art = me ? closet.mine : m.look?.art;
      if (room !== wornIn) { wornIn = room; wornBy.clear(); }
      if (!global.YqkSprites.valid(art)) { wornBy.delete(m.name); return plain; }
      const pic = wear.sheetFor({ art, look });
      if (pic === plain) return wornBy.get(m.name) || plain;
      wornBy.set(m.name, pic);
      return pic;
    }
    /** 影厅能用的地方：画面原来占的那一块。坐后排时播控栏贴在地上，不占高度。 */
    function area(view) {
      const r = stage.getBoundingClientRect(), foot = view === "room" || shell.classList.contains("cinema") || deck.hidden ? 0 : deck.offsetHeight;
      return { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height - foot) };
    }
    function possible() {
      const p = st.playback;
      return available() && st.role !== "panel" && st.connected && !st.pip && playing() && (p.loaded || p.replacing || !!st.loadingLabel);
    }
    function goal() {
      if (dead || !possible() || choice() === "off") return "off";
      const a = area("room");
      return choice() === "room" && a.w >= 480 && a.h >= 300 ? "room" : "front";
    }

    /** 一格画占几个页面像素。旧画风没有格子，是 0。 */
    const cell = a => { const dpr = global.devicePixelRatio || 1, X = global.YqkPixel; return closet.pixel ? X.fit(a.w * dpr, a.h * dpr, seats().length).p / dpr : 0; };
    // 波浪靠近时才展开。始终按展开高度留座，避免光标一动名牌就被切掉。
    const floorBase = () => shell.classList.contains("bar-wave") ? STRIP.wave : STRIP.one;
    /** 银幕挂在哪。下面留出灯带和坐人的地方，播控栏出来、收起都不用再挪。形状跟着影片走，平时没有黑边。 */
    function screenIn(a, view) {
      const fit = (w, h) => { const q = Math.min(w, h * aspect); return { w: Math.round(q), h: Math.round(q / aspect) }; };
      if (view !== "room") { const s = fit(a.w, a.h); return { x: Math.round((a.w - s.w) / 2), y: Math.round((a.h - s.h) / 2), ...s }; }
      const top = Math.round(a.h * .016), foot = floorBase() + Math.round(closet.pixel ? global.YqkPixel.FOOT * cell(a) : Math.max(a.h * .17, 84));
      const s = fit(Math.min(a.w * .86, a.w - 112), a.h - top - foot);     // 两边至少放得下锁
      return { x: Math.round((a.w - s.w) / 2), y: top + Math.round((a.h - top - foot - s.h) * .45), ...s };
    }
    function layout(view) {
      const room = view === "room";
      shell.classList.toggle("hall-room", room);           // 先加类再量：播控栏这时才贴到地上
      box = area(view);
      pic = screenIn(box, view);
      const margin = room ? `${pic.y}px ${box.w - pic.x - pic.w}px ${box.h - pic.y - pic.h}px ${pic.x}px` : "", u = room && cell(box);
      if (slot.style.margin !== margin) slot.style.margin = margin;
      if (u) shell.style.setProperty("--hall-u", u + "px"); else shell.style.removeProperty("--hall-u");
    }
    /** 灯带有多高。两条时座位往上让一点，名牌才不会被压住。 */
    const strip = () => {
      const two = shell.querySelector("#yqk-seek-public-row");
      return two && !two.hidden ? Math.max(floorBase(), STRIP.two) : floorBase();
    };

    const blinds = new WeakMap();
    let blind = 0;
    function holes() {
      const list = [], cinema = shell.classList.contains("cinema"), closing = shell.classList.contains("tucking"), room = shell.classList.contains("hall-room");
      const bars = { top: 0, bottom: 0 };
      for (const el of shell.querySelectorAll(OVER)) {
        if (el.hasAttribute("data-await-paint")) continue;
        if (slot.contains(el) || (closing && el.dataset.float === "ear")) continue;
        const r = el.getBoundingClientRect(), x = r.left - box.x, y = r.top - box.y;
        if (!r.width || !r.height || x >= box.w || y >= box.h || x + r.width <= 0 || y + r.height <= 0) continue;
        if (room && deck.contains(el) && !el.classList.contains("yqk-seek-tip")) {      // 按钮牌和灯带：给个号，舞台像卷帘一样开合
          const floor = el.classList.contains("yqk-seek-stack"), h = !closing ? Math.round(r.height) : floor ? Math.min(STRIP.idle, r.height) : 0;
          if (!blinds.has(el)) blinds.set(el, ++blind);
          if (h) list.push({ id: blinds.get(el), x: Math.floor(x), y: Math.round(y + r.height) - h, w: Math.ceil(r.width), h });
          continue;
        }
        if (cinema && (el.id === "yqk-header" || el.id === "yqk-deck")) {
          if (!closing) bars[el.id === "yqk-header" ? "top" : "bottom"] = Math.round(el.id === "yqk-header" ? r.bottom - box.y : box.h - y);
          continue;
        }
        list.push({ x: Math.round(x), y: Math.round(y), w: Math.round(r.width), h: Math.round(r.height), r: parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0 });
      }
      return { list, bars };
    }

    // 朋友的 mpv 可能在最后一帧先收到房间暂停，不再产生自己的片尾事件。
    // 只认已确认的自然片尾，不能拿“暂停在最后一秒”猜测，更不能套到个人回看上。
    const together = () => inRoom() && st.room.following && !st.room.waiting && !st.room.connecting && !st.room.loading;
    const atEnd = () => !!st.playback.ended ||
      (together() && st.playback.paused && st.room.clock?.paused === true && st.room.clock.ended === true);
    let pausedAt = 0, houseTimer = 0;
    /** 场灯：找片子时亮着让大家说说话，开演就暗下去。暂停先亮一点，停久了大家转过来聊天。 */
    function house() {
      const p = st.playback;
      if (applied !== "room") return 0;
      if (loading()) return .62;
      if (atEnd()) return 1;
      if (!p.paused) { pausedAt = 0; return 0; }
      if (!pausedAt) pausedAt = now();
      const left = 4500 - (now() - pausedAt);
      clearTimeout(houseTimer);
      if (left > 0) houseTimer = setTimeout(sync, left + 20);
      return left > 0 ? .3 : .74;
    }

    // 昵称属于真人。只有独坐时才有陪看角色，不能凭“团子”两个字判定。
    const withCat = () => !inRoom() || st.room.members.length < 2;
    const catName = () => myName() === CAT.name ? "猫咪团子" : CAT.name;
    const ghostName = () => inRoom() && st.room.members.some(m => m.name === "陪看") ? "陪看票" : "陪看";      // 陪看票打开时多坐一位半透明的，只有自己看得见
    const isCat = name => withCat() && name === catName() || Boolean(st.ghost) && name === ghostName();
    function seats() {
      let list;
      if (inRoom()) {
        // 每个人看到的座位顺序都一样，不把自己排到最前。
        list = st.room.members.slice().sort((x, y) => (x.name < y.name ? -1 : 1)).map(m => {
          const { state: s, text } = global.YqkPresence.read(m, online());
          const mine = !!m.me, state = !mine && s === "away" ? "away" : s === "buffering" || s === "loading" ? "doze" : "watch";
          if (st.room.intermission?.by === m.name)
            return { name:m.name, me:mine, look:mine ? myLook() : m.look || null, state:"doze", note:m.name + " · 休息中", brief:"休息中" };
          return { name: m.name, me: mine, shield: m.shield === true, look: mine ? myLook() : m.look || null, state, note: text && !(mine && s === "away") ? m.name + " · " + text : "", brief: text };
        });
      } else list = [{ name: "我", me: true, look: myLook(), state: "watch", note: "" }];
      if (withCat()) list.push({ ...CAT, name: catName() });
      if (st.ghost) list.push({ name: ghostName(), npc: true, ghost: true, look: { kind: "mochi", hue: 200 }, state: "watch" });
      const me = list.find(m => m.me);
      if (me && st.playback.loaded && st.playback.buffering) { me.state = "doze"; me.note = me.name + " · 缓冲中"; me.brief = "缓冲中"; }
      return list;
    }

    /** 状态变了就来一次。只发变了的部分。 */
    function sync() {
      cancelAnimationFrame(frame);
      frame = 0;
      if (dead) return;
      const want = goal();
      if (want !== applied) laser?.end();
      laser?.sync();
      penBoundary(want);
      if (pendingPass && !canPass(want)) dropPass();
      if (want !== applied && !busy) { move(want); return; }
      const live = applied !== "off" && !hidden && st.playerVisible !== false && !flipping();
      if (line && applied !== "off" && scale !== global.devicePixelRatio) {     // 换到另一块缩放不同的屏幕
        scale = global.devicePixelRatio;
        client.request("window.hall", { on: true, dpr: scale }).catch(() => {});
      }
      if (applied !== "off") {
        if (!busy) layout(applied);
        const p = st.playback, { list, bars } = holes(), closed = applied === "room" && loading(), floor = applied === "room" ? strip() : 0;
        // 幕布本来就合着时（刚打开窗口），一上来就是合着的，不从开着的样子拉上
        tell({ t: "scene", box, pic, view: applied, floor, holes: list, bars, house: house(), open: closed ? 0 : 1, warm: closet.pixel && prefs.warm, calm: quiet.matches, playing: p.loaded && !p.paused && !p.ended && !loading(), snap });
        // Only a local epoch crosses the renderer channel, never the session ID.
        const session = inRoom() ? st.room.session : null;
        if (audience !== session) { audience = session; audienceID++; }
        tell({ t: "seats", scope: audienceID, list: seats() });
        tell({ t: "card", title: closed ? st.loadingLabel || p.title || "影片" : "", label: "即将放映" });
        snap = false;
        stub();
      }
      tell({ t: "live", on: live });
      shine(live);
    }
    const later = () => { if (!frame && !dead) frame = requestAnimationFrame(sync); };

    /** 换一种坐法。画面缩放由舞台用静帧演，mpv 的窗口只挪一次。 */
    async function move(want) {
      busy = true;
      try {
        const from = applied, p = st.playback;
        if (want !== "off" && from === "off") {
          await acquire();
          if (dead) return;
          want = goal();
        }
        if (want === from) return;
        const old = pic && from !== "off" ? { ...pic } : screenIn(area(), "front");
        const canFly = want !== "off" || (from === "room" && possible());
        const shot = canFly && (want === "room" || from === "room") && !flipping() && !quiet.matches && !hidden && !document.hidden && p.loaded && p.ready && p.has_video &&
          (!slot.firstElementChild || !line) && client.setVideoCover ? await snapshot() : null;
        if (dead) return;
        box = area();
        if (shot) {
          tell({ t: "live", on: true });
          const placed = new Promise(done => { stillDone = done; });
          tell({ t: "fly", url: shot.url, from: old });
          await Promise.race([placed, wait(260)]);
          stillDone = null;
          client.setVideoCover(true);
        }
        applied = want;
        snap = from === "off" && !shot;
        layout(want);
        busy = false;
        sync();
        shell.dispatchEvent(new Event("yqk-layout", { bubbles: true }));
        if (!shot) return;
        busy = true;
        tell({ t: "live", on: true });
        tell({ t: "fly", to: pic, room: want === "room", ms: 430 });
        await wait(450);
        await Promise.race([client.setVideoCover(false), wait(350)]);
        tell({ t: "fly" });
      } finally {
        busy = false;
        if (!dead) {
          if (applied !== "off" && !prefs.met) {
            prefs.met = prefs.told = true;
            save();
            setTimeout(() => { if (!dead && !covered() && !st.toast && applied !== "off") showToast("info", inRoom() ? "坐进放映厅了：右键选动作，按住朋友的头可以揉" : "坐进放映厅了：按住团子的头可以揉，按住 Q 用光点逗它"); }, 1500);
          }
          if (applied === "off" && line && !lent) client.request("window.hall", { on: false }).catch(() => {});
          sync();
        }
      }
    }

    function setView(view) {
      const key = st.room.active ? "room" : "solo";
      if (prefs[key] === view) return;
      prefs[key] = view;
      save();
      closet.update();
      quick();
      sync();
    }

    // ---------------------------------------------------------------- 银幕的光
    let lightTimer = 0, lighting = false, bright = null, startled = 0;
    // 停住的同一帧只读一次。拖动后即便仍然暂停，也要刷新墙面和肩头的光。
    let lightLive = false, sampled = null;
    function stationary(p) { return p.paused || p.ended ? p.pos : quiet.matches ? -1 : null; }
    function shine(live, wait = 60) {
      lightLive = live;
      const p = st.playback, at = stationary(p);
      if (!live || dead || document.hidden || !p.loaded || p.has_video === false || loading()) {
        clearTimeout(lightTimer);
        lightTimer = 0;
        sampled = null;
        return;
      }
      if (sampled && sampled.entry === p.entry && sampled.at === at) return;
      if (!lighting && !lightTimer) lightTimer = setTimeout(sample, wait);
    }
    async function sample() {
      lightTimer = 0;
      lighting = true;
      const p = st.playback, at = stationary(p);
      sampled = null;
      try {
        const got = await client.request("window.light", {});
        if (lightLive && !dead && p.entry === st.playback.entry && at === stationary(st.playback) &&
            got && Array.isArray(got.rgb) && got.rgb.length === 180) {
          if (at != null) sampled = { entry: p.entry, at };
          tell({ t: "light", rgb: got.rgb });
          const y = got.rgb.reduce((sum, v) => sum + v, 0) / 180;
          // 画面突然一亮，猫会吓一跳。别太频繁
          if (bright != null && y - bright > 70 && !p.paused && now() - startled > 90000 && Math.random() < .5) { startled = now(); cat("shock", 60); }
          bright = y;
        }
      } catch (e) { void e; } finally { lighting = false; }
      // 读取期间换片或改变了播放状态，尽快取新画面。窗口被遮住时降低重试频率。
      const changed = p.entry !== st.playback.entry || at !== stationary(st.playback);
      shine(lightLive, changed ? 60 : at != null ? 2200 : applied === "room" ? 380 : 900);
    }

    // ---------------------------------------------------------------- 做动作
    const echo = [];                                       // 自己已经演过的，房间转回来时不再演一遍
    let tokens = 3, tokensAt = now();
    function allowed() {                                   // 和服务器一样：连做三下，之后每秒两下
      const t = now();
      tokens = Math.min(3, tokens + (t - tokensAt) / 500);
      tokensAt = t;
      return tokens >= 1 && !!(tokens--, true);
    }
    const seated = name => isCat(name) || (inRoom() ? st.room.members.some(m => m.name === name) : name === "我");
    // 同一场次内短暂显示回传提示，给服务器 6 秒的时限留一点往返余量。
    // 只在用户按键或选择轮盘时回传，明确指向另一位朋友时优先给那一位。
    let pendingPass = null;
    function canPass(view = applied) {
      const p = pendingPass, r = st.room;
      const visible = st.role === "panel" ? prefs.room !== "off" && st.playback.loaded : view !== "off";
      return p && !dead && !st.locked && !hidden && st.playerVisible !== false && visible &&
        r.hall && p.session === r.session && p.item === r.currentItemId && now() < p.until &&
        inRoom() && r.members.some(m => m.name === p.from && !m.me);
    }
    function showPass(on) {
      const button = shell.querySelector('#yqk-hall-quick [data-hall-act="popcorn"]');
      if (button) {
        button.classList.toggle("returning", on);
        const label = on ? "回传给" + pendingPass.from : ACTS.popcorn.name;
        button.title = label + "（5）";
        button.setAttribute("aria-label", label);
      }
      if (st.role !== "panel") tell({ t: "return-pass", on });
    }
    function dropPass() {
      if (!pendingPass) return;
      clearTimeout(pendingPass.show);
      clearTimeout(pendingPass.hide);
      pendingPass = null;
      showPass(false);
    }
    function catchPass(from) {
      dropPass();
      pendingPass = { from, session: st.room.session, item: st.room.currentItemId, until: now() + 5200 };
      pendingPass.show = setTimeout(() => {
        if (canPass()) showPass(true);
      }, quiet.matches ? 0 : 1050);
      pendingPass.hide = setTimeout(dropPass, 5200);
    }
    function act(id, to) {
      if (!available() || applied === "off" || !Object.hasOwn(ACTS, id)) return false;
      const me = myName();
      if (to === me || !seated(to)) to = "";
      if (!allowed()) return true;
      if (id === "popcorn") {
        if (!to && canPass()) to = pendingPass.from;
        dropPass();
      }
      tell({ t: "act", from: me, a: id, to });
      tally(me, id);
      const friend = to && !isCat(to);
      if (inRoom() && st.room.hall && (!to || friend)) {
        echo.push({ a: id, to: to || "", at: now() });
        call("room.act", friend ? { a: id, to } : { a: id }).catch(() => {});
      }
      if (inRoom() && !st.room.hall && !warned && st.room.members.length > 1) {
        warned = true;
        showToast("info", "这个房间的服务器还不支持互动，动作只有自己看得到");
      }
      answer(id, to);
      return true;
    }
    let warned = false;
    /** 聊天框上面那一排。面板窗口里也能点，放映窗会从房间收到再演。 */
    function quick() {
      const bar = shell.querySelector("#yqk-hall-quick");
      if (!bar) return;
      const p = st.playback, look = myLook();
      const show = available() && inRoom() && st.room.hall && prefs.room !== "off" && (p.loaded || p.replacing) && (st.role === "panel" ? st.playerVisible !== false : playing());
      const lookKey = look.kind + look.hue + (closet.pixel ? "pix" : "old") + (closet.quickArt || "");
      if (bar.hidden === !show && bar.dataset.look === lookKey) return;
      bar.hidden = !show;
      if (!show) return;
      bar.dataset.look = lookKey;
      if (!bar.firstChild) {
        bar.innerHTML = WHEEL.map((id, i) => `<button type="button" data-hall-act="${id}" title="${ACTS[id].name}（${i + 1}）" aria-label="${ACTS[id].name}"></button>`).join("");
        bar.addEventListener("click", e => {
          const b = e.target.closest("[data-hall-act]");
          if (!b || bar.hidden || st.locked) return;
          b.blur();
          const id = b.dataset.hallAct;
          if (st.role !== "panel") act(id, "");
          else if (allowed()) {
            const args = { a: id };
            if (id === "popcorn" && canPass()) {
              args.to = pendingPass.from;
              dropPass();
            }
            call("room.act", args).catch(() => {});
          }
        });
      }
      const px = Math.round(36 * (devicePixelRatio || 1));
      const sheet = closet.pixel && closet.quickSheet(look);
      for (const b of bar.children) {                      // 小图是共用的，要拷一份出来
        const c = document.createElement("canvas");
        c.width = c.height = px;
        const ctx = c.getContext("2d"), id = b.dataset.hallAct;
        if (!global.YqkSprites.reaction(ctx,sheet,id,px/2,px/2,px))
          ctx.drawImage(global.YqkCast.pose(id,look,px,1.3),0,0);
        b.replaceChildren(c);
      }
    }
    const cat = (id, ms, to) => {
      const name = catName(), entry = st.playback.entry, session = st.room.session;
      setTimeout(() => {
        if (!dead && applied !== "off" && isCat(name) && entry === st.playback.entry && session === st.room.session)
          tell({ t: "act", from: name, a: id, to: to || "" });
      }, ms);
    };
    /** 一个人看的时候，团子会接话。 */
    function answer(id, to) {
      if (!withCat()) return;
      const ms = 500 + Math.random() * 700;
      if (id === "cry") cat("pat", ms, myName());
      else if (id === "heart") cat("heart", ms + 500, myName());
      else if (id === "popcorn" && isCat(to)) cat("popcorn", 1900, myName());
      else if (id !== "pat" && Math.random() < .8) cat(id, ms);
    }

    let diary = [], diaryOf = null, diaryRoom = null, bestRelay = 0;                        // 这部片子里大家都干了什么，散场时用
    function checkFilm() {
      if (diaryOf === st.playback.entry && diaryRoom === st.room.session) return;
      diary = []; bestRelay = 0;
      diaryOf = st.playback.entry; diaryRoom = st.room.session;
    }
    function tally(from, id) {
      const p = st.playback;
      if (!p.loaded || !(ACTS[id] && (!ACTS[id].hidden || id === "pat"))) return;
      checkFilm();
      if (diary.length < 2000 && !p.live) diary.push({ from, id, pos: p.pos || 0 });
    }

    // ---------------------------------------------------------------- 散场小票
    let ended = false, ticketTimer = 0;
    const time = sec => { const s = Math.floor(sec), m = Math.floor(s / 60), two = n => String(n).padStart(2, "0"); return s >= 3600 ? Math.floor(m / 60) + ":" + two(m % 60) + ":" + two(s % 60) : two(m) + ":" + two(s % 60); };
    function receipt() {
      const p = st.playback, count = {}, label = { laugh: "大笑", clap: "鼓掌", cheer: "打 call", heart: "比心", popcorn: "爆米花", shock: "吓一跳", hide: "不敢看", cry: "哭了", pat: "摸头" };
      checkFilm();
      const mine = diary;
      for (const d of mine) count[d.id] = (count[d.id] || 0) + 1;
      const counts = Object.entries(count).sort((x, y) => y[1] - x[1]).slice(0, 5).map(([id, n]) => [n, label[id]]);
      if (bestRelay > 1) {
        counts.unshift(["×" + bestRelay, "最高接力"]);
        counts.length = Math.min(counts.length, 5);
      }
      if (beats()) counts.splice(4, Infinity, ["×" + beats(), "同频"]);
      let best = null;                                     // 二十秒里动静最大的那一段
      for (const d of mine) {
        const near = mine.filter(o => o.pos >= d.pos && o.pos < d.pos + 20);
        if (near.length > 2 && (!best || near.length > best.near.length)) best = { at: d.pos, near };
      }
      let moment = "";
      if (best) {
        const sum = {};
        for (const d of best.near) sum[d.id] = (sum[d.id] || 0) + 1;
        const top = Object.entries(sum).sort((x, y) => y[1] - x[1])[0][0];
        moment = ({ laugh: "最好笑的是 ", shock: "最吓人的是 ", hide: "最不敢看的是 ", cry: "最好哭的是 ", cheer: "最燃的是 ", heart: "最心动的是 " }[top] || "最热闹的是 ") + time(best.at);
      }
      const names = together() ? st.room.members.map(m => m.name) : [myName()];
      const show = withCat() ? catName() + "陪看场" : names.length === 1 ? "我的放映" :
        names.length === 2 ? "双人场" : names.length + " 人场";
      if (withCat()) names.push(catName());
      // 文件名隐藏时，票根只印场次和片长，不另找本地路径或文件名。
      const title = p.title && p.title !== "（隐藏的文件名）" ? p.title :
        show + (p.dur > 0 ? " · " + time(Math.round(p.dur)) : "");
      const d = new Date(), two = n => String(n).padStart(2, "0");
      return { t: "ticket", title, when: d.getFullYear() + "." + two(d.getMonth() + 1) + "." + two(d.getDate()) + " " + two(d.getHours()) + ":" + two(d.getMinutes()),
        people: names.length > 6 ? names.slice(0, 5).join("、") + " 等 " + names.length + " 人" : names.join("、"), counts, moment: [moment, tonight()].filter(Boolean).join(" · ") };
    }
    /** 真正放完了才给。一会儿就接着放下一部的话，不挡着；画面被线路图盖着时，等图收起来再给。 */
    function stub() {
      const over = applied === "room" && st.playback.loaded && !st.playback.live && atEnd() && !loading() && !covered();      // 直播断了不算散场
      if (over === ended) return;
      ended = over;
      clearTimeout(ticketTimer);
      if (!over) return tell({ t: "ticket", title: "" });
      const entry = st.playback.entry, session = st.room.session, item = st.room.currentItemId, shared = together();
      ticketTimer = setTimeout(() => {
        if (!ended || dead || entry !== st.playback.entry || !atEnd()) return;
        tell(receipt());
        if (shared && together() && session === st.room.session && item === st.room.currentItemId) act("clap");
      }, 1500);
    }
    const ticketShown = () => !!(kept.get("ticket") && kept.get("ticket").title);

    // ---------------------------------------------------------------- 鼠标在哪
    let mouse = null;                                      // 页面坐标
    const place = p => ({ x: p.x * innerWidth, y: p.y * innerHeight });
    /** 画面上的鼠标归宿主管。on 期间它会不断报位置，cursor 为 false 时藏起箭头。 */
    let trackSeq = 0;
    async function track(want, cursor = true) {
      if (client.hall !== "layer") return mouse;
      // 宿主回的是开始跟踪时的快照。按 Q 的同时移到座位上，先到的新坐标优先。
      const seq = ++trackSeq, before = mouse;
      try {
        const at = await client.request("window.track", { on: want, cursor });
        if (seq === trackSeq && mouse === before && at && Number.isFinite(at.x) && Number.isFinite(at.y)) mouse = place(at);
      } catch (e) { void e; }
      return mouse;
    }
    function hit(at) {
      if (!at || applied === "off" || hidden) return null;
      let best = null, near = 1e9;
      for (const s of spots) {
        const d = Math.hypot(at.x - box.x - s.x, at.y - box.y - s.y);
        if (d < s.r * 1.2 && d < near) { best = s; near = d; }
      }
      return best;
    }

    // ---------------------------------------------------------------- 动作轮盘
    let encore = null;                                     // 按着数字键不放：{ 哪个动作, 对谁, 几时再来一遍 }
    let ring = null, stay = false, held = null;                         // stay：点一下右键，轮盘留着慢慢选
    function openRing(at) {
      if (ring || dead || hidden || st.locked || applied === "off") return false;
      endPen(true);
      at = at || { x: box.x + box.w / 2, y: box.y + box.h / 2 };
      const who = hit(at), m = RING.size / 2 + 4;
      ring = { x: clamp(at.x - box.x, m, Math.max(m, box.w - m)), y: clamp(at.y - box.y, m, Math.max(m, box.h - m)), hot: -1, from: at, since: now(), moved: false,
        to: who && who.name !== myName() ? who.name : "" };
      paintRing();
      return true;
    }
    const paintRing = () => tell({ t: "wheel", on: true, x: ring.x, y: ring.y, hot: ring.hot, to: ring.to, me: myName(), look: myLook() });
    function aim(at) {
      if (!ring || !at) return;
      const dx = at.x - box.x - ring.x, dy = at.y - box.y - ring.y;
      if (Math.hypot(at.x - ring.from.x, at.y - ring.from.y) > 12) ring.moved = true;
      const hot = Math.hypot(dx, dy) < RING.in - 6 ? -1 : (Math.round((Math.atan2(dy, dx) + Math.PI / 2) / (Math.PI * 2) * WHEEL.length) + WHEEL.length) % WHEEL.length;
      if (hot !== ring.hot) { ring.hot = hot; paintRing(); }
    }
    function closeRing(use) {
      if (stay || held) { stay = false; held = null; track(false); }
      if (!ring) return;
      const { hot, to } = ring;
      ring = null;
      tell({ t: "wheel", on: false, pick: use ? hot : -1 });
      if (use && hot >= 0) act(WHEEL[hot], to);
    }
    /** 松开右键：移到哪格就做哪个。没怎么动又松得快，就当作点一下，留着让人慢慢选。 */
    function releaseRing() {
      if (!ring || stay) return;
      if (!ring.moved && now() - ring.since < 280) { stay = true; track(true); return; }
      closeRing(true);
    }

    // ---------------------------------------------------------------- 激光笔
    // 放映厅里的 Q 仍兼顾逗猫、摸头和旧版指点。关掉放映厅也能共享画圈，
    // 朋友在另一种布局上则按各自画框重投影，始终不动视频窗和挖洞的位置。
    const laser = global.YqkLaser?.create({
      st, shell, slot, track, lend, call, aspect: () => aspect, me: myName,
      visible: () => !dead && !busy && !hidden && !flipping() && !covered() &&
        st.player?.capabilities?.hall !== false && playing() && !loading(),
    });
    let pen = null, penScene = null;
    const pointing = () => inRoom() && st.room.hall && st.room.following && !st.room.waiting && !st.room.connecting &&
      st.room.members.length > 1 && !st.room.loading && !loading() && !st.playback.buffering;
    // 一笔只属于开始时所在的画面。切片、独看或回房不会带过去上一笔的落点。
    function penBoundary(view) {
      const r = st.room, p = st.playback;
      const next = [view, r.session, r.currentItemId, r.clock?.rev, p.entry, !!pointing(),
        !!r.following, !!st.locked, hidden || st.playerVisible === false || flipping() || document.hidden];
      if (penScene && next.every((v, i) => v === penScene[i])) return;
      if (penScene) {
        endPen();
        endRub();
        encore = null;
        closeRing(false);
        tell({ t: "clear-points" });
      }
      penScene = next;
    }
    function startPen() {
      if (pen || ring || held || applied === "off" || !st.playback.loaded || st.locked || hidden) return;
      const stroke = pen = { last: null, sent: 0, wait: [], timer: setInterval(flush, 80),
        item: st.room.currentItemId, session: st.room.session, rev: st.room.clock?.rev, share: pointing() };
      shell.classList.add("hall-pen");
      track(true, false).then(at => { if (pen === stroke) draw(at); });
    }
    function draw(at) {
      if (!pen || !at || !pic) return;
      if (lure(at)) return;
      const x = (at.x - box.x - pic.x) / pic.w, y = (at.y - box.y - pic.y) / pic.h;
      const p = [+clamp(x, 0, 1).toFixed(4), +clamp(y, 0, 1).toFixed(4)];
      if (pen.last && Math.abs(p[0] - pen.last[0]) < .0004 && Math.abs(p[1] - pen.last[1]) < .0004) return;
      pen.last = p;
      pen.wait.push(p);
      tell({ t: "point", from: myName(), pts: [p], on: true, mine: true });
    }
    function flush() {
      if (pen?.low && pen.near != null) return tease(pen.near);              // 停着不动也隔一会儿报一声
      if (!pen || !pen.last) return;
      const t = now(), some = pen.wait;
      if (!some.length && t - pen.sent < 420) return;      // 停着不动也隔一会儿报一次，那边才不会当作松手
      pen.wait = [];
      pen.sent = t;
      const step = Math.max(1, some.length / 12), pts = some.length ? Array.from({ length: Math.min(12, some.length) }, (_, i) => some[Math.min(some.length - 1, Math.round((i + 1) * step) - 1)]) : [pen.last];
      if (!some.length) tell({ t: "point", from: myName(), pts, on: true, mine: true });
      if (pen.share && pointing() && pen.session === st.room.session && pen.item === st.room.currentItemId) {
        pen.shared = true;
        call("room.act", { a: "point", pts, on: true, room_item_id: pen.item, room_revision: pen.rev }).catch(() => {});
      }
    }
    /** 抬笔：这一笔到此为止，朋友那边的光点也收掉。 */
    function lift() {
      const { shared, item, session, rev } = pen;
      Object.assign(pen, { last: null, wait: [], shared: false });
      tell({ t: "point", from: myName(), pts: [], on: false, mine: true });
      if (shared && session === st.room.session && item === st.room.currentItemId) call("room.act", { a: "point", pts: [], on: false, room_item_id: item, room_revision: rev }).catch(() => {});
    }
    /** 坐后排时，光点滑到座位那边就不算指画面了：变成逗猫的红点，停在头上变成手，按住左键就能揉。
     *  贴近看时小人就在画面角上，指那里还是激光笔。 */
    function lure(at) {
      const x = at.x - box.x, y = at.y - box.y, who = hit(at);
      // 做动作时会站起来，头顶越过画面底边一点，停在头上仍算手，不来回跳
      const over = who && who.name !== myName() && Math.abs(x - who.x) < who.r * .55 && y < who.y + who.r * .2 ? who.name : "";
      const low = applied === "room" && (y > pic.y + pic.h || !!over);
      if (low !== !!pen.low) {
        if (low) lift(); else tell({ t: "lure", from: myName(), on: false });
        pen.low = low;
      }
      if (!low) return false;
      tell({ t: "lure", from: myName(), on: true, x: Math.round(x), y: Math.round(y), over });
      pen.near = over ? null : x;
      if (!over) tease(x);
      return true;
    }
    /** 在朋友身边晃，隔一会儿告诉房间一声，他那边也会看到小人在扑。旧版收到会当作不认识的动作。 */
    let teased = 0;
    function tease(x) {
      if (!inRoom() || !st.room.hall || now() - teased < 1600) return;
      const who = spots.filter(s => s.name !== myName() && !isCat(s.name) && Math.abs(s.x - x) < s.r * 1.5).sort((a, b) => Math.abs(a.x - x) - Math.abs(b.x - x))[0];
      if (!who || !seated(who.name)) return;
      teased = now();
      call("room.act", { a: "tease", to: who.name }).catch(() => {});
    }
    function endPen(finish = false) {
      if (!pen) return;
      if (finish && pen.wait.length) flush();           // 快点 Q 也能让朋友看到
      clearInterval(pen.timer);
      lift();
      if (pen.low) tell({ t: "lure", from: myName(), on: false });
      pen = null;
      shell.classList.remove("hall-pen");
      if (!rub?.live) track(false);
    }

    // ---------------------------------------------------------------- 按住揉头
    // 按在朋友头上不松手就一直摸，手跟着鼠标左右走。房间里只是隔一会儿再报一次「摸头」，和连点一样。
    let rub = null;
    function startRub(name, pointer) {
      endRub();
      const mine = rub = { to: name, pointer, live: false, beat: 0, timer: setTimeout(() => {       // 点一下就松开的不算，箭头也不用藏
        if (rub !== mine) return;
        mine.live = true;
        if (pen?.low) { pen.low = false; tell({ t: "lure", from: myName(), on: false }); }      // 揉着的时候红点让给手
        shell.classList.add("hall-rub");
        track(true, false).then(at => { if (rub === mine) stroke(at); });
        mine.beat = setInterval(() => { if (seated(mine.to) && applied !== "off") act("pat", mine.to); else endRub(); }, 900);
      }, 170) };
      // 后排座位在网页上。拖到原生银幕或窗口外时仍让最先按下的页面接收松手。
      if (pointer != null) {
        try { stage.setPointerCapture(pointer); } catch { endRub(); }
      }
    }
    function stroke(at) {
      if (rub && rub.live && at) tell({ t: "rub", from: myName(), x: Math.round(at.x - box.x) });
    }
    function endRub() {
      if (!rub) return;
      const { live, timer, beat, pointer } = rub;
      rub = null;
      clearTimeout(timer);
      clearInterval(beat);
      if (pointer != null && stage.hasPointerCapture(pointer)) stage.releasePointerCapture(pointer);
      if (!live) return;
      shell.classList.remove("hall-rub");
      tell({ t: "rub", from: myName(), x: null });
      if (pen) draw(mouse);
      else if (!ring && !held) track(false);
    }

    // ---------------------------------------------------------------- 手势
    let swallow = false;                                   // 这一下按在了人身上，后面的单击、双击、长按都不算画面的
    function press(at, throwing = false, pointer = null) {
      swallow = false;
      if (applied === "off" || hidden) return false;
      if (ring && stay) { aim(at); closeRing(true); return swallow = true; }
      if (ticketShown()) { tell({ t: "ticket", title: "" }); return swallow = true; }
      const who = hit(at);
      if (!who || pen?.low && who.name === myName()) return swallow = !!pen?.low;      // 按着 Q 在座位间逗猫，点空了不算暂停
      if (who.name === myName()) openMenu();
      else if (throwing) act("popcorn", who.name);
      else { act("pat", who.name); startRub(who.name, pointer); }
      return swallow = true;
    }
    /** 宿主认出来的鼠标动作。返回 true 表示这里用掉了。 */
    function onGesture(p) {
      const r = slot.getBoundingClientRect(), at = { x: r.left + r.width * p.x, y: r.top + r.height * p.y };
      if (p.kind === "down") { mouse = at; press(at, !!p.shift); return true; }
      if (p.kind === "right_down") { mouse = at; if (ring) closeRing(true); else openRing(at); return true; }
      if (p.kind === "right_up") { releaseRing(); return true; }
      if (swallow && ["tap", "double", "hold_start", "hold_end"].includes(p.kind)) return true;
      return false;
    }
    // 坐后排时，银幕外面这一圈是网页。点墙和点画面一个意思：单击暂停，双击全屏。
    const onWall = e => applied === "room" && !hidden && !st.locked && (e.target === stage || e.target === slot || slot.contains(e.target)) && !st.drawer;
    let tapTimer = 0;
    const pass = (kind, e) => { const r = slot.getBoundingClientRect(); gesture({ kind, x: clamp((e.clientX - r.left) / r.width, 0, 1), y: clamp((e.clientY - r.top) / r.height, 0, 1), shift: e.shiftKey, ctrl: e.ctrlKey, step: e.deltaY < 0 ? 1 : -1 }); };
    on(stage, "pointerdown", e => {
      mouse = { x: e.clientX, y: e.clientY };
      if (!onWall(e)) return;
      if (e.button === 0) press(mouse, e.shiftKey, e.pointerId);
      else if (e.button === 2) { if (ring) closeRing(true); else openRing(mouse); }
    });
    const releasePointer = e => { if (rub && rub.pointer === e.pointerId) endRub(); };
    on(global, "pointerup", e => { if (e.button === 2) releaseRing(); else if (e.button === 0) releasePointer(e); });
    on(global, "pointercancel", releasePointer);
    on(stage, "lostpointercapture", e => { if (e.target === stage) releasePointer(e); });
    on(stage, "click", e => {
      if (!onWall(e) || swallow) return;
      clearTimeout(tapTimer);
      if (e.detail > 1) pass("double", e);
      else tapTimer = setTimeout(() => pass("tap", e), 240);
    });
    on(stage, "wheel", e => { if (onWall(e) && e.target === stage && e.deltaY && !e.ctrlKey) { e.preventDefault(); pass("wheel", e); } }, { passive: false });
    on(document, "contextmenu", e => { if (applied !== "off" && onWall(e)) e.preventDefault(); });
    const moved = at => { mouse = at; laser?.move(at); if (ring) aim(at); if (pen && !rub?.live) draw(at); if (rub) stroke(at); };
    let hover = false;
    on(global, "pointermove", e => {
      moved({ x: e.clientX, y: e.clientY });
      // 指到朋友头上，箭头变成手：这个能摸
      const who = !rub && !e.buttons && onWall(e) && hit(mouse), can = !!who && who.name !== myName();
      if (can !== hover) { hover = can; shell.classList.toggle("hall-pet", can); }
    }, { passive: true });
    // 松开右键时宿主会挪一下焦点，失焦可能比松手先到。等一下再收，别把刚选好的动作丢了。
    on(global, "blur", () => {
      const was = ring;
      laser?.end();
      endPen();
      encore = null;
      if (rub && rub.pointer != null) endRub();           // 原生画面按下时由宿主报告松手，网页按下时自己处理失焦
      if (held) closeRing(false);
      else if (was) setTimeout(() => { if (ring === was) closeRing(false); }, 120);
    });

    function key(e) {
      if (e.key.toLowerCase() === "q" && applied === "off") return !!laser?.key(e);
      if (!available() || st.role === "panel" || st.locked || hidden || !playing()) return false;
      const k = e.key.toLowerCase();
      if (k === "h") {
        if (e.repeat || !possible()) return !e.repeat ? false : true;
        setView(choice() === "room" ? "front" : "room");
      } else if (applied === "off") return false;
      else if (k === "escape" && (ring || held || ticketShown())) { if (ring || held) closeRing(false); else tell({ t: "ticket", title: "" }); }
      else if (k === "c" && ticketShown()) { if (!e.repeat) tell({ t: "print" }); }
      else if (/^[1-8]$/.test(k)) {
        const id = WHEEL[k - 1], to = ring ? ring.to : null, scene = penScene;
        if (e.repeat) {                                    // 按住不放：演完一遍接着演
          e.preventDefault();
          if (encore && encore.id === id && now() >= encore.at) { encore.at = now() + ACTS[id].dur * 1000 - 80; act(id, encore.to); }
          return true;
        }
        const mine = encore = { id, to: to || "", at: now() + ACTS[id].dur * 1000 - 80 };
        if (ring || held) closeRing(false);
        if (to != null) act(id, to);
        else track(!!pen || !!rub, !pen && !rub).then(at => {
          if (dead || hidden || st.locked || scene !== penScene) return;
          const who = hit(at);
          mine.to = who ? who.name : "";
          act(id, mine.to);
        });
      } else if (k === "q") { if (!e.repeat) startPen(); }
      else if (k === "r") {
        if (!e.repeat && !ring && !held) {
          endPen(true);
          // 先记下这次按键。松手、失焦或换片后，迟到的鼠标坐标不能再唤起轮盘。
          const press = held = {};
          track(true).then(at => { if (held === press && !openRing(at)) closeRing(false); });
        }
      } else return false;
      e.preventDefault();
      return true;
    }
    on(document, "keyup", e => {
      const k = e.key.toLowerCase();
      if (k === "q") { laser?.end(); endPen(true); }
      else if (k === "r" && held) closeRing(true);
      else if (encore && k === String(WHEEL.indexOf(encore.id) + 1)) encore = null;
    });

    // ---------------------------------------------------------------- 外面来的消息
    let foreign = -1e9;
    /** 说了话，再看看要不要跟着做个动作。 */
    function speak(from, text) {
      tell({ t: "say", from, text });
      const word = text.length <= 60 && WORDS.find(w => w[1].test(text));
      if (!word) return;
      tell({ t: "act", from, a: word[0], to: "" });
      tally(from, word[0]);
    }
    /** 每条宿主和房间消息先从这里过。返回 true 表示不用再往下传。 */
    function event(type, p) {
      if (type === "plugin.event" && p.plugin_id === "sync" && p.name === "room.laser") { laser?.heard(p.data); return true; }
      if (type === "window.track") { moved(place(p)); return true; }
      if (type === "window.gesture" && laser?.holding) return true;
      if (!available() && type !== "window.presentation") return false;
      if (type === "plugin.event" && p.plugin_id === "market" && p.name === "changed") closet.changed();
      if (type === "window.gesture" && p.kind === "up") { if (rub && rub.pointer == null) endRub(); return true; }
      if (type === "window.gesture") return st.role !== "panel" && !st.locked && !hidden && applied !== "off" && onGesture(p);
      if (type === "window.presentation" && p.aspect > .2 && p.aspect < 6 && Math.abs(p.aspect - aspect) > .002) { aspect = p.aspect; later(); }
      if (type === "window.drag") later();
      if (type === "ui.toast" && inRoom()) {               // 「小明 暂停了（12:34）」：谁动的就让谁举一下遥控器
        const m = /^(.{1,32}) (?:暂停了|继续播放|跳转到)/.exec(p.text || "");
        if (m && st.room.members.some(x => x.name === m[1])) { foreign = now(); if (applied !== "off") tell({ t: "act", from: m[1], a: "remote" }); }
      }
      if (type === "plugin.event" && p.plugin_id === "sync") {
        const d = p.data || {};
        if (p.name === "room.act") { fromRoom(d); return true; }
        if (p.name === "room.chat" && applied !== "off" && d.text && d.from && (!d.kind || d.kind === "chat" || d.kind === "me")) speak(d.from, String(d.text));
      }
      return false;
    }
    function fromRoom(d) {
      if (!inRoom() || (d.room_session && d.room_session !== st.room.session)) return;
      const mine = d.from === myName();
      // 两个独立窗口都能回传。自己从任一处传出，另一处也要收起提示。
      if (d.a === "popcorn" && d.to) {
        if (mine) dropPass();
        else if (d.to === myName() && !st.locked && (applied !== "off" || st.role === "panel")) catchPass(d.from);
      }
      if (d.a === "point") {
        if (d.room_revision != null && d.room_revision !== st.room.clock?.rev) return;
        if (d.room_item_id != null && String(d.room_item_id) !== String(st.room.currentItemId)) return;
        // 对方在放映厅、我把放映厅关了：同一笔走原指点通道，不重复发送。
        if (applied === "off") {
          if (pointing() && d.room_item_id != null) laser?.heard({
            room_session: d.room_session, room_item_id: String(d.room_item_id),
            by: d.from, op: d.on ? "move" : "end", pts: d.pts,
          });
          return;
        }
        if (!mine && pointing() && (d.on === false || Array.isArray(d.pts))) tell({ t: "point", from: d.from, pts: d.pts || [], on: d.on !== false });
        return;
      }
      if (applied === "off") return;
      if (d.a === "tease") { if (!mine && d.to) tell({ t: "tease", from: d.from, to: d.to }); return; }
      if (!Object.hasOwn(ACTS, d.a)) return;                              // 新版本才有的动作，不认识就算了
      const t = now();
      while (echo.length && t - echo[0].at > 6000) echo.shift();
      const i = mine ? echo.findIndex(e => e.a === d.a && e.to === (d.to || "")) : -1;
      if (i >= 0) echo.splice(i, 1);
      else { tell({ t: "act", from: d.from, a: d.a, to: d.to || "" }); tally(d.from, d.a); }
      if (d.a === "popcorn" && d.to) {
        if (d.relay > 1) {
          checkFilm();
          bestRelay = Math.max(bestRelay, d.relay);
          tell({ t: "relay", from: d.from, to: d.to, relay: d.relay });
        }
      }
    }
    /** 陪看票到点了，让那位半透明的来演。坐后排时墙上放得下的话由它说出来，就不用往画面上摆卡片。 */
    function ghost(kind, text) {
      if (applied === "off" || !st.ghost || hidden) return false;
      const from = ghostName(), move = { highlight: "cheer", quiz: "wave", right: "clap", wrong: "laugh", pause_prompt: "wave" }[kind], gap = spots.length > 1 ? Math.abs(spots[1].x - spots[0].x) : 0;
      if (move) tell({ t: "act", from, a: move });
      if (!text || applied !== "room" || [...text].length > 40 || !gap || box.w / 2 - spots.length * gap / 2 < 210) return false;
      tell({ t: "say", from, text });
      return true;
    }
    /** 默契加速成了，全场一起打 call。各家自己演，不多发消息。 */
    function party() { if (applied !== "off" && inRoom()) for (const m of st.room.members) tell({ t: "act", from: m.name, a: "cheer" }); }
    let was = { paused: true, entry: null };
    /** 页面每次重画以后调用。 */
    function update() {
      const p = st.playback, button = shell.querySelector("#yqk-btn-hall");
      const enabled = available();
      if (button && button.hidden === enabled) button.hidden = !enabled;
      closet.update();
      if (!enabled) {
        if (ring || held) closeRing(false);
        if (pen) endPen(true);
        endRub();
        if (pendingPass) dropPass();
        quick(); sync(); return;
      }
      if (p.entry === was.entry && p.loaded && !p.ended && !loading() && p.paused !== was.paused && now() - foreign > 1500 && applied !== "off")
        tell({ t: "act", from: myName(), a: "remote" });
      was = { paused: p.paused, entry: p.entry };
      if (!st.room.active) warned = false;
      if (!prefs.told && !st.room.active && applied === "off" && prefs.solo === "off" && possible() && p.ready && p.has_video && !p.paused) {
        prefs.told = true;                                 // 一个人看时默认不进来，只说一次
        save();
        const hint = () => {                               // 正说着别的事就让一让，过会儿再说
          if (dead || !available() || applied !== "off" || !playing()) return;
          if (st.room.active) return;
          if (st.toast || covered()) setTimeout(hint, 4000); else showToast("info", "按 H 坐进放映厅，旁边有只猫陪你看");
        };
        setTimeout(hint, 2500);
      }
      quick();
      sync();
    }

    // ---------------------------------------------------------------- 小菜单
    const thumb = (canvas, look, name) => {
      const C = global.YqkCast, k = devicePixelRatio || 1, w = 58, h = 56, g = canvas.getContext("2d"), body = C.createBody();
      delete canvas.dataset.portrait;
      canvas.width = w * k; canvas.height = h * k;
      body.jump({ ...C.REST, lit: 1, gb: 2.72, gh: .2 });
      C.draw(g, C.paint(C.lookOf(name, look)), body, { eyes: "open", mouth: "smile", blush: .25 }, w * k / 2, h * k * .86, 17 * k, { rim: [255, 255, 255], amb: [1, 1, 1], power: .3, dx: 0 });
    };
    function menu() {
      const { CAST, KINDS } = global.YqkCast, look = myLook(), seat = choice();
      const chip = (value, text, hint) => `<button type="button" class="yqk-btn sm" data-hall-view="${value}" title="${hint}" aria-pressed="${seat === value}">${text}</button>`;
      return `<div class="tool-seg hall-seat" role="group" aria-label="座位">${chip("room", "坐后排", "画面小一点，看得见大家")}${chip("front", "贴近看", "画面占满，有动静时大家才冒出来")}${chip("off", "关掉", "不显示放映厅")}</div>
        <div class="hall-picks" role="group" aria-label="形象">${KINDS.map(kind => `<button type="button" data-hall-kind="${kind}" title="${CAST[kind].name}" aria-label="${CAST[kind].name}" aria-pressed="${look.kind === kind}"><canvas></canvas></button>`).join("")}</div>
        <label class="hall-hue"><span>颜色</span><input type="range" min="0" max="360" step="4" value="${Math.round(look.hue)}" aria-label="颜色"></label>
        <div class="hall-mood"><div data-rest-menu>${restMenu?.() || ""}</div><button type="button" class="yqk-btn plain sm" data-hall-warm title="台口的暖灯带，还有几粒浮尘">${global.YqkIcons.icon("shade", 15)}暖光</button></div>
        ${foley?.markup("hall") || ""}
        ${closet.menu()}
        <div class="hall-keys"><span><b>1–8</b>做动作</span><span><b>右键</b>动作轮盘</span><span><b>H</b>换座位</span><span><b>按住 Q</b>激光笔、逗猫</span></div>
        <small>${withCat() ? "按住 Q 移到座位上，光点能逗团子，停在头上变成手，按住左键揉" : "按住 Q 移到座位上能逗朋友，停在头上变成手，按住左键揉<br>按住 Shift 点朋友，或指着朋友按 <b>5</b>，传爆米花"}</small>`;
    }
    /** 菜单里换座位、换形象。拖颜色时边拖边变，松手再告诉房间。 */
    function bind(panel) {
      const warm = panel.querySelector("[data-hall-warm]");
      warm.onclick = () => { prefs.warm = !prefs.warm; save(); paint(); sync(); };
      function paint() {
        const current = myLook();
        for (const b of panel.querySelectorAll("[data-hall-kind]")) {
          const look = { kind: b.dataset.hallKind, hue: current.hue };
          b.setAttribute("aria-pressed",String(!closet.mine && current.kind === look.kind));
          if (closet.pixel) { global.YqkSprites.portrait(b.firstElementChild,look); global.YqkSprites.crisp(b.firstElementChild,60); }
          else { b.firstElementChild.removeAttribute("style"); thumb(b.firstElementChild, look, ""); }
        }
        for (const b of panel.querySelectorAll("[data-hall-view]")) b.setAttribute("aria-pressed",String(b.dataset.hallView === choice()));
        panel.querySelector(".hall-picks").classList.toggle("pixel",closet.pixel);
        warm.hidden = !closet.pixel;                       // 经典画风没有灯带
        warm.setAttribute("aria-pressed", String(prefs.warm));
        panel.querySelector(".hall-closet")?.refresh?.();
      }
      const wear = look => {
        prefs.look = look;
        save();
        closet.removeChoice();
        closet.update();
        paint();
        quick();
        sync();
      };
      // Attach to this opening's elements only. The panel itself is reused.
      for (const b of panel.querySelectorAll("[data-hall-view],[data-hall-kind]")) b.onclick = () => {
        if (b.dataset.hallView) { setView(b.dataset.hallView); paint(); }
        else wear({ kind: b.dataset.hallKind, hue: myLook().hue });
      };
      panel.querySelector(".hall-hue input").addEventListener("input", e => wear({ kind: myLook().kind, hue: +e.target.value }));
      closet.bind(panel,paint);
      paint();
    }

    on(global, "storage", e => { if (e.key === KEY) { Object.assign(prefs, load()); closet.update(); quick(); sync(); } });      // 另一扇窗改了
    on(shell, "yqk-layout", later);
    // 指着进度条的哪儿，大家就往哪儿看。
    on(shell, "yqk-aim", e => { if (applied === "room") tell({ t: "aim", at: e.detail == null ? null : +e.detail.toFixed(3) }); });
    on(shell, "transitionend", e => { if (e.target.closest("[data-video-hole], [data-float]")) later(); });      // 拉耳是里面的字在伸缩
    on(global, "resize", later);
    on(document, "visibilitychange", later);
    on(quiet, "change", later);
    const sizes = new ResizeObserver(later);
    for (const el of [stage, deck, ...shell.querySelectorAll("#yqk-header,#yqk-side,#yqk-tools,#yqk-meter,#yqk-boost,#yqk-toast,#yqk-stage-banner,[data-float]")]) sizes.observe(el);      // 拉耳指过去会伸出来，墙上的洞要一帧一帧跟着

    return {
      event, key, update, menu, bind, act, setView, ghost, party, figure,
      get view() { return applied; },
      chooseMarket: closet.chooseMarket,
      worn: () => closet.worn,
      get enabled() { return available(); }, lend, pair(names) { if (applied !== "off") tell({ t: "pair", names }); },
      get choice() { return choice(); },
      /** 轮盘或小票开着，Esc 先收它们。 */
      get open() { return !!ring || !!held || ticketShown(); },
      /** 页面要用整块画面时（拆解特效、大小窗过渡），舞台先退场。自己换座位时不算。 */
      hide(on) { if (busy || hidden === on) return; hidden = on; if (on) { closeRing(false); endPen(); endRub(); } sync(); },
      destroy() {
        laser?.destroy();
        dropPass();
        dead = true;
        closet.destroy();
        closeRing(false);
        endPen();
        endRub();
        abort.abort();
        sizes.disconnect();
        for (const t of [lightTimer, houseTimer, ticketTimer, tapTimer, lent]) clearTimeout(t);
        cancelAnimationFrame(frame);
        if (local) local.destroy();
        if (line) line.close();
        slot.style.margin = "";
        shell.style.removeProperty("--hall-u");
      },
      // 测试用
      get stage() { return local; },
    };
  }

  global.YqkHall = { mount };
})(window);
