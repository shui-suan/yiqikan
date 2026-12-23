/* 中键拆解：界面从点下的位置炸开，散件悬在后面，几个主要界面变成悬着的卡片。
 * 点一张，卡片就长成那个界面。Esc、再按一次中键或点空白处，散件倒着拼回原样。
 * 动的只有网页里的副本和一张视频静帧。真正的界面不位移，视频窗口只遮盖、不逐帧挪动。
 * 悬着的时候可以自定义：点一下选用或收起，拖动换位置。选择存在本机，两扇窗口共用。
 */
(function (global) {
  "use strict";
  // 这些尽量整块飞，其余按层级拆到够小为止。
  const WHOLE = "button,input,form,h3,.yqk-row,.yqk-seek-stack,.yqk-play-group,.yqk-movie-meta,.yqk-mini-bar," +
    ".yqk-resume-card,.yqk-msg,.yqk-chat-head,.yqk-group-label,.yqk-nav,.yqk-toast-bar,.yqk-stage-banner";
  const LIMIT = 56;
  const FAST = "cubic-bezier(0.12, 0.8, 0.3, 1)", SOFT = "cubic-bezier(0.3, 0, 0.15, 1)";
  const SPRING = "cubic-bezier(0.18, 1.3, 0.4, 1)";
  const rand = (a, b) => a + Math.random() * (b - a);
  const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
  // 等一帧真正画出来。窗口被挡住时不出帧，最多等一会儿。
  const painted = () => Promise.race([wait(400), new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))]);
  const ended = list => Promise.race([Promise.all(list.map(a => a.finished.catch(() => {}))), wait(1200)]);

  function node(cls, parent, text) {
    const el = document.createElement("div");
    el.className = cls;
    if (text != null) el.textContent = text;
    if (parent) parent.append(el);
    return el;
  }

  // 摆哪些、按什么顺序。没见过的新界面按默认来：普通的摆出来，extra 的先不摆。
  const KEY = "yqk.boom";
  function choice() {
    let saved = null;
    try { saved = JSON.parse(localStorage.getItem(KEY)); } catch (e) {}
    const ids = value => Array.isArray(value) ? value.filter(id => typeof id === "string") : [];
    return { order: ids(saved && saved.order), on: ids(saved && saved.on) };
  }
  function arrange(all) {
    const { order, on } = choice();
    const spot = data => { const i = order.indexOf(data.id); return i < 0 ? order.length : i; };
    const list = all.map(data => Object.assign(data, { on: order.includes(data.id) ? on.includes(data.id) : !data.extra }));
    return list.sort((a, b) => spot(a) - spot(b));           // 稳定排序，新界面保持原来的先后，排在最后
  }
  function save(list) {
    try {
      if (!list) localStorage.removeItem(KEY);
      else localStorage.setItem(KEY, JSON.stringify({ order: list.map(d => d.id), on: list.filter(d => d.on).map(d => d.id) }));
    } catch (e) {}
  }

  let names = null;
  // 切换后主题可能由深变浅。拆解层留在原来的配色里，直到收场。
  function freeze(el) {
    if (!names) {
      names = new Set();
      for (const sheet of document.styleSheets) {
        let rules = [];
        try { rules = sheet.cssRules; } catch (e) {}        // file:// 预览读不到，退回跟随页面
        for (const rule of rules) {
          if (!rule.selectorText || !rule.selectorText.includes(":root")) continue;
          for (const name of rule.style) if (name.startsWith("--yqk-")) names.add(name);
        }
      }
    }
    const css = getComputedStyle(document.documentElement);
    for (const name of names) el.style.setProperty(name, css.getPropertyValue(name));
    el.style.colorScheme = css.colorScheme;
  }

  function mount({ shell, slot, st, client, motion, icon, avatar, snapshot, screens, go }) {
    let view = null, waiting = false, seq = 0;
    const follow = new ResizeObserver(() => place());

    // 平时摆出来的。选的那些眼下都没有（比如都要进房间才有）时，退回默认的一套。
    function shown() {
      const all = arrange(screens()), ready = all.filter(data => !data.when);
      let list = ready.filter(data => data.on);
      if (!list.length) list = ready.filter(data => !data.extra);
      // 「搜索片单」开着时，它自己有卡片就标它，没有才标「我的片单」
      if (list.some(data => data.extra && data.here)) for (const data of list) if (!data.extra) data.here = false;
      return list;
    }

    function place() {
      if (!view) return;
      const box = shell.getBoundingClientRect(), { root, cards } = view;
      const W = box.width, H = box.height, narrow = W < 620, n = cards.length;
      for (const k of ["left", "top", "width", "height"]) root.style[k] = box[k] + "px";
      const cols = Math.min(narrow ? 2 : n > 6 ? 4 : 3, Math.max(n, 1));
      const cells = n + (!view.editing && n > 1 && n % cols && cols - n % cols === 1 ? 1 : 0);
      const gap = narrow ? 10 : 18, pad = narrow ? 14 : Math.max(28, W * 0.05);
      const rows = Math.ceil(cells / cols);
      const w = Math.min(narrow ? 220 : 280, (W - pad * 2 - gap * (cols - 1)) / cols);
      const h = Math.min(w * (narrow ? 0.9 : 0.64), (H - (narrow ? 62 : 120) - gap * (rows - 1)) / rows);
      root.classList.toggle("narrow", narrow);
      view.cols = cols;
      const css = view.grid.style;
      css.gridTemplateColumns = `repeat(${cols}, ${w}px)`;
      css.gridAutoRows = h + "px";
      css.gap = gap + "px";
      let at = cells > n ? 1 : 0;                          // 少一张时第一张占两格，不留空洞
      cards.forEach((card, i) => {
        const wide = i === 0 && cells > n;
        card.cell.style.order = i;
        const c = wide ? 0.5 : (i + at) % cols, r = Math.floor((i + (wide ? 0 : at)) / cols);
        card.cell.style.gridColumn = wide ? "span 2" : "";
        card.el.style.setProperty("--ry", ((cols - 1) / 2 - c) * (narrow ? 5 : 6) + "deg");
        card.el.style.setProperty("--rx", (r - (rows - 1) / 2) * 5 + "deg");
        card.el.style.setProperty("--tz", -Math.abs(c - (cols - 1) / 2) * 8 + "px");
      });
    }

    // 照着原界面的层级抄一份。看不见的行只留占位，几百条片单也不会全抄。
    function copy(src, box, clip, parts, hulls, still, depth) {
      const r = src.getBoundingClientRect();
      if (r.width < 1 || r.height < 1) return src.cloneNode(false);
      if (r.right <= clip.left || r.left >= clip.right || r.bottom <= clip.top || r.top >= clip.bottom) {
        const gone = src.cloneNode(false);
        Object.assign(gone.style, { width: r.width + "px", height: r.height + "px", flex: "none", visibility: "hidden" });
        return gone;
      }
      if (src === slot && (still || !slot.firstElementChild)) {
        const out = src.cloneNode(false);
        const cols = Math.max(2, Math.min(6, Math.round(r.width / 190))), rows = Math.max(2, Math.min(4, Math.round(r.height / 150)));
        for (let i = 0; i < cols * rows; i++) {
          const c = i % cols, w = Math.floor(i / cols), tile = node("boom-tile", out);
          Object.assign(tile.style, { left: c / cols * 100 + "%", top: w / rows * 100 + "%", width: 100 / cols + "%", height: 100 / rows + "%" });
          if (still) {
            tile.style.backgroundImage = `url("${still.url}")`;
            tile.style.backgroundSize = `${cols * 100}% ${rows * 100}%`;
            tile.style.backgroundPosition = `${c / (cols - 1) * 100}% ${w / (rows - 1) * 100}%`;
          }
          parts.push({ el: tile, src: null, rect: { left: r.left + c * r.width / cols, top: r.top + w * r.height / rows, width: r.width / cols, height: r.height / rows } });
        }
        hulls.push(out);
        return out;
      }
      const area = r.width * r.height / (box.width * box.height);
      const kids = Array.from(src.children).filter(el => el.offsetWidth > 1 || el.getBoundingClientRect().width > 1);
      const words = Array.from(src.childNodes).some(n => n.nodeType === 3 && n.data.trim());
      if (depth && (!kids.length || words || parts.length >= LIMIT || area < 0.03 || (area < 0.3 && src.matches(WHOLE)))) {
        const out = src.cloneNode(true);
        // 副本不带画布内容和正在输入的文字
        const live = src.querySelectorAll("canvas,input,textarea");
        out.querySelectorAll("canvas,input,textarea").forEach((el, i) => {
          if (el.tagName !== "CANVAS") el.value = live[i].value;
          else if (live[i].width && live[i].height) el.getContext("2d").drawImage(live[i], 0, 0);
        });
        parts.push({ el: out, src, rect: r });
        return out;
      }
      const out = src.cloneNode(false), css = getComputedStyle(src);
      const inner = css.overflowX === "visible" && css.overflowY === "visible" ? clip : {
        left: Math.max(clip.left, r.left), top: Math.max(clip.top, r.top),
        right: Math.min(clip.right, r.right), bottom: Math.min(clip.bottom, r.bottom) };
      for (const child of src.childNodes) {
        if (child.nodeType === 1) out.append(copy(child, box, inner, parts, hulls, still, depth + 1));
        else if (child.nodeType === 3) out.append(child.data);
      }
      hulls.push(out);
      return out;
    }

    function shatter(debris, box, x, y, still) {
      const parts = [], hulls = [];
      const clone = copy(shell, box, box, parts, hulls, still, 0);
      clone.classList.add("boom-shell");
      debris.append(clone);
      const tints = hulls.map(el => getComputedStyle(el).backgroundColor);
      for (const p of parts) {
        const at = p.el.getBoundingClientRect(), css = getComputedStyle(p.el);
        p.dx = p.rect.left - at.left;
        p.dy = p.rect.top - at.top;
        p.own = css.transform === "none" ? "" : " " + css.transform;
        p.opacity = Number(css.opacity);
        p.inline = css.display === "inline";
      }
      hulls.forEach(el => el.classList.add("boom-hull"));
      const reach = Math.hypot(box.width, box.height), size = Math.min(1, reach / 1100);
      const list = [];
      for (const p of parts) {
        if (p.inline) p.el.style.display = "inline-block";
        const vx = p.rect.left + p.rect.width / 2 - box.left - x, vy = p.rect.top + p.rect.height / 2 - box.top - y;
        const d = Math.hypot(vx, vy), a = d > 6 ? Math.atan2(vy, vx) + rand(-0.35, 0.35) : rand(0, 6.28);
        const far = (rand(120, 260) + 160 * (1 - Math.min(1, d / reach))) * size;
        // 炸开后停在窗口四周悬着，不飞出去：卡片在中间，散件围一圈。
        const stay = (v, max) => Math.max(max * -0.02, Math.min(max * 1.02, v));
        const tx = p.dx + stay(x + vx * 1.35 + Math.cos(a) * far, box.width) - x - vx;
        const ty = p.dy + stay(y + vy * 1.35 + Math.sin(a) * far, box.height) - y - vy;
        const spin = `rotate3d(${rand(-1, 1).toFixed(2)}, ${rand(-1, 1).toFixed(2)}, ${rand(-0.5, 0.5).toFixed(2)}, `;
        const turn = rand(24, 68) * (Math.random() < 0.5 ? -1 : 1);
        const pose = (k, z, deg) => `translate3d(${(p.dx + (tx - p.dx) * k).toFixed(1)}px, ${(p.dy + (ty - p.dy) * k).toFixed(1)}px, ${z.toFixed(0)}px) ${spin}${deg.toFixed(1)}deg)${p.own}`;
        list.push(p.el.animate([
          { transform: pose(0, 0, 0), opacity: p.opacity, easing: FAST },
          { transform: pose(0.9, rand(30, 170) * size, turn * 0.7), opacity: p.opacity, offset: 0.5, easing: SOFT },
          { transform: pose(1, -rand(60, 380) * size, turn), opacity: p.opacity * (box.width < 620 ? rand(0.15, 0.34) : rand(0.3, 0.6)) },
        ], { duration: 900, delay: Math.min(110, d / 9), fill: "both" }));
      }
      hulls.forEach((el, i) => {
        if (!/, 0\)$|^transparent$/.test(tints[i])) {
          list.push(el.animate([{ backgroundColor: tints[i] }, { backgroundColor: "transparent" }], { duration: 260, fill: "both" }));
        }
      });
      return list;
    }

    function draw(data, i, still) {
      const cell = node("boom-cell"), el = document.createElement("button");
      el.type = "button";
      el.className = "boom-card" + (data.here ? " here" : "");
      el.dataset.screen = data.id;
      el.style.setProperty("--lag", -i * 0.9 + "s");
      if (data.here) el.setAttribute("aria-current", "true");
      const head = node("boom-head", el);
      node("boom-icon", head).innerHTML = icon(data.icon, 17);
      node("boom-name", head, data.title);
      const num = node("boom-num", head);
      if (data.note) node("boom-note", el, data.note);
      const body = node("boom-body", el);
      if (data.still && still) {
        body.classList.add("film");
        body.style.backgroundImage = `url("${still.url}")`;
      } else if (data.faces && data.faces.length) node("boom-faces", body).innerHTML = data.faces.slice(0, 6).map(name => avatar(name, 24)).join("");
      for (const line of data.when ? [data.when] : data.lines || []) node("boom-line", body, line);
      if (data.pct != null) node("", node("boom-rail", el)).style.width = data.pct + "%";
      cell.append(el);
      const card = { data, cell, el, num };
      mark(card, i);
      return card;
    }

    // 角上的小字：平时是编号，自定义时是选没选上。
    function mark(card, i) {
      const { data, el, num } = card, editing = Boolean(view && view.editing);
      el.classList.toggle("off", editing && !data.on);
      if (editing) {
        el.setAttribute("aria-pressed", String(data.on));
        num.innerHTML = icon(data.on ? "check" : "plus", 14);
      } else {
        el.removeAttribute("aria-pressed");
        num.textContent = data.here ? "当前" : String(i + 1);
      }
    }

    function hints() {
      const { hint, editing } = view;
      hint.innerHTML = editing
        ? '<span>点一下选用或收起，拖动排序</span><button type="button" data-boom="reset">恢复默认</button>' +
          '<button type="button" class="main" data-boom="done">完成</button>'
        : '<span>点一张切换</span><span>数字键直达</span><span>Esc 或再按中键返回</span>' +
          '<button type="button" data-boom="edit">自定义</button>';
    }

    // 卡片从点下的地方飞到自己的格子。收场时倒着放。
    function flight(card, i) {
      const { cell } = card, grid = view.grid;
      const dx = view.x - grid.offsetLeft - cell.offsetLeft - cell.offsetWidth / 2;
      const dy = view.y - grid.offsetTop - cell.offsetTop - cell.offsetHeight / 2;
      return cell.animate([
        { transform: `translate3d(${dx}px, ${dy}px, -260px) rotate(${rand(-50, 50).toFixed(0)}deg) scale(0.12)`, opacity: 0, offset: 0 },
        { opacity: 1, offset: 0.4 },
      ], { duration: 560, delay: 230 + i * 28, easing: SPRING, fill: "both" });
    }

    async function open(x, y, edit) {
      if (view || waiting || !st.connected || st.pip) return;
      const box = shell.getBoundingClientRect();
      if (box.width < 300 || box.height < 300) return;
      const turn = ++seq, film = !slot.hidden && st.playback.loaded && st.playback.has_video !== false;
      waiting = true;
      const still = film ? await snapshot() : null;
      if (turn !== seq) return;
      waiting = false;
      if (!shell.isConnected || !st.connected || st.pip || (st.locked && st.role !== "panel")) return;
      const calm = motion.off();
      const root = node("yqk-boom" + (calm ? " calm" : ""));
      root.setAttribute("role", "dialog");
      root.setAttribute("aria-label", "切换界面");
      freeze(root);
      const scene = node("boom-scene", root), debris = node("boom-debris", scene), grid = node("boom-grid", scene);
      debris.setAttribute("aria-hidden", "true");
      debris.inert = true;
      const hint = node("boom-hint", root);
      const cards = shown().map((data, i) => draw(data, i, still));
      grid.append(...cards.map(card => card.cell));
      view = { root, grid, debris, hint, cards, film, still, calm, list: [], focus: document.activeElement, leaving: false, editing: false };
      hints();
      place();
      document.body.append(root);
      root.addEventListener("click", onClick);
      root.addEventListener("pointermove", onMove, { passive: true });
      root.addEventListener("pointerdown", onDown);
      root.addEventListener("pointerup", onUp);
      root.addEventListener("pointercancel", onUp);
      x = view.x = Math.max(0, Math.min(box.width, x - box.left));
      y = view.y = Math.max(0, Math.min(box.height, y - box.top));
      if (!calm) view.list = shatter(debris, box, x, y, still);
      follow.observe(shell);
      shell.inert = true;
      (cards.find(card => card.data.here) || cards[0]).el.focus({ preventScroll: true });
      if (calm) root.animate([{ opacity: 0, offset: 0 }], { duration: 120 });
      else {
        cards.forEach((card, i) => view.list.push(flight(card, i)));
        view.list.push(hint.animate([{ opacity: 0, offset: 0 }], { duration: 260, delay: 620, fill: "both" }));
        view.list.forEach(a => a.pause());
      }
      // 第一次拆开要多准备一会儿。先停在原样，画好再起爆，不让准备时间吃掉开头。
      // 这时网页里摆着同一帧画面，盖住视频窗口也看不出接缝。
      const mine = view;
      await painted();
      if (view !== mine || mine.leaving) return;
      if (film && client.setVideoCover) client.setVideoCover(true);
      if (!calm) {
        for (const cls of ["boom-ring", "boom-ring late", "boom-flash"]) {
          const el = node(cls, root);
          el.style.left = x + "px";
          el.style.top = y + "px";
          el.addEventListener("animationend", () => el.remove());
        }
        mine.list.forEach(a => a.play());
        await ended(mine.list.slice(-cards.length - 1));
      }
      if (view !== mine || mine.leaving) return;
      mine.ready = true;
      root.classList.add("ready");
      if (edit) customize();
    }

    // ------------------------------------------------------ 自定义
    // 重排一次：改完次序后，每张卡片从原来的格子滑到新格子。拖着的那张跟着鼠标走，不参与。
    function relay(change) {
      const from = new Map(view.cards.map(card => [card, [card.cell.offsetLeft, card.cell.offsetTop, card.cell.offsetWidth]]));
      change();
      place();
      view.cards.forEach(mark);
      if (view.calm) return;
      for (const card of view.cards) {
        if (hold && hold.card === card) continue;
        const a = from.get(card), { cell } = card;
        if (a && a[0] === cell.offsetLeft && a[1] === cell.offsetTop && a[2] === cell.offsetWidth) continue;
        cell.animate([a ? { transform: `translate(${a[0] - cell.offsetLeft}px, ${a[1] - cell.offsetTop}px)`, offset: 0 }
          : { transform: "scale(0.6)", opacity: 0, offset: 0 }], { duration: 240, easing: SOFT });
      }
    }

    function customize() {
      if (!view || view.leaving || view.editing) return;
      relay(() => {
        const old = new Map(view.cards.map(card => [card.data.id, card]));
        view.editing = true;
        view.root.classList.add("editing");
        view.cards = arrange(screens()).map((data, i) => {
          const card = old.get(data.id) || draw(data, i, view.still);
          card.data.on = data.on;
          return card;
        });
        view.grid.append(...view.cards.filter(card => !card.cell.isConnected).map(card => card.cell));
      });
      hints();
      view.cards[0].el.focus({ preventScroll: true });
    }

    // 收好：没选的、现在用不上的退场，其余变回可以点的卡片。
    function settle() {
      if (!view || !view.editing) return;
      const focused = view.cards.find(card => card.el === document.activeElement);
      hold = null;
      relay(() => {
        view.editing = false;
        view.root.classList.remove("editing", "dragging");
        const keep = shown().map(data => data.id);
        for (const card of view.cards) if (!keep.includes(card.data.id)) card.cell.remove();
        view.cards = view.cards.filter(card => keep.includes(card.data.id));
      });
      hints();
      if (!view.calm) {
        // 格子换过了，倒放要按新位置来
        const cells = new Set(view.list.filter(a => a.effect.target.classList.contains("boom-cell")));
        view.list = view.list.filter(a => !cells.has(a));
        const next = view.cards.map(flight);
        next.forEach(a => a.finish());
        cells.forEach(a => a.cancel());
        view.list.push(...next);
      }
      (view.cards.includes(focused) ? focused : view.cards.find(card => card.data.here) || view.cards[0]).el.focus({ preventScroll: true });
    }

    const keepChoice = () => save(view.cards.map(card => card.data));

    function flip(card) {
      if (card.data.on && view.cards.filter(one => one.data.on).length < 2) {
        view.hint.firstChild.textContent = "至少留一张";
        return;
      }
      card.data.on = !card.data.on;
      mark(card);
      hints();
      keepChoice();
    }

    function move(card, to) {
      const from = view.cards.indexOf(card);
      to = Math.max(0, Math.min(view.cards.length - 1, to));
      if (from === to) return;
      relay(() => view.cards.splice(to, 0, view.cards.splice(from, 1)[0]));
      keepChoice();
    }

    let hold = null, dropped = 0;
    function onDown(e) {
      if (!view || !view.editing || e.button || hold) return;
      const el = e.target.closest(".boom-card"), card = el && view.cards.find(one => one.el === el);
      if (card) hold = { card, id: e.pointerId, x: e.clientX, y: e.clientY, left: card.cell.offsetLeft, top: card.cell.offsetTop, moved: false };
    }
    function dragTo(e) {
      const { card } = hold, { cell, el } = card;
      const dx = e.clientX - hold.x, dy = e.clientY - hold.y;
      if (!hold.moved) {
        if (Math.hypot(dx, dy) < 6) return;
        hold.moved = true;
        try { el.setPointerCapture(e.pointerId); } catch (err) {}
        el.classList.add("held");
        view.root.classList.add("dragging");
      }
      const follow = () => { el.style.translate = `${hold.left + dx - cell.offsetLeft}px ${hold.top + dy - cell.offsetTop}px`; };
      follow();
      const x = hold.left + dx, y = hold.top + dy;
      let best = card, near = Infinity;
      for (const one of view.cards) {
        const d = Math.hypot(one.cell.offsetLeft - x, one.cell.offsetTop - y);
        if (d < near) { near = d; best = one; }
      }
      if (best === card) return;
      move(card, view.cards.indexOf(best));
      follow();
    }
    function onUp(e) {
      if (!hold || e.pointerId !== hold.id) return;
      const { card, moved } = hold;
      hold = null;
      if (!moved) return;
      dropped = performance.now();                           // 松手后跟来的那次点击不算
      const from = card.el.style.translate;
      card.el.style.translate = "";
      card.el.classList.remove("held");
      if (view) view.root.classList.remove("dragging");
      if (from && view && !view.calm) card.el.animate([{ translate: from, offset: 0 }], { duration: 200, easing: SOFT });
    }

    async function close(mine) {
      const { root, film, img } = mine;
      if (film && client.setVideoCover) await Promise.race([client.setVideoCover(false), wait(350)]);
      root.remove();
      if (img) img.remove();
      if (view !== mine) return;
      view = null;
      follow.disconnect();
      shell.inert = false;
    }

    // 倒着放一遍。chosen 是另一扇窗口的界面：那张卡片朝那扇窗口飞出去。
    async function back(chosen, side) {
      const mine = view;
      if (!mine || mine.leaving) return;
      settle();
      mine.leaving = true;
      mine.root.classList.add("leaving");
      if (mine.calm) await ended([mine.root.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 120, fill: "forwards" })]);
      else {
        const gone = [];
        if (chosen) {
          const W = mine.root.offsetWidth, to = side === "left" ? -W : side === "right" ? W : 0;
          gone.push(chosen.el.animate([{ opacity: 1, offset: 0.55 },
            { transform: `translate3d(${to * 0.8}px, ${to ? 0 : -mine.root.offsetHeight}px, 120px) rotateY(${to > 0 ? 38 : to ? -38 : 0}deg)`, opacity: 0 }],
          { duration: 340, easing: "cubic-bezier(0.5, 0, 0.8, 0.5)", fill: "forwards" }));
        }
        for (const a of mine.list) {
          if (chosen && a.effect.target === chosen.cell) continue;
          a.playbackRate = -2.6;
          a.play();
          gone.push(a);
        }
        await ended(gone);
      }
      if (view !== mine) return;
      shell.inert = false;
      if (mine.focus && mine.focus.isConnected && mine.focus !== document.body) mine.focus.focus({ preventScroll: true });
      await close(mine);
    }

    const hole = (W, H, x, y, w, h, r) => {
      const n = [W, H, x + r, y, w - 2 * r, r, r, h - 2 * r, -(w - 2 * r)].map(v => v.toFixed(1));
      return `path(evenodd, "M0 0 H${n[0]} V${n[1]} H0 Z M${n[2]} ${n[3]} h${n[4]} a${r} ${r} 0 0 1 ${r} ${r} v${n[7]} a${r} ${r} 0 0 1 ${-r} ${r} h${n[8]} a${r} ${r} 0 0 1 ${-r} ${-r} v${(-h + 2 * r).toFixed(1)} a${r} ${r} 0 0 1 ${r} ${-r} Z")`;
    };

    async function pick(card) {
      const mine = view;
      if (!mine || mine.leaving) return;
      const { id, side } = card.data;
      if (side !== undefined) {
        go(id);
        return back(card, side);
      }
      if (id === "player" && card.data.here) return back();
      mine.leaving = true;
      mine.root.classList.add("leaving");
      shell.inert = false;
      await Promise.race([go(id), wait(500)]);
      if (view !== mine) return;
      place();
      // 视频先在遮盖下摆到新位置，页面垫同一帧，收场时直接换成真画面。
      if (mine.film && !slot.hidden && slot.offsetWidth > 16) {
        if (client.setVideoCover) client.setVideoCover(true);
        if (mine.still) {
          const img = mine.img = document.createElement("img");
          img.alt = "";
          img.src = mine.still.url;
          img.className = "yqk-boom-still";
          for (const k of ["Left", "Top", "Width", "Height"]) img.style[k.toLowerCase()] = slot["offset" + k] + "px";
          slot.after(img);
        }
      }
      if (mine.calm) {
        await ended([mine.root.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 140, fill: "forwards" })]);
        return view === mine ? close(mine) : undefined;
      }
      const box = mine.root.getBoundingClientRect(), at = card.el.getBoundingClientRect();
      const x = at.left - box.left, y = at.top - box.top, W = box.width, H = box.height;
      const timing = { duration: 340, delay: 60, easing: "cubic-bezier(0.45, 0, 0.12, 1)", fill: "both" };
      const list = [mine.debris.animate([{ opacity: 0 }], { duration: 220, fill: "forwards" })];
      Array.from(card.el.children).forEach(el => list.push(el.animate([{ opacity: 0 }], { duration: 110, fill: "forwards" })));
      for (const other of mine.cards) {
        if (other === card) continue;
        const o = other.el.getBoundingClientRect();
        const dx = o.left + o.width / 2 - at.left - at.width / 2, dy = o.top + o.height / 2 - at.top - at.height / 2, d = Math.hypot(dx, dy) || 1;
        list.push(other.cell.animate([{ transform: `translate3d(${dx / d * W * 0.5}px, ${dy / d * W * 0.5}px, 220px) rotate(${rand(-26, 26).toFixed(0)}deg)`, opacity: 0 }],
          { duration: 320, easing: "cubic-bezier(0.4, 0, 0.7, 0.4)", fill: "forwards" }));
      }
      const frame = node("boom-frame", mine.root), px = v => v + "px";
      list.push(frame.animate([
        { left: px(x), top: px(y), width: px(at.width), height: px(at.height), borderRadius: "14px", opacity: 1 },
        { opacity: 1, offset: 0.7 },
        { left: "0px", top: "0px", width: px(W), height: px(H), borderRadius: "2px", opacity: 0 }], timing));
      list.push(mine.root.animate([{ clipPath: hole(W, H, x, y, at.width, at.height, 14) }, { clipPath: hole(W, H, 0, 0, W, H, 2) }], timing));
      await ended(list);
      if (view === mine) await close(mine);
    }

    // 断线、收起窗口、外部拖文件进来：立刻让位，不放动画。
    function abort() {
      ++seq;
      waiting = false;
      hold = null;
      const mine = view;
      if (!mine) return;
      view = null;
      follow.disconnect();
      shell.inert = false;
      mine.root.remove();
      if (mine.img) mine.img.remove();
      if (mine.film && client.setVideoCover) client.setVideoCover(false);
    }

    function onClick(e) {
      if (!view || view.leaving || e.button) return;
      const act = e.target.closest("[data-boom]");
      if (act) {
        if (act.dataset.boom === "edit") { if (view.ready) customize(); }
        else if (act.dataset.boom === "done") settle();
        else {
          save(null);
          const all = arrange(screens()).map(data => data.id);
          relay(() => {
            for (const card of view.cards) card.data.on = !card.data.extra;
            view.cards.sort((a, b) => all.indexOf(a.data.id) - all.indexOf(b.data.id));
          });
          hints();
        }
        return;
      }
      const el = e.target.closest(".boom-card");
      const card = el && view.cards.find(item => item.el === el);
      if (view.editing) {                                    // 自定义时点空了不收场，免得白摆
        if (card && performance.now() - dropped > 60) flip(card);
        return;
      }
      if (card) pick(card);
      else if (view.ready) back();                          // 卡片还在飞时点空了不算
    }
    let frame = 0, last = null;
    function onMove(e) {
      if (hold) {
        if (view && e.pointerId === hold.id) dragTo(e);
        return;
      }
      last = e;
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        if (!view || view.leaving || view.calm || view.editing) return;
        const box = view.root.getBoundingClientRect();
        view.root.classList.add("aimed");
        view.root.style.setProperty("--px", ((last.clientX - box.left) / box.width * 2 - 1).toFixed(3));
        view.root.style.setProperty("--py", ((last.clientY - box.top) / box.height * 2 - 1).toFixed(3));
      });
    }
    function step(dx, dy) {
      const from = (view.cards.find(card => card.el === document.activeElement) || view.cards[0]);
      const mid = card => [card.cell.offsetLeft + card.cell.offsetWidth / 2, card.cell.offsetTop + card.cell.offsetHeight / 2];
      const [x, y] = mid(from);
      let best = null, score = Infinity;
      for (const card of view.cards) {
        const [a, b] = mid(card), ahead = (a - x) * dx + (b - y) * dy, off = Math.abs((a - x) * dy) + Math.abs((b - y) * dx);
        if (ahead > 4 && ahead + off * 2 < score) { best = card; score = ahead + off * 2; }
      }
      if (best) best.el.focus({ preventScroll: true });
    }
    // 拆开时键盘归卡片，别让空格、方向键落到后面的播放器上。
    function onKey(e) {
      if (waiting && e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        return abort();
      }
      if (!view) return;
      e.stopPropagation();
      if (e.isComposing || e.ctrlKey || e.altKey || e.metaKey) return;
      const arrow = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
      const card = view.editing && view.cards.find(one => one.el === document.activeElement);
      if (e.key === "Escape") view.editing ? settle() : back();
      else if (arrow && card && e.shiftKey) {
        move(card, view.cards.indexOf(card) + arrow[0] + arrow[1] * view.cols);
        card.el.focus({ preventScroll: true });
      } else if (arrow) step(...arrow);
      else if (!view.editing && /^[1-9]$/.test(e.key) && view.cards[e.key - 1]) pick(view.cards[e.key - 1]);
      else return;
      e.preventDefault();
    }
    const block = e => { if (view) { e.stopPropagation(); e.preventDefault(); } };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("paste", block, true);

    return {
      get active() { return waiting || Boolean(view); },
      /** 拆开或拼回。edit 为真时，拆开后直接进入自定义。 */
      toggle(x, y, edit) { if (waiting) abort(); else if (view) back(); else open(x, y, edit); },
      abort,
      destroy() {
        abort();
        document.removeEventListener("keydown", onKey, true);
        document.removeEventListener("paste", block, true);
      },
    };
  }

  global.YqkExplode = { mount };
})(window);
