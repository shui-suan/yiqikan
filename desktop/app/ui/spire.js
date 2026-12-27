/* 放映路线：片单里挑几部排成三到五层的路，画成一张羊皮纸地图，从下往上一层一层爬。
 * 点开就有一条排好的。一个人看，点哪部就放哪部，自己放完就上一层。
 * 走到哪、几票、抽中谁都由后端说了算，这里只画图和发话。房间里由房主推进，正在放的没放完不打断，定下来的排到下一位。
 */
(function (global) {
  "use strict";
  const MIN = 3, MAX = 12, QUICK = 6;                        // 挑几部；替人排好的那条最多六部
  const KIND = { watch: "放映", fork: "岔路", blind: "盲盒" }, RELIC = { star: "星章", compass: "罗盘", moon: "月石" }, PRIZE = { watch: "star", fork: "compass", blind: "moon" };
  const make = (tag, cls, text) => { const el = document.createElement(tag); if (cls) el.className = cls; if (text != null) el.textContent = text; return el; };
  const mix = list => { const out = [...list]; for (let i = out.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [out[i], out[j]] = [out[j], out[i]]; } return out; };

  // 地图上的墨线图标，24×24
  const INK = {
    film: '<path fill-rule="evenodd" d="M12 2.6a9.2 9.2 0 1 0 0 18.4h9.4v-2.3h-4.5A9.2 9.2 0 0 0 12 2.6zM12 5.4a1.9 1.9 0 1 1 0 3.8 1.9 1.9 0 0 1 0-3.8zM7.2 9.2a1.9 1.9 0 1 1 0 3.8 1.9 1.9 0 0 1 0-3.8zm9.6 0a1.9 1.9 0 1 1 0 3.8 1.9 1.9 0 0 1 0-3.8zM9.1 14.6a1.9 1.9 0 1 1 0 3.8 1.9 1.9 0 0 1 0-3.8zm5.8 0a1.9 1.9 0 1 1 0 3.8 1.9 1.9 0 0 1 0-3.8z"/>',
    ask: '<path class="line" d="M7.4 8.6C7.4 5.4 9.5 3.6 12.2 3.6s4.7 1.7 4.7 4.3c0 2-1 3.1-2.5 4.2-1.4 1-1.9 1.7-1.9 3.3"/><circle cx="12.4" cy="20" r="2"/>',
    last: '<path d="M2 3.4h20v2.4H2zM3.2 6.6h7c-.2 5.6-1.6 9.6-4 13.6H2.6c.8-4.6.9-9 .6-13.6zM20.8 6.6h-7c.2 5.6 1.6 9.6 4 13.6h3.6c-.8-4.6-.9-9-.6-13.6zM12 10.4l1.1 2.4 2.6.3-1.9 1.8.5 2.6-2.3-1.3-2.3 1.3.5-2.6-1.9-1.8 2.6-.3z"/>',
  };
  const RING = '<svg class="sp-ring" viewBox="0 0 48 48" aria-hidden="true"><path pathLength="1" d="M29 4.6C16 1.6 4.8 10 4.6 23.4 4.4 36 14 44.6 25.4 43.6 37 42.6 44.4 33.4 43.4 22.4 42.6 12 34 4.4 20.6 6.4"/></svg>';
  const CROSS = '<svg class="sp-cross" viewBox="0 0 48 48" aria-hidden="true"><path d="M9 12c10 7 20 16 30 25M38 10C29 19 19 29 10 38"/></svg>';

  // 徽章是 11×11 的像素小图，一个字母一种颜色，点是空的
  const ART = {
    star: [".....a.....", "....aba....", "....aba....", "aaaabbbaaaa", "abbbbcbbbba", ".abbbbbbba.", "..abbbbba..", "..abbabba..", ".abba.abba.", ".aa.....aa.", "..........."],
    compass: ["...aaaaa...", ".aabbcbbaa.", ".abbbcbbba.", "abbbccbbbba", "abbbcccbbba", "abbbbdbbbba", "abbbdddbbba", "abbbbddbbba", ".abbbdbbba.", ".aabbdbbaa.", "...aaaaa..."],
    moon: ["...aaaa....", "..abba.....", ".abba......", ".abba....c.", "abbba...ccc", "abbba....c.", "abbbba.....", ".abbbba..a.", ".abbbbbaaa.", "..aabbbba..", "....aaaa..."],
  };
  function pixel(name, size = 22) {
    const runs = {};
    ART[name].forEach((row, y) => { for (const m of row.matchAll(/([a-d])\1*/g)) (runs[m[1]] ||= []).push(`M${m.index} ${y}h${m[0].length}v1h-${m[0].length}z`); });
    return `<svg class="sp-px px-${name}" viewBox="0 0 11 11" width="${size}" height="${size}" shape-rendering="crispEdges" aria-hidden="true">${Object.entries(runs).map(([k, d]) => `<path class="${k}" d="${d.join("")}"/>`).join("")}</svg>`;
  }

  // 地图上只写认得出来的那一截：不要扩展名、画质标签和开头的压制组。全名悬停能看到
  const TAG = /\s*[[【(（](?=[^\]】)）]*(?:\d{3,4}[pi]\b|[xh]\.?26[45]|hevc|\bavc\b|\baac\b|flac|\d+ ?bit|\bweb|\bbd|内嵌|内封|[简繁][体中日繁]|\bch[st]\b|\bjp[st]c\b|\b[0-9a-f]{8}\b))[^\]】)）]*[\]】)）]/gi;
  function brief(name) {
    const bare = name.replace(/\.(?:mkv|mp4|m4v|webm|avi|mov|wmv|flv|m2ts|ts|rmvb)$/i, "");
    const cut = bare.replace(TAG, "").replace(/^\[(?!第?\d+[话集回]?\])[^\]]*\]\s*(?=[^\s[]|\[[^\]]*\]\s*\[)/, "").trim();
    return cut.length > 1 ? cut : bare;
  }

  /** call(动作, 参数) 发给房间，label(影片) 取片名，play(范围, 编号, 还是不是它) 去放，changed() 列表上的入口要重画，due(范围, 说一句, 按钮) 片子放到头了，该看地图了。 */
  function create({ st, client, call, icon, label, notify, play, changed, due }) {
    let mine = null, asking = false, view = null;            // mine 是一个人走的路线。没问到就是 null，入口不出现
    let busy = "", warn = null, told = "";                   // 一次只做一件事，地图关了也接着做完；told 是片尾已经报过的那一层
    const names = new Map(), rows = {}, waits = new Set(), last = {};   // 排过的片名先记着，片单翻页或者移走以后还写得出来；last 是上回画的样子，看哪些是刚变的
    const inRoom = scope => scope === "room";
    const state = scope => inRoom(scope) ? st.room.active && st.room.spire || null : mine;
    const idOf = (scope, it) => inRoom(scope) ? Number(it.id) : String(it.id);
    const items = scope => (inRoom(scope) ? st.room.playlist || [] : st.queue.items).filter(it => !inRoom(scope) || Number.isSafeInteger(Number(it.id)) && Number(it.id) > 0);
    const boss = scope => !inRoom(scope) || Boolean(st.room.isHost || st.room.hosting);
    const walking = s => s?.phase === "choosing" || s?.phase === "watching", layer = s => s.layers[s.level - 1];
    /** 这一层定了哪部。还没定就是 null。 */
    const bound = s => s?.phase === "watching" ? s.path[s.level - 1].selected : null;
    const current = scope => String((inRoom(scope) ? st.room.currentItemId : st.currentId) ?? "");
    /** 眼下没有片子在放，或者已经放到头。 */
    const free = scope => !current(scope) || (inRoom(scope) ? st.room.clock?.ended === true : !st.playback.loaded || Boolean(st.playback.ended));
    /** 这部眼下怎样："on" 正在放，"end" 放到头了，空的就是没在放。 */
    const airing = (scope, id) => String(id) !== current(scope) || !inRoom(scope) && !st.playback.loaded ? "" : free(scope) ? "end" : "on";
    const key = (scope, id) => (inRoom(scope) ? st.room.session : "me") + ":" + id;
    const title = (scope, id) => names.get(key(scope, id)) || "片单里没有这部了";
    /** 记下片名和在片单里排第几。离开第一层以后编号就不动了，片单怎么挪，同名的几条都不改口，新来的往后接着编。 */
    const learn = scope => {
      const s = state(scope), home = key(scope, ""), set = rows[scope]?.home === home && (s?.level > 1 || s?.phase === "watching" || s?.phase === "finished");
      const no = set ? rows[scope].no : new Map();
      let top = Math.max(0, ...no.values());
      for (const it of items(scope)) { const id = idOf(scope, it); names.set(key(scope, id), label(it)); if (!no.has(id)) no.set(id, ++top); }
      rows[scope] = { home, no };
    };
    const ask = (scope, op, more = {}) => inRoom(scope) ? call("room.spire", { op, room_session: st.room.session, ...more }) : client.request("spire.session", { op, ...more });

    function took(next) {
      const old = mine;
      if (JSON.stringify(next) === JSON.stringify(old)) return;
      mine = next;
      view?.changed("personal");
      changed();
      if (old?.phase === "watching" && next?.path[old.level - 1]?.reward && st.playback.ended)
        next.phase === "finished" ? due("personal", "路线走完了", "看战报") : due("personal", `第 ${old.level} 层看完了`, "选下一部");
    }
    /** 一个人的路线只在内存里，打开时问一次。旧后端不认识就当没有。 */
    async function refresh(scope = "personal") {
      if (inRoom(scope)) {
        const mark = st.room.session;
        try { const got = await ask(scope, "get"); if (mark === st.room.session && got?.phase) { st.room.spire = got; view?.changed(scope); changed(); } } catch (_) { /* 等房间下一次发状态 */ }
        return;
      }
      if (asking) return;
      asking = true;
      try { const got = await ask(scope, "get"); if (got?.phase) took(got); } catch (_) { took(null); } finally { asking = false; }
    }

    /** 哪一项正占着，说清楚，再给个去处理的按钮。 */
    function why(scope, err) {
      if (err?.code === "BALLOT_OPEN") return { text: "投票选片还开着，先开牌或取消，再走路线。", go: ["act", "drawer-ballot", "去看投票"] };
      if (/^CHAIN/.test(err?.code)) return { text: "大家正在接龙，先结束接龙，再走路线。", go: boss(scope) && st.room.chain?.round ? ["sp", "unchain", "结束接龙"] : null };
      return { text: err?.message || "没有成功，请再试一次" };
    }
    /** 等房间把新的一步发回来。换了房间或者等不到就算没成，按钮都还在，绝不自己重发。 */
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
      busy = op; warn = null;
      view?.paint();
      try {
        const got = await ask(scope, op, { round: s.round, ...more });
        if (inRoom(scope)) ok = await heard(now => stays ? JSON.stringify(now) !== was : now?.round !== s.round);
        else { ok = true; took(got); }
      } catch (err) {
        if (/^STALE/.test(err?.code)) { warn = { text: "这一层刚变过，看看新的再点。" }; await refresh(scope); } else warn = why(scope, err);
        if (!view) notify("warn", warn.text);
      }
      busy = "";
      view?.paint();
      return ok;
    }
    const show = (scope, id) => play(scope, id, () => bound(state(scope)) === id);
    /** 一口气走到开播：只有一部的那层没什么可选，直接定下。本来就在放的不动它，房间里上一部没放完也不打断。 */
    async function go(scope, op, more) {
      if (op && !await step(scope, op, more)) return;
      const s = state(scope);
      if (s?.phase === "choosing" && layer(s).kind === "watch" && !await step(scope, "resolve")) return;
      const id = bound(state(scope));
      if (id != null && airing(scope, id) !== "on" && (!inRoom(scope) || free(scope))) show(scope, id);
    }
    /** 一个人看，片子自己放到头就算过了这一层，每层只报一次。房间里只替房主把地图摊开，看没看完还是房主说。 */
    function ended() {
      if (st.room.active && st.room.following) {
        const s = state("room");
        if (boss("room") && bound(s) != null && String(bound(s)) === current("room")) due("room", `第 ${s.level} 层放完了`, "下一层");
        return;
      }
      const id = bound(mine);
      if (id == null || busy || st.role === "player" || told === mine.round || String(id) !== current("personal")) return;
      told = mine.round;
      step("personal", "complete");
    }

    /** 列表上面那条细入口，平时只占一行字。片子不够也留着，说清楚还差几部。 */
    function strip(scope) {
      const s = state(scope), lack = MIN - items(scope).length;
      const row = (cls, art, text, note) => `<button type="button" class="sp-strip${cls}" data-act="drawer-route" data-scope="${scope}">${pixel(art)}<b>${text}</b><small>${note}</small>${icon("right", 13)}</button>`;
      if (walking(s)) {
        const { kind } = layer(s);
        return row(" live", PRIZE[kind], `放映路线 · 第 ${s.level} / ${s.layers.length} 层`, s.phase === "watching" ? "正在看这一层" : { fork: "二选一", blind: "等着开盲盒", watch: "接着放下一部" }[kind]);
      }
      if (s?.phase === "finished") return row("", "star", "路线走完了", "看看战报");
      if (!s || !boss(scope)) return "";
      return lack > 0 ? row(" short", "compass", "今晚怎么排", `再加 ${lack} 部就能排`) : row("", "compass", "今晚怎么排", "点开就有一条路线");
    }

    function mount(root, scope) {
      let closed = false, draft = null, held = null, picks = null, open = false, again = false, asked = false;       // 排线：草稿、拿起来等着换的那部、自己挑的
      let sure = false, shown = "", report = null, road = null, seen = "", url = "", name = "", take = null, session = st.room.session;
      const room = inRoom(scope), share = () => st.player?.capabilities?.share_text === true;
      warn = null;
      root.innerHTML = `<div class="lib-head"><strong class="ser-title"></strong><span class="sp-shelf"></span><button type="button" class="yqk-btn quiet icon" aria-label="关闭" title="关闭 (Esc)" data-act="drawer-close">${icon("close", 15)}</button></div><div class="sp-body" tabindex="-1"></div><div class="sp-foot"></div>`;
      const head = root.querySelector(".ser-title"), rack = root.querySelector(".sp-shelf"), body = root.querySelector(".sp-body"), foot = root.querySelector(".sp-foot");
      const btn = (op, text, cls = "plain", off = false) => { const b = make("button", "yqk-btn sm " + cls, text); b.type = "button"; b.dataset.sp = op; b.disabled = Boolean(busy) || off; return b; };
      const say = text => make("p", "bal-say", text);

      // ------------------------------------------------ 地图：开场在最下面，压轴在最上面
      function spot({ ink, text, full, sub, cls = "", op, value, pressed }) {
        const el = make(op ? "button" : "div", "sp-node " + cls), mark = make("i");
        if (op) { el.type = "button"; el.dataset.sp = op; el.disabled = Boolean(busy); if (value != null) el.dataset.value = value; if (pressed != null) el.setAttribute("aria-pressed", String(pressed)); }
        if (full) el.title = full;
        mark.innerHTML = `<svg class="sp-ink" viewBox="0 0 24 24" aria-hidden="true">${INK[ink]}</svg>` + (/\b(on|mine)\b/.test(cls) ? RING : /\bmiss\b/.test(cls) ? CROSS : "");
        el.append(mark, make("b", "", text));
        if (sub) el.append(make("small", "", sub));
        return el;
      }
      function chart(layers, s) {
        const map = make("div", "sp-map"), n = layers.length, run = boss(scope), choosing = s?.phase === "choosing", was = last[scope];
        const ids = [...new Set([...layers.flatMap(l => l.ids), ...(s?.path || []).map(x => x.selected)])], twin = (id, of) => ids.some(x => x !== id && of(x) === of(id));
        const full = id => title(scope, id), cut = id => brief(full(id)), row = id => s ? rows[scope].no.get(id) : items(scope).findIndex(it => idOf(scope, it) === id) + 1;
        // 截短以后撞名的写全名；全名也一样的（没有片名的链接），写上是片单里第几条
        const film = (id, more) => ({ text: !twin(id, cut) ? cut(id) : !twin(id, full) || !row(id) ? full(id) : `${full(id)}（第 ${row(id)} 条）`, full: full(id), ...more });
        map.innerHTML = '<svg class="sp-wires" aria-hidden="true"></svg>';
        map.style.setProperty("--n", n);
        layers.forEach(({ kind, ids }, i) => {
          const step = s?.path[i], end = i === n - 1, here = walking(s) && i === s.level - 1, ink = end ? "last" : "film", line = make("div", `sp-layer ${kind}` + (end ? " end" : "") + (here ? " now" : s && !step ? " later" : ""));
          let all;
          if (step) {                                        // 走过的画个圈，没走的那条划掉
            const fresh = was?.phase === "choosing" && was.level === i + 1 && s.phase === "watching", got = film(step.selected, { ink, cls: "on" + (fresh ? kind === "blind" ? " flip" : " hit" : "") });
            const air = airing(scope, step.selected);
            if (here) Object.assign(got, air ? { sub: air === "on" ? "正在放" : "放完了" } : room ? { sub: free(scope) ? "还没放" : "排在下一位" } : { sub: "点它就放", op: "play", cls: got.cls + " hot" });
            all = kind === "fork" ? ids.map(id => id === step.selected ? got : film(id, { ink, cls: "miss" })) : [got];
          } else if (!s) {                                   // 还在排：点两部换位置
            all = kind === "blind" ? [{ ink: "ask", text: end ? "压轴盲盒" : "盲盒", sub: ids.length ? `${ids.length} 部里抽一部` : "大家匿名塞" }]
              : ids.map((id, k) => film(id, { ink, op: "swap", value: i + ":" + k, cls: held === i + ":" + k ? "mine" : "", sub: i ? "" : airing(scope, id) === "on" ? "正在放" : "从这里开始" }));
          } else if (kind === "blind") {
            all = [here ? { ink: "ask", cls: "hot", text: s.pool ? `盒里有 ${s.pool} 部` : "盒子还空着", ...(run && s.pool ? { op: "resolve", sub: room ? "点开看看是哪部" : "点开就放" } : {}) } : { ink: "ask", text: end ? "压轴盲盒" : "盲盒" }];
          } else if (kind === "fork" && here) {              // 一个人点了就走这边；房间里点一下是投票
            all = ids.map((id, k) => film(id, room ? { ink, cls: s.picked === k + 1 ? "mine" : "hot", sub: `${s.votes[k]} 票` + (s.picked === k + 1 ? "，你投的" : ""), ...(s.eligible ? { op: "pick", value: k + 1, pressed: s.picked === k + 1 } : {}) } : { ink, cls: "hot", sub: "点它就放", op: "take", value: k + 1 }));
          } else all = ids.map(id => film(id, here ? { ink, cls: "hot", ...(room ? {} : { sub: "点它就放", op: "resolve" }) } : { ink }));
          line.setAttribute("role", "group");
          line.setAttribute("aria-label", `第 ${i + 1} 层，${KIND[kind]}`);
          line.append(...all.map(spot));
          if (kind === "fork") line.children[1].before(make("em", "", step ? "" : "或"));
          else line.style.marginLeft = [-18, 22, -30, 26, 0][i] + "px";       // 单个的左右错开一点，像手画的
          map.append(line);
        });
        if (s?.phase === "finished") map.append(make("span", "sp-seal" + (was && was.phase !== "finished" ? " stamp" : ""), "登顶"));
        road = { layers, s };
        return map;
      }
      /** 第 i 层走的是哪一边。还没定就是 null。 */
      const went = ({ layers, s }, i) => { const step = s?.path[i]; return !step ? null : layers[i].kind === "fork" ? layers[i].ids.indexOf(step.selected) : 0; };
      /** 线照节点落在哪来画，片名写一行还是两行都接得上。 */
      function trace() {
        const map = !closed && body.querySelector(".sp-map"), w = map?.clientWidth, h = map?.clientHeight;
        if (!w || !road) return;
        const rows = [...map.querySelectorAll(".sp-layer")].map(row => [...row.querySelectorAll(".sp-node")].map(n => ({ x: n.firstChild.offsetLeft + n.firstChild.offsetWidth / 2, top: n.firstChild.offsetTop - 3, foot: n.offsetTop + n.offsetHeight + 3 })));
        let d = "";
        for (let i = 0; i < rows.length - 1; i++) {
          const from = went(road, i), to = went(road, i + 1);
          rows[i].forEach((a, j) => rows[i + 1].forEach((b, k) => {
            const cls = from != null && j !== from || to != null && k !== to ? "miss" : to != null ? "on" : from != null && road.s.path[i].reward ? "next" : "", bend = (a.top - b.foot) * (rows[i].length > 1 && rows[i + 1].length > 1 ? .12 : .55);       // 岔路接岔路画成直的叉，不然几条线糊在一起
            d += `<path class="${cls}" d="M${a.x} ${a.top}C${a.x} ${a.top - bend} ${b.x} ${b.foot + bend} ${b.x} ${b.foot}"/>`;
          }));
        }
        const svg = map.firstChild;
        svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
        svg.innerHTML = `<filter id="sp-rough" filterUnits="userSpaceOnUse" x="0" y="0" width="${w}" height="${h}"><feTurbulence type="fractalNoise" baseFrequency=".045" numOctaves="2" seed="7"/><feDisplacementMap in="SourceGraphic" scale="4"/></filter><g filter="url(#sp-rough)">${d}</g>`;
      }
      /** 标题旁边的遗物架：每层一格，过了那层就亮起来。 */
      function shelf(s) {
        const was = last[scope];
        return s.layers.map((l, i) => {
          const kind = PRIZE[l.kind], own = Boolean(s.path[i]?.reward), slot = make("span", own ? was?.level === i + 1 && !was.path[i]?.reward ? "own gain" : "own" : "");
          slot.innerHTML = pixel(kind);
          slot.title = own ? `第 ${i + 1} 层拿到的${RELIC[kind]}` : `过了第 ${i + 1} 层拿${RELIC[kind]}`;
          return slot;
        });
      }

      // ------------------------------------------------ 几个样子
      /** 不用挑就有一条：正在放的打头，没看过的照片单顺序接上。random 是「换一条」。 */
      function ready(random) {
        const all = items(scope), now = all.find(it => airing(scope, it.id) === "on"), rest = all.filter(it => it !== now), fresh = rest.filter(it => !it.played), pool = fresh.length + (now ? 1 : 0) < MIN ? rest : fresh;
        return [...(now ? [now] : []), ...(random ? mix(pool) : pool)].slice(0, QUICK).map(it => idOf(scope, it));
      }
      function choosing(parts, talk, acts) {
        const box = make("div", "sp-picks");
        head.textContent = "自己挑";
        parts.push(say("按想看的顺序点。第一部开场，中间两两分岔，剩下的进盲盒。"));
        for (const it of [...items(scope)].sort((a, b) => Boolean(a.played) - Boolean(b.played))) {
          const id = idOf(scope, it), at = picks.indexOf(id), b = make("button", "sp-pick");
          b.type = "button"; b.dataset.sp = "add"; b.dataset.value = id; b.title = label(it); b.setAttribute("aria-pressed", String(at >= 0));
          b.disabled = Boolean(busy) || at < 0 && picks.length >= MAX;
          b.append(make("i", "yqk-num", at < 0 ? "" : at + 1), make("span", "", label(it)), make("small", "", it.played ? "看过" : ""));
          box.append(b);
        }
        parts.push(box);
        acts.push(btn("none", "清空", "quiet", !picks.length), btn("plan", picks.length < MIN ? `挑了 ${picks.length} 部，至少 ${MIN} 部` : `排好了（${picks.length} 部）`, "primary", picks.length < MIN));
      }
      function preview(parts, talk, acts) {
        const first = draft[0].ids[0];
        head.textContent = "今晚怎么排";
        parts.push(chart(draft.map(l => l.kind === "blind" && open ? { kind: "blind", ids: [] } : l), null));
        talk.push(say(held ? "再点一部，和它换位置。" : airing(scope, first) === "on" ? "从正在放的走起。点两部可以换位置。" : room && !free(scope) ? "第一部会排到下一位。点两部可以换位置。" : "出发就放第一部。点两部可以换位置。"));
        if (room) { const b = make("button", "mark-more", "盲盒留空，让大家匿名往里塞"); b.type = "button"; b.dataset.sp = "open"; b.setAttribute("role", "checkbox"); b.setAttribute("aria-checked", String(open)); talk.push(b); }
        acts.push(btn("mine", "自己挑", "quiet"), btn("other", "换一条"), btn("start", "出发", "primary"));
      }
      function drop(talk, s) {                               // 房间盲盒：每人塞一部，照旧只收公开的播放页
        if (!s.eligible) return;
        if (s.submitted) return talk.push(say("你的已经塞进去了，开盒前谁也看不到是哪部。"));
        const f = make("form", "bal-form"), said = make("small", "bal-said"), send = make("button", "yqk-btn primary sm", "塞进去");
        f.innerHTML = `<input class="yqk-input" name="url" type="${share() ? "text" : "url"}" inputmode="url" required spellcheck="false" autocomplete="off" aria-label="想看的视频链接" placeholder="匿名塞一部：B 站或 YouTube 链接"><input class="yqk-input" name="title" maxlength="60" autocomplete="off" aria-label="给它起个名" placeholder="给它起个名，可以不填">`;
        f.elements.url.value = url; f.elements.title.value = name;
        said.setAttribute("role", "status");
        take = global.YqkLinks.accept(f.elements.url, { client, on: share, say(text) { said.textContent = text; } });
        f.elements.url.after(send, said);
        send.disabled = Boolean(busy);
        talk.push(f);
      }
      function walk(parts, talk, acts, s) {
        const { kind } = layer(s), run = boss(scope), top = s.level === s.layers.length;
        head.textContent = `第 ${s.level} / ${s.layers.length} 层`;
        parts.push(chart(s.layers, s));
        if (room && !s.eligible) talk.push(say("你进来之前就开局了，这一轮先旁观。"));
        if (run) acts.push(btn("cancel", sure ? "确定不走了？" : "不走了", sure ? "danger" : "quiet"));
        if (s.phase === "watching") {
          const air = airing(scope, bound(s)), idle = !air && free(scope);
          talk.push(say(!room ? air ? "放完自己上一层，想提前走就点看完了。" : "这一层定的是它，点一下就放。" : !air ? idle ? "定好了，等着开场。" : "已经排到下一位，现在放的不受影响。" : run ? "看完了由你往上走，路线不会自己前进。" : "看完以后，由房主点下一层。"));
          if (!run) return;
          if (!air) acts.push(btn("play", "现在放", !room || idle ? "primary" : "plain"));
          acts.push(btn("complete", top ? "看完了，收工" : !room && s.layers[s.level].kind === "watch" ? "看完了，接着放" : "看完了，下一层", air ? "primary" : "plain"));
          return;
        }
        if (kind === "blind" && room) drop(talk, s);
        else if (kind === "fork" && room && s.eligible) talk.push(say("点一边就算投票，可以改。票数一样走左边。"));
        else if (!room) talk.push(say(kind === "fork" ? "选一部，点了就放。" : kind === "blind" ? "抽到哪部就放哪部。" : "这一层只有一部。"));
        if (!run) { if (kind !== "blind" || s.submitted || !s.eligible) talk.push(say(kind === "fork" ? "大家投好以后，由房主来定。" : kind === "blind" ? "等房主开盒。" : "等房主确定这一层。")); }
        else if (kind === "blind") acts.push(btn("resolve", "开盲盒", "primary", !s.pool));
        else if (kind === "watch") acts.push(btn("resolve", room ? "就看这部" : "放这部", "primary"));
        else if (room) acts.push(btn("resolve", "按票数走", "primary", !(s.votes[0] + s.votes[1])));
      }
      function finish(parts, talk, acts, s) {
        head.textContent = "走完了";
        parts.push(chart(s.layers, s));
        if (report == null) { report = ""; ask(scope, "report").then(got => { report = String(got?.markdown || ""); paint(); }, err => { report = null; warn = { text: err?.message || "战报没读出来" }; paint(); }); }
        if (report) {                                        // 战报只当文字显示
          const card = make("div", "sp-report");
          for (const line of report.split("\n")) if (line.trim()) card.append(/^# /.test(line) ? make("strong", "", line.slice(2)) : /^## /.test(line) ? make("em", "", line.slice(3)) : make("p", "", line.replace(/^- /, "")));
          parts.push(card);
          if (report.includes("影片已隐藏")) talk.push(say("本机文件和没有片名的，战报里都写成「影片已隐藏」。"));
        }
        if (boss(scope)) acts.push(btn("again", "再排一条", "quiet", items(scope).length < MIN));
        acts.push(btn("copy", "复制战报", "primary", !report));
      }

      function paint() {
        if (closed) return;
        learn(scope);
        const s = state(scope), list = items(scope), mark = JSON.stringify([s, picks, draft, held, open, again, busy, sure, warn, report, boss(scope), current(scope), free(scope), s && (walking(s) ? [...s.layers.flatMap(l => l.ids), ...s.path.map(x => x.selected)].map(id => title(scope, id)) : list.map(it => [it.id, label(it), it.played]))]);
        if (mark === shown) return;
        shown = mark;
        const f = foot.querySelector("form"), parts = [], talk = [], acts = [], top = body.scrollTop;
        road = null;
        if (f) { url = f.elements.url.value; name = f.elements.title.value; }
        if (warn) { const box = make("div", "sp-warn"); box.setAttribute("role", "alert"); box.append(make("span", "", warn.text)); if (warn.go) { const b = make("button", "yqk-btn sm plain", warn.go[2]); b.type = "button"; b.dataset[warn.go[0]] = warn.go[1]; box.append(b); } parts.push(box); }
        if (!s) { head.textContent = "放映路线"; parts.push(say(room ? "这个房间还不能走放映路线。" : "现在还不能排路线，等播放器连上再试。")); }
        else if (walking(s)) walk(parts, talk, acts, s);
        else if (s.phase === "finished" && !again) finish(parts, talk, acts, s);
        else if (!boss(scope)) { head.textContent = "放映路线"; parts.push(say("等房主排今晚的路线。排好以后，岔路大家投票，盲盒每人能匿名塞一部。")); }
        else if (list.length < MIN) { head.textContent = "今晚怎么排"; parts.push(say(`再加 ${MIN - list.length} 部，就能排出一条路线。`)); }
        else if (picks) choosing(parts, talk, acts);
        else if (draft) preview(parts, talk, acts);
        else { head.textContent = "今晚怎么排"; if (!asked) { asked = true; queueMicrotask(() => plan(ready())); } }
        const on = root.contains(document.activeElement) && document.activeElement, was = on && [on.name, on.dataset?.sp, on.dataset?.value];
        rack.replaceChildren(...(s?.layers.length && !again ? shelf(s) : []));
        body.replaceChildren(...parts);
        foot.replaceChildren(...talk, ...acts);
        foot.hidden = !foot.firstChild;
        trace();
        if (on) (was[0] && foot.querySelector(`[name="${was[0]}"]`) || was[1] && [...root.querySelectorAll(`[data-sp="${was[1]}"]`)].find(x => !x.disabled && x.dataset.value === was[2]) || body).focus({ preventScroll: true });
        body.scrollTop = top;
        const row = body.querySelector(".sp-layer.now, .sp-layer"), at = road && (s && !again ? s.round && s.phase + s.level : "draft");       // 换了一层就把那层挪到眼前，草稿从开场看起
        if (row && at && at !== seen) { body.scrollTop = s?.phase === "finished" && !again ? 0 : row.parentElement.offsetTop - body.offsetTop + row.offsetTop - (body.clientHeight - row.offsetHeight) / 2; seen = at; }
        if (!busy) last[scope] = s;
      }

      async function plan(ids) {
        if (busy || closed) return;
        busy = "plan"; warn = null; seen = ""; paint();
        try { draft = (await ask(scope, "plan", { ids })).layers; held = picks = null; }
        catch (err) { warn = why(scope, err); draft = null; picks = ids.filter(id => items(scope).some(it => idOf(scope, it) === id)); }
        busy = "";
        paint();
      }
      async function start() {
        await go(scope, "start", { layers: draft.map(l => l.kind === "blind" && open && room ? { kind: "blind", ids: [] } : l) });
        if (!closed && draft && items(scope).length >= MIN && draft.some(l => l.ids.some(id => !items(scope).some(it => idOf(scope, it) === id)))) { const said = warn; await plan(ready()); warn = said && { text: "有一部刚离开片单，重新排了一条。" }; paint(); }
      }
      function swap(at) {
        if (held == null || held === at) { held = held === at ? null : at; return paint(); }
        const [a, i] = held.split(":").map(Number), [b, k] = at.split(":").map(Number), next = draft.map(l => ({ ...l, ids: [...l.ids] }));
        [next[a].ids[i], next[b].ids[k]] = [next[b].ids[k], next[a].ids[i]];
        draft = next; held = null;
        paint();
      }
      async function copy() {
        try { await client.request("window.copy_text", { text: report }); notify("ok", "战报已复制"); }
        catch (_) { notify("warn", "没能复制，请选中文字自己复制"); }
      }
      async function click(e) {
        const t = e.target.closest("[data-sp]"), op = t?.dataset.sp, value = t?.dataset.value;
        if (!t || t.disabled) return;
        if (op !== "cancel") sure = false;
        if (op === "add") { const id = room ? Number(value) : value, at = picks.indexOf(id); if (at >= 0) picks.splice(at, 1); else if (picks.length < MAX) picks.push(id); paint(); }
        else if (op === "none") { picks = []; paint(); }
        else if (op === "mine") { picks = draft.flatMap(l => l.ids); held = null; body.scrollTop = 0; paint(); }
        else if (op === "plan") plan(picks);
        else if (op === "other") plan(ready(true));
        else if (op === "swap") swap(value);
        else if (op === "open") { open = !open; paint(); }
        else if (op === "start") start();
        else if (op === "take") { if (await step(scope, "pick", { choice: Number(value) })) go(scope, "resolve"); }
        else if (op === "pick") step(scope, "pick", { choice: Number(value) });
        else if (op === "cancel") { if (sure) { sure = false; step(scope, "cancel"); } else { sure = true; paint(); } }
        else if (op === "play") show(scope, bound(state(scope)));
        else if (op === "again") { again = true; asked = false; draft = warn = null; paint(); }
        else if (op === "copy") copy();
        else if (op === "unchain") call("room.chain", { op: "cancel", room_session: st.room.session, round: st.room.chain?.round }).then(() => { warn = null; paint(); }, err => { warn = { text: err?.message || "没能结束接龙" }; paint(); });
        else go(scope, op);
      }
      async function submit(e) {
        e.preventDefault();
        const called = e.target.elements.title, got = await take();
        if (!got || closed) return;
        const text = called.value.trim();
        if (await step(scope, "submit", { url: global.YqkBallot.tidy(got), ...(text ? { title: text } : {}) })) { url = name = ""; }
      }
      root.addEventListener("click", click);
      root.addEventListener("submit", submit);
      const watcher = new ResizeObserver(() => requestAnimationFrame(trace));       // 面板拉宽拉窄，线跟着重画
      watcher.observe(root);
      refresh(scope);
      view = { scope, paint,
        changed(where) {
          if (where && where !== scope) return;
          if (room && session !== st.room.session) { session = st.room.session; draft = held = picks = report = warn = null; again = open = asked = false; }       // 换了房间，草稿作废
          if (walking(state(scope))) { draft = held = picks = report = null; again = asked = false; }
          paint();
        },
        destroy() { closed = true; view = null; watcher.disconnect(); root.removeEventListener("click", click); root.removeEventListener("submit", submit); } };
      paint();
      return view;
    }
    return { strip, mount, refresh, took, ended, live: scope => walking(state(scope)),
      changed(where) { if (state("room")) learn("room"); for (const look of [...waits]) look(); view?.changed(where); } };
  }
  global.YqkSpire = { create, pixel, brief };
})(window);
