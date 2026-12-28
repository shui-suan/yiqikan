/* 下一集：自己看本机影片时，同一个文件夹里有接着的那一集，播控上就多一个按钮。
 * 一部片子只问一次，点了才放。放过的和平时打开影片一样记进片单，原来的顺序不动。
 * 哪一集、还在不在，都由后端说了算；页面只拿到文件名和一张一次有效的凭据。
 */
(function (global) {
  "use strict";
  /** button 是播控上那颗，redraw() 让小面板重画一次。 */
  function create({ st, client, button, redraw, showToast, dropToast }) {
    let asked = null, offer = null, busy = false, told = false, timer = 0;
    const able = () => st.player?.capabilities?.next_episode === true;
    /** 跟着房间时放什么由大家定，不问。 */
    const alone = () => !(st.room.active && st.room.following);
    const ripe = pb => able() && alone() && pb.loaded && !pb.loading && pb.ready !== false && Number.isInteger(pb.entry) && !pb.live && pb.kind !== "url";
    const near = () => { const pb = st.playback; return Boolean(offer && (pb.ended || pb.dur > 0 && pb.dur - pb.pos < 60)); };

    async function ask(entry, more = 2) {
      try {
        const got = await client.request("control.next_episode", { entry });
        if (asked !== entry || got?.entry !== entry) return;
        offer = got.available === true ? got : null;
        paint();
      } catch (err) {                                      // 两个窗口撞在一起问时让一让；别的问题就当没有下一集
        if (err?.code === "BUSY" && more && asked === entry) timer = setTimeout(ask, 500, entry, more - 1);
      }
    }
    let drawn = "";
    function paint() {
      const lit = near(), key = [offer?.title, lit].join("|");
      if (key === drawn) return;
      drawn = key;
      button.hidden = !offer;
      button.classList.toggle("lit", lit);
      button.title = offer ? "下一集：" + offer.title + "（N）" : "";
      redraw();
    }
    /** 播放状态每次更新都叫一声。 */
    function watch() {
      const pb = st.playback, key = ripe(pb) ? pb.entry : null;
      if (key !== asked) {
        clearTimeout(timer);
        asked = key;
        offer = null;
        told = false;
        dropToast("next-episode");                         // 上一部的那句别挂着
        if (key != null) ask(key);
      }
      paint();
      if (!pb.ended) told = false;
      else if (offer && !told) {                           // 放完了还停在这儿，才提一句。片单会自己接着放的话，这时候已经换片了
        told = true;
        const mine = asked;
        setTimeout(() => {
          const here = st.role === "combined" || st.companion || (st.role === "player" ? st.playerVisible !== false : st.playerVisible === false);      // 两个窗口都收得到，只有看得见的那个说
          if (here && offer && asked === mine && st.playback.ended) showToast("info", "下一集 " + offer.title, { act: "next-episode", label: "接着看" });
        }, 900);
      }
    }
    async function go() {
      if (!offer || busy) return;
      busy = true;
      const { entry, token } = offer;
      try { await client.request("control.next_episode", { entry, token }); }
      catch (err) {
        const stale = err?.code === "STALE_MEDIA";
        showToast("warn", stale ? "文件夹里的下一集有变化，看一眼再点" : err?.message || "没能打开下一集");
        if (asked === entry) { offer = null; paint(); if (stale) ask(entry); }       // 只重新问，不替人再点
      } finally { busy = false; }
    }
    return { watch, go, near, get offer() { return offer; }, close() { clearTimeout(timer); } };
  }
  global.YqkEpisode = { create };
})(window);
