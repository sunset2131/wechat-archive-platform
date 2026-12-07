import { describe, expect, it } from "vitest";
import {
  buildChatRows,
  canRequestOlder,
  classifyMessage,
  computeRestoredScrollTop,
  describeQuotePreview,
  filterLoadedMessages,
  isSystemMessage,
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

describe("quote reply classification and previews", () => {
  const opaqueToken =
    "QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVowMTIzNDU2Nzg5Ky8=";

  it("prefers the structured appmsg type over the broad 链接/文件 label", () => {
    const classified = classifyMessage(
      message(20, "2026-12-06T10:00:00Z", `归档说明\n  ↳ 回复 张三: ${opaqueToken}`, {
        msg_type: "链接/文件",
        content_json: {
          appmsg_type: 57,
          title: "归档说明",
          quote: { display_name: "张三", content: "正常引用正文" },
        },
      }),
    );

    expect(classified).toMatchObject({
      kind: "quote",
      tag: "引用回复",
      body: "归档说明",
      quote: {
        displayName: "张三",
        preview: "正常引用正文",
        isPlaceholder: false,
      },
    });
  });

  it("uses a neutral placeholder for media or encoded quote payloads", () => {
    const classified = classifyMessage(
      message(21, "2026-12-06T10:00:00Z", "收到", {
        msg_type: "链接/文件",
        content_json: {
          appmsg_type: 57,
          title: "收到",
          quote: { display_name: "李四", content: opaqueToken },
        },
      }),
    );

    expect(classified.quote).toEqual({
      displayName: "李四",
      preview: "媒体或编码内容未展开",
      isPlaceholder: true,
    });
    expect(JSON.stringify(classified)).not.toContain(opaqueToken);
  });

  it("falls back conservatively to the legacy ↳ reply marker", () => {
    const classified = classifyMessage(
      message(
        22,
        "2026-12-06T10:00:00Z",
        "旧消息回复\n  ↳ 回复 王五: 这里是一段正常引用",
        { msg_type: "链接/文件", content_json: {} },
      ),
    );

    expect(classified).toMatchObject({
      kind: "quote",
      body: "旧消息回复",
      quote: {
        displayName: "王五",
        preview: "这里是一段正常引用",
        isPlaceholder: false,
      },
    });

    expect(
      classifyMessage(
        message(
          221,
          "2026-12-06T10:00:00Z",
          "旧消息回复\n  ↳ 回复 王五: 这里是一段正常引用",
          { msg_type: "引用回复", content_json: {} },
        ),
      ),
    ).toMatchObject({ kind: "quote", body: "旧消息回复" });
  });

  it("treats a legacy appmsg_type of 0 as a missing subtype, not a share", () => {
    // Historical shape: the old parser stored appmsg_type=0 when the appmsg XML
    // had no <type>, but the old CLI still rendered the local_type 57 ↳ line.
    const classified = classifyMessage(
      message(
        223,
        "2026-12-06T10:00:00Z",
        "归档说明\n  ↳ 回复 张三: 历史引用正文",
        {
          msg_type: "链接/文件",
          content_json: {
            appmsg_type: 0,
            title: "归档说明",
            quote: { display_name: "张三", content: "历史引用正文" },
          },
        },
      ),
    );

    expect(classified).toMatchObject({
      kind: "quote",
      tag: "引用回复",
      body: "归档说明",
      quote: {
        displayName: "张三",
        preview: "历史引用正文",
        isPlaceholder: false,
      },
    });

    // The legacy ↳ line alone still proves the quote on the same 链接/文件 row.
    expect(
      classifyMessage(
        message(224, "2026-12-06T10:00:00Z", "归档说明\n  ↳ 回复 张三: 历史引用正文", {
          msg_type: "链接/文件",
          content_json: { appmsg_type: 0, title: "归档说明" },
        }),
      ),
    ).toMatchObject({ kind: "quote", body: "归档说明" });

    // Ordinary text keeps the plain-text rule even with the legacy 0 subtype.
    const plain = "讨论\n  ↳ 回复 张三: 只是正文";
    expect(
      classifyMessage(
        message(225, "2026-12-06T10:00:00Z", plain, {
          msg_type: "文本",
          content_json: { appmsg_type: 0 },
        }),
      ),
    ).toEqual({ kind: "text", tag: null, body: plain });
  });

  it("does not treat a plain text message with a legacy marker as a quote", () => {
    const text = "讨论\n  ↳ 回复 张三: 只是正文";
    expect(
      classifyMessage(message(222, "2026-12-06T10:00:00Z", text, { msg_type: "文本", content_json: {} })),
    ).toEqual({ kind: "text", tag: null, body: text });
  });

  it("hides encoded legacy previews without hiding readable long text or URLs", () => {
    const encodedLegacy = classifyMessage(
      message(23, "2026-12-06T10:00:00Z", `旧消息回复\n  ↳ 回复 王五: ${opaqueToken}`, {
        msg_type: "链接/文件",
        content_json: {},
      }),
    );
    expect(encodedLegacy.quote).toMatchObject({
      preview: "媒体或编码内容未展开",
      isPlaceholder: true,
    });

    const readable = "这是一段很长的正常引用，包含空格、中文和标点，应该完整保留，不能被当作编码内容。";
    const longText = classifyMessage(
      message(24, "2026-12-06T10:00:00Z", `回复\n  ↳ 回复 王五: ${readable}`, {
        msg_type: "链接/文件",
        content_json: {},
      }),
    );
    expect(longText.quote).toEqual({
      displayName: "王五",
      preview: readable,
      isPlaceholder: false,
    });

    const url = `https://example.com/archive/${"a".repeat(80)}?from=quote`;
    expect(describeQuotePreview(url)).toEqual({ preview: url, isPlaceholder: false });
  });

  it("does not hide normal prose with punctuation or short identifiers", () => {
    expect(describeQuotePreview("条件 1 < 2 且 3 > 2，顺序没有问题")).toEqual({
      preview: "条件 1 < 2 且 3 > 2，顺序没有问题",
      isPlaceholder: false,
    });
    expect(describeQuotePreview("订单号 AB-1234567890")).toEqual({
      preview: "订单号 AB-1234567890",
      isPlaceholder: false,
    });
    expect(describeQuotePreview("[1, 2, 3]")).toEqual({
      preview: "[1, 2, 3]",
      isPlaceholder: false,
    });
    const longIdentifier = "SyntheticLongIdentifierWithNumbers1234567890ABCDEF";
    expect(describeQuotePreview(longIdentifier)).toEqual({
      preview: longIdentifier,
      isPlaceholder: false,
    });
    expect(describeQuotePreview("")).toEqual({
      preview: "引用内容不可用",
      isPlaceholder: true,
    });
  });

  it("keeps structural files and links out of the quote path", () => {
    expect(
      classifyMessage(
        message(25, "2026-12-06T10:00:00Z", "[文件] report.pdf", {
          msg_type: "链接/文件",
          content_json: { appmsg_type: 6, title: "report.pdf", filename: "report.pdf" },
        }),
      ),
    ).toMatchObject({ kind: "file", tag: "文件", body: "report.pdf" });
    expect(
      classifyMessage(
        message(26, "2026-12-06T10:00:00Z", "[链接] 季度回顾", {
          msg_type: "链接/文件",
          content_json: { appmsg_type: 5, title: "季度回顾", url: "https://example.com/" },
        }),
      ),
    ).toMatchObject({ kind: "link", tag: "分享链接", body: "季度回顾" });
    expect(
      classifyMessage(
        message(27, "2026-12-06T10:00:00Z", "a".repeat(120), {
          msg_type: "文本",
          content_json: {},
        }),
      ),
    ).toMatchObject({ kind: "text", tag: null, body: "a".repeat(120) });
  });

  it("keeps explicit file and link subtypes when quote data is also present", () => {
    const quote = { display_name: "张三", content: "正常引用正文" };
    const file = classifyMessage(
      message(
        251,
        "2026-12-06T10:00:00Z",
        "[文件] report.pdf\n  ↳ 回复 张三: 正常引用正文",
        {
          msg_type: "链接/文件",
          content_json: { appmsg_type: 6, title: "report.pdf", quote },
        },
      ),
    );
    expect(file).toMatchObject({ kind: "file", tag: "文件" });
    expect(file.quote).toBeUndefined();

    const link = classifyMessage(
      message(
        252,
        "2026-12-06T10:00:00Z",
        "[链接] 季度回顾\n  ↳ 回复 张三: 正常引用正文",
        {
          msg_type: "链接/文件",
          content_json: { appmsg_type: 5, title: "季度回顾", quote },
        },
      ),
    );
    expect(link).toMatchObject({ kind: "link", tag: "分享链接" });
    expect(link.quote).toBeUndefined();
  });

  it("recognizes legacy prefixed base64 JSON quote payloads only in the narrow shape", () => {
    const encoded = btoa(JSON.stringify({ content: "x".repeat(120), sender: "wxid_example" }));
    const truncated = `${encoded.slice(0, 120)}...`;

    expect(describeQuotePreview(`wxid_example: ${encoded}`)).toEqual({
      preview: "媒体或编码内容未展开",
      isPlaceholder: true,
    });
    expect(describeQuotePreview(`wxid_example: ${truncated}`)).toEqual({
      preview: "媒体或编码内容未展开",
      isPlaceholder: true,
    });

    const readable = "wxid_example: 这是聊天";
    expect(describeQuotePreview(readable)).toEqual({ preview: readable, isPlaceholder: false });
    const url = `wxid_example: https://example.com/${"a".repeat(80)}`;
    expect(describeQuotePreview(url)).toEqual({ preview: url, isPlaceholder: false });
    const identifier = "wxid_example: SyntheticLongIdentifierWithNumbers1234567890ABCDEF";
    expect(describeQuotePreview(identifier)).toEqual({
      preview: identifier,
      isPlaceholder: false,
    });
    const nonJsonToken = `wxid_example: ${opaqueToken}`;
    expect(describeQuotePreview(nonJsonToken)).toEqual({
      preview: nonJsonToken,
      isPlaceholder: false,
    });
  });

  it("hides prefixed encoded payloads in structured and legacy quote previews", () => {
    const encoded = btoa(JSON.stringify({ content: "x".repeat(120) }));
    const structured = classifyMessage(
      message(253, "2026-12-06T10:00:00Z", "收到", {
        msg_type: "链接/文件",
        content_json: {
          appmsg_type: 57,
          title: "收到",
          quote: { display_name: "李四", content: `wxid_example: ${encoded}` },
        },
      }),
    );
    expect(structured.quote).toMatchObject({
      preview: "媒体或编码内容未展开",
      isPlaceholder: true,
    });
    expect(JSON.stringify(structured)).not.toContain(encoded);

    const truncated = `${encoded.slice(0, 120)}...`;
    const legacy = classifyMessage(
      message(
        254,
        "2026-12-06T10:00:00Z",
        `旧消息回复\n  ↳ 回复 王五: wxid_example: ${truncated}`,
        { msg_type: "链接/文件", content_json: {} },
      ),
    );
    expect(legacy.quote).toMatchObject({
      preview: "媒体或编码内容未展开",
      isPlaceholder: true,
    });
    expect(JSON.stringify(legacy)).not.toContain(truncated);
  });

  it("marks the backend placeholder as a placeholder without rewriting it", () => {
    expect(describeQuotePreview("[引用内容不可预览]")).toEqual({
      preview: "[引用内容不可预览]",
      isPlaceholder: true,
    });
  });

  it("lets a trusted structured 57 quote win over system-like body markers", () => {
    const markers = ["[系统] 引用正文", "[撤回] 引用正文", "[图片] 引用正文"];
    for (const [index, text] of markers.entries()) {
      const msg = message(255 + index, "2026-12-06T10:00:00Z", text, {
        msg_type: "文本",
        content_json: {
          appmsg_type: 57,
          title: "引用标题",
          quote: { display_name: "张三", content: "正常引用正文" },
        },
      });
      expect(classifyMessage(msg)).toMatchObject({
        kind: "quote",
        tag: "引用回复",
        body: "引用标题",
      });
      expect(isSystemMessage(msg)).toBe(false);
    }
  });

  it("keeps true system and recalled messages unchanged", () => {
    const system = message(258, "2026-12-06T10:00:00Z", "[系统] 会话已开启", {
      msg_type: "系统",
    });
    expect(classifyMessage(system)).toMatchObject({ kind: "system", tag: "系统" });
    expect(isSystemMessage(system)).toBe(true);

    const markerSystem = message(259, "2026-12-06T10:00:00Z", "[系统] 记录", {
      msg_type: "文本",
      content_json: {},
    });
    expect(classifyMessage(markerSystem)).toMatchObject({ kind: "system", tag: "系统" });
    expect(isSystemMessage(markerSystem)).toBe(true);

    const recalled = message(260, "2026-12-06T10:00:00Z", "[撤回] Alice 撤回了一条消息", {
      msg_type: "文本",
    });
    expect(classifyMessage(recalled)).toMatchObject({ kind: "recalled", tag: "撤回" });
    expect(isSystemMessage(recalled)).toBe(true);
  });
});
