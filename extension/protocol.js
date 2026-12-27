// yiqikan 桥协议 v1 客户端封装（对齐 ../BRIDGE_PROTOCOL.md）
// 协议字段若有调整，仅需修改本文件即可与整个扩展保持一致。

export const PROTOCOL_VERSION = 1;
export const NATIVE_HOST_NAME = "com.yiqikan.bridge";
export const CLIENT_NAME = "yiqikan-ext/0.2.0";
export const ORIGIN_ENTRY = "entry:browser-ext";
export const QUEUE_PAGE_LIMIT = 50;
export const MAX_URI_LEN = 2000;
export const MAX_TITLE_LEN = 200;
export const MAX_FRAME_BYTES = 65536;
export const SAFE_BATCH_BYTES = 48 * 1024; // 49,152 字节安全预算，严守 64 KB 上限

const _utf8Encoder = new TextEncoder();
let _reqSeq = 0;

export function utf8ByteLength(text) {
  return _utf8Encoder.encode(String(text || "")).length;
}

export function nextReqId() {
  _reqSeq += 1;
  return `ext-${Date.now().toString(36)}-${_reqSeq}`;
}

export function nextClientItemId(prefix = "cid") {
  _reqSeq += 1;
  return `${prefix}_${Date.now().toString(36)}_${_reqSeq}_${Math.random().toString(36).slice(2, 6)}`;
}

export function makeRequest(type, payload = {}) {
  return {
    v: PROTOCOL_VERSION,
    kind: "req",
    id: nextReqId(),
    type,
    origin: ORIGIN_ENTRY,
    payload,
  };
}

export function extractHost(raw) {
  try {
    return new URL(String(raw || "").trim()).hostname.toLowerCase();
  } catch {
    return "";
  }
}

