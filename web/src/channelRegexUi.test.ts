import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia } from "pinia";
import { createMemoryHistory, createRouter } from "vue-router";
import {
  createRenderer,
  createSSRApp,
  h,
  nextTick,
  reactive,
  ssrContextKey,
  type Component,
  type ComponentInternalInstance,
} from "vue";
import { renderToString } from "@vue/server-renderer";
import ChatReader from "./components/ChatReader.vue";
import ChannelAccessPanel from "./components/ChannelAccessPanel.vue";
import ChannelExportModal from "./components/ChannelExportModal.vue";
import ChannelEditorView from "./views/ChannelEditorView.vue";
import { createEmptyFilterDraft } from "./messageFilters";
import type { Channel, ChannelSourceItem, Message, MessagePage } from "./types";

interface Deferred<T> {
  promise: Promise<T>;
  resolve: (value: T) => void;
  reject: (reason?: unknown) => void;
}

function createDeferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function blobResponse(content: string, filename = "export.csv"): Response {
  return new Response(content, {
    status: 200,
    headers: {
      "Content-Type": "text/csv; charset=utf-8",
      "Content-Disposition": `attachment; filename="${filename}"`,
    },
  });
}

async function flushMicrotasks(rounds = 8): Promise<void> {
  for (let i = 0; i < rounds; i += 1) {
    await nextTick();
    await Promise.resolve();
  }
}

interface HeadlessContainer {
  children: unknown[];
}

const headlessRenderer = createRenderer<unknown, HeadlessContainer>({
  patchProp() {},
  insert(child, parent) {
    parent.children.push(child);
  },
  remove() {},
  createElement(type) {
    return { type, children: [] };
  },
  createText(text) {
    return { text };
  },
  createComment(text) {
    return { comment: text };
  },
  setText() {},
  setElementText() {},
  parentNode() {
    return null;
  },
  nextSibling() {
    return null;
  },
});

function createFakeScroller() {
  const scroller = {
    scrollTop: 0,
    scrollHeight: 1600,
    clientHeight: 400,
    getBoundingClientRect: () => ({
      top: 0,
      bottom: 400,
      left: 0,
      right: 320,
      width: 320,
      height: 400,
    }),
    querySelector: () => null,
    querySelectorAll: () => [],
    scrollTo(opts?: ScrollToOptions | number, y?: number) {
      if (typeof opts === "number") {
        scroller.scrollTop = y ?? opts;
      } else if (opts && typeof opts.top === "number") {
        scroller.scrollTop = opts.top;
      }
    },
  };
  return scroller as unknown as HTMLElement;
}

async function mountSetupComponent<TState extends Record<string, unknown>>(
  component: Component,
  propsFactory: () => Record<string, unknown>,
  initialRoute = "/",
): Promise<{
  instance: ComponentInternalInstance;
  state: TState;
  renderHtml: () => string;
  unmount: () => void;
}> {
  const router = makeTestRouter();
  await router.push(initialRoute);
  await router.isReady();

  const ssrRender = (component as { ssrRender?: (...args: unknown[]) => void }).ssrRender;
  const wrapped = {
    ...(component as Record<string, unknown>),
    render() {
      return null;
    },
  };

  let captured: ComponentInternalInstance | null = null;
  const app = headlessRenderer.createApp({
    render: () => {
      const vnode = h(wrapped, propsFactory());
      return vnode;
    },
    mounted() {
      const subTree = (this.$ as ComponentInternalInstance).subTree;
      captured = subTree.component ?? null;
    },
  });
  app.provide(ssrContextKey, { modules: new Set() });
  app.use(createPinia());
  app.use(router);
  app.mount({ children: [] });
  await flushMicrotasks();

  if (!captured) {
    throw new Error("Failed to capture mounted component instance");
  }
  const instance = captured as ComponentInternalInstance & {
    setupState: TState;
    proxy: unknown;
    attrs: Record<string, unknown>;
  };

  const renderHtml = () => {
    if (!ssrRender) return "";
    const chunks: string[] = [];
    ssrRender(
      instance.proxy,
      (chunk: unknown) => {
        if (typeof chunk === "string") chunks.push(chunk);
      },
      instance,
      instance.attrs,
      instance.props,
      instance.setupState,
      {},
      {},
    );
    return chunks.join("");
  };

  return {
    instance,
    state: instance.setupState,
    renderHtml,
    unmount: () => app.unmount(),
  };
}

