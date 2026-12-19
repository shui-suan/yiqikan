// Local renderer workload. Launch a fresh headless WebView-compatible browser,
// feed ordinary sync events to the UI, and count actual DOM insertions/removals.
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const assert = require("node:assert/strict");
const { chromium } = require(require.resolve("playwright-core", {
  paths: [__dirname, path.join(process.env.TEMP || ".", "yiqikan-ui-gpt-playwright")],
}));
const root = process.argv[2] || path.resolve(__dirname, "..");
const median = xs => xs.sort((a,b) => a-b)[Math.floor(xs.length / 2)];

async function run(browser) {
  const page = await browser.newPage({viewport:{width:1100, height:700}});
  try {
    await page.route(/^https?:/, route => route.abort());
    await page.goto(pathToFileURL(path.join(root, "desktop/app/ui/preview.html")).href);
    await page.waitForSelector("#yqk-chat-input");
    const result = await page.evaluate(() => {
      const {mock} = window.YqkPreview;
      const box = document.getElementById("yqk-messages");
      function event(name, data) {
        mock.hostEvent("plugin.event", {plugin_id:"sync", name, data});
      }
      const entry = id => ({from:"测试成员" + (id%7), text:"观影讨论 " + id + "，保留前面的聊天记录。"});
      event("room.state", {chat:Array.from({length:260}, (_,i)=>entry(i))});
      const observer = new MutationObserver(() => {});
      observer.observe(box, {childList:true, subtree:true});
      function sample(action) {
        const size = box.childElementCount;
        const then = performance.now();
        for(let step=0;step<30;step++) {
          action(step);
          void box.scrollHeight; // include layout
        }
        const duration = performance.now() - then;
        const changed = observer.takeRecords().reduce((n,e)=>n+e.addedNodes.length+e.removedNodes.length, 0);
        return {size,msPerEvent:duration/30,changed};
      }
      const stable = sample(i=>event("room.state", {latency_ms:30+i}));
      const add = sample(i=>event("room.chat",entry(260+i)));
      observer.disconnect();
      return { stable, add, count:box.childElementCount,
        followed:Math.abs(box.scrollHeight-box.scrollTop-box.clientHeight) < 2 };
    });
    assert.equal(result.count, 290);
    assert.ok(result.followed);
    return result;
  } finally { await page.close(); }
}
(async() => {
  const browser = await chromium.launch({channel:"msedge",headless:true,
    args:["--disable-background-networking","--no-first-run","--disable-extensions"]});
  try {
    const rounds = [];
    for(let i=0;i<5;i++) rounds.push(await run(browser));
    for(const key of ["stable","add"]) {
      console.log(JSON.stringify({phase:key, runs:rounds.length, eventsPerRun:30,
        medianMs:+median(rounds.map(r=>r[key].msPerEvent)).toFixed(3),
        medianChangedNodes:median(rounds.map(r=>r[key].changed))}));
    }
  } finally { await browser.close(); }
})().catch(error=>{ console.error(error); process.exitCode = 1; });
