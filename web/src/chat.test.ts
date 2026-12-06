import { describe, expect, it } from "vitest";
import {
  buildChatRows,
  canRequestOlder,
  classifyMessage,
  computeRestoredScrollTop,
  filterLoadedMessages,
  mergeMessages,
  selectAnchorMessage,
  senderAvatarClass,
} from "./chat";
import type { Message } from "./types";

function message(
  id: number,
  createTime: string,
  text = `m${id}`,
  overrides: Partial<Message> = {},
): Message {
  return {
    id,
    server_id: null,
    create_time: createTime,
    sender_username: "sender",
    sender_display_name: "Sender",
    is_self: false,
    msg_type: "文本",
    content_text: text,
    content_json: {},
    ...overrides,
  };
}

describe("chat rows", () => {
  it("orders same-second messages by id and keeps stable composite keys", () => {
    const same = "2026-12-06T10:42:17Z";
    const rows = buildChatRows(
      mergeMessages(
        [],
        [message(3, same, "third"), message(1, same, "first"), message(2, same, "second")],
      ),
      "Asia/Shanghai",
    );
    const messageRows = rows.filter((row) => row.kind === "message");
    expect(messageRows.map((row) => row.key)).toEqual([
      "message:1",
      "message:2",
      "message:3",
    ]);
    expect(rows.filter((row) => row.kind === "date")).toHaveLength(1);
    expect(rows[0]).toMatchObject({ kind: "status", key: "status" });
  });

  it("groups consecutive messages from the same sender within 5 minutes", () => {
    const rows = buildChatRows(
      [
        message(1, "2026-12-06T10:00:00Z", "hi"),
        message(2, "2026-12-06T10:03:00Z", "follow up"),
        message(3, "2026-12-06T10:12:00Z", "after gap"),
        message(4, "2026-12-06T10:13:00Z", "other sender", { sender_username: "bob" }),
      ],
      "UTC",
    );
    const msgRows = rows.filter((row) => row.kind === "message");
    expect(msgRows.map((r) => (r.kind === "message" ? r.grouped : false))).toEqual([
      false,
      true,
      false,
      false,
    ]);
  });

  it("creates date separators at midnight in the channel timezone", () => {
    const rows = buildChatRows(
      [
        message(1, "2026-12-05T15:59:59Z"),
        message(2, "2026-12-05T16:00:00Z"),
        message(3, "2026-12-05T16:00:00Z"),
      ],
      "Asia/Shanghai",
    );
    const dates = rows.filter((row) => row.kind === "date");
    expect(dates.map((row) => (row as { day: string }).day)).toEqual([
      "2026-12-05",
      "2026-12-06",
    ]);
    expect(dates[1]).toMatchObject({ label: "2026年12月6日 星期日" });
  });

  it("deduplicates overlapping pages and keeps chronological order", () => {
    const existing = [message(2, "2026-12-06T10:00:00Z"), message(3, "2026-12-06T10:00:01Z")];
    const older = [message(1, "2026-12-06T09:59:59Z"), message(2, "2026-12-06T10:00:00Z")];
    const merged = mergeMessages(existing, older);
    expect(merged.map((item) => item.id)).toEqual([1, 2, 3]);
    expect(mergeMessages(merged, older)).toHaveLength(3);
  });

  it("preserves server timestamp order for messages within the same millisecond", () => {
    const later = message(1, "2026-12-06T10:00:00.000002Z");
    const earlier = message(2, "2026-12-06T18:00:00.000001+08:00");
    expect(mergeMessages([later], [earlier]).map((item) => item.id)).toEqual([2, 1]);
  });

  it("uses the same row keys when an older page is prepended", () => {
    const before = buildChatRows([message(2, "2026-12-06T10:00:02Z")], "UTC");
    const after = buildChatRows(
      [message(1, "2026-12-06T10:00:01Z"), message(2, "2026-12-06T10:00:02Z")],
      "UTC",
    );
    const beforeKeys = before.map((row) => row.key);
    const afterKeys = after.map((row) => row.key);
    expect(beforeKeys.filter((key) => key === "message:2")).toHaveLength(1);
    expect(afterKeys.filter((key) => key === "message:2")).toHaveLength(1);
    expect(afterKeys).toContain("message:1");
  });
});

