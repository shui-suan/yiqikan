/* 放映路线：从片单里挑几部排成三到五层的路，画成一张羊皮纸地图，从下往上一层一层爬。
 * 走到哪、几票、抽中谁都由后端说了算，这里只画图和发话。定了哪部不等于开播，看没看完也由人来点。
 * 没开的盲盒只知道里面有几部。房间里点了先等房间回话，不自己先改。
 */
(function (global) {
  "use strict";
  const MIN = 3, MAX = 12, STEP = 88, HEAD = 40, FOOT = 34; // 挑几部；地图一层多高，顶上和底下各留多少
  const KIND = { watch: "放映", fork: "岔路", blind: "盲盒" }, RELIC = { star: "星章", compass: "罗盘", moon: "月石" };
  const make = (tag, cls, text) => { const el = document.createElement(tag); if (cls) el.className = cls; if (text != null) el.textContent = text; return el; };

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

  /** call(动作, 参数) 发给房间，label(影片) 取片名，play(范围, 编号) 去放它，changed() 列表上的入口要重画。 */
  function create({ st, client, call, icon, label, notify, play, changed }) {
    let mine = null, asking = false, view = null;            // mine 是一个人走的路线。没问到就是 null，入口不出现
    const names = new Map();                                 // 排过的片名先记着，片单翻页或者移走以后还写得出来
    const inRoom = scope => scope === "room";
    const state = scope => inRoom(scope) ? st.room.active && st.room.spire || null : mine;
    const items = scope => inRoom(scope) ? st.room.playlist || [] : st.queue.items;
    const boss = scope => !inRoom(scope) || Boolean(st.room.isHost || st.room.hosting);
    const walking = s => s?.phase === "choosing" || s?.phase === "watching";
    const key = (scope, id) => (inRoom(scope) ? st.room.session : "me") + ":" + id;
    const title = (scope, id) => names.get(key(scope, id)) || "片单里没有这部了";
    const learn = scope => { for (const it of items(scope)) names.set(key(scope, it.id), label(it)); };
    const ask = (scope, op, more = {}) => inRoom(scope) ? call("room.spire", { op, room_session: st.room.session, ...more }) : client.request("spire.session", { op, ...more });

    function took(next) {
      if (JSON.stringify(next) === JSON.stringify(mine)) return;
      mine = next;
      view?.changed("personal");
      changed();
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

    /** 列表上面那条细入口。没排的时候只占一行字。 */
    function strip(scope) {
      const s = state(scope), live = walking(s);
      if (!s || !live && s.phase !== "finished" && (items(scope).length < MIN || !boss(scope))) return "";
      const kind = live ? s.layers[s.level - 1].kind : "fork";
      const text = live ? `放映路线 · 第 ${s.level} 层，共 ${s.layers.length} 层` : s.phase === "finished" ? "路线走完了" : "今晚怎么排";
      const note = !live ? s.phase === "finished" ? "看看战报" : "挑几部排成一条路线" : s.phase === "watching" ? "正在看这一层" : kind === "fork" ? "二选一" : kind === "blind" ? "等着开盲盒" : "这一层待定";
      return `<button type="button" class="sp-strip${live ? " live" : ""}" data-act="drawer-route" data-scope="${scope}">${pixel(live ? { watch: "star", fork: "compass", blind: "moon" }[kind] : s.phase === "finished" ? "star" : "compass")}<b>${text}</b><small>${note}</small>${icon("right", 13)}</button>`;
    }

    function mount(root, scope) {
      let closed = false, picks = [], draft = null, held = null, open = false, again = false;       // 挑片和预览
      let waiting = "", sure = false, warn = null, timer = 0, shown = "", before = null, report = null;
      let url = "", name = "", take = null, session = st.room.session, seen = false;
      const share = () => st.player?.capabilities?.share_text === true, now = () => state(scope), mineToRun = () => boss(scope);
      const current = () => String((inRoom(scope) ? st.room.currentItemId : st.currentId) ?? "");
      const idOf = it => inRoom(scope) ? Number(it.id) : String(it.id), fits = id => !inRoom(scope) || Number.isSafeInteger(id) && id > 0;
      root.innerHTML = `<div class="lib-head"><strong class="ser-title"></strong><button type="button" class="yqk-btn quiet icon" aria-label="关闭" title="关闭 (Esc)" data-act="drawer-close">${icon("close", 15)}</button></div><div class="sp-body" tabindex="-1"></div><div class="sp-foot"></div>`;
      const head = root.querySelector(".ser-title"), body = root.querySelector(".sp-body"), foot = root.querySelector(".sp-foot");
      const btn = (op, text, cls = "plain", off = false) => { const b = make("button", "yqk-btn sm " + cls, text); b.type = "button"; b.dataset.sp = op; b.disabled = Boolean(waiting) || off; return b; };
      const say = (text, cls = "bal-say") => make("p", cls, text);

      // ------------------------------------------------ 地图：开场在最下面，压轴在最上面
      const wide = () => Math.min(360, Math.max(232, body.clientWidth - 4));
      /** 这一层的节点横着摆在哪。单个的左右错开一点，像手画的。 */
      const lanes = (kind, i, w) => kind === "fork" ? [w * .13 + (i % 2) * 6, w * .6 + (i % 2) * 6] : [w * [.36, .44, .33, .42, .38][i]];
      const level = (i, n) => HEAD + (n - 1 - i) * STEP + 22;
      /** 第 i 层走的是哪一边。还没定就是 null。 */
      const went = (layers, s, i) => { const step = s?.path[i]; return !step ? null : layers[i].kind === "fork" ? layers[i].ids.indexOf(step.selected) : 0; };
      function wires(layers, s, w, h) {
        const n = layers.length;
        let d = "";
        for (let i = 0; i < n - 1; i++) {
          const from = went(layers, s, i), to = went(layers, s, i + 1), y = level(i, n) - 25, z = level(i + 1, n) + (i + 1 === n - 1 ? 31 : 25);
          lanes(layers[i].kind, i, w).forEach((x, a) => lanes(layers[i + 1].kind, i + 1, w).forEach((v, b) => {
            const cls = from != null && a !== from || to != null && b !== to ? "miss" : to != null ? "on" : from != null && s.path[i].reward ? "next" : "", bend = (a + b + i) % 2 ? 7 : -7;
            d += `<path class="${cls}" d="M${x.toFixed(1)} ${y}Q${((x + v) / 2 + bend).toFixed(1)} ${(y + z) / 2} ${v.toFixed(1)} ${z}"/>`;
          }));
        }
        return `<svg class="sp-wires" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" aria-hidden="true"><filter id="sp-rough" x="-5%" y="-5%" width="110%" height="110%"><feTurbulence type="fractalNoise" baseFrequency=".045" numOctaves="2" seed="7"/><feDisplacementMap in="SourceGraphic" scale="4"/></filter><g filter="url(#sp-rough)">${d}</g></svg>`;
      }
      function spot({ ink, text, sub, cls = "", op, value, pressed }) {
        const el = make(op ? "button" : "div", "sp-node " + cls), mark = make("i"), words = make("span"), b = make("b", "", text);
        if (op) { el.type = "button"; el.dataset.sp = op; el.dataset.value = value; el.disabled = Boolean(waiting); if (pressed != null) el.setAttribute("aria-pressed", String(pressed)); }
        mark.innerHTML = `<svg class="sp-ink" viewBox="0 0 24 24" aria-hidden="true">${INK[ink]}</svg>` + (/\b(on|mine)\b/.test(cls) ? RING : /\bmiss\b/.test(cls) ? CROSS : "");
        b.title = text;
        words.append(b, make("small", "", sub));
        el.append(mark, words);
        return el;
      }
      function chart(layers, s) {
        const n = layers.length, w = wide(), h = HEAD + (n - 1) * STEP + 44 + FOOT, map = make("div", "sp-map"), at = s && s.phase !== "finished" ? s.level - 1 : -1, choosing = s?.phase === "choosing", voting = choosing && s.eligible;
        map.style.cssText = `width:${w}px;height:${h}px`;
        map.innerHTML = wires(layers, s, w, h);
        layers.forEach((layer, i) => {
          const { kind, ids } = layer, step = s?.path[i], end = i === n - 1, row = make("div", "sp-layer" + (end ? " end" : "") + (i === at ? " now" : step?.reward ? " done" : s ? " later" : "")), xs = lanes(kind, i, w);
          const fresh = step && before?.phase === "choosing" && before.level === i + 1 && s.phase === "watching";       // 刚定下来，圈是现画上去的
          const place = i === 0 ? "开场" : end ? "压轴" : "接着放", got = step?.reward ? "拿到" + RELIC[step.reward] : step ? "这一层看它" : "", film = end ? "last" : "film";
          const chosen = id => ({ ink: film, text: title(scope, id), sub: got, cls: "on" + (fresh ? kind === "blind" ? " flip" : " hit" : "") });
          const put = (k, spec) => { const el = spot(spec), left = xs[k] - 24; el.style.cssText = `left:${left.toFixed(1)}px;top:${level(i, n) - 24}px;width:${((kind === "fork" && !k ? w * .55 : w - 6) - left).toFixed(1)}px`; row.append(el); };
          row.setAttribute("role", "group");
          row.setAttribute("aria-label", `第 ${i + 1} 层，${KIND[kind]}`);
          if (kind === "fork") ids.forEach((id, k) => put(k, step ? step.selected === id ? chosen(id) : { ink: film, text: title(scope, id), sub: "没走的岔路", cls: "miss" }
            : i === at && voting ? { ink: film, text: title(scope, id), sub: inRoom(scope) ? `${s.votes[k]} 票` + (s.picked === k + 1 ? "，你投的" : "") : s.picked === k + 1 ? "选了这边" : "点它走这边", op: "pick", value: k + 1, pressed: s.picked === k + 1, cls: s.picked === k + 1 ? "mine" : "hot" }
            : { ink: film, text: title(scope, id), sub: i === at && inRoom(scope) ? s.votes[k] + " 票" : k ? "右边" : "左边", ...(s ? { cls: i === at ? "hot" : "" } : { op: "swap", value: i + ":" + k, cls: held === i + ":" + k ? "mine" : "" }) }));
          else if (kind === "watch") put(0, step ? chosen(ids[0]) : { ink: film, text: title(scope, ids[0]), sub: place, ...(s ? { cls: i === at ? "hot" : "" } : { op: "swap", value: i + ":0", cls: held === i + ":0" ? "mine" : "" }) });
          else put(0, step ? chosen(step.selected) : i === at && choosing ? { ink: "ask", cls: "hot", text: s.pool ? `盒里有 ${s.pool} 部` : "盒子还空着", sub: "开了才知道是哪部" }
            : { ink: "ask", text: end ? "压轴盲盒" : "盲盒", sub: s ? "爬到这层再开" : ids.length ? `${ids.length} 部里抽一部` : "大家投，开了才知道" });
          map.append(row);
        });
        if (s?.phase === "finished") map.append(make("span", "sp-seal" + (before && before.phase !== "finished" ? " stamp" : ""), "登顶"));
        return map;
      }
      /** 顶上的遗物架：每层一格，过了那层就亮起来。 */
      function shelf(s) {
        const el = make("div", "sp-shelf");
        s.layers.forEach((layer, i) => {
          const kind = { watch: "star", fork: "compass", blind: "moon" }[layer.kind], own = Boolean(s.path[i]?.reward), slot = make("span", own ? before && before.level === i + 1 && !before.path[i]?.reward ? "own gain" : "own" : "");
          slot.innerHTML = pixel(kind);
          slot.title = own ? `第 ${i + 1} 层拿到的${RELIC[kind]}` : `过了第 ${i + 1} 层拿${RELIC[kind]}`;
          el.append(slot);
        });
        return el;
      }

      // ------------------------------------------------ 几个样子
      function choosing(parts, acts) {
        const list = items(scope).filter(it => fits(idOf(it))), box = make("div", "sp-picks");
        head.textContent = "今晚怎么排";
        if (list.length < MIN) return parts.push(say(`片单里至少要有 ${MIN} 部才排得成路线。`));
        parts.push(say("按想看的顺序点。第一部开场，中间两两分岔，剩下的进问号。"));
        for (const it of [...list].sort((a, b) => Boolean(a.played) - Boolean(b.played))) {
          const id = idOf(it), at = picks.indexOf(id), b = make("button", "sp-pick");
          b.type = "button"; b.dataset.sp = "add"; b.dataset.value = id; b.setAttribute("aria-pressed", String(at >= 0));
          b.disabled = Boolean(waiting) || at < 0 && picks.length >= MAX;
          b.append(make("i", "yqk-num", at < 0 ? "" : at + 1), make("span", "", label(it)), make("small", "", it.played ? "看过" : ""));
          box.append(b);
        }
        parts.push(box);
        acts.push(btn("lucky", "替我挑", "quiet"), btn("plan", picks.length < MIN ? `挑了 ${picks.length} 部，至少 ${MIN} 部` : `排成路线（${picks.length} 部）`, "primary", picks.length < MIN));
      }
      function preview(parts, acts, talk) {
        head.textContent = "先看看这条路";
        parts.push(chart(draft.map(l => l.kind === "blind" && open ? { kind: "blind", ids: [] } : l), null));
        talk.push(say(held ? "再点一部，和它换位置。" : "点两部可以换位置。盲盒里是哪部，开了才知道。"));
        if (inRoom(scope)) { const b = make("button", "mark-more", "盲盒留空，让大家匿名往里塞"); b.type = "button"; b.dataset.sp = "open"; b.setAttribute("role", "checkbox"); b.setAttribute("aria-checked", String(open)); talk.push(b); }
        acts.push(btn("back", "重新挑", "quiet"), btn("shuffle", "换个顺序"), btn("start", "出发", "primary"));
      }
      function drop(talk, s) {                              // 房间盲盒：每人塞一部，照旧只收公开的播放页
        if (!s.eligible) return;
        if (s.submitted) return talk.push(say("你的已经塞进去了，开盒前谁也看不到是哪部。"));
        const f = make("form", "bal-form"), said = make("small", "bal-said"), go = make("button", "yqk-btn primary sm", "塞进去");
        f.innerHTML = `<input class="yqk-input" name="url" type="${share() ? "text" : "url"}" inputmode="url" required spellcheck="false" autocomplete="off" aria-label="想看的视频链接" placeholder="匿名塞一部：B 站或 YouTube 链接"><input class="yqk-input" name="title" maxlength="60" autocomplete="off" aria-label="给它起个名" placeholder="给它起个名，可以不填">`;
        f.elements.url.value = url; f.elements.title.value = name;
        said.setAttribute("role", "status");
        take = global.YqkLinks.accept(f.elements.url, { client, on: share, say(text) { said.textContent = text; } });
        f.elements.url.after(go, said);
        go.disabled = Boolean(waiting);
        talk.push(f);
      }
      function walk(parts, acts, talk, s) {
        const { kind } = s.layers[s.level - 1], step = s.path[s.level - 1], run = mineToRun(), room = inRoom(scope);
        head.textContent = `第 ${s.level} 层，共 ${s.layers.length} 层`;
        parts.push(shelf(s), chart(s.layers, s));
        if (room && !s.eligible) talk.push(say("你进来之前就开局了，这一轮先旁观。"));
        if (s.phase === "watching") {
          const on = String(step.selected) === current();
          talk.push(say(on ? "正在放这部。看完了再往下走，路线不会自己前进。" : room ? "已经排到下一位，现在放的不受影响。" : "定好了，什么时候放由你。"));
          if (run) acts.push(btn("cancel", sure ? "确定不走了？" : "不走了", sure ? "danger" : "quiet"), ...(on ? [] : [btn("play", "现在放", room && current() ? "plain" : "primary")]), btn("complete", s.level === s.layers.length ? "看完了，收工" : "看完了，往下走", on ? "primary" : "plain"));
          else talk.push(say("看完以后，由房主点下一层。"));
          return;
        }
        if (kind === "blind" && room) drop(talk, s);
        else if (kind === "fork" && room && s.eligible) talk.push(say("点一边就算投票，可以改。票数一样走左边。"));
        if (run) acts.push(btn("cancel", sure ? "确定不走了？" : "不走了", sure ? "danger" : "quiet"), btn("resolve", kind === "fork" ? room ? "按票数走" : "走这边" : kind === "blind" ? "开盲盒" : "就看这部", "primary", kind === "fork" ? !(s.votes[0] + s.votes[1]) : kind === "blind" ? !s.pool : false));
        else if (kind !== "blind" || s.submitted || !s.eligible) talk.push(say(kind === "fork" ? "大家投好以后，由房主来定。" : kind === "blind" ? "等房主开盒。" : "等房主确定这一层。"));
      }
      function finish(parts, acts, talk, s) {
        head.textContent = "今晚的路线走完了";
        parts.push(shelf(s), chart(s.layers, s));
        if (report == null) { report = ""; ask(scope, "report").then(got => { report = String(got?.markdown || ""); paint(); }, err => { report = null; warn = { text: err?.message || "战报没读出来" }; paint(); }); }
        if (report) {                                        // 战报只当文字显示
          const card = make("div", "sp-report");
          for (const line of report.split("\n")) if (line.trim()) card.append(/^# /.test(line) ? make("strong", "", line.slice(2)) : /^## /.test(line) ? make("em", "", line.slice(3)) : make("p", "", line.replace(/^- /, "")));
          parts.push(card);
          if (report.includes("影片已隐藏")) talk.push(say("本机文件和没有片名的，战报里都写成「影片已隐藏」。"));
        }
        if (mineToRun()) acts.push(btn("again", "再排一条", "quiet"));
        acts.push(btn("copy", "复制战报", "primary", !report));
      }

      function paint() {
        if (closed) return;
        learn(scope);
        const s = now(), mark = JSON.stringify([s, picks, draft, held, open, again, waiting, sure, warn, report, mineToRun(), current(), wide(), s && (walking(s) ? [...s.layers.flatMap(l => l.ids), ...s.path.map(x => x.selected)].map(id => title(scope, id)) : items(scope).map(it => [it.id, label(it), it.played]))]);
        if (mark === shown) return;
        shown = mark;
        const f = foot.querySelector("form"), parts = [], acts = [], talk = [], top = body.scrollTop;
        if (f) { url = f.elements.url.value; name = f.elements.title.value; }
        if (warn) { const box = make("div", "sp-warn"); box.setAttribute("role", "alert"); box.append(make("span", "", warn.text)); if (warn.act) box.append(warn.act()); parts.push(box); }
        if (!s) { head.textContent = "放映路线"; parts.push(say(inRoom(scope) ? "这个房间还不能走放映路线。" : "现在还不能排路线，等播放器连上再试。")); }
        else if (walking(s)) walk(parts, acts, talk, s);
        else if (s.phase === "finished" && !again) finish(parts, acts, talk, s);
        else if (!mineToRun()) { head.textContent = "放映路线"; parts.push(say("等房主排今晚的路线。排好以后，岔路大家投票，盲盒每人能匿名塞一部。")); }
        else if (draft) preview(parts, acts, talk);
        else choosing(parts, acts);
        const on = root.contains(document.activeElement) && document.activeElement, was = on && [on.name, on.dataset?.sp, on.dataset?.value];
        body.replaceChildren(...parts);
        foot.replaceChildren(...talk, ...acts);
        foot.hidden = !foot.firstChild;
        if (on) (was[0] && foot.querySelector(`[name="${was[0]}"]`) || was[1] && [...root.querySelectorAll(`[data-sp="${was[1]}"]`)].find(x => !x.disabled && x.dataset.value === was[2]) || body).focus({ preventScroll: true });
        body.scrollTop = top;
        if (walking(s) && (!seen || before?.level !== s.level)) { const spot = body.querySelector(".now .sp-node"), map = spot?.closest(".sp-map"); if (spot) body.scrollTop = map.offsetTop - body.offsetTop + spot.offsetTop - body.clientHeight / 2; seen = true; }
        before = s;
      }

      /** 哪一项正占着，说清楚，再给个去处理的按钮。 */
      function why(err) {
        const link = (act, text) => () => { const b = make("button", "yqk-btn sm plain", text); b.type = "button"; b.dataset.act = act; return b; };
        if (err?.code === "BALLOT_OPEN") return { text: "投票选片还开着，先开牌或取消，再走路线。", act: link("drawer-ballot", "去看投票") };
        if (/^CHAIN/.test(err?.code)) return { text: "大家正在接龙，先结束接龙，再走路线。", ...(mineToRun() && st.room.chain?.round ? { act: () => btn("unchain", "结束接龙") } : {}) };
        return { text: err?.message || "没有成功，请再试一次" };
      }
      async function send(op, more = {}) {
        const s = now();
        if (!s || waiting) return;
        waiting = op; sure = false; warn = null;
        paint();
        clearTimeout(timer);
        timer = setTimeout(() => { waiting = ""; paint(); }, 2500);                          // 等不到也别一直灰着
        try {
          const got = await ask(scope, op, { round: s.round, ...more });
          if (op === "submit") { url = name = ""; foot.querySelector("form")?.reset(); }
          if (!inRoom(scope)) { waiting = ""; took(got); }
        } catch (err) {
          if (closed) return;
          waiting = "";
          if (/^STALE/.test(err?.code)) { warn = { text: "这一层刚变过，看看新的再点。" }; await refresh(scope); } else warn = why(err);
          shown = "";
        }
        paint();
      }
      async function plan(ids) {
        waiting = "plan"; warn = null; paint();
        try { const got = await ask(scope, "plan", { ids }); if (closed) return; draft = got.layers; held = null; }
        catch (err) { if (closed) return; draft = null; warn = why(err); if (err?.code === "SPIRE_MISSING") picks = picks.filter(id => items(scope).some(it => idOf(it) === id)); }
        waiting = "";
        body.scrollTop = 0;
        paint();
      }
      const mix = list => { const out = [...list]; for (let i = out.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [out[i], out[j]] = [out[j], out[i]]; } return out; };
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
      function click(e) {
        const t = e.target.closest("[data-sp]"), op = t?.dataset.sp, value = t?.dataset.value;
        if (!t || t.disabled) return;
        if (op === "add") { const id = inRoom(scope) ? Number(value) : value, at = picks.indexOf(id); if (at >= 0) picks.splice(at, 1); else if (picks.length < MAX) picks.push(id); warn = null; paint(); }
        else if (op === "lucky") { const all = items(scope).filter(it => fits(idOf(it))), fresh = all.filter(it => !it.played); picks = mix(fresh.length >= MIN ? fresh : all).slice(0, 6).map(idOf); paint(); }
        else if (op === "plan") plan(picks);
        else if (op === "shuffle") plan(picks = mix(picks));
        else if (op === "back") { draft = held = null; paint(); }
        else if (op === "swap") swap(value);
        else if (op === "open") { open = !open; paint(); }
        else if (op === "start") send("start", { layers: draft.map(l => l.kind === "blind" && open && inRoom(scope) ? { kind: "blind", ids: [] } : l) });
        else if (op === "pick") send("pick", { choice: Number(value) });
        else if (op === "cancel" && !sure) { sure = true; paint(); }
        else if (op === "play") { const s = now(); play(scope, s.path[s.level - 1].selected); }
        else if (op === "again") { again = true; picks = []; draft = warn = null; body.scrollTop = 0; paint(); }
        else if (op === "copy") copy();
        else if (op === "unchain") call("room.chain", { op: "cancel", room_session: st.room.session, round: st.room.chain?.round }).then(() => { warn = null; paint(); }, err => { warn = { text: err?.message || "没能结束接龙" }; paint(); });
        else send(op);
      }
      async function submit(e) {
        e.preventDefault();
        const called = e.target.elements.title, got = await take();
        if (!got || closed) return;
        const text = called.value.trim();
        send("submit", { url: global.YqkBallot.tidy(got), ...(text ? { title: text } : {}) });
      }
      root.addEventListener("click", click);
      root.addEventListener("submit", submit);
      const watcher = new ResizeObserver(() => requestAnimationFrame(paint));       // 面板拉宽拉窄，地图跟着重画
      watcher.observe(root);
      refresh(scope);
      paint();
      return view = { scope,
        changed(where) {
          if (where && where !== scope) return;
          if (inRoom(scope) && session !== st.room.session) { session = st.room.session; picks = []; draft = held = report = warn = null; again = open = false; }      // 换了房间，草稿作废
          const s = now();
          if (where) { waiting = ""; clearTimeout(timer); }
          if (walking(s)) { picks = []; draft = held = report = null; again = false; }
          paint();
        },
        destroy() { closed = true; view = null; watcher.disconnect(); clearTimeout(timer); root.removeEventListener("click", click); root.removeEventListener("submit", submit); } };
    }
    return { strip, mount, refresh, took, live: scope => walking(state(scope)), changed: where => view?.changed(where) };
  }
  global.YqkSpire = { create, pixel };
})(window);
