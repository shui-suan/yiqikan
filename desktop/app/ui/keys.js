/* 快捷键和手势速查。放映窗里按 ? 弹出来，面板里从「偏好设置」打开。
 * 这里只有文字和小图，不监听按键。改了快捷键，记得把这张表也改掉。
 */
(function (global) {
  "use strict";
  // 鼠标小图：亮起来的那一块就是要用的键。
  const PART = {
    left: '<path d="M1.5 9V8A6.5 6.5 0 0 1 8 1.5V9Z"/>',
    right: '<path d="M14.5 9V8A6.5 6.5 0 0 0 8 1.5V9Z"/>',
    wheel: '<rect x="6.4" y="4" width="3.2" height="6" rx="1.6"/>',
  };
  const mouse = part => `<svg class="key-mouse" viewBox="0 0 16 22" width="13" height="18" aria-hidden="true">${PART[part]}<rect x="1.5" y="1.5" width="13" height="19" rx="6.5"/><path d="M8 1.5V9M1.5 9h13"/></svg>`;
  // @左键 是鼠标，~按住 是动作，其余都是键帽。
  const token = k => k[0] === "@" ? mouse(k.slice(1)) : k[0] === "~" ? "<em>" + k.slice(1) + "</em>" : k === "+" || k === "–" ? "<i>" + k + "</i>" : "<kbd>" + k + "</kbd>";
  const GROUPS = {
    play: ["播放", [
      [["空格", "@left"], "暂停、继续"],
      [["←", "→"], "退、进 {step} 秒"],
      [["~按住", "←", "→"], "慢放、加速，松开恢复"],
      [["~按住", "@left"], "2 倍速，松开恢复"],
      [["Shift", "+", "←", "→"], "只动自己 {step} 秒，拖动也行"],
      [["↑", "↓"], "音量，加 Shift 调亮度"],
      [["~滚动", "@wheel"], "左半边调亮度，右半边调音量"],
      [["M", "J", "V"], "静音、选字幕、开关弹幕"],
      [["X"], "胆小鬼护盾 · 缩小画面、减弱声音，再按还原（mpv）"],
      [["B"], "插眼，加 Shift 标成高能"],
      [["S"], "复制这一帧，加 Shift 存图"],
      [["~按住", "G"], "默契加速，房间里的人都按住才生效"],
      [["E"], "给朋友发一下心跳，按住更亮。同时按就同频"],
      [["~按住", "Q"], "同看时在画面上画圈，松手收起激光笔"],
      [["N", "End"], "放下一集、直播回到最新"],
    ]],
    fine: ["细看", [
      [["Ctrl", "+", "←", "→"], "聚焦进度条，跳到前后足迹"],
      [["PgUp", "PgDn"], "上一章、下一章"],
      [[",", "."], "退、进一帧，停下来看"],
      [["[", "]", "\\"], "循环的起点、终点，取消循环"],
    ]],
    hall: ["放映厅", [
      [["H"], "坐后排、贴近看"],
      [["1", "–", "8"], "大笑、鼓掌、打 call、比心、爆米花、震惊、不敢看、哭"],
      [["~按住", "@right", "R"], "动作轮盘，移过去松手"],
      [["~按住", "Q"], "移到座位上逗猫，停在头上能摸头"],
      [["~按住", "@left"], "放在朋友头上，左右揉一揉"],
      [["~指着朋友", "4", "5"], "比心、丢爆米花给他。收到后按 5 传回去"],
      [["C"], "散场时把小票复制成图片"],
    ]],
    window: ["窗口", [
      [["F", "~双击", "@left"], "全屏"],
      [["P", "L"], "画中画、锁定画面"],
      [["W"], "固定或自动收起上下栏"],
    ]],
    pages: ["界面", [
      [["~按", "@wheel"], "拆开界面，切到别的页面"],
      [["Ctrl", "+", "F"], "搜片单"],
      [["Ctrl", "+", "V"], "打开复制的链接"],
      [["Esc", "?"], "逐级返回、这张卡"],
    ]],
  };
  /** seats 是有没有放映厅。单窗口的 W 是宽屏。 */
  function html({ seats, single, seekStep }) {
    const step = [3, 5, 10, 15].includes(seekStep) ? seekStep : 5;
    const section = key => {
      const [title, rows] = GROUPS[key];
      return `<section class="key-group"><h4>${title}</h4><dl>${rows.map(([keys, text]) =>
        `<div><dt>${keys.map(token).join("")}</dt><dd>${single && keys[0] === "W" ? "宽屏" : text.replace("{step}", step)}</dd></div>`).join("")}</dl></section>`;
    };
    const left = seats ? ["play", "fine"] : ["play"], right = seats ? ["hall", "window", "pages"] : ["fine", "window", "pages"];      // 两列差不多高
    return `<div class="key-sheet">${[left, right].map(list => `<div>${list.map(section).join("")}</div>`).join("")}</div>`;
  }
  global.YqkKeys = { html, GROUPS };
})(window);
