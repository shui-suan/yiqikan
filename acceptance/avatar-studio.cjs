// Headless, synthetic local images only. YQK_AVATAR_STUDIO_SHOT is an
// optional absolute path for a screenshot of the actual offline editor.
const fs = require("node:fs");
const path = require("node:path");
const {execFileSync} = require("node:child_process");
const {pathToFileURL} = require("node:url");
const {test} = require("node:test");
const assert = require("node:assert/strict");
const {chromium} = require(require.resolve("playwright-core", {
  paths: [__dirname, path.join(process.env.TEMP || ".", "yiqikan-ui-gpt-playwright")],
}));
const root = path.join(__dirname, "..");

// A non-square portrait with curves, flat fills and a gradient to exercise
// actual resampling and colour reduction. Drawn in the test page's canvas.
function portrait(type) {
  const canvas = document.createElement("canvas");
  canvas.width = 720; canvas.height = 600;
  const g = canvas.getContext("2d");
  const navy = "#29213c", cream = "#fff1cf", orange = "#f78243";
  g.lineJoin = g.lineCap = "round";
  const fill = (d, color, line=0) => {
    const p = new Path2D(d);
    g.fillStyle=color; g.fill(p);
    if (line) {g.lineWidth=line; g.strokeStyle=navy; g.stroke(p);}
  };
  const oval = (x,y,w,h,color) => {
    g.beginPath(); g.ellipse(x,y,w,h,0,0,Math.PI*2);
    g.fillStyle=color; g.fill();
  };
  const both = draw => { draw(); g.save(); g.scale(-1,1); draw(); g.restore(); };
  const sky = g.createLinearGradient(0,0,0,600);
  sky.addColorStop(0,"#302a68"); sky.addColorStop(.64,"#846bc4"); sky.addColorStop(1,"#fca882");
  g.fillStyle=sky; g.fillRect(0,0,720,600);
  g.translate(360,0);
  oval(-46,86,38,38,"#ffdf7a"); oval(-28,73,32,32,"#383274");
  for (const [x,y,r] of [[-224,213,27],[220,243,22],[48,78,18],[-117,53,14],
    [-251,327,15],[228,341,14],[72,132,9],[-299,131,28],[268,127,18],[188,468,22],[-198,453,16]]) {
    g.save(); g.translate(x,y); g.scale(r/24,r/24);
    fill("M0 -30 L8 -7 L27 0 L8 7 L0 30 L-8 7 L-27 0 L-8 -7Z","#fff2b1");
    g.restore();
  }
  fill("M-168 620 Q-161 422 0 412 Q161 422 168 620Z",orange,18);
  fill("M-88 620 Q-93 460 0 460 Q93 460 88 620Z",cream);
  fill("M52 472 L186 490 L154 528 L191 579 L51 529Z","#207c88",15);
  fill("M-122 423 Q-150 476 -98 512 Q0 560 118 505 Q154 473 123 420Z","#42c4b8",18);
  fill("M-105 457 Q0 513 113 454 Q-3 536 -105 471Z","#e1ffd3");
  oval(0,523,34,34,navy); oval(0,523,21,21,"#ffcd4f");
  both(()=>{
    fill("M-184 283 Q-210 180 -162 104 Q-136 84 -46 193Z",orange,18);
    fill("M-163 244 L-149 147 L-83 204Z",navy);
  });
  fill("M-179 271 Q-166 177 -38 164 L-10 131 L1 164 L44 141 L41 169 Q162 182 179 271 L201 314 L182 316 L210 365 Q139 459 0 458 Q-139 459 -210 365 L-182 316 L-201 314Z",orange,17);
  both(()=>{
    fill("M-164 322 Q-119 291 -43 346 L-4 354 L0 449 Q-123 449 -198 365Z",cream);
    fill("M-32 333 Q-62 283 -9 225 L0 216 L2 389Z",cream);
    oval(-86,297,28,37,navy); oval(-92,284,10,11,"#fff");
    oval(-133,349,24,14,"#ff9481");
    fill("M-116 242 Q-108 214 -70 219 Q-70 249 -116 242Z",cream);
  });
  oval(0,359,69,50,cream);
  fill("M-24 337 Q0 326 24 337 Q20 359 0 363 Q-20 359 -24 337",navy);
  fill("M-36 374 Q0 393 36 374 Q28 423 0 422 Q-28 423 -36 374Z",navy,6);
  oval(0,406,19,11,"#ff9582");
  return canvas.toDataURL(type).split(",")[1];
}

