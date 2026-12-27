/* 睡前定时：到点只暂停这台电脑，房间里的朋友继续看。
 * 时间由后端走，窗口关了也照样数。这里只显示状态、下指令，不自己计时。
 */
(function (global) {
  "use strict";
  const KEY = "yqk.sleep";                                 // 上次自定的分钟数，最后要不要慢慢变轻
  const FADE = 15, MORE = 900, LONGEST = 86400;
  const two = n => String(n).padStart(2, "0");
  const clock = s => (s >= 3600 ? Math.floor(s / 3600) + ":" + two(Math.floor(s / 60) % 60) : Math.floor(s / 60)) + ":" + two(s % 60);
  const short = s => s > 60 ? Math.ceil(s / 60) + " 分" : s + " 秒";
  function load() {
    const prefs = { minutes: 45, fade: true };
    try {
      const saved = JSON.parse(localStorage.getItem(KEY));
      if (Number.isInteger(saved?.minutes) && saved.minutes >= 1 && saved.minutes <= 1440) prefs.minutes = saved.minutes;
      if (typeof saved?.fade === "boolean") prefs.fade = saved.fade;
    } catch (_) { /* 存坏了就用默认的 */ }
    return prefs;
  }

  /** st 是主界面的状态。got(state) 收下新状态，redraw() 请弹层重画。 */
  function create({ st, client, got, redraw }) {
    const prefs = load();
    let hint = "", busy = false, typed = null;             // typed 是「自定」里正在填的数，重画时别冲掉
    const keep = () => { try { localStorage.setItem(KEY, JSON.stringify(prefs)); } catch (_) { /* 只是记住习惯 */ } };
    // 直播和不知道多长的片子没有「播完」这回事。
    const episode = () => { const pb = st.playback; return pb.loaded && pb.ready !== false && !pb.live && !pb.ended && pb.dur > 0 && Number.isInteger(pb.entry); };
    const softens = () => st.player?.capabilities?.sleep_fade !== false;            // 外部播放器的声音不归这边管
    const on = () => Boolean(st.sleep?.active);

    /** 按钮和面板上的短字：还剩多久。没开着就是空的。 */
    const label = () => !on() ? "" : st.sleep.mode === "episode" ? "本集后" : short(st.sleep.remaining_seconds ?? 0);
    const tip = () => !on() ? "睡前定时" : st.sleep.mode === "episode" ? "播完本集就暂停这台电脑 · 点开可取消" : "还有 " + clock(st.sleep.remaining_seconds ?? 0) + " 暂停这台电脑 · 点开可取消";
    const pick = (value, text) => `<button type="button" class="yqk-btn sm plain" data-sleep="${value}">${text}</button>`;
    function html() {
      const s = st.sleep;
      const foot = (st.room.active && st.room.following ? "<small>只暂停我自己，朋友继续看。</small>" : "") + '<p class="sleep-hint" role="status" hidden></p>';
      if (on()) {
        const film = s.mode === "episode";
        return `<div class="sleep-now"><strong class="yqk-num"></strong><small></small>${film ? "" : '<span class="sleep-line"><i></i></span>'}</div>
          <div class="tool-row">${film ? "" : pick("more", "再加 15 分")}${pick("cancel", "取消定时")}</div>${foot}`;
      }
      return `<div class="sleep-picks">${[15, 30, 60].map(n => pick(n * 60, n + " 分")).join("")}${episode() ? pick("episode", "播完本集就停") : ""}</div>
        <form class="sleep-own"><label>自定<input type="number" min="1" max="1440" step="1" required value="${typed ?? prefs.minutes}" aria-label="自定分钟数">分钟</label>
          <button class="yqk-btn sm plain">开始</button></form>
        ${softens() ? `<button type="button" class="yqk-switch sleep-fade" data-sleep="fade" aria-pressed="${prefs.fade}">最后 ${FADE} 秒慢慢变轻<span class="yqk-toggle${prefs.fade ? " yes" : ""}"><i></i></span></button>` : ""}${foot}`;
    }
    /** 只改会变的字：提示，还有每秒在走的倒计时。提示出现或收起时高矮变了，返回真。 */
    function tick(box) {
      const s = st.sleep, now = box.querySelector(".sleep-now"), tell = box.querySelector(".sleep-hint");
      const put = (el, text) => { if (el.textContent !== text) el.textContent = text; };
      const tall = tell.hidden === !!hint;
      put(tell, hint);
      if (tall) tell.hidden = !hint;
      if (!now || !on()) return tall;
      const left = s.remaining_seconds ?? 0, film = s.mode === "episode";
      put(now.firstElementChild, film ? "播完本集就停" : clock(left));
      put(now.children[1], film ? "不接着放下一集" : s.fading ? "声音正在慢慢变轻" : s.fade_seconds ? `后暂停，最后 ${s.fade_seconds} 秒变轻` : "后暂停");
      const line = now.querySelector(".sleep-line > i");
      if (line) line.style.width = Math.min(100, left / Math.max(1, s.seconds) * 100).toFixed(1) + "%";
      return tall;
    }
    async function send(type, args = {}) {
      if (busy || !st.sleep) return;
      busy = true;
      hint = "";
      try { got(await client.request("sleep." + type, { ...args, rev: st.sleep.rev })); }
      catch (err) {
        // 不替人重发：另一扇窗刚改过，或者影片已经换了，都要看清楚再点一次。
        hint = { STALE_TIMER: "另一扇窗刚改过定时，已换成最新的，请再选一次。", STALE_MEDIA: "影片刚切换，请等它放起来再选。", NO_EPISODE: "这个片源没有片长，请用倒计时。" }[err?.code] || err?.message || "暂时设不了定时。";
        if (err?.code === "STALE_TIMER") try { got(await client.request("sleep.get", {})); } catch (_) { /* 等下一次状态 */ }
      } finally {
        busy = false;
        redraw();
      }
    }
    const count = seconds => send("set", { mode: "countdown", seconds, fade_seconds: prefs.fade && softens() ? Math.min(FADE, seconds) : 0 });
    function act(what) {
      if (what === "fade") { prefs.fade = !prefs.fade; keep(); redraw(); }
      else if (what === "cancel") send("cancel");
      else if (what === "more") count(Math.min(LONGEST, (st.sleep.remaining_seconds ?? 0) + MORE));
      else if (what === "episode") send("set", { mode: "episode", entry: st.playback.entry });
      else if (Number(what) > 0) count(Number(what));
    }
    function own(form) {
      const minutes = form.querySelector("input").valueAsNumber;
      if (!Number.isInteger(minutes) || minutes < 1 || minutes > 1440) return;
      prefs.minutes = minutes;
      typed = null;
      keep();
      count(minutes * 60);
    }
    /** 结构变了才要重画，秒数走动不算。 */
    const shape = () => [on(), st.sleep?.mode, episode(), st.room.active && st.room.following].join();
    return { label, tip, html, tick, act, own, shape, typing(value) { typed = /^\d{1,4}$/.test(value) ? value : ""; }, clear() { hint = ""; typed = null; } };
  }
  global.YqkSleep = { create };
})(window);
