import { describe, expect, it } from "vitest";
import {
  accumulateScopedSenderSuggestions,
  baseTypeLabel,
  buildMessagesQueryParams,
  countActiveMessageFilters,
  createEmptyFilterDraft,
  describeMessageFilters,
  filterChannelSources,
  findSenderSuggestionIndex,
  hasActiveMessageFilters,
  mergeSenderSuggestions,
  nextSenderSuggestionIndex,
  normalizeMessageFilters,
  serializeMessageFilters,
  updateDraftSenderUsername,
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

describe("channel source search by username and display name", () => {
  const sources = [
    {
      id: 101,
      conversation_id: 101,
      username: "1988123456@chatroom",
      display_name: "工单支持群",
      is_group: true,
      archived_count: 120,
    },
    {
      id: 202,
      conversation_id: 202,
      username: "wxid_ticket_ops_01",
      display_name: "值班同事",
      is_group: false,
      archived_count: 45,
    },
    {
      id: 303,
      conversation_id: 303,
      username: "wxid_empty_name",
      display_name: "",
      is_group: false,
      archived_count: 80,
    },
  ];

  it("locates conversations by WeChat username or display name while preserving internal ids", () => {
    const byChatroom = filterChannelSources(sources, { query: "1988123456@CHATROOM" });
    expect(byChatroom.map((item) => item.id)).toEqual([101]);
    expect(byChatroom[0].conversation_id).toBe(101);

    const byWxid = filterChannelSources(sources, { query: "wxid_ticket_ops" });
    expect(byWxid.map((item) => item.id)).toEqual([202]);

    const byName = filterChannelSources(sources, { query: "值班" });
    expect(byName.map((item) => item.id)).toEqual([202]);
  });

  it("combines username search with kind filter and sorting", () => {
    const privateOnly = filterChannelSources(sources, {
      query: "wxid_",
      kind: "private",
      sort: "count",
    });
    expect(privateOnly.map((item) => item.id)).toEqual([303, 202]);

    const groupWithPrivateQuery = filterChannelSources(sources, {
      query: "wxid_ticket_ops",
      kind: "group",
    });
    expect(groupWithPrivateQuery).toEqual([]);
  });
});

describe("accumulated sender suggestions and scope isolation", () => {
  it("accumulates senders across initial page, older pagination, and filtered results without clearing on empty results", () => {
    // Initial page loads Alice (without display name yet) and Bob
    const afterInitial = accumulateScopedSenderSuggestions({
      currentScopeKey: "1:101",
      requestScopeKey: "1:101",
      existing: [],
      incomingMessages: [
        { sender_username: "wxid_alice", sender_display_name: "" },
        { sender_username: "wxid_bob", sender_display_name: "Bob" },
        { sender_username: "   ", sender_display_name: "Ignored" },
      ],
    });
    expect(afterInitial).toEqual([
      { username: "wxid_bob", displayName: "Bob" },
      { username: "wxid_alice", displayName: "" },
    ]);

    // Upward pagination discovers Charlie and upgrades Alice's display name
    const afterOlderPage = accumulateScopedSenderSuggestions({
      currentScopeKey: "1:101",
      requestScopeKey: "1:101",
      existing: afterInitial,
      incomingMessages: [
        { sender_username: "wxid_alice", sender_display_name: "Alice" },
        { sender_username: "wxid_charlie", sender_display_name: "Charlie" },
      ],
    });
    expect(afterOlderPage).toEqual([
      { username: "wxid_alice", displayName: "Alice" },
      { username: "wxid_bob", displayName: "Bob" },
      { username: "wxid_charlie", displayName: "Charlie" },
    ]);

    // Applying a sender filter returns only Alice (with empty display name) — Bob & Charlie remain, Alice keeps display name
    const afterFiltered = accumulateScopedSenderSuggestions({
      currentScopeKey: "1:101",
      requestScopeKey: "1:101",
      existing: afterOlderPage,
      incomingMessages: [{ sender_username: "wxid_alice", sender_display_name: "" }],
    });
    expect(afterFiltered).toEqual(afterOlderPage);

    // Filtered result discovers a previously unseen sender (Dave)
    const afterManualSenderResult = accumulateScopedSenderSuggestions({
      currentScopeKey: "1:101",
      requestScopeKey: "1:101",
      existing: afterFiltered,
      incomingMessages: [{ sender_username: "wxid_dave", sender_display_name: "Dave" }],
    });
    expect(afterManualSenderResult.map((item) => item.username)).toEqual([
      "wxid_alice",
      "wxid_bob",
      "wxid_charlie",
      "wxid_dave",
    ]);

    // Empty result page does not clear accumulated candidates
    const afterEmptyFilter = accumulateScopedSenderSuggestions({
      currentScopeKey: "1:101",
      requestScopeKey: "1:101",
      existing: afterManualSenderResult,
      incomingMessages: [],
    });
    expect(afterEmptyFilter).toEqual(afterManualSenderResult);
  });

  it("prevents stale or cross-conversation / cross-channel late responses from polluting candidates", () => {
    const conv2Suggestions = mergeSenderSuggestions([], [
      { sender_username: "wxid_conv2", sender_display_name: "Conv2 User" },
    ]);

    // Late response from previous conversation 1:101 after switching to 1:202
    const afterLateConv1 = accumulateScopedSenderSuggestions({
      currentScopeKey: "1:202",
      requestScopeKey: "1:101",
      existing: conv2Suggestions,
      incomingMessages: [{ sender_username: "wxid_conv1_leaked", sender_display_name: "Leaked" }],
    });
    expect(afterLateConv1).toEqual(conv2Suggestions);

    // Late response from previous channel 1:202 after switching to channel 2:202
    const afterLateChannel1 = accumulateScopedSenderSuggestions({
      currentScopeKey: "2:202",
      requestScopeKey: "1:202",
      existing: [],
      incomingMessages: [{ sender_username: "wxid_ch1_leaked", sender_display_name: "Leaked" }],
    });
    expect(afterLateChannel1).toEqual([]);

    // Stale response for same scope (e.g., superseded token / filter signature)
    const afterStaleSameScope = accumulateScopedSenderSuggestions({
      currentScopeKey: "1:202",
      requestScopeKey: "1:202",
      existing: conv2Suggestions,
      incomingMessages: [{ sender_username: "wxid_stale", sender_display_name: "Stale" }],
      stale: true,
    });
    expect(afterStaleSameScope).toEqual(conv2Suggestions);
  });

  it("updates or clears only sender_username while preserving keyword, base_type, and date range", () => {
    const initial = {
      q: "工单异常",
      sender_username: "wxid_alice",
      base_type: "1",
      start_time: "2026-12-06T09:00",
      end_time: "2026-12-06T18:00",
    };

    const switched = updateDraftSenderUsername(initial, "wxid_bob");
    expect(switched).toEqual({
      q: "工单异常",
      sender_username: "wxid_bob",
      base_type: "1",
      start_time: "2026-12-06T09:00",
      end_time: "2026-12-06T18:00",
    });
    expect(initial.sender_username).toBe("wxid_alice");

    const cleared = updateDraftSenderUsername(switched, "");
    expect(cleared).toEqual({
      q: "工单异常",
      sender_username: "",
      base_type: "1",
      start_time: "2026-12-06T09:00",
      end_time: "2026-12-06T18:00",
    });

    const manual = updateDraftSenderUsername(cleared, "wxid_unloaded_exact_999");
    const normalized = normalizeMessageFilters(manual, "Asia/Shanghai");
    expect(normalized).toEqual({
      ok: true,
      filters: {
        q: "工单异常",
        sender_username: "wxid_unloaded_exact_999",
        base_type: 1,
        start_time: "2026-12-06T09:00:00+08:00",
        end_time: "2026-12-06T18:00:00+08:00",
      },
    });
  });

  it("supports keyboard navigation and exact-match index lookup for sender candidates", () => {
    const suggestions = [
      { username: "wxid_alice", displayName: "Alice" },
      { username: "wxid_bob", displayName: "Bob" },
      { username: "wxid_charlie", displayName: "Charlie" },
    ];

    expect(findSenderSuggestionIndex(suggestions, "wxid_bob")).toBe(1);
    expect(findSenderSuggestionIndex(suggestions, " wxid_alice ")).toBe(0);
    expect(findSenderSuggestionIndex(suggestions, "wxid_manual")).toBe(-1);
    expect(findSenderSuggestionIndex(suggestions, "")).toBe(-1);

    expect(nextSenderSuggestionIndex(-1, 3, "ArrowDown")).toBe(0);
    expect(nextSenderSuggestionIndex(0, 3, "ArrowDown")).toBe(1);
    expect(nextSenderSuggestionIndex(2, 3, "ArrowDown")).toBe(0);
    expect(nextSenderSuggestionIndex(-1, 3, "ArrowUp")).toBe(2);
    expect(nextSenderSuggestionIndex(0, 3, "ArrowUp")).toBe(2);
    expect(nextSenderSuggestionIndex(1, 3, "Home")).toBe(0);
    expect(nextSenderSuggestionIndex(0, 3, "End")).toBe(2);
    expect(nextSenderSuggestionIndex(1, 3, "Enter")).toBeNull();
    expect(nextSenderSuggestionIndex(0, 0, "ArrowDown")).toBeNull();
  });
});
