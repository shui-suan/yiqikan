/* 房间宾果 · 草稿只留在抽屉里。大家用同一张卡，各自盖章，以服务器快照为准。 */
(function (global) {
  "use strict";
  const themes = {
    horror: ["恐怖片套路", "手电闪烁 主动落单 镜子里有人 背后有手 门自己开了 手机没信号 猫吓人一跳 躲进柜子 忽然安静 别往下看 地板吱呀 回头没人 蜡烛熄灭 诡异童谣 又停电了"],
    drama: ["狗血烂片名场面", "大雨中告白 摔倒亲上 失忆了 偷听半句话 竟是亲戚 绝症诊断书 支票甩脸 他有苦衷 摔门而去 车站错过 全场鼓掌 霸总包场 撞见拥抱 电话挂断 误会上热搜"],
    anime: ["热血动漫定番", "喊招式名 开始回忆 眼镜反光 伙伴的羁绊 最后一击 还能站起来 师父登场 头发变色 背景曲响了 转身不看爆炸 一拳打飞 解开封印 反派讲解 修炼蒙太奇 比赛倒计时"],
    daily: ["轻松日常随机", "有人迟到 一起吃饭 发呆看天 趴桌睡觉 发现小猫 传来笑声 举杯碰杯 分享耳机 车窗倒影 夕阳染红天 撑同一把伞 跑着赶车 偶遇熟人 刚好来电 夜里散步"],
  };
  const lines = [7, 56, 448, 73, 146, 292, 273, 84];
  function draw(theme, previous) {
    const bag = themes[theme][1].split(" ");
    for (let i = 0; i < 9; ++i) {
      const j = i + Math.floor(Math.random() * (bag.length - i));
      [bag[i], bag[j]] = [bag[j], bag[i]];
    }
    if (previous && previous.every((v, i) => bag[i] === v)) bag[0] = bag[9];
    return bag.slice(0, 9);
  }
  function valid(text) {
    if (!text || text.length > 32 || [...text].length > 16) return false;
    const check = text.normalize("NFKC").replace(/[\u200d\ufe00-\ufe0f\u{e0100}-\u{e01ef}]/gu, "");
    if (!check.trim() || /[\p{Cc}\p{Cs}\p{Zl}\p{Zp}\p{Cf}<>/\\=@{}\u2044\u2215]|%[\da-f]{2}|&(?:#|[a-z0-9]+;)|\]\s*\(/iu.test(check)) return false;
    if (/[a-z]\.\w|\w\.[a-z]|[a-z\d]。[a-z]{2,}\b|[a-z_-]+\s*:|\d+\.\d+\.\d+/iu.test(check)) return false;
    return !/\d{7,}|(?:\d[ +()-]*){10}|(?:cookie|token|secret|password)\b|邀请码|连接码|密码|口令|yqk\s*\d+\s*[-‐‑‒–—−:]|bearer\s+\S/iu.test(check);
  }
  function el(tag, cls, text) {
    const node = document.createElement(tag);
    node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }
  // 双窗的声音可能由另一端负责，因此跟着房间更新，不能只在打开抽屉时触发。
  const heard = new WeakMap();
  function sound(room, foley) {
    const b = room.bingo;
    if (!room.active || !room.party || !b) { heard.delete(room); return; }
    const scene = JSON.stringify([room.session, room.currentItemId, b.id]), prev = heard.get(room);
    const ring = prev?.scene === scene && b.players.some(p => prev.counts.has(p.name) && prev.counts.get(p.name) < p.lines);
    heard.set(room, { scene, counts: new Map(b.players.map(p => [p.name, p.lines])) });
    if (ring) foley?.play("bingo");
  }

  function mount(root, { st, call, notify, icon }) {
    const { session, currentItemId } = st.room;
    let theme = "daily", draft, editing = false, confirmStop = false;
    let closed = false, gameId, pending, lastState, lastLines = new Map();
    const available = () => st.room.active && st.room.party && session === st.room.session &&
      currentItemId != null && String(st.room.currentItemId) === String(currentItemId);
    const game = () => available() && st.room.bingo || null;
    const canStop = b => b && (b.by === st.room.me || st.room.isHost || st.room.hosting);
    root.innerHTML = '<div class="lib-head"><strong class="ser-title">看片宾果</strong><button type="button" class="yqk-btn quiet icon" aria-label="关闭" title="关闭 (Esc)" data-act="drawer-close">' +
      icon("close", 15) + '</button></div><div class="bg-body"></div>';
    const body = root.querySelector(".bg-body"), grid = el("div", "bg-grid"), bar = el("div", "bg-bar");
    const headline = el("strong", "bg-head"), hint = el("div", "bg-hint"), score = el("div", "bg-score");
    hint.setAttribute("role", "status");
    const button = (op, text, style = "quiet") => {
      const b = el("button", "yqk-btn sm " + style, text);
      b.type = "button";
      b.dataset.bg = op;
      return b;
    };
    const start = button("start", "一起开局", "primary"), edit = button("edit", "改格子"),
      stop = button("stop", "结束这局"), shuffle = button("shuffle", "重抽", "plain");
    const select = el("select", "bg-theme");
    select.setAttribute("aria-label", "宾果题库");
    for (const [id, [label]] of Object.entries(themes)) select.add(new Option(label, id));
    select.value = theme;
    const toolbar = el("div", "bg-toolbar"), foot = el("div", "bg-foot");
    toolbar.append(select, shuffle);
    bar.append(headline, stop);
    foot.append(edit, start);
    body.append(toolbar, bar, grid, hint, foot, score);

    function check() {
      const cells = draft.map(s => s.trim());
      let reason = "";
      cells.forEach((s, i) => {
        const invalid = !valid(s), duplicate = cells.indexOf(s) !== i;
        if (invalid || duplicate) {
          reason ||= invalid ? "每格限 1–16 字，请去掉链接、标记和隐私信息" : "换个说法吧，有两格重复了";
        }
        grid.children[i].setAttribute("aria-invalid", String(invalid || duplicate));
      });
      hint.textContent = reason || (editing ? "每格 1–16 字，大家会拿到同一张卡" : "遇到就盖章，横、竖、斜连成一线就赢");
      hint.classList.toggle("invalid", !!reason);
      start.disabled = edit.disabled = !!reason || !!pending;
      return !reason;
    }

    function paintCells(cells) {
      grid.replaceChildren(...cells.map((value, index) => {
        const node = el(editing ? "textarea" : "button", "bg-cell");
        node.dataset.bgCell = index;
        if (editing) {
          node.rows = 3;
          node.spellcheck = false;
          node.autocomplete = "off";
          node.value = value;
          node.setAttribute("aria-label", "第 " + (index + 1) + " 格");
        } else {
          node.type = "button";
          node.append(el("span", "bg-word", value));
          node.setAttribute("aria-label", (gameId ? "" : "修改第 " + (index + 1) + " 格，") + value);
        }
        return node;
      }));
    }

    function preview(focus = -1) {
      hint.classList.remove("bg-win");
      score.replaceChildren();
      paintCells(draft);
      edit.textContent = editing ? "改好了" : "改格子";
      check();
      if (focus >= 0) { grid.children[focus].focus(); grid.children[focus].select(); }
    }
    function redeal() {
      if (gameId || pending) return;
      theme = select.value;
      editing = false;
      draft = draw(theme, draft);
      preview();
    }
    function row(p, fresh) {
      const r = el("div", "bg-peer"), mini = el("span", "bg-mini");
      mini.setAttribute("aria-hidden", "true");
      for (let i = 0; i < 9; i++) mini.append(el("i", (p.mask >> i) & 1 ? "hit" : ""));
      const count = p.mask.toString(2).replace(/0/g, "").length;
      const mine = p.name === st.room.me;
      const result = p.lines && !mine ? "BINGO！ · " + p.lines + " 线" : count + " / 9";
      r.append(mini, el("span", "bg-name", mine ? "我" : p.name), el("b", "bg-result", result));
      r.classList.toggle("winner", p.lines > 0);
      r.classList.toggle("new-line", fresh);
      return r;
    }

    function changed() {
      if (closed) return;
      if (!available()) {
        body.replaceChildren(el("p", "bg-hint", "已离开这场放映，回到房间再开局吧"));
        destroy();
        return;
      }
      const b = game(), key = JSON.stringify([b, st.room.me, canStop(b)]);
      if (lastState === key) return;
      lastState = key;
      const next = b?.id || null, newRound = next !== gameId;
      if (newRound) {
        gameId = next;
        editing = confirmStop = false;
        lastLines.clear();
        toolbar.hidden = foot.hidden = !!b;
        bar.hidden = score.hidden = !b;
        grid.classList.toggle("live", !!b);
        if (!b) {
          draft = draw(theme);
          return preview();
        }
        paintCells(b.cells);
        hint.classList.remove("invalid");
        stop.textContent = "结束这局";
      }
      if (!b) return;
      stop.hidden = !canStop(b);
      headline.textContent = themes[b.theme][0];
      const me = b.players.find(p => p.name === st.room.me), mask = me?.mask || 0;
      const winning = lines.reduce((acc, l) => (mask & l) === l ? acc | l : acc, 0);
      for (let i = 0; i < 9; ++i) {
        const cell = grid.children[i];
        cell.setAttribute("aria-pressed", String(!!(mask & (1 << i))));
        cell.classList.toggle("linked", !!(winning & (1 << i)));
      }
      hint.classList.toggle("bg-win", !!winning);
      hint.textContent = winning ? "✦  BINGO！  ·  " + me.lines + " 条连线  ✦" : "点格子盖章，再点一次撤回";
      const counts = new Map();
      const players = me ? [me, ...b.players.filter(p => p !== me)] : b.players;
      score.replaceChildren(...players.map(p => {
        const fresh = lastLines.has(p.name) && p.lines > lastLines.get(p.name);
        counts.set(p.name, p.lines);
        return row(p, fresh);
      }));
      lastLines = counts;
    }

    async function send(op, fields) {
      if (closed || pending || !available()) return;
      const request = pending = { room_session: session, room_item_id: String(currentItemId), op, ...fields };
      start.disabled = edit.disabled = shuffle.disabled = select.disabled = true;
      try {
        await call("room.bingo", request);
      } catch (err) {
        if (!closed && available()) notify("warn", err?.message || "这一手没记上，再试一次");
      } finally {
        pending = null;
        select.disabled = shuffle.disabled = false;
        if (!closed && !gameId) check();
      }
    }

    function click(e) {
      const node = e.target.closest("[data-bg],[data-bg-cell]");
      if (!node || node.disabled || closed || pending || !available() || gameId !== (game()?.id || null)) return;
      if (gameId) {
        if (node.dataset.bg === "stop" && canStop(game())) {
          if (confirmStop) return send("stop", {id:gameId});
          confirmStop = true;
          stop.textContent = "确认结束？";
          return;
        }
        if (node.dataset.bgCell != null) {
          confirmStop = false;
          stop.textContent = "结束这局";
          send("mark", { id:gameId, index:Number(node.dataset.bgCell) });
        }
      } else if (node.dataset.bg === "shuffle") redeal();
      else if (node.dataset.bg === "edit") { editing = !editing; preview(); }
      else if (node.dataset.bg === "start" && check()) send("start", { theme, cells:draft.map(s => s.trim()) });
      else if (node.dataset.bgCell != null && !editing) { editing = true; preview(Number(node.dataset.bgCell)); }
    }
    function input(e) {
      if (!editing || !e.target.matches("textarea")) return;
      draft[Number(e.target.dataset.bgCell)] = e.target.value;
      check();
    }
    function destroy() {
      closed = true;
      body.removeEventListener("click", click);
      select.removeEventListener("change", redeal);
      grid.removeEventListener("input", input);
    }
    body.addEventListener("click", click);
    select.addEventListener("change", redeal);
    grid.addEventListener("input", input);
    changed();
    return { changed, destroy };
  }
  global.YqkBingo = { mount, sound };
})(window);
