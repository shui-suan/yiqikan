// 用无头 Edge 验收本地工坊，可选参数指向解压后的工坊目录。
const fs = require("node:fs"), path = require("node:path"), assert = require("node:assert/strict");
const {pathToFileURL} = require("node:url");
const {execFileSync} = require("node:child_process");
const {chromium} = require("playwright-core");
const root = path.resolve(process.argv[2] || path.join(__dirname, ".."));
const shots = process.env.YQK_DAN_QA;
const channel = process.env.YQK_DAN_BROWSER === "chrome" ? "chrome" : "msedge";
const presets = JSON.parse(fs.readFileSync(path.join(root, "双行弹幕.yqk.json"),"utf8"));
const sofa = JSON.parse(fs.readFileSync(path.join(root, "客厅大字.yqk.json"),"utf8"));

async function run(){
  const browser=await chromium.launch({channel,headless:true,args:["--disable-background-networking","--disable-extensions","--disable-gpu","--no-first-run"]});
  try {
    const p=await browser.newPage({viewport:{width:1180,height:820},locale:"zh-CN",colorScheme:"light",offline:true});
    const errors=[], exports=[];
    p.setDefaultTimeout(3000);
    p.on("pageerror",e=>errors.push(e.message));
    p.on("console",m=>{if(m.type()==="error") errors.push(m.text())});
    await p.route(/^https?:/,r=>{errors.push(r.request().url());return r.abort()});
    await p.goto(pathToFileURL(path.join(root,"弹幕工坊.html")).href);
    const shot = async name => {
      if(!shots) return;
      fs.mkdirSync(shots,{recursive:true});
      await p.screenshot({path:path.join(shots,name+".png"),fullPage:true});
    };
    const selected = async (group, key) => p.locator("#"+group+" [aria-pressed=true]").getAttribute("data-"+key);
    async function drop(json) {
      await p.evaluate(text => {
        const dataTransfer=new DataTransfer();
        for (const json of [text].flat()) dataTransfer.items.add(new File([json],"预设.yqk.json",{type:"application/json"}));
        for (const type of ["dragover","drop"]) {
          const event=new DragEvent(type,{dataTransfer,bubbles:true,cancelable:true});
          if(document.querySelector("#stage").dispatchEvent(event)) throw new Error(type+" 未拦截");
          if(document.querySelector("#drop").hidden !== (type==="drop")) throw new Error("拖放指引未切换");
        }
      },json);
    }
    const file = (body,name="测试.yqk.json") => ({name,mimeType:"application/json",buffer:Buffer.from(body)});
    const snapshot = () => p.evaluate(()=>[...document.querySelectorAll("#settings input,#name")].map(el=>el.value));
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
      if (!exports.some(f=>f.text===data)) exports.push({text:data,rows:n});
      return JSON.parse(data);
    }
    const checkWidth=async ()=>{
      assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    };
    await checkWidth();
    assert.equal(await selected("theme","theme"),"light");
    assert.equal(await selected("scenes","scene"),"dark");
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
    const picker=p.waitForEvent("filechooser");
    await p.click("#import");
    await (await picker).setFiles(path.join(root,"客厅大字.yqk.json"));
    await p.waitForFunction(()=>document.querySelector("#name").value==="客厅大字");
    // Compare gradients at the source, independent of OS compositing.
    const stage=()=>p.locator("#stage stop").evaluateAll(stops=>stops.map(n=>getComputedStyle(n).stopColor));
    const dark=await stage();
    await shot("01-warm-night");
    await p.click("#theme [data-theme=dark]");
    assert.equal(await selected("theme","theme"),"dark");
    assert.deepEqual(await stage(),dark,"外观切换改变了视频预览");
    await p.click("#scenes [data-scene=light]");
    const light=await stage();
    assert.notDeepEqual(light,dark);
    await shot("02-dark-day");
    await p.click("#scenes [data-scene=vivid]");
    assert.equal(await selected("scenes","scene"),"vivid");
    const vivid=await stage();
    assert.notDeepEqual(vivid,dark);
    assert.notDeepEqual(vivid,light);
    await shot("03-dark-vivid");
    const loaded=await save(3);
    assert.deepEqual(loaded.defaults,sofa.defaults);
    assert.notEqual(loaded.id,sofa.id);
    assert.equal(loaded.author,"本地制作");
    assert.deepEqual(loaded.permissions,["danmaku.style"]);
    await p.click("#scenes [data-scene=light]");
    assert.deepEqual(await save(3),loaded);
    await p.fill("#size","64");
    await p.click("#reset");
    assert.deepEqual(await save(3),loaded);
    await drop(JSON.stringify(presets));
    await p.waitForFunction(()=>document.querySelector("#name").value==="双行弹幕");
    await p.fill("#size","46");
    const revised=await save(2);
    assert.deepEqual(revised.defaults,{...presets.defaults,size:46});
    await p.click("[data-key=base]");
    await drop(JSON.stringify(revised));
    await p.waitForFunction(()=>document.querySelector("#size").value==="46");
    assert.deepEqual(await save(2),revised);
    const precise={...presets,name:"手写参数🎬",defaults:{size:40,area:.3055,duration:8.125,opacity:.67592}};
    await p.setInputFiles("#file",file("\ufeff"+JSON.stringify(precise)));
    await p.waitForFunction(()=>document.querySelector("#name").value==="手写参数🎬");
    assert.deepEqual((await save(6)).defaults,precise.defaults);
    await p.fill("#size","39");
    assert.deepEqual((await save(7)).defaults,{...precise.defaults,size:39});
    const unchanged=await snapshot(), json=JSON.stringify(precise);
    const bad=[
      file(json,"非预设.json"),file(""),file(Buffer.from([0xf0,0xc0])),file(json.padEnd(8193)),
      [json,json],file("{"),file("null"),file("[]"),
      file(json.replace('"schema":1','"schema":1.0')),file(json.replace('"size":40','"size":40.0')),
      file(json.replace('"size":40','"size":20,"s\\u0069ze":40')),
      file(json.replace('"area":0.3055','"area":1e3000')),
      ...[{schema:2},{kind:"theme"},{version:"1.02.0"},{name:"<svg onload=alert(1)>"},
          {author:"\u202e"},{script:"void 0"},{id:"local/unsafe"},{api:{min:2,max:2}},
          {permissions:["danmaku.style","ui.theme"]},{permissions:[]},
          ...[{area:"0.5"},{size:19},{duration:21},{opacity:true},{area:.09},{opacity:1.2},{key:"value"}]
            .map(extra=>({defaults:{...precise.defaults,...extra}}))
         ].map(extra=>file(JSON.stringify({...precise,...extra})))
    ];
    for (const sample of bad) {
      await p.fill("#name",unchanged.at(-1));
      if(Array.isArray(sample)) await drop(sample);
      else await p.setInputFiles("#file",sample);
      await p.waitForSelector("#message.error");
      assert.deepEqual(await snapshot(),unchanged);
    }
    await p.setInputFiles("#file",file(json.padEnd(8192-Buffer.byteLength(json)+json.length)));
    await p.waitForFunction(()=>document.querySelector("#size").value==="40");
    await p.click("#toggle");
    await p.evaluate(()=>window.firstComment=document.querySelector("#comments text"));
    await p.click("#scenes [data-scene=dark]");
    assert.ok(await p.evaluate(()=>firstComment===document.querySelector("#comments text") && firstComment.getAnimations().length===1));
    await p.click("#toggle");
    await p.click("#theme [data-theme=light]");
    await p.click("#scenes [data-scene=light]");
    await shot("04-warm-day");
    for (const w of [1021,910,846,760,501,390,320]) {
      await p.setViewportSize({width:w,height:760});
      await checkWidth();
    }
    await p.setViewportSize({width:360,height:760});
    await checkWidth();
    await shot("05-mobile");
    assert.deepEqual(errors,[]);
    console.log(channel, "文件选择、拖入再导、8 KiB 边界、"+bad.length+" 组拒绝、双主题、三种背景与窄屏通过。");
    execFileSync("python",["-I","-B","-X","utf8",path.join(__dirname,"check_presets.py"),"--exports"],
      {input:Buffer.from(JSON.stringify(exports)),windowsHide:true,stdio:["pipe","inherit","inherit"]});
  } finally {await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1});
