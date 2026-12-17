import { client, followSlot } from "./host-client.js";
const $ = (id) => document.getElementById(id), T = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
let play = {}, full = false;
const log = (t) => { $("log").textContent = (t + "\n" + $("log").textContent).slice(0, 4000); };
const req = (type, payload) => client.request(type, payload).catch((e) => { log(`${type} 失败 ${e.code} ${e.message}`); throw e; });
window.demo = { client, events: [], get play() { return play; } };

function showPlay(p) {
  play = p;
  $("pause").textContent = p.paused ? "播放" : "暂停";
  $("time").textContent = `${T(p.pos || 0)} / ${T(p.dur || 0)}  ${p.title || ""}`;
  $("seek").max = p.dur || 1;
  if (!$("seek").matches(":active")) $("seek").value = p.pos || 0;
}
function showState(s) {
  window.demo.state = s;
  full = s.fullscreen;
  document.body.classList.toggle("full", full);
  if (!full) document.body.classList.remove("pointer");
  $("full").textContent = full ? "退出全屏" : "全屏";
  $("state").textContent = (s.player ? "播放器开着" : "播放器没开") + (s.bridge ? "，已连上" : "，没连上");
}
client.onEvent(({ type, payload }) => {
  window.demo.events.push([type, payload]);
  if (type === "playback.updated") return showPlay(payload);
  if (type === "window.state") { showState(payload); if (payload.bridge) req("hello").then((r) => showPlay(r.snapshot.playback)); }
  else if (type === "window.pointer") document.body.classList.toggle("pointer", payload.active);
  else if (type === "window.gesture") { if (payload.kind === "tap") document.activeElement.blur(); if (payload.kind === "double") $("full").click(); }
  else if (type === "window.key") { if (payload.key === "click") document.activeElement.blur(); if (payload.key === "chat" && !full) $("say").focus(); }
  log(type + " " + JSON.stringify(payload).slice(0, 160));
});
const toggle = () => req("control.toggle_pause");
$("pause").onclick = toggle;
$("full").onclick = () => req("window.fullscreen", { on: !full });
$("open").onclick = () => req("window.open_files", { mode: "play" });
$("home").onclick = () => { const v = $("video-slot"); v.style.visibility = v.style.visibility ? "" : "hidden"; };
$("side").onclick = () => document.body.classList.toggle("closed");
$("mark").onclick = () => { $("badge").hidden = !$("badge").hidden; };
$("seek").onchange = () => req("control.seek", { pos: +$("seek").value });
addEventListener("keydown", (e) => {
  if (e.target.matches("input:not([type=range])")) return;
  if (e.key === " ") { e.preventDefault(); toggle(); }
  if (e.key === "f" || e.key === "F11") { e.preventDefault(); $("full").click(); }
  if (e.key === "Escape" && full) req("window.fullscreen", { on: false });
});
addEventListener("dragover", (e) => e.preventDefault());
addEventListener("drop", (e) => { e.preventDefault(); if (e.dataTransfer.files.length) client.request("window.drop", { mode: "play" }, [...e.dataTransfer.files]).catch((x) => log(x.message)); });
followSlot($("video-slot"), () => [$("badge"), ...(full ? [$("bar")] : [])]);
req("window.state").then((s) => { showState(s); if (s.bridge) req("hello").then((r) => showPlay(r.snapshot.playback)); });
