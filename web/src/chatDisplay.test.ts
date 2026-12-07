import { describe, expect, it } from "vitest";
import { createSSRApp, h } from "vue";
import { renderToString } from "@vue/server-renderer";
import ChatMessageBody from "./components/ChatMessageBody.vue";
import { classifyMessage, type ClassifiedMessage } from "./chat";
import type { Message } from "./types";

function message(overrides: Partial<Message> = {}): Message {
  return {
    id: 1,
    server_id: null,
    create_time: "2026-12-06T10:00:00Z",
    sender_username: "sender",
    sender_display_name: "Sender",
    is_self: false,
    msg_type: "文本",
    content_text: "hello",
    content_json: {},
    ...overrides,
  };
}

async function renderBody(classified: ClassifiedMessage, isSelf = false): Promise<string> {
  const app = createSSRApp({
    render: () => h(ChatMessageBody, { classified, isSelf }),
  });
  return renderToString(app);
}

describe("chat message body display", () => {
  it("keeps long unbroken text and URLs inside wrapping, shrinkable containers", async () => {
    const longUrl = `https://example.com/${"a".repeat(140)}/archive`;
    const html = await renderBody(classifyMessage(message({ content_text: longUrl })));

    expect(html).toContain(longUrl);
    expect(html).toContain("min-w-0");
    expect(html).toContain("[overflow-wrap:anywhere]");
    expect(html).toContain("break-words");
  });

  it("renders a structured quote preview with its display name", async () => {
    const html = await renderBody(
      classifyMessage(
        message({
          msg_type: "链接/文件",
          content_text: "收到\n  ↳ 回复 张三: 正常引用正文",
          content_json: {
            appmsg_type: 57,
            title: "收到",
            quote: { display_name: "张三", content: "正常引用正文" },
          },
        }),
      ),
    );

    expect(html).toContain("收到");
    expect(html).toContain("张三");
    expect(html).toContain("正常引用正文");
    expect(html).toContain("bg-surface-container");
    expect(html).not.toContain("文件夹");
  });

  it("renders the neutral placeholder without leaking an encoded payload", async () => {
    const opaqueToken =
      "QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVowMTIzNDU2Nzg5Ky8=";
    const html = await renderBody(
      classifyMessage(
        message({
          msg_type: "链接/文件",
          content_text: "已收到",
          content_json: {
            appmsg_type: 57,
            title: "已收到",
            quote: { display_name: "李四", content: opaqueToken },
          },
        }),
      ),
    );

    expect(html).toContain("媒体或编码内容未展开");
    expect(html).not.toContain(opaqueToken);
  });

  it("renders the neutral placeholder for legacy prefixed encoded quotes", async () => {
    const encoded = btoa(JSON.stringify({ content: "x".repeat(120) }));
    const truncated = `${encoded.slice(0, 120)}...`;
    const html = await renderBody(
      classifyMessage(
        message({
          msg_type: "链接/文件",
          content_text: `旧消息回复\n  ↳ 回复 王五: wxid_example: ${truncated}`,
          content_json: {},
        }),
      ),
    );

    expect(html).toContain("媒体或编码内容未展开");
    expect(html).not.toContain(truncated);
  });
});
