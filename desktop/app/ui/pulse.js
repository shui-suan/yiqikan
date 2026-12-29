/* 心跳：看片时按一下 E，朋友那边的画面边上会亮一下，按住更亮。
 * 两个人差不多同时按下，两道光各从自己那侧往上跑，在上沿碰到一起，就是「同频」。
 *
 * 这里分两半。create 是脑子：收按键、发请求、认同频。stage 只管画，平时在盖住画面的透明层里（hall.html），
 * 没有透明层时画在本页。光只贴着画面的边，不进中间，不挡字幕，也不收鼠标。
 * 一次同频算不算数、第几次，以房间服务器为准。
 */
(function (global) {
  "use strict";
  const { PI, max, min, round, ceil, sin, random, pow } = Math;
  const clamp = (v, a = 0, b = 1) => max(a, min(b, v)), GOLD = "#ffc95c";

  // ---------------------------------------------------------------- 画
  /** 坐标都是画面那一块里的页面像素。谁从哪边、多高的地方亮起来，由脑子那边定。 */
  function stage(root) {
    const box = document.createElement("div"), cv = document.createElement("canvas"), g = cv.getContext("2d");
    box.className = "yqk-pulse";
    box.hidden = true;
    box.setAttribute("aria-hidden", "true");
    box.append(cv);
    root.append(box);
    const quiet = global.matchMedia("(prefers-reduced-motion: reduce)"), glows = new Map(), tags = new Map();
    let w = 0, h = 0, k = 1, R = 60, at = "", raf = 0, waves = [], sparks = [], burst = null;
    const charges = new Map();

    function place(r) {
      const key = [r.x, r.y, r.w, r.h].join();
      if (key === at) return;
      at = key;
      ({ w, h } = r);
      box.style.cssText = `left:${r.x}px;top:${r.y}px;width:${w}px;height:${h}px`;
      k = min(1, 1440 / w);                                  // 光是糊的，大屏幕不用一个点一个点画
      cv.width = ceil(w * k);
      cv.height = ceil(h * k);
      R = clamp(min(w, h) * .085, 20, 84);
    }
    /** 一团光，往外散开。亮的中间发白，软的没有白芯，连着摆一串也看不出一颗一颗的。每种只画一次。 */
    function glow(color, soft) {
      const key = color + soft;
      let c = glows.get(key);
      if (c) return c;
      c = document.createElement("canvas");
      c.width = c.height = 128;
      const q = c.getContext("2d"), f = q.createRadialGradient(64, 64, 0, 64, 64, 64);
      for (const [at, tint] of soft ? [[0, color], [.3, color + "a8"], [.62, color + "3a"], [1, color + "00"]] : [[0, "#fff"], [.14, color], [.42, color + "66"], [.7, color + "1c"], [1, color + "00"]]) f.addColorStop(at, tint);
      q.fillStyle = f;
      q.fillRect(0, 0, 128, 128);
      glows.set(key, c);
      return c;
    }
    function blob(color, x, y, rx, a, ry = rx, soft = false) {
      if (a <= .004) return;
      g.globalAlpha = min(1, a);
      g.drawImage(glow(color, soft), x - rx, y - ry, rx * 2, ry * 2);
    }
    /** 从自己那个点出发，沿着边往上走 d 远在哪儿：先上到角，再往中间拐。 */
    const up = p => p.y * h, whole = p => up(p) + w / 2;
    function along(p, d) {
      const rise = up(p), edge = p.side < 0 ? 0 : w;
      return d <= rise ? [edge, rise - d] : [edge - p.side * min(d - rise, w / 2), 0];
    }
    /** 点一下，亮两下：咚、咚。 */
    function throb(p, color, age, power) {
      for (const [late, size] of [[0, 1], [.17, .74]]) {
        const q = (age - late) / .56;
        if (q > 0 && q < 1) blob(color, p.side < 0 ? 0 : w, up(p), R * power * size * (.75 + 1.15 * (1 - pow(1 - q, 2.4))), .62 * pow(1 - q, 1.4));
      }
    }
    function run(v, now) {
      const age = now - v.born, q = clamp(age / v.time), d = v.from + (v.reach - v.from) * (1 - pow(1 - q, 2.1)), fade = q < 1 ? 1 : 1 - (age - v.time) / .5;
      if (!v.from) throb(v.p, v.p.color, age, v.power);
      if (fade <= 0) return age < .8;
      const tail = min(d, v.reach * .4 + R), n = min(64, ceil(tail / (R * .2)) + 1), size = i => R * v.power * (.82 - .42 * i / n);
      for (let i = 0; i < n; i++) blob(v.p.color, ...along(v.p, d - tail * i / n), size(i), .2 * pow(1 - i / n, 1.5) * fade, size(i), true);
      blob(v.p.color, ...along(v.p, d), R * v.power * .5, .55 * fade);
      return true;
    }
    function shine(now) {
      const q = (now - burst.born) / 1.15;
      if (q < 0) return true;
      if (q >= 1) return false;
      const out = 1 - pow(1 - q, 3), a = pow(1 - q, 1.3);
      blob(GOLD, w / 2, 0, w * (.08 + .3 * out), a * .7, R * .7);
      blob(GOLD, w / 2, 0, R * .8 * (1 - q * .4), a * .8);
      // 金边从中间往两头亮开，再从两边垂下来一截
      g.globalAlpha = a * .8;
      const top = g.createLinearGradient(w * (.5 - .5 * out), 0, w * (.5 + .5 * out), 0), side = g.createLinearGradient(0, 0, 0, h * .5);
      top.addColorStop(0, GOLD + "00"); top.addColorStop(.5, "#fff3cf"); top.addColorStop(1, GOLD + "00");
      side.addColorStop(0, GOLD); side.addColorStop(1, GOLD + "00");
      g.fillStyle = top;
      g.fillRect(0, 0, w, 2.5);
      g.globalAlpha = a * clamp((q - .25) * 2.4) * .55;
      g.fillStyle = side;
      g.fillRect(0, 0, 2.5, h * .5);
      g.fillRect(w - 2.5, 0, 2.5, h * .5);
      return true;
    }
    function toss(n) {
      for (let i = 0; i < n; i++) {
        const far = (random() - .5) * 2;
        sparks.push({ x: w / 2 + far * w * .05, y: 2, vx: far * w * (.1 + random() * .22), vy: R * (.5 + random() * 2.1), age: 0, life: .55 + random() * .6, size: 1 + random() * 1.9 });
      }
    }
    let last = 0;
    function frame(ms) {
      raf = 0;
      const now = ms / 1000, dt = last ? min(.05, now - last) : .016;
      last = now;
      g.setTransform(k, 0, 0, k, 0, 0);
      g.globalAlpha = 1;
      g.globalCompositeOperation = "copy";
      g.fillStyle = "transparent";
      g.fillRect(0, 0, w, h);
      g.globalCompositeOperation = "lighter";
      for (const c of charges.values()) {
        const q = clamp((now - c.born) / 1.1), wave = quiet.matches ? 0 : sin(now * (8 + 6 * q)) * .07;
        blob(c.p.color, c.p.side < 0 ? 0 : w, up(c.p), R * (.6 + 1.15 * q) * (1 + wave), .34 + .42 * q);
        blob("#fff4dc", c.p.side < 0 ? 0 : w, up(c.p), R * .34 * q * (1 + wave), .6 * q);
      }
      waves = waves.filter(v => run(v, now));
      if (burst && !burst.lit && now >= burst.born) { burst.lit = true; if (!quiet.matches) toss(burst.sparks); }
      if (burst && !shine(now)) burst = null;
      sparks = sparks.filter(s => {
        s.age += dt;
        if (s.age >= s.life) return false;
        s.x += s.vx * dt; s.y += s.vy * dt; s.vy += R * 2.4 * dt; s.vx *= 1 - dt * 1.5;
        const a = 1 - s.age / s.life;
        blob(GOLD, s.x, s.y, s.size * 4.5, a * .5);
        g.globalAlpha = a; g.fillStyle = "#fff6dc"; g.beginPath(); g.arc(s.x, s.y, s.size * (.5 + a * .5), 0, 2 * PI); g.fill();
        return true;
      });
      if (waves.length || charges.size || burst || sparks.length) wake();
      else rest();
    }
    const wake = () => { if (!raf) raf = requestAnimationFrame(frame); };
    function rest() { last = 0; if (!tags.size) box.hidden = true; }
    /** 名字贴在自己那侧的边上，离中间的字幕远远的。 */
    function name(p, more) {
      const old = tags.get(p.who), tag = document.createElement("b");
      if (old) { clearTimeout(old.timer); old.tag.remove(); }
      tag.className = (p.side < 0 ? "on-left" : "on-right") + (more ? " gold" : "");
      tag.style.setProperty("--c", p.color);
      tag.style.top = round(up(p)) + "px";
      tag.textContent = p.who;
      if (more) tag.append(Object.assign(document.createElement("i"), { textContent: more }));
      box.append(tag);
      tags.set(p.who, { tag, timer: setTimeout(() => { tag.remove(); tags.delete(p.who); if (!raf) rest(); }, more ? 1900 : 1300) });
    }
    function send(p, power, reach, from = 0, time = .6) {
      if (quiet.matches) reach = from = 0;                   // 不想看动的，就只在原地亮一下
      waves = waves.filter(v => v.p.who !== p.who);
      waves.push({ p, power, reach, from, time, born: performance.now() / 1000 });
    }
    const does = {
      charge({ p, on }) { if (on) charges.set(p.who, { p, born: performance.now() / 1000 }); else charges.delete(p.who); },
      beat({ p, strength = 1 }) {
        charges.delete(p.who);
        name(p);
        send(p, .85 + strength * .22, whole(p) * [.34, .52, .74][strength - 1]);
      },
      /** 都往上沿中间跑，差不多同时到。已经跑了一半的接着跑，不从头来。 */
      meet({ people, streak = 1 }) {
        const now = performance.now() / 1000;
        for (const p of people) {
          const old = waves.find(v => v.p.who === p.who), q = old && clamp((now - old.born) / old.time);
          charges.delete(p.who);
          name(p, streak > 1 ? "同频 ×" + streak : "同频");
          send(p, 1.2, whole(p), old && now - old.born < old.time + .2 ? old.from + (old.reach - old.from) * (1 - pow(1 - q, 2.1)) : 0, .62);
        }
        burst = { born: now + (quiet.matches ? 0 : .46), sparks: 12 + min(streak, 6) * 5 };
      },
    };
    return { box, tell(m) {
      if (!Object.hasOwn(does, m.k) || !(m.rect?.w > 60) || !(m.rect.h > 60)) return;
      place(m.rect);
      box.hidden = false;
      does[m.k](m);
      wake();
    }, destroy() { cancelAnimationFrame(raf); for (const { timer } of tags.values()) clearTimeout(timer); box.remove(); } };
  }

  // ---------------------------------------------------------------- 收发
  const HOLD = 260, GAP = 320, KEY = "yqk.pulse.met";
  const SPOTS = [.64, .4, .82, .24];                         // 一侧坐了好几个人时，各在多高的地方亮

  /** screen() 是画面露出来的那一块，没有就返回空；layer(消息) 交给透明层画，画不了返回假；pair(名字们) 让放映厅里的小人互相看一眼；seen() 说这个窗口看不看得见画面。 */
  function create({ st, call, notify, shell, screen, layer, pair, seen, icon, answered, resonated }) {
    const { Sound, tone } = global.YqkKit;
    let own = null, press = null, sentAt = -1e9, echo = 0, warned = false, count = 0, film = "", glowing = 0, hush = 0;
    /** 一阵子没人按，就把声音那头关了，别一直占着设备。 */
    const nap = () => { clearTimeout(hush); hush = setTimeout(() => Sound.close(), 20000); };
    const members = () => st.room.members || [], me = () => st.room.me || members().find(m => m.me)?.name || "";
    const ready = () => Boolean(st.room.active && st.room.pulse && members().length > 1);
    /** 谁在哪一侧，照名字排：每个人看到的都一样，两个人时一左一右。 */
    function person(who) {
      const all = [...new Set([...members().map(m => m.name), who])].sort(), i = all.indexOf(who);
      return { who, color: tone(members(), who), side: i % 2 ? 1 : -1, y: SPOTS[(i >> 1) % SPOTS.length] };
    }
    async function draw(msg) {
      if (!seen()) return;
      const rect = screen();
      if (!rect) return;
      msg = { t: "pulse", rect, ...msg };
      if (await layer(msg)) return;
      own ||= stage(document.body);
      own.box.classList.add("in-page");
      own.tell(msg);
    }
    /** 小面板里没有画面，靠聊天框边上那颗心：谁按的就亮谁的颜色。 */
    function flush(color, gold) {
      const b = shell.querySelector("[data-beat]");
      if (!b) return;
      clearTimeout(glowing);
      b.classList.remove("beat", "gold");
      void b.offsetWidth;
      b.style.setProperty("--who", color);
      b.classList.add("beat");
      b.classList.toggle("gold", Boolean(gold));
      glowing = setTimeout(() => b.classList.remove("beat", "gold"), 900);
    }
    function beat(who, strength) {
      const p = person(who);
      draw({ k: "beat", p, strength });
      flush(p.color);
    }

    function down() {
      if (press) return true;
      if (!st.room.active || members().length < 2) { if (st.room.active) once("等朋友进来，按 E 能让对方感觉到你"); return Boolean(st.room.active); }
      if (!st.room.pulse) { once("房主那边还是旧版，更新以后才能发心跳"); return true; }
      if (!st.room.following) { notify("info", "回到房间一起看的时候再按"); return true; }
      Sound.wake();
      nap();
      press = { at: performance.now(), charge: setTimeout(() => { if (press) { press.held = true; draw({ k: "charge", p: person(me()), on: true }); } }, HOLD) };
      return true;
    }
    function once(text) { if (warned) return; warned = true; notify("info", text); }
    function up(cancel) {
      if (!press) return;
      const { at, charge, held } = press, long = performance.now() - at;
      press = null;
      clearTimeout(charge);
      if (cancel) { if (held) draw({ k: "charge", p: person(me()), on: false }); return; }
      const strength = !held ? 1 : long < 1000 ? 2 : 3, now = performance.now();
      if (now - sentAt < GAP) { if (held) draw({ k: "charge", p: person(me()), on: false }); return; }
      sentAt = now;
      echo++;
      beat(me(), strength);
      call("room.pulse", { room_session: st.room.session, kind: held ? "hold" : "tap", strength }).then(r => { if (r?.sent === false) echo = max(0, echo - 1); }, () => { echo = max(0, echo - 1); });
    }
    /** 房间里传来的。自己那条已经先演过了，只看它是不是同频。 */
    function heard(d) {
      if (!d || typeof d.by !== "string" || !st.room.active || d.room_session && d.room_session !== st.room.session) return;
      const mine = d.by === me(), known = n => members().some(m => m.name === n);
      if (mine) { const early = echo > 0; echo = max(0, echo - 1); if (early && !d.resonance) return; }
      if (!known(d.by)) return;
      if (!d.resonance) {
        beat(d.by, clamp(round(d.strength) || 1, 1, 3));
        Sound.thump(d.strength);
        try { if (!localStorage.getItem(KEY)) { localStorage.setItem(KEY, "1"); notify("info", d.by + " 发来一下心跳，按 E 回一个"); } } catch (_) { /* 只是提示一次 */ }
        return;
      }
      const peers = (Array.isArray(d.peers) ? d.peers : [d.by]).filter(n => typeof n === "string" && known(n)).slice(0, 8);
      if (mine || peers.includes(me())) answered?.();
      resonated?.(d, peers, me());
      count = d.streak > 0 ? round(d.streak) : count + 1;
      draw({ k: "meet", people: peers.map(person), streak: count });
      pair(peers);
      flush("#ffc95c", true);
      Sound.chord();
    }

    const letGo = () => up(true), lift = e => { if (e.key.toLowerCase() === "e") up(false); };
    document.addEventListener("keyup", lift);
    global.addEventListener("blur", letGo);
    // 聊天框边上那颗心：点一下和按 E 一样，按住蓄力。只用键盘时回车算一下
    const hold = e => { if (e.button === 0 && e.target.closest?.("[data-beat]") && down()) e.preventDefault(); };
    const click = e => { if (e.detail === 0 && e.target.closest?.("[data-beat]") && down()) up(false); };
    const off = () => up(false);
    shell.addEventListener("pointerdown", hold);
    shell.addEventListener("click", click);
    global.addEventListener("pointerup", off);
    global.addEventListener("pointercancel", letGo);

    return {
      heard,
      get count() { return count; },
      get button() { return ready() ? `<button type="button" class="yqk-btn icon yqk-beat" data-beat title="心跳：点一下，朋友那边的画面边上会亮。按住更亮（E）" aria-label="给朋友发一下心跳">${icon("beat", 17)}</button>` : ""; },
      key(e) {
        if (e.key.toLowerCase() !== "e" || !st.room.active || st.locked) return false;
        e.preventDefault();
        return e.repeat || down();
      },
      /** 换片从头数。 */
      changed() { const now = st.room.session + "/" + st.room.currentItemId; if (now !== film) { film = now; count = 0; } if (press && !ready()) up(true); },
      destroy() {
        up(true); clearTimeout(glowing); clearTimeout(hush); own?.destroy();
        document.removeEventListener("keyup", lift); global.removeEventListener("blur", letGo);
        shell.removeEventListener("pointerdown", hold); shell.removeEventListener("click", click);
        global.removeEventListener("pointerup", off); global.removeEventListener("pointercancel", letGo);
      },
    };
  }

  global.YqkPulse = { stage, create };
  // 透明层自己的页面：和放映厅的舞台听同一个频道，各画各的
  if (document.documentElement.hasAttribute("data-hall-layer")) {
    const line = new BroadcastChannel("yqk.hall"), own = stage(document.body);
    line.onmessage = e => { if (e.data?.t === "pulse") own.tell(e.data); };
  }
})(window);
