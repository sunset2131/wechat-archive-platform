import type { Message } from "./types";
import { describeMediaStatus } from "./media";
import { isMobileOfficeMessage } from "./mobileOffice";
import { dayKey, formatDateLabel } from "./time";

export interface ChatStatusRow {
  kind: "status";
  key: "status";
}

export interface ChatDateRow {
  kind: "date";
  key: string;
  day: string;
  label: string;
}

export interface ChatMessageRow {
  kind: "message";
  key: string;
  message: Message;
  grouped: boolean;
  dayLabel: string;
}

export type ChatRow = ChatStatusRow | ChatDateRow | ChatMessageRow;

export type MessageVisualKind =
  | "system"
  | "recalled"
  | "image"
  | "voice"
  | "video"
  | "file"
  | "link"
  | "quote"
  | "sticker"
  | "contact"
  | "location"
  | "unknown"
  | "text";

export interface ClassifiedQuote {
  displayName: string;
  preview: string;
  isPlaceholder: boolean;
}

export interface ClassifiedMessage {
  kind: MessageVisualKind;
  tag: string | null;
  body: string;
  quote?: ClassifiedQuote;
}

const GROUP_WINDOW_US = 5 * 60 * 1_000_000;
const QUOTE_APPMSG_TYPE = 57;
const GENERIC_APPMSG_TYPE = 49;
// The old parser wrote appmsg_type=0 when the appmsg XML had no <type>, so it
// means "unknown", not an explicit non-quote subtype.
const LEGACY_UNKNOWN_APPMSG_TYPE = 0;
const QUOTE_MARKER_RE = /\n[ \t]*↳[ \t]*回复(?:[ \t]+([^:\n]{1,80}))?:[ \t]*([\s\S]*)$/;
const QUOTE_EMPTY_PLACEHOLDER = "引用内容不可用";
const QUOTE_ENCODED_PLACEHOLDER = "媒体或编码内容未展开";
const QUOTE_BACKEND_PLACEHOLDER = "[引用内容不可预览]";
const QUOTE_SENDER_PREFIX_RE = /^wxid_[A-Za-z0-9_-]+:\s*/;
const QUOTE_TRUNCATION_SUFFIX_RE = /(?:\.{3}|…)$/;
const BASE64_JSON_PREFIX = "eyJ";
const BASE64_JSON_TOKEN_RE = /^[A-Za-z0-9+/_-]+={0,2}$/;
const SERIALIZED_MEDIA_TAG_RE =
  /<\/?(?:msg|appmsg|refermsg|appattach|img|videomsg|voicemsg|emoji|location|sysmsg|card|recorditem|chatusr|wcpayinfo|finderFeed)\b[^>]*>/i;
const ESCAPED_SERIALIZED_MEDIA_TAG_RE =
  /&lt;\/?(?:msg|appmsg|refermsg|appattach|img|videomsg|voicemsg|emoji|location|sysmsg|card|recorditem|chatusr|wcpayinfo|finderFeed)\b/i;
const timestamps = new WeakMap<Message, number>();

function messageTimestamp(message: Message): number {
  const cached = timestamps.get(message);
  if (cached !== undefined) return cached;
  const milliseconds = Date.parse(message.create_time);
  const extra = message.create_time.match(/\.(\d{4,})/)?.[1].slice(3, 6).padEnd(3, "0");
  const time = Number.isNaN(milliseconds) ? 0 : milliseconds * 1000 + Number(extra || 0);
  timestamps.set(message, time);
  return time;
}

