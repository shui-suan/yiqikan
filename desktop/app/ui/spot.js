/* 打光选片：灯一关，每人一束手电，照着哪张海报就是选哪张。照到一起马上定，谁也不让就抽一张。
 * 几票、抽中谁都由服务器定，这里只把光、笔迹和抽签演给大家看。片单的顺序不动，选中的那部排到下一个，放完再接着原来的往下放。
 */
(function (global) {
  "use strict";
  const { COLORS, Spring, canvas, poster, card, split, series, sheet, fit, tall, doll, drawAt, reel: reelOf, put, Sound, clamp, lerp, FONT, NUM } = global.YqkKit;
  const { floor, round, ceil, min, max, abs, sin, cos, PI, hypot, pow, exp } = Math;
  const WAIT = "yqk.spot.wait", CALL = "yqk.spot.call", LAST = 3, HOLD = .6, CROWD = global.YqkLight.LAMPS - 1;
  const out = t => 1 - pow(1 - clamp(t), 3), smooth = t => { t = clamp(t); return t * t * (3 - 2 * t); }, linear = hex => [1, 3, 5].map(i => pow(parseInt(hex.slice(i, i + 2), 16) / 255, 2.2)), LIGHT = COLORS.map(linear);

  /** 挑哪几部上墙。items 照片单顺序，每部带着谁加的 by 和剧名 show；next 是顺着放的下一部。
   * 先放这一部，再一人出一部、一部剧出一部。同一部剧只出最前面那一集，后面的先看了没意思；片单里只有一部剧时才拿后面几集来凑。 */
  function lineup(items, current, next, size) {
    const at = items.findIndex(it => it.id === current), order = [...items.slice(at + 1), ...items.slice(0, max(0, at))], first = order.find(it => it.id === next), fresh = order.filter(it => !it.played);
    const got = [], shows = new Set(), people = new Set();
    const take = (pool, ok, top = size) => { for (const it of pool) if (got.length < top && !got.includes(it) && ok(it)) { got.push(it); shows.add(it.show); people.add(it.by); } };
    take([first && !first.played ? first : fresh[0]].filter(Boolean), () => true);
    take(fresh, it => !people.has(it.by) && !shows.has(it.show)); take(fresh, it => !shows.has(it.show));
    if (got.length < 2) take(fresh, () => true, 3);
    if (got.length < 2) take(order, () => true, 3);
    return [got[0], ...order.filter(it => it !== got[0] && got.includes(it))].filter(Boolean).map(it => it.id);
  }

  /** call(动作, 参数) 发给房间；area() 是能盖住的那块；roll() 让大家一起开播；drives() 这一页管不管片尾；reach() 把放映窗叫出来；snapshot() 拿画面当墙；covers 是真封面；figure(人) 给他在放映厅里穿的那身；clear() 把别的大画面先收起来；redraw() 让入口那一条重画。 */
  function create({ st, client, call, icon, esc, label, notify, shell, area, laid, roll, drives, reach, snapshot, covers, figure, fade, clear, redraw }) {
    const el = document.createElement("section");
    Object.assign(el, { id: "yqk-spot", hidden: true });
    el.dataset.videoHole = "";
    el.setAttribute("aria-label", "打光选片");
    el.innerHTML = `<canvas class="sl-light" aria-hidden="true"></canvas><canvas class="sl-top" aria-hidden="true"></canvas><div class="sl-read" role="group" aria-label="候选影片"></div><div class="sl-scrim"></div><header><small></small><h2></h2><p></p></header><div class="sl-side"><div class="sl-opts"></div><div class="sl-clock"><b></b>秒后定</div></div><div class="sl-call"></div><div class="sl-pull" role="status"></div><div class="sl-end"><p></p><h2></h2><p></p><div></div></div><div class="sl-bar"></div>`;
    shell.append(el);
    const $ = s => el.querySelector(s), cv = $(".sl-top"), g = cv.getContext("2d"), quiet = global.matchMedia("(prefers-reduced-motion: reduce)");
    const mouse = { x: 0, y: 0, down: false, moved: 0, way: 0, line: null, who: null, sentAt: 0, sx: -1, sy: -1 }, spot = { x: new Spring(0, 420, 30), y: new Spring(0, 420, 30), on: new Spring(0, 200, 22) }, wall = new Spring(.5, 60, 15);
    let light = null, soft = 1, slow = 0, crawl = 0, W = 0, H = 0, dpr = 1, k = 2, box = null, raf = 0, last = 0, now = 0, view = "", since = 0, ends = 0, posters = [], people = [], strokes = [], rings = [], draw = null, won = null, offer = null, buffer = [], sentAt = 0, dusty = [];
    let seen = "", prior = null, session = "", shut = "", busy = "", aim = -1, aimT = 0, asked = "", rolling = null, sure = false, dirty = false, wallAt = 0;

    // -------------------------------------------------------------- 房间
    const state = () => st.room.active && st.room.spotlight?.phase ? st.room.spotlight : null, host = () => Boolean(st.room.isHost || st.room.hosting), reel = reelOf(st), { current, free } = reel;
    const items = () => (st.room.playlist || []).filter(it => /^[1-9]\d{0,15}$/.test(it.id) && Number.isSafeInteger(+it.id));
    const films = new Map(), find = id => films.get(String(id));
    // 两个窗口收到结果时都先等灯落下，避免侧栏和片单提前标出中奖影片。
    let drawing = null, reveal = 0;
    function drawingNow(s) {
      if (s?.phase !== "decided" || !s.result?.duration_ms) return false;
      if (drawing?.session !== st.room.session || drawing.round !== s.round) {
        const ms = clamp(s.remaining_ms ?? s.result.duration_ms, 0, s.result.duration_ms);
        drawing = { session: st.room.session, round: s.round, end: performance.now() + ms };
        clearTimeout(reveal);
        if (ms) reveal = setTimeout(redraw, ms + 16);
      }
      return performance.now() < drawing.end;
    }
    const title = id => find(id) ? label(find(id)) : "这部不在片单里了";
    function learn() {
      films.clear();
      for (const it of items()) films.set(String(it.id), it);
    }
    const paused = () => Boolean(st.room.clock?.paused), left = () => { const p = st.playback; return p.loaded && p.dur > 0 && p.pos != null ? p.dur - p.pos : 1e9; };
    /** 画面停着，或者马上就放完：这时候盖住才不碍事。 */
    const calm = () => free() || paused() || left() < 8, hiding = () => st.role === "player" && st.playerVisible === false;
    /** 约好了「放完就关灯」。记在本机，两个窗口看到的是同一份；换了片就不算了。 */
    function waiting() { try { const [room, id] = JSON.parse(localStorage.getItem(WAIT) || "[]"); return Boolean(room) && room === st.room.session && id === current() && !!current(); } catch (_) { return false; } }
    function wait(on) { try { on ? localStorage.setItem(WAIT, JSON.stringify([st.room.session, current()])) : localStorage.removeItem(WAIT); } catch (_) { /* 记不住就只能马上开 */ } redraw(); }
    const waits = new Set(), heard = done => new Promise(end => { const mine = st.room.session, stop = ok => { waits.delete(look); clearTimeout(t); end(ok); }, look = () => { if (st.room.session !== mine) stop(false); else if (done()) stop(true); }, t = setTimeout(stop, 2500, false); waits.add(look); look(); });
    async function send(op, more = {}) {
      const s = state(); if (!s || busy) return false;
      busy = op; const was = JSON.stringify([s.round, s.phase, s.votes, s.picked]);
      try { await call("room.spotlight", { op, room_session: st.room.session, round: s.round, ...more }); } catch (err) { busy = ""; complain(err); paintHud(); return false; }
      const ok = await heard(() => { const n = state(); return JSON.stringify([n?.round, n?.phase, n?.votes, n?.picked]) !== was; });
      busy = ""; paintHud(); return ok;
    }
    const signal_ = more => { const s = state(); if (s) call("room.spotlight", { room_session: st.room.session, round: s.round, ...more }).catch(() => { /* 光和笔迹丢一点没关系，不补发 */ }); };
    function complain(err) {
      const code = err?.code || "";
      if (/^STALE/.test(code) || code === "SPOTLIGHT_PHASE" || code === "SPOTLIGHT_MISSING") return notify("info", "这一轮刚变过，看看新的再点");
      if (code === "SPOTLIGHT_SPECTATOR") return notify("info", "你来之前灯就关了，这一轮先看着");
      if (code === "SPOTLIGHT_ACTIVE") return notify("info", "已经在选了");
      if (code === "BALLOT_OPEN") return notify("warn", "投票选片还开着，先开牌或取消", { act: "drawer-ballot", label: "去看投票" });
      if (code === "COOP_ACTIVE") return notify("warn", "今晚专线还没收班，收了再打光", { act: "metro-open", label: "去看看" });
      if (/^CHAIN/.test(code)) return notify("warn", "大家正在接龙，先结束接龙再打光");
      if (code === "SPIRE_ACTIVE") return notify("warn", "房间里还开着旧版的放映路线，先让它结束");
      notify("warn", err?.message || "没有成功，请再试一次");
    }
    const candidates = () => { const s = state(), next = s?.override && s.next_id != null ? String(s.next_id) : ""; const all = items().map(it => ({ id: Number(it.id), by: it.by || "", show: series(label(it)), played: !!it.played })), at = all.findIndex(it => String(it.id) === current()); return lineup(all, all[at]?.id, next ? Number(next) : all[at + 1]?.id, clamp((st.room.members || []).length, 4, 6)); };

    // -------------------------------------------------------------- 状态变了
    function arriveRoom() { if (st.room.session === session) return; session = st.room.session; prior = null; seen = shut = asked = ""; rolling = null; reel.reset(); people = []; if (!el.hidden) close(); }
    function begin(s) {
      view = "open"; since = now; draw = won = offer = null; strokes = []; rings = []; buffer = []; sure = false; aim = -1; mouse.line = mouse.who = null; mouse.way = 0; mouse.down = false; asked = "";
      ends = performance.now() + (s.remaining_ms ?? 10000);
      posters = s.ids.map((id, i) => ({ id: String(id), i, x: new Spring(0, 130, 19), y: new Spring(0, 130, 19), s: new Spring(1, 210, 15), r: new Spring((i % 2 ? 1 : -1) * .06, 60, 9), a: new Spring(0, 90, 18), glow: new Spring(.02, 80, 16), big: new Spring(0, 62, 14.5), vy: 0, img: null }));
      people = []; crowd(s, true); lay(); posters.forEach(q => { q.x.set(q.hx); q.y.set(q.hy + (quiet.matches ? 0 : 80)); q.y.to = q.hy; if (quiet.matches) { q.a.set(1); q.r.set(0); } });
      stand(); people.forEach(p => { p.x.set(p.x.to); p.y.set(H + 150); }); spot.on.set(0); wall.set(wallAt && !quiet.matches ? .5 : .035); wall.to = .035; dirty = true; covers?.again();
    }
    /** 照着席位和票数更新人。人多时自己一定在，别的取前几位。 */
    function crowd(s, first) {
      const seats = [...s.seats].sort((a, b) => (b.seat === s.me) - (a.seat === s.me) || a.seat - b.seat).slice(0, CROWD).sort((a, b) => a.seat - b.seat);
      people = seats.map(({ seat, name }) => {
        const old = people.find(p => p.seat === seat && p.name === name), m = (st.room.members || []).find(m => m.name === name), n = (seat - 1) % COLORS.length;
        const p = old || { seat, name, x: new Spring(0, 40, 12), y: new Spring(0, 90, 14), hop: new Spring(0, 300, 15), sq: new Spring(1, 380, 14), lx: new Spring(W / 2, 120, 17), ly: new Spring(H * .4, 120, 17), on: new Spring(0, 260, 20), rad: 0, act: "", actEnd: 0, say: "", sayT: -9, pick: -1, pickT: 0, cur: null, run: null, bent: null };
        const pick = (s.voters || []).findIndex(v => v.includes(seat));
        const who = { name, look: m?.look, me: seat === s.me }, pic = figure?.(who) || sheet(who);
        if (old && old.pic !== pic) old.sq.v = -5;            // 换了一身，蹦一下
        Object.assign(p, { me: who.me, color: COLORS[n], c: LIGHT[n], pic });
        if (pick !== p.pick) { if (pick >= 0 && !first) { p.hop.v = 520; rings.push({ x: p.lx.x, y: p.ly.x, t: now, c: p.color, r: (posters[pick]?.w || 200) * .62 }); if (posters[pick]) posters[pick].s.v += .9; Sound.pop(); } p.pick = pick; p.pickT = now; }
        return p;
      });
    }
    const crowdOf = i => people.filter(p => p.pick === i), mine = () => people.find(p => p.me);
    function sync() {
      const s = state(); arriveRoom(); learn(); reel.follow();
      if (!s) { if (!el.hidden) close(); return; }
      const old = prior, turned = s.round !== seen; seen = s.round; prior = structuredClone(s);
      if (!el.hidden) {
        if (turned && s.phase === "open") begin(s);
        else if (view === "open") {
          if (s.phase === "open") { crowd(s); if (s.remaining_ms != null && abs(ends - performance.now() - s.remaining_ms) > 700) ends = performance.now() + s.remaining_ms; }
          else if (s.phase === "decided") { crowd(s); decide(s); }
          else { close(); if (old?.phase === "open") notify("info", old.votes.some(Boolean) || host() ? "这轮不选了，接着按片单放" : "没人照，接着按片单放"); }
        }
      }
      paintHud();
    }
    function decide(s) {
      const r = s.result; since = now; offer = null; mouse.line = null;
      if (r.weights.filter(Boolean).length > 1) {
        view = "draw";
        drawingNow(s);
        draw = { ...r, end: drawing.end, seen: -1 };
      } else win(r.winner - 1, r.weights.reduce((a, b) => a + b, 0) > 1 ? "all" : "one");
    }
    function win(i, how) {
      const q = posters[i], first = view !== "win"; view = "win"; since = now; won = { i, how, late: how === "draw" || quiet.matches ? 0 : .55, id: q.id }; if (first) Sound.ding();
      people.forEach((p, j) => { p.act = p.pick === i ? ["laugh", "clap", "heart"][p.seat % 3] : "clap"; p.actEnd = now + 9; p.hop.v = quiet.matches ? 0 : 480 + j * 50; }); paintHud();
      const mark = seen; setTimeout(() => { if (seen === mark && view === "win") onward(q.id); }, (won.late + .9) * 1000);
    }
    /** 片子已经放完，灯也选好了：房主设成放完停住时，由房主这一页替大家换过去。 */
    async function onward(id) {
      const s = state(); if (!s || s.phase !== "decided" || String(s.pending) !== id || !free() || !host() || !drives() || !st.room.following || asked === s.round) return;
      asked = s.round; await go(id);
    }
    async function go(id) { rolling = { id, from: st.playback.entry }; try { await call("room.next", { room_session: st.room.session }); } catch (err) { rolling = null; complain(err); } }
    /** 手动换片后房间是停着的，等出了画面替大家按一次播放。编号先到，播放器和时钟晚一步。 */
    function opening() { const p = st.playback; if (rolling && rolling.id === current() && reel.settled() && p.entry !== rolling.from && p.loaded && !p.loading && p.ready !== false) { rolling = null; if (paused()) roll(); } }
    /** 约好的那部快放完了，或者已经放完：关灯。 */
    async function tick() {
      if (!host() || !drives() || !st.room.following || state()?.phase !== "idle" || !waiting() || !free() && left() > LAST) return;
      wait(false); const ids = candidates(); if (ids.length > 1) await send("start", { ids });
    }
    /** 灯关了就自己摊开。手动收起来的这一轮不再弹；片子放到一半的不去盖它。 */
    function follow() { const s = state(); if (s?.phase === "open" && el.hidden && drives() && st.room.following && !hiding() && shut !== s.round && calm()) open(); }

    // -------------------------------------------------------------- 开和关
    async function open() {
      const s = state(); if (!el.hidden || s?.phase !== "open") return;
      clear(); el.hidden = false; now = performance.now() / 1000; last = 0; wallAt = 0; learn();
      light ||= global.YqkLight.create($(".sl-light")); place(true); begin(s); paintHud(); laid(); if (!raf) raf = requestAnimationFrame(frame);
      const mark = s.round, still = await snapshot().catch(() => null); if (seen !== mark || el.hidden) return; backdrop(still);
    }
    function close() { if (el.hidden) return; fade?.(el); const s = state(); if (view === "open" && s?.phase === "open") shut = s.round; el.hidden = true; view = ""; mouse.line = null; cancelAnimationFrame(raf); raf = 0; Sound.close(); laid(); redraw(); }
    /** 刚才那一幕，糊掉当墙。拿不到就是一面暗墙。 */
    async function backdrop(still) {
      const c = canvas(320, 200), q = c.getContext("2d"), f = q.createLinearGradient(0, 0, 0, 200); f.addColorStop(0, "#1b2238"); f.addColorStop(1, "#141018"); q.fillStyle = f; q.fillRect(0, 0, 320, 200);
      if (still) { const img = new Image(); img.src = still.url; try { await img.decode(); const z = max(320 / img.naturalWidth, 200 / img.naturalHeight), w = img.naturalWidth * z + 28, h = img.naturalHeight * z + 20; q.filter = "blur(7px)"; q.drawImage(img, 160 - w / 2, 100 - h / 2, w, h); q.filter = "none"; wallAt = now; if (view === "open" && now - since < .5 && !quiet.matches) wall.set(.5); wall.to = .035; } catch (_) { /* 就用暗墙 */ } }
      light?.wall(c);
    }
    function place(first) {
      if (el.hidden) return;
      box = area(); const style = `left:${round(box.left)}px;top:${round(box.top)}px;width:${round(box.width)}px;height:${round(box.height)}px`;
      if (el.dataset.at !== style) { el.dataset.at = style; el.style.cssText = style; if (!first) laid(); }
      const d = min(global.devicePixelRatio || 1, 2); if (!first && W === round(box.width) && H === round(box.height) && dpr === d) return;
      dpr = d; W = round(box.width); H = round(box.height); cv.width = round(W * dpr); cv.height = round(H * dpr); k = max(1, round(clamp(H / 340, 1.4, 4.4) * dpr)) / dpr;
      el.classList.toggle("slim", W < 620 && H > W); el.classList.toggle("short", H < 440); resize(); if (first) backdrop(null); lay(); stand();
    }
    const resize = () => light.size(W, H, min(dpr, 1920 / max(1, W), 1.5) * soft);
    /** 海报怎么摆：几列能让每张最大就用几列。 */
    let rows = 1, gap = 40;
    function lay() {
      const n = posters.length, slim = W < 620 && H > W, short = H < 440, up = short ? 56 : slim ? 150 : clamp(H * .17, 104, 160), low = 47 * k + (short ? 30 : 72), tag = short ? 26 : 50; if (!n) return;
      let best = null; for (let c = 1; c <= n; c++) { const r = ceil(n / c), gx = clamp(W * .045, 14, 76), h = min((H - up - low - r * tag) / r, ((W * .92 - (c - 1) * gx) / c) * 680 / 480, 470); if (!best || h > best.h + 1) best = { c, r, gx, h }; }
      const h = max(40, best.h), w = h * 480 / 680, top = up + (H - up - low - best.r * (h + tag)) * .42; rows = best.r; gap = best.gx;
      posters.forEach((q, i) => { const y = floor(i / best.c), count = min(best.c, n - y * best.c); q.w = w; q.h = h; q.hx = W / 2 + (i % best.c - (count - 1) / 2) * (w + gap); q.hy = top + h / 2 + y * (h + tag); if (view !== "win") { q.x.to = q.hx; q.y.to = q.hy; } });
    }
    /** 每个人站哪：照着谁就站在谁下面；海报摆了几排，或者窗口窄，就按座位排开。 */
    function stand() {
      const free_ = people.filter(p => p.pick < 0), n = people.length, step = min(34 * k, (W - 50) / max(1, n));
      people.forEach((p, i) => { const c = crowdOf(p.pick), j = c.indexOf(p), q = posters[p.pick]; p.x.to = p.run ? p.run.x() : rows > 1 || W < 620 ? W / 2 + (i - (n - 1) / 2) * step : q ? q.hx + (j - (c.length - 1) / 2) * min(26 * k, q.w / max(1, c.length)) : W / 2 + (free_.indexOf(p) - (free_.length - 1) / 2) * 34 * k + (posters.length % 2 && crowdOf(floor(posters.length / 2)).length ? (posters[0].w + gap) / 2 : 0); p.y.to = view === "win" && now - since > won.late + .9 ? H + 60 * k : H - (H < 440 ? 6 : 14); });
    }
    /** 光标和笔迹按「第几张海报的哪个位置」来说，每家窗口大小、几排几列不一样也对得上。 */
    const code = (x, y) => { const i = posters.reduce((a, q, j) => hypot((q.hx - x) / (q.w + gap), (q.hy - y) / (q.h + 50)) < hypot((posters[a].hx - x) / (posters[a].w + gap), (posters[a].hy - y) / (posters[a].h + 50)) ? j : a, 0), q = posters[i]; return [(i + 1.5 + clamp((x - q.hx) / (q.w + gap), i ? -.5 : -1.5, i < posters.length - 1 ? .5 : 1.5)) / (posters.length + 2), clamp(.5 + (y - q.hy) / q.h / 2)].map(v => +clamp(v).toFixed(4)); };
    const back = (u, v) => { const n = posters.length, t = u * (n + 2) - 1, i = clamp(floor(t), 0, n - 1), q = posters[i]; return [q.hx + (t - i - .5) * (q.w + gap), q.hy + (v - .5) * 2 * q.h, i]; };
    const at = (x, y) => posters.findIndex(q => abs(x - q.x.x) < q.w / 2 + 6 && abs(y - q.y.x) < q.h / 2 + 6), whoAt = (x, y) => people.findLast(p => !p.me && abs(x - p.x.x) < 15 * k && y > p.y.x - 47 * k && y < p.y.x + 6);
    const lamp = p => [p.x.x + (p.row === "back" ? 11 : 0) * k, p.y.x - p.hop.x - 22 * k], say = (p, text, sec = 1.6) => { p.say = text; p.sayT = now + sec; }, act = (p, a, sec) => { p.act = a; p.actEnd = now + sec; };

    // -------------------------------------------------------------- 牌子和按钮
    const btn = (op, text, cls = "", more = "") => `<button type="button" class="${cls}" data-act="spot-${op}"${more}>${text}</button>`;
    function paintHud() {
      if (el.hidden) return;
      const s = state(), run = host(), me = s?.me != null, open_ = view === "open", votes = s?.votes || [], sum = votes.reduce((a, b) => a + b, 0), sides = votes.filter(Boolean).length; el.dataset.view = view;
      const texts = view === "draw" ? ["照的人越多，越容易抽中", "谁也不让，抽一下", ""] : [free() ? current() ? "刚看完 " + title(current()) : "今晚第一部" : "放完这部接着看", "照着哪张，就看哪张", !open_ ? "" : !me ? "你来之前灯就关了，这一轮先看着" : "<b>照住不动</b> 就选它　<b>按住拖</b> 用光写字　<b>点朋友</b> 拉过来"];
      for (const [q, v] of [["header small", texts[0]], ["header h2", texts[1]]]) { const n = $(q); if (n.textContent !== v) n.textContent = v; }
      put($("header p"), texts[2]);
      put($(".sl-opts"), btn("sound", icon(Sound.on ? "sound" : "muted", 17), "ico", ` title="${Sound.on ? "关掉提示音" : "打开提示音"}" aria-label="提示音" aria-pressed="${Sound.on}"`) + (run && open_ ? btn("cancel", "不选了") : "") + btn("close", icon("close", 17), "ico", ' title="收起来 (Esc)" aria-label="收起来"'));
      put($(".sl-call"), run && open_ && sum ? btn("resolve", sides > 1 && sum === s.seats.length ? "谁也不让？抽一下" : "不等了，就这样", "big") : "");
      const friend = offer && people.find(p => p.seat === offer.seat);
      put($(".sl-pull"), open_ && friend && offer.i !== mine()?.pick ? `<span><b style="color:${friend.color}">${esc(friend.name)}</b> 拉你一起看《${esc(split(title(posters[offer.i].id)).name)}》</span>${btn("join", "跟过去", "big")}` : "");
      put($(".sl-read"), !open_ ? "" : posters.map((q, i) => { const by = (s.voters?.[i] || []).map(n => s.seats.find(x => x.seat === n)?.name || "有人").join("、"); return `<button type="button" data-act="spot-pick" data-id="${i + 1}" aria-pressed="${s.picked === i + 1}"${me ? "" : " disabled"}>${esc(title(q.id))}，${by ? esc(by) + "照着" : "还没人照"}</button>`; }).join(""));
      if (view === "win") {
        const q = posters[won.i], fans = people.filter(p => p.pick === won.i).map(p => p.name).join("、"), rest = posters.filter(o => o !== q && s?.votes?.[o.i]).map(o => split(title(o.id)).name), [a, b, c, d] = $(".sl-end").children;
        for (const [n, v] of [[a, won.how === "all" ? "所有的光都在它身上" : won.how === "draw" && fans ? `抽中了${fans}照的` : "就它了"], [b, split(title(q.id)).name + (split(title(q.id)).ep ? " " + split(title(q.id)).ep : "")], [c, (free() ? "马上开场" : "放完手上这部就接着看它") + (rest.length ? "。" + rest.map(x => "《" + x + "》").join("") + "还在片单里" : "")]]) if (n.textContent !== v) n.textContent = v;
        put(d, run && s?.phase === "decided" && !free() ? btn("now", "现在就放", "big") + btn("cancel", "撤掉", "big soft") : "");
      }
    }
    async function press(op, id) {
      if (op === "close") return close();
      const s = state(); Sound.wake();
      if (op === "sound") { Sound.on = !Sound.on; if (Sound.on) { Sound.wake(); Sound.ping(); } return paintHud(); }
      if (op === "pick") return choose(Number(id) - 1);
      if (op === "join") { if (offer) choose(offer.i); offer = null; return paintHud(); }
      if (op === "resolve") return void send("resolve");
      if (op === "cancel") { if (view === "win") close(); return void send("cancel"); }
      if (op === "now") {
        if (!host() || s?.phase !== "decided" || !s.pending || drawingNow(s) || rolling) return;
        close(); return void go(String(s.pending));
      }
      if (op !== "open" || !s) return;
      if (s.phase === "open") { shut = ""; if (drives()) return open(); if (await reach()) { try { localStorage.setItem(CALL, String(Date.now())); } catch (_) { /* 叫不到就算了 */ } return; } return open(); }
      if (!host() || s.phase !== "idle") return;
      if (waiting()) { wait(false); return notify("info", "好，这部放完照常往下放"); }
      const ids = candidates(); if (ids.length < 2) return notify("info", `房间片单里除了正在放的，还要有 2 部才好选，再加 ${2 - ids.length} 部`, { act: "drawer-url", label: "去加片" });
      if (current() && !free() && !paused() && left() > LAST) { wait(true); return notify("ok", "这部放完就关灯，大家一起照下一部。想现在就选，先按暂停"); }
      if (await send("start", { ids }) && !drives()) { if (await reach()) return; open(); }
    }
    function choose(i) { const s = state(); if (view !== "open" || i < 0 || i >= posters.length || s?.me == null || s.picked === i + 1 || busy) return; send("pick", { choice: i + 1 }); }
    function pull(p) { const s = state(); if (!s || view !== "open" || s.me == null) return; if (!s.picked) return say(mine(), "先照一张再拉人"); if (p.pick === s.picked - 1) return act(p, "laugh", .8); signal_({ op: "pull", target: p.seat }); }
    /** 谁拉谁：拉的人跑过去，被拉的那束光弯过来一下。选不选还是自己定。 */
    function tug(from, to, i) {
      if (from === to || !posters[i]) return;
      from.run = { x: () => to.x.x + (posters[i].hx > to.x.x ? 1 : -1) * 30 * k, end: now + .9 }; to.bent = { i, end: now + .9 }; say(from, to.me ? "照这边！" : "过来过来", 1.4); act(to, "shock", .9); Sound.ping();
      if (to.me) { offer = { seat: from.seat, i, end: now + 3.2 }; paintHud(); }
    }
    function signal(d) {
      const s = state(); if (!s || el.hidden || view !== "open" || d?.room_session !== st.room.session || d.round !== s.round) return;
      const p = people.find(x => x.seat === d.seat); if (!p) return;
      if (d.op === "pull") { const to = people.find(x => x.seat === d.target); if (to) tug(p, to, d.choice - 1); return; }
      if (p.me) return;                                       // 自己的已经画了，回声不要
      if (d.op === "cursor") p.cur = [...back(d.x, d.y), now];
      else if (d.op === "clear") strokes = strokes.filter(l => l.seat !== d.seat);
      else if (d.op === "stroke") { const pts = d.points.map(q => [...back(...q).slice(0, 2), now]), was = strokes.findLast(l => l.seat === d.seat), end = was?.pts.at(-1); if (end && now - end[2] < .5 && hypot(end[0] - pts[0][0], end[1] - pts[0][1]) < 8) was.pts.push(...pts.slice(1)); else strokes.push({ c: p.color, seat: d.seat, pts }); p.cur = [...pts.at(-1).slice(0, 2), -1, now]; }
    }

    // -------------------------------------------------------------- 每一帧
    function update(dt) {
      const t = now - since, s = state(), m = mine();
      if (view === "open") {
        const rest = max(0, (ends - performance.now()) / 1000), v = String(ceil(rest)), bar = $(".sl-bar"), c = $(".sl-clock"); bar.style.transform = `scaleX(${clamp(rest / 10)})`; bar.classList.toggle("late", rest < 3); c.classList.toggle("late", rest < 3); if (c.firstChild.textContent !== v) c.firstChild.textContent = v;
        people.forEach((p, i) => { if (t > .25 + i * .09) { if (!p.on.to) { p.on.v = 9; Sound.tick(i); } p.on.to = 1; } });
        if (offer && now > offer.end) { offer = null; paintHud(); }
        if (m && !m.bent && !mouse.line && !mouse.down && mouse.way > 8) { const i = whoAt(mouse.x, mouse.y) ? -1 : at(mouse.x, mouse.y); if (i !== aim) { aim = i; aimT = now; } else if (i >= 0 && now - aimT > HOLD && !busy && s?.picked !== i + 1 && asked !== "p" + i + aimT) { asked = "p" + i + aimT; choose(i); } } else if (mouse.line || mouse.down) aim = -1;
        if (m && mouse.way > 8 && (hypot(mouse.x - mouse.sx, mouse.y - mouse.sy) > 3 && now - mouse.sentAt > .09 || now - mouse.sentAt > .6)) { mouse.sentAt = now; mouse.sx = mouse.x; mouse.sy = mouse.y; const [x, y] = code(mouse.x, mouse.y); signal_({ op: "cursor", x, y }); }
      }
      if (view === "draw") {
        const ms = Math.max(0, performance.now() - draw.end + draw.duration_ms); people.forEach(p => { p.on.to = .12; });
        const d = drawAt(draw, quiet.matches ? 1e9 : ms), q = posters[d.at];
        if (d.step !== draw.seen) { Sound.tick(d.step / max(1, draw.steps) * 1.4); q.s.v += .7; if (draw.seen < 0) { spot.x.set(q.hx); spot.y.set(q.hy); } draw.seen = d.step; }
        draw.at = d.at; spot.x.to = q.hx; spot.y.to = q.hy; spot.on.to = 1.25;
        if (ms >= draw.duration_ms) win(draw.winner - 1, "draw");
      } else spot.on.to = 0;
      if (view === "win") {
        const late = now - since - won.late, p = st.playback, there = current() === won.id && reel.settled() && p.loaded && !p.loading && p.ready !== false;
        if (late > 0 && !won.up) { won.up = true; posters[won.i].big.to = 1; if (quiet.matches) posters[won.i].big.set(1); wall.to = 0; posters.forEach(o => { if (o.i !== won.i) { o.vy = -240; o.a.to = 0; o.r.v = (o.i - won.i) * 1.6; } }); }
        $(".sl-end").classList.toggle("on", late > .55); $(".sl-scrim").classList.toggle("on", late > .55); if (late > 1.7 && there || late > 3.4 && !free() || late > 9) return close();
      } else { $(".sl-end").classList.remove("on"); $(".sl-scrim").classList.remove("on"); }
      // 光往哪照
      for (const p of people) {
        if (p.run && now > p.run.end) p.run = null; if (p.bent && now > p.bent.end) p.bent = null; if (p.act && now > p.actEnd) p.act = "";
        const q = posters[p.pick], idle = [q ? q.hx + (quiet.matches ? 0 : sin(now * (.9 + p.seat * .23) + p.seat * 2) * q.w * .13) : W / 2 + sin(now * .7 + p.seat * 1.9) * W * .2, q ? q.hy + (quiet.matches ? 0 : cos(now * (1.1 + p.seat * .17) + p.seat) * q.h * .1) : H * .44 + cos(now * 1.1 + p.seat) * 26];
        const bent = p.bent && posters[p.bent.i], fresh = p.cur && now - p.cur[3] < .95, goal = won?.how === "all" ? [posters[won.i].x.x, posters[won.i].y.x] : bent ? [bent.x.x, bent.y.x] : p.me && mouse.way > 8 && view === "open" ? [mouse.x, mouse.y] : fresh ? p.cur : idle; p.lx.to = goal[0]; p.ly.to = goal[1];
        const r = (posters[0]?.h || 300) * (won ? .5 : q ? .46 : .36); p.rad = p.rad ? lerp(p.rad, r, 1 - exp(-dt * 8)) : r;
      }
      stand();
      for (const p of people) {
        p.x.step(dt); p.y.step(dt); p.sq.step(dt); p.moving = abs(p.x.v) > 26; p.row = p.act && !p.moving ? p.act : p.moving ? p.x.v < 0 ? "left" : "right" : view === "win" ? "front" : "back";
        const was = p.hop.x; p.hop.v -= 2300 * dt; p.hop.x += p.hop.v * dt; if (p.hop.x <= 0) { if (was > 2) p.sq.v = -5; p.hop.x = p.hop.v = 0; } for (const q of [p.lx, p.ly, p.on]) q.step(dt);
      }
      posters.forEach((q, i) => {
        const n = crowdOf(i).length, chosen = won?.i === i, up = won?.up;
        if (up && !chosen) { q.vy += 1500 * dt; q.y.x += q.vy * dt; } else { q.x.to = up ? W / 2 : q.hx; q.y.to = up ? H / 2 : q.hy; q.x.step(dt); q.y.step(dt); q.r.to = 0; }
        if (!up) q.a.to = t > i * .07 || view !== "open" ? 1 : 0; q.s.to = 1 + (view === "open" ? n * .03 : view === "draw" && draw.at === i ? .07 : won && !up && chosen ? .06 : 0); q.glow.to = chosen && up ? .85 : view === "draw" ? .035 : .035 + n * .05; for (const x of [q.s, q.r, q.a, q.glow, q.big]) x.step(dt);
        const b = clamp(q.big.x, 0, 1.2); q.rect = [q.x.x, q.y.x, lerp(q.w * q.s.x, W * 1.02, b), lerp(q.h * q.s.x, H * 1.02, b)]; q.radius = lerp(min(16, q.w * .08), 0, clamp(b));
        const img = covers?.get(find(q.id)) || null; if (img !== q.img) { q.img = img; dirty = true; } if (img && performance.now() - img.born < 450) dirty = true;
      });
      for (const x of [spot.x, spot.y, spot.on, wall]) x.step(dt);
      strokes = strokes.filter(l => l === mouse.line || l.pts.length && now - l.pts.at(-1)[2] < 8); rings = rings.filter(r => now - r.t < .9); if (buffer.length > 1 && now - sentAt > .115) flush();
      for (const b of $(".sl-read").children) { const q = posters[b.dataset.id - 1]; if (!q) break; const to = `translate(${round(q.hx - q.w / 2 - 6)}px,${round(q.hy - q.h / 2 - 6)}px)`; if (b.style.transform !== to) { b.style.transform = to; b.style.width = round(q.w + 12) + "px"; b.style.height = round(q.h + 12) + "px"; } }
    }
    let atlas = null;
    function paintLight() {
      if (light.lost) { light = global.YqkLight.create($(".sl-light"), true); resize(); backdrop(null); dirty = true; }
      if (dirty) { atlas ||= canvas(480 * 6, 680); const q = atlas.getContext("2d"); posters.forEach(p => { q.globalAlpha = 1; card(q, title(p.id), p.img, p.i * 480, 0, 480, 680, quiet.matches); }); light.atlas(atlas); dirty = posters.some(p => p.img && performance.now() - p.img.born < 450); }
      const big = { i: won?.up ? won.i : -1, mix: 0, ratio: 480 / 680 }; if (won?.up) { const q = posters[won.i], pic = q.img || poster(title(q.id)); if (won.pic !== pic) { won.pic = pic; light.poster(pic); } big.ratio = q.img ? q.img.naturalWidth / q.img.naturalHeight : 480 / 680; big.mix = q.img ? smooth((q.big.x - .12) / .4) : 0; }
      const fade = won ? clamp(1 - (now - since - won.late) * 1.8) : 1, white = won?.how === "all" ? smooth((now - since) / max(.01, won.late)) : 0;
      const lamps = people.map(p => ({ from: lamp(p), to: [p.lx.x, p.ly.x], c: p.c.map(v => lerp(v, .95, white)), on: max(0, p.on.x) * fade * (p.me ? 1 : .86) * (1 + white * .5) / (1 + white * max(0, people.length - 2) * .35), r: p.rad })); lamps.push({ from: [W / 2, -60], to: [spot.x.x, spot.y.x], c: [1, .96, .9], on: max(0, spot.on.x), r: (posters[0]?.h || 300) * .56 });
      light.draw({ w: W, h: H, now, wall: max(0, wall.x), big, lamps, posters: posters.map(q => ({ rect: q.rect, turn: q.r.x, glow: max(0, q.glow.x), alpha: clamp(q.a.x), radius: q.radius })) });
    }
    function paintTop() {
      g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H); g.lineCap = g.lineJoin = "round";
      if (!quiet.matches && view !== "win") {                 // 光柱里的浮尘
        if (!dusty.length) dusty = Array.from({ length: 80 }, () => ({ x: Math.random(), y: Math.random(), z: .4 + Math.random(), s: Math.random() * 6 }));
        g.globalCompositeOperation = "lighter"; g.fillStyle = "#fff";
        for (const d of dusty) { const x = (d.x + now * .006 * d.z) % 1 * W, y = ((d.y - now * .009 * d.z) % 1 + 1) % 1 * H; let b = 0; for (const p of people) { const [ox, oy] = lamp(p), dx = p.lx.x - ox, dy = p.ly.x - oy, l = hypot(dx, dy) || 1, u = ((x - ox) * dx + (y - oy) * dy) / l, r = abs((x - ox) * dy - (y - oy) * dx) / l; if (u > 0 && u < l && r < u / l * p.rad) b += p.on.x * (1 - u / l * .4); } if (b > .02) { g.globalAlpha = clamp(b * .5 * (.6 + .4 * sin(now * 2 + d.s))); g.beginPath(); g.arc(x, y, .8 * d.z, 0, 7); g.fill(); } }
      }
      g.globalCompositeOperation = "lighter"; g.globalAlpha = 1;
      for (const l of strokes) for (const [w, a, c] of [[24, .1, l.c], [10, .34, l.c], [3.2, .95, "#fff"]]) for (let i = 1; i < l.pts.length; i++) { const [x0, y0] = l.pts[i - 1], [x1, y1, t] = l.pts[i], f = clamp(1 - (now - t) / 7.4); if (!f) continue; g.globalAlpha = a * pow(f, .7) * (view === "open" ? 1 : .3); g.strokeStyle = c; g.lineWidth = w * (.6 + f * .4); g.beginPath(); g.moveTo(x0, y0); g.lineTo(x1, y1); g.stroke(); }
      for (const r of rings) { const t = (now - r.t) / .9; g.globalAlpha = (1 - t) * .8; g.strokeStyle = r.c; g.lineWidth = 3 * (1 - t) + .5; g.beginPath(); g.arc(r.x, r.y, r.r * out(t), 0, 7); g.stroke(); }
      g.globalAlpha = 1; g.globalCompositeOperation = "source-over"; tags(); figures();
    }
    function clip(text, room) { if (g.measureText(text).width <= room) return text; let s = [...text]; while (s.length > 1 && g.measureText(s.join("") + "…").width > room) s.pop(); return s.join("") + "…"; }
    /** 海报下面的片名和谁想看。灯没照到的时候也看得清是哪部。 */
    function tags() {
      const short = H < 440, size = clamp(posters[0]?.w / 11 || 14, 12, 18);
      posters.forEach((q, i) => {
        const fade = won ? clamp(1 - (now - since) * 4) : clamp(q.a.x), n = crowdOf(i).length, it = find(q.id), { name, ep, part } = split(title(q.id)), y = q.rect[1] + q.rect[3] / 2 + 10 + size; if (!fade) return;
        g.textAlign = "center"; g.fillStyle = "#fff"; g.globalAlpha = fade * (n ? 1 : .72); g.font = `700 ${size}px ${FONT}`; g.fillText(clip(name, q.w + gap - 10), q.x.x, y);
        if (short) return; g.globalAlpha = fade * (n ? .8 : .55); g.font = `500 ${clamp(size - 4, 11, 13)}px ${FONT}`; g.fillText(clip([ep && (part ? "P" + ep : `第 ${ep} 话`), it?.by && it.by + "加的"].filter(Boolean).join(" · "), q.w + gap - 8), q.x.x, y + size + 3);
        if (view === "draw" && draw.weights[i]) { const z = clamp(q.w * .3, 26, 64); g.globalAlpha = 1; g.font = `700 ${z}px ${NUM}`; g.lineWidth = z * .16; g.strokeStyle = "rgba(7,8,11,.8)"; const text = round(draw.weights[i] / draw.weights.reduce((a, b) => a + b, 0) * 100) + "%"; g.strokeText(text, q.x.x, q.y.x + z * .36); g.fillStyle = draw.at === i ? "#fff" : "rgba(255,255,255,.72)"; g.fillText(text, q.x.x, q.y.x + z * .36); }
      });
      g.globalAlpha = 1;
    }
    function figures() {
      for (const p of [...people].sort((a, b) => (a.me ? 1 : 0) - (b.me ? 1 : 0))) {
        const y = p.y.x - p.hop.x, size = fit(p.pic, 45 * k, dpr), step = p.moving || p.act ? [0, 1, 2, 1][floor(now * (p.moving ? 11 : 7)) % 4] : 1; g.fillStyle = "rgba(0,0,0,.5)"; g.beginPath(); g.ellipse(p.x.x, p.y.x, 13 * k * (1 - clamp(p.hop.x / 200) * .5), 3 * k, 0, 0, 7); g.fill();
        doll(g, p.pic, p.row, quiet.matches ? 1 : step, p.x.x, y, size, 2 - p.sq.x, p.sq.x);
        const above = y - max(tall(p.pic, size), 40 * k) - 2; g.font = `500 12px ${FONT}`; g.textAlign = "center";
        if (now < p.sayT) { const w = g.measureText(p.say).width + 24, x = clamp(p.x.x - w / 2, 4, W - w - 4); g.fillStyle = "#fff"; g.beginPath(); g.roundRect(x, above - 34, w, 28, 14); g.fill(); g.fillStyle = "#0b0c10"; g.fillText(p.say, x + w / 2, above - 15.5); }
        else if (!won) { g.lineWidth = 3; g.strokeStyle = "rgba(7,8,11,.75)"; const name = clip(p.me ? "我" : p.name, 70); g.strokeText(name, p.x.x, above - 6); g.fillStyle = p.color; g.fillText(name, p.x.x, above - 6); }
      }
      if (view !== "open") return;
      // 光圈始终对准实际落点；朋友照住同一处时，只有署名上下错行。
      const labels = [];
      for (const p of people) {
        if (p.on.x < .1 || !p.me && !(p.cur && now - p.cur[3] < .95)) continue;
        const x = p.lx.x, y = p.ly.x;
        g.strokeStyle = p.color; g.lineWidth = 2; g.beginPath(); g.arc(x, y, p.me ? 7 : 5, 0, 7); g.stroke();
        if (p.me && aim >= 0 && p.pick !== aim) {
          g.lineWidth = 3.5; g.beginPath(); g.arc(x, y, 17, -PI / 2, -PI / 2 + PI * 2 * clamp((now - aimT) / HOLD)); g.stroke();
        } else if (!p.me) {
          g.font = `500 12px ${FONT}`; g.textAlign = "left";
          const name = clip(p.name, 90), w = ceil(g.measureText(name).width);
          const left = clamp(x + 11 + w > W - 4 ? x - 11 - w : x + 11, 4, W - w - 4);
          const base = clamp(y + 4, 15, H - 6);
          for (let i = 0; i <= labels.length * 2; i++) {
            const line = base + (i % 2 ? -1 : 1) * ceil(i / 2) * 18;
            if (line < 15 || line > H - 6 || labels.some(l =>
              left < l.right + 6 && left + w + 6 > l.left && abs(line - l.line) < 16)) continue;
            labels.push({ left, right: left + w, line });
            g.strokeStyle = "rgba(7,8,11,.8)"; g.lineWidth = 3; g.strokeText(name, left, line);
            g.fillStyle = "#fff"; g.fillText(name, left, line);
            break;
          }
        }
      }
    }
    /** 帧跟不上就把光画粗一点，还不行就换简单画法。 */
    function pace(gap_) { slow = gap_ > .021 ? slow + 1 : max(0, slow - .5); crawl = gap_ > .055 ? crawl + 1 : max(0, crawl - 1); if (light.easy) return; if (slow > 45 && soft > .5) { soft *= .75; slow = 0; resize(); } else if (crawl > 40 && soft <= .5) { light.free(); light = global.YqkLight.create($(".sl-light"), true); resize(); backdrop(null); dirty = true; } }
    function frame(ms) { raf = requestAnimationFrame(frame); const t = ms / 1000; if (last && t - last < .0125) return; if (last) pace(t - last); const dt = clamp(t - (last || t - .016), .001, .034); last = t; now += dt; place(); update(dt); if (!el.hidden) { paintLight(); paintTop(); } }

    // -------------------------------------------------------------- 鼠标：照着是选，按住是画，点朋友是拉
    const pos = e => { const b = cv.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; };
    function flush() { if (buffer.length < 2) return; const points = buffer.slice(0, 24); buffer = buffer.length > 24 ? buffer.slice(23) : [points.at(-1)]; sentAt = now; signal_({ op: "stroke", points }); }
    cv.addEventListener("pointerdown", e => { Sound.wake(); if (e.button) return; cv.setPointerCapture(e.pointerId); [mouse.x, mouse.y] = pos(e); mouse.down = true; mouse.moved = 0; mouse.who = view === "open" ? whoAt(mouse.x, mouse.y) : null; });
    cv.addEventListener("pointermove", e => {
      const [x, y] = pos(e), d = hypot(x - mouse.x, y - mouse.y); mouse.x = x; mouse.y = y; mouse.way += d; mouse.moved += d; const s = state(), me = s?.me != null && view === "open"; cv.style.cursor = !me ? "" : whoAt(x, y) ? "pointer" : "none";
      if (!mouse.down || mouse.moved < 8 || !me || mouse.who) return;
      if (!mouse.line) { mouse.line = { c: mine().color, seat: s.me, pts: [] }; strokes.push(mouse.line); buffer = []; } mouse.line.pts.push([x, y, now]); const u = code(x, y), l = buffer.at(-1); if (!l || abs(l[0] - u[0]) + abs(l[1] - u[1]) > .002) buffer.push(u);
    });
    const lift = () => { if (!mouse.down) return; mouse.down = false; if (mouse.line) { flush(); buffer = []; mouse.line = null; } else if (mouse.who) pull(mouse.who); else { mouse.way = max(mouse.way, 9); choose(at(mouse.x, mouse.y)); } mouse.who = null; };
    cv.addEventListener("pointerup", lift);
    cv.addEventListener("pointercancel", () => { mouse.down = false; mouse.line = mouse.who = null; mouse.way = 0; aim = -1; buffer = []; });
    cv.addEventListener("pointerleave", () => { if (!mouse.down) { mouse.way = 0; aim = -1; } });
    cv.addEventListener("contextmenu", e => { e.preventDefault(); const s = state(); if (view === "open" && s?.me != null && strokes.some(l => l.seat === s.me)) { strokes = strokes.filter(l => l.seat !== s.me); signal_({ op: "clear" }); } });

    const size = new ResizeObserver(() => place()); size.observe(shell);
    const heardCall = e => { if (e.key === WAIT) redraw(); else if (e.key === CALL && drives() && Date.now() - Number(e.newValue) < 5000) { shut = ""; open(); } };
    global.addEventListener("storage", heardCall);
    /** 入口。没开灯时只有房主有；选好了大家都看得到下一部是谁。 */
    function strip() {
      const s = state(); if (!s || s.phase === "idle" && !host()) return "";
      const on = s.phase === "idle" && waiting(), line = (cls, text, more, tip) => `<button type="button" class="mt-strip${cls}" data-act="spot-open" title="${tip}">${icon("lamp", 16)}<b>${text}</b><small>${more}</small></button>`;
      if (s.phase === "open") return line(" on", "打光选片", "正在选下一部", "去照一下");
      if (drawingNow(s)) return `<div class="mt-strip on" role="status">${icon("lamp", 16)}<b>打光选片</b><small>正在抽签…</small></div>`;
      if (s.phase === "decided") return `<div class="mt-strip on">${icon("lamp", 16)}<b>下一部</b><small title="${esc(title(s.pending))}">${esc(title(s.pending))}</small>${host() ? '<button type="button" class="yqk-btn quiet sm" data-act="spot-cancel">撤掉</button>' : ""}</div>`;
      return line(on ? " on" : "", "打光选片", on ? "放完就关灯" : "照着哪张看哪张", on ? "再点一下就不等了" : "灯一关，每人一束光，照着哪张海报就看哪张");
    }
    return { press, close, place, signal, strip, tick,
      /** 换到下一部，出了画面替大家按一次播放。 */
      advance: go, get visible() { return !el.hidden; }, get busy() { return Boolean(state()) && state().phase !== "idle" || waiting(); }, calm,
      /** 顺着放的下一部换成了谁，片单里标出来。 */
      get next() { const s = state(); return s?.override && s.next_id != null && !drawingNow(s) ? String(s.next_id) : ""; },
      /** 有人换了形象，或者图刚到。 */
      redress() { const s = state(); if (!el.hidden && s?.seats) crowd(s, true); },
      /** 房间、片单或者播放有变化时叫一声。 */
      changed() { sync(); for (const f of [...waits]) f(); opening(); follow(); tick(); },
      destroy() { clearTimeout(reveal); size.disconnect(); global.removeEventListener("storage", heardCall); cancelAnimationFrame(raf); light?.free(); Sound.close(); el.remove(); } };
  }
  global.YqkSpot = { create, lineup };
})(window);
