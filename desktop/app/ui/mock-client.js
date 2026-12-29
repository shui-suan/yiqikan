/* ============================================================================
 * 一起看桌面 UI 独立模拟客户端（mock-client.js）
 * ----------------------------------------------------------------------------
 * 仅由 preview.html 注入，正式入口 desktop/app/index.html 绝不引入本文件。
 * 模拟 BRIDGE_PROTOCOL v1.4 与房间/窗口接口，方便无后端离线演示全部验收场景。
 * ========================================================================== */
(function (global) {
  "use strict";

  const SAMPLE_ITEMS = [
    {
      id: "it_demo_1",
      kind: "file",
      name: "SyncCheck.mkv",
      title: "SyncCheck.mkv",
      dur: 120,
      start_pos: 0,
    },
    {
      id: "it_demo_2",
      kind: "url",
      uri: "https://www.bilibili.com/video/BV17Ky6zqETA/",
      title: "星际穿越隐藏细节逐帧拉片",
      source_hint: "bilibili",
      dur: 860,
      start_pos: 179,
    },
    {
      id: "it_demo_3",
      kind: "url",
      uri: "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
      title: "电影声音设计幕后访谈",
      source_hint: "youtube",
      dur: 1450,
      start_pos: 0,
    },
  ];

  const TRUSTED_HOSTS = ["bilibili.com", "b23.tv", "youtube.com", "youtu.be"];

  function isTrustedHost(url) {
    try {
      const h = new URL(url).hostname.toLowerCase();
      return TRUSTED_HOSTS.some(function (d) { return h === d || h.endsWith("." + d); });
    } catch (e) {
      return false;
    }
  }

  function hostOf(url) {
    try {
      return new URL(url).hostname.toLowerCase();
    } catch (e) {
      return "";
    }
  }

  function createMockClient() {
    const listeners = new Set();
    let seq = 10;
    let mediaSeq = 0, roomSeq = 0;
    let tickTimer = null;

    const sim = {
      connected: true,
      fullscreen: false,
      role: "combined",
      docked: "right",
      panelVisible: true,
      prefs: { end: "stay", follow: "ready" },
      controls: { seek_step: 5, rewind_seen: false, foley_enabled: true, foley_volume: 35 },
      sleep: { rev: 0, active: false, mode: null, entry: null, seconds: 0, remaining_seconds: null, fade_seconds: 0, fading: false },
      voice: 1,
      captions: { visible: true, delay: 0, id: 1 },
      offset: 0, substitute: false,
      marks: {}, markSeq: 0,                    // 书签按影片分开放
      queueRev: 1,
      queue: [],
      trash: [],
      history: [],
      currentId: null,
      playback: {
        loaded: false,
        title: "",
        kind: "",
        source_hint: "",
        paused: true,
        pos: 0,
        dur: 0,
        rate: 1.0,
        buffering: false,
        sub_visible: true,
        item_id: null,
      },
      plugins: [
        { plugin_id: "sync", name: "同步观影", enabled: true },
        { plugin_id: "hall", name: "放映厅", enabled: true },
        { plugin_id: "danmaku", name: "B 站弹幕", enabled: true },
        { plugin_id: "panel", name: "旧版伴侣面板", enabled: false },
      ],
      room: {
        active: false,
        following: false,
        name: "",
        me: "小明",
        invite: "",
        ready: false,
        osd_chat: true,
        latency_ms: 24,
        sync_text: "已同步",
        missing_file: "",
        current_id: null,
        room_item: null,
        room_pos: 0,
        room_rate: 1.0,
        room_paused: false,
        control_mode: "free",
        is_host: true,
        owner: "小明",
        wait_sync: false,
        members: [],
        playlist: [],
        trash: [],
        chat: [],
      },
    };

    // 放映厅的演示片：一张晚霞。画面、截图和银幕的光都取自它。
    let sunset = null;
    function film() {
      if (sunset) return sunset;
      const c = document.createElement("canvas"), g = c.getContext("2d");
      c.width = 1600; c.height = 900;
      const sky = g.createLinearGradient(0, 0, 0, 900);
      [[0, "#2b2a5a"], [.45, "#c65a6b"], [.7, "#ffb36b"], [.72, "#3a2a4a"], [1, "#1b1630"]].forEach(function (s) { sky.addColorStop(s[0], s[1]); });
      g.fillStyle = sky; g.fillRect(0, 0, 1600, 900);
      g.fillStyle = "#ffe6b0"; g.beginPath(); g.arc(1050, 560, 90, 0, 7); g.fill();
      g.fillStyle = "#150f22"; g.beginPath(); g.moveTo(0, 900);
      for (let x = 0; x <= 1600; x += 80) g.lineTo(x, 700 + 60 * Math.sin(x / 140));
      g.lineTo(1600, 900); g.fill();
      const t = document.createElement("canvas"), tg = t.getContext("2d"), rgb = [];
      t.width = 12; t.height = 5;
      tg.imageSmoothingQuality = "high";
      tg.drawImage(c, 0, 0, 12, 5);
      const d = tg.getImageData(0, 0, 12, 5).data;
      for (let i = 0; i < 60; i++) rgb.push(d[i * 4], d[i * 4 + 1], d[i * 4 + 2]);
      return sunset = { url: c.toDataURL("image/jpeg", .9), rgb: rgb };
    }

    function emit(type, payload) {
      listeners.forEach(function (fn) {
        try { fn({ type: type, payload: payload }); } catch (e) {}
      });
    }

    function queuePage(offset, limit) {
      const off = Math.max(0, Number(offset) || 0);
      const lim = Math.min(50, Math.max(1, Number(limit) || 50));
      const slice = sim.queue.slice(off, off + lim);
      return {
        rev: sim.queueRev,
        total: sim.queue.length,
        offset: off,
        limit: lim,
        has_more: off + slice.length < sim.queue.length,
        waiting_sample: sim.queue.filter(x => !x.played).slice(0, 3).map(x => String(x.id)),
        items: slice.map(function (x) { return Object.assign({}, x); }),
      };
    }

    function previewChase() {
      const r = sim.room, p = sim.playback;
      const gap = r.room_pos - p.pos;
      if (!r.active || r.following || !p.loaded || !r.room_item ||
          r.room_item.id !== p.item_id) return null;
      if (gap < -0.5 || r.wait_sync) {
        const lead = Math.max(0, -gap);
        const roomPace = r.room_paused ? 0 : (r.room_rate || 1);
        return {
          direction: "ahead",
          active: !!r.wait_sync,
          waiting: !!r.wait_sync,
          suspended: false,
          paused: !!r.room_paused,
          gap: +lead.toFixed(1),
          rate: 0,
          eta: roomPace > 0 ? Math.ceil(lead / roomPace) : 0,
        };
      }
      if (!r.chase && gap <= .3) return null;
      const pace = r.room_paused ? 0 : (r.room_rate || 1);
      const rate = r.chase?.rate || Math.min(2, Math.max(pace ? Math.min(2, pace + 0.25) : 1.25, pace + Math.round(gap) / 20));
      return {
        direction: "behind",
        active: !!r.chase,
        suspended: !!r.chase && p.paused,
        paused: r.room_paused,
        gap: +gap.toFixed(1),
        rate: rate,
        eta: rate > pace ? Math.ceil(gap / (rate - pace)) : 0,
      };
    }
    function endChase() {
      if (sim.room.wait_sync) sim.room.wait_sync = false;
      if (!sim.room.chase) return;
      sim.playback.rate = sim.room.chase.restore;
      sim.room.chase = null;
    }
    function sameAsRoom() {
      return !!(sim.room.active && sim.playback.loaded && sim.room.room_item &&
        sim.room.room_item.id === sim.playback.item_id);
    }
    function makeRoomPayload() {
      const canControl = sim.room.control_mode !== "host" || !!sim.room.is_host || !!sim.room.hosting;
      return {
        active: sim.room.active,
        room_session: sim.room.active ? "preview-room-" + roomSeq : null,
        following: sim.room.following,
        waiting: !!sim.room.waiting,
        loading: !!sim.room.loading,
        title: sim.room.room_item?.title || "",
        catchup: previewChase(),
        replay: sameAsRoom() && !sim.room.following,
        boost: sim.heldRate != null,
        control_mode: sim.room.control_mode || "free",
        is_host: !!sim.room.is_host,
        can_control: canControl,
        owner: sim.room.owner || "",
        trash_count: (sim.room.trash || []).length,
        playback: sim.room.room_item
          ? { paused: !!sim.room.room_paused, pos: sim.room.room_pos + sim.offset, room_pos: sim.room.room_pos, rate: sim.room.room_rate || 1, rev: sim.room.clock_rev || 0, ts: Date.now() / 1000, ...(sim.room.room_ended === sim.room.current_id ? { ended: true } : {}) } : null,
        name: sim.room.name,
        me: sim.room.me,
        invite: sim.room.invite,
        transport: sim.room.transport || "",
        relay_available: !sim.noRelay,
        relay_status: sim.room.transport === "relay" && sim.room.active ? "relayed" : null,
        hosting: !!sim.room.hosting,
        mapping: sim.room.mapping || null,
        ready: sim.room.ready,
        osd_chat: sim.room.osd_chat,
        hall: !!api.hall,
        art: !!sim.wear,
        pulse: sim.pulse !== false,
        laser: sim.laser !== false,
        dub: sim.dub !== false,
        spoiler: sim.spoiler !== false,
        party: sim.party !== false,
        countdown_available: sim.party !== false,
        countdown: sim.room.count?.item === sim.room.current_id && sim.room.count
          ? {...sim.room.count.row, remaining_ms:Math.max(0, sim.room.count.until - Date.now())} : null,
        intermission: sim.room.rest?.item === sim.room.current_id && sim.room.rest
          ? {...sim.room.rest.row, remaining_ms:Math.max(0, sim.room.rest.until - Date.now())} : null,
        bingo: sim.room.bingo && sim.room.bingoItem === sim.room.current_id ? copyOf(sim.room.bingo) : null,
        auto_wait: sim.room.auto_wait || { enabled: false, waiting: [], remaining_ms: 0 },
        latency_ms: sim.room.latency_ms,
        sync_text: sim.room.sync_text,
        missing_file: sim.room.missing_file,
        current_id: sim.room.current_id,
        current: sim.room.room_item ? { id: sim.room.current_id, kind: sim.room.room_item.kind } : null,
        missing: sim.room.missing_file ? { id: sim.room.current_id, label: sim.room.missing_file } : null,
        source_offset: sim.offset,
        ...(sim.nitro !== undefined ? { nitro: sim.nitro } : {}),
        ...(sim.coop !== undefined ? { coop: sim.coop && copyOf(sim.coop) } : {}),
        ...(sim.glow !== undefined ? { afterglow: sim.glow && { ...copyOf(sim.glow), cards: [] } } : {}),
        ...(sim.chain !== undefined ? { chain: sim.chain && (({ path, choices, ...rest }) => copyOf(rest))(sim.chain) } : {}),
        ...(sim.lights !== undefined ? { spotlight: sim.lights && copyOf(sim.lights) } : {}),
        ...(sim.ballot !== undefined ? { ballot: sim.ballot && JSON.parse(JSON.stringify(sim.ballot)) } : {}),
        substitute: sim.substitute,
        episode_available: Boolean(sim.offer && sim.room.missing_file),
        members: sim.room.members.map(function (m) {
          return Object.assign({}, m, m.me ? { ready: sim.room.ready, private_viewing: !sim.room.following } : {});
        }),
        playlist: sim.room.playlist.slice(),
        chat: sim.room.chat.slice(),
      };
    }

    /** 有人按了心跳。2.5 秒内有第二个人按下就是同频，算过一次要重新按。 */
    function beatFrom(by, kind, strength) {
      const now = Date.now(), film = String(sim.room.current_id);
      if (sim.beatFilm !== film) { sim.beatFilm = film; sim.beats = []; sim.streak = 0; }
      sim.beats = (sim.beats || []).filter(b => now - b.at < 2500 && b.by !== by).concat({ by, at: now });
      const data = { room_session: makeRoomPayload().room_session, by, kind: kind || "tap", strength: strength || 1, pos: sim.room.room_pos };
      if (sim.beats.length > 1) { Object.assign(data, { resonance: true, peers: sim.beats.map(b => b.by), streak: sim.streak = (sim.streak || 0) + 1 }); sim.beats = []; }
      emit("plugin.event", { plugin_id: "sync", name: "room.pulse", data });
    }

    function pushTrash() {
      emit("trash.updated", {
        items: sim.trash.map(function (x) { return Object.assign({}, x); }),
        total: sim.trash.length,
      });
    }

    function pushRoomTrash() {
      emit("plugin.event", {
        plugin_id: "sync",
        name: "room.trash",
        data: {
          items: (sim.room.trash || []).map(function (x) { return Object.assign({}, x); }),
          total: (sim.room.trash || []).length,
        },
      });
    }

    function abilities(engine) {
      const own = engine === "mpv", out = {};
      for (const key of ["public_lists", "queue_labels", "diary", "diary_recap", "diary_reunion", "diary_revisit"]) out[key] = !(sim.noDiary && key.startsWith("diary"));
      for (const key of ["series", "video_color", "track_preferences", "subtitle_encoding"]) out[key] = own;
      for (const key of ["embedded_video", "hall", "audio_filter", "subtitle_style", "preview_frames", "live", "quality", "brightness", "danmaku", "online_video", "sleep_fade"]) out[key] = own;
      out.subtitles = own || ["vlc", "mpc-hc", "mpc-be"].includes(engine);
      out.sub_delay = own || engine === "vlc";
      for (const key of ["hwdec", "chapters", "video_view", "shield", "frame_step", "ab_loop", "share_text"]) out[key] = own;
      for (const key of ["secondary_subtitle", "audio_file", "screenshot", "loudness", "audio_devices"]) out[key] = own;
      for (const key of ["playlist_import", "next_episode"]) out[key] = true;
      out.audio_tracks = own || /^mpc/.test(engine);
      out.audio_delay = own || engine === "vlc";
      out.folder_import = true;
      for (const key of ["room", "seek", "rate", "source_offset", "bookmarks", "replay", "sleep_timer", "volume", "seek_undo", "room_diagnostics"]) out[key] = true;
      return out;
    }
    // ---- 陪看票：照后端的样子按进度发，没到时间不给答案
    const FLAGS_TICKET = [{ kind: "note", at: 1, text: "我先来占个座，给你留了桶爆米花。" },
      { kind: "quiz", at: 2.5, text: "猜猜我在第八秒举哪面小旗？", reveal_at: 8, options: ["暂停歇会儿", "高能来了"], answer: 1 },
      { kind: "pause_prompt", at: 4, text: "要不要停下来猜一猜？继续看也行。" }, { kind: "note", at: 5, text: "没忍住，金色那面太好看了。", unlock_at: 8.5 },
      { kind: "highlight", at: 8, text: "高能来了！" }, { kind: "note", at: 10, text: "换你啦，写条吐槽，把回执带给我。" }];
    const quizOf = (q, id, more) => ({ kind: "quiz", id, at: q.at, text: q.text, options: q.options, reveal_at: q.reveal_at, choice: sim.replay.choices[id] ?? null, ...more });
    function replayState() {
      const r = sim.replay, t = r.mark;
      return { entry: sim.playback.entry, rev: r.rev, loaded: !!r.events, ...(r.events ? { offset: r.offset, count: r.events.length, reactions: r.replies.length,
        markers: [...new Set(r.events.map(e => e.unlock_at ?? e.at))].sort((a, b) => a - b),
        quizzes: r.events.map((e, i) => e.kind === "quiz" && t != null && e.at <= t && t < e.reveal_at ? quizOf(e, i + 1) : null).filter(Boolean) } : {}) };
    }
    function replayTick() {
      const r = sim.replay;
      if (!r.events || !sim.playback.loaded) return;
      const t = sim.playback.pos - r.offset, was = r.mark, jump = was == null || t < was || t - was > 5, from = jump ? t - .25 : was;
      if (t === was) return;
      r.mark = t;
      const cue = c => emit("replay.cue", { entry: sim.playback.entry, rev: r.rev, cue: c });
      const due = [];
      r.events.forEach((e, i) => {
        const at = e.unlock_at ?? e.at, hit = x => x > from && x <= t;
        if (e.kind === "quiz") {
          if (hit(e.at) && t < e.reveal_at || jump && e.at <= from && t < e.reveal_at) due.push([e.at, quizOf(e, i + 1)]);
          if (hit(e.reveal_at)) due.push([e.reveal_at, quizOf(e, i + 1, { kind: "reveal", answer: e.answer })]);
        } else if (hit(at)) due.push([at, { id: i + 1, ...e }]);
      });
      if (jump) emit("replay.updated", replayState());                              // 跳转落点，把还开着的题对一遍
      due.sort((a, b) => a[0] - b[0]).forEach(([, c]) => cue(c));
    }
    const freshReplay = () => { sim.replay = { rev: (sim.replay?.rev || 0) + 1, events: null, offset: 0, replies: [], choices: {}, mark: null }; };
    /** 换一张票来演，测试用。 */
    function setReplay(events) { freshReplay(); sim.replay.events = events; sim.replay.mark = null; replayTick(); emit("replay.updated", replayState()); }
    function setBallot(b) { sim.ballot = b; pushRoom(); }
    // 今晚专线照后端的规矩走一遍：几票、抽中谁、盲盒里有什么都在这边定，页面只看得到公开的那份
    const copyOf = v => JSON.parse(JSON.stringify(v)), turnOf = () => (sim.turns = (sim.turns || 0) + 1).toString(16).padStart(16, "0"), bad = (code, message) => { throw { code, message }; };
    const pushRoomList = () => emit("plugin.event", { plugin_id: "sync", name: "room.playlist", data: { items: sim.room.playlist.slice(), total: sim.room.playlist.length, offset: 0, limit: 100, has_more: false, rev: ++sim.queueRev } });
    const newCoop = () => { sim.drops = []; return { phase: "idle", round: turnOf(), level: 0, me: null, eligible: false, seats: [], layers: [], voters: [], votes: [], picked: null, pool: 0, submitted: false, path: [], result: null }; };
    const newGlow = () => ({ phase: "idle", round: turnOf(), item: null, eligible: false, submitted: false, count: 0, total: 0, cards: [] });
    /** 换到下一轮：票和投稿清掉。 */
    function coopTurn(phase, level) {
      const s = sim.coop, row = s.layers[level - 1], n = phase === "choosing" && row.kind === "fork" ? row.ids.length : 0;
      sim.drops = [];
      Object.assign(s, { phase, level, round: turnOf(), voters: Array.from({ length: n }, () => []), votes: Array(n).fill(0), picked: null, submitted: false, result: null, pool: phase === "choosing" && row.kind === "blind" ? sim.boxes[level - 1].length : 0 });
    }
    function coopVote(seat, choice) {
      const s = sim.coop;
      s.voters = s.voters.map((v, i) => [...v.filter(x => x !== seat), ...(i === choice - 1 ? [seat] : [])].sort((a, b) => a - b));
      s.votes = s.voters.map(v => v.length);
      if (seat === s.me) s.picked = choice;
      if (s.votes.some(n => n === s.seats.length)) coopSettle();
    }
    function coopSettle() {
      const s = sim.coop, row = s.layers[s.level - 1], list = sim.room.playlist;
      let id = row.ids[0], result = null;
      if (row.kind === "fork") {
        const weights = s.votes.slice(), n = weights.length, split = weights.filter(Boolean).length > 1, seed = sim.seed ?? floorRandom(2 ** 31), pool = weights.flatMap((w, i) => Array(w).fill(i + 1));
        if (!pool.length) bad("COOP_EMPTY", "还没有候选影片或投票");
        const winner = sim.winner && weights[sim.winner - 1] ? sim.winner : pool[floorRandom(pool.length)];
        result = { weights, winner, seed, steps: split ? n * (4 + seed % 3) + ((winner - 1 - seed) % n + n) % n : 0, duration_ms: split ? 1800 : 0 };
        id = row.ids[winner - 1];
      } else if (row.kind === "blind") {
        const all = [...sim.boxes[s.level - 1], ...sim.drops], got = all[floorRandom(all.length)];
        if (got == null) bad("COOP_EMPTY", "还没有候选影片或投票");
        id = got.url ? 900 + ++seq : got;
        if (got.url) list.push({ id: String(id), kind: "url", uri: got.url, title: got.title || "盲盒里的片子", by: "盲盒", host: hostOf(got.url) });
      }
      const from = list.findIndex(x => String(x.id) === String(id));
      if (from < 0) bad("COOP_MISSING", "待选影片不可用，请还原片单或重新排片");
      if (String(id) !== String(sim.room.current_id)) { const [it] = list.splice(from, 1); list.splice(list.findIndex(x => x.id === sim.room.current_id) + 1, 0, it); setTimeout(pushRoomList, 0); }
      s.path.push({ level: s.level, kind: row.kind, selected: id, skipped: row.kind === "fork" ? row.ids.filter(x => x !== id) : [], result });
      coopTurn("watching", s.level);
      s.result = result;
    }
    const floorRandom = n => Math.floor(Math.random() * n);
    function coopDo(a) {
      const s = sim.coop, row = s.layers[s.level - 1], named = id => sim.room.playlist.find(x => String(x.id) === String(id))?.title || "影片已隐藏";
      if (a.op === "get") return s;
      if (a.op === "report") {
        const cn = { watch: "正片", fork: "岔路", blind: "盲盒", rest: "中场小憩", finale: "终幕" }, miss = s.path.flatMap(x => x.skipped.map(id => `- 第 ${x.level} 站 · ${named(id)}`));
        return { markdown: ["# 今晚的放映地图", "", "## 走过的路线", "", ...s.path.map(x => `- 第 ${x.level} 站 · ${cn[x.kind]}` + (x.selected == null ? "" : " · " + named(x.selected))), "", "## 遗憾岔路", "", ...(miss.length ? miss : ["本次没有错过的岔路。"]), ""].join("\n") };
      }
      if (a.round !== s.round) bad("STALE_COOP", "地图已更新，请重新确认");
      if (["start", "resolve", "complete", "cancel"].includes(a.op) && !sim.room.is_host && !sim.room.hosting) bad("FORBIDDEN", "由房主开启、拍板和推进地图");
      const on = ["choosing", "watching", "resting"].includes(s.phase);
      if (a.op === "start" ? on : a.op === "complete" ? !on || s.phase === "choosing" : ["pick", "submit", "resolve"].includes(a.op) && s.phase !== "choosing") bad(a.op === "start" ? "COOP_ACTIVE" : "COOP_PHASE", "当前不是这一步");
      if (a.op === "cancel") sim.coop = newCoop();
      else if (a.op === "start") {
        if (sim.ballot?.phase === "open") bad("BALLOT_OPEN", "请先揭晓或取消选片投票");
        sim.coop = newCoop();
        sim.boxes = a.layers.map(l => l.kind === "blind" ? l.ids : []);
        const seats = sim.room.members.map((m, i) => ({ seat: i + 1, name: m.name })), me = sim.room.members.findIndex(m => m.me) + 1;
        Object.assign(sim.coop, { me, eligible: true, seats, layers: a.layers.map(l => ({ kind: l.kind, ids: l.kind === "blind" ? [] : l.ids })) });
        coopTurn("choosing", 1);
      } else if (a.op === "resolve") coopSettle();
      else if (a.op === "complete") {
        if (s.level === s.layers.length) coopTurn("finished", s.level);
        else if (s.layers[s.level].kind === "rest") {
          coopTurn("resting", s.level + 1);
          s.path.push({ level: s.level, kind: "rest", selected: null, skipped: [], result: null });
          if (sim.glow.item !== s.path.at(-2).selected) sim.glow = { ...newGlow(), phase: "open", item: s.path.at(-2).selected, eligible: true, total: s.seats.length };
        } else coopTurn("choosing", s.level + 1);
      } else if (!s.eligible) bad("COOP_SPECTATOR", "本局仅限开局时在席的成员互动");
      else if (a.op === "pick") coopVote(s.me, a.choice);
      else if (a.op === "submit") { sim.drops.push(a); s.pool++; s.submitted = true; }
      else { const { room_session, ...rest } = a; setTimeout(() => coopSignal({ ...rest, seat: s.me }), 5); return null; }        // 笔迹和提醒：自己也会收到回声
      return row && null;
    }
    const coopSignal = d => emit("plugin.event", { plugin_id: "sync", name: "coop_signal", data: { round: sim.coop.round, color: (d.seat - 1) % 8, ttl_ms: { stroke: 8000, ping: 1500, clear: 0 }[d.op], room_session: "preview-room-" + roomSeq, ...d } });
    // 仅在离线预览中模拟同一房间的其他人。始终按房间编号来选，不会真的开网页。
    const idleLights = () => ({ phase: "idle", round: turnOf(), ids: [], voters: [], votes: [],
      me: null, seats: [], eligible: false, picked: null, pending: null, override: false, next_id: null });
    function settleLights(s) {
      const pool = s.voters.flatMap((v, i) => v.map(() => i + 1));
      if (!pool.length) { sim.lights = idleLights(); return; }
      const split = s.votes.filter(Boolean).length > 1, seed = floorRandom(10000), winner = pool[floorRandom(pool.length)];
      const steps = s.ids.length * 4 + (winner - 1 - seed % s.ids.length + s.ids.length) % s.ids.length;
      const pending = s.ids[winner - 1];
      Object.assign(s, { phase: "decided", round: turnOf(), pending, override: true, next_id: pending,
        remaining_ms: split ? 1800 : 0, result: { winner, weights: s.votes.slice(), seed, steps, duration_ms: split ? 1800 : 0 } });
    }
    function castLight(s, seat, choice) {
      if (s.phase !== "open" || !s.ids[choice - 1]) return;
      s.voters = s.voters.map((v, i) => [...v.filter(n => n !== seat), ...(i + 1 === choice ? [seat] : [])]);
      s.votes = s.voters.map(v => v.length);
      if (s.me === seat) s.picked = choice;
      if (s.votes.some(n => n === s.seats.length && n >= 2)) settleLights(s);
    }
    function setSpotlight(options = {}) {
      if (options === null) sim.lights = null;
      else {
        const { vote, signal, ...changes } = options;
        const s = sim.lights ||= idleLights();
        Object.assign(s, changes);
        if (vote) castLight(s, ...vote);
        if (signal) return emit("plugin.event", { plugin_id: "sync", name: "spotlight_signal",
          data: { room_session: makeRoomPayload().room_session, round: s.round, ...signal } });
      }
      pushRoom();
    }
    function lightDo(a) {
      const s = sim.lights;
      if (!s || a.round !== s.round || a.room_session !== makeRoomPayload().room_session) bad("STALE_SPOTLIGHT", "这轮已经结束");
      if (a.op === "start") {
        const seats = sim.room.members.map((m, i) => ({ seat: i + 1, name: m.name }));
        Object.assign(s, { round: turnOf(), phase: "open", seats, me: 1, eligible: true,
          ids: a.ids, votes: a.ids.map(() => 0), voters: a.ids.map(() => []), remaining_ms: 10000 });
        const turn = s.round;
        const later = (callback, ms) => setTimeout(() => {
          if (s === sim.lights && s.round === turn) { callback(); pushRoom(); }
        }, ms);
        if (sim.demoLights) for (const { seat } of seats.slice(1)) later(() => castLight(s, seat, seat - 1), seat * 930);
        later(() => settleLights(s), 10000);
      } else if (a.op === "cancel") sim.lights = idleLights();
      else if (a.op === "pick") castLight(s, s.me, a.choice);
      else if (a.op === "resolve") settleLights(s);
      else return;
      setTimeout(pushRoom, 15);
    }
    const glowOpen = () => { const w = sim.glow; w.phase = "revealed"; w.round = turnOf(); };
    function glowDo(a) {
      const w = sim.glow;
      if (a.op === "get") return w.phase === "revealed" && w.eligible ? w : { ...w, cards: [] };
      if (a.op === "export") return { markdown: ["# 散场纪念", "", ...w.cards.map(c => "- " + c.mood + " · " + c.text), ""].join("\n") };
      if (a.round !== w.round) bad("STALE_SOCIAL", "本轮已经变化，请重新确认");
      if (a.op === "submit") { w.cards.push({ by: sim.room.me, text: a.text, mood: a.mood }); w.submitted = true; w.count++; }
      if (a.op === "start") sim.glow = { ...newGlow(), phase: "open", item: a.item, eligible: true, total: sim.room.members.length };
      else if (a.op === "cancel") sim.glow = newGlow();
      else if (a.op === "reveal" || w.count === w.total) glowOpen();
      return null;
    }
    // 接龙：轮着打，每人一张。第一棒是房主
    const newChain = () => ({ phase: "idle", round: turnOf(), eligible: false, next: null, count: 0, path: [], choices: [] });
    const chainTurn = who => Object.assign(sim.chain, { round: turnOf(), next: who, eligible: who === sim.room.me, count: sim.chain.path.length });
    function chainDo(a, by = sim.room.me) {
      const s = sim.chain, crew = sim.room.members.map(m => m.name), list = sim.room.playlist, named = id => list.find(x => String(x.id) === String(id))?.title || "影片已隐藏";
      if (a.op === "get") return s;
      if (a.op === "export") return { markdown: ["# 今晚的观影接龙", "", ...s.path.map((x, i) => (i + 1) + ". " + named(x.id)), ""].join("\n") };
      if (a.round !== s.round) bad("STALE_SOCIAL", "本轮已经变化，请重新确认");
      if (a.op === "cancel") sim.chain = newChain();
      else if (a.op === "start") { sim.chain = { ...newChain(), phase: "active", choices: list.filter(x => x.id !== sim.room.current_id).map(x => Number(x.id)) }; chainTurn(sim.room.me); }
      else if (a.op === "finish") Object.assign(s, { phase: "finished", round: turnOf(), next: null, eligible: false, choices: [] });
      else if (a.op === "skip") chainTurn(crew[(crew.indexOf(s.next) + 1) % crew.length]);
      else if (a.op === "pick") {
        if (s.next !== by) bad("CHAIN_TURN", "还没有轮到你接片");
        const from = list.findIndex(x => Number(x.id) === a.id), [it] = list.splice(from, 1), done = [sim.room.current_id, ...s.path.map(x => String(x.id))];
        list.splice(Math.max(...done.map(id => list.findIndex(x => x.id === id))) + 1, 0, it);
        s.path.push({ id: a.id, by }); s.choices = s.choices.filter(id => id !== a.id);
        chainTurn(crew[(crew.indexOf(by) + 1) % crew.length]); setTimeout(pushRoomList, 0);
      }
      return null;
    }
    /** 散场和接龙：null 是不支持的房间。glow 直接改短评那份，cards 是别人写的；chain 是接龙那份；play 是 [谁, 编号]，替别人打一张。 */
    function setSocial(more = {}) {
      if (more === null) { sim.glow = sim.chain = null; return pushRoom(); }
      sim.glow ||= newGlow(); sim.chain ||= newChain();
      if (more.glow) { const { cards, ...rest } = more.glow; Object.assign(sim.glow, rest); if (cards) { sim.glow.cards.push(...cards); sim.glow.count = sim.glow.cards.length; if (sim.glow.count === sim.glow.total) glowOpen(); } }
      if (more.chain) Object.assign(sim.chain, more.chain);
      if (more.play) chainDo({ op: "pick", round: sim.chain.round, id: more.play[1] }, more.play[0]);
      pushRoom();
    }
    /** 专线：null 是不支持的房间，true 换上一份几个人凑的片单。
     * 其余几样给测试用：host 换不换我当房主；ended 是正在放的这部放到头了；run 是房主那边按了什么，比如 [["start", { layers }], ["resolve"]]；vote 是 [席位, 选项]；glow 是别人写的短评；signal 是别人画的；winner 定下抽中谁；别的字段直接改状态。 */
    function setCoop(more) {
      if (more === null) sim.coop = sim.glow = null;
      else if (!sim.coop) {
        sim.coop = newCoop();
        sim.glow = newGlow();
        const who = ["小明", "阿屿", "老周", "团子"].slice(0, more.people || 3);
        sim.room.members = who.map((name, i) => sim.room.members.find(m => m.name === name) || { name, me: !i, ready: true, private_viewing: false });
        const on = { ...sim.room.playlist[0], id: "10", by: who[1 % who.length] };        // 房间里的编号都是数字
        sim.room.current_id = "10"; if (sim.room.room_item) sim.room.room_item = on;
        sim.room.playlist = [on, ...["海边的录像厅 第03话", "雨夜便利店 第05话", "列车不靠站", "老电视与猫 第02话", "第七个夏天", "散场以后", "海边的录像厅 第04话", "雨夜便利店 第06话", "山顶的灯"].map((title, i) => ({ id: String(11 + i), kind: "url", title, dur: 1420 + i * 37, host: "www.bilibili.com", uri: "https://www.bilibili.com/video/BV1xx411c7m" + i + "/", by: who[i % who.length] }))];
        pushRoomList();
      }
      if (more && more !== true) {
        const { host, ended, people, run, vote, glow, signal, winner, seed, ...rest } = more;
        if (winner !== undefined) sim.winner = winner;
        if (seed !== undefined) sim.seed = seed;
        const mine = [sim.room.is_host, sim.room.hosting];
        sim.room.is_host = true;
        for (const [op, args] of run || []) coopDo({ op, round: sim.coop.round, ...args });
        [sim.room.is_host, sim.room.hosting] = mine;
        if (ended) { sim.room.room_ended = sim.room.current_id; tickRoom(); }
        if (host !== undefined) sim.room.is_host = sim.room.hosting = host;
        Object.assign(sim.coop, rest);
        if (vote) coopVote(...vote);
        if (glow) { sim.glow.cards.push(...glow); sim.glow.count += glow.length; if (sim.glow.count === sim.glow.total) glowOpen(); }
        if (signal) return coopSignal(signal);
      }
      pushRoom();
    }
    /** 影片自带的章节：[[秒, 标题], …]。换片或传空的就没有。 */
    function setChapters(list) { sim.chapters = list; sim.tune = DEFAULTS(); sim.playback.entry = ++mediaSeq; pushPlayback(); }
    function chapterPage() {
      const rows = (sim.chapters || []).map(([start, title], index) => ({ index, start, title })), at = rows.filter(r => r.start <= sim.playback.pos).length - 1;
      return { entry: sim.playback.entry, chapters: rows, current: at, intro_end: at >= 0 && rows[at + 1] && /^(op|opening|intro|片头|オープニング)/i.test(rows[at].title) ? rows[at + 1].start : null };
    }
    const DEFAULTS = () => ({ delay: 0, view: { aspect: "original", rotation: 0,
      tuning: { preset: false, mood: "original", brightness: 0, contrast: 0, saturation: 0, gamma: 0, zoom: 1, panscan: 0 } }, loop: { a: null, b: null } });
    /** 房间里有没有默契加速，count 是别人按着几个。 */
    function setNitro(n) { sim.nitro = n; pushRoom(); }
    // 应用内更新和组件下载：照宿主的阶段走一遍，下载分几步报
    const nap = ms => new Promise(done => setTimeout(done, ms));
    function setUpdates(more) {
      sim.updates = { current: "v0.13.0", enabled: true, available: "v0.14.0", version: null, phase: "idle", received: 0, total: 0, cancellable: false, error: null, ...more };
      emit("window.presentation", { updates: { ...sim.updates } });
    }
    async function runUpdate(install) {
      const u = sim.updates, tell = more => { Object.assign(u, more); emit("window.update_progress", { ...u }); };
      for (let i = 0; i <= 8 && u.phase === "downloading"; i++) { await nap(90); if (u.phase === "downloading") tell({ total: 50331648, received: 6291456 * i }); }
      if (u.phase !== "downloading") return tell({ phase: "cancelled", cancellable: false });
      tell({ phase: "preparing", cancellable: false });
      await nap(120);
      tell({ phase: install ? "installing" : "ready", cancellable: !install });
    }
    function setParts(more) {
      sim.parts = more && { engine: "mpv", builtin_active: true, resolver_source: "missing", task: { id: null, phase: "idle", received: 0, total: 0, cancellable: false, error: null, active: false, restart_required: false }, ...more,
        items: [["mpv", "0.41.0"], ["yt-dlp", "2026.12.08"], ["deno", "2.9.10"]].map(([id, version]) => ({ id, version, status: id === "mpv" ? "installed" : "missing", ...more.items?.[id] }))
          .concat({ id: "browser", status: "missing", chrome: "missing", edge: "missing", can_remove: false, ...more.items?.browser }) };
      emit("window.presentation", { components: !!sim.parts });
    }
    async function runPart(id) {
      const t = sim.parts.task, tell = more => { Object.assign(t, more); emit("window.component_progress", { ...t }); }, item = sim.parts.items.find(x => x.id === id);
      await nap(40);
      if (id === "browser") tell({ phase: "registering", cancellable: false });
      else {
        for (let i = 0; i <= 6 && t.phase !== "cancelling"; i++) { tell({ phase: "downloading", total: 18874368, received: 3145728 * i }); await nap(80); }
        if (t.phase === "cancelling") return tell({ phase: "cancelled", cancellable: false });
        tell({ phase: "verifying", cancellable: false });
      }
      await nap(80);
      item.status = "installed";
      if (id === "browser") Object.assign(item, { chrome: "registered", edge: "registered", can_remove: true });
      if (id === "yt-dlp") sim.parts.resolver_source = "bundled";
      tell({ phase: "done", active: id !== "mpv" && id !== "browser", restart_required: id === "mpv" });
    }
    /** 预览用哪个播放器。传空的就是没有这项功能的旧宿主。 */
    function setEngine(engine) {
      sim.engine = engine;
      sim.players = engine && { active: engine, builtin_active: engine === "mpv", fallback: false, bundled: true, saved: engine === "mpv" ? "bundled" : engine, candidates: [
        ["a1", "mpv", "mpv"], ["b2", "vlc", "VLC"], ["c3", "mpc-hc", "MPC-HC"], ["d4", "mpv.net", "mpv.net"]].map(([id, kind, label]) =>
        ({ id: id.repeat(16), engine: kind, label, source: "common", supported: kind !== "mpv.net", selected: engine !== "mpv" && kind === engine })) };
      emit("state.snapshot", makeSnapshot());
      emit("window.presentation", { screenshot_clipboard: engine === "mpv" });
    }
    // -------------------------------------------------------- 票夹
    /** 几个月里和朋友看过的。title 之外都按契约来，late 是几点散场。 */
    function sampleDiary() {
      const row = (date, late, title, minutes, peers, marks, more) => {
        const [y, m, d] = date.split("-").map(Number), [hh, mm] = late.split(":").map(Number);
        return Object.assign({ id: "d_" + date.replace(/-/g, "") + hh, date, ended_at: new Date(y, m - 1, d + (hh < 5 ? 1 : 0), hh, mm).getTime() / 1000, title, kind: "file", duration_s: minutes * 60, room: "周五放映室", peers, poster: false,
          marks: Object.assign({ said: 0, relay: 0, stops: 0, resonance: 0, high: 0 }, marks) }, more);
      };
      return [
        row("2026-12-28", "23:12", "银河夜车.mkv", 112, ["阿屿"], { said: 2, resonance: 5, high: 1, relay: 3 }, { film_s: 7020,
          afterglow: [{ by: "阿屿", mood: "moved", text: "最后那盏灯亮起来，我鼻子酸了" }, { by: "小明", mood: "wow", text: "原来车票早就给过他了" }],
          relay: [{ title: "灯塔以南", by: "小明" }, { title: "雾海来信", by: "阿屿" }, { title: "浮空之城", by: "小明" }],
          moments: [{ pos: 754, kind: "resonance", peers: ["小明", "阿屿"] }, { pos: 1812, kind: "high", note: "这里别眨眼" }, { pos: 2650, kind: "resonance", peers: ["小明", "阿屿"] }, { pos: 4410, kind: "resonance", peers: ["小明", "阿屿"] }, { pos: 6020, kind: "resonance", peers: ["小明", "阿屿"] }, { pos: 6890, kind: "resonance", peers: ["小明", "阿屿"] }] }),
        row("2026-12-26", "00:41", "海边的录像厅 第04话", 24, ["阿屿", "老周"], { resonance: 2, stops: 3 }, { film_s: 1440, metro: { rode: ["海边的录像厅 第02话", "海边的录像厅 第03话", "海边的录像厅 第04话"], missed: ["雨夜便利店 第05话"] }, moments: [{ pos: 300, kind: "resonance", peers: ["阿屿", "老周"] }, { pos: 1290, kind: "resonance", peers: ["小明", "阿屿", "老周"] }] }),
        row("2026-12-26", "22:58", "海边的录像厅 第03话", 24, ["阿屿", "老周"], { said: 3 }, { afterglow: [{ by: "老周", mood: "laugh", text: "店长也太惨了" }, { by: "阿屿", mood: "love", text: "想去那家店" }, { by: "小明", mood: "think", text: "录像带里那段会不会是真的" }] }),
        row("2026-12-26", "22:30", "海边的录像厅 第02话", 24, ["阿屿", "老周"], {}, { id: "d_2026122621" }),
        row("2026-12-20", "21:40", "灯塔以南.mp4", 98, ["阿屿"], { said: 1, resonance: 3 }),
        row("2026-12-13", "23:55", "浮空之城", 121, ["阿屿", "老周", "小雨", "森林里的猫"], { said: 5, resonance: 9, high: 2 }),
        row("2026-12-06", "22:20", "雾海来信", 105, ["阿屿"], { resonance: 1 }),
        row("2026-11-29", "23:20", "凌晨三点的面馆", 92, ["老周"], { said: 2 }),
        row("2026-11-21", "22:05", "纸飞机航线", 88, ["阿屿"], { resonance: 4 }),
        row("2026-11-08", "21:15", "玻璃海", 110, ["阿屿", "小雨"], { said: 3, resonance: 2 }),
        row("2026-09-19", "22:48", "夏天的最后一班船", 101, ["阿屿"], { said: 1 }),
      ];
    }
    const diaryNote = () => { sim.diaryRev = (sim.diaryRev || 0) + 1; emit("diary.updated", { revision: sim.diaryRev }); };
    function setDiary(list, posters) { sim.diary = list || sampleDiary(); sim.diaryPosters = posters || {}; diaryNote(); }
    function diaryCall(op, p) {
      const all = sim.diary ||= sampleDiary(), on = sim.diaryOn !== false, it = all.find(x => x.id === p.id);
      const face = ({ afterglow, relay, metro, moments, film_s, ...rest }) => Object.assign({}, rest, { poster: !!sim.diaryPosters?.[rest.id] });
      const page = rows => { const limit = Math.min(sim.diaryPage || 100, p.limit || 60), from = p.offset || 0; return { enabled: on, months: [...new Set(all.map(x => x.date.slice(0, 7)))].sort().map(month => ({ month, nights: new Set(all.filter(x => x.date.startsWith(month)).map(x => x.date)).size })),
        stats: { nights: new Set(rows.map(x => x.date)).size, films: rows.length, seconds: rows.reduce((n, x) => n + x.duration_s, 0), resonance: rows.reduce((n, x) => n + (x.marks?.resonance || 0), 0) }, items: rows.slice(from, from + limit).map(face), has_more: rows.length > from + limit }; };
      if (op === "reunion") return { room_session: sim.room.active ? "preview-room-" + roomSeq : null,
        candidate: on && sim.room.active && !sim.room.current_id ? sim.reunion || null : null };
      if (op === "recap") {
        const period = p.period === "year" ? "year" : "month";
        const value = p.value || (all[0]?.date || new Date().toISOString()).slice(0, period === "month" ? 7 : 4);
        const rows = all.filter(x => x.date.startsWith(value)), shared = rows.filter(x => x.peers?.length);
        const seconds = arr => arr.reduce((sum, x) => sum + x.duration_s, 0);
        const stats = { sessions: rows.length, seconds: seconds(rows), shared_sessions: shared.length,
          shared_seconds: seconds(shared), nights: new Set(rows.map(x => x.date)).size,
          resonance_count: rows.reduce((n, x) => n + (x.marks?.resonance || 0), 0) };
        const best = rows.filter(x => x.marks?.resonance).sort((a,b) => b.marks.resonance - a.marks.resonance)[0];
        const top = best ? { id: best.id, title: best.title, resonance_count: best.marks.resonance } : null;
        return { enabled: on, period, value, stats, labels: rows.length ? ["夜猫子"] : [], top,
          markdown: "# " + value + " 观影回顾\n\n看了 " + stats.sessions + " 场，其中同看 " + shared.length + " 场，共同频 " + stats.resonance_count + " 次。" };
      }
      if (op !== "list" && op !== "prefs" && !it) throw { code: "NOT_FOUND", message: "这张票已经不在了" };
      if (op === "list") {
        if (p.query) { const q = String(p.query).toLowerCase(); return Object.assign(page(all.filter(x => (x.title + " " + x.peers.join(" ")).toLowerCase().includes(q))), { month: null }); }
        const month = p.month || all[0]?.date.slice(0, 7) || null;
        return Object.assign(page(all.filter(x => month && x.date.startsWith(month))), { month });
      }
      if (op === "get") return Object.assign(face(it), { film_s: it.film_s, afterglow: it.afterglow || [], relay: it.relay || [], metro: it.metro || { rode: [], missed: [] }, moments: it.moments || [] });
      if (op === "revisit") {
        if (it.missing || !it.moments?.some(m => m.kind === p.kind && m.pos === p.pos)) return { available: false };
        if (!p.confirm) return { available: true, source: "history", pos: p.pos };
        if (sim.room.active) sim.room.following = false;
        loadItemIntoPlayback({ kind: it.kind || "file", title: it.title, dur: it.film_s || 600 }, p.pos);
        pushPlayback();
        if (sim.room.active) pushRoom();
        return { status: "loaded", item_id: null, driver: "mpv" };
      }
      if (op === "poster") return { id: it.id, image: sim.diaryPosters?.[it.id] || "" };
      if (op === "delete") { const month = it.date.slice(0, 7); sim.diary = all.filter(x => x !== it); setTimeout(diaryNote, 20); return diaryCall("list", { month }); }
      if (op === "export") return { markdown: "# " + it.title.replace(/\.\w+$/, "") + "\n\n" + it.date + " · 一起看了 " + Math.round(it.duration_s / 60) + " 分钟\n" + (it.afterglow || []).map(c => "\n> " + c.text).join("") };
      if (op === "prefs") { if (typeof p.enabled === "boolean") sim.diaryOn = p.enabled; return { enabled: sim.diaryOn !== false }; }
      throw { code: "BAD_REQUEST", message: "不认识的请求" };
    }
    /** 本机小工具的几种情形：nextTitle 是同一个文件夹里的下一集，danmakuOn 是弹幕占着上方的字幕位。 */
    // 放到头：停在最后一幕。next 为真时像播放端那样数四秒再换下一部
    function endEnding() { clearInterval(sim.endingTimer); delete sim.playback.ending_next; }
    function setEnded({ next = false, left = 4000 } = {}) {
      endEnding();
      Object.assign(sim.playback, { ended: true, paused: true, pos: sim.playback.dur || 0 });
      const at = sim.queue.findIndex(x => x.id === sim.playback.item_id), it = sim.queue[at + 1];
      if (next && it) {
        const until = Date.now() + left, tell = () => { const ms = until - Date.now(); if (ms <= 0) { endEnding(); return request("queue.select", { id: it.id }); } sim.playback.ending_next = { id: it.id, title: it.title, remaining_ms: ms, total_ms: 4000 }; pushPlayback(); };
        tell(); sim.endingTimer = setInterval(tell, 500);
      } else pushPlayback();
    }
    function setLocal(more) { Object.assign(sim, more); Object.assign(sim.playback, { entry: ++mediaSeq, kind: "file" }); pushPlayback(); }
    function makeSnapshot() {
      return {
        mode: sim.playback.loaded ? "live" : "standby",
        mpv_running: sim.playback.loaded,
        playback: Object.assign({}, sim.playback),
        sleep: Object.assign({}, sim.sleep),
        queue: queuePage(0, 50),
        history: { enabled: true, items: sim.history.map(function (x) { return Object.assign({}, x); }) },
        current_id: sim.currentId,
        driver: sim.engine || "mpv",
        ...(sim.engine ? { player: { engine: sim.engine, capabilities: abilities(sim.engine) } } : {}),
        plugins: sim.plugins.concat(api.hall ? [{ plugin_id: "hall", name: "放映厅", enabled: true }] : []).map(function (p) {
          return Object.assign({}, p, p.plugin_id === "sync" ? { ui: makeRoomPayload() } : {});
        }),
        room: makeRoomPayload(),
      };
    }

    function pushQueue() {
      emit("queue.updated", Object.assign(queuePage(0, 50), { current_id: sim.currentId }));
    }

    const sealed = new Map();
    let capsuleId = 0, sealedScene;
    function mockSpoilers() {
      const scene = sim.room.active ? roomSeq + ":" + sim.room.current_id : "";
      if (scene !== sealedScene) { sealed.clear(); sealedScene = scene; }
      return scene;
    }
    function reveal(row) {
      if (!row.opened) {
        row.opened = true;
        emit("plugin.event", {plugin_id:"sync", name:"room.spoiler", data:{...row}});
      }
      return {...row};
    }
    function checkSeals() {
      if (!mockSpoilers() || sim.playback.item_id !== sim.room.current_id) return;
      for (const row of sealed.values()) if (!row.opened && (row.at == null ?
          sim.playback.ended : sim.playback.pos - sim.offset >= row.at)) reveal(row);
    }
    function pushPlayback() {
      checkSeals();
      replayTick();
      emit("playback.updated", Object.assign({}, sim.playback));
    }

    function stopRemoved(id) {
      if (id == null || sim.playback.item_id !== id) return;
      endChase();
      sim.playback = {loaded: false, entry: null, item_id: null, title: "", paused: true,
        pos: 0, dur: 0, rate: 1, ready: false, buffering: false};
      pushPlayback();
    }

    function ring(r, a) {
      if (r !== sim.room || r.rest !== a || r.current_id !== a.item || !r.active) return;
      r.rest = null;
      emit("plugin.event", {plugin_id:"sync", name:"room.bell", data:{
        room_session:makeRoomPayload().room_session, room_item_id:String(r.current_id), by:a.row.by, id:a.row.id
      }});
      pushRoom();
    }
    function pushRoom() {
      emit("plugin.event", { plugin_id: "sync", name: "room.state", data: makeRoomPayload() });
    }

    /** 房间时钟每变一次换个版本号，跟真的一样。 */
    function tickRoom() { sim.room.count = null; if (!sim.room.room_paused) sim.room.rest = null; sim.room.clock_rev = (sim.room.clock_rev || 0) + 1; }

    function protect(on) {
      const t = sim.tune ||= DEFAULTS(), v = t.view.tuning, pb = sim.playback;
      if (on && !t.restore) {
        t.restore = { volume: pb.volume ?? 100, zoom: v.zoom };
        pb.volume = t.restore.volume * .4;
        v.zoom = Math.min(v.zoom, .65);
      } else if (!on && t.restore) {
        pb.volume = t.restore.volume ?? pb.volume;
        v.zoom = t.restore.zoom ?? v.zoom;
        t.restore = null;
      }
      pb.shield = on;
      const me = sim.room.members.find(m => m.me);
      if (me) me.shield = on;
    }

    function loadItemIntoPlayback(item, startPos) {
      if (sim.playback.shield) protect(false);
      endChase();
      freshReplay();
      sim.undo = null;
      sim.tune = DEFAULTS();
      sim.chapters = null;
      sim.offset = 0;                                                                // 换了片，校准和替代片源都作废
      sim.substitute = false;
      sim.playback = {
        loaded: true,
        entry: ++mediaSeq,
        volume: sim.playback.volume ?? 100, muted: !!sim.playback.muted,
        title: item.title || item.name || item.uri,
        kind: item.kind,
        source_hint: item.source_hint || "",
        paused: false,
        pos: typeof startPos === "number" && startPos > 0 ? startPos : (item.start_pos || 0),
        dur: item.live ? null : item.dur || 600,
        live: Boolean(item.live),
        ready: true,
        rate: 1.0,
        buffering: false,
        sub_visible: true,
        item_id: item.id,
      };
    }

    function delay(ms) {
      return new Promise(function (resolve) { setTimeout(resolve, ms); });
    }

    function ensureTicker() {
      if (tickTimer) return;
      tickTimer = setInterval(function () {
        if (!sim.connected) return;
        if (sim.sleep.mode === "countdown") {
          const left = sim.sleep.remaining_seconds - 1;
          if (left > 0) sim.sleep = Object.assign({}, sim.sleep, { remaining_seconds: left, fading: left <= sim.sleep.fade_seconds });
          else {
            sim.sleep = { rev: sim.sleep.rev + 1, active: false, mode: null, entry: null, seconds: 0, remaining_seconds: null, fade_seconds: 0, fading: false };
            sim.playback.paused = true;                    // 和后端一样：只停自己，房间里的朋友继续
            pushPlayback();
            if (sim.room.active) { sim.room.following = false; pushRoom(); }
          }
          emit("sleep.updated", Object.assign({}, sim.sleep));
        }
        if (sim.room.active && !sim.room.room_paused && sim.room.room_item) {
          sim.room.room_pos = Math.min(sim.room.room_item.dur || 600, sim.room.room_pos + (sim.room.room_rate || 1));
          if (sim.room.wait_sync && sim.room.room_pos >= sim.playback.pos - 0.3) {
            sim.room.wait_sync = false;
            sim.playback.pos = sim.room.room_pos;
            sim.playback.paused = sim.room.room_paused;
            sim.playback.rate = sim.room.room_rate || 1;
            sim.room.following = true;
            pushPlayback();
            pushRoom();
          }
        }
        if (sim.playback.loaded && !sim.playback.paused) {
          sim.playback.pos = Math.min(sim.playback.dur || 600, sim.playback.pos + sim.playback.rate);
          if (sim.room.active && sim.room.following && sim.tune) sim.tune.loop = { a: null, b: null };
          if (sim.tune?.loop.b != null && sim.playback.pos >= sim.tune.loop.b) sim.playback.pos = sim.tune.loop.a;
          if (sim.room.active && sim.room.following) {
            sim.room.room_pos = sim.playback.pos;
          }
          if (sim.room.chase && sim.room.room_pos - sim.playback.pos <= .3) {
            endChase();
            sim.playback.pos = sim.room.room_pos;
            sim.playback.paused = sim.room.room_paused;
            sim.playback.rate = sim.room.room_rate || 1;
            sim.room.following = true;
            pushRoom();
          }
          pushPlayback();
        }
        if (sim.room.active && !sim.room.following && previewChase()) pushRoom();
      }, 1000);
    }

    // -------------------------------------------------------- 模拟客户端接口
    async function request(type, payload) {
      const p = payload || {};
      if (!sim.connected && type !== "hello") {
        throw { code: "DISCONNECTED", message: "当前与本机桥的连接已断开，请先重新连接" };
      }

      if (type === "hello") {
        sim.connected = true;
        ensureTicker();
        return {
          mode: sim.playback.loaded ? "live" : "standby",
          mpv_running: sim.playback.loaded,
          instance_id: "yqk-preview",
          bridge_version: "0.13.0-preview",
          snapshot: makeSnapshot(),
        };
      }

      if (type === "window.networks") {
        return { networks: [
          { name: "家庭网络（演示）", address: "192.168.1.24", kind: "lan" },
          { name: "虚拟网卡（演示）", address: "100.80.0.8", kind: "vpn" },
        ] };
      }

      if (type === "window.open_files") {
        const mode = p.mode === "queue" ? "queue" : "play";
        seq += 1;
        const name = "本地测试影片_" + seq + ".mkv";
        const item = {
          id: "it_" + seq,
          kind: "file",
          name: name,
          title: name,
          dur: 1620,
          start_pos: 0,
        };
        if (mode === "play") {
          await delay(200);
          sim.queue.unshift(item);
          sim.queueRev += 1;
          sim.currentId = item.id;
          if (sim.room.active) sim.room.following = false;
          loadItemIntoPlayback(item, 0);
          pushQueue();
          pushPlayback();
          if (sim.room.active) pushRoom();
          return { opened: { status: "loaded", item_id: item.id, driver: "mpv" }, added: 1 };
        }
        sim.queue.push(item);
        sim.queueRev += 1;
        pushQueue();
        return { added: 1 };
      }

      if (type === "window.pick_file") {
        seq += 1;
        return { path: "D:\\Videos\\本地测试影片_" + seq + ".mkv", name: "本地测试影片_" + seq + ".mkv" };
      }

      if (type === "window.wide" || type === "window.pip") {
        sim[type.slice(7)] = !!p.enabled;
        emit("window.presentation", { fullscreen: sim.fullscreen, wide: sim.wide, pip: sim.pip, role: sim.role, docked: sim.docked });
        return { enabled: !!p.enabled };
      }
      if (type === "desktop.preferences") {
        if (Object.keys(p).some(k => !["seek_step", "rewind_seen", "foley_enabled", "foley_volume"].includes(k)) ||
            ("seek_step" in p && ![3, 5, 10, 15].includes(p.seek_step)) ||
            ("foley_volume" in p && (!Number.isInteger(p.foley_volume) || p.foley_volume < 0 || p.foley_volume > 100)) ||
            ("foley_enabled" in p && typeof p.foley_enabled !== "boolean") ||
            ("rewind_seen" in p && typeof p.rewind_seen !== "boolean")) {
          throw { code: "BAD_REQUEST", message: "请检查步长、回看提示和影院拟音设置" };
        }
        if (Object.keys(p).length) {
          Object.assign(sim.controls, p);
          emit("preferences.updated", { ...sim.controls });
        }
        return { ...sim.controls };
      }
      if (type === "window.preferences") {
        if (["stay", "compact", "next"].indexOf(p.end) >= 0) sim.prefs.end = p.end;
        if (["ready", "always", "manual"].indexOf(p.follow) >= 0) sim.prefs.follow = p.follow;
        emit("window.preferences", Object.assign({}, sim.prefs));
        return Object.assign({}, sim.prefs);
      }
      if (type === "window.panel_dock") {
        if (["right", "left", "none"].indexOf(p.side) >= 0) sim.docked = p.side;
        emit("window.presentation", { fullscreen: sim.fullscreen, wide: sim.wide, pip: sim.pip, role: sim.role, docked: sim.docked, panel_visible: sim.panelVisible });
        return { side: sim.docked };
      }
      if (type === "window.panel_visible") {
        sim.panelVisible = typeof p.on === "boolean" ? p.on : !sim.panelVisible;
        const ws = { role: sim.role, docked: sim.docked, panel_visible: sim.panelVisible, panel_height: 416, panel_height_fixed: false };
        emit("window.state", ws);
        return ws;
      }
      if (type === "window.state") {
        return { role: sim.role, docked: sim.docked, panel_visible: sim.panelVisible, panel_height: 416, panel_height_fixed: false };
      }
      if (type === "window.layout_reset") {
        sim.docked = "right";
        emit("window.state", { role: sim.role, docked: sim.docked, panel_visible: sim.panelVisible, panel_height: 416, panel_height_fixed: false });
        return { ok: true };
      }
      if (type === "window.fullscreen") {
        sim.fullscreen = Boolean(p.enabled);
        emit("window.fullscreen_changed", { enabled: sim.fullscreen });
        return { enabled: sim.fullscreen };
      }

      if (type === "window.copy_text") {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(String(p.text || ""));
        }
        return { copied: true };
      }

      if (type === "window.open_substitute") {                                       // 预览页当作选好了一个多 5 秒片头的版本
        sim.room.missing_file = "";
        sim.room.following = true;
        loadItemIntoPlayback(sim.room.room_item, sim.room.room_pos);
        sim.substitute = true;
        pushRoom();
        pushPlayback();
        return { substitute: true };
      }
      if (type === "window.open_replay") {
        freshReplay();
        sim.replay.events = FLAGS_TICKET;
        replayTick();
        emit("replay.updated", replayState());
        return { cancelled: false, ...replayState() };
      }
      if (type === "window.save_replay") return { saved: true, cancelled: false, count: p.mode === "create" ? (p.events || []).length + (p.include_bookmarks ? 2 : 0) : 3 };
      if (type.startsWith("replay.")) {
        const r = sim.replay;
        if (p.entry !== sim.playback.entry) throw { code: "STALE_MEDIA", message: "影片已经换了" };
        if (type === "replay.get") return replayState();
        if (p.rev !== r.rev) throw { code: "STALE_REPLAY", message: "这张票刚变过，请再试一次" };
        if (type === "replay.unload") freshReplay();
        else if (type === "replay.offset") { r.offset = p.offset; r.rev++; r.mark = null; replayTick(); }
        else if (type === "replay.answer") { r.choices[p.id] = p.choice; r.replies.push(p); emit("replay.updated", replayState()); return { entry: p.entry, rev: r.rev, item: { id: p.id, choice: p.choice } }; }
        else if (type === "replay.react") { const item = { kind: p.highlight ? "highlight" : "note", at: sim.playback.pos - r.offset, text: p.text }; r.replies.push(item); emit("replay.updated", replayState()); return { entry: p.entry, rev: r.rev, item }; }
        emit("replay.updated", replayState());
        return replayState();
      }
      if (type === "control.seek_state") return { entry: p.entry, undo: undoNow() };
      if (type === "control.undo_seek") {
        const u = undoNow();
        if (!u || u.undo_id !== p.undo_id) throw { code: "STALE_SEEK", message: "已经撤不回去了" };
        sim.playback.pos = sim.undo.from;
        if (u.scope === "room") sim.room.room_pos = sim.undo.from;
        sim.undo = null;
        pushPlayback();
        pushRoom();
        return { entry: p.entry, scope: u.scope };
      }
      if (type === "control.skip_intro") {
        const n = p.seconds || 90;
        const end = p.remembered === "intro" ? sim.seriesMemory?.intro : p.remembered === "outro" ? sim.playback.dur - Math.min(1, sim.seriesMemory.outro / 2)
          : (p.smart ?? n === 90) ? chapterPage().intro_end : null, from = sim.playback.pos;
        if (end == null && from + n >= sim.playback.dur) throw { code: "BAD_REQUEST", message: "再跳就到片尾了" };
        await api.request("control.seek", { pos: end == null ? n : end - from, mode: "relative", scope: p.scope || "personal" });
        return { entry: p.entry, scope: p.scope || "personal", undo: undoNow(), chapter: end != null && !p.remembered, target: end ?? from + n };
      }
      // 本机播放工具：都只动自己这边，除了硬解都要对上正在放的这一部
      if (type === "control.shield") {
        if (typeof p.enabled !== "boolean" || !sim.playback.loaded || p.entry !== sim.playback.entry)
          throw { code: "STALE_MEDIA", message: "当前影片已切换" };
        protect(p.enabled);
        pushPlayback();
        if (sim.room.active) pushRoom();
        return { entry: p.entry, shield: sim.playback.shield };
      }
      if (type === "control.hwdec") {
        if (p.mode) { sim.decoder = p.mode; sim.decodeAt = Date.now() + 250; }
        const mode = sim.decoder || "auto-safe";
        return { mode, active: !sim.playback.loaded || Date.now() < (sim.decodeAt || 0) ? null : mode === "no" ? "no" : "d3d11va" };
      }
      if (/^control\.(audio_delay|chapters?|video_view|frame_step|ab_loop)$/.test(type)) {
        const pb = sim.playback, t = sim.tune = sim.tune || DEFAULTS(), owned = sim.room.active && sim.room.following;
        if (p.entry !== pb.entry) throw { code: "STALE_MEDIA", message: "请等当前影片就绪后重试" };
        if (type === "control.audio_delay") {
          if (p.reset) t.delay = 0; else if (p.step) t.delay = Number((t.delay + p.step).toFixed(3));
          return { entry: p.entry, delay: t.delay };
        }
        if (type === "control.video_view") {
          for (const k of ["aspect", "rotation"]) if (k in p) t.view[k] = p[k];
          const v = t.view.tuning;
          const values = { original: [0, 0, 0, 0], night: [-12, -8, -12, 6], film: [4, 14, -24, -6], mono: [0, 16, -100, -4] };
          const levels = ["brightness", "contrast", "saturation", "gamma"];
          if (p.reset) {
            Object.assign(v, DEFAULTS().view.tuning);
            if (t.restore?.zoom != null) { t.restore.zoom = v.zoom; v.zoom = Math.min(.65, v.zoom); }
          }
          if (Object.hasOwn(values, p.mood)) {
            v.mood = p.mood;
            levels.forEach((key, i) => { v[key] = values[p.mood][i]; });
          }
          for (const key of [...levels, "panscan", "zoom"]) if (key in p) {
            v[key] = p[key];
            if (levels.includes(key)) v.mood = "custom";
          }
          if (t.restore && "zoom" in p) delete t.restore.zoom;
          if (p.mood || p.reset || "brightness" in p) { pb.brightness = v.brightness; pushPlayback(); }
          return { entry: p.entry, ...t.view, tuning: { ...v } };
        }
        if (pb.live) throw { code: "LIVE_STREAM", message: "直播没有固定时间轴" };
        if (type === "control.chapters") {
          const page = chapterPage();
          if (sim.chapters && !sim.chapters.some(([_, name]) => /^(op|opening|intro|片头|オープニング)/i.test(name))) {
            if ("memory" in p) sim.seriesMemory = p.memory;
            page.memory = sim.seriesMemory || { intro: 0, outro: 0 };
          }
          return page;
        }
        if (type === "control.chapter") {
          const now = chapterPage(), to = "index" in p ? p.index : now.current + (p.direction === "next" ? 1 : -1), row = now.chapters[to];
          if (!row) throw { code: "NO_CHAPTER", message: "没有对应章节" };
          await api.request("control.seek", { pos: row.start, mode: "absolute", scope: "personal" });
          return { entry: p.entry, index: to, start: row.start, scope: "personal", undo: undoNow() };
        }
        if (owned && (type === "control.frame_step" || "a" in p || p.clear)) throw { code: "PERSONAL_ONLY", message: "请先进入个人回看，避免影响房间同步" };
        if (type === "control.frame_step") {
          pb.paused = true;
          pb.pos = Math.max(0, Number((pb.pos + p.step / 24).toFixed(3)));
          pushPlayback();
          return { entry: p.entry, step: p.step };
        }
        if (p.clear) t.loop = { a: null, b: null };
        else if ("a" in p) { t.loop = { a: p.a, b: p.b }; pb.pos = p.a; pushPlayback(); }
        return { entry: p.entry, ...t.loop, available: !owned };
      }
      if (type === "window.open_folder" || type === "window.open_playlist") {         // 预览页当作选好了一季，其中一集早就在片单里
        for (const name of ["#13733e0e3f61197f", "#1817bfbcfe806cbf", "#5d4345593f307ceb"]) sim.queue.push({ id: "it_" + ++seq, kind: "file", name, dur: 1440, start_pos: 0 });      // 发行包默认不给真文件名
        sim.queueRev += 1;
        pushQueue();
        return { cancelled: false, added: 3, duplicates: 1, total: sim.queue.length, rev: sim.queueRev };
      }
      if (type === "link.preview") {
        // Standalone preview only. Real extraction, validation and token binding run in the bridge.
        const refs = p.text.match(/https?:\/\/b23\.tv\/[a-z0-9_-]+|\bBV[a-z0-9]{10}\b/gi) || [];
        const items = [...new Set(refs)].map((ref, i) => ({
          url: ref.startsWith("http") ? ref : "https://www.bilibili.com/video/" + ref + "/",
          index: i + 1, short: ref.startsWith("http"), trusted: !ref.startsWith("http")
        }));
        if (!items.length) throw { code: "INVALID_MEDIA", message: "未识别到可用的公开视频链接" };
        return { token: "preview-links", count: items.length, items, duplicates: refs.length - items.length,
          skipped: 0, room_session: makeRoomPayload().room_session, can_share: true };
      }
      if (type === "link.add") return p.target === "room" ? { submitted: p.indices.length } : { added: p.indices.length };
      if (type === "link.extract") {
        const found = p.text.match(/https?:\/\/[^\s，。！？）】」]+/g) || [], bv = /BV[\da-zA-Z]{10}/.exec(p.text);
        if (found.length > 1) throw { code: "MULTIPLE_LINKS", message: "检测到多个链接，请一次粘贴一个" };
        const page = /[?&]p=(\d+)/.exec(found[0] || "")?.[1], url = found[0] && found[0].split("?")[0] + (page ? "?p=" + page : "") || bv && "https://www.bilibili.com/video/" + bv[0] + "/";
        if (!url || !/bilibili|b23\.tv|youtu|twitch/.test(url)) throw { code: "INVALID_MEDIA", message: "未识别到可用的公开视频链接，请单独粘贴网址" };
        return { url, host: hostOf(url), short: hostOf(url) === "b23.tv" };
      }
      if (type === "control.track_preferences") {
        sim.langs = sim.langs || { audio: "", subtitle: "" };
        for (const k of ["audio", "subtitle"]) if (k in p) sim.langs[k] = p[k].toLowerCase();
        return { ...sim.langs };
      }
      if (type.startsWith("window.update_") && type !== "window.update_auto") {
        const u = sim.updates;
        if (!u?.phase) throw { code: "BAD_REQUEST", message: "不认识的请求：" + type };
        if (type === "window.update_cancel") { if (!u.cancellable) throw { code: "UPDATE_STATE", message: "更新状态已变化，请重新查看。" }; u.phase = u.phase === "ready" ? "cancelled" : "cancelling"; u.cancellable = false; }
        else if (type === "window.update_install") { u.phase = "installing"; u.cancellable = false; }
        else { Object.assign(u, { version: p.version, phase: "downloading", received: 0, total: 0, cancellable: true, error: null }); void runUpdate(p.install === true); }
        return { ...u };
      }
      if (type.startsWith("window.component")) {
        if (!sim.parts) throw { code: "BAD_REQUEST", message: "不认识的请求：" + type };
        const t = sim.parts.task, item = sim.parts.items.find(x => x.id === p.id);
        if (type === "window.components") return JSON.parse(JSON.stringify(sim.parts));
        if (type === "window.component_cancel") { t.phase = "cancelling"; t.cancellable = false; return { ...t }; }
        if (type === "window.component_remove") { Object.assign(item, { status: "missing", chrome: "missing", edge: "missing", can_remove: false }); return { ...t }; }
        if (item.status === "mismatch" && !p.replace) throw { code: "COMPONENT_REPLACE", message: "这里已经有另一个文件，确认后才会替换。" };
        Object.assign(t, { id: p.id, phase: "checking", received: 0, total: 0, cancellable: p.id !== "browser", error: null, active: false, restart_required: false });
        void runPart(p.id);
        return { ...t };
      }
      if (type === "window.players") {
        if (!sim.players) throw { code: "BAD_REQUEST", message: "不认识的请求：window.players" };
        return JSON.parse(JSON.stringify(sim.players));
      }
      if (type === "window.choose_player") {
        if (p.choice === "browse") return { saved: false, cancelled: true, restart_required: false };
        const to = sim.players.candidates.find(c => c.id === p.choice);
        for (const c of sim.players.candidates) c.selected = c === to;
        sim.players.saved = to ? to.engine : "bundled";
        return { saved: true, cancelled: false, restart_required: true, engine: to ? to.engine : "mpv" };
      }
      if (type === "window.save_ticket" || type === "window.copy_ticket") return { saved: false, cancelled: true };
      if (type === "window.save_text") return { saved: false, cancelled: true };      // 预览页没有保存窗口

      if (type === "window.copy_image") {
        const raw = Uint8Array.from(atob(p.png), c => c.charCodeAt(0));
        await navigator.clipboard.write([new ClipboardItem({ "image/png": new Blob([raw], { type: "image/png" }) })]);
        return { copied: true };
      }

      if (type === "window.hall") return { layer: false };
      if (type === "window.light") return { rgb: film().rgb };
      if (type === "window.snapshot") {
        if (!sim.playback.loaded) throw { code: "NO_VIDEO", message: "当前没有可截取的画面" };
        if (api.hall) return { url: film().url, width: 1600, height: 900 };
        const w = Math.min(960, Math.max(320, Number(p.max_width) || 960));
        const h = Math.round(w * 9 / 16);
        try {
          const canvas = document.createElement("canvas");
          canvas.width = w;
          canvas.height = h;
          const ctx = canvas.getContext("2d");
          const g = ctx.createLinearGradient(0, 0, w, h);
          g.addColorStop(0, "#151923");
          g.addColorStop(0.55, "#2a1e18");
          g.addColorStop(1, "#0d0f14");
          ctx.fillStyle = g;
          ctx.fillRect(0, 0, w, h);
          ctx.fillStyle = "rgba(244,245,247,0.88)";
          ctx.font = "500 " + Math.round(h * 0.06) + "px Segoe UI,Microsoft YaHei UI,sans-serif";
          ctx.textAlign = "center";
          ctx.fillText(sim.playback.title || "正在播放", w / 2, h * 0.48);
          ctx.fillStyle = "#e88954";
          ctx.font = Math.round(h * 0.036) + "px Bahnschrift,Segoe UI,sans-serif";
          ctx.fillText(sim.playback.paused ? "已暂停" : "播放中 · " + sim.playback.rate + "×", w / 2, h * 0.58);
          return { url: canvas.toDataURL("image/jpeg", 0.82), width: w, height: h };
        } catch (e) {
          throw { code: "NO_VIDEO", message: "预览环境无法生成截图" };
        }
      }

      if (type === "queue.list") {
        if (p.roll) {
          const { current, previous } = p.roll;
          const waiting = sim.queue.filter(x => !x.played && String(x.id) !== current);
          const choices = waiting.filter(x => String(x.id) !== previous);
          if (waiting.length < 2) throw new Error("待看影片不足两部");
          const pos = sim.queue.indexOf(choices[Math.floor(Math.random() * choices.length)]);
          return { ...queuePage(pos, 1), roll: { count: waiting.length, next: pos === sim.queue.findIndex(x => String(x.id) === current) + 1 } };
        }
        return queuePage(p.offset, p.limit);
      }

      if (type === "queue.labels") {
        if (p.rev != null && p.rev !== sim.queueRev) throw { code: "STALE_QUEUE", message: "片单刚变过，请重新选择" };
        for (const id of p.ids) labels[id] = { ...labelOf(id), ...("group" in p ? { group: p.group } : {}), ...("tags" in p ? { tags: p.tags } : {}) };
        return { rev: sim.queueRev, items: p.ids.map(id => ({ id, ...labelOf(id) })) };
      }
      if (type === "series.resolve") {
        await delay(120);
        if (!/bilibili|b23|youtube/.test(p.url)) throw { code: "SERIES_URL", message: "这个网址里没有认得出的合集，换成视频页或播放列表再试" };
        sim.series = { token: "s" + Date.now(), count: 64, session: sim.room.active ? makeRoomPayload().room_session : null };
        return episodes(0);
      }
      if (type === "series.page") return episodes(p.offset);
      if (type === "series.add" || type === "queue.public.add") {
        if (p.target === "room") return { submitted: true };
        return { ids: p.indices.map(i => "s" + i), deduped: 1, added: p.indices.length - (p.indices.length > 2 ? 1 : 0), total: sim.queue.length + p.indices.length, rev: ++sim.queueRev };
      }
      if (type === "window.open_list") return { cancelled: false, token: "f1", count: 3, items: ["第一讲 从这里开始", "第二讲 练习", "第三讲 总结"].map((title, i) => ({ index: i + 1, title, url: "https://www.youtube.com/watch?v=abcdefghij" + i })) };
      if (type === "window.save_list") return { saved: true, cancelled: false, count: p.ids ? p.ids.length : sim.queue.length - 1, skipped: 1 };
      // The standalone UI fixture operates only on its existing preview rows.
      if (type === "queue.library") {
        const items = p.trash ? sim.trash : sim.queue;
        const fold = s => s.normalize("NFKC").toLowerCase();
        const terms = fold(p.query || "").split(/\s+/).filter(Boolean);
        const rows = items.map((it, index) => ({
          id: it.id, index, title: it.title || it.name || hostOf(it.uri || ""),
          host: it.uri ? hostOf(it.uri) : "", kind: it.kind, played: it.played === true,
          time: (p.trash ? it.deleted_at : it.added_at) || 0
        })).filter(r => (p.kind === "all" || p.kind === r.kind) &&
          (p.status === "all" || (p.status === "played") === r.played) &&
          (p.group === undefined || p.group === (labelOf(r.id).group || "")) && (!p.tag || (labelOf(r.id).tags || []).includes(p.tag)) &&
          terms.every(t => fold(r.title + " " + r.host + (p.labels ? " " + labelOf(r.id).group + " " + (labelOf(r.id).tags || []).join(" ") : "")).includes(t)));
        if (p.labels) for (const r of rows) Object.assign(r, { group: labelOf(r.id).group || "", tags: labelOf(r.id).tags || [] });
        if (p.sort === "title") rows.sort((a, b) => fold(a.title).localeCompare(fold(b.title)));
        if (p.sort === "newest" || p.sort === "oldest") rows.sort((a, b) =>
          (a.time - b.time) * (p.sort === "newest" ? -1 : 1));
        const end = p.offset + p.limit;
        return { rev: sim.queueRev, total: rows.length, count: items.length,
          ...(p.labels ? { groups: [...new Set(items.map(it => labelOf(it.id).group).filter(Boolean))] } : {}),
          items: rows.slice(p.offset, end), has_more: end < rows.length };
      }

      if (type.startsWith("diary.")) return diaryCall(type.slice(6), p);
      if (type === "history.list") {
        const lim = Math.min(50, Math.max(1, Number(p.limit) || 20));
        return { enabled: true, items: sim.history.slice(0, lim).map(function (x) { return Object.assign({}, x); }) };
      }

      if (type === "history.resume") {
        const entry = sim.history.find(function (x) { return x.id === p.id; });
        if (!entry) throw { code: "NOT_FOUND", message: "未找到该观看记录" };
        await delay(180);
        const item = sim.queue.find(function (x) { return x.id === entry.item_id; }) || {
          id: entry.item_id || entry.id,
          kind: entry.kind || "file",
          title: entry.title,
          source_hint: entry.host || entry.source_hint || "",
          dur: entry.dur || 600,
          start_pos: entry.done ? 0 : (entry.pos || 0),
        };
        sim.currentId = item.id;
        if (sim.room.active) sim.room.following = false;
        loadItemIntoPlayback(item, entry.done ? 0 : (entry.pos || 0));
        pushPlayback();
        if (sim.room.active) pushRoom();
        return { status: "loaded", item_id: item.id, driver: "mpv" };
      }

      if (type === "history.remove") {
        sim.history = sim.history.filter(function (x) { return x.id !== p.id; });
        const out = { enabled: true, items: sim.history.slice() };
        emit("history.updated", out);
        return { items: out.items };
      }

      if (type === "history.clear") {
        sim.history = [];
        const out = { enabled: true, items: [] };
        emit("history.updated", out);
        return { items: [] };
      }

      if (type === "queue.add") {
        const rawItems = Array.isArray(p.items) ? p.items : [];
        const ids = [];
        for (let k = 0; k < rawItems.length; k += 1) {
          const raw = rawItems[k];
          const input = String(raw.input || "").trim();
          const isUrl = /^https?:\/\//i.test(input);
          if (isUrl && input.length > 2000) {
            throw { code: "INVALID_MEDIA", message: "网址超过 2000 字符上限", index: k };
          }
          seq += 1;
          const id = "it_" + seq;
          const item = isUrl
            ? {
                id: id,
                kind: "url",
                uri: input,
                title: raw.title || (hostOf(input) + " 视频 #" + seq),
                source_hint: hostOf(input).includes("bilibili") ? "bilibili" : hostOf(input).includes("youtu") ? "youtube" : "",
                dur: 720,
                start_pos: Number(raw.start_pos) || 0,
              }
            : {
                id: id,
                kind: "file",
                name: raw.title || input.split(/[\\/]/).pop() || ("视频_" + seq + ".mkv"),
                title: raw.title || input.split(/[\\/]/).pop() || ("视频_" + seq + ".mkv"),
                dur: 1800,
                start_pos: Number(raw.start_pos) || 0,
              };
          sim.queue.push(item);
          ids.push(id);
        }
        sim.queueRev += 1;
        pushQueue();
        return { ids: ids, deduped: [], total: sim.queue.length, rev: sim.queueRev };
      }

      if (type === "queue.play_next") {
        const at = sim.queue.findIndex(x => x.id === sim.currentId);
        const from = sim.queue.findIndex(x => x.id === p.id);
        if (sim.currentId !== p.current_id || from < 0 || from === at || from === at + 1) throw Error("请重新选择影片");
        return request("queue.move", { id: p.id, to: from < at ? at : at + 1 });
      }
      if (type === "queue.tidy") {
        const stale = { code: "STALE_QUEUE", message: "片单已变化，请重新整理" };
        if (p.op === "undo") {
          const saved = sim.tidyUndo;
          if (!saved || saved.undo !== p.undo || saved.rev !== sim.queueRev) throw stale;
          sim.queue = saved.queue;
          sim.trash = saved.trash;
          sim.tidyUndo = null;
          sim.queueRev++;
          pushQueue(); pushTrash();
          return { rev: sim.queueRev, count: saved.count };
        }
        const buckets = new Map();
        for (const x of sim.queue) {
          const key = x.uri || x.name || x.id;
          if (!buckets.has(key)) buckets.set(key, []);
          buckets.get(key).push(x);
        }
        const groups = [...buckets.values()].filter(rows => rows.length > 1);
        const duplicates = groups.flatMap(rows => {
          const keep = rows.find(x => x.id === sim.currentId) || rows[0];
          return rows.filter(x => x !== keep);
        });
        const played = sim.queue.filter(x => x.played && x.id !== sim.currentId);
        const token = sim.queueRev + "-" + sim.currentId;
        if (p.op === "preview") return { token, played: played.length, duplicates: duplicates.length, groups: groups.length };
        const batch = p.mode === "played" ? played : duplicates;
        if (token !== p.token || !batch.length) throw stale;
        const undo = "tidy-" + (++seq), count = batch.length;
        sim.tidyUndo = { undo, count, queue: sim.queue.slice(), trash: sim.trash.slice(), rev: ++sim.queueRev };
        sim.queue = sim.queue.filter((x, i) => {
          if (!batch.includes(x)) return true;
          sim.trash.unshift({ ...x, id: "tr_" + (++seq), orig_id: x.id, orig_index: i, deleted_at: Math.floor(Date.now() / 1000) });
          return false;
        });
        pushQueue(); pushTrash();
        return { rev: sim.queueRev, undo, count };
      }
      if (type === "queue.move") {
        const idx = sim.queue.findIndex(function (x) { return String(x.id) === String(p.id); });
        if (idx < 0) throw { code: "BAD_REQUEST", message: "待播列表里没有这一项" };
        const moved = sim.queue.splice(idx, 1)[0];
        const to = Math.max(0, Math.min(sim.queue.length, Number(p.to) || 0));
        sim.queue.splice(to, 0, moved);
        sim.queueRev += 1;
        pushQueue();
        return { rev: sim.queueRev };
      }

      if (type === "queue.remove") {
        const idx = sim.queue.findIndex(function (x) { return String(x.id) === String(p.id); });
        let trashId = p.id;
        if (idx >= 0) {
          const removed = sim.queue.splice(idx, 1)[0];
          trashId = "tr_" + (++seq);
          sim.trash.unshift(Object.assign({}, removed, { id: trashId, orig_id: removed.id, orig_index: idx, deleted_at: Math.floor(Date.now() / 1000) }));
          pushTrash();
        }
        if (idx >= 0 && sim.currentId === p.id) {
          sim.currentId = null;
          stopRemoved(p.id);
        }
        sim.queueRev += 1;
        pushQueue();
        return { rev: sim.queueRev, trash_id: trashId };
      }

      if (type === "trash.list") {
        const off = Math.max(0, Number(p.offset) || 0);
        const lim = Math.min(50, Math.max(1, Number(p.limit) || 50));
        return {
          items: sim.trash.slice(off, off + lim).map(function (x) { return Object.assign({}, x); }),
          total: sim.trash.length,
        };
      }
      if (type === "trash.restore") {
        const idx = sim.trash.findIndex(function (x) { return String(x.id) === String(p.id); });
        if (idx < 0) throw { code: "NOT_FOUND", message: "回收站里没有该条目" };
        const entry = sim.trash.splice(idx, 1)[0];
        const restored = Object.assign({}, entry, { id: entry.orig_id || ("it_" + (++seq)) });
        delete restored.orig_id;
        delete restored.deleted_at;
        sim.queue.splice(entry.orig_index ?? sim.queue.length, 0, restored);
        delete restored.orig_index;
        sim.queueRev += 1;
        pushQueue();
        pushTrash();
        return { item_id: restored.id, rev: sim.queueRev };
      }
      if (type === "trash.purge") {
        sim.trash = sim.trash.filter(function (x) { return String(x.id) !== String(p.id); });
        pushTrash();
        return { total: sim.trash.length };
      }
      if (type === "trash.clear") {
        sim.trash = [];
        pushTrash();
        return { total: 0 };
      }

      if (type === "queue.clear") {
        stopRemoved(sim.currentId);
        sim.queue = [];
        sim.currentId = null;
        sim.queueRev += 1;
        pushQueue();
        return { rev: sim.queueRev };
      }

      if (type === "open") {
        const input = String(p.input || "").trim();
        const isUrl = /^https?:\/\//i.test(input);
        if (isUrl) {
          const host = hostOf(input);
          const confirmedHost = p.trust_once ? (p.trust_host || host) : "";
          if (!isTrustedHost(input) && confirmedHost !== host) {
            throw {
              code: "UNTRUSTED_DOMAIN",
              host: host,
              message: "网站 " + host + " 不在信任列表里，需要你确认后再播放",
            };
          }
          if (input.includes("fail")) {
            await delay(250);
            throw { code: "LOAD_FAILED", message: "模拟加载失败：无法解析该视频地址" };
          }
        }
        await delay(260);
        seq += 1;
        const item = isUrl
          ? {
              id: "it_" + seq,
              kind: "url",
              uri: input,
              title: p.title || ("在线视频 · " + hostOf(input)),
              source_hint: hostOf(input).includes("bilibili") ? "bilibili" : hostOf(input).includes("youtu") ? "youtube" : "",
              dur: 780,
              start_pos: Number(p.start_pos) || 0,
            }
          : {
              id: "it_" + seq,
              kind: "file",
              name: p.title || input.split(/[\\/]/).pop(),
              title: p.title || input.split(/[\\/]/).pop(),
              dur: 1620,
              start_pos: Number(p.start_pos) || 0,
            };
        item.played = true;
        if (p.add_to_queue !== false) {
          sim.queue.unshift(item);
          sim.queueRev += 1;
        }
        sim.currentId = item.id;
        if (sim.room.active) sim.room.following = false;
        loadItemIntoPlayback(item, Number(p.start_pos) || 0);
        pushQueue();
        pushPlayback();
        if (sim.room.active) pushRoom();
        return { status: "loaded", item_id: item.id, driver: "mpv" };
      }

      if (type === "queue.select") {
        const item = sim.queue.find(function (x) { return x.id === p.id; });
        if (!item) throw { code: "BAD_REQUEST", message: "待播列表里没有这一项" };
        if (item.kind === "url") {
          const host = hostOf(item.uri);
          const confirmedHost = p.trust_once ? (p.trust_host || host) : "";
          if (!isTrustedHost(item.uri) && confirmedHost !== host) {
            throw {
              code: "UNTRUSTED_DOMAIN",
              host: host,
              message: "网站 " + host + " 不在信任列表里，需要你确认后再播放",
            };
          }
        }
        await delay(220);
        item.played = true;
        sim.currentId = item.id;
        if (sim.room.active) sim.room.following = false;
        loadItemIntoPlayback(item);
        pushQueue();
        pushPlayback();
        if (sim.room.active) pushRoom();
        return { status: "loaded", item_id: item.id, driver: "mpv" };
      }

      // 直播：没有时长，不能跳，回到最新就是把同一路重开一次
      if (sim.playback.live && (type === "control.seek" || type === "control.rate" || type === "control.boost" && p.rate != null))
        throw { code: "LIVE_STREAM", message: "直播不支持跳转和倍速，请使用回到最新" };
      if (type === "control.live_edge") {
        if (!sim.playback.live) throw { code: "NOT_LIVE", message: "当前播放的不是直播" };
        if (sim.room.active && sim.room.following && sim.playback.paused) throw { code: "LIVE_PAUSED", message: "房间已暂停，继续播放后会回到最新" };
        const old = sim.playback;
        sim.playback = Object.assign({}, old, { loaded: false, loading: true, live: false, ready: false, ended: false });
        pushPlayback();
        setTimeout(function () {
          sim.playback = Object.assign({}, old, { entry: ++mediaSeq, pos: 4, paused: false, ended: false, ready: true });
          pushPlayback();
        }, 700);
        return { status: "loaded" };
      }
      if (type.startsWith("sleep.")) {
        const now = sim.sleep, set = function (next) { sim.sleep = Object.assign({ active: false, mode: null, entry: null, seconds: 0, remaining_seconds: null, fade_seconds: 0, fading: false }, next, { rev: now.rev + 1 }); emit("sleep.updated", Object.assign({}, sim.sleep)); };
        if (p.rev !== undefined && p.rev !== now.rev) throw { code: "STALE_TIMER", message: "定时设置已变化，请刷新后重试" };
        if (type === "sleep.cancel" && now.active) set({});
        if (type === "sleep.set" && p.mode === "episode") {
          if (p.entry !== sim.playback.entry) throw { code: "STALE_MEDIA", message: "影片已切换或尚未就绪" };
          set({ active: true, mode: "episode", entry: p.entry });
        } else if (type === "sleep.set") set({ active: true, mode: "countdown", seconds: p.seconds, remaining_seconds: p.seconds, fade_seconds: p.fade_seconds });
        return Object.assign({}, sim.sleep);
      }
      if (type === "control.audio_tracks" || type === "control.audio_track") {
        if (!sim.playback.loaded) throw { code: "PLAYER_UNAVAILABLE", message: "还没有正在播放的影片" };
        if (type === "control.audio_track") {
          if (p.entry !== sim.playback.entry) throw { code: "STALE_MEDIA", message: "影片已切换或尚未就绪" };
          sim.voice = p.id;
        }
        return { entry: sim.playback.entry, tracks: [["jpn", "flac"], ["chi", "aac"], ...(sim.dub === sim.playback.entry ? [["", "mp3"]] : [])].map(function (t, i) { return { id: i + 1, selected: sim.voice === i + 1, language: t[0], codec: t[1] }; }) };
      }
      if (type === "window.open_audio") { sim.dub = sim.playback.entry; sim.voice = 3; return { audio: true }; }
      if (type === "control.loudness") {
        if (p.entry !== sim.playback.entry) throw { code: "STALE_MEDIA", message: "影片已切换或尚未就绪" };
        if ("enabled" in p) sim.loud = p.enabled;
        return { entry: p.entry, enabled: Boolean(sim.loud) };
      }
      if (type === "control.screenshot") return { ...(p.clipboard ? { clipboard: true } : {}), ...(!p.clipboard || p.save ? { filename: "Yiqikan-20261228-213000-0123456789ab.png" } : {}) };
      if (type === "control.next_episode") {
        if (p.entry !== sim.playback.entry) throw { code: "STALE_MEDIA", message: "请在个人播放本机影片时重新查询下一集" };
        if (!p.token) return sim.nextTitle ? { entry: p.entry, available: true, title: sim.nextTitle, episode: 6, token: "e".repeat(32) } : { entry: p.entry, available: false };
        loadItemIntoPlayback({ id: null, title: sim.nextTitle, kind: "file", dur: 1440 }, 0);
        sim.nextTitle = "";
        pushPlayback();
        return { status: "loaded", item_id: null, driver: "mpv" };
      }
      if (type === "control.subtitles" || type === "control.subtitle" || type === "control.secondary_subtitle") {
        const c = sim.captions;
        if (type === "control.secondary_subtitle") {
          if (sim.danmakuOn) throw { code: "SUBTITLE_BUSY", message: "弹幕正在使用字幕轨，请先停用弹幕再设置第二字幕" };
          c.second = p.id;
        } else if (type === "control.subtitle") {
          if (p.entry !== sim.playback.entry) throw { code: "STALE_MEDIA", message: "影片已切换或尚未就绪" };
          if ("id" in p) Object.assign(c, { id: p.id, delay: 0, visible: true });
          else if ("visible" in p) c.visible = p.visible;
          else c.delay = p.reset ? 0 : Number(("step" in p ? c.delay + p.step : p.delay).toFixed(3));
        }
        const can_delay = !sim.engine || sim.engine === "mpv" || (sim.engine === "vlc" && c.visible);
        return { entry: sim.playback.entry, visible: c.visible, can_delay, delay: c.delay, secondary_id: c.second ?? null, secondary_blocked: Boolean(sim.danmakuOn), tracks: [["chi", "ass"], ["jpn", "subrip"]].map(function (t, i) {
          return { id: i + 1, selected: c.id === i + 1, secondary: c.second === i + 1, language: t[0], codec: t[1], external: false }; }) };
      }
      if (type.startsWith("bookmark.")) {
        const pb = sim.playback, entry = pb.entry;
        if (p.entry !== entry) throw { code: "STALE_MEDIA", message: "影片已切换或尚未就绪" };
        if (pb.live) throw { code: "LIVE_STREAM", message: "直播没有固定时间轴，不能加书签" };
        const all = sim.marks[pb.item_id] = sim.marks[pb.item_id] || [], page = function () { return { entry: entry, items: all.map(function (m) { return Object.assign({}, m); }), limit: 80 }; };
        const at = all.findIndex(function (m) { return m.id === p.id; });
        if (type === "bookmark.list") return page();
        if (type === "bookmark.add") {
          if (all.length >= 80) throw { code: "BOOKMARK_FULL", message: "这部影片的书签已满，请先删掉几个" };
          const item = { id: "bm_" + ++sim.markSeq, pos: Number((p.pos == null ? pb.pos : p.pos).toFixed(3)), note: p.note || "", highlight: Boolean(p.highlight) };
          if ("end_pos" in p) {
            if (!(Number.isFinite(p.end_pos) && item.pos >= 0 && p.end_pos - item.pos >= .1 - 1e-8 && p.end_pos <= pb.dur))
              throw Error("请检查片段起止时间");
            item.end_pos = Number(p.end_pos.toFixed(3));
          }
          all.push(item);
          all.sort(function (a, b) { return a.pos - b.pos; });
          emit("bookmark.updated", { entry: entry });
          return { entry: entry, item: Object.assign({}, item) };
        }
        if (type === "bookmark.export") return { entry: entry, filename: "Yiqikan.md", markdown: "# 一起看 · 观影票根\n\n**影片** " + (pb.kind === "url" ? "在线影片" : "本机影片") + "\n\n## 书签（" + all.length + "）\n\n" +
          all.map(function (m, i) { return "- " + new Date(m.pos * 1000).toISOString().slice(11, 23) + " · " + (m.highlight ? "高能 " : "书签 ") + String(i + 1).padStart(2, "0") + (p.include_notes && m.note ? " · " + m.note.replace(/([\\*_])/g, "\\$1") : "") + "\n"; }).join("") };
        if (at < 0) throw { code: "BOOKMARK_NOT_FOUND", message: "这个书签已不在了" };
        if (type === "bookmark.remove") {
          all.splice(at, 1);
          emit("bookmark.updated", { entry: entry });
          return page();
        }
        if (type === "bookmark.jump") {
          const loop = !!(p.loop && !(sim.room.active && sim.room.following) && all[at].end_pos != null);
          pb.pos = all[at].pos;
          if (loop) (sim.tune ||= DEFAULTS()).loop = { a: pb.pos, b: all[at].end_pos };
          if (sim.room.active && sim.room.following) { sim.room.following = false; pushRoom(); }
          pushPlayback();
          return { entry: entry, pos: pb.pos, ...(p.loop ? { loop } : {}), ...(loop ? { end_pos: all[at].end_pos } : {}) };
        }
      }
      if ((type === "control.toggle_pause" || type === "control.play" && p.scope !== "room") && sim.playback.ended) { endEnding(); Object.assign(sim.playback, { ended: false, paused: false, pos: 0 }); pushPlayback(); return { paused: false }; }
      if (type === "control.auto_next") {
        const n = sim.playback.ending_next;
        if (!n || p.entry !== sim.playback.entry) throw { code: "STALE_MEDIA", message: "倒计时已经结束" };
        endEnding();
        if (p.op === "cancel") { pushPlayback(); return { cancelled: true }; }
        return request("queue.select", { id: n.id });
      }
      if (type === "control.audio_devices") {
        const list = sim.speakers ||= [["auto", "跟随系统"], ["d1", "扬声器（High Definition Audio Device）"], ["d2", "耳机（USB DAC）"]];
        if (p.name !== undefined) {
          if (!list.some(([n]) => n === p.name)) throw { code: "AUDIO_DEVICE_GONE", message: "这个设备已经拔掉了" };
          sim.speaker = p.name;
          if (sim.playback.audio_stalled) { sim.playback.audio_stalled = false; pushPlayback(); }
        }
        const current = sim.speaker || "auto";
        return { devices: list.map(([name, label]) => ({ name, label, current: name === current })), current };
      }
      if (type === "control.toggle_pause") {
        sim.playback.paused = !sim.playback.paused;
        if (sim.room.active && sim.room.following) { sim.room.room_paused = sim.playback.paused; tickRoom(); pushRoom(); }
        pushPlayback();
        return { paused: sim.playback.paused };
      }
      if (type === "control.pause" || type === "control.play") {
        sim.playback.paused = type === "control.pause";
        if (p.scope === "room" && sim.room.active) { sim.room.room_paused = sim.playback.paused; tickRoom(); pushRoom(); }
        pushPlayback();
        return { paused: sim.playback.paused };
      }
      if (type === "control.seek") {
        endChase();
        if (p.scope === "room") sim.room.room_ended = null;
        sim.undo = { undo_id: "u" + (sim.undoSeq = (sim.undoSeq || 0) + 1), from: sim.playback.pos, until: Date.now() + 10000, scope: (p.scope || (sim.room.active && sim.room.following ? "room" : "personal")) === "room" && sim.room.active ? "room" : "personal" };
        const dur = sim.playback.dur || 600;
        const scope = p.scope || (sim.room.active && sim.room.following ? "room" : "personal");
        if (scope === "room" && sim.room.active) {
          const canControl = sim.room.control_mode !== "host" || !!sim.room.is_host || !!sim.room.hosting;
          if (!canControl) throw { code: "FORBIDDEN", message: "仅房主可控制房间进度" };
          const base = p.mode === "relative" ? sim.room.room_pos : 0;
          const nextRoomPos = Math.max(0, Math.min(dur, base + (Number(p.pos) || 0)));
          sim.room.count = null;
          sim.room.room_pos = nextRoomPos;
          if (sim.room.following) sim.playback.pos = nextRoomPos;
          pushPlayback();
          pushRoom();
          return { pos: nextRoomPos };
        }
        const target = (p.mode === "relative" ? sim.playback.pos : 0) + (Number(p.pos) || 0);
        const pos = Math.max(0, Math.min(dur, target));
        sim.playback.pos = pos;
        if (sim.room.active && sim.room.following && scope === "personal") {
          sim.room.following = false;
        }
        if (sim.room.active && !sim.room.following) pushRoom();
        pushPlayback();
        return { pos: pos };
      }
      if (type === "control.qualities") {
        return { entry: 1, tracks: [1080, 720, 480].map(height =>
          ({ height, id: height, selected: height === (sim.playback.height || 1080) })) };
      }
      if (type === "control.quality" || type === "control.volume" || type === "control.brightness" || type === "control.mute") {
        if (type === "control.mute") sim.playback.muted = p.muted;
        else if (type === "control.quality") sim.playback.height = p.id;
        else sim.playback[type.slice(8)] = p.value;
        if (type === "control.volume" && sim.tune?.restore) delete sim.tune.restore.volume;
        if (type === "control.brightness" && sim.tune) Object.assign(sim.tune.view.tuning, { brightness: p.value, mood: "custom" });
        if (type === "control.volume" && p.value > 0) sim.playback.muted = false;
        pushPlayback();
        return {};
      }
      if (type === "plugin.call" && p.plugin_id === "danmaku" && p.action === "settings") {
        const plugin = sim.plugins.find(x => x.plugin_id === "danmaku");
        plugin.ui = { settings: { ...plugin.ui?.settings, ...p.args } };
        return plugin.ui;
      }
      if (type === "control.rate") {
        if (sim.room.chase) { endChase(); pushRoom(); }
        const scope = p.scope || "personal";
        if (scope === "room" && sim.room.active) {
          const canControl = sim.room.control_mode !== "host" || !!sim.room.is_host || !!sim.room.hosting;
          if (!canControl) throw { code: "FORBIDDEN", message: "仅房主可调节房间倍速" };
          const rRate = Math.max(0.25, Math.min(2, Number(p.rate) || 1));
          sim.room.room_rate = rRate;
          if (sim.room.following) sim.playback.rate = rRate;
          pushPlayback();
          pushRoom();
          return { rate: rRate, scope: "room" };
        }
        sim.playback.rate = Math.max(0.25, Math.min(4, Number(p.rate) || 1));
        pushPlayback();
        return { rate: sim.playback.rate, scope: "personal" };
      }
      if (type === "control.boost") {
        if (p.rate == null) {
          if (sim.heldRate != null) {
            sim.playback.rate = sim.heldRate;
            sim.heldRate = null;
            pushPlayback();
            if (sim.room.active) pushRoom();
          }
          return { boost: false };
        }
        if (sim.heldRate == null) sim.heldRate = sim.playback.rate;
        sim.playback.rate = Math.max(0.25, Math.min(4, Number(p.rate) || 1));
        // Like the real room: holding leaves the shared clock until you go back.
        if (sameAsRoom() && sim.room.following) { endChase(); sim.room.following = false; }
        pushPlayback();
        if (sim.room.active) pushRoom();
        return { boost: true };
      }
      if (type === "control.sub_visibility") {
        sim.playback.sub_visible = Boolean(p.visible);
        pushPlayback();
        return { visible: sim.playback.sub_visible };
      }

      if (type === "plugin.toggle") {
        const target = sim.plugins.find(function (x) { return x.plugin_id === p.plugin_id; });
        if (!target) throw { code: "PLUGIN_NOT_FOUND", message: "未找到该插件" };
        target.enabled = Boolean(p.enabled);
        if (p.plugin_id === "sync" && !target.enabled) {
          sim.room.active = false;
          sim.room.waiting = false;
          sim.room.following = false;
          sim.room.members = [];
          sim.room.playlist = [];
        }
        emit("state.snapshot", makeSnapshot());
        return { plugins: makeSnapshot().plugins };
      }

      if (type === "plugin.call" && p.plugin_id === "sync") {
        const act = p.action;
        const a = p.args || {};
        if (act === "room.create") {
          sim.room.active = true;
          sim.room.me = a.name || "我";
          sim.room.name = a.room || "周五放映室";
          sim.room.transport = a.mode || "lan";
          sim.room.hosting = a.mode !== "server";
          sim.room.is_host = true;
          sim.room.owner = sim.room.me;
          sim.room.control_mode = "free";
          sim.room.room_rate = 1.0;
          sim.room.trash = [];
          sim.room.mapping = a.mode === "map" ? {
            local: (a.address || "127.0.0.1") + ":" + a.local_port, process: "演示进程", pid: "演示"
          } : null;
          sim.room.invite = sim.room.mapping && !a.external ? "" :
            "YQK4-" + sim.room.transport + " " + (a.external || "192.168.1.24:8999") + " DEMO 演示邀请";
          sim.room.ready = true;
          sim.room.missing_file = "";
          sim.room.members = [
            { name: sim.room.me, me: true, ready: true, private_viewing: false, lag: 0 },
          ];
          sim.room.chat = [{ kind: "sys", text: "房间已创建，等待朋友粘贴邀请加入。" }];
          ++roomSeq;
          if (a.share_current && sim.playback.loaded && a.share_entry === sim.playback.entry) {
            const cur = sim.queue.find(function (x) { return x.id === sim.currentId; }) || {
              id: "rm_1", kind: sim.playback.kind || "file", title: sim.playback.title, dur: sim.playback.dur,
            };
            const shared = Object.assign({}, cur, { id: "rm_" + (++seq), by: sim.room.me });
            sim.room.playlist = [shared];
            sim.room.current_id = shared.id;
            sim.room.room_item = shared;
            sim.room.room_pos = sim.playback.pos;
            sim.room.following = true;
          } else {
            sim.room.playlist = [];
            sim.room.current_id = null;
            sim.room.room_item = null;
            sim.room.following = false;
          }
          // 演示：2.5 秒后模拟一位朋友自动加入
          setTimeout(function () {
            if (!sim.room.active || !sim.room.invite || sim.room.members.length > 1) return;
            sim.room.members.push({ name: "阿屿", me: false, ready: true, private_viewing: false, lag: 0.1 });
            emit("plugin.event", { plugin_id: "sync", name: "room.members", data: { members: makeRoomPayload().members } });
            emit("plugin.event", { plugin_id: "sync", name: "room.chat", data: { from: "阿屿", time: "刚刚", text: "我进来啦，准备好随时开播！" } });
            emit("ui.toast", { level: "ok", text: "阿屿 加入了房间" });
          }, 2500);
          return makeRoomPayload();
        }
        if (act === "room.set_external") {
          if (!/^[^\s/]+:\d+$/.test(a.external || "")) throw new Error("请填写 TCP 地址和端口");
          sim.room.invite = "YQK4-map " + a.external + " DEMO 演示邀请";
          return { invitation: sim.room.invite };
        }
        if (act === "room.join") {
          ++roomSeq;
          sim.room.mapping = null;
          sim.room.hosting = false;
          sim.room.is_host = false;
          sim.room.owner = "阿屿";
          sim.room.control_mode = "free";
          sim.room.room_rate = 1.0;
          sim.room.trash = [];
          sim.room.transport = a.invite?.startsWith("YQK4-relay ") ? "relay" : "";
          sim.room.active = true;
          sim.room.me = a.name || "我";
          sim.room.name = "朋友的放映室";
          sim.room.invite = a.invite || "";
          sim.room.ready = false;
          sim.room.waiting = true;
          sim.room.following = false;
          sim.room.missing_file = "";
          const shared = Object.assign({}, SAMPLE_ITEMS[0], { id: "rm_join_1", by: "阿屿" });
          sim.room.playlist = [shared];
          sim.room.current_id = shared.id;
          sim.room.room_item = shared;
          sim.room.room_pos = 24;
          sim.room.members = [
            { name: "阿屿", me: false, ready: true, private_viewing: false, lag: 0 },
            { name: sim.room.me, me: true, ready: true, private_viewing: false, lag: 0.05 },
          ];
          sim.room.chat = [{ from: "阿屿", time: "刚刚", text: "来啦！我这边准备好了。" }];
          shared.played = true;
          return makeRoomPayload();
        }
        if (act === "room.leave") {
          sim.room.count = null;
          if (sim.playback.shield) { protect(false); pushPlayback(); }
          endChase();
          sim.room.mapping = null;
          sim.room.hosting = false;
          sim.room.transport = "";
          sim.room.invite = "";
          sim.room.active = false;
          sim.room.waiting = false;
          sim.room.following = false;
          sim.room.members = [];
          sim.room.playlist = [];
          sim.room.missing_file = "";
          // 刻意验证：个人片单 sim.queue 完整不动！
          return { active: false };
        }
        if (act === "room.ready") {
          sim.room.ready = Boolean(a.ready);
          pushRoom();
          return { ready: sim.room.ready };
        }
        if (act === "room.osd_chat") {
          sim.room.osd_chat = Boolean(a.enabled);
          return { osd_chat: sim.room.osd_chat };
        }
        if (act === "room.act") {
          const back = Object.assign({ from: sim.room.me, room_session: a.room_session }, a);
          setTimeout(function () { emit("plugin.event", { plugin_id: "sync", name: "room.act", data: back }); }, 20);
          return { sent: true };
        }
        if (act === "room.countdown") {
          const r = sim.room, state = makeRoomPayload();
          if (!state.countdown_available || !state.can_control || !r.active || a.room_session !== state.room_session ||
              a.room_item_id !== String(r.current_id)) throw Error("房间已改变");
          if (a.op === "cancel" && r.count && r.count.row.id === a.id) r.count = null;
          else if (a.op === "start" && !r.count && !r.rest && r.room_paused && r.following) {
            const row = {id:String(++capsuleId), by:r.me, total_ms:3000};
            const round = r.count = {item:r.current_id, row, until:Date.now() + 3000};
            setTimeout(() => {
              if (sim.room !== r || r.count !== round || !r.active || !r.room_paused ||
                  r.current_id !== round.item || state.room_session !== makeRoomPayload().room_session) return;
              r.room_paused = false;
              tickRoom();
              if (r.following) { sim.playback.paused = false; pushPlayback(); }
              pushRoom();
            }, 3000);
          } else throw Error("倒数已改变");
          pushRoom();
          return {sent:true};
        }
        if (act === "room.intermission") {
          const r = sim.room;
          if (sim.party === false || !r.active || a.room_session !== makeRoomPayload().room_session ||
              a.room_item_id !== String(r.current_id)) throw Error("房间影片已切换");
          if (a.op === "back" && r.rest && r.rest.row.by === r.me && r.rest.row.id === a.id) ring(r, r.rest);
          else if (a.op === "start" && !r.rest && [2,5,10].includes(a.minutes)) {
            const total_ms = a.minutes * 60000;
            const row = { id:(++capsuleId).toString(16).padStart(16,"0"), by:r.me, kind:a.kind, total_ms };
            const rest = r.rest = {item:r.current_id, row, until:Date.now() + total_ms};
            if (makeRoomPayload().can_control) {
              r.room_paused = true;
              if (r.following) { sim.playback.paused = true; pushPlayback(); }
              tickRoom();
            }
            setTimeout(() => ring(r, rest), total_ms);
            pushRoom();
          } else throw Error("休息状态已改变");
          return {sent:true};
        }
        if (act === "room.bingo") {
          const r = sim.room, b = r.bingoItem === r.current_id && r.bingo;
          if (sim.party === false || !r.active || a.room_session !== makeRoomPayload().room_session ||
              a.room_item_id !== String(r.current_id)) throw Error("房间影片已切换");
          if (a.op === "start" && !b) {
            r.bingoItem = r.current_id;
            r.bingo = { id:(++capsuleId).toString(16).padStart(16,"0"), by:r.me, theme:a.theme, cells:a.cells,
              players:r.members.map(m => ({ name:m.name, mask:0, lines:0 })) };
          } else if (!b || a.id !== b.id) throw Error("这一局已经结束");
          else if (a.op === "mark") {
            const p = b.players.find(p=>p.name === r.me);
            p.mask ^= 1 << a.index;
            p.lines = [7,56,448,73,146,292,273,84].filter(n=>(p.mask & n)===n).length;
          } else if (a.op === "stop" && (b.by === r.me || r.is_host)) r.bingo = null;
          pushRoom();
          return {sent:true};
        }
        if (act === "room.spoiler") {
          if (!mockSpoilers() || sim.spoiler === false || a.room_session !== makeRoomPayload().room_session ||
              a.room_item_id !== String(sim.room.current_id)) throw Error("房间影片已切换");
          const visible = ({text,...row}) => row.opened ? {...row,text} : row;
          if (a.op === "list") return { items:Array.from(sealed.values(), visible) };
          if (a.op === "open" && sealed.has(a.id)) return reveal(sealed.get(a.id));
          if (a.op !== "send" || !sim.room.following || !a.text || /https?:|[<>]/i.test(a.text)) throw Error("请在同看时发送纯文字");
          if (sealed.size >= 30) {
            const done = [...sealed.values()].find(x=>x.opened);
            if (!done) throw Error("已有 30 条待拆胶囊");
            sealed.delete(done.id);
          }
          const at = a.end ? null : a.at ?? (sim.playback.pos - sim.offset + a.after);
          const row = {id:(++capsuleId).toString(16).padStart(16,"0"), by:sim.room.me, ts:Date.now()/1000,
            room_session:a.room_session, room_item_id:a.room_item_id, at, opened:false, text:a.text};
          sealed.set(row.id, row);
          emit("plugin.event", {plugin_id:"sync", name:act, data:visible(row)});
          checkSeals();
          return {sent:true};
        }
        if (act === "room.dub") {
          if (sim.dub === false || !sim.room.following || a.room_item_id !== String(sim.room.current_id)) throw Error("请回到房间");
          const data = { ...a, by: sim.room.me };
          setTimeout(() => emit("plugin.event", { plugin_id: "sync", name: act, data }), 20);
          return { sent: true };
        }
        if (act === "room.auto_wait") {
          if (!sim.room.is_host && !sim.room.hosting) throw Error("仅房主可以设置");
          sim.room.auto_wait = { enabled: a.op === "resume" || a.enabled, waiting: [], remaining_ms: 0 };
          pushRoom();
          return {};
        }
        if (act === "room.pulse") {
          if (sim.pulse === false) throw { code: "UNSUPPORTED", message: "房间服务器还不支持" };
          if (!sim.room.following) throw { code: "NOT_FOLLOWING", message: "回到房间一起看的时候再发" };
          setTimeout(function () { beatFrom(sim.room.me, a.kind, a.strength); }, 20);
          return { sent: true };
        }
        if (act === "room.art_get") {
          const png = sim.wear?.[a.art];
          if (!png) throw { code: "NOT_FOUND", message: "这张形象已经不在了" };
          return { art: a.art, png: png };
        }
        if (act === "room.look") {
          sim.room.members.forEach(function (m) { if (m.me) m.look = a.look; });
          pushRoom();
          return { look: a.look };
        }
        if (act === "room.chat") {
          const msg = { from: sim.room.me || "我", time: "刚刚", text: String(a.text || "") };
          sim.room.chat.push(msg);
          emit("plugin.event", { plugin_id: "sync", name: "room.chat", data: msg });
          return { ok: true };
        }
        if (act === "room.add") {
          if (!sim.room.active || a.room_session !== makeRoomPayload().room_session) {
            throw new Error("房间已变更，请重新确认");
          }
          if (!/^https?:\/\/\S+$/i.test(a.input) || !URL.canParse(a.input) || a.input.length > 2000) {
            throw new Error("请输入有效的视频网址");
          }
          const title = hostOf(a.input);
          sim.room.playlist.push({ id: "rm_" + (++seq), by: sim.room.me, kind: "url",
            uri: a.input, title, played: false });
          pushRoom();
          return { label: title };
        }
        if (act === "room.share") {
          if (a.room_session !== makeRoomPayload().room_session ||
              ("entry" in a && a.entry !== sim.playback.entry)) throw new Error("请确认影片和房间后重新分享");
          const itemId = a.item_id || a.id;
          const src = sim.queue.find(function (x) { return String(x.id) === String(itemId); }) || {
            id: "it_cur",
            kind: sim.playback.kind || "url",
            title: sim.playback.title || "当前影片",
            source_hint: sim.playback.source_hint || "",
            dur: sim.playback.dur || 600,
          };
          const shared = Object.assign({}, src, { id: "rm_" + (++seq), by: sim.room.me, played: false });
          if (Number.isInteger(a.to)) {
            const idx = Math.max(0, Math.min(sim.room.playlist.length, a.to));
            sim.room.playlist.splice(idx, 0, shared);
          } else {
            sim.room.playlist.push(shared);
          }
          if (a.play_now) {
            sim.room.current_id = shared.id;
            sim.room.room_item = shared;
            sim.room.room_pos = sim.playback.pos;
            shared.played = true;
            sim.room.waiting = false;
            sim.room.following = true;
            loadItemIntoPlayback(shared, sim.room.room_pos);
            pushPlayback();
          }
          pushRoom();
          return makeRoomPayload();
        }
        if (act === "room.collect") {
          const found = sim.room.playlist.find(function (x) { return String(x.id) === String(a.id); });
          if (!found) throw { code: "BAD_REQUEST", message: "房间片单里没有这一项" };
          const copy = Object.assign({}, found, { id: "it_" + (++seq) });
          delete copy.by;
          delete copy.played;
          if (Number.isInteger(a.to)) {
            const idx = Math.max(0, Math.min(sim.queue.length, a.to));
            sim.queue.splice(idx, 0, copy);
          } else {
            sim.queue.push(copy);
          }
          sim.queueRev += 1;
          pushQueue();
          return { item_id: copy.id, rev: sim.queueRev };
        }
        if (act === "room.move") {
          const idx = sim.room.playlist.findIndex(function (x) { return String(x.id) === String(a.id); });
          if (idx < 0) throw { code: "BAD_REQUEST", message: "房间片单里没有这一项" };
          if ("after_current" in a) {
            const at = sim.room.playlist.findIndex(x => x.id === sim.room.current_id);
            if (sim.room.current_id !== a.after_current || idx === at || idx === at + 1) throw Error("请重新选择影片");
            a.to = idx < at ? at : at + 1;
          }
          const moved = sim.room.playlist.splice(idx, 1)[0];
          const to = Math.max(0, Math.min(sim.room.playlist.length, Number(a.to) || 0));
          sim.room.playlist.splice(to, 0, moved);
          pushRoom();
          return makeRoomPayload();
        }
        if (act === "room.control_mode") {
          if (!sim.room.is_host && !sim.room.hosting) throw { code: "FORBIDDEN", message: "只有房主可以切换控制模式" };
          sim.room.control_mode = a.mode === "host" ? "host" : "free";
          pushRoom();
          return makeRoomPayload();
        }
        if (act === "room.wait_sync") {
          sim.room.wait_sync = true;
          sim.playback.paused = true;
          pushPlayback();
          pushRoom();
          return makeRoomPayload();
        }
        if (act === "room.episode_candidate") return { pending: false, candidate: sim.offer && sim.room.missing_file ? copyOf(sim.offer) : null };
        if (act === "room.match_episode") {                                           // 票只能用一次
          const mine = sim.offer; sim.offer = null;
          if (!mine || a.token !== mine.token) { pushRoom(); throw { code: "STALE_MEDIA", message: "续配候选已失效，请重新选择" }; }
          return api.request("window.open_substitute", {});
        }
        if (act === "room.pause_wait") {
          sim.room.room_paused = true;
          if (sim.room.following) sim.playback.paused = true;
          pushPlayback();
          pushRoom();
          return makeRoomPayload();
        }
        if (act === "room.private") {
          if (!sim.room.active) {
            throw { code: "BAD_REQUEST", message: "当前未加入房间" };
          }
          sim.room.following = false;
          pushRoom();
          return makeRoomPayload();
        }
        if (act === "room.catchup" || act === "room.cancel_catchup") {
          if (act === "room.catchup" && (!a.id || a.id !== sim.room.current_id)) {
            throw { code: "BAD_REQUEST", message: "请确认房间当前影片" };
          }
          const c = previewChase();
          if (act === "room.cancel_catchup") endChase();
          else if (c && !c.active) {
            sim.room.chase = { restore: sim.playback.rate, rate: c.rate };
            sim.playback.rate = c.rate;
            sim.playback.paused = false;
          }
          pushPlayback();
          pushRoom();
          return makeRoomPayload();
        }
        if (act === "room.back") {
          if (!sim.room.room_item) {
            throw { code: "BAD_REQUEST", message: "房间目前还没有正在播放的影片，请先分享一部影片" };
          }
          sim.room.waiting = false;
          sim.room.following = true;
          const own = sameAsRoom() ? [sim.offset, sim.substitute] : [0, false];        // 回看的就是这一部，校准还算数
          loadItemIntoPlayback(sim.room.room_item, sim.room.room_pos + own[0]);
          [sim.offset, sim.substitute] = own;
          pushPlayback();
          pushRoom();
          return makeRoomPayload();
        }
        if (act === "room.next" && sim.lights?.pending) {
          const id = String(sim.lights.pending);
          sim.lights = idleLights();
          return request("plugin.call", { plugin_id: "sync", action: "room.select", args: { id } });
        }
        if (act === "room.select") {
          const found = sim.room.playlist.find(function (x) { return x.id === a.id; });
          if (!found) throw { code: "BAD_REQUEST", message: "房间片单里没有这一项" };
          found.played = true;
          sim.room.waiting = false;
          sim.room.current_id = found.id;
          sim.room.room_item = found;
          sim.room.following = true;
          if (sim.coop) {                                    // 真的房间里编号先到，时钟和画面晚一步：先还是上一部放完的样子，再停在新片开头等人按播放
            if (sim.room.room_ended != null) sim.room.room_ended = found.id;
            pushRoom();
            setTimeout(() => {
              if (sim.room.current_id !== found.id) return;
              Object.assign(sim.room, { room_ended: null, room_paused: true, room_pos: 0 }); tickRoom();
              loadItemIntoPlayback(found, 0); Object.assign(sim.playback, { paused: true, ready: false });
              pushPlayback(); pushRoom();
              setTimeout(() => { if (sim.room.current_id !== found.id) return; sim.playback.ready = true; pushPlayback(); }, 90);
            }, 90);
            return makeRoomPayload();
          }
          sim.room.room_pos = 0;
          tickRoom();
          loadItemIntoPlayback(found, 0);
          pushPlayback();
          pushRoom();
          return makeRoomPayload();
        }
        if (act === "room.remove") {
          const idx = sim.room.playlist.findIndex(function (x) { return String(x.id) === String(a.id); });
          let trashId = a.id;
          if (idx >= 0) {
            const removed = sim.room.playlist.splice(idx, 1)[0];
            trashId = "rtr_" + (++seq);
            sim.room.trash = sim.room.trash || [];
            sim.room.trash.unshift(Object.assign({}, removed, { id: trashId, orig_id: removed.id, orig_index: idx, deleted_at: Math.floor(Date.now() / 1000) }));
            pushRoomTrash();
          }
          if (idx >= 0 && sim.room.current_id === a.id) {
            sim.room.current_id = null;
            sim.room.room_item = null;
            sim.room.room_pos = 0;
            sim.room.room_paused = true;
            stopRemoved(a.id);
          }
          pushRoom();
          return Object.assign(makeRoomPayload(), { trash_id: trashId });
        }
        if (act === "room.trash_list") {
          const list = sim.room.trash || [];
          const off = Math.max(0, Number(a.offset) || 0);
          const lim = Math.min(50, Math.max(1, Number(a.limit) || 50));
          return {
            items: list.slice(off, off + lim).map(function (x) { return Object.assign({}, x); }),
            total: list.length,
          };
        }
        if (act === "room.trash_restore") {
          sim.room.trash = sim.room.trash || [];
          const idx = sim.room.trash.findIndex(function (x) { return String(x.id) === String(a.id); });
          if (idx < 0) throw { code: "NOT_FOUND", message: "房间回收站里没有该条目" };
          const entry = sim.room.trash.splice(idx, 1)[0];
          const restored = Object.assign({}, entry, { id: entry.orig_id || ("rm_" + (++seq)) });
          delete restored.orig_id;
          delete restored.deleted_at;
          sim.room.playlist.splice(entry.orig_index ?? sim.room.playlist.length, 0, restored);
          delete restored.orig_index;
          pushRoom();
          pushRoomTrash();
          return makeRoomPayload();
        }
        if (act === "room.trash_purge") {
          if (!sim.room.is_host && !sim.room.hosting) throw { code: "FORBIDDEN", message: "仅房主可永久删除房间回收站条目" };
          sim.room.trash = (sim.room.trash || []).filter(function (x) { return String(x.id) !== String(a.id); });
          pushRoom();
          pushRoomTrash();
          return { total: sim.room.trash.length };
        }
        if (act === "room.trash_clear") {
          if (!sim.room.is_host && !sim.room.hosting) throw { code: "FORBIDDEN", message: "仅房主可清空房间回收站" };
          sim.room.trash = [];
          pushRoom();
          pushRoomTrash();
          return { total: 0 };
        }
        if (act === "room.spotlight") {
          lightDo(a);
          return { submitted: true };
        }
        if (act === "room.coop") {
          if (!sim.coop) throw { code: "NO_COOP", message: "本房间不支持多人地图，请更新客户端和房间服务器" };
          const got = coopDo(a);
          if (got) return copyOf(got);
          setTimeout(pushRoom, 30);
          return { submitted: true };
        }
        if (act === "room.afterglow") {
          const got = glowDo(a);
          if (got) return copyOf(got);
          setTimeout(pushRoom, 30);
          return { submitted: true };
        }
        if (act === "room.chain") {
          const got = chainDo(a);
          if (got) return copyOf(got);
          setTimeout(pushRoom, 30);
          return { submitted: true };
        }
        if (act === "room.ballot") {
          const b = sim.ballot, it = b?.items.find(x => x.id === a.id);
          if (!b) throw { code: "NO_BALLOT", message: "这个房间还不能投票选片" };
          if (a.round !== b.round) throw { code: "STALE_BALLOT", message: "这一轮已经结束" };
          if (a.op === "start") sim.ballot = { phase: "open", round: "r" + (sim.rounds = (sim.rounds || 1) + 1), eligible: true, submitted: null, picked: null, banned: null, winner: null, items: [{ id: 1, url: "https://www.youtube.com/watch?v=7UJ4CFRGd-U", title: "线性代数访谈", by: null, votes: 1, banned: false }] };
          else if (a.op === "submit") { b.submitted = b.items.length + 1; b.items.push({ id: b.submitted, url: a.url, title: a.title || "", by: a.anonymous ? null : sim.room.me, votes: 0, banned: false }); }
          else if (a.op === "pick") { const old = b.items.find(x => x.id === b.picked); if (old) old.votes--; it.votes++; b.picked = a.id; }
          else if (a.op === "ban") { it.banned = true; it.votes = 0; b.banned = a.id; if (b.picked === a.id) b.picked = null; }
          else if (a.op === "reveal") { b.phase = "revealed"; b.items.forEach(x => { x.by = x.by || (x.id === b.submitted ? sim.room.me : "阿屿"); }); const top = b.items.filter(x => !x.banned && x.votes).sort((x, y) => y.votes - x.votes)[0]; b.winner = top ? top.id : null; b.round += "e"; }
          else if (a.op === "cancel") sim.ballot = { phase: "idle", round: b.round + "c", eligible: false, submitted: null, picked: null, banned: null, winner: null, items: [] };
          pushRoom();
          return { submitted: true };
        }
        if (act === "room.nitro") {
          const n = sim.nitro;
          if (!n) throw { code: "NO_NITRO", message: "这个房间还不支持默契加速" };
          if (a.round !== n.round) throw { code: "STALE_NITRO", message: "这一轮已经结束" };
          const was = !!n.mine;
          n.mine = a.held;
          n.count += Number(a.held) - Number(was);
          n.active = n.count >= n.needed;
          if (was !== a.held) pushRoom();
          return { submitted: true };
        }
        if (act === "room.diagnostics") return { v: 1, status: "connected", samples: 12, rtt_ms: 24.2, jitter_ms: 3.1, clock_offset_ms: 12, clock_age_ms: 400, buffering: false, stalls: 1, reconnects: 0, corrections: 3, seek_corrections: 1, rate_corrections: 2,
          advice_code: "normal", advice: "网络平稳，画面跟得上。", ...(a.export ? { text: "一起看连接诊断 v1\n状态：已连接\n往返：24 ms" } : {}) };
        if (act === "room.source_offset") {
          if (a.room_item_id !== String(sim.room.current_id)) throw { code: "STALE_ROOM", message: "房间放映内容已变更" };
          if (a.entry !== sim.playback.entry) throw { code: "STALE_MEDIA", message: "请先加载当前房间影片，再进行本机校准" };
          sim.offset = Number((a.reset ? 0 : a.calibrate ? sim.playback.pos - sim.room.room_pos : "step" in a ? sim.offset + a.step : a.offset).toFixed(3));
          sim.room.following = true;
          sim.playback.pos = Math.max(0, sim.room.room_pos + sim.offset);
          pushPlayback();
          pushRoom();
          return makeRoomPayload();
        }
        if (act === "room.rescan") {
          sim.room.missing_file = "";
          pushRoom();
          emit("ui.toast", { level: "ok", text: "模拟重新扫描完成，已找到房间影片" });
          return { ok: true };
        }
      }

      throw { code: "BAD_REQUEST", message: "模拟客户端不支持的请求：" + type };
    }

    function onEvent(handler) {
      listeners.add(handler);
      return function () { listeners.delete(handler); };
    }

    function escText(t) {
      return String(t == null ? "" : t)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }

    // 仅在预览模式下给 #video-slot 渲染一个克制的占位画面；正式宿主不注入此函数，#video-slot 保持空白给 mpv
    function renderPreviewCanvas(slotEl, uiState) {
      const pb = uiState.playback;
      if (api.hall && uiState.view !== "home") {
        slotEl.innerHTML = '<div style="height:100%;background:url(' + film().url + ') center/contain no-repeat #000"></div>';
        return;
      }
      if (uiState.view === "home") {
        slotEl.innerHTML = '<div style="height:100%;display:grid;place-content:center;text-align:center;background:linear-gradient(145deg,#1d2639,#44332e);color:#fff;font-size:13px">' +
          (pb.paused ? "已暂停" : "播放中 · " + escText(pb.rate) + "×") + '</div>';
        return;
      }
      const modeText = uiState.room.active
        ? (uiState.room.following ? "房间同看画面（真实运行由 mpv 嵌入此槽位）" : "私人预览画面（仅自己可见 · 真实运行由 mpv 嵌入此槽位）")
        : "单机播放画面（真实运行由 mpv 嵌入此槽位）";
      slotEl.innerHTML =
        '<div style="width:100%;height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;padding:24px;text-align:center;' +
        'background:radial-gradient(ellipse at 70% 30%, rgba(255,146,78,.16), transparent 55%), linear-gradient(160deg, #131722 0%, #0b0d12 100%);">' +
          '<div style="font-size:11px;letter-spacing:.08em;color:#72e0bb;padding:3px 10px;border:1px solid rgba(114,224,187,.35);border-radius:999px;">#video-slot · mpv 画面承载槽</div>' +
          '<div style="font-size:22px;font-weight:700;color:#f4f5f7;max-width:560px;overflow-wrap:anywhere;">' + escText(pb.title || "正在播放") + '</div>' +
          '<div style="font-size:12.5px;color:#9ca2ad;">' + escText(modeText) + '</div>' +
          '<div style="font-size:12px;color:#ff924e;font-family:Bahnschrift,Segoe UI,sans-serif;">' +
            (pb.paused ? "⏸ 已暂停" : "▶ 播放中 · " + escText(pb.rate) + "×") +
          '</div>' +
        '</div>';
    }

    // -------------------------------------------------------- 预览场景一键切换（供 preview.html 调用）
    function loadPreset(presetName) {
      if (sim.demoLights) sim.lights = sim.coop = sim.glow = null;
      sim.demoLights = false;
      sim.fullscreen = sim.pip = sim.wide = false;
      sim.heldRate = null;
      sim.trash = [];
      emit("window.presentation", { fullscreen: false, wide: false, pip: false, role: sim.role, docked: sim.docked });
      sim.connected = true;
      sim.plugins.forEach(function (p) {
        p.enabled = p.plugin_id !== "panel";
      });
      sim.room = {
        active: false,
        following: false,
        name: "",
        me: "小明",
        invite: "",
        ready: false,
        osd_chat: true,
        latency_ms: 24,
        sync_text: "已同步",
        missing_file: "",
        current_id: null,
        room_item: null,
        room_pos: 0,
        room_rate: 1.0,
        room_paused: false,
        control_mode: "free",
        is_host: true,
        owner: "小明",
        wait_sync: false,
        members: [],
        playlist: [],
        trash: [],
        chat: [],
      };

      if (presetName === "empty") {
        sim.queue = [];
        sim.history = [];
        sim.currentId = null;
        sim.playback.loaded = false;
        sim.playback.title = "";
        sim.playback.pos = 0;
        sim.playback.dur = 0;
      } else if (presetName === "home-resume") {
        sim.queue = SAMPLE_ITEMS.map(function (x) { return Object.assign({}, x); });
        sim.history = [
          { id: "h_1", item_id: "it_demo_2", title: "星际穿越隐藏细节逐帧拉片", kind: "url", host: "bilibili.com", pos: 312, dur: 860, updated: Math.floor(Date.now() / 1000) - 3600, done: false },
          { id: "h_2", item_id: "it_demo_1", title: "SyncCheck.mkv", kind: "file", pos: 118, dur: 120, updated: Math.floor(Date.now() / 1000) - 86400, done: true },
        ];
        sim.currentId = null;
        sim.playback.loaded = false;
        sim.playback.title = "";
        sim.playback.pos = 0;
        sim.playback.dur = 0;
      } else if (presetName === "lobby") {
        sim.queue = SAMPLE_ITEMS.map(function (x) { return Object.assign({}, x); });
        sim.history = [];
        const roomFilm = Object.assign({}, SAMPLE_ITEMS[0], { id: "rm_lobby_1", by: "阿屿" });
        sim.room.active = true;
        sim.room.following = true;
        sim.room.name = "周五放映室";
        sim.room.me = "小明";
        sim.room.invite = "YQK4-lan 192.168.1.24:8999 DEMO 演示邀请";
        sim.room.ready = false;
        sim.room.playlist = [roomFilm];
        sim.room.current_id = null;
        sim.room.room_item = null;
        sim.room.members = [
          { name: "小明", me: true, ready: false, private_viewing: false, lag: 0 },
          { name: "阿屿", me: false, ready: true, private_viewing: false, lag: 0.1 },
        ];
        sim.room.chat = [
          { from: "阿屿", time: "21:02", text: "我进来了，今晚先看哪部？" },
        ];
        sim.playback.loaded = false;
        sim.playback.title = "";
        sim.playback.pos = 0;
        sim.playback.dur = 0;
      } else if (presetName === "solo") {
        sim.queue = SAMPLE_ITEMS.map(function (x) { return Object.assign({}, x); });
        sim.history = [
          { id: "h_1", item_id: "it_demo_2", title: "星际穿越隐藏细节逐帧拉片", kind: "url", host: "bilibili.com", pos: 179, dur: 860, updated: Math.floor(Date.now() / 1000) - 600, done: false },
        ];
        sim.currentId = sim.queue[1].id;
        loadItemIntoPlayback(sim.queue[1], 179);
      } else if (presetName === "room" || presetName === "private" || presetName === "missing") {
        sim.queue = SAMPLE_ITEMS.map(function (x) { return Object.assign({}, x); });
        sim.history = [];
        const roomFilm = Object.assign({}, SAMPLE_ITEMS[0], { id: "rm_sync_1", by: "小明" });
        sim.room.active = true;
        sim.room.name = "周五放映室";
        sim.room.me = "小明";
        sim.room.invite = "yqk://192.168.1.24:8999/%E5%91%A8%E4%BA%94%E6%94%BE%E6%98%A0%E5%AE%A4#a9c4e1";
        sim.room.ready = true;
        sim.room.playlist = [roomFilm];
        sim.room.current_id = roomFilm.id;
        sim.room.room_item = roomFilm;
        sim.room.room_pos = 24;
        sim.room.members = [
          { name: "小明", me: true, ready: true, private_viewing: presetName === "private", lag: 0 },
          { name: "阿屿", me: false, ready: true, private_viewing: false, missing: presetName === "missing", lag: 0.1 },
        ];
        sim.room.chat = [
          { from: "阿屿", time: "21:04", text: "我进来了，准备好了就开播。" },
          { from: "小明", time: "21:05", text: "马上开始，测试下同步跳转。" },
        ];
        if (presetName === "private") {
          sim.room.following = false;
          sim.currentId = sim.queue[1].id;
          loadItemIntoPlayback(sim.queue[1], 179);
        } else {
          sim.room.following = true;
          sim.currentId = null;
          if (presetName === "missing") {
            sim.room.missing_file = "SyncCheck.mkv";
            sim.playback.loaded = false;
            sim.playback.title = "";
          } else {
            loadItemIntoPlayback(roomFilm, 24);
          }
        }
      } else if (presetName === "live") {
        const show = { id: "it_live", title: "深夜观星台 · 一起等流星雨", kind: "url", host: "live.bilibili.com", source_hint: "live.bilibili.com", live: true };
        sim.queue = [show].concat(SAMPLE_ITEMS.map(function (x) { return Object.assign({}, x); }));
        sim.history = [];
        const roomShow = Object.assign({}, show, { id: "rm_live_1", by: "小明" });
        Object.assign(sim.room, { active: true, following: true, name: "周五放映室", ready: true, playlist: [roomShow], current_id: roomShow.id, room_item: roomShow,
          invite: "YQK4-lan 192.168.1.24:8999 DEMO 演示邀请",
          members: [{ name: "小明", me: true, ready: true, private_viewing: false }, { name: "阿屿", me: false, ready: true, private_viewing: false }],
          chat: [{ from: "阿屿", time: "23:41", text: "刚才那颗看到了吗！" }] });
        loadItemIntoPlayback(roomShow, 75);
      } else if (presetName === "disconnected") {
        sim.connected = false;
        emit("connection.state", { connected: false, reason: "本机桥进程已断开（模拟断线态）" });
        return;
      }

      sim.queueRev += 1;
      emit("state.snapshot", makeSnapshot());
    }

    /** 谁穿着自己做的形象：{ 名字: PNG 的 base64 }，给 null 就换回自带的。 */
    function setWear(all) {
      sim.wear ||= {};
      for (const [name, png] of Object.entries(all)) {
        const m = sim.room.members.find(x => x.name === name);
        if (!m) continue;
        const art = png && Array.from({ length: 4 }, (_, i) => { let n = 2166136261 + i; for (let j = i; j < png.length; j += 4) n = Math.imul(n ^ png.charCodeAt(j), 16777619) >>> 0; return n.toString(16).padStart(8, "0"); }).join("");
        if (png) sim.wear[art] = png;
        m.look = png ? { kind: "own", hue: 0, art: art } : undefined;
      }
      pushRoom();
    }
    const labels = {}, labelOf = id => labels[id] || { group: "", tags: [] };
    function episodes(offset) {
      const { token, count, session } = sim.series, items = Array.from({ length: Math.min(50, count - offset) }, (_, i) => ({ index: offset + i + 1, url: "https://www.bilibili.com/video/BV17Ky6zqETA/?p=" + (offset + i + 1), title: "第 " + (offset + i + 1) + " 话 · " + ["启程", "雨夜", "旧友来信", "山顶的灯", "没说完的话"][(offset + i) % 5], duration: 1420 + (offset + i) % 7 * 13 }));
      return { token, count, offset, has_more: offset + items.length < count, room_session: session, items };
    }
    const undoNow = () => { const u = sim.undo, left = u ? u.until - Date.now() : 0; return left > 0 ? { undo_id: u.undo_id, remaining_ms: left, scope: u.scope, pending: false } : null; };
    const api = {
      setEngine,
      setReplay,
      pulse: beatFrom,
      setDiary,
      /** 每次最多给几张票，用来看票多的时候怎么翻。 */
      setDiaryPage(n) { sim.diaryPage = n; },
      /** 缺片时，上回挑过的文件夹里找到了这一集。 */
      setOffer(episode, title) { sim.offer = episode ? { episode, token: "t" + (sim.offers = (sim.offers || 0) + 1), ...(title ? { local_title: title } : {}) } : null; pushRoom(); },
      /** 朋友在干什么：activity 见契约，lag_s 是落后几秒。传空的恢复旧样子。 */
      setActivity(name, activity, lag) {
        const m = sim.room.members.find(x => x.name === name);
        if (!m) return;
        delete m.activity; delete m.lag_s;
        if (activity) m.activity = activity;
        if (lag != null) m.lag_s = lag;
        pushRoom();
      },
      setNitro,
      setBallot,
      setCoop,
      setSpotlight,
      setWear,
      setSocial,
      setEnded,
      setStalled(on) { sim.playback.audio_stalled = on; pushPlayback(); },
      demoLights() {
        sim.demoLights = true;
        sim.room.room_paused = sim.playback.paused = true;
        tickRoom(); pushPlayback();
        setCoop({ host: true });
        setSpotlight();
      },
      setUpdates,
      setParts,
      setChapters,
      setLocal,
      hall: "",               // 由预览页打开放映厅
      request: request,
      onEvent: onEvent,
      // Preview and tests only: pretend the desktop window sent an event (e.g. window.gesture).
      hostEvent: function (type, payload) {
        // Keep subsequent mock replies in the window the preview switched to.
        if (type === "window.presentation" || type === "window.state") {
          if (payload.role) sim.role = payload.role;
          if (payload.docked) sim.docked = payload.docked;
          if (typeof payload.panel_visible === "boolean") sim.panelVisible = payload.panel_visible;
        }
        emit(type, payload);
      },
      renderPreviewCanvas: renderPreviewCanvas,
      loadPreset: loadPreset,
    };
    return api;
  }

  global.YqkMockClient = { create: createMockClient };
})(window);
