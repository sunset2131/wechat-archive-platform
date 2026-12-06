import type { Message } from "./types";
import { describeMediaStatus } from "./media";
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
  | "text";

export interface ClassifiedMessage {
  kind: MessageVisualKind;
  tag: string | null;
  body: string;
}

const GROUP_WINDOW_US = 5 * 60 * 1_000_000;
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
  return (
    message.msg_type === "系统" ||
    message.content_text.startsWith("[撤回]") ||
    message.content_text.startsWith("[系统]")
  );
}

export function classifyMessage(message: Message): ClassifiedMessage {
  const text = (message.content_text || "").trim();
  const type = (message.msg_type || "").trim();

  if (text.startsWith("[撤回]")) {
    return { kind: "recalled", tag: "撤回", body: text.replace(/^\[撤回\]\s*/, "") || "撤回了一条消息" };
  }
  if (type === "系统" || text.startsWith("[系统]")) {
    return { kind: "system", tag: "系统", body: text.replace(/^\[系统\]\s*/, "") || text };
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
  if (type.includes("文件") || text.startsWith("[文件]")) {
    return { kind: "file", tag: "文件", body: text.replace(/^\[文件\]\s*/, "") || "文件附件" };
  }
  if (type.includes("表情") || text.startsWith("[表情]") || text.startsWith("[动画表情]")) {
    return { kind: "sticker", tag: "表情", body: text.replace(/^\[(动画)?表情\]\s*/, "") || "表情包" };
  }
  if (type.includes("引用") || text.startsWith("[引用]")) {
    return { kind: "quote", tag: "引用回复", body: text };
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
  "bg-teal-500/15 text-teal-700 dark:text-teal-300",
  "bg-sky-500/15 text-sky-700 dark:text-sky-300",
  "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  "bg-rose-500/15 text-rose-700 dark:text-rose-300",
  "bg-indigo-500/15 text-indigo-700 dark:text-indigo-300",
  "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
  "bg-orange-500/15 text-orange-700 dark:text-orange-300",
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
