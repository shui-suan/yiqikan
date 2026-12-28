// 附近发现与片库的旧桥回退、输入安全和过期保护。真 UDP、登录与双端播放见 test_desktop_remote.py。
const { test, before, after } = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require(require.resolve("playwright-core", {
  paths: [__dirname, path.join(process.env.TEMP || ".", "yiqikan-ui-gpt-playwright")],
}));
let browser;
before(async () => {
  browser = await chromium.launch({ channel: "msedge", headless: true,
    args: ["--disable-background-networking", "--disable-extensions", "--no-first-run"] });
});
after(async () => { await browser?.close(); });
function check(name, run) {
  test(name, async t => {
    const page = await browser.newPage({ viewport: { width: 1280, height: 840 }, locale: "zh-CN" });
    page.setDefaultTimeout(5000);
    const errors = [];
    t.after(async () => { await page.close(); assert.deepEqual(errors, []); });
    page.on("pageerror", err => errors.push(err.message));
    await page.route(/^https?:/, route => { errors.push("unexpected network"); return route.abort(); });
    await page.goto(pathToFileURL(path.join(__dirname, "../desktop/app/ui/preview.html")).href);
    await page.waitForSelector("#yqk-chat-input");
    await page.click("[data-preset=empty]");
    await page.waitForSelector(".panel-pick");
    await page.evaluate(() => {
      const { app, mock } = YqkPreview;
      window.st = app.getState();
      const base = mock.request;
      window.calls = [];
      window.handles = {};
      mock.request = async (type, body) => {
        const command = type === "plugin.call" ? body.action : type;
        const args = type === "plugin.call" ? body.args : body;
        if (handles[command]) {
          calls.push({ command, args });
          return handles[command](args);
        }
        return base(type, body);
      };
      window.roomEvent = data => mock.hostEvent("plugin.event", { plugin_id:"sync", name:"room.state", data });
    });
    await run(page);
  });
}

check("旧桥不出现新功能，发现须按网卡单独授权", async p => {
  await p.click("[data-act=drawer-room]");
  assert.equal(await p.locator("[data-lan-scan],[data-act=drawer-vault]").count(), 0);
  await p.click("[data-act=drawer-close]");
  await p.evaluate(() => roomEvent({ lan_discovery: true }));
  await p.click("[data-act=drawer-room]");
  await p.click("[data-act=drawer-create]");
  const opt = p.locator(".lan-offer input");
  assert(!await opt.isChecked());
  await opt.check();
  await p.click("[name=network][value=map]+span");
  assert(!await opt.isVisible() && !await opt.isChecked());
  await p.click("[name=network][value=vpn]+span");
  await p.waitForSelector(".lan-offer input");
  assert(!await opt.isChecked());
  await p.evaluate(() => {
    const address = document.querySelector("[name=address]");
    address.add(new Option("IPv6", "fd00::12"));
    address.value = "fd00::12";
    address.dispatchEvent(new Event("change", { bubbles:true }));
  });
  assert(!await opt.isVisible());
});

check("扫描不发连接，恶意房名当文字，加入只发本次 ID 和码，失败还原完整邀请", async p => {
  await p.evaluate(() => {
    roomEvent({ lan_discovery:true });
    handles["room.discover"] = () => ({ rooms:[{ room:"<b>未验证</b>", owner:"<svg>", id:"once", address:"127.0.0.1", port:4555 }] });
    handles["room.lan_join"] = () => { throw { code:"AUTH_FAILED" }; };
  });
  await p.click("[data-act=drawer-room]");
  await p.fill("#yqk-join-invite", "YQK4-draft");
  await p.fill("#yqk-join-nick", "小橘");
  await p.click("[data-lan-scan]");
  assert.equal(await p.textContent(".lan-list b"), "<b>未验证</b>");
  assert.equal(await p.locator(".lan-list span svg").count(), 0);
  await p.click(".lan-list button");
  await p.fill(".lan-join input", "bad");
  await p.click("#yqk-form-join [type=submit]");
  assert.deepEqual(await p.evaluate(() => calls), [{ command:"room.discover", args:{} }]);
  await p.fill(".lan-join input", "A".repeat(22));
  await p.click("#yqk-form-join [type=submit]");
  assert.deepEqual(await p.evaluate(() => calls.at(-1).args), { id:"once", name:"小橘", code:"A".repeat(22) });
  assert.equal(await p.inputValue("#yqk-join-invite"), "YQK4-draft");
  assert.equal(await p.inputValue(".lan-join input"), "");
  assert.equal(await p.locator(".lan-list button").count(), 0);
});

