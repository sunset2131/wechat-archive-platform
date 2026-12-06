import { describe, expect, it } from "vitest";
import {
  baseTypeLabel,
  buildMessagesQueryParams,
  countActiveMessageFilters,
  createEmptyFilterDraft,
  describeMessageFilters,
  hasActiveMessageFilters,
  normalizeMessageFilters,
  serializeMessageFilters,
} from "./messageFilters";

describe("shared archived message filter normalization and query params", () => {
  it("omits all empty and whitespace-only filter inputs", () => {
    const result = normalizeMessageFilters(
      {
        q: "   ",
        sender_username: "  ",
        base_type: "",
        start_time: "",
        end_time: "  ",
      },
      "Asia/Shanghai",
    );
    expect(result).toEqual({ ok: true, filters: {} });
    if (result.ok) {
      expect(hasActiveMessageFilters(result.filters)).toBe(false);
      expect(countActiveMessageFilters(result.filters)).toBe(0);
    }
  });

  it("normalizes keyword, exact sender username, non-negative base_type, and channel-timezone ISO bounds", () => {
    const result = normalizeMessageFilters(
      {
        q: "季度复盘",
        sender_username: "wxid_stable_001",
        base_type: "49",
        start_time: "2026-12-06T09:00",
        end_time: "2026-12-06T18:30",
      },
      "Asia/Shanghai",
    );

    expect(result).toEqual({
      ok: true,
      filters: {
        q: "季度复盘",
        sender_username: "wxid_stable_001",
        base_type: 49,
        start_time: "2026-12-06T09:00:00+08:00",
        end_time: "2026-12-06T18:30:00+08:00",
      },
    });
    if (result.ok) {
      expect(countActiveMessageFilters(result.filters)).toBe(5);
      const badges = describeMessageFilters(result.filters, "Asia/Shanghai");
      expect(badges.map((b) => b.key)).toEqual([
        "q",
        "sender_username",
        "base_type",
        "start_time",
        "end_time",
      ]);
      expect(badges[2].value).toBe("链接与文件类 (49)");
      expect(badges[3].value).toBe("2026-12-06 09:00 UTC+08:00");
      expect(badges[4].value).toBe("2026-12-06 18:30 UTC+08:00");
    }
  });

  it("converts wall-clock times strictly in the specified channel timezone (including DST)", () => {
    const winter = normalizeMessageFilters(
      {
        ...createEmptyFilterDraft(),
        start_time: "2026-12-06T08:00",
        end_time: "2026-12-06T09:00",
      },
      "America/New_York",
    );
    expect(winter).toEqual({
      ok: true,
      filters: {
        start_time: "2026-12-06T08:00:00-05:00",
        end_time: "2026-12-06T09:00:00-05:00",
      },
    });

    const summer = normalizeMessageFilters(
      {
        ...createEmptyFilterDraft(),
        start_time: "2026-07-06T08:00",
      },
      "America/New_York",
    );
    expect(summer).toEqual({
      ok: true,
      filters: {
        start_time: "2026-07-06T08:00:00-04:00",
      },
    });

    // Spring-forward nonexistent hour must fail explicitly instead of silently shifting.
    const dstGap = normalizeMessageFilters(
      {
        ...createEmptyFilterDraft(),
        start_time: "2026-03-08T02:30",
      },
      "America/New_York",
    );
    expect(dstGap.ok).toBe(false);
    if (!dstGap.ok) {
      expect(dstGap.field).toBe("start_time");
      expect(dstGap.error).toContain("夏令时");
    }
  });

  it("validates base_type as non-negative integer and enforces start_time < end_time", () => {
    expect(
      normalizeMessageFilters({ ...createEmptyFilterDraft(), base_type: "0" }, "UTC"),
    ).toEqual({ ok: true, filters: { base_type: 0 } });

    expect(
      normalizeMessageFilters({ ...createEmptyFilterDraft(), base_type: "-1" }, "UTC"),
    ).toMatchObject({ ok: false, field: "base_type" });

    expect(
      normalizeMessageFilters({ ...createEmptyFilterDraft(), base_type: "3.5" }, "UTC"),
    ).toMatchObject({ ok: false, field: "base_type" });

    expect(
      normalizeMessageFilters(
        {
          ...createEmptyFilterDraft(),
          start_time: "2026-12-06T12:00",
          end_time: "2026-12-06T12:00",
        },
        "Asia/Shanghai",
      ),
    ).toMatchObject({ ok: false, field: "end_time" });
  });

  it("builds message query params preserving pagination cursors and omitting empty filter fields", () => {
    const emptyParams = buildMessagesQueryParams({
      conversationId: 42,
      limit: 50,
      filters: {},
    });
    expect(emptyParams.toString()).toBe("conversation_id=42&limit=50");

    const pagedParams = buildMessagesQueryParams({
      conversationId: 42,
      limit: 50,
      beforeId: 9001,
      beforeTime: "2026-12-06T01:00:00Z",
      filters: {
        q: "设计稿",
        sender_username: "wxid_alice",
        base_type: 3,
        start_time: "2026-12-01T00:00:00+08:00",
        end_time: "2026-12-07T00:00:00+08:00",
      },
    });
    expect(pagedParams.get("conversation_id")).toBe("42");
    expect(pagedParams.get("limit")).toBe("50");
    expect(pagedParams.get("before_id")).toBe("9001");
    expect(pagedParams.get("before_time")).toBe("2026-12-06T01:00:00Z");
    expect(pagedParams.get("q")).toBe("设计稿");
    expect(pagedParams.get("sender_username")).toBe("wxid_alice");
    expect(pagedParams.get("base_type")).toBe("3");
    expect(pagedParams.get("start_time")).toBe("2026-12-01T00:00:00+08:00");
    expect(pagedParams.get("end_time")).toBe("2026-12-07T00:00:00+08:00");

    expect(baseTypeLabel(1)).toBe("文本 (1)");
    expect(baseTypeLabel(10000)).toBe("系统 (10000)");
    expect(baseTypeLabel(48)).toBe("类型码 48");
    expect(serializeMessageFilters({ q: "a" })).not.toBe(serializeMessageFilters({ q: "b" }));
  });
});
