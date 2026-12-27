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