async function enterVault(p) {
  await p.evaluate(() => {
    handles["library.status"] = () => ({ connected:false });
    st.player = { capabilities:{ webdav:true } };
    roomEvent({ active:false });
  });
  await p.click("[data-act=drawer-vault]:visible");
  await p.waitForSelector("[data-dav=connect]");
}

check("片库多选可跨页，按目录顺序入队，查询只使用本机快照", async p => {
  await p.addStyleTag({ content:"#yqk-shell { width:300px !important; min-width:300px !important; }" });
  await enterVault(p);
  await p.evaluate(() => {
    const rows = Array.from({length:42}, (_,i)=>({name:"第"+i+"集.mkv", id:"v"+i, size:1024}));
    const list = offset => ({snapshot:"one", folder:"", parent:null, offset, total:42, items:rows.slice(offset,offset+40)});
    handles["window.open_library"] = () => list(0);
    handles["library.view"] = ({offset}) => list(offset);
    handles["library.add"] = ({ids}) => ({ids, added:ids.length});
  });
  await p.click("[data-dav=connect]");
  await p.click("[data-dav=multi]");
  await p.click('[data-dav=file][data-row="3"]');
  await p.click('[data-dav=file][data-row="0"]');
  await p.click("[data-dav=next]");
  await p.waitForSelector("[data-dav=prev]:enabled");
  await p.click("[data-dav=page]");
  assert.match(await p.innerText(".dav-count"), /4 \/ 200/);
  assert(await p.locator(".yqk-vault").evaluate(d => d.scrollWidth <= d.clientWidth));
  await p.click("[data-dav=add]");
  assert.deepEqual(await p.evaluate(() => calls.at(-1)), {
    command:"library.add", args:{snapshot:"one",ids:["v0","v3","v40","v41"]} });
  assert(await p.isDisabled("[data-dav=add]"));
  await p.fill(".dav-tools input","第1");
  await p.waitForFunction(() => calls.at(-1)?.args.query==="第1");
  await p.selectOption(".dav-tools select","large");
  await p.waitForFunction(() => calls.at(-1)?.args.sort==="large");
  assert.deepEqual(await p.evaluate(() => calls.at(-1)), {
    command:"library.view", args:{snapshot:"one",query:"第1",sort:"large",offset:0} });
  assert(!await p.evaluate(() => calls.some(x => x.command==="library.browse")));
});

check("筛选中关闭片库，迟到的结果不会显示在下一页", async p => {
  await enterVault(p);
  await p.evaluate(() => {
    handles["window.open_library"] = () => ({snapshot:"one",folder:"",offset:0,total:0,items:[]});
    handles["library.view"] = () => new Promise(resolve => {window.answerView=resolve;});
  });
  await p.click("[data-dav=connect]");
  await p.fill(".dav-tools input","海边");
  await p.waitForFunction(() => !!window.answerView);
  await p.click(".yqk-vault [data-act=drawer-close]");
  await p.evaluate(() => answerView({items:[{name:"过期.mkv",id:"x"}]}));
  assert(!await p.evaluate(() => document.body.innerText.includes("过期.mkv")));
});

check("片库登录仅走原生空参数，取消无副作用，关闭后迟到的目录不会覆盖别的抽屉", async p => {
  await enterVault(p);
  await p.evaluate(() => { handles["window.open_library"] = () => ({ cancelled:true }); });
  await p.click("[data-dav=connect]");
  assert.deepEqual(await p.evaluate(() => calls.at(-1)), { command:"window.open_library", args:{} });
  assert.equal(await p.locator("[data-dav=file]").count(), 0);
  await p.evaluate(() => {
    handles["window.open_library"] = () => new Promise(resolve => { window.opened = resolve; });
  });
  await p.click("[data-dav=connect]");
  await p.click(".yqk-vault [data-act=drawer-close]");
  await p.click("[data-act=drawer-room]");
  await p.evaluate(() => opened({ folder:"", total:1, items:[{ name:"不该出现.mkv", id:"x" }] }));
  assert.equal(await p.locator(".dav-files").count(), 0);
  assert(!await p.evaluate(() => document.body.innerText.includes("不该出现.mkv")));
});

