// Read public comments only when the viewer asks. Keep platform text out of room chat.
(() => {
  "use strict";
  function mount(root, client, ui) {
    const stage = root.querySelector("#yqk-stage");
    const deck = root.querySelector("#yqk-deck");
    const title = deck.querySelector("#yqk-deck-title");
    const shell = root.querySelector("#yqk-shell");
    const { icon } = window.YqkIcons;
    if (!title || root.querySelector("#yqk-btn-comments")) return;
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.id = "yqk-btn-comments";
    toggle.className = "yqk-btn quiet sm";
    toggle.innerHTML = icon("chat", 15) + "<span>评论</span>";
    toggle.setAttribute("aria-controls", "yqk-comments");
    toggle.setAttribute("aria-expanded", "false");
    toggle.hidden = true;
    title.after(toggle);
    const panel = document.createElement("section");
    panel.id = "yqk-comments";
    panel.hidden = true;
    panel.setAttribute("data-video-hole", "");
    panel.setAttribute("aria-label", "原站公开评论");
    panel.innerHTML = '<header><strong></strong>' +
      '<button type="button" class="yqk-btn icon sm" aria-label="刷新评论" title="刷新评论">' + icon("refresh", 15) + '</button>' +
      '<button type="button" class="yqk-btn icon sm" aria-label="关闭评论" title="关闭评论">' + icon("close", 16) + '</button></header>' +
      '<div role="status"></div><ol tabindex="0" aria-label="评论列表"></ol>' +
      '<footer><span></span><button type="button" class="yqk-btn plain sm" data-more hidden>更多评论</button>' +
      '<button type="button" class="yqk-btn quiet sm">复制原站链接</button></footer>';
    stage.append(panel);
    const [refresh, dismiss, more, copy] = panel.querySelectorAll("button");
    const status = panel.querySelector("[role=status]");
    const list = panel.querySelector("ol");
    const caption = panel.querySelector("footer span");
    const layout = () => shell.dispatchEvent(new Event("yqk-layout", { bubbles: true }));
    let current = null, seq = 0, link = "", after = 0, pending;
    function close() {
      if (panel.hidden) return;
      ++seq;
      panel.hidden = true;
      toggle.setAttribute("aria-expanded", "false");
      list.replaceChildren();
      link = "";
      after = 0;
      more.hidden = copy.hidden = true;
      caption.textContent = status.textContent = "";
      layout();
    }
    function setSource(info) {
      if (info?.entry === current?.entry && info?.platform === current?.platform) return;
      close();
      current = info;
      toggle.hidden = !info;
      if (info) toggle.title = "读取" + info.platform + "公开评论";
    }
    function comment(row, item) {
      const author = document.createElement("b");
      const body = document.createElement("p");
      author.textContent = item.author;
      body.textContent = item.text;
      row.append(author, body);
      if (!item.replies?.length) return;
      const replies = document.createElement("details");
      const title = document.createElement("summary");
      title.textContent = item.replies.length + " 条回复";
      replies.append(title);
      for (const reply of item.replies) {
        const nested = document.createElement("div");
        comment(nested, reply);
        replies.append(nested);
      }
      row.append(replies);
    }
    async function read(offset = 0, reload = false) {
      if (!current || ui.getState().locked) return;
      const ticket = ++seq;
      const entry = current.entry;
      panel.hidden = false;
      toggle.setAttribute("aria-expanded", "true");
      panel.querySelector("strong").textContent = current.platform + " · 公开评论";
      status.textContent = offset ? "正在读取更多…" : reload ? "正在刷新…" : "正在读取评论…";
      refresh.disabled = more.disabled = true;
      list.setAttribute("aria-busy", "true");
      copy.hidden = !link;
      more.hidden = !after;
      layout();
      try {
        // Reopening during a slow response must not launch a second request.
        if (pending && (pending.entry !== entry || pending.offset !== offset)) {
          await pending.promise.catch(() => {});
          if (ticket !== seq) return;
        }
        if (!pending) {
          const promise = client.request("comments.list", {entry, after: offset, refresh: reload});
          pending = {entry, offset, promise};
          const done = () => { if (pending?.promise === promise) pending = null; };
          promise.then(done, done);
        }
        const res = await pending.promise;
        if (ticket !== seq) return;
        link = res.url;
        copy.textContent = "复制原站链接";
        copy.hidden = !link;
        if (res.unavailable) {
          status.textContent = list.children.length ? "读取失败，保留已加载的评论。" : "暂时无法读取，请刷新重试或前往原站。";
          return;
        }
        const rows = res.items.map(item => {
          const row = document.createElement("li");
          comment(row, item);
          return row;
        });
        if (!offset) list.replaceChildren();
        list.append(...rows);
        after = res.next || 0;
        more.hidden = !after;
        status.textContent = list.children.length ? "" : "暂时没有公开评论。";
        caption.textContent = list.children.length ? "已显示 " + list.children.length + " 条" : "";
        if (!offset) list.scrollTop = 0;
        else if (rows.length) list.scrollTop += rows[0].getBoundingClientRect().top - list.getBoundingClientRect().top;
      } catch (err) {
        if (ticket === seq) status.textContent = err.message || "暂时无法读取，请刷新重试。";
      } finally {
        if (ticket === seq) {
          refresh.disabled = more.disabled = false;
          list.removeAttribute("aria-busy");
          layout();
        }
      }
    }
    copy.onclick = async () => {
      const ticket = seq;
      try {
        await client.request("window.copy_text", { text: link });
        if (ticket === seq) copy.textContent = "已复制";
      } catch {
        if (ticket === seq) status.textContent = "复制失败，请重试。";
      }
    };
    toggle.onclick = () => panel.hidden ? read() : close();
    refresh.onclick = () => read(0, true);
    more.onclick = () => { if (after) read(after); };
    dismiss.onclick = close;
    const abort = new AbortController();
    const listen = (type, handler) => document.addEventListener(type, handler, { capture: true, signal: abort.signal });
    listen("pointerdown", e => {
      if (!panel.contains(e.target) && !toggle.contains(e.target)) close();
    });
    listen("keydown", e => {
      if (panel.hidden || e.isComposing || e.target.matches("input,textarea,[contenteditable=true]")) return;
      if (e.key === "Escape") {
        e.preventDefault();
        close();
        toggle.focus({ preventScroll: true });
      }
    });
    panel.onkeydown = e => {
      if (["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", " "].includes(e.key)) e.stopPropagation();
    };
    const off = client.onEvent(({ type, payload }) => {
      if (type === "playback.updated" && "comments" in payload) setSource(payload.comments);
      if (type === "state.snapshot") setSource(payload.playback?.comments);
      if (type === "connection.state" && !payload.connected) setSource(null);
      if ((type === "plugin.event" && payload.name === "room.state" && !payload.data?.connected) ||
          (type === "window.gesture" && ["tap", "double"].includes(payload.kind))) close();
    });
    const observer = new MutationObserver(() => {
      if (deck.hidden || shell.matches(".mini,.locked,.compact") || ui.getState().drawer) close();
    });
    observer.observe(deck, { attributes: true, attributeFilter: ["hidden"] });
    observer.observe(shell, { attributes: true, attributeFilter: ["class"] });
    return () => { abort.abort(); off(); observer.disconnect(); panel.remove(); toggle.remove(); layout(); };
  }
  window.YqkComments = { mount };
})();
