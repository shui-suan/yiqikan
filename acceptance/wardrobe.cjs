const fs = require("node:fs"), path = require("node:path");
const { spawn } = require("node:child_process");
const readline = require("node:readline");
const {test}=require("node:test");
const {pathToFileURL}=require("node:url");
const assert=require("node:assert/strict");
const { chromium } = require(require.resolve("playwright-core", {
  paths: [__dirname, path.join(process.env.TEMP || ".", "yiqikan-ui-gpt-playwright")],
}));
const root = path.resolve(__dirname, "..");
const ui = path.resolve(root, "desktop/app/ui/preview.html");
const api = `
import json, sys, tempfile
sys.path.insert(0, "scripts/yiqikan")
from yqk.market.service import Market
from yqk.common import BridgeError
from yqk import avatar
with tempfile.TemporaryDirectory() as d:
    api = Market(d)
    for line in sys.stdin:
        method, args = json.loads(line)
        try:
            if method == "import":
                result = avatar.inspect(args["png"], importing=True)
            else:
                result = api.dispatch(method, args)[0]
            print(json.dumps({"data":result}),flush=True)
        except BridgeError as e:
            print(json.dumps({"error":str(e)}),flush=True)
`;
async function setup(t) {
  const server = spawn(process.env.YQK_PYTHON || "python", ["-B","-X","utf8","-u","-c",api],
    {cwd:root, stdio:["pipe","pipe","inherit"],windowsHide:true});
  const done = new Promise(r=>server.once("exit",r));
  const queue=[];
  readline.createInterface({input:server.stdout}).on("line",line=>queue.shift()(JSON.parse(line)));
  const ask = async (action,data={})=>{
    const res = await new Promise(resolve=>{
      queue.push(resolve);
      server.stdin.write(JSON.stringify([action,data])+"\n");
    });
    if(res.error)throw new Error(res.error);
    return res.data;
  };
  const id="yiqikan.petal";
  const info=await ask("detail",{id});
  await ask("install",{id,version:info.manifest.version,grants:["hall.avatar"],revision:info.revision,sha256:info.sha256});
  const item=await ask("avatar",{id});
  const browser=await chromium.launch({channel:"msedge",headless:true,
    args:["--disable-background-networking","--disable-extensions","--no-first-run"]});
  const context=await browser.newContext({viewport:{width:1280,height:800},locale:"zh-CN"});
  const p=await context.newPage();
  p.setDefaultTimeout(5000);
  const errors=[];
  p.on("pageerror",e=>errors.push(e.message));
  await p.route(/^https?:/,r=>{errors.push("unexpected network");return r.abort();});
  t.after(async()=>{ await browser.close();server.stdin.end();assert.equal(await done,0);assert.deepEqual(errors,[]); });
  await p.exposeFunction("localCatalog", ask);
  await p.goto(pathToFileURL(ui).href+"#hall");
  await p.waitForFunction(()=>YqkPreview.app.hall?.stage?.actors.size>1);
  // Only collect room calls here. The multiplayer tests use real servers.
  await p.evaluate(()=>{
    const {mock,app}=YqkPreview;
    const old=mock.request.bind(mock);
    window.sent=[];
    window.view = app.hall;
    window.room = app.getState().room;
    window.changed = () => mock.hostEvent("plugin.event",{plugin_id:"market",name:"changed",data:{}});
    window.me = () => view.stage.actors.get(room.me);
    mock.request=(method,d)=>{
      if(method==="window.copy_text") {window.transfer=d.text;return Promise.resolve({});}
      if(method.startsWith("market."))return window.localCatalog(method.slice(7),d);
      if(d?.plugin_id==="hall" && d.action==="import")return window.localCatalog("import",d.args);
      if(d?.plugin_id==="sync" && ["room.art_put","room.look"].includes(d.action)) {
        sent.push(d);
        return Promise.resolve({});
      }
      return old(method,d);
    };
    room.session="abc";
    room.art=true;
    view.update();
  });
  const click=key=>p.locator('[data-wear="'+key+'"]').click();
  const shot=async(name,sel="#yqk-tools")=>{
    if(process.env.YQK_FIGURE_SHOTS) await p.locator(sel).screenshot({path:path.join(process.env.YQK_FIGURE_SHOTS,name+".png"),animations:"disabled"});
  };
  await p.click("#yqk-btn-hall");
  await p.locator("[data-costume]").first().waitFor();
  return {p,item,ask,click,shot};
}
test("衣柜里试穿不外发，确认后才同步，撤权和停用及时生效",{timeout:40000},async t=>{
  const {p,item,ask,click,shot}=await setup(t);
  const option=p.locator('[data-costume="'+item.art+'"]');
  await shot("wear-list");
  await option.click();
  await p.locator(".wear-confirm:visible").waitFor();
  await shot("wear-try");
  assert.equal(await p.evaluate(()=>sent.filter(d=>d.action==="room.art_put").length),0);
  await click("apply");
  await p.waitForFunction(art=>me().art===art && sent.at(-1)?.args.look?.art===art,item.art);
  assert.deepEqual(await p.evaluate(()=>sent.filter(d=>d.action==="room.art_put").map(d=>[d.args.art,d.args.room_session])),[[item.art,"abc"]]);
  await p.waitForTimeout(250);
  await p.click("#yqk-btn-hall");
  await p.keyboard.press("4");
  await p.waitForTimeout(470);
  await shot("wear-hall",".hall");
  await p.click("#yqk-btn-hall");
  await option.click();
  await ask("toggle",{id:item.id,revision:item.revision,enabled:false});
  await p.evaluate(()=>changed());
  await p.waitForFunction(()=>!me().art && sent.at(-1)?.args.look===null);
  await option.waitFor({state:"detached"});
  assert.equal(await p.locator(".wear-confirm:visible").count(),0);
  await p.evaluate(()=>{YqkPreview.app.getState().plugins.find(x=>x.plugin_id==="hall").enabled=false;view.update();});
  await p.waitForFunction(()=>view.view==="off" && document.querySelector("#yqk-btn-hall").hidden);
  await p.keyboard.press("h");
  assert.equal(await p.evaluate(()=>view.view),"off");
});
test("捏人、换色、导入、回退与反复打开时没有重复发送",{timeout:40000},async t=>{
  const {p,click,shot,ask}=await setup(t);
  for(let i=0;i<3;i++) {await p.click("#yqk-btn-hall");await p.click("#yqk-btn-hall");}
  const tab=name=>p.locator('[data-doll-tab="'+name+'"]').click();
  const picked=(key,id)=>p.locator('[data-pick="'+key+":"+id+'"]').getAttribute("aria-pressed");
  await click("create");
  // Only the fitting room is left in the popover.
  assert.equal(await p.locator(".hall-picks:visible, [data-hall-view]:visible").count(),0);
  await tab("头饰");
  await p.click('[data-pick="top:hood"]');
  await tab("头发");
  await p.click('[data-pick="hair:twin"]');             // a hood hides every haircut, so it comes off
  await p.fill('[data-recipe="hairColor"]',"#4c3678");
  await p.locator('[data-recipe="hairColor"]').dispatchEvent("change");
  await tab("头饰");
  assert.equal(await picked("top",""),"true");
  await p.click('[data-pick="top:fox"]');
  await tab("衣服");
  await p.click('[data-pick="wear:yukata"]');
  await tab("脸");
  await p.click('[data-pick="glass:on"]');
  // Undo steps back one choice at a time, a dragged colour counts as one.
  await click("undo");
  assert.equal(await picked("glass","on"),"false");
  await p.click('[data-pick="glass:on"]');
  await p.waitForTimeout(200);
  await shot("wear-doll");
  await click("make");
  await p.locator(".wear-confirm:visible").waitFor();
  assert.equal(await p.locator("[data-hall-view]:visible").count(),3);
  await p.fill(".wear-name","夏祭小狐");
  await click("copy");
  const data = await p.evaluate(()=>transfer);
  assert.match(data,/^YQK-AVATAR-1\/iVBORw0KGgo[\w+/=]+$/);
  const atelier = await p.context().newPage();
  await atelier.goto(pathToFileURL(path.resolve(root,"tools/avatar_studio.html")).href);
  await atelier.waitForFunction(()=>!!document.getElementById("pid").value);
  await atelier.evaluate(text=>{
    const dt=new DataTransfer();
    dt.setData("text/plain",text);
    document.dispatchEvent(new ClipboardEvent("paste",{clipboardData:dt}));
  },data);
  await atelier.waitForFunction(()=>document.getElementById("name").value==="我的像素伙伴");
  assert(await atelier.evaluate(()=>document.getElementById("message").textContent.includes("12 行")));
  // Export a real package. Reimport it and compare every RGBA pixel, even
  // when the file encoding changes from RGBA to indexed PNG.
  const waiting=atelier.waitForEvent("download",{timeout:4000});
  await atelier.click("#pack");
  const download=await waiting;
  const raw=fs.readFileSync(await download.path(),"utf8"), pack=JSON.parse(raw);
  const d=await ask("inspect",{package:raw});
  await ask("install",{package:raw,id:pack.id,version:pack.version,grants:["hall.avatar"],revision:d.revision,sha256:d.sha256});
  const installed=await ask("avatar",{id:pack.id});
  assert(await p.evaluate(async ([a,b])=>{
    const [x,y]=await Promise.all([YqkSprites.decode(a),YqkSprites.decode(b)]);
    return x.rows===12 && x.img.toDataURL()===y.img.toDataURL();
  },[data.slice("YQK-AVATAR-1/".length),installed.png]));
  await atelier.close();
  await click("apply");
  await p.waitForFunction(()=>sent.at(-1)?.args.look?.art && me().art);
  assert.equal(await p.evaluate(()=>sent.filter(d=>d.action==="room.art_put").length),1);
  await p.locator(".wear-list [data-costume][aria-pressed=true]").click();
  await click("edit");
  assert.equal(await p.inputValue('[data-recipe="hairColor"]'),"#4c3678");
  assert.equal(await picked("hair","twin"),"true");
  await tab("脸");
  assert.equal(await picked("glass","on"),"true");
  await click("back");
  assert.match(await p.locator(".wear-current").textContent(),/夏祭小狐/);
  // The name is only for this wardrobe. It never travels with the picture.
  assert.equal(await p.evaluate(()=>JSON.stringify(sent).includes("夏祭小狐")),false);
  await p.click('[data-hall-kind="cap"]');
  await p.waitForFunction(()=>!me().art && sent.at(-1)?.args.look?.kind==="cap");
  const png=JSON.parse(fs.readFileSync(path.resolve(root,"market/templates/avatar.yqk.json"))).png;
  await p.locator(".wear-file").setInputFiles({name:"local.png",mimeType:"image/png",buffer:Buffer.from(png,"base64")});
  await p.locator(".wear-confirm:visible").waitFor();
  await click("apply");
  await p.waitForFunction(()=>sent.at(-1)?.args.look?.art && me().art);
  assert.equal(await p.evaluate(()=>sent.filter(d=>d.action==="room.art_put").length),2);
  await click("classic");
  await p.waitForFunction(()=>!me().art && sent.at(-1)?.args.look?.kind==="cap");
  assert.equal(await p.evaluate(()=>JSON.parse(localStorage["yqk.closet.v1"]).items.length),2);
  await p.setViewportSize({width:640,height:480});
  await p.waitForTimeout(180);
  assert.equal(await p.locator("#yqk-tools").evaluate(m=>m.scrollWidth<=m.clientWidth),true);
});

