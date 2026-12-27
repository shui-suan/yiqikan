/* 应用内更新。下载、核对、备份和替换都在宿主里做，这里只发话和报进度。
 * 进度一秒来好几次，只改数字和那条线，不重画整块。旧宿主没有 phase，照旧跳到发布页。
 */
(function (global) {
  "use strict";
  const WHY = {
    UPDATE_NETWORK: "没连上 GitHub，看看网络再试。",
    UPDATE_TIMEOUT: "等太久没下完，换个时候再试。",
    UPDATE_INTEGRITY: "下载的文件没通过校验，没有安装。可以重新下载。",
    UPDATE_STORAGE: "没能写入文件。看看磁盘空间和文件夹权限，程序文件被改过也会这样。",
    UPDATE_FAILED: "没有更新成功，现在的版本没动。过一会儿再试。",
  };
  const DOING = { preparing: "正在核对和备份…", installing: "正在安装，一起看马上会关掉再打开。", cancelling: "正在取消…" };
  const mb = n => (n / 1048576).toFixed(1);
  const make = (tag, cls, text) => { const el = document.createElement(tag); if (cls) el.className = cls; if (text != null) el.textContent = text; return el; };

  function create({ st, client, icon, leave }) {
    let view = null;
    const now = () => st.updates || {}, percent = u => u.total > 0 ? Math.min(100, Math.floor(u.received / u.total * 100)) : null;
    /** 右下角按钮上写的字。窗口收着也看得到下到哪了。 */
    function label() {
      const u = now(), n = percent(u);
      return { downloading: n == null ? "连接中" : n + "%", preparing: "核对中", ready: "可以装了", installing: "安装中", cancelling: "取消中" }[u.phase] || "更新";
    }

    function mount(root) {
      let shown = "", said = "", waiting = false, closed = false;
      root.innerHTML = `<div class="lib-head"><strong class="ser-title"></strong><button type="button" class="yqk-btn quiet icon" aria-label="关闭" title="关闭 (Esc)" data-act="drawer-close">${icon("close", 15)}</button></div>
        <div class="up-body" tabindex="-1"><p class="bal-say"></p><p class="bal-say up-stop"></p>
        <div class="up-run"><div class="up-bar" role="progressbar" aria-label="下载进度" aria-valuemin="0" aria-valuemax="100"><i></i></div><p><span></span><b class="yqk-num"></b></p></div>
        <p class="up-said" role="status"></p></div><div class="sp-foot"></div>`;
      const $ = s => root.querySelector(s), [about, stop] = root.querySelectorAll(".up-body > .bal-say"), run = $(".up-run"), bar = $(".up-bar"), foot = $(".sp-foot");
      const btn = (op, text, cls = "plain") => { const b = make("button", "yqk-btn sm " + cls, text); b.type = "button"; b.dataset.up = op; b.disabled = waiting; return b; };

      function paint() {
        if (closed) return;
        const u = now(), { phase } = u, going = phase === "downloading" || phase in DOING, n = percent(u);
        if (phase === "downloading") {
          run.querySelector("span").textContent = n == null ? "正在连接 GitHub…" : `已下载 ${mb(u.received)} / ${mb(u.total)} MB`;
          run.querySelector("b").textContent = n == null ? "" : n + "%";
        }
        bar.firstElementChild.style.width = (phase === "downloading" ? n || 0 : 100) + "%";
        bar.classList.toggle("busy", phase in DOING || phase === "downloading" && n == null);
        if (phase === "downloading" && n != null) bar.setAttribute("aria-valuenow", n); else bar.removeAttribute("aria-valuenow");
        const key = JSON.stringify([phase, u.cancellable, u.available, u.version, u.error, waiting, said, st.playback.loaded, st.room.active]);
        if (key === shown) return;
        shown = key;
        const to = u.version || u.available, open = ["idle", "cancelled", "failed"].includes(phase) && u.available;
        $(".ser-title").textContent = to ? "更新到 " + to : "已经是最新版";
        about.textContent = to ? `现在是 ${u.current}。片单、设置、影片和播放器都不动，旧程序会先备份一份，装不上会自动换回来。` : `现在是 ${u.current}。`;
        stop.hidden = !to || !(open || phase === "ready" || phase === "downloading");
        stop.textContent = "安装时一起看会关掉再打开" + (st.room.active ? "，正在放的会停，房间也要重新进。" : st.playback.loaded ? "，正在放的会停。" : "。");
        run.hidden = !going;
        if (phase in DOING) { run.querySelector("span").textContent = DOING[phase]; run.querySelector("b").textContent = ""; }
        const bad = phase === "failed" ? WHY[u.error] || WHY.UPDATE_FAILED : "";
        $(".up-said").textContent = said || bad || (phase === "ready" ? "已经下好、核对过了，随时可以装。" : phase === "cancelled" ? "已取消，什么都没改。" : phase === "downloading" ? "可以先收起来接着看，进度写在更新按钮上。" : "");
        $(".up-said").classList.toggle("bad", Boolean(said || bad));
        const on = root.contains(document.activeElement) && document.activeElement.dataset.up;
        foot.replaceChildren(...(open ? [btn("now", phase === "failed" ? "再试一次" : "下载并重启", "primary"), btn("later", "先下载，稍后再装"), btn("page", "去 GitHub 看看", "quiet")]
          : phase === "ready" ? [btn("install", "更新并重启", "primary"), btn("close", "稍后", "quiet")]
          : u.cancellable ? [btn("cancel", "取消下载")] : []));
        foot.hidden = !foot.firstChild;
        if (on) (foot.querySelector(`[data-up="${on}"]`) || foot.querySelector("button") || $(".up-body")).focus({ preventScroll: true });
      }
      const ASK = { now: u => ["update_start", { version: u.available, install: true }], later: u => ["update_start", { version: u.available }],
        install: u => ["update_install", { version: u.version }], cancel: () => ["update_cancel", {}], page: u => ["open_update", { version: u.available }] };
      async function click(e) {
        const op = e.target.closest("[data-up]")?.dataset.up;
        if (!op || waiting) return;
        if (op === "close") return leave();
        const [type, data] = ASK[op](now());
        waiting = true; said = "";
        paint();
        try {
          const got = await client.request("window." + type, data);
          if (got?.phase && op !== "page") st.updates = got;       // 命令一收下就回话，下到哪由后面的事件说
        } catch (err) { said = err?.message || "没有成功，请再试一次。"; }
        waiting = false;
        paint();
      }
      root.addEventListener("click", click);
      paint();
      return view = { paint, destroy() { closed = true; view = null; root.removeEventListener("click", click); } };
    }
    return { mount, label, can: () => Boolean(now().phase), changed: () => view?.paint() };
  }
  global.YqkUpdater = { create };
})(window);
