import { describe, expect, it } from "vitest";
import {
  backfillCountBadges,
  backfillStatusLabel,
  backfillStatusTone,
  canPauseBackfill,
  canResumeBackfill,
  canStartBackfill,
  computeBackfillProgress,
  computeMediaFrameSize,
  describeMediaStatus,
  estimateMessageRowHeight,
  formatByteSize,
  isBackfillActive,
  resolveMessageMedia,
  sanitizeSameOriginMediaUrl,
  shouldOfferRetryBackfill,
} from "./media";
import type { MediaBackfillJob, Message } from "./types";

function makeMessage(overrides: Partial<Message> = {}): Message {
  return {
    id: 42,
    server_id: null,
    create_time: "2026-12-06T10:00:00Z",
    sender_username: "alice",
    sender_display_name: "Alice",
    is_self: false,
    msg_type: "图片",
    content_text: "[图片]",
    content_json: {},
    ...overrides,
  };
}

describe("media URL sanitization", () => {
  it("accepts only same-origin /api/ paths without traversal", () => {
    expect(sanitizeSameOriginMediaUrl("/api/v1/channels/1/media/99")).toBe(
      "/api/v1/channels/1/media/99",
    );
    expect(sanitizeSameOriginMediaUrl("  /api/v1/media/7?variant=thumbnail  ")).toBe(
      "/api/v1/media/7?variant=thumbnail",
    );
    expect(sanitizeSameOriginMediaUrl("https://evil.example/a.jpg")).toBeNull();
    expect(sanitizeSameOriginMediaUrl("//evil.example/a.jpg")).toBeNull();
    expect(sanitizeSameOriginMediaUrl("javascript:alert(1)")).toBeNull();
    expect(sanitizeSameOriginMediaUrl("data:image/png;base64,AAA")).toBeNull();
    expect(sanitizeSameOriginMediaUrl("/api/v1/../etc/passwd")).toBeNull();
    expect(sanitizeSameOriginMediaUrl("/api/v1/channels\\1\\media")).toBeNull();
    expect(sanitizeSameOriginMediaUrl("")).toBeNull();
    expect(sanitizeSameOriginMediaUrl(null)).toBeNull();
  });
});

