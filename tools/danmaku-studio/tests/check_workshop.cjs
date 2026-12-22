// 用无头 Edge 验收本地工坊，可选参数指向解压后的工坊目录。
const fs = require("node:fs"), path = require("node:path"), assert = require("node:assert/strict");
const {pathToFileURL} = require("node:url");
const {execFileSync} = require("node:child_process");
const {chromium} = require("playwright-core");
const root = path.resolve(process.argv[2] || path.join(__dirname, ".."));
const presets = JSON.parse(fs.readFileSync(path.join(root, "双行弹幕.yqk.json"),"utf8"));
const sofa = JSON.parse(fs.readFileSync(path.join(root, "客厅大字.yqk.json"),"utf8"));

async function run(){
  const browser=await chromium.launch({channel:"msedge",headless:true,args:["--disable-background-networking","--disable-extensions","--disable-gpu","--no-first-run"]});
  try {
    const p=await browser.newPage({viewport:{width:1180,height:820},locale:"zh-CN",colorScheme:"light",offline:true});
    const errors=[], exports=[];
    p.setDefaultTimeout(3000);
    p.on("pageerror",e=>errors.push(e.message));
    p.on("console",m=>{if(m.type()==="error") errors.push(m.text())});
    await p.route(/^https?:/,r=>{errors.push(r.request().url());return r.abort()});
    await p.goto(pathToFileURL(path.join(root,"弹幕工坊.html")).href);
    const rows=()=>p.locator("#comments text").count();
    async function save(n) {
      assert.equal(await rows(),n);
      assert.ok(await p.evaluate(()=>{
        const box=document.querySelector("#stage").getBoundingClientRect();
        return [...document.querySelectorAll("#comments text")].every(t=>{
          const r=t.getBoundingClientRect();
          return r.left>=box.left && r.right<=box.right;
        });
      }));
      const pending=p.waitForEvent("download");
      await p.click("#export");
      const file=await pending;
      assert.match(file.suggestedFilename(),/\.yqk\.json$/);
      const data=fs.readFileSync(await file.path(),"utf8");
      exports.push({text:data,rows:n});
      return JSON.parse(data);
    }
    const checkWidth=async ()=>{
      assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    };
    await checkWidth();
    const duo=await save(2);
    assert.equal(duo.name,"我的双行弹幕");
    assert.deepEqual(duo.defaults,presets.defaults);
    assert.notEqual(duo.id,presets.id);
    await p.click("#toggle");
    const position=()=>p.evaluate(()=>document.querySelector("#comments text").getBoundingClientRect().x);
    const x=await position();
    await p.waitForFunction(x=>document.querySelector("#comments text").getBoundingClientRect().x<x-1,x);
    await p.click("#toggle");
    assert.equal(await p.evaluate(()=>document.getAnimations().length),0);
    await p.click("[data-key=sofa]");
    await p.emulateMedia({colorScheme:"dark",reducedMotion:"reduce"});
    await checkWidth();
    assert.deepEqual((await save(3)).defaults,sofa.defaults);
    await p.click("[data-key=base]");
    await save(9);
    for(const name of ["   ","<bad>","A\u202eB"]) {
      await p.fill("#name",name);
      await p.click("#export");
      assert.ok(await p.locator("#message.error").count());
    }
    await p.fill("#name","我的自制 试/作");
    for(const [key,num] of Object.entries({size:20,area:100,duration:4.5,opacity:10})) await p.fill("#"+key,String(num));
    assert.deepEqual((await save(45)).defaults,{size:20,duration:4.5,area:1,opacity:.1});
    for(const [key,num] of Object.entries({size:80,area:10,duration:20,opacity:100})) await p.fill("#"+key,String(num));
    await save(1);
    await p.click("#reset"); assert.equal(await rows(),9);
    await p.setViewportSize({width:360,height:760});
    await checkWidth();
    assert.deepEqual(errors,[]);
    execFileSync("python",["-I","-B","-X","utf8",path.join(__dirname,"check_presets.py"),"--exports"],
      {input:Buffer.from(JSON.stringify(exports)),windowsHide:true,stdio:["pipe","inherit","inherit"]});
  } finally {await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1});
