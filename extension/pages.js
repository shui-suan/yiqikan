// Only project public page IDs. Never forward a tab object, raw query or title.
import { MAX_URI_LEN, extractStartPosFromUrl, validateUrlInput } from "./protocol.js";

const BILI = "https://www.bilibili.com";
const YT = "https://www.youtube.com";
const TWITCH = "https://www.twitch.tv";
const BILI_HOSTS = ["bilibili.com", "www.bilibili.com", "m.bilibili.com"];
const YT_HOSTS = ["youtube.com", "www.youtube.com", "m.youtube.com"];
const YT_SHORT_HOSTS = ["youtu.be", "www.youtu.be"];
const TWITCH_HOSTS = ["twitch.tv", "www.twitch.tv", "m.twitch.tv"];
const PAGE_HOSTS = new Set([...BILI_HOSTS, ...YT_HOSTS, ...YT_SHORT_HOSTS, ...TWITCH_HOSTS,
  "live.bilibili.com", "player.bilibili.com", "space.bilibili.com", "b23.tv"]);
// Ask the browser to filter first. A matching URL is still untrusted until publicPage
// has rebuilt its identifiers. In particular, do not resolve b23.tv in a tab scan.
export const TAB_PATTERNS = [
  ...BILI_HOSTS.flatMap(host => ["video/", "bangumi/play/", "list/", "medialist/play/"]
    .map(path => "*://" + host + "/" + path + "*")),
  "*://player.bilibili.com/player.html*", "*://live.bilibili.com/*",
  "*://space.bilibili.com/*/lists/*", "*://space.bilibili.com/*/channel/*detail*",
  ...YT_HOSTS.flatMap(host => ["watch?", "playlist?", "shorts/", "live/", "embed/", "*/live"]
    .map(path => "*://" + host + "/" + path + "*")),
  ...[...YT_SHORT_HOSTS, ...TWITCH_HOSTS].map(host => "*://" + host + "/*"),
];
const SHARE_START = new RegExp("(?<![\\w.:/@\\\\%=&?-])(?:https?://|(?:" +
  [...PAGE_HOSTS].join("|").replaceAll(".", "\\.") + ")/)", "gi");
// Keep in sync with yqk.common.live_page. A site route is not a channel.
const TWITCH_ROUTES = new Set(("activation bits browse clip clips collections dashboard directory downloads " +
  "drops embed friends inventory jobs login messages moderator p partners payments prime products search " +
  "settings signup store subscriptions team turbo user videos wallet watchparty").split(" "));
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
  if (!embed && !BILI_HOSTS.includes(host)) return null;
  const episode = path.match(/^\/bangumi\/play\/((?:ep|ss)[1-9]\d{0,17})\/?$/i);
  if (episode) {
    const id = episode[1].toLowerCase();
    const video = BILI + "/bangumi/play/" + id;
    return { video, series: video, label: "B站番剧 · " + id };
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
  if (get("p") !== null && get("page") !== null) return null;
  const part = get("p") ?? get("page") ?? watch?.[2] ?? watch?.[3] ?? "1";
  if (!/^0*[1-9]\d{0,5}$/.test(part)) return null;
  const video = BILI + "/video/" + vid + "/" + (Number(part) > 1 ? "?p=" + Number(part) : "");
  return { video, series: series || video, label: "B站 · " + vid + " P" + Number(part) };
}

function youtubePage(host, path, get) {
  const short = YT_SHORT_HOSTS.includes(host);
  if (!short && !YT_HOSTS.includes(host)) return null;
  if (!short && !/%2f/i.test(path)) {
    const channel = decodeURIComponent(path).match(/^\/(@[\p{L}\p{N}_.-]{1,50}|channel\/UC[\w-]{22}|(?:user|c)\/[\p{L}\p{N}_.-]{1,64})\/live\/?$/u);
    if (channel) {
      const video = YT + "/" + encodeURI(channel[1]) + "/live";
      return { video, live: true, label: "YouTube 频道直播 · " + channel[1] };
    }
  }
  const match = short ? path.match(/^\/([^/]+)\/?$/) : path.match(/^\/(?:shorts|live|embed)\/([^/]+)\/?$/);
  if (!match && (short || !["/watch", "/playlist"].includes(path))) return null;
  const id = match ? match[1] : path === "/watch" && get("v");
  const list = get("list");
  const series = YT_LIST.test(list) ? YT + "/playlist?list=" + list : "";
  if (!YT_VIDEO.test(id)) return series ? { series, label: "YouTube 播放列表" } : null;
  const live = path.startsWith("/live/");
  const kind = live ? "YouTube 直播 / 回放" : path.startsWith("/shorts/") ? "YouTube Shorts" : "YouTube";
  return { video: YT + "/watch?v=" + id, series, live, label: kind + " · " + id };
}

