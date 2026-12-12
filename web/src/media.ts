import type { SemanticTone } from "./api";
import type { AccountSourceType, MediaBackfillJob, MediaStatus, Message, MessageMedia } from "./types";

export type MediaStatusIconKey =
  | "image"
  | "thumbnail"
  | "cloud-off"
  | "key"
  | "wrench"
  | "scale"
  | "error"
  | "unsupported"
  | "legacy";

export interface MediaStatusInfo {
  status: string;
  label: string;
  shortLabel: string;
  tone: SemanticTone;
  icon: MediaStatusIconKey;
  defaultHint: string;
  retriable: boolean;
}

export interface ResolvedImageMedia {
  key: string;
  id: number;
  status: string;
  variant: string;
  displayUrl: string | null;
  previewUrl: string | null;
  isThumbnailFallback: boolean;
  /** Archived bytes came from the vendor CDN, not the message's original file. */
  isNonOriginal: boolean;
  mimeType: string | null;
  sizeBytes: number | null;
  width: number | null;
  height: number | null;
  sha256: string | null;
  errorSummary: string | null;
  recoveryHint: string;
  info: MediaStatusInfo;
}

export interface LightboxImageItem {
  key: string;
  mediaId: number;
  messageId: number;
  src: string;
  senderName: string;
  createTime: string;
  status: string;
  statusLabel: string;
  statusTone: SemanticTone;
  isThumbnailFallback: boolean;
  isNonOriginal: boolean;
  recoveryHint: string;
  errorSummary: string | null;
  mimeType: string | null;
  sizeBytes: number | null;
  width: number | null;
  height: number | null;
  caption: string;
}

const STATUS_META: Record<MediaStatus, MediaStatusInfo> = {
  available: {
    status: "available",
    label: "原图已归档",
    shortLabel: "原图",
    tone: "success",
    icon: "image",
    defaultHint: "",
    retriable: false,
  },
  thumbnail_only: {
    status: "thumbnail_only",
    label: "仅缩略图",
    shortLabel: "仅缩略图",
    tone: "warning",
    icon: "thumbnail",
    defaultHint: "本机仅找到缩略图。在微信客户端打开原图后，等待下次采集或重新回填即可补齐。",
    retriable: true,
  },
  not_downloaded: {
    status: "not_downloaded",
    label: "本机未找到",
    shortLabel: "未找到",
    tone: "neutral",
    icon: "cloud-off",
    defaultHint: "微信客户端尚未将原图下载到本机。打开该图片查看原图后，下次采集或回填可自动补齐。",
    retriable: true,
  },
  needs_image_key: {
    status: "needs_image_key",
    label: "缺少图片密钥",
    shortLabel: "缺密钥",
    tone: "warning",
    icon: "key",
    defaultHint: "本机图片解码密钥缺失或已失效。请检查并刷新微信密钥配置后重新回填。",
    retriable: true,
  },
  needs_ffmpeg: {
    status: "needs_ffmpeg",
    label: "缺少 ffmpeg",
    shortLabel: "缺 ffmpeg",
    tone: "warning",
    icon: "wrench",
    defaultHint: "该原图为 WXGF 格式，服务器安装 ffmpeg 后可于下次采集或回填自动解码。",
    retriable: true,
  },
  too_large: {
    status: "too_large",
    label: "图片超过大小上限",
    shortLabel: "超限",
    tone: "danger",
    icon: "scale",
    defaultHint: "图片超过服务器配置的单图大小上限（默认 50 MiB），已跳过落盘。",
    retriable: false,
  },
  decode_failed: {
    status: "decode_failed",
    label: "图片解码失败",
    shortLabel: "解码失败",
    tone: "danger",
    icon: "error",
    defaultHint: "未能解码该图片或无法唯一匹配源文件，可稍后通过历史回填重试。",
    retriable: true,
  },
  unsupported_format: {
    status: "unsupported_format",
    label: "不支持的格式",
    shortLabel: "格式不支持",
    tone: "warning",
    icon: "unsupported",
    defaultHint: "检测到非标准或不支持的图片格式，出于安全策略未暴露原始文件。",
    retriable: false,
  },
};

export function describeMediaStatus(status: string | null | undefined): MediaStatusInfo {
  const key = (status || "").trim() as MediaStatus;
  if (key in STATUS_META) return STATUS_META[key];
  return {
    status: key || "unknown",
    label: key ? `状态：${key}` : "状态未知",
    shortLabel: key || "未知",
    tone: "neutral",
    icon: "unsupported",
    defaultHint: "该图片的归档状态暂不可识别，可刷新或重新回填。",
    retriable: true,
  };
}

/**
 * Only permit same-origin relative API paths so untrusted payloads can never
 * inject external origins, javascript:/data: schemes, or path traversal.
 */
export function sanitizeSameOriginMediaUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  const trimmed = url.trim();
  if (!trimmed.startsWith("/api/") || trimmed.startsWith("//")) return null;
  if (trimmed.includes("\\") || /(?:^|\/)\.\.(?:\/|$)/.test(trimmed)) return null;
  return trimmed;
}

