/* 一起看桌面 UI 本地矢量图标库（零外部资源依赖 · 轻盈细描边版） */
(function (global) {
  "use strict";

  const GLYPHS = {
    lamp: "M4 9 15 3l5 8-11 6zM8 7l5 8M9 17l-3 4-3-5 3-3M17 15l1 3m3-5 1 1m-9 4v3",
    search: "M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0M15.1 15.1 21 21",
    sound: "M3 9h4l5-4v14l-5-4H3z M16 8q4 4 0 8 M19 5q7 7 0 14",
    muted: "M3 9h4l5-4v14l-5-4H3z M16 9l6 6m0-6l-6 6",
    sun: "M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0 M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5",
    sleep: "M19.5 15.6A8.3 8.3 0 1 1 9 4.6a6.7 6.7 0 0 0 10.5 11zM14.5 3.8h5.2l-5.2 5.6h5.2",
    ask: "M8.8 9a3.3 3.3 0 1 1 4.7 3c-1 .5-1.5 1.1-1.5 2.2M12 17.6h.01",
    nitro: "M4 6l7 6-7 6zM12.5 6l7 6-7 6z",
    metro: "M7 3.5h10a3 3 0 0 1 3 3V15a3 3 0 0 1-3 3H7a3 3 0 0 1-3-3V6.5a3 3 0 0 1 3-3zM4 11h16M12 3.5V11M8 14.6h.01M16 14.6h.01M8.5 18 6.5 21M15.5 18l2 3",
    vote: "M4 12h16v8H4zM8 12V4h8v8M10.5 8l1.2 1.2L14 6.8M9 16h6",
    clap: "M3.5 10.5h17V20h-17zM3.5 10.5 2.8 7l16.7-3.4.7 3.4zM8 5.9l2.7 3.1M13.2 4.9l2.7 3.1",
    flag: "M6.5 21V4.6c4-2.3 7 1.9 12-.3v8.4c-5 2.2-8-2-12 .3",
    bolt: "M13.2 3 5.6 13.4h5.2L10 21l8.4-10.8h-5.6z",
    pen: "M4.5 19.5l1-4L16 5l3 3L8.5 18.5zM13.6 7.4l3 3",
    beat: "M12 20.3 4.6 13a4.8 4.8 0 0 1 6.8-6.8l.6.6.6-.6A4.8 4.8 0 0 1 19.4 13z",
    calendar: "M4 6h16v14H4zM4 10.6h16M8.5 3.6V8M15.5 3.6V8M8 14.2h.01M12 14.2h.01M16 14.2h.01",
    ticket: "M3.5 7h17v3.2a1.9 1.9 0 0 0 0 3.6V17h-17v-3.2a1.9 1.9 0 0 0 0-3.6zM14.5 7.4v1.8m0 2v1.8m0 2v1.8",
    moon: "M20.5 14.5A8.5 8.5 0 1 1 9.5 3.5a6.8 6.8 0 0 0 11 11z",
    contrast: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zm0 2v14a7 7 0 0 0 0-14z",
    history: "M3 12a9 9 0 1 0 3-6.7L3 8m0-4.5V8h4.5M12 7.5V12l3 2",
    cinema: "M2 5.5h20v13H2z M6 9v6m12-6v6",
    mini: "M21 8V4H3v15h6 M12 11h10v8H12z",
    seat: "M5 11V8a3 3 0 0 1 3-3h8a3 3 0 0 1 3 3v3 M3 13a2 2 0 0 1 4 0v2h10v-2a2 2 0 0 1 4 0v5H3z M6 18v2 M18 18v2",
    restore: "M10 4H4v6M4 4l7 7 M14 5h6v14H4v-5m8-2h8v7h-8z",
    download: "M12 3v12m-5-5 5 5 5-5 M4 15v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4",
    next: "M6 5.5 15 12l-9 6.5zM18.5 5.5v13",
    again: "M4.5 12a7.5 7.5 0 1 0 2.4-5.5M4.5 4.5v4.6h4.6",
    down: "M6 9l6 6 6-6",
    right: "M9 6l6 6-6 6",
    back: "M15 6l-6 6 6 6",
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
    more: "M5 12h.1m6.9 0h.1m6.9 0h.1",
    wave: "M3 9v6m4.5-9v12M12 3v18m4.5-13v8M21 10v4",
    captions: "M5 4h14a3 3 0 0 1 3 3v10a3 3 0 0 1-3 3H5a3 3 0 0 1-3-3V7a3 3 0 0 1 3-3ZM6 12h3m3 0h6M6 15.5h6m3 0h3",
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
    settings: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.08a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.08a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z",
    grip: "M9 6h.01M9 12h.01M9 18h.01M15 6h.01M15 12h.01M15 18h.01",
    undo: "M9 14 4 9l5-5M4 9h10.5a5.5 5.5 0 1 1 0 11H11",
    crown: "M3 18h18l-1.5-10-4.5 4-3-6-3 6-4.5-4L3 18z",
    clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2",
    dockLeft: "M4.8 4h14.4Q22 4 22 6.8v10.4q0 2.8-2.8 2.8H4.8Q2 20 2 17.2V6.8Q2 4 4.8 4ZM9 4.4v15.2",
    detach: "M9 4H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h4M15 4h4a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-4M12 8v8",
    pin: "M13 3l8 8-3 1-4 4-1 4-9-9 4-1 4-4zM9 15l-6 6",
    unlock: "M6 10h12a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2M7 10V7a5 5 0 0 1 9.5-2.1M12 14v3",
  };

  function icon(name, size) {
    const w = size || 17;
    let inner = '<path d="' + (GLYPHS[name] || "") + '"/>';
    if (name === "play") {
      inner = '<path fill="currentColor" stroke="currentColor" stroke-linejoin="round" d="M6.5 4.2 19.5 12 6.5 19.8Z"/>';
    } else if (name === "pause") {
      inner = '<g fill="currentColor" stroke="none"><rect x="5.5" y="4" width="4.4" height="16" rx="1.2"/><rect x="14.1" y="4" width="4.4" height="16" rx="1.2"/></g>';
    } else if (name === "b10" || name === "f10") {
      inner =
        '<path transform="' +
        (name === "f10" ? "translate(24) scale(-1 1)" : "") +
        '" d="M4 3.5v4.5h4.5M4.2 8A8.6 8.6 0 1 1 3.4 14.8"/>' +
        '<text x="12.2" y="16" font-size="8.6" font-family="Segoe UI,Arial" font-weight="600" stroke="none" fill="currentColor" text-anchor="middle">10</text>';
    } else if (name === "b5" || name === "f5") {
      inner =
        '<path transform="' +
        (name === "f5" ? "translate(24) scale(-1 1)" : "") +
        '" d="M4 3.5v4.5h4.5M4.2 8A8.6 8.6 0 1 1 3.4 14.8"/>' +
        '<text x="12.2" y="16" font-size="8.6" font-family="Segoe UI,Arial" font-weight="600" stroke="none" fill="currentColor" text-anchor="middle">5</text>';
    }
    const sw = name === "more" || name === "grip" ? 2.8 : name === "signal" || name === "wave" ? 2.1 : 1.65;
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
    const w = size || 24;
    return (
      '<svg width="' +
      w +
      '" height="' +
      w +
      '" viewBox="0 0 36 36" fill="none" aria-hidden="true">' +
      '<rect x="3" y="5" width="30" height="26" rx="7.5" stroke="var(--yqk-accent)" stroke-width="2.4"/>' +
      '<path d="M14.5 12.2 24.5 18 14.5 23.8Z" fill="var(--yqk-accent)"/>' +
      "</svg>"
    );
  }

  const AVATAR_COLORS = [
    ["#d47a55", "#fff9f5"],
    ["#4b8c79", "#f4fbf8"],
    ["#577fb3", "#f4f8fc"],
    ["#946da3", "#faf5fc"],
    ["#b68944", "#fdfaf3"],
  ];

  function hashIndex(text) {
    const str = String(text || "");
    let h = 0;
    for (let k = 0; k < str.length; k += 1) {
      h = (h * 31 + str.charCodeAt(k)) >>> 0;
    }
    return h % AVATAR_COLORS.length;
  }

  function avatar(name, size) {
    const w = size || 28;
    const idx = hashIndex(name);
    const pair = AVATAR_COLORS[idx];
    const ch = String(name || "?").trim().slice(0, 1).toUpperCase() || "?";
    return (
      '<svg width="' +
      w +
      '" height="' +
      w +
      '" class="yqk-avatar" viewBox="0 0 32 32" aria-hidden="true">' +
      '<circle cx="16" cy="16" r="16" fill="' + pair[0] + '"/>' +
      '<text x="16" y="20.8" text-anchor="middle" font-size="13.5" font-weight="500" font-family="Segoe UI,Microsoft YaHei UI,sans-serif" fill="' +
      pair[1] +
      '">' +
      ch.replace(/[&<>"]/g, "") +
      "</text></svg>"
    );
  }

  global.YqkIcons = { icon: icon, logo: logo, avatar: avatar, path: name => GLYPHS[name] || "" };
})(window);
