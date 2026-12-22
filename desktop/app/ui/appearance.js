/* 声明式外观的唯一入口。插件只给有范围的数字，样式全部写在本地 CSS 里。
 * 缺项、类型不对时整体忽略，回到默认外观。超出范围的收到边界。
 */
(function (global) {
  "use strict";
  // spec：{ 参数名: [最小, 最大, CSS 变量, 换算] }
  function painter(cls, spec) {
    function clean(raw) {
      if (!raw || typeof raw !== "object") return null;
      const out = {};
      for (const [key, [lo, hi]] of Object.entries(spec)) {
        if (typeof raw[key] !== "number" || !Number.isFinite(raw[key])) return null;
        out[key] = Math.min(hi, Math.max(lo, raw[key]));
      }
      return out;
    }
    return function paint(el, raw) {
      const values = clean(raw);
      el.classList.toggle(cls, Boolean(values));
      for (const [key, [, , name, css = String]] of Object.entries(spec)) {
        if (!name) continue;
        if (values) el.style.setProperty(name, css(values[key]));
        else el.style.removeProperty(name);
      }
      return values;
    };
  }

  // 主题配色。明度固定在样式里，任何色相都保持文字可读。
  const theme = painter("yqk-tinted", {
    hue: [0, 360, "--tint-hue"], vivid: [0, 1, "--tint-vivid"],
    base: [0, 360, "--tint-base"], wash: [0, 1, "--tint-wash", v => v * 100 + "%"]
  });

  global.YqkAppearance = { painter, theme };
})(window);