test("从市场穿上要确认，四向行走图没有动作时仍能辨认轮盘",{timeout:30000},async t=>{
  const {p,item}=await setup(t);
  // 衣柜里点「去市场」，直接翻到形象那一页
  await p.locator('[data-wear="market"]:visible').click();
  await p.locator('[data-tab="avatars"][aria-pressed="true"]').waitFor();
  await p.locator('.mk-tile[data-market-id="'+item.id+'"]').click();
  await p.locator('[data-mk="wear"]').click();
  await p.waitForSelector(".mk-confirm");
  assert.equal(await p.evaluate(()=>sent.filter(d=>d.args?.look?.art).length),0);
  await p.locator('[data-mk="confirm-wear"]').click();
  await p.waitForFunction(art=>me().art===art && sent.at(-1)?.args.look?.art===art,item.art);
  // 回到列表，正在穿的那套有记号。另一扇窗脱下来，这里也跟着变
  await p.locator('[data-mk="back"]').click();
  await p.locator('.mk-tile[data-state="worn"][data-market-id="'+item.id+'"]').waitFor();
  await p.evaluate(()=>{
    localStorage.setItem("yqk.closet.v1",JSON.stringify({picked:null,items:[],pixel:true}));
    dispatchEvent(new StorageEvent("storage",{key:"yqk.closet.v1",newValue:"1"}));
  });
  await p.locator('.mk-tile[data-state="on"][data-market-id="'+item.id+'"]').waitFor();
  const png=JSON.parse(fs.readFileSync(path.resolve(root,"market/templates/avatar.yqk.json"))).png;
  assert.deepEqual(await p.evaluate(async png=>{
    const s=await YqkSprites.decode(png),d=document.createElement("canvas").getContext("2d");
    return [s.rows,YqkSprites.reaction(d,s,"laugh",24,24,48)];
  },png),[4,false]);
  // 兔耳朵顶到格子上沿，缩成小图标也要留全
  assert.deepEqual(await p.evaluate(()=>{
    const s=YqkSprites.preset({kind:"bunny",hue:25}),d=Object.assign(document.createElement("canvas"),{width:37,height:37}).getContext("2d");
    YqkSprites.reaction(d,s,"laugh",18.5,18.5,37);
    const line=(g,x,y)=>g.getImageData(x,y,37,1).data.join();
    return [s.tops[4],line(d,0,0)===line(s.img.getContext("2d"),s.w+5,4*s.h)];
  }),[0,true]);
});