test("本地裁图、量化、参考与互动不污染插件，四向底稿可撤销并通过市场校验", {timeout:120000}, async t=>{
  const browser = await chromium.launch({channel:"msedge", headless:true,
    args:["--disable-background-networking","--disable-extensions","--no-first-run"]});
  const p = await browser.newPage({viewport:{width:1360,height:860}, locale:"zh-CN", colorScheme:"light",
    offline:true, reducedMotion:"no-preference"});
  const errors = [];
  p.on("pageerror",e=>errors.push(e.stack || e.message));
  await p.route(/^https?:/,r=>{ errors.push("Unexpected network"); return r.abort(); });
  p.setDefaultTimeout(6000);
  t.after(async()=>{ await browser.close(); assert.deepEqual(errors,[]); });
  await p.goto(pathToFileURL(path.join(root,"tools/avatar_studio.html")).href);
  await p.waitForSelector("#frames canvas");
  const upload = (name,mimeType,buffer) => p.locator("#source-file").setInputFiles({name,mimeType,buffer});
  const png = Buffer.from(await p.evaluate(portrait,"image/png"),"base64");
  const jpg = Buffer.from(await p.evaluate(portrait,"image/jpeg"),"base64");
  const picture = async()=>{
    await upload("private-name.png","image/png",png);
    await p.waitForSelector("#crop");
  };
  const canvas = (id="#paint") => p.locator(id).evaluate(el=>el.toDataURL());
  const adjust = (id,n)=>p.locator(id).evaluate((el,v)=>{
    el.value=v; el.dispatchEvent(new Event("input",{bubbles:true}));
  },n);
  // This test makes 24 real downloads. Space out clicks so Edge does not
  // suppress part of the burst on fast machines. Keep the event timeout.
  let nextDownload = 0;
  const download = async id=>{
    const delay = nextDownload - performance.now();
    if (delay > 0) await new Promise(resolve=>setTimeout(resolve,delay));
    nextDownload = performance.now()+180;
    const waiting = p.waitForEvent("download");
    await p.click(id);
    return fs.readFileSync(await (await waiting).path());
  };
  const exports = [];
  const checkExport = async (edge,rows)=>{
    const sheet = await download("#png");
    const data = await download("#pack");
    assert.equal(JSON.parse(data).png,sheet.toString("base64"));
    assert(!data.includes("private-name"));
    exports.push([edge,rows,data.toString("utf8")]);
    return data;
  };
  const original = await canvas(), originalId = await p.inputValue("#pid");
  const before = await download("#png");
  await upload("invalid.svg","image/svg+xml",Buffer.from("<svg/>"));
  await p.waitForFunction(()=>document.querySelector("#message").textContent.includes("本机"));
  await upload("bad.png","image/png",Buffer.from("invalid"));
  await p.waitForFunction(()=>document.querySelector("#message").textContent.includes("损坏"));
  assert.equal(await canvas(),original);
  await upload("sample.jpg","image/jpeg",jpg);
  await p.waitForSelector("#crop");
  const cropped = await canvas();
  const box = await p.locator("#crop").boundingBox();
  await p.mouse.move(box.x+100,box.y+100);
  await p.mouse.down(); await p.mouse.move(box.x+114,box.y+117); await p.mouse.up();
  const panned = await canvas();
  assert.notEqual(panned,cropped);
  await p.mouse.wheel(0,-120);
  await p.waitForFunction(()=>document.querySelector("#zoom").value==="105");
  const scaled = await canvas();
  assert.notEqual(scaled,panned);
  await adjust("#brightness",30);
  const bright = await canvas();
  assert.notEqual(bright,scaled);
  await adjust("#contrast",35);
  assert.notEqual(await canvas(),bright);
  await p.click("#restore-photo");
  assert.equal(await canvas(),cropped);
  await p.selectOption("#scheme","8");
  assert.equal(await p.locator("#draft-palette span").count(),8);
  await p.selectOption("#scheme","current");
  assert(await p.evaluate(()=>photo.draft.every(c=>!c || colors().includes(c))));
  for (const width of [320,790,1024,1360]) {
    await p.setViewportSize({width,height:860});
    await p.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  }
  await p.keyboard.press("Escape");
  assert.equal(await canvas(),original);
  assert.equal(await p.isDisabled("#undo"),true);
  await picture();
  await p.selectOption("#scheme","mint");
  const mint = await canvas();
  await p.click("#reference");
  assert.equal(await canvas("#guide"),mint);
  assert.equal(await canvas(),original);
  assert.deepEqual(await download("#png"),before);
  await p.click("#trace");
  assert.equal(await canvas(),mint);
  await p.click("#undo");
  assert.equal(await canvas(),original);
  assert.equal(await p.isVisible("#guide"),true);
  await p.click("#remove-guide");
  await picture();
  await p.selectOption("#scheme","64");
  assert(await p.isDisabled("#single"));
  await p.selectOption("#scheme","16");
  const single = await canvas();
  await p.click("#single");
  assert.equal(await canvas(),single);
  await p.click("#undo");
  assert.equal(await canvas(),original);
  await picture();
  await p.selectOption("#mask","circle");
  await adjust("#contrast",12);
  await adjust("#brightness",4);
  const draft = await canvas();
  assert(await p.evaluate(()=>photo.draft.some(Boolean) && photo.draft[0]===0));
  // A queued click can run after the current frame's timestamp. Reproduce
  // that first frame explicitly so PAT cannot be indexed at -1.
  await p.evaluate(()=>{
    const previousTime = performance.now()-1;
    const raf = window.requestAnimationFrame;
    const button = document.getElementById("pat");
    let first;
    window.requestAnimationFrame = cb=>{ first=cb; return 1; };
    try {
      button.click();
      first(previousTime);
      button.click();
    } finally { window.requestAnimationFrame=raf; }
  });
  await p.click("#pat");
  await p.waitForSelector("#fx");
  const hand = await canvas("#fx");
  if (process.env.YQK_AVATAR_STUDIO_SHOT) await p.screenshot({path:process.env.YQK_AVATAR_STUDIO_SHOT,fullPage:true});
  await p.click("#laser");
  assert.notEqual(await canvas("#fx"),hand);
  await p.locator("#scene").hover({position:{x:160,y:90}});
  await p.waitForFunction(()=>document.querySelector("#preview-label").textContent==="抓到啦");
  assert.equal(await canvas(),draft);
  await p.click("#base");
  assert.equal(await canvas(),draft);
  assert.equal(await p.isVisible("#fx"),false);
  assert.notEqual(await p.inputValue("#pid"),originalId);
  assert(await p.evaluate(()=>cells.every((c,i)=>[1,4,7,10].includes(i) ?
    c.every((v,k)=>v===cells[1][k]) : !c.some(Boolean))));
  await p.click("#undo");
  assert.equal(await canvas(),original);
  assert.equal(await p.inputValue("#pid"),originalId);
  await p.click("#redo");
  assert.equal(await canvas(),draft);
  await p.locator("#paint").click({position:{x:10,y:10}});
  assert.notEqual(await canvas(),draft);
  await p.click("#undo");
  assert.equal(await canvas(),draft);
  await p.emulateMedia({reducedMotion:"reduce"});
  await p.click("#laser");
  const still = await canvas("#fx");
  await p.waitForTimeout(160);
  assert.equal(await canvas("#fx"),still);
  const data = await checkExport(48,4);
  await p.locator("#file").setInputFiles({name:"roundtrip.yqk.json",mimeType:"application/json",buffer:data});
  await p.waitForFunction(()=>document.querySelector("#undo").disabled);
  assert.equal(await canvas(),draft);
  const blank = await p.evaluate(()=>document.createElement("canvas").toDataURL().split(",")[1]);
  await upload("empty.png","image/png",Buffer.from(blank,"base64"));
  await p.waitForSelector("#crop");
  for (const id of ["base","single","reference"]) assert(await p.isDisabled("#"+id));
  await p.click("#cancel-photo");
  assert.equal(await canvas(),draft);
  for (const [edge,colors] of [[24,8],[32,16],[48,32],[64,48],[96,64]]) {
    p.once("dialog",d=>d.accept(String(edge)));
    await p.click("#new");
    await picture();
    await p.selectOption("#scheme",String(colors));
    await p.click("#base");
    assert(await p.evaluate(n=>colors().length>0 && colors().length<=n,colors));
    await checkExport(edge,4);
    await p.click("#copy");
    await p.selectOption("#choose","1");
    await p.click("#paste");
    await checkExport(edge,12);
  }
  const info = execFileSync(process.env.YQK_PYTHON || "python",["-B","-X","utf8","-c",`
import json, sys
sys.path.insert(0, 'scripts/yiqikan')
from yqk.market import schema
from yqk.avatar import inspect
exports = json.load(sys.stdin.buffer)
for edge, rows, raw in exports:
    item = schema.package(raw.encode("utf8"))
    assert item["kind"]=="avatar" and item["permissions"]==["hall.avatar"]
    sheet = inspect(item["png"])
    assert (sheet["width"], sheet["height"], sheet["rows"]) == (3*edge, rows*edge, rows)
print(f"schema.package + avatar.inspect OK: {len(exports)}/{len(exports)} exports, 24/32/48/64/96 px, 4/12 rows")
`],{cwd:root,input:JSON.stringify(exports),windowsHide:true,encoding:"utf8"});
  t.diagnostic(info.trim());
});