describe("media status metadata and resolution", () => {
  it("describes all spec-defined media states with clear labels and tones", () => {
    expect(describeMediaStatus("available")).toMatchObject({ label: "原图已归档", tone: "success" });
    expect(describeMediaStatus("thumbnail_only")).toMatchObject({ label: "仅缩略图", tone: "warning" });
    expect(describeMediaStatus("not_downloaded")).toMatchObject({ label: "本机未找到", tone: "neutral" });
    expect(describeMediaStatus("needs_image_key")).toMatchObject({ label: "缺少图片密钥", tone: "warning" });
    expect(describeMediaStatus("needs_ffmpeg")).toMatchObject({ label: "缺少 ffmpeg", tone: "warning" });
    expect(describeMediaStatus("too_large")).toMatchObject({ label: "图片超过大小上限", tone: "danger" });
    expect(describeMediaStatus("decode_failed")).toMatchObject({ label: "图片解码失败", tone: "danger" });
    expect(describeMediaStatus("unsupported_format")).toMatchObject({ label: "不支持的格式", tone: "warning" });
  });

  it("uses thumbnail in chat bubble and original in lightbox when both are provided on one record", () => {
    const resolved = resolveMessageMedia(
      makeMessage({
        media: [
          {
            id: 10,
            kind: "image",
            variant: "original",
            status: "available",
            mime_type: "image/jpeg",
            size_bytes: 204800,
            width: 1200,
            height: 900,
            url: "/api/v1/channels/1/media/10",
            thumbnail_url: "/api/v1/channels/1/media/10?variant=thumbnail",
          },
        ],
      }),
    );
    expect(resolved).toHaveLength(1);
    expect(resolved[0]).toMatchObject({
      status: "available",
      displayUrl: "/api/v1/channels/1/media/10?variant=thumbnail",
      previewUrl: "/api/v1/channels/1/media/10",
      isThumbnailFallback: false,
      width: 1200,
      height: 900,
    });
  });

  it("flags CDN-fetched originals as non-original while local originals stay original", () => {
    const [cdn] = resolveMessageMedia(
      makeMessage({
        media: [
          {
            id: 31,
            variant: "original",
            status: "available",
            source: "cdn",
            url: "/api/v1/channels/1/media/31",
          },
        ],
      }),
    );
    const [local] = resolveMessageMedia(
      makeMessage({
        media: [
          {
            id: 32,
            variant: "original",
            status: "available",
            source: "local",
            url: "/api/v1/channels/1/media/32",
          },
        ],
      }),
    );
    const [unspecified] = resolveMessageMedia(
      makeMessage({
        media: [
          {
            id: 33,
            variant: "original",
            status: "available",
            url: "/api/v1/channels/1/media/33",
          },
        ],
      }),
    );

    expect(cdn.isNonOriginal).toBe(true);
    expect(local.isNonOriginal).toBe(false);
    expect(unspecified.isNonOriginal).toBe(false);
  });

  it("merges separate original + thumbnail variant entries cleanly for needs_ffmpeg fallback", () => {
    const resolved = resolveMessageMedia(
      makeMessage({
        media: [
          {
            id: 11,
            kind: "image",
            variant: "original",
            status: "needs_ffmpeg",
            url: null,
            error_summary: "ffmpeg not found in PATH",
          },
          {
            id: 12,
            kind: "image",
            variant: "thumbnail",
            status: "available",
            mime_type: "image/jpeg",
            size_bytes: 18400,
            width: 320,
            height: 240,
            url: "/api/v1/channels/1/media/12",
          },
        ],
      }),
    );
    expect(resolved).toHaveLength(1);
    expect(resolved[0]).toMatchObject({
      status: "needs_ffmpeg",
      displayUrl: "/api/v1/channels/1/media/12",
      previewUrl: "/api/v1/channels/1/media/12",
      isThumbnailFallback: true,
      width: 320,
      height: 240,
      errorSummary: "ffmpeg not found in PATH",
    });
  });

  it("marks standalone thumbnail variant entries as thumbnail_only fallback", () => {
    const resolved = resolveMessageMedia(
      makeMessage({
        media: [
          {
            id: 15,
            kind: "image",
            variant: "thumbnail",
            status: "available",
            url: "/api/v1/channels/1/media/15",
          },
        ],
      }),
    );
    expect(resolved).toHaveLength(1);
    expect(resolved[0]).toMatchObject({
      status: "thumbnail_only",
      displayUrl: "/api/v1/channels/1/media/15",
      isThumbnailFallback: true,
    });
  });

  it("keeps non-viewable states without displayUrl and preserves server recovery hints", () => {
    const resolved = resolveMessageMedia(
      makeMessage({
        media: [
          {
            id: 21,
            variant: "original",
            status: "too_large",
            size_bytes: 60 * 1024 * 1024,
            url: null,
            recovery_hint: "超过 50 MiB 上限",
          },
        ],
      }),
    );
    expect(resolved).toHaveLength(1);
    expect(resolved[0].displayUrl).toBeNull();
    expect(resolved[0].previewUrl).toBeNull();
    expect(resolved[0].recoveryHint).toBe("超过 50 MiB 上限");
  });

  it("uses Mobile Office backfill guidance for a missing original", () => {
    const message = makeMessage({
      media: [{ id: 22, variant: "original", status: "not_downloaded", url: null }],
    });
    const [mobile] = resolveMessageMedia(message, "mobile_office");
    const [wechat] = resolveMessageMedia(message, "wechat");
    expect(mobile.info.label).toBe("原图未归档");
    expect(mobile.recoveryHint).toContain("图片回填");
    expect(mobile.recoveryHint).not.toContain("微信客户端");
    expect(wechat.recoveryHint).toContain("微信客户端");
  });

  it("returns empty list for legacy messages with missing or empty media", () => {
    expect(resolveMessageMedia(makeMessage({ media: undefined }))).toEqual([]);
    expect(resolveMessageMedia(makeMessage({ media: [] }))).toEqual([]);
  });
});