test("朋友从中间离开或加座、切换坐席和缩放时图格不相穿，默契字样不压着人、也不进画面",{timeout:60000},async t=>{
  const {p}=await setup(t);
  await p.clock.install();
  await p.evaluate(()=>{
    const stage=YqkStage.mount(document.body,{dpr:()=>1.25});
    window.foyer=stage;
    window.scene=(w,h,view="room")=>stage.tell({t:"scene",box:{x:0,y:0,w,h},
      pic:{x:8,y:12,w:w-16,h:h-110},view,playing:true,house:.4,open:1});
    window.roster=(names)=>stage.tell({t:"seats",list:[...names].map(name=>({name,state:"watch"}))});
    const c=stage.box.querySelector(".hall-row").getContext("2d"),air=stage.box.querySelector(".hall-air").getContext("2d");
    const clear=c.clearRect.bind(c),image=c.drawImage.bind(c),write=YqkPixel.text,paste=air.drawImage.bind(air);
    const sample=window.sample={overlaps:{},uneven:0,crossed:0,walked:0,draws:0,labels:0,blocked:0};
    // Columns and rows that really hold paint. Empty margins may overlap.
    const solid=(img,sx,sy,sw,sh)=>{
      const d=img.getContext("2d").getImageData(sx,sy,sw,sh).data;
      let l=sw,r=-1,t=sh,b=-1;
      for(let i=3;i<d.length;i+=4)if(d[i]){const p=i>>2,x=p%sw,y=p/sw|0;l=Math.min(l,x);r=Math.max(r,x);t=Math.min(t,y);b=Math.max(b,y);}
      return r<0?null:[l,t,r+1,b+1];
    };
    let row=[];
    c.clearRect=(...a)=>{row=[];clear(...a);};
    c.drawImage=(...a)=>{
      if(a.length===9){
        const [img,sx,sy,sw,sh,X,Y,W,H]=a,who=[...stage.actors.values()].find(m=>m.lit?.c===img),paint=solid(img,sx,sy,sw,sh);
        const q=W/sw;
        // One drawn dot is a whole number of screen dots, the same both ways.
        if(q!==H/sh||q%1||X%1||Y%1||c.globalAlpha!==1)sample.uneven++;
        const seated=!!who&&!who.walk;
        if(!seated){sample.walked++;if(row.some(b=>b.seated))sample.crossed++;}
        if(paint&&seated)for(const b of row)if(b.seated&&b.img!==img) {
          const dx=Math.min(X+paint[2]*q,b.r)-Math.max(X+paint[0]*q,b.l);
          const dy=Math.min(Y+paint[3]*q,b.b)-Math.max(Y+paint[1]*q,b.t);
          if(dx>1 && dy>1) sample.overlaps[phase]=Math.max(dx,sample.overlaps[phase]||0);
        }
        if(paint)row.push({img,seated,l:X+paint[0]*q,r:X+paint[2]*q,t:Y+paint[1]*q,b:Y+paint[3]*q});
        sample.draws++;
      }
      return image(...a);
    };
    const labels=new WeakSet();
    YqkPixel.text=(text,...a)=>{const got=write(text,...a);if(text.includes("默契"))labels.add(got);return got;};
    air.drawImage=(...a)=>{
      if(labels.has(a[0])){
        const [l,t,r,b]=[a[1],a[2],a[1]+a[3],a[2]+a[4]].map(v=>v/1.25),{pic,view}=stage.state;
        for(const m of stage.actors.values()) if(m.spot && r>m.spot.top[0]-26 && l<m.spot.top[0]+26 && b>m.spot.top[1])sample.blocked++;
        if(view==="room" && t<pic.y+pic.h*.96)sample.blocked++;
        sample.labels++;
      }
      return paste(...a);
    };
    window.phase="开场";scene(880,520);roster("甲乙丙");
  });
  await p.clock.runFor(480);
  await p.evaluate(()=>{phase="离座";roster("甲丙");});
  await p.clock.runFor(1600);
  await p.evaluate(()=>{phase="加座";roster("甲乙丙");});
  // Status updates should not restart the entrance, or an active friend never settles.
  for (let i=0;i<8;i++) {
    await p.clock.runFor(400);
    await p.evaluate(()=>roster("甲乙丙"));
  }
  assert.equal(await p.evaluate(()=>!!foyer.actors.get("乙").walk),false);
  await p.evaluate(()=>{phase="摸头";foyer.tell({t:"act",from:"甲",a:"pat",to:"丙"});});
  await p.clock.runFor(480);
  assert.equal(await p.evaluate(()=>!!foyer.actors.get("甲").mood.reach),false);
  assert(await p.evaluate(()=>foyer.actors.get("丙").press>0),"手按下去，脑袋要扁");
  await p.evaluate(()=>{
    phase="默契";
    for(const from of "甲乙丙")foyer.tell({t:"act",from,a:"laugh"});
    foyer.tell({t:"scene",bars:{top:42,bottom:96}});
  });
  await p.clock.runFor(600);
  await p.evaluate(()=>{phase="换座";foyer.tell({t:"scene",bars:{top:0,bottom:0}});scene(540,360,"front");});
  await p.clock.runFor(700);
  await p.evaluate(()=>{phase="放大";scene(1280,800);});
  await p.clock.runFor(700);
  await p.evaluate(()=>{phase="连进连出";roster("甲乙丁戊");});
  await p.clock.runFor(160);
  await p.evaluate(()=>roster("甲乙丙丁"));
  await p.clock.runFor(3200);
  const measured=await p.evaluate(()=>{
    const names=Array.from(foyer.actors.keys()).sort();
    foyer.destroy();return {...sample,names};
  });
  assert.deepEqual(measured.names,Array.from("甲乙丙丁").sort());
  assert(measured.draws>350 && measured.labels>10,JSON.stringify(measured));
  assert.equal(measured.blocked,0);
  assert.deepEqual(measured.overlaps,{});
  assert.deepEqual([measured.uneven,measured.crossed],[0,0],"格子要一样大，走路的人在别人身后");
  assert(measured.walked>20,JSON.stringify(measured));
});