export function isSystemMessage(message: Message): boolean {
  if (message.msg_type === "系统" || message.msg_type === "system") return true;
  if (isMobileOfficeMessage(message)) return false;
  const contentJson = asRecord(message.content_json) || {};
  // A structured 57 quote owns the message even if its copied body begins with
  // a system-looking marker; real system messages are handled above.
  if (readAppmsgType(contentJson) === QUOTE_APPMSG_TYPE) return false;
  return (
    message.content_text.startsWith("[撤回]") ||
    message.content_text.startsWith("[系统]")
  );
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function readText(record: Record<string, unknown> | null, key: string): string {
  if (!record) return "";
  const value = record[key];
  return typeof value === "string" ? value : "";
}

function readAppmsgType(contentJson: Record<string, unknown>): number | null {
  const raw = contentJson.appmsg_type;
  if (typeof raw === "number" && Number.isFinite(raw)) return Math.trunc(raw);
  if (typeof raw === "string" && /^-?\d+$/.test(raw.trim())) return Number(raw.trim());
  return null;
}

interface StructuredQuote {
  displayName: string;
  content: string;
}

interface LegacyQuote {
  title: string;
  displayName: string;
  content: string;
}

function structuredQuote(contentJson: Record<string, unknown>): StructuredQuote | null {
  const quote = asRecord(contentJson.quote);
  if (!quote) return null;
  const displayName = readText(quote, "display_name").trim();
  const content = readText(quote, "content");
  if (!displayName && !content.trim()) return null;
  return { displayName, content };
}

function legacyQuote(text: string): LegacyQuote | null {
  const match = text.match(QUOTE_MARKER_RE);
  if (!match || match.index === undefined) return null;
  return {
    title: text.slice(0, match.index).trim(),
    displayName: (match[1] || "").trim(),
    content: (match[2] || "").trim(),
  };
}

function looksLikeSerializedQuoteContent(text: string): boolean {
  const trimmed = text.trim();
  if (!trimmed) return false;
  if (SERIALIZED_MEDIA_TAG_RE.test(trimmed) || ESCAPED_SERIALIZED_MEDIA_TAG_RE.test(trimmed)) {
    return true;
  }
  if (!/^[{[]/.test(trimmed) || !/[}\]]$/.test(trimmed)) return false;
  try {
    const parsed: unknown = JSON.parse(trimmed);
    if (Array.isArray(parsed)) {
      return parsed.some((item) => item !== null && typeof item === "object");
    }
    return parsed !== null && typeof parsed === "object";
  } catch {
    return false;
  }
}

function decodesToJsonObject(token: string): boolean {
  const normalized = token.replace(/-/g, "+").replace(/_/g, "/");
  const padded = normalized.padEnd(normalized.length + ((4 - (normalized.length % 4)) % 4), "=");
  try {
    const parsed: unknown = JSON.parse(atob(padded));
    return parsed !== null && typeof parsed === "object";
  } catch {
    return false;
  }
}

/**
 * Old archives stored a quoted payload as `wxid_example: <base64 JSON>`, often
 * truncated with a trailing ellipsis. Only that narrow, prefixed shape is
 * inspected here; readable prefixed text and ordinary identifiers stay intact.
 */
function looksLikeLegacyEncodedQuote(text: string): boolean {
  const prefix = text.match(QUOTE_SENDER_PREFIX_RE);
  if (!prefix) return false;
  let token = text.slice(prefix[0].length).trim();
  const truncated = QUOTE_TRUNCATION_SUFFIX_RE.test(token);
  if (truncated) token = token.replace(QUOTE_TRUNCATION_SUFFIX_RE, "").trim();
  if (token.length < 32 || !BASE64_JSON_TOKEN_RE.test(token)) return false;
  if (!token.startsWith(BASE64_JSON_PREFIX)) return false;
  // A payload cut by the old collector still proves its JSON object start.
  return truncated || decodesToJsonObject(token);
}

function looksLikeOpaqueEncodedToken(text: string): boolean {
  const token = text.trim();
  if (token.length < 32 || /\s/.test(token)) return false;
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(token) || token.startsWith("//")) return false;
  // Keep ordinary filenames, paths, domains, and prose containing punctuation.
  if (/^[\w.-]+(?:[./][\w.-]+)+$/.test(token)) return false;
  if (!/^[A-Za-z0-9+/=_-]+$/.test(token)) return false;

  const hasDigit = /\d/.test(token);
  const hasLower = /[a-z]/.test(token);
  const hasUpper = /[A-Z]/.test(token);
  if (/^[0-9a-f]+$/i.test(token)) return token.length >= 32 && hasDigit && /[a-f]/i.test(token);

  const digitCount = token.match(/\d/g)?.length ?? 0;
  if (token.length < 40 || digitCount < 2 || !hasLower) return false;
  // Explicit base64 markers are already strong evidence of an encoded payload.
  if (/[+/=]/.test(token)) return true;
  if (!hasUpper) return false;

  // Otherwise require the frequent case/character alternation of opaque tokens,
  // not just a long mixed-case identifier.
  let transitions = 0;
  let previousClass = "";
  for (const character of token) {
    const characterClass = /\d/.test(character)
      ? "digit"
      : /[a-z]/.test(character)
        ? "lower"
        : /[A-Z]/.test(character)
          ? "upper"
          : "symbol";
    if (previousClass && characterClass !== previousClass) transitions += 1;
    previousClass = characterClass;
  }
  return transitions >= Math.max(8, Math.ceil(token.length * 0.3));
}

/**
 * Turn a quoted payload into a short, safe-to-display preview. Readable text
 * (including URLs) stays intact; only payloads that are clearly media/serialized
 * data or long encoded tokens collapse to a neutral placeholder.
 */
