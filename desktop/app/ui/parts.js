/* 组件：播放器、解析器这些随用随下的零件，在插件中心里点一下就装上或修好。
 * 从哪下、怎么核对、写到哪都归宿主管，网页只说要哪一个。一次只跑一项，两扇窗看到的是同一项。
 */
(function (global) {
  "use strict";
  const PARTS = {
    "yt-dlp": ["网页视频解析", "打开 B 站、YouTube 这些网页链接要靠它。", '<path d="M10 14a4.5 4.5 0 0 0 6.4 0l3-3a4.5 4.5 0 0 0-6.4-6.4l-1.2 1.2M14 10a4.5 4.5 0 0 0-6.4 0l-3 3a4.5 4.5 0 0 0 6.4 6.4l1.2-1.2"/>'],
    mpv: ["内置播放器", "没选自己的播放器时，用它放片子。", '<rect x="2.5" y="4.5" width="19" height="15" rx="3"/><path d="m10 9 5 3-5 3Z"/>'],
    deno: ["YouTube 运行时", "一部分 YouTube 视频要用到。不看 YouTube 可以不装。", '<circle cx="12" cy="12" r="9"/><path d="m9 9-3 3 3 3m6-6 3 3-3 3"/>'],
    browser: ["浏览器一键送片", "在 Chrome 或 Edge 里点一下扩展，网页上的视频就送过来。", '<rect x="2.5" y="4" width="19" height="16" rx="3"/><path d="M2.5 9h19M6 6.5h.01M9 6.5h.01M12 12v5m-2.5-2.5L12 17l2.5-2.5"/>'],
  };
  const DOING = { checking: "正在检查…", verifying: "正在核对…", activating: "正在启用…", registering: "正在登记…", cancelling: "正在取消…" };
  const LINK = { registered: "已连上", missing: "没连", other: "连的是另一份一起看", unknown: "看不出来" }, BOTH = { registered: "都连上了", missing: "都没连", other: "连的都是另一份一起看" };
  const running = t => Boolean(t && (t.phase === "downloading" || t.phase in DOING));
  const mb = n => (n / 1048576).toFixed(1);
  const make = (tag, cls, text) => { const el = document.createElement(tag); if (cls) el.className = cls; if (text != null) el.textContent = text; return el; };

  function create({ st, client }) {
    let view = null, task = null, said = {};                // said 是每一项最近一次的结果，收起再打开还在
    const on = () => st.components === true;
    /** 装完了说一句接下来怎么用。 */
    const done = t => t.id === "browser" ? "登记好了。再到浏览器的扩展页打开开发者模式，加载程序文件夹里的 tools\\extension。"
      : t.restart_required ? "装好了，重开一起看以后生效。" : t.active ? "装好了，下次打开链接就能用。" : "装好了。";
    function took(next) {
      const was = task;
      task = next;
      if (running(next)) delete said[next.id];
      else if (next?.id && (!was || running(was) || was.id !== next.id)) {
        said[next.id] = next.phase === "failed" ? { bad: true, text: next.error?.message || "没有成功，请再试一次。" }
          : next.phase === "cancelled" ? { text: "已取消，什么都没改。" } : next.phase === "done" ? { text: done(next) } : null;
        view?.load();
      }
      view?.paint();
    }

    function mount(box) {
      let data = null, asked = "", failed = "", closed = false, heard = 0, seq = 0;
      const rows = new Map();
      box.replaceChildren(make("p", "mk-meta", "正在检查组件…"));
      async function load() {
        const mine = ++seq, mark = heard;
        try {
          const got = await client.request("window.components", {});
          if (closed || mine !== seq) return;
          data = got; failed = "";
          if (mark === heard && got.task) task = got.task;   // 查的时候又来了新进度，以新的为准
        } catch (err) { if (closed || mine !== seq) return; failed = err?.message || "没读到组件的情况。"; }
        paint();
      }
      function build() {
        const list = make("section", "mk-shelf pt-list");
        list.setAttribute("aria-label", "组件");
        for (const id in PARTS) {
          const [name, use, path] = PARTS[id], row = make("article", "mk-row pt-row"), head = make("div", "mk-view"), mark = make("span", "mk-symbol mk-part"), words = make("span"), acts = make("div", "mk-actions"), more = make("div", "pt-more");
          mark.innerHTML = `<svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
          row.dataset.part = id;
          words.append(make("strong", "", name), make("small"));
          head.append(mark, words);
          more.innerHTML = '<div class="pt-run" hidden><div class="up-bar" role="progressbar" aria-label="下载进度" aria-valuemin="0" aria-valuemax="100"><i></i></div><p><span></span><b class="yqk-num"></b></p></div><p class="pt-said" role="status" hidden></p><div class="pt-ask" role="group" hidden></div>';
          row.append(head, acts, make("p", "", use), more);
          list.append(row);
          rows.set(id, { row, info: words.lastChild, acts, more, key: "" });
        }
        box.replaceChildren(list, make("p", "mk-note pt-note", "都从各自官方的发布页下载，核对过校验码才装。不碰你的片单和影片。"));
      }
      const btn = (op, id, text, cls = "plain", off = false) => { const b = make("button", "yqk-btn sm " + cls, text); b.type = "button"; b.dataset.pt = op; b.dataset.id = id; b.disabled = off; b.setAttribute("aria-label", text + PARTS[id][0]); return b; };
      /** 一项现在怎么样、能做什么。做什么要不要先问一句，也在这里定。 */
      function read(item) {
        const { id, status, version } = item, v = version ? "v" + String(version).replace(/^v/, "") : "";
        if (id === "browser") {
          const other = item.chrome === "other" || item.edge === "other", ready = item.chrome === "registered" && item.edge === "registered" && status === "installed";
          return { info: item.chrome === item.edge ? "Chrome 和 Edge " + (BOTH[item.chrome] || LINK.unknown) : `Chrome ${LINK[item.chrome] || LINK.unknown} · Edge ${LINK[item.edge] || LINK.unknown}`, op: status === "unsafe" ? "" : ready ? "" : item.can_remove ? "修复" : "连上", drop: item.can_remove && ready,
            ask: other ? "浏览器现在连的是另一份一起看。要改成连这一份吗？" : "会给当前 Windows 用户登记 Chrome 和 Edge 两项，让扩展找得到一起看。随时可以断开。", replace: other, bad: status === "unsafe" };
        }
        if (status === "installed") return { info: v + (id !== "mpv" ? "" : data.builtin_active ? " · 正在用" : " · 备用，你选了别的播放器") };
        if (status === "mismatch") return { info: "文件和官方的对不上", op: "修复", ask: "会用官方的 " + v + " 换掉现在这个文件。", replace: true };
        if (status === "unsafe") return { info: "这个位置动不了，看看程序文件夹的权限", bad: true };
        if (id === "yt-dlp" && data.resolver_source === "adjacent") return { info: "没装，现在用的是你播放器旁边那份", op: "也装一份", quiet: true };
        return { info: "还没装" + (v ? " · " + v : ""), op: "装上" };
      }
      function paint() {
        if (closed) return;
        if (!data) { if (failed) { const b = make("button", "yqk-btn sm plain", "再试一次"); b.type = "button"; b.dataset.pt = "load"; box.replaceChildren(make("p", "mk-meta", failed), b); } return; }
        if (!rows.size || !box.contains(rows.values().next().value.row)) { rows.clear(); build(); }
        const busy = running(task);
        for (const [id, r] of rows) {
          const item = data.items.find(x => x.id === id);
          r.row.hidden = !item;
          if (!item) continue;
          const mine = busy && task.id === id, run = r.more.querySelector(".pt-run"), bar = run.querySelector(".up-bar");
          if (mine) {
            const n = task.total > 0 ? Math.min(100, Math.floor(task.received / task.total * 100)) : null, down = task.phase === "downloading";
            run.querySelector("span").textContent = down ? n == null ? "正在连接…" : `已下载 ${mb(task.received)} / ${mb(task.total)} MB` : DOING[task.phase];
            run.querySelector("b").textContent = down && n != null ? n + "%" : "";
            bar.firstElementChild.style.width = (down ? n || 0 : 100) + "%";
            bar.classList.toggle("busy", !down || n == null);
            if (down && n != null) bar.setAttribute("aria-valuenow", n); else bar.removeAttribute("aria-valuenow");
          }
          const s = read(item), note = !busy || !mine ? said[id] : null, key = JSON.stringify([s, busy, mine && task.cancellable, asked === id, note]);
          if (key === r.key) continue;
          r.key = key;
          const held = r.row.contains(document.activeElement) && document.activeElement.dataset.pt, ask = r.more.querySelector(".pt-ask"), told = r.more.querySelector(".pt-said");
          r.info.textContent = s.info;
          r.row.classList.toggle("ready", item.status === "installed");
          r.acts.replaceChildren(...(mine ? task.cancellable ? [btn("cancel", id, "取消", "quiet")] : []
            : asked === id ? [] : s.op ? [btn("get", id, s.op, s.quiet ? "plain" : "mk-install", busy)] : s.drop ? [btn("drop", id, "断开", "quiet", busy)] : s.bad ? [] : [make("span", "pt-ok", "已就绪")]));
          run.hidden = !mine;
          told.hidden = !note;
          told.textContent = note?.text || "";
          told.classList.toggle("bad", Boolean(note?.bad));
          ask.hidden = asked !== id || busy || !s.ask;
          ask.replaceChildren(...(ask.hidden ? [] : [make("span", "", s.ask), btn("no", id, "取消", "quiet"), btn("yes", id, "确认", "plain")]));
          if (!ask.hidden) ask.scrollIntoView({ block: "nearest" });
          if (held) (r.row.querySelector(`[data-pt="${ask.hidden ? held : "yes"}"]:not(:disabled)`) || r.row.querySelector("[data-pt]:not(:disabled)"))?.focus({ preventScroll: true });
        }
      }
      async function send(type, args) {
        asked = "";
        delete said[args.id];
        const mark = heard;
        try {
          const got = await client.request("window." + type, args);
          if (closed) return;
          if (got?.phase && mark === heard) took(got);        // 回话比事件晚到时，以事件为准
          if (type === "component_remove") await load();
        } catch (err) {
          if (closed) return;
          if (["COMPONENT_OTHER", "COMPONENT_REPLACE"].includes(err?.code)) asked = args.id;      // 又变了样，回到确认那一步
          said[args.id] = { bad: true, text: err?.message || "没有成功，请再试一次。" };
          await load();
        }
        paint();
      }
      function click(e) {
        const t = e.target.closest("[data-pt]"), { pt: op, id } = t?.dataset || {};
        if (!t || t.disabled) return;
        const item = data?.items.find(x => x.id === id), s = item && read(item);
        if (op === "load") { failed = ""; box.replaceChildren(make("p", "mk-meta", "正在检查组件…")); return void load(); }
        if (op === "cancel") return void send("component_cancel", { id });
        if (op === "drop") return void send("component_remove", { id });
        if (op === "no") { asked = ""; return paint(); }
        if (op === "get" && s.ask) { asked = id; delete said[id]; return paint(); }
        send("component_install", { id, ...(op === "yes" && s.replace ? { replace: true } : {}) });
      }
      box.addEventListener("click", click);
      load();
      return view = { paint, load, heard() { heard++; }, back() { if (!asked) return false; asked = ""; paint(); return true; }, destroy() { closed = true; view = null; box.removeEventListener("click", click); } };
    }
    return { on, mount, took(next) { view?.heard(); took(next); } };
  }
  global.YqkParts = { create };
})(window);