test("连传只显示最新计数，定向投递不算默契，换房同名也不接收上局延迟动画",{timeout:30000},async t=>{
  const {p}=await setup(t);
  await p.clock.install();
  await p.evaluate(()=>{
    const hall=window.theater=YqkStage.mount(document.body);
    hall.tell({t:"scene",box:{x:0,y:0,w:640,h:400},pic:{x:35,y:10,w:570,h:305},playing:true});
    window.enter=scope=>hall.tell({t:"seats",scope,list:[{name:"甲"},{name:"乙"}]});
    enter(1);
    const air=hall.box.querySelector(".hall-air").getContext("2d");
    const clear=air.clearRect.bind(air),write=YqkPixel.text;
    window.observed={labels:[],simultaneous:0};
    let inFrame=0;
    air.clearRect=(...args)=>{inFrame=0;return clear(...args);};
    YqkPixel.text=(s,...a)=>{
      if(/默契|接力/.test(s)){
        if(!observed.labels.includes(s))observed.labels.push(s);
        observed.simultaneous=Math.max(++inFrame,observed.simultaneous);
      }
      return write(s,...a);
    };
    window.volley=(from,to,relay)=>{
      hall.tell({t:"act",from,to,a:"popcorn"});
      if(relay>1)hall.tell({t:"relay",from,to,relay});
    };
  });
  await p.clock.runFor(150);
  await p.evaluate(()=>volley("甲","乙",1));
  await p.clock.runFor(450);
  await p.evaluate(()=>volley("乙","甲",2));
  await p.clock.runFor(400);
  await p.evaluate(()=>volley("甲","乙",3));
  await p.clock.runFor(1250);
  await p.evaluate(()=>{volley("乙","甲",4);enter(2);});
  await p.clock.runFor(1500);
  const result=await p.evaluate(()=>{theater.destroy();return observed;});
  assert.deepEqual(result,{labels:["接力×2","接力×3"],simultaneous:1});
});
