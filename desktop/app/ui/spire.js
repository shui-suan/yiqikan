/* 放映路线：片单的另一种排法。没看过的几部排成三到五站，有的二选一，有的开盲盒，就画在片单原来那一组里，条目还是那些条目。
 * 点下一站就接着放；片子放完，下一站的选项直接摆到画面上。房间里由房主开始和拍板，岔路大家投。
 * 走到哪、几票、抽中谁都由后端说了算，这里只画图和发话。
 */
(function (global) {
  "use strict";
  const MIN = 3, QUICK = 6, POOL = 12, WAIT = 8;             // 最少几部；替人排的最多六部；盲盒最多十二部；设了连播时等几秒自己选
  const KIND = { watch: "一部", fork: "二选一", blind: "盲盒" }, PRIZE = { watch: "star", fork: "compass", blind: "moon" };
  const mix = list => { const out = [...list]; for (let i = out.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [out[i], out[j]] = [out[j], out[i]]; } return out; };

  // 走过的那站盖一枚像素小章，11×11，一个字母一种颜色，点是空的
  const ART = {
    star: [".....a.....", "....aba....", "....aba....", "aaaabbbaaaa", "abbbbcbbbba", ".abbbbbbba.", "..abbbbba..", "..abbabba..", ".abba.abba.", ".aa.....aa.", "..........."],
    compass: ["...aaaaa...", ".aabbcbbaa.", ".abbbcbbba.", "abbbccbbbba", "abbbcccbbba", "abbbbdbbbba", "abbbdddbbba", "abbbbddbbba", ".abbbdbbba.", ".aabbdbbaa.", "...aaaaa..."],
    moon: ["...aaaa....", "..abba.....", ".abba......", ".abba....c.", "abbba...ccc", "abbba....c.", "abbbba.....", ".abbbba..a.", ".abbbbbaaa.", "..aabbbba..", "....aaaa..."],
  };
  function pixel(name, size = 16) {
    const runs = {};
    ART[name].forEach((row, y) => { for (const m of row.matchAll(/([a-d])\1*/g)) (runs[m[1]] ||= []).push(`M${m.index} ${y}h${m[0].length}v1h-${m[0].length}z`); });
    return `<svg class="sp-px px-${name}" viewBox="0 0 11 11" width="${size}" height="${size}" shape-rendering="crispEdges" aria-hidden="true">${Object.entries(runs).map(([k, d]) => `<path class="${k}" d="${d.join("")}"/>`).join("")}</svg>`;
  }

  // 一站只写认得出来的那一截：不要扩展名、画质标签和开头的压制组。全名悬停能看到
  const TAG = /\s*[[【(（](?=[^\]】)）]*(?:\d{3,4}[pi]\b|[xh]\.?26[45]|hevc|\bavc\b|\baac\b|flac|\d+ ?bit|\bweb|\bbd|内嵌|内封|[简繁][体中日繁]|\bch[st]\b|\bjp[st]c\b|\b[0-9a-f]{8}\b))[^\]】)）]*[\]】)）]/gi;
  function brief(name) {
    const bare = name.replace(/\.(?:mkv|mp4|m4v|webm|avi|mov|wmv|flv|m2ts|ts|rmvb)$/i, "");
    const cut = bare.replace(TAG, "").replace(/^\[(?!第?\d+[话集回]?\])[^\]]*\]\s*(?=[^\s[]|\[[^\]]*\]\s*\[)/, "").trim();
    return cut.length > 1 ? cut : bare;
  }
  /** 上一站几张卡、下一站几张卡，中间的线。宽度跟着面板拉，线条粗细不变。 */
  const X = { 1: [50], 2: [25, 75] };
  const wire = (from, to, cls) => `<svg class="sp-wire ${cls}" viewBox="0 0 100 20" preserveAspectRatio="none" aria-hidden="true"><path d="${X[from].map(a => X[to].map(b => `M${a} 0C${a} 11 ${b} 9 ${b} 20`).join("")).join("")}"/></svg>`;

  /** call(动作, 参数) 发给房间，label(影片)、about(影片) 取片名和来源时长，play(范围, 编号) 去放，changed() 片单要重画，
   *  floor() 给出画面上能摆东西的范围，laid() 画面上的方块变了，drives() 这一页管不管片尾。 */
  function create({ st, client, call, icon, esc, label, about, notify, play, changed, floor, laid, drives, card }) {
    let mine = null, asking = false;                         // 一个人走的路线。没问到就是 null，入口不出现
    let busy = "", quiet = 0, rev = 0, told = "", shut = "", early = "", going = "", open = false, sure = false, locked = false, fixing = false, seen = "";       // told 是片尾已经报过的那一站，shut 是画面上关掉的，early 是没放完就想先选的，going 是已经叫去放、还没换过来的
    const draft = {}, sent = {}, drawn = {}, flat = new Set(), waits = new Set(), names = new Map();      // draft 是房主还没开始的，sent 记着盲盒里有谁，flat 是只想看列表的
    const inRoom = scope => scope === "room";
    const state = scope => inRoom(scope) ? st.room.active && st.room.spire || null : mine;
    const cast = (scope, id) => inRoom(scope) ? Number(id) : String(id);
    const items = scope => (inRoom(scope) ? st.room.playlist || [] : st.queue.items).filter(it => !inRoom(scope) || Number.isSafeInteger(Number(it.id)) && Number(it.id) > 0);
    const boss = scope => !inRoom(scope) || Boolean(st.room.isHost || st.room.hosting);
    const walking = s => s?.phase === "choosing" || s?.phase === "watching";
    /** 这一站定了哪部。还没定就是 null。 */
    const bound = s => s?.phase === "watching" ? s.path[s.level - 1].selected : null;
    /** 接下来要去的是第几站。走到头是 null。 */
    const ahead = s => !walking(s) ? null : s.phase === "choosing" ? s.level - 1 : s.level < s.layers.length ? s.level : null;
    const current = scope => String((inRoom(scope) ? st.room.currentItemId : st.currentId) ?? "");
    /** 眼下没有片子在放，或者已经放到头。 */
    const free = scope => !current(scope) || (inRoom(scope) ? st.room.clock?.ended === true : !st.playback.loaded || Boolean(st.playback.ended));
    /** 这部眼下怎样："on" 正在放，"end" 放到头了，空的就是没在放。 */
    const airing = (scope, id) => String(id) !== current(scope) || !inRoom(scope) && !st.playback.loaded ? "" : free(scope) ? "end" : "on";
    /** 这一站定的那部开场了没有。放完又跳到别处的也算。 */
    const been = (scope, s) => Boolean(airing(scope, bound(s)) || find(scope, bound(s))?.played);
    const key = (scope, id) => (inRoom(scope) ? st.room.session : "me") + ":" + id;
    const find = (scope, id) => items(scope).find(it => String(it.id) === String(id));
    const title = (scope, id) => names.get(key(scope, id)) || "片单里没有这部了";
    const learn = scope => { for (const it of items(scope)) names.set(key(scope, it.id), label(it)); };
    const ask = (scope, op, more = {}) => inRoom(scope) ? call("room.spire", { op, room_session: st.room.session, ...more }) : client.request("spire.session", { op, ...more });

    function touch() { rev++; if (!quiet) { changed(); paint(); } }
    /** 一连走好几步，只画最后的样子。 */
    async function hush(work) { quiet++; try { return await work(); } finally { quiet--; touch(); } }

    function took(next) {
      if (JSON.stringify(next) === JSON.stringify(mine)) return;
      mine = next;
      touch();
    }
    /** 一个人的路线只在内存里，打开时问一次。旧后端不认识就当没有。 */
    async function refresh(scope = "personal") {
      if (inRoom(scope)) {
        const mark = st.room.session;
        try { const got = await ask(scope, "get"); if (mark === st.room.session && got?.phase) { st.room.spire = got; touch(); } } catch (_) { /* 等房间下一次发状态 */ }
        return;
      }
      if (asking) return;
      asking = true;
      try { const got = await ask(scope, "get"); if (got?.phase) took(got); } catch (_) { took(null); } finally { asking = false; }
    }

    /** 没成的时候说清楚，哪一项正占着就给个去处理的按钮。 */
    function complain(scope, err) {
      if (/^STALE/.test(err?.code)) { refresh(scope); return notify("info", "这一站刚变过，看看新的再点"); }
      if (err?.code === "BALLOT_OPEN") return notify("warn", "投票选片还开着，先开牌或取消", { act: "drawer-ballot", label: "去看投票" });
      if (/^CHAIN/.test(err?.code)) return notify("warn", "大家正在接龙，先结束接龙", boss(scope) && st.room.chain?.round ? { act: "route-unchain", scope, label: "结束接龙" } : undefined);
      notify("warn", err?.message || "没有成功，请再试一次");
    }
    /** 等房间把新的一步发回来。换了房间或者等不到就算没成，绝不自己重发。 */
    const heard = moved => new Promise(done => {
      const room = st.room.session, end = ok => { waits.delete(look); clearTimeout(timer); done(ok); };
      const look = () => { if (st.room.session !== room) end(false); else if (moved(state("room"))) end(true); };
      const timer = setTimeout(end, 2500, false);
      waits.add(look);
      look();
    });
    /** 走一步，新状态回来才算成。 */
    async function step(scope, op, more = {}) {
      const s = state(scope), was = JSON.stringify(s), stays = op === "pick" || op === "submit";
      if (!s || busy) return false;
      let ok = false;
      busy = op;
      try {
        const got = await ask(scope, op, { round: s.round, ...more });
        if (inRoom(scope)) ok = await heard(now => stays ? JSON.stringify(now) !== was : now?.round !== s.round);
        else { ok = true; took(got); }
      } catch (err) { busy = ""; complain(scope, err); }
      busy = "";
      return ok;
    }

    // ---------------------------------------------------------------- 排
    /** 正在放的打头，没看过的照片单顺序接上。random 是「换一条」。 */
    function ready(scope, random) {
      const all = items(scope), now = all.find(it => airing(scope, it.id) === "on"), rest = all.filter(it => it !== now && !it.played);
      return [...(now ? [now] : []), ...(random ? mix(rest) : rest)].slice(0, QUICK).map(it => cast(scope, it.id));
    }
    async function plan(scope, random) {
      const ids = ready(scope, random);
      if (ids.length < MIN) return void notify("info", `没看过的满 ${MIN} 部就能排成路线，再加 ${MIN - ids.length} 部`, { act: inRoom(scope) ? "drawer-url" : "drawer-open", label: "去加片" });
      try { return (await ask(scope, "plan", { ids })).layers; } catch (err) { complain(scope, err); }
    }
    /** 开始走。开场那部正在放就算走上了；一个人看又没在放的，等他点。 */
    const begin = (scope, layers) => hush(async () => {
      const given = layers.map(l => l.kind === "blind" && inRoom(scope) && open ? { kind: "blind", ids: [] } : l);
      if (state(scope)?.phase !== "idle" && !inRoom(scope) && !await step(scope, "cancel")) return;
      if (!await step(scope, "start", { layers: given })) return;
      sent[scope] = given; told = shut = "";
      delete draft[scope]; flat.delete(scope);
      if (inRoom(scope)) await hop(scope, null); else if (airing(scope, given[0].ids[0]) === "on") await step(scope, "resolve");
    });
    /** 房主先摆给自己看，一个人就直接走上去。 */
    async function lay(scope, random) {
      const layers = await plan(scope, random);
      if (!layers) return;
      if (!inRoom(scope)) return begin(scope, layers);
      if (!draft[scope]) open = false;
      draft[scope] = layers;
      touch();
    }
    /** 从眼下这站往后还没走的，盲盒里有谁也写上。记不清了就是 null，不给换位置。 */
    function rest(scope) {
      if (draft[scope]) return draft[scope];
      const s = state(scope), all = sent[scope];
      if (inRoom(scope) || !walking(s) || all?.length !== s.layers.length || s.layers.some((l, i) => l.kind !== all[i].kind || l.ids.some((id, k) => id !== all[i].ids[k]))) return null;
      const on = bound(s), out = all.slice(s.level - 1);
      return out.length < MIN ? null : on == null ? out : [{ kind: "watch", ids: [on] }, ...out.slice(1)];
    }
    /** 把一部拖到某一站：路上的两部对调，路外的顶上去，盲盒是往里塞。 */
    function put(scope, id, slot) {
      const layers = rest(scope)?.map(l => ({ kind: l.kind, ids: [...l.ids] })), [i, k] = slot.split(":").map(Number), to = layers?.[i], film = cast(scope, id);
      if (!to || busy || !find(scope, id)) return;
      const from = layers.find(l => l.ids.includes(film)), held = id => bound(state(scope)) === id || airing(scope, id) === "on";       // 正在放的不挪
      if (from === to && to.kind !== "fork" || held(film) || held(to.ids[k])) return;
      if (to.kind === "blind" && !from) { if (to.ids.length < POOL) to.ids.push(film); else to.ids[0] = film; }
      else {
        const old = to.ids[k];
        if (old == null) return;
        if (from) from.ids[from.ids.indexOf(film)] = old;
        to.ids[k] = film;
      }
      if (draft[scope]) { draft[scope] = layers; touch(); } else begin(scope, layers);
    }

    /** 把路上的一部拖到下面某一部身上，两部对调。不在路上就不管，照旧排顺序。 */
    function trade(scope, id, other) {
      const layers = drawn[scope] && rest(scope), film = cast(scope, id), i = layers ? layers.findIndex(l => l.ids.includes(film)) : -1;
      if (i < 0) return false;
      if (other != null && !layers.some(l => l.ids.includes(cast(scope, other)))) put(scope, other, i + ":" + layers[i].ids.indexOf(film));
      return true;
    }
    /** 路上有一部被移走了：拿没排进来的顶上，顶不上就重排，不够三部就回到列表。房间里已经开始的由服务器管。 */
    async function mend(scope) {
      const layers = rest(scope), list = items(scope), held = bound(state(scope));
      if (!layers || busy || quiet || fixing || (inRoom(scope) ? st.room.playlist.length < st.room.playlistTotal : st.queue.items.length < st.queue.total)) return;       // 片单没读全，看不见的不一定是移走了
      const lost = id => id !== held && !find(scope, id);
      if (!layers.some(l => l.ids.some(lost))) return;
      const spare = list.filter(it => !it.played).map(it => cast(scope, it.id)).filter(id => id !== held && !layers.some(l => l.ids.includes(id)));
      const next = layers.map(l => ({ kind: l.kind, ids: l.ids.map(id => lost(id) ? spare.shift() : id).filter(id => id != null) }));
      fixing = true;
      if (next.every((l, i) => l.ids.length === layers[i].ids.length || l.kind === "blind" && l.ids.length)) { if (draft[scope]) { draft[scope] = next; touch(); } else await begin(scope, next); }
      else if (ready(scope).length >= MIN) await lay(scope);
      else { notify("info", `剩下的不够 ${MIN} 部，先回到列表`); await act("off", scope); }
      fixing = false;
    }

    // ---------------------------------------------------------------- 走
    /** 去下一站。片子没放完也能走，和点片单一样。still 是它已经在放了，只把路线跟上。 */
    const hop = (scope, id, still) => hush(async () => {
      if (busy || state(scope)?.phase === "watching" && !await step(scope, "complete")) return;
      const s = state(scope), l = s?.phase === "choosing" && s.layers[s.level - 1];
      if (!l || l.kind === "fork" && id != null && !await step(scope, "pick", { choice: l.ids.indexOf(cast(scope, id)) + 1 })) return;
      if (!await step(scope, "resolve")) return;
      const got = bound(state(scope));
      if (!still && got != null && airing(scope, got) !== "on" && (!inRoom(scope) || free(scope))) show(scope, got);
    });
    /** 叫去放。换片要一会儿，这期间画面上的选项先收着，没放成再摆回来。 */
    async function show(scope, id) {
      going = state(scope)?.round || "";
      paint();
      if (await play(scope, id) === false) { going = ""; paint(); }
    }
    /** 点了下一站的一张卡。房间里点岔路是投票，别的由房主定。 */
    function go(scope, id) {
      const s = state(scope), i = ahead(s);
      if (i == null || busy) return;
      if (!inRoom(scope)) return hop(scope, id);
      const { kind, ids } = s.layers[i];
      if (kind === "fork") { if (s.phase === "choosing" && s.eligible) step(scope, "pick", { choice: ids.indexOf(cast(scope, id)) + 1 }); }
      else if (boss(scope) && (kind === "watch" || s.phase === "choosing")) hop(scope, null);
    }
    const watching = () => st.room.active && st.room.following ? "room" : "personal";
    /** 片子放到头就算过了这一站，每站只报一次。房间里等大家的钟也走到头，由房主这边报。 */
    async function ended() {
      const scope = watching(), s = state(scope), id = bound(s);
      if (!drives() || id == null || busy || quiet || told === s.round || airing(scope, id) !== "end" || !boss(scope)) return;
      told = s.round;
      await hush(async () => {
        if (!await step(scope, "complete")) return;
        const now = state(scope);
        if (now?.phase === "finished") { if (!inRoom(scope)) notify("ok", "今晚的路线走完了", { act: "route-copy", scope, label: "复制战报" }); }
        else if (st.prefs.end === "next" && now && (now.layers[now.level - 1].kind === "watch" || st.companion && now.layers[now.level - 1].kind === "blind")) await hop(scope, null);       // 设了连播，没得选就接着放
      });
    }
    /** 从片单里直接点了下一站那部，或者自动播到了它，路线跟着走，不用再选一次。 */
    function follow() {
      const scope = watching(), s = state(scope), i = ahead(s), now = current(scope);
      if (!drives() || i == null || busy || quiet || !boss(scope) || s.layers[i].kind === "blind" || airing(scope, now) !== "on" || String(bound(s)) === now) return;
      if (s.layers[i].ids.some(id => String(id) === now)) hop(scope, now, true);
    }

    // ---------------------------------------------------------------- 画在片单里
    const btn = (act, scope, text, cls = "quiet", more = "") => `<button type="button" class="yqk-btn sm ${cls}" data-act="route-${act}" data-scope="${scope}"${more}>${text}</button>`;
    /** 列表那一组标题上的入口。 */
    function door(scope) {
      const s = state(scope);
      if (walking(s) || s?.phase === "finished") return btn("flat", scope, icon("route", 13) + (walking(s) ? `路线 ${s.level} / ${s.layers.length}` : "看路线"), "quiet sp-door");
      return s && boss(scope) ? btn("on", scope, icon("route", 13) + "排成路线", "quiet sp-door", ' title="没看过的几部排成一条路：有的二选一，有的开盲盒，放完一部选下一部"') : "";
    }
    /** row(编号, 样子) 画一条片单条目。返回这一组的内容和用掉了哪几部；现在不是路线就是 null。 */
    function draw(scope, row) {
      const s = state(scope), sketch = draft[scope], over = s?.phase === "finished";
      if (!sketch && (!walking(s) && !over || flat.has(scope))) return drawn[scope] = null;
      if (quiet && drawn[scope]) return drawn[scope];
      learn(scope);
      const room = inRoom(scope), run = boss(scope), layers = sketch || s.layers, next = sketch ? null : ahead(s), base = sketch ? 0 : s.level - 1;
      const from = !rest(scope) ? Infinity : (sketch ? airing(scope, sketch[0].ids[0]) === "on" : bound(s) != null) ? 1 : 0;       // 从第几站起能换位置
      const used = new Set(), parts = [], tie = id => layers.some(l => l.ids.some(x => x !== id && title(scope, x) === title(scope, id)));
      let before = 0, past = false;                          // 上一站几张卡，是不是走过了
      layers.forEach(({ kind, ids }, i) => {
        const got = sketch ? null : s.path[i], last = i === layers.length - 1, lit = i === next && s.phase === "choosing", num = String(i + 1).padStart(2, "0");
        // 现在能不能点：一个人随时能往下走；房间里岔路是投票，别的由房主点，盲盒要先有东西
        const tap = i === next && (!room || (lit ? kind === "fork" ? s.eligible : run && (kind === "watch" || s.pool > 0) : run && kind === "watch" && been(scope, s))), near = lit || tap;
        const slot = k => i - base >= from ? `${i - base}:${k}` : "";
        const film = (id, more) => {
          const at = items(scope).findIndex(it => String(it.id) === String(id)) + 1;
          used.add(String(id));
          return row(id, { text: brief(title(scope, id)), full: title(scope, id), lead: num, gone: !at, note: tie(id) && at ? `片单第 ${at} 条` : "", ...more });
        };
        const air = got ? airing(scope, got.selected) : "", done = Boolean(got?.reward) && air !== "on";
        let cells;
        if (got) {
          cells = [film(got.selected, done ? { cls: "sp-done", lead: pixel(PRIZE[kind]) } : air ? { lead: "▶" } : { cls: "sp-next" + (free(scope) ? " lit" : ""), tag: room ? been(scope, s) ? "放过了" : free(scope) ? "等着开场" : "排在下一位" : "" })];
        } else if (kind === "blind") {
          const inside = sketch && open ? [] : (sketch || sent[scope])?.[i]?.ids || [], count = lit && room ? s.pool : inside.length;
          if (!room || sketch) for (const id of inside) used.add(String(id));      // 装进盒子的不在下面露面
          const note = lit && room && s.submitted ? "你的塞进去了，" : "", say = count ? `里面有 ${count} 部，${tap ? "点开" : "开了"}才知道是哪部` : room ? lit || sketch ? "大家匿名塞，抽中哪部看哪部" : "走到这里大家往里塞" : "走到这里才开";
          const side = sketch && room ? `<button type="button" class="yqk-btn sm ${open ? "lit" : "quiet"} sp-share" data-act="route-open" data-scope="${scope}" aria-pressed="${open}" title="留空，让大家匿名往里塞想看的">让大家塞</button>` : last ? '<span class="sp-tag">压轴</span>' : "";
          cells = [`<div class="yqk-row sp-box${near ? " sp-next" : sketch ? "" : " sp-later"}${lit ? " lit" : ""}"${slot(0) && count ? ` data-sp-slot="${slot(0)}"` : ""}><span class="yqk-row-idx"><i>?</i></span><button type="button" class="yqk-row-pick" data-act="route-${tap ? "go" : "wait"}" data-scope="${scope}"${tap ? "" : ' aria-disabled="true"'}><span class="yqk-row-main"><span class="yqk-row-title">盲盒</span><span class="yqk-row-meta">${note + say}</span></span></button>${side}</div>` +
            (lit && room && s.eligible && !s.submitted ? '<div class="sp-form-slot"></div>' : "")];
        } else {
          const votes = k => lit && room && kind === "fork" ? `${s.votes[k]} 票` + (s.picked === k + 1 ? "，你投的" : "") : last ? "压轴" : "";
          cells = ids.map((id, k) => film(id, { cls: (near ? "sp-next" : sketch ? "" : "sp-later") + (lit ? " lit" : "") + (s?.picked === k + 1 && lit ? " mine" : ""), act: tap ? "route-go" : "route-wait", off: !tap, tag: votes(k), slot: slot(k) }));
        }
        if (i) parts.push(past && got ? '<i class="sp-rail"></i>' : wire(before, cells.length, got ? "on" : near ? "near" : ""));
        parts.push(`<div class="sp-stop${cells.length > 1 ? " sp-fork" : ""}" role="group" aria-label="第 ${i + 1} 站，${KIND[got ? "watch" : kind]}">${cells.join('<em aria-hidden="true">或</em>')}</div>`);
        before = cells.length; past = done;
      });
      const kind = next == null ? "" : layers[next].kind, voting = room && s?.phase === "choosing", stop = room && run && walking(s) ? btn("cancel", scope, sure ? "确定不走了？" : "不走了", sure ? "danger" : "quiet") : "";
      const ops = sketch ? btn("other", scope, "换一条") + btn("off", scope, "回到列表") + btn("start", scope, "就这么走", "primary")
        : over ? btn("copy", scope, "复制战报") + (run ? btn("off", scope, "收起路线") : btn("flat", scope, "看列表"))
        : !room ? (ready(scope).length < MIN ? "" : btn("other", scope, "换一条")) + btn("off", scope, "回到列表")
        : stop + btn("flat", scope, "看列表") + (!run ? "" : voting && kind === "fork" ? btn("count", scope, "按票数走", "primary", s.votes[0] + s.votes[1] ? "" : " disabled")
          : !voting && kind && kind !== "watch" && been(scope, s) ? btn("early", scope, kind === "fork" ? "先投下一部" : "先塞盲盒", "plain") : "");
      const word = sketch ? "还没开始" : over ? layers.length + " 部" : `${s.level} / ${layers.length}` + (voting && kind !== "watch" ? s.eligible ? kind === "fork" ? " 投票中" : " 塞盲盒" : " 旁观" : "");
      return drawn[scope] = { used, html:
        `<div class="yqk-group-label sp-head"><span>${over ? "今晚走完了" : "今晚的路线"}<span class="yqk-num">${word}</span></span><span class="sp-ops">${ops}</span></div>` +
        `<div class="sp-way" data-list-scope="${scope}">${parts.join("")}</div>` };
    }

    // 房间盲盒塞片的格子。片单整块重画，它一直是同一个，打到一半的字不丢
    let form = null, take = null, faced = "";
    function stuff() {
      if (form) return form;
      const share = () => st.player?.capabilities?.share_text === true, said = document.createElement("small");
      form = document.createElement("form");
      form.className = "bal-form sp-form";
      form.innerHTML = `<input class="yqk-input" name="url" type="${share() ? "text" : "url"}" inputmode="url" required spellcheck="false" autocomplete="off" aria-label="想看的视频链接" placeholder="匿名塞一部：B 站或 YouTube 链接"><button type="submit" class="yqk-btn sm plain">塞进去</button>`;
      said.className = "bal-said";
      said.setAttribute("role", "status");
      take = global.YqkLinks.accept(form.elements.url, { client, on: share, say(text) { said.textContent = text; } });
      form.append(said);
      form.addEventListener("submit", async e => {
        e.preventDefault();
        e.stopPropagation();
        const got = await take();
        if (got && await step("room", "submit", { url: global.YqkBallot.tidy(got) })) form.reset();
      });
      return form;
    }
    // 后台补名会重画整列和片尾卡。只把焦点交还给同一片单、同一条目的同一操作。
    const hold = box => box.contains(document.activeElement) ? document.activeElement : null;
    function restore(box, held) {
      if (!held) return;
      if (form?.contains(held) && box.contains(form)) return held.focus({ preventScroll: true });
      const { act, scope, id } = held.dataset;
      if (act && scope && id) box.querySelector(`[data-act="${CSS.escape(act)}"][data-scope="${CSS.escape(scope)}"][data-id="${CSS.escape(id)}"]`)?.focus({ preventScroll: true });
    }
    /** 片单重画完：格子放回去，刚轮到的那一站露出来。 */
    function settle(box, held) {
      const at = box.querySelector(".sp-form-slot"), lit = box.querySelector(".sp-stop:has(.lit)"), turn = lit && state(lit.parentElement.dataset.listScope)?.round;
      if (at && !at.firstChild) at.append(stuff());
      restore(box, held);
      if (turn && turn !== faced) { faced = turn; lit.scrollIntoView({ block: "nearest" }); }
    }

    // ---------------------------------------------------------------- 片尾摆在画面上
    let shown = "", wait = "", timer = 0, left = 0, spot = null, mull = false;       // wait 是正在倒数的那一站；鼠标在卡上真动过才算在想，停在那儿没动的不算
    card?.addEventListener("pointermove", e => { if (spot && Math.hypot(e.clientX - spot[0], e.clientY - spot[1]) > 3) mull = true; spot ||= [e.clientX, e.clientY]; });
    card?.addEventListener("pointerleave", () => { mull = false; spot = null; });
    function offer() {
      const scope = watching(), s = state(scope), i = ahead(s);
      if (!drives() || !walking(s) || !st.playback.loaded || !free(scope) && early !== s.round || shut === s.round || going === s.round || st.locked) return null;
      const on = bound(s), run = boss(scope), room = inRoom(scope), n = on != null ? s.level - 1 : i, l = on != null ? { kind: "watch", ids: [on] } : s.layers[i];
      if (on != null && airing(scope, on)) return null;      // 刚放完，等着算过了这一站
      learn(scope);
      const pick = room && l.kind === "fork", auto = !room && st.prefs.end === "next" && on == null;       // 已经定下却没放成的不自己重试
      const opt = (id, k) => {
        const it = find(scope, id), tap = pick ? s.eligible : run, note = [about(it), l.ids.some(x => x !== id && title(scope, x) === title(scope, id)) && it ? `片单第 ${items(scope).indexOf(it) + 1} 条` : "", pick ? `${s.votes[k]} 票` + (s.picked === k + 1 ? "，你投的" : "") : ""].filter(Boolean).join(" · ");
        return `<button type="button" class="sp-opt${pick && s.picked === k + 1 ? " mine" : ""}" data-act="route-${on != null ? "play" : "go"}" data-scope="${scope}" data-id="${esc(id)}" title="${esc(title(scope, id))}"${tap ? "" : " disabled"}><b>${esc(brief(title(scope, id)))}</b><small>${esc(note)}</small></button>`;
      };
      const count = room ? s.pool : sent[scope]?.[i]?.ids.length || 0;
      const body = l.kind === "blind" ? `<button type="button" class="sp-opt sp-ask" data-act="route-go" data-scope="${scope}"${run && (count || !room) ? "" : " disabled"}><b><i>?</i>开盲盒</b><small>${count ? `里面有 ${count} 部，开了才知道是哪部` : room ? "盒子还空着，去房间片单里塞一部" : "开了才知道是哪部"}</small></button>` : l.ids.map(opt).join('<em aria-hidden="true">或</em>');
      const say = pick ? s.eligible ? "点一边就是投票" : "这一轮先旁观" : room && !run ? "等房主来定" : "";
      return { auto: auto ? s.round : "", html: `<header><b>接下来</b><span class="yqk-num">${n + 1} / ${s.layers.length}</span><small class="sp-wait">${auto ? "" : say}</small>${pick && run ? btn("count", scope, "按票数走", "primary", s.votes[0] + s.votes[1] ? "" : " disabled") : ""}<button type="button" class="yqk-btn icon sm quiet" data-act="route-shut" data-scope="${scope}" title="先不选" aria-label="先不选">${icon("close", 14)}</button></header><div class="sp-opts">${body}</div>` };
    }
    function paint() {
      if (!card || quiet) return;
      const { html = "", auto = "" } = offer() || {};
      if (html === shown) return;
      shown = html;
      const held = hold(card);
      card.innerHTML = html;
      restore(card, held);
      if (card.hidden) { mull = false; spot = null; }
      card.hidden = !html;
      if (auto !== wait) { wait = auto; clearInterval(timer); left = WAIT; if (auto) timer = setInterval(count, 1000); }
      if (auto) say();
      place();
      laid();
    }
    const say = () => { const at = card.querySelector(".sp-wait"); if (at) at.textContent = `${left} 秒后${card.querySelector(".sp-ask") ? "自动开盒" : card.querySelector(".sp-opts em") ? "放左边这部" : "接着放"}`; };
    /** 设了连播就不干等着。鼠标在选项上动是还在想，先停住。 */
    function count() {
      if (card.hidden) return clearInterval(timer);
      if (mull) return;
      if (--left > 0) return say();
      clearInterval(timer);
      const first = card.querySelector(".sp-opt");
      if (first) go(first.dataset.scope, first.dataset.id);
    }
    /** 贴着画面下沿，在播控上面。画面太小就不摆，片单里一样能选。 */
    function place() {
      if (card && Boolean(st.locked) !== locked) { locked = Boolean(st.locked); paint(); }
      if (!card || card.hidden) return;
      const r = floor(), w = Math.min(560, r.width - 28), style = r.width < 320 || r.height < 180 ? "display:none" : `left:${Math.round(r.left + (r.width - w) / 2)}px;width:${Math.round(w)}px;bottom:${Math.round(innerHeight - r.bottom + 14)}px`;
      if (card.dataset.at === style) return;
      card.dataset.at = style;
      card.style.cssText = style;
      laid();
    }

    // ---------------------------------------------------------------- 按钮
    async function act(op, scope, id) {
      if (op !== "cancel") sure = false;
      if (op === "on" || op === "other") return lay(scope, op === "other");
      if (op === "off") { if (draft[scope]) { delete draft[scope]; touch(); } else await step(scope, "cancel"); return; }
      if (op === "flat") { if (!flat.delete(scope)) flat.add(scope); touch(); }
      else if (op === "open") { open = !open; touch(); }
      else if (op === "start") begin(scope, draft[scope]);
      else if (op === "go") go(scope, id);
      else if (op === "wait") notify("info", draft[scope] ? "还没开始。拖到别的站上可以换位置" : !boss(scope) ? "走到这一站，由房主来定" : rest(scope) ? "还没走到这一站。想先看它，把它拖到前面那站" : "还没走到这一站");
      else if (op === "play") show(scope, cast(scope, id));
      else if (op === "count") hop(scope, null);
      else if (op === "early") step(scope, "complete");
      else if (op === "cancel") { if (sure) { sure = false; step(scope, "cancel"); } else { sure = true; touch(); } }
      else if (op === "shut") { shut = state(scope)?.round || ""; early = ""; paint(); }
      else if (op === "ask") { early = state(scope)?.round || ""; shut = ""; paint(); }
      else if (op === "copy") {
        try { const got = await ask(scope, "report"); await client.request("window.copy_text", { text: String(got?.markdown || "") }); notify("ok", "战报已复制。本机文件和没有片名的写成「影片已隐藏」"); }
        catch (err) { notify("warn", err?.message || "没能复制"); }
      } else if (op === "unchain") call("room.chain", { op: "cancel", room_session: st.room.session, round: st.room.chain?.round }).then(() => notify("ok", "接龙结束了，可以排路线了"), err => notify("warn", err?.message || "没能结束接龙"));
    }
    let home = "";
    return { door, draw, act, put, trade, took, refresh, settle, hold, place, mark: () => rev, shown: scope => Boolean(drawn[scope]),
      /** 散场小票上带的一句。 */
      tonight() { const s = state(watching()), n = s?.path?.length; return !n || !walking(s) && s.phase !== "finished" ? "" : n < s.layers.length ? `今晚第 ${n} 部，还有 ${s.layers.length - n} 部` : `今晚 ${n} 部都看完了`; },
      show(scope) { if (flat.delete(scope)) touch(); },
      /** 片单、播放或者房间有变化时叫一声。 */
      changed() {
        if (home !== st.room.session) { home = st.room.session; delete draft.room; delete sent.room; flat.delete("room"); sure = false; }       // 换了房间，草稿作废
        if (walking(state("room"))) delete draft.room;
        for (const look of [...waits]) look();
        for (const scope of ["personal", "room"]) if (rest(scope)) mend(scope);
        // 房间隔一两秒就报一次延迟，和路线有关的没变就不重画片单
        const now = JSON.stringify([home, ...["personal", "room"].map(scope => [state(scope), boss(scope), current(scope), free(scope), draft[scope]])]);
        if (now !== seen) { seen = now; rev++; if (["personal", "room"].some(scope => drawn[scope] || draft[scope] || state(scope)?.level)) changed(); }
        follow();
        ended();
        paint();
      },
      destroy() { clearInterval(timer); } };
  }
  global.YqkSpire = { create, pixel, brief };
})(window);