check("片库分享需二次确认且按最新房间控权，过期选择立即失效", async p => {
  await enterVault(p);
  await p.evaluate(() => {
    handles["window.open_library"] = () => ({ folder:"", parent:null, offset:0, total:1,
      items:[{ name:"<img src=invalid>参考片.mkv", id:"private", size:2244 }] });
    handles["library.share"] = () => ({ submitted:true });
    roomEvent({ room_session:"session", active:true, current_id:"5", can_control:true });
  });
  await p.click("[data-dav=connect]");
  await p.click("[data-dav=file]");
  assert.equal(await p.locator(".dav-files img").count(), 0);
  await p.click("[data-dav=confirm]");
  await p.waitForSelector("[data-dav=share]");
  await p.evaluate(() => roomEvent({ room_session:"session", current_id:"6", can_control:false }));
  assert.equal(await p.locator("[data-dav=share]").count(), 0);
  await p.click("[data-dav=file]");
  assert.equal(await p.locator("[data-dav=confirm]").count(), 0);
  assert.deepEqual(await p.evaluate(() => calls.map(c => c.command)), ["library.status", "window.open_library"]);
  await p.evaluate(() => roomEvent({ room_session:"session", can_control:true }));
  await p.click("[data-dav=file]");
  await p.click("[data-dav=confirm]");
  await p.click("[data-dav=share]");
  assert.deepEqual(await p.evaluate(() => calls.at(-1)), { command:"library.share", args:{ room_session:"session", id:"private" } });
});

check("300px 窄窗下可查找、填码、切回完整邀请，超长房名不挤走按钮", async p => {
  await p.addStyleTag({ content:"#yqk-shell { width:300px !important; min-width:300px !important; }" });
  await p.evaluate(() => {
    roomEvent({ lan_discovery:true });
    handles["room.discover"] = () => ({ rooms:Array.from({ length:48 }, (_, i) => ({
      id:"id"+i, room:"星河落日".repeat(16), owner:"星".repeat(32), address:"127.0.0.1", port:4321
    })) });
  });
  await p.click("[data-act=drawer-room]");
  await p.click("[data-lan-scan]");
  await p.locator(".lan-list button").last().click();
  await p.fill(".lan-join input", "A".repeat(22));
  assert(await p.locator("#yqk-drawer").evaluate(d => d.scrollWidth <= d.clientWidth));
  await p.click("[data-lan-manual]");
  assert(await p.locator("#yqk-join-invite").isVisible());
  assert.equal(await p.inputValue(".lan-join input"), "");
});

check("300px 私有片库的长文件名和父目录不会挤掉操作按钮，返回第二页会先恢复父级缓存", async p => {
  await p.addStyleTag({ content:"#yqk-shell { width:300px !important; min-width:300px !important; }" });
  await enterVault(p);
  await p.evaluate(() => {
    const row = { name:"极长的目录名".repeat(40), folder:true, id:"sub" };
    const page = { folder:"", offset:0, parent:null, total:41, items:[row] };
    handles["window.open_library"] = () => page;
    handles["library.browse"] = ({folder, offset}) => folder === "sub"
      ? { folder, offset, parent:"", total:1, items:[{ name:"x".repeat(240)+".mkv", size:1024 ** 3, id:"movie" }] }
      : { ...page, offset };
  });
  await p.click("[data-dav=connect]");
  await p.click("[data-dav=next]");
  await p.click("[data-dav=file]");
  await p.click("[data-dav=file]");
  await p.waitForSelector("[data-dav=play]");
  assert(await p.locator(".yqk-vault").evaluate(d => d.scrollWidth <= d.clientWidth));
  await p.click("[data-dav=up]");
  await p.waitForSelector("[data-dav=prev]:enabled");
  assert.deepEqual(await p.evaluate(() => calls.slice(-2).map(i => i.args)), [{folder:"", offset:0}, {folder:"", offset:40}]);
});
