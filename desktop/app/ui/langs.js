/* 默认语言：打开影片时先挑哪种音轨和字幕。每部片子自己换过的，后端另外记着，优先用那个。只存在这台电脑上。 */
(function (global) {
  "use strict";
  const AUDIO = [["", "跟随播放器"], ["jpn", "日语"], ["zho", "中文"], ["yue", "粤语"], ["eng", "英语"], ["kor", "韩语"]];
  const SUBS = [["", "跟随播放器"], ["zh-hans", "简体中文"], ["zh-hant", "繁体中文"], ["jpn", "日语"], ["eng", "英语"]];

  function create({ st, client, esc, showToast, redraw }) {
    let now = null, busy = false, denied = false;
    const on = () => st.player?.capabilities?.track_preferences === true && !denied;
    /** 打开设置页时读一次。 */
    async function load() {
      if (!on()) return;
      try { now = await client.request("control.track_preferences", {}); }
      catch (err) { if (err?.code === "BAD_REQUEST") denied = true; else return; }
      redraw();
    }
    async function send(change, words) {
      if (busy) return;
      busy = true;
      try { now = await client.request("control.track_preferences", change); showToast("ok", words); }
      catch (err) { showToast("warn", err?.message || "没有存上，请再试一次"); }
      finally { busy = false; redraw(); }
    }
    const act = (what, value) => what === "forget" ? send({ clear: true }, "每部片子的选择都忘掉了") : send({ [what]: value }, "下次打开影片时生效");
    function section() {
      if (!on() || !now) return "";
      const pick = (what, title, list) => {
        const is = now[what] || "", all = list.some(([v]) => v === is) ? list : [...list, [is, is]];      // 别处设过的语言也照样显示
        return '<label class="yqk-lang"><span>' + title + '</span><select data-lang="' + what + '" aria-label="默认' + title + '语言">' + all.map(([v, t]) => '<option value="' + esc(v) + '"' + (v === is ? " selected" : "") + '>' + esc(t) + '</option>').join("") + '</select></label>';
      };
      return '<div class="yqk-pref-group"><div class="yqk-pref-title">默认语言</div>' + pick("audio", "音轨", AUDIO) + pick("subtitle", "字幕", SUBS) +
        '<small class="yqk-pref-hint">打开影片时先挑这种，没有就跟随播放器。某部片子单独换过音轨、字幕或延迟，会按那次的来。</small>' +
        '<button type="button" class="yqk-btn plain sm" data-act="lang-forget">忘掉每部片子的选择</button></div>';
    }
    return { load, section, act };
  }
  global.YqkLangs = { create };
})(window);
