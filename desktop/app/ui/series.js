/* 选集：从一个链接读出分集目录，挑几集放进片单。朋友给的公开片单文件也在这一页挑。
 * 点了才去查，只加入片单，不会开始播放。往房间加要单独点，用的是读目录那一刻的房间，换了房就得重读。
 */
(function (global) {
  "use strict";
  const MOST = 200, PAGE = 50;

  /** source 是 { url } 或 { list }（文件里读出来的整份）。done(字) 说一声并收起。 */
  function mount(root, { client, esc, icon, st, source, groups = [], notify, done }) {
    const file = source.list || null, picked = new Set(), share = () => st.player?.capabilities?.share_text === true;
    let url = source.url || "", token = null, count = 0, session = null, items = [], offset = 0, prev = [], more = false, seq = 0, closed = false, busy = false, problem = "";
    root.innerHTML = `<div class="lib-head"><strong class="ser-title">${file ? "打开片单文件" : "选集"}</strong>
        <button type="button" class="yqk-btn quiet icon" aria-label="关闭" title="关闭 (Esc)" data-act="drawer-close">${icon("close", 15)}</button></div>
      ${file ? "" : `<form class="ser-row" data-ser-form="read"><input class="yqk-input" type="${share() ? "text" : "url"}" inputmode="url" name="url" aria-label="合集或视频链接" placeholder="B 站视频、番剧、合集，或 YouTube 播放列表" spellcheck="false" autocomplete="off" required><button class="yqk-btn sm plain">读目录</button></form>`}
      <div class="lib-meta"><span role="status" aria-live="polite"></span><span class="ser-tools"><button type="button" class="yqk-btn sm quiet" data-ser="page">本页全选</button><button type="button" class="yqk-btn sm quiet" data-ser="none">清空</button></span></div>
      <form class="ser-row ser-range" data-ser-form="range">第<input class="yqk-input yqk-num" type="number" name="from" min="1" step="1" aria-label="从第几集">到<input class="yqk-input yqk-num" type="number" name="to" min="1" step="1" aria-label="到第几集">集<button class="yqk-btn sm plain">选上</button></form>
      <div class="lib-results ser-list" role="group" aria-label="分集"></div>
      <div class="lib-pages" hidden><button type="button" class="yqk-btn sm quiet" data-ser="prev">上一页</button><span class="yqk-num"></span><button type="button" class="yqk-btn sm quiet" data-ser="next">下一页</button></div>
      <div class="ser-foot"><input class="yqk-input" name="group" maxlength="32" list="ser-groups" aria-label="放进哪个分组" placeholder="放进哪个分组，可以不填" autocomplete="off"><datalist id="ser-groups"></datalist>
        <div class="ser-row"><button type="button" class="yqk-btn primary wide" data-ser="add"></button><button type="button" class="yqk-btn plain wide" data-ser="room"></button></div>
        <small></small></div>`;
    const $ = s => root.querySelector(s), list = $(".ser-list"), status = $('[role="status"]'), pages = $(".lib-pages");
    $("datalist").append(...groups.map(g => Object.assign(document.createElement("option"), { value: g })));
    if (!file) $("[name=url]").value = url;
    const take = file ? null : global.YqkLinks.accept($("[name=url]"), { client, on: share, say(text) { problem = text; paint(); } });
    const time = s => { if (typeof s !== "number" || !(s > 0)) return ""; const n = Math.round(s), two = v => String(v).padStart(2, "0"), h = Math.floor(n / 3600); return (h ? h + ":" + two(Math.floor(n / 60) % 60) : two(Math.floor(n / 60))) + ":" + two(n % 60); };
    const inRoom = () => !file && session && st.room.active && st.room.session === session;

    function paint() {
      const ready = token != null, asking = busy && !ready;
      const words = asking ? "正在读目录…" : problem || (ready ? `共 ${count} ${file ? "部" : "集"}，已选 ${picked.size}` : "");
      if (status.textContent !== words) status.textContent = words;
      $(".ser-tools").hidden = $(".ser-foot").hidden = !ready;
      $(".ser-range").hidden = !ready || count < 13;         // 十来条自己勾就行
      const top = list.scrollTop;
      list.replaceChildren(...items.map(it => {
        const b = document.createElement("button"), title = document.createElement("span"), meta = document.createElement("small");
        b.type = "button"; b.className = "ser-item"; b.dataset.index = it.index;
        b.setAttribute("role", "checkbox");
        b.setAttribute("aria-checked", String(picked.has(it.index)));
        title.textContent = it.title; title.title = it.title;
        meta.className = "yqk-num"; meta.textContent = time(it.duration);
        b.append(Object.assign(document.createElement("b"), { className: "yqk-num", textContent: it.index }), title, meta);
        return b;
      }));
      list.scrollTop = top;
      pages.hidden = !ready || !offset && !more;
      if (items.length) pages.querySelector("span").textContent = `${offset + 1}–${offset + items.length} / ${count}`;
      $("[data-ser=prev]").disabled = !offset || busy;
      $("[data-ser=next]").disabled = !more || busy;
      const n = picked.size, add = $("[data-ser=add]"), room = $("[data-ser=room]");
      add.textContent = "加入我的片单" + (n ? "（" + n + "）" : "");
      room.textContent = "加入房间" + (n ? "（" + n + "）" : "");
      add.disabled = room.disabled = !n || busy;
      room.hidden = !inRoom();
      const note = file ? "只加入自己的片单，不会开始播放。" : inRoom() ? "不会开始播放。加入房间的，成员会收到网址。" :
        ready && st.room.active ? "想加进现在的房间，请重新读一次目录。" : "只加入片单，不会开始播放。";
      if ($(".ser-foot small").textContent !== note) $(".ser-foot small").textContent = note;
    }
    const fail = err => { problem = err?.message || "没有读到目录，请稍后再试"; if (/^STALE/.test(err?.code)) { token = null; items = []; picked.clear(); problem += file ? "" : "。点「读目录」再来一次"; } };
    async function read() {
      const mine = ++seq;
      token = null; items = []; offset = count = 0; prev = []; more = false; problem = ""; session = null; busy = true;
      picked.clear();
      paint();
      try {
        const got = await client.request("series.resolve", { url });
        if (closed || mine !== seq) return;                  // 换了链接或关掉了，晚到的不要
        ({ token, count, items } = got); more = got.has_more; session = got.room_session || null;
        if (count === 1) { picked.add(items[0].index); problem = ""; }
      } catch (err) { if (closed || mine !== seq) return; fail(err); }
      busy = false;
      paint();
    }
    async function turn(to) {
      if (file) { offset = to; items = file.items.slice(to, to + PAGE); more = to + items.length < count; list.scrollTop = 0; return paint(); }
      const mine = ++seq;
      busy = true; problem = "";
      paint();
      try {
        const got = await client.request("series.page", { token, offset: to });
        if (closed || mine !== seq) return;
        items = got.items; offset = got.offset; more = got.has_more; list.scrollTop = 0;
      } catch (err) { if (closed || mine !== seq) return; fail(err); }
      busy = false;
      paint();
    }
    function pick(indices, on = true) {
      let full = false;
      for (const i of indices) { if (!on) picked.delete(i); else if (picked.size < MOST || picked.has(i)) picked.add(i); else full = true; }
      if (full) notify("warn", "一次最多选 " + MOST + " 集");
      paint();
    }
    async function add(target) {
      const indices = [...picked].sort((a, b) => a - b), group = $("[name=group]").value.trim(), mine = seq;
      if (!indices.length || busy || target === "room" && !inRoom()) return;
      busy = true; problem = "";
      paint();
      try {
        const got = target === "room" ? await client.request("series.add", { token, indices, target, room_session: session })
          : await client.request(file ? "queue.public.add" : "series.add", { token, indices, ...(file ? {} : { target }), ...(group ? { group } : {}) });
        if (closed || mine !== seq) return;
        busy = false;
        if (target === "room") { notify("ok", "已经交给房间，稍等一下就会出现在房间片单里"); picked.clear(); return paint(); }
        const same = indices.length - got.added;
        done(got.added ? `加了 ${got.added} ${file ? "部" : "集"}` + (same > 0 ? `，另外 ${same} ${file ? "部" : "集"}本来就在片单里` : "") : "选的这些本来就在片单里");
      } catch (err) { if (closed || mine !== seq) return; busy = false; fail(err); paint(); }
    }
    function click(e) {
      const target = e.target.closest("[data-ser], [data-index]");
      if (!target || target.disabled || closed) return;
      if (target.dataset.index) { const i = Number(target.dataset.index), at = target.matches(":focus-visible"); pick([i], !picked.has(i)); if (at) list.querySelector(`[data-index="${i}"]`)?.focus({ preventScroll: true }); return; }
      const what = target.dataset.ser;
      if (what === "page") { const all = items.map(it => it.index); pick(all, !all.every(i => picked.has(i))); }
      else if (what === "none") { picked.clear(); paint(); }
      else if (what === "next") { prev.push(offset); turn(offset + items.length); }
      else if (what === "prev") turn(prev.pop() || 0);
      else add(what === "room" ? "room" : "personal");
    }
    function submit(e) {
      const kind = e.target.dataset.serForm;
      if (!kind) return;
      e.preventDefault();
      if (kind === "read") { take().then(got => { if (got && !closed) { url = got; read(); } }); return; }
      const from = Math.max(1, Number($("[name=from]").value) || 1), to = Math.min(count, Number($("[name=to]").value) || count);
      if (from > to) return notify("warn", "请填 1 到 " + count + " 之间的集数");
      pick(Array.from({ length: Math.min(MOST + 1, to - from + 1) }, (_, i) => from + i));
    }
    root.addEventListener("click", click);
    root.addEventListener("submit", submit);
    if (file) { token = file.token; count = file.count; pick(file.items.slice(0, MOST).map(it => it.index)); turn(0); }
    else if (url) read(); else paint();
    return { changed: paint, destroy() { closed = true; ++seq; root.removeEventListener("click", click); root.removeEventListener("submit", submit); } };
  }
  global.YqkSeries = { mount };
})(window);
