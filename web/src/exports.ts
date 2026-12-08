import { extractApiErrorMessage, sanitizeDownloadFilename } from "./api";
import { normalizeMessageFilters, type MessageFilterDraft } from "./messageFilters";
import type {
  Channel,
  ChannelExportPayload,
  ChannelExportPreview,
  Conversation,
  ExportFormat,
} from "./types";

export const EXPORT_MIN_CONVERSATIONS = 1;
export const EXPORT_MAX_CONVERSATIONS = 100;

export interface ExportFormatOption {
  id: ExportFormat;
  label: string;
  hint: string;
}

export const EXPORT_FORMAT_OPTIONS: readonly ExportFormatOption[] = [
  { id: "csv", label: "CSV", hint: "适合 Excel 与数据分析" },
  { id: "json", label: "JSON", hint: "保留完整结构化字段" },
  { id: "html", label: "HTML", hint: "离线浏览器直接阅读" },
] as const;

export function resolveSourceConversationId(
  source: Pick<Conversation, "id" | "conversation_id">,
): number {
  return source.conversation_id ?? source.id;
}

export type BuildExportPayloadResult =
  | { ok: true; payload: ChannelExportPayload }
  | { ok: false; error: string };

export function buildChannelExportPayload(options: {
  conversationIds: readonly number[];
  draft: MessageFilterDraft;
  timeZone?: string | null;
  format: ExportFormat;
  includeImages: boolean;
}): BuildExportPayloadResult {
  const uniqueIds = Array.from(
    new Set(
      options.conversationIds.filter((id) => Number.isInteger(id) && id > 0),
    ),
  ).sort((a, b) => a - b);

  if (uniqueIds.length < EXPORT_MIN_CONVERSATIONS) {
    return { ok: false, error: "请至少选择 1 个白名单会话" };
  }
  if (uniqueIds.length > EXPORT_MAX_CONVERSATIONS) {
    return {
      ok: false,
      error: `单次导出最多支持 ${EXPORT_MAX_CONVERSATIONS} 个会话，当前已选 ${uniqueIds.length} 个`,
    };
  }

  const normalized = normalizeMessageFilters(options.draft, options.timeZone);
  if (!normalized.ok) {
    return { ok: false, error: normalized.error };
  }

  const payload: ChannelExportPayload = {
    conversation_ids: uniqueIds,
    ...normalized.filters,
    format: options.format,
    include_images: Boolean(options.includeImages),
  };

  return { ok: true, payload };
}

export function serializeExportPayload(payload: ChannelExportPayload): string {
  return JSON.stringify({
    conversation_ids: [...payload.conversation_ids].sort((a, b) => a - b),
    q: payload.q ?? null,
    content_regex: payload.content_regex ?? null,
    sender_username: payload.sender_username ?? null,
    base_type: payload.base_type ?? null,
    start_time: payload.start_time ?? null,
    end_time: payload.end_time ?? null,
    format: payload.format,
    include_images: payload.include_images,
  });
}

export function buildExportFallbackFilename(
  channel: Pick<Channel, "id" | "slug"> | null | undefined,
  format: ExportFormat,
  includeImages: boolean,
): string {
  const ext = includeImages ? "zip" : format;
  const slug = (channel?.slug || "").replace(/[^a-zA-Z0-9_-]+/g, "-").replace(/^-+|-+$/g, "");
  const base = slug ? `channel-${slug}` : channel?.id ? `channel-${channel.id}` : "channel-archive";
  return sanitizeDownloadFilename(`${base}-export.${ext}`, `archive-export.${ext}`);
}

export function formatExportErrorMessage(
  error: unknown,
  action: "preview" | "download",
): string {
  const { status, rawMessage, hasSpecificMessage } = extractApiErrorMessage(error);
  const actionLabel = action === "preview" ? "预览导出范围" : "下载导出文件";

  if (status === 413) {
    return hasSpecificMessage
      ? `超出单次导出上限（413）：${rawMessage}。请减少会话数或缩小筛选范围。`
      : "导出内容超出单次上限（413），请减少会话数或缩小筛选范围后重试。";
  }
  if (status === 409) {
    return hasSpecificMessage
      ? `导出状态冲突（409）：${rawMessage}`
      : "当前导出任务冲突或通道白名单/可见性规则已变更（409），请重新预览后重试。";
  }
  if (status === 422) {
    return hasSpecificMessage
      ? `导出参数校验未通过（422）：${rawMessage}`
      : "导出参数或正则表达式语法无效（422），请检查所选会话、正则筛选、消息类型与时间范围。";
  }
  if (status === 504) {
    return hasSpecificMessage
      ? `${actionLabel}超时（504）：${rawMessage}`
      : `${actionLabel}超时（504），正则筛选耗时过长，请简化正则表达式或缩小会话与时间范围后重试。`;
  }
  if (status === 403) {
    return hasSpecificMessage
      ? `请求校验失败（403）：${rawMessage}`
      : "会话权限或 CSRF 校验失败（403），请刷新页面后重试。";
  }
  if (status === 404) {
    return hasSpecificMessage
      ? `导出目标不存在（404）：${rawMessage}`
      : "通道或所选白名单会话不存在（404），请刷新后重试。";
  }
  if (rawMessage === "UNAUTHORIZED" || status === 401) {
    return "管理员登录已过期，请重新登录后再导出。";
  }
  return rawMessage ? `${actionLabel}失败：${rawMessage}` : `${actionLabel}失败，请稍后重试。`;
}

export interface PreviewPresentation {
  state: "empty" | "over_limit" | "ready";
  headline: string;
  detail: string;
}

export function describePreviewSummary(
  preview: ChannelExportPreview,
  format: ExportFormat,
  includeImages: boolean,
): PreviewPresentation {
  const count = preview.message_count.toLocaleString();
  const limit = preview.row_limit.toLocaleString();

  if (preview.over_limit) {
    return {
      state: "over_limit",
      headline: `超出单次导出上限（至少 ${count} 条）`,
      detail: `当前筛选范围已超过单次上限 ${limit} 条；此计数仅为下界估算（上限 + 1），请减少所选会话、缩短时间范围或补充筛选条件后重新预览。`,
    };
  }

  if (preview.message_count === 0) {
    return {
      state: "empty",
      headline: "当前范围内没有可导出的归档消息（0 条）",
      detail: "请调整白名单会话选择，或放宽关键词、正则、发送者、类型与时间范围条件。",
    };
  }

  return {
    state: "ready",
    headline: `预计导出 ${count} 条归档消息`,
    detail: includeImages
      ? `未超过单次上限 ${limit} 条。将打包为 ZIP（包含 ${format.toUpperCase()} 导出文件、当前可用的归档原图以及缺图清单）。`
      : `未超过单次上限 ${limit} 条。将直接下载单个 ${format.toUpperCase()} 文件。`,
  };
}
