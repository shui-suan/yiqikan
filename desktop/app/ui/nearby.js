// 局域网只收广播。由用户选定本轮扫描的条目后再提交临时 ID 和私下收到的加入码。
(function (global) {
  "use strict";
  const codeOK = s => /^[A-Za-z0-9_-]{22}$/.test(s);

  function host(form) {
    const box = document.createElement("div");
    box.className = "lan-offer";
    box.innerHTML = '<label class="yqk-check"><input type="checkbox" aria-describedby="lan-expose"><span>允许在附近找到这间房</span></label>' +
      '<p id="lan-expose">同网的人能看到房名、昵称、版本、IPv4 地址和端口。加入码由你私下发送。</p>';
    form.querySelector(".yqk-network").after(box);
    const check = box.querySelector("input");
    function update() {
      const network = form.elements.network.value;
      const valid = ["lan", "vpn"].includes(network) && !form.elements.address?.value.includes(":");
      box.hidden = check.disabled = !valid;
      if (!valid) check.checked = false;
    }
    // 公开范围跟着所选网卡，换了网卡需重新确认。
    form.addEventListener("change", e => {
      if (["network", "address"].includes(e.target.name)) check.checked = false;
      update();
    });
    new MutationObserver(update).observe(form.querySelector(".net-fields"), { childList: true, subtree: true });
    update();
    return () => { update(); return check.checked && !check.disabled; };
  }

  function invite(el, { st, call, client, icon }) {
    const session = st.room.session;
    const codeBox = document.createElement("div");
    codeBox.className = "lan-pass";
    codeBox.innerHTML = '<div><b>附近加入码</b><button type="button" class="yqk-btn sm plain">查看加入码</button></div>' +
      '<code hidden></code><small role="status">请只私发给可信朋友，关房后失效。</small>';
    el.querySelector(".yqk-info-card").after(codeBox);
    const button = codeBox.querySelector("button"), field = codeBox.querySelector("code");
    const hint = codeBox.querySelector("small");
    const active = () => codeBox.isConnected && st.room.discoverable && st.room.session === session && st.room.active;
    button.onclick = async () => {
      if (!active() || button.disabled) return;
      button.disabled = true;
      try {
        if (field.hidden) {
          const { code } = await call("room.lan_code", { room_session: session });
          if (!active() || !codeOK(code)) return;
          field.hidden = false;
          field.textContent = code;
          button.innerHTML = icon("copy", 13) + "复制加入码";
          hint.textContent = "区分大小写，只私发给可信朋友。";
        } else {
          await client.request("window.copy_text", { text: field.textContent });
          hint.textContent = "已复制。朋友找到房间后，粘贴加入码即可。";
        }
      } catch {
        hint.textContent = field.hidden ? "未能取到加入码，请重新打开邀请。" : "复制失败，请手动选中复制。";
      } finally { button.disabled = false; }
    };
  }

  function join(form, { call, icon }) {
    const field = form.querySelector("#yqk-join-invite");
    const block = document.createElement("section");
    block.className = "lan-join";
    block.innerHTML = '<div class="lan-heading"><button type="button" class="yqk-btn sm lit" data-lan-scan>' +
      icon("signal", 13) + '<span>查找附近房间</span></button><button type="button" data-lan-manual class="yqk-btn quiet sm" hidden>用完整邀请</button></div>' +
      '<p role="status"></p><div class="lan-list"></div>' +
      '<label class="yqk-field" hidden><span>房主发来的加入码</span><input class="yqk-input yqk-mono" type="password" autocomplete="off" ' +
      'spellcheck="false" maxlength="64" placeholder="粘贴 22 位加入码" disabled required></label>';
    field.closest(".yqk-field").after(block);
    const scan = block.querySelector("[data-lan-scan]"), manual = block.querySelector("[data-lan-manual]");
    const hint = block.querySelector("p"), list = block.querySelector(".lan-list"), code = block.querySelector("input");
    const submit = form.querySelector("[type=submit]");
    let selected = null, expiry = 0;
    function choose(item) {
      selected = item;
      manual.hidden = !item;
      field.disabled = field.closest(".yqk-field").hidden = !!item;
      code.disabled = code.closest("label").hidden = !item;
      code.value = "";
      for (const btn of list.children) btn.setAttribute("aria-pressed", String(btn.dataset.lanId === item?.id));
      if (item) {
        hint.textContent = "请先和房主核对房间，加入码区分大小写。";
        code.focus();
      }
    }
    function reset(message) {
      choose(null);
      list.replaceChildren();
      hint.textContent = message;
    }
    manual.onclick = () => { if (!submit.disabled) { reset(""); field.focus(); } };
    scan.onclick = async () => {
      if (scan.disabled || submit.disabled) return;
      scan.disabled = true;
      reset("正在查找同一网络中的房间…");
      block.setAttribute("aria-busy", "true");
      try {
        const { rooms, expires_in } = await call("room.discover", {});
        if (!block.isConnected || submit.disabled) return;
        expiry = performance.now() + 1000 * (expires_in || 45);
        for (const item of rooms) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.dataset.lanId = item.id;
          btn.setAttribute("aria-pressed", "false");
          btn.innerHTML = icon("users", 15) + '<span><b></b><small></small></span>' + icon("check", 14);
          btn.querySelector("b").textContent = item.room;
          btn.querySelector("small").textContent = item.owner + " · " + item.address + ":" + item.port;
          btn.title = item.room + " · " + item.owner + " · " + item.version;
          btn.onclick = () => {
            if (submit.disabled) return;
            if (performance.now() >= expiry) reset("房间列表已过期，请重新查找。");
            else choose(item);
          };
          list.append(btn);
        }
        hint.textContent = rooms.length ? "找到 " + rooms.length + " 间，选一间后填写加入码。" :
          "附近还没有房间。请房主开启附近发现，或粘贴完整邀请。";
      } catch {
        hint.textContent = "暂时没法扫描。请检查局域网或组网连接，也可以粘贴完整邀请。";
      } finally {
        scan.disabled = false;
        block.removeAttribute("aria-busy");
        scan.querySelector("span").textContent = "重新查找附近房间";
      }
    };
    return {
      // null 使用完整邀请，false 表示附近表单还不能提交。
      read() {
        if (!selected) return null;
        if (performance.now() >= expiry) { reset("房间列表已过期，请重新查找。"); return false; }
        if (!codeOK(code.value.trim())) {
          hint.textContent = "请粘贴完整的 22 位加入码，留意大小写。";
          code.focus();
          return false;
        }
        return { id: selected.id, code: code.value.trim() };
      },
      failed(error) {
        reset(error?.code === "STALE_DISCOVERY" ? "房间列表已过期，请重新查找。" :
          error?.code === "AUTH_FAILED" || error?.code === "BAD_KEY" ? "加入码不匹配，请向房主核对并重新查找。" :
          "没能连上，请重新查找或使用完整邀请。");
      }
    };
  }
  global.YqkNearby = { host, join, invite };
})(window);