function makeMessage(overrides: Partial<Message> & { id: number }): Message {
  return {
    server_id: `srv-${overrides.id}`,
    create_time: "2026-12-08T01:00:00Z",
    sender_username: `wxid_user_${overrides.id}`,
    sender_display_name: `User ${overrides.id}`,
    is_self: false,
    msg_type: "文本",
    content_text: `Message #${overrides.id}`,
    content_json: {},
    ...overrides,
  };
}

function makeTestRouter() {
  return createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: "/", component: { template: "<div />" } },
      { path: "/channels/:id", component: { template: "<div />" } },
      { path: "/channels/:id/edit", component: { template: "<div />" } },
    ],
  });
}

function makeChannel(overrides: Partial<Channel> = {}): Channel {
  return {
    id: 7,
    name: "告警工单通道",
    slug: "alert-ticket",
    description: "告警与工单归档",
    account_id: 1,
    enabled: true,
    interval_minutes: 15,
    window_start: null,
    window_end: null,
    weekdays: [1, 2, 3, 4, 5, 6, 7],
    timezone: "Asia/Shanghai",
    next_run_at: null,
    last_run_at: null,
    last_status: "success",
    last_error: null,
    last_seen: 100,
    last_inserted: 12,
    consecutive_failures: 0,
    api_port: null,
    api_status: "stopped",
    api_error: null,
    share_main_port: true,
    whitelist_version: 2,
    visibility_version: 1,
    source_count: 1,
    api_access: {
      share_main_port: true,
      main_port_ready: true,
      main_port_path: "/api/channel/v1",
      main_port_base: "https://archive.example.test",
      main_port_uses_current_origin: false,
      dedicated_enabled: false,
      dedicated_port: null,
      dedicated_state: "disabled",
      dedicated_base_url: null,
      dedicated_host_is_placeholder: false,
      bind_host: "127.0.0.1",
      loopback_only: false,
      restart_required: false,
      restart_hint: null,
      error: null,
    },
    db_access: {
      role: "wa_channel_7",
      schema_name: "channel_7",
      views: ["v_messages", "v_sources", "v_message_media"],
    },
    ...overrides,
  };
}

const sampleSource: ChannelSourceItem = {
  id: 101,
  conversation_id: 101,
  username: "1988123456@chatroom",
  display_name: "值班告警群",
  kind: "group",
  is_group: true,
  last_message_at: "2026-12-08T01:00:00Z",
  last_message_preview: "[告警] P0 服务异常",
  unread_count: 0,
  archived_count: 36,
};

async function renderWithApp(vnodeFactory: () => ReturnType<typeof h>): Promise<string> {
  const router = makeTestRouter();
  await router.push("/");
  await router.isReady();
  const app = createSSRApp({ render: vnodeFactory });
  app.use(createPinia());
  app.use(router);
  return renderToString(app);
}

