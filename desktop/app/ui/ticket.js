/* 本机票图。手工排版，不截取详情页，避开昵称、短评、房间名和私人书签备注。 */
(function (global) {
  "use strict";
  const { brief, sheet, bust } = global.YqkKit;
  const ink = "#132b36", paper = "#fff2d6", cinnabar = "#b4382c", gold = "#f8ca70";
  const sans = '"Segoe UI","Microsoft YaHei UI",sans-serif', digits = 'Consolas,"Courier New",monospace';

  // The bridge already checks the full title. Fail closed on an unexpected
  // legacy row before shortening it, particularly a path masquerading as a title.
  function titleFor(value) {
    const fallback = "那晚的电影";
    if (typeof value !== "string" || !value || [...value].length > 120) return fallback;
    const raw = value.normalize("NFKC").replace(/\.(?:mkv|mp4|m4v|webm|avi|mov|wmv|flv|m2ts|ts|rmvb|mpg|mpeg|ogv)$/i, "");
    if (/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}/\\@<>]|(?:^|[^a-z])[a-z]:|[a-z][\w+.-]*:(?:\S|$)|[.。][a-z]{2,}\b|(?:\d+\.){3}\d|[a-z0-9_-]{22,}|加入码|口令|(?:token|key|cookie)\s*=/iu.test(raw))
      return fallback;
    return brief(raw).trim() || fallback;
  }

  // Input is a short string and numbers, never the original HTML or notes.
  function render(it, still) {
    const title = titleFor(it.title), date = /^\d{4}-\d{2}-\d{2}$/.test(it.date) ? it.date : "";
    const elapsed = Number.isFinite(it.duration_s) ? Math.max(0, Math.round(it.duration_s / 60)) : 0;
    const duration = elapsed ? elapsed + " 分钟" : "不到 1 分钟";
    const peers = Array.isArray(it.peers) ? it.peers.filter(n => typeof n === "string").slice(0, 49) : [];
    const points = (Array.isArray(it.moments) ? it.moments : []).filter(m => Number.isFinite(m?.pos) && m.pos >= 0 &&
      (m.kind === "resonance" || m.kind === "high")).slice(0, 60);
    const span = Math.max(1, Number.isFinite(it.film_s) ? it.film_s : 0, ...points.map(m => m.pos));
    const together = points.filter(m => m.kind === "resonance").length, high = points.length - together;
    const c = document.createElement("canvas");
    c.width = 1440; c.height = 864;
    const g = c.getContext("2d");
    g.scale(2, 2);
    const box = (x, y, w, h, color) => { g.fillStyle = color; g.fillRect(x, y, w, h); };
    function text(s, x, y, size, color, weight = 600, align = "left", face = sans) {
      g.fillStyle = color; g.textAlign = align; g.font = weight + " " + size + "px " + face;
      g.fillText(s, x, y);
    }
    function line(x1, y1, x2, y2, color, weight = 1) {
      g.lineWidth = weight; g.strokeStyle = color;
      g.beginPath(); g.moveTo(x1, y1); g.lineTo(x2, y2); g.stroke();
    }
    function disk(x, y, r, color) {
      g.fillStyle = color; g.beginPath(); g.arc(x, y, r, 0, 2 * Math.PI); g.fill();
    }
    function star(x, y, r, color) {
      g.beginPath();
      for (let i = 0; i < 8; i++) {
        const angle = i * Math.PI / 4, radius = i % 2 ? .34 * r : r;
        g.lineTo(x + Math.cos(angle) * radius, y + Math.sin(angle) * radius);
      }
      g.fillStyle = color; g.fill();
    }
    function border() {
      // The two notches are part of the clipping path, not opaque cover-ups.
      g.beginPath(); g.moveTo(36, 24); g.lineTo(537, 24); g.arc(548, 24, 11, Math.PI, 0, true);
      g.arcTo(696, 24, 696, 36, 12); g.arcTo(696, 408, 684, 408, 12);
      g.lineTo(559, 408); g.arc(548, 408, 11, 0, Math.PI, true);
      g.arcTo(24, 408, 24, 396, 12); g.arcTo(24, 24, 36, 24, 12); g.closePath();
    }

    box(0, 0, 720, 432, ink);
    for (let i = 0; i < 62; i++) {
      line(i * 12, 0, i * 12 - 18, 24, "#fae0ae11");
      line(i * 12, 408, i * 12 - 18, 432, "#fae0ae11");
    }
    g.save();
    border(); g.clip(); box(24, 24, 672, 384, paper);
    g.save();
    g.beginPath(); g.rect(24, 24, 524, 212); g.clip();
    if (still) {
      const w = still.naturalWidth, h = still.naturalHeight, z = Math.max(524 / w, 212 / h);
      g.imageSmoothingQuality = "high";
      g.drawImage(still, 24 + (524 - w*z) / 2, 24 + (212 - h*z) * .4, w*z, h*z);
    } else {
      const sunset = g.createLinearGradient(0, 24, 0, 236);
      sunset.addColorStop(0, "#43516d"); sunset.addColorStop(.55, "#da7652"); sunset.addColorStop(1, "#f9ce94");
      box(24, 24, 524, 212, sunset);
      disk(386, 146, 74, "#ffe7a3");
      for (let y = 130; y < 220; y += 7) box(24, y, 524, (y-110) / 12, "#cf6643");
      for (let i = 0; i < 3; i++) {
        g.beginPath(); g.moveTo(24, 236);
        for (let x = 24; x <= 552; x += 4)
          g.lineTo(x, 142 + i * 36 - 19 * Math.cos(x / 59 + i * 4) - 7 * Math.cos(x / 23 - i));
        g.lineTo(552, 236); g.fillStyle = ["#863f45", "#54344a", ink][i]; g.fill();
      }
      for (const [x,y,r] of [[202,72,4],[296,96,2],[493,58,5],[164,118,2],[245,45,2]]) star(x,y,r,paper);
    }
    const wash = g.createLinearGradient(0, 24, 0, 236);
    wash.addColorStop(0, "#0e18255c"); wash.addColorStop(.34, "#09132009"); wash.addColorStop(1, "#0b1528ed");
    box(24, 24, 524, 212, wash);
    for (let i = 0; i < 27; i++) box(35 + i * 19, 31, 8, 4, "#fff4da99");
    box(48, 51, 104, 25, cinnabar);
    text("一起看", 57, 68, 12, "#fff9e8", 700);
    text("CINEMA", 101, 68, 11, paper, 700, "left", digits);
    text("观 影 纪 念 票", 523, 68, 12, paper, 600, "right");
    let size = 34;
    const measure = s => { g.font = "700 " + size + "px " + sans; return g.measureText(s).width; };
    while (size > 23 && measure(title) > 474) size--;
    const letters = Array.from(title);
    let line1 = "", line2 = "";
    while (letters.length && measure(line1 + letters[0]) <= 474) line1 += letters.shift();
    while (letters.length && measure(line2 + letters[0] + "…") <= 474) line2 += letters.shift();
    if (letters.length) line2 += "…";
    text(line1, 48, line2 ? 174 : 205, size, "#fffaeb", 700);
    if (line2) text(line2, 48, 205, size, "#fffaeb", 700);
    g.restore();

    // Warm paper stock, perforated timeline and anonymous companion portraits.
    for (let i = 0; i < 3; i++) {
      const x = [48, 226, 371][i];
      text(["放映日期", "观影时长", peers.length ? "同看伙伴" : "观众席"][i], x, 263, 11, "#97563e");
      if (i) line(x-20, 254, x-20, 291, "#a5835c66");
    }
    text(date.replaceAll("-", "."), 48, 290, 20, ink, 700, "left", digits);
    text(duration, 226, 290, 17, ink, 700);
    const who = peers.length ? peers.slice(0, 4) : [""];
    who.forEach((name, i) => {
      const x = 371 + i * 30;
      // Local bundled sprites only. No nickname text, remote art or room lookup.
      g.save(); g.beginPath(); g.roundRect(x, 269, 26, 26, 6); g.clip();
      box(x, 269, 26, 26, ["#e3a762","#91bcad","#d49076","#b8a1be"][i]);
      bust(g, sheet({ name }), x + 1, 270, 24, 25); g.restore();
    });
    if (!peers.length) text("独享场", 406, 288, 14, ink);
    if (peers.length > 4) text("+" + (peers.length - 4), 495, 287, 13, ink, 700, "left", digits);
    g.setLineDash([3, 4]); line(46, 310, 525, 310, "#ad8869"); g.setLineDash([]);
    text("那晚的瞬间", 48, 336, 13, ink, 700);
    text(together + " 次同频    " + high + " 处高能", 524, 336, 12, "#99533e", 600, "right");
    line(49, 359, 523, 359, "#b99574", 1);
    for (let i = 0; i <= 72; i++) {
      const h = i % 9 ? 2 : 5, x = 49 + i * 474 / 72; line(x, 359-h, x, 359+h, "#b99574", .75);
    }
    for (const m of points) {
      const x = 49 + m.pos / span * 474;
      if (m.kind === "high") { disk(x, 359, 6, paper); disk(x, 359, 4, cinnabar); }
      else { disk(x, 359, 9, ink); star(x, 359, 7, gold); }
    }
    text("开场", 48, 389, 10, "#776049");
    text("散场", 524, 389, 10, "#776049", 600, "right");
    if (!points.length) text("静 静 看 完 这 一 场", 286, 389, 11, "#776049", 500, "center");

    // The red stub contains a foil seal and decorative bars, no actual ticket ID.
    box(548, 24, 148, 384, cinnabar);
    for (let i = 0; i < 24; i++) disk(548, 43.5 + 15 * i, 2.25, ink);
    g.strokeStyle = "#f9c68c88"; g.lineWidth = .8; g.strokeRect(561, 37, 122, 358);
    text("Y I Q I K A N", 622, 65, 12, paper, 700, "center", digits);
    line(574, 81, 670, 81, "#ffcb9390");
    disk(622, 148, 47, gold); disk(622, 148, 44, cinnabar); disk(622, 148, 42, gold);
    for (let i = 0; i < 48; i++) {
      const a = i * Math.PI / 24;
      line(622 + 38 * Math.cos(a), 148 + 38 * Math.sin(a),
        622 + 41 * Math.cos(a), 148 + 41 * Math.sin(a), "#aa542e", .8);
    }
    star(622, 117, 5, cinnabar);
    text(together ? "同 频" : "留 念", 622, 143, 16, "#8e3027", 700, "center");
    if (together) text("× " + together, 622, 170, 23, "#8e3027", 700, "center", digits);
    else star(622, 162, 12, "#8e3027");
    text("入 场 人 数", 622, 232, 12, paper, 600, "center");
    text(String(peers.length + 1).padStart(2, "0"), 622, 270, 36, paper, 700, "center", digits);
    line(574, 292, 670, 292, "#ffcb9390");
    for (let x = 575, i = 0; x < 667; i++) {
      const w = [2, 1, 3, 1, 1, 2, 1][i % 7];
      box(x, 314, w, 34, paper); x += w + 1 + (i*7 % 3);
    }
    text("纪 念 联", 622, 374, 12, paper, 500, "center");
    g.restore();

    return new Promise((resolve, reject) => c.toBlob(blob => {
      if (!blob || blob.size > 2 * 1024 * 1024) return reject(new Error("票图未生成"));
      const reader = new FileReader();
      reader.onerror = () => reject(new Error("票图读取失败"));
      reader.onload = () => resolve(reader.result.split(",")[1]);
      reader.readAsDataURL(blob);
    }, "image/png"));
  }
  global.YqkTicket = { render };
})(window);
