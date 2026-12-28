/* 今晚专线：几个人把今晚要看的排成一张地铁线路图，一站一部。每个岔路口各人出一部，站到哪个站台就是选哪部。
 * 站到一起马上发车；谁也不让就由服务器按人数抽，这里只把道岔扳给大家看。走到哪、几票、抽中谁都以房间状态为准。
 * 片单原来的顺序不动。地图开着时盖住画面，片子一放就收起来。
 */
(function (global) {
  "use strict";
  const { Spring, poster, split, series, sheet, doll, drawAt, Sound, clamp, lerp, FONT, NUM } = global.YqkKit;
  const { floor, round, min, max, abs, sin, cos, PI, hypot, atan2, pow, exp } = Math;
  const COLORS = ["#ff6a26", "#3f8cff", "#ff4f93", "#12a577", "#8a5cf6", "#dc9a00", "#0fa3b8", "#e5484d"];       // 席位的颜色，编号和笔迹里的 color 一致
  const CAR = 74, GAP = 15, WAIT = 20, NIGHT = "yqk.metro.night", CALL = "yqk.metro.call";
  const MOODS = { love: "喜欢", laugh: "笑了", moved: "感动", wow: "惊喜", think: "回味", calm: "平静" }, FACE = { love: "heart", laugh: "laugh", moved: "cry", wow: "shock", think: "front", calm: "clap" };
  const ease = t => t < .5 ? 4 * t * t * t : 1 - pow(-2 * t + 2, 3) / 2, out = t => 1 - pow(1 - clamp(t), 3);
  const film = k => k === "watch" || k === "finale";

  // ---------------------------------------------------------------- 排线：几条线各出下一部，每条线自己的先后不变
  /** items 是没看过的，照片单顺序，每部带着谁加的 by 和剧名 show；first 是正在放的那部。n 是一共看几站。
   * 几个人都加过片就一人一条线；只有一个人加，就一部剧一条线。前后两集不会摆在一起二选一。 */
  function sketch(items, first, { n = 5, rest = true, blind = false } = {}) {
    const people = new Set(items.map(it => it.by)).size > 1, lines = new Map(), layers = first == null ? [] : [{ kind: "watch", ids: [first] }];
    for (const it of items) { const key = people ? it.by : it.show; lines.set(key, [...(lines.get(key) || []), it.id]); }
    const queues = [...lines.values()], size = clamp(people ? queues.length : round(items.length / max(1, n - layers.length)), 2, 4);
    while (layers.length < n) {                              // 剩得多的先出，免得到后面只剩一条线
      const turn = queues.map((q, i) => i).filter(i => queues[i].length).sort((a, b) => queues[b].length - queues[a].length || a - b).slice(0, size).sort((a, b) => a - b);
      if (!turn.length) break;
      layers.push({ kind: turn.length > 1 ? "fork" : "watch", ids: turn.map(i => queues[i].shift()) });
    }
    const last = layers.at(-1);
    if (layers.length > 1 && last.kind === "watch") last.kind = "finale";
    if (blind && layers.length > 1) layers.splice(-1, 0, { kind: "blind", ids: [] });
    if (rest && layers.length > 3) layers.splice(2, 0, { kind: "rest", ids: [] });
    return layers;
  }

  // ---------------------------------------------------------------- 图：每家照同样的规则摆，涂鸦才对得上位置
  /** 圆角折线，取样成一串点，车和线走的是同一条。 */
  function rail(pts, r = 46) {
    const o = [], put = (x, y) => { const l = o.at(-1); if (!l || hypot(x - l.x, y - l.y) > .5) o.push({ x, y, s: l ? l.s + hypot(x - l.x, y - l.y) : 0 }); };
    const run = (x, y) => { const f = o.at(-1), m = max(1, floor(hypot(x - f.x, y - f.y) / 8)); for (let j = 1; j <= m; j++) put(lerp(f.x, x, j / m), lerp(f.y, y, j / m)); };
    put(...pts[0]);
    for (let i = 1; i < pts.length - 1; i++) {
      const [a, b, c] = [pts[i - 1], pts[i], pts[i + 1]], u = hypot(a[0] - b[0], a[1] - b[1]) || 1, v = hypot(c[0] - b[0], c[1] - b[1]) || 1, q = min(r, u / 2, v / 2);
      const p = [b[0] + (a[0] - b[0]) / u * q, b[1] + (a[1] - b[1]) / u * q], e = [b[0] + (c[0] - b[0]) / v * q, b[1] + (c[1] - b[1]) / v * q];
      run(...p); for (let j = 1; j <= 12; j++) { const t = j / 12, w = 1 - t; put(w * w * p[0] + 2 * w * t * b[0] + t * t * e[0], w * w * p[1] + 2 * w * t * b[1] + t * t * e[1]); }
    }
    run(...pts.at(-1));
    return o;
  }
  const along = (pts, s) => {
    if (s <= 0) { const a = pts[0], b = pts[1], t = atan2(b.y - a.y, b.x - a.x); return { x: a.x + cos(t) * s, y: a.y + sin(t) * s, a: t }; }
    let lo = 0, hi = pts.length - 1; while (hi - lo > 1) { const m = lo + hi >> 1; pts[m].s < s ? lo = m : hi = m; }
    const a = pts[lo], b = pts[hi], t = clamp((s - a.s) / max(.01, b.s - a.s)); return { x: lerp(a.x, b.x, t), y: lerp(a.y, b.y, t), a: atan2(b.y - a.y, b.x - a.x) };
  };
  /** line(编号) 是它在哪条线上：谁加的，或者哪部剧；taken(第几站) 是已经走过的站选了哪个站台。
   * 没走到的各走各的线；走过的，大家都从选中的那个站台再出发。 */
  function chart(layers, line, taken = () => null) {
    const names = [], most = max(1, ...layers.map(l => l.ids.length)), wide = l => l.kind === "fork" && l.ids.length > 1;
    for (const l of layers) if (wide(l)) for (const id of l.ids) { const who = line(id); if (!names.includes(who)) names.push(who); }
    const count = clamp(max(names.length, layers.some(wide) ? most : 1), 1, 4), all = Array.from({ length: count }, (_, j) => j);
    let x = 190;
    const start = { i: -1, kind: "start", x, stops: [{ id: null, y: 450, lines: all, out: all }] };
    const stations = layers.map((l, i) => {
      const n = wide(l) ? l.ids.length : 1, before = layers[i - 1], from = Boolean(before && wide(before));
      x += n > 1 ? from ? 540 : before?.kind === "rest" ? 640 : 450 : from ? 500 : before?.kind === "rest" ? 470 : 330;       // 小憩站后面留一段直的，给下车歇着的人站
      const pitch = n === 2 ? 260 : 210, stops = Array.from({ length: n }, (_, j) => ({ id: l.ids[j] ?? null, y: 450 + (j - (n - 1) / 2) * pitch, lines: [] })), left = [...all];
      stops.forEach(s => { const at = left.indexOf(names.indexOf(line(s.id))); if (n > 1 && at >= 0) s.lines.push(left.splice(at, 1)[0]); });
      stops.forEach(s => { if (n > 1 && !s.lines.length && left.length) s.lines.push(left.shift()); });
      left.forEach(k => { const near = stops.reduce((a, s, j) => abs((s.lines[0] ?? j) - k) < abs((stops[a].lines[0] ?? a) - k) ? j : a, 0); stops[near].lines.push(k); });
      stops.forEach((s, j) => { s.lines.sort((a, b) => a - b); s.out = taken(i) === j ? all : s.lines; });
      return { ...l, i, x, stops };
    });
    const get = i => i < 0 ? start : stations[i], off = (list, k) => (list.indexOf(k) - (list.length - 1) / 2) * GAP, on = (S, k) => max(0, S.stops.findIndex(s => s.lines.includes(k))), from = (i, k) => i >= 0 && taken(i) != null ? taken(i) : on(get(i), k);
    const seg = (i, k) => {
      const A = get(i), B = stations[i + 1], a = A.stops[from(i, k)], b = B.stops[on(B, k)], y0 = a.y + off(a.out, k), y1 = b.y + off(b.lines, k), d = abs(y1 - y0);
      if (d < 1) return rail([[A.x, y0], [B.x, y1]]);
      const lead = A.stops.length > 1 ? 196 : A.kind === "rest" ? 322 : 132, run = min(d, B.x - A.x - lead - 74), sx = A.stops.length > 1 && B.stops.length < 2 ? B.x - 74 - run : A.x + lead;       // 让开这一站的片名，到站台前再走平
      return rail([[A.x, y0], [sx, y0], [sx + run, y1], [B.x, y1]]);
    };
    const rails = []; for (let i = -1; i < stations.length - 1; i++) for (const k of all) rails.push({ i, k, from: from(i, k), to: on(stations[i + 1], k), pts: seg(i, k), w: new Spring(11, 160, 14), a: new Spring(1, 60, 15) });
    const ys = stations.flatMap(S => S.stops.map(q => q.y));
    return { stations, start, get, rails, count, tones: all.map(k => names[k]), wide: x + 420, top: min(...ys) - 176, low: max(...ys) + 46, seg };
  }
  /** 换了走法时，旧线慢慢弯到新线上。 */
  const blend = (a, b, t) => { const n = 40, A = a.at(-1).s, B = b.at(-1).s; return Array.from({ length: n + 1 }, (_, i) => { const p = along(a, A * i / n), q = along(b, B * i / n); return { x: lerp(p.x, q.x, t), y: lerp(p.y, q.y, t) }; }); };

  /** call(动作, 参数) 发给房间；area() 是能盖住的那块；play(编号) 换到这部，roll() 让大家一起开播；drives() 这一页管不管片尾；reach() 把放映窗叫出来，叫不出来就说一声。 */
  function create({ st, client, call, icon, esc, label, time, notify, shell, area, play, roll, drives, laid, reach }) {
    const el = document.createElement("section");
    Object.assign(el, { id: "yqk-metro", hidden: true });
    el.dataset.videoHole = "";
    el.setAttribute("aria-label", "今晚专线");
    el.innerHTML = `<canvas aria-hidden="true"></canvas><div class="mt-dim"></div><div class="mt-read" role="group" aria-label="站台"></div><header><small></small><h2></h2><p></p></header><div class="mt-side"><div class="mt-opts"></div><div class="mt-clock"><b></b>秒后扳道岔</div></div><div class="mt-foot"></div><div class="mt-film"><canvas width="480" height="680"></canvas><p></p></div><div class="mt-ticket"></div>`;
    shell.append(el);
    const cv = el.firstChild, g = cv.getContext("2d"), $ = s => el.querySelector(s);
    const cam = { x: new Spring(900, 26, 10.5), y: new Spring(450, 26, 10.5), z: new Spring(.6, 26, 10.5) }, lever = new Spring(0, 190, 13), mouse = { x: 0, y: 0, down: false, moved: 0, line: null, seen: false };
    const quiet = global.matchMedia("(prefers-reduced-motion: reduce)");
    let map = null, mapKey = "", draft = null, W = 0, H = 0, dpr = 1, box = null, now = 0, last = 0, raf = 0, night = false, far = false, at = -1, view = "", lot = null, ride = null, train = { s: 0, pts: null }, riders = [], strokes = [], pings = [], notes = [], shake = 0, flip = 0, footH = -1;
    let round = "", prior = null, session = "", busy = "", told = "", asked = "", cue = "", opened = "", sure = false, buffer = [], sentAt = 0, mine = false, acting = "", waiting = "", due = 0, bell = 0, stuck = "", cards = null, cardRound = "", mood = "love", form = null, take = null, talk = null, seen = "";
    /** 自己换过就照自己的，没换过跟着界面的明暗。 */
    function dusk() { let kept = null; try { kept = localStorage.getItem(NIGHT); } catch (_) { /* 只是记住习惯 */ } night = kept ? kept === "on" : document.documentElement.dataset.theme === "dark"; }

    // -------------------------------------------------------------- 房间
    const can = () => Boolean(st.room.active && st.room.coop?.phase), state = () => can() ? st.room.coop : null, host = () => Boolean(st.room.isHost || st.room.hosting), live = () => ["choosing", "watching", "resting"].includes(state()?.phase);
    const items = () => (st.room.playlist || []).filter(it => Number.isSafeInteger(Number(it.id)) && Number(it.id) > 0), find = id => items().find(it => String(it.id) === String(id)), names = new Map();
    const title = id => names.get(st.room.session + ":" + id) || "这部不在片单里了", learn = () => { for (const it of items()) names.set(st.room.session + ":" + it.id, label(it)); };
    const current = () => String(st.room.currentItemId ?? ""), free = () => !current() || finished();
    /** 换片时编号先到，时钟晚一步，这中间的「放完了」说的是上一部。编号换了而时钟还是刚才那个，就先不算数。 */
    let airing, stale, beat; const tick = () => st.room.clock?.rev ?? st.room.clock, finished = () => st.room.clock?.ended === true && tick() !== stale;
    function aired() { const t = tick(); if (airing !== current()) { stale = airing !== undefined && t === beat ? t : undefined; airing = current(); } beat = t; }
    const layerOf = s => s.layers[s.level - 1], picked = (s, i) => s?.path[i]?.selected ?? null;
    const shown = () => draft ? draft.layers : state()?.layers || [];
    async function send(op, more = {}) {
      const s = state();
      if (!s || busy) return false;
      busy = op; const was = JSON.stringify(s);
      try { await call("room.coop", { op, room_session: st.room.session, ...(["plan", "report", "get"].includes(op) ? {} : { round: s.round }), ...more }); } catch (err) { busy = ""; stuck = s.round; complain(err); paintHud(); return false; }
      const ok = await heard(() => JSON.stringify(state()) !== was);
      busy = ""; paintHud(); drive();
      return ok;
    }
    /** 换片时编号先到，播放器和时钟还停在上一部。from 记着换之前放的是哪一份，等它换掉了才算这部就绪。 */
    let from = null; const start = (s, id) => { asked = cue = s.round; from = st.playback.entry; play(id); };
    const waits = new Set(), heard = done => new Promise(end => { const mine = st.room.session, stop = ok => { waits.delete(look); clearTimeout(t); end(ok); }, look = () => { if (st.room.session !== mine) stop(false); else if (done()) stop(true); }, t = setTimeout(stop, 2500, false); waits.add(look); look(); });
    function complain(err) {
      const code = err?.code || "";
      if (/^STALE/.test(code)) return notify("info", "这一站刚变过，看看新的再点");
      if (code === "BALLOT_OPEN") return notify("warn", "投票选片还开着，先开牌或取消", { act: "drawer-ballot", label: "去看投票" });
      if (code === "COOP_SPECTATOR") return notify("info", "你上车前就发车了，这一趟先看着");
      if (/^CHAIN/.test(code)) return notify("warn", "大家正在接龙，先结束接龙再发车");
      if (code === "SPIRE_ACTIVE") return notify("warn", "房间里还开着旧版的放映路线，先让它结束");
      notify("warn", err?.message || "没有成功，请再试一次");
    }

    // -------------------------------------------------------------- 图和人跟着状态走
    const owner = id => find(id)?.by || "", seatOf = name => state()?.seats?.find(s => s.name === name);
/** 岔口上有几个人加的片，线就按人分，不然按剧分。大家看到的是同一张图，各算各的也一样。 */
    const mixed = layers => new Set(layers.flatMap(l => l.kind === "fork" ? l.ids.map(owner) : [])).size > 1;
    let byPeople = false;
    const line = id => byPeople ? owner(id) : series(title(id));
    /** 按人分的线用这个人座位的颜色，别的线挑没人用的。 */
    function paint() { const used = new Set(), seats = map.tones.map(who => { const s = byPeople && who && seatOf(who), c = s ? (s.seat - 1) % 8 : -1; used.add(c); return c; }); map.tints = seats.map(c => { if (c >= 0) return COLORS[c]; const free = COLORS.findIndex((_, i) => !used.has(i)); used.add(free); return COLORS[max(0, free)]; }); }
    const tint = k => map.tints[k];
    const taken = i => { const s = state(), id = draft || i > at || i < 0 ? null : picked(s, i); return id == null ? null : max(0, shown()[i].ids.findIndex(x => String(x) === String(id))); }, chosen = i => taken(i) ?? 0;
    const hit = i => { const id = String(picked(state(), i)); return map.stations[i].stops.findIndex(x => String(x.id) === id); };
    /** 车到了哪站，线才照选中的重新接：早一步换会把还没抽完的结果说出来。 */
    function rebuild() {
      const layers = shown(); byPeople = mixed(layers);
      const key = JSON.stringify([st.room.session, layers, layers.map((l, i) => [l.ids.map(line), taken(i)]), state()?.seats]); if (key === mapKey) return;
      const old = map, same = mapKey && map?.stations.length === layers.length; mapKey = key; map = layers.length ? chart(layers, line, taken) : null; if (map) paint();
      if (same) for (const q of map.rails) { const was = old.rails.find(o => o.i === q.i && o.k === q.k); if (was) { q.w = was.w; q.a = was.a; if (!quiet.matches && JSON.stringify([was.pts[0], was.pts.at(-1)]) !== JSON.stringify([q.pts[0], q.pts.at(-1)])) { q.was = was.pts; q.t = now; } } }
    }
    /** 车该在第几站：正在选下一站时停在上一站。 */
    const goal = () => { const s = state(); return draft || !s?.level ? -1 : s.phase === "choosing" ? s.level - 2 : s.level - 1; };
    function park(i) { at = i; ride = lot = null; rebuild(); if (!map) return; const S = map.get(i), y = S.stops[chosen(i)].y; train = { pts: rail([[S.x - 520, y], [S.x, y]]), s: 480 }; }
    function people() {
      const s = state(), list = draft || !s?.seats.length ? [{ seat: 1, name: st.room.me || "我", me: true }] : s.seats.slice(0, 8);
      riders = list.map((x, i) => { const old = riders.find(r => r.name === x.name), m = st.room.members.find(m => m.name === x.name); return Object.assign(old || { state: "car", x: 0, y: 0, sq: new Spring(1, 380, 14), act: "", actEnd: 0, say: "", sayEnd: -9 }, { name: x.name, seat: x.seat, i, me: draft ? true : x.seat === s.me, color: COLORS[(x.seat - 1) % 8], pic: sheet({ name: x.name, look: m?.look }) }); });
    }
    const perch = r => {                                       // 这人现在该在哪：投了票站站台，小憩时下车歇着，不然坐车里
      const s = state(); if (draft || !s || !map) return null;
      if (s.phase === "choosing" && view === "choose" || view === "lot") { const rows = lot ? lot.voters : s.voters, j = rows.findIndex(v => v.includes(r.seat)); if (j >= 0) { const S = map.stations[(lot ? lot.level : s.level) - 1], mates = rows[j].filter(n => riders.some(o => o.seat === n)); return { key: "v" + S.i + "," + j + "," + mates.indexOf(r.seat) + "/" + mates.length, x: S.x - 62 - (mates.length - 1 - mates.indexOf(r.seat)) * min(60, 230 / mates.length), y: S.stops[j].y - 8 - (S.stops[j].lines.length - 1) * GAP / 2 }; } }
      if (view === "rest") { const S = map.stations[at]; return { key: "r" + at + "," + r.i, x: S.x + (W < 620 && H > W ? 190 : 235) + (r.i - (riders.length - 1) / 2) * min(88, 330 / riders.length), y: S.stops[chosen(at)].y - 8 - (map.count - 1) * GAP / 2 }; }
      if (view === "done") { const t = $(".mt-ticket"), step = min(58, (t.offsetWidth - 70) / riders.length), [x, y] = world(t.offsetLeft + t.offsetWidth - 44 - (riders.length - 1 - r.i) * step, t.offsetTop + .5); return { key: "t" + r.i, x, y }; }       // 到终点了，都站到票根上沿来
      return null;
    };
    const seat = r => { const c = along(train.pts, train.s - r.i * CAR); return { x: c.x, y: c.y - 10 }; };
    function hopTo(r, to, key) { const a = r.state === "car" ? seat(r) : r; r.spot = key; if (quiet.matches || el.hidden) { r.state = to ? "stand" : "car"; if (to) Object.assign(r, { x: to.x, y: to.y }); r.hop = null; return; } const b = to || seat(r); r.hop = { x: a.x, y: a.y, to, t: now, ms: clamp(hypot(b.x - a.x, b.y - a.y) / 900, .34, .62) }; r.state = "hop"; Sound.pop(); }
    const say = (r, text, sec = 2) => { if (r) { r.say = text; r.sayEnd = now + sec; } }, act = (r, a, sec) => { r.act = a; r.actEnd = now + sec; };
    /** 换一幕，刚才说的话就收起来，别跟到下一站去压着海报。 */
    const enter = v => { if (v !== view) riders.forEach(r => { r.sayEnd = min(r.sayEnd, now + .4); }); view = v; paintHud(); };

    /** 换了一间房，上一间的东西都不带过来。 */
    function arriveRoom() { if (st.room.session === session) return; session = st.room.session; draft = prior = null; strokes = []; pings = []; riders = []; at = -1; mapKey = ""; cards = null; airing = stale = beat = undefined; round = told = asked = cue = opened = seen = cardRound = ""; form?.reset(); talk?.reset(); }
    /** 状态变了：该抽的抽给大家看，该走的走一段，别的直接摆到位。 */
    function sync() {
      const s = state(), old = st.room.session === session ? prior : null;
      arriveRoom(); prior = s && structuredClone(s); learn();
      if (live()) draft = null;
      if (!draft && (!s || s.phase === "idle")) { map = null; mapKey = ""; view = ""; if (!el.hidden) close(); return; }
      rebuild(); people();
      if (draft) { if (!train.pts) park(-1); return enter("draft"); }
      const to = goal(), step = old?.level && old.phase !== "idle" ? s.path.at(-1) : null, fresh = round && s.round !== round && !el.hidden; round = s.round;
      if (to === at + 1 && (lot || ride) && acting === s.round) return paintHud();       // 正演到这一步，心跳别来打断
      if (to < at || at < 0 && to > 0 || !train.pts) park(to);
      if (to > at) {
        if (fresh && to === at + 1) { acting = s.round; const r = s.result; if (r && old?.phase === "choosing") { lot = { ...r, level: s.level, voters: old.voters.map(v => [...v]), t: now, seen: -1 }; if (r.weights.filter(Boolean).length > 1) return enter("lot"); if (r.weights.reduce((a, b) => a + b, 0) > 1) { notes.push({ text: "一致，发车！", t: now }); Sound.ding(); } lot = null; } if (step?.kind === "blind") { flip = now; Sound.go(); } return depart(to); }
        park(to);
      }
      if (!ride && view !== "lot") settle();
    }
    const settle = () => { const s = state(); enter(s.phase === "finished" ? "done" : s.phase === "resting" ? "rest" : s.phase === "choosing" ? layerOf(s).kind === "blind" ? "blind" : "choose" : "stop"); };
    function depart(to) {
      lot = null;
      const S = map.stations[to], j = max(0, hit(to)), can = S.stops[j].lines, seg = map.seg(to - 1, can[floor(can.length / 2)]), tail = [];
      for (let d = 420; d > 0; d -= 10) { const q = along(train.pts, train.s + 40 - d); tail.push({ x: q.x, y: q.y }); }       // 车尾还压在来路上，接一截旧轨道，拐弯才顺
      const all = [...tail, ...seg.map(({ x, y }) => ({ x, y }))]; let d = 0; all.forEach((p, n) => { if (n) d += hypot(p.x - all[n - 1].x, p.y - all[n - 1].y); p.s = d; });
      riders.forEach(r => { if (r.state !== "car") hopTo(r, null, ""); });
      const a = along(train.pts, train.s), near = all.reduce((m, p) => hypot(p.x - a.x, p.y - a.y) < hypot(m.x - a.x, m.y - a.y) ? p : m).s;
      ride = { to, t: now + .35, a: near, b: d - 40, ms: clamp((d - near) / 330, .8, 1.75), pts: all, go: false };
      enter("ride");
    }
    function arrive() { at = ride.to; ride = null; rebuild(); shake = quiet.matches ? 0 : 1; const S = map.stations[at]; pings.push({ x: S.x, y: S.stops[chosen(at)].y, c: ink(), t: now, big: true }); settle(); if (goal() > at) sync(); drive(); setTimeout(follow, 900); }

    // -------------------------------------------------------------- 房主这一页替大家推进不用选的那几步
    function drive() {
      const s = state();
      if (!s || !drives() || !host() || busy || !st.room.following) return;
      const showing = !el.hidden && !hiding() && (ride || view === "lot");
      if (s.phase === "choosing" && film(layerOf(s).kind) && asked !== s.round) { asked = s.round; const mark = s.round; setTimeout(() => { if (state()?.round === mark) send("resolve"); }, el.hidden ? 0 : 700); }
      if (s.phase !== "watching") return;
      const id = String(picked(s, s.level - 1));
      if (id === current()) {
        const p = st.playback;
        if (finished() && told !== s.round) { told = s.round; send("complete"); }
        else if (cue === s.round && tick() !== stale && p.entry !== from && p.loaded && !p.loading && p.ready !== false) { cue = ""; if (st.room.clock?.paused) roll(); }       // 换片后房间是停着的，房主这边出了画面就替大家按一次播放
      } else if (free() && !showing && asked !== s.round) start(s, id);
    }
    /** 放完了、有人站上去了、还没站到一起：从这时起数 20 秒。大家都看得到，数完由房主那边扳。窗口收着也照数。 */
    function count() {
      const s = state(), on = s?.phase === "choosing" && layerOf(s).kind === "fork" && free() && s.votes.some(Boolean), key = on ? s.round : "";
      if (key === waiting) return;
      waiting = key; clearTimeout(bell); due = on ? Date.now() + WAIT * 1000 : 0;
      if (on && host() && drives()) bell = setTimeout(() => { if (state()?.round === key && st.room.following) send("resolve"); }, WAIT * 1000);
    }
    /** 放映窗收着的时候图开了也没人看得见。 */
    const hiding = () => st.role === "player" && st.playerVisible === false;
    /** 片子放完就把图摊开，选好的一开场就收起来。手动打开的，片子还放着也不去关它。 */
    function follow() {
      const s = state(); if (!s || draft || !drives() || !st.room.following || hiding()) return;
      const turn = s.round + (free() ? "." : "");
      if (s.phase === "watching") { if (!el.hidden && String(picked(s, s.level - 1)) === current() && !free() && !ride && view !== "lot" && opened !== s.round) close(); return; }
      if (free() && s.phase !== "idle" && seen !== turn && !(s.phase === "choosing" && film(layerOf(s).kind) && !s.path.length)) { seen = turn; if (el.hidden) open(); }
    }

    // -------------------------------------------------------------- 开和关
    function open(by) {
      if (by === "hand") opened = state()?.round || "";
      if (!el.hidden) return paintHud();
      dusk(); el.hidden = false; now = performance.now() / 1000; last = 0;
      place(); prior ||= state(); at = -9; train.pts = null; lot = null; ride = null; riders.forEach(r => { r.state = "car"; r.spot = ""; });
      sync(); look(true); laid(); if (!raf) raf = requestAnimationFrame(frame);
    }
    function close() { if (el.hidden) return; if (draft && !live()) draft = null; el.hidden = true; opened = ""; mouse.line = null; cancelAnimationFrame(raf); raf = 0; Sound.close(); laid(); }
    function place() {
      if (el.hidden) return;
      box = area(); const style = `left:${round_(box.left)}px;top:${round_(box.top)}px;width:${round_(box.width)}px;height:${round_(box.height)}px`;
      if (el.dataset.at !== style) { el.dataset.at = style; el.style.cssText = style; laid(); }
      const k = min(global.devicePixelRatio || 1, 2, max(1, Math.sqrt(4.6e6 / max(1, box.width * box.height)))); if (W !== round_(box.width) || H !== round_(box.height) || dpr !== k) { dpr = k; W = round_(box.width); H = round_(box.height); footH = -1; cv.width = round_(W * dpr); cv.height = round_(H * dpr); el.classList.toggle("slim", W < 620 && H > W); el.classList.toggle("short", H < 440); look(true); }
    }
    const round_ = Math.round;
    /** 底栏多高。按钮换了、窗口变了才重新量。 */
    const foot_ = () => footH < 0 ? footH = $(".mt-foot").offsetHeight : footH;
    /** 镜头：把这一块摆进牌子和按钮之间空着的地方。 */
    function look(jump) {
      if (!map) return;
      const slim = W < 620 && H > W, short = H < 440, end = map.stations.at(-1), A = map.get(clamp(at, -1, map.stations.length - 1)), B = map.stations[at + 1], up = short ? 62 : slim ? 138 : 130;
      const fit = (x0, x1, y0, y1, top = up, low = max(short ? 66 : slim ? 118 : 104, foot_() && foot_() + (short ? 24 : 58))) => { const z = min(1.5, W / (x1 - x0), max(120, H - top - low) / (y1 - y0)); return [(x0 + x1) / 2, (y0 + y1) / 2 - (top - low) / 2 / z, z]; }, whole = (low, pad) => fit(-10, end.x + 290, map.top, map.low, up, pad ?? low);
      let c;
      if (view === "done") {                                 // 票根下面放得下就摆下面，放不下摆右边
        const t = $(".mt-ticket"), under = t.offsetHeight + 34, x1 = end.x + 290;
        c = slim || H - under - up > 170 ? whole(min(under, H - up - 120)) : fit(-10, -10 + (x1 + 10) * W / max(200, W - t.offsetWidth - 40), map.top, map.low, up, 40);
      }
      else if (view === "draft") { c = whole(short ? 118 : slim ? 150 : 170); if (slim) { const z = min(.62, max(c[2], (H - 290) / (map.low - map.top))), k = quiet.matches ? 0 : .5 - cos(now * .25) * .5; c = [lerp(W / 2 / z - 10, max(W / 2 / z - 10, end.x + 290 - W / 2 / z), k), c[1], z]; } }
      else if (far) c = whole(104);
      else if (ride?.go) { const p = along(train.pts, train.s); c = [p.x + (slim ? 0 : 60), lerp(430, p.y - 40, .75), min(W / (slim ? 460 : 1000), H / 560)]; }
      else if (B && (view === "choose" || view === "lot")) c = slim ? fit(B.x - 150, B.x + 236, B.stops[0].y - 176, B.stops.at(-1).y + 30) : fit(A.x - 130, B.x + 290, min(B.stops[0].y, A.stops[chosen(at)].y) - 176, max(B.stops.at(-1).y, A.stops[chosen(at)].y) + 34);
      else if (B && view === "blind" && !slim) { const y0 = A.stops[chosen(at)].y, y1 = B.stops[0].y; c = fit(A.x - 210, B.x + 420, min(y0, y1) - 196, max(y0, y1) + 60); }       // 车还停在上一站，一起拍进来
      else { const S = view === "blind" && B ? B : A, y = S.stops[S === A ? chosen(at) : 0].y; c = view === "rest" ? fit(S.x - (slim ? 60 : 260), S.x + (slim ? 330 : 690), y - 260, y + 60) : fit(S.x - (slim ? 130 : 430), S.x + (slim ? 250 : 470), y - 196, y + 60); }
      [cam.x, cam.y, cam.z].forEach((q, i) => { q.to = c[i]; if (jump || quiet.matches) q.set(c[i]); });
    }
    const scr = (x, y) => [W / 2 + (x - cam.x.x) * cam.z.x, H / 2 + (y - cam.y.x) * cam.z.x], world = (x, y) => [(x - W / 2) / cam.z.x + cam.x.x, (y - H / 2) / cam.z.x + cam.y.x];
    const unit = ([x, y]) => [clamp((x + 100) / (map.wide + 100)), clamp((y + 100) / 1100)].map(v => +v.toFixed(4)), back = ([x, y]) => [x * (map.wide + 100) - 100, y * 1100 - 100];

    // -------------------------------------------------------------- 牌子和按钮
    const btn = (op, text, cls = "", more = "") => `<button type="button" class="${cls}" data-act="metro-${op}"${more}>${text}</button>`, was = new WeakMap();
    /** 一样就不动；换了也把焦点还给同一个按钮。 */
    function put(node, html) {
      if (was.get(node) === html) return;
      const held = node.contains(document.activeElement) ? document.activeElement.dataset : null; was.set(node, html); node.innerHTML = html;
      if (held?.act) node.querySelector(`[data-act="${held.act}"]${held.id ? `[data-id="${held.id}"]` : ""}`)?.focus({ preventScroll: true });
    }
    /** 站台画在画布上，键盘和读屏够不着。这里给每个站台配一个看不见的按钮，位置跟着图走。 */
    function platforms(s) {
      const B = map?.stations[at + 1], names_ = v => v.map(n => s.seats.find(x => x.seat === n)?.name || "有人").join("、");
      put($(".mt-read"), view !== "choose" || !(B?.stops.length > 1) ? "" : B.stops.map((q, j) => `<button type="button" data-act="metro-pick" data-id="${j + 1}" aria-pressed="${s.picked === j + 1}"${s.me == null ? " disabled" : ""}>${esc(title(q.id))}，${s.votes[j] ? esc(names_(s.voters[j])) + "站在这儿" : "还没人"}</button>`).join(""));
    }
    function paintHud() {
      if (el.hidden) return;
      const s = state(), run = host(), me = s?.me != null, B = map?.stations[at + 1], kind = B?.kind; let small = "", big = "今晚专线", hint = "", foot = "", dim = false;
      el.classList.toggle("night", night); el.dataset.view = view;
      if (view === "draft") { small = "先摆给你自己看，发车才告诉大家"; hint = !draft.layers.some(l => l.kind === "fork") ? "都是同一部，按顺序一站站放。想投着选，让大家各加几部进来" : byPeople ? "每个路口，各人出自己片单里的下一部。谁的先后都不打乱" : "每个路口，几条线各出下一部。同一部剧的先后不打乱"; foot = `<div class="mt-set"><span>看几站${btn("less", "−", "", ' aria-label="少一站"')}<b>${draft.n}</b>${btn("more", "+", "", ' aria-label="多一站"')}</span>${btn("rest", "中场小憩", "", ` aria-pressed="${draft.rest}"`)}${btn("blind", "盲盒站", "", ` aria-pressed="${draft.blind}"`)}</div>${btn("start", "发车", "big")}`; }
      else if (view === "choose" && B) {
        const only = film(kind); small = at < 0 ? "准备发车" : film(map.stations[at].kind) || map.stations[at].kind === "fork" || map.stations[at].kind === "blind" ? (free() ? "刚看完 " : "正在看 ") + title(picked(s, at)) : "歇好了"; big = only ? "下一站" : "下一站去哪？"; hint = only ? "" : me ? "<b>点站台</b> 站过去　<b>按住画</b> 荧光笔　<b>右键</b> 提醒大家" : "你上车前就发车了，这一趟先看着";
        const n = s.votes.reduce((a, b) => a + b, 0); if (run && !only) foot = btn("resolve", n && s.votes.filter(Boolean).length > 1 ? "谁也不让？扳道岔" : "不等了，发车", "big", n ? "" : " disabled"); if (run && only && stuck === s.round) foot = btn("resolve", "发车", "big"); }
      else if (view === "lot") { small = "站的人越多，越容易扳到那边"; big = "谁也不让，扳道岔"; }
      else if (view === "blind") { small = `第 ${at + 2} 站`; big = "这站是盲盒"; hint = s.submitted ? "你的塞进去了，开了才知道抽中谁" : me ? "每人匿名塞一部，开了才知道是哪部" : "大家在匿名塞"; foot = (me && !s.submitted ? '<div class="mt-slot" data-form="blind"></div>' : "") + (run ? btn("resolve", s.pool ? `开盒（里面有 ${s.pool} 部）` : "还没人塞", "big", s.pool ? "" : " disabled") : `<p>盒子里有 ${s.pool} 部，等房主开</p>`); }
      else if (view === "rest") { const a = st.room.afterglow; small = `第 ${at + 1} 站`; big = "中场小憩"; hint = "说两句刚才那部，歇好了再走"; foot = (a?.phase === "open" && a.eligible && !a.submitted ? '<div class="mt-slot" data-form="talk"></div>' : a?.phase === "open" ? `<p>${a.count} / ${a.total} 人写好了，交齐就一起亮出来</p>` : "") + (run ? `<div class="mt-row">${a?.phase === "open" && a.count ? btn("reveal", "先亮出来", "big soft") : ""}${btn("complete", "歇好了，发车", "big")}</div>` : ""); }
      else if (view === "stop") { const id = String(picked(s, at)), on = id === current(); small = `第 ${at + 1} 站`; big = on ? free() ? "这站看完了" : "正在放" : free() ? "马上开场" : "排在下一位"; hint = esc(title(id)); dim = !on; const next = map.stations[at + 1]; if (run && on && !free() && next && next.kind !== "rest") foot = btn("complete", next.kind === "blind" ? "先塞盲盒" : film(next.kind) ? "定好下一部" : "先投下一站", "big soft"); if (run && on && free() && stuck === s.round) foot = btn("complete", next ? "去下一站" : "到终点", "big"); if (run && !on) foot = btn("play", "现在就放", "big"); }
      else if (view === "ride") { const S = map.stations[ride?.to ?? at]; small = `第 ${S.i + 1} 站`; big = S.kind === "rest" ? "去歇一会儿" : "发车了"; hint = S.kind === "rest" ? "" : esc(title(picked(s, S.i))); }
      else if (view === "done") { const seen_ = s.path.filter(p => p.selected != null); small = "到终点了"; big = `今晚坐了 ${seen_.length} 站`; }
      const wait = btn("close", icon("close", 17), "ico", ' title="收起来 (Esc)" aria-label="收起来"'), opts = (view === "draft" || view === "done" ? "" : btn("far", "看全图", "", ` aria-pressed="${far}"`)) + (mine ? btn("clear", "擦掉我画的") : "") + btn("night", icon(night ? "sun" : "moon", 17), "ico", ` title="${night ? "换成白天" : "换成夜间"}" aria-label="夜间" aria-pressed="${night}"`) + btn("sound", icon(Sound.on ? "sound" : "muted", 17), "ico", ` title="${Sound.on ? "关掉提示音" : "打开提示音"}" aria-label="提示音" aria-pressed="${Sound.on}"`) + (run && live() ? btn("cancel", sure ? "确定收班？" : "收班", sure ? "sure" : "") : "") + wait;
      for (const [q, v] of [["header small", small], ["header h2", big]]) { const n = $(q); if (n.textContent !== v) n.textContent = v; }
      put($("header p"), hint); put($(".mt-opts"), opts); put($(".mt-foot"), foot); platforms(s); $(".mt-dim").classList.toggle("on", dim); fill(); footH = -1;
      const f = $(".mt-film"), id = view === "stop" && dim ? String(picked(s, at)) : ""; if (f.dataset.id !== id) { f.dataset.id = id; f.classList.toggle("on", Boolean(id)); if (id) { f.firstChild.getContext("2d").drawImage(poster(title(id)), 0, 0, 480, 680); f.lastChild.textContent = title(id); } }
      const t = $(".mt-ticket"); t.classList.toggle("on", view === "done"); if (view === "done") ticket(t, s, run);
    }
    function ticket(t, s, run) {
      const gone = s.path.flatMap(p => p.skipped), row = p => { const S = map.stations[p.level - 1], j = max(0, S.stops.findIndex(x => String(x.id) === String(p.selected))), it = find(p.selected); return `<li style="--c:${tint(S.stops[j].lines[0])}"><span>${esc(title(p.selected))}</span><small>${it?.dur > 0 ? esc(time(it.dur)) : ""}</small></li>`; };
      put(t, `<h3>今晚的放映</h3><ol>${s.path.filter(p => p.selected != null).map(row).join("")}</ol>${gone.length ? `<p>没坐到的还在片单里：${gone.map(id => esc(split(title(id)).name + (split(title(id)).ep ? " " + split(title(id)).ep : ""))).join("、")}</p>` : ""}<div class="mt-row">${btn("copy", "复制这张票", "big")}${run ? btn("again", "再排一趟", "big soft") : ""}</div>`);
    }
    // 两张小表单整块重画时不换节点，打到一半的字不丢
    function fill() {
      const at_ = $(".mt-slot"); if (!at_ || at_.firstChild) return;
      if (at_.dataset.form === "blind") {
        if (!form) { form = document.createElement("form"); form.innerHTML = `<input name="url" type="${st.player?.capabilities?.share_text === true ? "text" : "url"}" inputmode="url" required spellcheck="false" autocomplete="off" aria-label="想看的视频链接" placeholder="匿名塞一部：B 站或 YouTube 链接"><button type="submit">塞进去</button><small role="status"></small>`; take = global.YqkLinks.accept(form.elements.url, { client, on: () => st.player?.capabilities?.share_text === true, say(text) { form.lastChild.textContent = text; } }); form.addEventListener("submit", async e => { e.preventDefault(); const got = await take(); if (got && await send("submit", { url: global.YqkBallot.tidy(got) })) form.reset(); }); }
        at_.append(form);
      } else {
        if (!talk) { talk = document.createElement("form"); talk.innerHTML = `<input name="text" maxlength="80" required autocomplete="off" aria-label="说一句刚才那部" placeholder="说一句刚才那部，亮出来之前别人看不到"><button type="submit">写好了</button><div role="group" aria-label="什么心情">${Object.entries(MOODS).map(([k, v]) => `<button type="button" data-mood="${k}" aria-pressed="${k === mood}">${v}</button>`).join("")}</div>`; talk.addEventListener("click", e => { const b = e.target.closest("[data-mood]"); if (!b) return; mood = b.dataset.mood; for (const o of talk.querySelectorAll("[data-mood]")) o.setAttribute("aria-pressed", String(o === b)); }); talk.addEventListener("submit", async e => { e.preventDefault(); const text = talk.elements.text.value.trim(), a = st.room.afterglow; if (!text || !a) return; try { await call("room.afterglow", { op: "submit", room_session: st.room.session, round: a.round, text, mood }); talk.reset(); } catch (err) { notify("warn", err?.message || "没有交上，请再试一次"); } }); }
        at_.append(talk);
      }
    }
    /** 短评亮出来了：取一次，谁写的从谁头上冒出来。 */
    async function hear() {
      const a = st.room.afterglow; if (a?.phase !== "revealed" || !a.eligible || cardRound === a.round || el.hidden || view !== "rest") return;
      cardRound = a.round; const mine = st.room.session;
      try { const got = await call("room.afterglow", { op: "get", room_session: mine }); if (st.room.session !== mine || got?.round !== a.round) return; cards = got.cards || []; cards.forEach((c, i) => setTimeout(() => { if (view !== "rest" || cardRound !== a.round) return; const r = riders.find(x => x.name === c.by); say(r, c.text, 60); if (r) act(r, FACE[c.mood] || "laugh", 3); Sound.pop(); }, i * 420)); } catch (_) { cardRound = ""; }
    }

    // -------------------------------------------------------------- 按钮
    const choose = j => { if (j && state()?.me != null && state().picked !== j) send("pick", { choice: j }); };
    async function press(op, id) {
      const s = state(); Sound.wake(); if (op !== "cancel") sure = false;
      if (op === "close") return close();
      if (op === "far") { far = !far; return paintHud(); }
      if (op === "night") { night = !night; try { localStorage.setItem(NIGHT, night ? "on" : "off"); } catch (_) { /* 只是记住习惯 */ } return paintHud(); }
      if (op === "sound") { Sound.on = !Sound.on; if (Sound.on) { Sound.wake(); Sound.ping(); } return paintHud(); }
      if (op === "open") { const how = !drives() && await reach(); if (how) { try { localStorage.setItem(CALL, JSON.stringify([Date.now(), "open"])); } catch (_) { /* 叫不到就在这边开 */ } return; } return s?.phase === "idle" ? plan() : open("hand"); }
      if (["less", "more", "rest", "blind"].includes(op) && draft) { if (op === "less" || op === "more") draft.n = clamp(draft.n + (op === "more" ? 1 : -1), 2, 10); else draft[op] = !draft[op]; return remake(); }
      if (op === "again") { if (await send("cancel")) plan(); return; }
      if (op === "start" && draft) { const layers = draft.layers; if (await send("start", { layers })) { draft = null; sync(); } return; }
      if (op === "clear") { strokes = strokes.filter(l => l.seat !== s?.me); return void call("room.coop", { op, room_session: st.room.session, round: s.round }).catch(() => {}); }
      if (op === "cancel") { if (!sure) { sure = true; return paintHud(); } sure = false; if (await send("cancel")) close(); return; }
      if (op === "play") return start(s, String(picked(s, s.level - 1)));
      if (op === "reveal") return void call("room.afterglow", { op, room_session: st.room.session, round: st.room.afterglow?.round }).catch(complain);
      if (op === "copy") { try { const got = await call("room.coop", { op: "report", room_session: st.room.session }); await client.request("window.copy_text", { text: String(got?.markdown || "") }); notify("ok", "这张票已复制，去聊天窗口粘贴就行"); } catch (err) { notify("warn", err?.message || "没能复制"); } return; }
      if (op === "pick") return choose(Number(id));
      if (op === "resolve" || op === "complete") send(op);
    }
    /** 房主先摆一条给自己看。 */
    function plan() {
      arriveRoom();
      const fresh = items().filter(it => !it.played && String(it.id) !== current()), on = find(current());
      if (fresh.length < 2) return notify("info", `房间片单里没看过的满 2 部就能发车，再加 ${2 - fresh.length} 部`, { act: "drawer-url", label: "去加片" });
      draft = { n: clamp(fresh.length + (on ? 1 : 0), 2, 5), rest: true, blind: false, layers: [] }; remake(); open("hand");
    }
    function remake() { const fresh = items().filter(it => !it.played && String(it.id) !== current()).map(it => ({ id: Number(it.id), by: it.by || "", show: series(label(it)) })), on = find(current()); draft.layers = sketch(fresh, on && !free() ? Number(on.id) : null, draft); draft.n = draft.layers.filter(l => l.kind !== "rest" && l.kind !== "blind").length; at = -1; train.pts = null; rebuild(); park(-1); people(); if (!el.hidden) { enter("draft"); look(); } }

    // -------------------------------------------------------------- 每一帧
    function update(dt) {
      const s = state();
      if (view === "choose" && s?.phase === "choosing" && layerOf(s).kind === "fork") {
        const n = s.votes, sum = n.reduce((a, b) => a + b, 0), left = due ? max(0, (due - Date.now()) / 1000) : 0, c = $(".mt-clock"), span = n.map((_, i) => n.length > 1 ? (i / (n.length - 1) - .5) * 2 : 0); lever.to = sum ? n.reduce((a, v, i) => a + v * span[i], 0) / sum : 0;
        c.classList.toggle("on", left > 0); if (left > 0) { const v = String(Math.ceil(left)); if (c.firstChild.textContent !== v) c.firstChild.textContent = v; }
      } else $(".mt-clock").classList.remove("on");
      if (view === "lot" && lot) { const ms = (now - lot.t - .4) * 1000; if (ms >= 0) { const d = drawAt(lot, quiet.matches ? 1e9 : ms), n = lot.weights.length; lot.at = d.at; if (d.step !== lot.seen) { lot.seen = d.step; lever.to = n > 1 ? (d.at / (n - 1) - .5) * 2 : 0; Sound.tick(d.step / max(1, lot.steps)); } if (ms > lot.duration_ms + 450) { const w = lot.winner - 1; riders.forEach(r => act(r, lot.voters[w]?.includes(r.seat) ? "laugh" : "cry", .8)); depart(at + 1); } } }
      if (ride && now > ride.t) { if (!ride.go) { ride.go = true; train.pts = ride.pts; train.s = ride.a; Sound.go(); } const k = quiet.matches ? 1 : clamp((now - ride.t) / ride.ms); train.s = lerp(ride.a, ride.b, ease(k)); if (k >= 1) arrive(); }
      look(); for (const q of [cam.x, cam.y, cam.z, lever]) q.step(dt); shake *= exp(-dt * 7);
      for (const r of riders) {
        r.sq.step(dt); if (r.act && now > r.actEnd) r.act = ""; const p = perch(r), key = p?.key || "";
        if (r.state !== "hop" && key !== (r.spot || "")) hopTo(r, p, key);
        if (r.state === "stand" && p) { r.x = p.x; r.y = p.y; } else if (r.hop && p) r.hop.to = p;
        if (r.state === "hop") { const h = r.hop, k = clamp((now - h.t) / h.ms), b = h.to || seat(r); r.x = lerp(h.x, b.x, k); r.y = lerp(h.y, b.y, k) - sin(k * PI) * (60 + hypot(b.x - h.x, b.y - h.y) * .22); r.dir = b.x < h.x ? -1 : 1; if (k >= 1) { r.state = h.to ? "stand" : "car"; r.sq.v = -5; r.x = b.x; r.y = b.y; r.hop = null; } }
      }
      const lvl = goal();
      for (const q of map.rails) {
        const S = map.stations[q.i + 1], one = S.stops.length === 1, past = !draft && q.i + 1 <= max(at, ride ? ride.to : -9); let w = 11, a = 1;
        if (past) a = one || hit(q.i + 1) === q.to ? 1 : .2;
        else if (q.i === at && !one && (view === "choose" || view === "lot")) { const v = (lot ? lot.voters : s.voters)[q.to]?.length || 0; w = 11 + v * 6 / S.stops[q.to].lines.length; if (view === "lot") a = lot.at === q.to ? 1 : .3; }
        else if (!draft && q.i >= lvl) a = .55;
        q.w.to = w; q.a.to = a; q.w.step(dt); q.a.step(dt);
      }
      strokes = strokes.filter(l => l === mouse.line || l.pts.length && now - l.pts.at(-1)[2] < 8); pings = pings.filter(p => now - p.t < 1.5); notes = notes.filter(n => now - n.t < 1.5);
      if (buffer.length > 1 && now - sentAt > .115) flush();
      for (const b of $(".mt-read").children) {                // 替身跟着图走
        const S = map.stations[at + 1], q = S?.stops[b.dataset.id - 1]; if (!q) break; const [x, y] = scr(S.x - 14, q.y - 170), to = `translate(${round_(x)}px,${round_(y)}px)`, size = `${round_(104 * cam.z.x)}px`;
        if (b.style.transform !== to) b.style.transform = to; if (b.style.width !== size) { b.style.width = size; b.style.height = `${round_(144 * cam.z.x)}px`; }
      }
      const drawn = strokes.some(l => l.seat === s?.me); if (drawn !== mine) { mine = drawn; paintHud(); }
    }
    function frame(ms) { raf = requestAnimationFrame(frame); const t = ms / 1000; if (last && t - last < .0125) return; const dt = clamp(t - (last || t - .016), .001, .034); last = t; now += dt; if (!map) return; place(); update(dt); if (map) render(); }

    // -------------------------------------------------------------- 画
    const ink = () => night ? "#f4f3ee" : "#14161c", paper = () => night ? "#101218" : "#f5f2ea", soft = () => night ? "#8f95a3" : "#6f7480", tones = () => night ? { water: "#151d2b", park: "#141d1a", road: "#191c25" } : { water: "#dbe8f1", park: "#e2ecd9", road: "#ece8dd" };
    function backdrop() {
      const c = tones(), w = map.wide; g.fillStyle = c.park; for (let i = 0, x = -200; x < w + 400; i++, x += 520) { g.beginPath(); g.roundRect(x + i % 3 * 90, i % 2 ? 20 : 600, 280 + i % 3 * 40, 190 + i % 2 * 50, 56); g.fill(); }
      g.strokeStyle = c.water; g.lineWidth = 118; g.lineCap = "round"; g.beginPath(); g.moveTo(-700, 860); for (let x = -700, up = true; x < w + 900; x += 1100, up = !up) g.bezierCurveTo(x + 420, up ? 960 : 90, x + 640, up ? 330 : 800, x + 1100, up ? 190 : 860); g.stroke();
      g.strokeStyle = c.road; g.lineWidth = 7; g.beginPath(); for (let x = -900; x < w + 1100; x += 190) { g.moveTo(x, -1580); g.lineTo(x + 163, 2920); } for (let y = -1610; y < 2920; y += 170) { g.moveTo(-1100, y + 40); g.lineTo(w + 1300, y - 70); } g.stroke();
    }
    const trace = pts => { g.beginPath(); pts.forEach((p, i) => i ? g.lineTo(p.x, p.y) : g.moveTo(p.x, p.y)); g.stroke(); };
    function render() {
      const z = cam.z.x, sx = shake > .02 ? sin(now * 60) * shake * 4 : 0; g.setTransform(dpr, 0, 0, dpr, 0, 0); g.fillStyle = paper(); g.fillRect(0, 0, W, H);
      g.setTransform(dpr * z, 0, 0, dpr * z, dpr * (W / 2 - cam.x.x * z + sx), dpr * (H / 2 - cam.y.x * z)); backdrop(); g.lineCap = g.lineJoin = "round";
      for (const q of map.rails) { if (q.was && now - q.t > .45) q.was = null; q.now = q.was ? blend(q.was, q.pts, ease((now - q.t) / .45)) : q.pts; g.strokeStyle = paper(); g.lineWidth = q.w.x + 5; trace(q.now); }
      for (const q of [...map.rails].sort((a, b) => a.a.x - b.a.x)) { g.strokeStyle = night ? "#2b2f3b" : "#d3cdbf"; g.lineWidth = q.w.x; trace(q.now); g.globalAlpha = clamp((q.a.x - .2) / .8); g.strokeStyle = tint(q.k); trace(q.now); g.globalAlpha = 1; }
      const fork = map.stations[at + 1]?.stops.length > 1 && (view === "choose" || view === "lot");
      if (fork && !quiet.matches) for (const q of map.rails) if (q.i === at && !q.was) { g.fillStyle = "#fff"; for (let d = (now * 150 + q.k * 20) % 74; d < q.pts.at(-1).s; d += 74) { const p = along(q.pts, d); g.globalAlpha = view === "lot" && lot.at !== q.to ? .13 : .85; g.beginPath(); g.arc(p.x, p.y, 2.7, 0, 7); g.fill(); } g.globalAlpha = 1; }
      depot(); for (const S of map.stations) S.stops.forEach((q, j) => station(S, q, j));
      if (fork) switcher(); cars(); ink_();
      for (const p of pings) { const t = (now - p.t) / 1.5; for (const d of [0, .22]) { const q = clamp((t - d) / (1 - d)); if (!q) continue; g.globalAlpha = (1 - q) * .9; g.strokeStyle = p.c; g.lineWidth = (p.big ? 9 : 6) * (1 - q) + 1; g.beginPath(); g.arc(p.x, p.y, 16 + out(q) * (p.big ? 150 : 90), 0, 7); g.stroke(); } } g.globalAlpha = 1;
      g.setTransform(dpr, 0, 0, dpr, 0, 0); figures();
      for (const n of notes) { const t = (now - n.t) / 1.5; g.globalAlpha = clamp((1 - t) * 4); g.font = `900 ${round_(clamp(W * .05, 30, 78))}px ${FONT}`; g.textAlign = "center"; g.lineJoin = "round"; g.lineWidth = 14; g.strokeStyle = paper(); const y = H * .3 - out(t * 5) * 14; g.strokeText(n.text, W / 2, y); g.fillStyle = ink(); g.fillText(n.text, W / 2, y); } g.globalAlpha = 1;
    }
    /** 荧光笔：底下一层透的，上面一根实的。 */
    function ink_() { for (const l of strokes) { if (l.pts.length < 2) continue; const f = clamp((8 - (now - l.pts.at(-1)[2])) / 2.2); for (const [w, a, mode] of [[17, .3, night ? "screen" : "multiply"], [5, .95, "source-over"]]) { g.globalCompositeOperation = mode; g.globalAlpha = a * f; g.strokeStyle = l.c; g.lineWidth = w; g.beginPath(); l.pts.forEach(([x, y], i) => { const n = l.pts[i + 1]; if (!i) g.moveTo(x, y); else if (n) g.quadraticCurveTo(x, y, (x + n[0]) / 2, (y + n[1]) / 2); else g.lineTo(x, y); }); g.stroke(); } } g.globalAlpha = 1; g.globalCompositeOperation = "source-over"; }
    /** 拉远了字就小得看不清，跟着放大一些；再远（小面板里看全图）就只画线和站，不写字。aim 按镜头要去的远近算，折行和省略用它，路上不会一会儿一行一会儿两行。 */
    const larger = z => clamp(.6 / z, 1, 1.6), mag = () => larger(cam.z.x), aim = () => larger(cam.z.to), bare = () => cam.z.to < .2, tiny = () => `500 ${aim() > 1.2 ? 16 : 13.5}px ${FONT}`;
    const word = (a, b, x, y) => { if (bare()) return; g.save(); g.translate(x, y); g.scale(mag(), mag()); g.textAlign = "left"; g.fillStyle = ink(); g.font = `900 21px ${FONT}`; g.fillText(a, 0, 0); g.fillStyle = soft(); g.font = tiny(); g.fillText(b, 0, 22); g.restore(); };
    function clip(text, room) { if (g.measureText(text).width <= room) return text; let s = [...text]; while (s.length > 1 && g.measureText(s.join("") + "…").width > room) s.pop(); return s.join("") + "…"; }
    /** 片名：略长就缩一点字放一行，再长才折成两行。英文尽量不从词中间断开，也别只剩一两个字挂在第二行。返回字号和各行。 */
    function lay(text, room) {
      const width = t => g.measureText(t).width; g.font = `900 21px ${FONT}`; const w = width(text);
      if (w <= room * (/[\s\u2e80-\uffff]/.test(text) ? 1.3 : 1.9)) return [min(21, 21 * room / w), text];       // 单个英文词宁可再小一点，不拆成两截
      const all = [...text], cut = (a, b) => all.slice(a, b).join("").trim(); let n = 1; while (width(cut(0, n + 1)) <= room) n++;
      const gap = all.lastIndexOf(" ", n); if (gap > n / 2) n = gap; else if (all.length - n < 3) n = Math.ceil(all.length / 2);
      return [21, cut(0, n), clip(cut(n), room)];
    }
    /** 站台：一条线是圆，几条线并着走就是长条。 */
    function platform(lines, r = 15) { g.lineWidth = 6; g.beginPath(); if (lines > 1) { const h = (lines - 1) * GAP + 30; g.roundRect(-15, -h / 2, 30, h, 15); } else g.arc(0, 0, r, 0, 7); g.fill(); g.stroke(); }
    /** 始发站，挂着每个人的线牌。 */
    function depot() {
      const S = map.start, n = map.count; g.save(); g.translate(S.x, 450); g.fillStyle = paper(); g.strokeStyle = ink(); platform(n); if (bare()) return g.restore(); g.textAlign = "center"; g.fillStyle = soft(); g.font = `700 ${14 * mag()}px ${FONT}`; g.fillText("始发", 0, 26 + 14 * mag() + (n - 1) * GAP / 2);
      const named = map.tones.flatMap((who, k) => who ? [[who, k]] : []), m = min(mag(), max(1, 5 / named.length)); g.font = `700 ${aim() > 1.2 ? 15 : 13}px ${FONT}`; g.textAlign = "left";
      named.forEach(([who, k], i) => { const text = clip(byPeople ? who + "的线" : who, 150); g.save(); g.translate(-16, -40 - 12.5 * m - (n - 1) * GAP / 2 - (named.length - 1 - i) * 31 * m); g.scale(m, m); g.fillStyle = tint(k); g.beginPath(); g.roundRect(0, -12.5, g.measureText(text).width + 24, 25, 12.5); g.fill(); g.fillStyle = "#fff"; g.fillText(text, 12, 5); g.restore(); });
      g.restore();
    }
    function station(S, q, j) {
      const s = state(), many = S.stops.length > 1, past = !draft && S.i <= max(at, ride ? ride.to : -9), lost = many && past && hit(S.i) !== j, on = many && S.i === at + 1 && (view === "choose" || view === "lot"), hot = on && view === "choose" && s.me != null && mouse.seen && over() === j, col = tint(q.lines[0]), votes = on ? (lot ? lot.voters : s.voters)[j]?.length || 0 : 0;
      g.save(); g.translate(S.x, q.y); g.globalAlpha = lost ? .45 : 1; g.fillStyle = paper(); g.strokeStyle = lost ? "#b9b3a5" : ink(); platform(q.out.length, hot ? 19 : 15);
      const lift = (q.out.length - 1) * GAP / 2, id = S.kind === "blind" ? draft ? null : picked(s, S.i) : q.id, turning = S.kind === "blind" && now - flip < .3;
      if (id != null && !turning && !(S.kind === "blind" && ride?.to === S.i && now - flip < .3)) {
        const cw = 96, ch = 136, up = (hot ? 7 : 0) + (lot && on && lot.at === j ? 10 : 0), top = -(ch + 30 + up + lift), it = find(id), { name, ep, part } = split(title(id)); g.save(); g.translate(-10, top); g.shadowColor = "rgba(14,16,24,.32)"; g.shadowBlur = (16 + up) * dpr * cam.z.x; g.shadowOffsetY = (9 + up * .6) * dpr * cam.z.x; g.fillStyle = col; g.beginPath(); g.roundRect(0, 0, cw, ch, 12); g.fill(); g.shadowColor = "transparent"; g.clip(); g.imageSmoothingEnabled = true; g.imageSmoothingQuality = "high"; g.drawImage(poster(title(id)), 0, 0, cw, ch); g.restore();
        if (on && (votes || lot && lot.at === j)) { g.strokeStyle = col; g.lineWidth = 5; g.beginPath(); g.roundRect(-15, top - 5, cw + 10, ch + 10, 16); g.stroke(); }
        if (!bare()) {
          const room = (many ? 168 : map.stations[S.i + 1]?.stops.length > 1 ? 140 : 196) / aim(), about = [ep && (part ? "P" + ep : `第 ${ep} 话`), it?.dur > 0 && time(it.dur)].filter(Boolean), who = owner(id); let y = 22; g.save(); g.translate(cw + 4, top + 4); g.scale(mag(), mag()); g.textAlign = "left"; g.fillStyle = ink(); const [size, ...lines] = lay(name, room); g.font = `900 ${size}px ${FONT}`; for (const line of lines) { g.fillText(line, 0, y); y += 25; } g.fillStyle = soft(); g.font = tiny(); y -= 3;
          const fits = about.join(" · "); if (fits) { g.fillText(g.measureText(fits).width <= room ? fits : about[0], 0, y); y += 20; } if (who && !(lot && on) && aim() < 1.2 && (many && byPeople || S.kind === "blind")) g.fillText(S.kind === "blind" ? "盲盒开出来的" : clip(who + "想看", room), 0, y); g.restore();       // 是谁的看线的颜色也知道，小得看不清就不写
        }
        if (lot && on && lot.weights[j]) { g.fillStyle = lot.at === j ? col : ink(); g.textAlign = "left"; g.font = `700 40px ${NUM}`; g.fillText(round_(lot.weights[j] / lot.weights.reduce((a, b) => a + b, 0) * 100) + "%", cw + 4, top + 120); }
      } else if (S.kind === "blind") { g.save(); g.translate(0, -92 - lift); g.scale(turning ? cos(clamp((now - flip) / .3) * PI / 2) : 1, 1); g.fillStyle = ink(); g.beginPath(); g.arc(0, 0, 40, 0, 7); g.fill(); g.fillStyle = paper(); g.font = `900 46px ${FONT}`; g.textAlign = "center"; g.fillText("?", 0, 17); g.restore(); word("盲盒", !draft && s.phase === "choosing" && s.level === S.i + 1 ? `里面有 ${s.pool} 部` : "到了再塞", 56, -96 - lift); }
      else if (S.kind === "rest") { g.save(); g.translate(0, -92 - lift); g.fillStyle = "#ffc53d"; g.beginPath(); g.arc(0, 0, 40, 0, 7); g.fill(); g.strokeStyle = "#14161c"; g.lineWidth = 5; g.beginPath(); g.moveTo(-16, -6); g.lineTo(-16, 6); g.arc(-4, 6, 12, PI, 0, true); g.lineTo(8, -6); g.closePath(); g.stroke(); g.beginPath(); g.arc(11, 1, 6.5, -1.3, 1.5); g.stroke(); const w = quiet.matches ? 0 : sin(now * 3) * 2; g.beginPath(); g.moveTo(-9, -14); g.quadraticCurveTo(-9 + w, -18, -9, -22); g.moveTo(1, -14); g.quadraticCurveTo(1 - w, -18, 1, -22); g.stroke(); g.restore(); if (view !== "rest" || S.i !== at) word("中场小憩", "聊两句", 56, -96 - lift); }
      if (S.i === map.stations.length - 1 && !bare()) { g.save(); g.translate(28, 0); g.scale(mag(), mag()); g.fillStyle = ink(); g.beginPath(); g.roundRect(0, -14, 56, 28, 14); g.fill(); g.fillStyle = paper(); g.font = `700 14px ${FONT}`; g.textAlign = "center"; g.fillText("终点", 28, 5); g.restore(); }
      g.restore();
    }
    /** 道岔：站的人多，扳杆就往那边歪。 */
    function switcher() { const B = map.stations[at + 1], A = map.get(at), y = A.stops[chosen(at)].y, x = A.x + (A.stops.length > 1 ? 150 : 104); g.save(); g.translate(x, y); g.fillStyle = paper(); g.strokeStyle = ink(); g.lineWidth = 6; g.beginPath(); g.arc(0, 0, 31, 0, 7); g.fill(); g.stroke(); g.rotate(lever.x * .72); g.lineWidth = 10; g.fillStyle = g.strokeStyle = lot?.at != null ? tint(B.stops[lot.at].lines[0]) : ink(); g.beginPath(); g.moveTo(-11, 0); g.lineTo(44, 0); g.stroke(); g.beginPath(); g.moveTo(58, 0); g.lineTo(38, -13); g.lineTo(38, 13); g.closePath(); g.fill(); g.restore(); }
    function cars() {
      for (const r of [...riders].reverse()) {
        const c = along(train.pts, train.s - r.i * CAR), front = !r.i, s = r.pic; g.save(); g.translate(c.x, c.y); g.rotate(c.a); g.translate(0, -15); g.shadowColor = "rgba(14,16,24,.28)"; g.shadowBlur = 12 * dpr * cam.z.x; g.shadowOffsetY = 6 * dpr * cam.z.x; g.fillStyle = r.color; g.beginPath(); g.roundRect(-34, -25, 68, 46, front ? [14, 25, 16, 14] : 14); g.fill(); g.shadowColor = "transparent"; g.fillStyle = "rgba(255,255,255,.92)"; g.fillRect(-34, 10, 68, 5); g.fillStyle = r.state === "car" ? night ? "#1a1d27" : "#eaf4fb" : "rgba(255,255,255,.5)"; g.beginPath(); g.roundRect(-25, -19, front ? 46 : 50, 25, 9); g.fill();
        if (r.state === "car") { const i = global.YqkSprites.cell(s, 0), k = 50 / s.w; g.clip(); g.imageSmoothingEnabled = false; g.drawImage(s.img, i % 3 * s.w, floor(i / 3) * s.h, s.w, s.h, -26, -25 + (ride?.go ? sin(now * 22 + r.i) * .8 : 0), s.w * k, s.h * k); }
        g.restore();
      }
    }
    let said = [];
    function figures() {
      const talks = [], S = view === "rest" ? map.stations[at] : null, z = cam.z.x; said = [];
      if (S) { const [x, y] = scr(S.x - 44, S.stops[chosen(at)].y - 136 - (map.count - 1) * GAP / 2); said.push([x, y, 88 * z, 88 * z]); }       // 气泡让开咖啡图标
      for (const r of riders) {
        const top = r.state === "car" ? seat(r) : r, [x, y] = scr(top.x, top.y), want = cam.z.x * 1.55 * dpr * 48 / r.pic.h, k = (view === "done" ? max(1, round_(.9 * dpr)) : want < 1 ? max(.6, want) : round_(want)) / dpr;
        if (r.state !== "car") { const hop = r.state === "hop"; if (!hop) { g.fillStyle = "rgba(14,16,24,.2)"; g.beginPath(); g.ellipse(x, y, 12 * k, 3 * k, 0, 0, 7); g.fill(); } doll(g, r.pic, hop ? r.dir < 0 ? "left" : "right" : r.act || "front", hop || r.act ? [0, 1, 2, 1][floor(now * 8) % 4] : 1, x, y, k, 2 - r.sq.x, r.sq.x); }
        const foot = y - (r.state === "car" ? 34 * cam.z.x : r.pic.h * k);
        if (now < r.sayEnd) talks.push([r, x, foot]); else if (r.state === "stand") { g.font = `500 12px ${FONT}`; g.textAlign = "center"; g.fillStyle = r.color; g.fillText(r.name, x, foot - 6); }
      }
      for (const draw of talks.map(t => bubble(...t))) draw();       // 杆子先画完，再画气泡，谁的话都不会被别人的杆子划过去
    }
    function bubble(r, x, y) { g.font = `500 13px ${FONT}`; const lines = [], all = [...r.say]; let line = ""; for (const c of all) { if (g.measureText(line + c).width > 190) { lines.push(line); line = ""; } line += c; } lines.push(line); const w = max(...lines.map(l => g.measureText(l).width)) + 24, h = lines.length * 18 + 10, left_ = clamp(x - w / 2, 6, W - w - 6), foot = y;
      for (let n = 0; n < 9 && said.some(b => left_ < b[0] + b[2] + 6 && left_ + w > b[0] - 6 && y - h < b[1] + b[3] && y > b[1] - 6); n++) y -= 14;       // 和旁边的话压着就往上让
      said.push([left_, y - h - 2, w, h]); g.fillStyle = r.color; if (foot - y > 4) g.fillRect(clamp(x, left_ + 14, left_ + w - 14) - 1.5, y - 4, 3, foot - y + 2);
      return () => { g.font = `500 13px ${FONT}`; g.fillStyle = r.color; g.beginPath(); g.roundRect(left_, y - h - 2, w, h, 14); g.fill(); g.fillStyle = "#fff"; g.textAlign = "center"; lines.forEach((l, i) => g.fillText(l, left_ + w / 2, y - h + 15 + i * 18)); }; }

    // -------------------------------------------------------------- 鼠标：点是站过去，按住是画，右键是提醒
    const pos = e => { const b = cv.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; };
    const over = () => { const S = map?.stations[at + 1]; if (!S || S.stops.length < 2 || view !== "choose") return -1; const [x, y] = world(mouse.x, mouse.y); return S.stops.findIndex(q => x > S.x - 170 && x < S.x + 260 && y > q.y - 186 && y < q.y + 26); };
    const drawing = () => live() && state().me != null && view !== "done";
    function flush() { const s = state(); if (buffer.length < 2 || !s) return; const pts = buffer.slice(0, 24); buffer = buffer.length > 24 ? buffer.slice(23) : [pts.at(-1)]; sentAt = now; call("room.coop", { op: "stroke", room_session: st.room.session, round: s.round, points: pts }).catch(() => { /* 画慢一点就好，不补发 */ }); }
    cv.addEventListener("pointerdown", e => { Sound.wake(); if (e.button) return; cv.setPointerCapture(e.pointerId); [mouse.x, mouse.y] = pos(e); mouse.down = mouse.seen = true; mouse.moved = 0; });
    cv.addEventListener("pointermove", e => { const [x, y] = pos(e); mouse.moved += hypot(x - mouse.x, y - mouse.y); mouse.x = x; mouse.y = y; mouse.seen = true; const s = state(); cv.style.cursor = s?.me != null && !mouse.line && over() >= 0 ? "pointer" : ""; if (!mouse.down || mouse.moved < 7 || !drawing()) return; const p = world(x, y); if (!mouse.line) { mouse.line = { c: COLORS[(s.me - 1) % 8], seat: s.me, pts: [] }; strokes.push(mouse.line); buffer = []; } mouse.line.pts.push([...p, now]); const u = unit(p), l = buffer.at(-1); if (!l || abs(l[0] - u[0]) + abs(l[1] - u[1]) > .0012) buffer.push(u); });
    const lift = () => { if (!mouse.down) return; mouse.down = false; if (mouse.line) { flush(); buffer = []; mouse.line = null; return; } choose(over() + 1); };
    cv.addEventListener("pointerup", lift); cv.addEventListener("pointercancel", lift); cv.addEventListener("pointerleave", () => { if (!mouse.down) mouse.seen = false; });
    cv.addEventListener("contextmenu", e => { e.preventDefault(); [mouse.x, mouse.y] = pos(e); if (!drawing()) return; const [x, y] = world(mouse.x, mouse.y); let best = null; for (const S of map.stations) S.stops.forEach((q, j) => { const d = hypot(S.x - x, q.y - 50 - y); if (d < 190 && (!best || d < best.d)) best = { d, S, j }; }); if (best) call("room.coop", { op: "ping", room_session: st.room.session, round: state().round, level: best.S.i + 1, choice: best.j + 1 }).catch(() => { /* 点太快了，不补发 */ }); });
    el.addEventListener("keydown", e => { if (e.key === "Escape" || !e.target.matches("input")) return; e.stopPropagation(); });
    /** 别人的笔迹和提醒。自己画的已经在画了，回声不要。 */
    function signal(d) {
      const s = state(); if (!s || !map || el.hidden || d?.room_session !== st.room.session || d.round !== s.round) return;
      const c = COLORS[d.color % 8], r = riders.find(x => x.seat === d.seat);
      if (d.op === "clear") strokes = strokes.filter(l => l.seat !== d.seat);
      else if (d.op === "ping") { const S = map.stations[d.level - 1], q = S?.stops[d.choice - 1]; if (q) { pings.push({ x: S.x, y: q.y, c, t: now }); Sound.ping(); if (r && !r.me) say(r, "看这里！", 1.3); } }
      else if (d.op === "stroke" && d.seat !== s.me) { const pts = d.points.map(p => [...back(p), now]), was = strokes.findLast(l => l.seat === d.seat), end = was?.pts.at(-1); if (end && now - end[2] < .5 && hypot(end[0] - pts[0][0], end[1] - pts[0][1]) < 6) was.pts.push(...pts.slice(1)); else strokes.push({ c, seat: d.seat, pts }); }
    }

    const size = new ResizeObserver(() => place()); size.observe(shell);
    const heardCall = e => { if (e.key !== CALL || !e.newValue || !drives()) return; try { if (Date.now() - JSON.parse(e.newValue)[0] < 5000) press("open"); } catch (_) { /* 不认识就算了 */ } };
    global.addEventListener("storage", heardCall);
    const saying = s => { const l = layerOf(s); return s.phase === "finished" ? "到终点了" : s.phase === "resting" ? "中场小憩" : s.phase === "watching" ? "正在看这一站" : l.kind === "fork" ? "在选下一站" : l.kind === "blind" ? "等着开盲盒" : "马上发车"; };
    /** 入口。没发车时只有房主有，走起来人人都看得到走到哪。wide 是成员下面那一整条，带着站点；不带的是片单上面的小按钮。 */
    function strip(wide) {
      const s = state(), idle = s?.phase === "idle"; if (!s || idle && !host()) return "";
      const tip = idle ? "把今晚要看的排成一张线路图，每个路口大家一起选" : "打开线路图";
      if (!wide) return `<button type="button" class="yqk-btn sm ${idle ? "quiet" : "lit"}" data-act="metro-open" title="${tip}">${icon("metro", 14)}${idle ? "今晚专线" : `专线 ${s.level} / ${s.layers.length}`}</button>`;
      const dots = idle ? "" : `<span class="mt-dots" aria-label="第 ${s.level} 站，共 ${s.layers.length} 站">${s.layers.map((_, i) => `<i class="${s.phase === "finished" || i < s.level - 1 ? "past" : i === s.level - 1 ? "now" : ""}"></i>`).join("")}</span>`;
      return `<button type="button" class="mt-strip${idle ? "" : " on"}" data-act="metro-open" title="${tip}">${icon("metro", 16)}<b>今晚专线</b>${dots}<small>${idle ? "一站一站，大家一起选" : saying(s)}</small></button>`;
    }
    return { press, close, place, signal, strip, live, get visible() { return !el.hidden; }, get working() { return Boolean(draft) || !el.hidden; },
      /** 散场小票上带的一句。 */
      tonight() { const s = state(), all = s?.layers.filter(l => l.kind !== "rest").length, n = s?.path.filter(p => p.selected != null).length; return !n || !live() && s.phase !== "finished" ? "" : n < all ? `今晚第 ${n} 部，还有 ${all - n} 部` : `今晚 ${n} 部都看完了`; },
      /** 房间、片单或者播放有变化时叫一声。 */
      changed() { arriveRoom(); aired(); for (const f of [...waits]) f(); if (!can()) { if (!el.hidden) close(); return; } if (!el.hidden || draft) sync(); count(); drive(); follow(); hear(); paintHud(); },
      destroy() { clearTimeout(bell); size.disconnect(); global.removeEventListener("storage", heardCall); cancelAnimationFrame(raf); Sound.close(); el.remove(); } };
  }
  global.YqkMetro = { create, sketch, chart };
})(window);