async function colorPage(t, blockStorage=false) {
  const browser = await chromium.launch({channel:process.env.YQK_AVATAR_BROWSER || "msedge", headless:true,
    args:["--disable-background-networking","--disable-extensions","--no-first-run"]});
  const p = await browser.newPage({viewport:{width:1360,height:928},deviceScaleFactor:1.5,
    offline:true,locale:"zh-CN",colorScheme:"dark"});
  p.setDefaultTimeout(5000);
  const errors=[];
  t.after(async()=>{ await browser.close(); assert.deepEqual(errors,[]); });
  p.on("pageerror",e=>errors.push(e.message));
  await p.route(/^https?:/,r=>{ errors.push("Unexpected network"); return r.abort(); });
  if (blockStorage) await p.addInitScript(()=>{
    Object.defineProperty(window,"localStorage",{get(){throw new Error("Storage blocked");}});
  });
  await p.goto(pathToFileURL(path.join(root,"tools/avatar_studio.html")).href);
  await p.waitForSelector("#frames canvas");
  return p;
}

test("像素工坊切换双主题，调色不叠加误差，按帧、行、全图应用及撤销重做", async t=>{
  const p=await colorPage(t);
  const shot=async name=>{
    const out=process.env.YQK_AVATAR_COLOR_SHOTS;
    if (!out) return;
    fs.mkdirSync(out,{recursive:true});
    await p.evaluate(()=>document.fonts.ready);
    await p.screenshot({path:path.join(out,name+".png"),animations:"disabled"});
  };
  const theme=()=>p.locator('#theme [aria-pressed=true]').getAttribute("data-theme");
  const frame=selector=>p.locator(selector).evaluate(c=>c.toDataURL());
  assert.equal(await theme(),"dark");
  await p.emulateMedia({colorScheme:"light"});
  await p.waitForSelector('#theme [data-theme=light][aria-pressed=true]');
  const source=await frame("#paint");
  await shot("01-warm-editor");
  await p.click("#theme [data-theme=dark]");
  assert.equal(await theme(),"dark");
  await p.reload(); await p.waitForSelector("#frames canvas");
  assert.equal(await theme(),"dark");
  assert.equal(await frame("#paint"),source);
  await shot("02-night-editor");
  await p.click("#grading");
  assert(await p.isDisabled("#grade-apply"));
  for (const name of ["色相偏移","饱和度","明度"]) assert(await p.getByRole("slider",{name}).isVisible());
  const scope=key=>p.click("[data-scope="+key+"]");
  const look=name=>p.locator(".grade-presets button").filter({hasText:name}).click();
  await look("薄荷");
  const next=await frame("#grade-after");
  assert.notEqual(next,source);
  assert.equal(await frame("#grade-before"),source);
  await look("黑白");
  assert(await p.evaluate(()=>{
    const c=document.querySelector("#grade-after");
    const a=c.getContext("2d").getImageData(0,0,c.width,c.height).data;
    return a.every((v,i)=>i%4!==0 || v===a[i+1]&&v===a[i+2]);
  }));
  await look("薄荷");
  assert.equal(await frame("#grade-after"),next);
  await p.click("#grade-next");
  assert.match(await p.textContent("#grade-label"),/第 3 帧/);
  await p.click("#grade-prev");
  await shot("03-night-hsl");
  await p.keyboard.press("h");
  await p.keyboard.press("Escape");
  assert(await p.isHidden("#grade"));
  assert.equal(await frame("#paint"),source);
  assert(await p.isDisabled("#undo"));
  await p.click("#theme [data-theme=light]");
  await p.click("#grading");
  await scope("row");
  await look("莓果");
  await shot("04-warm-hsl");
  for (const width of [320,681,861,1024,1360]) {
    await p.setViewportSize({width,height:790});
    assert(await p.evaluate(()=>{
      const dialog=document.querySelector("#grade");
      return document.documentElement.scrollWidth<=innerWidth && dialog.scrollWidth<=dialog.clientWidth;
    }));
    if (width===320) await shot("05-narrow");
  }
  await p.click("#grade-reset");
  assert.equal(await frame("#grade-after"),source);
  assert(await p.isDisabled("#grade-apply"));
  await p.click("#grade-cancel");
  await p.evaluate(()=>{ window.originalFrames=cells.map(c=>c.slice()); });
  const changes=()=>p.evaluate(()=>cells.flatMap((f,n)=>f.some((v,j)=>v!==originalFrames[n][j])?[n]:[]));
  for (const [key,targets] of [["frame",[1]],["row",[0,1,2]],["all",Array.from({length:12},(_,n)=>n)]]) {
    await p.click("#grading");
    await scope(key);
    await look("薄荷");
    assert.equal(await frame("#grade-after"),next);
    assert.equal(await p.isDisabled("#grade-next"),key==="frame");
    await p.click("#grade-apply");
    assert.deepEqual(await changes(),targets);
    assert.equal(await frame("#paint"),next);
    await p.keyboard.press("Control+z");
    assert(await p.isDisabled("#undo"));
    assert.deepEqual(await changes(),[]);
    await p.keyboard.press("Control+Shift+z");
    assert.deepEqual(await changes(),targets);
    await p.click("#undo");
  }
});

