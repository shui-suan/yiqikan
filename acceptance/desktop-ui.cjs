// 独立预览的浏览器回归测试。不启动桌面宿主，不加载网络资源。
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const assert = require("node:assert/strict");
const { test, before, after } = require("node:test");
const { chromium } = require(require.resolve("playwright-core", {
  paths: [__dirname, path.join(process.env.TEMP || ".", "yiqikan-ui-gpt-playwright")],
}));
const url = name => pathToFileURL(path.resolve(__dirname, "../desktop/app", name)).href;
let browser;
before(async () => {
  browser = await chromium.launch({ channel: "msedge", headless: true,
    args: ["--disable-background-networking", "--disable-extensions", "--no-first-run"] });
});
after(async () => { await browser?.close(); });

function check(name, body, file = "ui/preview.html") {
  test(name, async t => {
    const p = await browser.newPage({ viewport: { width: 1280, height: 800 }, locale: "zh-CN" });
    p.setDefaultTimeout(3000);
    const errors = [];
    t.after(async () => { await p.close(); assert.deepEqual(errors, []); });
    p.on("pageerror", err => errors.push(err.message));
    await p.route(/^https?:/, route => { errors.push("不应访问网络"); return route.abort(); });
    const [name, hash] = file.split("#");
    await p.goto(url(name) + (hash ? "#" + hash : ""), { timeout: 15000 });      // 浏览器冷启动时电脑忙，头一页会慢；页面本身该多快由别的检查管
    const act = key => p.locator('[data-act="' + key + '"]:visible').first().click();
    const preset = key => p.click('[data-preset="' + key + '"]');
    if (file.startsWith("ui/")) await p.waitForSelector("#yqk-chat-input");
    await body(p, act, preset);
  });
}

check("正式入口在普通浏览器中提示使用桌面程序，不载入演示数据", async p => {
  await p.getByText(/Yiqikan\.exe/).waitFor();
  assert.equal(await p.evaluate(() => Boolean(window.YqkMockClient || document.querySelector(".yqk-shell"))), false);
}, "index.html");

for (const [preset, marker] of [
  ["home-resume", "#yqk-resume"], ["lobby", "#yqk-room-members"],
  ["empty", "#yqk-landing"], ["solo", "#yqk-side [data-act=pick-personal]"],
  ["room", "#yqk-room-members"], ["private", "#yqk-stage-banner.private"],
  ["untrusted", "#yqk-drawer [data-act=trust-confirm]"],
  ["missing", "[data-act=room-rescan]"], ["disconnected", "[data-act=reconnect]"],
]) {
  check("预览场景 " + preset, async (p, act, choose) => {
    const slot = await p.waitForSelector("#video-slot");
    await choose(preset);
    await p.waitForSelector(marker);
    assert(await slot.evaluate(el => el === document.getElementById("video-slot")));
    const playing = !["empty", "home-resume", "missing", "lobby"].includes(preset);
    assert.equal(await slot.isVisible(), playing);
    assert.equal(await p.locator("#yqk-deck").isVisible(), playing);
    if (preset === "untrusted") {
      await act("trust-confirm");
      await p.waitForSelector("#yqk-drawer[hidden]", { state: "attached" });
      await p.waitForFunction(() => document.querySelector(".yqk-movie-title")?.textContent.includes("indie.example.org"));
      assert.match(await p.innerText(".yqk-movie-title"), /indie\.example\.org/);
    }
  });
}

check("窄窗内可以直接打开、存片单、粘贴、进房和切换主题", async (p, act, choose) => {
  await choose("empty");
  await p.waitForSelector(".compact .panel-pick");
  const box = await p.locator("#yqk-shell").boundingBox();
  assert.equal(box.width, 360);
  assert.equal(box.height, 416);
  const panelActions = ["pick-file-play", "drawer-url", "pick-file-queue", "cycle-theme", "drawer-plugins"];
  for (const key of panelActions) {
    const el = p.locator("#yqk-quick [data-act=" + key + "]");
    assert(await el.evaluate(b => {
      const r = b.getBoundingClientRect();
      return b.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
    }), key);
  }
  for (const [key, focus] of [["drawer-url", "yqk-url-input"], ["drawer-room", "yqk-join-invite"]]) {
    await act(key);
    assert.equal(await p.evaluate(() => document.activeElement.id), focus);
    // WebView2 supplies the native edit menu. Neither the menu nor the
    // subsequent paste may be intercepted by the page's global handlers.
    assert(await p.locator("#" + focus).evaluate(input => {
      const opts = { bubbles: true, cancelable: true };
      const data = new DataTransfer();
      data.setData("text/plain", "https://example.invalid/video");
      return input.dispatchEvent(new MouseEvent("contextmenu", { ...opts, button: 2 })) &&
        input.dispatchEvent(new ClipboardEvent("paste", { ...opts, clipboardData: data })) &&
        document.activeElement === input;
    }));
    assert.equal((await p.locator("#yqk-shell").boundingBox()).width, 360);
    await p.keyboard.press("Escape");
    await p.waitForSelector(".panel-pick");
  }
  await choose("lobby");
  await p.waitForSelector(".compact #yqk-chat-input");
  assert.equal((await p.locator("#yqk-shell").boundingBox()).width, 360);
  for (const key of ["room-ready", "drawer-invite", "list-room", "list-personal"]) {
    assert(await p.locator("[data-act=" + key + "]:visible").count() === 1, key);
  }
  assert.equal(await p.locator("#video-slot").isVisible(), false);
});

check("续播只展示未完播项，最后一条和已完播项都可清理", async (p, act, choose) => {
  await choose("home-resume");
  await p.waitForSelector("#yqk-resume");
  const count = await p.locator("#yqk-landing [data-act=pick-personal]").count();
  await act("toggle-history");
  assert.equal(await p.locator("[data-act=history-remove]").count(), 2);
  await p.locator('[data-act=history-remove][data-id=h_1]').click();
  await p.waitForSelector("#yqk-resume", {state: "detached"});
  await act("toggle-history");
  await act("toggle-history");
  assert.equal(await p.locator("[data-act=history-remove]").count(), 1);
  await act("history-clear");
  await p.waitForSelector("[data-act=toggle-history]", {state: "detached"});
  assert.equal(await p.locator("#yqk-landing [data-act=pick-personal]").count(), count);
});

check("继续观看使用同一个历史 ID 重新确认域名，取消和失败保留选片页", async (p, act, choose) => {
  await choose("home-resume");
  await p.waitForSelector("#yqk-resume");
  await p.evaluate(() => {
    const mock = window.YqkPreview.mock, request = mock.request;
    window.attempts = [];
    mock.request = async (name, data) => {
      if (name !== "history.resume") return request(name, data);
      window.attempts.push(data);
      if (!data.trust_once) throw {code: "UNTRUSTED_DOMAIN", host: "new.example.org"};
      if (window.attempts.length === 3) throw {code: "BAD_REQUEST", message: "文件不可用"};
      return request(name, data);
    };
  });
  await act("history-resume");
  await act("trust-cancel");
  await act("history-resume");
  await act("trust-confirm");
  await p.waitForSelector("#yqk-resume");
  assert.equal(await p.locator("#video-slot").isVisible(), false);
  assert.deepEqual(await p.evaluate(() => window.attempts[2]), {id:"h_1", trust_once:true, trust_host:"new.example.org"});
  await act("history-resume");
  await act("trust-confirm");
  await p.waitForFunction(() => window.YqkPreview.app.getState().playback.pos >= 310);
  assert(await p.locator("#video-slot").isVisible());
});

check("小窗与放映切换保留房间状态、输入焦点、草稿和聊天阅读位置", async p => {
  const input = await p.waitForSelector("#yqk-chat-input");
  const slot = await p.waitForSelector("#video-slot");
  await input.fill("还没发出去");
  await p.evaluate(() => {
    const {app, mock} = window.YqkPreview;
    for (let i = 0; i < 30; i++) mock.hostEvent("plugin.event", {
      plugin_id: "sync", name: "room.chat", data: {from:"朋友", text:"消息" + i},
    });
    document.querySelector("#yqk-messages").scrollTop = 30;
    app.openBrowse();
  });
  await p.waitForSelector(".has-mini-video");
  await p.waitForSelector(".yqk-flip-ghost", {state:"detached"});
  for (const width of [1280, 749]) {
    await p.setViewportSize({width, height:600});
    assert(await slot.evaluate(el => {
      const r = el.getBoundingClientRect(), ctrl = document.querySelector(".yqk-mini-dock-ctrl").getBoundingClientRect();
      return r.width >= 150 && r.bottom <= ctrl.top && Math.abs(r.right - ctrl.right) < 1;
    }));
  }
  await p.evaluate(() => window.YqkPreview.mock.hostEvent("window.gesture", {kind:"tap"}));
  await p.waitForSelector("#yqk-deck");
  assert(await slot.evaluate(el => el === document.querySelector("#video-slot")));
  assert(await input.evaluate(el => el === document.activeElement && el.value === "还没发出去"));
  assert(await p.evaluate(() => window.YqkPreview.app.getState().room.following));
  assert.equal(await p.locator("#yqk-messages").evaluate(el => el.scrollTop), 30);
});

check("原生拖入时保留画面并显示分区，取消后清掉截图，锁定时不弹出", async p => {
  const drag = active => p.evaluate(active => window.YqkPreview.mock.hostEvent("window.drag", {active}), active);
  await drag(true);
  await p.waitForSelector(".yqk-drag-backdrop");
  assert.deepEqual(await p.locator("#yqk-drop-zone [data-drop-mode]").evaluateAll(els => els.map(el => el.dataset.dropMode)), ["play","queue","room"]);
  assert(await p.evaluate(() => {
    const img = document.querySelector(".yqk-drag-backdrop");
    const zone = document.querySelector("#yqk-drop-zone").getBoundingClientRect();
    return getComputedStyle(img).pointerEvents === "none" &&
      document.elementFromPoint(zone.left + 50, zone.top + 40).closest("[data-drop-mode]")?.dataset.dropMode === "play";
  }));
  await drag(false);
  await drag(true);
  await drag(false);
  await p.waitForTimeout(110);
  assert.equal(await p.locator(".yqk-drag-backdrop").count(), 0);
  await p.click("#yqk-btn-lock");
  await drag(true);
  assert.equal(await p.locator("#yqk-drop-zone").isVisible(), false);
});

check("禁用历史不展示旧记录，首帧就绪和纯音频状态独立", async (p, act, choose) => {
  await choose("home-resume");
  await p.waitForSelector("#yqk-resume");
  await p.evaluate(() => YqkPreview.mock.hostEvent("history.updated", {enabled:false, items:YqkPreview.app.getState().history}));
  assert.equal(await p.locator("#yqk-resume,[data-act=toggle-history]").count(), 0);
  const update = data => p.evaluate(fields => YqkPreview.mock.hostEvent("playback.updated", {
    loaded:true, title:"片段", paused:true, dur:75, ...fields,
  }), data);
  await update({ready:false, has_video:true});
  assert.match(await p.innerText("#video-slot"), /首帧/);
  await update({ready:true, has_video:true});
  assert.equal(await p.locator("#video-slot .yqk-slot-empty").count(), 0);
  await update({ready:true, has_video:false});
  assert.match(await p.innerText("#video-slot"), /纯音频/);
});

check("成员与片单在状态更新后保留滚动位置和聚焦的操作", async (p, act) => {
  const members = Array.from({length:30}, (_,i) => ({
    me:i === 0, name:"成员 " + i, status:"watching",
  }));
  const playlist = members.map((m,i) => ({id:String(i+1), kind:"url", title:m.name}));
  await pushRoomState(p, {members, playlist, playlistTotal:40, current_id:null});
  const membersBox = p.locator(".yqk-member-list");
  const top = await membersBox.evaluate(box => box.scrollTop=135);
  await pushRoomState(p, {members:members.map((m,i)=>i ? m : {...m, status:"loading"})});
  assert.equal(await membersBox.evaluate(box => box.scrollTop), top);
  await p.click("[data-act=side-tab][data-tab=list]");
  await act("list-room");
  const list = p.locator("#yqk-side .yqk-side-scroll");
  assert.match(await list.locator(".yqk-group-label").first().innerText(), /已加载/);
  const focused = await list.locator("[data-act=pick-room]").nth(17).elementHandle();
  await focused.focus();
  const scroll = await list.evaluate(box => box.scrollTop);
  assert(scroll > 0);
  await pushRoomState(p, {latency_ms:50});
  assert(await focused.evaluate(el => el===document.activeElement));
  assert.equal(await list.evaluate(box => box.scrollTop), scroll);
});

check("聊天追加保留选区、时间和阅读位置，满 300 条后仍可回到最新消息", async (p, act) => {
  const result = await p.evaluate(() => {
    const {mock} = YqkPreview;
    const send = (name, data) => mock.hostEvent("plugin.event", {plugin_id:"sync",name,data});
    const msg = i => ({from:"同伴", text:"对话 " + i, ts:1710300000+i});
    send("room.state", {chat:Array.from({length:300}, (_,i) => msg(i))});
    const box = document.querySelector("#yqk-messages");
    const node = box.children[195].querySelector(".yqk-msg-text");
    node.scrollIntoView({block:"center"});
    getSelection().selectAllChildren(node);
    const top = node.getBoundingClientRect().top;
    send("room.state", {latency_ms:128});
    send("room.chat", msg(300));
    send("room.chat", msg(301));
    return {kept:node.isConnected, selection:String(getSelection()), count:box.childElementCount,
      delta:Math.abs(node.getBoundingClientRect().top-top), timestamp:box.lastChild.querySelector(".yqk-msg-sender span").textContent};
  });
  assert(result.kept);
  assert.equal(result.selection, "对话 195");
  assert.equal(result.count, 300);
  assert(result.delta <= 1, String(result.delta));
  assert.match(result.timestamp,/^[0-2]\d:\d{2}$/);
  const latest = p.locator("[data-act=chat-latest]");
  assert.match(await latest.innerText(), /2/);
  await act("chat-latest");
  assert(!await latest.isVisible());
  assert(await p.locator("#yqk-messages").evaluate(box => box.scrollHeight-box.clientHeight-box.scrollTop < 2));
});

check("输入法选字不发送，慢回执与发送失败不覆盖新草稿，退房清空聊天", async p => {
  const input = p.locator("#yqk-chat-input");
  await input.fill("原来的消息");
  await p.evaluate(() => {
    const {mock} = YqkPreview, orig = mock.request.bind(mock);
    window.sends = 0;
    mock.request = (type, p) => {
      if (p?.action !== "room.chat") return orig(type, p);
      sends++;
      return new Promise((resolve, reject) => {window.rejectSend = reject;});
    };
    const field = document.getElementById("yqk-chat-input");
    field.dispatchEvent(new CompositionEvent("compositionstart"));
    field.form.requestSubmit();
    field.dispatchEvent(new CompositionEvent("compositionend"));
  });
  assert.equal(await p.evaluate(() => sends), 0);
  await input.press("Enter");
  await input.fill("新的草稿");
  await p.evaluate(() => rejectSend(new Error("连接中断")));
  assert.equal(await input.inputValue(), "新的草稿");
  assert.equal(await p.evaluate(() => sends), 1);
  await pushRoomState(p, {active:false, connected:false, connecting:false});
  await p.evaluate(() => YqkPreview.mock.hostEvent("plugin.event",
    {plugin_id:"sync", name:"room.chat", data:{from:"上间房",text:"迟到的回执"}}));
  assert.deepEqual(await p.evaluate(() => YqkPreview.app.getState().room.chat), []);
});

check("聊天空格、发消息、私人选片、取消分享、回房、退房保留片单", async (p, act) => {
  const input = p.locator("#yqk-chat-input");
  await input.fill("测试");
  await input.press("Space");
  await p.keyboard.insertText("消息");
  assert.equal(await input.inputValue(), "测试 消息");
  assert.match(await p.innerText("#video-slot"), /播放中/);
  await input.press("Enter");
  await p.locator("#yqk-messages").getByText("测试 消息").waitFor();
  await p.click("[data-act=side-tab][data-tab=list]");
  await act("list-personal");
  const items = p.locator("#yqk-side [data-act=pick-personal]");
  const count = await items.count();
  assert.ok(count > 1);
  await items.nth(1).click();
  await p.waitForSelector("#yqk-stage-banner.private");
  await act("drawer-share-current");
  await act("share-cancel");
  await act("room-back");
  await act("drawer-leave");
  await act("confirm-leave");
  await items.first().waitFor();
  assert.equal(await items.count(), count);
});

check("同片回看可智能追赶、取消和立即同步，换片不显示追赶", async (p, act, choose) => {
  await act("mode-solo");
  await p.locator("#yqk-seek").evaluate(e => {
    e.value = 9;
    for (const kind of ["input", "change"]) e.dispatchEvent(new Event(kind));
  });
  await p.waitForSelector("[data-act=room-catchup]");
  assert.match(await p.innerText(".yqk-catchup"), /落后.*×.*秒追上/);
  await p.click("#yqk-btn-rate");
  await p.click("[data-action=catchup]");
  await act("cancel-catchup");
  await act("room-catchup");
  await p.waitForSelector("[data-act=cancel-catchup]");
  await act("room-back");
  await p.waitForSelector("#yqk-room-members");
  await choose("private");
  await p.waitForSelector("[data-act=drawer-share-current]");
  assert.equal(await p.locator(".yqk-catchup").count(), 0);
});

check("顶栏只有一个房间入口，切换加入和创建共用昵称，保留邀请和房间名", async (p, act, choose) => {
  await choose("empty");
  await p.waitForSelector(".compact #yqk-header [data-act=drawer-room]");
  assert.equal(await p.locator("#yqk-header [data-act=drawer-join],#yqk-header [data-act=drawer-create]").count(), 0);
  await act("drawer-room");
  await p.fill("#yqk-join-nick", "试映员");
  await p.fill("#yqk-join-invite", "YQK4-DEMO");
  await act("drawer-create");
  assert.equal(await p.inputValue("#yqk-create-nick"), "试映员");
  await p.fill("#yqk-create-room", "周末场");
  await p.fill("#yqk-create-nick", "周五");
  await act("drawer-join");
  assert.equal(await p.inputValue("#yqk-join-nick"), "周五");
  assert.equal(await p.inputValue("#yqk-join-invite"), "YQK4-DEMO");
  await act("drawer-create");
  assert.equal(await p.inputValue("#yqk-create-room"), "周末场");
  await act("drawer-room");
  assert.equal(await p.isVisible("#yqk-drawer"), false);
});

check("首页建房时，播放进度刷新后保留输入值和焦点", async (p, act, choose) => {
  await choose("solo");
  await p.waitForSelector("#yqk-side [data-act=pick-personal]");
  await act("go-home");
  await act("drawer-room");
  await act("drawer-create");
  const nick = p.locator("#yqk-drawer #yqk-create-nick");
  await nick.fill("昵称修改中");
  const time = p.locator(".yqk-hero-sub");
  const before = await time.innerText();
  await p.waitForFunction(old => document.querySelector(".yqk-hero-sub").innerText !== old, before);
  assert.equal(await nick.inputValue(), "昵称修改中");
  assert(await nick.evaluate(el => el === document.activeElement));
});

check("切换预览场景后不会留下上一条域名授权按钮", async (p, act, choose) => {
  await choose("untrusted");
  await p.waitForSelector("[data-act=trust-confirm]");
  await choose("missing");
  await p.waitForSelector("[data-act=room-rescan]");
  assert.equal(await p.locator("[data-act=trust-confirm]:visible").count(), 0);
});

for (const [preset, scope] of [["empty", "#yqk-drawer"], ["solo", "#yqk-drawer"]]) {
  check("建房切换网卡、端口映射和独立服务器 " + preset, async (p, act, choose) => {
    await p.setViewportSize({width: 840, height: 565});
    await choose(preset);
    await act("drawer-room");
    await act("drawer-create");
    const form = p.locator(scope + " #yqk-form-create");
    const select = kind => form.locator("[name=network][value=" + kind + "] + span").click();
    const config = () => form.evaluate(el => window.YqkNetwork.read(el));
    await form.locator("#yqk-create-nick").fill("阿明");
    assert.deepEqual(await config(), {mode: "lan", address: ""});
    await select("vpn");
    await p.waitForFunction(sel => document.querySelector(sel+" [name=address]")?.value === "100.80.0.8", scope);
    assert.deepEqual(await config(), {mode: "vpn", address:"100.80.0.8"});
    await select("map");
    await form.locator("[name=external]").fill("watch.example.com:18000");
    assert.deepEqual(await config(), {mode: "map", address: "127.0.0.1", local_port: "8999", external:"watch.example.com:18000"});
    await form.locator("[name=local_port]").fill("65536");
    assert.equal(await form.evaluate(el => el.checkValidity()), false);
    await select("server");
    assert.equal(await form.locator("[name=code]").getAttribute("type"), "password");
    await form.locator("[name=external]").fill("watch.example.com:9001");
    await form.locator("[name=code]").fill("only-a-mock");
    assert.deepEqual(await config(), {mode: "server", code: "only-a-mock", external:"watch.example.com:9001"});
    await select("lan");
    assert.equal(await form.locator("#yqk-create-nick").inputValue(), "阿明");
    assert.deepEqual(await config(), {mode:"lan", address:""});
    await form.locator("[type=submit]").click();
    await p.locator(".yqk-invite-box:visible").waitFor();
  });
}

check("先监听再填外部地址，允许稍后填写、修改和取消", async (p, act, choose) => {
  await choose("empty");
  await act("drawer-room");
  await act("drawer-create");
  const create = p.locator("#yqk-drawer #yqk-form-create");
  await create.locator("#yqk-create-nick").fill("小夏");
  await create.locator("[name=network][value=map] + span").click();
  assert.equal(await create.locator("[name=external]").evaluate(e => e.required), false);
  await create.getByText("先启动本地监听").click();
  await p.waitForSelector("#yqk-form-mapping");
  assert.equal(await p.innerText(".net-listening code"), "127.0.0.1:8999");
  assert.equal(await p.locator("[data-act=copy-invite]:visible").count(), 0);
  await act("drawer-close");
  await act("drawer-invite");
  const form = p.locator("#yqk-form-mapping");
  const address = form.locator("[name=external]");
  await address.fill("invalid");
  await form.locator("[type=submit]").click();
  assert.equal(await address.inputValue(), "invalid");
  await address.fill("example.org:34567");
  await form.locator("[type=submit]").click();
  assert.match(await p.innerText(".yqk-invite-box span"), /example.org:34567/);
  await act("edit-external");
  assert.equal(await address.inputValue(), "example.org:34567");
  await address.fill("test.example:9001");
  await form.getByText("取消").click();
  assert.match(await p.innerText(".yqk-invite-box span"), /example.org:34567/);
});

check("进房和退房共用同一块进度区，视频高度保持不变", async (p, act, choose) => {
  await choose("solo");
  await p.waitForSelector("#yqk-deck");
  const height = () => p.locator("#video-slot").evaluate(el => el.getBoundingClientRect().height);
  const before = await height();
  await pushRoomState(p,{active:true,connected:true,following:false,room_session:"sample",current_id:"1"});
  assert.equal(await height(),before);
  await pushRoomState(p,{active:false,connected:false,room_session:null});
  assert.equal(await height(),before);
});

check("键盘按住空格不反复切换播放，方向键松开不会跳新片", async (p, act, choose) => {
  await choose("solo");
  await p.waitForSelector("#yqk-seek");
  await p.evaluate(() => {
    document.activeElement.blur();
    const {mock, app} = YqkPreview, request = mock.request.bind(mock);
    window.ops = [];
    mock.request = (type, data) => {
      if (type.startsWith("control.")) { ops.push(type); return Promise.resolve({}); }
      return request(type,data);
    };
    const key = (name,key,repeat=false) =>
      document.dispatchEvent(new KeyboardEvent(name,{key,repeat,cancelable:true,bubbles:true}));
    key("keydown","ArrowRight");
    mock.hostEvent("playback.updated",{ ...app.getState().playback, entry:987, title:"新片" });
    key("keyup","ArrowRight");
    key("keydown"," "); key("keydown"," ",true); key("keydown"," ",true); key("keyup"," ");
  });
  assert.deepEqual(await p.evaluate(()=>window.ops), ["control.toggle_pause"]);
});

check("进度条松手之前换片、换房、切权限或取消手势都不跨目标跳转", async (p, act, choose) => {
  await choose("room");
  await p.waitForSelector("#yqk-seek");
  await p.evaluate(() => {
    const {mock,app} = YqkPreview, request = mock.request.bind(mock);
    const slider = document.querySelector("#yqk-seek");
    window.ops = [];
    mock.request = (type,data) => {
      if(type==="control.seek") { ops.push(data); return Promise.resolve({}); }
      return request(type,data);
    };
    const send = (name, shiftKey=false) =>
      slider.dispatchEvent(new PointerEvent(name,{bubbles:true,cancelable:true,shiftKey}));
    const down = () => { send("pointerdown"); slider.value=25; send("input"); };
    const finish = () => { send("change"); send("pointerup"); };
    const room = data=>mock.hostEvent("plugin.event",{plugin_id:"sync",name:"room.state",data});
    down();
    mock.hostEvent("playback.updated",{ ...app.getState().playback, entry:987, title:"新片" });
    finish();
    down(); room({room_session:"elsewhere"}); finish();
    down(); room({can_control:false}); finish();
    down(); send("pointercancel"); finish();
    room({can_control:true});
    send("pointerdown",true); slider.value=9; send("input"); finish();
  });
  assert.deepEqual(await p.evaluate(()=>window.ops), [{mode:"absolute",pos:9,scope:"personal"}]);
});

check("进度条松手消息丢失、失焦或收起后跟上实播，触屏松手仍只提交一次", async (p, act, choose) => {
  await choose("solo");
  await p.waitForSelector("#yqk-seek");
  const result = await p.evaluate(async () => {
    const { mock, app } = YqkPreview, request = mock.request.bind(mock);
    await request("control.pause", {});
    const slider = document.querySelector("#yqk-seek"), ops = [], samples = [];
    mock.request = (type, data) => {
      if (type !== "control.seek") return request(type, data);
      ops.push(data.pos); return Promise.resolve({});
    };
    mock.hostEvent("window.presentation", { role: "player", player_visible: true });
    const tick = pos => mock.hostEvent("playback.updated", { ...app.getState().playback, pos, dur: 300 });
    const pointer = (type, buttons, pointerType = "mouse") => slider.dispatchEvent(
      new PointerEvent(type, { bubbles: true, pointerId: 1, pointerType, buttons }));
    const turns = () => new Promise(resolve => setTimeout(resolve, 10));
    tick(50);
    for (const signal of ["lostpointercapture", "pointermove", "blur", "hide"]) {
      slider.focus();
      pointer("pointerdown", 1);
      slider.value = 60;
      slider.dispatchEvent(new Event("input", { bubbles: true }));
      tick(90);
      samples.push(slider.value);
      if (signal === "hide") {
        mock.hostEvent("window.presentation", { player_visible: false });
        mock.hostEvent("window.presentation", { player_visible: true });
      } else if (signal === "blur") slider.blur();
      else pointer(signal, 0);
      await turns();
      tick(120);
      samples.push(slider.value, slider.style.getPropertyValue("--v"), document.querySelector("#yqk-time-cur").textContent);
    }
    pointer("pointerdown", 1, "touch");
    slider.value = 75;
    slider.dispatchEvent(new Event("input", { bubbles: true }));
    pointer("pointerup", 0, "touch");
    pointer("lostpointercapture", 0, "touch");
    slider.dispatchEvent(new Event("change", { bubbles: true }));
    await turns();
    return { ops, samples };
  });
  assert.deepEqual(result.samples, Array(4).fill(["60", "120", "40.00%", "02:00"]).flat());
  assert.deepEqual(result.ops, [75]);
});

check("长按拖动进度条期间，播放推送保留原来的滑块", async p => {
  const slider = await p.waitForSelector("#yqk-seek");
  const rect = await slider.boundingBox();
  await p.mouse.move(rect.x + rect.width * 0.42, rect.y + 2);
  await p.mouse.down();
  try {
    await p.waitForTimeout(1200);
    assert(await slider.evaluate(el => el === document.getElementById("yqk-seek")), "拖动中的滑块被重新创建");
  } finally { await p.mouse.up(); }
});

check("765×540 窗口下所有播控按钮都位于可见舞台内", async (p, act, choose) => {
  await choose("solo");
  await p.waitForSelector("#yqk-side [data-act=pick-personal]");
  await p.click("#btn-hide-ribbon");
  await p.setViewportSize({ width: 749, height: 501 }); // 扣除 Windows 标题栏和窗口边框
  const clipped = await p.evaluate(() => {
    const stage = document.querySelector("#yqk-stage").getBoundingClientRect();
    const bar = document.querySelector(".yqk-transport").getBoundingClientRect();
    return Math.max(0, bar.bottom - stage.bottom);
  });
  assert.equal(clipped, 0);
});

check("打开影片位于播控区，倍速可直接选择，按 Esc 只关闭弹层", async (p, act, choose) => {
  await choose("solo");
  await p.waitForSelector(".yqk-open");
  assert.equal(await p.locator("#yqk-header [data-act=drawer-open]").count(), 0);
  await act("ctrl-rate");
  assert.equal(await p.locator("#yqk-tools [data-rate]").count(), 11);
  await p.click('[data-rate="1.75"]');
  await p.waitForFunction(() => document.querySelector("#yqk-btn-rate").textContent === "1.75×");
  await p.click("#yqk-btn-wide");
  await p.waitForSelector(".yqk-shell.cinema");
  await act("ctrl-rate");
  await p.keyboard.press("Escape");
  assert.equal(await p.locator("#yqk-tools").isVisible(), false);
  assert.equal(await p.locator(".yqk-shell.cinema").count(), 1);
});

check("两侧锁同高、和拉耳错开，锁住后普通窗口与宽屏移动鼠标只唤醒锁，解锁恢复原布局", async p => {
  const slot = p.locator("#video-slot");
  const locks = p.locator("[data-tool=lock][data-float=lock]");
  const chrome = p.locator("#yqk-header:visible,#yqk-deck:visible");
  // 等首次 ResizeObserver 写入真实栏高，避免拿初始占位的 120px 测量。
  await p.waitForFunction(() => {
    const deck = document.querySelector("#yqk-deck");
    return deck.offsetHeight && document.querySelector("#yqk-shell").style.getPropertyValue("--deck-h") === deck.offsetHeight + "px";
  });
  const move = () => p.evaluate(() => window.YqkPreview.mock.hostEvent("window.pointer", {active: true}));
  const centered = async () => {
    const frame = await slot.boundingBox(), rows = [];
    assert.equal(await locks.count(), 2);
    for (const edge of ["#yqk-btn-lock", "#yqk-btn-lock-right"]) {
      const b = await p.locator(edge).boundingBox();
      assert.ok(b && Math.abs(b.y + b.height / 2 - frame.y - frame.height / 2) < 70);
      rows.push(b.y);
      const gap = edge.endsWith("right") ? frame.x + frame.width - b.x - b.width : b.x - frame.x;
      const ear = p.locator('#yqk-side-ear[data-side="' + (edge.endsWith("right") ? "right" : "left") + '"]:visible');
      const handle = await ear.count() ? await ear.boundingBox() : null;
      assert.ok(gap > 0 && gap <= 24);
      if (handle) assert.ok(b.y + b.height + 12 <= handle.y, "锁与侧栏按钮须各有独立点击区域");
    }
    assert.equal(rows[0], rows[1]);
  };
  for (const wide of [false, true]) {
    if (wide) await p.click("#yqk-btn-wide");
    await move();
    await centered();
    const before = await slot.boundingBox();
    await p.click("#yqk-btn-lock-right");
    await p.waitForSelector("#yqk-shell.locked");          // 宽屏时先放完收起动作
    assert.equal(await chrome.count(), 0);
    assert.equal(await p.isVisible("#yqk-side-ear"), false);
    assert.equal(await p.locator("[data-tool=lock][aria-pressed=true]").count(), 2);
    const locked = await slot.boundingBox();
    await locks.first().waitFor({ state: "hidden", timeout: 4500 });
    await move();
    await centered();
    for (const y of [locked.y + 3, locked.y + locked.height - 3]) {
      await p.mouse.move(locked.x + 80, y);
      assert.equal(await chrome.count(), 0);
      assert.deepEqual(await slot.boundingBox(), locked);
    }
    await p.click("#yqk-btn-lock");
    assert.equal(await chrome.count(), 2);
    assert.deepEqual(await slot.boundingBox(), before);
  }
});

check("宽屏静置隐藏三边，唤回后不打断输入，画中画可还原", async (p, act) => {
  await p.click("#yqk-btn-wide");
  await act("toggle-fold");
  await p.waitForSelector("#yqk-side");
  const rect = await p.locator("#video-slot").boundingBox();
  await p.waitForSelector(".cinema.idle", { timeout: 5000 });
  for (const selector of ["#yqk-header", "#yqk-side", "#yqk-deck"])
    assert.equal(await p.locator(selector).isVisible(), false);
  assert.deepEqual(await p.locator("#video-slot").boundingBox(), rect);
  await p.mouse.move(rect.x + 40, rect.y + 180);
  await act("toggle-fold");
  await p.fill("#yqk-chat-input", "正在输入");
  await p.waitForTimeout(2850);
  assert.equal(await p.locator("#yqk-chat-input").inputValue(), "正在输入");
  assert(await p.locator("#yqk-chat-input").isVisible());
  await p.click("#yqk-btn-pip");
  await p.waitForSelector(".cinema.mini");
  await p.click("#yqk-btn-pip");
  await p.waitForSelector(".cinema:not(.mini)");
  await p.click("#yqk-btn-wide");
  await p.waitForSelector("#yqk-shell:not(.cinema)");
});

check("弹幕设置只提交改动过的滑条，保留其他窗口保存的值", async (p, act, choose) => {
  await choose("solo");
  await p.click("#btn-hide-ribbon");
  await p.evaluate(() => {
    const mock = YqkPreview.mock, request = mock.request.bind(mock);
    window.edits = [];
    mock.request = (type, body) => {
      if (type === "plugin.call" && body.plugin_id === "danmaku" && body.action === "settings") {
        window.edits.push(body.args);
      }
      return request(type, body);
    };
  });
  await act("ctrl-sub");
  await p.locator("#adjust-size").press("Home");
  await p.click("[data-action=apply]");
  await act("ctrl-sub");
  await p.locator("#adjust-area").press("End");
  await p.click("[data-action=apply]");
  assert.deepEqual(await p.evaluate(() => window.edits), [{size:20}, {area:1}]);
  await act("ctrl-sub");
  assert.equal(await p.locator("#adjust-size").inputValue(), "20");
  await p.click("[data-action=apply]");
  assert.equal(await p.evaluate(() => window.edits.length), 2);
  await act("ctrl-sub");
  await p.click("[data-action=defaults]");
  await p.click("[data-action=apply]");
  assert.deepEqual(await p.evaluate(() => window.edits[2]), {size:46, area:0.75, opacity:0.85, duration:9});
});

check("窄屏可点击清晰度、弹幕、音量和亮度控件", async (p, act, choose) => {
  await choose("solo");
  await p.click("#btn-hide-ribbon");
  await p.setViewportSize({ width: 704, height: 441 });
  await p.click("#yqk-btn-quality");
  await p.click('[data-height="720"]');
  await p.waitForFunction(() => document.querySelector("#yqk-btn-quality").textContent === "720P");
  await p.click("#yqk-btn-volume");
  await p.locator("#adjust-volume").press("Home");
  assert.equal(await p.locator("#adjust-volume").inputValue(), "0");
  await p.click("#yqk-btn-brightness");
  await p.locator("#adjust-brightness").press("End");
  assert.equal(await p.locator("#adjust-brightness").inputValue(), "100");
  await act("ctrl-sub");
  await p.locator("#adjust-size").press("Home");
  await p.click("[data-action=apply]");
  await act("ctrl-sub");
  assert.equal(await p.locator("#adjust-size").inputValue(), "20");
  assert(await p.locator("#yqk-btn-fs").evaluate(el =>
    el.getBoundingClientRect().right <= document.querySelector("#yqk-stage").getBoundingClientRect().right));
});

check("画面手势、方向键长按变速，长按时离开房间进度并标出房间位置，锁定后一起锁", async p => {
  await p.waitForSelector("#yqk-room-members");
  const host = (kind, x = 0.5, more = {}) => p.evaluate(a => window.YqkPreview.mock.hostEvent("window.gesture", a),
    Object.assign({ kind, x, y: 0.5, shift: false, ctrl: false }, more));
  const pb = () => p.evaluate(() => window.YqkPreview.app.getState().playback);
  const until = (fn, arg) => p.waitForFunction(fn, arg);
  await until(() => window.YqkPreview.app.getState().playback.loaded);
  await p.evaluate(() => { localStorage.removeItem("yqk-locked"); document.activeElement?.blur(); });

  const paused = (await pb()).paused;
  await host("tap");
  await until(w => window.YqkPreview.app.getState().playback.paused !== w, paused);
  await host("tap");
  await until(w => window.YqkPreview.app.getState().playback.paused === w, paused);

  const slot = await p.locator("#video-slot").boundingBox();
  await host("wheel", 0.8, { step: 1 });
  assert.equal(await p.getAttribute("#yqk-meter", "data-side"), "right");
  const vol = await p.locator("#yqk-meter").boundingBox();
  assert.ok(vol.x > slot.x + slot.width / 2, "音量条在右半边");
  await host("wheel", 0.2, { step: -1 });
  assert.equal(await p.getAttribute("#yqk-meter", "data-side"), "left");
  const bri = await p.locator("#yqk-meter").boundingBox();
  assert.ok(bri.x + bri.width < slot.x + slot.width / 2, "亮度条在左半边");

  assert.equal(await p.locator("#yqk-seek-room").isVisible(), false);
  await host("hold_start");
  await p.locator("#yqk-boost").getByText(/2× 加速播放 · 暂时离开房间进度/).waitFor();
  await until(() => window.YqkPreview.app.getState().playback.rate === 2);
  await p.waitForSelector("#yqk-stage-banner.private");
  await p.waitForSelector("#yqk-seek-room", { state: "visible" });
  assert.match(await p.innerText("#yqk-time-room"), /房间 \d/);
  await host("hold_end");
  await p.waitForSelector("#yqk-boost", { state: "hidden" });
  await until(() => window.YqkPreview.app.getState().playback.rate === 1);

  const pos = (await pb()).pos;
  await p.keyboard.press("ArrowRight");
  await until(x => window.YqkPreview.app.getState().playback.pos >= x + 4, pos);
  await p.keyboard.down("ArrowLeft");
  await p.locator("#yqk-boost").getByText(/0\.5× 慢放/).waitFor();
  await until(() => window.YqkPreview.app.getState().playback.rate === 0.5);
  await p.keyboard.up("ArrowLeft");
  await p.waitForSelector("#yqk-boost", { state: "hidden" });
  await until(() => window.YqkPreview.app.getState().playback.rate === 1);

  await p.keyboard.press("l");
  const shell = p.locator(".yqk-shell");
  assert(await shell.evaluate(el => el.classList.contains("locked")));
  const before = await pb();
  assert(await p.locator("#yqk-seek").evaluate(el => { el.focus(); return document.activeElement !== el; }),
    "锁定时不能再用键盘聚焦进度条");
  await p.locator("#yqk-seek").evaluate(el => {
    el.value = 1;
    el.dispatchEvent(new Event("change"));
  });
  for (const kind of ["tap", "double", "hold_start"]) await host(kind);
  await host("wheel", 0.8, { step: 1 });
  for (const key of ["ArrowRight", " ", "f"]) await p.keyboard.press(key);
  await p.waitForTimeout(400);
  const after = await pb();
  assert.equal(after.paused, before.paused);
  assert.equal(after.rate, 1);
  assert.ok(Math.abs(after.pos - before.pos) < 2.5, "锁定时方向键不跳转");
  assert.equal(await p.locator("#yqk-boost").isVisible(), false);
  assert.match(await p.innerText("#yqk-meter"), /已锁定/);
  assert.equal(await p.locator("#yqk-deck").evaluate(el => getComputedStyle(el).pointerEvents), "none");
  assert.equal(await p.evaluate(() => localStorage.getItem("yqk-locked")), "1");
  await p.click("#yqk-btn-lock");
  assert.equal(await shell.evaluate(el => el.classList.contains("locked")), false);
  assert.equal(await p.evaluate(() => localStorage.getItem("yqk-locked")), "0");
});

// 列表换位动画约 0.2 秒，量位置前先等它停下。
const settled = p => p.waitForFunction(() => document.getAnimations().every(a =>
  a.playState !== "running" || a.effect.getTiming().iterations === Infinity));

function pushRoomState(p, data) {
  return p.evaluate(data => YqkPreview.mock.hostEvent("plugin.event",
    { plugin_id: "sync", name: "room.state", data }), data);
}

check("分 P 拖放从同一视频补全，预览流不入队，普通签名链接不改写", async p => {
  const values = await p.evaluate(() => {
    const base = "https://www.bilibili.com/video/BV17Ky6zqETA/";
    const signed = "https://video.example.org/x?z=%2F&r=1&r=2#keep";
    const clip = "https://cache.bilivideo.cn/upgcxcode/demo-preview.mp4?sign=test";
    const html = '<a href="/video/BV17Ky6zqETA/?spm=x&amp;p=3"><img src="//example.org/ignored.png"></a>';
    function drop(uri, plain, fragment, moz) {
      const entries = {"text/uri-list":uri, "text/plain":plain, "text/html":fragment, "text/x-moz-url":moz};
      const result = YqkLinks.readDropLink({ getData: k => entries[k] || "" });
      return result.url || (result.preview ? "preview" : "");
    }
    return [
      drop(clip, base, html), drop(clip), drop(base, "", html),
      drop(base + "?p=2", "", html), drop(base + "?p=1", "", html),
      drop(base, "", '<a href="/video/av123/?p=4">推荐</a>'),
      drop(base, "【分享】 " + base + "?p=6"), drop(signed, base, html),
      drop(clip, "", "", base + "?page=12\n标题"),
      drop(base, "", '<a href="?p=4">下一节</a>'),
      drop(clip, "", '<a href="javascript:alert(1)">无效</a>'),
      drop("https://cdn.bilivideo.com.example.org/video.mp4", "", html),
      drop("https://player.bilibili.com/player.html?aid=123&page=7"),
      drop(base + "index_8.html"), drop(base + "p9"),
      drop("https://www.bilibili.com/list/ml0123?bvid=BV17Ky6zqETA&p=6"),
      drop(clip, "https://space.bilibili.com/1234", html),
      drop(base + "?spm=abc&amp;p=3"),
      drop("https://bilibili.com.example.org/video/av123/?p=3", "", html)
    ];
  });
  const b = "https://www.bilibili.com/video/BV17Ky6zqETA/";
  assert.deepEqual(values, [
    b+"?p=3","preview",b+"?p=3",b+"?p=2",b,b,b+"?p=6",
    "https://video.example.org/x?z=%2F&r=1&r=2#keep",b+"?p=12",b+"?p=4","preview",
    "https://cdn.bilivideo.com.example.org/video.mp4","https://www.bilibili.com/video/av123/?p=7",
    b+"?p=8",b+"?p=9",b+"?p=6",b+"?p=3",b+"?p=3","https://bilibili.com.example.org/video/av123/?p=3"
  ]);
});

check("分 P 编号随链接刷新，手选后分别加入个人和房间，不影响其他网址", async (p, act, choose) => {
  const b = "https://www.bilibili.com/video/BV17Ky6zqETA/";
  await choose("lobby");
  await p.waitForFunction(() => YqkPreview.app.getState().room.session);
  await p.evaluate(url => YqkPreview.app.openUrlWithValue(url), b + "?p=3");
  const field = p.locator("#yqk-url-part");
  assert.equal(await field.inputValue(), "3");
  await p.fill("#yqk-url-input", "https://example.org/?p=4");
  assert(!await field.isVisible());
  await p.fill("#yqk-url-input", b);
  assert.equal(await field.inputValue(), "1");
  await field.fill("0");
  await act("url-room");
  assert(await field.isVisible());
  await field.fill("4");
  assert.equal(await p.inputValue("#yqk-url-input"), b+"?p=4");
  await act("url-room");
  await p.waitForSelector("#yqk-form-url", {state:"detached"});
  assert.equal(await p.evaluate(() => YqkPreview.app.getState().room.playlist.at(-1).uri), b+"?p=4");
  await p.evaluate(url => YqkPreview.app.openUrlWithValue(url), b+"?p=2");
  await field.fill("5");
  await act("url-queue");
  await p.waitForSelector("#yqk-form-url", {state:"detached"});
  assert.equal(await p.evaluate(() => YqkPreview.app.getState().queue.items.at(-1).uri), b+"?p=5");
});

check("链接加入房间片单仅发一次，保留原网址，不开播也不收藏", async (p, act, choose) => {
  await choose("lobby");
  await p.waitForSelector("#yqk-landing [data-act=list-personal]");
  await act("list-personal");
  await act("drawer-url");
  const url = "https://example.org/watch?b=2&a=%2F&b=3#clip";
  await p.fill("#yqk-url-input", url);
  const before = await p.evaluate(() => {
    const { mock, app } = YqkPreview, st = app.getState(), request = mock.request;
    window.adds = [];
    mock.request = (type, payload) => {
      if (type === "plugin.call" && payload.action === "room.add") adds.push(payload.args);
      return request.call(mock, type, payload);
    };
    return { personal: st.queue.total, room: st.room.playlist.length, session: st.room.session,
      playing: st.room.currentItemId };
  });
  await p.locator("[data-act=url-room]").evaluate(b => { b.click(); b.click(); });
  await p.waitForSelector("#yqk-form-url", {state:"detached"});
  assert.deepEqual(await p.evaluate(() => adds), [{input:url, play:false, room_session:before.session}]);
  assert.deepEqual(await p.evaluate(() => {
    const st = YqkPreview.app.getState();
    return [st.queue.total, st.room.playlist.length, st.room.playlist.at(-1).uri,
      st.room.currentItemId, st.listScope];
  }), [before.personal, before.room+1, url, before.playing, "room"]);
});

check("链接粘贴不自动分享，失败保留草稿，换房后禁用原分享入口", async (p, act, choose) => {
  await choose("room");
  await p.waitForFunction(() => YqkPreview.app.getState().room.session);
  await p.evaluate(() => {
    const {mock, app} = YqkPreview, request = mock.request;
    window.attempts = 0;
    mock.request = (type, payload) => {
      if (type === "plugin.call" && payload.action === "room.add") {
        attempts++;
        return Promise.reject(new Error("链接解析超时"));
      }
      return request.call(mock, type, payload);
    };
    app.openUrlWithValue("file:///private.mkv");
  });
  await act("url-room");
  assert.equal(await p.evaluate(() => attempts), 0);
  const url = "https://b23.tv/example";
  await p.fill("#yqk-url-input", url);
  await act("url-room");
  await p.getByText("链接解析超时").first().waitFor();
  assert(await p.isEnabled("[data-act=url-room]"));
  await pushRoomState(p, {room_session:"other-room",invite:"changed"});
  assert(await p.isDisabled("[data-act=url-room]"));
  assert.equal(await p.inputValue("#yqk-url-input"), url);
  await act("url-queue");
  await p.waitForSelector("#yqk-form-url", {state:"detached"});
  assert.deepEqual(await p.evaluate(() => {
    const st = YqkPreview.app.getState();
    return [attempts, st.queue.items.at(-1).uri, st.listScope];
  }), [1, url, "personal"]);
});

check("链接框单人时没有分享，窄面板按回车仍只在本机打开", async (p, act, choose) => {
  await choose("empty");
  await act("drawer-url");
  assert.equal(await p.locator("[data-act=url-room]").count(),0);
  await act("drawer-close");
  await choose("lobby");
  await p.waitForFunction(() => YqkPreview.app.getState().room.session);
  await p.addStyleTag({content:".preview-ribbon{display:none} #app-root:has(.compact){padding:0}"});
  await p.setViewportSize({width:300,height:416});
  await p.evaluate(() => {
    const {app,mock}=YqkPreview, request=mock.request;
    mock.hostEvent("window.presentation",{role:"panel"});
    window.linkCalls=[];
    mock.request = (type,payload) => {
      if (type === "open" || type === "queue.add" || payload?.action === "room.add") {
        linkCalls.push(type);
        return Promise.resolve({status:"loaded"});
      }
      return request.call(mock,type,payload);
    };
    app.openUrlWithValue("https://example.org/watch");
  });
  await settled(p);
  assert(await p.locator("#yqk-form-url").evaluate(form => {
    const drawer=form.closest("#yqk-drawer").getBoundingClientRect();
    return [...form.querySelectorAll("button")].every(b => {
      const r=b.getBoundingClientRect();
      return r.width>0 && r.left>=drawer.left && r.right<=drawer.right && r.bottom<=drawer.bottom+1;
    });
  }));
  await p.press("#yqk-url-input","Enter");
  assert.deepEqual(await p.evaluate(()=>linkCalls),["open"]);
});

check("房间片单翻页按实际行数取数，调序或退房丢弃在途响应", async (p, act, choose) => {
  await choose("lobby");
  await p.waitForSelector("#yqk-landing [data-act=list-room]");
  await p.evaluate(() => {
    const mock = YqkPreview.mock, request = mock.request.bind(mock);
    window.reads = [];
    window.playlist = (rev, offset, ids) => ({
      rev, total: 4, offset, items: ids.map(id => ({id, title:id, kind:"url"})),
    });
    mock.request = (type, body) => {
      if (body?.action !== "room.playlist") return request(type, body);
      reads.push(body.args.offset);
      return new Promise(resolve => { window.returnPage = resolve; });
    };
    window.firstPage = (rev, ids) => mock.hostEvent("plugin.event",
      { plugin_id:"sync", name:"room.playlist", data:playlist(rev, 0, ids) });
    firstPage(1, ["a"]);
  });
  const rows = () => p.locator("#yqk-landing [data-row-id]").evaluateAll(list => list.map(x => x.dataset.rowId));
  await act("room-more");
  await p.evaluate(() => {
    firstPage(2, ["c","b"]);
    returnPage(playlist(1, 1, ["b","c","d"]));
  });
  assert.deepEqual(await rows(), ["c","b"]);
  await act("room-more");
  await p.evaluate(() => returnPage(playlist(2, 2, ["a","d"])));
  assert.deepEqual(await rows(), ["c","b","a","d"]);
  assert.equal(await p.locator("#yqk-landing [data-act=room-more]").count(), 0);
  await p.evaluate(() => firstPage(3, ["c"]));
  await act("room-more");
  await pushRoomState(p, {active:false, connected:false, connecting:false});
  await p.evaluate(() => returnPage(playlist(3, 1, ["b","d","a"])));
  assert.deepEqual(await p.evaluate(() => reads), [1,2,1]);
  assert.deepEqual(await p.evaluate(() => YqkPreview.app.getState().room.playlist), []);
});

check("个人片单翻页发现另一进程已改写相同条数时只显示最新版本", async (p, act, choose) => {
  await choose("empty");
  await p.evaluate(() => {
    const mock = YqkPreview.mock, request = mock.request.bind(mock);
    const page = (rev, offset, id) => ({rev, offset, total:2, items:[{id, title:id, kind:"url"}]});
    mock.hostEvent("queue.updated", page(10, 0, "a"));
    window.reads = [];
    mock.request = async (type, body) => {
      if (type !== "queue.list") return request(type, body);
      reads.push(body.offset);
      return page(11, body.offset, body.offset ? "a" : "b");
    };
  });
  await act("queue-more");
  const ids = () => p.evaluate(() => YqkPreview.app.getState().queue.items.map(x => x.id));
  assert.deepEqual(await ids(), ["b"]);
  await act("queue-more");
  assert.deepEqual(await ids(), ["b","a"]);
  assert.deepEqual(await p.evaluate(() => reads), [1,0,1]);
});

check("窄窗自己看和重连均能退出房间，切换与重连不清空聊天草稿", async (p, act) => {
  await p.evaluate(() => { YqkPreview.mock.panelCommand = async () => ({}); });
  await p.fill("#yqk-chat-input", "草稿");
  await act("mode-solo");
  await act("go-home");
  await p.waitForSelector(".compact .panel-caption");
  await act("drawer-leave");
  await p.waitForSelector("[data-act=confirm-leave]");
  await p.keyboard.press("Escape");
  await pushRoomState(p, { connected: false, connecting: true });
  await p.waitForSelector("#yqk-header .yqk-connecting");
  const spinner = () => p.locator("#yqk-header .yqk-connecting").evaluate(el => getComputedStyle(el, "::before").animationName);
  assert.equal(await spinner(), "yqkConnect");
  await p.emulateMedia({ reducedMotion: "reduce" });
  assert.equal(await spinner(), "none");
  assert.equal(await p.inputValue("#yqk-chat-input"), "草稿");
  await act("drawer-leave");
  await act("confirm-leave");
  await p.waitForSelector(".compact [data-act=drawer-room]");
});

check("首次加入有影片的房间停留在窄窗，主动加入同看才展开", async (p, act, choose) => {
  await choose("empty");
  await p.waitForSelector(".compact .panel-pick");
  await act("drawer-room");
  await p.fill("#yqk-join-invite", "YQK4-TEST");
  await p.fill("#yqk-join-nick", "测试");
  await p.click("#yqk-form-join [type=submit]");
  await p.waitForSelector(".compact #yqk-stage-banner.waiting [data-act=room-back]");
  await pushRoomState(p, {current_id:null, waiting:true, private:true});
  assert.equal(await p.isVisible("#yqk-stage-banner.waiting"), false);
  await pushRoomState(p, {current_id:"rm_join_1", waiting:true, private:true});
  assert.equal(await p.isVisible("#video-slot"), false);
  await act("room-back");
  await p.waitForSelector("#yqk-shell:not(.compact) #video-slot");
  assert.equal(await p.isVisible("#yqk-stage-banner.waiting"), false);
});

check("房间换片保持窗口形态，手动收起后收到播放事件不强制展开", async (p, act) => {
  await p.emulateMedia({ reducedMotion: "reduce" });
  for (const compact of [false, true]) {
    if (compact) await act("go-home");
    await pushRoomState(p, { loading: true, private: false });
    const shape = () => p.evaluate(() => document.querySelector("#yqk-shell").classList.contains("compact"));
    await p.evaluate(() => YqkPreview.mock.hostEvent("playback.updated", {loaded: false}));
    assert.equal(await shape(), compact);
    await p.evaluate(() => YqkPreview.mock.hostEvent("playback.updated", {loaded: true, title: "下一部"}));
    await pushRoomState(p, {loading:false});
    assert.equal(await shape(), compact);
  }
});

check("提示、成员和追赶不挤压画面，收起侧栏后回房和追赶留在播控栏", async (p, act) => {
  await p.waitForTimeout(300);
  const box = await p.locator("#video-slot").boundingBox();
  await act("mode-solo");
  await pushRoomState(p, { members: [{ name: "测试" }] });
  await p.evaluate(() => YqkPreview.mock.hostEvent("ui.toast", { level:"info", text:"加入了房间" }));
  await p.waitForSelector("#yqk-side #yqk-stage-banner");
  await p.waitForSelector("#yqk-side #yqk-toast");
  assert.deepEqual(await p.locator("#video-slot").boundingBox(), box);
  await act("toggle-fold");
  await pushRoomState(p, {replay:true, catchup:{direction:"behind", gap:5, rate:1.25, eta:20}});
  await p.waitForSelector("#yqk-deck-right [data-act=room-catchup]");
  assert.equal(await p.isVisible("#yqk-stage-banner"), false);
  assert.equal(await p.locator("[data-act=room-back]:visible").count(), 1);
  await p.waitForSelector("#yqk-deck-right [data-act=room-back]");
  await p.evaluate(() => YqkPreview.mock.hostEvent("ui.toast", {level:"info", text:"新的通知"}));
  await p.waitForSelector("#yqk-shell > #yqk-notices #yqk-toast");
  await act("toggle-fold");
  await p.waitForSelector("#yqk-side #yqk-stage-banner .yqk-banner-actions [data-act=room-catchup]");
  assert.equal(await p.isVisible("#yqk-deck-right [data-act=room-catchup]"), false);
});

check("独立放映窗边缘收放侧栏，按钮响应窗口状态，保留未提交的链接", async p => {
  await p.setViewportSize({width:765,height:540});
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation",
    {role:"player", docked:"right", player_visible:true, panel_visible:true}));
  const toggle = p.locator(".role-player #yqk-side-ear[data-act=toggle-fold][data-float=ear]");
  await toggle.waitFor();
  for (const action of ["toggle-fold", "cycle-theme", "drawer-settings", "drawer-plugins"])
    assert.equal(await p.locator('#yqk-header [data-act="' + action + '"]').count(), 0);
  for (const docked of ["left", "none", "right"]) {
    await p.evaluate(docked => YqkPreview.mock.hostEvent("window.state", {docked}), docked);
    const side = docked === "left" ? "left" : "right";
    await p.waitForSelector('#yqk-side-ear[data-side="' + side + '"]');
    const rect = await toggle.boundingBox();
    const video = await p.locator("#video-slot").boundingBox();
    const all = await p.locator("#yqk-shell").boundingBox();       // 固定在窗口正中，跟面板那只对齐
    assert.ok(Math.abs(rect.y + rect.height/2 - all.y - all.height/2) <= 1, JSON.stringify([rect, all]));
    assert.ok(rect.y > video.y && rect.y + rect.height < video.y + video.height);
    assert.ok(Math.abs(side === "left" ? rect.x - video.x : rect.x + rect.width - video.x - video.width) <= 1);
  }
  async function expectPanel(visible) {
    const name = visible ? "收起侧边栏" : "展开侧边栏";
    await p.getByRole("button", { name, exact:true }).waitFor();
    assert.equal(await toggle.getAttribute("aria-expanded"), String(visible));
    assert.equal(await toggle.getAttribute("title"), name);
    assert.equal(await toggle.evaluate(b => b.classList.contains("lit")), visible);
    assert.equal(await p.isVisible("#yqk-side"), false);
  }
  await expectPanel(true);
  // 面板就在旁边时，顶栏不重复摆邀请和退出；收起面板才补上
  const room = p.locator("#yqk-header :is([data-act=drawer-invite],[data-act=drawer-leave])");
  assert.equal(await room.count(), 0);
  await toggle.click();
  await expectPanel(false);
  assert.equal(await room.count(), 2);
  await toggle.click();
  await expectPanel(true);
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.state", {panel_visible:false}));
  await expectPanel(false);
  const draft = "https://example.invalid/new-video";
  await p.evaluate(url => YqkPreview.app.openUrlWithValue(url), draft);
  await toggle.click();
  assert.equal(await p.inputValue("#yqk-url-input"), draft);
  await p.keyboard.press("Escape");
  await expectPanel(true);
});

check("独立放映窗单轨、双轨与追赶操作都在播控栏内，切换不改变画面", async (p, act) => {
  await p.addStyleTag({content:".preview-ribbon{display:none}"});
  await p.setViewportSize({width:765,height:540});
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation", {role:"player",docked:"right"}));
  await p.waitForSelector(".role-player #video-slot");
  await p.waitForTimeout(300);
  const before = await p.locator("#video-slot").boundingBox();
  await act("mode-solo");
  for (const [direction, button] of [["ahead","room-wait-sync"], ["behind","room-catchup"]]) {
    await pushRoomState(p, {following:false,replay:true,catchup:{direction, gap:5, rate:1.25, eta:20}});
    await p.waitForSelector("#yqk-deck-right [data-act=" + button + "]");
    assert.equal(await p.locator("[data-act=room-back]:visible").count(), 1);
    assert.equal(await p.isVisible("#yqk-stage-banner"), false);
    assert.deepEqual(await p.locator("#video-slot").boundingBox(), before);
    const controls = ["#yqk-deck-right [data-act=room-back]", "#yqk-seek-public", "#yqk-seek", "#yqk-btn-toggle"];
    let bottom = before.y + before.height;
    for (const selector of controls) {
      const r = await p.locator(selector).boundingBox();
      assert(r && r.width > 0 && r.y >= bottom && r.y+r.height <= 540, selector + JSON.stringify(r));
      bottom = r.y+r.height;
    }
  }
});

check("独立面板留足当前影片、分组和迷你播控的空间", async (p) => {
  await p.setViewportSize({width:384,height:644});
  await p.addStyleTag({content:".preview-ribbon{display:none}"});
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation", {role:"panel",docked:"right"}));
  await p.waitForSelector(".role-panel #yqk-mini-toggle");
  const list = await p.locator("#yqk-landing").boundingBox();
  const row = await p.locator("#yqk-landing .yqk-row.chosen").boundingBox();
  assert(row && row.y+row.height<=list.y+list.height);
  assert(await p.isVisible("#yqk-mini-toggle svg"));
  assert(await p.isVisible("#yqk-dock-ear[data-side=left]"));
});

check("面板收到放映窗铺满、全屏的状态后排版不变，开着功能页也留着拉耳", async (p, act) => {
  await p.setViewportSize({width:384,height:644});
  await p.addStyleTag({content:".preview-ribbon{display:none}"});
  const state = extra => p.evaluate(extra => {
    YqkPreview.mock.hostEvent("window.presentation", { role:"panel", docked:"right", player:true, bridge:true, player_visible:true,
      panel_visible:true, wide:false, fullscreen:false, pip:false, seam:17.5, ...extra });
  }, extra);
  const look = () => p.evaluate(() => {
    const at = s => { const r = document.querySelector(s).getBoundingClientRect(); return [r.x, r.y, r.width, r.height].map(Math.round); };
    const form = document.querySelector("#yqk-drawer");
    return { shell: document.querySelector("#yqk-shell").className, header: at("#yqk-header"), main: at("#yqk-main"),
      ear: at("#yqk-dock-ear"), form: form.hidden ? null : at("#yqk-drawer") };
  });
  await state({});
  // 跟真机一样，面板开着时片子才加载进来。
  for (const loaded of [false, true]) {
    await p.evaluate(loaded => YqkPreview.mock.hostEvent("playback.updated",
      { ...YqkPreview.app.getState().playback, loaded, ready: loaded, paused: true, dur: 200, pos: 20 }), loaded);
  }
  await p.waitForSelector(".role-panel #yqk-mini-toggle");
  for (const open of [false, true]) {
    if (open) {
      await act("drawer-plugins");
      await p.waitForSelector("#yqk-drawer:not([hidden])");
    }
    await state({});
    await p.waitForTimeout(260);
    const plain = await look(), shell = await p.locator("#yqk-shell").boundingBox();
    assert(plain.header[1] + plain.header[3] <= plain.main[1] + 1, "顶栏不盖住内容 " + JSON.stringify(plain));
    assert.deepEqual(plain.ear.slice(2), [16, 64]);
    assert.equal(plain.ear[1] + 32, Math.floor(shell.y + shell.height / 2 + 17.5 + 0.05), "拉耳按宿主给的差值对齐");
    if (open) assert.deepEqual([plain.form[0], plain.form[2]], [Math.round(shell.x), Math.round(shell.width)], "功能页占满面板宽度");
    for (const extra of [{ wide:true }, { fullscreen:true }, { pip:true }, { wide:true, fullscreen:true }]) {
      await state(extra);
      await p.waitForTimeout(60);
      assert.deepEqual(await look(), plain, JSON.stringify(extra));
    }
  }
});

check("插件市场在左右挂靠下都居中，收放按钮不占用列表和滚动条", async (p, act, choose) => {
  await choose("solo");
  await p.addStyleTag({content:".preview-ribbon{display:none}"});
  const dock = docked => p.evaluate(docked => YqkPreview.mock.hostEvent("window.presentation",
    { role:"panel", docked, wide:true, player_visible:true, panel_visible:true, seam:16 }), docked);
  await dock("right");
  await openSkins(p, true);
  for (const width of [300, 360, 440]) {
    await p.setViewportSize({width, height:644});
    for (const side of ["right", "left"]) {
      await dock(side);
      await p.waitForSelector('#yqk-dock-ear[data-side="' + (side === "right" ? "left" : "right") + '"]');
      await settled(p);
      const layout = await p.evaluate(() => {
        const rect = s => document.querySelector(s).getBoundingClientRect();
        const nav = rect(".mk-nav"), shell = rect("#yqk-shell"), ear = rect("#yqk-dock-ear"), list = rect(".mk-content");
        return { left: nav.left - shell.left, right: shell.right - nav.right,
          clear: ear.right <= list.left + 0.5 || ear.left >= list.right - 0.5,
          clickable: document.elementFromPoint(ear.x + 8, ear.y + 32)?.closest("button")?.id };
      });
      assert(Math.abs(layout.left - layout.right) <= 1 && layout.left >= 16 && layout.left <= 22, JSON.stringify(layout));
      assert(layout.clear && layout.clickable === "yqk-dock-ear", JSON.stringify(layout));
    }
  }
});

check("房间已播组上方的空区仍可拖入房间，混排条目原位松手不改变连播顺序", async (p, act, choose) => {
  await choose("lobby");
  await p.waitForSelector(".compact #yqk-chat-input");
  const items = [{id:"a",title:"甲"},{id:"b",title:"乙",played:true},{id:"c",title:"丙"}];
  await pushRoomState(p, {current_id:null, playlist:[items[1]]});
  const target = await p.locator("#yqk-landing .yqk-group-empty").evaluate(el=>{
    const r = el.getBoundingClientRect();
    return YqkPreview.app.resolveDropTarget(r.left+8, r.top+8);
  });
  assert.deepEqual(target, {mode:"room",list:true,index:0});
  await pushRoomState(p, {current_id:null, playlist:items});
  await settled(p);
  const moves = await p.evaluate(() => {
    const moves = [];
    const mock = YqkPreview.mock, request = mock.request.bind(mock);
    mock.request = (type,body) => {
      if(body?.action === "room.move") { moves.push(body.args); return Promise.resolve({}); }
      return request(type,body);
    };
    const drop = (from, to) => {
      const row = id => document.querySelector('#yqk-landing [data-row-id='+id+']');
      const dt = new DataTransfer();
      row(from).dispatchEvent(new DragEvent("dragstart",{bubbles:true,dataTransfer:dt}));
      const r = row(to).getBoundingClientRect();
      const init = {bubbles:true,cancelable:true,dataTransfer:dt,clientX:r.left+50,clientY:r.bottom-8};
      for(const name of ["dragover","drop"]) row(to).dispatchEvent(new DragEvent(name,init));
    };
    drop("a","a");
    drop("a","c");
    return moves;
  });
  const session = await p.evaluate(() => YqkPreview.app.getState().room.session);
  assert.ok(session);
  assert.deepEqual(moves,[{id:"a", to:2, room_session:session}]);
  await act("list-personal");
  await p.evaluate(items => YqkPreview.mock.hostEvent("queue.updated",{items,total:items.length}),items);
  const states = () => p.locator("#yqk-landing [data-item-state]:visible").allTextContents();
  assert.deepEqual(await states(),["未播放","未播放"]);
  await act("toggle-played");
  assert.deepEqual(await states(),["未播放","未播放","已播放"]);
  await act("toggle-played");
  assert.deepEqual(await states(),["未播放","未播放"]);
});

for (const scope of ["personal", "room"]) {
  check((scope === "room" ? "房间" : "个人") + "片单可直接拖到列表头垃圾桶，误放空白处不播放，移除可撤销", async (p, act, choose) => {
    await choose("lobby");
    await p.waitForSelector(".compact #yqk-chat-input");
    await p.addStyleTag({content:".preview-ribbon{display:none}"});
    await p.setViewportSize({width:360,height:620});
    if (scope === "personal") await act("list-personal");
    const row = p.locator("#yqk-landing [data-drag-scope=" + scope + "]").first();
    const id = await row.getAttribute("data-row-id");
    await row.dragTo(p.locator("#yqk-header"), {targetPosition:{x:10,y:6}});
    assert.equal(await row.getAttribute("data-row-id"), id);
    assert.equal(await p.isVisible("#video-slot"), false);
    const trash = p.locator("#yqk-landing .yqk-trash-btn[data-scope=" + scope + "]");
    await row.dragTo(trash);
    await p.waitForSelector("[data-act=undo-trash]");
    assert.equal(await p.locator('#yqk-landing [data-row-id="'+id+'"]').count(), 0);
    await act("undo-trash");
    await p.waitForSelector('#yqk-landing [data-row-id="'+id+'"]');
    assert.equal(await p.isVisible("#video-slot"), false);
  });
  check((scope === "room" ? "房间" : "个人") + "片单拖入回收站，拖动只携带 ID 和来源，撤销恢复", async (p, act, choose) => {
    await choose("lobby");
    await p.waitForSelector(".compact #yqk-chat-input");
    if (scope === "personal") await act("list-personal");
    const rows = p.locator("#yqk-landing [data-drag-scope=" + scope + "]");
    await rows.first().waitFor();
    const ids = () => rows.evaluateAll(list => list.map(el => el.dataset.rowId));
    const before = await ids();
    const data = await rows.first().evaluate(row => {
      const transfer = window.trashTransfer = new DataTransfer();
      row.dispatchEvent(new DragEvent("dragstart", { bubbles:true, dataTransfer:transfer }));
      return JSON.parse(transfer.getData("application/x-yiqikan-item"));
    });
    assert.deepEqual(data, {scope:scope === "personal" ? "queue" : "room", id:before[0]});
    await p.waitForSelector("#yqk-trash-drop.is-open");
    await p.locator("#yqk-trash-drop").evaluate(el => {
      const r = el.getBoundingClientRect();
      const ev = { bubbles:true, cancelable:true, clientX:r.left+r.width/2,
        clientY:r.top+r.height/2, dataTransfer:window.trashTransfer };
      for (const type of ["dragover", "drop"]) el.dispatchEvent(new DragEvent(type, ev));
    });
    await p.waitForSelector("[data-act=undo-trash]");
    assert.deepEqual(await ids(), before.slice(1));
    await act("undo-trash");
    await rows.first().waitFor();
    await p.waitForFunction(([scope,id]) => Array.from(document.querySelectorAll("#yqk-landing [data-drag-scope="+scope+"]"))
      .some(el => el.dataset.rowId === id), [scope,before[0]]);
    assert.deepEqual(await ids(), before);
    assert.equal(await p.isVisible("#video-slot"), false);
  });
}

check("拒绝不完整的跨窗条目，不以当前影片补位，打开抽屉时不接收投放", async (p, act, choose) => {
  await choose("lobby");
  await p.waitForSelector("#yqk-landing [data-drag-scope=room]");
  const drop = () => p.evaluate(() => {
    const mock = YqkPreview.mock, request = mock.request.bind(mock), calls = [];
    mock.request = (type, body) => {
      if (body?.action === "room.share") calls.push(body.args);
      return request(type, body);
    };
    const target = document.querySelector("#yqk-landing [data-drag-scope=room]");
    const r = target.getBoundingClientRect(), init = {bubbles:true,cancelable:true,
      clientX:r.left+r.width/2,clientY:r.top+r.height/2};
    for (const [scope,id] of [["queue",null], ["queue",""], ["unknown","it_1"],
      ["queue",["it_1"]], ["queue","a".repeat(129)], ["queue","my/file"]]) {
      const transfer = new DataTransfer();
      transfer.setData("application/x-yiqikan-item",JSON.stringify({scope,id}));
      for (const type of ["dragover","drop"])
        target.dispatchEvent(new DragEvent(type,{...init,dataTransfer:transfer}));
    }
    return calls;
  });
  assert.deepEqual(await drop(), []);
  assert.equal(await p.isVisible("#yqk-drop-zone"), false);
  await act("drawer-invite");
  await p.waitForSelector("#yqk-drawer:not([hidden])");
  const accepted = await p.evaluate(() => {
    const dt = new DataTransfer(), el = document.querySelector("#yqk-drawer");
    dt.setData("application/x-yiqikan-item",JSON.stringify({scope:"queue",id:"it_1"}));
    el.dispatchEvent(new DragEvent("dragover",{bubbles:true,cancelable:true,dataTransfer:dt}));
    return document.querySelector("#yqk-drop-zone").classList.contains("is-open");
  });
  assert.equal(accepted,false);
});

check("房间撤销与原房间绑定，重连后不可操作新房间里的同号条目", async (p, act, choose) => {
  await choose("lobby");
  const row = p.locator("#yqk-landing [data-drag-scope=room]").first();
  await row.waitFor();
  await row.dragTo(p.locator("#yqk-landing .yqk-trash-btn[data-scope=room]"));
  await p.waitForSelector("[data-act=undo-trash]");
  await p.evaluate(() => YqkPreview.mock.hostEvent("ui.toast", {level:"info", text:"共享播放列表空了"}));
  assert.equal(await p.isVisible("[data-act=undo-trash]"), true);
  await pushRoomState(p, {room_session:"next-room"});
  assert.equal(await p.isVisible("[data-act=undo-trash]"), false);
});

check("窄窗投放分区不随高亮移动，分界两侧与松手判断一致，垃圾桶不接外部链接", async (p, act, choose) => {
  await p.addStyleTag({content:".preview-ribbon{display:none}"});
  for (const [preset, height] of [["home-resume",610], ["lobby",416]]) {
    await p.setViewportSize({width:360,height});
    await p.evaluate(key => document.querySelector("[data-preset="+key+"]").click(), preset);
    await p.waitForSelector(".compact #yqk-landing .yqk-trash-btn");
    const hot = side => p.evaluate(side => YqkPreview.app.setDropState({active:true, side}), side);
    await hot("play");
    const left = p.locator("[data-drop-mode=play]");
    const before = await left.boundingBox();
    assert(before.height >= 84 && before.width > 150);
    await hot("queue");
    await p.waitForTimeout(260);
    assert.deepEqual(await left.boundingBox(), before);
    const results = await p.evaluate(({x,y,width,height}) => {
      const hit = (x,y) => YqkPreview.app.resolveDropTarget(x,y).mode;
      const bin = document.querySelector("#yqk-landing .yqk-trash-btn").getBoundingClientRect();
      return [hit(x+width-1,y+20),hit(x+width+1,y+20),hit(bin.x+8,bin.y+8),hit(x+8,y+height+4)];
    },before);
    assert.deepEqual(results, ["play","queue","none",preset==="lobby"?"room":"queue"]);
    await p.evaluate(() => YqkPreview.app.setDropState({active:false}));
  }
});

check("房间片单标出播放状态，只有松手命中房间落点才加入且不抢播", async (p, act, choose) => {
  await choose("lobby");
  await p.waitForSelector(".compact #yqk-chat-input");
  await pushRoomState(p, {current_id:"c", playback:{paused:true}, playlist:[
    {id:"a",title:"一",played:true}, {id:"b",title:"二"}, {id:"c",title:"三"}
  ]});
  assert.deepEqual(await p.locator("[data-room-state]").allTextContents(), ["未播放", "当前", "已播放"]);
  assert.deepEqual(await p.locator("[data-room-state]:visible").allTextContents(), ["未播放", "当前"]);
  await act("toggle-played");
  assert.deepEqual(await p.locator("[data-room-state]:visible").allTextContents(), ["未播放", "当前", "已播放"]);
  await act("list-personal");
  await p.waitForSelector("#yqk-landing [data-drag-scope=personal]");
  await p.evaluate(() => {
    window.testTransfer = new DataTransfer();
    document.querySelector("#yqk-landing [data-drag-scope=personal]").dispatchEvent(new DragEvent(
      "dragstart", { bubbles:true, dataTransfer:window.testTransfer }));
  });
  await p.waitForSelector("#yqk-drop-zone.is-open [data-drop-mode=room]");
  await p.waitForTimeout(200);
  await p.evaluate(() => {
    const el = document.querySelector("[data-drop-mode=room]");
    const {left,top,right,bottom} = el.getBoundingClientRect();
    const x = (left + right) / 2, y = (top + bottom) / 2;
    if (YqkPreview.app.resolveDropMode(x, y) !== "room" || YqkPreview.app.resolveDropMode(x, bottom + 10) === "room")
      throw Error("房间落点越界");
    el.dispatchEvent(new DragEvent("drop", {cancelable:true, bubbles:true,
      clientX:x, clientY:y, dataTransfer:window.testTransfer}));
  });
  await p.waitForSelector("#yqk-landing [data-drag-scope=room]");
  assert.equal(await p.locator("[data-drag-scope=room]").count(), 2);
  assert.equal(await p.isVisible("#video-slot"), false);
});

check("个人片单搜索保留焦点，窄窗可恢复，外部更新不会覆盖查询", async (p, act, choose) => {
  await choose("home-resume");
  await p.addStyleTag({content:".preview-ribbon{display:none}"});
  await p.setViewportSize({width:360,height:510});
  const names = p.locator(".lib-row strong");
  await act("drawer-library");
  await names.first().waitFor();
  const query = p.locator(".lib-find input");
  const title = await names.first().innerText();
  await query.fill("无匹配");
  await query.fill(title);
  await p.waitForFunction(t => document.querySelectorAll(".lib-row").length === 1 &&
    document.querySelector(".lib-row strong").textContent === t, title);
  assert(await query.evaluate(el => el === document.activeElement));
  assert(await p.locator(".yqk-library").evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  await p.locator("[data-lib=remove]").click();
  await p.waitForSelector(".lib-empty");
  await p.locator("[data-lib=trash]").click();
  await names.first().waitFor();
  assert.equal(await names.first().textContent(), title);
  await p.locator("[data-lib=restore]").click();
  await p.waitForSelector(".lib-empty");
  await p.locator("[data-lib=queue]").click();
  await names.first().waitFor();
  assert.equal(await query.inputValue(), title);
  await p.keyboard.press("Escape");
  assert.equal(await p.isVisible(".yqk-library"), false);
  await p.keyboard.press("Control+f");
  await query.waitFor();
  assert.equal(await query.inputValue(), "");
});

check("另一窗口打断打开请求时不弹出过期链接的重试按钮", async (p, act, preset) => {
  await preset("empty");
  await p.evaluate(async () => {
    const {mock, app} = YqkPreview, request = mock.request;
    mock.request = async (name, data) => {
      if (name !== "open") return request(name, data);
      throw {code: "LOAD_FAILED", message: "已换片", interrupted: true};
    };
    await app.dropUrl("https://video.invalid/stale", "play");
  });
  assert.equal(await p.locator("[data-act=retry-open]").count(), 0);
  assert.equal(await p.locator("#yqk-toast").textContent().then(v => v.includes("已换片")), false);
});

check("链接重试只消费一次，陌生域名重新确认，切换影片会取消旧操作", async (p, act, preset) => {
  await preset("empty");
  await p.evaluate(async () => {
    const { mock, app } = YqkPreview, request = mock.request;
    window.opens = [];
    mock.request = async (name, payload) => {
      if (name !== "open") return request(name, payload);
      window.opens.push(payload);
      if (!payload.trust_once) throw {code:"UNTRUSTED_DOMAIN", host:"video.invalid"};
      throw {code:"LOAD_FAILED", message:"网络未能完成播放"};
    };
    await app.dropUrl("https://video.invalid/clip?key=confidential", "play");
  });
  await act("trust-confirm");
  await p.waitForSelector("[data-act=retry-open]");
  assert.equal(await p.locator("#yqk-toast").innerHTML().then(html => html.includes("confidential")), false);
  await act("retry-open");
  await p.waitForSelector("[data-act=trust-confirm]");
  assert.deepEqual(await p.evaluate(() => opens.map(r => r.trust_once)), [false, true, false]);
  await act("trust-confirm");
  await p.waitForSelector("[data-act=retry-open]");
  await p.evaluate(() => YqkPreview.mock.hostEvent("playback.updated", {loaded:true,ready:true,item_id:"replacement"}));
  await p.waitForSelector("[data-act=retry-open]", {state:"detached"});
});

check("继续看失败允许按原 ID 再试，断线时清掉重试", async (p, act, preset) => {
  await preset("home-resume");
  await p.evaluate(() => {
    const mock = YqkPreview.mock, request = mock.request;
    window.tries = [];
    mock.request = async (name, data) => {
      if (name !== "history.resume") return request(name,data);
      window.tries.push(data.id);
      throw {code:"LOAD_TIMEOUT", message:"请求超时"};
    };
  });
  await act("history-resume");
  await act("retry-open");
  await p.waitForFunction(() => tries.length === 2);
  assert.deepEqual(await p.evaluate(() => tries), ["h_1","h_1"]);
  await p.evaluate(() => YqkPreview.mock.hostEvent("connection.state",{connected:false}));
  await p.waitForSelector("[data-act=retry-open]", {state:"hidden"});
});

check("连续打开时前一次延迟返回的错误不会覆盖新片", async (p, act, preset) => {
  await preset("empty");
  await p.evaluate(async () => {
    const { mock, app } = YqkPreview, request = mock.request;
    let rejectOld;
    mock.request = (name, data) => name === "open" && data.input.endsWith("/old")
      ? new Promise((resolve,reject) => { rejectOld = reject; })
      : request(name,data);
    const first = app.dropUrl("https://www.bilibili.com/old", "play");
    await app.dropUrl("https://www.bilibili.com/video/BV1GJ411x7h7/", "play");
    rejectOld({code:"LOAD_FAILED", message:"旧请求已取消"});
    await first;
  });
  await p.waitForSelector("#video-slot:visible");
  assert.equal(await p.locator("[data-act=retry-open]").count(),0);
  assert.equal((await p.locator("body").innerText()).includes("旧请求已取消"),false);
});

check("评论重开合并请求、回复按原文显示、刷新失败保留、换片丢弃旧回复", async (p, act, preset) => {
  await preset("solo");
  await p.addScriptTag({ url: url("ui/comments.js") });
  await p.addStyleTag({ url: url("ui/comments.css") });
  await p.evaluate(() => {
    const client = {
      request: (name, args) => new Promise(resolve => { window.requests.push({name, args, resolve}); }),
      onEvent(fn) { window.pushComment = info => fn({type:"playback.updated",payload:{comments:info}}); }
    };
    window.requests = [];
    window.YqkComments.mount(document.querySelector("#app-root"), client, window.YqkPreview.app);
    window.pushComment({entry:4, platform:"B 站"});
  });
  const toggle = p.locator("#yqk-btn-comments");
  const panel = p.locator("#yqk-comments");
  const rows = panel.locator("li");
  const refresh = panel.getByLabel("刷新评论");
  assert.equal(await p.evaluate(() => requests.length), 0);
  await toggle.click();
  await toggle.click();
  await toggle.click();
  assert.equal(await p.evaluate(() => requests.length), 1);
  await p.evaluate(() => requests[0].resolve({items:[{author:"甲", text:"第一条", replies:[
    {author:"乙",text:"<img src='https://example.invalid/x'>"}]}], next:1}));
  await panel.locator("summary").click();
  assert.match(await panel.locator("details p").innerText(), /<img/);
  assert.equal(await panel.locator("img").count(), 0);
  await panel.getByText("更多评论").click();
  assert.equal(await p.evaluate(() => requests[1].args.after), 1);
  await p.evaluate(() => requests[1].resolve({items:[{author:"丙", text:"第二条"}]}));
  assert.equal(await rows.count(), 2);
  await refresh.click();
  assert.equal(await p.evaluate(() => requests[2].args.refresh), true);
  await p.evaluate(() => requests[2].resolve({items:[], unavailable:true}));
  assert.equal(await rows.count(), 2);
  await panel.getByText(/保留已加载/).waitFor();
  await refresh.click();
  await p.evaluate(() => {
    pushComment({entry:5,platform:"AcFun"});
    requests[3].resolve({items:[{author:"旧",text:"上一部"}]});
  });
  assert.equal(await panel.isVisible(), false);
  assert.equal(await rows.count(), 0);
  await toggle.click();
  await p.evaluate(() => requests[4].resolve({items:[{author:"新", text:"这部"}]}));
  assert.equal(await rows.count(), 1);
  assert.equal(await rows.locator("p").innerText(), "这部");
});

test("动画不把自带时长的变量再叠一个时长，浮在画面上的方框只淡入", () => {
  const dir = path.resolve(__dirname, "../desktop/app/ui");
  const css = fs.readdirSync(dir).filter(name => name.endsWith(".css"))
    .map(name => fs.readFileSync(path.join(dir, name), "utf8")).join("\n");
  // 写成 “0.16s var(--yqk-ease-out)” 时第二个时长是延迟，弹层会先闪一下再消失。
  assert.deepEqual(css.match(/[\d.]+m?s\s+var\(--yqk-ease[^)]*\)/g), null);
});

check("提示和抽屉立即进场，画面上的提示不移动", async (p, act, choose) => {
  const motionOf = sel => p.locator(sel).evaluate(el => {
    const css = getComputedStyle(el);
    return [css.animationName, css.animationDelay];
  });
  await choose("home-resume");
  await act("cycle-theme");
  await p.waitForSelector("#yqk-toast:visible");
  assert.deepEqual(await motionOf("#yqk-toast"), ["yqkFadeIn", "0s"]);
  await act("drawer-settings");
  assert.deepEqual(await motionOf("#yqk-drawer"), ["yqkSlideDown", "0s"]);
  assert.deepEqual(await motionOf("#yqk-toast"), ["yqkSlideDown", "0s"]);
});

check("移出条目时平滑收起，提交失败会放回原处，减少动态效果时直接提交", async (p, act, choose) => {
  await choose("home-resume");
  const rows = p.locator("#yqk-landing .yqk-row[data-drag-scope=personal]");
  const count = await rows.count();
  assert(count > 1);
  const full = (await rows.first().boundingBox()).height;
  await p.evaluate(() => {
    const { mock } = YqkPreview, request = mock.request.bind(mock);
    window.calls = 0;
    mock.request = (name, args) => {
      if (name !== "queue.remove") return request(name, args);
      ++window.calls;
      return window.reject ? Promise.reject(new Error("片单写入失败")) : request(name, args);
    };
    window.reject = true;
  });
  const frames = () => p.evaluate(() => new Promise(done => {
    const row = document.querySelector("#yqk-landing .yqk-row[data-drag-scope=personal]"), heights = [];
    row.querySelector("[data-act=rm-personal-item]").click();
    const tick = () => {
      if (window.calls || heights.length > 90) return done(heights);
      heights.push(row.getBoundingClientRect().height);
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }));
  const heights = await frames();
  assert(heights.some(h => h > 1 && h < full - 1), JSON.stringify(heights));
  assert(heights.every((h, i) => !i || h <= heights[i - 1] + 0.5), JSON.stringify(heights));
  await p.waitForFunction(() => !document.querySelector(".is-removing"));
  assert.equal(await rows.count(), count);
  assert.equal((await rows.first().boundingBox()).height, full);
  assert.match(await p.innerText("#yqk-toast"), /片单写入失败/);

  await p.evaluate(() => { window.reject = false; window.calls = 0; });
  await frames();
  await p.waitForFunction(n => document.querySelectorAll("#yqk-landing .yqk-row[data-drag-scope=personal]").length === n, count - 1);

  await p.emulateMedia({ reducedMotion: "reduce" });
  assert.equal(await p.evaluate(() => {
    window.calls = 0;
    document.querySelector("#yqk-landing [data-act=rm-personal-item]").click();
    return window.calls;
  }), 1);
});

check("片单重排从旧位置滑到新位置，结束后不留偏移，长列表和减少动态效果时直接换", async (p, act, choose) => {
  await choose("home-resume");
  const reorder = size => p.evaluate(size => {
    const { mock, app } = YqkPreview, box = document.querySelector("#yqk-landing");
    const base = app.getState().queue.items;
    const items = size ? Array.from({ length: size }, (_, i) => ({ id: "long" + i, title: "长列表 " + i, kind: "file" }))
      : base.slice().reverse();
    if (size) mock.hostEvent("queue.updated", { items: items.slice().reverse(), total: size, rev: 900 });
    box.getAnimations({ subtree: true }).forEach(a => a.cancel());
    const first = () => box.querySelector(".yqk-row[data-drag-scope=personal]");
    const top = first().getBoundingClientRect().top;
    mock.hostEvent("queue.updated", { items, total: items.length, rev: 901 });
    const moving = box.getAnimations({ subtree: true }).filter(a => a.effect.target.matches(".yqk-row") && !a.transitionProperty);
    const start = first().getBoundingClientRect().top;
    moving.forEach(a => a.finish());
    return { moving: moving.length, top, start, end: first().getBoundingClientRect().top };
  }, size);
  const moved = await reorder();
  assert(moved.moving >= 2 && moved.start > moved.top + 10, JSON.stringify(moved));
  assert.equal(moved.end, moved.top);
  assert.equal((await reorder(450)).moving, 0);
  await choose("home-resume");
  await p.emulateMedia({ reducedMotion: "reduce" });
  assert.equal((await reorder()).moving, 0);
});

check("视频所在的节点从不位移，切换标签时选中底色滑到新位置", async (p, act, choose) => {
  await choose("room");
  const shifted = () => p.evaluate(() => {
    const bad = [];
    for (let el = document.querySelector("#video-slot"); el; el = el.parentElement) {
      for (const a of el.getAnimations()) {
        if (a.effect.getKeyframes().some(k => k.transform && k.transform !== "none")) bad.push(el.id || el.className);
      }
    }
    return bad;
  });
  await p.evaluate(() => YqkPreview.app.openBrowse());
  assert.deepEqual(await shifted(), []);
  await p.evaluate(() => YqkPreview.app.openPlayer());
  assert.deepEqual(await shifted(), []);
  const glide = await p.evaluate(() => {
    const at = sel => document.querySelector(sel);
    at("#yqk-nav [data-tab=list]").click();
    const move = document.getAnimations().find(a => a.effect.pseudoElement === "::after" && a.effect.target.matches("#yqk-nav .selected"));
    return move?.effect.getKeyframes()[0].transform;
  });
  assert.match(glide || "", /translateX\(-\d/);
});

const HUNTER = { hue: 128, mine: 45, tint: 1, height: 9, slant: 30, trail: 0.7 };

check("进度条外观可换可还原，展开和双轨都不改变播控栏高度，数据不合法时保持默认", async (p, act, choose) => {
  await choose("private");
  const apply = seekbar => p.evaluate(value => YqkPreview.mock.hostEvent("appearance.updated", { seekbar: value }), seekbar);
  const deck = () => p.locator("#yqk-deck").evaluate(el => el.offsetHeight);
  const on = () => p.locator("#yqk-shell").evaluate(el => el.classList.contains("bar-skin"));
  const height = await deck();
  await apply(HUNTER);
  assert.equal(await on(), true);
  assert.equal(await deck(), height);
  await p.hover("#yqk-seek");
  await p.waitForTimeout(220);
  assert.equal(await deck(), height);
  for (const bad of [null, { ...HUNTER, hue: "red" }, { ...HUNTER, height: NaN }, { hue: 1 }, "url(x)"]) {
    await apply(HUNTER);
    await apply(bad);
    assert.equal(await on(), false, JSON.stringify(bad));
    assert.equal(await p.locator("#yqk-shell").evaluate(el => el.style.getPropertyValue("--bar-hue")), "");
  }
  await apply({ ...HUNTER, height: 900 });
  assert.equal(await p.locator("#yqk-shell").evaluate(el => el.style.getPropertyValue("--bar-h")), "10px");
});

check("跳转才留残影，正常走时、换片和减少动态效果时没有", async (p, act, choose) => {
  await choose("solo");
  await p.evaluate(() => YqkPreview.mock.request("control.pause", {}));      // 演示数据自己走时会把进度推回去，也算一次跳转
  const trail = patch => p.evaluate(patch => {
    const { mock, app } = YqkPreview, bar = document.querySelector("#yqk-seek");
    bar.getAnimations().forEach(a => a.cancel());
    mock.hostEvent("playback.updated", { ...app.getState().playback, loaded: true, ready: true, paused: true, dur: 200, ...patch });
    const a = bar.getAnimations().find(a => a.id === "trail");
    return a ? [a.effect.getKeyframes()[0]["--yqk-trail"], bar.classList.contains("is-gain")] : null;
  }, patch);
  assert.equal(await trail({ pos: 50 }), null);
  assert.equal(await trail({ pos: 120 }), null, "没有外观时不播放");
  await p.evaluate(value => YqkPreview.mock.hostEvent("appearance.updated", { seekbar: value }), HUNTER);
  await p.waitForTimeout(300);
  assert.deepEqual(await trail({ pos: 40 }), ["60%", false]);
  await p.waitForTimeout(300);
  assert.equal(await trail({ pos: 41 }), null);
  assert.deepEqual(await trail({ pos: 141 }), ["20.5%", true]);
  await p.waitForTimeout(300);
  assert.equal(await trail({ pos: 10, entry: 77, item_id: "another" }), null);
  await p.emulateMedia({ reducedMotion: "reduce" });
  assert.equal(await trail({ pos: 150 }), null);
});

check("鼠标靠近进度条就展开，指着的地方标出会跳到哪，离开后还原", async (p, act, choose) => {
  await choose("solo");
  await p.evaluate(() => {
    for (let id = setInterval(() => {}, 1e6); id > 0; id--) clearInterval(id);
    const { mock, app } = YqkPreview;
    mock.hostEvent("playback.updated", { ...app.getState().playback, loaded: true, ready: true, paused: true, dur: 200, pos: 80 });
  });
  const deck = () => p.locator("#yqk-deck").evaluate(el => el.offsetHeight);
  // 滑轨的计算样式读不到，截下已播放段的一列像素，数有颜色的有几个。
  const thick = async () => {
    const bar = await p.locator("#yqk-seek").boundingBox();
    const png = await p.screenshot({ clip: { x: Math.round(bar.x + 60), y: Math.floor(bar.y), width: 1, height: 14 } });
    return p.evaluate(async src => {
      const img = new Image(), c = document.createElement("canvas").getContext("2d");
      img.src = "data:image/png;base64," + src;
      await img.decode();
      c.drawImage(img, 0, 0);
      const d = c.getImageData(0, 0, 1, img.height).data;
      let n = 0;
      for (let i = 0; i < d.length; i += 4) if (Math.max(d[i], d[i + 1], d[i + 2]) - Math.min(d[i], d[i + 1], d[i + 2]) > 70) n++;
      return n;
    }, png.toString("base64"));
  };
  const marks = () => p.evaluate(() => {
    const s = document.querySelector(".yqk-seek-stack"), box = el => { const r = el.getBoundingClientRect(); return [r.left, r.right].map(Math.round); };
    const [aim, span] = [".yqk-seek-aim", ".yqk-seek-span"].map(c => s.querySelector(c));
    return { near: s.classList.contains("is-near"), aimed: s.classList.contains("is-aimed"), back: span.classList.contains("is-back"), aim: box(aim), span: box(span) };
  });
  for (const seekbar of [null, HUNTER]) {
    await p.evaluate(seekbar => YqkPreview.mock.hostEvent("appearance.updated", { seekbar, wavebar: null, theme: null }), seekbar);
    const stack = await p.locator(".yqk-seek-stack").boundingBox(), bar = await p.locator("#yqk-seek").boundingBox();
    const y = bar.y + bar.height / 2, now = bar.x + 5.5 + 0.4 * (bar.width - 11);
    await p.mouse.move(stack.x + 300, 200);
    await p.waitForTimeout(260);
    const rest = [await deck(), await thick()];
    assert.deepEqual([(await marks()).near, (await marks()).aimed], [false, false]);
    await p.mouse.move(stack.x + 300, stack.y - 6);
    await p.waitForTimeout(260);
    assert.deepEqual([(await marks()).near, (await marks()).aimed], [true, false], "还没碰到就展开");
    const wide = await thick();
    assert(rest[1] > 0 && wide >= rest[1] + 2, rest[1] + " → " + wide);
    assert.equal(await deck(), rest[0], "展开不改变播控栏高度");
    await p.mouse.move(now + 200, y);
    const ahead = await marks();
    assert(ahead.aimed && !ahead.back && Math.abs(ahead.aim[0] + 1 - (now + 200)) <= 2, JSON.stringify(ahead));
    assert(Math.abs(ahead.span[0] - now) <= 7 && Math.abs(ahead.span[1] - (now + 200)) <= 2, JSON.stringify(ahead));
    await p.mouse.move(now - 150, y);
    const behind = await marks();
    assert(behind.back && Math.abs(behind.span[0] - (now - 150)) <= 2 && Math.abs(behind.span[1] - now) <= 7, JSON.stringify(behind));
    await p.mouse.move(stack.x + 300, 200);
    await p.waitForTimeout(260);
    assert.deepEqual([(await marks()).near, (await marks()).aimed, await thick()], [false, false, rest[1]]);
  }
});

const WILD = { hue: 146, mine: 48, tint: 1, sway: 0.95, speed: 1, tangle: 0.6, trail: 1 };
// 波浪条画在画布上，数它画了几帧，并读某一段的颜色：偏红、偏绿还是没有线。
const waveTools = p => p.evaluate(() => {
  for (let id = setInterval(() => {}, 1e6); id > 0; id--) clearInterval(id);     // 模拟端每秒会自己上报“正在播放”
  const clear = CanvasRenderingContext2D.prototype.clearRect;
  window.frames = 0;
  CanvasRenderingContext2D.prototype.clearRect = function (...args) { window.frames++; return clear.apply(this, args); };
  window.play = patch => {
    const { mock, app } = YqkPreview;
    mock.hostEvent("playback.updated", { ...app.getState().playback, loaded: true, ready: true, paused: false, buffering: false, dur: 200, ...patch });
  };
  window.ink = (from, to) => {
    const c = document.querySelector(".yqk-wave"), x = Math.round(c.width * from), w = Math.round(c.width * (to - from));
    const d = c.getContext("2d").getImageData(x, 0, w, c.height).data;
    let red = 0, green = 0;
    for (let i = 0; i < d.length; i += 4) {
      if (d[i + 3] < 60) continue;
      if (d[i] > d[i + 1] + 50) red++;
      else if (d[i + 1] > d[i] + 25) green++;
    }
    return { red, green };
  };
});
const frames = async (p, ms) => {
  const start = await p.evaluate(() => window.frames);
  await p.waitForTimeout(ms);
  return await p.evaluate(() => window.frames) - start;
};
/** 停着的时候一帧也不画。电脑忙时第一张会晚一点才画出来，所以先等它出来，再看有没有连着半秒不动。一直在动的凑不满半秒，照样不过。 */
const resting = async p => {
  await p.waitForFunction(() => window.frames > 0);
  let quiet = 0;
  for (let n = 0; n < 8 && quiet < 2; n++) quiet = await frames(p, 250) ? 0 : quiet + 1;
  assert.equal(quiet, 2, "停着的时候一帧也不画");
};

check("波浪进度条可换可还原，优先于斜切样式，不改变播控栏高度，数据不合法时保持默认", async (p, act, choose) => {
  await choose("private");
  const shell = p.locator("#yqk-shell");
  const apply = look => p.evaluate(look => YqkPreview.mock.hostEvent("appearance.updated", look), look);
  const deck = () => p.locator("#yqk-deck").evaluate(el => el.offsetHeight);
  const on = () => shell.evaluate(el => [el.classList.contains("bar-wave"), el.classList.contains("bar-skin"),
    document.querySelectorAll(".yqk-wave").length]);
  const height = await deck();
  await apply({ wavebar: WILD, seekbar: HUNTER, theme: null });
  assert.deepEqual(await on(), [true, false, 1]);
  assert.equal(await deck(), height);
  assert.equal(await p.locator(".yqk-wave").evaluate(el => getComputedStyle(el).pointerEvents), "none");
  await apply({ wavebar: null, seekbar: HUNTER, theme: null });
  assert.deepEqual(await on(), [false, true, 0]);
  for (const bad of [null, { ...WILD, sway: "1" }, { ...WILD, speed: NaN }, { hue: 1 }, "url(x)"]) {
    await apply({ wavebar: WILD, seekbar: null, theme: null });
    await apply({ wavebar: bad, seekbar: null, theme: null });
    assert.deepEqual(await on(), [false, false, 0], JSON.stringify(bad));
    assert.equal(await shell.evaluate(el => el.style.getPropertyValue("--wave-hue")), "");
  }
});

check("波浪条只在播放时动，暂停后停下，往回跳变红，卡顿泛红，减少动态效果时静止", async (p, act, choose) => {
  await choose("solo");
  await waveTools(p);
  await p.evaluate(wavebar => { play({ pos: 100 }); YqkPreview.mock.hostEvent("appearance.updated", { wavebar, seekbar: null, theme: null }); }, WILD);
  await p.mouse.move(5, 300);
  assert(await frames(p, 500) >= 5, "播放时在动");
  assert.equal((await p.evaluate(() => ink(0.1, 0.45))).red, 0);
  assert((await p.evaluate(() => ink(0.1, 0.45))).green > 100);
  await p.evaluate(() => play({ pos: 40 }));
  await p.waitForTimeout(150);
  const lost = await p.evaluate(() => [ink(0.03, 0.18), ink(0.23, 0.47)]);
  assert(lost[0].red < 20 && lost[1].red > 100, JSON.stringify(lost));
  await p.waitForTimeout(1200);
  assert.equal((await p.evaluate(() => ink(0.23, 0.47))).red, 0, "失去的一段会收走");
  await p.evaluate(() => play({ pos: 120 }));
  await p.waitForTimeout(150);
  assert.equal((await p.evaluate(() => ink(0.23, 0.55))).red, 0, "往前跳不变红");
  await p.waitForTimeout(1200);
  await p.evaluate(() => play({ pos: 120, buffering: true }));
  await p.waitForTimeout(900);
  assert((await p.evaluate(() => ink(0.1, 0.55))).red > 200, "卡顿时泛红");
  await p.evaluate(() => play({ pos: 120, paused: true }));
  await p.waitForTimeout(4200);
  assert.equal(await frames(p, 400), 0, "暂停后完全停下");
  const resting = await p.evaluate(() => window.frames);
  for (let i = 0; i < 3; i++) {
    await p.evaluate(() => play({ pos: 120, paused: true }));
    await p.waitForTimeout(90);
  }
  assert.equal(await p.evaluate(() => window.frames), resting, "重复暂停心跳不重画");
  await p.evaluate(() => play({ pos: 120, paused: true, buffered_until: 160 }));
  await p.waitForFunction(count => window.frames > count, resting, { timeout: 2000 });
  assert.equal((await p.evaluate(() => ink(0.1, 0.55))).red, 0);
  const seek = await p.locator("#yqk-seek").boundingBox();
  await p.mouse.move(seek.x + seek.width * 0.8, seek.y + seek.height / 2);
  assert(await frames(p, 500) >= 5, "暂停时靠近也会动");
  await p.mouse.move(5, 300);
  await p.waitForTimeout(3600);
  assert.equal(await frames(p, 400), 0, "离开后停下");
  await p.emulateMedia({ reducedMotion: "reduce" });
  await p.evaluate(() => play({ pos: 121 }));
  assert(await frames(p, 400) <= 1, "减少动态效果时不连续画");
  assert((await p.evaluate(() => ink(0.1, 0.55))).green > 100);
  await p.emulateMedia({ reducedMotion: "no-preference" });
  await p.evaluate(() => play({ pos: 122 }));
  assert(await frames(p, 400) >= 4, "恢复动画后正常流动");
  await p.emulateMedia({ reducedMotion: "reduce" });
  await p.waitForTimeout(150);
  assert.equal(await frames(p, 400), 0, "播放期间关闭动画也会停下");
});

check("波浪条上仍可拖动，换到看不见的页面就不再画，样张不影响正在播放的进度条", async (p, act, choose) => {
  await choose("solo");
  await waveTools(p);
  await p.evaluate(wavebar => { play({ pos: 60 }); YqkPreview.mock.hostEvent("appearance.updated", { wavebar, seekbar: null, theme: null }); }, WILD);
  const box = await p.locator("#yqk-seek").boundingBox();
  await p.mouse.move(box.x + box.width * 0.3, box.y + box.height / 2);
  await p.mouse.down();
  await p.mouse.move(box.x + box.width * 0.8, box.y + box.height / 2, { steps: 4 });
  assert(Math.abs(Number(await p.locator("#yqk-seek").inputValue()) - 160) < 6);
  await p.waitForTimeout(120);
  assert((await p.evaluate(() => ink(0.4, 0.75))).green > 100, "拖动时画面跟手");
  await p.mouse.up();
  await p.evaluate(() => {
    document.querySelector("#yqk-deck").style.display = "none";
    play({ pos: 160 });
  });
  await p.waitForTimeout(100);
  assert.equal(await frames(p, 300), 0, "看不见时不画");
  const kinds = await p.evaluate(([wild, hunter]) => {
    const box = document.createElement("div");
    box.innerHTML = '<div class="yqk-seek-stack"><input type="range" class="yqk-range" style="--v:68%"><input type="range" class="yqk-range" style="--v:42%"></div>';
    document.body.append(box);
    const sample = YqkSeekbar.sample(box), seen = [];
    for (const [kind, values] of [["wavebar", wild], ["seekbar", hunter], ["wavebar", { hue: 1 }]]) {
      const ok = sample.paint(kind, values);
      sample.jump();
      seen.push([ok, box.className, box.querySelectorAll(".yqk-wave").length]);
    }
    sample.destroy();
    box.remove();
    return [seen, document.querySelector("#yqk-shell").classList.contains("bar-wave")];
  }, [WILD, HUNTER]);
  assert.deepEqual(kinds, [[[true, "bar-wave", 1], [true, "bar-skin", 0], [false, "", 0]], true]);
});

async function prepareFrames(p) {
  await p.evaluate(() => {
    for (let id = setInterval(() => {}, 1e6); id > 0; id--) clearInterval(id);
    const { mock, app } = YqkPreview, request = mock.request.bind(mock);
    const canvas = document.createElement("canvas");
    canvas.width = 192; canvas.height = 108;
    const jpeg = canvas.toDataURL("image/jpeg");
    const f = window.frameTest = {
      calls: [], seeks: [], layouts: 0,
      send: changes => mock.hostEvent("playback.updated", { ...app.getState().playback, ...changes })
    };
    document.addEventListener("yqk-layout", () => f.layouts++);
    mock.request = (type, data) => {
      if (type === "control.seek") { f.seeks.push(data); return Promise.resolve({}); }
      if (type !== "playback.preview") return request(type, data);
      f.calls.push(data);
      return new Promise((resolve, reject) => {
        f.answer = patch => resolve({ ...data, image: jpeg, ...patch });
        f.reject = reject;
      });
    };
    f.send({ entry: 901, loaded: true, has_video: true, ready: true, paused: true, pos: 24, dur: 200 });
  });
  const seek = p.locator("#yqk-seek"), tip = p.locator(".yqk-seek-tip");
  return {
    tip, image: tip.locator("img"),
    async at(pos, steps = 1) {
      const b = await seek.boundingBox();
      await p.mouse.move(b.x + 5.5 + (b.width - 11) * pos / 200, b.y + b.height / 2, { steps });
    },
    async call(n) { await p.waitForFunction(i => frameTest.calls.length === i, n); }
  };
}

check("悬停预览帧与时间和房间范围共存，更新视频挖洞且不触发跳转", async (p, act, choose) => {
  await choose("room");
  const { tip, image, at, call } = await prepareFrames(p);
  const deck = p.locator("#yqk-deck"), before = await deck.boundingBox();
  await at(100);
  assert.match(await tip.innerText(), /1:40 · 全房间$/);
  await call(1);
  assert.deepEqual(await p.evaluate(() => frameTest.calls), [{ entry: 901, pos: 100 }]);
  await p.evaluate(() => { frameTest.layouts = 0; frameTest.answer(); });
  await image.waitFor();
  assert(await tip.evaluate(t => t.hasAttribute("data-video-hole") && frameTest.layouts > 0));
  assert.equal(await image.evaluate(i => i.naturalWidth), 192);
  assert.deepEqual(await deck.boundingBox(), before);
  await p.keyboard.down("Shift");
  assert.match(await tip.innerText(), /1:40 · 仅自己$/);
  await p.keyboard.up("Shift");
  await p.evaluate(() => frameTest.send({ pos: 25 }));
  await p.waitForTimeout(160);
  assert.deepEqual(await p.evaluate(() => [frameTest.calls.length, frameTest.seeks.length]), [1, 0]);
  await p.evaluate(() => { frameTest.layouts = 0; });
  await p.mouse.move(5, 300);
  assert(await tip.evaluate(t => t.hidden && !t.hasAttribute("data-video-hole") && frameTest.layouts > 0));
  assert.equal(await image.count(), 0);
});

check("松手跳过去以后预览小图收起，不挡字幕，手抖不算，真的再动才回来", async (p, act, choose) => {
  await choose("room");
  const { tip, at, call } = await prepareFrames(p), aimed = () => p.evaluate(() => document.querySelector(".yqk-seek-stack").classList.contains("is-aimed"));
  await at(24);
  await p.mouse.down();
  await at(60, 4);
  assert.match(await tip.innerText(), /1:00/, "拖着的时候一直看得到");
  await p.evaluate(() => { frameTest.seeks.length = 0; });
  await p.mouse.up();
  await p.waitForFunction(() => frameTest.seeks.length === 1);
  await tip.waitFor({ state: "hidden" });
  assert.equal(await aimed(), false, "播控可以照常自己收起");
  const b = await p.locator("#yqk-seek").boundingBox(), x = b.x + 5.5 + (b.width - 11) * 60 / 200, y = b.y + b.height / 2;
  await p.mouse.move(x + 2, y + 1);
  await p.waitForTimeout(80);
  assert.equal(await tip.isVisible(), false);
  await p.mouse.move(x + 30, y);
  await tip.waitFor({ state: "visible" });
  await call(await p.evaluate(() => frameTest.calls.length));
});

check("窄窗三种进度条的预览帧都贴边收住，拖动只在松手时跳转", async (p, act, choose) => {
  await choose("solo");
  await p.setViewportSize({ width: 600, height: 480 });
  const { tip, image, at, call } = await prepareFrames(p);
  let n = 0;
  for (const [seekbar, wavebar, pos] of [[null, null, 0], [HUNTER, null, 200], [null, WILD, 80]]) {
    await p.evaluate(look => YqkPreview.mock.hostEvent("appearance.updated", look), { seekbar, wavebar, theme: null });
    if (wavebar) await p.mouse.down();
    await at(pos);
    await call(++n);
    assert.equal(await p.evaluate(() => frameTest.calls.at(-1).pos), Math.min(pos, 199));
    await p.evaluate(() => frameTest.answer());
    await image.waitFor();
    const a = await tip.boundingBox(), b = await p.locator("#yqk-deck").boundingBox();
    assert(a.x >= b.x && a.x + a.width <= b.x + b.width + 0.5 && a.y > 0, JSON.stringify([a, b]));
  }
  assert.equal(await p.evaluate(() => frameTest.seeks.length), 0);
  await p.mouse.up();
  await p.waitForFunction(() => frameTest.seeks.length === 1);
});

check("全屏等待预览帧时暂缓收栏，房间双轨范围分明，失焦后正常收起", async (p, act, choose) => {
  await choose("private");
  const { tip, image, at, call } = await prepareFrames(p);
  await p.evaluate(() => {
    const { mock, app } = YqkPreview;
    mock.hostEvent("window.presentation", { role: "player", player_visible: true, panel_visible: true, wide: true });
    mock.hostEvent("window.fullscreen_changed", { enabled: true });
    const room = app.getState().room;
    room.clock = { pos: 120, rate: 1, paused: false, ts: Date.now() / 1000 };
    room.replay = room.canControl = true;
    frameTest.send({ pos: 30 });
  });
  await at(100);
  await call(1);
  await p.evaluate(() => frameTest.answer());
  await image.waitFor();
  assert.match(await tip.innerText(), /1:40 · 仅自己$/);
  await p.hover("#yqk-seek-public");
  await call(2);
  await p.waitForTimeout(2750);
  assert(await tip.isVisible());
  await p.evaluate(() => frameTest.answer());
  await image.waitFor();
  assert.match(await tip.innerText(), /1:40 · 全房间$/);
  await p.evaluate(() => window.dispatchEvent(new Event("blur")));
  assert.equal(await image.count(), 0);
  await p.locator("#yqk-deck").waitFor({ state: "hidden", timeout: 5000 });
});

check("预览帧合并快移，换片、缓冲和离开后拒绝迟到的旧图", async (p, act, choose) => {
  await choose("solo");
  const { image, at, call } = await prepareFrames(p);
  await at(20);
  await call(1);
  await at(110, 12);
  await p.waitForTimeout(150);
  assert.equal(await p.evaluate(() => frameTest.calls.length), 1);
  await p.evaluate(() => frameTest.answer());
  await call(2);
  assert.equal(await p.evaluate(() => frameTest.calls[1].pos), 110);
  assert.equal(await image.count(), 0);
  await p.evaluate(() => { frameTest.send({ entry: 902 }); frameTest.answer(); });
  await at(115);
  await call(3);
  assert.equal(await image.count(), 0);
  await p.evaluate(() => { frameTest.send({ buffering: true }); frameTest.answer(); });
  await at(130);
  await p.waitForTimeout(180);
  assert.equal(await p.evaluate(() => frameTest.calls.length), 3);
  assert.equal(await image.count(), 0);
  await p.evaluate(() => frameTest.send({ buffering: false }));
  await call(4);
  await p.mouse.move(5, 300);
  await p.evaluate(() => frameTest.answer());
  await p.waitForTimeout(100);
  assert.equal(await image.count(), 0);
});

check("预览帧失败或数据异常只显示时间，不加载外部图片，音频不再取帧", async (p, act, choose) => {
  await choose("solo");
  const { tip, image, at, call } = await prepareFrames(p);
  let n = 0;
  for (const answer of [null, { image: null }, { image: "https://example.invalid/a.jpg" },
    { image: "data:image/jpeg;base64,WA==" }, { entry: 123 }, { pos: 100 }]) {
    await at(++n * 10);
    await call(n);
    await p.evaluate(a => a ? frameTest.answer(a) : frameTest.reject(new Error("预览不可用")), answer);
    await p.waitForTimeout(60);
    assert.equal(await image.count(), 0);
    assert(await tip.isVisible());
  }
  await p.evaluate(() => frameTest.send({ has_video: false }));
  await at(120);
  await p.waitForTimeout(160);
  assert.equal(await p.evaluate(() => frameTest.calls.length), n);
});

check("悬停进度条显示目标时间和影响范围，提示不超出播控栏", async (p, act, choose) => {
  const tip = p.locator(".yqk-seek-tip");
  const at = async part => {
    const box = await p.locator("#yqk-seek").boundingBox();
    await p.mouse.move(box.x + box.width * part, box.y + box.height / 2);
    return tip.innerText();
  };
  await choose("solo");
  assert.match(await at(0.5), /^\d+:\d\d(:\d\d)?$/);
  for (const part of [0.001, 0.999]) {
    await at(part);
    const [a, b] = [await tip.boundingBox(), await p.locator("#yqk-deck").boundingBox()];
    assert(a.x >= b.x && a.x + a.width <= b.x + b.width + 0.5 && a.y >= b.y, JSON.stringify([a, b]));
  }
  await p.mouse.move(5, 300);
  assert.equal(await tip.isVisible(), false);
  await choose("room");
  assert.match(await at(0.5), /全房间$/);
  await p.keyboard.down("Shift");
  assert.match(await tip.innerText(), /仅自己$/, "不移动鼠标也要刷新作用范围");
  assert.match(await at(0.4), /仅自己$/);
  await p.keyboard.up("Shift");
  assert.match(await tip.innerText(), /全房间$/);
  await p.evaluate(() => window.dispatchEvent(new Event("blur")));
  assert.equal(await tip.isVisible(), false);
  assert(!await p.locator("#yqk-deck .is-near").count(), "失去焦点后进度条恢复");
});

check("缓冲段只画在自己的进度条上，没有可靠数据时消失", async (p, act, choose) => {
  await choose("private");
  const send = patch => p.evaluate(patch => {
    const { mock, app } = YqkPreview, bar = document.querySelector("#yqk-seek");
    mock.hostEvent("playback.updated", { ...app.getState().playback, loaded: true, ready: true, paused: true, dur: 200, ...patch });
    return [bar.style.getPropertyValue("--buf"), document.querySelector("#yqk-seek-public").style.getPropertyValue("--buf")];
  }, patch);
  assert.deepEqual(await send({ pos: 50, buffered_until: 80 }), ["40.0%", ""]);
  for (const value of [null, undefined, 20, "90", NaN]) {
    await send({ pos: 50, buffered_until: 80 });
    assert.equal((await send({ pos: 50, buffered_until: value }))[0], "0%", String(value));
  }
  assert.equal((await send({ pos: 50, buffered_until: 900 }))[0], "100.0%");
});

const SKINS = ["hunter", "slant"].map(name =>
  JSON.parse(fs.readFileSync(path.resolve(__dirname, "../market/packages/yiqikan." + name + "/1.0.0.yqk.json"), "utf8")));

// 用真实清单和假的本机桥检查市场页面，真正的安装流程由 test_desktop_market.py 和 test_desktop_seekbar.py 验收。
// 假桥照服务端的规矩来：一个位置同时只开一款，每次写入版本加一。
async function openSkins(p, installed, skins = SKINS) {
  await p.evaluate(({ skins, installed }) => {
    const { mock } = YqkPreview, request = mock.request;
    const slotOf = kind => kind === "wavebar" ? "seekbar" : kind, sectionOf = kind => ({ avatar: "avatars", break: "features" })[kind] || "appearance";
    const have = new Set(installed ? skins.map(m => m.id) : []), on = {};
    if (installed) for (const m of skins) on[slotOf(m.kind)] ??= m.id;
    const market = window.market = { have, on, revision: 1, calls: [] };
    window.saved = [];
    mock.request = async (type, data) => {
      if (!type.startsWith("market.")) return request(type, data);
      const action = type.slice(7), m = skins.find(one => one.id === data.id), slot = m && slotOf(m.kind);
      market.calls.push([action, data]);
      const live = one => on[slotOf(one.kind)] === one.id;
      if (action === "configure") { window.saved.push(data.settings); return {}; }
      if (action === "install") { have.add(m.id); on[slot] = m.id; return { revision: ++market.revision }; }
      if (action === "activate") { const added = !have.has(m.id); have.add(m.id); on[slot] = m.id; return { id: m.id, revision: ++market.revision, enabled: true, added }; }
      if (action === "toggle") { on[slot] = data.enabled ? m.id : undefined; return { revision: ++market.revision }; }
      const row = one => ({ ...(data.settings && !window.oldBackend ? { settings: window.saved.at(-1) && live(one) ? window.saved.at(-1) : one.defaults } : {}), id: one.id, version: one.version, name: one.name, author: one.author, description: one.description, sha256: "0" + one.id,
        kind: one.kind, permissions: one.permissions, compatible: true, installed: have.has(one.id), enabled: live(one), update: null });
      if (action === "detail") {
        const settings = window.saved.at(-1) || m.defaults, ready = have.has(m.id);
        return { manifest: m, sha256: "0" + m.id, compatible: true, installed: ready ? m.version : null, installed_settings: ready ? settings : null,
          enabled: live(m), grants: ready ? m.permissions : [], settings, releases: [{ version: m.version, compatible: true }], revision: market.revision, api: 1, ...(window.oneStep ? { can_activate: true } : {}), ...(window.unallowed ? { needs_grant: true, enabled: false, grants: [] } : {}) };
      }
      const sections = {}, slots = {};
      for (const key of ["features", "appearance", "avatars"]) sections[key] = { total: 0, installed: 0, enabled: 0, updates: 0 };
      for (const one of skins) {
        const part = sections[sectionOf(one.kind)];
        part.total++; part.installed += have.has(one.id); part.enabled += live(one);
        if (live(one)) slots[slotOf(one.kind)] = { id: one.id, kind: one.kind, name: one.name };
      }
      const all = skins.filter(one => ["all", undefined, sectionOf(one.kind)].includes(data.section) && ["all", undefined, one.kind, slotOf(one.kind)].includes(data.category) &&
        (data.filter !== "installed" || have.has(one.id)) && data.filter !== "updates" && one.name.includes(data.query || ""));
      const from = data.offset || 0;
      return { items: all.slice(from, from + 12).map(row), total: all.length, offset: from, page_size: 12, active: {}, sections, slots, warnings: [], revision: market.revision,
        capacity: { plugins: { used: have.size, limit: 32 }, avatars: { used: 0, limit: 32 } } };
    };
  }, { skins, installed });
  await p.locator('[data-act="drawer-plugins"]:visible').first().click();
  await p.locator(".mk-card[data-market-id]").first().waitFor();
}
const plugin = (p, id) => p.locator('[data-market-id="' + id + '"]').first();
const openPlugin = (p, id) => plugin(p, id).locator('[data-mk="detail"]').first().click();

check("外观页一个位置一组：没装的先说明再装，装过的点一下就换，「默认」换回来", async (p, act, choose) => {
  await choose("solo");
  await openSkins(p, false);
  const bars = p.locator('.mk-shelf[aria-label="进度条"]'), [hunter, slant] = SKINS;
  assert.deepEqual(await p.locator(".mk-shelf h4").allTextContents(), ["主题", "进度条", "画面", "字幕", "弹幕", "音效"]);
  assert.deepEqual(await bars.locator(".mk-pick").allTextContents(), ["默认", hunter.name, slant.name]);
  const pressed = () => bars.locator(".mk-pick").evaluateAll(all => all.map(el => el.getAttribute("aria-pressed") === "true"));
  assert.deepEqual(await pressed(), [true, false, false]);
  await p.waitForFunction(([id, hue]) => document.querySelector('[data-market-id="' + id + '"]').style.getPropertyValue("--bar-hue") === hue, [hunter.id, String(hunter.defaults.hue)]);
  const wrote = () => p.evaluate(() => market.calls.filter(([name]) => ["install", "toggle"].includes(name)).map(([name, d]) => [name, d.id, d.enabled ?? d.grants]));
  await plugin(p, hunter.id).locator(".mk-pick").click();
  const offer = bars.locator(".mk-offer");
  assert.match(await offer.innerText(), /更换本机进度条外观/);
  assert.deepEqual([await wrote(), await pressed()], [[], [true, false, false]], "点一下只是看说明，还没装");
  await offer.locator('[data-mk="quick"]').click();
  await p.waitForFunction(() => document.querySelector(".mk-card[data-state=on][data-market-id]"));
  assert.deepEqual([await pressed(), await offer.count(), await bars.locator("small").first().innerText()], [[false, true, false], 0, hunter.name]);
  await plugin(p, slant.id).locator(".mk-pick").click();
  await offer.locator('[data-mk="quick"]').click();
  await p.waitForFunction(id => document.querySelector('[data-market-id="' + id + '"]').dataset.state === "on", slant.id);
  // 装过的，点一下就换。重画以后还是原来那张卡片，焦点也在
  await plugin(p, hunter.id).evaluate(el => { window.cell = el; });
  await plugin(p, hunter.id).locator(".mk-pick").focus();
  await p.keyboard.press("Enter");
  await p.waitForFunction(() => cell.isConnected && cell.dataset.state === "on" && document.activeElement === cell.querySelector(".mk-pick"));
  assert.deepEqual(await pressed(), [false, true, false]);
  await p.keyboard.press("ArrowLeft");
  assert.equal(await p.evaluate(() => document.activeElement.dataset.mk), "plain");
  await p.keyboard.press("Enter");
  await p.waitForFunction(() => document.querySelector(".mk-card.is-seekbar.is-plain").dataset.state === "on");
  assert.deepEqual(await wrote(), [["install", hunter.id, ["ui.seekbar"]], ["install", slant.id, ["ui.seekbar"]], ["toggle", hunter.id, true], ["toggle", hunter.id, false]]);
  assert.equal(await p.locator("#yqk-shell").evaluate(el => el.classList.contains("bar-skin")), false, "样张只画在自己那格");
  for (const width of [300, 360, 440]) {
    await p.setViewportSize({ width, height: 640 });
    await settled(p);
    assert.deepEqual(await p.evaluate(() => [".yqk-market", ".mk-content", ".mk-bar", ".mk-nav"].filter(s => { const el = document.querySelector(s); return el.scrollWidth > el.clientWidth; })), [], String(width));
  }
});

check("波浪条正在用的时候，别的进度条样张照样看得见", async (p, act, choose) => {
  await choose("solo");
  await p.evaluate(wave => YqkPreview.mock.hostEvent("appearance.updated", { seekbar: null, wavebar: wave, theme: null }), WILD);
  await openSkins(p, false);
  // 浏览器读不出滑条轨道真正的样式，只能截图数绿色的点
  const green = async at => p.evaluate(async png => {
    const image = new Image(), c = document.createElement("canvas"), g = c.getContext("2d");
    image.src = "data:image/png;base64," + png;
    await image.decode();
    c.width = image.width; c.height = image.height;
    g.drawImage(image, 0, 0);
    const d = g.getImageData(0, 0, c.width, c.height).data;
    let n = 0;
    for (let i = 0; i < d.length; i += 4) n += d[i + 1] > d[i] + 40 && d[i + 1] > d[i + 2] + 40;
    return n;
  }, (await p.locator(at).screenshot()).toString("base64"));
  const [hunter] = SKINS;
  await p.waitForFunction(id => document.querySelector('[data-market-id="' + id + '"]').classList.contains("bar-skin"), hunter.id);
  await settled(p);
  assert(await green('[data-market-id="' + hunter.id + '"] .mk-look') > 150, "列表里的小样");
  await openPlugin(p, hunter.id);
  await p.waitForSelector(".mk-bars.bar-skin");
  await settled(p);
  assert(await green(".mk-bars .yqk-seek-stack") > 400, "详情里的样张");
});

check("一个位置有几十款时先收着，正在用的那款一定在，搜索能翻页", async (p, act, choose) => {
  const many = Array.from({ length: 30 }, (_, i) => ({ ...SKINS[1], id: "studio.bar-" + String(i).padStart(2, "0"), name: "进度条" + i }));
  await choose("solo");
  await openSkins(p, false, many);
  await p.evaluate(() => { market.have.add("studio.bar-27"); market.on.seekbar = "studio.bar-27"; });
  await p.click('[data-tab="features"]');
  await p.click('[data-tab="appearance"]');
  const cards = p.locator('.mk-shelf[aria-label="进度条"] .mk-card');
  await p.waitForFunction(() => document.querySelector('[data-market-id="studio.bar-27"]')?.dataset.state === "on");
  assert.equal(await cards.count(), 9, "默认、前七款和正在用的");
  await p.click('[data-mk="expand"]');
  assert.equal(await cards.count(), 31);
  await p.click('[data-mk="expand"]');
  assert.equal(await cards.count(), 9);
  await p.keyboard.press("Control+f");
  await p.waitForFunction(() => document.activeElement.matches(".mk-search input"));
  assert.deepEqual([await p.locator(".mk-row").count(), await p.locator(".mk-pages span").innerText()], [12, "1–12 / 30"]);
  await p.click('[data-mk="next"]');
  await p.waitForFunction(() => /^13–24/.test(document.querySelector(".mk-pages span").textContent));
  await p.click('[data-filter="installed"]');
  await p.waitForFunction(() => document.querySelectorAll(".mk-row").length === 1);
  await p.fill(".mk-search input", "没有这一款");
  await p.waitForSelector(".mk-empty");
  assert.match(await p.innerText(".mk-empty"), /没有找到「没有这一款」/);
  await p.focus(".mk-search input");
  await p.keyboard.press("Escape");
  await p.waitForFunction(() => document.querySelectorAll(".mk-row").length === 1);
  await p.keyboard.press("Escape");
  await p.waitForSelector(".mk-shelf");
  assert.equal(await p.locator("#yqk-drawer").isVisible(), true, "Esc 先退出搜索，不关市场");
});

check("安装前就能预览进度条外观，不影响播放器", async (p, act, choose) => {
  await choose("solo");
  await openSkins(p, false);
  await openPlugin(p, SKINS[0].id);
  const box = p.locator(".mk-bars");
  await box.waitFor();
  const read = name => box.evaluate((el, name) => el.style.getPropertyValue(name), name);
  assert.equal(await read("--bar-hue"), String(SKINS[0].defaults.hue));
  assert.equal(await p.locator("#yqk-shell").evaluate(el => el.classList.contains("bar-skin")), false, "只预览，不影响播放器");
  assert.equal(await p.locator(".mk-values").count(), 0);
  await p.click('[data-mk="back"]');
  await openPlugin(p, SKINS[1].id);
  await p.waitForFunction(() => /颜色跟随主题/.test(document.querySelector(".mk-bars small")?.textContent));
  await settled(p);
  assert(await p.locator(".yqk-market").evaluate(el => el.scrollWidth <= el.clientWidth));
});

check("拖动外观参数时预览同步变化，保存完整的六个数字，音量滑条不受影响", async (p, act, choose) => {
  await choose("solo");
  await openSkins(p, true);
  await openPlugin(p, SKINS[0].id);
  await p.waitForSelector(".mk-bars");
  assert.equal(await p.locator(".mk-values input").count(), 6);
  const set = (name, value) => p.locator('.mk-values input[name="' + name + '"]').evaluate((el, value) => {
    el.value = value;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }, String(value));
  const read = name => p.locator(".mk-bars").evaluate((el, name) => el.style.getPropertyValue(name), name);
  const jumping = () => p.locator(".mk-bars .yqk-range").first().evaluate(el => el.getAnimations().some(a => a.id === "trail"));
  await set("hue", 210);
  await set("tint", 40);
  await set("height", 6.5);
  assert.deepEqual([await read("--bar-hue"), await read("--bar-tint"), await read("--bar-h")], ["210", "40%", "6.5px"]);
  assert.equal(await jumping(), false);
  await set("trail", 1.5);
  assert.equal(await jumping(), true, "改残影时长后演示一次");
  await p.click('[data-mk="save"]');
  await p.waitForFunction(() => window.saved.length === 1);
  assert.deepEqual(await p.evaluate(() => window.saved[0]), { ...SKINS[0].defaults, hue: 210, tint: 0.4, height: 6.5, trail: 1.5 });
  await p.click('[data-mk="defaults"]');
  assert.equal(await read("--bar-hue"), String(SKINS[0].defaults.hue));

  await p.evaluate(value => YqkPreview.mock.hostEvent("appearance.updated", { seekbar: value }), SKINS[0].defaults);
  await p.hover("#yqk-btn-volume");
  const volume = await p.waitForSelector("#adjust-volume");
  assert.equal(await volume.evaluate(el => getComputedStyle(el).getPropertyValue("--bar-paint")), "");
  assert.notEqual(await p.locator("#yqk-seek").evaluate(el => getComputedStyle(el).getPropertyValue("--bar-paint")), "");
});

check("波浪进度条安装前可预览，拖动参数和试跳转即时可见，保存完整的七个数字", async (p, act, choose) => {
  const wilds = { ...SKINS[0], id: "yiqikan.wilds", name: "荒野血条", kind: "wavebar", defaults: WILD };
  await choose("solo");
  await waveTools(p);
  await openSkins(p, true, [wilds, ...SKINS]);
  // 列表里的小样平时一张静图，指着整张卡片才动，移开又停
  await p.waitForSelector('[data-market-id="yiqikan.wilds"] .yqk-wave');
  await resting(p);
  await plugin(p, "yiqikan.wilds").hover();
  assert(await frames(p, 300) >= 4, "指着就动");
  await p.mouse.move(3, 3);
  await resting(p);
  await openPlugin(p, "yiqikan.wilds");
  const box = p.locator(".mk-bars");
  await box.waitFor();
  assert.equal(await box.evaluate(el => el.className), "mk-bars bar-wave");
  assert(await frames(p, 400) >= 4, "样张会动");
  const sample = await box.locator(".yqk-seek-stack").boundingBox();
  await p.mouse.move(sample.x + sample.width / 2, sample.y + sample.height / 2);
  await box.locator(".is-near").waitFor();
  assert.equal(await p.locator("#yqk-deck .is-near").count(), 0);
  await p.mouse.move(3, 3);
  await box.locator(".is-near").waitFor({ state: "detached" });
  assert.equal(await p.locator("#yqk-shell").evaluate(el => el.classList.contains("bar-wave")), false, "只预览，不影响播放器");
  assert.deepEqual(await p.locator(".mk-values input").evaluateAll(all => all.map(el => el.name).sort()), Object.keys(WILD).sort());
  await p.locator('.mk-values input[name="sway"]').evaluate(el => {
    el.value = 40;
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await p.click('[data-mk="try"]');
  await p.waitForTimeout(150);
  assert((await p.evaluate(() => ink(0.35, 0.62))).red > 60, "往回跳变红");
  assert.equal(await p.locator(".yqk-wave").count(), 1);
  await p.click('[data-mk="save"]');
  await p.waitForFunction(() => window.saved.length === 1);
  assert.deepEqual(await p.evaluate(() => window.saved[0]), { ...WILD, sway: 0.4 });
  await settled(p);
  assert(await p.locator(".yqk-market").evaluate(el => el.scrollWidth <= el.clientWidth));
  await p.evaluate(() => { window.saved = []; });
  await p.click('[data-mk="back"]');
  await openPlugin(p, SKINS[0].id);
  await p.waitForSelector(".mk-bars.bar-skin");
  assert.equal(await p.locator(".yqk-wave").count(), 0);
});

const THEME = { hue: 250, vivid: 0.8, base: 255, wash: 0.7 };

check("主题配色在任何色相下都清楚，深浅两套都生效，数据不合法或停用时恢复默认", async (p, act, choose) => {
  await choose("solo");
  const apply = theme => p.evaluate(theme => YqkPreview.mock.hostEvent("appearance.updated", { seekbar: null, theme }), theme);
  const colors = () => p.evaluate(() => {
    const css = getComputedStyle(document.documentElement);
    return ["accent", "private", "bg", "surface-card"].map(k => css.getPropertyValue("--yqk-" + k));
  });
  for (const mode of ["light", "dark"]) {
    await p.click('[data-theme-pick="' + mode + '"]');
    await apply(null);
    const normal = await colors();
    await apply(THEME);
    assert((await colors()).every((c, i) => c !== normal[i]), mode);
    for (const bad of [undefined, { ...THEME, hue: "250" }, { ...THEME, wash: NaN }, { hue: 1 }, "red"]) {
      await apply(THEME);
      await apply(bad);
      assert.deepEqual(await colors(), normal, JSON.stringify(bad));
    }
    const weak = await p.evaluate(() => {
      const ctx = Object.assign(document.createElement("canvas"), { width: 1, height: 1 }).getContext("2d", { willReadFrequently: true });
      const probe = document.body.appendChild(document.createElement("i"));
      const light = name => {
        // 写成 a+b 就是把半透明的 b 叠在 a 上。
        for (const one of name.split("+")) {
          probe.style.color = "var(--yqk-" + one + ")";
          ctx.fillStyle = getComputedStyle(probe).color;
          ctx.fillRect(0, 0, 1, 1);
        }
        const [r, g, b] = Array.from(ctx.getImageData(0, 0, 1, 1).data, v => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
      };
      const ratio = (a, b) => { const x = light(a), y = light(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
      const low = {};
      for (let hue = 0; hue < 360; hue += 15) for (const vivid of [0, 1]) for (const wash of [0, 1]) {
        YqkAppearance.theme(document.documentElement, { hue, vivid, base: hue, wash });
        for (const [a, b] of [["accent-ink", "accent"], ["accent", "bg"], ["accent", "surface-card"], ["private", "bg"], ["text", "surface-card-hover"], ["text-secondary", "surface-card"],
          ["accent-text", "bg+accent-soft"], ["accent-text", "surface-side+accent-soft"], ["accent-text", "surface-card+accent-soft"]]) {
          const key = a + "/" + b;
          low[key] = Math.min(low[key] || 99, ratio(a, b));
        }
      }
      probe.remove();
      return low;
    });
    assert(Object.values(weak).every(v => v >= 3.6) && weak["accent-ink/accent"] >= 4.2, mode + JSON.stringify(weak));
    assert(Object.entries(weak).every(([key, v]) => !key.startsWith("accent-text") || v >= 4.5), "小字主色 " + mode + JSON.stringify(weak));
  }
});

check("主题下次打开先用上次的颜色，停用后不再保留", async (p, act, choose) => {
  await choose("solo");
  const send = theme => p.evaluate(theme => YqkPreview.mock.hostEvent("appearance.updated", { seekbar: null, theme }), theme);
  const saved = () => p.evaluate(() => localStorage.getItem("yqk-tint"));
  await send(THEME);
  assert.deepEqual(JSON.parse(await saved()), THEME);
  await p.reload();
  await p.waitForSelector("#yqk-chat-input");
  assert(await p.evaluate(() => document.documentElement.classList.contains("yqk-tinted")));
  await send(null);
  assert.equal(await saved(), null);
  await p.evaluate(() => localStorage.setItem("yqk-tint", "{坏数据"));
  await p.reload();
  await p.waitForSelector("#yqk-chat-input");
  assert.equal(await p.evaluate(() => document.documentElement.classList.contains("yqk-tinted")), false);
});

check("主题插件安装前可预览，拖动参数只改预览卡片，不改当前窗口", async (p, act, choose) => {
  await choose("solo");
  const theme = { ...SKINS[0], id: "yiqikan.night", name: "夜航", kind: "theme", permissions: ["ui.theme"], defaults: THEME };
  await openSkins(p, true, [theme]);
  await p.click('[data-mk="settings"]');
  const card = p.locator(".mk-tint");
  await card.waitFor();
  assert.equal(await p.locator(".mk-values input").count(), 4);
  const paint = () => card.evaluate(el => getComputedStyle(el).getPropertyValue("--yqk-accent"));
  const before = await paint();
  await p.locator('.mk-values input[name="hue"]').evaluate(el => { el.value = "20"; el.dispatchEvent(new Event("input", { bubbles: true })); });
  assert.notEqual(await paint(), before);
  assert.equal(await p.evaluate(() => document.documentElement.classList.contains("yqk-tinted")), false);
  await p.click('[data-mk="save"]');
  await p.waitForFunction(() => window.saved.length === 1);
  assert.deepEqual(await p.evaluate(() => window.saved[0]), { ...THEME, hue: 20 });
});

check("另一个窗口换外观立即跟上，路过音量按钮不顶掉已打开的菜单", async (p, act, choose) => {
  await choose("solo");
  await p.evaluate(() => window.dispatchEvent(new StorageEvent("storage", { key: "yqk-theme", newValue: "light" })));
  assert.equal(await p.evaluate(() => document.documentElement.dataset.theme), "light");
  await p.evaluate(() => window.dispatchEvent(new StorageEvent("storage", { key: "yqk-theme", newValue: "bad" })));
  assert.equal(await p.evaluate(() => document.documentElement.dataset.theme), "light");
  await p.click("#yqk-btn-rate");
  await p.hover("#yqk-btn-volume");
  assert(await p.isVisible("#yqk-tools .tool-rates"));
  await p.keyboard.press("Escape");
  await p.mouse.move(5, 300);
  await p.hover("#yqk-btn-volume");
  await p.waitForSelector("#adjust-volume");
});

// 中键拆解。点画面以外的地方，等卡片就位。
async function explode(p, sel = "#yqk-deck-title,.panel-grip") {
  const box = await p.locator(sel).locator("visible=true").first().boundingBox();
  await p.mouse.click(box.x + 6, box.y + 6, { button: "middle" });
  await p.waitForSelector(".yqk-boom .boom-card");
  await p.evaluate(() => document.getAnimations().forEach(a => { if (a.effect.getTiming().iterations !== Infinity) a.finish(); }));
  await p.waitForFunction(() => document.querySelector(".yqk-boom.ready"), null, { polling: 20 });
}
const opened = p => p.evaluate(() => {
  const st = YqkPreview.app.getState();
  return [st.view, st.drawer?.type || "", st.historyExpanded];
});
async function pick(p, id) {
  await explode(p);
  await p.locator(`.boom-card[data-screen=${id}]`).click({ force: true });      // 卡片一直在浮动，按坐标点
  await landed(p);
  assert.equal(await p.locator(".yqk-boom-still,.yqk-flip-ghost").count(), 0);
  return opened(p);
}
const landed = p => p.waitForFunction(() => !document.querySelector(".yqk-boom"), null, { polling: 20 });
const cards = p => p.locator(".boom-card").evaluateAll(list => list.map(el => el.dataset.screen));

check("中键把界面拆成悬停卡片，Esc、再按中键、点空白都能原样拼回去", async (p, act, choose) => {
  await choose("solo");
  await p.evaluate(() => {
    const { mock } = YqkPreview, request = mock.request;
    window.calls = []; window.covers = [];
    mock.request = (type, data) => { calls.push(type); return request.call(mock, type, data); };
    mock.setVideoCover = async on => { covers.push(on); };
  });
  const look = () => p.evaluate(() => {
    const st = YqkPreview.app.getState();
    return [st.view, st.sideTab, st.drawer, document.querySelectorAll("#yqk-shell").length, document.querySelector("#yqk-shell").inert];
  });
  const before = await look();
  for (const leave of ["Escape", "middle", "blank"]) {
    await explode(p);
    assert.deepEqual(await cards(p), ["player", "list", "room", "history", "add", "market", "trash", "settings"]);
    assert.equal(await p.locator(".boom-card.here").getAttribute("data-screen"), "player");
    assert(await p.locator(".boom-debris *").count() > 20, "界面没有拆开");
    await p.waitForFunction(() => covers.at(-1) === true);
    if (leave === "Escape") {
      const paused = await p.evaluate(() => YqkPreview.app.getState().playback.paused);
      await p.keyboard.press("f");
      await p.keyboard.press("ArrowRight");
      assert.equal(await p.evaluate(() => document.activeElement.dataset.screen), "list");
      assert.equal(await p.evaluate(() => YqkPreview.app.getState().playback.paused), paused);
      await p.keyboard.press("Escape");
    } else if (leave === "middle") await p.mouse.click(200, 300, { button: "middle" });
    else await p.mouse.click(4, 790);
    await landed(p);
    assert.deepEqual(await look(), before);
    assert.deepEqual(await p.evaluate(() => [covers.at(-1), covers.filter(Boolean).length, covers.length]), [false, 1, 2]);
    await p.evaluate(() => { covers.length = 0; });
  }
  assert.deepEqual(await p.evaluate(() => calls.filter(type => /^(control|window\.(?!snapshot))/.test(type))), []);
});

check("播放时点卡片切到设置、回收站和片单，收场后画面才露出来", async (p, act, choose) => {
  await choose("solo");
  await p.evaluate(() => { window.covers = []; YqkPreview.mock.setVideoCover = async on => { covers.push(on); }; });
  for (const id of ["settings", "settings", "trash"]) {         // 选当前界面也只是收场，不会把它关掉
    assert.deepEqual(await pick(p, id), ["player", id, false]);
    assert.equal(await p.evaluate(() => covers.at(-1)), false);
  }
  assert.deepEqual(await pick(p, "player"), ["player", "", false]);
  assert.deepEqual(await pick(p, "list"), ["home", "", false]);
  await explode(p);
  await p.keyboard.press("1");
  await landed(p);
  assert.equal((await opened(p))[0], "player");
});

check("插件设置未保存时收起侧栏不丢草稿，中键切页确认后抵达原定目标", async (p, act, choose) => {
  await choose("solo");
  await p.emulateMedia({ reducedMotion: "reduce" });
  await openSkins(p, true);
  const edit = async () => {
    await openPlugin(p, SKINS[0].id);
    await p.locator('.mk-values input[name="hue"]').evaluate(el => {
      el.value = "222";
      el.dispatchEvent(new Event("input", { bubbles: true }));
    });
  };
  await edit();
  await act("toggle-fold");
  await p.click('[data-mk="keep-edit"]');
  assert.equal(await p.locator('.mk-values input[name="hue"]').inputValue(), "222");
  await pick(p, "history");
  await p.click('[data-mk="discard"]');
  await p.waitForFunction(() => YqkPreview.app.getState().historyExpanded);
  assert.deepEqual(await opened(p), ["home", "", true]);
  assert.deepEqual(await p.evaluate(() => window.saved), []);
  await act("drawer-plugins");
  await edit();
  await pick(p, "room");
  await p.click('[data-mk="save-leave"]');
  await p.waitForFunction(() => YqkPreview.app.getState().drawer?.type === "join");
  assert.deepEqual(await p.evaluate(() => window.saved.map(s => s.hue)), [222]);
});

check("截帧途中再按中键、Esc 或锁定能取消拆解，旧帧不会重新盖住画面", async (p, act, choose) => {
  await choose("solo");
  const result = await p.evaluate(async () => {
    const { mock, app } = YqkPreview, request = mock.request.bind(mock);
    const middle = () => mock.hostEvent("window.gesture", { kind: "middle", x: 0.5, y: 0.5 });
    const key = key => document.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true }));
    let resume;
    mock.request = (type, data) => type === "window.snapshot"
      ? new Promise(resolve => { resume = resolve; }) : request(type, data);
    const states = [];
    for (const cancel of [middle, () => key("Escape"), () => key("l")]) {
      middle();
      if (!app.isSwitching() || !resume) throw new Error("未进入截帧等待");
      cancel();
      resume(null);
      resume = null;
      await new Promise(r => setTimeout(r, 0));
      states.push([app.isSwitching(), document.querySelector("#yqk-shell").inert, app.getState().locked]);
    }
    return states;
  });
  assert.deepEqual(result, [[false, false, false], [false, false, false], [false, false, true]]);
});

check("小面板上点卡片切到添加、最近看过、房间和片单", async (p, act, choose) => {
  await choose("home-resume");
  await p.waitForSelector("#yqk-resume");
  assert.deepEqual(await pick(p, "add"), ["home", "open", false]);
  assert.deepEqual(await pick(p, "history"), ["home", "", true]);
  assert.deepEqual(await pick(p, "list"), ["home", "", false]);
  assert.deepEqual(await pick(p, "room"), ["home", "join", false]);
  await choose("lobby");
  await pick(p, "room");
  assert.equal(await p.evaluate(() => YqkPreview.app.getState().listScope), "room");
});

check("双窗口里选另一扇窗口的界面会转过去，锁定时不拆，减少动态效果时直接出卡片", async (p, act, choose) => {
  await choose("solo");
  await p.evaluate(() => {
    const { mock } = YqkPreview, request = mock.request;
    window.sent = [];
    mock.request = (type, data) => type === "window.go" ? (sent.push(data.to), Promise.resolve({})) : request.call(mock, type, data);
    window.role = name => mock.hostEvent("window.presentation", { role: name, docked: "right", player_visible: true, panel_visible: true });
    role("player");
  });
  const middle = () => p.evaluate(() => YqkPreview.mock.hostEvent("window.gesture", { kind: "middle", x: 0.5, y: 0.5 }));
  await middle();
  await p.mouse.click(4, 4);
  await p.waitForSelector(".yqk-boom.ready:not(.leaving)");         // 卡片还在飞，点空了不收
  await p.locator(".boom-card[data-screen=market]").click({ force: true });
  await landed(p);
  assert.deepEqual(await p.evaluate(() => [sent, YqkPreview.app.getState().drawer]), [["market"], null]);
  await p.keyboard.press("l");
  await middle();
  await p.getByText("已锁定 · 按 L 或点锁形按钮解锁").waitFor();
  assert.equal(await p.locator(".yqk-boom").count(), 0);
  await p.keyboard.press("l");
  await middle();
  await p.waitForSelector(".yqk-boom");
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation", { role: "player", player_visible: false }));
  assert.deepEqual(await p.evaluate(() => [document.querySelectorAll(".yqk-boom").length, document.querySelector("#yqk-shell").inert]), [0, false]);
  await p.evaluate(() => { role("panel"); YqkPreview.app.openBrowse(); });
  await p.emulateMedia({ reducedMotion: "reduce" });
  await explode(p, ".yqk-group-label");
  assert.equal(await p.locator(".boom-debris *").count(), 0);
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation", { role: "panel", panel_visible: false }));
  assert.deepEqual(await p.evaluate(() => [YqkPreview.app.isSwitching(), document.querySelector("#yqk-shell").inert]), [false, false]);
  await p.evaluate(() => role("panel"));
  await explode(p, ".yqk-group-label");
  await p.locator(".boom-card[data-screen=player]").click({ force: true });
  await landed(p);
  assert.deepEqual(await p.evaluate(() => [YqkPreview.app.getState().view, YqkPreview.app.getState().playerExpanded, sent.length]), ["player", true, 1]);
  await p.evaluate(() => YqkPreview.app.go("settings"));
  assert.equal(await p.evaluate(() => YqkPreview.app.getState().drawer.type), "settings");
});

check("放映窗里的功能页都开到面板，本机确认只出一张小卡片，全屏时才就地打开", async (p, act, choose) => {
  await choose("room");
  await p.evaluate(() => {
    const { mock, app } = YqkPreview, request = mock.request;
    window.sent = [];
    mock.request = (type, data) => type === "window.go" ? (sent.push(data.to), Promise.resolve({})) : request.call(mock, type, data);
    window.full = on => mock.hostEvent("window.fullscreen_changed", { enabled: on });
    window.shown = () => ["#yqk-side", "#yqk-drawer", "#yqk-nav", "#yqk-side-body"].map(s => document.querySelector(s).offsetWidth > 0);
    mock.hostEvent("window.presentation", { role: "player", docked: "right", player_visible: true, panel_visible: true, wide: true });
  });
  const slot = await p.locator("#video-slot").boundingBox();
  await act("drawer-open");
  await p.keyboard.press("Control+f");
  assert.deepEqual(await p.evaluate(() => [sent, YqkPreview.app.getState().drawer, shown()]),
    [["add", "search"], null, [false, false, false, false]]);
  // 收起面板后顶栏补上房间按钮。邀请会叫出面板，退出要确认，就地问
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.state", { panel_visible: false }));
  await act("drawer-invite");
  assert.equal(await p.evaluate(() => sent.at(-1)), "invite");
  await act("drawer-leave");
  assert.deepEqual(await p.evaluate(() => shown()), [true, true, false, false]);
  const card = await p.locator("#yqk-side").boundingBox(), lock = await p.locator("#yqk-btn-lock-right").boundingBox();
  assert.ok(card.width < 360 && card.height < 320 && card.x + card.width < lock.x, JSON.stringify([card, lock]));
  assert.deepEqual(await p.locator("#video-slot").boundingBox(), slot);
  await p.keyboard.press("Escape");
  assert.deepEqual(await p.evaluate(() => shown()), [false, false, false, false]);
  await p.evaluate(() => full(true));
  for (const id of ["drawer-invite", "drawer-open"]) {
    const count = await p.evaluate(() => sent.length);
    await act(id);
    assert.deepEqual(await p.evaluate(() => [shown(), sent.length]), [[true, true, false, false], count]);
    await p.keyboard.press("Escape");
  }
  assert.equal(await p.locator("#yqk-side-ear").isVisible(), false);
});

check("上下栏先拉帘再撤掉，中途动鼠标会退回去；双窗口时 Esc 不关自动收起", async (p, act, choose) => {
  await choose("solo");
  await p.click("#btn-hide-ribbon");
  await p.evaluate(() => {
    const { mock } = YqkPreview, request = mock.request;
    window.modes = [];
    mock.request = (type, data) => { if (type === "window.wide") modes.push(data.enabled); return request.call(mock, type, data); };
    window.steps = [];
    const shell = document.querySelector("#yqk-shell");
    // 拉帘只有 0.2 秒，机器忙时从外面看会错过。头一次开始拉的那一刻就数好还在的栏，中途动一下鼠标
    new MutationObserver(() => {
      steps.push(["tucking", "idle"].filter(c => shell.classList.contains(c)).join());
      if (steps.at(-1) !== "tucking" || window.kept != null) return;
      window.kept = [...document.querySelectorAll("#yqk-header,#yqk-deck")].filter(el => el.offsetWidth).length;
      setTimeout(() => mock.hostEvent("window.pointer", { active: true }), 60);
    }).observe(shell, { attributeFilter: ["class"] });
    mock.hostEvent("window.presentation", { role: "player", docked: "right", player_visible: true, panel_visible: true, wide: true });
  });
  const bars = p.locator("#yqk-header:visible,#yqk-deck:visible");
  const wake = () => p.evaluate(() => YqkPreview.mock.hostEvent("window.pointer", { active: true }));
  await p.waitForFunction(() => window.kept != null, null, { timeout: 4000 });
  assert.equal(await p.evaluate(() => kept), 2, "帘子没拉完就撤了栏");
  await p.waitForTimeout(320);
  assert.equal(await p.locator("#yqk-shell:is(.tucking,.idle)").count(), 0);
  await p.waitForSelector("#yqk-shell.cinema.idle", { timeout: 4000 });
  assert.equal(await bars.count(), 0);
  assert.ok(await p.evaluate(() => steps.indexOf("tucking") >= 0 && steps.lastIndexOf("tucking") < steps.lastIndexOf("idle")));
  await wake();
  assert.equal(await bars.count(), 2);
  await p.keyboard.press("Escape");
  assert.deepEqual(await p.evaluate(() => modes), []);
  assert.equal(await p.getAttribute("#yqk-btn-wide", "aria-label"), "固定上下栏（W）");
  await p.keyboard.press("w");
  assert.deepEqual(await p.evaluate(() => modes), [false]);
});

check("画面上的锁和拉耳画成平滑半透明的图，位置跟着网页里的按钮，图只画一次", async (p, act, choose) => {
  await choose("solo");
  const result = await p.evaluate(async () => {
    YqkPreview.mock.hostEvent("window.presentation", { role: "player", docked: "right", player_visible: true, panel_visible: true, wide: true });
    YqkPreview.mock.hostEvent("window.pointer", { active: true });
    const out = {};
    for (const el of document.querySelectorAll("[data-float]")) {
      const f = YqkFloats.face(el, 1.5), box = el.getBoundingClientRect(), images = YqkFloats.images(f.face), alpha = [];
      for (const url of images) {
        const img = new Image();
        img.src = url;
        await img.decode();
        const c = document.createElement("canvas"), g = c.getContext("2d");
        c.width = img.width; c.height = img.height;
        g.drawImage(img, 0, 0);
        const seen = new Set(g.getImageData(0, 0, c.width, c.height).data.filter((_, i) => i % 4 === 3));
        alpha.push([seen.has(0), seen.size > 20, img.width === Math.round(f.width * 1.5), img.height === Math.round(f.height * 1.5)]);
      }
      out[el.id] = { alpha, same: YqkFloats.images(YqkFloats.face(el, 1.5).face) === images, differ: images[0] !== images[1],
        edge: f.x <= box.left && f.x + f.width >= box.right, mid: Math.abs(f.y + f.height / 2 - box.top - box.height / 2) };
    }
    return out;
  });
  assert.deepEqual(Object.keys(result).sort(), ["yqk-btn-lock", "yqk-btn-lock-right", "yqk-side-ear"]);
  for (const [id, r] of Object.entries(result)) {
    assert.deepEqual(r.alpha, [[true, true, true, true], [true, true, true, true]], id);      // 有透明处，也有过渡的边
    assert.ok(r.same && r.differ && r.edge && r.mid < 1, id + JSON.stringify(r));
  }
});

check("中键卡片可以自选和拖动排序，存在本机，恢复默认，至少留一张", async (p, act, choose) => {
  await choose("solo");
  const list = () => p.locator(".boom-cell").evaluateAll(all => all.sort((a, b) => a.style.order - b.style.order)
    .map(c => c.firstElementChild).map(el => el.dataset.screen + (el.classList.contains("off") ? "-" : "")));
  // 进入自定义时格子会移动。等格子落稳后再真实点击，避免强制点到隔壁卡片。
  const settled = () => p.waitForFunction(() =>
    [...document.querySelectorAll(".yqk-boom.editing .boom-cell")].every(cell =>
      !cell.getAnimations().some(a => a.playState === "running" || a.pending)));
  const tap = id => p.click(`.boom-card[data-screen=${id}]`);
  await explode(p);
  await p.click("[data-boom=edit]", { force: true });
  const all = ["player", "list", "room", "history", "add", "market", "trash", "settings", "search-", "link-", "invite-"];
  assert.deepEqual(await list(), all);
  await settled();
  await p.mouse.click(4, 400);                                                   // 点空了不会收场
  await tap("search");
  await tap("trash");
  await tap("history");
  await settled();
  const from = await p.locator(".boom-card[data-screen=search]").boundingBox(), to = await p.locator(".boom-card[data-screen=player]").boundingBox();
  await p.mouse.move(from.x + 40, from.y + 30);
  await p.mouse.down();
  await p.mouse.move(from.x + 60, from.y + 20, { steps: 3 });
  await p.mouse.move(to.x + 40, to.y + 30, { steps: 6 });
  await p.mouse.up();
  const mine = ["search", "player", "list", "room", "history-", "add", "market", "trash-", "settings", "link-", "invite-"];
  assert.deepEqual(await list(), mine, "拖动后的次序不对，或松手被当成了点击");
  await p.focus(".boom-card[data-screen=market]");
  await p.keyboard.press("Shift+ArrowLeft");
  assert.equal(await p.evaluate(() => document.activeElement.dataset.screen), "market");
  await p.keyboard.press("Escape");                                              // 第一次只是收好
  const picked = ["search", "player", "list", "room", "market", "add", "settings"];
  assert.deepEqual(await list(), picked);
  assert.deepEqual(await cards(p).then(ids => ids.length), picked.length);
  await p.keyboard.press("Escape");
  await landed(p);
  await explode(p);
  assert.deepEqual(await list(), picked);
  await p.keyboard.press("1");
  await landed(p);
  assert.deepEqual(await opened(p), ["player", "library", false]);
  await explode(p);
  assert.equal(await p.locator(".boom-card.here").getAttribute("data-screen"), "search");
  await p.keyboard.press("Escape");
  await landed(p);
  await act("drawer-close").catch(() => p.keyboard.press("Escape"));
  // 偏好设置里也能进
  await p.evaluate(() => YqkPreview.app.go("settings"));
  await act("boom-edit");
  await p.waitForSelector(".yqk-boom.editing");
  await settled();
  for (const id of ["search", "player", "list", "room", "market", "add"]) await tap(id);
  await tap("settings");
  await p.getByText("至少留一张").waitFor();
  assert.deepEqual((await list()).filter(id => !id.endsWith("-")), ["settings"]);
  await p.click("[data-boom=reset]");
  assert.deepEqual(await list(), all);
  assert.equal(await p.evaluate(() => localStorage.getItem("yqk.boom")), null);
  await p.click("[data-boom=done]");
  assert.deepEqual(await list(), all.filter(id => !id.endsWith("-")));
  await p.evaluate(() => localStorage.setItem("yqk.boom", '{"order":["invite","list"],"on":["invite"]}'));
  await p.mouse.click(300, 300, { button: "middle" });
  await landed(p);
  await explode(p);                                                              // 没见过的界面照常摆出来，暂时没有的不摆
  assert.deepEqual(await list(), ["player", "room", "history", "add", "market", "trash", "settings"]);
  await p.keyboard.press("Escape");
  await landed(p);
  await p.evaluate(() => localStorage.setItem("yqk.boom", "坏的"));
  await explode(p);
  assert.equal((await list()).length, 8);
});

const EFFECTS = ["burst", "slash", "glass", "hole", "scan", "flip"];
check("拆开后卡片文字平放在整像素上，悬停只整像素上移，六种特效都不糊", async (p, act, choose) => {
  for (const [preset, width] of [["solo", 1280], ["solo", 1213], ["home-resume", 900]]) {
    await p.setViewportSize({ width, height: 801 });
    await choose(preset);
    for (const id of EFFECTS) {
      await p.evaluate(id => localStorage.setItem("yqk.boom.fx", id), id);
      await explode(p, preset === "solo" ? undefined : ".yqk-group-label");
      await p.mouse.move(3, 3);
      await p.waitForFunction(() => [...document.querySelectorAll(".boom-card")].every(el => !el.getAnimations().length), null, { polling: 20 });   // 等刚才悬停的那张落回来
      const bad = await p.evaluate(() => [...document.querySelectorAll(".boom-card")].flatMap(card => {
        const out = [], r = card.getBoundingClientRect(), whole = v => Math.abs(v - Math.round(v)) < 0.01;
        for (let el = card; el && !el.matches(".yqk-boom"); el = el.parentElement) {
          const css = getComputedStyle(el);
          for (const k of ["transform", "translate", "rotate", "scale", "filter"]) if (css[k] !== "none" && el !== card) out.push(`${el.className} ${k} ${css[k]}`);
          for (const a of el.getAnimations()) if (!(a instanceof CSSTransition)) out.push(el.className + " 还有动画");
          if (css.transformStyle !== "flat") out.push(el.className + " 是立体的");
        }
        if (![r.left, r.top, r.width, r.height].every(whole)) out.push(`不在整像素上 ${r.left} ${r.top} ${r.width} ${r.height}`);
        return out;
      }));
      assert.deepEqual(bad, [], id);
      const card = p.locator(".boom-card").nth(1), at = await card.boundingBox();
      await p.mouse.move(at.x + 40, at.y + 30);
      await p.waitForFunction(() => { const el = document.querySelector(".boom-card:hover"); return el && !el.getAnimations().length; }, null, { polling: 20 });
      assert.deepEqual(await card.evaluate(el => [getComputedStyle(el).transform, getComputedStyle(el.parentElement).transform]), ["matrix(1, 0, 0, 1, 0, -6)", "none"]);
      await p.keyboard.press("Escape");
      await landed(p);
    }
  }
});

check("每种特效的第一帧和原界面对得上，收场都拼回原样并还回画面", async (p, act, choose) => {
  await choose("solo");
  await p.evaluate(() => {
    window.covers = [];
    YqkPreview.mock.setVideoCover = async on => { covers.push(on); };
    const list = document.querySelector("#yqk-shell .yqk-list,#yqk-shell .yqk-movies") || document.querySelector("#yqk-shell .yqk-row").parentElement;
    for (let i = 0; i < 30; i++) list.append(list.querySelector(".yqk-row").cloneNode(true));       // 长到能滚
    for (let el = list; el; el = el.parentElement) if (el.scrollHeight > el.clientHeight + 40) { el.scrollTop = 57; break; }
    window.held = [];
    const animate = Element.prototype.animate;
    Element.prototype.animate = function (...a) {
      const one = animate.apply(this, a);
      if (window.hold && this.closest(".yqk-boom")) { const play = one.play; one.play = () => {}; held.push(() => play.call(one)); }
      return one;
    };
  });
  const box = await p.locator("#yqk-deck-title").boundingBox();
  for (const id of EFFECTS) {
    await p.evaluate(id => { localStorage.setItem("yqk.boom.fx", id); covers.length = held.length = 0; window.hold = true; }, id);
    await p.mouse.click(box.x + 6, box.y + 6, { button: "middle" });
    await p.waitForSelector(".yqk-boom .boom-card");
    // 副本里露出来的每一行、每个按钮，都要压在原来的位置上
    const off = await p.evaluate(() => {
      const pick = "#yqk-shell :is(.yqk-row,.yqk-btn,.yqk-pill,.yqk-group-label)", spot = el => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map(v => Math.round(v)); };
      const shows = (r, c) => Math.min(r.right, c.right) - Math.max(r.left, c.left) > 3 && Math.min(r.bottom, c.bottom) - Math.max(r.top, c.top) > 3;   // 跨切缝的也算
      const real = new Set([...document.querySelectorAll(pick)].filter(el => !el.closest(".yqk-boom")).map(el => spot(el).join()));
      let seen = 0;
      const bad = [];
      for (const el of document.querySelectorAll(".boom-debris :is(.yqk-row,.yqk-btn,.yqk-pill,.yqk-group-label)")) {
        const r = el.getBoundingClientRect(), piece = el.closest(".boom-piece");
        if (r.width < 2 || getComputedStyle(el).visibility === "hidden" || !shows(r, (piece || document.documentElement).getBoundingClientRect())) continue;
        seen++;
        const [x, y, w, h] = spot(el);
        if (![-1, 0, 1].some(i => [-1, 0, 1].some(j => real.has([x + i, y + j, w, h].join())))) bad.push([el.className, x, y, w, h].join(" "));
      }
      return { seen, bad };
    });
    assert(off.seen > 8, id + " 没抄到东西");
    assert.deepEqual(off.bad, [], id);
    await p.evaluate(() => { window.hold = false; held.forEach(play => play()); });
    await p.waitForSelector(".yqk-boom.ready");
    assert.equal(await p.locator(`.yqk-boom.fx-${id}`).count(), 1);
    await p.keyboard.press("Escape");
    await landed(p);
    assert.deepEqual(await p.evaluate(() => [covers.join(), document.querySelector("#yqk-shell").inert]), ["true,false", false]);
  }
});

check("每种特效命中时都有震屏和火花，头尾回到原位，1.2 秒内走完，没有整片的闪光", async (p, act, choose) => {
  await choose("solo");
  await p.evaluate(() => {
    const animate = Element.prototype.animate;
    window.kept = [];
    Element.prototype.animate = function (...a) {
      const one = animate.apply(this, a);
      if (this.closest(".yqk-boom")) { kept.push(one); if (window.hold) { const play = one.play; one.play = () => {}; one.go = () => play.call(one); } }
      return one;
    };
  });
  const box = await p.locator("#yqk-deck-title").boundingBox();
  for (const id of EFFECTS) {
    await p.evaluate(id => { localStorage.setItem("yqk.boom.fx", id); kept.length = 0; window.hold = true; }, id);
    await p.mouse.click(box.x + 400, box.y + 6, { button: "middle" });
    await p.waitForSelector(".yqk-boom .boom-sparks", { state: "attached" });
    const r = await p.evaluate(async () => {
      const sheet = document.querySelector(".boom-sparks"), scene = document.querySelector(".boom-scene");
      const shake = kept.find(a => a.effect.target === scene), clock = kept.find(a => a.effect.target === sheet);
      const frames = shake.effect.getKeyframes().map(f => new DOMMatrix(f.transform));
      const drawn = async ms => {
        clock.currentTime = ms;
        await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(done))));
        return sheet.getContext("2d").getImageData(0, 0, sheet.width, sheet.height).data.filter((v, i) => i % 4 === 3 && v).length;
      };
      await new Promise(done => setTimeout(done, 60));
      kept.forEach(a => a.go && a.effect.target === sheet && (a.go(), a.pause()));
      const most = [];
      for (const ms of [0, 130, 250, 420, 600]) most.push(await drawn(ms));
      // 光效的正中间都得是透的：只许有细环、细线和火花，压暗和洞口除外
      const glow = [...document.querySelectorAll(".boom-mark:not(.boom-dim,.boom-hole,.boom-sparks)")].filter(el => {
        const css = getComputedStyle(el, "::before");
        return css.content !== "none" && parseFloat(css.width) > 300 && parseFloat(css.height) > 300 && !/^radial-gradient\(closest-side, (rgba\(0, 0, 0, 0\)|transparent) [6-9]\d%/.test(css.backgroundImage);
      }).map(el => el.className);
      return { glow, far: Math.max(...frames.map(m => Math.hypot(m.e, m.f))), rest: [frames[0], frames.at(-1)].every(m => m.isIdentity), most,
        end: Math.max(...kept.map(a => a.effect.getComputedTiming().endTime)) };
    });
    assert(r.far > 8 && r.far < 45 && r.rest, id + " 震动不对 " + JSON.stringify(r));
    assert(r.most[0] === 0 && Math.max(...r.most) > 300, id + " 没有火花 " + r.most);
    assert.deepEqual(r.glow, [], id + " 有大片亮光");
    assert(r.end <= 1200, id + " 太长 " + r.end);
    await p.evaluate(() => { window.hold = false; kept.forEach(a => a.go && a.go()); });
    await p.waitForSelector(".yqk-boom.ready");
    assert.equal(await p.evaluate(() => getComputedStyle(document.querySelector(".boom-scene")).transform), "none");
    await p.keyboard.press("Escape");
    await landed(p);
  }
});

check("特效能当场换、能在偏好设置里选，随机不连着重样，减少动态效果时不出现", async (p, act, choose) => {
  await choose("solo");
  const now = () => p.evaluate(() => [document.querySelector(".yqk-boom").className.match(/fx-(\w+)/)[1], localStorage.getItem("yqk.boom.fx"), document.querySelector("[data-boom=fx]").textContent]);
  const ready = () => p.waitForSelector(".yqk-boom.ready");
  await p.evaluate(() => { localStorage.setItem("yqk.boom.fx", "坏的"); window.covers = []; YqkPreview.mock.setVideoCover = async on => { covers.push(on); }; });
  await explode(p);
  assert.deepEqual(await now(), ["burst", "坏的", "特效 · 爆炸"]);
  for (const [id, name] of [["slash", "斩击"], ["glass", "碎屏"]]) {
    await p.click("[data-boom=fx]");
    await ready();
    assert.deepEqual(await now(), [id, id, "特效 · " + name]);
  }
  assert.deepEqual(await p.evaluate(() => [covers.join(), document.querySelectorAll(".boom-debris").length, document.querySelectorAll(".boom-shell").length === document.querySelectorAll(".boom-piece").length]), ["true", 1, true]);
  await p.click("[data-boom=fx]");
  await p.waitForSelector(".yqk-boom:not(.ready)");
  await p.keyboard.press("Escape");                                              // 重放到一半也能直接收场
  await landed(p);
  assert.equal(await p.evaluate(() => covers.join()), "true,false");
  await p.evaluate(() => YqkPreview.app.go("settings"));
  await p.click("[data-act=pref-boom][data-value=random]");
  assert.equal(await p.locator("[data-act=pref-boom].on").textContent(), "随机");
  assert.equal(await p.evaluate(() => localStorage.getItem("yqk.boom.fx")), "random");
  const took = await p.evaluate(() => Array.from({ length: 40 }, () => YqkExplodeFx.take().id));
  assert(took.every((id, i) => id !== took[i - 1]) && new Set(took).size === 6, took.join());
  await explode(p);
  assert.equal((await now())[2], "特效 · 随机");
  await p.click("[data-boom=fx]");                                               // 转一圈回到第一种，设置里跟着变
  await ready();
  assert.equal(await p.locator("#yqk-shell [data-act=pref-boom].on").first().textContent(), "爆炸");
  await p.keyboard.press("Escape");
  await landed(p);
  await p.emulateMedia({ reducedMotion: "reduce" });
  await explode(p);
  assert.equal(await p.locator("[data-boom=fx],.yqk-boom .boom-mark,.boom-debris *").count(), 0);
});

check("双窗静止心跳不写入界面，走时只更新进度，静音与换片仍即时显示", async (p, act, choose) => {
  await choose("solo");
  const result = await p.evaluate(() => {
    const {mock,app} = YqkPreview;
    const q = sel => document.querySelector(sel);
    const send = patch => mock.hostEvent("playback.updated", {
      ...app.getState().playback, loaded:true, ready:true, paused:true, pos:60, dur:120, ...patch
    });
    return ["player", "panel"].map(role => {
      mock.hostEvent("window.presentation",{role, docked:"right", player_visible:true, panel_visible:true});
      send({title:"片段甲",muted:false});
      const observer = new MutationObserver(() => {});
      observer.observe(document.body, {subtree:true, attributes:true, characterData:true, childList:true});
      for (let i=0;i<5;i++) send({});
      const same = observer.takeRecords().length;
      send({pos:62, buffered_until:90});
      const advancing = observer.takeRecords().length;
      observer.disconnect();
      const time = q(role === "player" ? "#yqk-time-cur" : ".yqk-mini-bar .yqk-hero-sub").textContent;
      send({pos:62, muted:true, title:"片段乙", item_id:"new"});
      return {same, advancing, time,
        muted:q("#yqk-btn-volume").getAttribute("aria-pressed"),
        title:q(role === "player" ? "#yqk-deck-title" : ".yqk-mini-bar .yqk-hero-title").textContent};
    });
  });
  for (const row of result) {
    assert.equal(row.same,0,JSON.stringify(row));
    assert.ok(row.advancing > 0 && row.advancing <= 4, JSON.stringify(row));
    assert.match(row.time,/01:02/);
    assert.equal(row.muted,"true");
    assert.equal(row.title,"片段乙");
  }
});

check("个人暂停时房间轨继续走，拖动时保留预览进度", async (p, act, choose) => {
  await choose("private");
  const marks = await p.evaluate(() => {
    const {mock,app} = YqkPreview;
    const state = app.getState(), pb = {...state.playback, loaded:true, paused:true, pos:62, dur:300};
    const update = () => mock.hostEvent("playback.updated",pb);
    const room = document.querySelector("#yqk-seek-public"), mine = document.querySelector("#yqk-seek");
    state.room.clock = {pos:120, rate:1, paused:false, ts:Date.now()/1000};
    state.room.replay = true;
    update();
    const initial = Number(room.value);
    state.room.clock.ts -= 8;
    update();
    const elapsed = Number(room.value) - initial;
    mine.value = "95";
    mine.dispatchEvent(new Event("input"));
    state.room.clock.ts -= 8;
    update();
    return [initial,elapsed,Number(mine.value),Number(room.value)];
  });
  assert.deepEqual(marks,[120,8,95,136]);
});

check("更新只在收到新版通知后出现，小面板不溢出且按钮始终可点击", async (p, act, choose) => {
  await choose("empty");
  await p.addStyleTag({ content: ".preview-ribbon{display:none} #app-root:has(.compact){padding:0} #app-root .yqk-shell.compact{max-width:none}" });
  const update = p.locator('#yqk-quick [data-act="open-update"]');
  const state = (available, enabled = true, role = "panel") => p.evaluate(data =>
    YqkPreview.mock.hostEvent("window.presentation", data),
    { role, updates:{current:"v0.9.0", enabled, available} });
  await state(null);
  assert.equal(await update.count(), 0);
  await p.evaluate(() => {
    const client = YqkPreview.mock, request = client.request;
    window.updateCalls = [];
    client.request = (type, payload) => {
      if (type === "window.open_update") {
        updateCalls.push(payload);
        return Promise.resolve();
      }
      return request.call(client, type, payload);
    };
    document.querySelector('#yqk-quick [data-act=drawer-settings]').focus();
  });
  await state("v0.10.0");
  await update.waitFor();
  assert.equal(await p.evaluate(() => document.activeElement.dataset.act), "drawer-settings");
  assert.match(await update.getAttribute("aria-label"), /v0\.10\.0.*GitHub/);
  for (const width of [300, 320, 340, 360, 386, 440]) {
    await p.setViewportSize({width,height:620});
    const ok = await p.locator("#yqk-quick").evaluate(el => {
      const all = [...el.querySelectorAll("button")], box = el.getBoundingClientRect();
      return all.length === 7 && el.lastElementChild.dataset.act === "open-update" &&
        el.clientWidth >= el.scrollWidth && all.every(b => {
          const r = b.getBoundingClientRect();
          return r.left >= box.left - 1 && r.right <= box.right + 1 && r.width >= 24 &&
            b.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));
        });
    });
    assert(ok, "可点击 " + width);
  }
  await update.click();
  assert.deepEqual(await p.evaluate(() => updateCalls), [{version:"v0.10.0"}]);
  await act("cycle-theme");
  await act("cycle-theme");
  assert.equal(await update.count(), 1);
  await state(null);
  assert.equal(await update.count(), 0);
  await state("v0.10.0", false);
  assert.equal(await update.count(), 0);
  await state("v0.10.0", true, "player");
  assert.equal(await update.count(), 0);
});

check("偏好设置可停用自动检查，单窗口选片页跟随宿主通知", async (p, act, choose) => {
  await choose("empty");
  const btn = p.locator("#yqk-quick [data-act=open-update]");
  await p.evaluate(() => {
    const client = YqkPreview.mock, request = client.request;
    const updates = {current:"v0.9.0",enabled:true,available:"v0.10.0"};
    const notify = () => client.hostEvent("window.presentation",{updates:{...updates},role:"combined"});
    notify();
    client.request = (type, data) => {
      if (type !== "window.update_auto") return request.call(client,type,data);
      updates.enabled = data.enabled;
      updates.available = null;
      notify();
      return Promise.resolve();
    };
  });
  await btn.waitFor();
  await act("drawer-settings");
  const off = p.locator('[data-act=pref-updates][data-value=off]');
  await off.click();
  await p.waitForSelector('[data-act=pref-updates][data-value=off].on');
  assert.equal(await btn.count(), 0);
  await act("drawer-close");
  await act("drawer-settings");
  assert(await off.evaluate(b => b.classList.contains("on")));
  await p.locator('[data-act=pref-updates][data-value=on]').click();
  await p.waitForSelector('[data-act=pref-updates][data-value=on].on');
  assert.equal(await btn.count(), 0);
});

check("片单条目不重复分组名，断点和正在放的那条画出看到哪了，读屏仍能念到状态", async (p, act, choose) => {
  await p.setViewportSize({ width: 360, height: 700 });
  await choose("solo");
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation", { role: "panel", docked: "right", wide: true, player_visible: true, panel_visible: true, seam: 16 }));
  await p.waitForSelector(".role-panel .yqk-row.chosen");
  const rows = () => p.locator("#yqk-landing .yqk-row").evaluateAll(all => all.map(el => {
    const tag = el.querySelector("[data-item-state]"), line = el.querySelector(".yqk-row-seen > i");
    return [tag.dataset.itemState, tag.textContent, tag.offsetWidth > 1, line && line.style.width];
  }));
  assert.deepEqual(await rows(), [["new", "未播放", false, null], ["current", "播放中", true, "20.8%"], ["new", "未播放", false, null]]);
  await p.evaluate(() => { const pb = YqkPreview.app.getState().playback; YqkPreview.mock.hostEvent("playback.updated", { ...pb, pos: 430 }); });
  assert.equal((await rows())[1][3], "50%", "每秒只挪这一条线");
  await choose("home-resume");
  await p.waitForSelector("#yqk-resume");
  assert.deepEqual((await rows()).map(r => r[3]), [null, "20.8%", null]);
  // 续播片名折成两行，不再只露半截
  await p.evaluate(() => { const st = YqkPreview.app.getState(); st.history[0].title = "【4K60帧】星际穿越隐藏细节逐帧拉片：黑洞、五维空间与库珀站到底怎么来的"; YqkPreview.mock.hostEvent("history.updated", { enabled: true, items: st.history }); });
  const title = await p.locator("#yqk-resume .yqk-hero-title").evaluate(el => ({ lines: Math.round(el.clientHeight / parseFloat(getComputedStyle(el).lineHeight)), wide: el.clientWidth, tip: el.title.length }));
  assert.deepEqual([title.lines, title.wide >= 290, title.tip > 30], [2, true, true], JSON.stringify(title));
});

check("小面板上下两截左右对齐，收放按钮不压字，窄窗里「选片」不折行", async (p, act, choose) => {
  await p.setViewportSize({ width: 360, height: 700 });
  await choose("room");
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation", { role: "panel", docked: "right", wide: true, player_visible: true, panel_visible: true, seam: 16 }));
  await p.waitForSelector(".role-panel #yqk-chat-input");
  const at = await p.evaluate(() => {
    const x = document.querySelector("#yqk-shell").getBoundingClientRect().left, left = s => Math.round(document.querySelector(s).getBoundingClientRect().left - x);
    return { ear: document.querySelector("#yqk-dock-ear").offsetWidth, list: left(".yqk-list-head"), room: left(".yqk-room-title"), people: left(".yqk-member-list"), chat: left("#yqk-chat-input") };
  });
  assert.deepEqual([at.room, at.people, at.chat], [at.list, at.list, at.list]);
  assert(at.list > at.ear, JSON.stringify(at));
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation", { role: "combined", docked: "none", wide: false }));
  await p.setViewportSize({ width: 560, height: 420 });
  await act("go-player").catch(() => {});
  const logo = p.locator(".yqk-logo span").first();
  assert(await logo.evaluate(el => el.getBoundingClientRect().height < 26));
});

check("浅色主题分出三层：卡片最亮，底色居中，侧栏往主色里沉，不发灰", async (p, act, choose) => {
  await choose("room");
  await p.evaluate(() => YqkPreview.app.setTheme("light"));
  for (const theme of [{ hue: 145, vivid: 0.6, base: 130, wash: 0.55 }, { hue: 0, vivid: 0.7, base: 10, wash: 0.5 }, THEME]) {
    await p.evaluate(theme => YqkPreview.mock.hostEvent("appearance.updated", { seekbar: null, wavebar: null, theme }), theme);
    const [side, bg, card] = await p.evaluate(() => ["side", "bar", "card"].map(name => {
      const probe = document.createElement("i"), c = document.createElement("canvas").getContext("2d");
      probe.style.color = "var(--yqk-surface-" + name + ")";
      document.querySelector("#yqk-shell").append(probe);
      c.fillStyle = getComputedStyle(probe).color;
      c.fillRect(0, 0, 1, 1);
      probe.remove();
      const [r, g, b] = c.getImageData(0, 0, 1, 1).data;
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    }));
    assert(card - bg >= 3 && bg - side >= 4, JSON.stringify([theme.hue, side, bg, card]));
  }
});

// ---------------------------------------------------------------- 快捷键速查
check("快进步长同步方向键、个人回看、播控数字与正在查看的快捷键卡", async (p, act, choose) => {
  await choose("solo");
  await p.waitForFunction(() => YqkPreview.app.getState().prefs.ready);
  await p.evaluate(() => {
    const mock = YqkPreview.mock, request = mock.request.bind(mock);
    window.seeks = [];
    mock.request = (type, payload) => {
      if (type === "control.seek") seeks.push(payload);
      return request(type, payload);
    };
  });
  await act("drawer-settings");
  const selected = () => p.locator("[data-act=pref-step].on").textContent();
  assert.equal(await selected(), "5 秒");
  assert.deepEqual(await p.locator("[data-act=pref-step]").allTextContents(), ["3 秒", "5 秒", "10 秒", "15 秒"]);
  for (const seconds of [3, 10, 15]) {
    await p.locator('[data-act=pref-step][data-value="' + seconds + '"]').click();
    assert.equal(await selected(), seconds + " 秒");
    for (const [id, dir] of [["back10", "后退"], ["fwd10", "前进"]]) {
      const btn = p.locator("#yqk-btn-" + id);
      assert.equal(await btn.locator("svg text").textContent(), String(seconds));
      assert.equal(await btn.getAttribute("aria-label"), dir + " " + seconds + " 秒");
      assert.ok((await btn.getAttribute("title")).includes(dir + " " + seconds + " 秒"));
    }
  }
  await p.locator('[data-act=pref-end][data-value=compact]').click();
  assert.equal(await selected(), "15 秒");
  await act("drawer-keys");
  assert.match(await p.innerText("#yqk-drawer .key-sheet"), /退、进 15 秒/);
  assert.match(await p.innerText("#yqk-drawer .key-sheet"), /聚焦进度条，跳到前后足迹/);
  await p.keyboard.press("Escape");
  await p.keyboard.press("ArrowLeft");
  await p.keyboard.press("ArrowRight");
  await p.keyboard.press("Shift+ArrowLeft");
  await p.keyboard.press("Shift+ArrowRight");
  await p.locator("#yqk-seek").press("Shift+ArrowLeft");
  await p.locator("#yqk-btn-back10").click();
  await p.locator("#yqk-btn-fwd10").click();
  assert.deepEqual(await p.evaluate(() => seeks.map(s => [s.pos, s.mode, s.scope || ""])), [
    [-15, "relative", ""], [15, "relative", ""], [-15, "relative", "personal"],
    [15, "relative", "personal"], [-15, "relative", "personal"], [-15, "relative", ""], [15, "relative", ""],
  ]);
  await p.keyboard.press("?");
  const sheet = p.locator("#yqk-tools .key-sheet");
  assert.match(await sheet.innerText(), /退、进 15 秒/);
  await p.evaluate(() => YqkPreview.mock.request("desktop.preferences", { seek_step: 10 }));
  assert.match(await sheet.innerText(), /退、进 10 秒/);
  await p.evaluate(() => YqkPreview.mock.hostEvent("preferences.updated", { seek_step: 8, rewind_seen: true }));
  assert.match(await sheet.innerText(), /退、进 10 秒/);
});

check("重看私看提示只重置已读标记，保留步长并在窄面板里完整显示", async (p, act, choose) => {
  await choose("solo");
  await p.setViewportSize({ width: 300, height: 640 });
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation", { role: "panel", docked: "right", player_visible: true, panel_visible: true }));
  await act("drawer-settings");
  const reset = p.locator("[data-act=pref-rewind-reset]");
  assert.equal(await reset.count(), 0);
  await p.evaluate(() => YqkPreview.mock.request("desktop.preferences", { seek_step: 10, rewind_seen: true }));
  await reset.waitFor();
  assert.ok(await p.locator("#yqk-drawer").evaluate(el => el.scrollWidth <= el.clientWidth));
  await reset.click();
  await reset.waitFor({state: "detached"});
  assert.deepEqual(await p.evaluate(() => YqkPreview.mock.request("desktop.preferences", {})), { seek_step: 10, rewind_seen: false, foley_enabled: true, foley_volume: 35 });
});

check("放映窗按 ? 弹出速查卡，点画面、再按一次或 Esc 都能收起，打字时不弹", async (p, act, choose) => {
  await choose("room");
  const card = p.locator("#yqk-tools.is-keys");
  await p.keyboard.press("?");
  await card.waitFor();
  const at = await p.evaluate(() => {
    const r = s => document.querySelector(s).getBoundingClientRect(), a = r("#yqk-tools"), b = r("#yqk-stage");
    return { mid: Math.abs(a.left + a.right - b.left - b.right) / 2, inside: a.top >= b.top && a.bottom <= b.bottom, fits: document.querySelector("#yqk-tools").scrollWidth <= document.querySelector("#yqk-tools").clientWidth,
      columns: new Set([...document.querySelectorAll(".key-sheet > div")].map(el => Math.round(el.getBoundingClientRect().left))).size };
  });
  assert.deepEqual([at.mid <= 1, at.inside, at.fits, at.columns], [true, true, true, 2], JSON.stringify(at));
  // 窗口小一点也不超出画面、不压播控栏，每行按键都排得下
  await p.setViewportSize({ width: 960, height: 600 });
  await p.waitForFunction(() => {
    const r = s => document.querySelector(s).getBoundingClientRect(), a = r("#yqk-tools"), b = r("#yqk-stage");
    return a.left >= b.left + 11 && a.right <= b.right - 11 && a.top >= b.top + 11 && a.bottom <= r("#yqk-deck").top - 11;
  });
  assert.deepEqual(await p.evaluate(() => [...document.querySelectorAll(".key-group dt")].filter(dt => dt.offsetHeight > 24).map(dt => dt.textContent)), []);
  await p.keyboard.press("?");
  assert.equal(await card.count(), 0);
  await p.keyboard.press("?");
  await p.keyboard.press("Escape");
  assert.equal(await card.count(), 0);
  await p.keyboard.press("?");
  // 点画面只收起卡片，不会顺手暂停
  const paused = await p.evaluate(() => { YqkPreview.mock.hostEvent("window.gesture", { kind: "tap", x: .1, y: .9 }); return YqkPreview.app.getState().playback.paused; });
  assert.deepEqual([await card.count(), paused], [0, false]);
  await p.focus("#yqk-chat-input");
  await p.keyboard.press("?");
  assert.deepEqual([await card.count(), await p.inputValue("#yqk-chat-input")], [0, "?"]);
});

check("面板里从偏好设置打开速查，从头显示，不出横向滚动条，放映厅停用时不列它的键", async (p, act, choose) => {
  await choose("solo");
  await p.setViewportSize({ width: 360, height: 640 });
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation", { role: "panel", docked: "right", wide: true, player_visible: true, panel_visible: true, seam: 16 }));
  await act("drawer-settings");
  await p.locator('[data-act="drawer-keys"]').click();
  await p.waitForSelector("#yqk-drawer .key-sheet");
  const titles = () => p.locator("#yqk-drawer .key-group h4").allTextContents();
  assert.deepEqual(await titles(), ["播放", "细看", "放映厅", "窗口", "界面"]);
  assert.equal(await p.locator("#yqk-drawer").evaluate(el => el.scrollTop), 0);
  for (const width of [300, 360, 440]) {
    await p.setViewportSize({ width, height: 640 });
    assert(await p.locator("#yqk-drawer").evaluate(el => el.scrollWidth <= el.clientWidth), String(width));
  }
  await p.keyboard.press("?");
  assert.equal(await p.locator("#yqk-drawer").isVisible(), false);
  await p.evaluate(() => { YqkPreview.app.getState().plugins.find(m => m.plugin_id === "hall").enabled = false; });
  await p.keyboard.press("?");
  assert.deepEqual(await titles(), ["播放", "细看", "窗口", "界面"]);
});

check("面板开着整页时收放按钮缩成细把手，指过去照样能点，下拉框跟着主题走", async (p, act, choose) => {
  await choose("solo");
  await p.setViewportSize({ width: 360, height: 640 });
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation", { role: "panel", docked: "right", wide: true, player_visible: true, panel_visible: true, seam: 16 }));
  const ear = p.locator("#yqk-dock-ear"), look = () => ear.evaluate(el => [el.offsetWidth, getComputedStyle(el).backgroundColor, getComputedStyle(el, "::before").width]);
  assert.notEqual((await look())[1], "rgba(0, 0, 0, 0)");
  await act("drawer-library");
  await p.mouse.move(200, 600);
  await settled(p);
  assert.deepEqual(await look(), [16, "rgba(0, 0, 0, 0)", "4px"], "点得到的地方没变小");
  await ear.hover();
  await settled(p);
  assert.notEqual((await look())[1], "rgba(0, 0, 0, 0)");
  await p.mouse.move(200, 600);
  // 展开的列表归下拉框自己管，Esc 只收起它
  const sort = p.locator('#yqk-drawer select[name="sort"]');
  assert.equal(await sort.evaluate(el => getComputedStyle(el).appearance), "base-select");
  await sort.click();
  assert.equal(await p.evaluate(() => !!document.querySelector("select:open")), true);
  await p.keyboard.press("Escape");
  assert.deepEqual(await p.evaluate(() => [!!document.querySelector("select:open"), !!document.querySelector(".yqk-library")]), [false, true]);
  // 放映窗上面压着原生画面，网页画的列表会被盖住，那里用系统自带的
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation", { role: "player", docked: "right", wide: true, fullscreen: true, player_visible: true, panel_visible: true }));
  assert.notEqual(await p.evaluate(() => { const el = document.createElement("select"); document.querySelector("#yqk-shell").append(el); const a = getComputedStyle(el).appearance; el.remove(); return a; }), "base-select");
});

// ---------------------------------------------------------------- 音效、字幕和睡前定时
const PRESETS = ["quiet", "cinema", "captions", "large-text"].map(name =>
  JSON.parse(fs.readFileSync(path.resolve(__dirname, "../market/packages/yiqikan." + name + "/1.0.0.yqk.json"), "utf8")));

check("音效和字幕各占一组，没装的也画出差别，点选不动真声音，滑条按类型限范围", async (p, act, choose) => {
  await choose("solo");
  const [quiet, cinema, captions, large] = PRESETS;
  await openSkins(p, false, PRESETS);
  const bars = id => p.locator(id ? '[data-market-id="' + id + '"] .mk-eq > i' : '[data-plain="audio"] .mk-eq > i').evaluateAll(all => all.map(el => parseFloat(el.style.height)));
  await p.waitForFunction(id => document.querySelectorAll('[data-market-id="' + id + '"] .mk-eq > i').length, quiet.id);
  const spread = list => Math.max(...list) - Math.min(...list), [raw, soft, deep] = [await bars(), await bars(quiet.id), await bars(cinema.id)];
  assert(spread(soft) < spread(raw) * .6, "深夜轻音把高低压齐");
  assert(deep.slice(0, 3).every((h, i) => h > raw[i]) && deep.slice(-4).every((h, i) => h === raw.slice(-4)[i]), "影院低音只抬左边");
  const cap = id => plugin(p, id).evaluate(el => ["--cap-size", "--cap-back"].map(name => parseFloat(el.style.getPropertyValue(name))));
  const [a, b] = [await cap(captions.id), await cap(large.id)];
  assert(b[0] > a[0] && a[1] === 0 && b[1] === .6, JSON.stringify([a, b]));
  await plugin(p, quiet.id).locator(".mk-pick").click();
  assert.match(await p.innerText(".mk-offer"), /调整本机播放的声音/);
  assert.equal(await p.evaluate(() => market.calls.some(([name]) => ["install", "toggle"].includes(name))), false);
  assert(await p.evaluate(() => market.calls.filter(([name]) => name === "list").every(([, d]) => d.settings === true)));
  assert.equal(await p.evaluate(() => market.calls.filter(([name]) => name === "detail").length), 0, "参数随列表带回，不再逐个问");
  await p.locator('.mk-offer [data-mk="quick"]').click();
  await p.waitForFunction(id => document.querySelector('[data-market-id="' + id + '"]').dataset.state === "on", quiet.id);
  await plugin(p, large.id).locator(".mk-pick").click();
  await p.locator('.mk-offer [data-mk="quick"]').click();
  await p.waitForFunction(id => document.querySelector('[data-market-id="' + id + '"]').dataset.state === "on", large.id);
  assert.equal(await plugin(p, quiet.id).evaluate(el => el.dataset.state), "on", "字幕和音效互不影响");
  // 字幕的字号范围跟弹幕不同；位置直接存百分数，黑底存 0 到 1
  await openPlugin(p, large.id);
  await p.waitForSelector(".mk-screen");
  assert.deepEqual(await p.locator('.mk-values input').evaluateAll(all => all.map(el => [el.name, el.min, el.max, el.value])),
    [["size", "24", "72", "54"], ["outline", "0", "5", "1.8"], ["position", "75", "100", "94"], ["background", "0", "100", "60"]]);
  const drag = (name, value) => p.locator('.mk-values input[name="' + name + '"]').evaluate((el, value) => { el.value = value; el.dispatchEvent(new Event("input", { bubbles: true })); }, value);
  const before = await p.locator(".mk-screen").evaluate(el => el.style.getPropertyValue("--cap-up"));
  await drag("position", 80);
  await drag("background", 30);
  assert(parseFloat(await p.locator(".mk-screen").evaluate(el => el.style.getPropertyValue("--cap-up"))) > parseFloat(before), "往小调就往上走");
  await p.click('[data-mk="save"]');
  await p.waitForFunction(() => saved.length === 1);
  assert.deepEqual(await p.evaluate(() => saved[0]), { size: 54, outline: 1.8, position: 80, background: .3 });
});

check("外观页上面的小标签点一下跳到那一组，翻到哪组哪个亮", async (p, act, choose) => {
  await p.emulateMedia({ reducedMotion: "reduce" });
  await choose("solo");
  await openSkins(p, false, [...SKINS, ...PRESETS]);
  await p.setViewportSize({ width: 360, height: 640 });
  const now = () => p.locator('.mk-jump [aria-current="true"]').allTextContents();
  assert.deepEqual([await p.locator(".mk-jump button").allTextContents(), await now()], [["主题", "进度条", "画面", "字幕", "弹幕", "音效"], ["主题"]]);
  await p.locator('.mk-jump [data-slot="subtitle"]').click();
  await p.waitForFunction(() => document.querySelector('.mk-jump [data-slot="subtitle"]').getAttribute("aria-current") === "true");
  const gap = await p.evaluate(() => document.querySelector('[data-shelf="subtitle"] h4').getBoundingClientRect().top - document.querySelector(".mk-jump").getBoundingClientRect().bottom);
  assert(gap >= 0 && gap < 30, "标题刚好露在标签下面 " + gap);
  // 弹幕靠底，翻不到顶上，点了它亮的还是它；自己再往下翻才换成最后一组
  await p.locator('.mk-jump [data-slot="danmaku"]').click();
  await p.waitForTimeout(80);
  assert.deepEqual(await now(), ["弹幕"]);
  await p.locator(".mk-content").hover();
  await p.mouse.wheel(0, 2000);
  await p.waitForFunction(() => document.querySelector('.mk-jump [data-slot="audio"]').getAttribute("aria-current") === "true");
  await p.mouse.wheel(0, -4000);
  await p.waitForFunction(() => document.querySelector('.mk-jump [data-slot="theme"]').getAttribute("aria-current") === "true");
  // 键盘按下去，焦点跟着进那一组
  await p.locator('.mk-jump [data-slot="theme"]').focus();
  await p.keyboard.press("Tab");
  await p.keyboard.press("Enter");
  assert.equal(await p.evaluate(() => document.activeElement.closest("[data-shelf]")?.dataset.shelf), "seekbar");
  // 别的分类和搜索里没有这排，窗口太矮也让给内容
  for (const other of ["avatars", "features"]) {
    await p.locator(`.mk-nav [data-tab="${other}"]`).click();
    assert.equal(await p.locator(".mk-jump").isVisible(), false);
  }
  await p.locator('.mk-nav [data-tab="appearance"]').click();
  await p.locator(".mk-jump").waitFor({ state: "visible" });
  await p.setViewportSize({ width: 360, height: 360 });
  assert.equal(await p.locator(".mk-jump").isVisible(), false);
});

check("外部播放器用不上的预设写明换回 mpv 才生效，不替人停用，主题照常", async (p, act, choose) => {
  await choose("solo");
  await p.evaluate(() => YqkPreview.mock.setEngine("vlc"));
  await openSkins(p, true, [...PRESETS, ...SKINS]);
  const notes = p.locator(".mk-dependency");
  await notes.first().waitFor();
  assert.deepEqual([...new Set(await notes.allTextContents())], ["现在用的是 VLC，这套换回 mpv 后才生效。"]);
  assert.equal(await notes.count(), 3, "音效、字幕和进度条");
  assert.equal(await p.locator('.mk-shelf[aria-label="主题"] .mk-dependency').count(), 0);
  assert.equal(await p.evaluate(() => market.calls.some(([name]) => ["install", "toggle", "remove"].includes(name))), false);
  assert.equal(await p.locator(".mk-card[data-state=on][data-market-id]").count(), 3, "仍是启用着的");
});

check("画面预设自成一组，四条滑杆各到 ±30，写明只改自己这边，外部播放器要换回 mpv", async (p, act, choose) => {
  const VIDEO = ["low-light", "vivid", "film"].map(name => JSON.parse(fs.readFileSync(path.resolve(__dirname, "../market/packages/yiqikan." + name + "/1.0.0.yqk.json"), "utf8")));
  await choose("solo");
  await openSkins(p, false, VIDEO);
  const shelf = p.locator('.mk-shelf[aria-label="画面"]'), [night, vivid] = VIDEO, look = id => plugin(p, id).evaluate(el => el.style.getPropertyValue("--tone"));
  assert.deepEqual([await shelf.locator("small").first().innerText(), await shelf.locator(".mk-pick").first().innerText()], ["原画", "原画"]);
  await p.waitForFunction(id => document.querySelector('[data-market-id="' + id + '"]').style.getPropertyValue("--tone"), vivid.id);
  assert.notEqual(await look(night.id), await look(vivid.id), "每张卡照着自己的参数画");
  await plugin(p, vivid.id).locator(".mk-pick").click();
  assert.match(await p.innerText(".mk-offer"), /调整本机播放的画面颜色/);
  await p.locator('.mk-offer [data-mk="quick"]').click();
  await p.waitForFunction(id => document.querySelector('[data-market-id="' + id + '"]').dataset.state === "on", vivid.id);
  await openPlugin(p, vivid.id);
  await p.waitForSelector(".mk-tones");
  assert.deepEqual((await p.locator(".mk-values input").evaluateAll(all => all.map(el => [el.name, el.min, el.max]))).sort(), [["brightness", "-30", "30"], ["contrast", "-30", "30"], ["gamma", "-30", "30"], ["saturation", "-30", "30"]]);
  assert.match(await p.innerText(".mk-tint-note"), /只改这台电脑的画面，朋友看到的不变/);
  const now = () => p.locator(".mk-tone.is-new").evaluate(el => el.style.getPropertyValue("--tone")), before = await now();
  await p.locator('.mk-values input[name="saturation"]').evaluate(el => { el.value = -30; el.dispatchEvent(new Event("input", { bubbles: true })); });
  assert.notEqual(await now(), before);
  await p.click('[data-mk="save"]');
  await p.waitForFunction(() => saved.length === 1);
  const last = await p.evaluate(() => saved[0]);
  assert.deepEqual([Object.keys(last).sort(), last.saturation], [["brightness", "contrast", "gamma", "saturation"], -30], "四项一起交");
});

check("旧后端不认识音效和字幕时，外观页照常显示其余三组", async (p, act, choose) => {
  await choose("solo");
  await p.evaluate(() => { window.oldBackend = true; });
  await openSkins(p, false);
  await p.evaluate(() => {
    const { mock } = YqkPreview, ask = mock.request;
    mock.request = (type, d) => type === "market.list" && ["audio", "subtitle", "video"].includes(d.category) ? Promise.reject({ code: "BAD_REQUEST", message: "插件请求无效" }) : ask(type, d);
  });
  await p.click('[data-tab="features"]');
  await p.click('[data-tab="appearance"]');
  await p.waitForFunction(() => document.querySelectorAll(".mk-shelf h4").length === 3);
  assert.deepEqual(await p.locator(".mk-shelf h4").allTextContents(), ["主题", "进度条", "弹幕"]);
});

const bedtime = async (p, choose, preset = "solo") => {
  // 演示数据的走秒在打开页面时就定下了，先换成假时钟再重开一次
  await p.clock.install();
  await p.reload();
  await p.waitForSelector("#yqk-chat-input");
  await choose(preset);
  await p.evaluate(() => {
    const { mock } = YqkPreview, ask = mock.request;
    window.asked = [];
    mock.request = (type, d) => { if (type.startsWith("sleep.")) asked.push([type.slice(6), d]); return ask.call(mock, type, d); };
  });
};

check("睡前定时：一点就开始，按钮写着还剩多久，能加时、取消，到点只暂停一次", async (p, act, choose) => {
  await bedtime(p, choose, "room");
  const box = p.locator("#yqk-tools .sleep-box"), bed = p.locator("#yqk-btn-sleep");
  await bed.click();
  assert.match(await box.innerText(), /只暂停我自己，朋友继续看/);
  await p.click('[data-sleep="fade"]');
  await p.click('[data-sleep="1800"]');
  await p.waitForSelector(".sleep-now");
  assert.deepEqual(await p.evaluate(() => asked), [["set", { mode: "countdown", seconds: 1800, fade_seconds: 0, rev: 0 }]]);
  await p.clock.runFor(61000);
  assert.deepEqual([await p.innerText(".sleep-now strong"), (await bed.innerText()).trim()], ["28:59", "29 分"]);
  // 鼠标点完，空格照旧是暂停，不会又点一次定时
  const paused = () => p.evaluate(() => YqkPreview.app.getState().playback.paused), was = await paused();
  await p.keyboard.press("Space");
  await p.waitForFunction(was => YqkPreview.app.getState().playback.paused !== was, was);
  await p.keyboard.press("Space");
  await p.waitForFunction(was => YqkPreview.app.getState().playback.paused === was, was);
  assert.equal((await p.evaluate(() => asked)).length, 1);
  await p.click('[data-sleep="more"]');
  await p.waitForFunction(() => /^4\d:/.test(document.querySelector(".sleep-now strong").textContent));
  await p.click('[data-sleep="cancel"]');
  await p.waitForSelector(".sleep-picks");
  assert.equal((await bed.innerText()).trim(), "");
  await p.fill(".sleep-own input", "1");
  // 键盘拨开关，焦点留在开关上
  await p.press(".sleep-own input", "Tab");
  await p.keyboard.press("Tab");
  await p.keyboard.press("Space");
  assert.deepEqual(await p.evaluate(() => [document.activeElement.dataset.sleep, document.activeElement.getAttribute("aria-pressed")]), ["fade", "true"]);
  await p.press(".sleep-own input", "Enter");
  await p.waitForSelector(".sleep-now");
  await p.clock.runFor(47000);
  assert.match(await p.innerText(".sleep-now"), /慢慢变轻/, JSON.stringify(await p.evaluate(() => YqkPreview.app.getState().sleep)));
  await p.clock.runFor(16000);
  assert.deepEqual(await p.evaluate(() => [YqkPreview.app.getState().playback.paused, asked.length, !!document.querySelector(".sleep-picks")]), [true, 4, true], "到点由后端暂停，界面不多发指令");
  assert.equal(await p.inputValue(".sleep-own input"), "1", "记住上次自定的分钟数");
});

check("睡前定时：直播没有本集，另一扇窗先改过时换成最新状态、不替人重发，旧后端不显示", async (p, act, choose) => {
  await bedtime(p, choose);
  const box = p.locator("#yqk-tools .sleep-box");
  await p.click("#yqk-btn-sleep");
  assert.equal(await box.locator('[data-sleep="episode"]').count(), 1);
  await p.evaluate(() => {
    const { mock } = YqkPreview, ask = mock.request;
    mock.request = async (type, d) => {
      if (type !== "sleep.set" || window.raced) return ask(type, d);
      window.raced = true;
      await ask("sleep.set", { mode: "countdown", seconds: 600, fade_seconds: 0, rev: d.rev });      // 另一扇窗抢先
      return ask(type, d);
    };
  });
  await p.click('[data-sleep="episode"]');
  await p.waitForSelector(".sleep-hint:not([hidden])");
  assert.match(await box.innerText(), /另一扇窗刚改过定时/);
  assert.match(await p.innerText(".sleep-now strong"), /^(10:00|9:5\d)$/);
  await p.click('[data-sleep="cancel"]');
  await p.waitForSelector(".sleep-picks");
  await p.click('[data-sleep="episode"]');
  await p.waitForFunction(() => /播完本集就停/.test(document.querySelector(".sleep-now")?.textContent));
  assert.match(await p.innerText("#yqk-btn-sleep"), /本集后/);
  await p.click('[data-sleep="cancel"]');
  await p.evaluate(() => YqkPreview.mock.hostEvent("playback.updated", { ...YqkPreview.app.getState().playback, live: true, dur: null }));
  await p.waitForFunction(() => document.querySelector(".sleep-picks") && !document.querySelector('[data-sleep="episode"]'));
  await p.evaluate(() => { YqkPreview.app.getState().sleep = null; YqkPreview.mock.hostEvent("playback.updated", { ...YqkPreview.app.getState().playback, volume: 44 }); });
  assert.deepEqual([await p.locator("#yqk-btn-sleep").isVisible(), await p.locator("#yqk-tools").isVisible()], [false, false]);
});

check("面板上也看得到定时，点一下取消，窄窗里播控栏不裁切", async (p, act, choose) => {
  await bedtime(p, choose, "room");
  await p.evaluate(() => YqkPreview.mock.request("sleep.set", { mode: "countdown", seconds: 900, fade_seconds: 15, rev: 0 }));
  for (const width of [1280, 900, 749, 704, 620, 560, 500]) {
    await p.setViewportSize({ width, height: 520 });
    await settled(p);
    const fits = await p.evaluate(() => { const t = document.querySelector(".yqk-transport"), b = t.getBoundingClientRect(); return [...t.querySelectorAll("button,.yqk-stamp")].filter(el => el.offsetWidth).every(el => { const r = el.getBoundingClientRect(); return r.left >= b.left - 1 && r.right <= b.right + 1; }) && t.scrollWidth <= t.clientWidth; });
    assert(fits, "宽 " + width);
  }
  await p.setViewportSize({ width: 360, height: 700 });
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation", { role: "panel", docked: "right", wide: true, player_visible: true, panel_visible: true, seam: 16 }));
  const chip = p.locator(".yqk-sleep-chip");
  assert.equal((await chip.innerText()).trim(), "15 分");
  assert(await p.locator(".yqk-mini-bar").evaluate(el => el.scrollWidth <= el.clientWidth));
  await chip.click();
  await p.waitForFunction(() => document.querySelector(".yqk-sleep-chip").hidden);
  assert.equal(await p.evaluate(() => YqkPreview.app.getState().sleep.active), false);
});

// ---------------------------------------------------------------- 音轨、字幕时间和书签
// 暂停着看，时间不会自己走。stub 里放了哪个请求就由它回答，asked 记下发过什么
const watching = async (p, choose, preset = "solo") => {
  await choose(preset);
  await p.evaluate(async () => {
    const { mock, app } = YqkPreview, ask = mock.request;
    window.asked = [];
    window.stub = {};
    window.now = () => app.getState().playback;
    window.film = more => mock.hostEvent("playback.updated", { ...now(), ...more });
    window.sent = kind => asked.filter(([type]) => type.startsWith(kind));
    window.click = sel => document.querySelector(sel).click();
    await mock.request("control.pause", {});
    mock.request = async (type, d) => { asked.push([type, d]); return stub[type] ? stub[type](d) : ask.call(mock, type, d); };
  });
  if (preset !== "missing") await p.waitForSelector("#yqk-btn-marks:not([hidden])");
};
const plant = (p, list) => p.evaluate(async list => {
  for (const [pos, note = "", highlight = false] of list) await YqkPreview.mock.request("bookmark.add", { entry: now().entry, pos, note, highlight });
  asked.length = 0;
}, list);
const markRows = p => p.locator(".mark-go").evaluateAll(all => all.map(el => (el.closest(".hot") ? "!" : "") + [...el.children].map(x => x.textContent).join(" ")));
const seekTo = (p, pos) => p.evaluate(pos => YqkPreview.mock.request("control.seek", { pos, mode: "absolute", scope: "personal" }), pos);

check("音轨有两条以上才露面，打开这组菜单才查，认得出语言，没标的写序号，换不成就重新读", async (p, act, choose) => {
  await watching(p, choose, "room");
  const tab = p.locator('#yqk-tools [data-action="audio"]'), names = p.locator("#audio-list button > span");
  const reply = list => p.evaluate(list => {
    const page = id => ({ entry: now().entry, tracks: list.map(([language, codec], i) => ({ id: i + 3, selected: i + 3 === id, language, codec })) });
    stub["control.audio_tracks"] = () => page(3);
    stub["control.audio_track"] = d => page(d.id);
  }, list);
  await p.evaluate(() => { film({ volume: 30 }); film({ volume: 60 }); });
  assert.deepEqual(await p.evaluate(() => sent("control.audio")), [], "没打开菜单时不查");
  await reply([["jpn", "flac"]]);
  await p.click("#yqk-btn-sub");
  await p.waitForFunction(() => sent("control.audio").length === 1);
  await settled(p);
  assert.equal(await tab.isVisible(), false);
  await p.click('#yqk-tools [data-action="close"]');
  await reply([["jpn", "flac"], ["chi", "aac"], ["zh-Hant-TW", "aac"], ["chs", "ac3"], ["", ""], ["en_US", "opus"], ["zho", "dts"], ["x-?", ""]]);
  await p.click("#yqk-btn-sub");
  await tab.click();
  assert.deepEqual(await names.allTextContents(), ["日语", "中文", "繁体中文", "简体中文", "音轨 5", "英语（美国）", "中文 2", "x-?"]);
  assert.match(await p.innerText("#audio-list"), /只换自己这边的声音，换片后恢复默认/);
  await p.click('#audio-list [data-voice="4"]');
  await p.waitForFunction(() => document.querySelector('#audio-list [aria-pressed="true"]').dataset.voice === "4");
  assert.deepEqual(await p.evaluate(() => sent("control.audio_track").filter(([t]) => t === "control.audio_track").map(([, d]) => [d.id, d.entry === now().entry])), [[4, true]]);
  assert.match(await p.innerText("#yqk-meter"), /音轨 · 中文/);
  // 已经选中的再点不发；换失败时说明原因并重新读
  await p.click('#audio-list [data-voice="4"]');
  await p.evaluate(() => { asked.length = 0; stub["control.audio_track"] = () => { throw { code: "AUDIO_FAILED", message: "这条音轨没有切换成功" }; }; });
  await p.click('#audio-list [data-voice="5"]');
  await p.waitForFunction(() => document.querySelector("#yqk-notices,.yqk-toast-bar")?.innerText.includes("没有切换成功") || /没有切换成功/.test(document.body.innerText));
  await p.waitForFunction(() => sent("control.audio").map(([t]) => t).join() === "control.audio_track,control.audio_tracks");
  // 换片后菜单收起；旧版后端不认识这个请求，悄悄不显示
  await p.evaluate(() => { stub["control.audio_tracks"] = () => { throw { code: "BAD_REQUEST", message: "不认识的请求：control.audio_tracks" }; }; film({ entry: now().entry + 90 }); });
  await p.waitForFunction(() => document.querySelector("#yqk-tools").hidden);
  await p.evaluate(() => { asked.length = 0; });
  await p.click("#yqk-btn-sub");
  await p.waitForFunction(() => sent("control.audio").length === 1);
  await settled(p);
  assert.equal(await tab.isVisible(), false);
  assert(!/不认识的请求/.test(await p.innerText("body")));
});

check("外挂轨道在选轨行显示本机文件名，文件名不进切轨请求和画面提示，路径和隐藏字段回退原标签", async (p, act, choose) => {
  await watching(p, choose, "room");
  const filename = "短片 & 访谈 " + "全本".repeat(65) + ".繁中.srt";
  await p.evaluate(name => {
    stub["control.subtitles"] = () => ({ entry: now().entry, visible: true, tracks: [
      { id: 7, selected: true, external: true, codec: "subrip", local_title: name },
      { id: 8, external: true, codec: "ass", local_title: "../私有目录/越界.ass" },
      { id: 9, language: "jp", external: true },
    ] });
    const audio = id => ({ entry: now().entry, tracks: [
      { id: 11, selected: id === 11, language: "en", local_title: "C:\\私有目录\\越界.wav" },
      { id: 12, selected: id === 12, language: "chi", local_title: "原声 & 访谈.wav" },
      { id: 13, selected: id === 13, language: "chi", local_title: "原声 & 访谈.wav" },
    ] });
    stub["control.audio_tracks"] = () => audio(11);
    stub["control.audio_track"] = d => audio(d.id);
  }, filename);
  await p.locator("body").press("j");
  const sub = p.locator('#subtitle-list [data-track="7"]');
  await sub.waitFor();
  assert.equal(await sub.textContent(), "7 · " + filename);
  assert((await sub.getAttribute("title")).includes(filename));
  assert(await sub.evaluate(b => b.scrollWidth <= b.clientWidth && b.offsetHeight < 50));
  assert.equal(await p.locator('[data-track="8"]').textContent(), "8 · ASS · 外接");
  assert.equal(await p.locator('[data-track="9"]').textContent(), "9 · 日语 · 外接");
  await p.click('#yqk-tools [data-action="audio"]');
  assert.deepEqual(await p.locator("#audio-list button > span").allTextContents(), ["英语", "原声 & 访谈.wav", "原声 & 访谈.wav (2)"]);
  assert(!/越界|私有目录/.test(await p.innerHTML("#yqk-tools")));
  await p.click('#audio-list [data-voice="12"]');
  await p.waitForSelector('#audio-list [data-voice="12"][aria-pressed=true]');
  assert.match(await p.innerText("#audio-list"), /仅这次加载/);
  assert.deepEqual(await p.evaluate(() => sent("control.audio_track").filter(([t]) => t === "control.audio_track").map(([, d]) => ({ ...d, entry: d.entry === now().entry }))), [{ id: 12, entry: true }]);
  assert.equal(await p.innerText("#yqk-meter"), "音轨 · 中文");
  await p.click('#yqk-tools [data-action="close"]');
  await p.evaluate(() => {
    stub["control.audio_tracks"] = () => ({ entry: now().entry, tracks: [{ id: 1, selected: true, local_title: "唯一配音.wav" }] });
  });
  await p.locator("body").press("j");
  await p.click('#yqk-tools [data-action="audio"]');
  assert.equal(await p.locator("#audio-list button > span").textContent(), "唯一配音.wav");
});

check("字幕时间连着按每一下都算，写清早晚，归零和到头后不再发，不能调时整块不出现", async (p, act, choose) => {
  await watching(p, choose);
  await p.locator("body").press("j");
  const key = n => '#subtitle-list [data-shift="' + n + '"]', steps = () => p.evaluate(() => asked.filter(([t]) => t === "control.subtitle").map(([, d]) => { const { entry, ...rest } = d; return rest; }));
  const says = text => p.waitForFunction(text => document.querySelector("#subtitle-list output")?.textContent === text, text);
  await says("0 秒");
  assert.match(await p.innerText("#subtitle-list"), /不影响弹幕/);
  assert.deepEqual(await p.locator("#subtitle-list [data-shift]").evaluateAll(all => all.map(el => el.textContent)), ["归零", "−0.5", "−0.1", "+0.1", "+0.5"]);
  await p.evaluate(sel => click(sel), key(0));          // 本来就是 0，点了也不发
  await p.evaluate(() => { for (const n of [.5, .5, -.1]) click('#subtitle-list [data-shift="' + n + '"]'); });
  await says("晚 0.9 秒");
  assert.deepEqual(await steps(), [{ step: .5 }, { step: .5 }, { step: -.1 }]);
  // 键盘接着按，焦点不掉
  await p.focus(key(-.5));
  for (const text of ["晚 0.4 秒", "早 0.1 秒"]) { await p.keyboard.press("Enter"); await says(text); }
  assert.equal(await p.evaluate(() => document.activeElement.dataset.shift), "-0.5");
  await p.click(key(0));
  await says("0 秒");
  assert.deepEqual((await steps()).at(-1), { reset: true });
  // 到头了那一边不再发
  await p.evaluate(() => { asked.length = 0; const ask = YqkPreview.mock.request; return ask("control.subtitle", { entry: now().entry, delay: 29.8 }); });
  await p.click(key(.1));
  await says("晚 29.9 秒");
  assert.deepEqual(await p.locator("#subtitle-list [data-shift]").evaluateAll(all => all.map(el => el.getAttribute("aria-disabled"))), ["false", "false", "false", "false", "true"]);
  const before = (await steps()).length;
  await p.evaluate(sel => click(sel), key(.5));
  assert.equal((await steps()).length, before);
  // 后端说没有字幕了，提示并重新读
  await p.evaluate(() => { asked.length = 0; stub["control.subtitle"] = () => { throw { code: "NO_SUBTITLE", message: "当前没有选中的字幕" }; }; const old = now().entry; stub["control.subtitles"] = () => ({ entry: old, visible: true, can_delay: false, delay: 0, tracks: [{ id: 1, selected: true, secondary: false, language: "chi", codec: "ass", external: false }] }); });
  await p.click(key(-.1));
  await p.waitForFunction(() => /当前没有选中的字幕/.test(document.body.innerText) && !document.querySelector("#subtitle-list [data-shift]"));
  assert.match(await p.innerText("#subtitle-list"), /显示字幕/, "其余的还在");
});

check("书签：一点就插，开始写备注就停在那一刻，按时间排，能标高能、改备注、删了能撤销", async (p, act, choose) => {
  await watching(p, choose);
  await seekTo(p, 180);
  await p.click("#yqk-btn-marks");
  const box = p.locator("#yqk-tools .marks-box"), go = p.locator(".mark-form .primary"), list = kind => p.evaluate(kind => sent("bookmark." + kind).map(([, d]) => { const { entry, ...rest } = d; return rest; }), kind);
  assert.match(await box.innerText(), /看片时按 B 更快/);
  assert.equal(await go.innerText(), "在 03:00 插眼");
  await go.click();
  await p.waitForSelector(".mark-row");
  assert.deepEqual(await markRows(p), ["03:00 书签"]);
  assert.deepEqual(await list("add"), [{ note: "", highlight: false }], "不写时刻，由后端现取");
  // 鼠标点完，空格还是暂停
  const paused = () => p.evaluate(() => now().paused);
  await p.keyboard.press("Space");
  await p.waitForFunction(() => !now().paused);
  await p.keyboard.press("Space");
  await p.waitForFunction(() => now().paused);
  assert.equal(await paused(), true);
  // 写到一半影片走了，还是记开始写的那一刻。输入框里的 b 就是字母
  await seekTo(p, 60);
  await p.click(".mark-note input");
  await p.keyboard.type("big");
  await seekTo(p, 95);
  assert.equal(await go.innerText(), "在 01:00 插眼");
  await p.click('[data-mark-act="hot"]');
  assert.equal(await go.innerText(), "在 01:00 插眼 · 高能");
  assert.equal(await p.evaluate(() => document.activeElement.matches(".mark-note input")), true);
  await p.keyboard.press("Enter");
  await p.waitForFunction(() => document.querySelectorAll(".mark-row").length === 2);
  assert.deepEqual(await markRows(p), ["!01:00 big", "03:00 书签"]);
  assert.deepEqual(await p.locator(".mark-list").evaluate(el => el.scrollHeight - el.clientHeight), 0, "两行不该有滚动条");
  assert.deepEqual((await list("add")).slice(1), [{ note: "big", highlight: true, pos: 60 }]);
  assert.deepEqual([await p.inputValue(".mark-note input"), await go.innerText()], ["", "在 01:35 插眼"]);
  // 改：先加新的再删旧的
  await p.evaluate(() => { asked.length = 0; });
  await p.locator('[data-mark-act="edit"]').nth(1).click();
  assert.equal(await go.innerText(), "保存 03:00 的书签");
  await p.fill(".mark-note input", "  反转来了\u200b\t ");
  await p.keyboard.press("Enter");
  await p.waitForFunction(() => /反转来了/.test(document.querySelector(".mark-list").innerText) && !document.querySelector(".mark-row [aria-current]"));
  await p.waitForFunction(() => document.querySelectorAll(".mark-row").length === 2);
  assert.deepEqual(await markRows(p), ["!01:00 big", "03:00 反转来了"]);
  assert.deepEqual(await p.evaluate(() => sent("bookmark.").map(([t]) => t).filter(t => t !== "bookmark.list")), ["bookmark.add", "bookmark.remove"]);
  assert.deepEqual(await list("add"), [{ pos: 180, note: "反转来了", highlight: false }]);
  // 改到一半不改了
  await p.locator('[data-mark-act="edit"]').first().click();
  await p.click('[data-mark-act="cancel"]');
  assert.deepEqual([await p.inputValue(".mark-note input"), await go.innerText()], ["", "在 01:35 插眼"]);
  // 单击跳转
  await p.locator(".mark-go").nth(1).click();
  await p.waitForFunction(() => Math.abs(now().pos - 180) < .5);
  assert.match(await p.innerText("#yqk-meter"), /跳到 03:00/);
  // 删除，撤销
  await p.locator('[data-mark-act="drop"]').first().click();
  await p.waitForFunction(() => document.querySelectorAll(".mark-row").length === 1);
  await p.locator('[data-act="undo-mark"]').click();
  await p.waitForFunction(() => document.querySelectorAll(".yqk-flags .hot").length === 1);
  await p.click("#yqk-btn-marks");
  await p.waitForFunction(() => document.querySelectorAll(".mark-row").length === 2);
  assert.deepEqual(await markRows(p), ["!01:00 big", "03:00 反转来了"]);
});

check("按 B 直接插眼不打开弹层，同一处不重复，加 Shift 升成高能，锁定和打字时不插", async (p, act, choose) => {
  await watching(p, choose);
  await seekTo(p, 180);
  const adds = () => p.evaluate(() => sent("bookmark.add").length), flags = () => p.locator(".yqk-flags i").evaluateAll(all => all.map(el => el.className.trim()));
  await p.locator("body").press("b");
  await p.waitForFunction(() => document.querySelectorAll(".yqk-flags i").length === 1);
  assert.deepEqual([await p.innerText("#yqk-meter"), await p.locator("#yqk-tools").isVisible(), await flags()], ["已插眼 03:00", false, ["fresh"]]);
  await p.locator("body").press("b");
  await p.waitForFunction(() => /已经插过眼了/.test(document.querySelector("#yqk-meter").innerText));
  assert.equal(await adds(), 1);
  await p.locator("body").press("Shift+B");
  await p.waitForFunction(() => document.querySelectorAll(".yqk-flags .hot").length === 1 && document.querySelectorAll(".yqk-flags i").length === 1);
  assert.match(await p.innerText("#yqk-meter"), /高能 03:00/);
  await p.evaluate(() => document.querySelector("#yqk-chat-input,#yqk-library-search,input")?.focus());
  await p.locator("body").press("l");
  await p.locator("body").press("b");
  assert.equal(await adds(), 2);
  await p.locator("body").press("l");
});

check("进度条上的小旗和滑块停在同一处，不挡点击，指着时写出备注，心跳不重画", async (p, act, choose) => {
  await watching(p, choose);
  const dur = await p.evaluate(() => now().dur);
  await plant(p, [[0], [dur * .3, "主角第一次变身，配乐绝了，一定要跟阿屿再看一遍这一段", true], [dur * .62, "<b>不是标签</b>"], [dur]]);
  await p.waitForFunction(() => document.querySelectorAll(".yqk-flags i").length === 4);
  await settled(p);
  const spots = await p.evaluate(() => {
    const seek = document.querySelector("#yqk-seek"), box = seek.getBoundingClientRect();
    return [...document.querySelectorAll(".yqk-flags i")].map((el, i) => { const r = el.getBoundingClientRect(); const at = [0, .3, .62, 1][i]; return Math.abs(r.left + 1 - (box.left + 5.5 + (box.width - 11) * at)); });
  });
  assert(spots.every(d => d < .6), spots.join());
  const seek = await p.locator("#yqk-seek").boundingBox(), x = k => seek.x + 5.5 + (seek.width - 11) * k, y = seek.y + seek.height / 2;
  assert.equal(await p.evaluate(([x, y]) => document.elementFromPoint(x, y).id, [x(.3) + 2, y - 4]), "yqk-seek");
  const tip = p.locator(".yqk-seek-tip"), more = p.locator(".yqk-seek-tip em");
  await p.mouse.move(x(.3) + 3, y);
  assert.match(await more.innerText(), /^主角第一次变身/);
  assert((await tip.boundingBox()).width < 320, "长备注要截断");
  assert.equal(await more.evaluate(el => el.scrollWidth > el.clientWidth), true);
  await p.mouse.move(x(.62), y);
  assert.equal(await more.innerText(), "<b>不是标签</b>");
  await p.mouse.move(x(.45), y);
  assert.equal(await more.isVisible(), false);
  // 走时和重新读到同一份列表都不重画，也不重播落下的动作
  await p.evaluate(() => { window.redraws = 0; new MutationObserver(list => { redraws += list.length; }).observe(document.querySelector(".yqk-flags"), { childList: true, subtree: true, attributes: true }); });
  await p.evaluate(() => { for (let i = 0; i < 5; i++) film({ pos: now().pos + 1 }); });
  assert.equal(await p.evaluate(() => redraws), 0);
  await p.evaluate(() => { asked.length = 0; YqkPreview.mock.hostEvent("bookmark.updated", { entry: now().entry }); });
  await p.waitForFunction(() => sent("bookmark.list").length === 1);
  await settled(p);
  assert.equal(await p.evaluate(() => redraws), 0);
});

check("直播、读不到片长和旧版后端都没有书签入口，换片后换成那一部的书签", async (p, act, choose) => {
  await watching(p, choose);
  await plant(p, [[30, "第一部的"]]);
  await p.click("#yqk-btn-marks");
  await p.waitForSelector(".mark-row");
  const shown = () => p.evaluate(() => [document.querySelector("#yqk-btn-marks").checkVisibility(), !document.querySelector("#yqk-tools").hidden, document.querySelectorAll(".yqk-flags i").length]);
  const old = await p.evaluate(() => ({ entry: now().entry, dur: now().dur }));
  await p.evaluate(() => film({ live: true, dur: null, entry: now().entry + 50 }));
  assert.deepEqual(await shown(), [false, false, 0]);
  await p.locator("body").press("b");
  await p.waitForFunction(() => /直播没有固定的时间/.test(document.querySelector("#yqk-meter").innerText));
  assert.equal(await p.evaluate(() => sent("bookmark.add").length), 0);
  await p.evaluate(old => { asked.length = 0; film({ live: false, ...old }); }, old);
  await p.waitForFunction(() => document.querySelectorAll(".yqk-flags i").length === 1);
  assert.deepEqual(await shown(), [true, false, 1]);
  await p.evaluate(() => film({ dur: 0 }));
  assert.deepEqual(await shown(), [false, false, 0]);
  // 旧版后端：问过一次就收起入口，换一部再问，不弹错误
  await p.evaluate(old => { asked.length = 0; stub["bookmark.list"] = () => { throw { code: "BAD_REQUEST", message: "不认识的请求：bookmark.list" }; }; film({ dur: old.dur, entry: old.entry + 60 }); }, old);
  await p.waitForFunction(() => sent("bookmark.list").length === 1 && document.querySelector("#yqk-btn-marks").hidden);
  await p.evaluate(() => { for (let i = 0; i < 4; i++) film({ pos: now().pos + 1 }); });
  await p.locator("body").press("b");
  assert.deepEqual(await p.evaluate(() => sent("bookmark.").length), 1);
  assert(!/不认识的请求/.test(await p.innerText("body")));
});

check("另一扇窗改了书签就跟着更新，正在写的字不丢，自己插的不会出现两条", async (p, act, choose) => {
  await watching(p, choose);
  await plant(p, [[30, "甲"], [90, "乙"]]);
  await p.click("#yqk-btn-marks");
  await p.waitForFunction(() => document.querySelectorAll(".mark-row").length === 2);
  await p.click(".mark-note input");
  await p.keyboard.type("写到一半");
  await p.evaluate(() => { asked.length = 0; return YqkPreview.mock.request("bookmark.add", { entry: now().entry, pos: 60, note: "别处加的", highlight: true }); });
  await p.waitForFunction(() => document.querySelectorAll(".mark-row").length === 3);
  assert.deepEqual(await markRows(p), ["00:30 甲", "!01:00 别处加的", "01:30 乙"]);
  assert.deepEqual([await p.inputValue(".mark-note input"), await p.evaluate(() => document.activeElement.matches(".mark-note input"))], ["写到一半", true]);
  await p.evaluate(() => { asked.length = 0; YqkPreview.mock.hostEvent("bookmark.updated", { entry: now().entry + 7 }); });
  assert.deepEqual(await p.evaluate(() => sent("bookmark.list").length), 0, "别的影片的通知不理");
  await p.keyboard.press("Enter");
  await p.waitForFunction(() => document.querySelectorAll(".mark-row").length === 4);
  await settled(p);
  assert.equal(await p.locator(".mark-row").count(), 4);
  assert((await p.evaluate(() => sent("bookmark.list").length)) <= 2, "同一次改动不反复读");
  // 别处删掉了，这边再点它：说一声并重新读
  await p.evaluate(() => { const go = document.querySelector(".mark-go"); stub["bookmark.jump"] = () => { throw { code: "BOOKMARK_NOT_FOUND", message: "这个书签已不在了" }; }; asked.length = 0; go.click(); });
  await p.waitForFunction(() => /已不在了/.test(document.body.innerText) && sent("bookmark.list").length === 1);
});

check("房间里跳书签写明只有自己跳，跟着房间的人转成自己看，朋友的进度不动", async (p, act, choose) => {
  await watching(p, choose, "room");
  await plant(p, [[80, "片尾"]]);
  await p.click("#yqk-btn-marks");
  await p.waitForSelector(".mark-row");
  assert.match(await p.innerText(".marks-box"), /只有自己跳过去，朋友继续看/);
  await p.click(".mark-go");
  await p.waitForFunction(() => !YqkPreview.app.getState().room.following);
  assert.match(await p.innerText("#yqk-meter"), /只有你跳到 01:20/);
  await p.waitForSelector("#yqk-seek-public-row:not([hidden])");
  const [mine, theirs] = await p.evaluate(() => ["#yqk-seek", "#yqk-seek-public"].map(s => Number(document.querySelector(s).value)));
  assert(Math.abs(mine - 80) < 2 && theirs < 40, mine + " / " + theirs);
  assert.deepEqual(await p.evaluate(() => asked.map(([t]) => t).filter(t => t.startsWith("room."))), [], "不替人发任何房间请求");
});

check("票根照着后端给的画，复制和保存的是原文，不发到聊天，旧宿主保存不了时说明白", async (p, act, choose) => {
  await watching(p, choose, "room");
  await plant(p, [[10, "私人备注不进票根"], [40, "", true]]);
  await p.evaluate(() => {
    const md = "# 一起看 · 观影票根\n\n**影片** 本机影片\n\n## 书签（2）\n\n- 00:00:10.000 · 书签 01\n- 00:00:40.000 · 高能 <img src=x onerror=alert(1)>\n";
    window.md = md;
    stub["bookmark.export"] = d => ({ entry: d.entry, filename: "Yiqikan.md", markdown: md });
    stub["window.copy_text"] = () => ({});
    stub["window.save_text"] = () => new Promise(done => { window.pick = done; });       // 保存窗口一直开着
  });
  await p.click("#yqk-btn-marks");
  await p.click('[data-mark-act="ticket"]');
  const card = p.locator(".mark-ticket");
  assert.match(await card.innerText(), /一起看 · 观影票根\s+本机影片\s+书签 01\s+00:00:10\.000\s+高能 <img src=x onerror=alert\(1\)>/);
  assert.equal(await card.locator("img").count(), 0);
  assert.match(await p.innerText(".mark-body"), /仅本机，已脱敏/);
  await p.click('[data-mark-act="copy"]');
  await p.waitForFunction(() => /票根已复制/.test(document.body.innerText));
  // 取消了什么也不说。窗口开着时再点不会开第二个
  await p.click('[data-mark-act="save"]');
  await p.click('[data-mark-act="save"]');
  await p.evaluate(() => { const first = pick; first({ saved: false, cancelled: true }); });
  assert.deepEqual(await p.evaluate(() => [sent("window.save_text").length, /票根已保存|没能保存/.test(document.body.innerText)]), [1, false]);
  await p.evaluate(() => { asked.pop(); });
  await p.click('[data-mark-act="save"]');
  await p.evaluate(() => pick({ saved: true, cancelled: false }));
  await p.waitForFunction(() => /票根已保存/.test(document.body.innerText));
  assert.deepEqual(await p.evaluate(() => asked.filter(([t]) => /^(window|room|chat)/.test(t)).map(([t, d]) => [t, d.text === md])), [["window.copy_text", true], ["window.save_text", true]]);
  await p.evaluate(() => { stub["window.save_text"] = () => { throw { code: "BAD_REQUEST", message: "不认识的请求：window.save_text" }; }; });
  await p.click('[data-mark-act="save"]');
  await p.waitForFunction(() => /请先用「复制」/.test(document.body.innerText));
  await p.click('[data-mark-act="back"]');
  assert.equal(await p.locator(".mark-row").count(), 2);
});

const moves = p => p.evaluate(() => asked.filter(([t, d]) => t === "plugin.call" && d.action === "room.source_offset").map(([, d]) => d.args));
const openAlign = async p => { await p.click("#yqk-btn-sub"); await p.click('.tool-caption-tabs [data-action="align"]'); await p.waitForSelector(".align-box"); };

check("缺片能选自己的版本顶上：只带房间编号去问，弹窗开着不重复问，取消不出声，换了片或旧版本都说明白", async (p, act, choose) => {
  await watching(p, choose, "missing");
  const pick = p.locator('#yqk-stage-banner [data-act="room-substitute"]'), asks = () => p.evaluate(() => sent("window.open_substitute").map(([, d]) => d));
  await p.waitForSelector('[data-act="room-substitute"]');
  assert.match(await p.innerText("#yqk-stage-banner"), /未找到房间影片[\s\S]*重新扫描[\s\S]*选择本机视频/);
  const room = await p.evaluate(() => { const r = YqkPreview.app.getState().room; return { room_session: r.session, room_item_id: String(r.currentItemId) }; });
  await p.evaluate(() => { stub["window.open_substitute"] = () => new Promise((yes, no) => { window.reply = yes; window.refuse = no; }); });
  await pick.click();
  await p.waitForFunction(() => document.querySelector('[data-act="room-substitute"]').disabled);
  await p.evaluate(() => document.querySelector('[data-act="room-substitute"]').click());
  assert.deepEqual(await asks(), [room], "只带会话和条目两项，不带路径，也不问第二次");
  await p.evaluate(() => reply({ cancelled: true }));
  await p.waitForFunction(() => !document.querySelector('[data-act="room-substitute"]').disabled);
  assert.equal(await p.evaluate(() => YqkPreview.app.getState().toast), null, "取消不用提示");
  for (const [code, words] of [["BAD_REQUEST", /还不能选本机视频/], ["STALE_ROOM", /房间已经换了影片/], ["LOAD_FAILED", /磁盘掉线了/]]) {
    await pick.click();
    await p.waitForFunction(() => document.querySelector('[data-act="room-substitute"]').disabled);
    await p.evaluate(code => refuse({ code, message: "磁盘掉线了" }), code);
    await p.waitForFunction(words => new RegExp(words).test(YqkPreview.app.getState().toast?.text || ""), words.source);
  }
  assert.equal((await asks()).length, 4, "出错不自动重试");
  // 用不上的时候不露面：不是这一条、是在线视频、正在加载、旧版后端
  const base = { current: { id: "rm_sync_1", kind: "file" }, missing: { id: "rm_sync_1", label: "SyncCheck.mkv" }, loading: false, substitute: false };
  for (const more of [{ missing: { id: "rm_other", label: "别的.mkv" } }, { current: { id: "rm_sync_1", kind: "url" } }, { loading: true }]) {
    await pushRoomState(p, { ...base, ...more });
    assert.deepEqual([await pick.count(), await p.locator('[data-act="room-rescan"]').count()], [0, 1], JSON.stringify(more));
    await pushRoomState(p, base);
    assert.equal(await pick.count(), 1);
  }
  await p.evaluate(() => { YqkPreview.app.getState().room.canPick = false; });
  await pushRoomState(p, { current: base.current, missing: base.missing, missing_file: "旧版后端.mkv" });
  assert.equal(await pick.count(), 0);
  await pushRoomState(p, base);
  // 选好了：片子开起来，小标说明放的是替代片源
  await p.evaluate(() => { delete stub["window.open_substitute"]; });
  await pick.click();
  await p.waitForFunction(() => /替代片源/.test(document.querySelector('#yqk-deck [data-tool="align"]')?.textContent || ""));
  assert.equal(await p.locator('[data-act="room-rescan"]').isVisible(), false);
});

check("片源校准只在房间点播时露面，连点几下合成一次，能直接填秒数，忙就等、出错不重发", async (p, act, choose) => {
  await watching(p, choose, "room");
  const tab = p.locator('.tool-caption-tabs [data-action="align"]'), value = () => p.inputValue(".align-set input"), chip = p.locator('#yqk-deck [data-tool="align"]');
  await openAlign(p);
  assert.deepEqual([await value(), await chip.count(), await p.getAttribute('[data-align="0"]', "aria-disabled")], ["0", 0, "true"]);
  const ids = await p.evaluate(() => { const s = YqkPreview.app.getState(); return { room_session: s.room.session, room_item_id: String(s.room.currentItemId), entry: s.playback.entry }; });
  await p.evaluate(() => { asked.length = 0; const b = document.querySelector('[data-align="1"]'); for (let i = 0; i < 4; i++) b.click(); });
  assert.equal(await value(), "4", "数字马上跟手");
  await p.waitForFunction(() => /\+4\.0 秒/.test(document.querySelector('#yqk-deck [data-tool="align"]')?.textContent || ""));
  let sentMoves = await moves(p);
  assert(sentMoves.length <= 2 && sentMoves.reduce((n, m) => n + m.step, 0) === 4, JSON.stringify(sentMoves));
  assert.deepEqual(Object.keys(sentMoves[0]).sort(), ["entry", "room_item_id", "room_session", "step"]);
  assert.deepEqual({ room_session: sentMoves[0].room_session, room_item_id: sentMoves[0].room_item_id, entry: sentMoves[0].entry }, ids);
  // 填数：回车生效，范围外和空着不发
  await p.evaluate(() => { asked.length = 0; });
  await p.fill(".align-set input", "-5.033");
  await p.keyboard.press("Enter");
  await p.waitForFunction(() => /−5\.0 秒/.test(document.querySelector('#yqk-deck [data-tool="align"]')?.textContent || ""));
  for (const bad of ["601", ""]) {
    await p.fill(".align-set input", bad);
    await p.keyboard.press("Enter");
    await p.waitForFunction(() => /−600 到 600/.test(YqkPreview.app.getState().toast?.text || ""));
  }
  assert.deepEqual((await moves(p)).map(m => m.offset), [-5.033]);
  await p.click('[data-align="0"]');
  await p.waitForFunction(() => !document.querySelector('#yqk-deck [data-tool="align"]'));
  assert.deepEqual([(await moves(p)).at(-1).reset, await value(), await p.evaluate(() => document.activeElement.tagName)], [true, "0", "DIV"], "点完焦点不留在按钮上，空格还是暂停");
  // 上一下还没落稳就等一等再发，不会加两次。别的错误说一声，不重发
  await p.evaluate(() => { asked.length = 0; let busy = 2; stub["plugin.call"] = d => { if (d.action === "room.source_offset" && busy-- > 0) throw { code: "BUSY", message: "正在同步" }; delete stub["plugin.call"]; return YqkPreview.mock.request("plugin.call", d); }; });
  await p.click('[data-align="0.1"]');
  await p.waitForFunction(() => /\+0\.1 秒/.test(document.querySelector('#yqk-deck [data-tool="align"]')?.textContent || ""));
  await p.evaluate(() => { asked.length = 0; stub["plugin.call"] = d => { throw { code: "STALE_MEDIA", message: "影片已切换，请重新校准" }; }; });
  await p.click('[data-align="1"]');
  await p.waitForFunction(() => /影片已切换/.test(YqkPreview.app.getState().toast?.text || ""));
  assert.deepEqual([(await moves(p)).length, await value()], [1, "0.1"]);
  await p.evaluate(() => { delete stub["plugin.call"]; });
  // 直播、自己看别的、旧版后端：收起来，J 里也没有这一页
  const gone = async why => { await p.waitForFunction(() => document.querySelector("#yqk-tools").hidden && !document.querySelector('#yqk-deck [data-tool="align"]'), null, { timeout: 3000 }).catch(() => assert.fail(why)); };
  await p.evaluate(() => { const live = now().live; film({ live: true }); film.back = () => film({ live }); });
  await gone("直播时还在");
  await p.evaluate(() => film.back());
  await p.waitForSelector('#yqk-deck [data-tool="align"]');
  await openAlign(p);
  await pushRoomState(p, { following: false, replay: false });
  await gone("自己看别的片时还在");
  await p.click("#yqk-btn-sub");
  assert.equal(await tab.isVisible(), false);
  await pushRoomState(p, { following: true });
  await p.waitForFunction(() => !document.querySelector('.tool-caption-tabs [data-action="align"]').hidden);
  await p.evaluate(() => { YqkPreview.app.getState().room.canAlign = false; });
  await pushRoomState(p, { name: "旧版后端" });
  await p.waitForFunction(() => document.querySelector('.tool-caption-tabs [data-action="align"]').hidden);
});

check("打板：弹层不挡进度条也不会一碰就收，拖到同一幕才亮，对齐后自动回到同看，小标能点开点收", async (p, act, choose) => {
  await watching(p, choose, "room");
  await openAlign(p);
  await settled(p);
  const slate = p.locator('[data-align="slate"]'), done = () => p.locator(".align-slate li").evaluateAll(all => all.map(li => li.dataset.done));
  assert.deepEqual([await slate.getAttribute("aria-disabled"), await done()], ["true", ["false", "false"]]);
  await slate.evaluate(el => el.click());
  assert.equal((await moves(p)).length, 0, "还在同看时没什么可对的");
  const box = async sel => p.locator(sel).evaluate(el => { const r = el.getBoundingClientRect(); return { left: r.left, top: r.top, bottom: r.bottom, width: r.width }; });
  assert((await box("#yqk-tools")).bottom <= (await box("#yqk-deck")).top, "大窗里弹层在播控栏上面");
  await p.evaluate(() => YqkPreview.mock.request("control.pause", {}));
  const bar = await box("#yqk-seek");
  await p.keyboard.down("Shift");
  await p.mouse.move(bar.left + bar.width * .5, (bar.top + bar.bottom) / 2);
  await p.mouse.down();
  await p.mouse.move(bar.left + bar.width * .55, (bar.top + bar.bottom) / 2, { steps: 4 });
  await p.mouse.up();
  await p.keyboard.up("Shift");
  await p.waitForFunction(() => YqkPreview.app.getState().room.replay && document.querySelector('[data-align="slate"]')?.getAttribute("aria-disabled") === "false");
  assert.equal(await p.locator("#yqk-tools").isVisible(), true, "拖进度条时弹层要留着");
  await pushRoomState(p, { playback: { paused: true, pos: 24, room_pos: 24, rate: 1, ts: Date.now() / 1000 } });
  assert.deepEqual(await done(), ["true", "true"]);
  const mine = await p.evaluate(() => { asked.length = 0; return now().pos; }), theirs = await p.evaluate(() => YqkPreview.mock.sim?.room.room_pos ?? null);
  await slate.click();
  await p.waitForFunction(() => /打板！我的片源 \+\d+\.\d+ 秒/.test(document.querySelector("#yqk-meter").innerText) && YqkPreview.app.getState().room.following);
  const all = await moves(p), shown = Number((await p.innerText('#yqk-deck [data-tool="align"]')).match(/\+([\d.]+)/)[1]);
  assert.deepEqual(all.map(m => [m.calibrate, Object.keys(m).length]), [[true, 4]], "只发一次，进度由后端自己取");
  assert.deepEqual(await p.evaluate(() => asked.filter(([t, d]) => /seek|room\.back/.test(t + (d?.action || ""))).length), 0, "不用再补一次回房");
  assert(shown > 20 && shown < mine, shown + " / " + mine + " / " + theirs);
  assert.equal(await slate.getAttribute("aria-disabled"), "true");
  // 房间停着时没有同步标，校准的小标还在
  await p.evaluate(() => YqkPreview.mock.request("control.pause", {}));
  await pushRoomState(p, { hall: true, playback: { paused: true, pos: 24 + shown, room_pos: 24, rate: 1, ts: Date.now() / 1000 } });
  assert.equal(await p.locator('#yqk-deck [data-tool="align"]').isVisible(), true);
  // 小标：点一下收，再点一下开。点别处照样收
  const chip = p.locator('#yqk-deck [data-tool="align"]');
  await chip.click();
  assert.equal(await p.locator("#yqk-tools").isVisible(), false);
  await chip.click();
  assert.equal(await p.locator(".align-box").isVisible(), true);
  await p.mouse.click(300, 300);
  assert.equal(await p.locator("#yqk-tools").isVisible(), false);
  // 窗口矮时放不下，至少让开进度条
  await p.setViewportSize({ width: 960, height: 430 });
  await chip.click();
  await settled(p);
  const tools = await box("#yqk-tools");
  assert(tools.top >= 0 && tools.bottom <= (await box(".yqk-seek-stack")).top + 1, JSON.stringify(tools));
});

check("书签直接导出陪看票，默认不附备注，取消静默，合并与隐藏反馈，旧桥回退", async (p, act, choose) => {
  await watching(p, choose, "room");
  await plant(p, [[8, "不要随票发出"], [40, "彩蛋", true]]);
  await p.click("#yqk-btn-marks");
  const send = p.locator('[data-mark-act="replay"]'), notes = p.locator('[data-mark-act="with-notes"]');
  assert.equal(await send.count(), 0);
  await p.click("#yqk-tools [data-action=close]");
  await p.evaluate(() => {
    YqkPreview.mock.setEngine("mpv");
    stub["window.save_replay"] = d => d.include_notes
      ? { saved: true, count: 1, hidden_notes: 1, merged: 1, skipped: 1 }
      : { saved: false, cancelled: true };
  });
  await p.click("#yqk-btn-marks");
  await send.click();
  const entry = await p.evaluate(() => now().entry);
  const job = { entry, mode: "create", include_bookmarks: true };
  assert.deepEqual(await p.evaluate(() => sent("window.save_replay")[0][1]), job);
  assert.doesNotMatch(await p.innerText("body"), /陪看票已保存/);
  await notes.click();
  assert.equal(await notes.getAttribute("aria-checked"), "true");
  await send.click();
  await p.waitForFunction(() => document.body.innerText.includes("已隐藏 1 条敏感备注"));
  assert.match(await p.innerText("body"), /合并 1 条重复书签.*跳过 1 条越界书签/);
  assert.deepEqual(await p.evaluate(() => sent("window.save_replay")[1][1]), { ...job, include_notes: true });
  assert.equal(await notes.getAttribute("aria-checked"), "false");
  await notes.click();
  await p.click("#yqk-tools [data-action=close]");
  await p.click("#yqk-btn-marks");
  assert.equal(await notes.getAttribute("aria-checked"), "false");
  assert.equal(await p.evaluate(() => sent("room.").length), 0);
});

check("票根默认不带备注，勾上才带，每次打开都从不带开始，预览还原符号、复制的是原文", async (p, act, choose) => {
  await watching(p, choose, "room");
  await plant(p, [[8, "伏笔 <br> **留意** a\\b"], [40, "", true]]);
  const line = "- 00:00:08.000 · 书签 01 · 伏笔 &lt;br&gt; \\*\\*留意\\*\\* a\\\\b";
  await p.evaluate(line => {
    window.copied = [];
    stub["bookmark.export"] = d => ({ entry: d.entry, filename: "Yiqikan.md", markdown: "# 一起看 · 观影票根\n\n**影片** 本机影片\n\n## 书签（2）\n\n" + (d.include_notes ? line : line.split(" · 伏笔")[0]) + "\n- 00:00:40.000 · 高能 02\n" });
    stub["window.copy_text"] = d => { copied.push(d.text); return {}; };
  }, line);
  await p.click("#yqk-btn-marks");
  await p.click('[data-mark-act="ticket"]');
  const more = p.locator('[data-mark-act="notes"]'), ticket = p.locator(".mark-ticket"), asks = () => p.evaluate(() => sent("bookmark.export").map(([, d]) => "include_notes" in d ? d.include_notes : "没带"));
  assert.deepEqual([await more.getAttribute("role"), await more.getAttribute("aria-checked"), await asks()], ["checkbox", "false", ["没带"]]);
  assert.doesNotMatch(await ticket.innerText(), /伏笔/);
  await more.click();
  await p.waitForFunction(() => document.querySelector('[data-mark-act="notes"]').getAttribute("aria-checked") === "true");
  assert.match(await ticket.innerText(), /伏笔 <br> \*\*留意\*\* a\\b/);
  assert.equal(await ticket.locator("li br, li strong").count(), 0, "备注只当文字画");
  assert.match(await p.innerText(".mark-body"), /已附带备注，分享前请自行核对/);
  assert.doesNotMatch(await p.innerText(".mark-body"), /已脱敏/);
  await p.click('[data-mark-act="copy"]');
  await p.waitForFunction(() => copied.length === 1);
  assert((await p.evaluate(() => copied[0])).includes(line));
  // 换不成就停在原样，勾选不骗人
  await p.evaluate(() => { const old = stub["bookmark.export"]; stub["bookmark.export"] = () => { stub["bookmark.export"] = old; throw { code: "BUSY", message: "稍后再试" }; }; });
  await more.click();
  await p.waitForFunction(() => /稍后再试/.test(document.body.innerText));
  assert.deepEqual([await more.getAttribute("aria-checked"), /伏笔/.test(await ticket.innerText())], ["true", true]);
  await more.click();
  await p.waitForFunction(() => document.querySelector('[data-mark-act="notes"]').getAttribute("aria-checked") === "false");
  assert.doesNotMatch(await ticket.innerText(), /伏笔/);
  await more.click();
  await p.waitForFunction(() => document.querySelector('[data-mark-act="notes"]').getAttribute("aria-checked") === "true");
  await p.click('[data-mark-act="back"]');
  await p.click('[data-mark-act="ticket"]');
  await p.waitForSelector(".mark-ticket");
  assert.equal(await more.getAttribute("aria-checked"), "false");
  assert.deepEqual((await asks()).at(-1), "没带");
});

check("小面板进了房把顶栏让给房间名，四个字能全露出来，太长时悬停看全名", async (p, act, choose) => {
  await choose("room");
  await p.setViewportSize({ width: 360, height: 640 });
  await p.evaluate(async () => {
    await YqkPreview.mock.request("control.pause", {});   // 走时会把演示的房间名推回来
    YqkPreview.mock.panelCommand = async () => ({});      // 正式面板右上角还有三个窗口按钮
    YqkPreview.mock.hostEvent("window.presentation", { role: "panel", docked: "right", wide: true, player_visible: true, panel_visible: true, seam: 16 });
  });
  const name = async text => {
    await pushRoomState(p, { name: text });
    await p.waitForFunction(text => document.querySelector(".panel-grip span")?.textContent === text && document.querySelector(".panel-caption"), text);
    return p.locator(".panel-grip span").evaluate(el => [el.scrollWidth <= el.clientWidth, el.title, el.closest(".yqk-header").scrollWidth <= el.closest(".yqk-header").clientWidth]);
  };
  assert.deepEqual(await name("观影小屋"), [true, "观影小屋", true]);
  assert.deepEqual(await p.locator(".panel-room button").allTextContents(), ["邀请", "自己看", "退出"]);
  const long = "周末<i>一起</i>看老电影的房间";
  assert.deepEqual(await name(long), [false, long, true]);
});

// ---------------------------------------------------------------- 直播
// 演示数据每秒报一次进度。这几项要自己摆状态，先让它停下
const live = async (p, choose) => {
  await p.clock.install();
  await choose("live");
  await p.waitForFunction(() => document.querySelector("#yqk-shell").classList.contains("is-live"));
  await p.evaluate(() => {
    const { mock, app } = YqkPreview, ask = mock.request;
    window.asked = [];
    mock.request = (type, d) => { if (/^control/.test(type)) asked.push([type, d]); return ask.call(mock, type, d); };
    window.film = more => mock.hostEvent("playback.updated", { ...app.getState().playback, ...more });
    window.shows = s => { const el = document.querySelector(s); return !!el && el.checkVisibility({ visibilityProperty: true }); };
  });
};
const VOD_ONLY = ["#yqk-btn-back10", "#yqk-btn-fwd10", "#yqk-btn-rate", ".yqk-stamp", "#yqk-seek"];

check("看直播时收起时间、快进快退、倍速和进度条，换片回点播立即恢复，画面位置不变", async (p, act, choose) => {
  await live(p, choose);
  const see = () => p.evaluate(list => ({ vod: list.map(shows), live: ["#yqk-live", "#yqk-btn-live", ".yqk-live-line"].map(shows),
    slot: [...["x", "y", "width", "height"].map(k => document.querySelector("#video-slot").getBoundingClientRect()[k])] }), VOD_ONLY);
  const on = await see();
  assert.deepEqual([on.vod, on.live], [[false, false, false, false, false], [true, true, true]]);
  assert.equal(await p.innerText("#yqk-live"), "直播");
  // 换皮肤也不露馅，波浪画布不再画
  await p.evaluate(wave => YqkPreview.mock.hostEvent("appearance.updated", { seekbar: null, wavebar: wave, theme: null }), WILD);
  assert.equal(await p.evaluate(() => shows(".yqk-wave")), false);
  await p.evaluate(() => YqkPreview.mock.hostEvent("appearance.updated", { seekbar: null, wavebar: null, theme: null }));
  await p.evaluate(() => film({ live: false, dur: 600, pos: 12, entry: 77, item_id: "it_other", title: "普通影片" }));
  const off = await see();
  assert.deepEqual([off.vod, off.live, off.slot], [[true, true, true, true, true], [false, false, false], on.slot]);
  assert.equal(await p.locator("#yqk-shell").evaluate(el => el.classList.contains("is-live")), false);
});

check("方向键和按住加速在直播里只提示，End 和按钮回到最新，重连的几秒不闪回点播样子", async (p, act, choose) => {
  await live(p, choose);
  await p.keyboard.press("ArrowRight");
  assert.match(await p.innerText("#yqk-meter"), /直播不能快进快退/);
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.gesture", { kind: "hold_start", x: .5, y: .5 }));
  assert.match(await p.innerText("#yqk-meter"), /直播不能变速/);
  assert.equal(await p.locator("#yqk-boost").isVisible(), false);
  assert.deepEqual(await p.evaluate(() => asked), []);
  await p.evaluate(() => {
    window.looks = [];
    const shell = document.querySelector("#yqk-shell"), deck = document.querySelector("#yqk-deck");
    const note = () => { const now = [shell.classList.contains("is-live"), deck.dataset.live].join(); if (looks.at(-1) !== now) looks.push(now); };
    note();
    new MutationObserver(note).observe(shell, { subtree: true, attributeFilter: ["class", "data-live"] });
  });
  const entry = await p.evaluate(() => YqkPreview.app.getState().playback.entry);
  await p.keyboard.press("End");
  await p.waitForFunction(() => document.querySelector("#yqk-deck").dataset.live === "linking");
  assert.equal(await p.locator("#yqk-btn-live").isDisabled(), true);
  await p.keyboard.press("End");
  await p.clock.runFor(900);
  await p.waitForFunction(old => { const pb = YqkPreview.app.getState().playback; return pb.live && pb.entry !== old && document.querySelector("#yqk-deck").dataset.live === "on"; }, entry);
  assert.deepEqual(await p.evaluate(() => [looks, asked.map(a => a[0])]), [["true,on", "true,linking", "true,on"], ["control.live_edge"]], "连着按只发一次，全程保持直播样子");
  await p.click("#yqk-btn-live");
  await p.waitForFunction(() => asked.length === 2);
  // 迟迟没有新画面，20 秒后按钮要能再点
  await p.evaluate(() => { YqkPreview.mock.request = () => Promise.resolve({ handled_by: "sync" }); });
  await p.clock.runFor(900);
  await p.waitForFunction(() => document.querySelector("#yqk-deck").dataset.live === "on");
  await p.click("#yqk-btn-live");
  await p.clock.runFor(19000);
  assert.equal(await p.locator("#yqk-btn-live").isDisabled(), true);
  await p.clock.runFor(1500);
  assert.equal(await p.locator("#yqk-btn-live").isDisabled(), false);
});

check("房间暂停时回不到最新，自己看时可以，直播断了给出重新连接，不收起窗口", async (p, act, choose) => {
  await live(p, choose);
  const say = () => p.evaluate(() => [document.querySelector("#yqk-live").textContent, document.querySelector("#yqk-btn-live").textContent, document.querySelector("#yqk-btn-live").disabled]);
  await p.evaluate(() => film({ paused: true }));
  assert.deepEqual(await say(), ["直播 · 已暂停", "回到最新", true]);
  await p.evaluate(() => { YqkPreview.app.getState().room.following = false; film({ paused: true, volume: 71 }); });
  assert.deepEqual(await say(), ["直播 · 已暂停", "回到最新", false]);
  await p.evaluate(() => { const st = YqkPreview.app.getState(); st.room.following = true; st.prefs.end = "compact"; film({ paused: true, ended: true }); });
  assert.deepEqual(await say(), ["直播已结束", "重新连接", false]);
  assert.match(await p.innerText("#yqk-stage-banner"), /直播已结束[\s\S]*重新连接/);
  await p.clock.runFor(700);
  await p.evaluate(() => film({ paused: true, ended: true }));
  assert.equal(await p.evaluate(() => YqkPreview.app.getState().view), "player");
  await p.evaluate(() => film({ paused: false, ended: false }));
  assert.equal(await p.locator("#yqk-stage-banner").isVisible(), false);
});

check("小面板播报直播，不显示假时间，换回点播还是老样子", async (p, act, choose) => {
  await live(p, choose);
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation", { role: "panel", docked: "right", wide: true, player_visible: true, panel_visible: true, seam: 16 }));
  const bar = p.locator(".yqk-mini-bar");
  await bar.waitFor();
  const read = () => bar.evaluate(el => ({ text: el.innerText.replace(/\s+/g, " "), rail: !!el.querySelector(".yqk-progress-rail"), acts: [...el.querySelectorAll("[data-act]")].filter(b => b.offsetWidth).map(b => b.dataset.act) }));
  let now = await read();
  assert.match(now.text, /房间正在看直播.*直播中/);
  assert(!/\d:\d\d/.test(now.text), now.text);
  assert.deepEqual([now.rail, now.acts], [false, ["go-home", "ctrl-toggle", "ctrl-live"]]);
  await p.evaluate(() => film({ live: false, dur: 600, pos: 12 }));
  now = await read();
  assert.match(now.text, /00:12 \/ 10:00/);
  assert.deepEqual([now.rail, now.acts], [true, ["go-home", "ctrl-back10", "ctrl-toggle", "ctrl-fwd10"]]);
});

// ---------------------------------------------------------------- 放映厅
// ---------------------------------------------------------------- 陪看票
const riding = async (p, choose, preset = "solo") => {     // 开着弹层，票已经打开，停在开头
  await watching(p, choose, preset);
  await p.evaluate(() => YqkPreview.mock.setEngine("mpv"));
  await seekTo(p, 0);
  await p.click("#yqk-btn-marks");
  await p.click('[data-action="replay"]');
  await p.click('[data-replay="open"]');
  await p.waitForSelector('[data-replay="save"]');
  await p.evaluate(() => { asked.length = 0; });
};
const cueText = p => p.locator(".cue").evaluateAll(all => all.map(el => el.className.replace(/cue is-(\w+).*/, "$1") + "|" + el.querySelector("p").textContent));

check("陪看票到点才出现，猜题点一次算数，到时间揭晓；倒回去重来，跳开就收，暂停不受影响", async (p, act, choose) => {
  await choose("solo");
  await p.waitForSelector("#yqk-btn-marks:not([hidden])");
  await p.click("#yqk-btn-marks");
  assert.equal(await p.locator('[data-action="replay"]').count(), 0, "旧宿主没有这一页");
  await p.keyboard.press("Escape");
  await riding(p, choose);
  assert.match(await p.innerText(".replay-box"), /正在陪看，共 6 条/);
  assert.deepEqual(await cueText(p), []);
  await seekTo(p, 1.1);
  assert.deepEqual(await cueText(p), ["note|我先来占个座，给你留了桶爆米花。"]);
  await seekTo(p, 3);
  await p.waitForSelector(".cue.is-quiz");
  const place = await p.evaluate(() => { const c = document.querySelector("#yqk-cues").getBoundingClientRect(), s = document.querySelector("#video-slot").getBoundingClientRect(); return [c.left >= s.left, c.top >= s.top, (c.right - s.left) / s.width, (c.bottom - s.top) / s.height, [...document.querySelectorAll(".cue")].every(el => el.hasAttribute("data-video-hole"))]; });
  assert(place[0] && place[1] && place[2] < .5 && place[3] < .75 && place[4], JSON.stringify(place));      // 字幕在下面中间
  await p.click('[data-cue-pick="1"]');
  await p.evaluate(() => { for (const b of document.querySelectorAll("[data-cue-pick]")) b.click(); });
  const rev = await p.evaluate(() => asked.find(([t]) => t === "replay.answer")[1].rev);
  assert.deepEqual(await p.evaluate(() => sent("replay.answer").map(([, d]) => d)), [{ entry: await p.evaluate(() => now().entry), rev, id: 2, choice: 1 }]);
  assert.equal(await p.evaluate(() => document.activeElement.tagName === "BUTTON"), false, "接着按空格还是暂停");
  await seekTo(p, 6.5);
  assert.match(await p.innerText(".cue.is-quiz small"), /选好了，2 秒后揭晓/);
  await seekTo(p, 8.2);
  assert.deepEqual([await p.innerText(".cue.is-quiz small"), await p.innerText(".cue .right"), (await cueText(p)).includes("highlight|高能来了！")], ["猜对了！", "B\n高能来了", true]);
  assert.equal((await cueText(p)).some(t => /没忍住/.test(t)), false, "写了晚点再说的，到时间才说");
  await seekTo(p, 8.6);
  assert.equal((await cueText(p)).some(t => /没忍住/.test(t)), true);
  await p.click("#yqk-btn-marks");                         // 点卡片时弹层收了，再打开看
  await p.click('[data-action="replay"]');
  assert.match(await p.innerText(".replay-score"), /猜对 1 \/ 1/);
  // 倒回去再来一遍，选过的还记着，也不重复记分
  await seekTo(p, 3);
  await p.waitForFunction(() => !document.querySelector(".cue.is-quiz.is-done") && document.querySelector('[data-cue-pick="1"]')?.getAttribute("aria-pressed") === "true");
  await seekTo(p, 8.1);
  assert.match(await p.innerText(".replay-score"), /猜对 1 \/ 1/);
  await seekTo(p, 3);
  await seekTo(p, 90);
  await p.waitForFunction(() => !document.querySelector(".cue.is-quiz"));
  assert.equal(await p.evaluate(() => now().paused), true);
  assert.deepEqual(await p.evaluate(() => sent("plugin.call").length), 0, "不往房间发任何东西");
  // 晚到的旧消息不理。直播和换片都收干净
  await p.evaluate(rev => YqkPreview.mock.hostEvent("replay.cue", { entry: now().entry, rev: rev - 1, cue: { kind: "note", id: 1, at: 1, text: "旧的" } }), rev);
  assert.equal((await cueText(p)).some(t => /旧的/.test(t)), false);
  await p.evaluate(() => film({ live: true }));
  assert.deepEqual([await p.locator(".cue").count(), await p.locator(".replay-box").count()], [0, 0]);
});

check("票里的字只当文字，留的反应跟着回执走，没存就换片会提醒一次，收起前也问一句", async (p, act, choose) => {
  await riding(p, choose);
  await p.evaluate(() => YqkPreview.mock.setReplay([{ kind: "note", at: 1, text: "<img src=x onerror=alert(1)>" }, { kind: "quiz", at: 2, text: "<b>谁</b>", reveal_at: 9, options: ["<i>猫</i>", "狗"], answer: 0 }]));
  await seekTo(p, 1.1);
  await seekTo(p, 2.2);
  await p.waitForSelector(".cue.is-quiz");
  assert.deepEqual([(await cueText(p)).sort(), await p.locator(".cue img, .cue p b, .cue-options i").count()], [["note|<img src=x onerror=alert(1)>", "quiz|<b>谁</b>"], 0]);
  await p.fill("[name=say]", "  你也太敢写了 ");
  await p.click('[data-replay="hot"]');
  assert.equal(await p.inputValue("[name=say]"), "  你也太敢写了 ", "标高能不冲掉写了一半的话");
  await p.locator('[data-replay-form="react"] .primary').click();
  await p.waitForFunction(() => sent("replay.react").length === 1 && document.querySelector("[name=say]").value === "");
  const said = await p.evaluate(() => sent("replay.react")[0][1]);
  assert.deepEqual([said.text, said.highlight], ["你也太敢写了", true]);
  // 换片：先提醒，再点一次才换
  const other = p.locator(".yqk-row:not(.chosen) .yqk-row-pick").first(), picks = () => p.evaluate(() => sent("queue.select").length), entry = await p.evaluate(() => now().entry);
  await other.click();
  await p.waitForFunction(() => /还没带走，换片就没了/.test(YqkPreview.app.getState().toast?.text || ""));
  assert.equal(await picks(), 0);
  await p.click("#yqk-btn-marks");
  await p.click('[data-action="replay"]');
  await p.click('[data-replay="unload"]');
  assert.match(await p.innerText(".replay-box"), /反应还没带走，收起就没了/);
  assert.equal(await p.evaluate(() => sent("replay.unload").length), 0);
  await p.click('[data-replay="save"]');
  await p.waitForFunction(() => sent("window.save_replay").length === 1);
  const kept = await p.evaluate(() => sent("window.save_replay")[0][1]);
  assert.deepEqual([kept.mode, Object.keys(kept).sort()], ["receipt", ["entry", "mode", "rev"]]);
  await p.waitForFunction(() => /回执存好了/.test(YqkPreview.app.getState().toast?.text || ""));
  await other.click();                                     // 已经带走了，直接换
  await p.waitForFunction(entry => now().entry !== entry, entry);
  assert.equal(await picks(), 1);
  assert.equal(await p.locator(".cue").count(), 0);
});

check("票和片子差几秒单独调，吐槽跟着挪，不动播放进度和房间的校准", async (p, act, choose) => {
  await riding(p, choose, "room");
  const out = p.locator(".replay-box output"), zero = p.locator('[data-replay="zero"]'), at = await p.evaluate(() => now().pos);
  assert.deepEqual([await out.innerText(), await zero.getAttribute("aria-disabled")], ["0 秒", "true"]);
  await p.click('[data-replay="1"]');
  await p.waitForFunction(() => document.querySelector(".replay-box output").textContent === "+1 秒");
  await p.click('[data-replay="-0.1"]');
  await p.waitForFunction(() => document.querySelector(".replay-box output").textContent === "+0.9 秒");
  const calls = await p.evaluate(() => sent("replay.offset").map(([, d]) => d));
  assert.deepEqual(calls.map(d => d.offset), [1, .9]);
  assert(calls[1].rev > calls[0].rev, "第二次用的是新的版本号");
  assert.deepEqual(await p.evaluate(() => [now().pos, YqkPreview.app.getState().room.sourceOffset, sent("control.seek").length]), [at, 0, 0]);
  await seekTo(p, 1.5);
  assert.deepEqual(await cueText(p), [], "票里第 1 秒的话挪到了 1.9 秒");
  await seekTo(p, 2);
  assert.equal((await cueText(p)).length, 1);
  await zero.click();
  await p.waitForFunction(() => document.querySelector(".replay-box output").textContent === "0 秒");
  // 影片还在找位置时后端会拒绝：说清楚，票和差值都留着
  await p.evaluate(() => { stub["replay.offset"] = () => { throw { code: "STALE_MEDIA", message: "影片已切换或尚未就绪，请重新选择票根" }; }; });
  await p.click('[data-replay="1"]');
  await p.waitForFunction(() => /影片还没停稳/.test(YqkPreview.app.getState().toast?.text || ""));
  assert.deepEqual([await out.innerText(), await p.locator('[data-replay="save"]').count()], ["0 秒", 1]);
});

check("给朋友做一张票：停在开始写的那一刻，猜题要圈答案，书签和备注都要自己勾", async (p, act, choose) => {
  await watching(p, choose);
  await p.evaluate(() => YqkPreview.mock.setEngine("mpv"));
  await seekTo(p, 30);
  await p.click("#yqk-btn-marks");
  await p.click('[data-action="replay"]');
  await p.click('[data-replay="make"]');
  assert.equal(await p.locator('[data-replay="write"]').getAttribute("aria-disabled"), "true");
  await p.locator("[name=words]").pressSequentially("看好了");
  await seekTo(p, 36);                                     // 写的时候片子还在走
  assert.match(await p.innerText('[data-replay-form="lay"] .primary'), /放在 00:30/);
  await p.keyboard.press("Enter");
  await p.waitForSelector(".replay-draft .mark-row");
  await p.click('[data-kind="quiz"]');
  await p.fill("[name=words]", "谁先到？");
  await p.locator('[data-replay-form="lay"] .primary').click();
  await p.waitForFunction(() => /至少写两个选项/.test(YqkPreview.app.getState().toast?.text || ""));
  await p.fill("[name=o0]", "小猫");
  await p.click('[data-replay="option"]');
  assert.deepEqual([await p.inputValue("[name=words]"), await p.inputValue("[name=o0]")], ["谁先到？", "小猫"], "加选项不冲掉写好的");
  await p.fill("[name=o2]", "小狗");
  await p.click('[data-replay="right"][data-i="1"]');
  await p.locator('[data-replay-form="lay"] .primary').click();
  await p.waitForFunction(() => /圈出哪个是答案/.test(YqkPreview.app.getState().toast?.text || ""));
  await p.click('[data-replay="right"][data-i="2"]');
  await p.fill("[name=after]", "12");
  await p.locator('[data-replay-form="lay"] .primary').click();
  await p.waitForFunction(() => document.querySelectorAll(".replay-draft .mark-row").length === 2);
  await p.click('[data-replay="books"]');
  await p.click('[data-replay="notes"]');
  await p.click('[data-replay="books"]');
  await p.click('[data-replay="books"]');
  assert.equal(await p.locator('[data-replay="notes"]').getAttribute("aria-checked"), "false", "重新勾书签时备注从不带开始");
  await p.click('[data-replay="write"]');
  await p.waitForFunction(() => sent("window.save_replay").length === 1);
  const { entry, ...job } = await p.evaluate(() => sent("window.save_replay")[0][1]);
  assert.deepEqual(job, { mode: "create", include_bookmarks: true, events: [{ kind: "note", at: 30, text: "看好了" }, { kind: "quiz", at: 36, text: "谁先到？", options: ["小猫", "小狗"], answer: 1, reveal_at: 48 }] });
  await p.locator('[data-replay="cut"]').first().click();
  assert.equal(await p.locator(".replay-draft .mark-row").count(), 1);
});

// ---------------------------------------------------------------- 跳片头、撤销、默契加速和诊断
check("跳得远了给十秒反悔：跳片头、点书签、拖进度共用一条，±5 秒不打扰，撤不回时说明白", async (p, act, choose) => {
  await watching(p, choose);
  const bar = p.locator("#yqk-undo"), intro = p.locator("#yqk-btn-intro");
  await seekTo(p, 5);
  assert.equal(await intro.isVisible(), false, "旧宿主没有");
  await p.evaluate(() => YqkPreview.mock.setEngine("mpv"));
  await intro.waitFor();
  await intro.locator("button").first().click();
  await bar.waitFor();
  assert.deepEqual(await p.evaluate(() => sent("control.skip_intro").map(([, d]) => [d.seconds, "scope" in d, "room_session" in d])), [[90, false, false]]);
  assert.match(await bar.innerText(), /^跳到 01:35\s*撤销 (10|9)$/);
  const at = await p.evaluate(() => { const r = s => document.querySelector(s).getBoundingClientRect(), a = r("#yqk-undo"), s = r("#video-slot"); return [a.left >= s.left, a.right < s.left + s.width * .4, a.bottom <= r("#yqk-deck").top]; });
  assert.deepEqual(at, [true, true, true], "靠左放在播控栏上面，不压中间的字幕");
  await bar.locator("button").click();
  await bar.waitFor({ state: "hidden" });
  assert(Math.abs(await p.evaluate(() => now().pos) - 5) < 1);
  await p.keyboard.press("ArrowRight");
  await p.waitForTimeout(150);
  assert.equal(await bar.isVisible(), false, "±5 秒不提示");
  // 拖进度条：等确认时先摆出来，确认了才能点
  await p.evaluate(() => { let n = 0; stub["control.seek_state"] = d => ({ entry: d.entry, undo: { undo_id: "a", remaining_ms: 9000, scope: "personal", pending: n++ < 1 } }); });
  const track = await p.locator("#yqk-seek").boundingBox();
  await p.mouse.click(track.x + track.width * .5, track.y + track.height / 2);
  await bar.waitFor();
  assert.equal(await bar.locator("button").isDisabled(), true);
  await p.waitForFunction(() => !document.querySelector("#yqk-undo button").disabled);
  await p.mouse.move(track.x + track.width * .06, track.y + track.height / 2, { steps: 3 });      // 画面预览就在左下角，撤销条让到右边
  await p.evaluate(() => { const shot = document.createElement("i"); shot.id = "fake-shot"; shot.style.cssText = "position:absolute;left:0;bottom:100%;width:150px;height:110px"; document.querySelector(".yqk-seek-tip").append(shot); });      // 正式版里画面贴在文字框上面
  await p.waitForFunction(() => { const [a, b] = ["#yqk-undo", "#fake-shot"].map(s => document.querySelector(s).getBoundingClientRect()); return b.width && (a.left > b.right || a.right < b.left || a.top > b.bottom || a.bottom < b.top); });
  await p.evaluate(() => { stub["control.undo_seek"] = () => { throw { code: "STALE_SEEK", message: "x" }; }; });
  await bar.locator("button").click();
  await p.waitForFunction(() => /撤不回去了，进度后来又变过/.test(YqkPreview.app.getState().toast?.text || "") && document.querySelector("#yqk-undo").hidden);
  // 书签也走这一条，到时间自己收
  await p.evaluate(() => { for (const k of Object.keys(stub)) delete stub[k]; });
  await plant(p, [[20, "开头"]]);
  await p.evaluate(() => { stub["control.seek_state"] = d => ({ entry: d.entry, undo: { undo_id: "b", remaining_ms: 700, scope: "personal", pending: false } }); });
  await p.click("#yqk-btn-marks");
  await p.click(".mark-go");
  await bar.waitFor();
  await bar.waitFor({ state: "hidden", timeout: 2500 });
  await intro.waitFor();
  await seekTo(p, 400);
  await intro.waitFor({ state: "hidden" });                // 过了开头就不占地方
});

check("房间里跳片头先选自己跳还是一起跳，没有控制权就只能自己跳，秒数记得住", async (p, act, choose) => {
  await watching(p, choose, "room");
  await p.evaluate(() => { YqkPreview.mock.setEngine("mpv"); film({ dur: 1500, pos: 10 }); });
  await p.locator("#yqk-btn-intro button").first().click();
  await p.waitForSelector(".intro-box");
  await p.click('[data-intro="60"]');
  assert.deepEqual([await p.locator(".intro-box .replay-big button").allTextContents(), await p.inputValue("[name=intro]")], [["大家一起跳", "只有我跳"], "60"]);
  const ids = await p.evaluate(() => { const r = YqkPreview.app.getState().room; stub["control.skip_intro"] = d => ({ entry: d.entry, scope: d.scope, undo: { undo_id: "c", remaining_ms: 9000, scope: d.scope, pending: false } }); return { room_session: r.session, room_item_id: String(r.currentItemId) }; });
  await p.click('[data-intro="room"]');
  await p.waitForFunction(() => sent("control.skip_intro").length === 1 && document.querySelector("#yqk-tools").hidden);
  const { entry, ...job } = await p.evaluate(() => sent("control.skip_intro")[0][1]);
  assert.deepEqual(job, { seconds: 60, smart: false, scope: "room", ...ids });
  assert.match(await p.innerText("#yqk-undo"), /大家一起/);
  await pushRoomState(p, { can_control: false });
  await p.evaluate(() => film({ dur: 1500, pos: 10 }));
  await p.locator("#yqk-btn-intro button").first().click();
  assert.deepEqual(await p.locator(".intro-box .replay-big button").allTextContents(), ["只有我跳"]);
  await p.fill("[name=intro]", "700");
  await p.click('[data-intro="me"]');
  await p.waitForFunction(() => /请填 1 到 600 秒/.test(YqkPreview.app.getState().toast?.text || ""));
  assert.equal(await p.evaluate(() => sent("control.skip_intro").length), 1);
  assert.equal(await p.evaluate(() => localStorage.getItem("yqk.intro")), "60");
});

check("默契加速：按着才续，松手只说一次；换了轮次、切走窗口都算松开，旧房间没有", async (p, act, choose) => {
  await watching(p, choose, "room");
  await p.evaluate(() => YqkPreview.mock.setEngine("mpv"));
  const b = p.locator("#yqk-btn-nitro"), calls = () => p.evaluate(() => sent("plugin.call").filter(([, d]) => d.action === "room.nitro").map(([, d]) => d.args));
  assert.equal(await b.isVisible(), false);
  await p.evaluate(() => YqkPreview.mock.setNitro({ round: 4, count: 0, needed: 2, base: 1, active: false, available: true }));
  await b.waitFor();
  assert.equal((await b.innerText()).trim(), "");
  await p.evaluate(() => YqkPreview.mock.setNitro({ round: 4, count: 1, needed: 2, base: 1, active: false, available: true }));
  assert.deepEqual([await b.innerText(), await b.evaluate(el => el.classList.contains("calling")), /有人按住了/.test(await b.getAttribute("title"))], ["1/2", true, true]);
  await b.hover();
  await p.mouse.down();
  await p.waitForFunction(() => document.querySelector("#yqk-btn-nitro").classList.contains("lit") && !document.querySelector("#yqk-boost").hidden);
  assert.match(await p.innerText("#yqk-boost"), /默契加速 2×/);
  await p.waitForTimeout(1150);
  let list = await calls();
  const room = await p.evaluate(() => { const r = YqkPreview.app.getState().room; return { session: r.session, item: Number(r.currentItemId) }; });
  assert(list.length >= 3 && list.length <= 4 && list.every(a => a.held && a.round === 4 && a.room_session === room.session), JSON.stringify(list));
  await p.mouse.move(20, 20);                              // 移开按钮不算松手
  assert.equal((await calls()).every(a => a.held), true);
  await p.mouse.up();
  await p.waitForFunction(() => document.querySelector("#yqk-boost").hidden);
  await p.waitForTimeout(700);
  list = await calls();
  assert.deepEqual([list.filter(a => !a.held).length, list.at(-1).held], [1, false]);
  // G 键一样；轮次一变就停，不替人接着按下一轮
  await p.locator("body").focus().catch(() => {});
  await p.keyboard.down("g");
  await p.waitForFunction(() => document.querySelector("#yqk-btn-nitro").getAttribute("aria-pressed") === "true");
  await p.evaluate(() => { asked.length = 0; YqkPreview.mock.setNitro({ round: 5, count: 0, needed: 2, base: 1, active: false, available: true }); });
  await p.waitForTimeout(650);
  assert.deepEqual((await calls()).map(a => [a.held, a.round]), [[false, 4]]);
  await p.keyboard.up("g");
  await p.keyboard.down("g");
  await p.waitForFunction(() => document.querySelector("#yqk-btn-nitro").getAttribute("aria-pressed") === "true");
  await p.evaluate(() => { asked.length = 0; window.dispatchEvent(new Event("blur")); });
  await p.keyboard.up("g");
  assert.deepEqual((await calls()).map(a => a.held), [false]);
  // 出错不重试；不能用的时候按了也不发
  await p.evaluate(() => { asked.length = 0; stub["plugin.call"] = () => { throw { code: "STALE_NITRO", message: "x" }; }; });
  await b.hover();
  await p.mouse.down();
  await p.waitForFunction(() => /松手再按一次/.test(YqkPreview.app.getState().toast?.text || ""));
  await p.waitForTimeout(650);
  await p.mouse.up();
  assert.equal((await calls()).length, 1);
  await p.evaluate(() => { delete stub["plugin.call"]; asked.length = 0; YqkPreview.mock.setNitro({ round: 6, count: 0, needed: 2, base: 1, active: false, available: false }); });
  await p.mouse.down();
  await p.mouse.up();
  assert.equal((await calls()).length, 0);
});

check("连接诊断开着才每秒问，关上就停，复制的只有后端给的摘要，小面板里也能看", async (p, act, choose) => {
  await watching(p, choose, "room");
  assert.equal(await p.locator('[data-tool="net"]').count(), 0, "旧宿主点不开");
  await p.evaluate(() => { YqkPreview.mock.setEngine("mpv"); stub["window.copy_text"] = () => ({}); });
  const asks = () => p.evaluate(() => sent("plugin.call").filter(([, d]) => d.action === "room.diagnostics").map(([, d]) => d.args));
  await p.click('#yqk-deck-right [data-tool="net"]');
  await p.waitForFunction(() => /24 ms/.test(document.querySelector(".net-rows")?.innerText || ""));
  assert.match(await p.innerText(".net-box"), /已连上\s+网络平稳，画面跟得上。[\s\S]*忽快忽慢\s+3 ms[\s\S]*缓冲\s+1 次[\s\S]*重连\s+0 次[\s\S]*自动对齐\s+3 次（跳 1，调速 2）/);
  await p.waitForTimeout(1150);
  const open = await asks();
  assert(open.length >= 2 && open.length <= 3 && open.every(a => a.room_session && !("export" in a)), JSON.stringify(open));
  await p.click('[data-net="copy"]');
  await p.waitForFunction(() => sent("window.copy_text").length === 1);
  assert.deepEqual(await p.evaluate(() => sent("window.copy_text")[0][1]), { text: "一起看连接诊断 v1\n状态：已连接\n往返：24 ms" });
  await p.keyboard.press("Escape");
  const n = (await asks()).length;
  await p.waitForTimeout(1200);
  assert.equal((await asks()).length, n);
  // 量不出来写短横，零也是有效的数
  await p.evaluate(() => { stub["plugin.call"] = () => ({ status: "reconnecting", advice_code: "offline", advice: "正在重连", rtt_ms: null, jitter_ms: 0, stalls: 0, reconnects: 2, corrections: 0 }); });
  await p.setViewportSize({ width: 360, height: 700 });
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation", { role: "panel", docked: "right", wide: true, player_visible: true, panel_visible: true, seam: 16 }));
  await p.click('.yqk-room-title [data-tool="net"]');
  await p.waitForFunction(() => /正在重连/.test(document.querySelector(".net-say")?.innerText || ""));
  assert.match(await p.innerText(".net-rows"), /往返延迟\s+—\s+忽快忽慢\s+0 ms/);
  const fit = await p.evaluate(() => { const r = document.querySelector("#yqk-tools").getBoundingClientRect(); return r.left >= 0 && r.right <= 360 && r.bottom <= 700; });
  assert.equal(fit, true);
});

check("播控栏多了按钮，窗口窄的时候也不挤出去", async (p, act, choose) => {
  await watching(p, choose, "room");
  await p.evaluate(() => { YqkPreview.mock.setEngine("mpv"); YqkPreview.mock.setNitro({ round: 1, count: 1, needed: 2, base: 1, active: false, available: true }); film({ dur: 1500, pos: 10, height: 1080 }); YqkPreview.mock.hostEvent("window.presentation", { role: "player", docked: "right", wide: true, player_visible: true, panel_visible: true }); });
  for (const width of [720, 900, 1280]) {
    await p.setViewportSize({ width, height: 520 });
    const bad = await p.evaluate(() => { const d = document.querySelector("#yqk-deck").getBoundingClientRect(), all = [...document.querySelectorAll("#yqk-deck .yqk-transport button")].filter(b => b.offsetWidth).map(b => [b.id || b.dataset.tool, b.getBoundingClientRect()]).sort((a, b) => a[1].left - b[1].left);
      return all.filter(([, r], i) => r.left < d.left || r.right > d.right + .5 || i && r.left < all[i - 1][1].right - 6).map(([name]) => name); });
    assert.deepEqual(bad, [], width + " 宽时重叠或出界");
  }
  // 单窗口带着侧栏，播控栏只有六百多宽
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation", { role: "combined", docked: "none", wide: false, player_visible: true, panel_visible: true }));
  await p.setViewportSize({ width: 980, height: 560 });
  assert.equal(await p.evaluate(() => { const d = document.querySelector("#yqk-deck").getBoundingClientRect(); return Math.max(...[...document.querySelectorAll("#yqk-deck .yqk-transport button")].filter(b => b.offsetWidth).map(b => b.getBoundingClientRect().right)) <= d.right + .5; }), true);
});

// ---------------------------------------------------------------- 播放器
const asPanel = async (p, choose, preset, engine) => {
  await choose(preset);
  await p.setViewportSize({ width: 360, height: 760 });
  await p.evaluate(engine => {
    const { mock, app } = YqkPreview, ask = mock.request;
    mock.hostEvent("window.presentation", { role: "panel", docked: "right", wide: true, player_visible: true, panel_visible: true, seam: 16 });
    if (engine) mock.setEngine(engine);
    window.asked = []; window.stub = {};
    window.sent = kind => asked.filter(([type]) => type === kind).map(([, d]) => d);
    window.toastText = () => app.getState().toast?.text || "";
    mock.request = async (type, d) => { asked.push([type, d]); return stub[type] ? stub[type](d) : ask.call(mock, type, d); };
  }, engine);
};

check("伴侣跳转未确认时等播放器回报，答题只补交一次，换票后不沿用上次的选择", async (p, act, choose) => {
  await asPanel(p, choose, "solo", "mpc-hc");
  await p.waitForSelector(".yqk-co-seek");
  await p.evaluate(async () => {
    const mock = YqkPreview.mock;
    await mock.request("control.pause", {});
    await mock.request("control.seek", { pos: 3, mode: "absolute" });
    await mock.request("window.open_replay", {});
    asked.length = 0;
    stub["replay.answer"] = () => { delete stub["replay.answer"]; throw { code: "STALE_MEDIA" }; };
    stub["replay.get"] = () => new Promise(resolve => { window.probe = resolve; });
  });
  await p.click('[data-cue-pick="1"]');
  await p.waitForFunction(() => !!window.probe);
  assert.match(await p.innerText(".cue.is-quiz small"), /正在提交/);
  await p.evaluate(async () => {
    document.querySelector("[data-cue-pick]").click();
    delete stub["replay.get"];
    probe(await YqkPreview.mock.request("replay.get", { entry: YqkPreview.app.getState().playback.entry }));
  });
  await p.waitForFunction(() => document.querySelector(".cue.is-quiz small")?.textContent.startsWith("选好了"));
  assert.deepEqual(await p.evaluate(() => sent("replay.answer").map(d => d.choice)), [1, 1]);
  await p.evaluate(async () => {
    await YqkPreview.mock.request("window.open_replay", {});
    window.probe = null;
    stub["replay.answer"] = () => { throw { code: "STALE_MEDIA" }; };
    stub["replay.get"] = () => new Promise(resolve => { window.probe = resolve; });
  });
  await p.click('[data-cue-pick="0"]');
  await p.waitForFunction(() => !!window.probe);
  await p.evaluate(async () => {
    delete stub["replay.get"];
    const next = await YqkPreview.mock.request("window.open_replay", {});
    probe(next);
  });
  assert.equal(await p.evaluate(() => sent("replay.answer").length), 3);
  assert.doesNotMatch(await p.innerText(".cue.is-quiz small"), /选好了|正在提交/);
});

check("偏好设置里能换播放器：写明正在用哪个、重启后用哪个，取消当没点，出错留着原来的，旧宿主没有这一节", async (p, act, choose) => {
  await asPanel(p, choose, "empty");
  await act("drawer-settings");
  assert.deepEqual([await p.locator(".yqk-engine").count(), await p.evaluate(() => sent("window.players").length)], [0, 0]);
  await act("drawer-close");
  await p.evaluate(() => YqkPreview.mock.setEngine("mpv"));
  await act("drawer-settings");
  await p.waitForSelector(".yqk-engine");
  const rows = () => p.locator(".yqk-engine button").evaluateAll(all => all.map(b => [b.querySelector("strong").textContent, b.getAttribute("aria-checked") === "true" ? "选中" : "", b.disabled ? "灰" : "", b.querySelector("em")?.textContent || ""].join("|")));
  const first = ["内置 mpv|选中||正在用", "电脑里的 mpv|||", "VLC|||", "MPC-HC|||", "mpv.net||灰|"], vlc = p.locator(".yqk-engine button", { hasText: "VLC" }), group = p.locator(".yqk-pref-group", { has: p.locator(".yqk-engine") });
  assert.deepEqual(await rows(), first);
  assert.doesNotMatch(await group.innerText(), /再打开|小面板/);
  // 系统的确认窗口开着时点别的没用，取消就当没点过
  await p.evaluate(() => { stub["window.choose_player"] = () => new Promise(done => { window.answer = done; }); });
  await vlc.click();
  await p.waitForFunction(() => [...document.querySelectorAll('[data-act="engine-pick"]')].every(b => b.disabled));
  await p.evaluate(() => { for (const b of document.querySelectorAll('[data-act="engine-pick"]')) b.click(); answer({ saved: false, cancelled: true, restart_required: false }); });
  await p.waitForFunction(() => !document.querySelector(".yqk-engine button").disabled);
  assert.deepEqual([await rows(), await p.evaluate(() => [sent("window.choose_player").length, toastText()])], [first, [1, ""]]);
  await p.evaluate(() => { stub["window.choose_player"] = () => { throw { code: "INVALID_PLAYER", message: "这个程序打不开" }; }; });
  await vlc.click();
  await p.waitForFunction(() => /这个程序打不开/.test(toastText()));
  assert.deepEqual(await rows(), first);
  // 选好了：不重启、不断当前影片，写明下次打开才换。只传列表里的编号
  await p.evaluate(() => { delete stub["window.choose_player"]; asked.length = 0; });
  await vlc.click();
  await p.waitForFunction(() => /重启后用/.test(document.querySelector(".yqk-engine").innerText));
  assert.deepEqual(await rows(), ["内置 mpv|||正在用", "电脑里的 mpv|||", "VLC|选中||重启后用", "MPC-HC|||", "mpv.net||灰|"]);
  assert.match(await group.innerText(), /关掉一起看再打开，就换成 VLC。现在放的不受影响。[\s\S]*网址、弹幕和放映厅要用 mpv/);
  assert.deepEqual(await p.evaluate(() => [sent("window.choose_player"), sent("window.players").length, YqkPreview.app.getState().companion]), [[{ choice: "b2".repeat(16) }], 1, false]);
  await p.locator(".yqk-engine button").first().click();
  await p.waitForFunction(() => !/重启后用/.test(document.querySelector(".yqk-engine").innerText));
  assert.deepEqual(await rows(), first);
  // 上次选的没打开、没装内置、列表读不出来，都说得清
  const reopen = async () => { await act("drawer-close"); await act("drawer-settings"); };
  await p.evaluate(() => { stub["window.players"] = () => ({ active: "mpv", builtin_active: true, fallback: true, bundled: true, saved: "vlc", candidates: [{ id: "b2".repeat(16), engine: "vlc", label: "VLC", source: "saved", supported: true, selected: true }] }); });
  await reopen();
  await p.waitForFunction(() => /上次选的没能打开，这次先用内置 mpv/.test(document.querySelector("#yqk-drawer").innerText));
  assert.deepEqual(await rows(), ["内置 mpv|||正在用", "VLC|选中||重启后用"]);
  await p.evaluate(() => { stub["window.players"] = () => ({ active: "vlc", builtin_active: false, fallback: false, bundled: false, saved: "vlc", candidates: [] }); });
  await reopen();
  await p.waitForFunction(() => /还没装，运行 Setup\.cmd/.test(document.querySelector("#yqk-drawer").innerText));
  assert.equal(await p.locator(".yqk-engine button").first().isDisabled(), true);
  await p.evaluate(() => { stub["window.players"] = () => { throw { code: "TIMEOUT", message: "等了太久" }; }; });
  await reopen();
  await p.waitForFunction(() => /等了太久，现在用的不受影响/.test(document.querySelector("#yqk-drawer").innerText));
  await p.evaluate(() => { delete stub["window.players"]; });
  await p.click('[data-value="reload"]');
  await p.waitForSelector(".yqk-engine");
});

check("外播进度条原地按下松手不跳转，下一次心跳仍更新滑块和时间", async (p, act, choose) => {
  await asPanel(p, choose, "room", "vlc");
  const slider = p.locator(".yqk-co-seek");
  await slider.waitFor();
  const tick = pos => p.evaluate(pos => {
    const { mock, app } = YqkPreview;
    mock.hostEvent("playback.updated", { ...app.getState().playback, pos, dur: 120 });
  }, pos);
  await p.evaluate(async () => { await YqkPreview.mock.request("control.pause", {}); asked.length = 0; });
  await tick(60);
  await slider.click({ modifiers: ["Shift"] });
  await p.waitForTimeout(30);
  await tick(75);
  assert.deepEqual(await p.evaluate(() => sent("control.seek")), []);
  assert.equal(await slider.inputValue(), "75");
  assert.equal(await p.innerText(".yqk-mini-bar .yqk-hero-sub"), "01:15 / 02:00");
  await slider.press("ArrowRight");
  assert.deepEqual(await p.evaluate(() => sent("control.seek")), [{ mode: "relative", pos: 5 }]);
  await p.evaluate(() => YqkPreview.mock.request("desktop.preferences", { seek_step: 15 }));
  await slider.press("Shift+ArrowLeft");
  assert.deepEqual(await p.evaluate(() => sent("control.seek").at(-1)), { mode: "relative", pos: -15, scope: "personal" });
});

check("用外部播放器时小面板当遥控：拖进度、书签、校准、定时都在面板里，只有 mpv 才有的入口收起", async (p, act, choose) => {
  await asPanel(p, choose, "room", "vlc");
  await p.waitForSelector(".yqk-co-seek");
  await p.waitForSelector('.yqk-co-tools [data-tool="marks"]');
  for (const sel of ['[data-act="go-player"]', '[data-act="go-home"]', '[data-act="drawer-url"]', '[data-act="room-osd-chat"]', "#yqk-hall-quick", "#yqk-dock-ear", ".is-panel-only > .yqk-progress-rail"])
    assert.equal(await p.locator(sel).filter({ visible: true }).count(), 0, sel);
  assert.equal(await p.innerText(".yqk-mini-bar .yqk-kicker"), "房间正在放映 · VLC");
  // 普通拖动带着大家一起跳，拖的时候先看到要去哪。按住 Shift 只动自己
  const bar = await p.locator(".yqk-co-seek").boundingBox(), y = bar.y + bar.height / 2, at = k => bar.x + bar.width * k, now = () => p.innerText(".yqk-mini-bar .yqk-hero-sub");
  await p.evaluate(() => { YqkPreview.mock.request("control.pause", {}); asked.length = 0; });
  await p.mouse.move(at(.2), y);
  await p.mouse.down();
  await p.mouse.move(at(.5), y, { steps: 4 });
  assert.match(await now(), /^(00:5[89]|01:0[0-2]) \/ 02:00$/);
  assert.equal(await p.evaluate(() => sent("control.seek").length), 0, "松手才跳");
  await p.mouse.up();
  await p.waitForFunction(() => sent("control.seek").length === 1);
  const [whole] = await p.evaluate(() => sent("control.seek"));
  assert(Math.abs(whole.pos - 60) < 3 && whole.mode === "absolute" && !("scope" in whole), JSON.stringify(whole));
  assert.equal(await p.evaluate(() => document.activeElement.classList.contains("yqk-co-seek")), false);
  await p.keyboard.down("Shift");
  await p.mouse.move(at(.5), y);
  await p.mouse.down();
  await p.mouse.move(at(.8), y, { steps: 3 });
  await p.mouse.up();
  await p.keyboard.up("Shift");
  await p.waitForFunction(() => sent("control.seek")[1]?.scope === "personal" && YqkPreview.app.getState().room.replay);
  // 三个弹层都从按钮下面打开，不出窗口
  const open = async kind => {
    await p.click('.yqk-co-tools [data-tool="' + kind + '"]');
    await settled(p);
    const [a, b] = await p.evaluate(kind => ["#yqk-tools", '.yqk-co-tools [data-tool="' + kind + '"]'].map(s => { const r = document.querySelector(s).getBoundingClientRect(); return { left: r.left, right: r.right, top: r.top, bottom: r.bottom }; }), kind);
    assert(a.top >= b.bottom && a.left >= 0 && a.right <= 360 && a.bottom <= 760, kind + JSON.stringify([a, b]));
  };
  await open("align");
  assert.equal(await p.locator(".tool-caption-tabs").count(), 0, "弹幕、字幕、音轨归外部播放器管");
  await p.mouse.click(at(.3), y);
  assert.equal(await p.locator(".align-box").isVisible(), true, "边拖边对时不收");
  await p.click('[data-align="slate"]');
  await p.waitForFunction(() => YqkPreview.app.getState().room.following && YqkPreview.app.getState().room.sourceOffset);
  await open("marks");
  assert.doesNotMatch(await p.innerText(".marks-box"), /按 B/);
  await p.click(".mark-form .primary");
  await p.waitForSelector(".mark-row");
  assert.deepEqual([await p.locator("#yqk-meter").isVisible(), /00:\d\d/.test(await p.evaluate(() => toastText()))], [false, true], "没有画面，提示不能贴到角落里");
  await open("sleep");
  assert.equal(await p.locator(".sleep-fade").count(), 0);
  await p.locator(".sleep-picks button").first().click();
  await p.waitForSelector(".yqk-sleep-chip:not([hidden])");
  assert.equal(await p.evaluate(() => sent("sleep.set").at(-1).fade_seconds), 0);
  assert(await p.locator(".yqk-mini-actions").evaluate(el => el.scrollWidth <= el.clientWidth), "倒计时出来也排得下");
  // 换回 mpv，一切照旧
  await p.keyboard.press("Escape");
  await p.evaluate(() => YqkPreview.mock.setEngine("mpv"));
  await p.waitForSelector('[data-act="drawer-url"]');
  assert.deepEqual(await p.evaluate(() => [".yqk-co-seek", ".yqk-co-tools", '[data-act="room-osd-chat"]'].map(s => document.querySelectorAll(s).length)), [0, 0, 1]);
});

test("正式页面一打开就是外部播放器：不亮放映窗，选播放器不限时，播放器没起来也能换", async t => {
  const app = path.resolve(__dirname, "../desktop/app"), errors = [];
  const c = await browser.newContext({ viewport: { width: 360, height: 760 }, locale: "zh-CN" });
  t.after(async () => { await c.close(); assert.deepEqual(errors, []); });
  c.on("weberror", e => errors.push(e.error().message));
  await c.route(/^https?:/, r => {
    const u = new URL(r.request().url());
    if (u.origin !== "https://ui.yiqikan.example") { errors.push("不应访问网络 " + u.href); return r.abort(); }
    return r.fulfill({ path: path.join(app, u.pathname) });
  });
  await c.addInitScript({ path: path.join(app, "ui/mock-client.js") });
  await c.addInitScript(() => {
    const mock = YqkMockClient.create(), hear = [], post = d => setTimeout(() => hear.forEach(f => f({ data: JSON.parse(JSON.stringify(d)) })));
    mock.loadPreset("room");
    mock.setEngine("vlc");
    window.host = { state: { bridge: true, player: true, role: "panel", docked: "right", player_visible: false, panel_visible: true }, asked: [], event: (type, payload) => post({ event: true, type, payload }) };
    mock.onEvent(e => e.type.startsWith("window.") || host.event(e.type, e.payload));
    window.chrome = { webview: { addEventListener: (name, f) => hear.push(f), async postMessage({ id, type, payload }) {
      host.asked.push([type, payload]);
      if (type === "window.choose_player") { host.answer = data => post({ id, ok: true, data }); return; }
      const mine = { "window.state": host.state, "window.compact": host.state, "window.video": null };
      try { post({ id, ok: true, data: type in mine ? mine[type] : await mock.request(type, payload) }); }
      catch (e) { post({ id, ok: false, error: { code: e.code, message: e.message } }); }
    } } };
  });
  const p = await c.newPage();
  p.setDefaultTimeout(4000);
  await p.clock.install();
  await p.goto("https://ui.yiqikan.example/index.html");
  await p.clock.runFor(1500);
  await p.waitForSelector('.yqk-co-tools [data-tool="sleep"]');
  assert.deepEqual(await p.evaluate(() => ["#yqk-osd-toggle", '[data-act="drawer-url"]', '[data-act="go-player"]', '[data-act="go-home"]'].map(s => document.querySelectorAll(s).length)), [0, 0, 0, 0]);
  assert.equal(await p.evaluate(() => host.asked.some(([t]) => ["window.hall", "window.snapshot", "window.light", "window.track"].includes(t))), false, "不问画面的事");
  await p.click('[data-act="drawer-settings"]');
  await p.clock.runFor(300);
  await p.locator(".yqk-engine button").first().click();
  await p.clock.runFor(180000);                            // 确认窗口开了三分钟
  assert.equal(await p.locator('[data-act="engine-pick"]:not(:disabled)').count(), 0, "还在等，不当作超时");
  await p.evaluate(() => host.answer({ saved: false, cancelled: true, restart_required: false }));
  await p.clock.runFor(300);
  await p.evaluate(() => host.event("window.state", { ...host.state, bridge: false, player: false }));
  await p.clock.runFor(300);
  const n = await p.evaluate(() => host.asked.filter(([t]) => t === "window.choose_player").length);
  if (!await p.locator(".yqk-engine").count()) { await p.click('[data-act="drawer-settings"]'); await p.clock.runFor(300); }
  await p.locator(".yqk-engine button").first().click();
  await p.clock.runFor(100);
  assert.equal(await p.evaluate(() => host.asked.filter(([t]) => t === "window.choose_player").length), n + 1);
});

// ---------------------------------------------------------------- 本机播放工具：章节、画面、声音早晚、逐帧、循环、解码方式、文件夹和分享文案
const OPED = [[0, "冷开场"], [92, "OP <b>晴れた日に</b>"], [182, "正片 A"], [400, "正片 B"], [402, "挨得太近"], [730, "ED"]];
const tuned = async (p, choose, preset = "solo", engine = "mpv") => {
  await watching(p, choose, preset);
  await p.evaluate(engine => {
    YqkPreview.mock.setEngine(engine);
    window.toastText = () => YqkPreview.app.getState().toast?.text || "";
    window.args = kind => asked.filter(([type]) => type === kind).map(([, { entry, ...rest }]) => rest);
  }, engine);
};
/** 同样的播放状态再报五次，页面上动了几处。 */
const redrawn = p => p.evaluate(() => {
  const seen = new MutationObserver(() => {});
  film({});
  seen.observe(document.body, { subtree: true, attributes: true, characterData: true, childList: true });
  for (let i = 0; i < 5; i++) film({});
  const n = seen.takeRecords().map(r => r.target.className || r.target.id || r.target.nodeName);
  seen.disconnect();
  return n;
});
const pasteInto = (p, sel, text) => p.evaluate(([sel, text]) => {
  const d = new DataTransfer();
  d.setData("text/plain", text);
  document.querySelector(sel).dispatchEvent(new ClipboardEvent("paste", { clipboardData: d, bubbles: true, cancelable: true }));
}, [sel, text]);

check("章节换片才读一次，刻度和名字落在进度条上，上一章先回这一章的开头，名字只当文字", async (p, act, choose) => {
  await watching(p, choose);
  await p.evaluate(list => YqkPreview.mock.setChapters(list), OPED);
  await p.waitForTimeout(80);
  assert.deepEqual(await p.evaluate(() => [sent("control.chapter").length, document.querySelectorAll(".yqk-chaps").length]), [0, 0], "旧宿主没有就不问");
  await p.evaluate(() => { YqkPreview.mock.setEngine("mpv"); window.args = kind => asked.filter(([type]) => type === kind).map(([, { entry, ...rest }]) => rest); });
  await p.waitForSelector(".yqk-chaps i", { state: "attached" });
  const dur = await p.evaluate(() => now().dur);
  assert.deepEqual(await p.locator(".yqk-chaps i").evaluateAll(all => all.map(el => +el.style.getPropertyValue("--at"))), [92, 182, 400, 730].map(s => +(s / dur).toFixed(5)), "最前面和挨得太近的不画");
  await seekTo(p, 195);
  await p.waitForFunction(() => sent("control.chapters").length === 2);      // 换了一章才再问一次片头
  await p.evaluate(() => { film({ volume: 31 }); film({ volume: 62 }); });
  await p.waitForTimeout(80);
  assert.equal(await p.evaluate(() => sent("control.chapters").length), 2);
  const track = await p.locator("#yqk-seek").boundingBox();
  await p.mouse.move(track.x + 5.5 + (track.width - 11) * (300 / dur), track.y + track.height / 2);
  await p.waitForFunction(() => /正片 A/.test(document.querySelector(".yqk-seek-tip")?.textContent));
  await p.mouse.move(600, 200);
  // 弹层：现在在哪一章亮着，标题里的标签不当网页读
  await p.click("#yqk-btn-marks");
  await p.click('#yqk-tools [data-action="chapters"]');
  assert.deepEqual(await markRows(p), ["00:00 冷开场", "01:32 OP <b>晴れた日に</b>", "03:02 正片 A", "06:40 正片 B", "06:42 挨得太近", "12:10 ED"]);
  assert.deepEqual([await p.locator(".chap-list span b").count(), await p.locator(".chap-list [aria-current] span").innerText(), await p.innerText(".chap-nav span")], [0, "正片 A", "3 / 6"]);
  assert.deepEqual(await redrawn(p), [], "章节弹层开着，重复的心跳不重画");
  const go = async (sel, n) => { await p.click(sel); await p.waitForFunction(n => args("control.chapter").length === n, n); return p.evaluate(() => args("control.chapter").at(-1)); };
  assert.deepEqual(await go('[data-chapter="previous"]', 1), { index: 2 }, "放过一会儿了，先回这一章开头");
  await p.waitForFunction(() => /^跳到 03:02 · 正片 A/.test(document.querySelector("#yqk-undo").innerText));
  assert(await p.evaluate(() => { const [a, b] = ["#yqk-undo", "#yqk-tools"].map(s => document.querySelector(s).getBoundingClientRect()); return a.left > b.right || a.bottom < b.top; }), "弹层还开着，撤销提示不躲在它下面");
  assert.deepEqual(await go('[data-chapter="previous"]', 2), { direction: "previous" });
  await p.waitForFunction(() => document.querySelector(".chap-list [aria-current] b").textContent === "01:32");
  assert.deepEqual(await go('[data-chapter="5"]', 3), { index: 5 });
  await p.waitForFunction(() => document.querySelector('[data-chapter="next"]').getAttribute("aria-disabled") === "true");
  await p.click('[data-chapter="next"]', { force: true });
  assert.equal(await p.evaluate(() => args("control.chapter").length), 3, "最后一章没有下一章");
  assert.equal(await p.evaluate(() => document.activeElement.matches("button")), false, "鼠标点过不留焦点，按空格还是暂停");
  await p.click('#yqk-tools [data-action="close"]');
  await p.keyboard.press("PageUp");
  await p.waitForFunction(() => args("control.chapter").length === 4);
  await p.click("#yqk-btn-marks");
  await p.waitForSelector(".chap-list");                    // 记得上次看的是哪一页
  // 换到没有章节的片子：页签和刻度都收起，弹层回到书签
  await p.evaluate(() => YqkPreview.mock.setChapters(null));
  await p.waitForFunction(() => !document.querySelector(".yqk-chaps i") && document.querySelector("#yqk-tools").hidden);
  await p.click("#yqk-btn-marks");
  await p.waitForSelector(".marks-box");
  assert.equal(await p.locator('#yqk-tools [data-action="chapters"]').count(), 0);
});

check("跳片头认影片自己标的章节：直接到正片，片头过了就收起，自己定了秒数就按秒跳", async (p, act, choose) => {
  await tuned(p, choose);
  const intro = p.locator("#yqk-btn-intro"), go = intro.locator("button").first(), look = () => go.evaluate(b => [b.title, b.classList.contains("lit")]);
  await p.evaluate(list => YqkPreview.mock.setChapters(list), OPED);
  await seekTo(p, 5);
  await intro.waitFor();
  assert.deepEqual(await look(), ["跳过片头，跳错了能撤销", false], "冷开场不算片头");
  await seekTo(p, 100);
  await p.waitForFunction(() => document.querySelector("#yqk-btn-intro button").classList.contains("lit"));
  assert.deepEqual(await look(), ["跳到正片 03:02，跳错了能撤销", true]);
  await go.click();
  await p.waitForFunction(() => /^跳到 03:02 · 正片/.test(document.querySelector("#yqk-undo").innerText));
  assert.deepEqual(await p.evaluate(() => args("control.skip_intro")), [{ seconds: 90, smart: true }]);
  await intro.waitFor({ state: "hidden" });                 // 才三分多钟，但片头已经放过了
  await p.click("#yqk-undo button");
  await intro.waitFor();
  await intro.locator("button").nth(1).click();
  assert.match(await p.innerText(".intro-box small"), /这部标了片头，跳到正片 03:02/);
  await p.click('[data-intro="60"]');
  assert.match(await p.innerText(".intro-box small"), /从现在的位置往后跳/);
  await p.click('.intro-box [data-intro="me"]');
  await p.waitForFunction(() => args("control.skip_intro").length === 2 && /^跳到 02:40/.test(document.querySelector("#yqk-undo").innerText));
  assert.deepEqual(await p.evaluate(() => [args("control.skip_intro")[1], localStorage.getItem("yqk.intro")]), [{ seconds: 60, smart: false }, "60"]);
  await intro.locator("button").nth(1).click();
  await p.click('[data-intro="auto"]');
  await p.fill("[name=intro]", "0");
  await p.click('.intro-box [data-intro="me"]');
  await p.waitForFunction(() => /请填 1 到 600 秒/.test(toastText()));
  assert.equal(await p.evaluate(() => args("control.skip_intro").length), 2);
});

check("大家一起跳片头：没标片头时按房间时间回来，换算成自己这边的再显示", async (p, act, choose) => {
  await tuned(p, choose, "room");
  await pushRoomState(p, { source_offset: 3 });
  await p.evaluate(() => { film({ dur: 1500, pos: 10 }); stub["control.skip_intro"] = d => ({ entry: d.entry, scope: d.scope, chapter: false, target: 97, undo: { undo_id: "c", remaining_ms: 9000, scope: d.scope, pending: false } }); });
  await p.locator("#yqk-btn-intro button").first().click();
  assert.match(await p.innerText(".intro-box small"), /片子标了片头就跳到正片，没标就往后跳 90 秒/);
  await p.click('.intro-box [data-intro="room"]');
  await p.waitForFunction(() => /^跳到 01:40，大家一起/.test(document.querySelector("#yqk-undo").innerText));
  assert.deepEqual(await p.evaluate(() => { const { seconds, smart, scope } = args("control.skip_intro")[0]; return [seconds, smart, scope]; }), [90, true, "room"]);
});

check("画面微调合并滑杆事件，保持预设，构图百分比和一键还原取播放器实际值", async (p, act, choose) => {
  await tuned(p, choose);
  await p.evaluate(() => {
    const base = { brightness: 0, contrast: -5, gamma: 1, saturation: 2, panscan: 0, zoom: 1, preset: true };
    let tuning = { ...base };
    stub["control.video_view"] = ({ entry, reset, ...patch }) => {
      tuning = reset ? { ...base } : { ...tuning, ...patch };
      return { entry, aspect: "original", rotation: 0, tuning };
    };
  });
  await p.click("#yqk-btn-brightness");
  await p.waitForSelector("#adjust-contrast");
  assert.equal(await p.inputValue("#adjust-contrast"), "-5");
  assert.match(await p.innerText("#yqk-tools"), /调色叠加在预设上/);
  await p.evaluate(() => {
    for (const [key, n] of [["contrast", 10], ["contrast", 20], ["contrast", 30], ["zoom", 135], ["panscan", 70]]) {
      const el = document.querySelector("#adjust-" + key);
      el.value = n;
      el.dispatchEvent(new Event("input", { bubbles: true }));
    }
  });
  await p.waitForFunction(() => args("control.video_view").some(x => x.panscan === .7));
  assert.deepEqual(await p.evaluate(() => args("control.video_view")), [{}, { contrast: 10 }, { contrast: 30 }, { zoom: 1.35 }, { panscan: .7 }]);
  assert.equal(await p.evaluate(() => args("control.brightness").length), 0);
  await p.click("#yqk-tools [data-action=reset]");
  await p.waitForFunction(() => document.querySelector("#adjust-contrast").value === "-5");
  assert.equal(await p.inputValue("#adjust-zoom"), "100");
  assert.deepEqual(await p.evaluate(() => args("control.video_view").at(-1)), { reset: true });
});

check("画面比例和旋转以播放器回的为准，没调成就回到原样，换片还原，亮度照旧能拖", async (p, act, choose) => {
  await tuned(p, choose);
  await p.click("#yqk-btn-brightness");
  const lit = () => p.locator(".picture-box [aria-pressed=true]").allTextContents(), pick = text => p.locator(".picture-box button", { hasText: text }).click();
  await p.waitForSelector(".picture-box [aria-pressed=true]");
  assert.deepEqual([await p.innerText("#yqk-tools strong"), await lit()], ["画面", ["原样", "不转"]]);
  await pick("16:9");
  await pick("90°");
  await p.waitForFunction(() => args("control.video_view").length === 3);
  assert.deepEqual([await p.evaluate(() => args("control.video_view")), await lit()], [[{}, { aspect: "16:9" }, { rotation: 90 }], ["16:9", "90°"]]);
  await p.evaluate(() => { stub["control.video_view"] = d => { if ("aspect" in d) throw { code: "PLAYER_UNAVAILABLE", message: "播放器没有回话" }; return { entry: d.entry, aspect: null, rotation: 0 }; }; });
  await pick("4:3");
  await p.waitForFunction(() => /播放器没有回话/.test(toastText()) && document.querySelectorAll(".picture-box [aria-pressed=true]").length === 1);
  assert.deepEqual(await lit(), ["不转"], "播放器里设过别的比例，就哪个都不亮");
  await p.evaluate(() => { delete stub["control.video_view"]; YqkPreview.mock.setChapters(null); });      // 换一部
  await p.waitForFunction(() => document.querySelectorAll(".picture-box [aria-pressed=true]").length === 2);
  assert.deepEqual(await lit(), ["原样", "不转"]);
  await p.locator("#adjust-brightness").fill("20");
  await p.waitForFunction(() => asked.some(([t, d]) => t === "control.brightness" && d.value === 20));
  await p.click('#yqk-tools [data-action="close"]');
  await p.evaluate(() => YqkPreview.mock.setEngine(null));
  await p.click("#yqk-btn-brightness");
  assert.deepEqual([await p.innerText("#yqk-tools strong"), await p.locator(".picture-box").isVisible()], ["画面亮度", false], "旧宿主照旧");
});

check("声音早晚连着点每一下都算，写清早晚，到头不再发，换片后重新问", async (p, act, choose) => {
  await tuned(p, choose);
  await p.keyboard.press("j");
  await p.click('#yqk-tools [data-action="audio"]');
  const says = text => p.waitForFunction(text => document.querySelector(".sound-box output")?.textContent === text, text), key = n => '.sound-box [data-value="' + n + '"]';
  await says("0 秒");
  assert.match(await p.innerText("#audio-list"), /这部片子下次还用这条/);
  await p.evaluate(sel => click(sel), key(0));              // 本来就是 0，归零不发
  await p.evaluate(() => { for (const n of [.1, .05, .05, -.05]) click('.sound-box [data-value="' + n + '"]'); });
  await says("晚 0.15 秒");
  await p.click(key(-0.1)); await p.click(key(-0.1));
  await says("早 0.05 秒");
  assert.deepEqual(await p.evaluate(() => args("control.audio_delay")), [{}, { step: .1 }, { step: .05 }, { step: .05 }, { step: -.05 }, { step: -.1 }, { step: -.1 }]);
  await p.click(key(0));
  await says("0 秒");
  assert.deepEqual(await p.evaluate(() => args("control.audio_delay").at(-1)), { reset: true });
  await p.evaluate(() => { stub["control.audio_delay"] = d => ({ entry: d.entry, delay: 9.95 }); });
  await p.click(key(0.05));
  await says("晚 9.95 秒");
  assert.deepEqual(await p.locator(".sound-box output").evaluate(el => [el.offsetHeight < 26, el.scrollWidth <= el.clientWidth]), [true, true], "数字不折行，也不顶到按钮");
  assert.deepEqual(await p.locator('.sound-box [data-tune][aria-disabled="true"]').evaluateAll(all => all.map(b => b.textContent)), ["+0.1"]);
  const n = await p.evaluate(() => args("control.audio_delay").length);
  await p.click(key(0.1), { force: true });
  assert.equal(await p.evaluate(() => args("control.audio_delay").length), n);
  assert.equal(await p.evaluate(() => document.activeElement.matches("button")), false);
  // 读不到就不摆一排按了没用的
  await p.click('#yqk-tools [data-action="subtitles"]');
  await p.evaluate(() => { stub["control.audio_delay"] = () => { throw { code: "PLAYER_UNAVAILABLE", message: "无法读取声音延迟" }; }; });
  await p.click('#yqk-tools [data-action="audio"]');
  await p.waitForFunction(() => /无法读取声音延迟/.test(toastText()) && !document.querySelector(".sound-box [data-tune=delay]"));
});

check("两条字幕上下各放一条：右边一点就叠上去，再点收起来；弹幕占着时说明白，别处刚换过就重新读", async (p, act, choose) => {
  await tuned(p, choose);
  await p.keyboard.press("j");
  const up = n => `#subtitle-list [data-second="${n}"]`, sent2 = () => p.evaluate(() => args("control.secondary_subtitle"));
  await p.waitForSelector(up(2));
  assert.deepEqual([await p.locator("[data-second]").count(), await p.innerText(up(2)), await p.getAttribute(up(2), "aria-label")], [1, "放上方", "同时放在画面上方：2 · 日语 · SUBRIP"], "正当主字幕的那条不用叠");
  await p.click(up(2));
  await p.waitForSelector(up(2) + "[aria-pressed=true]");
  assert.deepEqual([await sent2(), await p.innerText(up(2)), await p.locator('[data-track="2"]').isDisabled()], [[{ id: 2 }], "在上方", true], "叠在上面的那条不能同时当主字幕");
  assert.match(await p.innerText("#yqk-meter"), /上下各一条字幕/);
  await p.focus(up(2));
  await p.keyboard.press("Enter");
  await p.waitForSelector(up(2) + "[aria-pressed=false]:focus");
  assert.deepEqual(await sent2(), [{ id: 2 }, { id: null }]);
  // 点下去才发现弹幕刚占上：说一声，换成最新的样子，不替人关弹幕，也不重发
  await p.evaluate(() => { stub["control.secondary_subtitle"] = () => { delete stub["control.secondary_subtitle"]; stub["control.subtitles"] = async () => { delete stub["control.subtitles"]; return { ...await YqkPreview.mock.request("control.subtitles", {}), secondary_blocked: true }; }; throw { code: "SUBTITLE_BUSY", message: "弹幕正在使用字幕轨，请先停用弹幕再设置第二字幕" }; }; });
  await p.click(up(2));
  await p.waitForFunction(() => /停用弹幕/.test(document.querySelector("#subtitle-list").innerText) && !document.querySelector("[data-second]"));
  assert.match(await p.evaluate(() => toastText()), /弹幕正在使用字幕轨/);
  assert.deepEqual([(await sent2()).length, await p.locator("#subtitle-list [data-track]").count()], [3, 2]);
  // 旧版后端不会这一样：一点痕迹都没有
  await p.evaluate(() => { delete YqkPreview.app.getState().player.capabilities.secondary_subtitle; });
  await p.keyboard.press("Escape");
  await p.keyboard.press("j");
  await p.waitForSelector('#subtitle-list [data-track="1"]');
  assert.deepEqual([await p.locator("[data-second]").count(), /上方|各放一条/.test(await p.innerText("#subtitle-list"))], [0, false]);
});

check("夜里小声看和本机音轨：打开时先问再写，换片重新问；挑好的音轨马上在列表里，取消就当没点", async (p, act, choose) => {
  await tuned(p, choose);
  await p.evaluate(() => { stub["control.loudness"] = d => { if ("enabled" in d) window.night = d.enabled; return { entry: d.entry, enabled: Boolean(window.night) }; }; });
  await p.keyboard.press("j");
  await p.click('#yqk-tools [data-action="audio"]');
  const night = p.locator("[data-tune=loud]"), asks = () => p.evaluate(() => args("control.loudness"));
  await p.waitForFunction(() => document.querySelector("[data-tune=loud]")?.textContent === "开启");
  assert.deepEqual([await asks(), await night.getAttribute("aria-disabled")], [[{}], null]);
  await night.click();
  await p.waitForFunction(() => document.querySelector("[data-tune=loud]").textContent === "已开启");
  assert.deepEqual([(await asks()).at(-1), await night.getAttribute("aria-pressed"), await p.evaluate(() => sent("window.volume").length + sent("control.volume").length)], [{ enabled: true }, "true", 0], "不去动音量");
  // 换了片：开关跟着播放器走，重新问一遍
  await p.keyboard.press("Escape");
  await p.evaluate(() => YqkPreview.mock.setLocal({}));
  await p.keyboard.press("j");
  await p.click('#yqk-tools [data-action="audio"]');
  await p.waitForFunction(() => document.querySelector("[data-tune=loud]")?.textContent === "已开启");
  assert.deepEqual((await asks()).at(-1), {});
  // 被用户自己的滤镜占着：原样说，不改
  await p.evaluate(() => { stub["control.loudness"] = () => { throw { code: "AUDIO_FILTER_BUSY", message: "夜间均衡滤镜被其他设置占用，已保留原设置" }; }; });
  await night.click();
  await p.waitForFunction(() => /已保留原设置/.test(toastText()));
  assert.equal(await night.textContent(), "已开启");
  // 本机音轨
  await p.evaluate(() => { stub["window.open_audio"] = () => ({ cancelled: true }); });
  assert.equal(await p.locator("#audio-list [data-voice]").count(), 2);
  await p.click("[data-tune=voice]");
  await p.waitForTimeout(60);
  assert.equal(await p.locator("#audio-list [data-voice]").count(), 2);
  await p.evaluate(() => { delete stub["window.open_audio"]; });
  await p.click("[data-tune=voice]");
  await p.waitForSelector('#audio-list [data-voice="3"][aria-pressed=true]');
  assert.deepEqual(await p.evaluate(() => args("window.open_audio")), [{}, {}], "路径不经过网页");
});

check("截图：S 复制、Shift + S 存成图片，按钮在画面设置里；复制不了的旧宿主只存，锁住时不截", async (p, act, choose) => {
  await tuned(p, choose);
  const shots = () => p.evaluate(() => args("control.screenshot"));
  await p.keyboard.press("s");
  await p.waitForFunction(() => /复制好了/.test(document.querySelector("#yqk-meter").textContent));
  await p.keyboard.press("Shift+S");
  await p.waitForFunction(() => /screenshots：Yiqikan-\d{8}-\d{6}-[0-9a-f]{12}\.png/.test(toastText()));
  assert.deepEqual(await shots(), [{ clipboard: true }, {}]);
  await p.click("#yqk-btn-brightness");
  assert.deepEqual(await p.locator(".picture-box [data-tune=copy], .picture-box [data-tune=save]").allInnerTexts(), ["复制", "存成图片"]);
  assert.equal(await p.getAttribute("[data-tune=copy]", "aria-pressed"), null, "是动作，不是开关");
  await p.click("[data-tune=save]");
  await p.evaluate(() => { stub["control.screenshot"] = () => { throw { code: "BUSY", message: "正在复制上一张截图" }; }; });
  await p.click("[data-tune=copy]");
  await p.waitForFunction(() => /正在复制上一张截图/.test(toastText()));
  assert.equal((await shots()).length, 4);
  await p.evaluate(() => { delete stub["control.screenshot"]; YqkPreview.mock.hostEvent("window.presentation", { screenshot_clipboard: false }); });
  await p.keyboard.press("Escape");
  await p.click("#yqk-btn-brightness");
  assert.equal(await p.locator("[data-tune=copy]").count(), 0);
  await p.keyboard.press("Escape");
  await p.keyboard.press("s");
  await p.waitForFunction(() => args("control.screenshot").length === 5);
  assert.deepEqual((await shots()).at(-1), {});
  await p.keyboard.press("l");
  await p.keyboard.press("s");
  await p.waitForTimeout(60);
  assert.equal((await shots()).length, 5);
});

check("下一集：一部片子只问一次，点了才放；放完提一句，跟着房间、在线影片不问，文件变了重新问但不替人点", async (p, act, choose) => {
  const EP = { available: true, title: "夜航星 <b>06</b>.mkv", episode: 6 }, ready = (p, more = {}) => p.evaluate(([EP, more]) => {
    window.token = 0;
    stub["control.next_episode"] = d => d.token ? (window.went = d.token, { status: "loaded" }) : { entry: d.entry, ...EP, token: String(++window.token).repeat(32) };
    YqkPreview.mock.setLocal(more);
  }, [EP, more]);
  await tuned(p, choose);
  assert.equal(await p.locator("#yqk-btn-next").isVisible(), false, "没有接着的那集就不摆");
  await ready(p);
  await p.locator("#yqk-btn-next").waitFor();
  assert.equal(await p.getAttribute("#yqk-btn-next", "title"), "下一集：夜航星 <b>06</b>.mkv（N）");
  const asked = () => p.evaluate(() => args("control.next_episode").filter(d => !d.token).length), was = await asked();
  await p.evaluate(() => { for (let i = 0; i < 5; i++) film({ pos: 100 + i }); });
  assert.equal(await asked(), was, "不反复问");
  assert.equal(await p.locator("#yqk-btn-next.lit").count(), 0);
  // 快放完时亮起来，放完提一句
  await p.evaluate(() => film({ pos: now().dur - 30 }));
  await p.waitForSelector("#yqk-btn-next.lit");
  await p.evaluate(() => film({ pos: now().dur, ended: true, paused: true }));
  await p.waitForSelector("#yqk-ending [data-act=ending-episode]");
  assert.deepEqual(await p.evaluate(() => [/夜航星 <b>06<\/b>/.test(document.querySelector("#yqk-ending strong").textContent), document.querySelectorAll("#yqk-ending strong b").length, toastText()]), [true, 0, ""], "由片尾的小卡来说，不再另弹一条");
  assert.equal(await p.evaluate(() => window.went), undefined, "不点就不放");
  // 文件夹里刚变过
  await p.evaluate(() => { const ask = stub["control.next_episode"]; stub["control.next_episode"] = d => { if (d.token) { stub["control.next_episode"] = ask; throw { code: "STALE_MEDIA", message: "下一集已变更，请重新确认" }; } return ask(d); }; });
  await p.keyboard.press("n");
  await p.waitForFunction(n => /看一眼再点/.test(toastText()) && args("control.next_episode").filter(d => !d.token).length === n + 1, was);
  assert.equal(await p.evaluate(() => window.went), undefined);
  await p.waitForSelector("#yqk-btn-next:not([hidden])");
  await p.click("#yqk-btn-next");
  await p.waitForFunction(() => window.went === String(window.token).repeat(32));
  // 提示挂着时换了片，那句就不算数了
  await p.evaluate(() => { film({ ended: false }); film({ ended: true }); });
  await p.waitForSelector("#yqk-ending [data-act=ending-episode]");
  await p.evaluate(() => film({ entry: 8999, ended: false, pos: 3 }));
  await p.waitForSelector("#yqk-ending", { state: "hidden" });
  await p.locator("#yqk-btn-next").waitFor();
  // 在线影片不问；跟着房间不问，自己看时才问
  const quiet = async more => { const n = await asked(); await p.evaluate(more => film(more), more); await p.waitForTimeout(60); return [await asked() - n, await p.locator("#yqk-btn-next").isVisible()]; };
  assert.deepEqual(await quiet({ entry: 9001, kind: "url", ended: false, pos: 5 }), [0, false]);
  assert.deepEqual(await quiet({ entry: 9002, kind: "file" }), [1, true]);
  // 真后端放在线影片时不说种类：别沿用上一部的「本机影片」
  await p.evaluate(() => { const { kind, ...rest } = now(); YqkPreview.mock.hostEvent("playback.updated", rest); });
  assert.equal(await p.evaluate(() => now().kind), "file", "同一部的心跳里没带，还是它");
  await p.evaluate(() => { const { kind, ...rest } = now(); YqkPreview.mock.hostEvent("playback.updated", { ...rest, entry: 9003 }); });
  assert.equal(await p.evaluate(() => now().kind), "");
});

check("下一集在外部播放器的小面板里也有；跟着房间时收起来", async (p, act, choose) => {
  await asPanel(p, choose, "solo", "vlc");
  await p.evaluate(() => { stub["control.next_episode"] = d => d.token ? { status: "loaded" } : { entry: d.entry, available: true, title: "EP2.mkv", episode: 2, token: "a".repeat(32) }; YqkPreview.mock.setLocal({}); });
  const chip = p.locator('.yqk-mini-actions [data-tool="next"]');
  await chip.waitFor();
  assert.equal(await chip.getAttribute("title"), "下一集：EP2.mkv");
  await chip.click();
  await p.waitForFunction(() => sent("control.next_episode").some(d => d.token === "a".repeat(32)));
  await p.locator("body").press("Control+n");
  await p.evaluate(() => {
    const box = document.body.appendChild(document.createElement("input"));
    box.focus();
    box.dispatchEvent(new KeyboardEvent("keydown", { key: "n", bubbles: true }));
    box.remove();
  });
  assert.equal(await p.evaluate(() => sent("control.next_episode").filter(d => d.token).length), 1);
  await p.locator("body").press("n");
  await p.waitForFunction(() => sent("control.next_episode").filter(d => d.token).length === 2);
  const n = await p.evaluate(() => sent("control.next_episode").length);
  await choose("room");
  await p.waitForTimeout(80);
  await p.locator("body").press("n");
  assert.deepEqual([await p.evaluate(() => sent("control.next_episode").length), await chip.count()], [n, 0]);
});

check("导入播放列表：照原来的顺序加进片单，取消不出声，在线清单给个去处", async (p, act, choose) => {
  await tuned(p, choose);
  const open = async () => { if (!await p.evaluate(() => YqkPreview.app.getState().drawer)) await act("drawer-open"); await p.click('[data-act="pick-playlist"]'); await p.waitForTimeout(60); };
  await p.evaluate(() => { stub["window.open_playlist"] = () => ({ cancelled: true }); });
  await open();
  assert.deepEqual([await p.evaluate(() => toastText()), await p.evaluate(() => YqkPreview.app.getState().drawer.type)], ["", "open"]);
  await p.evaluate(() => { stub["window.open_playlist"] = () => ({ playlist: true, cancelled: false, added: 0, duplicates: 4, total: 9, rev: 7 }); });
  await open();
  assert.match(await p.evaluate(() => toastText()), /这份播放列表里的影片都已经在片单里了/);
  await p.evaluate(() => { stub["window.open_playlist"] = () => { throw { code: "HLS_PLAYLIST", message: "不能将 HLS 流媒体清单导入我的片单" }; }; });
  await open();
  assert.match(await p.evaluate(() => toastText()), /直接粘贴那个网址就能看/);
  await p.click('[class*=toast] [data-act="drawer-url"]');
  assert.equal(await p.evaluate(() => YqkPreview.app.getState().drawer.type), "url");
  assert.deepEqual(await p.evaluate(() => args("window.open_playlist")), [{}, {}, {}]);
});

check("旧伴侣没有字幕能力时收起入口，重新连接后只恢复一个按钮", async (p, act, choose) => {
  await asPanel(p, choose, "solo", "vlc");
  const button = p.locator(".yqk-co-tools [data-tool=subtitles]");
  await button.waitFor();
  await p.evaluate(async () => {
    const mock = YqkPreview.mock, { snapshot } = await mock.request("hello");
    delete snapshot.player.capabilities.subtitles;
    mock.hostEvent("state.snapshot", snapshot);
  });
  await button.waitFor({ state: "detached" });
  assert.equal(await p.evaluate(() => sent("control.subtitles").length), 0);
  await p.evaluate(() => { YqkPreview.mock.setEngine("vlc"); YqkPreview.mock.setEngine("vlc"); });
  await button.waitFor();
  assert.equal(await button.count(), 1);
});

for (const [engine, hint, asks] of [["vlc", "声音早晚", ["control.audio_delay"]], ["mpc-hc", "音轨", ["control.audio_tracks"]], ["mpc-be", "音轨", ["control.audio_tracks"]]]) {
  check("外部播放器的内置字幕可以切换和收起，延迟只给支持它的播放器：" + engine, async (p, act, choose) => {
    await asPanel(p, choose, "room", engine);
    await p.setViewportSize({ width: 320, height: 650 });
    const btn = p.locator(".yqk-co-tools [data-tool=subtitles]");
    await btn.click();
    await p.click('[data-track="2"]');
    await p.waitForSelector('[data-track="2"][aria-pressed=true]');
    const toggle = p.locator("[data-action=subtitle-toggle]");
    await toggle.click();
    await p.waitForSelector("[data-action=subtitle-toggle][aria-pressed=false]");
    await toggle.click();
    await p.waitForSelector("[data-action=subtitle-toggle][aria-pressed=true]");
    const delays = engine === "vlc";
    assert.equal(await p.locator("[data-action=subtitle-open],[data-action=recode],[data-second]").count(), 0);
    assert.equal(await p.locator(".tool-sub-shift").count(), Number(delays));
    if (delays) {
      await p.click('[data-shift="-0.1"]');
      await p.waitForFunction(() => document.querySelector("#subtitle-list output").textContent === "早 0.1 秒");
      await p.click('[data-shift="0"]');
      await p.waitForFunction(() => document.querySelector("#subtitle-list output").textContent === "0 秒");
    }
    assert.deepEqual(await p.evaluate(() => sent("control.subtitle").map(({ entry, ...arg }) => arg)),
      [{ id: 2 }, { visible: false }, { visible: true }, ...(delays ? [{ step: -.1 }, { reset: true }] : [])]);
    const box = await p.locator("#yqk-tools").boundingBox();
    assert(box.x >= 0 && box.x + box.width <= 320 && box.y + box.height <= 650, JSON.stringify(box));
    await p.click("#yqk-tools [data-action=close]");
    await p.evaluate(() => { stub["control.subtitles"] = () => ({ entry: YqkPreview.app.getState().playback.entry, tracks: [] }); });
    await btn.click();
    await p.waitForSelector("#subtitle-list small");
    assert.match(await p.innerText("#subtitle-list"), /没有可选的内置字幕/);
    assert.equal(await p.locator("[data-action=subtitle-open], [data-shift], [data-track]").count(), 0);
  });
  check("外部播放器的声音按钮只摆它会的：" + engine, async (p, act, choose) => {
    await asPanel(p, choose, "room", engine);
    const b = p.locator('.yqk-co-tools [data-tool="audio"]');
    await b.waitFor();
    assert.equal(await b.getAttribute("title"), hint);
    await b.click();
    await p.waitForSelector(engine === "vlc" ? '.sound-box [data-tune]' : '#audio-list [data-voice]');
    assert.deepEqual([await p.locator(".sound-box").isVisible(), await p.locator("#audio-list").count()], engine === "vlc" ? [true, 0] : [false, 1]);
    assert.deepEqual(await p.evaluate(() => [...new Set(asked.map(([t]) => t).filter(t => /^control\.(audio|hwdec|chapter|video_view|frame|ab_)/.test(t)))]), asks, "不会的一样都不问");
    if (engine === "vlc") {
      await p.click('.sound-box [data-value="-0.05"]');
      await p.waitForFunction(() => document.querySelector(".sound-box output").textContent === "早 0.05 秒");
    } else {
      assert.match(await p.innerText("#audio-list"), /只换自己这边的声音，换片后恢复默认/);
      await p.click('#audio-list [aria-pressed="false"]');
      await p.waitForFunction(() => sent("control.audio_track").length === 1);
    }
    const box = await p.locator("#yqk-tools").boundingBox();
    assert(box.x >= 0 && box.x + box.width <= 360 && box.y + box.height <= 760, JSON.stringify(box));
    await p.keyboard.press("Escape");
    await act("drawer-settings");
    await p.waitForSelector(".yqk-engine");
    assert.equal(await p.locator(".yqk-hwdec").count(), 0);
  });
}

check("逐帧和循环：圈好两头才发，进度条上标出来，换片就清掉，输入文字时不抢键", async (p, act, choose) => {
  await tuned(p, choose);
  await seekTo(p, 10);
  await p.click("#yqk-btn-rate");
  await p.waitForSelector(".play-box output");
  assert.equal(await p.innerText(".play-box output"), "00:10.00");
  await p.click('[data-tune="frame"][data-value="1"]');
  await p.keyboard.press("Comma");
  await p.waitForFunction(() => args("control.frame_step").length === 2);
  assert.deepEqual(await p.evaluate(() => args("control.frame_step")), [{ step: 1 }, { step: -1 }]);
  const band = () => p.evaluate(() => { const el = document.querySelector(".yqk-loop"); return el && !el.hidden ? [el.classList.contains("half"), ...["--a", "--b"].map(k => Math.round(el.style.getPropertyValue(k) * now().dur * 10) / 10)] : null; });
  await p.keyboard.press("BracketRight");
  await p.waitForFunction(() => /先定起点/.test(document.querySelector("#yqk-meter").textContent));
  await p.click('[data-tune="a"]');
  assert.deepEqual([await band(), await p.innerText('[data-tune="a"]')], [[true, 10, 10], "00:10.0"]);
  await seekTo(p, 4);
  await p.keyboard.press("BracketRight");
  await p.waitForFunction(() => /终点要在起点后面/.test(document.querySelector("#yqk-meter").textContent));
  await seekTo(p, 22.5);
  assert.deepEqual(await p.evaluate(() => args("control.ab_loop")), [{}], "只圈了一头，还没告诉播放器");
  await p.keyboard.press("BracketRight");
  await p.waitForFunction(() => args("control.ab_loop").length === 2 && now().pos === 10);
  assert.deepEqual([await p.evaluate(() => args("control.ab_loop")[1]), await band()], [{ a: 10, b: 22.5 }, [false, 10, 22.5]]);
  assert.match(await p.innerText(".play-box small"), /正在循环这一段/);
  assert.deepEqual(await redrawn(p), [], "循环着、弹层开着，重复的心跳也不重画");
  // 改起点：比终点还晚就重新圈，先停掉旧的
  await seekTo(p, 30);
  await p.keyboard.press("BracketLeft");
  await p.waitForFunction(() => args("control.ab_loop").length === 3);
  assert.deepEqual([await p.evaluate(() => args("control.ab_loop")[2]), await band()], [{ clear: true }, [true, 30, 30]]);
  await seekTo(p, 40);
  await p.keyboard.press("BracketRight");
  await p.waitForFunction(() => args("control.ab_loop").length === 4);
  await p.keyboard.press("Backslash");
  await p.waitForFunction(() => args("control.ab_loop").length === 5);
  assert.deepEqual([await p.evaluate(() => args("control.ab_loop")[4]), await band()], [{ clear: true }, null]);
  // 没调成：说一声，不留下假的标记
  await p.keyboard.press("BracketLeft");
  await seekTo(p, 50);
  await p.evaluate(() => { stub["control.ab_loop"] = () => { throw { code: "NOT_SEEKABLE", message: "当前片源不支持循环" }; }; });
  await p.keyboard.press("BracketRight");
  await p.waitForFunction(() => /不支持循环/.test(toastText()) && document.querySelector(".yqk-loop").classList.contains("half"));
  await p.evaluate(() => { delete stub["control.ab_loop"]; YqkPreview.mock.setChapters(null); });
  await p.waitForFunction(() => document.querySelector(".yqk-loop").hidden && document.querySelector('[data-tune="a"]').textContent === "起点");
  // 打字和锁定时这些键不管用
  await p.click('#yqk-tools [data-action="close"]');
  await p.evaluate(() => { asked.length = 0; });
  await p.focus("#yqk-chat-input").catch(() => {});
  await p.evaluate(() => { const i = document.createElement("input"); i.id = "fake"; document.body.append(i); i.focus(); });
  for (const k of ["Comma", "BracketLeft", "PageDown"]) await p.keyboard.press(k);
  await p.evaluate(() => document.querySelector("#fake").remove());
  await p.keyboard.press("l");
  for (const k of ["Period", "BracketLeft", "PageDown"]) await p.keyboard.press(k);
  assert.deepEqual(await p.evaluate(() => [sent("control.frame_step").length, sent("control.ab_loop").length, sent("control.chapter").length, document.querySelector(".yqk-loop").hidden]), [0, 0, 0, true]);
  await p.keyboard.press("l");
});

check("跟着房间时逐帧和循环先收着，说清楚怎么用；自己看了才行，回到房间就停", async (p, act, choose) => {
  await tuned(p, choose, "room");
  await p.click("#yqk-btn-rate");
  await p.waitForSelector(".play-box output");
  assert.deepEqual([await p.locator('.play-box [aria-disabled="true"]').count(), await p.innerText(".play-box small")], [5, "跟着房间时用不了，先点「自己看」。"]);
  await p.click('[data-tune="frame"][data-value="1"]', { force: true });
  await p.waitForFunction(() => /跟着房间时用不了/.test(document.querySelector("#yqk-meter").textContent));
  for (const k of ["Comma", "BracketLeft", "BracketRight"]) await p.keyboard.press(k);
  assert.deepEqual(await p.evaluate(() => [args("control.frame_step").length, args("control.ab_loop").filter(d => Object.keys(d).length).length, YqkPreview.app.getState().room.following]), [0, 0, true], "不替人离开房间");
  await pushRoomState(p, { following: false, private: true });
  await p.waitForFunction(() => document.querySelector('[data-tune="a"]').getAttribute("aria-disabled") === "false");
  await seekTo(p, 5);
  await p.keyboard.press("BracketLeft");
  await seekTo(p, 9);
  await p.keyboard.press("BracketRight");
  await p.waitForFunction(() => args("control.ab_loop").some(d => d.b === 9) && !document.querySelector(".yqk-loop").hidden);
  await pushRoomState(p, { following: true, private: false });
  await p.waitForFunction(() => document.querySelector(".yqk-loop").hidden && document.querySelector('[data-tune="a"]').textContent === "起点");
});

check("解码方式选了马上换，写的是播放器实际在用的，显卡解不了会说退回软解", async (p, act, choose) => {
  await tuned(p, choose);
  await act("drawer-settings");
  const line = text => p.waitForFunction(text => document.querySelector(".yqk-hwdec small").textContent.includes(text), text, { timeout: 5000 }), on = () => p.innerText(".yqk-hwdec .on");
  await line("由显卡来（D3D11VA）");
  await p.waitForSelector(".yqk-engine");
  assert.equal(await on(), "自动");
  await p.evaluate(() => { document.querySelector(".yqk-engine").dataset.same = "1"; });
  await p.click('.yqk-hwdec [data-value="no"]');
  await line("正在切换…");
  await line("这部正在软解，由处理器来");
  assert.deepEqual([await on(), await p.evaluate(() => args("control.hwdec").filter(d => d.mode)), await p.locator('.yqk-engine[data-same]').count()], ["软解", [{ mode: "no" }], 1], "只改这一小块，不重画整页");
  const n = await p.evaluate(() => args("control.hwdec").length);
  await p.click('.yqk-hwdec [data-value="no"]');            // 已经是它了
  assert.equal(await p.evaluate(() => args("control.hwdec").filter(d => d.mode).length), 1);
  await p.evaluate(() => { stub["control.hwdec"] = d => ({ mode: "d3d11va", active: d.mode ? null : "no" }); });
  await p.click('.yqk-hwdec [data-value="d3d11va"]');
  await line("显卡解不了这部，已经退回软解");
  await p.evaluate(() => { stub["control.hwdec"] = d => { if (d.mode) throw { code: "STORAGE_ERROR", message: "没有写进设置" }; return { mode: "d3d11va", active: "no" }; }; });
  await p.click('.yqk-hwdec [data-value="auto-safe"]');
  await p.waitForFunction(() => /没有写进设置/.test(toastText()) && document.querySelector(".yqk-hwdec .on")?.textContent === "强制硬解");
  assert(await p.evaluate(() => args("control.hwdec").length) > n);
  // 没放片时不猜
  await act("drawer-close");
  await p.evaluate(() => { stub["control.hwdec"] = () => ({ mode: "auto-safe", active: null }); film({ loaded: false }); });
  await act("drawer-settings");
  await line("放片时这里会写明实际用的是哪种");
});

check("整季导入只请宿主选文件夹，取消不出声，写清加了几部；旧宿主没有入口", async (p, act, choose) => {
  await asPanel(p, choose, "empty");
  assert.equal(await p.locator('[data-act="pick-folder"]').count(), 0);
  await p.evaluate(() => YqkPreview.mock.setEngine("mpv"));
  const hero = p.locator('.yqk-empty-hero [data-act="pick-folder"]');
  await hero.waitFor();
  await p.evaluate(() => { stub["window.open_folder"] = () => new Promise((yes, no) => { window.chosen = { yes, no }; }); });
  await hero.click(); await hero.click();
  assert.deepEqual(await p.evaluate(() => sent("window.open_folder")), [{}], "选着的时候不开第二个，也不带路径");
  await p.evaluate(() => chosen.yes({ cancelled: true }));
  await p.waitForTimeout(60);
  assert.equal(await p.evaluate(() => toastText()), "");
  await hero.click();
  await p.evaluate(() => chosen.no({ code: "FOLDER_LIMIT", message: "这个文件夹里的影片太多，一次最多 200 部" }));
  await p.waitForFunction(() => /一次最多 200 部/.test(toastText()));
  await p.evaluate(() => { delete stub["window.open_folder"]; });
  await hero.click();
  await p.waitForFunction(() => /我的片单加了 3 部，另外 1 部本来就在里面/.test(toastText()));
  assert.equal(await p.evaluate(() => sent("open").length + sent("queue.select").length), 0, "只加，不开始播放");
  assert.deepEqual(await p.evaluate(() => [...document.querySelectorAll(".yqk-row-title")].slice(-3).map(e => [e.textContent, e.title])),
    [["本机影片 #1373", "#13733e0e3f61197f"], ["本机影片 #1817", "#1817bfbcfe806cbf"], ["本机影片 #5d43", "#5d4345593f307ceb"]], "藏着的文件名只露一小截代号");
  // 片单不空以后从「添加影片」里进。外部播放器也能导，网址就不摆了
  await p.evaluate(() => { YqkPreview.mock.setEngine("vlc"); stub["window.open_folder"] = () => ({ cancelled: false, added: 0, duplicates: 4, total: 4, rev: 9 }); });
  await act("drawer-open");
  assert.equal(await p.locator('#yqk-drawer [data-act="drawer-url"]').count(), 0);
  await p.click('#yqk-drawer [data-act="pick-folder"]');
  await p.waitForFunction(() => /都已经在片单里了/.test(toastText()) && document.querySelector("#yqk-drawer").hidden);
});

check("批量粘贴先勾选，房间只提交当前预览的下标，关闭或重贴不会沿用旧选择", async (p, act, choose) => {
  await asPanel(p, choose, "room");
  await p.evaluate(() => YqkPreview.mock.setEngine("mpv"));
  await act("drawer-url");
  const input = "#yqk-url-input", box = p.locator(input);
  await pasteInto(p, input, "BV1xx411c7mD\nhttps://b23.tv/a?sig=hidden\nBV1xx411c7mD");
  await p.waitForSelector(".links-list");
  assert.equal(await box.inputValue(), "");
  assert.doesNotMatch(await p.innerText(".link-batch"), /sig=hidden/);
  assert.equal(await p.isVisible('#yqk-form-url [type="submit"]'), false);
  await p.click(".links-head button");
  assert.equal(await p.isDisabled('[data-links="room"]'), true);
  await p.click(".links-list label:nth-child(2)");
  await p.click('[data-links="room"]');
  await p.waitForFunction(() => sent("link.add").length === 1);
  const got = await p.evaluate(() => sent("link.add")[0]);
  assert.deepEqual(got.indices, [2]);
  assert.equal(got.target, "room");
  assert.ok(got.room_session && got.token && !("text" in got) && !("items" in got));
  await box.fill("https://b23.tv/c");
  assert.equal(await p.locator(".link-batch").count(), 0);
  assert.equal(await p.isVisible('#yqk-form-url [type="submit"]'), true);
  await p.evaluate(() => { stub["link.preview"] = () => new Promise(done => { window.oldPreview = done; }); });
  await pasteInto(p, input, "BV1xx411c7mD BV17Ky6zqETA");
  await box.fill("https://b23.tv/new");
  await p.evaluate(() => oldPreview({ items: [] }));
  await p.waitForTimeout(70);
  assert.equal(await box.inputValue(), "https://b23.tv/new");
  assert.equal(await p.locator(".link-batch").count(), 0);
});

check("批量粘贴 50 条可逐条键盘选择，窄面板不溢出，失效后不重试", async (p, act, choose) => {
  await asPanel(p, choose, "room");
  await p.setViewportSize({ width: 320, height: 638 });
  await p.evaluate(() => {
    YqkPreview.mock.setEngine("mpv");
    stub["link.preview"] = () => ({ token: "opaque", can_share: false, room_session: "room",
      items: Array.from({ length: 50 }, (_, n) => ({ index: n + 1, url: "https://b23.tv/" + "x".repeat(60) + n, short: true })) });
    stub["link.add"] = () => { throw { code: "STALE_LIST" }; };
  });
  await act("drawer-url");
  await pasteInto(p, "#yqk-url-input", "https://b23.tv/a，https://b23.tv/b");
  await p.waitForSelector(".link-batch");
  assert.ok(await p.isDisabled('[data-links="room"]'));
  assert.ok(await p.evaluate(() => [...document.querySelectorAll(".links-list,.link-batch")].every(el => el.scrollWidth <= el.clientWidth)));
  await p.locator(".links-list input").last().press("Space");
  assert.equal(await p.locator(".links-list input:checked").count(), 49);
  await p.click('[data-links="personal"]');
  await p.waitForFunction(() => /重新粘贴/.test(document.querySelector(".yqk-url-said").innerText));
  assert.equal(await p.isDisabled('[data-links="personal"]'), true);
});

check("分享文案和 BV 号粘进链接框就取出网址，照旧要人点；认不出说明白，普通网址不多问", async (p, act, choose) => {
  await asPanel(p, choose, "room");
  await act("drawer-url");
  assert.equal(await p.getAttribute("#yqk-url-input", "type"), "url", "旧宿主只收网址");
  await act("drawer-close");
  await p.evaluate(() => YqkPreview.mock.setEngine("mpv"));
  await act("drawer-url");
  const box = p.locator("#yqk-url-input"), said = text => p.waitForFunction(text => document.querySelector(".yqk-url-said").textContent.includes(text), text);
  const share = "【年度混剪】S01E12\nhttps://www.bilibili.com/video/BV1xx411c7mD/?p=3&spm_id_from=333 复制打开";
  await pasteInto(p, "#yqk-url-input", share);
  await said("已经从文案里取出链接");
  assert.deepEqual([await p.evaluate(() => sent("link.extract")), await box.inputValue(), await p.inputValue("#yqk-url-part")], [[{ text: share }], "https://www.bilibili.com/video/BV1xx411c7mD/?p=3", "3"], "换行原样交给后端，标题和网址不会粘在一起");
  const did = () => p.evaluate(() => [sent("open").length, sent("queue.add").length, sent("plugin.call").filter(d => d.action === "room.add").length]);
  assert.deepEqual(await did(), [0, 0, 0], "取出来还得自己点");
  await box.fill("BV1xx411c7mD");
  assert.equal(await p.innerText(".yqk-url-said"), "");
  await act("url-queue");
  await p.waitForFunction(() => sent("queue.add").length === 1);
  assert.equal(await p.evaluate(() => sent("queue.add")[0].items[0].input), "https://www.bilibili.com/video/BV1xx411c7mD/");
  await act("drawer-url");
  await box.fill("两个 https://b23.tv/a 和 https://b23.tv/b");
  await p.locator('[data-act="url-room"]').evaluate(b => { b.click(); b.click(); });
  await p.waitForSelector(".link-batch");
  assert.equal(await p.locator(".links-list input:checked").count(), 2);
  assert.equal(await p.evaluate(() => sent("link.add").length), 0, "输入后先预览，不能误发到房间");
  await box.fill("今晚看什么");
  await p.press("#yqk-url-input", "Enter");
  await said("没有认出链接");
  assert.deepEqual(await did(), [0, 1, 0]);
  const n = await p.evaluate(() => sent("link.extract").length);
  await box.fill("https://b23.tv/abc");
  await p.press("#yqk-url-input", "Enter");
  await p.waitForFunction(() => sent("open").length === 1);
  assert.deepEqual(await p.evaluate(n => [sent("link.extract").length - n, sent("open")[0].input], n), [0, "https://b23.tv/abc"]);
  // 等的时候又改了，晚到的不盖
  await act("drawer-url");
  await p.evaluate(() => { stub["link.extract"] = () => new Promise(done => { window.late = done; }); });
  await pasteInto(p, "#yqk-url-input", "看这个 https://b23.tv/old 啊");
  await box.fill("https://b23.tv/new");
  await p.evaluate(() => { late({ url: "https://b23.tv/old", host: "b23.tv", short: true }); delete stub["link.extract"]; });
  await p.waitForTimeout(60);
  assert.equal(await box.inputValue(), "https://b23.tv/new");
  // 选集也认
  await box.fill("合集在这 BV1xx411c7mD 快看");
  await act("url-series");
  await p.waitForFunction(() => sent("series.resolve").length === 1);
  await p.fill(".yqk-series [name=url]", "av 号不行 BV17Ky6zqETA");
  await p.click('[data-ser-form="read"] button');
  await p.waitForFunction(() => sent("series.resolve").length === 2);
  assert.deepEqual(await p.evaluate(() => sent("series.resolve").map(d => d.url)), ["https://www.bilibili.com/video/BV1xx411c7mD/", "https://www.bilibili.com/video/BV17Ky6zqETA/"]);
});

check("选了 IPv6 说清楚谁连得上，没加方括号当场拦住，网络问题写在表单里", async (p, act, choose) => {
  await asPanel(p, choose, "empty");
  await p.evaluate(() => { stub["window.networks"] = () => ({ networks: [{ name: "以太网", address: "192.168.1.5", kind: "lan" }, { name: "以太网（公网 IPv6）", address: "2409:8a00:1:2:3:4:5:6", kind: "lan" }, { name: "以太网（内网 IPv6）", address: "fd12::5", kind: "lan" }] }); });
  await act("drawer-room");
  await act("drawer-create");
  const form = p.locator("#yqk-form-create"), address = form.locator("[name=address]"), hint = () => p.innerText("#yqk-form-create .net-hint");
  await p.waitForFunction(() => document.querySelector("#yqk-form-create [name=address]").options.length === 4);
  await address.selectOption("2409:8a00:1:2:3:4:5:6");
  assert.match(await hint(), /朋友那边也要有公网 IPv6/);
  await address.selectOption("fd12::5");
  assert.match(await hint(), /内网的 IPv6/);
  await address.selectOption("");
  assert.match(await hint(), /同一局域网内/);
  await form.locator("#yqk-create-nick").fill("阿明");
  await p.evaluate(() => { stub["plugin.call"] = () => { throw { code: "NO_NETWORK", message: "只找到公网 IPv6，请确认网络环境后手动选择本机地址" }; }; });
  await form.locator("[type=submit]").click();
  await p.waitForFunction(() => /只找到公网 IPv6/.test(document.querySelector("#yqk-form-create .yqk-form-alert").textContent));
  assert.deepEqual([await p.evaluate(() => document.activeElement.name), await p.evaluate(() => toastText())], ["address", ""], "写在表单里，不另外弹");
  await address.selectOption("192.168.1.5");
  assert.equal(await p.innerText("#yqk-form-create .yqk-form-alert"), "", "改了就收起");
  await form.locator("[name=network][value=map] + span").click();
  const external = form.locator("[name=external]"), valid = () => external.evaluate(el => el.validity.valid);
  await external.fill("2409:8a00::1:18999");
  assert.equal(await valid(), false);
  await external.fill("[2409:8a00::1]:18999");
  assert.equal(await valid(), true);
  await external.fill("watch.example.com:18999");
  assert.equal(await valid(), true);
  await act("drawer-join");
  await p.fill("#yqk-join-nick", "阿明"); await p.fill("#yqk-join-invite", "YQK4-lan [2409:8a00::1]:8999 abc room");
  await p.evaluate(() => { stub["plugin.call"] = () => { throw { code: "IPV6_DENIED", message: "连接失败：系统拒绝了 IPv6 连接，请检查本机网络权限，或改用 IPv4 邀请" }; }; });
  await p.locator("#yqk-form-join [type=submit]").click();
  await p.waitForFunction(() => /系统拒绝了 IPv6 连接/.test(document.querySelector("#yqk-form-join .yqk-form-alert").textContent));
});

check("小面板只在本机展示播放文件名，换片后文字和悬停提示都清掉", async (p, act, choose) => {
  await asPanel(p, choose, "solo", "mpv");
  await p.evaluate(async () => {
    const { mock, app } = YqkPreview;
    await mock.request("control.pause", {});
    const pb = { ...app.getState().playback, loaded: true, entry: 11, kind: "file", title: "（隐藏的文件名）" };
    window.nextFilm = more => mock.hostEvent("playback.updated", { ...pb, ...more });
    nextFilm({ local_title: "私人片名 & 01.mkv" });
  });
  const title = () => p.locator(".yqk-mini-bar .yqk-hero-title").evaluate(el => [el.textContent, el.title]);
  assert.deepEqual(await title(), ["私人片名 & 01.mkv", "私人片名 & 01.mkv"]);
  assert.equal(await p.evaluate(() => YqkPreview.app.getState().playback.title), "（隐藏的文件名）");
  await p.evaluate(() => nextFilm({ entry: 12, kind: "url", title: "新影片" }));
  assert.deepEqual(await title(), ["新影片", "新影片"]);
  assert.equal(await p.evaluate(() => YqkPreview.app.getState().playback.local_title), "");
});

/** 真的 index.html 和 client.js，配一个假宿主。 */
async function realPage(t) {
  const app = path.resolve(__dirname, "../desktop/app"), errors = [];
  const c = await browser.newContext({ viewport: { width: 1180, height: 720 }, locale: "zh-CN" });
  t.after(async () => { await c.close(); assert.deepEqual(errors, []); });
  c.on("weberror", e => errors.push(e.error().message));
  await c.route(/^https?:/, r => {
    const u = new URL(r.request().url());
    if (u.origin !== "https://ui.yiqikan.example") { errors.push("不应访问网络 " + u.href); return r.abort(); }
    return r.fulfill({ path: path.join(app, u.pathname) });
  });
  await c.addInitScript({ path: path.join(app, "ui/mock-client.js") });
  await c.addInitScript(() => {
    const mock = window.fake = YqkMockClient.create(), hear = [], post = d => setTimeout(() => hear.forEach(f => f({ data: JSON.parse(JSON.stringify(d)) })));
    mock.loadPreset("solo");
    mock.setEngine("mpv");
    window.host = { state: { bridge: true, player: true, role: "combined", player_visible: true, panel_visible: true }, asked: [], event: (type, payload) => post({ event: true, type, payload }) };
    mock.onEvent(e => e.type.startsWith("window.") || host.event(e.type, e.payload));
    const reply = async ({ id, type, payload }, files) => {
      host.asked.push([type, payload]);
      if (type === "window.drop") {
        host.dropped = files.map(f => f.name);
        if (host.dropping) return post({ id, ...host.dropping });
        return post({ id, ok: true, data: { folder: true, added: 5, duplicates: 2, total: 8, rev: 3 } });
      }
      if (type === "window.open_folder") { host.answer = data => post({ id, ok: true, data }); return; }
      const mine = { "window.state": host.state, "window.compact": host.state, "window.video": null };
      try { post({ id, ok: true, data: type in mine ? mine[type] : await mock.request(type, payload) }); }
      catch (e) { post({ id, ok: false, error: { code: e.code, message: e.message } }); }
    };
    window.chrome = { webview: { addEventListener: (name, f) => hear.push(f), postMessage: reply, postMessageWithAdditionalObjects: reply } };
    window.sent = kind => host.asked.filter(([t]) => t === kind).map(([, d]) => d);
  });
  const p = await c.newPage();
  p.setDefaultTimeout(4000);
  await p.clock.install();
  await p.goto("https://ui.yiqikan.example/index.html");
  await p.clock.runFor(1500);
  await p.waitForSelector("#yqk-deck:not([hidden])");
  return { p, errors };
}

test("正式页面：更新和组件的命令原样交给宿主，进度照收，播放器没连上也一样", async t => {
  const { p } = await realPage(t);
  await p.evaluate(() => {
    host.state = { ...host.state, components: true, updates: { current: "v0.13.0", enabled: true, available: null, version: null, phase: "idle", received: 0, total: 0, cancellable: false, error: null } };
    host.event("window.state", host.state);
  });
  await p.clock.runFor(300);
  await p.locator('[data-act="drawer-settings"]:visible').first().click();
  await p.clock.runFor(300);
  const offer = p.locator('#yqk-drawer [data-act="open-update"], .yqk-drawer [data-act="open-update"]');
  assert.equal(await offer.count(), 0);
  await p.evaluate(() => {
    host.state.updates = { ...host.state.updates, available: "v0.14.0" };
    host.event("window.state", host.state);
  });
  await p.clock.runFor(300);
  assert.equal(await offer.count(), 1, "检查结果晚于设置页打开时，应当就地显示新版入口");
  await offer.first().click();
  await p.click("[data-up=later]");
  await p.clock.runFor(100);
  assert.deepEqual(await p.evaluate(() => sent("window.update_start")), [{ version: "v0.14.0" }]);
  const progress = more => p.evaluate(more => host.event("window.update_progress", { current: "v0.13.0", enabled: true, available: "v0.14.0", version: "v0.14.0", phase: "downloading", received: 0, total: 0, cancellable: true, error: null, ...more }), more);
  await progress({ received: 5242880, total: 52428800 });
  await p.clock.runFor(100);
  assert.match(await p.innerText(".yqk-update"), /10%/);
  // 播放器断开：下载是宿主自己的事，进度照样收
  await p.evaluate(() => { host.state = { ...host.state, player: false }; host.event("window.state", host.state); });
  await p.clock.runFor(300);
  await progress({ received: 26214400, total: 52428800 });
  await p.clock.runFor(100);
  assert.match(await p.innerText(".yqk-update"), /50%/);
  // 组件也归宿主：没连上播放器照样能看、能装
  await p.evaluate(() => { fake.setParts({}); host.event("window.state", host.state); });
  await p.clock.runFor(100);
  await p.click('.yqk-update [data-act="drawer-close"]');
  await p.locator('[data-act="drawer-plugins"]:visible').first().click();
  await p.clock.runFor(300);
  await p.click("[data-tab=parts]");
  await p.clock.runFor(100);
  await p.click('[data-pt="get"][data-id="yt-dlp"]');
  await p.clock.runFor(100);
  await p.evaluate(() => host.event("window.component_progress", { id: "yt-dlp", phase: "downloading", received: 4718592, total: 18874368, cancellable: true, error: null, active: false, restart_required: false }));
  await p.clock.runFor(60);
  assert.match(await p.innerText('[data-part="yt-dlp"]'), /已下载 4\.5 \/ 18\.0 MB\s*25%/);
  assert.deepEqual(await p.evaluate(() => sent("window.component_install")), [{ id: "yt-dlp" }]);
});

test("正式页面：粘贴分享文案先开链接窗口，单个文件夹直接加入我的片单，缺少文件对象时仍可手选", async t => {
  const { p } = await realPage(t);
  const paste = text => p.evaluate(text => { const d = new DataTransfer(); d.setData("text/plain", text); return !document.body.dispatchEvent(new ClipboardEvent("paste", { clipboardData: d, bubbles: true, cancelable: true })); }, text);
  assert.equal(await paste("今晚看什么"), false, "普通文字不管");
  assert.equal(await paste("看这个\nhttps://www.bilibili.com/video/BV1xx411c7mD/?p=2 复制打开"), true);
  await p.clock.runFor(200);
  await p.waitForFunction(() => document.querySelector("#yqk-url-input")?.value === "https://www.bilibili.com/video/BV1xx411c7mD/?p=2");
  assert.deepEqual(await p.evaluate(() => [sent("open").length, sent("queue.add").length]), [0, 0]);
  await p.click('[data-act="drawer-close"]');
  await paste("两个 https://b23.tv/a https://b23.tv/b");
  await p.clock.runFor(200);
  await p.waitForSelector(".link-batch");
  assert.equal(await p.locator(".links-list label").count(), 2);
  assert.equal(await p.isVisible('[data-links="room"]'), false);
  assert.equal(await p.evaluate(() => sent("link.add").length), 0);
  await p.click(".links-list label");
  await p.click('[data-links="personal"]');
  await p.clock.runFor(200);
  assert.deepEqual(await p.evaluate(() => sent("link.add")), [{ token: "preview-links", target: "personal", indices: [2] }]);
  await p.click('[data-act="drawer-close"]');
  // 拖来的：文案和文件夹都读不到第二次，当场就要记下
  const drop = (text, folder) => p.evaluate(([text, folder]) => {
    const r = document.querySelector("#video-slot").getBoundingClientRect(), e = new DragEvent("drop", { bubbles: true, cancelable: true, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 });
    const entries = folder ? [{ kind: "file", webkitGetAsEntry: () => ({ isDirectory: true }) }] : [];
    const files = folder && folder !== "missing" ? [new File([], "第一季")] : [];
    if (folder === "mixed") {
      entries.push({ kind: "file", webkitGetAsEntry: () => ({ isDirectory: false }) });
      files.push(new File([], "EP1.mkv"));
    }
    Object.defineProperty(e, "dataTransfer", { value: { types: folder ? ["Files"] : ["text/plain"], files, items: entries,
      getData: type => type === "text/plain" ? text : "", effectAllowed: "all", dropEffect: "none" } });
    document.querySelector("#video-slot").dispatchEvent(e);
  }, [text, folder]);
  await drop("推荐 BV1xx411c7mD 这个", false);
  await p.clock.runFor(200);
  await p.waitForFunction(() => document.querySelector("#yqk-url-input")?.value === "https://www.bilibili.com/video/BV1xx411c7mD/");
  await p.click('[data-act="drawer-close"]');
  await drop("", "mixed");
  await p.clock.runFor(200);
  assert.match(await p.innerText("#yqk-toast"), /单独拖入一个视频文件夹/);
  assert.equal(await p.evaluate(() => sent("window.drop").length), 0);
  await drop("", true);
  await p.clock.runFor(200);
  assert.deepEqual(await p.evaluate(() => [sent("window.drop"), host.dropped]), [[{ mode: "folder" }], ["第一季"]]);
  assert.match(await p.innerText("#yqk-toast"), /我的片单加了 5 部，另外 2 部本来就在里面/);
  assert.deepEqual(await p.evaluate(() => ["window.open_folder", "open", "queue.add", "plugin.call"].map(t => sent(t).length)), [0, 0, 0, 0]);
  // 拖进来的是音轨、播放列表还是影片，由宿主认
  for (const [answer, said] of [[{ ok: true, data: { audio: true } }, /换成本机音轨了，只有自己听得到/], [{ ok: true, data: { playlist: true, cancelled: false, added: 3, duplicates: 0, total: 11, rev: 5 } }, /我的片单加了 3 部/],
    [{ ok: false, error: { code: "INVALID_PLAYLIST", message: "播放列表无效或没有可导入的影片" } }, /一部都没加/]]) {
    await p.evaluate(answer => { host.dropping = answer; }, answer);
    await drop("", false);
    await p.evaluate(() => {
      const e = new Event("drop", { bubbles: true, cancelable: true });
      Object.assign(e, { clientX: 300, clientY: 300 });
      Object.defineProperty(e, "dataTransfer", { value: { types: ["Files"], files: [new File([], "一份.bin")], items: [{ kind: "file", webkitGetAsEntry: () => ({ isDirectory: false }) }], getData: () => "", effectAllowed: "all", dropEffect: "none" } });
      document.querySelector("#video-slot").dispatchEvent(e);
    });
    await p.clock.runFor(200);
    assert.match(await p.innerText("#yqk-toast"), said);
  }
  assert.deepEqual(await p.evaluate(() => ["open", "queue.add"].map(t => sent(t).length)), [0, 0], "已经加好了，不再加一遍");
  await p.evaluate(() => { host.asked = host.asked.filter(([t]) => t !== "window.drop"); host.asked.push(["window.drop", {}]); delete host.dropping; });
  await drop("", "missing");
  await p.clock.runFor(200);
  await p.click('#yqk-toast [data-act="pick-folder"]');
  assert.equal(await p.evaluate(() => sent("window.drop").length), 1, "没有 File 时不发送空投放");
  await p.clock.runFor(180000);                            // 选了三分钟
  await p.evaluate(() => host.answer({ cancelled: false, added: 12, duplicates: 0, total: 15, rev: 4 }));
  await p.clock.runFor(200);
  await p.waitForFunction(() => /我的片单加了 12 部/.test(document.querySelector("#yqk-toast").innerText));
  assert.equal(await p.evaluate(() => sent("window.open_folder").length), 1);
});

// ---------------------------------------------------------------- 选集、分组和公开片单
check("选集只在点了以后才查，跨页勾选按目录顺序加，换链接后晚到的不要，只有读目录时那个房间能加", async (p, act, choose) => {
  await asPanel(p, choose, "room");
  await act("drawer-url");
  assert.equal(await p.locator('[data-act="url-series"]').count(), 0, "旧宿主没有");
  await act("drawer-close");
  await p.evaluate(() => YqkPreview.mock.setEngine("mpv"));
  await act("drawer-url");
  await p.fill("#yqk-url-input", "https://www.bilibili.com/video/BV17Ky6zqETA/");
  assert.equal(await p.evaluate(() => sent("series.resolve").length), 0, "粘贴只算一集");
  await p.click('[data-act="url-series"]');
  await p.waitForSelector(".ser-item");
  const status = () => p.innerText('.yqk-series [role="status"]'), pick = i => p.click('.ser-item[data-index="' + i + '"]');
  await pick(3); await pick(1);
  await p.click('[data-ser="next"]');
  await p.waitForSelector('.ser-item[data-index="60"]');
  assert.deepEqual(await p.evaluate(() => sent("series.page").map(d => d.offset)), [50]);
  await pick(60);
  await p.fill("[name=from]", "10"); await p.fill("[name=to]", "12");
  await p.keyboard.press("Enter");
  assert.equal(await status(), "共 64 集，已选 6");
  await p.click('[data-ser="prev"]');
  await p.waitForSelector('.ser-item[data-index="3"][aria-checked=true]');
  const session = await p.evaluate(() => YqkPreview.app.getState().room.session);
  await p.click('[data-ser="room"]');
  await p.waitForFunction(() => sent("series.add").length === 1);
  let job = await p.evaluate(() => sent("series.add")[0]);
  assert.deepEqual([job.indices, job.target, job.room_session, "group" in job], [[1, 3, 10, 11, 12, 60], "room", session, false]);
  await p.waitForFunction(() => /已经交给房间/.test(toastText()));
  // 换了房间：加入房间收起来，说清楚怎么办
  await pick(2);
  await pushRoomState(p, { active: true, room_session: "another-room" });
  await p.evaluate(() => document.querySelector('.ser-item[data-index="4"]').click());
  await p.waitForFunction(() => document.querySelector('[data-ser="room"]').hidden);
  assert.match(await p.innerText(".ser-foot small"), /重新读一次目录/);
  await p.fill("[name=group]", " 周末番 ");
  await p.click('[data-ser="add"]');
  await p.waitForFunction(() => /加了 2 集/.test(toastText()) && !document.querySelector(".yqk-series"));
  job = await p.evaluate(() => sent("series.add")[1]);
  assert.deepEqual([job.indices, job.target, job.group, "room_session" in job], [[2, 4], "personal", "周末番", false]);
  assert.deepEqual(await p.evaluate(() => [sent("open").length, sent("queue.select").length]), [0, 0], "不会开始播放");
  // 连着读两个链接，先发的后到也不算
  await p.evaluate(() => { stub["series.resolve"] = d => new Promise(done => { (window.late ||= []).push(() => done({ token: d.url, count: 1, offset: 0, has_more: false, room_session: null, items: [{ index: 1, url: d.url, title: "<b>" + d.url.slice(-1) + "</b>", duration: null }] })); }); });
  await act("drawer-url");
  await p.fill("#yqk-url-input", "https://b23.tv/a");
  await p.click('[data-act="url-series"]');
  await p.fill(".yqk-series [name=url]", "https://b23.tv/b");
  await p.click('[data-ser-form="read"] button');
  await p.evaluate(() => { late[1](); late[0](); });
  await p.waitForSelector(".ser-item");
  assert.deepEqual([await p.innerText(".ser-item span"), await p.locator(".ser-item span b").count(), await status()], ["<b>b</b>", 0, "共 1 集，已选 1"]);
  await p.evaluate(() => { stub["series.add"] = () => { throw { code: "STALE_LIST", message: "目录已经过期" }; }; });
  await p.click('[data-ser="add"]');
  await p.waitForFunction(() => /目录已经过期。点「读目录」再来一次/.test(document.querySelector('.yqk-series [role="status"]').textContent));
  assert.equal(await p.locator(".ser-foot").isVisible(), false);
});

check("分组摘要与首屏共用一次读取，旧桥从已见条目补足分组", async (p, act, choose) => {
  await asPanel(p, choose, "solo", "mpv");
  await p.evaluate(() => {
    stub["queue.library"] = () => ({ rev: 1, count: 1000, total: 1000, has_more: true,
      groups: ["周末", "最后一集"], items: [{ id: "a", title: "甲", index: 0, group: "周末" }] });
  });
  await act("drawer-library");
  await p.waitForSelector(".lib-row");
  const names = p.locator(".lib-filters [name=group] option");
  assert((await names.allTextContents()).includes("最后一集"));
  assert.equal(await p.evaluate(() => sent("queue.library").length), 1);
  await act("drawer-close");
  await p.evaluate(() => {
    stub["queue.library"] = () => ({ rev: 1, count: 1000, total: 1000, has_more: true,
      items: [{ id: "a", title: "甲", index: 0, group: "周末" }] });
  });
  await act("drawer-library");
  await p.waitForSelector(".lib-row");
  assert.deepEqual(await names.allTextContents(), ["全部分组", "没分组", "周末"]);
  assert.equal(await p.evaluate(() => sent("queue.library").length), 2);
});

check("最近看过在本地筛全 50 条，输入不发给桥，更新时保留焦点和条件", async (p, act, choose) => {
  await asPanel(p, choose, "home-resume");
  await p.evaluate(() => {
    window.allPast = Array.from({length:50}, (_, i) => ({ id: "h_" + i, title: "第 " + i + " 集", kind: "url",
      pos: 50, dur: 500, host: "video.example", done: false }));
    stub["history.list"] = () => ({ enabled: true, items: allPast });
  });
  await act("toggle-history");
  const input = p.locator(".hist-find input");
  const rows = p.locator("[data-drag-scope=history]:visible");
  await p.waitForFunction(() => document.querySelectorAll("[data-drag-scope=history]").length === 50);
  await input.fill("４９  VIDEO.Example");
  assert.equal(await rows.count(), 1);
  assert.equal(await rows.first().getAttribute("data-row-id"), "h_49");
  await input.fill("private-query");
  assert.equal(await rows.count(), 0);
  assert.equal(await p.isVisible("[data-act=history-clear]"), false);
  assert(!await p.evaluate(() => JSON.stringify(asked).includes("private-query")));
  await input.fill("49");
  await p.evaluate(() => YqkPreview.mock.hostEvent("history.updated", { enabled:true, items:allPast.slice(0, 20) }));
  await p.waitForFunction(() => sent("history.list").length > 1 && !!document.querySelector('[data-row-id="h_49"]'));
  assert.equal(await input.inputValue(), "49");
  assert(await input.evaluate(node => document.activeElement === node));
  assert.equal(await rows.count(), 1);
  await input.fill("");
  assert.equal(await rows.count(), 50);
  assert(await p.isVisible("[data-act=history-clear]"));
  assert.equal(await p.locator(".yqk-history-more").evaluate(n => n.scrollWidth <= n.clientWidth + 1), true);
});

check("片单能分组、贴标签、按分组和标签筛，一次多部，片单变过就停下重读", async (p, act, choose) => {
  await asPanel(p, choose, "solo");
  await act("drawer-library");
  await p.waitForSelector(".lib-row");
  assert.equal(await p.locator('[data-lib="tidy"], [data-lib="import"], [name=group]').count(), 0, "旧宿主照旧");
  assert.equal(await p.evaluate(() => sent("queue.library").some(d => "labels" in d)), false);
  await act("drawer-close");
  await p.evaluate(() => YqkPreview.mock.setEngine("vlc"));
  await act("drawer-library");
  await p.click('[data-lib="tidy"]');
  const rows = p.locator('.lib-row [data-lib="pick"]');
  await rows.nth(0).click(); await rows.nth(2).click();
  await p.fill("[name=setgroup]", "周末番");
  await p.click('[data-lib-form="group"] button');
  await p.waitForFunction(() => /2 部放进了「周末番」/.test(toastText()));
  const first = await p.evaluate(() => sent("queue.labels")[0]);
  assert.deepEqual([first.ids.length, first.group, "tags" in first, Number.isInteger(first.rev)], [2, "周末番", false, true]);
  await rows.nth(0).click();
  assert.equal(await p.inputValue("[name=setgroup]"), "周末番", "只勾一部时带出原来的");
  await p.fill("[name=settags]", "热血，二刷 热血");
  await p.click('[data-lib-form="tags"] button');
  await p.waitForFunction(() => sent("queue.labels").length === 2 && /1 部贴好了标签/.test(toastText()));
  assert.deepEqual(await p.evaluate(() => sent("queue.labels")[1].tags), ["热血", "二刷"]);
  await p.click('[data-lib="tidy"]');
  await p.waitForSelector(".lib-tags button");
  await p.click('.lib-tags [data-tag="二刷"]');
  await p.waitForFunction(() => /标签「二刷」 · 找到 1 部/.test(document.querySelector('.yqk-library [role="status"]').textContent));
  await p.click('[data-lib="reset"]');
  await p.waitForFunction(() => /^共 3 部$/.test(document.querySelector('.yqk-library [role="status"]').textContent));
  await p.selectOption("[name=group]", "周末番");
  await p.waitForFunction(() => document.querySelectorAll(".lib-row").length === 2);
  await p.selectOption("[name=group]", "");
  await p.waitForFunction(() => document.querySelectorAll(".lib-row").length === 1);
  assert.equal(await p.evaluate(() => sent("queue.library").at(-1).group), "");
  await p.click('[data-lib="tidy"]');
  await rows.nth(0).click();
  await p.evaluate(() => { stub["queue.labels"] = () => { throw { code: "STALE_QUEUE", message: "x" }; }; });
  await p.click('[data-lib-form="group"] button');
  await p.waitForFunction(() => /片单刚变过，已经重新读取/.test(toastText()));
  assert.match(await p.innerText(".lib-tidy b"), /已选 1 部/);
  await p.fill("[name=settags]", "一 二 三 四 五 六 七 八 九");
  await p.click('[data-lib-form="tags"] button');
  await p.waitForFunction(() => /最多 8 个标签/.test(toastText()));
});

check("公开片单：先挑再加，取消不出声，导出说清楚跳过了几部", async (p, act, choose) => {
  await asPanel(p, choose, "solo", "mpv");
  await act("drawer-library");
  await p.waitForSelector(".lib-row");
  await p.evaluate(() => { stub["window.open_list"] = () => ({ cancelled: true }); });
  await p.click('[data-lib="import"]');
  assert.deepEqual([await p.locator(".yqk-series").count(), await p.evaluate(() => toastText())], [0, ""]);
  await p.click('[data-lib="export"]');
  await p.waitForFunction(() => /存好了 2 部，跳过 1 部本机影片/.test(toastText()));
  await p.click('[data-lib="tidy"]');
  assert.equal(await p.locator('[data-lib="export"]').isDisabled(), true, "整理时先勾才能导出");
  await p.locator('.lib-row [data-lib="pick"]').nth(1).click();
  await p.click('[data-lib="export"]');
  await p.waitForFunction(() => sent("window.save_list").length === 2);
  assert.deepEqual(await p.evaluate(() => sent("window.save_list").map(d => d.ids?.length ?? "整份")), ["整份", 1]);
  await p.evaluate(() => { delete stub["window.open_list"]; });
  await p.click('[data-lib="import"]');
  await p.waitForSelector(".yqk-series .ser-item");
  assert.deepEqual([await p.innerText('.yqk-series [role="status"]'), await p.locator('[data-ser="room"]').isVisible(), await p.locator("[name=url]").count()], ["共 3 部，已选 3", false, 0]);
  await p.click('.ser-item[data-index="2"]');
  await p.click('[data-ser="add"]');
  await p.waitForFunction(() => sent("queue.public.add").length === 1);
  assert.deepEqual(await p.evaluate(() => sent("queue.public.add")[0]), { token: "f1", indices: [1, 3] });
});

check("字幕认错编码能换一种重读，没有外挂字幕时不出现", async (p, act, choose) => {
  await watching(p, choose);
  await p.evaluate(() => { window.info = more => ({ entry: now().entry, visible: true, can_delay: true, delay: 0, tracks: [{ id: 2, selected: true, external: true, codec: "subrip", language: "", ...more }] }); stub["control.subtitles"] = () => info({}); });
  await p.click("#yqk-btn-sub");
  await p.click('[data-action="subtitles"]');
  await p.waitForSelector("[data-shift]");
  assert.equal(await p.locator('[data-action="recode"]').count(), 0);
  await p.evaluate(() => { stub["control.subtitles"] = () => info({ can_recode: true, encoding: "GB18030", converted: true }); stub["control.subtitle"] = d => info({ id: 5, can_recode: true, encoding: d.encoding, converted: true }); });
  await p.click('[data-action="danmaku"]');
  await p.click('[data-action="subtitles"]');
  await p.click('[data-action="recode"]');
  assert.equal(await p.locator('.tool-codes [aria-pressed=true]').innerText(), "简体");
  await p.click('[data-encoding="Big5"]');
  await p.waitForFunction(() => document.querySelector('.tool-codes [aria-pressed=true]')?.textContent === "繁体");
  assert.deepEqual(await p.evaluate(() => sent("control.subtitle").filter(([t]) => t === "control.subtitle").map(([, d]) => d)), [{ entry: await p.evaluate(() => now().entry), id: 2, encoding: "Big5" }]);
  assert.equal(await p.locator(".tool-codes").isVisible(), true, "换完还开着，不对能接着换");
});

check("默认语言存在本机，别处设过的也认得，能忘掉每部片子的选择，旧宿主没有", async (p, act, choose) => {
  await asPanel(p, choose, "solo");
  await act("drawer-settings");
  assert.equal(await p.locator("[data-lang]").count(), 0);
  await act("drawer-close");
  await p.evaluate(() => { YqkPreview.mock.setEngine("mpv"); return YqkPreview.mock.request("control.track_preferences", { audio: "fra" }); });
  await act("drawer-settings");
  await p.waitForSelector("[data-lang]");
  assert.deepEqual([await p.inputValue('[data-lang="audio"]'), await p.inputValue('[data-lang="subtitle"]')], ["fra", ""]);
  await p.evaluate(() => { asked.length = 0; });
  await p.selectOption('[data-lang="subtitle"]', "zh-hans");
  await p.waitForFunction(() => /下次打开影片时生效/.test(toastText()));
  await p.click('[data-act="lang-forget"]');
  await p.waitForFunction(() => /都忘掉了/.test(toastText()));
  assert.deepEqual(await p.evaluate(() => sent("control.track_preferences")), [{ subtitle: "zh-hans" }, { clear: true }]);
  assert.equal(await p.inputValue('[data-lang="subtitle"]'), "zh-hans");
});

check("投票选片：默认匿名，票数等房间发回来，否决要点两下，开牌翻出是谁塞的，旧房间没有入口", async (p, act, choose) => {
  await asPanel(p, choose, "room", "mpv");
  assert.equal(await p.locator('[data-act="drawer-ballot"]').count(), 0);
  await p.evaluate(() => { YqkPreview.app.getState().room.isHost = true; YqkPreview.mock.setBallot({ phase: "idle", round: "r1", eligible: false, submitted: null, picked: null, banned: null, winner: null, items: [] }); });
  await p.click('[data-act="drawer-ballot"]');
  const ops = () => p.evaluate(() => sent("plugin.call").filter(d => d.action === "room.ballot").map(d => d.args));
  await pushRoomState(p, { is_host: true });
  await p.click('[data-bal="start"]');
  await p.waitForSelector(".bal-form");
  assert.match(await p.innerText(".bal-card"), /线性代数访谈\s+不知道谁塞的\s+1 票/);
  await pasteInto(p, ".bal-form [name=url]", "【线性代数】 https://b23.tv/Abc012 复制打开");
  await p.waitForFunction(() => document.querySelector(".bal-form [name=url]").value === "https://b23.tv/Abc012" && document.querySelector(".bal-said").textContent);
  assert.equal((await ops()).some(d => d.op === "submit"), false, "分享文案只取出链接，塞不塞自己点");
  await p.fill(".bal-form [name=url]", "https://www.bilibili.com/video/BV1qW4y1a7fU/?spm_id_from=333.337&p=3&vd_source=abc");
  await p.fill(".bal-form [name=title]", "<b>入门</b>");
  await p.locator(".bal-form .primary").click();
  await p.waitForFunction(() => document.querySelectorAll(".bal-card").length === 2);
  const mine = (await ops()).at(-1);
  assert.deepEqual([mine.op, mine.url, mine.title, mine.anonymous, mine.round], ["submit", "https://www.bilibili.com/video/BV1qW4y1a7fU/?p=3", "<b>入门</b>", true, "r2"], "带追踪参数的链接先收拾干净");
  const card = n => p.locator(".bal-card").nth(n);
  assert.deepEqual([await card(1).locator("strong").innerText(), await card(1).locator("strong b").count(), /你塞的，别人看不出来/.test(await card(1).innerText())], ["<b>入门</b>", 0, true]);
  // 点了先不自己加票，等房间说
  await p.evaluate(() => { stub["plugin.call"] = () => ({ submitted: true }); });
  await card(1).locator('[data-bal="pick"]').click();
  assert.deepEqual([await card(1).locator(".bal-votes").innerText(), await card(1).locator('[data-bal="pick"]').isDisabled()], ["0 票", true]);
  await p.evaluate(() => { delete stub["plugin.call"]; YqkPreview.app.getState(); });
  await p.waitForFunction(() => !document.querySelector('[data-bal="pick"]').disabled, null, { timeout: 3500 });
  await card(1).locator('[data-bal="pick"]').click();
  await p.waitForFunction(() => /1 票/.test(document.querySelectorAll(".bal-votes")[1].textContent));
  const n = (await ops()).length;
  await card(0).locator('[data-bal="ban"]').click();
  assert.deepEqual([(await ops()).length, await card(0).locator('[data-bal="ban"]').innerText()], [n, "确定否决？只有一次"]);
  await card(0).locator('[data-bal="ban"]').click();
  await p.waitForFunction(() => document.querySelector(".bal-card.out"));
  assert.equal(await p.locator('[data-bal="ban"]').count(), 0, "否决只有一次");
  await p.click('[data-bal="reveal"]');
  await p.waitForSelector(".bal-win");
  assert.match(await p.innerText(".bal-win"), /接下来看\s+<b>入门<\/b>\s+小明 塞的，1 票。已经排到当前影片后面/);
  assert.match(await card(0).innerText(), /阿屿 塞的/);
  // 成员：没有开牌的按钮；晚进来的只能看；新一轮开始叫一声
  await pushRoomState(p, { is_host: false, hosting: false });
  await p.evaluate(() => { YqkPreview.app.getState().room.isHost = YqkPreview.app.getState().room.hosting = false; YqkPreview.mock.setBallot({ phase: "open", round: "r9", eligible: false, submitted: null, picked: null, banned: null, winner: null, items: [{ id: 1, url: "https://www.youtube.com/watch?v=7UJ4CFRGd-U", title: "", by: null, votes: 0, banned: false }] }); });
  await p.waitForFunction(() => /先看着，下一轮就能参加/.test(document.querySelector(".yqk-ballot").innerText));
  assert.equal(await p.locator('.yqk-ballot :is(.bal-ops, .bal-form)').count(), 0);
  await act("drawer-close");
  await p.evaluate(() => { YqkPreview.mock.setBallot({ phase: "idle", round: "ra", eligible: false, submitted: null, picked: null, banned: null, winner: null, items: [] }); YqkPreview.mock.setBallot({ phase: "open", round: "rb", eligible: true, submitted: null, picked: null, banned: null, winner: null, items: [] }); });
  await p.waitForFunction(() => /房主开了一轮投票选片/.test(toastText()));
  assert.match(await p.innerText('.yqk-list-head-ops [data-act="drawer-ballot"]'), /投票中/);
});

// ---------------------------------------------------------------- 播控唤醒、应用内更新、组件
check("鼠标靠近下沿才出播控：中间不打扰，上沿只露标题栏，两侧只露锁，锁住时只有锁，旧宿主照旧一动就醒", async (p, act, choose) => {
  await choose("solo");
  await p.setViewportSize({ width: 1100, height: 680 });
  await p.click("#btn-hide-ribbon");
  await p.clock.install();
  const pose = more => p.evaluate(more => YqkPreview.mock.hostEvent("window.presentation", { role: "player", docked: "right", player_visible: true, panel_visible: true, wide: true, ...more }), more);
  const aim = more => p.evaluate(more => YqkPreview.mock.hostEvent("window.pointer", more), { active: true, inside: true, x: .5, y: .5, top: false, bottom: false, left: false, right: false, ...more });
  const shown = async () => { await p.clock.runFor(60); return p.evaluate(() => ["#yqk-header", "#yqk-deck", "#yqk-btn-lock"].map(s => Boolean(document.querySelector(s)?.checkVisibility({ visibilityProperty: true, opacityProperty: false })))); };
  const rest = async () => { await p.clock.runFor(6500); await p.waitForSelector("#yqk-shell.cinema.idle:not(.show-top):not(.show-locks)", { state: "attached" }); };
  await pose();
  await rest();
  assert.deepEqual(await shown(), [false, false, false]);
  await aim();
  assert.deepEqual(await shown(), [false, false, false], "在画面中间动，什么都不出来");
  await aim({ bottom: true });
  assert.deepEqual(await shown(), [true, true, true]);
  await aim();
  await rest();
  await aim({ top: true });
  assert.deepEqual(await shown(), [true, false, false], "碰上沿只露标题栏");
  await rest();
  await aim({ left: true });
  assert.deepEqual(await shown(), [false, false, true], "靠边只露锁");
  await rest();
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.pointer", { active: true }));
  assert.deepEqual(await shown(), [true, true, true], "旧宿主不报位置，动一下就算");
  await rest();
  // 网页自己收到的移动，同一把尺
  await p.mouse.move(500, 300);
  await p.mouse.move(560, 340);
  assert.deepEqual(await shown(), [false, false, false]);
  await p.mouse.move(560, 680 - 90);
  assert.deepEqual(await shown(), [true, true, true]);
  // 手停在按钮上慢慢找，栏不会从手底下收走；挪回画面中间才开始数
  const box = await p.locator("#yqk-btn-volume").boundingBox();
  for (let i = 0; i < 4; i++) { await p.mouse.move(box.x + 8 + i * 3, box.y + 8); await p.clock.runFor(1500); }
  assert.deepEqual((await shown()).slice(0, 2), [true, true]);
  await p.mouse.move(560, 300);
  await rest();
  // 锁住以后，靠近哪边都只有锁
  await aim({ left: true });
  await p.clock.runFor(60);
  await p.click("#yqk-btn-lock");
  await p.clock.runFor(400);
  for (const at of [{ bottom: true }, { top: true }]) { await aim(at); assert.deepEqual(await shown(), [false, false, true]); }
  await p.click("#yqk-btn-lock");
  await p.clock.runFor(400);
  // 固定住上下栏（W）就一直在
  await pose({ wide: false });
  await aim();
  await p.clock.runFor(6000);
  assert.deepEqual((await shown()).slice(0, 2), [true, true]);
});

check("应用内更新：先下载和下载并重启分得清，进度不重画整块，能取消，失败说人话，旧宿主照旧打开网页", async (p, act, choose) => {
  await asPanel(p, choose, "solo", "mpv");
  const push = more => p.evaluate(more => YqkPreview.mock.hostEvent("window.update_progress", { current: "v0.13.0", enabled: true, available: "v0.14.0", version: "v0.14.0", phase: "downloading", received: 0, total: 0, cancellable: true, error: null, ...more }), more);
  const text = () => p.innerText(".yqk-update"), ops = () => p.$$eval(".yqk-update [data-up]", all => all.map(b => b.dataset.up)), word = () => p.evaluate(() => document.querySelector("#yqk-quick [data-act=open-update] span").textContent);
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation", { updates: { current: "v0.12.0", enabled: true, available: "v0.13.0" } }));
  await act("open-update");
  await p.waitForFunction(() => sent("window.open_update").length === 1);
  assert.deepEqual([await p.evaluate(() => sent("window.open_update")), await p.locator(".yqk-update").count()], [[{ version: "v0.13.0" }], 0], "旧宿主不会自己装，还是去发布页");
  await p.evaluate(() => YqkPreview.mock.setUpdates({}));
  await act("open-update");
  await p.waitForSelector(".yqk-update");
  assert.match(await text(), /更新到 v0\.14\.0[\s\S]*现在是 v0\.13\.0[\s\S]*关掉再打开/);
  assert.deepEqual(await ops(), ["now", "later", "page"]);
  await p.click("[data-up=later]");
  await p.waitForSelector("[data-up=cancel]");
  assert.deepEqual(await p.evaluate(() => sent("window.update_start")), [{ version: "v0.14.0" }], "先下载就不带重启");
  await p.evaluate(() => { window.kept = [".up-bar", "[data-up=cancel]"].map(s => document.querySelector(s)); });
  await push({ received: 26214400, total: 52428800 });
  assert.match(await text(), /已下载 25\.0 \/ 50\.0 MB\s*50%/);
  assert.deepEqual([await p.getAttribute(".up-bar", "aria-valuenow"), await word(), await p.evaluate(() => kept.every(el => el.isConnected))], ["50", "50%", true]);
  await push({ phase: "preparing", cancellable: false });
  assert.deepEqual([await ops(), await word()], [[], "核对中"]);
  await push({ phase: "ready", cancellable: true });
  assert.deepEqual([await ops(), await word()], [["install", "close"], "可以装了"]);
  await p.click("[data-up=close]");
  await p.waitForFunction(() => !document.querySelector(".yqk-update"));
  await act("open-update");
  await p.click("[data-up=install]");
  await p.waitForFunction(() => sent("window.update_install").length === 1);
  assert.deepEqual(await p.evaluate(() => sent("window.update_install")), [{ version: "v0.14.0" }]);
  // 一步到位，中途反悔
  await p.evaluate(() => YqkPreview.mock.setUpdates({}));
  await p.click("[data-up=now]");
  await p.click("[data-up=cancel]");
  await p.waitForFunction(() => /已取消，什么都没改/.test(document.querySelector(".yqk-update").innerText));
  assert.deepEqual(await p.evaluate(() => [sent("window.update_start").at(-1), sent("window.update_cancel")]), [{ version: "v0.14.0", install: true }, [{}]]);
  for (const [error, says] of [["UPDATE_NETWORK", /没连上 GitHub/], ["UPDATE_TIMEOUT", /等太久/], ["UPDATE_INTEGRITY", /没通过校验/], ["UPDATE_STORAGE", /磁盘空间/], ["没见过的", /没有更新成功/]]) {
    await push({ phase: "failed", cancellable: false, error });
    assert.match(await text(), says);
    assert.equal((await text()).includes(error), false, "代号不给人看");
    assert.equal(await p.innerText("[data-up=now]"), "再试一次");
  }
  // 命令被退回来，原话写在这一页，不自己重试
  await p.evaluate(() => { stub["window.update_start"] = () => Promise.reject({ code: "UPDATE_BUSY", message: "正在处理更新，请稍候。" }); });
  const n = await p.evaluate(() => sent("window.update_start").length);
  await p.click("[data-up=now]");
  await p.waitForFunction(() => /正在处理更新，请稍候/.test(document.querySelector(".up-said").innerText));
  assert.equal(await p.evaluate(() => sent("window.update_start").length), n + 1);
});

check("组件：宿主管得了才有这一页，装、取消、修复、连浏览器先看状态，该问的先问，晚到的回话不盖新的，缺解析器能直接去装", async (p, act, choose) => {
  await asPanel(p, choose, "solo", "mpv");
  const plugins = () => p.locator('[data-act="drawer-plugins"]:visible').first().click(), asks = kind => p.evaluate(kind => sent("window." + kind), kind);
  await plugins();
  await p.waitForSelector(".yqk-market [data-tab]");
  assert.equal(await p.locator("[data-tab=parts]").count(), 0, "旧宿主没有组件这一页");
  await act("drawer-close");
  await p.evaluate(() => YqkPreview.mock.setParts({ items: { deno: { status: "mismatch" }, browser: { chrome: "other" } }, builtin_active: false }));
  await plugins();
  await p.click("[data-tab=parts]");
  await p.waitForSelector("[data-part=mpv]");
  const row = id => p.innerText(`[data-part="${id}"]`), hit = (op, id) => p.click(`[data-pt="${op}"][data-id="${id}"]`);
  assert.deepEqual([await p.locator("[data-part]").count(), /备用，你选了别的播放器/.test(await row("mpv")), /还没装/.test(await row("yt-dlp")), /对不上/.test(await row("deno")), /连的是另一份/.test(await row("browser"))], [4, true, true, true, true]);
  // 装到一半取消，什么都不留
  await hit("get", "yt-dlp");
  await p.waitForFunction(() => /已下载/.test(document.querySelector('[data-part="yt-dlp"]').innerText));
  assert.equal(await p.locator('[data-pt="get"][data-id="deno"]').isDisabled(), true, "一次只跑一项");
  await hit("cancel", "yt-dlp");
  await p.waitForFunction(() => /已取消，什么都没改/.test(document.querySelector('[data-part="yt-dlp"]').innerText));
  assert.deepEqual([await asks("component_install"), await asks("component_cancel")], [[{ id: "yt-dlp" }], [{ id: "yt-dlp" }]]);
  // 再装一次；关掉页面接着下，回来已经好了
  await hit("get", "yt-dlp");
  await act("drawer-close");
  await p.waitForFunction(() => YqkPreview.mock && document.querySelector(".yqk-market") === null);
  await p.waitForTimeout(900);
  await plugins();
  await p.waitForFunction(() => /已就绪/.test(document.querySelector('[data-part="yt-dlp"]')?.innerText) && /下次打开链接就能用/.test(document.querySelector('[data-part="yt-dlp"]').innerText));
  const looked = (await asks("components")).length;
  await p.waitForTimeout(500);
  assert.equal((await asks("components")).length, looked, "不来回问");
  // 文件对不上：先问再换
  await hit("get", "deno");
  assert.match(await row("deno"), /换掉现在这个文件/);
  await p.keyboard.press("Escape");
  assert.deepEqual([await p.locator('[data-pt="yes"]').count(), await p.locator(".yqk-market").count()], [0, 1], "Esc 先收起那一句");
  await hit("get", "deno");
  await hit("yes", "deno");
  await p.waitForFunction(() => /已就绪/.test(document.querySelector('[data-part="deno"]').innerText));
  assert.deepEqual((await asks("component_install")).at(-1), { id: "deno", replace: true });
  await hit("get", "browser");
  assert.match(await row("browser"), /要改成连这一份吗/);
  await hit("yes", "browser");
  await p.waitForFunction(() => /tools\\extension/.test(document.querySelector('[data-part="browser"]').innerText));
  assert.deepEqual((await asks("component_install")).at(-1), { id: "browser", replace: true });
  await hit("drop", "browser");
  await p.waitForFunction(() => /都没连/.test(document.querySelector('[data-part="browser"]').innerText));
  assert.match(await row("browser"), /Chrome 和 Edge 都没连/);
  assert.deepEqual(await asks("component_remove"), [{ id: "browser" }]);
  // 回话比事件晚到：以新的为准
  await p.evaluate(() => { YqkPreview.mock.setParts({}); stub["window.component_install"] = () => new Promise(done => { window.late = () => done({ id: "deno", phase: "checking", received: 0, total: 0, cancellable: true, error: null }); }); });
  await act("drawer-close");
  await plugins();
  await p.waitForSelector('[data-pt="get"][data-id="deno"]');
  await hit("get", "deno");
  await p.evaluate(() => { const t = { id: "deno", received: 0, total: 0, cancellable: false, active: false, restart_required: false }; YqkPreview.mock.hostEvent("window.component_progress", { ...t, phase: "failed", error: { code: "COMPONENT_NETWORK", message: "下载没有完成，请稍后重试。" } }); late(); });
  await p.waitForTimeout(80);
  assert.match(await row("deno"), /下载没有完成，请稍后重试/);
  assert.equal(await p.locator('[data-pt="get"][data-id="deno"]').isDisabled(), false);
  // 打开网页视频缺解析器：给个去处，直接到这一页
  await act("drawer-close");
  await p.evaluate(() => { delete stub["window.component_install"]; stub.open = () => Promise.reject({ code: "MISSING_YTDLP", message: "缺少 yt-dlp.exe" }); });
  await act("drawer-url");
  await p.fill("#yqk-url-input", "https://www.bilibili.com/video/BV1xx411c7mD/");
  await p.keyboard.press("Enter");
  await p.waitForFunction(() => /缺一个解析组件/.test(toastText()));
  await p.click('[data-act="drawer-parts"]:visible');
  await p.waitForSelector("[data-part=yt-dlp]");
  assert.equal(await p.getAttribute("[data-tab=parts]", "aria-selected") ?? await p.getAttribute("[data-tab=parts]", "aria-pressed") ?? "true", "true");
});

check("插件允许一次就用上：新装和补许可都一步到位，带全参数只发一次，旧后端照旧先装", async (p, act, choose) => {
  await choose("solo");
  await openSkins(p, false);
  const [hunter, slant] = SKINS, calls = () => p.evaluate(() => market.calls.filter(([name]) => !["list", "detail", "catalog"].includes(name)));
  await p.evaluate(() => { window.oneStep = true; });
  await openPlugin(p, hunter.id);
  assert.match(await p.innerText('[data-mk="activate"]'), /允许并使用/);
  assert.match(await p.innerText(".yqk-market"), /所需权限/);
  await p.click('[data-mk="activate"]');
  await p.waitForFunction(() => market.calls.some(([name]) => name === "activate"));
  await p.waitForTimeout(150);
  assert.deepEqual(await calls(), [["activate", { id: hunter.id, version: hunter.version, sha256: "0" + hunter.id, grants: hunter.permissions, revision: 1 }]]);
  await p.evaluate(() => { window.oneStep = false; market.calls.length = 0; });
  await act("drawer-close");
  await p.locator('[data-act="drawer-plugins"]:visible').first().click();
  await openPlugin(p, slant.id);
  await p.click('[data-mk="install"]');
  await p.waitForFunction(() => market.calls.some(([name]) => name === "install"));
  assert.equal((await calls()).filter(([name]) => name === "activate").length, 0);
  // 装过、但这一版多要了许可：也在这一页一次允许
  await p.evaluate(() => { window.oneStep = window.unallowed = true; market.calls.length = 0; });
  await act("drawer-close");
  await p.locator('[data-act="drawer-plugins"]:visible').first().click();
  await openPlugin(p, slant.id);
  assert.match(await p.innerText(".yqk-market"), /所需权限/);
  await p.click('[data-mk="activate"]');
  await p.waitForFunction(() => market.calls.some(([name]) => name === "activate"));
  const [[, sent]] = (await calls()).filter(([name]) => name === "activate");
  assert.deepEqual([sent.id, sent.version, sent.sha256, sent.grants], [slant.id, slant.version, "0" + slant.id, slant.permissions]);
});

// ---------------------------------------------------------------- 今晚专线：几个人把片单排成一张线路图，一站一站投着走
/** 变成一扇窗，画面在左边。图盖在画面上。 */
const oneWindow = async (p, role = "combined") => {
  await p.setViewportSize({ width: 1100, height: 700 });
  await p.evaluate(role => { YqkPreview.mock.hostEvent("window.presentation", { role, docked: "none", wide: false, player_visible: true, panel_visible: true }); YqkPreview.mock.request("control.pause", {}); }, role);
  await p.waitForFunction(role => YqkPreview.app.getState().role === role, role);
};
// 片单：10 正在放；11 14 17 是小明（我）的，12 15 18 阿屿，13 16 19 老周
const LINE = [{ kind: "watch", ids: [10] }, { kind: "fork", ids: [11, 12, 13] }, { kind: "rest", ids: [] }, { kind: "blind", ids: [] }, { kind: "finale", ids: [17] }];
const coop = (p, more) => p.evaluate(more => { YqkPreview.mock.setCoop(more); }, more);
/** 三个人的房间。step 是房主已经按过的几步，不写就是还没发车。 */
const metroRoom = async (p, choose, { step, role, ...more } = {}) => {
  await asPanel(p, choose, "room", "mpv");
  await oneWindow(p, role);
  await p.evaluate(() => {
    window.ops = op => sent("plugin.call").filter(d => d.action === "room.coop" && (!op || d.args.op === op)).map(d => d.args);
    window.chosen = () => sent("plugin.call").filter(d => d.action === "room.select").map(d => d.args.id);
    window.metro = document.querySelector("#yqk-metro");
    /** 画布上这一块有没有这种颜色。 */
    window.inked = (x, y, r, [R, G, B]) => { const c = metro.querySelector("canvas"), b = c.getBoundingClientRect(), k = c.width / b.width, d = c.getContext("2d").getImageData((x - b.left - r) * k, (y - b.top - r) * k, 2 * r * k, 2 * r * k).data; let n = 0; for (let i = 0; i < d.length; i += 4) if (Math.abs(d[i] - R) + Math.abs(d[i + 1] - G) + Math.abs(d[i + 2] - B) < 60) n++; return n; };
  });
  await coop(p, { host: true, ...more, ...(step ? { run: [["start", { layers: LINE }], ...step.map(op => [op])] } : {}) });
};
const shine = (p, opts = {}) => p.evaluate(opts => YqkPreview.mock.setSpotlight(opts), opts);
const lightRoom = async (p, choose, host = true) => {
  await metroRoom(p, choose, { host });
  await p.evaluate(() => YqkPreview.mock.request("control.pause", { scope: "room" }));
  await p.evaluate(() => {
    localStorage.setItem("yqk.show.sound", "off");
    window.lights = () => YqkPreview.app.getState().room.spotlight;
    window.lamp = document.querySelector("#yqk-spot");
    window.fires = op => sent("plugin.call").filter(x => x.action === "room.spotlight" && x.args.op === op).map(x => x.args);
    window.lightOrder = () => YqkPreview.app.getState().room.playlist.map(x => x.id);
  });
  await shine(p);
};

// ---------------------------------------------------------------- 放完以后
const over = (p, opts = {}) => p.evaluate(opts => { YqkPreview.mock.setEnded(opts); }, opts);
const card = p => p.evaluate(() => { const el = document.querySelector("#yqk-ending"); return el.hidden ? null : [el.querySelector("small").textContent, el.querySelector("strong").textContent, [...el.querySelectorAll(".en-ops button")].map(b => b.textContent)]; });
const solo = async (p, choose) => {
  await choose("solo");
  await p.evaluate(() => {
    localStorage.removeItem("yqk.ending.keep");
    const { mock, app } = YqkPreview, ask = mock.request;
    window.asked = [];
    window.stub = {};
    mock.request = async (type, d) => { asked.push([type, d]); return stub[type] ? stub[type](d) : ask(type, d); };
    window.did = type => asked.filter(([t]) => t === type).map(([, d]) => d);
    window.now = () => app.getState().playback;
  });
};

check("片尾：停在最后一幕时小卡说清下一部，播放键变重播；关掉就安静，重播完再到片尾又会提", async (p, act, choose) => {
  await solo(p, choose);
  assert.equal(await card(p), null);
  await over(p);
  await p.waitForSelector("#yqk-ending:not([hidden])");
  assert.deepEqual(await card(p), ["刚看完 星际穿越隐藏细节逐帧拉片", "接着看《电影声音设计幕后访谈》", ["播放", "重播"]]);
  assert.equal(await p.getAttribute("#yqk-btn-toggle", "aria-label"), "重播");
  assert.equal(await p.locator("#yqk-ending[data-video-hole]").count(), 1, "视频要给小卡让位");
  await act("ending-close");
  await over(p);
  assert.equal(await card(p), null, "关掉了，心跳不把它叫回来");
  await act("ctrl-toggle");
  await p.waitForFunction(() => !now().ended && document.querySelector("#yqk-btn-toggle").getAttribute("aria-label") === "播放 / 暂停");
  await over(p);
  await p.waitForSelector("#yqk-ending:not([hidden])");
  await p.keyboard.press("Escape");
  assert.equal(await card(p), null);
  await act("ctrl-toggle");
  await over(p);
  await act("ending-again");
  await p.waitForFunction(() => document.querySelector("#yqk-ending").hidden && !now().ended);
  await over(p);
  await act("ending-next");
  await p.waitForFunction(() => did("queue.select").length === 1 && document.querySelector("#yqk-ending").hidden);
});

check("片尾：自动连播照播放端的秒数走，页面不自己切片；立即播放、留在这部各发一次", async (p, act, choose) => {
  await solo(p, choose);
  await over(p, { next: true });
  await p.waitForSelector("#yqk-ending.counting");
  const [small, strong, ops] = await card(p);
  assert.match(small, /^[34] 秒后接着看$/);
  assert.deepEqual([strong, ops], ["《电影声音设计幕后访谈》", ["立即播放", "留在这部"]]);
  const entry = await p.evaluate(() => now().entry);
  await act("ending-keep");
  await p.waitForFunction(() => !document.querySelector("#yqk-ending").classList.contains("counting") && !now().ending_next);
  assert.deepEqual(await p.evaluate(() => did("control.auto_next")), [{ op: "cancel", entry }]);
  assert.match((await card(p))[1], /^接着看/, "留下以后还能自己点");
  await over(p, { next: true });
  await act("ending-now");
  await p.waitForFunction(() => document.querySelector("#yqk-ending").hidden && !now().ended);
  assert.deepEqual(await p.evaluate(() => [did("control.auto_next").at(-1).op, did("queue.select").length]), ["now", 0], "换片由播放端来");
  // 陌生网站要先确认：走平时选片那一套
  await p.evaluate(() => { stub["control.auto_next"] = () => { throw { code: "UNTRUSTED_DOMAIN", message: "先确认网站" }; }; YqkPreview.mock.setEnded(); });
  await act("ctrl-toggle");
  const list = await p.evaluate(() => YqkPreview.app.getState().queue.items.map(it => it.id));
  await p.evaluate(id => { YqkPreview.mock.request("queue.select", { id }); }, list[0]);
  await p.waitForFunction(id => now().item_id === id && now().loaded && now().ready !== false && !now().loading, list[0]);
  await p.evaluate(() => { asked.length = 0; });
  await over(p, { next: true });
  await act("ending-now");
  await p.waitForFunction(() => did("queue.select").length === 1);
});

check("片尾：播完收起先数三秒，留在这部就不收，另一扇窗里点的也算", async (p, act, choose) => {
  await solo(p, choose);
  await p.evaluate(() => { YqkPreview.app.getState().prefs.end = "compact"; });
  await over(p);
  await p.waitForSelector("#yqk-ending.counting");
  assert.match((await card(p))[0], /秒后收起/);
  await p.waitForTimeout(1500);
  assert.equal(await p.evaluate(() => YqkPreview.app.getState().view), "player", "一秒多时还没收");
  await act("ending-keep");
  await p.waitForTimeout(2300);
  assert.equal(await p.evaluate(() => YqkPreview.app.getState().view), "player");
  await act("ending-again");
  await over(p);
  await p.waitForSelector("#yqk-ending.counting");
  await p.evaluate(() => { localStorage.setItem("yqk.ending.keep", String(now().entry)); dispatchEvent(new StorageEvent("storage", { key: "yqk.ending.keep", newValue: String(now().entry) })); });
  assert.equal(await p.locator("#yqk-ending.counting").count(), 0, "另一扇窗点了留下");
  await act("ending-again");
  await over(p);
  await p.waitForFunction(() => YqkPreview.app.getState().view === "home", null, { timeout: 5000 });
});

// ---------------------------------------------------------------- 散场短评和观影接龙。成员照旧是小明（我）、阿屿、老周
const social = (p, more) => p.evaluate(more => { YqkPreview.mock.setSocial(more); }, more);
const socialRoom = async (p, choose, { glow, chain, ...more } = {}) => {
  await metroRoom(p, choose, more);
  await p.evaluate(() => {
    localStorage.setItem("yqk.show.sound", "off");
    window.soc = document.querySelector("#yqk-social");
    window.did = (kind, op) => sent("plugin.call").filter(d => d.action === "room." + kind && d.args.op === op).map(d => d.args);
    window.order = () => YqkPreview.app.getState().room.playlist.map(it => Number(it.id));
  });
  await social(p, { glow, chain });
};
const OPEN_GLOW = { phase: "open", item: 10, eligible: true, total: 3 };

check("散场短评：不自己弹，各写各的先扣着，心跳不冲掉打到一半的字，交齐了一起翻开", async (p, act, choose) => {
  await socialRoom(p, choose, { ended: true, glow: OPEN_GLOW });
  assert.equal(await p.locator("#yqk-social").isVisible(), false, "放完了不自己弹出来");
  await act("social-glow");
  await p.fill(".so-mine textarea", "片尾曲一响\n我就没忍住");
  await social(p, { glow: { count: 1 } });
  await p.waitForSelector(".so-down");
  assert.deepEqual([await p.inputValue(".so-mine textarea"), await p.locator(".so-down").count(), await p.locator(".so-back:not(.so-down)").count()], ["片尾曲一响 我就没忍住", 1, 1], "只知道有一张扣着，不知道是谁的");
  await p.click('.so-mine [data-mood="moved"]');
  await p.click(".so-mine [type=submit]");
  await p.waitForSelector(".so-own");
  const wrote = await p.evaluate(() => did("afterglow", "submit")[0]);
  assert.deepEqual([wrote.text, wrote.mood, Object.keys(wrote).sort().join()], ["片尾曲一响 我就没忍住", "moved", "mood,op,room_session,round,text"]);
  assert.equal(await p.locator(".so-mine").count(), 0, "交了就不能再改");
  await social(p, { glow: { cards: [{ by: "阿屿", text: "<b>路灯</b>那段太会了", mood: "love" }, { by: "老周", text: "值", mood: "wow" }] } });
  await p.waitForFunction(() => soc.querySelectorAll(".so-shown").length === 3);
  assert.deepEqual(await p.locator(".so-shown").evaluateAll(all => all.map(c => [c.querySelector("p").textContent, c.querySelector("b").textContent, c.dataset.mood])),
    [["片尾曲一响 我就没忍住", "小明", "moved"], ["<b>路灯</b>那段太会了", "阿屿", "love"], ["值", "老周", "wow"]], "写的字原样显示，不当网页");
  assert.match(await p.innerText('[data-act="social-glow"]'), /3 条/);
});

check("散场短评：没人写不能翻，不聊了要点两下，复制的纪念从后端来；来晚的只能看", async (p, act, choose) => {
  await socialRoom(p, choose, { ended: true, glow: OPEN_GLOW });
  await act("social-glow");
  assert.equal(await p.locator('[data-act="social-reveal"]').count(), 0);
  await act("social-cancel-glow");
  assert.equal(await p.innerText('[data-act="social-cancel-glow"]'), "确定不聊了？");
  assert.equal(await p.evaluate(() => did("afterglow", "cancel").length), 0);
  await social(p, { glow: { cards: [{ by: "阿屿", text: "路灯那段太会了", mood: "love" }] } });
  await act("social-reveal");
  await p.waitForSelector(".so-shown");
  await act("social-save-glow");
  await p.waitForFunction(() => sent("window.copy_text").length === 1);
  const text = await p.evaluate(() => sent("window.copy_text")[0].text);
  assert(text.includes("路灯那段太会了") && !/阿屿|小明/.test(text));
  await social(p, { glow: { phase: "open", eligible: false, submitted: false, count: 0, total: 2 } });
  await p.waitForFunction(() => /这一轮先看看/.test(soc.textContent));
  assert.deepEqual([await p.locator(".so-mine").count(), await p.locator('[data-act="social-glow"]').count()], [0, 0]);
  await social(p, null);
  await p.waitForFunction(() => soc.hidden);
});

check("观影接龙：轮到谁谁打一张，接在正在放的后面；别人打的飞进来，桌上旧的不重画", async (p, act, choose) => {
  await socialRoom(p, choose, { chain: {} });
  assert.deepEqual(await p.evaluate(() => order()), [10, 11, 12, 13, 14, 15, 16, 17, 18, 19]);
  await act("social-start");
  await p.waitForSelector(".so-hand.mine .so-play:enabled");
  await p.click('.so-play[data-id="14"]');
  await p.waitForFunction(() => soc.querySelectorAll(".so-film").length === 3 && order()[1] === 14);
  assert.deepEqual(await p.evaluate(() => did("chain", "pick").map(({ id, ...rest }) => [id, Object.keys(rest).sort().join()])), [[14, "op,room_session,round"]]);
  assert.match(await p.innerText("#yqk-social h2"), /等 阿屿 出牌/);
  assert.deepEqual([await p.locator(".so-play:enabled").count(), await p.locator('.so-play[data-id="14"]').count()], [0, 0], "不是自己的回合点不动，打出去的不在手里");
  await p.evaluate(() => { soc.querySelector(".so-line").children[1].stayed = true; });
  await social(p, { play: ["阿屿", 12] });
  await p.waitForFunction(() => soc.querySelectorAll(".so-film").length === 4);
  assert.deepEqual(await p.evaluate(() => [soc.querySelector(".so-line").children[1].stayed, [...soc.querySelectorAll(".so-film small")].map(x => x.textContent), order()]),
    [true, ["正在放", "小明接的", "阿屿接的", "想想出哪张"], [10, 14, 12, 11, 13, 15, 16, 17, 18, 19]], "没打的照原来的先后");
  assert.equal(await p.evaluate(() => sent("plugin.call").some(d => ["room.select", "room.next"].includes(d.action))), false, "只排队，不换片");
});

check("观影接龙：房主能跳过、收尾和再来，撤下的片不在手里，牌多了能翻页；成员没开局时没有入口", async (p, act, choose) => {
  await socialRoom(p, choose, { chain: {}, host: false });
  assert.equal(await p.locator('[data-act="social-start"]').count(), 0);
  await coop(p, { host: true });
  await act("social-start");
  await p.waitForSelector(".so-hand.mine .so-play");
  const first = await p.locator(".so-play").evaluateAll(all => all.map(b => b.dataset.id));
  if (await p.locator(".so-turn").count()) {
    await p.click('.so-turn[data-id="1"]');
    assert.notDeepEqual(await p.locator(".so-play").evaluateAll(all => all.map(b => b.dataset.id)), first);
  }
  await p.click(".so-play");
  await p.waitForSelector('[data-act="social-skip"]');
  await act("social-skip");
  await p.waitForFunction(() => /等 老周 出牌/.test(soc.innerText));
  await p.evaluate(() => { YqkPreview.mock.request("plugin.call", { plugin_id: "sync", action: "room.remove", args: { id: "19" } }); });
  await p.waitForFunction(() => !order().includes(19));
  assert.equal(await p.locator('.so-play[data-id="19"]').count(), 0);
  await act("social-finish");
  await p.waitForSelector('[data-act="social-save-chain"]');
  assert.equal(await p.locator(".so-play").count(), 0);
  await act("social-save-chain");
  await p.waitForFunction(() => /观影接龙/.test(sent("window.copy_text").at(-1)?.text));
  await act("social-close");
  assert.match(await p.innerText('[data-act="social-chain"]'), /接了 1 部/);
});

check("散场和接龙：轮到自己、放完了才说一声；跟专线互相让位，Esc 收起来；面板里点开由放映窗来摆", async (p, act, choose) => {
  await socialRoom(p, choose, { chain: {}, glow: {}, host: false });
  const told = () => p.evaluate(() => { const text = toastText(); YqkPreview.app.getState().toast = null; return text; });
  await told();
  await social(p, { chain: { phase: "active", round: "00000000000000a1", next: "阿屿", choices: [11, 12] } });
  assert.match(await told(), /房主开了接龙/);
  await social(p, { chain: { round: "00000000000000a2", next: "小明", eligible: true } });
  assert.match(await p.evaluate(() => toastText()), /轮到你接片了/);
  await act("social-chain");
  await p.waitForSelector(".so-hand.mine");
  assert.equal(await told(), "", "打开了就不用再提");
  await social(p, { chain: { phase: "idle", round: "00000000000000a3", eligible: false, next: null } });
  await p.waitForFunction(() => soc.hidden, null);
  await social(p, { glow: { ...OPEN_GLOW, round: "00000000000000b1" } });
  assert.equal(await told(), "", "片子还在放，不提散场");
  await coop(p, { ended: true, host: true });               // 开局先到，「放完了」晚一步，等到了还得提
  await p.waitForSelector('#yqk-ending [data-act="social-glow"]');
  assert.equal(await told(), "", "片尾的小卡上有「说一句」，不再另弹一条");
  // 互相让位
  await act("social-glow");
  await act("metro-open");
  await p.waitForFunction(() => soc.hidden && !document.querySelector("#yqk-metro").hidden);
  await act("social-glow");
  await p.waitForFunction(() => !soc.hidden && document.querySelector("#yqk-metro").hidden);
  await p.evaluate(() => document.activeElement.blur());
  await p.keyboard.press("Escape");
  assert.equal(await p.evaluate(() => soc.hidden), true);
  // 画面在另一个窗口：面板只叫一声，由那边摆
  const shut = (role, player_visible) => p.evaluate(([role, player_visible]) => YqkPreview.mock.hostEvent("window.presentation", { role, docked: "right", wide: true, player_visible, panel_visible: true, seam: 16 }), [role, player_visible]);
  await shut("panel", true);
  await p.evaluate(() => localStorage.removeItem("yqk.social.call"));
  await act("social-glow");
  assert.deepEqual(await p.evaluate(() => [JSON.parse(localStorage.getItem("yqk.social.call"))?.[1], soc.hidden]), ["glow", true]);
  await shut("panel", false);
  await p.evaluate(() => { YqkPreview.app.getState().playback.loaded = false; });
  await act("social-glow");
  await p.waitForSelector(".so-mine");
  for (const width of [300, 440, 360]) {
    await p.setViewportSize({ width, height: 640 });
    await p.waitForTimeout(80);
    assert.equal(await p.evaluate(() => { const box = soc.getBoundingClientRect(); return [...soc.querySelectorAll("header, .so-opts button, .so-foot button, .so-card, .so-mine *")].some(el => { const r = el.getBoundingClientRect(); return r.left < box.left - 1 || r.right > box.right + 1; }); }), false, width + " 宽装得下");
  }
});

check("片尾：房间里按能做的给按钮，没有权限的不能换片重播；开了别的大画面就让开，收起来再回来", async (p, act, choose) => {
  await socialRoom(p, choose, { chain: {}, glow: OPEN_GLOW });
  await shine(p);
  await coop(p, { ended: true });
  await p.waitForSelector("#yqk-ending:not([hidden])");
  assert.deepEqual((await card(p)).slice(1), ["下一部《海边的录像厅 第 03 话》", ["接着放", "说一句", "打光选下一部", "接龙", "重播"]]);
  await p.click('#yqk-ending [data-act="social-glow"]');
  await p.waitForFunction(() => !soc.hidden && document.querySelector("#yqk-ending").hidden);
  await act("social-close");
  await p.waitForSelector("#yqk-ending:not([hidden])");
  // 重播和接着放都是对整个房间说的
  await act("ending-again");
  await p.waitForFunction(() => sent("control.play").some(d => d.scope === "room"));
  assert.deepEqual(await p.evaluate(() => sent("control.seek").at(-1)), { pos: 0, mode: "absolute", scope: "room" });
  await coop(p, { ended: true });
  await act("ending-room");
  await p.waitForFunction(() => sent("plugin.call").some(d => d.action === "room.next"));
  // 房主只让自己控：成员还能说一句，换片重播就不给了
  await p.evaluate(() => { const s = YqkPreview.app.getState(); s.room.isHost = s.room.hosting = false; s.room.canControl = false; });
  await p.evaluate(() => dispatchEvent(new Event("resize")));
  await social(p, {});
  await pushRoomState(p, { can_control: false, is_host: false, hosting: false });
  assert.deepEqual((await card(p))?.[2], ["说一句"]);
});

check("声音从哪儿出来：照播放端给的列，切换只传标识；刚拔掉的重新问一遍，没有这项能力就不摆", async (p, act, choose) => {
  await tuned(p, choose);
  await p.keyboard.press("j");
  await p.click('#yqk-tools [data-action="audio"]');
  const list = () => p.locator("[data-tune=out]").evaluateAll(all => all.map(b => [b.textContent, b.getAttribute("aria-pressed")]));
  await p.waitForSelector("[data-tune=out]");
  assert.deepEqual(await list(), [["跟随系统", "true"], ["扬声器（High Definition Audio Device）", "false"], ["耳机（USB DAC）", "false"]]);
  await p.click("[data-tune=out]:nth-child(3)");
  await p.waitForFunction(() => document.querySelector("[data-tune=out]:nth-child(3)")?.getAttribute("aria-pressed") === "true");
  assert.deepEqual(await p.evaluate(() => args("control.audio_devices")), [{}, { name: "d2" }], "不带路径和别的东西");
  await p.evaluate(() => { const list = [{ name: "auto", label: "<b>跟随</b>系统", current: true }]; stub["control.audio_devices"] = d => { if (d.name) throw { code: "AUDIO_DEVICE_GONE", message: "没了" }; return { devices: list, current: "auto" }; }; });
  await p.click("[data-tune=out]:nth-child(2)");
  await p.waitForFunction(() => document.querySelectorAll("[data-tune=out]").length === 1);
  assert.deepEqual(await list(), [["<b>跟随</b>系统", "true"]], "名字原样显示");
  // 设备多、名字长时每一行都完整，不叠在一起
  await p.evaluate(() => { stub["control.audio_devices"] = () => ({ devices: Array.from({ length: 9 }, (_, i) => ({ name: "d" + i, label: "Digital Output " + i + "（High Definition Audio Device With Long Name）", current: !i })), current: "d0" }); });
  await p.click("[data-tune=out]");
  await p.waitForFunction(() => document.querySelectorAll("[data-tune=out]").length === 9);
  assert.equal(await p.evaluate(() => [...document.querySelectorAll("[data-tune=out]")].every(b => b.scrollHeight <= b.offsetHeight + 1)), true);
  await p.keyboard.press("Escape");
  await p.evaluate(() => { YqkPreview.app.getState().player.capabilities.audio_devices = false; });
  await p.keyboard.press("j");
  await p.click('#yqk-tools [data-action="audio"]');
  assert.equal(await p.locator("[data-tune=outs]").count(), 0);
});

check("播控收起后仍能看到设备停滞提醒，底栏保持收起，点击可直接选设备", async (p, act, choose) => {
  await choose("solo");
  await p.evaluate(() => YqkPreview.mock.setEngine("mpv"));
  await p.setViewportSize({ width: 1100, height: 680 });
  await p.click("#btn-hide-ribbon");
  await p.clock.install();
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation",
    { role: "player", docked: "right", player_visible: true, panel_visible: true, wide: true }));
  await p.clock.runFor(6500);
  await p.waitForSelector("#yqk-shell.cinema.idle", { state: "attached" });
  await p.evaluate(() => YqkPreview.mock.setStalled(true));
  await p.clock.runFor(500);
  const button = p.locator("#yqk-stage-banner [data-act=audio-outs]");
  assert.equal(await button.isVisible(), true);
  assert.equal(await p.isVisible("#yqk-deck"), false);
  await button.click();
  await p.waitForSelector("[data-tune=out]");
});

check("声音设备没反应：画面上方说一声，换设备直达，恢复了自己撤掉，点过知道了这一部不再提", async (p, act, choose) => {
  await tuned(p, choose);
  const stalled = on => p.evaluate(on => { YqkPreview.mock.setStalled(on); }, on), banner = p.locator("#yqk-stage-banner [data-act=audio-outs]");
  await stalled(true);
  await banner.waitFor();
  await stalled(false);
  await banner.waitFor({ state: "detached" });
  await stalled(true);
  await act("audio-outs");
  await p.waitForSelector("[data-tune=out]");
  await p.click("[data-tune=out]:nth-child(2)");
  await banner.waitFor({ state: "detached" });
  await stalled(true);
  await act("audio-known");
  await stalled(false);
  await stalled(true);
  await p.waitForTimeout(80);
  assert.equal(await banner.count(), 0);
});

check("大画面收起时慢慢淡回影片，外框不动，淡完就拿掉；减少动态效果时直接收", async (p, act, choose) => {
  await socialRoom(p, choose, { ended: true, glow: OPEN_GLOW });
  await act("social-glow");
  const seen = await p.evaluate(async () => {
    const before = soc.getBoundingClientRect(); let layouts = 0; document.querySelector(".yqk-shell").addEventListener("yqk-layout", () => layouts++);
    document.querySelector("[data-act=social-close]").click();
    const box = document.querySelector(".yqk-curtain"), a = box.getBoundingClientRect(); await new Promise(done => setTimeout(done, 160)); const b = box.getBoundingClientRect();
    return [soc.hidden, "videoHole" in box.dataset, [a.x, a.y, a.width, a.height].join() === [before.x, before.y, before.width, before.height].join(), a.x === b.x && a.y === b.y];
  });
  assert.deepEqual(seen, [true, true, true, true]);
  await p.waitForSelector(".yqk-curtain", { state: "detached" });
  await p.emulateMedia({ reducedMotion: "reduce" });
  await act("social-glow");
  await act("social-close");
  assert.equal(await p.locator(".yqk-curtain").count(), 0);
});

check("打光选片：旧桥和非房主无开灯按钮，候选顺播优先且不重排", async (p, act, choose) => {
  assert.equal(await p.locator('[data-act="spot-open"]').count(), 0);
  await lightRoom(p, choose, false);
  assert.equal(await p.locator('[data-act="spot-open"]').count(), 0);
  assert.deepEqual(await p.evaluate(() => YqkSpot.lineup([
    { id: 1, show: "a" }, { id: 2, show: "a" }, { id: 3, show: "a" },
    { id: 4, show: "b" }, { id: 5, show: "c", played: true }], 1, 2, 4)), [2, 4]);
  await coop(p, { host: true });
  const before = await p.evaluate(() => lightOrder());
  await act("spot-open");
  await p.waitForFunction(() => !lamp.hidden && lamp.dataset.view === "open");
  const start = await p.evaluate(() => fires("start")[0]);
  assert.equal(start.ids[0], 11);
  assert.ok(start.ids.every(Number.isSafeInteger) && start.ids.length === 4);
  assert.ok(start.room_session && start.round && !start.ids.includes(10));
  await p.keyboard.press("Escape");
  await shine(p, { vote: [2, 1] });
  assert.equal(await p.evaluate(() => lamp.hidden), true);
  await act("spot-open");
  await act("spot-cancel");
  await p.waitForFunction(() => lamp.hidden && lights().phase === "idle");
  assert.deepEqual(await p.evaluate(() => lightOrder()), before);
});

check("打光选片：邀请不强改选票，旧轮和旧房间的信号无效，全票合束不打断当前影片", async (p, act, choose) => {
  await lightRoom(p, choose);
  await act("spot-open");
  await p.waitForFunction(() => !lamp.hidden);
  const pull = { op: "pull", target: 1, seat: 2, choice: 2 };
  await shine(p, { vote: [2, 2], signal: { ...pull, round: "stale" } });
  await shine(p, { signal: { ...pull, room_session: "elsewhere" } });
  assert.equal(await p.locator('[data-act="spot-join"]').count(), 0);
  await shine(p, { signal: pull });
  assert.equal(await p.evaluate(() => fires("pick").length), 0);
  await act("spot-join");
  await p.waitForFunction(() => lights().picked === 2);
  await shine(p, { vote: [3, 2] });
  await p.waitForFunction(() => lamp.dataset.view === "win", null, { timeout: 5000 });
  assert.deepEqual(await p.evaluate(() => [lights().pending, lights().ids[1], lights().result.duration_ms, sent("plugin.call").some(x => x.action === "room.next")]), [12, 12, 0, false]);
  await shine(p, null);
  await p.waitForFunction(() => lamp.hidden);
});

check("打光选片：两位朋友照同一点时，昵称各占一行且不溢出画布", async (p, act, choose) => {
  await lightRoom(p, choose);
  await act("spot-open");
  await p.waitForFunction(() => lamp.dataset.view === "open" && lights().seats.length >= 3);
  const labels = await p.evaluate(async () => {
    const canvas = lamp.querySelector(".sl-top"), ctx = canvas.getContext("2d"), draw = ctx.fillText;
    const friends = lights().seats.filter(s => s.seat !== lights().me).slice(0, 2);
    const seen = new Map();
    ctx.fillText = function (name, x, y, ...args) {
      if (this.textAlign === "left" && friends.some(s => s.name === name))
        seen.set(name, { x, y, right: x + this.measureText(name).width, width: canvas.clientWidth });
      return draw.call(this, name, x, y, ...args);
    };
    try {
      for (let i = 0; i < 180; i++) {
        if (i % 5 === 0) for (const { seat } of friends)
          YqkPreview.mock.setSpotlight({ signal: { op: "cursor", seat, x: .5, y: .5 } });
        seen.clear();
        await new Promise(requestAnimationFrame);
        const [a, b] = seen.values();
        if (a && b && Math.abs(a.x - b.x) < 1) return [...seen.values()];
      }
      throw Error("同点的两束光没有就位");
    } finally { ctx.fillText = draw; }
  });
  assert.equal(labels.length, 2);
  assert(labels.every(l => l.x >= 0 && l.right <= l.width));
  assert(Math.abs(labels[1].y - labels[0].y) >= 16, JSON.stringify(labels));
});

check("打光选片：键盘站队和分票抽签，动画落在服务端指定的影片", async (p, act, choose) => {
  await lightRoom(p, choose);
  await act("spot-open");
  await p.locator('.sl-read button').first().focus();
  await p.keyboard.press("Enter");
  await p.waitForFunction(() => lights().picked === 1);
  await shine(p, { vote: [2, 2] });
  await act("spot-resolve");
  await p.waitForFunction(() => lamp.dataset.view === "draw");
  assert.equal(await p.locator(".mt-strip.on").filter({hasText:"正在抽签"}).count() > 0, true);
  assert.equal(await p.locator(".mt-strip [data-act=spot-cancel]").count(), 0);
  assert.deepEqual(await p.evaluate(() => [lights().result.weights, lights().result.duration_ms]), [[1,1,0,0], 1800]);
  await p.waitForFunction(() => lamp.dataset.view === "win");
  assert.equal(await p.evaluate(() => lamp.querySelector(".sl-end h2").textContent.includes(
    YqkKit.split(YqkPreview.app.getState().room.playlist.find(it => Number(it.id) === lights().pending).title).name)), true);
});

check("打光选片：临时海报按需去重，过期会话不贴图，外链退回字卡", async p => {
  const result = await p.evaluate(async () => {
    const st = { room: { active: true, session: "r1" }, player: { capabilities: { posters: true } } };
    const calls = [];
    let changed = 0;
    const cache = YqkCovers.create({ st, client: { request: (type, args) => new Promise(resolve => calls.push({ type, args, resolve })) }, changed: () => changed++ });
    const until = async check => {
      const deadline = performance.now() + 3000;
      while (!check()) {
        if (performance.now() > deadline) throw Error("等不到封面");
        await new Promise(done => setTimeout(done, 20));
      }
    };
    const url = document.createElement("canvas").toDataURL("image/jpeg"), item = { id: "8", title: "私人标题" };
    cache.get(item); cache.get(item); cache.get({ id: "../8" });
    await until(() => calls.length === 1);
    st.room.session = "r2";
    calls[0].resolve({ ...calls[0].args, image: url });
    cache.get(item);
    await until(() => calls.length === 2);
    calls[1].resolve({ ...calls[1].args, image: "https://example.org/no.jpg" });
    cache.get({ id: "9" });
    await until(() => calls.length === 3);
    calls[2].resolve({ ...calls[2].args, image: url });
    await until(() => changed > 0);
    const got = [changed, !!cache.get(item), !!cache.get({ id: "9" }), calls.map(c => [c.type, c.args])];
    cache.destroy();
    return got;
  });
  assert.deepEqual(result, [1, false, true, [["r1","8"],["r2","8"],["r2","9"]].map(([room_session,room_item_id]) => ["queue.poster", { room_session, room_item_id }])]);
});

const says = (p, text) => p.waitForFunction(text => !metro.hidden && metro.querySelector("h2").textContent.includes(text), text);
const stop = n => `.mt-read button:nth-child(${n})`;
/** 替身按钮跟着图走，等镜头停稳再拿位置。 */
const spot = async (p, n) => {
  await p.waitForSelector(stop(n), { state: "attached" });
  return p.evaluate(sel => new Promise(done => {                      // 连着十几帧一动不动才算停稳，机器忙的时候也不会早
    let was = "", same = 0;
    const look = () => {
      const { x, y, width, height } = document.querySelector(sel).getBoundingClientRect(), now = [x, y, width, height].join();
      same = now === was ? same + 1 : 0;
      was = now;
      if (same < 15) requestAnimationFrame(look); else done([x + width / 2, y + height / 2]);
    };
    look();
  }), stop(n));
};

check("后台补片名：片单按原编号换名，焦点不丢，片名只当文字", async (p, act, choose) => {
  await asPanel(p, choose, "solo", "mpv");
  const rename = title => p.evaluate(title => {
    const { mock, app } = YqkPreview, { queue, currentId } = app.getState(), id = queue.items[2].id;
    mock.hostEvent("queue.updated", { ...queue, rev: queue.rev + 1, current_id: currentId, items: queue.items.map(it => it.id === id ? { ...it, title } : it), title_update: { id, title } });
    return id;
  }, title);
  const row = p.locator(`.yqk-row[data-row-id="${await rename("www.youtube.com")}"]`), full = "路口 <b>光</b> & 雨";
  await row.locator(".yqk-row-pick").focus();
  await rename(full);
  assert.equal(await row.locator(".yqk-row-title").textContent(), full);
  assert.deepEqual([await row.locator(".yqk-row-pick:focus").count(), await p.locator(".yqk-row-title b").count()], [1, 0]);
  assert.deepEqual(await p.evaluate(() => [sent("queue.select").length, document.body.innerText.includes("路线"), document.querySelectorAll('[data-act^="metro-"]').length]), [0, false, 0], "一个人的片单就是片单，按顺序放");
});

check("后台补片名：专线上的站台跟着改名，票数、轮次、正在放的都不变", async (p, act, choose) => {
  await metroRoom(p, choose, { step: ["resolve", "complete"], ended: true });
  await says(p, "下一站去哪");
  const rename = (id, title) => p.evaluate(({ id, title }) => {
    const { mock, app } = YqkPreview, r = app.getState().room;
    mock.hostEvent("plugin.event", { plugin_id: "sync", name: "room.playlist", data: { items: r.playlist.map(it => it.id === id ? { ...it, title, label: title } : it), offset: 0, total: r.playlist.length, rev: (r.playlistRev || 0) + 1, current_id: r.currentItemId, title_update: { id: Number(id), title } } });
  }, { id, title });
  await p.focus(stop(2));
  await p.keyboard.press("Enter");
  await p.waitForSelector(stop(2) + "[aria-pressed=true]", { state: "attached" });
  assert.equal(await p.locator(stop(2)).evaluate(b => b === document.activeElement), true, "键盘选完，焦点还在这个站台上");
  const state = () => p.evaluate(() => { const { room, playback } = YqkPreview.app.getState(); return [room.currentItemId, room.coop, playback.entry, ops().length, chosen()]; }), before = await state();
  await rename("12", "我投的 <i>片子</i>");
  assert.deepEqual([await p.textContent(stop(2)), await p.locator(stop(2)).evaluate(b => b === document.activeElement)], ["我投的 <i>片子</i>，小明站在这儿", true]);
  assert.deepEqual(await state(), before);
});

check("后台补片名：版本连续才保留已加载的后页，分享确认跟着改名，操作仍指向原片", async (p, act, choose) => {
  await asPanel(p, choose, "lobby", "mpv");
  await p.evaluate(() => {
    const { mock } = YqkPreview;
    const row = id => ({ id, title: "www.bilibili.com", kind: "url" });
    window.pageOf = (room, rev, start = "1", title) => {
      const data = { rev, total: 2, offset: 0, items: [row(start)], has_more: true,
        ...(title ? { title_update: { id: room ? 2 : "2", title } } : {}) };
      if (room) mock.hostEvent("plugin.event", { plugin_id: "sync", name: "room.playlist", data });
      else mock.hostEvent("queue.updated", data);
    };
    const more = () => ({ rev: 10, total: 2, offset: 1, items: [row("2")] });
    stub["queue.list"] = stub["plugin.call"] = more;
    pageOf(true, 10);
    pageOf(false, 10);
  });
  const row = p.locator('#yqk-landing [data-row-id="2"]');
  await act("room-more");
  await row.locator(".yqk-row-pick").focus();
  await p.evaluate(() => pageOf(true, 11, "1", "房间第二页"));
  assert.equal(await row.locator(".yqk-row-title").textContent(), "房间第二页");
  assert.equal(await row.locator(":focus").count(), 1);
  await p.evaluate(() => pageOf(true, 13, "1", "漏过一版"));
  assert.equal(await row.count(), 0);
  await act("list-personal");
  await act("queue-more");
  await row.locator("[data-act=drawer-share-item]").click();
  await p.focus("[data-act=share-queue]");
  await p.evaluate(() => pageOf(false, 10, "1", "个人第二页"));
  assert.equal(await p.textContent("#yqk-drawer .yqk-info-card strong"), "个人第二页");
  assert.equal(await p.locator("[data-act=share-queue]:focus").count(), 1);
  assert.equal(await p.evaluate(() => YqkPreview.app.getState().drawer.item_id), "2");
  await act("share-cancel");
  assert.equal(await row.locator(".yqk-row-title").textContent(), "个人第二页");
  await p.evaluate(() => pageOf(false, 11, "3", "顺序已变"));
  assert.equal(await row.count(), 0);
});

check("今晚专线：只有房主能排，先摆给自己看，每个路口一人出一部，谁的先后都不打乱，发车才告诉大家", async (p, act, choose) => {
  await choose("room");
  assert.equal(await p.locator('[data-act="metro-open"]').count(), 0, "旧房间没有这一项");
  await metroRoom(p, choose, { host: false });
  assert.equal(await p.locator('[data-act="metro-open"]').count(), 0, "还没发车，成员这边不摆没用的按钮");
  await coop(p, { host: true });
  const order = () => p.evaluate(() => YqkPreview.app.getState().room.playlist.map(i => i.id)), was = await order();
  await act("metro-open");
  await says(p, "今晚专线");
  assert.match(await p.innerText("#yqk-metro header"), /发车才告诉大家/);
  assert.equal(await p.innerText(".mt-set b"), "4", "正在放的一部，加上每人三部");
  await act("metro-less");
  await act("metro-blind");
  assert.deepEqual([await p.innerText(".mt-set b"), await p.getAttribute('[data-act="metro-blind"]', "aria-pressed"), await p.evaluate(() => ops().length)], ["3", "true", 0], "怎么摆都只在自己这边");
  // 房间没回话就停在这一步，不自己补发
  await p.evaluate(() => { stub["plugin.call"] = () => ({ submitted: true }); });
  await act("metro-start");
  await p.waitForTimeout(2700);
  assert.deepEqual([await p.evaluate(() => ops().map(d => d.op)), await p.innerText("#yqk-metro h2")], [["start"], "今晚专线"]);
  await p.evaluate(() => { delete stub["plugin.call"]; });
  await act("metro-start");
  await p.waitForFunction(() => YqkPreview.app.getState().room.coop.phase === "watching");
  const [, begun, fixed] = await p.evaluate(() => ops());
  assert.deepEqual(begun.layers, [{ kind: "watch", ids: [10] }, { kind: "fork", ids: [11, 12, 13] }, { kind: "rest", ids: [] }, { kind: "blind", ids: [] }, { kind: "fork", ids: [14, 15, 16] }]);
  assert.ok(begun.room_session && /^[0-9a-f]{16}$/.test(begun.round));
  assert.equal(fixed.op, "resolve", "正在放的就是第一站，没得选，直接定下");
  await p.waitForFunction(() => metro.hidden, null, { timeout: 6000 });
  assert.deepEqual([await order(), await p.evaluate(() => chosen())], [was, []], "片单一部没动，正在放的不打断，图自己收起来");
  assert.match((await p.innerText(".mt-strip")).replace(/\s+/g, " "), /今晚专线 正在看这一站/);
  assert.deepEqual(await p.$$eval(".mt-dots i", all => all.map(i => i.className)), ["now", "", "", "", ""]);
  // 不够两部：说差几部，给个去处
  await act("metro-open");
  await act("metro-cancel");
  assert.equal(await p.innerText('[data-act="metro-cancel"]'), "确定收班？");
  await act("metro-cancel");
  await p.waitForFunction(() => metro.hidden && YqkPreview.app.getState().room.coop.phase === "idle");
  await p.evaluate(() => { const r = YqkPreview.app.getState().room; YqkPreview.mock.hostEvent("plugin.event", { plugin_id: "sync", name: "room.playlist", data: { items: r.playlist.slice(0, 2), total: 2, offset: 0, rev: 999 } }); });
  await act("metro-open");
  await p.waitForFunction(() => /再加 1 部/.test(toastText()));
  assert.equal(await p.evaluate(() => metro.hidden), true);
});

check("今晚专线：一个人加的整季照顺序一站站放，几部剧才分得出岔口，前后两集不会二选一", async p => {
  const got = await p.evaluate(() => {
    const { series } = YqkKit, draw = (titles, first, opts) => YqkMetro.sketch(titles.map((t, i) => ({ id: i + 1, by: "我", show: series(t) })), first, opts).map(l => [l.kind, ...l.ids].join(" "));
    // 随便混三部剧、几部电影，摆一百回：每部剧自己的先后不乱，一个路口上没有同一部剧
    const shows = ["海边的录像厅", "雨夜便利店", "Night Train S01E", "单集 "], wrong = [];
    for (let k = 0; k < 100; k++) {
      const count = [0, 0, 0, 0], titles = Array.from({ length: 4 + k % 14 }, () => { const j = Math.random() * 4 | 0, n = ++count[j]; return j === 2 ? shows[2] + String(n).padStart(2, "0") + ".mkv" : j === 3 ? "独立电影" + "甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未"[n] : `${shows[j]} 第${String(n).padStart(2, "0")}话`; });
      const layers = YqkMetro.sketch(titles.map((t, i) => ({ id: i + 1, by: "我", show: series(t) })), null, { n: 2 + k % 9 }), at = {}, all = layers.flatMap(l => l.ids);
      for (const l of layers) { const s = l.ids.map(id => series(titles[id - 1])); if (new Set(s).size < s.length) wrong.push(["同一部剧", titles, l]); l.ids.forEach((id, i) => { if (id < at[s[i]]) wrong.push(["顺序乱了", titles, l]); at[s[i]] = id; }); }
      if (new Set(all).size < all.length || layers.filter(l => l.kind !== "rest").length > 2 + k % 9) wrong.push(["站数不对", titles, layers]);
    }
    return [draw(["EP1.mkv", "EP2.mkv", "EP3.mkv", "EP4.mkv", "EP5.mkv", "EP6.mkv"], null, { n: 5 }), draw(["海边的录像厅 第01话", "海边的录像厅 第02话", "雨夜便利店 第01话", "雨夜便利店 第02话", "列车不靠站"], 99, { n: 5, rest: false }),
      ["01", "第3话 归途", "[Sub] Some Show - 07 [1080p].mkv", "P2 · 长镜头 · 镜头背后", "银翼杀手 2049"].map(series), wrong];
  });
  assert.deepEqual(got, [["watch 1", "watch 2", "rest", "watch 3", "watch 4", "finale 5"], ["watch 99", "fork 1 3", "fork 2 4", "finale 5"], ["", "", "Some Show", "镜头背后", "银翼杀手 2049"], []]);
});

check("今晚专线：片子放完图自己摊开，点站台就是投票，站到一起马上发车，选好的自动开场", async (p, act, choose) => {
  await metroRoom(p, choose, { step: ["resolve"] });
  assert.equal(await p.evaluate(() => metro.hidden), true, "放着的时候不挡画面");
  await coop(p, { ended: true });
  await says(p, "下一站去哪");
  assert.equal(await p.evaluate(() => ops("complete").length), 1, "放完只报一回");
  // 从 360px 面板切到合窗后，标题出现时侧栏可能还在变宽，甚至两张图都为零宽。
  // 等侧栏的布局结束，给地图下一次绘制机会，独立检查最终的四条边。
  await p.waitForFunction(() => document.querySelector("#video-slot").clientWidth > 0 &&
    !document.querySelector("#yqk-side").getAnimations().some(a => a.transitionProperty === "width"));
  await p.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => done()))));
  assert.deepEqual(await p.evaluate(() => { const a = metro.getBoundingClientRect(), s = document.querySelector("#video-slot").getBoundingClientRect(); return [a.left, a.top, a.width, a.height].map((v, i) => Math.abs(v - [s.left, s.top, s.width, s.height][i]) < 2); }), [true, true, true, true], "正好盖住画面，播控还在外面");
  assert.equal(await p.getAttribute("#yqk-metro", "data-video-hole"), "");
  assert.deepEqual(await p.$$eval(".mt-read button", all => all.map(b => b.textContent)), ["海边的录像厅 第03话，还没人", "雨夜便利店 第05话，还没人", "列车不靠站，还没人"]);
  const at = await spot(p, 2);
  await p.mouse.click(...at);
  await p.waitForSelector(stop(2) + "[aria-pressed=true]", { state: "attached" });
  await p.mouse.click(...at);
  await p.waitForTimeout(80);
  assert.deepEqual(await p.evaluate(() => [ops("pick").map(d => d.choice), YqkPreview.app.getState().room.coop.voters]), [[2], [[], [1], []]], "站着的再点一下不重复发");
  assert.equal(await p.locator(stop(2)).evaluate(b => getComputedStyle(b).backgroundColor), "rgba(0, 0, 0, 0)", "给键盘用的替身不能盖住海报");
  await coop(p, { vote: [2, 1] });
  assert.equal(await p.textContent(stop(1)), "海边的录像厅 第03话，阿屿站在这儿");
  await p.waitForSelector(".mt-clock.on");
  assert.match(await p.innerText('[data-act="metro-resolve"]'), /扳道岔/);
  await coop(p, { vote: [2, 2] });
  assert.equal(await p.evaluate(() => chosen().length), 0, "还差一个人");
  await coop(p, { vote: [3, 2] });
  await says(p, "发车了");
  await p.waitForFunction(() => chosen().length === 1 && metro.hidden, null, { timeout: 7000 });
  assert.deepEqual(await p.evaluate(() => [chosen(), ops("resolve").length, YqkPreview.app.getState().room.playlist.slice(0, 2).map(i => i.id)]), [["12"], 0, ["10", "12"]], "全票不用谁拍板，开场的就是大家站的那部，只放一次");
  await p.waitForFunction(() => sent("control.play").length === 1 && YqkPreview.app.getState().room.clock.paused === false);
  assert.deepEqual(await p.evaluate(() => [sent("control.play")[0].scope, ops("complete").length, YqkPreview.app.getState().room.coop.phase]), ["room", 1, "watching"], "先来的旧时钟不算这部放完；换好片停在开头，等出了画面替大家按一次播放");
  // 放着的时候先投下一站：图照样能开，片子不停
  await act("metro-open");
  await says(p, "正在放");
  await p.waitForTimeout(1100);
  assert.equal(await p.evaluate(() => metro.hidden), false, "自己打开的，不去关它");
});

check("今晚专线：谁也不让就照服务器抽中的演，没演完不说是哪部，成员没有房主的按钮；数到头只扳一次", async (p, act, choose) => {
  await metroRoom(p, choose, { step: ["resolve", "complete"], ended: true, host: false });
  await says(p, "下一站去哪");
  for (const vote of [[1, 3], [2, 3], [3, 1]]) await coop(p, { vote });
  assert.equal(await p.locator('[data-act="metro-resolve"], [data-act="metro-cancel"], [data-act="metro-complete"], [data-act="metro-play"]').count(), 0, "扳道岔、收班都只有房主有");
  await coop(p, { winner: 1, seed: 7, run: [["resolve"]] });
  await says(p, "扳道岔");
  await p.waitForTimeout(900);
  assert.deepEqual(await p.evaluate(() => [metro.querySelector("h2").textContent, metro.innerText.includes("海边的录像厅")]), ["谁也不让，扳道岔", false], "心跳来了也不打断，不提前说出来");
  await coop(p, {});
  await says(p, "发车了");
  assert.match(await p.innerText("#yqk-metro header p"), /海边的录像厅 第03话/, "两票的没抽中也认");
  assert.deepEqual(await p.evaluate(() => [ops().length, chosen()]), [0, []], "成员这边只看，不替房主放");
  // 房主这边：有人站上去才开始数，数完扳一次
  await coop(p, { host: true, run: [["complete"], ["cancel"]] });
  await p.evaluate(() => { const real = setTimeout; window.setTimeout = (f, ms, ...a) => real(f, ms === 20000 ? 400 : ms, ...a); });
  await coop(p, { run: [["start", { layers: LINE }], ["resolve"], ["complete"]], ended: true });
  await p.waitForTimeout(600);
  assert.equal(await p.evaluate(() => ops("resolve").length), 0, "没人站就一直等");
  await coop(p, { vote: [2, 1] });
  await coop(p, { vote: [3, 2] });
  await p.waitForFunction(() => ops("resolve").length === 1);
  await p.waitForTimeout(700);
  assert.equal(await p.evaluate(() => ops("resolve").length), 1);
});

check("今晚专线：荧光笔分批发，自己的回声不重画；别人画的、提醒的都看得见，隔轮的不收", async (p, act, choose) => {
  await metroRoom(p, choose, { step: ["resolve", "complete"], ended: true });
  await says(p, "下一站去哪");
  await spot(p, 1);
  await p.evaluate(() => { window.gaps = []; const ask = YqkPreview.mock.request; YqkPreview.mock.request = (type, d) => { if (d?.args?.op === "stroke") gaps.push(performance.now()); return ask(type, d); }; });
  assert.equal(await p.locator('[data-act="metro-clear"]').count(), 0);
  await p.mouse.move(60, 560);
  await p.mouse.down();
  for (let i = 0; i < 5; i++) { await p.mouse.move(120 + i * 60, i % 2 ? 560 : 520, { steps: 14 }); await p.waitForTimeout(60); }
  await p.mouse.up();
  await p.waitForTimeout(60);
  const [strokes, gaps] = await p.evaluate(() => [ops("stroke"), gaps]);
  if (process.env.YQK_DBG) { console.log(JSON.stringify({ n: strokes.length, per: strokes.map(d => d.points.length), first: strokes[0]?.points[0], last: strokes.at(-1)?.points.at(-1), ink: await p.evaluate(() => [[150,540],[90,545],[200,540],[300,540],[340,530]].map(([x,y]) => inked(x,y,40,[255,106,38]))), top: await p.evaluate(() => [[60,560],[120,520],[180,560],[240,520],[300,560],[360,520]].map(([x,y]) => { const e=document.elementFromPoint(x,y); return e.tagName+"."+String(e.className).slice(0,20)+"#"+e.id; })), stand: await p.locator(".mt-read button").evaluateAll(all => all.map(b => { const r=b.getBoundingClientRect(); return [r.x,r.y,r.width,r.height].map(Math.round); })), err: await p.evaluate(() => toastText()) })); await p.screenshot({ path: process.env.YQK_DBG + Date.now() % 100000 + ".png" }); }
  assert.ok(strokes.length > 1 && strokes.every(d => d.points.length >= 2 && d.points.length <= 24 && d.points.flat().every(v => v >= 0 && v <= 1) && d.round === strokes[0].round), "一批最多 24 个点");
  assert.ok(strokes.slice(1).every((d, i) => JSON.stringify(d.points[0]) === JSON.stringify(strokes[i].points.at(-1))), "前后两批接得上");
  assert.ok(gaps.slice(1, -1).every((t, i) => t - gaps[i] > 100), "一秒不超过十批");
  const orange = [255, 106, 38], blue = [63, 140, 255];
  assert.ok(await p.evaluate(c => inked(150, 540, 40, c), orange) > 40, "画上去了");
  assert.equal(await p.evaluate(() => ops("pick").length), 0, "画画不算投票");
  await act("metro-clear");
  await p.waitForFunction(c => inked(150, 540, 40, c) === 0, orange);
  assert.equal(await p.evaluate(() => ops("clear").length), 1);
  // 别人的：上一轮晚到的不收
  const at = await p.evaluate(() => { const [a, b] = [ops("stroke")[0].points[0], ops("stroke").at(-1).points.at(-1)]; return [a, b]; });
  const theirs = more => p.evaluate(([points, more]) => YqkPreview.mock.setCoop({ signal: { op: "stroke", seat: 2, points, ...more } }), [at, more]);
  await theirs({ round: "f".repeat(16) });
  await theirs({ room_session: "another" });
  await p.waitForTimeout(80);
  assert.equal(await p.evaluate(c => inked(200, 540, 40, c), blue), 0);
  await theirs({});
  await p.waitForFunction(c => inked(200, 540, 40, c) > 40, blue);
  // 右键提醒：离哪个站台近就提醒哪个
  const [x, y] = await spot(p, 3);
  await p.mouse.click(x + 30, y, { button: "right" });
  await p.waitForFunction(() => ops("ping").length === 1);
  assert.deepEqual(await p.evaluate(() => { const { level, choice } = ops("ping")[0]; return [level, choice]; }), [2, 3]);
  // 窄着的时候来过心跳，拉宽后底栏得重新量，不然图一直缩着，下一次心跳又突然跳一下
  await p.setViewportSize({ width: 400, height: 760 });
  await coop(p, {});
  await spot(p, 3);
  await p.setViewportSize({ width: 1280, height: 720 });
  const wide = await spot(p, 3);
  await coop(p, {});
  await p.waitForTimeout(60);
  assert.deepEqual((await spot(p, 3)).map(Math.round), wide.map(Math.round));
});

check("今晚专线：中场写句短评，交齐才一起亮；盲盒匿名塞一部，心跳不冲掉打到一半的字", async (p, act, choose) => {
  await metroRoom(p, choose, { step: ["resolve", "complete"], ended: true });
  for (const vote of [[1, 1], [2, 1], [3, 1]]) await coop(p, { vote });
  await coop(p, { run: [["complete"]] });
  await says(p, "中场小憩");
  await p.evaluate(() => {      // 画布上的字，记下最后一次画是什么时候
    const pen = CanvasRenderingContext2D.prototype, old = pen.fillText;
    window.words = new Map();
    pen.fillText = function (text, ...at) { words.set(text, performance.now()); return old.call(this, text, ...at); };
  });
  await p.fill(".mt-slot [name=text]", "片尾曲一响我就");
  await coop(p, { glow: [{ by: "阿屿", text: "路灯那段太会了", mood: "moved" }] });
  await coop(p, {});
  assert.deepEqual(await p.evaluate(() => [metro.querySelector("[name=text]").value, metro.innerText.includes("路灯")]), ["片尾曲一响我就", false]);
  await p.click('[data-mood="laugh"]');
  await p.click(".mt-slot [type=submit]");
  await p.waitForFunction(() => /2 \/ 3 人写好了/.test(metro.innerText));
  const wrote = await p.evaluate(() => sent("plugin.call").find(d => d.action === "room.afterglow" && d.args.op === "submit").args);
  assert.deepEqual([wrote.text, wrote.mood, Object.keys(wrote).sort().join()], ["片尾曲一响我就", "laugh", "mood,op,room_session,round,text"]);
  await coop(p, { glow: [{ by: "老周", text: "节奏正好", mood: "love" }] });
  await p.waitForFunction(() => sent("plugin.call").filter(d => d.action === "room.afterglow" && d.args.op === "get").length === 1);
  await p.waitForFunction(() => words.has("路灯那段太会了") && words.has("节奏正好"));
  // 盲盒
  await act("metro-complete");
  await says(p, "这站是盲盒");
  await p.waitForFunction(() => performance.now() - words.get("盲盒") < 250 && ["路灯那段太会了", "节奏正好"].every(t => performance.now() - words.get(t) > 400));      // 离开小憩，头顶的话就收起来
  assert.equal(await p.locator('[data-act="metro-resolve"]').isDisabled(), true, "空盒子开不了");
  await pasteInto(p, ".mt-slot [name=url]", "【线性代数】 https://b23.tv/Abc012 复制打开");
  await p.waitForFunction(() => document.querySelector(".mt-slot [name=url]").value === "https://b23.tv/Abc012");
  assert.equal(await p.evaluate(() => ops("submit").length), 0, "分享文案只取出链接，塞不塞自己点");
  await p.fill(".mt-slot [name=url]", "https://www.bilibili.com/video/BV1qW4y1a7fU/?spm_id_from=333.337&p=3&vd_source=abc");
  await coop(p, {});
  await p.click(".mt-slot [type=submit]");
  await p.waitForFunction(() => /里面有 1 部/.test(metro.innerText));
  assert.deepEqual([await p.evaluate(() => { const { op, url, ...rest } = ops("submit")[0]; return [url, Object.keys(rest).sort().join()]; }), await p.locator(".mt-slot").count()], [["https://www.bilibili.com/video/BV1qW4y1a7fU/?p=3", "room_session,round"], 0], "去掉跟踪参数，一人一部");
  await act("metro-resolve");
  await says(p, "发车了");
  assert.match(await p.innerText("#yqk-metro header p"), /盲盒里的片子/);
});

check("今晚专线：旁观的只能看，自己看的不打扰，Esc 收起来不再自己弹；过期的不补发，没推进成给房主留按钮", async (p, act, choose) => {
  await metroRoom(p, choose, { step: ["resolve", "complete"] });
  assert.equal(await p.evaluate(() => metro.hidden), true, "片子还放着，只提醒不摊开");
  await coop(p, { host: false, run: [["cancel"], ["start", { layers: LINE }], ["resolve"], ["complete"]] });
  await p.waitForFunction(() => /先选下一站/.test(toastText()));
  // 自己看：放完了也不弹
  await p.evaluate(() => { YqkPreview.app.getState().room.following = false; });
  await p.evaluate(() => { const st = YqkPreview.app.getState(); YqkPreview.mock.hostEvent("plugin.event", { plugin_id: "sync", name: "room.state", data: { active: true, room_session: st.room.session, following: false, playback: { ...st.room.clock, ended: true } } }); });
  await p.waitForTimeout(200);
  assert.equal(await p.evaluate(() => metro.hidden), true);
  await coop(p, { ended: true });
  await says(p, "下一站去哪");
  await p.keyboard.press("Escape");
  assert.equal(await p.evaluate(() => metro.hidden), true);
  await coop(p, {});
  await p.waitForTimeout(100);
  assert.equal(await p.evaluate(() => metro.hidden), true, "这一步收过就不再弹");
  // 半路进来的
  await coop(p, { me: null, eligible: false });
  await act("metro-open");
  assert.match(await p.innerText("#yqk-metro header"), /你上车前就发车了/);
  assert.equal(await p.locator(".mt-read button:not(:disabled)").count(), 0);
  await p.mouse.click(...await spot(p, 1));
  assert.equal(await p.evaluate(() => ops("pick").length), 0);
  // 过期的操作：说一声，看新的，不替人再点
  await coop(p, { me: 1, eligible: true, host: true });
  await p.evaluate(() => { stub["plugin.call"] = () => Promise.reject({ code: "STALE_COOP", message: "地图已更新，请重新确认" }); });
  await p.mouse.click(...await spot(p, 1));
  await p.waitForFunction(() => /刚变过/.test(toastText()));
  await p.evaluate(() => { delete stub["plugin.call"]; });
  await p.waitForTimeout(150);
  assert.equal(await p.evaluate(() => ops("pick").length), 1);
  // 只有一部的站自动过，没过成就把按钮交给房主
  await p.evaluate(() => { const ask = YqkPreview.mock.request; let once = true; YqkPreview.mock.request = (type, d) => d?.args?.op === "resolve" && once ? (once = false, Promise.reject({ code: "BUSY", message: "请稍后再试" })) : ask(type, d); });
  await coop(p, { run: [["cancel"], ["start", { layers: LINE }]] });
  await p.waitForSelector('#yqk-metro [data-act="metro-resolve"]:not(:disabled)');
  await act("metro-resolve");
  await p.waitForFunction(() => YqkPreview.app.getState().room.coop.phase === "watching");
});

check("今晚专线：走到终点给票根，再排一趟从头来；投票、旧版路线占着时说清楚；心跳不重画", async (p, act, choose) => {
  await metroRoom(p, choose, { step: ["resolve", "complete"], ended: true });
  await says(p, "下一站去哪");
  await p.waitForTimeout(300);
  assert.deepEqual(await p.evaluate(async () => {
    const { mock } = YqkPreview, seen = new MutationObserver(() => {}), side = document.querySelector("#yqk-room-members");
    seen.observe(metro, { subtree: true, childList: true, characterData: true });
    seen.observe(side, { subtree: true, childList: true });
    for (const latency_ms of [31, 32, 33]) mock.hostEvent("plugin.event", { plugin_id: "sync", name: "room.state", data: { latency_ms } });
    await new Promise(done => setTimeout(done, 80));
    return seen.takeRecords().length;
  }), 0);
  for (const vote of [[1, 2], [2, 2], [3, 2]]) await coop(p, { vote });
  await coop(p, { run: [["complete"], ["complete"], ["submit", { url: "https://www.bilibili.com/video/BV1GJ411x7h7/", title: "<img src=x onerror=boom()> 云朵" }], ["resolve"], ["complete"], ["resolve"], ["complete"]] });
  await says(p, "今晚坐了 4 站");
  const bill = (await p.innerText(".mt-ticket")).replace(/\s+/g, " ");
  assert.match(bill, /今晚的放映 SyncCheck\.mkv 02:00 雨夜便利店 第05话 24:17 <img src=x onerror=boom\(\)> 云朵 海边的录像厅 第04话/);
  assert.match(bill, /没坐到的还在片单里：海边的录像厅 03、列车不靠站/);
  assert.equal(await p.locator("#yqk-metro img").count(), 0);
  await act("metro-copy");
  await p.waitForFunction(() => sent("window.copy_text").length === 1);
  assert.match(await p.evaluate(() => sent("window.copy_text")[0].text), /^# 今晚的放映地图\n/);
  await act("metro-again");
  await says(p, "今晚专线");
  // 投票选片开着时发不了车，给个去处
  await p.evaluate(() => { YqkPreview.mock.setBallot({ phase: "open", round: "r9", eligible: true, submitted: null, picked: null, banned: null, winner: null, items: [] }); });
  await act("metro-start");
  await p.waitForFunction(() => /投票选片还开着/.test(toastText()));
  await p.locator('[class*=toast] [data-act="drawer-ballot"]').click();
  assert.equal(await p.evaluate(() => YqkPreview.app.getState().drawer.type), "ballot");
  // 房主是旧版，开了旧的放映路线：说一次，不反复说
  await act("drawer-close");
  const old = level => p.evaluate(level => { YqkPreview.app.getState().toast = null; YqkPreview.mock.hostEvent("plugin.event", { plugin_id: "sync", name: "room.state", data: { spire: { phase: "choosing", round: "a".repeat(16), level, layers: [] } } }); return toastText(); }, level);
  assert.match(await old(1), /旧版放映路线/);
  assert.equal(await old(2), "");
});

check("今晚专线：面板里点开由放映窗来摆，放映窗收着就在面板里开；窄了放得下，提醒只在看得见的窗口说", async (p, act, choose) => {
  await asPanel(p, choose, "room", "mpv");
  await p.evaluate(() => { window.metro = document.querySelector("#yqk-metro"); });
  await coop(p, { host: true });
  await p.evaluate(() => localStorage.removeItem("yqk.metro.call"));
  await act("metro-open");
  await p.waitForFunction(() => localStorage.getItem("yqk.metro.call"));
  assert.equal(await p.evaluate(() => metro.hidden), true, "画面在另一个窗口，图也去那边");
  const shut = (role, player_visible) => p.evaluate(([role, player_visible]) => YqkPreview.mock.hostEvent("window.presentation", { role, docked: "right", wide: true, player_visible, panel_visible: true, seam: 16 }), [role, player_visible]);
  // 放映窗收着、什么都没在放：就在面板里开
  await shut("panel", false);
  await p.evaluate(() => { YqkPreview.app.getState().playback.loaded = false; });
  await act("metro-open");
  await says(p, "今晚专线");
  for (const width of [300, 440, 360]) {
    await p.setViewportSize({ width, height: 640 });
    await p.waitForTimeout(80);
    assert.equal(await p.evaluate(() => { const box = metro.getBoundingClientRect(); return [...metro.querySelectorAll("header, .mt-opts button, .mt-foot, .mt-foot *")].some(el => { const r = el.getBoundingClientRect(); return r.left < box.left - 1 || r.right > box.right + 1; }); }), false, width + " 宽时不出格");
  }
  await act("metro-close");
  // 同一条消息两个窗口都收到，只有看得见的那个说
  const start = async () => { await coop(p, { host: false, run: [["cancel"]] }); await p.evaluate(() => { YqkPreview.app.getState().toast = null; }); await coop(p, { run: [["start", { layers: LINE }]] }); await p.waitForTimeout(120); return p.evaluate(() => toastText()); };
  assert.match(await start(), /排好了今晚专线/);
  await shut("panel", true);
  assert.equal(await start(), "", "放映窗开着，由那边说");
  await shut("player", true);
  assert.match(await start(), /排好了今晚专线/);
});

const HALL = "ui/preview.html#hall";
const hallCheck = (name, body) => check("放映厅：" + name, async (p, act, preset) => {
  await p.waitForFunction(() => YqkPreview.app.hall?.view === "room" && YqkPreview.app.hall.stage.actors.size > 1);
  await p.evaluate(() => {
    const { mock, app } = YqkPreview, ask = mock.request;
    window.sent = [];                                      // 发给房间的动作
    mock.request = (type, d) => { if (d?.action === "room.act") sent.push(d.args); return ask.call(mock, type, d); };
    window.who = name => app.hall.stage.actors.get(name);
    window.film = more => mock.hostEvent("playback.updated", { ...app.getState().playback, ...more });
    window.room = (name, data) => mock.hostEvent("plugin.event", { plugin_id: "sync", name, data });
  });
  await body(p, act, preset);
}, HALL);

check("放映厅只在有透明层的地方出现，别的预览不带它", async p => {
  assert.equal(await p.locator("#yqk-btn-hall, .hall, #yqk-hall-quick").count(), 0);
  assert.equal(await p.evaluate(() => YqkPreview.app.hall), null);
  assert.equal(await p.evaluate(() => document.getElementById("video-slot").style.margin), "");
});

hallCheck("自己做的形象也上今晚专线和打光：图没到先用自带的，换装不闪，坏图不碍事，头不被车窗裁掉", async p => {
  const art = id => JSON.parse(fs.readFileSync(path.join(__dirname, "../market/packages", id, "1.0.0.yqk.json"), "utf8")).png;
  const four = art("yiqikan.conductor"), twelve = art("yiqikan.capybara");
  await p.evaluate(() => {
    const { mock, app } = YqkPreview, ask = mock.request;
    let open; window.gate = new Promise(done => { open = done; });
    window.shutGate = () => { gate = new Promise(done => { open = done; }); }; window.openGate = () => open();
    mock.request = async (type, d) => { if (d?.action === "room.art_get") await gate; return ask(type, d); };
    window.seen = () => app.hall.figure(app.getState().room.members.find(m => m.name === "阿屿"));
    window.own = () => YqkSprites.preset(YqkCast.lookOf("阿屿"));
  });
  const wear = png => p.evaluate(png => { YqkPreview.mock.setWear({ 阿屿: png }); }, png);
  await wear(four);
  assert.equal(await p.evaluate(() => seen() === own()), true, "图还没到，先用自带的");
  await p.evaluate(() => openGate());
  await p.waitForFunction(() => seen().rows === 4);
  await p.evaluate(() => shutGate());
  await wear(twelve);
  assert.equal(await p.evaluate(() => seen().rows), 4, "新的没到，留着刚才那身");
  await p.evaluate(() => openGate());
  await p.waitForFunction(() => seen().rows === 12);
  await wear("iVBORw0KGgoAAAA");
  await p.waitForTimeout(120);
  assert.equal(await p.evaluate(() => seen().rows), 12, "图坏了也不会变没");
  await wear(null);
  await p.waitForFunction(() => seen() === own());
  // 个头：差不多大的用同一个倍数；头顶留白多的，车窗里照样看得到脸
  assert.deepEqual(await p.evaluate(async png => {
    const { fit, bounds, bust, doll } = YqkKit, s = await YqkSprites.decode(png), c = document.createElement("canvas");
    c.width = 144; c.height = 320;
    let g = c.getContext("2d");
    for (let r = 0; r < 4; r++) for (let i = 0; i < 3; i++) { g.fillStyle = "#884422"; g.fillRect(i * 48 + 14, r * 80 + 38, 20, 40); g.fillStyle = "#112233"; g.fillRect(i * 48 + 18, r * 80 + 48, 4, 3); }
    const low = await YqkSprites.decode(c.toDataURL().split(",")[1]), box = document.createElement("canvas"); box.width = 46; box.height = 30; g = box.getContext("2d"); bust(g, low, 0, 0, 46, 30);
    const rows = y => { const d = g.getImageData(0, y, 46, 1).data; for (let i = 3; i < d.length; i += 4) if (d[i] > 40) return true; return false; }, eye = [...g.getImageData(0, 0, 46, 30).data].some((v, i, all) => i % 4 === 0 && v < 40 && all[i + 2] > 40 && all[i + 3] > 200);
    const act = document.createElement("canvas"); act.width = act.height = 60; const q = act.getContext("2d"); doll(q, s, "laugh", 1, 30, 58, 1);
    return [fit(own(), 70, 1) === fit(s, 70, 1), bounds(low).top, rows(0) || rows(1) || rows(2), eye, q.getImageData(0, 0, 60, 60).data.some(Boolean)];
  }, four), [true, 38, true, true, true], "只有四个方向的图，做动作时也不会空");
  // 真的画到线路图上：站台上的小人用的是这张图里的颜色
  await wear(four);
  await p.waitForFunction(() => seen().rows === 4);
  await p.evaluate(LINE => { const m = YqkPreview.mock; m.setCoop({ host: true, run: [["start", { layers: LINE }], ["resolve"], ["complete"]] }); m.setCoop({ ended: true }); }, LINE);
  await p.waitForFunction(() => !document.querySelector("#yqk-metro").hidden);
  const painted = () => p.evaluate(() => {
    const s = seen(), tally = new Map(), c = document.querySelector("#yqk-metro canvas"), d = new Uint32Array(c.getContext("2d").getImageData(0, 0, c.width, c.height).data.buffer);
    for (let y = 0; y < s.h; y++) for (let x = s.w; x < 2 * s.w; x++) { const v = s.pixels[y * s.img.width + x]; if (v >>> 24 === 255) tally.set(v, (tally.get(v) || 0) + 1); }
    const [[main]] = [...tally].filter(([v]) => (v & 255) > 20 && (v >> 8 & 255) > 20 && (v & 255) < 235).sort((a, b) => b[1] - a[1]);
    return d.reduce((n, v) => n + (v === main), 0);
  });
  await p.evaluate(() => { YqkPreview.mock.setCoop({ vote: [2, 2] }); });
  for (let i = 0; i < 30 && await painted() < 12; i++) await p.waitForTimeout(100);
  assert(await painted() >= 12, "站上站台的是自己做的那个");
});

hallCheck("进房间坐后排，银幕给座位让出地方，H 换座位，关掉后恢复原样并记住", async p => {
  const see = () => p.evaluate(() => {
    const s = document.getElementById("video-slot").getBoundingClientRect(), a = document.getElementById("yqk-stage").getBoundingClientRect();
    return { ratio: s.width / s.height, left: s.left - a.left, right: a.right - s.right, below: document.getElementById("yqk-deck").getBoundingClientRect().top - s.bottom,
      margin: document.getElementById("video-slot").style.margin, off: document.querySelector(".hall").classList.contains("off") };
  });
  let now = await see();
  assert(Math.abs(now.ratio - 16 / 9) < .02 && now.below > 80 && now.left > 50 && Math.abs(now.left - now.right) <= 1, JSON.stringify(now));
  assert.deepEqual(await p.evaluate(() => [...YqkPreview.app.hall.stage.actors.keys()].sort()), ["小明", "阿屿"].sort());
  await p.keyboard.press("h");
  await p.waitForFunction(() => YqkPreview.app.hall.view === "front" && !document.querySelector(".hall-fly"));
  now = await see();
  assert.equal(now.margin, "");
  assert.equal(now.off, false);
  await p.click("#yqk-btn-hall");
  assert.equal(await p.locator("[data-hall-view=front]").getAttribute("aria-pressed"), "true");
  await p.click("[data-hall-view=off]");
  await p.waitForFunction(() => YqkPreview.app.hall.view === "off" && document.querySelector(".hall").classList.contains("off"));
  assert.equal((await see()).margin, "");
  assert.equal(await p.locator("#yqk-hall-quick").isVisible(), false);
  await p.reload();
  await p.waitForSelector("#yqk-btn-hall:not(.lit)");
  await p.waitForTimeout(150);
  assert.equal(await p.evaluate(() => YqkPreview.app.hall.view), "off");
});

hallCheck("数字键和小图都能做动作，自己的回声不演第二遍，刷得太快不发", async p => {
  await p.keyboard.press("1");
  assert.equal(await p.evaluate(() => (window.first = who("小明").act)?.id), "laugh");
  await p.waitForTimeout(90);                              // 房间把自己的动作转了回来
  assert.equal(await p.evaluate(() => who("小明").act === first), true);
  await p.click("[data-hall-act=clap]");
  assert.equal(await p.evaluate(() => who("小明").act.id), "clap");
  await p.evaluate(() => room("room.act", { from: "阿屿", a: "popcorn", to: "小明", relay: 3 }));
  assert.deepEqual(await p.evaluate(() => [who("阿屿").act.id, who("阿屿").act.target.name]), ["popcorn", "小明"]);
  for (const key of ["3", "4", "5", "6", "7"]) await p.keyboard.press(key);
  const sent = await p.evaluate(() => window.sent);
  assert(sent.length >= 3 && sent.length <= 4, "发了 " + sent.length);
  assert(sent.every(s => s.room_session !== undefined && !s.to), JSON.stringify(sent));
  await p.evaluate(() => { room("room.act", { from: "阿屿", a: "新版本才有的" }); room("room.act", { from: "不在的人", a: "laugh" }); });
});

hallCheck("按住右键选动作，点一下右键就留着，Esc 收起，点朋友的头是摸摸", async p => {
  await p.mouse.move(400, 300);
  await p.mouse.down({ button: "right" });
  await p.waitForSelector(".hall-wheel.in");
  await p.mouse.move(490, 300, { steps: 4 });
  await p.waitForFunction(() => document.querySelector(".hall-wheel b").textContent === "打 call");
  await p.mouse.up({ button: "right" });
  assert.equal(await p.evaluate(() => who("小明").act.id), "cheer");
  await p.mouse.click(400, 300, { button: "right" });
  await p.waitForTimeout(80);
  assert.equal(await p.locator(".hall-wheel.in").count(), 1);
  await p.keyboard.press("Escape");
  assert.equal(await p.locator(".hall-wheel.in").count(), 0);
  const at = await p.waitForFunction(() => { const m = who("阿屿"), b = document.querySelector(".hall").getBoundingClientRect(); return m.spot && !m.act && { x: b.left + m.spot.head[0], y: b.top + m.spot.head[1] }; });
  const spot = await at.jsonValue(), paused = await p.evaluate(() => YqkPreview.app.getState().playback.paused);
  await p.waitForTimeout(300);                             // 小人的位置隔一会儿才报给页面
  await p.mouse.click(spot.x, spot.y);
  await p.waitForFunction(() => who("小明").act?.id === "pat" && who("小明").act.target.name === "阿屿");
  await p.waitForTimeout(320);
  assert.equal(await p.evaluate(() => YqkPreview.app.getState().playback.paused), paused, "摸头不该暂停影片");
  assert.deepEqual(await p.evaluate(() => ({ a: sent.at(-1).a, to: sent.at(-1).to })), { a: "pat", to: "阿屿" });
});

hallCheck("按住朋友的头一直揉，手跟着鼠标走，松开就停；轻点一下只摸一次", async p => {
  const at = await p.waitForFunction(() => { const m = who("阿屿"), b = document.querySelector(".hall").getBoundingClientRect(); return m.spot && !m.act && { x: b.left + m.spot.head[0], y: b.top + m.spot.head[1] }; });
  const { x, y } = await at.jsonValue(), pats = () => p.evaluate(() => sent.filter(s => s.a === "pat" && s.to === "阿屿").length), rubbing = () => p.evaluate(() => document.querySelector(".hall-rub") !== null);
  const paused = await p.evaluate(() => YqkPreview.app.getState().playback.paused);
  await p.waitForTimeout(300);
  await p.mouse.move(x, y);
  await p.waitForSelector(".hall-pet", { state: "attached" });                    // 指到头上，箭头变成手
  await p.mouse.down();
  await p.waitForFunction(() => who("阿屿").press > 0 && who("小明").act?.id === "pat");
  await p.waitForSelector(".hall-rub", { state: "attached" });
  await p.mouse.move(x + 26, y, { steps: 5 });
  await p.waitForFunction(() => who("小明").act.rub > .3 && who("阿屿").sway > .5);
  await p.mouse.move(x - 26, y, { steps: 5 });
  await p.waitForFunction(() => who("小明").act.rub < -.3 && who("阿屿").sway < -.5);
  await p.waitForFunction(() => sent.filter(s => s.a === "pat").length >= 3, null, { timeout: 4000 });
  assert.equal(await p.evaluate(() => who("小明").act.t < 2), true, "接着摸，手不收回去");
  await p.mouse.move(x - 260, y - 60, { steps: 3 });                              // 拖到别处也不会断，更不会当成拖画面
  assert.equal(await rubbing(), true);
  await p.mouse.up();
  assert.equal(await rubbing(), false);
  const many = await pats();
  await p.waitForFunction(() => !who("小明").act, null, { timeout: 3000 });
  await p.waitForTimeout(700);
  assert.equal(await pats(), many, "松手以后不再摸");
  assert(many <= 6, "一秒一次就够，发了 " + many);
  await p.mouse.click(x, y);
  await p.waitForTimeout(260);
  assert.deepEqual([await pats(), await rubbing()], [many + 1, false]);
  assert.equal(await p.evaluate(() => YqkPreview.app.getState().playback.paused), paused, "摸头不该暂停影片");
  await p.mouse.down();                                                           // 揉着揉着人走了
  await p.waitForSelector(".hall-rub", { state: "attached" });
  await p.evaluate(() => { const r = YqkPreview.app.getState().room; r.members = r.members.filter(m => m.name !== "阿屿"); YqkPreview.app.hall.update(); });
  await p.waitForFunction(() => !document.querySelector(".hall-rub"), null, { timeout: 2500 });
  await p.mouse.up();
});

hallCheck("摸久了会炸毛，过一会儿自己顺回去", async p => {
  await p.evaluate(() => { window.again = setInterval(() => room("room.act", { from: "阿屿", a: "pat", to: "小明" }), 800); });
  await p.waitForFunction(() => who("小明").pats?.n >= 2);
  await p.evaluate(() => { who("小明").pats.n += 11; });        // 不用真的摸满十五下
  await p.waitForFunction(() => who("小明").pats.n >= 15 && who("小明").mess > 0);
  assert.equal(await p.evaluate(() => { const c = document.querySelector(".hall-row"); return c.width > 0 && who("小明").press >= 0; }), true);
  await p.evaluate(() => clearInterval(again));
  await p.waitForFunction(() => !who("小明").mess, null, { timeout: 7000 });
});

hallCheck("按住数字键接着演，聊天里的哈哈哈也会让小人笑，两样都不多发消息", async p => {
  await p.evaluate(() => { YqkCast.ACTS.laugh.dur = .7; });
  await p.keyboard.down("1");
  for (let i = 0; i < 16; i++) { await p.waitForTimeout(70); await p.keyboard.down("1"); }      // 系统按住键时会一直重复
  await p.keyboard.up("1");
  const many = await p.evaluate(() => sent.filter(s => s.a === "laugh").length);
  assert(many >= 2 && many <= 3, "连着演了 " + many + " 遍");
  await p.waitForFunction(() => !who("小明").act);
  const before = await p.evaluate(() => sent.length);
  for (const [text, act] of [["哈哈哈哈太好笑了", "laugh"], ["？？？", "shock"], ["呜呜呜", "cry"], ["666", "clap"], ["awsl", "heart"], ["冲啊！", "cheer"]]) {
    await p.evaluate(t => room("room.chat", { from: "阿屿", text: t, kind: "chat" }), text);
    assert.equal(await p.evaluate(() => who("阿屿").act?.id), act, text);
  }
  await p.evaluate(() => { who("阿屿").act = null; room("room.chat", { from: "阿屿", text: "这集讲了什么？", kind: "chat" }); });
  assert.equal(await p.evaluate(() => who("阿屿").act), null, "普通的话不做动作");
  assert.equal(await p.evaluate(() => sent.length), before, "动作是各自认出来的，不用再发");
});

hallCheck("轻按 R 不会留下轮盘，按住选择、松开执行，切走窗口取消", async p => {
  await p.mouse.move(400, 300);
  await p.evaluate(() => {
    // 连续松手时，宿主对鼠标位置的答复可能还在路上。
    for (const type of ["keydown", "keyup"])
      document.dispatchEvent(new KeyboardEvent(type, { key: "r", bubbles: true, cancelable: true }));
  });
  assert.equal(await p.evaluate(() => YqkPreview.app.hall.open), false);
  await p.keyboard.down("r");
  await p.waitForSelector(".hall-wheel.in");
  await p.mouse.move(490, 300);
  await p.keyboard.up("r");
  await p.waitForFunction(() => sent.some(s => s.a === "cheer"));
  assert.equal(await p.evaluate(() => YqkPreview.app.hall.open), false);
  await p.keyboard.down("r");
  await p.waitForSelector(".hall-wheel.in");
  await p.mouse.move(490, 200);
  await p.evaluate(() => window.dispatchEvent(new Event("blur")));
  await p.waitForFunction(() => !YqkPreview.app.hall.open);
  await p.keyboard.up("r");
  assert.deepEqual(await p.evaluate(() => sent.map(s => s.a)), ["cheer"]);
});

hallCheck("按住 Q 才有激光，成批发给房间，松手收尾；朋友断线光也会灭", async p => {
  await p.mouse.move(300, 300);
  await p.keyboard.down("q");
  await p.mouse.move(520, 380, { steps: 40 });
  await p.waitForFunction(() => sent.some(s => s.pts?.length > 1));
  await p.keyboard.up("q");
  const sent = await p.evaluate(() => window.sent);
  assert(sent.every(s => s.a === "point" && s.pts.length <= 12 && s.pts.every(q => q.every(n => n >= 0 && n <= 1))));
  assert.deepEqual([sent.at(-1).on, sent.at(-1).pts.length, sent[0].on], [false, 0, true]);
  await p.evaluate(() => room("room.act", { from: "阿屿", a: "point", on: true, pts: [[.2, .2], [.3, .25]] }));
  await p.waitForFunction(() => document.querySelector(".hall-point")?.textContent === "阿屿");
  await p.waitForSelector(".hall-point", { state: "detached" });
});

hallCheck("快点 Q 能传到，跳转立即收笔，按住 Q 回房不能恢复旧轨迹", async p => {
  await p.mouse.move(330, 290);
  await p.evaluate(() => room("room.state", { active: true, following: true, playback: { rev: 8, paused: true } }));
  await p.keyboard.press("q");
  await p.waitForFunction(() => sent.some(s => s.on === false));
  assert.deepEqual(await p.evaluate(() => [sent[0].on, sent[0].room_revision, sent.at(-1).on]), [true, 8, false]);
  await p.keyboard.down("q");
  await p.mouse.move(480, 320);
  await p.waitForFunction(() => sent.at(-1).on);
  await p.evaluate(() => room("room.act", { from: "阿屿", a: "point", on: true, room_revision: 8, pts: [[.33, .77]] }));
  await p.waitForSelector(".hall-point");
  await p.evaluate(() => {
    room("room.state", { active: true, following: true, playback: { rev: 9, paused: true } });
    room("room.act", { from: "阿屿", a: "point", on: true, room_revision: 8, pts: [[.8, .3]] });
  });
  assert.equal(await p.locator(".hall-point").count(), 0);
  await p.keyboard.up("q");
  await p.keyboard.down("q");
  await p.mouse.move(580, 420);
  await p.waitForFunction(() => sent.at(-1).on && sent.at(-1).room_revision === 9);
  await p.evaluate(() => {
    room("room.state", { active: true, following: false });
    sent.length = 0;
  });
  await p.mouse.move(200, 200);
  await p.evaluate(() => room("room.state", { active: true, following: true }));
  await p.mouse.move(250, 240);
  await p.waitForTimeout(510);
  await p.keyboard.up("q");
  assert.equal(await p.evaluate(() => sent.some(s => s.on)), false);
});

hallCheck("同名的团子是真朋友，5 回传一次，离座就清掉目标", async p => {
  await p.evaluate(() => {
    window.members = YqkPreview.app.getState().room.members;
    room("room.members", { members: members.map(m => m.me ? m : { ...m, name: "团子" }) });
    room("room.act", { a: "popcorn", from: "团子", to: "小明", relay: 5 });
  });
  await p.waitForSelector(".hall-pass:not([hidden])");
  await p.mouse.move(350, 230);
  await p.keyboard.press("5");
  await p.waitForFunction(() => sent.some(s => s.a === "popcorn"));
  assert.equal(await p.evaluate(() => sent.at(-1).to), "团子");
  await p.waitForSelector(".hall-pass", { state: "hidden" });
  await p.keyboard.press("5");
  await p.waitForFunction(() => sent.filter(s => s.a === "popcorn").length === 2);
  assert.equal(await p.evaluate(() => sent.at(-1).to), undefined);
  await p.evaluate(() => {
    room("room.act", { a: "popcorn", from: "团子", to: "小明" });
    room("room.members", { members });
  });
  await p.waitForTimeout(1300);
  assert.equal(await p.locator(".hall-pass:visible").count(), 0);
});

hallCheck("放完时跟看片尾先到也有散场小票，手动暂停和独看不误报", async p => {
  const ticket = p.locator(".hall-ticket");
  await p.evaluate(() => YqkPreview.mock.request("control.pause", {}));
  await p.evaluate(() => {
    film({ paused: true, ended: false, pos: 23.917, dur: 23.958, title: "（隐藏的文件名）" });
    room("room.state", { active: true, following: true, waiting: false, playback: { rev: 3, paused: true, pos: 23.958 } });
  });
  await p.waitForTimeout(1750);
  assert.equal(await ticket.isVisible(), false, "最后一帧手动暂停不算结束");
  await p.evaluate(() => room("room.state", { playback: { rev: 4, paused: true, ended: true, pos: 23.958 } }));
  await ticket.waitFor({state: "visible", timeout: 3900});
  assert.match(await ticket.locator("strong").innerText(), /^(双人场|\d+ 人场) · 00:24$/);
  await p.waitForFunction(() => sent.some(s => s.a === "clap"));
  await p.evaluate(() => {
    room("room.state", { playback: { rev: 5, paused: false, ended: false, pos: 0 } });
    film({ paused: false, ended: false, pos: 0 });
  });
  await ticket.waitFor({state: "hidden"});
  await p.evaluate(() => {
    window.sent.length = 0;
    room("room.state", { following: false, private: true, playback: { rev: 6, paused: true, ended: true } });
    film({ paused: true, ended: false });
  });
  await p.waitForTimeout(1750);
  assert.equal(await ticket.isVisible(), false);
  await p.evaluate(() => film({ ended: true }));
  await ticket.waitFor({state: "visible", timeout: 3900});
  assert.deepEqual(await p.evaluate(() => sent), [], "自己看的电影结束不自动向房间发动作");
});

// 另搭一座只由假时钟推动的舞台，位置和正在用的那座一样
const benchOf = async (p, names) => {
  await p.clock.install();
  await p.evaluate(names => {
    const { w, h, pic, floor } = YqkPreview.app.hall.stage.state;
    YqkPreview.app.hall.stage.tell({ t: "live", on: false });
    window.requestAnimationFrame = f => setTimeout(() => f(performance.now()), 40);
    window.cancelAnimationFrame = clearTimeout;
    window.bench = YqkStage.mount(document.body);
    window.sit = (box, screen, names) => {
      bench.tell({ t: "scene", box: { x: 0, y: 0, ...box }, pic: screen, floor, view: "room", house: 0, open: 1, snap: true, playing: true, holes: [], bars: { top: 0, bottom: 0 } });
      bench.tell({ t: "seats", list: [...names].map(name => ({ name, me: name === "甲", state: "watch" })) });
    };
    bench.tell({ t: "wardrobe", pixel: true, items: [] });
    sit({ w, h }, pic, names);
    window.does = (from, a, to) => bench.tell({ t: "act", from, a, to });
  }, names);
  await p.clock.runFor(2600);                              // 等人走进来坐下
};

hallCheck("按住 Q 滑到座位上就是逗猫：不算指画面，朋友那边知道在逗谁，停在头上变成手，按住左键接着揉", async p => {
  const at = await (await p.waitForFunction(() => { const m = who("阿屿"), b = document.querySelector(".hall").getBoundingClientRect(); return m.spot && !m.act && { x: b.left + m.spot.head[0], y: b.top + m.spot.head[1], top: b.top + m.spot.top[1], mine: b.left + who("小明").spot.head[0] }; })).jsonValue();
  const paused = () => p.evaluate(() => YqkPreview.app.getState().playback.paused), was = await paused(), gap = (at.y - at.top) / 12, way = at.x > at.mine ? 1 : -1;
  await p.waitForTimeout(300);
  await p.mouse.move(420, 320);
  await p.keyboard.down("q");
  await p.mouse.move(480, 340, { steps: 6 });
  await p.waitForFunction(() => sent.some(s => s.a === "point" && s.on) && who("小明").pen > .5);      // 指画面时自己举着笔
  await p.mouse.move(at.x + way * 17 * gap, at.y, { steps: 8 });
  await p.waitForFunction(() => who("阿屿").hunt && sent.at(-1).a === "tease" && sent.at(-1).to === "阿屿");
  const pens = await p.evaluate(() => sent.filter(s => s.a === "point").map(s => s.on));
  assert.equal(pens.at(-1), false, "先抬笔再逗：" + JSON.stringify(pens));
  assert.equal(await p.locator(".hall-pen").count(), 1);
  await p.waitForFunction(() => who("阿屿").caught?.n > 0, null, { timeout: 6000 });                    // 停着不动，早晚被抓到
  await p.mouse.click(at.x + way * 60 * gap, at.y);
  await p.waitForTimeout(300);
  assert.equal(await paused(), was, "按着 Q 点空了不暂停");
  // 停在头上：手先悬着，按下才揉，松开又悬着
  await p.mouse.move(at.x, at.top + 5 * gap, { steps: 5 });
  await p.waitForFunction(() => who("阿屿").hope > .1 && who("阿屿").sign?.text === "按住左键揉");
  assert.equal(await p.evaluate(() => sent.some(s => s.a === "pat")), false);
  await p.mouse.down();
  await p.waitForSelector(".hall-rub", { state: "attached" });
  await p.mouse.move(at.x + 24, at.y, { steps: 5 });
  await p.waitForFunction(() => who("小明").act?.id === "pat" && who("小明").act.rub > .3 && who("阿屿").press > 0);
  await p.mouse.move(at.x, at.top + 5 * gap);
  await p.mouse.up();
  await p.waitForFunction(() => !who("小明").act && who("阿屿").hope > .1, null, { timeout: 4000 });
  assert.equal(await p.locator(".hall-rub").count(), 0);
  // 回到画面上又是激光笔，松开 Q 全收掉
  await p.evaluate(() => { sent.length = 0; });
  await p.mouse.move(500, 320, { steps: 4 });
  await p.waitForFunction(() => sent.some(s => s.a === "point" && s.on) && !who("阿屿").hunt);
  await p.mouse.move(at.x + way * 17 * gap, at.y, { steps: 3 });
  await p.waitForFunction(() => who("阿屿").hunt);
  await p.keyboard.up("q");
  await p.waitForFunction(() => !who("阿屿").hunt && !who("小明").pen && !document.querySelector(".hall-pen"));
  assert(await p.evaluate(() => sent.filter(s => s.a === "tease").length <= 3 && sent.every(s => s.a !== "point" || s.pts.every(q => q.every(n => n >= 0 && n <= 1)))));
});

hallCheck("朋友逗我，我的小人会去抓，逗人的举着笔；自己发出去的不演第二遍，换片就收", async p => {
  await p.waitForFunction(() => who("小明").spot && who("阿屿").spot && !who("阿屿").act);
  await p.evaluate(() => room("room.act", { from: "小明", a: "tease", to: "阿屿" }));
  await p.waitForTimeout(120);
  assert.equal(await p.evaluate(() => !!who("阿屿").hunt), false);
  await p.evaluate(() => room("room.act", { from: "阿屿", a: "tease", to: "小明" }));
  await p.waitForFunction(() => who("小明").hunt && who("阿屿").pen > .5);
  assert.deepEqual(await p.evaluate(() => [who("小明").act, who("阿屿").act, sent.length]), [null, null, 0]);
  await p.evaluate(() => YqkPreview.app.hall.stage.tell({ t: "clear-points" }));
  await p.waitForFunction(() => !who("小明").hunt && !who("阿屿").pen);
  await p.evaluate(() => room("room.act", { from: "阿屿", a: "tease", to: "小明" }));
  await p.waitForFunction(() => who("小明").hunt);
  await p.waitForFunction(() => !who("小明").hunt, null, { timeout: 4000 });
});

hallCheck("手都是单独飘着的一小只：比头小得多，颜色随人，也跟着银幕光变，不拖胳膊", async p => {
  await benchOf(p, "甲乙丙");
  const size = await p.evaluate(() => { const c = YqkPixel.handOf("pat", who("小明").paint); return [c.w, c.h, typeof YqkPixel.arm]; });
  assert(size[0] <= 18 && size[1] <= 12 && size[2] === "undefined", JSON.stringify(size));
  const seen = await p.evaluate(() => {
    const hue = m => { const c = YqkPixel.handOf("pat", m); return [...c.c.getContext("2d").getImageData(5, 6, 1, 1).data].slice(0, 3); };
    return [hue(YqkCast.paint({ kind: "mochi", hue: 200 })), hue(YqkCast.paint({ kind: "cap", hue: 92 }))];
  });
  assert.notDeepEqual(seen[0], seen[1]);
  // 摸的人和被摸的人之间，从手下面到椅背上面什么都没有
  const between = () => p.evaluate(() => {
    const c = bench.box.querySelector(".hall-row"), k = c.width / parseFloat(c.style.width), top = parseFloat(c.style.top) || 0, a = bench.actors.get("甲"), b = bench.actors.get("乙"), mid = (a.x + b.x) / 2;
    const y0 = Math.round((b.spot.top[1] + 14 * k - top) * k), y1 = Math.round((b.spot.left[1] - top) * k), d = c.getContext("2d").getImageData(Math.round((mid - 2) * k), y0, Math.max(1, Math.round(4 * k)), Math.max(1, y1 - y0)).data;
    let n = 0;
    for (let i = 3; i < d.length; i += 4) if (d[i] > 40) n++;
    return n;
  });
  await p.clock.runFor(400);
  const rest = await between();
  await p.evaluate(() => does("甲", "pat", "乙"));
  await p.clock.runFor(800);
  assert(await p.evaluate(() => bench.actors.get("乙").press > 0));
  assert(await between() <= rest + 4, "两个人中间还拖着胳膊");
  const tone = async rgb => {                              // 银幕换个颜色，手也跟着变
    await p.evaluate(rgb => { bench.tell({ t: "light", rgb: Array.from({ length: 180 }, (_, i) => rgb[i % 3]) }); does("甲", "pat", "乙"); }, rgb);
    await p.clock.runFor(900);
    return p.evaluate(() => { const [r, , b] = bench.actors.get("甲").gloves.pat.c.getContext("2d").getImageData(5, 6, 1, 1).data; return r - b; });
  };
  const warm = await tone([230, 60, 30]), cold = await tone([30, 80, 230]);
  assert(warm > cold + 8, warm + " / " + cold);
  await p.clock.resume();
});

hallCheck("陪看票打开后多坐一位半透明的，短话由它说，题目才上画面；能摸能逗，只在自己这边", async (p, act, choose) => {
  await p.setViewportSize({ width: 1700, height: 960 });
  await p.evaluate(() => YqkPreview.mock.setEngine("mpv"));
  await p.waitForTimeout(350);
  await p.evaluate(async () => { window.at = pos => YqkPreview.mock.request("control.seek", { pos, mode: "absolute", scope: "personal" }); await YqkPreview.mock.request("control.pause", {}); await at(0); await YqkPreview.mock.request("window.open_replay", { entry: YqkPreview.app.getState().playback.entry }); });
  await p.waitForFunction(() => who("陪看")?.spot && !who("陪看").walk);
  assert.deepEqual(await p.evaluate(() => [who("陪看").ghost, who("陪看").npc, who("阿屿").ghost]), [true, true, false]);
  await p.waitForTimeout(350);
  await p.evaluate(() => at(1.1));
  await p.waitForFunction(() => /占个座/.test(document.querySelector(".hall-say")?.textContent || ""));
  assert.equal(await p.locator(".cue").count(), 0, "说得完的就不往画面上摆");
  await p.evaluate(() => at(3));
  await p.waitForSelector(".cue.is-quiz");
  assert.equal(await p.evaluate(() => who("陪看").act?.id), "wave");
  await p.click('[data-cue-pick="0"]');
  await p.evaluate(() => at(8.1));
  await p.waitForFunction(() => /差一点，是 B/.test(document.querySelector(".cue small")?.textContent || ""));
  // 长的话墙上放不下，还是摆卡片
  await p.evaluate(() => { YqkPreview.mock.setReplay([{ kind: "note", at: 20, text: "这一段我来来回回看了三遍才看明白他到底在说什么，你先别急着往下看，停在这里想一想前面那封信是谁写的。" }]); });
  await p.evaluate(() => at(20.1));
  await p.waitForSelector(".cue.is-note");
  await p.evaluate(() => YqkPreview.app.hall.act("pat", "陪看"));
  await p.waitForFunction(() => who("小明").act?.id === "pat" && who("小明").act.target?.name === "陪看");
  assert.deepEqual(await p.evaluate(() => sent.filter(s => s.a !== "point").length), 0, "房间里的人不知道有它");
  await p.evaluate(() => { const st = YqkPreview.app.getState(); return YqkPreview.mock.request("replay.get", { entry: st.playback.entry }).then(r => YqkPreview.mock.request("replay.unload", { entry: r.entry, rev: r.rev })); });
  await p.waitForFunction(() => !who("陪看"));
});

hallCheck("大家一起按住就全场打 call，动作各自演，不多发", async p => {
  await p.evaluate(() => { YqkPreview.mock.setEngine("mpv"); YqkPreview.mock.setNitro({ round: 2, count: 2, needed: 2, base: 1, active: true, available: true }); });
  await p.waitForFunction(() => who("小明").act?.id === "cheer" && who("阿屿").act?.id === "cheer" && who("小明").spot && who("阿屿").spot);
  assert.deepEqual(await p.evaluate(() => sent), []);
  const clear = await p.evaluate(() => { const a = document.querySelector("#yqk-btn-nitro").getBoundingClientRect(), b = document.querySelector(".hall").getBoundingClientRect(), m = [...YqkPreview.app.hall.stage.actors.values()]; return a.right < b.left + Math.min(...m.map(x => x.spot.head[0])) - 40; });
  assert.equal(clear, true, "按钮不伸到座位上");
});

hallCheck("放映厅里撤销条贴在播控牌上面，不压小人，进度条的预览在那儿就让到右边", async p => {
  await p.setViewportSize({ width: 1700, height: 960 });   // 窗口矮时牌子挪到画面上面，本来就碰不着
  await p.evaluate(() => { YqkPreview.mock.setEngine("mpv"); return YqkPreview.mock.request("control.pause", {}); });
  const track = await p.locator("#yqk-seek").boundingBox(), y = track.y + track.height / 2, spots = () => p.evaluate(() => {
    const r = s => document.querySelector(s).getBoundingClientRect(), a = r("#yqk-undo"), b = r("#yqk-deck .yqk-play-group"), h = r(".hall"), heads = [...YqkPreview.app.hall.stage.actors.values()].map(m => h.left + m.spot.head[0]), shot = document.querySelector("#fake-shot")?.getBoundingClientRect();
    return { above: a.bottom <= b.top, inside: a.left >= h.left && a.right <= h.right, free: heads.every(x => a.right < x - 30 || a.left > x + 30), apart: !shot?.width || a.left > shot.right || a.right < shot.left || a.top > shot.bottom || a.bottom < shot.top, left: a.left < h.left + h.width / 2 };
  });
  await p.waitForFunction(() => [...YqkPreview.app.hall.stage.actors.values()].every(m => m.spot));
  await p.mouse.click(track.x + track.width * .7, y);
  await p.waitForSelector("#yqk-undo:not([hidden])");
  await p.waitForTimeout(300);
  assert.deepEqual(await spots(), { above: true, inside: true, free: true, apart: true, left: true });
  await p.evaluate(() => { const shot = document.createElement("i"); shot.id = "fake-shot"; shot.style.cssText = "position:absolute;left:0;bottom:100%;width:190px;height:110px"; document.querySelector(".yqk-seek-tip").append(shot); });
  await p.mouse.move(track.x + track.width * .05, y, { steps: 3 });
  await p.waitForFunction(() => document.querySelector("#yqk-undo").style.right);
  assert.deepEqual(await spots(), { above: true, inside: true, free: true, apart: true, left: false });
});

hallCheck("双窗后排两把锁与侧栏拉耳留出间隔，展开时也能分别点到", async p => {
  const ear = p.locator("#yqk-side-ear");
  const assertSpace = async () => {
    const a = await ear.boundingBox();
    const left = await p.locator("#yqk-btn-lock").boundingBox(), right = await p.locator("#yqk-btn-lock-right").boundingBox();
    assert.ok(a && left && right);
    assert.equal(left.y, right.y);
    assert.ok(a.y - left.y - left.height >= 12, JSON.stringify({ a, left, right }));
    const shell = await p.locator("#yqk-shell").boundingBox();
    assert.ok(Math.abs(a.y + a.height / 2 - shell.y - shell.height / 2) <= 1);
    // 原来被拉耳抢走的正是锁牌靠边的下角，单测中心点会漏掉。
    const hits = await p.evaluate(([a, l, r]) => {
      const at = (x, y) => document.elementFromPoint(x, y)?.closest("button")?.id;
      return [at(a.x + a.width / 2, a.y + a.height / 2), at(l.x + 1, l.y + l.height - 1), at(r.x + r.width - 1, r.y + r.height - 1)];
    }, [a, left, right]);
    assert.deepEqual(hits, ["yqk-side-ear", "yqk-btn-lock", "yqk-btn-lock-right"]);
    return a;
  };
  for (const [width, height, docked, wide] of [[1280, 901, "right", false], [770, 604, "left", false], [1180, 780, "right", true]]) {
    await p.setViewportSize({width, height});
    await p.evaluate(({docked, wide}) => {
      const {mock} = YqkPreview;
      mock.hostEvent("window.presentation", {role:"player", docked, wide, player_visible:true, panel_visible:true});
      mock.hostEvent("window.pointer", {active:true, bottom:false, [docked]:true});
    }, {docked, wide});
    await p.waitForSelector(".role-player.hall-room.show-locks" + (wide ? ".cinema" : ":not(.cinema)") + ' #yqk-side-ear[data-side="' + docked + '"]');
    const a = await assertSpace();
    await p.mouse.move(a.x + a.width / 2, a.y + a.height / 2);
    await p.waitForFunction(() => document.querySelector("#yqk-side-ear").offsetWidth > 60);
    await assertSpace();
    await p.mouse.move(200, 150);
    await p.waitForFunction(() => document.querySelector("#yqk-side-ear").offsetWidth < 24);
    if (!wide) {
      const lock = p.locator(docked === "right" ? "#yqk-btn-lock-right" : "#yqk-btn-lock");
      const b = await lock.boundingBox();
      const x = b.x + (docked === "right" ? b.width - 1 : 1), y = b.y + b.height - 1;
      await p.mouse.click(x, y);
      await p.waitForSelector(".hall-room.locked");
      assert.ok(!await ear.isVisible());
      await p.mouse.click(x, y);
      await p.waitForSelector(".hall-room:not(.locked)");
      await assertSpace();
    }
  }
});

hallCheck("指一下侧边拉耳再移开，墙上的洞跟着伸缩，不留一块黑", async p => {
  await p.setViewportSize({ width: 1300, height: 820 });
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation", { role: "player", docked: "right", wide: true, player_visible: true, panel_visible: true }));
  await p.waitForFunction(() => { const e = document.querySelector("#yqk-side-ear").getBoundingClientRect(); return e.width && e.width < 24; });
  await p.waitForTimeout(500);
  // 拉耳左边 8 像素处：是墙就不透明，露出来就是洞
  const wall = () => p.evaluate(() => { const e = document.querySelector("#yqk-side-ear").getBoundingClientRect(), h = document.querySelector(".hall").getBoundingClientRect(), c = document.querySelector(".hall-back"), k = c.width / parseFloat(c.style.width); return [Math.round(e.width), c.getContext("2d").getImageData(Math.round((e.left - h.left - 8) * k), Math.round((e.top + e.height / 2 - h.top) * k), 1, 1).data[3] > 200]; });
  const [thin, solid] = await wall();
  assert.equal(solid, true);
  const ear = await p.locator("#yqk-side-ear").boundingBox();
  await p.mouse.move(ear.x + ear.width / 2, ear.y + ear.height / 2);
  await p.waitForFunction(() => document.querySelector("#yqk-side-ear").offsetWidth > 60);
  await p.mouse.move(ear.x - 320, ear.y - 170, { steps: 3 });
  await p.waitForFunction(thin => document.querySelector("#yqk-side-ear").getBoundingClientRect().width <= thin + 1, thin);
  await p.waitForTimeout(120);
  assert.deepEqual(await wall(), [thin, true], "移开后墙要补上");
  await p.evaluate(() => document.querySelector("#yqk-side-ear").focus({ focusVisible: true }));      // 键盘走到它上面也一样
  await p.waitForFunction(() => document.querySelector("#yqk-side-ear").offsetWidth > 60);
  await p.evaluate(() => document.activeElement.blur());
  await p.waitForFunction(thin => document.querySelector("#yqk-side-ear").getBoundingClientRect().width <= thin + 1, thin);
  await p.waitForTimeout(120);
  assert.deepEqual(await wall(), [thin, true]);
});

hallCheck("画面留给影片：做动作、丢东西、摸头、喊话最多碰到画面底边的 4%", async p => {
  await benchOf(p, "甲乙丙");
  await p.evaluate(() => {
    // 真的去数：两层画布在画面里最高画到了哪一行，占画面高度的几分之几
    window.reach = () => Math.max(...["hall-row", "hall-air"].map(name => {
      const c = bench.box.querySelector("." + name), k = c.width / parseFloat(c.style.width), top = parseFloat(c.style.top) || 0, s = bench.state.pic;
      if (c.hidden) return 0;
      const y0 = Math.max(0, Math.round((s.y - top) * k)), y1 = Math.round((s.y + s.h - top) * k), x = Math.round(s.x * k), wide = Math.round(s.w * k);
      const d = c.getContext("2d").getImageData(x, y0, wide, y1 - y0).data;
      for (let i = 3; i < d.length; i += 4) if (d[i] > 40) return (y1 - y0 - Math.floor(i / 4 / wide)) / k / s.h;
      return 0;
    }));
  });
  const high = {}, watch = async (name, ms) => {
    for (let t = 0; t < ms; t += 120) { await p.clock.runFor(120); high[name] = Math.max(high[name] || 0, await p.evaluate(() => reach())); }
  };
  await watch("坐着", 480);
  for (const id of ["laugh", "clap", "cheer", "heart", "popcorn", "shock", "hide", "cry"]) {
    await p.evaluate(id => { does("甲", id); does("丙", id); }, id);
    await watch(id, 1560);
  }
  await p.evaluate(() => { does("甲", "heart", "丙"); does("丙", "popcorn", "甲"); });
  await watch("隔着人丢", 1680);
  await p.evaluate(() => { does("甲", "pat", "乙"); does("丙", "pat", "乙"); });
  await watch("两只手一起摸", 1800);
  assert.equal(await p.evaluate(() => bench.actors.get("乙").sign?.text.startsWith("摸摸×")), true, "次数写在名牌上");
  await p.evaluate(() => { for (const n of "甲乙丙") does(n, "clap"); bench.tell({ t: "relay", from: "甲", to: "丙", relay: 9 }); });
  await watch("默契和接力", 2760);
  assert(high.坐着 <= .01, "坐着的时候头顶不进画面，现在 " + high.坐着);
  for (const [name, v] of Object.entries(high)) assert(v <= .045, name + "伸进画面 " + (v * 100).toFixed(1) + "%");
  await p.clock.resume();
});

hallCheck("话挂在两边墙上，第三个人开口就把早说的搬到名牌上，墙窄时都走名牌", async p => {
  await benchOf(p, "甲乙丙");
  const words = () => p.evaluate(() => {
    const s = bench.state.pic, b = bench.box.getBoundingClientRect();
    return { side: [...bench.box.querySelectorAll(".hall-say")].map(t => { const r = t.getBoundingClientRect(); return { text: t.textContent, left: r.right < b.left + b.width / 2, over: r.top < b.top + s.y + s.h, low: b.bottom - r.bottom }; }),
      plate: [...bench.actors.values()].map(m => m.sign?.text || "") };
  });
  await p.evaluate(() => { bench.tell({ t: "say", from: "甲", text: "快看那只猫" }); bench.tell({ t: "say", from: "丙", text: "真的有" }); });
  await p.clock.runFor(300);
  let now = await words();
  assert.deepEqual(now.side.map(t => [t.text, t.left]), [["快看那只猫", true], ["真的有", false]]);
  await p.evaluate(() => bench.tell({ t: "say", from: "乙", text: "哪儿呢" }));
  await p.clock.runFor(300);
  now = await words();
  assert.equal(now.side.length, 2);
  assert(now.side.some(t => t.text === "乙：哪儿呢") && now.plate.filter(Boolean).length === 1, JSON.stringify(now));
  for (const t of now.side) assert(!t.over && t.low >= 58, "话要在画面下面、按钮牌上面 " + JSON.stringify(t));
  await p.evaluate(() => { for (const n of "甲乙丙") bench.tell({ t: "say", from: n, text: "" }); bench.destroy(); });
  await p.evaluate(() => {
    window.bench = YqkStage.mount(document.body);
    bench.tell({ t: "wardrobe", pixel: true, items: [] });
    sit({ w: 640, h: 400 }, { x: 56, y: 6, w: 528, h: 285 }, "甲乙丙丁戊己庚");
  });
  await p.clock.runFor(400);
  await p.evaluate(() => bench.tell({ t: "say", from: "丁", text: "人多的时候话在椅背上走过去，一个字都不少" }));
  await p.clock.runFor(300);
  now = await words();
  assert.deepEqual([now.side.length, now.plate[3]], [0, "人多的时候话在椅背上走过去，一个字都不少"]);
  await p.clock.resume();
});

hallCheck("自己看时右下角多一块牌子，话不压着它：短的不动，长的借对面的墙，两边都占着写到名牌上", async p => {
  await p.setViewportSize({ width: 1700, height: 960 });
  await benchOf(p, "甲乙");
  const scene = (w, plate) => p.evaluate(([w, plate]) => {
    const s = bench.state, h = s.h;
    if (s.w !== w) sit({ w, h }, { x: 200, y: 10, w: w - 400, h: s.pic.h }, "甲乙");
    // 和真页面一样：最下面一排按钮，右边上面多一块「回到房间」，都带编号
    const holes = [{ id: 1, x: 14, y: h - 63, w: 281, h: 34 }, { id: 2, x: w - 383, y: h - 63, w: 369, h: 34 }];
    if (plate) holes.push({ id: 3, x: w - 278, y: h - 99, w: 264, h: 30 });
    bench.tell({ t: "scene", holes, bars: { top: 0, bottom: 0 } });
  }, [w, plate]);
  const say = (who, text) => p.evaluate(([from, text]) => bench.tell({ t: "say", from, text }), [who, text]);
  const seen = () => p.evaluate(() => {
    const b = bench.box.getBoundingClientRect(), s = bench.state;
    return { side: [...bench.box.querySelectorAll(".hall-say:not(.out)")].map(t => { const r = t.getBoundingClientRect(); return { text: t.textContent, left: r.right < b.left + b.width / 2, end: s.w - (r.right - b.left), start: r.left - b.left }; }),
      plate: [...bench.actors.values()].map(m => m.sign?.text || "") };
  });
  const LONG = "刚才那辆车我没看清";
  await scene(1040, false);
  await p.clock.runFor(2600);
  await say("乙", LONG);
  await p.clock.runFor(200);
  let now = await seen();
  assert.deepEqual(now.side.map(t => [t.text, t.left]), [[LONG, false]], "没有牌子时照旧挂自己这边");
  await scene(1040, true);                                 // 倒回去看，牌子冒出来
  await p.clock.runFor(200);
  now = await seen();
  assert.deepEqual([now.side.length, now.plate], [0, ["", LONG]], "正挂着的搬到名牌上");
  await p.clock.runFor(6000);
  await say("乙", LONG);
  await p.clock.runFor(200);
  now = await seen();
  assert.deepEqual(now.side.map(t => [t.text, t.left]), [["乙：" + LONG, true]], "对面的墙空着就借用，写上是谁说的");
  await say("甲", "你倒回去看，我接着放");
  await p.clock.runFor(200);
  now = await seen();
  assert.deepEqual([now.side.map(t => [t.text, t.left]), now.plate[1]], [[["你倒回去看，我接着放", true]], LONG], "墙是甲的，乙的搬到自己名牌上");
  await say("乙", "我也想再看一遍刚才那里");
  await p.clock.runFor(200);
  now = await seen();
  assert.deepEqual([now.side.length, now.side[0].left, now.plate[1]], [1, true, "我也想再看一遍刚才那里"], "两边都占着就写名牌，不把甲的挤掉");
  await p.clock.runFor(8000);
  await say("乙", "哈哈");
  await p.clock.runFor(200);
  now = await seen();
  assert.deepEqual(now.side.map(t => [t.text, t.left]), [["哈哈", false]], "放得下的短话不挪");
  assert(now.side[0].end >= 278 + 4, "离牌子还有空 " + JSON.stringify(now));
  await p.clock.runFor(5000);
  await scene(1500, true);                                 // 窗口宽了，长话也挂得下，只是要折行
  await p.clock.runFor(2600);
  await say("乙", "刚才那辆车我没看清，你能不能等我一下，我倒回去再看一眼就来");
  await p.clock.runFor(200);
  now = await seen();
  assert.equal(now.side.length, 1);
  assert(!now.side[0].left && now.side[0].end >= 278 + 4, "折行也不能伸到牌子下面 " + JSON.stringify(now));
  await p.clock.resume();
});

hallCheck("指着进度条大家一起转头看，自己看时座位给第二条灯带让位，按钮牌收起时孔也合上", async p => {
  const face = () => p.evaluate(() => [who("小明").face, who("阿屿").face]);
  const aim = at => p.evaluate(at => document.getElementById("yqk-shell").dispatchEvent(new CustomEvent("yqk-aim", { detail: at })), at);
  const seen = want => p.waitForFunction(want => who("小明").face === want && who("阿屿").face === want, want);
  await seen(3);                                           // 平时背对着我们看银幕
  await aim(.97);
  await seen(2);
  await aim(.03);
  await seen(1);
  await aim(null);
  await seen(3);
  assert.deepEqual(await face(), [3, 3]);
  const top = () => p.evaluate(() => who("小明").spot.top[1]);
  await p.waitForTimeout(200);
  const before = await top(), unit = await p.evaluate(() => parseFloat(document.getElementById("yqk-shell").style.getPropertyValue("--hall-u")));
  assert(unit >= 1, "按钮牌的边框要跟画格一样粗，--hall-u 是 " + unit);
  await p.locator("[data-act=mode-solo]:visible").first().click();
  await p.waitForFunction(() => YqkPreview.app.hall.stage.state.floor === 24);
  await p.waitForFunction(y => who("小明").spot.top[1] < y - 6 && who("小明").spot.top[1] > y - 16, before);
  await p.evaluate(() => YqkPreview.mock.hostEvent("window.presentation", { role: "player", docked: "right", player_visible: true, panel_visible: true, wide: true }));
  await p.waitForSelector("#yqk-shell.cinema.role-player");
  await p.mouse.move(300, 200);
  // 墙那一层在这三个地方是不是露出页面：按钮牌、灯带上半截、最底下那一线
  const open = () => p.evaluate(() => {
    const c = document.querySelector(".hall-back"), b = c.getBoundingClientRect(), k = c.width / b.width;
    return [45, 15, 2].map(up => c.getContext("2d").getImageData(Math.round((30 - b.left) * k), Math.floor((innerHeight - up - b.top) * k), 1, 1).data[3] === 0);
  });
  await p.waitForFunction(() => document.querySelector(".hall-back").clientWidth === innerWidth);
  await p.waitForTimeout(400);
  assert.deepEqual(await open(), [true, true, true], "按钮牌和灯带都要露出来");
  await p.waitForSelector("#yqk-shell.idle", { timeout: 5500 });
  await p.waitForTimeout(300);
  assert.deepEqual(await open(), [false, false, true], "收起后只剩一线灯带");
});

hallCheck("灯亮后座位逐步降帧，安静二十秒停画，互动后立即醒来", async p => {
  await p.clock.install();
  await p.evaluate(() => {
    window.bench = YqkStage.mount(document.body);
    bench.tell({ t: "scene", box: { x: 0, y: 0, w: 640, h: 400 }, pic: { x: 50, y: 12, w: 540, h: 304 },
      house: .74, open: 1, view: "room", snap: true, playing: false });
    bench.tell({ t: "seats", list: [{ name: "座位", me: true, state: "watch" }] });
    const ctx = bench.box.querySelector(".hall-row").getContext("2d"), clear = ctx.clearRect.bind(ctx);
    window.draws = 0;
    ctx.clearRect = (...args) => { ++window.draws; clear(...args); };
  });
  const count = async () => {
    await p.evaluate(() => { window.draws = 0; });
    await p.clock.runFor(500);
    return p.evaluate(() => window.draws);
  };
  await p.clock.runFor(2200);
  await p.clock.fastForward(10500);
  const slow = await count();
  assert(slow > 0 && slow <= 4, "静置半秒重画了 " + slow + " 次");
  await p.clock.fastForward(11000);
  await p.clock.runFor(300);
  assert.equal(await count(), 0);
  await p.evaluate(() => bench.tell({ t: "act", from: "座位", a: "laugh" }));
  assert(await count() >= 10);
  await p.evaluate(() => bench.destroy());
  await p.clock.resume();
});

hallCheck("静止画面取色一次，暂停时换帧、恢复播放都能继续更新", async p => {
  await p.evaluate(async () => {
    const m = YqkPreview.mock, ask = m.request;
    window.reads = 0;
    m.request = (type, d) => {
      if (type === "window.light") reads++;
      return ask.call(m, type, d);
    };
    await m.request("control.pause");
  });
  await p.waitForFunction(() => reads > 0 && YqkPreview.app.getState().playback.paused);
  const n = await p.evaluate(() => reads);
  await p.waitForTimeout(2450);
  assert.equal(await p.evaluate(() => reads), n);
  await p.evaluate(() => film({ paused: true, pos: 111.5 }));
  await p.waitForFunction(n => reads > n, n);
  const after = await p.evaluate(() => reads);
  await p.evaluate(() => YqkPreview.mock.request("control.play"));
  await p.waitForFunction(n => reads >= n + 2, after);
});

hallCheck("加载时合上幕布，首帧迟迟不来也会拉开；散场有小票，点一下收起", async p => {
  await p.evaluate(() => YqkPreview.mock.request("control.pause"));
  await p.evaluate(() => film({ replacing: true, loading: true, title: "葬送的芙莉莲 第 12 话" }));
  await p.waitForFunction(() => YqkPreview.app.hall.stage.smooth.open === 0 && document.querySelector(".hall-card:not([hidden]) strong")?.textContent === "葬送的芙莉莲 第 12 话", null, { timeout: 9000 });
  await p.evaluate(() => film({ replacing: false, loading: false }));
  await p.waitForFunction(() => YqkPreview.app.hall.stage.smooth.open === 1 && document.querySelector(".hall-card").hidden, null, { timeout: 9000 });
  await p.clock.install();
  await p.evaluate(() => film({ ready: false }));
  assert.equal(await p.evaluate(() => YqkPreview.app.hall.stage.state.open), 0);
  await p.clock.fastForward(10100);
  assert.equal(await p.evaluate(() => YqkPreview.app.hall.stage.state.open), 1);
  await p.clock.resume();
  await p.evaluate(() => { film({ ready: true }); film({ ended: true, paused: true }); });
  await p.waitForSelector(".hall-ticket:not([hidden])");
  const text = await p.innerText(".hall-ticket");
  assert(/葬送的芙莉莲 第 12 话/.test(text) && /小明、阿屿|阿屿、小明/.test(text), text);
  await p.mouse.click(300, 250);
  await p.waitForSelector(".hall-ticket", { state: "hidden" });
});

hallCheck("看直播时地面灯带整条亮着，小人照常互动，直播断了不发散场小票", async p => {
  await p.evaluate(() => film({ live: true, dur: null, pos: 40 }));
  await p.waitForSelector("#yqk-shell.is-live.hall-room");
  await p.waitForFunction(() => who("小明").spot && who("阿屿").spot);
  const strip = await p.evaluate(() => {
    const box = document.querySelector(".yqk-seek-stack").getBoundingClientRect(), line = document.querySelector(".yqk-live-line"), at = getComputedStyle(line, "::before");
    return { h: box.height, wide: line.getBoundingClientRect().width === box.width, tall: at.height, seats: who("小明").spot.top[1] };
  });
  assert.deepEqual([strip.h, strip.wide, strip.tall], [13, true, "5px"]);
  await p.keyboard.press("1");
  await p.waitForFunction(() => sent.some(d => d.a === "laugh"));
  await p.evaluate(() => film({ live: true, dur: null, ended: true, paused: true }));
  await p.waitForTimeout(1900);
  assert.equal(await p.locator(".hall-ticket").isVisible(), false);
  assert.equal(await p.evaluate(() => who("小明").spot.top[1]) - strip.seats < 12, true);
});

hallCheck("坐后排时锁和拉耳是墙上的方牌子，贴近看换回圆的", async p => {
  await p.mouse.move(300, 200);
  const look = () => p.evaluate(() => ["#yqk-btn-lock", "#yqk-side-ear"].map(s => { const el = document.querySelector(s), css = getComputedStyle(el); return el.offsetWidth ? [css.borderTopLeftRadius, css.backgroundColor] : null; }));
  await p.waitForSelector("#yqk-btn-lock:visible");
  const rear = await look();
  assert.deepEqual(rear[0], ["0px", "rgb(29, 17, 24)"]);
  await p.keyboard.press("h");
  await p.waitForFunction(() => YqkPreview.app.hall.view === "front");
  assert.equal((await look())[0][0], "19px");
});

hallCheck("散场小票有全场合影，按 C 复制成图片，只含票面上的内容", async p => {
  // 进厅过渡结束后才会安排首次提示。等它排在散场小票前，避免覆盖复制成功提示。
  await p.waitForSelector(".hall-fly", { state: "detached" });
  await p.evaluate(() => {
    window.copied = [];                                    // 不碰系统剪贴板
    Object.defineProperty(navigator, "clipboard", { value: { write: async items => { copied.push(await items[0].getType("image/png")); } } });
  });
  await p.evaluate(() => YqkPreview.mock.request("control.pause"));
  await p.evaluate(() => film({ ended: true, paused: true, title: "（隐藏的文件名）", local_title: "私人片名.mkv" }));
  await p.waitForSelector(".hall-ticket.in canvas");
  assert.equal(await p.textContent("#yqk-deck-title"), "私人片名.mkv");
  assert.doesNotMatch(await p.innerText(".hall-ticket"), /私人片名|隐藏的文件名/);
  const seen = await p.evaluate(() => { const c = document.querySelector(".hall-ticket canvas"), d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data; return { ratio: c.width / parseFloat(c.style.width) / devicePixelRatio, colors: new Set(new Uint32Array(d.buffer)).size }; });
  assert(Math.abs(seen.ratio - 1) < .01, "合影按屏幕像素画，不放大糊掉");
  assert(seen.colors > 24, "合影里有人，颜色 " + seen.colors);
  await p.evaluate(() => {
    const pen = CanvasRenderingContext2D.prototype;
    window.beforeCopy = pen.fillText;
    window.printed = [];
    pen.fillText = function (word, ...at) { printed.push(word); return beforeCopy.call(this, word, ...at); };
  });
  await p.keyboard.press("c");
  await p.waitForFunction(() => copied.length === 1);
  const printed = await p.evaluate(() => { CanvasRenderingContext2D.prototype.fillText = beforeCopy; return window.printed.join("|"); });
  const flat = text => text.replace(/[|\s]/g, "");
  assert(flat(printed).includes(flat(await p.innerText(".hall-ticket strong"))), printed);
  assert.doesNotMatch(flat(printed), /私人片名|隐藏的文件名/);
  const pic = await p.evaluate(async () => { const b = await createImageBitmap(copied[0]), t = document.querySelector(".hall-ticket"); return { type: copied[0].type, size: copied[0].size, w: b.width / t.offsetWidth, h: b.height / t.offsetHeight }; });
  assert.equal(pic.type, "image/png");
  assert(pic.w === 2 && pic.h > 1.8 && pic.h < 2 && pic.size < 600000, JSON.stringify(pic));
  await p.waitForFunction(() => /已复制成图片/.test(document.body.innerText));
  assert.equal(await p.locator(".hall-ticket:not([hidden])").count(), 1, "复制完票还在");
  // 片名太长：图上的字和票面一样只到第二行，末尾有省略号
  const words = await p.evaluate(() => {
    const pen = CanvasRenderingContext2D.prototype, old = pen.fillText, out = [], { stage } = YqkPreview.app.hall;
    pen.fillText = function (text, ...at) { out.push(text); return old.call(this, text, ...at); };
    stage.tell({ t: "ticket", title: "某个名字特别长的动画第二季 第十八话 会议开始之前大家先坐下来喝杯茶再慢慢说", when: "今天", people: "小明", counts: [], moment: "" });
    out.length = 0;
    stage.tell({ t: "print" });
    pen.fillText = old;
    return out.join("|");
  });
  assert(/第二季.*第十八话.*…/.test(words) && !/慢慢说|复制成图片/.test(words), words);
  await p.keyboard.press("Escape");
  await p.waitForSelector(".hall-ticket", { state: "hidden" });
});

hallCheck("自己看默认不打扰，按 H 才进来，旁边坐着猫；减少动态时不飞", async (p, act, choose) => {
  await p.emulateMedia({ reducedMotion: "reduce" });
  await choose("solo");
  await p.waitForFunction(() => YqkPreview.app.hall.view === "off");
  await p.evaluate(() => { window.flew = 0; new MutationObserver(l => l.forEach(m => m.addedNodes.forEach(n => { if (n.className === "hall-fly") flew++; }))).observe(document.querySelector(".hall"), { childList: true, subtree: true }); });
  await p.keyboard.press("h");
  await p.waitForFunction(() => YqkPreview.app.hall.view === "room" && who("团子"));
  assert.equal(await p.evaluate(() => YqkPreview.app.hall.stage.state.calm), true);
  await p.keyboard.press("h");
  await p.waitForFunction(() => YqkPreview.app.hall.view === "front");
  assert.equal(await p.evaluate(() => flew), 0);
  assert.equal(await p.locator("#yqk-hall-quick").isVisible(), false);
});

hallCheck("一个人看时按住 Q 逗团子，抓到就记数，什么也不往外发", async (p, act, choose) => {
  await choose("solo");
  await p.keyboard.press("h");
  await p.waitForFunction(() => YqkPreview.app.hall.view === "room" && who("团子")?.spot && !who("团子").walk);
  await p.waitForTimeout(350);
  const at = await p.evaluate(() => { const m = who("团子"), b = document.querySelector(".hall").getBoundingClientRect(); return { x: b.left + m.spot.head[0], y: b.top + m.spot.head[1], g: (m.spot.head[1] - m.spot.top[1]) / 12 }; });
  await p.mouse.move(at.x + 15 * at.g, at.y);
  await p.keyboard.down("q");
  await p.waitForFunction(() => who("团子").caught?.n > 0 && who("我").pen === 1, null, { timeout: 6000 });
  await p.mouse.move(at.x, at.y - 8 * at.g);
  await p.waitForFunction(() => who("团子").cozy > 0, null, { timeout: 3000 });      // 等不及，自己蹭上来
  await p.keyboard.up("q");
  await p.waitForFunction(() => !who("团子").hunt);
  assert.deepEqual(await p.evaluate(() => sent), []);
});

test("正式页面：播控压着画面时说一声压了多少，收起、固定上下栏和重新连上都对得上", async t => {
  const app = path.resolve(__dirname, "../desktop/app"), errors = [];
  const c = await browser.newContext({ viewport: { width: 1000, height: 640 }, locale: "zh-CN" });
  t.after(async () => { await c.close(); assert.deepEqual(errors, []); });
  c.on("weberror", e => errors.push(e.error().message));
  await c.route(/^https?:/, r => {
    const u = new URL(r.request().url());
    if (u.origin !== "https://ui.yiqikan.example") { errors.push("不应访问网络 " + u.href); return r.abort(); }
    return r.fulfill({ path: path.join(app, u.pathname) });
  });
  await c.addInitScript({ path: path.join(app, "ui/mock-client.js") });
  await c.addInitScript(() => {
    const mock = YqkMockClient.create(), hear = [], post = d => setTimeout(() => hear.forEach(f => f({ data: JSON.parse(JSON.stringify(d)) })));
    const state = { bridge: true, player: true, role: "player", docked: "right", player_visible: true, panel_visible: true, wide: true, aspect: 16 / 9 };
    mock.loadPreset("solo");
    window.host = { state, asked: [], event: (type, payload) => post({ event: true, type, payload }) };
    mock.onEvent(e => e.type.startsWith("window.") || host.event(e.type, e.payload));
    window.chrome = { webview: { addEventListener: (name, f) => hear.push(f), async postMessage({ id, type, payload }) {
      host.asked.push([type, payload]);
      const mine = { "window.state": state, "window.compact": state, "window.hall": null, "window.video": null, "control.subtitle_room": {} };
      try { post({ id, ok: true, data: type in mine ? mine[type] : await mock.request(type, payload) }); }
      catch (e) { post({ id, ok: false, error: { code: e.code, message: e.message } }); }
    } } };
  });
  const p = await c.newPage();
  p.setDefaultTimeout(6000);
  await p.goto("https://ui.yiqikan.example/index.html");
  await p.waitForSelector("#yqk-shell.role-player.is-playing.cinema");
  const said = () => p.evaluate(() => host.asked.filter(a => a[0] === "control.subtitle_room").map(a => a[1]));
  const last = want => p.waitForFunction(want => JSON.stringify(host.asked.filter(a => a[0] === "control.subtitle_room").at(-1)?.[1]) === want, JSON.stringify(want));
  const measure = () => p.evaluate(() => {
    const s = document.getElementById("video-slot").getBoundingClientRect(), h = document.getElementById("yqk-header").getBoundingClientRect(), d = document.getElementById("yqk-deck").getBoundingClientRect();
    return { top: Math.round((h.bottom - s.top) / s.height * 1000) / 1000, bottom: Math.round((s.bottom - d.top) / s.height * 1000) / 1000, smooth: true };
  });
  await p.mouse.move(500, 620, { steps: 3 });
  await p.waitForFunction(() => !document.getElementById("yqk-shell").matches(".idle,.tucking"));
  const open = await measure();
  assert(open.top > .05 && open.bottom > .1 && open.bottom < .3, JSON.stringify(open));
  await last(open);
  const count = (await said()).length;
  await p.mouse.move(520, 615, { steps: 3 });              // 播控一直开着，心跳和鼠标都不重说
  await p.waitForTimeout(500);
  assert.equal((await said()).length, count);
  await p.mouse.move(500, 300, { steps: 2 });
  await p.waitForSelector("#yqk-shell.tucking, #yqk-shell.idle", { state: "attached" });
  await last({ top: 0, bottom: 0, smooth: true });
  await p.waitForSelector("#yqk-shell.idle", { state: "attached" });
  await p.mouse.move(500, 620, { steps: 3 });
  await last(open);
  await p.evaluate(() => host.event("window.state", { ...host.state, bridge: false }));      // 桥接重开，新的那边什么都不知道
  await p.waitForTimeout(150);
  await p.evaluate(() => { host.asked.length = 0; host.event("window.state", host.state); });
  await p.mouse.move(505, 618, { steps: 3 });
  await last(await measure());
  await p.evaluate(() => host.event("window.state", { ...host.state, wide: false }));      // 固定上下栏：画面让出位置，字幕不用再让
  await p.waitForFunction(() => !document.getElementById("yqk-shell").classList.contains("cinema"));
  await last({ top: 0, bottom: 0, smooth: true });
});

test("正式页面和透明层是两张网页，用频道接上，坐标、动作和关闭都对得上", async t => {
  const app = path.resolve(__dirname, "../desktop/app"), errors = [];
  const c = await browser.newContext({ viewport: { width: 1280, height: 800 }, locale: "zh-CN" });
  t.after(async () => { await c.close(); assert.deepEqual(errors, []); });
  c.on("weberror", e => errors.push(e.error().message));
  await c.route(/^https?:/, r => {
    const u = new URL(r.request().url());
    if (u.origin !== "https://ui.yiqikan.example") { errors.push("不应访问网络 " + u.href); return r.abort(); }
    return r.fulfill({ path: path.join(app, u.pathname) });
  });
  await c.addInitScript({ path: path.join(app, "ui/mock-client.js") });
  await c.addInitScript(() => {                            // 假的宿主：播放和房间用演示数据，窗口请求自己答
    if (!location.pathname.endsWith("index.html")) return;
    const mock = YqkMockClient.create(), hear = [], post = d => setTimeout(() => hear.forEach(f => f({ data: JSON.parse(JSON.stringify(d)) })));
    const state = { bridge: true, player: true, role: "combined", docked: "none", player_visible: true, panel_visible: true, aspect: 2 };
    // 用透明层上报的实际头部坐标，不依赖影片比例、座位尺寸或旧播控高度。
    const positions = new BroadcastChannel("yqk.hall");
    positions.onmessage = ({data}) => { if (data.t === "spots") host.seats = data.list; };
    mock.hall = "layer";
    mock.loadPreset("room");
    window.host = { state, asked: [], event: (type, payload) => post({ event: true, type, payload }) };
    mock.onEvent(e => e.type.startsWith("window.") || host.event(e.type, e.payload));
    window.chrome = { webview: { addEventListener: (name, f) => hear.push(f), async postMessage({ id, type, payload }) {
      host.asked.push([type, payload]);
      const fresh = !host.asked.slice(0, -1).some(a => a[0] === "window.hall");
      if (type === "window.hall" && payload.on && fresh) openLayer();
      const mine = { "window.state": state, "window.compact": state, "window.hall": { layer: true, fresh }, "window.track": { x: .3, y: .4 }, "window.video": null };
      try { post({ id, ok: true, data: type in mine ? mine[type] : await mock.request(type, payload) }); }
      catch (e) { post({ id, ok: false, error: { code: e.code, message: e.message } }); }
    } } };
  });
  const p = await c.newPage(), layer = await c.newPage();
  p.setDefaultTimeout(4000);
  layer.setDefaultTimeout(4000);
  await p.exposeFunction("openLayer", () => { layer.goto("https://ui.yiqikan.example/hall.html"); });
  await p.goto("https://ui.yiqikan.example/index.html");
  await layer.waitForSelector(".hall:not(.off)", { state: "attached" });
  const asked = type => p.evaluate(t => host.asked.filter(a => a[0] === t).map(a => a[1]), type);
  assert.deepEqual(await asked("window.hall"), [{ on: true, dpr: 1 }]);
  await layer.waitForFunction(() => document.querySelector(".hall").style.width === "960px");
  const area = await p.evaluate(() => { const a = document.getElementById("yqk-stage").getBoundingClientRect(); return [a.left, a.top, a.width, document.getElementById("yqk-deck").getBoundingClientRect().top - a.top].map(Math.round); });
  assert.deepEqual(await layer.evaluate(() => { const r = document.querySelector(".hall").getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }), area);
  await p.waitForFunction(() => { const v = host.asked.filter(a => a[0] === "window.video").at(-1)[1]; return Math.abs(v.width / v.height - 2) < .02; });      // 银幕按影片的形状挂
  const film = (await asked("window.video")).at(-1);
  assert.deepEqual([film.holes, film.floats], [[], []], "按钮都在银幕外面，画面不用挖洞");
  assert(await layer.evaluate(() => { const g = document.querySelector(".hall-back").getContext("2d"), at = (x, y) => g.getImageData(x, y, 1, 1).data[3]; return at(480, 300) === 0 && at(480, 640) === 255; }), "银幕处透明，墙不透明");
  await p.keyboard.down("q");
  await p.waitForFunction(() => host.asked.some(a => a[0] === "window.track" && a[1].on && a[1].cursor === false));
  await layer.waitForSelector(".hall-air:not([hidden])", { state: "attached" });
  await p.keyboard.up("q");
  await p.waitForFunction(() => host.asked.filter(a => a[0] === "window.track").at(-1)[1].on === false);
  // 按在朋友头上：宿主报 down，松手报 up。中间藏起箭头，一直在摸
  await p.waitForTimeout(350);
  const pats = () => p.evaluate(() => host.asked.filter(a => a[0] === "plugin.call" && a[1].action === "room.act" && a[1].args.a === "pat").length);
  await p.waitForFunction(() => host.seats?.some(s => s.name === "阿屿"));
  const head = await p.evaluate(() => {
    const pt = host.seats.find(s => s.name === "阿屿");
    const a = document.querySelector("#yqk-stage").getBoundingClientRect();
    const r = document.querySelector("#video-slot").getBoundingClientRect();
    const x = a.left + pt.x, y = a.top + pt.y;
    host.event("window.gesture", { kind: "down", x: (x-r.left)/r.width, y: (y-r.top)/r.height });
    return {x, y};
  });
  await p.waitForFunction(() => host.asked.some(a => a[1]?.args?.a === "pat"));
  assert.equal(await pats(), 1, "按得到朋友的头");
  await p.waitForFunction(() => { const t = host.asked.filter(a => a[0] === "window.track").at(-1)[1]; return t.on && t.cursor === false; });
  await p.waitForFunction(() => host.asked.filter(a => a[1]?.args?.a === "pat").length >= 2, null, { timeout: 3000 });
  await p.evaluate(() => { host.event("window.gesture", { kind: "up", x: .5, y: .9 }); });
  await p.waitForFunction(() => host.asked.filter(a => a[0] === "window.track").at(-1)[1].on === false);
  await p.waitForTimeout(600);
  // 后排座位在银幕外，按下的是网页，不会收到 VideoSurface 的 up。
  // 揉着切换窗口、丢失指针捕获时，即使收不到 pointerup，也得立即收手。
  await p.mouse.move(head.x, head.y);
  for (const cancel of ["blur", "lostpointercapture"]) {
    await p.evaluate(() => {
      host.held = false;
      document.addEventListener("pointerdown", e => host.petPointer = e.pointerId, { once: true });
      document.querySelector("#yqk-stage").addEventListener("gotpointercapture", () => { host.held = true; }, { once: true });
    });
    await p.mouse.down();
    await p.waitForSelector(".hall-rub", { state: "attached" });
    // 捕获到下一次鼠标事件才生效。没生效就放掉，浏览器什么也不会通知
    await p.mouse.move(head.x + 2, head.y);
    await p.waitForFunction(() => host.held);
    await p.evaluate(type => {
      if (type === "blur") window.dispatchEvent(new Event(type));
      else document.querySelector("#yqk-stage").releasePointerCapture(host.petPointer);
    }, cancel);
    await p.mouse.move(head.x + 4, head.y);
    // 浏览器晚一拍才通知丢了捕获，机器忙的时候等它一下，收手以后一下都不能多摸
    await p.waitForFunction(() => !document.querySelector(".hall-rub"), null, { timeout: 600 }).catch(() => assert.fail("离开窗口后仍在揉头 " + cancel));
    const before = await pats();
    await p.waitForTimeout(1000);
    assert.equal(await pats(), before, "取消后不继续向朋友发动作");
    await p.mouse.up();
  }
  await p.evaluate(() => { host.event("window.gesture", { kind: "right_down", x: .5, y: .4 }); });
  await layer.waitForSelector(".hall-wheel.in");
  await p.evaluate(() => { host.event("window.track", { x: .36, y: .55 }); });
  await layer.waitForFunction(() => /按键/.test(document.querySelector(".hall-wheel small").textContent));
  await p.evaluate(() => { host.event("window.gesture", { kind: "right_up", x: .5, y: .5 }); });
  await p.waitForFunction(() => host.asked.some(a => a[0] === "plugin.call" && a[1].action === "room.act" && a[1].args.a !== "point"));
  await p.evaluate(() => {                                 // 全屏时轮盘开着，Esc 先收轮盘，再按一次才退出全屏
    host.event("window.state", { ...host.state, fullscreen: true });
    for (const kind of ["right_down", "right_up"]) host.event("window.gesture", { kind, x: .5, y: .4 });
  });
  await layer.waitForSelector(".hall-wheel.in");
  await p.keyboard.press("Escape");
  await layer.waitForSelector(".hall-wheel:not(.in)", { state: "attached" });
  assert.deepEqual(await asked("window.fullscreen"), []);
  await p.keyboard.press("Escape");
  await p.waitForFunction(() => host.asked.some(a => a[0] === "window.fullscreen"));
  assert.deepEqual(await asked("window.fullscreen"), [{ on: false }]);
  await p.evaluate(() => host.event("window.state", host.state));
  await layer.reload();                                    // 透明层的网页崩了重开，也要自己接回来
  await layer.waitForFunction(() => document.querySelector(".hall:not(.off)")?.style.width === "960px");
  await p.click("#yqk-btn-hall");
  await p.click("[data-hall-view=off]");
  await p.waitForFunction(() => host.asked.filter(a => a[0] === "window.hall").at(-1)[1].on === false);
  await layer.waitForSelector(".hall.off", { state: "attached" });
});
