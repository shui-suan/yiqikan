// Only project public page IDs. Never forward a tab object, raw query or title.
import { MAX_URI_LEN } from "./protocol.js";

const BILI = "https://www.bilibili.com";
const YT = "https://www.youtube.com";
const NUMBER = /^[1-9]\d{0,17}$/;
const BV = /^BV[0-9a-z]{10}$/i;
const YT_VIDEO = /^[-_a-zA-Z0-9]{11}$/;
const YT_LIST = /^PL[-_a-zA-Z0-9]{16,32}$/;

function collection(mid, sid, type) {
  if (!NUMBER.test(mid) || !NUMBER.test(sid) || !["season", "series"].includes(type)) return "";
  return "https://space.bilibili.com/" + mid + "/lists/" + sid + "?type=" + type;
}

function biliPage(host, path, get) {
  if (host === "live.bilibili.com") {
    const id = path.match(/^\/(?:(?:blanc|h5)\/)?([1-9]\d{0,18})\/?$/)?.[1];
    return id ? { video: "https://live.bilibili.com/" + id, label: "B站直播 · " + id, live: true } : null;
  }
  if (host === "space.bilibili.com") {
    const lists = path.match(/^\/(\d+)\/lists\/(\d+)\/?$/);
    const detail = path.match(/^\/(\d+)\/channel\/(collection|series)detail\/?$/);
    const series = lists ? collection(lists[1], lists[2], get("type") ?? "season")
      : detail && collection(detail[1], get("sid"), detail[2] === "collection" ? "season" : "series");
    return series ? { series, label: "B站合集 / 系列" } : null;
  }
  const embed = host === "player.bilibili.com" && path === "/player.html";
  if (!embed && !["www.bilibili.com", "m.bilibili.com", "bilibili.com"].includes(host)) return null;
  const episode = path.match(/^\/bangumi\/play\/((?:ep|ss)[1-9]\d{0,17})\/?$/);
  if (episode) {
    const video = BILI + "/bangumi/play/" + episode[1];
    return { video, series: video, label: "B站番剧 · " + episode[1] };
  }
  const watch = path.match(/^\/video\/(BV[a-z0-9]{10}|av[1-9]\d{0,17})(?:\/(?:index_(\d+)\.html|p(\d+)))?\/?$/i);
  const list = path.match(/^\/(?:list|medialist\/play)\/([a-zA-Z0-9_-]{1,64})\/?$/);
  if (!watch && !embed && !list) return null;
  let series = "";
  if (list && get("sid") !== null) {
    series = collection(list[1], get("sid"), get("type") ?? "series");
  } else if (list && ["space_series", "space_collection"].includes(get("business"))) {
    series = collection(list[1], get("business_id"), get("business") === "space_series" ? "series" : "season");
  }
  const id = watch ? watch[1] : get("bvid") ?? ("av" + get("aid"));
  if (!BV.test(id) && !/^av[1-9]\d{0,17}$/i.test(id)) {
    return series ? { series, label: "B站合集 / 系列" } : null;
  }
  const vid = BV.test(id) ? "BV" + id.slice(2) : id.toLowerCase();
  const part = get("p") ?? get("page") ?? watch?.[2] ?? watch?.[3] ?? "1";
  if (!/^0*[1-9]\d{0,5}$/.test(part)) return null;
  const video = BILI + "/video/" + vid + "/" + (Number(part) > 1 ? "?p=" + Number(part) : "");
  return { video, series: series || video, label: "B站 · " + vid + " P" + Number(part) };
}

function youtubePage(host, path, get) {
  const short = host === "youtu.be" || host === "www.youtu.be";
  if (!short && !["www.youtube.com", "m.youtube.com", "youtube.com"].includes(host)) return null;
  const match = short ? path.match(/^\/([^/]+)\/?$/) : path.match(/^\/(?:shorts|live|embed)\/([^/]+)\/?$/);
  if (!match && (short || !["/watch", "/playlist"].includes(path))) return null;
  const id = match ? match[1] : path === "/watch" && get("v");
  const list = get("list");
  const series = YT_LIST.test(list) ? YT + "/playlist?list=" + list : "";
  if (!YT_VIDEO.test(id)) return series ? { series, label: "YouTube 播放列表" } : null;
  const live = path.startsWith("/live/");
  return { video: YT + "/watch?v=" + id, series, live, label: (live ? "YouTube 直播 · " : "YouTube · ") + id };
}

export function publicPage(raw) {
  if (typeof raw !== "string" || raw.length > MAX_URI_LEN || /[\s\\\u0000-\u001f]/.test(raw)) return null;
  try {
    const url = new URL(raw.replace(/&amp;/gi, "&"));
    if (!/^https?:$/.test(url.protocol) || url.username || url.password || url.port) return null;
    const get = (key) => {
      const values = url.searchParams.getAll(key);
      return values.length < 2 ? values[0] ?? null : "";
    };
    return biliPage(url.hostname, url.pathname, get) || youtubePage(url.hostname, url.pathname, get);
  } catch {
    return null;
  }
}

// Keep a click bound to the page shown in the side panel even on a tab switch.
export function tabKey(tab) {
  const page = publicPage(tab?.url);
  return page ? [tab.id, page.video || "", page.series || ""].join("|") : null;
}