function twitchPage(host, path) {
  if (!TWITCH_HOSTS.includes(host)) return null;
  const vod = path.match(/^\/videos\/([1-9]\d{0,18})\/?$/)?.[1];
  if (vod) return { video: TWITCH + "/videos/" + vod, label: "Twitch 回放 · " + vod };
  const channel = path.match(/^\/(\w{1,25})\/?$/)?.[1].toLowerCase();
  if (!channel || TWITCH_ROUTES.has(channel)) return null;
  return { video: TWITCH + "/" + channel, live: true, label: "Twitch 直播 · " + channel };
}

export function publicPage(raw) {
  // Check the original authority and path before URL can silently normalize them.
  if (typeof raw !== "string" || raw.length > MAX_URI_LEN || /[\s\\\p{Cc}\p{Cf}\p{Cs}]/u.test(raw) ||
      !/^https?:\/\/[a-z0-9.-]+\//i.test(raw) || /\/(?:\.|%2e){1,2}(?:\/|$)/i.test(raw.split(/[?#]/, 1)[0])) return null;
  try {
    const url = new URL(raw.replace(/&amp;/gi, "&"));
    if (!/^https?:$/.test(url.protocol) || url.username || url.password || url.port) return null;
    const get = (key) => {
      const values = url.searchParams.getAll(key);
      return values.length < 2 ? values[0] ?? null : "";
    };
    return biliPage(url.hostname, url.pathname, get) || youtubePage(url.hostname, url.pathname, get) ||
      twitchPage(url.hostname, url.pathname);
  } catch {
    return null;
  }
}

// Manual paste is personal only. Like yqk.share_text, never resolve a short link
// or send the surrounding text, and never guess which of several links to use.
export function mediaInput(raw) {
  const invalid = { ok: false, code: "INVALID_MEDIA", message: "请粘贴一个视频网址、分享文案或 BV 号" };
  const multiple = { ok: false, code: "MULTIPLE_LINKS", message: "检测到多个链接或 BV 号，请一次粘贴一个" };
  if (typeof raw !== "string" || raw.length > 8192 || /[\p{Cc}\p{Cf}\p{Cs}]/u.test(raw.replace(/[\t\r\n]/g, ""))) return invalid;
  const text = raw.trim();
  const starts = [...text.matchAll(SHARE_START)];
  const schemes = [...text.matchAll(/[a-z][a-z0-9+.-]{0,15}:\/\//gi)];
  if (starts.length > 1 || schemes.length > 1) return multiple;
  if (schemes.length && schemes[0].index !== starts[0]?.index) return invalid;
  if (/^https?:\/\/[^\s]+$/i.test(text)) {
    const check = validateUrlInput(text);
    if (!check.ok) return check;
    // Preserve byte-exact, explicitly supplied generic links (including signed URLs).
    if (!PAGE_HOSTS.has(new URL(text).hostname)) {
      return { ...check, startPos: extractStartPosFromUrl(text) };
    }
  }
  let ref = starts[0], prefix = schemes.length ? "" : "https://";
  if (!ref) {
    const ids = [...text.matchAll(/(?<![\w./@\\%=&?])BV[a-z0-9]{10}(?!\w)/gi)];
    if (ids.length > 1) return multiple;
    if (!ids.length || text.includes("\\") || text.includes("//")) return invalid;
    ref = ids[0];
    prefix = BILI + "/video/";
  }
  const url = prefix + text.slice(ref.index).split(/[\s"'<>“”‘’【】《》「」『』，。！？（）、；：…]/, 1)[0].replace(/[.,;!)\]}]+$/, "");
  if (url.length > MAX_URI_LEN || url.includes("\\")) return invalid;
  const short = url.match(/^https?:\/\/b23\.tv\/([-\w]{1,64})\/?(?:[?#].*)?$/i);
  if (short) return { ok: true, url: "https://b23.tv/" + short[1], label: "B站短链 · " + short[1], startPos: 0 };
  const page = publicPage(url);
  if (!page) return invalid;
  if (!page.video) return { ok: false, code: "SERIES_ONLY", message: "请打开列表网页，在侧边栏点「选集」" };
  return { ok: true, url: page.video, label: page.label, live: Boolean(page.live),
    startPos: page.live ? 0 : extractStartPosFromUrl(url.replace(/&amp;/gi, "&")) };
}

// Keep a click bound to the page shown in the side panel even on a tab switch.
export function tabKey(tab) {
  return tabPreview(tab)?.key ?? null;
}

// The panel holds only this projection, never the tab object or page title.
export function tabPreview(tab) {
  if (!Number.isInteger(tab?.id) || tab.id < 0 || tab.incognito || tab.pendingUrl) return null;
  const page = publicPage(tab.url);
  if (!page) return null;
  return { ...page, key: [tab.id, page.video || "", page.series || ""].join("|") };
}