export function formatByteSize(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) return "";
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const kib = bytes / 1024;
  if (kib < 1024) return `${kib >= 100 ? Math.round(kib) : kib.toFixed(1)} KiB`;
  const mib = kib / 1024;
  if (mib < 1024) return `${mib >= 100 ? Math.round(mib) : mib.toFixed(1)} MiB`;
  return `${(mib / 1024).toFixed(2)} GiB`;
}

/**
 * Normalize backend `message.media` items into renderable image cards.
 *
 * Supports both:
 * 1) A single record carrying `url` + optional `thumbnail_url`
 * 2) Separate `variant: "original"` and `variant: "thumbnail"` records for the same image
 */
export function resolveMessageMedia(
  message: Pick<Message, "id" | "media">,
  sourceType: AccountSourceType = "wechat",
): ResolvedImageMedia[] {
  const rawList = Array.isArray(message.media) ? message.media : [];
  if (!rawList.length) return [];

  const imageItems = rawList.filter((item) => !item.kind || item.kind === "image");
  if (!imageItems.length) return [];

  const originals = imageItems.filter((item) => (item.variant || "original") !== "thumbnail");
  const thumbnails = imageItems.filter((item) => item.variant === "thumbnail");

  // When a message has a single original entry plus a separate thumbnail fallback
  // entry, merge the verified thumbnail URL onto the primary entry so we render
  // one coherent image/status card instead of duplicate boxes.
  if (originals.length === 1 && thumbnails.length >= 1) {
    const primary = originals[0];
    const thumb = thumbnails.find((t) => sanitizeSameOriginMediaUrl(t.url || t.thumbnail_url));
    return [toResolvedItem(message.id, primary, sourceType, thumb)];
  }

  // If only thumbnail records exist (no original record), surface them explicitly
  // as thumbnail_only unless they already carry a more specific non-available status.
  if (originals.length === 0 && thumbnails.length > 0) {
    return thumbnails.map((thumb) => {
      const normalized: MessageMedia = {
        ...thumb,
        status: thumb.status === "available" ? "thumbnail_only" : thumb.status,
        thumbnail_url: thumb.thumbnail_url || thumb.url,
      };
      return toResolvedItem(message.id, normalized, sourceType);
    });
  }

  return originals.map((item, idx) => toResolvedItem(message.id, item, sourceType, thumbnails[idx]));
}

function toResolvedItem(
  messageId: number,
  primary: MessageMedia,
  sourceType: AccountSourceType,
  pairedThumb?: MessageMedia,
): ResolvedImageMedia {
  const status = (primary.status || "").trim() || "decode_failed";
  let info = describeMediaStatus(status);
  if (sourceType === "mobile_office" && (status === "not_downloaded" || status === "thumbnail_only")) {
    info = {
      ...info,
      label: status === "not_downloaded" ? "原图未归档" : info.label,
      defaultHint: "可通过「图片回填」重试补齐原图。",
    };
  }
  const directUrl = sanitizeSameOriginMediaUrl(primary.url);
  const explicitThumbUrl =
    sanitizeSameOriginMediaUrl(primary.thumbnail_url) ||
    sanitizeSameOriginMediaUrl(pairedThumb?.url) ||
    sanitizeSameOriginMediaUrl(pairedThumb?.thumbnail_url);

  const isAvailableOriginal = status === "available" && Boolean(directUrl);
  const isNonOriginal = isAvailableOriginal && primary.source === "cdn";
  const isThumbnailVariant = primary.variant === "thumbnail" || status === "thumbnail_only";

  let displayUrl: string | null = null;
  let previewUrl: string | null = null;
  let isThumbnailFallback = false;

  if (isAvailableOriginal) {
    // Use thumbnail in chat bubble if provided for fast loading, full original in lightbox.
    displayUrl = explicitThumbUrl || directUrl;
    previewUrl = directUrl;
    isThumbnailFallback = false;
  } else if (isThumbnailVariant) {
    const thumbSrc = explicitThumbUrl || directUrl;
    displayUrl = thumbSrc;
    previewUrl = thumbSrc;
    isThumbnailFallback = Boolean(thumbSrc);
  } else if (explicitThumbUrl) {
    // E.g. `needs_ffmpeg` or `decode_failed` where a verified thumbnail was still preserved.
    displayUrl = explicitThumbUrl;
    previewUrl = explicitThumbUrl;
    isThumbnailFallback = true;
  }

  const width =
    primary.width && primary.width > 0
      ? primary.width
      : isThumbnailFallback && pairedThumb?.width && pairedThumb.width > 0
        ? pairedThumb.width
        : null;
  const height =
    primary.height && primary.height > 0
      ? primary.height
      : isThumbnailFallback && pairedThumb?.height && pairedThumb.height > 0
        ? pairedThumb.height
        : null;

  return {
    key: `${messageId}:${primary.id}:${primary.variant || "original"}`,
    id: primary.id,
    status,
    variant: primary.variant || "original",
    displayUrl,
    previewUrl,
    isThumbnailFallback,
    isNonOriginal,
    mimeType: primary.mime_type || (isThumbnailFallback ? pairedThumb?.mime_type || null : null),
    sizeBytes: primary.size_bytes ?? (isThumbnailFallback ? pairedThumb?.size_bytes ?? null : null),
    width,
    height,
    sha256: primary.sha256 || null,
    errorSummary: primary.error_summary?.trim() || null,
    recoveryHint: primary.recovery_hint?.trim() || info.defaultHint,
    info,
  };
}

