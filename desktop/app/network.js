// 一套表单同时用于首页和播放器侧栏。只在提交时读取字段，不缓存邀请或连接码。
(function (global) {
  "use strict";
  const modes = {lan:"局域网", vpn:"虚拟组网", map:"端口映射", server:"独立服务器", relay:"自建中继"};
  const notes = {
    lan:"同一局域网内，朋友粘贴邀请即可加入。",
    vpn:"双方先连入同一个虚拟网络。选择 EasyTier、Tailscale 或 ZeroTier 对应的本机地址。",
    map:"使用樱花穿透时，可先留空外部地址，启动本地监听。等隧道建立后再生成邀请。",
    server:"填入已启动的独立服务端地址和连接码。邀请包含该实例的访问权限，只发给可信朋友。",
    relay:"中继需自行部署。只分享邀请，建房码请保密。"
  };

  function markup(relay = false) {
    return '<fieldset class="yqk-network"><legend>连接方式</legend><div class="net-options">' +
      Object.entries(modes).filter(([key]) => key !== "relay" || relay === true).map(([key,label]) =>
        '<label><input type="radio" name="network" value="' + key + '"' +
        (key === "lan" ? ' checked' : '') + '><span>' + label + '</span></label>').join("") +
      '</div><div class="net-fields"></div><p class="yqk-drawer-note net-hint"></p></fieldset>';
  }

  /** 网址里的 IPv6 要用方括号包起来，不然分不清哪段是端口。写错了在框边说，不等建房失败。 */
  function checkEndpoint(input) {
    const look = () => {
      const text = input.value.trim().replace(/^tcp:\/\//i, "");
      input.setCustomValidity(/^[\da-f:.]*:[\da-f:.]*:[\da-f:.]*$/i.test(text) ? "IPv6 地址要加方括号，例如 [2409:8a00::1]:18999" : "");
    };
    input.addEventListener("input", look);
    look();
  }
  /** 地址和网络的问题写在表单里，照着改就行，不会一闪就没。改动任何一项就收起。返回假的由外面照常提示。 */
  function explain(form, err) {
    const line = form.querySelector(".yqk-form-alert"), spot = { NO_NETWORK: "address", BAD_ENDPOINT: "external", IPV6_DENIED: "address", BAD_KEY: "code", RELAY_FAILED: "external" }[err?.code];
    if (!line || !spot || !form.isConnected) return false;
    line.textContent = err.code === "RELAY_FAILED" ? "中继连接失败，请核对节点地址、建房码或房主是否在线。" : err.message;
    const clear = () => { line.textContent = ""; for (const name of ["input", "change", "submit"]) form.removeEventListener(name, clear); };
    for (const name of ["input", "change", "submit"]) form.addEventListener(name, clear);
    line.scrollIntoView({ block: "nearest" });
    form.elements[spot]?.focus({ preventScroll: true });
    return true;
  }

  function bind(form, client) {
    const fields = form.querySelector(".net-fields");
    const hint = form.querySelector(".net-hint");
    const button = form.querySelector("[type=submit]");
    let choices = [], loaded = false, ticket = 0;
    const mode = () => form.elements.network.value;
    function field(label, key, type, placeholder, extra = "") {
      return '<label class="yqk-field"><span>' + label + '</span><input class="yqk-input yqk-mono" name="' +
        key + '" type="' + type + '" placeholder="' + placeholder + '" required autocomplete="off" ' + extra + '></label>';
    }
    function draw() {
      const kind = mode();
      const addressLabel = {map:"本地转发目标", vpn:"虚拟网卡地址", lan:"本机地址"}[kind];
      hint.textContent = notes[kind];
      button.lastChild.textContent = kind === "server" ? "连接并生成邀请" : "创建并生成邀请";
      fields.innerHTML = kind === "relay" ?
        field("中继节点与端口", "external", "text", "relay.example.com:19090", 'maxlength="270" spellcheck="false"') +
        field("建房码 · 仅本次使用", "code", "password", "节点管理员提供的 43 位建房码",
          'maxlength="43" pattern="[A-Za-z0-9_\\-]{43}" title="请填写完整的 43 位建房码" spellcheck="false"') :
        (kind === "server" ? "" :
        '<label class="yqk-field"><span>' + addressLabel +
        '</span><select name="address" class="yqk-input"></select></label>') +
        (kind === "map" ? field("本地监听端口", "local_port", "number", "8999", 'value="8999" min="1" max="65535"') : "") +
        (kind === "map" || kind === "server" ?
          field(kind === "map" ? "外部地址与端口（可稍后填）" : "服务器地址与端口",
            "external", "text", "watch.example.com:18999", 'maxlength="270" spellcheck="false"') : "") +
        (kind === "server" ? field("服务端连接码", "code", "password", "由独立服务端生成", 'maxlength="64"') : "");
      if (kind === "map") {
        const input = form.elements.external;
        input.required = false;
        const label = () => {
          if (!button.disabled) button.lastChild.textContent = input.value.trim() ? "创建并生成邀请" : "先启动本地监听";
        };
        input.addEventListener("input", label);
        label();
      }
      if (form.elements.external) checkEndpoint(form.elements.external);
      form.elements.address?.addEventListener("change", reach);
      updateOptions();
    }
    /** 选了 IPv6 就说清楚谁连得上。 */
    function reach() {
      const kind = mode(), picked = form.elements.address?.value || "";
      hint.textContent = kind === "map" || !picked.includes(":") ? notes[kind] : /^f[cd]/i.test(picked) ? "这是内网的 IPv6，朋友要和你在同一个局域网或虚拟网络里。" :
        "朋友那边也要有公网 IPv6，路由器和防火墙要放行这台电脑。连不上就换别的地址，或者改用端口映射。";
    }
    function updateOptions() {
      const select = form.elements.address;
      if (!select) return;
      const kind = mode(), previous = select.value;
      select.replaceChildren();
      if (kind === "lan") select.add(new Option("自动选择", ""));
      if (kind === "map") select.add(new Option("127.0.0.1 · 穿透工具在本机", "127.0.0.1"));
      if (kind === "vpn") {
        select.required = true;
        select.add(new Option(loaded ? "请选择虚拟网卡" : "正在读取网卡…", ""));
      }
      const ordered = choices.slice().sort((a,b) => Number(b.kind===kind)-Number(a.kind===kind));
      for (const nic of ordered) select.add(new Option(nic.name + " · " + nic.address, nic.address));
      const suggested = ordered.find(n => n.kind === kind);
      if (previous && Array.from(select.options).some(o=>o.value===previous)) select.value = previous;
      else if (kind === "vpn" && suggested) select.value = suggested.address;
      reach();
      if (kind === "vpn" && loaded && !ordered.length) hint.textContent = "没有找到可用网卡。请先连接虚拟网络，再重新打开建房窗口。";
    }
    function refresh() {
      const n = ++ticket;
      client.request("window.networks", {}).then(data => {
        if (ticket !== n || !form.isConnected) return;
        choices = data?.networks || [];
        loaded = true;
        updateOptions();
      }).catch(() => {
        if (ticket !== n || !form.isConnected) return;
        loaded = true;
        updateOptions();
      });
    }
    for (const radio of form.querySelectorAll('[name="network"]')) {
      radio.addEventListener("change", () => { draw(); if (form.elements.address) refresh(); });
    }
    draw();
    refresh();
  }

  function read(form) {
    const data = new FormData(form);
    const out = { mode: data.get("network") };
    for (const k of ["address","external","code","local_port"]) {
      if (data.has(k)) out[k] = String(data.get(k)).trim();
    }
    return out;
  }
  const relayText = status => ({ connecting: "正在连接中继…", relayed: "加密中继中", failed: "中继连接失败" })[status] || "";
  // Only the destination may appear as text. Bind consent to this exact input,
  // including changes made without a keyboard event or via Nearby.
  function bindInvitation(form, available) {
    const input = form.querySelector("#yqk-join-invite"), submit = form.querySelector("[type=submit]");
    const panel = document.createElement("div");
    panel.className = "yqk-relay-check";
    panel.innerHTML = '<span role="status"></span><label><input type="checkbox" id="yqk-relay-consent" autocomplete="off">我认识邀请人，确认通过此节点加入</label>';
    input.closest(".yqk-field").after(panel);
    const say = panel.firstChild, agree = panel.querySelector("input");
    let displayed = null;
    function update(reset = false) {
      const raw = input.disabled ? "" : input.value;
      if (reset || raw !== displayed) agree.checked = false;
      displayed = raw;
      const relay = raw.includes("YQK4-relay");
      panel.hidden = !relay;
      input.type = relay ? "password" : "text";
      const parts = raw.trim().split(/\s+/);
      const node = parts[1] || "";
      const valid = available && parts.length === 6 && parts[0] === "YQK4-relay" &&
        /^(?:tcp:\/\/)?(?:[A-Za-z0-9.-]{1,255}|\[[\da-f:.]+\]):\d{1,5}$/i.test(node) &&
        /^[a-f0-9]{32}$/.test(parts[2]) && parts.slice(3, 5).every(x => /^[\w-]{43}$/.test(x)) &&
        /^[\w-]{1,344}$/.test(parts[5]);
      say.textContent = !relay ? "" : !available ? "此版本不支持自建中继，请先升级。" :
        valid ? "中继节点　" + node : "请粘贴完整的中继邀请，核对节点和端口。";
      agree.parentElement.hidden = agree.disabled = !relay || !valid;
      const ok = !relay || (valid && agree.checked);
      if (!submit.hasAttribute("aria-busy")) submit.disabled = !ok;
      return ok;
    }
    input.addEventListener("input", () => update(true));
    agree.addEventListener("change", () => update());
    form.querySelector("[data-lan-scan]")?.addEventListener("click", () => {
      if (!submit.hasAttribute("aria-busy") && input.value.includes("YQK4-relay")) {
        input.value = "";
        update(true);
      }
    }, true);
    update(true);
    return update;
  }
  global.YqkNetwork = { markup, bind, read, modes, checkEndpoint, explain, bindInvitation, relayText };
})(window);
