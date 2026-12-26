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
  const p=await browser.newPage({viewport:{width:1280,height:800},locale:"zh-CN"});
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
  const {p,click,shot}=await setup(t);
  for(let i=0;i<3;i++) {await p.click("#yqk-btn-hall");await p.click("#yqk-btn-hall");}
  await click("create");
  await p.selectOption('[data-recipe="hair"]',"twin");
  await p.selectOption('[data-recipe="top"]',"fox");
  await p.selectOption('[data-recipe="wear"]',"yukata");
  await p.fill('[data-recipe="hairColor"]',"#4c3678");
  await p.check('[data-recipe="glass"]');
  await p.waitForTimeout(200);
  await shot("wear-doll");
  await click("make");
  await p.locator(".wear-confirm:visible").waitFor();
  await click("apply");
  await p.waitForFunction(()=>sent.at(-1)?.args.look?.art && me().art);
  assert.equal(await p.evaluate(()=>sent.filter(d=>d.action==="room.art_put").length),1);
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
