// node --test acceptance/ticket.cjs
const assert = require("node:assert/strict");
const { test, before, after } = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require(require.resolve("playwright-core", {
  paths: [__dirname, path.join(process.env.TEMP || ".", "yiqikan-ui-gpt-playwright")],
}));
const preview = pathToFileURL(path.resolve(__dirname, "../desktop/app/ui/preview.html")).href;
const shots = process.env.YQK_SHOTS;
if (shots) fs.mkdirSync(shots,{recursive:true});
let browser;
before(async () => { browser = await chromium.launch({channel:"msedge",headless:true}); });
after(async () => browser?.close());

async function show(t, narrow = false) {
  const page = await browser.newPage({ viewport: { width: narrow ? 324 : 1050, height: 810 }, reducedMotion: "reduce" });
  const errors = [];
  t.after(async () => { await page.close(); assert.deepEqual(errors, []); });
  page.setDefaultTimeout(6000);
  page.on("pageerror", e => errors.push(e.message));
  await page.route(/^https?:/, r => { errors.push("unexpected network"); return r.abort(); });
  await page.goto(preview, {timeout:15000});
  await page.click('[data-preset="solo"]');
  await page.addStyleTag({content:".preview-ribbon { display:none }"});
  await page.evaluate(solo => {
    const mock = YqkPreview.mock, request = mock.request.bind(mock);
    mock.setEngine("mpv");
    mock.hostEvent("window.presentation", { role:"panel", docked:"right", player_visible:false, panel_visible:true, wide:true });
    window.sent = []; window.drawn = []; window.posterLoads = 0;
    mock.request = async (kind,args) => {
      if (kind === "diary.poster") posterLoads++;
      if (kind === "window.save_ticket" || kind === "window.copy_ticket") {
        sent.push({kind,args});
        return kind === "window.save_ticket" ? {saved:true,cancelled:false} : {clipboard:true};
      }
      return request(kind,args);
    };
    const fillText = CanvasRenderingContext2D.prototype.fillText;
    CanvasRenderingContext2D.prototype.fillText = function (...a) {
      if (this.canvas.width === 1440 && this.canvas.height === 864) drawn.push(a[0]);
      return fillText.apply(this,a);
    };
    window.row = { id:"d_a12345678901234567890123", title:"暮色灯塔.mkv", date:"2026-12-30", ended_at:1798587600,
      kind:"file", peers:solo ? [] : ["隐私昵称"], room:"隐私房间", duration_s:6543, film_s:6543, marks:{},
      afterglow:[{by:"隐私昵称",text:"隐私评论",mood:"love"}],
      moments:solo ? [] : [
        {kind:"resonance",pos:510,peers:["隐私昵称"]}, {kind:"high",pos:1815,note:"隐私备注"},
        {kind:"resonance",pos:4560,peers:["隐私昵称"]}, {kind:"high",pos:5540,note:"隐私备注"}] };
    const c = document.createElement("canvas"); c.width=208; c.height=132;
    const g = c.getContext("2d");
    g.fillStyle = "#0b84db"; g.fillRect(0,0,208,132);
    mock.setDiary([row],solo ? {} : { [row.id]:c.toDataURL("image/jpeg") });
  },narrow);
  await page.locator(".dy-strip").filter({hasText:"暮色灯塔"}).click();
  await page.locator("[data-act=diary-open]").first().click();
  await page.locator("[data-act=diary-save-png]:enabled").waitFor();
  return page;
}

function png(request, filename) {
  assert.deepEqual(Object.keys(request.args), ["png"]);
  const bytes = Buffer.from(request.args.png,"base64");
  assert.ok(bytes.length > 10000 && bytes.length <= 2 * 1024 * 1024);
  assert.equal(bytes.toString("hex",0,8),"89504e470d0a1a0a");
  assert.equal(bytes.readUInt32BE(16),1440);
  assert.equal(bytes.readUInt32BE(20),864);
  if (shots && filename) fs.writeFileSync(path.join(shots,filename), bytes);
  return bytes;
}

test("票图 · 真实封面由缓存提供，另存和复制同为 2 倍 PNG，排除备注与昵称", async t => {
  const p=await show(t);
  for(const op of ["save","copy"]) {
    await p.click('[data-act=diary-'+op+'-png]');
    await p.waitForFunction(op=>sent.some(m=>m.kind==="window."+op+"_ticket"),op);
  }
  const [save,copy] = await p.evaluate(()=>sent);
  png(save,"覆盖图测试.png"); png(copy,"复制图测试.png");
  const {labels,pixels,n} = await p.evaluate(async () => {
    const pixels = [];
    for (const message of sent) {
      const img = new Image();
      img.src = "data:image/png;base64,"+message.args.png;
      await img.decode();
      const c = document.createElement("canvas"), g=c.getContext("2d");
      g.drawImage(img,-660,-200);
      pixels.push(Array.from(g.getImageData(0,0,1,1).data));
    }
    return {labels:drawn.join("|"),pixels,n:posterLoads};
  });
  assert.match(labels,/暮色灯塔/);
  assert.doesNotMatch(labels,/隐私|\.mkv/);
  assert.equal(pixels.length,2);
  for (const pixel of pixels) assert.ok(pixel[2]>175 && pixel[0]<40);
  assert.equal(n,1);
});

test("票图 · 无剧照单人旧票与窄窗，按钮可见，票面无需网络", async t => {
  const p=await show(t,true);
  assert.ok(await p.locator(".dy-body").evaluate(b=>b.scrollWidth<=b.clientWidth));
  await p.click("[data-act=diary-save-png]");
  await p.waitForFunction(()=>sent.length);
  const m=await p.evaluate(()=>sent[0]);
  png(m,"无剧照单人票.png");
  assert.equal(await p.evaluate(()=>posterLoads),0);
  assert.match(await p.evaluate(()=>drawn.join("|")),/独享场/);
  if (shots) await p.screenshot({path:path.join(shots,"窄窗示例.png")});
});

test("票图 · 先校验整条片名，旧票里的路径、网址及隐形字符不可变成可见前缀", async t => {
  const p=await show(t);
  const output = await p.evaluate(async () => {
    const labels=[];
    for(const value of ["C:\\private\\movie.mkv","https://private.test/movie","private.example",
      "www．private．example","pri\u200bvate.test", "private@home", "a".repeat(140)+"/private"]) {
      drawn.length=0;
      await YqkTicket.render({...row,title:value},null);
      labels.push(drawn.join("|"));
    }
    return labels;
  });
  for(const line of output){ assert.match(line,/那晚的电影/); assert.doesNotMatch(line,/private|隐私/); }
});