export function describeQuotePreview(content: string): { preview: string; isPlaceholder: boolean } {
  const preview = (content || "").replace(/\s+/g, " ").trim();
  if (!preview) {
    return { preview: QUOTE_EMPTY_PLACEHOLDER, isPlaceholder: true };
  }
  if (preview === QUOTE_BACKEND_PLACEHOLDER) {
    return { preview, isPlaceholder: true };
  }
  if (
    looksLikeSerializedQuoteContent(preview) ||
    looksLikeOpaqueEncodedToken(preview) ||
    looksLikeLegacyEncodedQuote(preview)
  ) {
    return { preview: QUOTE_ENCODED_PLACEHOLDER, isPlaceholder: true };
  }
  return { preview, isPlaceholder: false };
}

function classifyQuote(message: Message, text: string): ClassifiedMessage {
  const contentJson = asRecord(message.content_json) || {};
  const structured = structuredQuote(contentJson);
  const legacy = legacyQuote(text);
  const structuredTitle = readText(contentJson, "title").trim();
  const plainTitle = text.startsWith("[引用]") ? text.replace(/^\[引用\]\s*/, "").trim() : text;
  const body = structuredTitle || legacy?.title || (legacy ? "" : plainTitle) || "引用回复";
  const displayName = structured?.displayName || legacy?.displayName || "";
  const rawContent = structured?.content || legacy?.content || "";

  if (!displayName && !rawContent) {
    return { kind: "quote", tag: "引用回复", body };
  }
  return {
    kind: "quote",
    tag: "引用回复",
    body,
    quote: {
      displayName,
      ...describeQuotePreview(rawContent),
    },
  };
}

export function classifyMessage(message: Message): ClassifiedMessage {
  const text = (message.content_text || "").trim();
  const type = (message.msg_type || "").trim();
  const contentJson = asRecord(message.content_json) || {};
  const appmsgType = readAppmsgType(contentJson);
  const structuredQuoteValue = structuredQuote(contentJson);
  const legacy = legacyQuote(text);
  const trustedStructuredQuote = appmsgType === QUOTE_APPMSG_TYPE;
  const reliableQuoteMarker =
    trustedStructuredQuote || type.includes("引用") || text.startsWith("[引用]");
  const explicitAppmsgSubtype =
    appmsgType !== null &&
    appmsgType !== LEGACY_UNKNOWN_APPMSG_TYPE &&
    appmsgType !== QUOTE_APPMSG_TYPE &&
    appmsgType !== GENERIC_APPMSG_TYPE;
  const trustedStructuredFallback = structuredQuoteValue !== null && !explicitAppmsgSubtype;
  const legacyAppmsgFallback =
    !explicitAppmsgSubtype && type.includes("链接/文件") && legacy !== null;

  if (type === "系统") {
    return { kind: "system", tag: "系统", body: text.replace(/^\[系统\]\s*/, "") || text };
  }
  // Trusted structured 57 quotes win over markers that merely appear in body.
  if (trustedStructuredQuote) {
    return classifyQuote(message, text);
  }
  if (text.startsWith("[撤回]")) {
    return { kind: "recalled", tag: "撤回", body: text.replace(/^\[撤回\]\s*/, "") || "撤回了一条消息" };
  }
  if (text.startsWith("[系统]")) {
    return { kind: "system", tag: "系统", body: text.replace(/^\[系统\]\s*/, "") || text };
  }

  // Prefer the parser's structural appmsg subtype over the broad msg_type label
  // (49 maps to "链接/文件" for links, files, quotes, and other app messages).
  if (reliableQuoteMarker || trustedStructuredFallback || legacyAppmsgFallback) {
    return classifyQuote(message, text);
  }
  if (type.includes("图片") || text.startsWith("[图片]")) {
    return { kind: "image", tag: "图片", body: text.replace(/^\[图片\]\s*/, "") || "图片消息" };
  }
  if (type.includes("语音") || text.startsWith("[语音]")) {
    return { kind: "voice", tag: "语音", body: text.replace(/^\[语音\]\s*/, "") || "语音消息" };
  }
  if (type.includes("视频") || text.startsWith("[视频]")) {
    return { kind: "video", tag: "视频", body: text.replace(/^\[视频\]\s*/, "") || "视频消息" };
  }
  if (appmsgType === 6 || type === "文件" || text.startsWith("[文件]")) {
    return { kind: "file", tag: "文件", body: text.replace(/^\[文件\]\s*/, "") || "文件附件" };
  }
  if (type.includes("表情") || text.startsWith("[表情]") || text.startsWith("[动画表情]")) {
    return { kind: "sticker", tag: "表情", body: text.replace(/^\[(动画)?表情\]\s*/, "") || "表情包" };
  }
  if (type.includes("链接") || type.includes("分享") || text.startsWith("[链接]")) {
    return { kind: "link", tag: "分享链接", body: text.replace(/^\[链接\]\s*/, "") || text };
  }
  return { kind: "text", tag: null, body: message.content_text || "" };
}

