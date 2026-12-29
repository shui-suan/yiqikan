/* 片子放完以后：画面停在最后一幕，右下角浮出一张小卡，说清楚接下来会怎样、能做什么。
 * 要自己换片或收起画面的，先数几秒，点一下、按 Esc、拖进度条或重播就停在这儿。
 * 接着放由播放端数秒，这里照着显示；收起画面由界面数。卡片盖在视频上，外框只能淡入，不能挪。
 */
(function (global) {
  "use strict";
  const KEEP = "yqk.ending.keep", FOLD = 3000;
  const { split, series, card, reel: reelOf, put } = global.YqkKit;
  const tidy = text => { const { name, ep, part } = split(text); return name + (ep ? part ? " P" + ep : " 第 " + ep + " 话" : ""); };

  /** here() 说这个窗口看不看得见画面；busy() 说有没有别的大画面或抽屉挡着；after() 是片单里的下一部，together() 是房间里的下一部；
   * shows() 给出房间里现在能玩的几样；place() 说卡片离右、离下多远，能用多宽多高；name() 是正在放的片名。 */
  function create({ st, client, icon, esc, shell, here, busy, after, together, shows, episode, covers, place, name, laid, notify, act }) {
    const el = document.createElement("section");
    Object.assign(el, { id: "yqk-ending", hidden: true });
    el.dataset.videoHole = "";
    el.setAttribute("role", "status");
    el.setAttribute("aria-label", "放完了");
    el.innerHTML = '<canvas width="240" height="340" aria-hidden="true"></canvas><div class="en-body"><small></small><strong></strong><div class="en-ops"></div></div><button type="button" class="en-x" data-act="ending-close" title="关掉，留在最后一幕（Esc）" aria-label="关掉">' + icon("close", 14) + '</button><i class="en-bar"></i>';
    shell.append(el);
    const $ = s => el.querySelector(s), reel = reelOf(st);
    let view = "", until = 0, total = 0, closed = "", drawn = "", beat = 0, foldAt = 0, foldFor = null, art = { id: "", img: null };

    const alone = () => !(st.room.active && st.room.following);
    const kept = () => { try { return localStorage.getItem(KEEP) === String(st.playback.entry); } catch (_) { return false; } };
    /** 哪一次片尾。同一部重播完再到片尾，算新的一次。 */
    const which = () => alone() ? "p" + st.playback.entry : "r" + reel.current();
    const over = () => alone() ? Boolean(st.playback.ended) : reel.finished();

    /** 现在该摆哪一种。空的就是不摆。 */
    function read() {
      const pb = st.playback;
      if (!pb.loaded || pb.loading || pb.live || !over() || closed === which() || busy() || !here()) return "";
      if (!alone()) return together() || shows().length ? "room" : "";
      if (pb.ending_next) return "next";
      return st.prefs.end === "compact" && !kept() ? "fold" : "rest";
    }
    /** 播放收完自动收起画面：两个窗口一起数，哪边点了「留在这部」都算。返回真就是该收了。 */
    function folding() {
      const pb = st.playback, on = alone() && pb.loaded && !pb.loading && !pb.live && pb.ended && st.prefs.end === "compact" && !kept() && !pb.ending_next;
      if (!on) { foldFor = null; foldAt = 0; return false; }
      if (foldFor !== pb.entry) { foldFor = pb.entry; foldAt = performance.now() + FOLD; }
      return performance.now() >= foldAt;
    }

    const btn = (op, text, cls = "", more = "") => `<button type="button" class="yqk-btn sm ${cls}" data-act="${op}"${more}>${text}</button>`;
    const quote = text => "《" + esc(tidy(text)) + "》";
    function paint() {
      const next = read(), was = view;
      view = next;
      if (!next) { if (!el.hidden) { el.hidden = true; put($(".en-ops"), ""); laid(); } drawn = ""; stop(); return; }
      const pb = st.playback, line = next === "rest" ? after() : null, near = next === "rest" ? episode()?.offer : null;
      // 片单下一部是同一部剧就接着它；不相干的，先给同文件夹的下一集，片单那部放在旁边
      const mate = line && (!near || line.title === near.title || series(line.title) === series(name()));
      const follow = next === "room" ? together() : next === "next" ? pb.ending_next : mate ? line : null, offer = follow ? null : near;
      let small = follow || offer || next === "room" ? "刚看完 " + tidy(name()) : "放完了", strong = "", ops = "";
      if (next === "next") { strong = quote(follow.title); ops = btn("ending-now", icon("play", 13) + "立即播放", "primary") + btn("ending-keep", "留在这部", "plain"); }
      else if (next === "fold") { strong = "画面要收起来了"; ops = btn("ending-keep", "留在这部", "primary") + btn("ending-fold", "立刻收起", "plain"); }
      else if (next === "room") {
        strong = follow ? "下一部" + quote(follow.title) : "这部放完了";
        ops = (follow ? btn("ending-room", icon("play", 13) + "接着放", "primary") : "") + shows().map(([op, text, pic]) => btn(op, icon(pic, 13) + text, "plain")).join("") + (st.room.canControl === false ? "" : btn("ending-again", icon("again", 13) + "重播", "quiet"));
      } else {
        strong = follow ? "接着看" + quote(follow.title) : offer ? "下一集" + quote(offer.title) : quote(name());
        ops = (follow ? btn("ending-next", icon("play", 13) + "播放", "primary") : offer ? btn("ending-episode", icon("next", 13) + "接着看", "primary", ' title="N"') : "") + btn("ending-again", icon("again", 13) + "重播", follow || offer ? "plain" : "primary", ' title="空格"') + (offer && line ? btn("ending-next", "片单下一部", "quiet", ` title="${esc(line.title)}"`) : "") + (follow || offer ? "" : btn("ending-pick", "选新片", "plain"));
      }
      const top = $("small"), head = $("strong");
      if (top.textContent !== small && next !== "next" && next !== "fold") top.textContent = small;
      if (head.dataset.html !== strong) { head.dataset.html = strong; head.innerHTML = strong; head.title = head.textContent; }
      put($(".en-ops"), ops);
      picture(follow?.title || offer?.title || name(), follow);
      const left = next === "next" ? pb.ending_next.remaining_ms : next === "fold" ? foldAt - performance.now() : 0;
      if (next === "next" || next === "fold") count(left, next === "next" ? pb.ending_next.total_ms || 4000 : FOLD, was !== next);
      else stop();
      seat();
      if (el.hidden) { el.hidden = false; laid(); }
    }
    /** 小海报：先用片名排的那张，有真封面再换上。 */
    function picture(title, it) {
      const id = it?.id == null ? "" : String(it.id), mine = alone(), key = title + "/" + id + (art.id === id && art.img ? "*" : "") + (mine ? "" : covers?.get(it) ? "*" : "");
      if (drawn === key) return;
      drawn = key;
      const g = $("canvas").getContext("2d"), img = mine ? art.id === id && art.img : covers?.get(it);
      g.imageSmoothingQuality = "high"; card(g, title, img || null, 0, 0, 240, 340, true);
      if (mine && id && art.id !== id && st.player?.capabilities?.posters === true) {
        art = { id, img: null };
        client.request("queue.poster", { id }).then(async got => {
          if (art.id !== id || String(got?.id) !== id || !/^data:image\/jpeg;base64,[\w+/=]+$/.test(got.image || "")) return;
          const pic = new Image(); pic.src = got.image; await pic.decode(); pic.born = 0;
          if (art.id === id) { art.img = pic; paint(); }
        }).catch(() => { /* 没有封面就用排的那张 */ });
      }
    }
    // 数秒：条子交给浏览器自己缩，字每秒换一次
    function count(left, all, fresh) {
      const now = performance.now(), bar = $(".en-bar");
      if (fresh || Math.abs(until - now - left) > 350) {
        until = now + left; total = all;
        bar.getAnimations().forEach(a => a.cancel());
        bar.animate([{ transform: `scaleX(${Math.max(0, Math.min(1, left / all))})` }, { transform: "scaleX(0)" }], { duration: Math.max(1, left), fill: "forwards" });
      }
      el.classList.add("counting");
      if (!beat) beat = setInterval(tell, 200);
      tell();
    }
    function tell() {
      const s = Math.max(1, Math.ceil((until - performance.now()) / 1000)), text = view === "next" ? s + " 秒后接着看" : "刚看完，" + s + " 秒后收起";
      if (view !== "next" && view !== "fold") return stop();
      if ($("small").textContent !== text) $("small").textContent = text;
    }
    function stop() { clearInterval(beat); beat = 0; until = 0; el.classList.remove("counting"); $(".en-bar").getAnimations().forEach(a => a.cancel()); }
    function seat() {
      const [right, bottom, width, high] = place(), style = `right:${Math.round(right)}px;bottom:${Math.round(bottom)}px;max-width:${Math.round(Math.min(392, width))}px`;
      el.classList.toggle("tight", width < 330 || high < 190); el.classList.toggle("bare", high < 126);
      if (el.dataset.at !== style) { el.dataset.at = style; el.style.cssText = style; if (!el.hidden) laid(); }
    }

    /** 不自动换、不自动收了。两个窗口都要知道。 */
    function keep() {
      try { localStorage.setItem(KEEP, String(st.playback.entry)); } catch (_) { /* 只影响这个窗口 */ }
      if (st.playback.ending_next) client.request("control.auto_next", { op: "cancel", entry: st.playback.entry }).catch(() => { /* 已经换过去或者已经取消，照新状态画 */ });
      foldFor = null; st.playback.ending_next = null; paint();
    }
    async function press(op) {
      const pb = st.playback;
      if (op === "close") { const auto = view === "next" || view === "fold"; closed = which(); if (auto) keep(); return paint(); }
      if (op === "keep") return keep();
      if (op === "fold") { foldAt = 0; return act.fold(); }
      if (op === "pick") return act.pick();
      if (op === "episode") return episode()?.go();
      if (op === "next") { const it = after(); return it && act.play(it.id); }
      if (op === "room") { const it = together(); return it && act.next(it.id); }
      if (op === "now") {                                     // 陌生网站要先确认，走平时选片那一套
        const id = pb.ending_next?.id;
        return client.request("control.auto_next", { op, entry: pb.entry }).catch(err => { if (id && !/^STALE/.test(err?.code || "")) act.play(id); });
      }
      try {
        if (op === "again" && alone()) await client.request("control.play", {});
        else if (op === "again") { await client.request("control.seek", { pos: 0, mode: "absolute", scope: "room" }); await client.request("control.play", { scope: "room" }); }
      } catch (err) { if (!/^STALE/.test(err?.code || "")) notify("warn", err?.message || "没有成功，请再试一次"); }
    }
    const heard = e => { if (e.key === KEEP) { foldFor = null; paint(); } };
    global.addEventListener("storage", heard);
    return { press, folding, kept,
      /** 窗口变了，或者别的大画面刚开刚收：重新看该不该摆、摆哪儿。 */
      place() { if (!el.hidden || over()) paint(); },
      get visible() { return !el.hidden; }, get counting() { return view === "next" || view === "fold"; },
      /** 片尾这一刻由小卡管着：该说的都在卡上，别处不用再弹提示。关掉了也算。 */
      get minds() { return st.playback.loaded && !st.playback.live && over() && here(); },
      /** 停在最后一幕、还没关掉卡片时，播控一直露着。 */
      get lingering() { return over() && closed !== which() && !busy() && st.playback.loaded && !st.playback.live; },
      changed() { reel.follow(); if (closed && (closed !== which() || !over())) closed = ""; if (!st.playback.ended && kept()) { try { localStorage.removeItem(KEEP); } catch (_) { /* 下一部自己会盖掉 */ } } paint(); },
      destroy() { stop(); global.removeEventListener("storage", heard); el.remove(); } };
  }
  global.YqkEnding = { create };
})(window);
