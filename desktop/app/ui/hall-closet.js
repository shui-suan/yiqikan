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
      const title = preview.querySelector("strong"), name = preview.querySelector(".wear-name");
      title.textContent = label(item.name);
      title.hidden = !item.id; name.hidden = !!item.id;
      name.value = item.name === "自制形象" || item.name === "本机形象" ? "" : label(item.name);
      name.onchange = () => { item.name = name.value.trim().slice(0,12) || "自制形象"; };
      preview.querySelector("small").textContent="穿上后，每次开启房间放映厅都会与同房成员分享这张图。";
      preview.querySelector("[data-wear=edit]").hidden = !!item.id || !item.recipe;
      preview.querySelector("[data-wear=copy]").hidden = !!item.id;
      S.crisp(preview.querySelector("canvas"),S.fine(sprite) ? 134 : 100);      // 更细的形象点多，镜子跟着大一点才看得清
      const remove = preview.querySelector("[data-wear=delete]");
      remove.textContent = "移除";
      remove.hidden = !!item.id || !saved.items.some(i=>i.art===item.art);
      close(box);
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
          S.crisp(canvas,60);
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
          <div class="wear-line"><canvas></canvas><div><strong></strong><input class="wear-name" type="text" maxlength="12" placeholder="起个名字" aria-label="形象的名字" spellcheck="false" hidden><small></small></div></div>
          <div class="wear-line">${button("apply","穿上") }${button("cancel","取消")}${button("delete","移除")}</div>
          <div class="wear-more">${button("edit","继续捏")}${button("copy","复制到像素工坊")}</div>
        </section>
        <small class="wear-current" hidden></small>
      </section>`;
    }
    /* The designer is a fitting room, not a form: every option is a picture of
     * your own doll wearing it. Nothing leaves this page before 做好了. */
    const COATS = ["#f4efe6","#3a3a48","#d9534f","#e8894a","#e9c04f","#6fae62","#4f8fd0","#8f6fd0"];
    const DYES = { hairColor:["#2f2a3a","#5b3a2e","#a8683a","#e3b45f","#f3ead2","#b9bccd","#e58fa8","#7d62c4"],
      eye:["#c9772f","#8a4b2f","#c23f4a","#3f8f7a","#5a8a3c","#4b7fc9","#7d5fc8","#b1488f"], cloth:COATS, accent:COATS, skin:D.SKINS, patch:["#f3b670","#c98a5a","#8d8796","#4a4454","#e9c6c0"] };
    const TABS = [
      ["头发",[["hair",D.HAIRS],["bangs",D.FRINGE]],[["hairColor","发色"]]],
      ["脸",[["glass",{"":"不戴眼镜",on:"眼镜"}]],[["eye","眼睛"],["skin","肤色"]]],
      ["头饰",[["top",D.TOPS]],[["accent","配色"],["cloth","主色"]]],
      ["衣服",[["wear",D.WEAR]],[["cloth","主色"],["accent","配色"]]],
      ["物种",[["body",D.BODY]],[]],
    ], BEAST = [TABS[4],["颜色",[],[["hairColor","毛色"],["patch","花斑"],["eye","眼睛"],["accent","围巾"]]]];
    let draft = null;                                      // kept while the popover is closed
    function designer(node, box, source) {
      const X = global.YqkPixel, k = Math.max(1,devicePixelRatio || 1), q = Math.max(1,Math.round(2*k));
      node.innerHTML = `<div class="wear-line"><button type="button" class="yqk-btn sm plain" data-wear="back" title="回到衣柜">‹ 返回</button><strong>捏一个</strong><button type="button" class="yqk-btn sm plain" data-wear="undo" title="撤销上一步">撤销</button></div>
        <canvas class="doll-stage" title="点一下转身，按住摸摸头"></canvas>
        <div class="doll-tabs" role="tablist"></div>
        <div class="doll-options"></div>
        <div class="wear-controls">${button("random","随机一套")}${button("make","做好了")}</div>`;
      const initial = base() || {kind:"cat",hue:30}, find = name => node.querySelector(name);
      let recipe = source ? recipeOf(source,initial) : draft || recipeOf(null,initial);
      let sheet = null, tab = recipe.body ? "物种" : "头发", raf = 0;
      const past = [];
      const keep = () => { past.push(recipe); if (past.length > 40) past.shift(); };

      // ---- the little stage
      const view = find(".doll-stage"), W = 132, H = 62, g = view.getContext("2d");
      view.width = W*q; view.height = H*q; view.style.width = W*q/k+"px";
      const back = X.canvas(W,H), bg = back.getContext("2d"), box2 = (c,x,y,w,h) => { bg.fillStyle = c; bg.fillRect(x,y,w,h); };
      box2("#4b2a45",0,0,W,H);
      for (let x=0;x<W;x+=8) box2("#412340",x,0,4,46);
      for (let y=0;y<46;y++) { const r = 15+y*.45; box2("rgba(255,214,150,.10)",Math.round(W/2-r),y,Math.round(r*2),1); }
      box2("#c08a52",0,46,W,1); box2("#8a5636",0,47,W,H-47);
      for (let x=3;x<W;x+=13) box2("#74452d",x,48,1,H-48);
      for (const [y,r,c] of [[50,24,"#a96d44"],[51,31,"#b97a4c"],[52,35,"#c98a58"],[53,36,"#cf9260"],[54,35,"#c98a58"],[55,31,"#b97a4c"],[56,24,"#a96d44"]]) box2(c,W/2-r,y,r*2,1);
      for (const side of [0,1]) for (let i=0;i<14;i++) { const x = side ? W-1-i : i, c = ["#4a0f20","#74182c","#a3263b","#c83d4c","#a3263b","#74182c"][i%6]; box2(c,x,0,1,H-6); box2("#d9a04c",x,H-6,1,2); }
      const SPIN = [0,2,3,1], SHOW = [4,5,7,8,9,10,11];
      let face = 0, spin = 0, show = 0, showAt = 0, pat = 0, held = false, tick = 0, next = 60;
      function draw() {
        if (!node.isConnected || node.hidden) { clearInterval(clock); clock = 0; return; }
        if (!sheet) return;
        tick++;
        let row = SPIN[face], col = 1, squash = 0, x = 0;
        if (spin > 0) { row = SPIN[(face + Math.ceil(spin/2)) % 4]; spin--; }
        else if (pat > 0 || held) {
          const beat = X.PAT[Math.floor(tick/1.2) % 5];
          if (!held) pat--; else pat = 8;
          row = sheet.extra ? 12 : 0; col = 0; squash = beat[1]; face = 0;
        } else if (show) { row = show; col = [0,1,2,1][Math.floor((tick-showAt)/2)%4]; if (tick-showAt > 26) { show = 0; next = tick+70+Math.random()*60; } }
        else {
          if (tick > next && !face) { show = SHOW[Math.floor(Math.random()*SHOW.length)]; showAt = tick; }
          if (sheet.extra && !row && tick % 52 < 2) { row = 12; col = 1; }
          squash = Math.sin(tick/6) > .3 ? 1 : 0;
        }
        g.imageSmoothingEnabled = false;
        g.drawImage(back,0,0,W*q,H*q);
        const w = sheet.w, h = sheet.h, left = Math.round(W/2-w/2)+x, foot = 55, sx = col*w, sy = row*h, cut = h-squash;
        g.drawImage(sheet.img,sx,sy,w,24,left*q,(foot-cut)*q,w*q,24*q);
        g.drawImage(sheet.img,sx,sy+24+squash,w,h-24-squash,left*q,(foot-cut+24)*q,w*q,(h-24-squash)*q);
        if (pat > 0 || held) {
          const hand = X.handOf("pat",{skin:X.hex("#ffe3d3"),sleeve:[240,140,110]}).c, beat = X.PAT[Math.floor(tick/1.2) % 5];
          g.drawImage(hand,(W/2-X.GRIP.pat[0]+Math.round(Math.sin(tick/1.6)*2))*q,(foot-h-12+beat[0])*q,hand.width*q,hand.height*q);
        }
      }
      let clock = setInterval(draw,62);
      view.onpointerdown = e => { view.setPointerCapture(e.pointerId); const y = e.offsetY/view.clientHeight; if (y < .55) { held = true; pat = 14; } else { face = (face+1)%4; spin = 0; show = 0; } draw(); };
      view.onpointerup = view.onpointercancel = () => { held = false; };

      // ---- options
      function thumb(canvas,look) {
        const data = D.portrait(look);
        canvas.width = D.W; canvas.height = D.H;
        canvas.getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(data.buffer),D.W,D.H),0,0);
        S.crisp(canvas,50);
      }
      const chosen = (key,id) => key === "glass" ? !!recipe.glass === (id === "on") : (recipe[key] || "") === id;
      // A hood hides every haircut. Choosing hair takes it off, in the picture and for real.
      const wearing = (key,id) => ({...recipe,[key]:key === "glass" ? id === "on" : id,...(key === "hair" && /hood/.test(recipe.top) ? {top:""} : {})});
      let peek = null;                                     // the option under the pointer, tried on the stage
      function hover(look) {
        if (held || peek === look) return;
        peek = look; cancelAnimationFrame(raf);
        raf = requestAnimationFrame(()=>{ sheet = S.compose(look || recipe,true); show = 0; spin = 0; next = tick+90; if (look) face = 0; draw(); });
      }
      function change(key,id) {
        keep();
        recipe = wearing(key,id);
        if (key === "body") { recipe.patch = id && recipe.patch || ""; if (!recipe.patch) delete recipe.patch; }
        paint(true);
      }
      function options() {
        const tabs = recipe.body ? BEAST : TABS;
        if (!tabs.some(t=>t[0]===tab)) tab = "物种";
        find(".doll-tabs").replaceChildren(...tabs.map(([name])=>{
          const b = document.createElement("button");
          b.type = "button"; b.textContent = name; b.dataset.dollTab = name;
          b.setAttribute("role","tab"); b.setAttribute("aria-selected",String(name===tab));
          b.onclick = () => { tab = name; options(); };
          return b;
        }));
        const [,groups,dyes] = tabs.find(t=>t[0]===tab), out = [];
        for (const [key,map] of groups) {
          const grid = document.createElement("div");
          grid.className = "doll-grid"; grid.setAttribute("role","group");
          for (const [id,name] of Object.entries(map)) {
            const b = document.createElement("button"), c = document.createElement("canvas");
            b.type = "button"; b.title = name; b.setAttribute("aria-label",name); b.dataset.pick = key+":"+id;
            b.setAttribute("aria-pressed",String(chosen(key,id)));
            thumb(c,wearing(key,id));
            b.append(c);
            b.onclick = () => change(key,id);
            b.onpointerenter = e => { if (e.pointerType === "mouse" && !chosen(key,id)) hover(wearing(key,id)); };
            b.onpointerleave = () => hover(null);
            grid.append(b);
          }
          out.push(grid);
        }
        for (const [key,name] of dyes) {
          const line = document.createElement("div"), label = document.createElement("span"), own = document.createElement("input");
          line.className = "doll-dye"; label.textContent = name; line.append(label);
          const colors = key === "patch" ? ["",...DYES.patch] : DYES[key];
          for (const value of colors) {
            const b = document.createElement("button");
            b.type = "button"; b.dataset.dye = key+":"+value; b.title = value ? name : "没有花斑"; b.setAttribute("aria-label",b.title);
            b.style.setProperty("--dye",value || "transparent"); b.setAttribute("aria-pressed",String((recipe[key]||"")===value));
            b.onclick = () => { keep(); recipe = {...recipe,[key]:value}; if (!value) delete recipe[key]; paint(true); };
            line.append(b);
          }
          own.type = "color"; own.dataset.recipe = key; own.title = "自己调"; own.setAttribute("aria-label",name+"，自己调");
          own.value = recipe[key] || "#f3b670";
          let first = true;
          own.oninput = () => { if (first) { keep(); first = false; } recipe = {...recipe,[key]:own.value}; paint(false); };
          own.onchange = () => { first = true; options(); };
          line.append(own);
          out.push(line);
        }
        find(".doll-options").replaceChildren(...out);
      }
      /** Redraw the doll now, and the pictures below unless a colour is being dragged. */
      function paint(all) {
        draft = recipe; peek = null;
        find("[data-wear=undo]").disabled = !past.length;
        cancelAnimationFrame(raf);
        raf = requestAnimationFrame(()=>{ sheet = S.compose(recipe,true); if (all) { spin = 8; show = 0; next = tick+90; } draw(); });
        if (all) options();
      }
      const pick = opts => { const keys = Object.keys(opts); return keys[Math.floor(Math.random()*keys.length)]; };
      find("[data-wear=undo]").onclick = () => { if (past.length) { recipe = past.pop(); paint(true); } };
      find("[data-wear=random]").onclick = () => {
        keep();
        const hue = Math.floor(Math.random()*360), body = Math.random() < .14 ? pick(D.BODY) : "";
        const hair = DYES.hairColor, eye = DYES.eye;
        recipe = { ...D.preset(pick(D.PRESETS),hue),body,hair:pick(D.HAIRS),top:pick(D.TOPS),bangs:pick(D.FRINGE),
          wear:pick(D.WEAR),hairColor:hair[Math.floor(Math.random()*hair.length)],eye:eye[Math.floor(Math.random()*eye.length)],glass:Math.random()<.22 };
        if (!body) delete recipe.patch;
        paint(true);
      };
      find("[data-wear=back]").onclick = () => close(box);
      find("[data-wear=make]").onclick = async () => {
        const picked = {...recipe}, sprite = S.compose(picked);
        try {
          const item = await image(sprite.img.toDataURL("image/png").split(",")[1]);
          if (box.isConnected && live()) { close(box); askShare(box,{...item,id:"",name:"自制形象",recipe:picked},sprite); }
        } catch (err) { notify("warn",err.message || "请调整搭配后再试"); }
      };
      paint(true);
    }
    /** The popover shows the fitting room alone, so nothing else needs scrolling past. */
    function open(box,source) {
      const node = box.querySelector(".wear-doll");
      box.querySelector(".wear-confirm").hidden = true;
      node.hidden = false;
      box.parentElement.classList.add("designing");
      designer(node,box,source);
      box.parentElement.scrollTop = 0;
    }
    function close(box) {
      const node = box.querySelector(".wear-doll");
      node.hidden = true;
      node.replaceChildren();
      box.parentElement.classList.remove("designing");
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
        open(box,focused.recipe);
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
        ++intent;
        open(box);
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
      get worn(){ return saved.picked?.id || ""; },          // 穿着市场里的哪一套
      get pixel(){return saved.pixel;},
      destroy(){dead=true; ++generation; ++seq; ++renderId; clearTimeout(timer); peers.clear(); panel=mine=focused=null;}
    };
  }
  global.YqkCloset={mount};
})(window);
