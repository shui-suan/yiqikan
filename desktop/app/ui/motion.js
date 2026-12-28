/* 界面动效。只表现一次真实变化：不循环，不逐帧计算，跟随系统的“减少动态效果”。
 * 浮在视频上的方框只能淡入。位移会让宿主按移动中的位置挖洞，动画结束后也不会重算。
 * 同理不能位移 #video-slot 的任何祖先节点。
 */
(function (global) {
  "use strict";
  const OUT = "cubic-bezier(0.22, 1, 0.36, 1)";
  const TABS = ".yqk-seg,.yqk-nav,.yqk-scope-tabs,.mk-nav,.lib-tabs";
  const ACTIVE = '.on,.selected,[aria-pressed="true"]';
  const ROWS = ".yqk-row[data-row-id],.yqk-trash-row[data-trash-id],.lib-row[data-lib-id]";
  const MOVERS = ROWS + ",.yqk-group-label,.yqk-group-toggle,.yqk-load-more,.yqk-drop-hint";
  const REGIONS = "[data-list-scope],.yqk-trash-list,.yqk-trash-empty";
  const BLOCKS = ".yqk-history-more,.yqk-mini-bar,.yqk-resume,.yqk-empty-hero,.yqk-list-section";
  const LIMIT = 400;      // 更长的列表直接换内容，不为动画测量
  const REACH = 160;      // 位移上限，避免整屏飞行
  const reduced = global.matchMedia ? global.matchMedia("(prefers-reduced-motion: reduce)") : null;
  const settled = new WeakMap();

  const off = () => document.hidden || Boolean(reduced && reduced.matches);

  function play(el, frames, duration, more) {
    if (!el || !el.isConnected || !el.animate || off()) return null;
    return el.animate(frames, Object.assign({ duration, easing: OUT }, more));
  }

  // 只写起始帧，终点始终是元素自己的样式。
  function enter(el, { x = 0, y = 0, ms = 180 } = {}) {
    const from = { opacity: 0, offset: 0 };
    if (x || y) from.transform = `translate(${x}px, ${y}px)`;
    return play(el, [from], ms);
  }

  const pop = el => play(el, [{ opacity: 0.3, transform: "scale(0.72)", offset: 0 }], 180);

  function collapse(row) {
    const css = getComputedStyle(row);
    return play(row, [
      { height: row.offsetHeight + "px", minHeight: "0px", paddingTop: css.paddingTop, paddingBottom: css.paddingBottom, opacity: 1 },
      { opacity: 0, offset: 0.7 },
      { height: "0px", minHeight: "0px", paddingTop: "0px", paddingBottom: "0px", opacity: 0 },
    ], 170, { fill: "forwards" });
  }

  function tabs(box) {
    const groups = box.matches(TABS) ? [box] : Array.from(box.querySelectorAll(TABS));
    return groups.map(group => {
      const on = group.querySelector(ACTIVE);
      if (!on) return null;
      const a = group.getBoundingClientRect(), b = on.getBoundingClientRect();
      const { act = "", value = "", tab = "", lib = "" } = on.dataset;
      return { on, id: [act, value, tab, lib].join("|"), size: group.childElementCount,
        left: b.left - a.left, width: b.width,
        pseudo: group.matches(".yqk-nav,.yqk-scope-tabs") ? "::after" : "::before" };
    });
  }

  function movers(box) {
    const els = box.querySelectorAll(MOVERS);
    if (els.length > LIMIT) return [];
    const seen = {};
    return Array.from(els, el => {
      const d = el.dataset;
      let key = d.rowId ? "row|" + d.dragScope + "|" + d.rowId :
        d.trashId ? "trash|" + d.trashScope + "|" + d.trashId : d.libId ? "lib|" + d.libId : "";
      if (!key) {
        key = el.classList[0] + "|" + (d.listScope || "");
        seen[key] = (seen[key] || 0) + 1;
        key += "|" + seen[key];
      }
      return { el, key, rect: el.getBoundingClientRect() };
    }).filter(item => item.rect.height > 0);
  }

  const scopeOf = el => (el.dataset.listScope || "trash-" + el.dataset.scope);
  const blockOf = el => el.className;

  function snapshot(box) {
    // 动画途中再次重建时，从当前看到的位置和透明度接着走。
    const busy = performance.now() - (settled.get(box) || -1000) < 260;
    const at = new Map();
    for (const { el, key, rect } of movers(box)) {
      at.set(key, { top: rect.top, left: rect.left, opacity: busy ? Number(getComputedStyle(el).opacity) : 1 });
    }
    return { at, tabs: tabs(box),
      scopes: new Set(Array.from(box.querySelectorAll(REGIONS), scopeOf)),
      blocks: new Set(Array.from(box.querySelectorAll(BLOCKS), blockOf)) };
  }

  function settle(box, before) {
    const view = box.getBoundingClientRect();
    const shown = (top, height) => top < view.bottom && top + height > view.top;
    const items = movers(box), now = tabs(box);
    const fresh = Array.from(box.querySelectorAll(BLOCKS)).filter(el => !before.blocks.has(blockOf(el)));
    const covered = el => fresh.some(part => part !== el && part.contains(el));
    for (const el of box.querySelectorAll(REGIONS)) {
      if (!before.scopes.has(scopeOf(el)) && !covered(el)) fresh.push(el);
    }
    fresh.forEach(el => enter(el));
    for (const { el, key, rect } of items) {
      const old = before.at.get(key);
      if (!old) {
        if (el.matches(ROWS) && !covered(el) && shown(rect.top, rect.height)) enter(el, { y: -6 });
        continue;
      }
      const gap = old.top - rect.top, side = old.left - rect.left, fading = old.opacity < 0.98;       // 片单变成路线时有的条目会并排，左右也要滑
      if ((Math.abs(gap) < 1 && Math.abs(side) < 1 && !fading) || (!shown(rect.top, rect.height) && !shown(old.top, rect.height))) continue;
      const from = { transform: `translate(${Math.max(-REACH, Math.min(REACH, side))}px, ${Math.max(-REACH, Math.min(REACH, gap))}px)`, offset: 0 };
      if (fading) from.opacity = old.opacity;
      play(el, [from], 220);
    }
    now.forEach((tab, i) => {
      const old = before.tabs[i];
      if (!tab || !old || !tab.width || !old.width || tab.id === old.id || tab.size !== old.size) return;
      play(tab.on, [{ transform: `translateX(${old.left - tab.left}px) scaleX(${old.width / tab.width})`, offset: 0 }],
        200, { pseudoElement: tab.pseudo });
    });
    settled.set(box, performance.now());
  }

  // 包住一次重绘：条目从旧位置移到新位置，新增条目淡入，选中底色滑到新标签。
  function swap(box, change, still) {
    const before = still || off() || !box.firstElementChild ? null : snapshot(box);
    change();
    if (before) settle(box, before);
  }

  global.YqkMotion = { off, enter, pop, collapse, swap };
})(window);
