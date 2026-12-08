import { describe, expect, it } from "vitest";
import { createSSRApp, h } from "vue";
import { renderToString } from "@vue/server-renderer";
import MessageFilterForm from "./components/MessageFilterForm.vue";
import {
  createEmptyFilterDraft,
  isImeComposingKeyEvent,
  resolveSenderMenuKeyAction,
  type MessageFilterDraft,
  type SenderSuggestion,
} from "./messageFilters";

async function renderFilterForm(options: {
  modelValue?: MessageFilterDraft;
  senderSuggestions?: SenderSuggestion[];
  timezone?: string;
  idPrefix?: string;
}): Promise<string> {
  const app = createSSRApp({
    render: () =>
      h(MessageFilterForm, {
        modelValue: options.modelValue ?? createEmptyFilterDraft(),
        senderSuggestions: options.senderSuggestions,
        timezone: options.timezone ?? "Asia/Shanghai",
        idPrefix: options.idPrefix ?? "test-filter",
      }),
  });
  return renderToString(app);
}

describe("MessageFilterForm sender candidate entry", () => {
  it("omits empty candidate controls when no sender suggestions are provided (e.g. shared export modal)", async () => {
    const html = await renderFilterForm({
      modelValue: {
        ...createEmptyFilterDraft(),
        q: "发票",
      },
      idPrefix: "export-modal-filter",
    });

    expect(html).toContain('id="export-modal-filter-sender"');
    expect(html).not.toContain('aria-haspopup="listbox"');
    expect(html).not.toContain('role="combobox"');
    expect(html).not.toContain("aria-controls=");
    expect(html).not.toContain("<datalist");
    expect(html).not.toContain("候选仅来自当前会话已加载消息");
  });

  it("renders explicit trigger, single clear control, single scope hint, and omits dangling aria-controls when collapsed", async () => {
    const html = await renderFilterForm({
      modelValue: {
        q: "工单",
        content_regex: "(告警|工单)[[:digit:]]+",
        sender_username: "wxid_alice",
        base_type: "1",
        start_time: "2026-12-06T09:00",
        end_time: "2026-12-06T18:00",
      },
      senderSuggestions: [
        { username: "wxid_alice", displayName: "Alice" },
        { username: "wxid_bob", displayName: "Bob" },
      ],
      idPrefix: "chat-archive-filter",
    });

    expect(html).toContain('id="chat-archive-filter-sender"');
    expect(html).toContain('id="chat-archive-filter-content-regex"');
    expect(html).toContain('value="(告警|工单)[[:digit:]]+"');
    expect(html).toContain('aria-label="清除正则筛选条件"');
    expect(html).toContain('value="wxid_alice"');
    expect(html).toContain('role="combobox"');
    expect(html).toContain('aria-expanded="false"');
    expect(html).not.toContain("aria-controls=");
    expect(html).toContain('aria-haspopup="listbox"');
    expect(html).toContain('aria-label="选择已加载发送者候选（2 位）"');
    expect(html).toContain('aria-label="清除发送者条件"');
    expect(html.match(/候选仅来自当前会话已加载消息/g)).toHaveLength(1);
    expect(html).not.toContain("当前为手动输入");
    expect(html).not.toContain("<datalist");
    expect(html).toContain('value="工单"');
  });

  it("renders live validation alert for >512 chars or NUL in content_regex while accepting PostgreSQL syntax", async () => {
    const validPgHtml = await renderFilterForm({
      modelValue: {
        ...createEmptyFilterDraft(),
        content_regex: "\\m[[:digit:]]+\\M",
      },
      idPrefix: "pg-filter",
    });
    expect(validPgHtml).toContain('id="pg-filter-content-regex"');
    expect(validPgHtml).not.toContain('aria-invalid="true"');
    expect(validPgHtml).not.toContain('role="alert"');

    const overLimitHtml = await renderFilterForm({
      modelValue: {
        ...createEmptyFilterDraft(),
        content_regex: "a".repeat(513),
      },
      idPrefix: "over-filter",
    });
    expect(overLimitHtml).toContain('aria-invalid="true"');
    expect(overLimitHtml).toContain('role="alert"');
    expect(overLimitHtml).toContain("513 / 512");

    // Non-BMP emoji boundary: 512 code points (1024 UTF-16 units) is valid and has no HTML maxlength truncation
    const emoji512Html = await renderFilterForm({
      modelValue: {
        ...createEmptyFilterDraft(),
        content_regex: "😀".repeat(512),
      },
      idPrefix: "emoji-512",
    });
    expect(emoji512Html).toContain("512 / 512");
    expect(emoji512Html).not.toContain("1024 / 512");
    expect(emoji512Html).not.toContain('aria-invalid="true"');
    expect(emoji512Html).not.toContain('role="alert"');
    expect(emoji512Html).not.toMatch(/maxlength=/i);

    const emoji513Html = await renderFilterForm({
      modelValue: {
        ...createEmptyFilterDraft(),
        content_regex: "😀".repeat(513),
      },
      idPrefix: "emoji-513",
    });
    expect(emoji513Html).toContain("513 / 512");
    expect(emoji513Html).not.toContain("1026");
    expect(emoji513Html).toContain('aria-invalid="true"');
    expect(emoji513Html).toContain('role="alert"');
    expect(emoji513Html).toContain("当前 513 个");
  });

  it("skips IME composition key events so Enter and Arrow keys do not hijack or overwrite the sender draft", () => {
    expect(isImeComposingKeyEvent({ key: "Enter", isComposing: true })).toBe(true);
    expect(isImeComposingKeyEvent({ key: "ArrowDown", isComposing: false }, true)).toBe(true);
    expect(isImeComposingKeyEvent({ key: "Process", isComposing: false })).toBe(true);
    expect(isImeComposingKeyEvent({ key: "Enter", isComposing: false, keyCode: 229 })).toBe(true);
    expect(isImeComposingKeyEvent({ key: "Enter", isComposing: false, keyCode: 13 })).toBe(false);

    for (const key of ["Enter", "ArrowDown", "ArrowUp", "Escape", "Tab"]) {
      expect(
        resolveSenderMenuKeyAction({
          source: "input",
          event: { key, altKey: false, isComposing: true },
          open: true,
          total: 3,
          activeIndex: 0,
          matchedIndex: 0,
        }),
      ).toEqual({ type: "noop" });

      expect(
        resolveSenderMenuKeyAction({
          source: "input",
          event: { key, altKey: false, isComposing: false },
          composing: true,
          open: true,
          total: 3,
          activeIndex: 0,
          matchedIndex: 0,
        }),
      ).toEqual({ type: "noop" });
    }

    // Safari post-compositionend Enter with keyCode 229 must not select active candidate
    expect(
      resolveSenderMenuKeyAction({
        source: "input",
        event: { key: "Enter", altKey: false, isComposing: false, keyCode: 229 },
        open: true,
        total: 3,
        activeIndex: 1,
        matchedIndex: -1,
      }),
    ).toEqual({ type: "noop" });
  });

  it("resolves keyboard navigation, Escape focus restoration, and deferred Tab close on listbox", () => {
    expect(
      resolveSenderMenuKeyAction({
        source: "input",
        event: { key: "Enter", altKey: false, isComposing: false },
        open: true,
        total: 2,
        activeIndex: 1,
        matchedIndex: 0,
      }),
    ).toEqual({ type: "select", index: 1 });

    expect(
      resolveSenderMenuKeyAction({
        source: "input",
        event: { key: "Escape", altKey: false, isComposing: false },
        open: true,
        total: 2,
        activeIndex: 0,
        matchedIndex: 0,
      }),
    ).toEqual({
      type: "close",
      restoreFocus: true,
      focusTarget: "input",
      stopPropagation: true,
    });

    expect(
      resolveSenderMenuKeyAction({
        source: "trigger",
        event: { key: "ArrowDown", altKey: false, isComposing: false },
        open: false,
        total: 2,
        activeIndex: -1,
        matchedIndex: 0,
      }),
    ).toEqual({ type: "open", opener: "trigger", focusListbox: true });

    expect(
      resolveSenderMenuKeyAction({
        source: "listbox",
        event: { key: "Escape", altKey: false, isComposing: false },
        open: true,
        total: 2,
        activeIndex: 0,
        matchedIndex: 0,
      }),
    ).toEqual({ type: "close", restoreFocus: true, stopPropagation: true });

    // Tab from focused listbox must defer unmount so browser Tab order does not jump to page start
    expect(
      resolveSenderMenuKeyAction({
        source: "listbox",
        event: { key: "Tab", altKey: false, isComposing: false },
        open: true,
        total: 2,
        activeIndex: 0,
        matchedIndex: 0,
      }),
    ).toEqual({ type: "close", restoreFocus: false, defer: true });
  });
});
