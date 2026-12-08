import type { ClassifiedMessage, MessageVisualKind } from "./chat";
import type { Message } from "./types";

interface MobileOfficeTypeMeta {
  kind: MessageVisualKind;
  /** Null means "text": render the archived content without a type chip. */
  label: string | null;
  placeholder: string;
}

const TEXT_META: MobileOfficeTypeMeta = { kind: "text", label: null, placeholder: "" };

/**
 * Mobile Office `contentType` values come from the desktop client. The
 * backend archives text verbatim and every other known type as a fixed
 * placeholder, so this table only controls the non-clickable type chip.
 */
const TYPE_META: Record<string, MobileOfficeTypeMeta> = {
  text: TEXT_META,
  funguide: TEXT_META,
  notice: TEXT_META,
  文本: TEXT_META,
  image: { kind: "image", label: "图片", placeholder: "[图片]" },
  img: { kind: "image", label: "图片", placeholder: "[图片]" },
  picture: { kind: "image", label: "图片", placeholder: "[图片]" },
  photo: { kind: "image", label: "图片", placeholder: "[图片]" },
  图片: { kind: "image", label: "图片", placeholder: "[图片]" },
  video: { kind: "video", label: "视频", placeholder: "[视频]" },
  视频: { kind: "video", label: "视频", placeholder: "[视频]" },
  audio: { kind: "voice", label: "语音", placeholder: "[语音]" },
  voice: { kind: "voice", label: "语音", placeholder: "[语音]" },
  语音: { kind: "voice", label: "语音", placeholder: "[语音]" },
  file: { kind: "file", label: "文件", placeholder: "[文件]" },
  document: { kind: "file", label: "文件", placeholder: "[文件]" },
  文件: { kind: "file", label: "文件", placeholder: "[文件]" },
  card: { kind: "contact", label: "名片", placeholder: "[名片]" },
  vcard: { kind: "contact", label: "名片", placeholder: "[名片]" },
  contact: { kind: "contact", label: "名片", placeholder: "[名片]" },
  名片: { kind: "contact", label: "名片", placeholder: "[名片]" },
  location: { kind: "location", label: "位置", placeholder: "[位置]" },
  geo: { kind: "location", label: "位置", placeholder: "[位置]" },
  位置: { kind: "location", label: "位置", placeholder: "[位置]" },
  system: { kind: "system", label: "系统", placeholder: "[系统]" },
  系统: { kind: "system", label: "系统", placeholder: "[系统]" },
};

export interface MobileOfficeMessageMeta {
  contentType: string;
  kind: MessageVisualKind;
  label: string | null;
  placeholder: string;
  /** True when the archive text is the original message body, not a placeholder. */
  isText: boolean;
}

function readContentType(message: Pick<Message, "content_json">): string {
  const json = message.content_json;
  if (!json || typeof json !== "object" || Array.isArray(json)) return "";
  const raw = json.content_type ?? json.contentType;
  return typeof raw === "string" ? raw.trim().toLowerCase() : "";
}

export function mobileOfficeContentType(message: Pick<Message, "content_json">): string {
  return readContentType(message);
}

export function isMobileOfficeMessage(message: Pick<Message, "content_json">): boolean {
  const json = message.content_json;
  return Boolean(
    json &&
      typeof json === "object" &&
      !Array.isArray(json) &&
      (json.source === "mobile_office" || readContentType(message) !== ""),
  );
}

export function describeMobileOfficeMessage(
  message: Pick<Message, "msg_type" | "content_json">,
): MobileOfficeMessageMeta {
  const contentType = readContentType(message);
  const msgType = (message.msg_type || "").trim().toLowerCase();
  const key = contentType || msgType;
  const known = TYPE_META[key] ?? TYPE_META[msgType];
  if (known) return { contentType, ...known, isText: known.kind === "text" };

  const typeLabel = contentType || msgType;
  return {
    contentType,
    kind: "unknown",
    label: "移动办公消息",
    placeholder: `[移动办公消息：${typeLabel || "未知类型"}]`,
    isText: false,
  };
}

/**
 * Source-specific classifier for Mobile Office archives.
 *
 * It intentionally ignores WeChat app-message/quote heuristics: replies,
 * links, and media are not resolved from the Mobile Office database, and any
 * media type must stay a plain, non-clickable placeholder in the reader.
 */
export function classifyMobileOfficeMessage(message: Message): ClassifiedMessage {
  const meta = describeMobileOfficeMessage(message);
  const raw = message.content_text || "";
  if (meta.isText) {
    return { kind: "text", tag: null, body: raw };
  }
  return {
    kind: meta.kind,
    tag: meta.label,
    body: raw.trim() ? raw : meta.placeholder,
  };
}