test("整图调色保留透明通道和动作行，阻止超出色数限制，实际安装包可解析", async t=>{
  const p=await colorPage(t,true);
  await p.click("#theme [data-theme=light]");
  await p.click("#copy");
  await p.selectOption("#choose","1");
  await p.click("#paste");
  await p.click("#fillrow");
  await p.evaluate(()=>{
    cells[13].set([0xff000080,0x808080ff,0xff0000ff,0,0x0000ffff]);
    window.before=cells.map(c=>c.slice());
  });
  const set=(id,value)=>p.locator("#"+id).evaluate((el,v)=>{
    el.value=v;el.dispatchEvent(new Event("input",{bubbles:true}));
  },value);
  await p.click("#grading");
  await p.click("[data-scope=row]");
  await set("hue",120);
  await set("lightness",100);
  assert(await p.evaluate(()=>remap.get(0xff000080)===0xffffff80));
  await set("lightness",-100);
  assert(await p.evaluate(()=>remap.get(0xff000080)===0x00000080));
  await set("lightness",0);
  await set("saturation",-100);
  assert(await p.evaluate(()=>remap.get(0xff000080)===0x80808080));
  await set("saturation",100);
  await p.click("#grade-apply");
  assert.deepEqual(await p.evaluate(()=>[...cells[13].slice(0,5)]),[0x00ff0080,0x808080ff,0x00ff00ff,0,0xff0000ff]);
  assert(await p.evaluate(()=>cells.every((f,n)=>f.every((v,j)=>(v&255)===(before[n][j]&255))
    && f.some((v,j)=>v!==before[n][j])===(n>=12 && n<15))));
  const pending=p.waitForEvent("download");
  await p.click("#pack");
  const data=fs.readFileSync(await (await pending).path());
  execFileSync(process.env.YQK_PYTHON||"python",["-B","-X","utf8","-c",`
import sys
sys.path.insert(0, 'scripts/yiqikan')
from yqk.market.schema import package
from yqk.avatar import inspect
item=package(sys.stdin.buffer.read())
assert item["kind"]=="avatar" and inspect(item["png"])["rows"]==12
`],{cwd:root,input:data,windowsHide:true});
  await p.locator("#file").setInputFiles({name:"graded.yqk.json",mimeType:"application/json",buffer:data});
  await p.waitForFunction(()=>document.querySelector("#undo").disabled);
  assert(await p.evaluate(()=>cells[13][0]===0x00ff0080));
  await p.selectOption("#choose","2");
  await p.click("#grading");
  await p.click("[data-scope=frame]");
  await set("hue",-100);
  assert(await p.isDisabled("#grade-apply"));
  assert.match(await p.innerText("#grade-total"),/没有画面/);
  await p.click("#grade-cancel");
  await p.evaluate(()=>{
    reset(24,24);
    for (let i=0;i<64;i++) cells[0][i]=cells[1][i]=((150+i)<<24|255)>>>0;
    refresh();
  });
  await p.click("#grading");
  await p.click("[data-scope=frame]");
  await set("hue",-120);
  assert.match(await p.innerText("#grade-total"),/超过 64 色/);
  assert(await p.isDisabled("#grade-apply"));
  await p.click("[data-scope=all]");
  await p.click("#grade-apply");
  assert(await p.evaluate(()=>colors().length===64 && cells[0][0]===0x96ff));
});