/**
 * Compute deterministic CSS frame dimensions for an image inside a chat bubble
 * so virtual scrolling row heights remain stable before & after image decode.
 */
export function computeMediaFrameSize(
  width: number | null | undefined,
  height: number | null | undefined,
  maxWidth = 260,
  maxHeight = 260,
): { width: number; height: number } {
  if (!width || !height || width <= 0 || height <= 0) {
    return { width: 224, height: 168 };
  }
  const scale = Math.min(maxWidth / width, maxHeight / height, 1);
  const w = Math.max(120, Math.round(width * scale));
  const h = Math.max(96, Math.round(height * scale));
  return {
    width: Math.min(maxWidth, w),
    height: Math.min(maxHeight, h),
  };
}

export function estimateMessageRowHeight(
  message: Message,
  grouped: boolean,
  options: { plainText?: boolean } = {},
): number {
  if (options.plainText) return grouped ? 54 : 84;
  const resolved = resolveMessageMedia(message);
  if (resolved.length > 0) {
    const mediaHeight = resolved.reduce((acc, item) => {
      if (item.displayUrl) {
        const frame = computeMediaFrameSize(item.width, item.height);
        return acc + frame.height + (item.isThumbnailFallback ? 52 : 12);
      }
      return acc + 108;
    }, 0);
    return (grouped ? 28 : 56) + mediaHeight;
  }
  if (
    message.msg_type === "image" ||
    (message.msg_type || "").includes("图片") ||
    (message.content_text || "").trim().startsWith("[图片]")
  ) {
    return grouped ? 104 : 132;
  }
  return grouped ? 54 : 84;
}

export function backfillStatusLabel(status: string | null | undefined): string {
  return (
    ({
      pending: "排队中",
      running: "回填中",
      paused: "已暂停",
      completed: "已完成",
      failed: "失败",
      cancelled: "已取消",
    } as Record<string, string>)[status || ""] || "未启动"
  );
}

export function backfillStatusTone(status: string | null | undefined): SemanticTone {
  if (status === "completed") return "success";
  if (status === "running" || status === "pending") return "info";
  if (status === "paused") return "warning";
  if (status === "failed") return "danger";
  return "neutral";
}

export function isBackfillActive(job: MediaBackfillJob | null | undefined): boolean {
  return job?.status === "pending" || job?.status === "running";
}

export function canPauseBackfill(job: MediaBackfillJob | null | undefined): boolean {
  return job?.status === "pending" || job?.status === "running";
}

export function canResumeBackfill(job: MediaBackfillJob | null | undefined): boolean {
  return job?.status === "paused";
}

export function canStartBackfill(job: MediaBackfillJob | null | undefined): boolean {
  return !job || job.status === "completed" || job.status === "failed" || job.status === "cancelled";
}

export function computeBackfillProgress(job: MediaBackfillJob | null | undefined): {
  processed: number;
  total: number;
  percent: number;
  indeterminate: boolean;
} {
  if (!job) {
    return { processed: 0, total: 0, percent: 0, indeterminate: false };
  }
  const total = Math.max(0, Number(job.total_messages || 0));
  const processed = Math.max(0, Number(job.processed_messages || 0));
  if (total === 0) {
    return {
      processed,
      total,
      percent: job.status === "completed" ? 100 : 0,
      indeterminate: job.status === "pending" || job.status === "running",
    };
  }
  const percent = Math.min(100, Math.max(0, Math.round((processed / total) * 100)));
  return { processed, total, percent, indeterminate: false };
}

export interface BackfillCountBadge {
  status: string;
  label: string;
  count: number;
  tone: SemanticTone;
}

const BACKFILL_COUNT_ORDER: MediaStatus[] = [
  "available",
  "thumbnail_only",
  "not_downloaded",
  "needs_image_key",
  "needs_ffmpeg",
  "too_large",
  "decode_failed",
  "unsupported_format",
];

export function backfillCountBadges(
  counts: Record<string, number> | null | undefined,
): BackfillCountBadge[] {
  if (!counts) return [];
  const badges: BackfillCountBadge[] = [];
  const seen = new Set<string>();
  for (const status of BACKFILL_COUNT_ORDER) {
    const count = Number(counts[status] || 0);
    if (count > 0) {
      const info = describeMediaStatus(status);
      badges.push({ status, label: info.shortLabel, count, tone: info.tone });
      seen.add(status);
    }
  }
  for (const [status, raw] of Object.entries(counts)) {
    if (seen.has(status)) continue;
    const count = Number(raw || 0);
    if (count > 0) {
      const info = describeMediaStatus(status);
      badges.push({ status, label: info.shortLabel, count, tone: info.tone });
    }
  }
  return badges;
}

export function shouldOfferRetryBackfill(job: MediaBackfillJob | null | undefined): boolean {
  return !!job && canStartBackfill(job);
}
