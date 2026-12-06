import { describe, expect, it } from "vitest";
import {
  EXPORT_MAX_CONVERSATIONS,
  buildChannelExportPayload,
  buildExportFallbackFilename,
  describePreviewSummary,
  formatExportErrorMessage,
  resolveSourceConversationId,
  serializeExportPayload,
} from "./exports";
import { createEmptyFilterDraft } from "./messageFilters";

describe("channel scoped export payload, preview and errors", () => {
  it("enforces conversation count bounds (1..100), deduplicates IDs, and omits empty filters", () => {
    expect(
      buildChannelExportPayload({
        conversationIds: [],
        draft: createEmptyFilterDraft(),
        timeZone: "Asia/Shanghai",
        format: "csv",
        includeImages: false,
      }),
    ).toMatchObject({ ok: false });

    const tooMany = Array.from({ length: EXPORT_MAX_CONVERSATIONS + 1 }, (_, i) => i + 1);
    expect(
      buildChannelExportPayload({
        conversationIds: tooMany,
        draft: createEmptyFilterDraft(),
        timeZone: "Asia/Shanghai",
        format: "csv",
        includeImages: false,
      }),
    ).toMatchObject({ ok: false });

    const valid = buildChannelExportPayload({
      conversationIds: [12, 5, 12, 8],
      draft: {
        q: "发票",
        sender_username: "",
        base_type: "3",
        start_time: "2026-12-01T00:00",
        end_time: "",
      },
      timeZone: "Asia/Shanghai",
      format: "html",
      includeImages: true,
    });

    expect(valid).toEqual({
      ok: true,
      payload: {
        conversation_ids: [5, 8, 12],
        q: "发票",
        base_type: 3,
        start_time: "2026-12-01T00:00:00+08:00",
        format: "html",
        include_images: true,
      },
    });
    if (valid.ok) {
      expect("sender_username" in valid.payload).toBe(false);
      expect("end_time" in valid.payload).toBe(false);
    }
  });

  it("produces deterministic canonical keys to detect mid-flight filter changes", () => {
    const first = buildChannelExportPayload({
      conversationIds: [9, 2],
      draft: { ...createEmptyFilterDraft(), q: "abc" },
      timeZone: "UTC",
      format: "json",
      includeImages: false,
    });
    const reordered = buildChannelExportPayload({
      conversationIds: [2, 9],
      draft: { ...createEmptyFilterDraft(), q: "abc" },
      timeZone: "UTC",
      format: "json",
      includeImages: false,
    });
    const changed = buildChannelExportPayload({
      conversationIds: [2, 9],
      draft: { ...createEmptyFilterDraft(), q: "abcd" },
      timeZone: "UTC",
      format: "json",
      includeImages: false,
    });
    const withImages = buildChannelExportPayload({
      conversationIds: [2, 9],
      draft: { ...createEmptyFilterDraft(), q: "abc" },
      timeZone: "UTC",
      format: "json",
      includeImages: true,
    });

    expect(first.ok && reordered.ok && changed.ok && withImages.ok).toBe(true);
    if (first.ok && reordered.ok && changed.ok && withImages.ok) {
      expect(serializeExportPayload(first.payload)).toBe(serializeExportPayload(reordered.payload));
      expect(serializeExportPayload(first.payload)).not.toBe(serializeExportPayload(changed.payload));
      expect(serializeExportPayload(first.payload)).not.toBe(serializeExportPayload(withImages.payload));
    }
  });

  it("describes over-limit preview count strictly as a lower bound, plus empty and ready states", () => {
    const overLimit = describePreviewSummary(
      { message_count: 10001, row_limit: 10000, over_limit: true },
      "csv",
      false,
    );
    expect(overLimit.state).toBe("over_limit");
    expect(overLimit.headline).toContain("至少 10,001 条");
    expect(overLimit.detail).toContain("下界");
    expect(overLimit.detail).toContain("10,000");

    const empty = describePreviewSummary(
      { message_count: 0, row_limit: 10000, over_limit: false },
      "json",
      false,
    );
    expect(empty.state).toBe("empty");

    const readyZip = describePreviewSummary(
      { message_count: 256, row_limit: 10000, over_limit: false },
      "html",
      true,
    );
    expect(readyZip.state).toBe("ready");
    expect(readyZip.headline).toContain("256");
    expect(readyZip.detail).toContain("ZIP");
    expect(readyZip.detail).toContain("清单");
  });

  it("formats deterministic safe fallback filenames and status-specific JSON errors (413/409/422)", () => {
    expect(buildExportFallbackFilename({ id: 7, slug: "team_chat" }, "csv", false)).toBe(
      "channel-team_chat-export.csv",
    );
    expect(buildExportFallbackFilename({ id: 7, slug: "team_chat" }, "html", true)).toBe(
      "channel-team_chat-export.zip",
    );
    expect(resolveSourceConversationId({ id: 10, conversation_id: 55 })).toBe(55);
    expect(resolveSourceConversationId({ id: 10 })).toBe(10);

    const err413 = Object.assign(new Error("Row limit 10000 exceeded"), { status: 413 });
    expect(formatExportErrorMessage(err413, "download")).toContain("413");
    expect(formatExportErrorMessage(err413, "download")).toContain("Row limit 10000 exceeded");

    const err409 = Object.assign(new Error("Export already running"), { status: 409 });
    expect(formatExportErrorMessage(err409, "download")).toContain("409");
    expect(formatExportErrorMessage(err409, "download")).toContain("Export already running");

    const err422 = Object.assign(new Error("conversation_ids: must contain at least 1 item"), {
      status: 422,
    });
    expect(formatExportErrorMessage(err422, "preview")).toContain("422");
    expect(formatExportErrorMessage(err422, "preview")).toContain("conversation_ids");
  });
});