/**
 * Merge a page into the loaded conversation.
 *
 * Older pages may overlap with the current window (same-second messages), so
 * rows are deduplicated by message id and kept in a stable (time, id) order.
 */
export function mergeMessages(existing: Message[], incoming: Message[]): Message[] {
  const byId = new Map<number, Message>();
  for (const message of existing) byId.set(message.id, message);
  for (const message of incoming) byId.set(message.id, message);
  return Array.from(byId.values()).sort((left, right) => {
    const delta = messageTimestamp(left) - messageTimestamp(right);
    return delta !== 0 ? delta : left.id - right.id;
  });
}

export function buildChatRows(messages: Message[], timeZone?: string | null): ChatRow[] {
  const rows: ChatRow[] = [{ kind: "status", key: "status" }];
  let currentDay = "";
  let currentDayLabel = "";
  let prevMessage: Message | null = null;

  for (const message of messages) {
    const key = dayKey(message.create_time, timeZone);
    const dayChanged = Boolean(key && key !== currentDay);
    if (dayChanged) {
      currentDay = key;
      currentDayLabel = formatDateLabel(message.create_time, timeZone);
      rows.push({
        kind: "date",
        key: `date:${key}`,
        day: key,
        label: currentDayLabel,
      });
    }

    const system = isSystemMessage(message);
    const grouped =
      !dayChanged &&
      !system &&
      prevMessage !== null &&
      !isSystemMessage(prevMessage) &&
      prevMessage.is_self === message.is_self &&
      prevMessage.sender_username === message.sender_username &&
      messageTimestamp(message) - messageTimestamp(prevMessage) <= GROUP_WINDOW_US;

    rows.push({
      kind: "message",
      key: `message:${message.id}`,
      message,
      grouped,
      dayLabel: currentDayLabel,
    });
    prevMessage = message;
  }
  return rows;
}

export function filterLoadedMessages(messages: Message[], query: string): Message[] {
  const trimmed = query.trim().toLowerCase();
  if (!trimmed) return messages;
  return messages.filter((item) => {
    const sender = (item.sender_display_name || item.sender_username || "").toLowerCase();
    const text = (item.content_text || "").toLowerCase();
    const type = (item.msg_type || "").toLowerCase();
    if (sender.includes(trimmed) || text.includes(trimmed) || type.includes(trimmed)) {
      return true;
    }
    if (Array.isArray(item.media) && item.media.length > 0) {
      return item.media.some((media) => {
        const info = describeMediaStatus(media.status);
        return (
          (media.status || "").toLowerCase().includes(trimmed) ||
          info.label.toLowerCase().includes(trimmed) ||
          info.shortLabel.toLowerCase().includes(trimmed)
        );
      });
    }
    return false;
  });
}

const AVATAR_TONES = [
  "bg-primary-container text-on-primary-container",
  "bg-tertiary-container text-on-tertiary-container",
  "bg-secondary-container text-on-secondary-container",
  "bg-warning-container text-on-warning-container",
  "bg-info-container text-on-info-container",
  "bg-success-container text-on-success-container",
  "bg-error-container text-on-error-container",
];

export function senderAvatarClass(seed: string): string {
  let hash = 0;
  for (let i = 0; i < seed.length; i += 1) {
    hash = (hash * 31 + seed.charCodeAt(i)) >>> 0;
  }
  return AVATAR_TONES[hash % AVATAR_TONES.length];
}

/** The top loader only owns one request and only after the first page settled. */
export function canRequestOlder(state: {
  ready: boolean;
  loadingMore: boolean;
  hasMore: boolean;
  historyError: string;
  messageCount: number;
}): boolean {
  return (
    state.ready &&
    !state.loadingMore &&
    !state.historyError &&
    state.hasMore &&
    state.messageCount > 0
  );
}

export interface AnchorCandidate {
  messageId: number;
  start: number;
  end: number;
}

/**
 * Pick the first visible message row intersecting the viewport (never a status
 * banner or date separator, which stay at the top after prepending same-day
 * history). Falls back to the first message row when scrolled above all items.
 */
export function selectAnchorMessage(
  candidates: AnchorCandidate[],
  scrollTop: number,
  tolerancePx = 4,
): { messageId: number; offsetFromViewportTop: number } | null {
  if (!candidates.length) return null;
  const visible = candidates.find((item) => item.end > scrollTop + tolerancePx) ?? candidates[0];
  return {
    messageId: visible.messageId,
    offsetFromViewportTop: visible.start - scrollTop,
  };
}

export function computeRestoredScrollTop(
  newItemStart: number,
  offsetFromViewportTop: number,
): number {
  return Math.max(0, newItemStart - offsetFromViewportTop);
}