describe("message classification and filtering", () => {
  it("classifies media, system, and recalled messages cleanly", () => {
    expect(classifyMessage(message(1, "2026-12-06T10:00:00Z", "[图片] photo.jpg", { msg_type: "图片" }))).toMatchObject({
      kind: "image",
      tag: "图片",
      body: "photo.jpg",
    });
    expect(classifyMessage(message(2, "2026-12-06T10:00:00Z", "[撤回] Alice 撤回了一条消息"))).toMatchObject({
      kind: "recalled",
      tag: "撤回",
    });
    expect(classifyMessage(message(3, "2026-12-06T10:00:00Z", "普通文本"))).toMatchObject({
      kind: "text",
      tag: null,
      body: "普通文本",
    });
  });

  it("filters loaded messages by sender, content, or media status case-insensitively", () => {
    const list = [
      message(1, "2026-12-06T10:00:00Z", "PostgreSQL migration", { sender_display_name: "Alice" }),
      message(2, "2026-12-06T10:01:00Z", "午饭吃什么", { sender_display_name: "Bob" }),
      message(3, "2026-12-06T10:02:00Z", "[图片]", {
        msg_type: "图片",
        media: [{ id: 1, status: "needs_ffmpeg", url: null }],
      }),
    ];
    expect(filterLoadedMessages(list, "postgres").map((m) => m.id)).toEqual([1]);
    expect(filterLoadedMessages(list, "bob").map((m) => m.id)).toEqual([2]);
    expect(filterLoadedMessages(list, "ffmpeg").map((m) => m.id)).toEqual([3]);
    expect(filterLoadedMessages(list, "   ")).toHaveLength(3);
  });

  it("produces deterministic avatar classes", () => {
    expect(senderAvatarClass("wxid_alpha")).toBe(senderAvatarClass("wxid_alpha"));
  });
});

describe("history loading gate", () => {
  const base = {
    ready: true,
    loadingMore: false,
    hasMore: true,
    historyError: "",
    messageCount: 50,
  };

  it("requires a settled first page, a cursor and no in-flight request", () => {
    expect(canRequestOlder(base)).toBe(true);
    expect(canRequestOlder({ ...base, ready: false })).toBe(false);
    expect(canRequestOlder({ ...base, loadingMore: true })).toBe(false);
    expect(canRequestOlder({ ...base, hasMore: false })).toBe(false);
    expect(canRequestOlder({ ...base, historyError: "boom" })).toBe(false);
    expect(canRequestOlder({ ...base, messageCount: 0 })).toBe(false);
  });
});

describe("prepend scroll anchor", () => {
  it("anchors to the first visible message and preserves viewport offset after same-day prepend", () => {
    // User scrolled to top (scrollTop = 0): status header (44px) + padding (12px) + date (46px) => first message starts at 102px
    const anchor = selectAnchorMessage(
      [
        { messageId: 51, start: 102, end: 186 },
        { messageId: 52, start: 186, end: 270 },
      ],
      0,
    );
    expect(anchor).toEqual({ messageId: 51, offsetFromViewportTop: 102 });

    // After prepending 50 older messages on the same day, message 51 shifts down to start = 3602px
    const restored = computeRestoredScrollTop(3602, anchor!.offsetFromViewportTop);
    expect(restored).toBe(3500);
  });

  it("skips messages scrolled above the viewport and picks the first intersecting message", () => {
    const anchor = selectAnchorMessage(
      [
        { messageId: 51, start: 102, end: 186 },
        { messageId: 52, start: 186, end: 270 },
        { messageId: 53, start: 270, end: 354 },
      ],
      200,
    );
    expect(anchor).toEqual({ messageId: 52, offsetFromViewportTop: -14 });
    // After prepending 3000px of older messages, message 52 shifts to 3186px -> restored scrollTop = 3200px
    expect(computeRestoredScrollTop(3186, anchor!.offsetFromViewportTop)).toBe(3200);
  });
});
