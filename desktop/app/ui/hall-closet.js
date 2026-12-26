/* Pixel wardrobe for the hall overlay. The player window is the only sender.
 * Local drafts stay in this profile. Never put an image in a room snapshot. */
(function (global) {
  "use strict";
  const D = global.YqkDoll, S = global.YqkSprites;
  const STORE = "yqk.closet.v1";
  const LIMIT = 8;
  const load = () => {
    let data = {};
    try { data = JSON.parse(localStorage.getItem(STORE)) || {}; } catch (_) {}
    const items = (Array.isArray(data.items) ? data.items : []).slice(0,LIMIT)
      .filter(i => S.valid(i?.art) && typeof i.png === "string" && i.png.length <= 54616);
    const picked = S.valid(data.picked?.art) && typeof data.picked.id === "string" ? data.picked : null;
    return { picked, items, pixel:data.pixel !== false };
  };
  // Recipes belong to the local editor. They are never attached to an image
  // request. Ignore obsolete values rather than passing them to the renderer.
  function recipeOf(input, initial) {
    const next = D.preset(initial.kind,initial.hue);
    if (!input || typeof input !== "object") return next;
    for (const [key,map] of Object.entries({body:D.BODY,hair:D.HAIRS,bangs:D.FRINGE,top:D.TOPS,wear:D.WEAR})) {
      const value=input[key];
      if (typeof value === "string" && Object.hasOwn(map,value)) next[key]=value;
    }
    for (const key of ["hairColor","eye","cloth","accent","skin","patch"]) {
      if (/^#[a-f0-9]{6}$/i.test(input[key])) next[key]=input[key];
      else if (key==="patch") delete next.patch;
    }
    next.glass = input.glass === true;
    return next;
  }
  function mount({st, client, call, tell, redraw, setSeat, enabled, choice, base, notify, signal, openMarket}) {
    let saved = load(), mine = null, peers = new Map();
    let localSheet = null, sheetKey = "";
    function quickSheet(look) {
      // A second panel has no stage. Only read the local owner's choice,
      // never pull another member's artwork to render its shortcut buttons.
      const item = saved.picked;
      if (item && sheetKey !== item.art) {
        localSheet = null;
        const art = sheetKey = item.art;
        const source = mine?.art === art ? mine : (item.id ? item : saved.items.find(i=>i.art===art));
        if (source) (async () => {
          try {
            const value = source === mine ? mine : await obtain(source);
            if (value.art !== art) return;
            const sprite = await S.decode(value.png);
            if (dead || !enabled() || sheetKey !== art || saved.picked?.art !== art) return;
            localSheet = sprite;
            redraw();
          } catch (_) { /* No longer available. Leave built-in icons in place. */ }
        })();
      }
      return item && localSheet || S.preset(look);
    }
    // An explicit choice can outlive the popover. A newer choice always wins.
    let intent = 0, seq = 0, entered = "", broadcast = "", timer = 0, generation = 0;
    let lastStage = "", dead = false, panel = null, current = "", focused = null;
    const live = () => !dead && enabled() && st.role !== "panel";
    const session = () => live() && st.room.active && st.room.hall && choice() !== "off" ? st.room.session || "" : "";
    const label = value => typeof value === "string" ? value.slice(0,40) : "我的形象";
    function store(next) {
      try { localStorage.setItem(STORE,JSON.stringify(next)); }
      catch (_) { notify("error","衣柜空间不足，请先移除不用的本机形象"); return false; }
      saved = next;
      return true;
    }
    const image = (png) => client.request("plugin.call",{ plugin_id:"hall", action:"import", args:{png} });
    async function obtain(item) {
      if (item.id) return client.request("market.avatar",{id:item.id});
      const result = await image(item.png);
      if (result?.art !== item.art) throw Error("请重新导入这张形象");
      return { ...result, id:"", name:label(item.name), recipe:item.recipe };
    }
    function removeChoice() {
      ++intent;
      if (!saved.picked && !mine) return;
      ++generation;
      mine = null;
      if (!store({...saved,picked:null})) saved.picked = null;
      broadcast = "";
      sync();
      redraw();
    }
    async function restore() {
      const old = saved.picked, rev = ++generation;
      if (!old || !live()) return;
      const item = old.id ? old : saved.items.find(s => s.art === old.art);
      try {
        const value = item && await obtain(item);
        if (!live() || rev !== generation) return;
        if (!value || value.art !== old.art) {
          removeChoice();
          notify("info","形象已更新，请在衣柜里确认后重新穿上");
          return;
        }
        mine = value;
      } catch (err) {
        if (!live() || rev !== generation) return;
        if (err?.code === "NOT_FOUND") { removeChoice(); panel?.refresh?.(); return; }
        mine = null;
        // Do not erase someone's choice during an I/O or startup failure.
        // A later market notification can retry it, but we stop sharing now.
      }
      if (rev === generation) { sync(); redraw(); panel?.refresh?.(); }
    }
    function stageInfo(replay=false) {
      const list = [];
      if (live() && choice() !== "off") {
        if (mine) list.push(mine);
        for (const peer of peers.values()) if (peer?.png && peer.art !== mine?.art) list.push(peer);
      }
      const key = list.map(p => p.art).sort().join("/") + (saved.pixel ? "+p" : "+c");
      if (replay || key !== lastStage) {
        lastStage = key;
        tell({ t:"wardrobe", pixel:saved.pixel, items:list.map(i => ({art:i.art,png:i.png})) });
      }
    }
    function fetchFriends() {
      const s = session();
      const visible = new Set();
      if (s && st.room.art) for (const m of st.room.members) {
        if (!m.me && S.valid(m.look?.art) && m.look.art !== mine?.art && visible.size < 50) visible.add(m.look.art);
      }
      for (const key of peers.keys()) if (!visible.has(key)) peers.delete(key);
      // Only 3 outstanding fetches. Leave capacity for a pause and the market.
      let waiting = [...peers.values()].filter(v => v.loading).length;
      for (const art of visible) {
        if (waiting >= 3) break;
        const old = peers.get(art);
        if (old && (!old.failed || old.failed > Date.now() || old.tries >= 3)) continue;
        ++waiting;
        const handle = {loading:true, tries:(old?.tries || 0)+1};
        peers.set(art,handle);
        call("room.art_get",{art,room_session:s}).then(result=>{
          if (session() === s && peers.get(art) === handle && result?.art === art && result.png) {
            handle.png = result.png; handle.art = art;
          }
        }).catch(()=>{}).finally(()=>{
          if (session() !== s || peers.get(art) !== handle) return;
          handle.loading = false;
          if (!handle.png) {
            handle.failed = Date.now()+1500;
            if (handle.tries < 3) setTimeout(() => { if (session() === s) fetchFriends(); },1550);
          }
          fetchFriends();
        });
      }
      stageInfo();
    }
    function sync() {
      if (dead) return;
      const s = session();
      if (s !== entered) {
        const previous = entered;
        entered = s; broadcast = ""; ++seq; clearTimeout(timer); peers.clear();
        if (previous && live() && st.room.hall && st.room.session === previous && !s)
          call("room.look",{look:null,room_session:previous}).catch(()=>{});
      }
      fetchFriends();
      if (!s) return;
      const art = st.room.art && mine, look = art ? {kind:"own",hue:0,art:art.art} : base();
      const tag = JSON.stringify(look);
      if (broadcast === tag) return;
      broadcast = tag;
      const n = ++seq;
      clearTimeout(timer);
      const valid = () => entered === s && s === session() && n === seq;
      const announce = async (attempt=0) => {
        if (!valid()) return;
        try {
          if (art) await call("room.art_put",{art:art.art,png:art.png,room_session:s});
          if (valid()) await call("room.look",{look,room_session:s});
        } catch (err) {
          if (!valid()) return;
          if (attempt < 2 && err.code === "BUSY") timer = setTimeout(()=>announce(attempt+1),650);
          else notify("warn","这次换装只在本机生效，房间暂时没有收到");
        }
      };
      timer = setTimeout(announce,art || !look ? 0 : 250);
    }
    function update() {
      if (dead) return;
      if (!enabled()) { localSheet = null; sheetKey = ""; }
      const key = live() ? "live" : "off";
      if (key !== current) {
        current = key;
        if (live()) { saved = load(); restore(); }
        else { ++generation; ++intent; mine = null; }
      }
      sync();
    }
    function changed() {
      if (saved.picked?.id) { localSheet = null; sheetKey = ""; }
      if (!live()) { if (!dead) redraw(); return; }
      ++intent;
      if (focused?.id) {
        focused = null;
        const preview = panel?.querySelector(".wear-confirm");
        if (preview) preview.hidden = true;
      }
      if (saved.picked?.id) restore();
      if (panel?.isConnected && !panel.closest("[hidden]")) populate(panel);
    }
    global.addEventListener("storage", e => {
      if (e.key !== STORE || dead) return;
      localSheet = null; sheetKey = "";
      if (st.role === "panel") { saved = load(); redraw(); return; }
      if (!live()) return;
      ++intent; saved=load(); mine=null; restore(); update(); redraw();
    },{signal});
    function askShare(box,item,sprite) {
      ++intent;
      focused = item;
      const preview = box.querySelector(".wear-confirm");
      preview.hidden = false;
      S.preview(preview.querySelector("canvas"),sprite);
      preview.querySelector("strong").textContent=label(item.name);
      preview.querySelector("small").textContent="穿上后，每次开启房间放映厅都会与同房成员分享这张图。";
      preview.querySelector("[data-wear=edit]").hidden = !!item.id || !item.recipe;
      preview.querySelector("[data-wear=copy]").hidden = !!item.id;
      const remove = preview.querySelector("[data-wear=delete]");
      remove.textContent = "移除";
      remove.hidden = !!item.id || !saved.items.some(i=>i.art===item.art);
      box.querySelector(".wear-doll").hidden = true;
      box.querySelector("[data-wear=create]").textContent = "捏一个";
      preview.scrollIntoView({block:"nearest"});
    }
    function wear(item) {
      if (!live() || !item) return false;
      const items = item.id ? saved.items : [item,...saved.items.filter(i=>i.art!==item.art)];
      if (items.length>LIMIT) return notify("warn","本机衣柜最多放 8 张，请先移除一张");
      if (!store({pixel:true,items,picked:{id:item.id,art:item.art}})) return;
      ++generation;
      mine = item;
      if (choice() === "off") setSeat("room");
      sync(); redraw();
      notify("info",st.room.active && !st.room.art ? "已换上。房间服务器更新后朋友才能看到" : "已换上「"+label(item.name)+"」");
      return true;
    }
    async function chooseMarket(id,revision) {
      if (dead || !enabled()) throw Error("请先开启放映厅");
      const ticket = ++intent;
      const value = await obtain({id});
      if (dead || !enabled() || ticket !== intent || value.revision !== revision) throw Error("形象已变化，请重新打开详情");
      // Use a fresh copy: the other window may just have added a local draft.
      if (!store({...load(),pixel:true,picked:{id,art:value.art}})) return false;
      if (live()) { ++generation; mine=value; sync(); }
      redraw();
      return true;
    }
    let renderId = 0;
    async function populate(box) {
      const list = box.querySelector(".wear-list"), currentId = ++renderId;
      const valid = () => currentId === renderId && live() && box.isConnected;
      if (!list) return;
      list.replaceChildren();
      const hint = box.querySelector(".wear-hint");
      hint.textContent = "正在打开衣柜";
      let installed = [], warning = "";
      try { installed = (await client.request("market.avatars"))?.items || []; }
      catch (_) { warning = "插件市场暂时无法打开"; }
      if (!valid()) return;
      const items = [...saved.items,...installed];
      hint.textContent = warning || (items.length ? "点一个形象试穿" : "可从插件市场安装，或导入 PNG 行走图");
      const seen = new Set();
      for (const item of items) {
        if (!valid()) return;
        if (seen.has(item.art)) continue;
        try {
          const info = await obtain(item);
          if (!valid() || !info || info.art !== item.art) continue;
          const sprite = await S.decode(info.png);
          if (!valid()) return;
          const button = document.createElement("button"), canvas = document.createElement("canvas");
          S.preview(canvas,sprite);
          button.append(canvas);
          button.type = "button";
          button.dataset.costume = item.art;
          button.title = label(info.name) + (item.id ? " · 市场" : " · 本机");
          button.setAttribute("aria-label",button.title);
          button.setAttribute("aria-pressed",String(mine?.art === item.art));
          button.onclick=()=>askShare(box,info,sprite);
          list.append(button);
          seen.add(item.art);
        } catch (_) { hint.textContent = "有形象无法加载，已跳过"; }
      }
    }

    const button=(id, label, attrs="") => `<button type="button" data-wear="${id}" class="yqk-btn sm plain" ${attrs}>${label}</button>`;
    function menu() {
      return `<section class="hall-closet">
        <div class="wear-line"><strong>我的衣柜</strong>${button("classic",saved.pixel?"经典画风":"像素画风")}</div>
        <div class="wear-controls">
          ${button("create","捏一个") }${button("import","导入 PNG")}${button("market","去市场")}
          <input class="wear-file" type="file" accept=".png,image/png" hidden>
        </div>
        <div class="wear-doll" hidden></div>
        <div class="wear-list hall-picks" role="group" aria-label="已装与自制形象"></div>
        <small class="wear-hint"></small>
        <section class="wear-confirm" hidden>
          <div class="wear-line"><canvas></canvas><div><strong></strong><small></small></div></div>
          <div class="wear-line">${button("apply","穿上") }${button("cancel","取消")}${button("delete","移除")}</div>
          <div class="wear-more">${button("edit","继续捏")}${button("copy","复制到像素工坊")}</div>
        </section>
        <small class="wear-current" hidden></small>
      </section>`;
    }
    function designer(node, box, source) {
      const options = (key, label, map) => `<label>${label}<select data-recipe="${key}">${Object.entries(map).map(([id,title])=>`<option value="${id}">${title}</option>`).join("")}</select></label>`;
      const color = (key, label) => `<label>${label}<input type="color" data-recipe="${key}"></label>`;
      node.innerHTML = `<div class="wear-show"><canvas></canvas><canvas></canvas><canvas></canvas></div>
        <div class="wear-controls">${button("random","随机搭配")}${button("make","试穿")}</div>
        <div class="wear-fields">
          ${options("body","造型",D.BODY)}${options("hair","头发",D.HAIRS)}
          ${options("bangs","刘海",D.FRINGE)}${options("top","头饰",D.TOPS)}
          ${options("wear","衣服",D.WEAR)}
          <label>眼镜<input type="checkbox" data-recipe="glass"></label>
          ${color("hairColor","发色") }${color("eye","眼睛")}
          ${color("cloth","衣色") }${color("accent","配色")}
          ${color("skin","肤色") }
        </div>`;
      const controls = Array.from(node.querySelectorAll("[data-recipe]"));
      const initial = base() || {kind:"cat",hue:30};
      let recipe = recipeOf(source,initial), sprite, raf;
      function paint() {
        cancelAnimationFrame(raf);
        sprite = S.compose(recipe);
        node.querySelectorAll("canvas").forEach((c,i)=>S.preview(c,sprite,[0,3,7][i]));
        for (const c of controls) c.parentElement.hidden = !!recipe.body && !["body","hairColor","eye","accent"].includes(c.dataset.recipe);
      }
      function show() {
        for (const c of controls) {
          const key = c.dataset.recipe;
          if (c.type === "checkbox") c.checked = !!recipe[key];
          else if (recipe[key] != null) c.value = recipe[key];
        }
        paint();
      }
      for (const c of controls) c.oninput = () => {
        recipe[c.dataset.recipe] = c.type === "checkbox" ? c.checked : c.value;
        cancelAnimationFrame(raf);
        raf=requestAnimationFrame(paint);
      };
      const pick = opts => Object.keys(opts)[Math.floor(Math.random()*Object.keys(opts).length)];
      node.querySelector("[data-wear=random]").onclick=()=>{
        const hue = Math.floor(Math.random()*360);
        recipe = { ...D.preset(pick(D.PRESETS),hue),body:"",hair:pick(D.HAIRS),top:pick(D.TOPS),bangs:pick(D.FRINGE),
          wear:pick(D.WEAR),hairColor:D.hslHex((hue+50)%360,.45,.3+Math.random()*.42),glass:Math.random()<.22 };
        show();
      };
      node.querySelector("[data-wear=make]").onclick=async()=>{
        paint();
        const original = sprite, picked = {...recipe};
        try {
          const item = await image(original.img.toDataURL("image/png").split(",")[1]);
          if (box.isConnected && live()) askShare(box,{...item,id:"",name:"自制形象",recipe:picked},original);
        } catch (err) { notify("warn",err.message || "请调整搭配后再试"); }
      };
      show();
    }
    function bind(host, refresh) {
      const box = panel = host.querySelector(".hall-closet");
      focused = null;
      const find = action => box.querySelector("[data-wear="+action+"]");
      const confirm = box.querySelector(".wear-confirm");
      const note = box.querySelector(".wear-current");
      const file = box.querySelector(".wear-file");
      const display = () => {
        if (panel !== box || !box.isConnected) return;
        const wearing = !!mine;
        note.hidden = !wearing;
        note.textContent = wearing ? "正在穿 · " + label(mine.name) + "　选基础形象可换回" : "";
        host.querySelector(".hall-hue").hidden = wearing;
        for (const b of host.querySelectorAll("[data-hall-kind]")) {
          if (wearing) b.setAttribute("aria-pressed","false");
          else if (base()) b.setAttribute("aria-pressed",String(b.dataset.hallKind === base().kind));
        }
        for (const b of box.querySelectorAll("[data-costume]")) b.setAttribute("aria-pressed", String(b.dataset.costume === mine?.art));
      };
      box.refresh = display;
      // Width can change when the scrollbar appears and so can the mpv
      // clipping rectangle. Only report it while this panel is on screen.
      const observer = new ResizeObserver(() => {
        if (!box.isConnected || !live()) {
          if (box === panel) { panel = null; focused = null; ++renderId; }
          observer.disconnect();
          return;
        }
        box.dispatchEvent(new Event("yqk-layout",{bubbles:true}));
      });
      observer.observe(box);
      display(); populate(box);
      find("classic").onclick = e => {
        if (store({...saved,pixel:!saved.pixel,picked:null})) {
          ++intent; mine = focused = null; ++generation; broadcast=""; confirm.hidden=true;
          e.currentTarget.textContent = saved.pixel ? "经典画风" : "像素画风";
          display(); refresh(); sync(); redraw();
        }
      };
      find("apply").onclick = async () => {
        const item = focused;
        if (!item || !live()) return;
        const op = ++intent, apply = find("apply");
        apply.disabled = true;
        try {
          // Re-read the grant. The other window may have removed this plug-in
          // before its notification arrived at the player.
          const fresh = item.id ? await obtain(item) : item;
          if (op !== intent || !live()) return;
          if (fresh.art !== item.art) throw Error("changed");
          if (wear(fresh) && box.isConnected && panel === box) {
            focused = null; confirm.hidden = true;
            find("classic").textContent = "经典画风";
            box.querySelector(".wear-doll").hidden = true;
            find("create").textContent = "捏一个";
            refresh(); populate(box);
          }
        } catch (_) {
          if (op !== intent || !live()) return;
          notify("warn","形象已变更，请重新选择");
          if (box.isConnected && panel === box) { focused = null; confirm.hidden = true; populate(box); }
        } finally { apply.disabled = false; }
      };
      find("cancel").onclick = () => { ++intent; focused = null; confirm.hidden = true; };
      find("delete").onclick = () => {
        ++intent;
        if (!focused || focused.id) return;
        const next = saved.items.filter(i=>i.art!==focused.art);
        if (next.length < saved.items.length) {
          if (find("delete").textContent === "移除") {
            find("delete").textContent = "确认移除";
            confirm.querySelector("small").textContent="仅从本机衣柜移除，原始 PNG 文件会保留。";
            return;
          }
          if (!store({...saved,items:next})) return;
          if (mine?.art === focused.art && !mine.id) removeChoice();
        }
        focused = null; confirm.hidden = true; refresh(); populate(box);
      };
      find("market").onclick = openMarket;
      find("edit").onclick = () => {
        if (!live() || !focused?.recipe || focused.id) return;
        ++intent;
        const node = box.querySelector(".wear-doll");
        designer(node,box,focused.recipe);
        confirm.hidden = true; node.hidden = false;
        find("create").textContent = "收起捏人";
        node.scrollIntoView({block:"nearest"});
      };
      find("copy").onclick = async () => {
        if (!live() || !focused || focused.id) return;
        try {
          // Export only this validated sheet. No path, profile or room info.
          await client.request("window.copy_text",{text:"YQK-AVATAR-1/" + focused.png});
          notify("ok","已复制。在「像素工坊」按 Ctrl+V，就能继续画或导出插件");
        } catch (_) { notify("warn","无法复制，请激活播放器窗口后再试"); }
      };
      find("create").onclick=()=>{
        const node = box.querySelector(".wear-doll");
        if (!node.children.length) designer(node,box);
        if (node.hidden) { confirm.hidden = true; ++intent; }
        node.hidden = !node.hidden;
        find("create").textContent = node.hidden ? "捏一个" : "收起捏人";
        if (!node.hidden) node.scrollIntoView({block:"nearest"});
      };
      find("import").onclick = () => file.click();
      file.onchange = async () => {
        const f = file.files[0]; file.value = "";
        if (!f) return;
        try {
          if (!/\.png$/i.test(f.name) || f.size > 45*1024) throw Error("请用 40 KiB 以内的透明 PNG 行走图");
          const data = new Uint8Array(await f.arrayBuffer());
          const info = await image(btoa(String.fromCharCode(...data)));
          const sprite = await S.decode(info.png);
          if (live() && box.isConnected) askShare(box,{...info,id:"",name:"本机形象"},sprite);
        } catch(err) { notify("warn",err.message || "形象无法导入"); }
      };
    }
    return { menu, bind, update, changed, removeChoice, quickSheet, chooseMarket,
      get quickArt(){ return saved.picked?.art + (localSheet ? "!" : ""); },
      replay(){ stageInfo(true); },
      get mine(){ return mine?.art; },
      get pixel(){return saved.pixel;},
      destroy(){dead=true; ++generation; ++seq; ++renderId; clearTimeout(timer); peers.clear(); panel=mine=focused=null;}
    };
  }
  global.YqkCloset={mount};
})(window);