describe("channel visibility regex UI integration", () => {
  const pendingTimers = new Set<ReturnType<typeof setTimeout>>();

  beforeEach(() => {
    pendingTimers.clear();
    const trackedSetTimeout = ((...args: Parameters<typeof setTimeout>) => {
      const id = globalThis.setTimeout(
        (...cbArgs: unknown[]) => {
          pendingTimers.delete(id);
          if (typeof args[0] === "function") {
            (args[0] as (...params: unknown[]) => void)(...cbArgs);
          }
        },
        args[1],
        ...args.slice(2),
      );
      pendingTimers.add(id);
      return id;
    }) as typeof setTimeout;
    const trackedClearTimeout = ((id?: ReturnType<typeof setTimeout>) => {
      if (id !== undefined) {
        pendingTimers.delete(id);
        globalThis.clearTimeout(id);
      }
    }) as typeof clearTimeout;

    vi.stubGlobal("window", {
      location: { origin: "https://archive.example.test", pathname: "/channels/7" },
      innerWidth: 1280,
      innerHeight: 800,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
      setTimeout: trackedSetTimeout,
      clearTimeout: trackedClearTimeout,
      requestAnimationFrame: (cb: FrameRequestCallback) => trackedSetTimeout(() => cb(0), 0),
      cancelAnimationFrame: (id: number) =>
        trackedClearTimeout(id as unknown as ReturnType<typeof setTimeout>),
    });
    const fakeAnchor = {
      href: "",
      download: "",
      rel: "",
      style: { display: "" },
      click: vi.fn(),
      remove: vi.fn(),
    };
    vi.stubGlobal("document", {
      cookie: "",
      activeElement: null,
      body: {
        style: { overflow: "" },
        appendChild: vi.fn(),
      },
      createElement: vi.fn(() => fakeAnchor),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(
        () =>
          new Promise<Response>(() => {
            /* keep SSR test deterministic without post-render timers */
          }),
      ),
    );
  });

  afterEach(() => {
    for (const id of pendingTimers) {
      globalThis.clearTimeout(id);
    }
    pendingTimers.clear();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("renders enabled channel visibility rule banner in ChatReader and omits it when disabled or legacy", async () => {
    const activeHtml = await renderWithApp(() =>
      h(ChatReader, {
        channelId: 7,
        conversation: sampleSource,
        timezone: "Asia/Shanghai",
        channelContentRegexEnabled: true,
        channelContentRegex: "(告警|故障).*P[01]",
      }),
    );
    expect(activeHtml).toContain('data-testid="channel-visibility-rule-banner"');
    expect(activeHtml).toContain("已启用通道可见性规则");
    expect(activeHtml).toContain("(告警|故障).*P[01]");
    expect(activeHtml).toContain("/channels/7/edit");

    const disabledHtml = await renderWithApp(() =>
      h(ChatReader, {
        channelId: 7,
        conversation: sampleSource,
        timezone: "Asia/Shanghai",
        channelContentRegexEnabled: false,
        channelContentRegex: "(告警|故障).*P[01]",
      }),
    );
    expect(disabledHtml).not.toContain('data-testid="channel-visibility-rule-banner"');

    // Legacy caller omitting new props altogether
    const legacyHtml = await renderWithApp(() =>
      h(ChatReader, {
        channelId: 7,
        conversation: sampleSource,
        timezone: "Asia/Shanghai",
      }),
    );
    expect(legacyHtml).not.toContain('data-testid="channel-visibility-rule-banner"');
  });

  it("renders active channel rule notice and inherited content_regex filter in ChannelExportModal", async () => {
    const activeChannel = makeChannel({
      content_regex_enabled: true,
      content_regex: "[[:digit:]]{4}-工单",
    });
    const html = await renderWithApp(() =>
      h(ChannelExportModal, {
        open: true,
        channel: activeChannel,
        sources: [sampleSource],
        currentConversation: sampleSource,
        inheritedFilterDraft: {
          ...createEmptyFilterDraft(),
          q: "告警",
          content_regex: "P[01]",
        },
        inheritedFilters: {
          q: "告警",
          content_regex: "P[01]",
        },
        timezone: "Asia/Shanghai",
      }),
    );
    expect(html).toContain('data-testid="export-channel-rule-banner"');
    expect(html).toContain("[[:digit:]]{4}-工单");
    expect(html).toContain('id="export-modal-filter-content-regex"');
    expect(html).toContain('value="P[01]"');
    expect(html).toContain("2");

    // Legacy channel record without content_regex fields omits the active channel rule notice
    const legacyChannel = makeChannel();
    const legacyHtml = await renderWithApp(() =>
      h(ChannelExportModal, {
        open: true,
        channel: legacyChannel,
        sources: [sampleSource],
        currentConversation: sampleSource,
        inheritedFilterDraft: createEmptyFilterDraft(),
        inheritedFilters: {},
        timezone: "Asia/Shanghai",
      }),
    );
    expect(legacyHtml).not.toContain('data-testid="export-channel-rule-banner"');
    expect(legacyHtml).toContain('id="export-modal-filter-content-regex"');
  });

  it("renders active channel visibility rule banner and content_regex API docs in ChannelAccessPanel", async () => {
    const channelWithRule = makeChannel({
      content_regex_enabled: true,
      content_regex: "(告警|对账).*[0-9]+",
    });
    const html = await renderWithApp(() =>
      h(ChannelAccessPanel, {
        channel: channelWithRule,
      }),
    );
    expect(html).toContain('data-testid="access-channel-rule-banner"');
    expect(html).toContain("(告警|对账).*[0-9]+");
    expect(html).toContain("content_regex");
    expect(html).toContain("422");
    expect(html).toContain("504");

    // Legacy channel without rule omits the active channel rule banner while keeping API docs
    const legacyHtml = await renderWithApp(() =>
      h(ChannelAccessPanel, {
        channel: makeChannel(),
      }),
    );
    expect(legacyHtml).not.toContain('data-testid="access-channel-rule-banner"');
    expect(legacyHtml).toContain("content_regex");
  });

  it("counts ChannelEditorView regex length by Unicode code points at the 512/513 emoji boundary without HTML maxlength", async () => {
    const emoji512 = "😀".repeat(512);
    const emoji513 = "😀".repeat(513);

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/api/v1/accounts") {
          return jsonResponse([
            { id: 1, wxid: "wxid_owner", display_name: "主号", source_type: "wechat" },
          ]);
        }
        if (url === "/api/v1/channels/7") {
          return jsonResponse(
            makeChannel({
              content_regex_enabled: true,
              content_regex: emoji512,
            }),
          );
        }
        if (url === "/api/v1/channels/7/sources") {
          return jsonResponse([sampleSource]);
        }
        if (url.startsWith("/api/v1/conversations")) {
          return jsonResponse([sampleSource]);
        }
        return jsonResponse([]);
      }),
    );

    const mounted = await mountSetupComponent<{
      loading: boolean;
      form: { content_regex: string; content_regex_enabled: boolean };
      regexLength: number;
      regexOverLimit: boolean;
      effectiveRegexError: string;
    }>(ChannelEditorView, () => ({}), "/channels/7/edit");

    try {
      await vi.waitFor(() => {
        expect(mounted.state.loading).toBe(false);
      });
      await flushMicrotasks();

      expect(mounted.state.regexLength).toBe(512);
      expect(mounted.state.regexOverLimit).toBe(false);
      expect(mounted.state.effectiveRegexError).toBe("");

      const html512 = mounted.renderHtml();
      expect(html512).toContain('id="ch-content-regex"');
      expect(html512).toContain("所属微信账号");
      expect(html512).toContain("同步联系人");
      expect(html512).toContain("会话白名单");
      expect(html512).toContain("transition-[border-color,box-shadow]");
      expect(html512).not.toMatch(/maxlength=/i);
      expect(html512).toContain("512 / 512");
      expect(html512).not.toContain("1024 / 512");
      expect(html512).not.toContain('id="ch-content-regex-error"');

      // Update to 513 non-BMP emojis -> counter reports 513 (not 1026) and triggers bound error
      mounted.state.form.content_regex = emoji513;
      await flushMicrotasks();

      expect(mounted.state.regexLength).toBe(513);
      expect(mounted.state.regexOverLimit).toBe(true);
      expect(mounted.state.effectiveRegexError).toContain("当前 513 个");
      expect(mounted.state.effectiveRegexError).not.toContain("1026");

      const html513 = mounted.renderHtml();
      expect(html513).toContain("513 / 512");
      expect(html513).not.toContain("1026");
      expect(html513).toContain('id="ch-content-regex-error"');
      expect(html513).toContain("当前 513 个");
    } finally {
      mounted.unmount();
    }
  });

  it("aborts old requests, clears messages/virtualizer/scroll cache, closes lightbox, reloads, and rejects late responses when ChatReader channel rule updates on the same conversation", async () => {
    const requests: Array<{
      url: string;
      signal: AbortSignal | undefined;
      deferred: Deferred<Response>;
    }> = [];

    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const deferred = createDeferred<Response>();
        requests.push({
          url: String(input),
          signal: init?.signal ?? undefined,
          deferred,
        });
        return deferred.promise;
      }),
    );

    const props = reactive<{
      channelId: number;
      conversation: ChannelSourceItem;
      channelContentRegexEnabled: boolean;
      channelContentRegex: string | null;
      channelVisibilityVersion: number | null;
    }>({
      channelId: 7,
      conversation: sampleSource,
      channelContentRegexEnabled: false,
      channelContentRegex: null,
      channelVisibilityVersion: 1,
    });

    const mounted = await mountSetupComponent<{
      messages: Message[];
      senderSuggestions: Array<{ username: string; displayName: string }>;
      scroller: HTMLElement | null;
      virtualizer: {
        measure: () => void;
        scrollToOffset: (offset: number, options?: unknown) => void;
        cancelScroll: () => void;
      };
      lightboxOpen: boolean;
      lightboxActiveKey: string | null;
      lightboxItems: Array<{ key: string }>;
      viewportTop: number;
      hasMore: boolean;
      nextBeforeId: number | null;
      openLightbox: (key: string) => void;
      loadOlder: () => Promise<void>;
    }>(ChatReader, () => ({
      channelId: props.channelId,
      conversation: props.conversation,
      timezone: "Asia/Shanghai",
      channelContentRegexEnabled: props.channelContentRegexEnabled,
      channelContentRegex: props.channelContentRegex,
      channelVisibilityVersion: props.channelVisibilityVersion,
    }));

    try {
      const fakeScroller = createFakeScroller();
      mounted.state.scroller = fakeScroller;

      // 1. Initial load under old rule (disabled, v1) with an image message and has_more=true
      expect(requests).toHaveLength(1);
      const oldImageMsg = makeMessage({
        id: 10,
        sender_username: "wxid_hidden_sender",
        sender_display_name: "Hidden Sender",
        content_text: "旧规则敏感消息",
        media: [
          {
            id: 501,
            kind: "image",
            variant: "original",
            status: "available",
            url: "/api/v1/media/501",
          },
        ],
      });
      requests[0].deferred.resolve(
        jsonResponse({
          messages: [oldImageMsg],
          has_more: true,
          next_before_id: 10,
          next_before_time: oldImageMsg.create_time,
        } satisfies MessagePage),
      );
      await flushMicrotasks(12);
      await new Promise((r) => globalThis.setTimeout(r, 60));
      await flushMicrotasks();

      expect(mounted.state.messages).toHaveLength(1);
      expect(mounted.state.senderSuggestions.map((s) => s.username)).toEqual(["wxid_hidden_sender"]);
      expect(mounted.state.lightboxItems).toHaveLength(1);

      // Open lightbox, scroll away from top, spy on virtualizer cache reset, and trigger loadOlder
      mounted.state.openLightbox(mounted.state.lightboxItems[0].key);
      expect(mounted.state.lightboxOpen).toBe(true);

      const loadOlderPromise = mounted.state.loadOlder();
      await flushMicrotasks();
      expect(requests).toHaveLength(2);
      const olderReq = requests[1];
      expect(olderReq.url).toContain("before_id=10");
      expect(olderReq.signal?.aborted).toBe(false);

      fakeScroller.scrollTop = 320;
      mounted.state.viewportTop = 320;
      const measureSpy = vi.spyOn(mounted.state.virtualizer, "measure");
      const scrollToOffsetSpy = vi.spyOn(mounted.state.virtualizer, "scrollToOffset");
      const cancelScrollSpy = vi.spyOn(mounted.state.virtualizer, "cancelScroll");

      // 2. Enable channel visibility rule on the SAME channelId + conversationId
      props.channelContentRegexEnabled = true;
      props.channelContentRegex = "告警";
      props.channelVisibilityVersion = 2;
      await flushMicrotasks();

      // Old in-flight loadOlder aborted, new initial request issued
      expect(olderReq.signal?.aborted).toBe(true);
      expect(requests).toHaveLength(3);
      const v2Req = requests[2];
      expect(v2Req.url).not.toContain("before_id=");
      expect(v2Req.signal?.aborted).toBe(false);

      // Messages, sender suggestions, pagination cursors, scroll/virtualizer cache cleared & lightbox closed
      expect(mounted.state.messages).toEqual([]);
      expect(mounted.state.senderSuggestions).toEqual([]);
      expect(mounted.state.hasMore).toBe(false);
      expect(mounted.state.nextBeforeId).toBeNull();
      expect(mounted.state.lightboxOpen).toBe(false);
      expect(mounted.state.lightboxActiveKey).toBeNull();
      expect(fakeScroller.scrollTop).toBe(0);
      expect(mounted.state.viewportTop).toBe(0);
      expect(cancelScrollSpy).toHaveBeenCalled();
      expect(scrollToOffsetSpy).toHaveBeenCalledWith(0, { behavior: "instant" });
      expect(measureSpy).toHaveBeenCalled();

      // Late loadOlder response (ignoring abort) MUST NOT overwrite messages or senderSuggestions
      olderReq.deferred.resolve(
        jsonResponse({
          messages: [
            makeMessage({
              id: 5,
              sender_username: "wxid_leaked_older",
              content_text: "迟到的旧规则历史消息",
            }),
          ],
          has_more: true,
          next_before_id: 5,
          next_before_time: "2026-12-08T00:00:00Z",
        } satisfies MessagePage),
      );
      await loadOlderPromise;
      await flushMicrotasks();
      expect(mounted.state.messages).toEqual([]);
      expect(mounted.state.senderSuggestions).toEqual([]);

      // 3. While v2 initial load is STILL in-flight, bump visibility_version only (2 -> 3)
      props.channelVisibilityVersion = 3;
      await flushMicrotasks();

      expect(v2Req.signal?.aborted).toBe(true);
      expect(requests).toHaveLength(4);
      const v3Req = requests[3];
      expect(v3Req.signal?.aborted).toBe(false);

      // Resolve v3 first with new-rule message
      v3Req.deferred.resolve(
        jsonResponse({
          messages: [
            makeMessage({
              id: 30,
              sender_username: "wxid_alert_bot",
              sender_display_name: "Alert Bot",
              content_text: "[告警] 新规则可见消息",
            }),
          ],
          has_more: false,
          next_before_id: null,
          next_before_time: null,
        } satisfies MessagePage),
      );
      await flushMicrotasks(10);
      expect(mounted.state.messages.map((m) => m.id)).toEqual([30]);
      expect(mounted.state.senderSuggestions.map((s) => s.username)).toEqual(["wxid_alert_bot"]);

      // Resolve aborted v2 initial response LATE (ignoring abort) -> MUST be rejected
      v2Req.deferred.resolve(
        jsonResponse({
          messages: [
            makeMessage({
              id: 20,
              sender_username: "wxid_stale_v2",
              content_text: "迟到的v2旧数据",
            }),
          ],
          has_more: true,
          next_before_id: 20,
          next_before_time: "2026-12-08T00:30:00Z",
        } satisfies MessagePage),
      );
      await flushMicrotasks(10);
      expect(mounted.state.messages.map((m) => m.id)).toEqual([30]);
      expect(mounted.state.senderSuggestions.map((s) => s.username)).toEqual(["wxid_alert_bot"]);

      // 4. Changing pattern content alone triggers reload; identical values do NOT reload again
      props.channelContentRegex = "故障";
      await flushMicrotasks();
      expect(requests).toHaveLength(5);
      requests[4].deferred.resolve(
        jsonResponse({
          messages: [],
          has_more: false,
          next_before_id: null,
          next_before_time: null,
        } satisfies MessagePage),
      );
      await flushMicrotasks();

      props.channelContentRegex = "故障";
      props.channelVisibilityVersion = 3;
      await flushMicrotasks();
      expect(requests).toHaveLength(5);
    } finally {
      mounted.unmount();
    }
  });

  it("cancels in-flight preview and download, clears stale preview, and rejects late results when ChannelExportModal is open and channel visibility rule changes", async () => {
    const requests: Array<{
      url: string;
      signal: AbortSignal | undefined;
      deferred: Deferred<Response>;
    }> = [];

    const createObjectURL = vi.fn(() => "blob:mock-export");
    const revokeObjectURL = vi.fn();
    vi.stubGlobal("URL", { createObjectURL, revokeObjectURL });

    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const deferred = createDeferred<Response>();
        requests.push({
          url: String(input),
          signal: init?.signal ?? undefined,
          deferred,
        });
        return deferred.promise;
      }),
    );

    const props = reactive<{ open: boolean; channel: Channel }>({
      open: true,
      channel: makeChannel({
        content_regex_enabled: false,
        content_regex: null,
        visibility_version: 1,
      }),
    });

    const mounted = await mountSetupComponent<{
      preview: { message_count: number; row_limit: number; over_limit: boolean } | null;
      freshPreview: { message_count: number; row_limit: number; over_limit: boolean } | null;
      previewLoading: boolean;
      previewDirty: boolean;
      downloading: boolean;
      downloadNotice: string;
      downloadSuccessFilename: string;
      runPreview: () => Promise<void>;
      runDownload: () => Promise<void>;
    }>(ChannelExportModal, () => ({
      open: props.open,
      channel: props.channel,
      sources: [sampleSource],
      currentConversation: sampleSource,
      inheritedFilterDraft: createEmptyFilterDraft(),
      inheritedFilters: {},
      timezone: "Asia/Shanghai",
    }));

    try {
      // 1. Run preview under rule v1 and resolve
      const p1 = mounted.state.runPreview();
      await flushMicrotasks();
      expect(requests).toHaveLength(1);
      expect(requests[0].url).toBe("/api/v1/channels/7/exports/preview");
      requests[0].deferred.resolve(
        jsonResponse({ message_count: 88, row_limit: 10000, over_limit: false }),
      );
      await p1;
      await flushMicrotasks();
      expect(mounted.state.freshPreview?.message_count).toBe(88);

      // Unrelated channel metadata update (same visibility rule) keeps preview valid
      props.channel = makeChannel({
        content_regex_enabled: false,
        content_regex: null,
        visibility_version: 1,
        last_seen: 250,
      });
      await flushMicrotasks();
      expect(mounted.state.freshPreview?.message_count).toBe(88);
      expect(mounted.state.previewDirty).toBe(false);

      // 2. Visibility rule changes while modal is open -> stale preview cleared & marked dirty
      props.channel = makeChannel({
        content_regex_enabled: true,
        content_regex: "告警",
        visibility_version: 2,
      });
      await flushMicrotasks();
      expect(mounted.state.preview).toBeNull();
      expect(mounted.state.freshPreview).toBeNull();
      expect(mounted.state.previewDirty).toBe(true);

      // 3. Start preview under v2, then change rule pattern before preview returns
      const p2 = mounted.state.runPreview();
      await flushMicrotasks();
      expect(requests).toHaveLength(2);
      const inFlightPreview = requests[1];
      expect(inFlightPreview.signal?.aborted).toBe(false);
      expect(mounted.state.previewLoading).toBe(true);

      props.channel = makeChannel({
        content_regex_enabled: true,
        content_regex: "故障",
        visibility_version: 3,
      });
      await flushMicrotasks();

      expect(inFlightPreview.signal?.aborted).toBe(true);
      expect(mounted.state.previewLoading).toBe(false);
      expect(mounted.state.previewDirty).toBe(true);

      // Late preview response (ignoring abort) MUST be rejected
      inFlightPreview.deferred.resolve(
        jsonResponse({ message_count: 42, row_limit: 10000, over_limit: false }),
      );
      await p2;
      await flushMicrotasks();
      expect(mounted.state.preview).toBeNull();
      expect(mounted.state.freshPreview).toBeNull();

      // 4. Start download under v3, then bump visibility_version before download returns
      const d1 = mounted.state.runDownload();
      await flushMicrotasks();
      expect(requests).toHaveLength(3);
      const inFlightDownload = requests[2];
      expect(inFlightDownload.url).toBe("/api/v1/channels/7/exports/download");
      expect(inFlightDownload.signal?.aborted).toBe(false);
      expect(mounted.state.downloading).toBe(true);

      props.channel = makeChannel({
        content_regex_enabled: true,
        content_regex: "故障",
        visibility_version: 4,
      });
      await flushMicrotasks();

      expect(inFlightDownload.signal?.aborted).toBe(true);
      expect(mounted.state.downloading).toBe(false);
      expect(mounted.state.downloadNotice).toContain("通道可见性规则已变更");

      // Late download response (ignoring abort) MUST NOT trigger blob download or success state
      inFlightDownload.deferred.resolve(blobResponse("id,text\n1,stale", "stale-v3.csv"));
      await d1;
      await flushMicrotasks();
      expect(createObjectURL).not.toHaveBeenCalled();
      expect(mounted.state.downloadSuccessFilename).toBe("");

      // 5. Fresh preview & download under v4 succeed normally
      const p3 = mounted.state.runPreview();
      await flushMicrotasks();
      expect(requests).toHaveLength(4);
      requests[3].deferred.resolve(
        jsonResponse({ message_count: 12, row_limit: 10000, over_limit: false }),
      );
      await p3;
      await flushMicrotasks();
      expect(mounted.state.freshPreview?.message_count).toBe(12);

      const d2 = mounted.state.runDownload();
      await flushMicrotasks();
      expect(requests).toHaveLength(5);
      requests[4].deferred.resolve(blobResponse("id,text\n2,fresh", "fresh-v4.csv"));
      await d2;
      await flushMicrotasks();
      expect(createObjectURL).toHaveBeenCalledTimes(1);
      expect(mounted.state.downloadSuccessFilename).toBe("fresh-v4.csv");
    } finally {
      mounted.unmount();
    }
  });
});