export function isSupportedHttpUrl(raw) {
  if (typeof raw !== "string") return false;
  const trimmed = raw.trim();
  if (!/^https?:\/\/[^/?#@]+(?:[/?#]|$)/i.test(trimmed) || /[\s\\\p{Cc}\p{Cf}\p{Cs}]/u.test(trimmed)) return false;
  try {
    const u = new URL(trimmed);
    return !u.username && !u.password && (u.protocol === "http:" || u.protocol === "https:");
  } catch {
    return false;
  }
}

/**
 * 统一校验网址合法性与长度（严禁静默截断，超过 2000 字符直接拒绝）。
 */
export function validateUrlInput(raw) {
  if (typeof raw !== "string") {
    return { ok: false, code: "INVALID_MEDIA", message: "仅支持 http / https 视频网页链接" };
  }
  const trimmed = raw.trim();
  if (!isSupportedHttpUrl(trimmed)) {
    return { ok: false, code: "INVALID_MEDIA", message: "仅支持 http / https 视频网页链接" };
  }
  if (trimmed.length > MAX_URI_LEN) {
    return {
      ok: false,
      code: "INVALID_MEDIA",
      message: `网址长度（${trimmed.length} 字符）超过 ${MAX_URI_LEN} 上限，已拒绝（不截断）`,
    };
  }
  return { ok: true, url: trimmed };
}

/**
 * 任何请求发出前的最终 UTF-8 字节上限校验。
 */
export function validateFrameBudget(reqObj, maxBytes = MAX_FRAME_BYTES) {
  const bytes = utf8ByteLength(JSON.stringify(reqObj));
  if (bytes > maxBytes) {
    return {
      ok: false,
      bytes,
      code: "MESSAGE_TOO_LARGE",
      message: `消息体积（${bytes} 字节）超过协议上限（${maxBytes} 字节），已拒绝发送`,
    };
  }
  return { ok: true, bytes };
}

/**
 * 按实际 UTF-8 序列化字节数动态切批，确保完整请求信封 <= SAFE_BATCH_BYTES (48 KB)。
 * 单条网址超 MAX_URI_LEN 或单条本身超预算时：绝不发送超限帧、不静默截断，而是归入 rejected 保留并提示。
 * 返回 { batch: 本批原对象, wireItems: 本批发送载荷, rejected: [{ item, reason }] }。
 */
export function takeQueueAddBatch(sourceItems, toWireItem, maxItems = QUEUE_PAGE_LIMIT, maxBytes = SAFE_BATCH_BYTES) {
  const batch = [];
  const wireItems = [];
  const rejected = [];
  const hardBudget = Math.min(maxBytes, MAX_FRAME_BYTES - 1024);

  // 估算空请求信封字节开销（用固定最大 ID 长度避免消耗真实序号且留出余量）
  const baseEnvelope = {
    v: PROTOCOL_VERSION,
    kind: "req",
    id: "ext-0000000000-999999",
    type: "queue.add",
    origin: ORIGIN_ENTRY,
    payload: { items: [], select: false },
  };
  const envelopeBytes = utf8ByteLength(JSON.stringify(baseEnvelope)) + 64;
  let usedBytes = envelopeBytes;

  for (const raw of sourceItems) {
    if (batch.length >= maxItems) break;

    const urlCheck = validateUrlInput(raw && raw.uri);
    if (!urlCheck.ok) {
      rejected.push({ item: raw, reason: urlCheck.message });
      continue;
    }

    const wire = toWireItem({ ...raw, uri: urlCheck.url });
    const singleBytes = utf8ByteLength(JSON.stringify(wire));

    // 单条自身加上信封即超限：绝不强发，归入 rejected 保留提示
    if (envelopeBytes + singleBytes > hardBudget) {
      rejected.push({
        item: raw,
        reason: `单条记录体积（${envelopeBytes + singleBytes} 字节）超过分批安全上限（${hardBudget} 字节）`,
      });
      continue;
    }

    const addedBytes = singleBytes + (wireItems.length > 0 ? 1 : 0);
    if (wireItems.length > 0 && usedBytes + addedBytes > hardBudget) {
      break;
    }

    batch.push(raw);
    wireItems.push(wire);
    usedBytes += addedBytes;
  }

  return { batch, wireItems, rejected };
}

/**
 * 解析类似 "1h2m3s" / "2m30s" / "179.5" / "1:23" 的时间表达式为秒数。
 */
export function parseTimeToken(raw) {
  if (raw == null) return 0;
  const text = String(raw).trim().toLowerCase();
  if (!text) return 0;

  if (/^\d+(?:\.\d+)?s?$/.test(text)) {
    const n = parseFloat(text);
    return Number.isFinite(n) && n >= 0 ? n : 0;
  }

  const hms = text.match(/^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s?)?$/);
  if (hms && (hms[1] || hms[2] || hms[3])) {
    const h = parseInt(hms[1] || "0", 10);
    const m = parseInt(hms[2] || "0", 10);
    const s = parseFloat(hms[3] || "0");
    const total = h * 3600 + m * 60 + s;
    return Number.isFinite(total) && total >= 0 ? total : 0;
  }

  if (/^\d+(?::\d{1,2}){1,2}(?:\.\d+)?$/.test(text)) {
    let total = 0;
    for (const part of text.split(":")) {
      total = total * 60 + parseFloat(part);
    }
    return Number.isFinite(total) && total >= 0 ? total : 0;
  }

  return 0;
}

/**
 * 在 URL 被后端 media.py 规范化（洗掉查询参数）之前，独立提取起始秒数。
 * 兼容 B站 (?t=123)、YouTube (?t=1m30s / ?start=90)、锚点 (#t=123)。
 */
export function extractStartPosFromUrl(rawUrl) {
  if (!isSupportedHttpUrl(rawUrl)) return 0;
  try {
    const u = new URL(rawUrl.trim());
    const candidates = [
      u.searchParams.get("t"),
      u.searchParams.get("start"),
      u.searchParams.get("time_continue"),
    ];
    if (u.hash && u.hash.length > 1) {
      const hashBody = u.hash.slice(1);
      const m = hashBody.match(/(?:^|&)t=([^&]+)/i);
      if (m) candidates.push(decodeURIComponent(m[1]));
    }
    for (const c of candidates) {
      const sec = parseTimeToken(c);
      if (sec > 0) return Math.round(sec * 1000) / 1000;
    }
  } catch {
    return 0;
  }
  return 0;
}

export function fmtTime(sec) {
  if (typeof sec !== "number" || !Number.isFinite(sec) || sec < 0) return "--:--";
  const s = Math.floor(sec);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${pad(m)}:${pad(r)}` : `${m}:${pad(r)}`;
}