describe("sizing and formatting helpers", () => {
  it("formats byte sizes cleanly", () => {
    expect(formatByteSize(512)).toBe("512 B");
    expect(formatByteSize(1536)).toBe("1.5 KiB");
    expect(formatByteSize(50 * 1024 * 1024)).toBe("50.0 MiB");
    expect(formatByteSize(null)).toBe("");
  });

  it("computes bounded aspect-ratio frame dimensions for virtual scroll stability", () => {
    expect(computeMediaFrameSize(null, null)).toEqual({ width: 224, height: 168 });
    expect(computeMediaFrameSize(1600, 800, 260, 260)).toEqual({ width: 260, height: 130 });
    expect(computeMediaFrameSize(600, 1200, 260, 260)).toEqual({ width: 130, height: 260 });
  });

  it("estimates taller row heights for image messages than plain text messages", () => {
    const textMsg = makeMessage({ msg_type: "文本", content_text: "hello", media: [] });
    const imgMsg = makeMessage({
      media: [
        {
          id: 1,
          status: "available",
          width: 1000,
          height: 1000,
          url: "/api/v1/channels/1/media/1",
        },
      ],
    });
    expect(estimateMessageRowHeight(imgMsg, false)).toBeGreaterThan(
      estimateMessageRowHeight(textMsg, false),
    );
    expect(estimateMessageRowHeight(makeMessage({ msg_type: "image", content_text: "" }), false))
      .toBeGreaterThan(estimateMessageRowHeight(textMsg, false));
  });
});

describe("media backfill helpers", () => {
  function job(overrides: Partial<MediaBackfillJob> = {}): MediaBackfillJob {
    return {
      id: 1,
      channel_id: 2,
      status: "running",
      total_messages: 200,
      processed_messages: 50,
      checkpoint_message_id: 1234,
      status_counts: {
        available: 40,
        not_downloaded: 7,
        needs_ffmpeg: 3,
      },
      ...overrides,
    };
  }

  it("computes progress, labels, tones, and control permissions accurately", () => {
    const running = job({ status: "running", processed_messages: 50, total_messages: 200 });
    expect(backfillStatusLabel(running.status)).toBe("回填中");
    expect(backfillStatusTone(running.status)).toBe("info");
    expect(isBackfillActive(running)).toBe(true);
    expect(canPauseBackfill(running)).toBe(true);
    expect(canResumeBackfill(running)).toBe(false);
    expect(canStartBackfill(running)).toBe(false);
    expect(shouldOfferRetryBackfill(running)).toBe(false);
    expect(computeBackfillProgress(running)).toEqual({
      processed: 50,
      total: 200,
      percent: 25,
      indeterminate: false,
    });

    const paused = job({ status: "paused" });
    expect(isBackfillActive(paused)).toBe(false);
    expect(canPauseBackfill(paused)).toBe(false);
    expect(canResumeBackfill(paused)).toBe(true);
    expect(canStartBackfill(paused)).toBe(false);
    expect(shouldOfferRetryBackfill(paused)).toBe(false);

    const completed = job({ status: "completed", processed_messages: 200, total_messages: 200 });
    expect(canStartBackfill(completed)).toBe(true);
    expect(shouldOfferRetryBackfill(completed)).toBe(true);

    const completedWithoutCounts = job({
      status: "completed",
      processed_messages: 0,
      total_messages: 0,
      status_counts: {},
    });
    expect(shouldOfferRetryBackfill(completedWithoutCounts)).toBe(true);

    const pending = job({ status: "pending", status_counts: {} });
    expect(shouldOfferRetryBackfill(pending)).toBe(false);

    const pendingZero = job({ status: "pending", processed_messages: 0, total_messages: 0 });
    expect(computeBackfillProgress(pendingZero)).toMatchObject({ indeterminate: true, percent: 0 });
  });

  it("orders non-zero status count badges cleanly", () => {
    const badges = backfillCountBadges({
      decode_failed: 2,
      available: 15,
      too_large: 0,
      not_downloaded: 4,
    });
    expect(badges.map((b) => [b.status, b.count])).toEqual([
      ["available", 15],
      ["not_downloaded", 4],
      ["decode_failed", 2],
    ]);
  });
});
