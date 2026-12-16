/* 一起看桌面 UI 本地矢量图标库（零外部资源依赖） */
(function (global) {
  "use strict";

  const GLYPHS = {
    sound: "M3 9h4l5-4v14l-5-4H3z M16 8q4 4 0 8 M19 5q7 7 0 14",
    muted: "M3 9h4l5-4v14l-5-4H3z M16 9l6 6m0-6l-6 6",
    sun: "M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0 M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5",
    cinema: "M2 5.5h20v13H2z M6 9v6m12-6v6",
    mini: "M21 8V4H3v15h6 M12 11h10v8H12z",
    restore: "M10 4H4v6M4 4l7 7 M14 5h6v14H4v-5m8-2h8v7h-8z",
    down: "M6 9l6 6 6-6",
    right: "M9 6l6 6-6 6",
    back: "M20 12H4m7-7-7 7 7 7",
    folder: "M2.5 18.6V5.4A1.9 1.9 0 0 1 4.4 3.5h4.2l2.6 3h8.3a2 2 0 0 1 2 2v2.2M3 19l2.2-8a1.7 1.7 0 0 1 1.7-1.3h14.3a1 1 0 0 1 1 1.2L20 19a2 2 0 0 1-2 1.5H4.4A1.8 1.8 0 0 1 2.5 18",
    user: "M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4.5 21v-1.2c0-7.1 15-7.1 15 0V21",
    users: "M13 8a3.8 3.8 0 1 1-7.6 0 3.8 3.8 0 1 1 7.6 0M2 20v-.7c0-6.5 14-6.5 14 0v.7M16.2 4.6a3.8 3.8 0 0 1 0 7.1M18.7 15c2.3.6 3.3 2 3.3 4.2v.8",
    adduser: "M13 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M2 20v-1c0-6.3 14-6.3 14 0v1M19 7v6m-3-3h6",
    plus: "M5 12h14M12 5v14",
    close: "M6 6l12 12M18 6 6 18",
    check: "m4.5 12.5 4.5 4.6L20 6.5",
    list: "M3 5h17M3 11h10M3 17h8M16 13l6 4-6 4z",
    plug: "M4 5h5V3.8a2.5 2.5 0 1 1 5 0V5h5v5h1.2a2.5 2.5 0 1 1 0 5H19v5h-5v-1.5a2.5 2.5 0 1 0-5 0V20H4v-5h1a2.5 2.5 0 1 0 0-5H4z",
    panel: "M4.8 4h14.4Q22 4 22 6.8v10.4q0 2.8-2.8 2.8H4.8Q2 20 2 17.2V6.8Q2 4 4.8 4ZM15 4.4v15.2",
    chat: "M21 14.5a4 4 0 0 1-4 4H9L4 22v-4.3a4.5 4.5 0 0 1-2-4V7a4 4 0 0 1 4-4h11a4 4 0 0 1 4 4zM7 9h9m-9 4h5",
    send: "M2.6 10.3 21 3l-5.8 18-4.1-7.9L2.6 10.3zM11.1 13.1 21 3",
    full: "M9 3H4a1 1 0 0 0-1 1v5M15 3h5a1 1 0 0 1 1 1v5M9 21H4a1 1 0 0 1-1-1v-5M15 21h5a1 1 0 0 0 1-1v-5",
    small: "M8.5 3v5.5H3M15.5 3v5.5H21M8.5 21v-5.5H3M15.5 21v-5.5H21",
    signal: "M3 19v-2m5 2v-6m5 6V9m5 10V5",
    more: "M4 12h.1m7.8 0h.1m7.8 0h.1",
    wave: "M3 9v6m4.5-9v12M12 3v18m4.5-13v8M21 10v4",
    lock: "M6 10h12a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2M7 10V7a5 5 0 1 1 10 0v3M12 14v3",
    share: "M14 3l8 7.2-8 7.3v-4.4c-6.1 0-9.5 2.4-12 7.2.3-9 4.3-13.4 12-13.4V3Z",
    link: "M10 13a5 5 0 0 0 7.6.5l3-3a5 5 0 0 0-7.1-7.1L12 5m2 6a5 5 0 0 0-7.6-.5l-3 3a5 5 0 0 0 7.1 7.1L12 19",
    copy: "M9 8h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2V10a2 2 0 0 1 2-2ZM16 5V4a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2",
    leave: "M10 4H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h5m5-13 5 5-5 5m-7-5h12",
    trash: "M4 6h16m-14 0 1 14h10l1-14M9 6V3h6v3m-5 4v6m4-6v6",
    film: "M3 6a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6zm4-2v16m10-16v16M3 10h4m10 0h4M3 14h4m10 0h4",
    alert: "M12 3 2.5 20h19L12 3zm0 6v5m0 3.2h.01",
    refresh: "M20 11a8 8 0 1 0 1.4 4.5M20 4v7h-7",
    shield: "M12 3 4 6.5v5.3c0 4.8 3.4 8.5 8 9.7 4.6-1.2 8-4.9 8-9.7V6.5L12 3z",
  };

  function icon(name, size) {
    const w = size || 18;
    let inner = '<path d="' + (GLYPHS[name] || "") + '"/>';
    if (name === "play") {
      inner = '<path fill="currentColor" stroke="currentColor" stroke-linejoin="round" d="M5.5 3.5 20 12 5.5 20.5Z"/>';
    } else if (name === "pause") {
      inner = '<g fill="currentColor" stroke="none"><rect x="4.5" y="3.5" width="5.2" height="17" rx="1.3"/><rect x="14.3" y="3.5" width="5.2" height="17" rx="1.3"/></g>';
    } else if (name === "b10" || name === "f10") {
      inner =
        '<path transform="' +
        (name === "f10" ? "translate(24) scale(-1 1)" : "") +
        '" d="M4 3v5h5M4 8A9.1 9.1 0 1 1 3 15"/>' +
        '<text x="12.2" y="16.4" font-size="9.1" font-family="Segoe UI,Arial" font-weight="700" stroke="none" fill="currentColor" text-anchor="middle">10</text>';
    }
    const sw = name === "more" ? 3.4 : name === "signal" || name === "wave" ? 2.4 : 1.8;
    return (
      '<svg width="' +
      w +
      '" height="' +
      w +
      '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="' +
      sw +
      '" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      inner +
      "</svg>"
    );
  }

  function logo(size) {
    const w = size || 30;
    return (
      '<svg width="' +
      w +
      '" height="' +
      w +
      '" viewBox="0 0 40 40" fill="none" aria-hidden="true">' +
      '<path d="M3 9.5Q3 3.6 8.1 6.5L27 17.1Q32 20 27 22.9L8.1 33.5Q3 36.4 3 30.5Z" fill="#ff8a42"/>' +
      '<path d="M14 9.5Q14 3.6 19.1 6.5L37 17.1Q42 20 37 22.9L19.1 33.5Q14 36.4 14 30.5Z" fill="#ffd089"/>' +
      '<path d="M14 9.8 27 17.1Q32 20 27 22.9L14 30.2Z" fill="#ff6025"/>' +
      "</svg>"
    );
  }

  const AVATAR_PALETTES = [
    ["#ffbd73", "#fff4dc", "#492f26", "#f47f60", "#35978b"],
    ["#a8d4df", "#2a3446", "#ffdf81", "#f9a0a0", "#f5845b"],
    ["#c7b8f5", "#242134", "#ffe49e", "#f7a8b8", "#72e0bb"],
    ["#b7e3c9", "#28362e", "#ffe08a", "#f59d7e", "#ff924e"],
  ];

  function hashIndex(text) {
    const str = String(text || "");
    let h = 0;
    for (let k = 0; k < str.length; k += 1) {
      h = (h * 31 + str.charCodeAt(k)) >>> 0;
    }
    return h % AVATAR_PALETTES.length;
  }

  function avatar(name, size) {
    const w = size || 34;
    const idx = hashIndex(name);
    const p = AVATAR_PALETTES[idx];
    const isLightFur = idx === 0;
    return (
      '<svg width="' +
      w +
      '" height="' +
      w +
      '" class="yqk-avatar" viewBox="0 0 60 60" aria-hidden="true">' +
      '<rect width="60" height="60" fill="' + p[0] + '"/>' +
      '<path fill="' + p[1] + '" d="M9 37Q6 27 11 11Q12 7 24 19Q30 18 37 19Q48 7 50 11Q54 24 51 34Q57 47 45 54L49 61H9L14 52Q4 45 9 37Z"/>' +
      '<path d="M13 24 14 15 21 22M40 22 47 15 48 24" fill="' + p[3] + '"/>' +
      (isLightFur ? '<path fill="#ea9144" d="M21 20Q26 18 32 19L30 26Q28 30 27 20L25 27Q24 29 21 20"/>' : "") +
      '<g fill="' + p[2] + '"><ellipse cx="21" cy="35" rx="2.6" ry="3.8"/><ellipse cx="39" cy="35" rx="2.6" ry="3.8"/></g>' +
      '<g stroke="' + (isLightFur ? "#674635" : "#f5ddd2") + '" stroke-width="1.6" fill="none" stroke-linecap="round">' +
      '<path d="M26 41Q28 44 30 40Q32 44 34 41M5 37l8 2m-7 5 7-1m42-6-8 2m7 5-7-1"/></g>' +
      '<path d="M27 38h6l-3 3Z" fill="' + p[3] + '"/>' +
      '<path d="M16 53Q29 59 44 53l1 3q-16 6-30 0Z" fill="' + p[4] + '"/>' +
      "</svg>"
    );
  }

  global.YqkIcons = { icon: icon, logo: logo, avatar: avatar };
})(window);
