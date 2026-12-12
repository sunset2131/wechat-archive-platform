import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia } from "pinia";
import { createMemoryHistory, createRouter } from "vue-router";
import {
  createRenderer,
  createSSRApp,
  h,
  nextTick,
  ssrContextKey,
  type Component,
  type ComponentInternalInstance,
} from "vue";
import { renderToString } from "@vue/server-renderer";
import ChannelMediaBackfillCard from "./components/ChannelMediaBackfillCard.vue";
import ChatMediaCard from "./components/ChatMediaCard.vue";
import ChatMessageBody from "./components/ChatMessageBody.vue";
import ChatReader from "./components/ChatReader.vue";
import ImageLightbox from "./components/ImageLightbox.vue";
import MediaWarmupCard from "./components/MediaWarmupCard.vue";
import ChannelDetailView from "./views/ChannelDetailView.vue";
import ChannelEditorView from "./views/ChannelEditorView.vue";
import { classifyMessage, isSystemMessage } from "./chat";
import { resolveMessageMedia, type LightboxImageItem, type ResolvedImageMedia } from "./media";
import { classifyMobileOfficeMessage } from "./mobileOffice";
import {
  accountSourceMeta,
  groupAccountsBySource,
  metadataSyncDetail,
  normalizeAccountSource,
  resolvedSourceLabel,
  resolveAccountSource,
  sourceSupportsClientWarmup,
  sourceSupportsImageArchive,
} from "./source";
import type {
  Account,
  Channel,
  ChannelSourceItem,
  MediaWarmupPlan,
  Message,
  MessagePage,
} from "./types";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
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

function makeTestRouter() {
  return createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: "/", component: { template: "<div />" } },
      { path: "/channels", component: { template: "<div />" } },
      { path: "/channels/new", component: { template: "<div />" } },
      { path: "/channels/:id", component: { template: "<div />" } },
      { path: "/channels/:id/edit", component: { template: "<div />" } },
    ],
  });
}

/** Mount a <script setup> view through Vue's runtime renderer and render its SSR output. */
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
    render: () => h(wrapped, propsFactory()),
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

function makeMobileOfficeMessage(
  overrides: Partial<Message> & { id: number; content_type: string },
): Message {
  const { content_type: contentType, ...rest } = overrides;
  return makeMessage({
    msg_type: contentType,
    content_json: { source: "mobile_office", content_type: contentType },
    ...rest,
  });
}

const wechatAccount: Account = {
  id: 1,
  wxid: "wxid_owner",
  display_name: "主号",
  source_type: "wechat",
};
const mobileOfficeAccount: Account = {
  id: 2,
  wxid: "mo_7f3a",
  display_name: "移动办公账号",
  source_type: "mobile_office",
};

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

function makeChannel(overrides: Partial<Channel> = {}): Channel {
  return {
    id: 7,
    name: "告警工单通道",
    slug: "alert-ticket",
    description: "告警与工单归档",
    account_id: wechatAccount.id,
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

async function renderSsr(
  vnodeFactory: () => ReturnType<typeof h>,
  context?: { teleports?: Record<string, string> },
): Promise<string> {
  const router = makeTestRouter();
  await router.push("/");
  await router.isReady();
  const app = createSSRApp({ render: vnodeFactory });
  app.use(createPinia());
  app.use(router);
  return renderToString(app, context);
}

describe("account source labels and metadata sync copy", () => {
  it("treats legacy or unknown account responses as WeChat", () => {
    expect(normalizeAccountSource(undefined)).toBe("wechat");
    expect(normalizeAccountSource("wechat")).toBe("wechat");
    expect(normalizeAccountSource("future_source")).toBe("wechat");
    expect(normalizeAccountSource("mobile_office")).toBe("mobile_office");
    expect(sourceSupportsImageArchive(undefined)).toBe(true);
    expect(sourceSupportsClientWarmup(undefined)).toBe(true);
  });

  it("exposes accessible source labels and source-aware sync actions", () => {
    expect(accountSourceMeta("wechat")).toMatchObject({
      label: "微信",
      accountLabel: "微信账号",
      syncActionLabel: "同步联系人",
    });
    expect(accountSourceMeta("mobile_office")).toMatchObject({
      label: "移动办公",
      accountLabel: "移动办公账号",
      syncActionLabel: "同步群聊",
    });
  });

  it("keeps a missing channel account unresolved instead of falling back to WeChat", () => {
    expect(resolveAccountSource(null)).toBeNull();
    expect(resolveAccountSource(undefined)).toBeNull();
    expect(resolveAccountSource({ source_type: undefined })).toBe("wechat");
    expect(resolvedSourceLabel(null)).toBe("来源未解析");
    expect(resolvedSourceLabel("wechat")).toBe("微信");
    expect(sourceSupportsImageArchive(null)).toBe(false);
    expect(sourceSupportsClientWarmup(null)).toBe(false);
    expect(sourceSupportsImageArchive("wechat")).toBe(true);
    expect(sourceSupportsImageArchive("mobile_office")).toBe(true);
    expect(sourceSupportsClientWarmup("wechat")).toBe(true);
    expect(sourceSupportsClientWarmup("mobile_office")).toBe(false);
  });

  it("groups accounts by source in a stable order for the native select", () => {
    const groups = groupAccountsBySource([mobileOfficeAccount, wechatAccount]);
    expect(groups.map((group) => group.source)).toEqual(["wechat", "mobile_office"]);
    expect(groups[0].accounts.map((account) => account.id)).toEqual([1]);
    expect(groups[1].accounts.map((account) => account.id)).toEqual([2]);
  });

  it("keeps the existing WeChat sync detail and formats mobile office group counts", () => {
    expect(metadataSyncDetail("wechat", { conversations: 12, contacts: 34 })).toBe(
      "已同步 12 个会话、34 位联系人",
    );
    expect(metadataSyncDetail("mobile_office", { conversations: 9 })).toBe("已同步 9 个群聊");
    expect(
      metadataSyncDetail("mobile_office", { groups: 9, added: 2, updated: 7 }),
    ).toBe("已同步 9 个群聊，新增 2、更新 7");
    expect(
      metadataSyncDetail("mobile_office", {
        groups: 9,
        contacts_added_or_updated: 10,
        conversations_added_or_updated: 8,
        groups_with_local_messages: 3,
      }),
    ).toBe("已同步 9 个群聊，3 个已有本地消息，10 位联系人、8 个会话已写入");
  });
});

describe("mobile office message rendering", () => {
  it("renders archived text verbatim without WeChat-only classification", () => {
    const message = makeMobileOfficeMessage({
      id: 1,
      content_type: "text",
      content_text: "周一例会改到 10:30，[图片] 只是正文里的字样",
    });
    const classified = classifyMobileOfficeMessage(message);
    expect(classified.kind).toBe("text");
    expect(classified.tag).toBeNull();
    expect(classified.body).toBe(message.content_text);
  });

  it("classifies image MIME types and unsupported attachment placeholders", () => {
    const image = classifyMobileOfficeMessage(
      makeMobileOfficeMessage({ id: 2, content_type: "image/jpeg", content_text: "[图片]" }),
    );
    expect(image).toMatchObject({ kind: "image", tag: "图片", body: "[图片]" });

    const voice = classifyMobileOfficeMessage(
      makeMobileOfficeMessage({ id: 3, content_type: "audio", content_text: "[语音]" }),
    );
    expect(voice).toMatchObject({ kind: "voice", tag: "语音", body: "[语音]" });

    const unknown = classifyMobileOfficeMessage(
      makeMobileOfficeMessage({ id: 4, content_type: "poll", content_text: "" }),
    );
    expect(unknown.kind).toBe("unknown");
    expect(unknown.tag).toBe("移动办公消息");
    expect(unknown.body).toBe("[移动办公消息：poll]");
  });

  it.each([
    ["recalls", "[消息已撤回]"],
    ["notify/groupmemberchangenotify", "[群成员变更]"],
  ])("renders a normalized %s event as a system message", (contentType, content) => {
    const message = makeMessage({
      id: 8,
      msg_type: "system",
      content_json: { source: "mobile_office", content_type: contentType },
      content_text: content,
    });
    expect(isSystemMessage(message)).toBe(true);
    expect(classifyMobileOfficeMessage(message)).toMatchObject({ kind: "system", body: content });
    const plainText = makeMobileOfficeMessage({ id: 9, content_type: "text", content_text: "[系统] 只是文字" });
    expect(isSystemMessage(plainText)).toBe(false);
  });

  it("does not change WeChat image classification", () => {
    const wechatImage = makeMessage({
      id: 5,
      msg_type: "图片",
      content_text: "[图片]",
    });
    expect(classifyMessage(wechatImage).kind).toBe("image");
  });

  it("renders plain text and placeholder bodies without interactive media", async () => {
    const textMessage = makeMobileOfficeMessage({
      id: 6,
      content_type: "text",
      content_text: "请把周报发到群里",
    });
    const textHtml = await renderSsr(() =>
      h(ChatMessageBody, {
        classified: classifyMobileOfficeMessage(textMessage),
        isSelf: false,
        sourceType: "mobile_office",
      }),
    );
    expect(textHtml).toContain('data-message-source="mobile_office"');
    expect(textHtml).toContain("请把周报发到群里");
    expect(textHtml).not.toContain("<img");
    expect(textHtml).not.toContain("<button");

    const voiceHtml = await renderSsr(() =>
      h(ChatMessageBody, {
        classified: classifyMobileOfficeMessage(
          makeMobileOfficeMessage({ id: 7, content_type: "audio", content_text: "[语音]" }),
        ),
        isSelf: false,
        sourceType: "mobile_office",
      }),
    );
    expect(voiceHtml).toContain('data-testid="mobile-office-message-placeholder"');
    expect(voiceHtml).toContain("移动办公消息类型：语音");
    expect(voiceHtml).toContain("占位");
    expect(voiceHtml).toContain("[语音]");
    expect(voiceHtml).not.toContain("<img");
    expect(voiceHtml).not.toContain("<button");
    expect(voiceHtml).not.toContain("m3-media-card");
  });
});

describe("source-aware media control cards", () => {
  it("enables Mobile Office backfill and keeps client warmup WeChat-only", async () => {
    const backfillHtml = await renderSsr(() =>
      h(ChannelMediaBackfillCard, {
        channelName: "移动办公群",
        job: null,
        sourceType: "mobile_office",
      }),
    );
    expect(backfillHtml).toContain("开始回填");
    expect(backfillHtml).toContain("刷新回填进度");
    expect(backfillHtml).toContain("本机缺少可用原图时尝试从移动办公下载");

    const warmupHtml = await renderSsr(() =>
      h(MediaWarmupCard, {
        channelName: "移动办公群",
        plan: { pending_total: 0, groups: [], job: null } satisfies MediaWarmupPlan,
        sourceType: "mobile_office",
      }),
    );
    expect(warmupHtml).toContain('data-testid="media-warmup-unsupported"');
    expect(warmupHtml).toContain("移动办公不可用");
    expect(warmupHtml).not.toContain("扫描本机");
    expect(warmupHtml).not.toContain("副作用：打开会话会把消息标为已读");
  });

  it("keeps WeChat backfill and warmup controls unchanged", async () => {
    const backfillHtml = await renderSsr(() =>
      h(ChannelMediaBackfillCard, {
        channelName: "微信通道",
        job: null,
      }),
    );
    expect(backfillHtml).toContain("历史图片回填");
    expect(backfillHtml).toContain("开始回填");
    expect(backfillHtml).toContain("刷新回填进度");
    expect(backfillHtml).not.toContain('data-testid="media-backfill-unsupported"');

    const warmupHtml = await renderSsr(() =>
      h(MediaWarmupCard, {
        channelName: "微信通道",
        plan: { pending_total: 0, groups: [], job: null } satisfies MediaWarmupPlan,
      }),
    );
    expect(warmupHtml).toContain("扫描本机");
    expect(warmupHtml).toContain("微信查看器走查");
    expect(warmupHtml).not.toContain('data-testid="media-warmup-unsupported"');
  });

  it("renders unresolved media cards without enabling WeChat actions", async () => {
    const backfillHtml = await renderSsr(() =>
      h(ChannelMediaBackfillCard, {
        channelName: "来源未知通道",
        job: null,
        sourceType: null,
      }),
    );
    expect(backfillHtml).toContain('data-testid="media-backfill-unresolved"');
    expect(backfillHtml).toContain("来源未解析");
    expect(backfillHtml).not.toContain("开始回填");
    expect(backfillHtml).not.toContain("刷新回填进度");
    expect(backfillHtml).not.toContain("移动办公不可用");

    const warmupHtml = await renderSsr(() =>
      h(MediaWarmupCard, {
        channelName: "来源未知通道",
        plan: { pending_total: 0, groups: [], job: null } satisfies MediaWarmupPlan,
        sourceType: null,
      }),
    );
    expect(warmupHtml).toContain('data-testid="media-warmup-unresolved"');
    expect(warmupHtml).toContain("来源未解析");
    expect(warmupHtml).not.toContain("扫描本机");
    expect(warmupHtml).not.toContain("副作用：打开会话会把消息标为已读");
    expect(warmupHtml).not.toContain("移动办公不可用");
  });
});

describe("mobile office channel UI integration", () => {
  const pendingTimers = new Set<ReturnType<typeof setTimeout>>();
  const pendingIntervals = new Set<ReturnType<typeof setInterval>>();

  beforeEach(() => {
    pendingTimers.clear();
    pendingIntervals.clear();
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
    const trackedSetInterval = ((...args: Parameters<typeof setInterval>) => {
      const id = globalThis.setInterval((...cbArgs: unknown[]) => {
        if (typeof args[0] === "function") {
          (args[0] as (...params: unknown[]) => void)(...cbArgs);
        }
      }, args[1]);
      pendingIntervals.add(id);
      return id;
    }) as typeof setInterval;
    const trackedClearInterval = ((id?: ReturnType<typeof setInterval>) => {
      if (id !== undefined) {
        pendingIntervals.delete(id);
        globalThis.clearInterval(id);
      }
    }) as typeof clearInterval;

    vi.stubGlobal("window", {
      location: { origin: "https://archive.example.test", pathname: "/channels/7" },
      innerWidth: 1280,
      innerHeight: 800,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
      setTimeout: trackedSetTimeout,
      clearTimeout: trackedClearTimeout,
      setInterval: trackedSetInterval,
      clearInterval: trackedClearInterval,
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
            /* deterministic stub; individual tests replace this */
          }),
      ),
    );
  });

  afterEach(() => {
    for (const id of pendingTimers) globalThis.clearTimeout(id);
    for (const id of pendingIntervals) globalThis.clearInterval(id);
    pendingTimers.clear();
    pendingIntervals.clear();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("shows source-aware account labels, whitelist copy, and sync action in the editor", async () => {
    const requested: Array<{ url: string; method: string }> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        requested.push({ url, method: (init?.method || "GET").toUpperCase() });
        if (url === "/api/v1/accounts") return jsonResponse([wechatAccount, mobileOfficeAccount]);
        if (url.startsWith("/api/v1/conversations")) return jsonResponse([sampleSource]);
        return jsonResponse([]);
      }),
    );

    const mounted = await mountSetupComponent<{
      loading: boolean;
      form: { account_id: number };
      selectedSourceMeta: {
        id: string;
        label: string;
        accountLabel: string;
        syncActionLabel: string;
      };
      syncContacts: () => Promise<void>;
    }>(ChannelEditorView, () => ({}), "/");

    try {
      await vi.waitFor(() => expect(mounted.state.loading).toBe(false));
      await flushMicrotasks();

      expect(mounted.state.selectedSourceMeta.label).toBe("微信");
      const wechatHtml = mounted.renderHtml();
      expect(wechatHtml).toContain('data-testid="account-source-badge"');
      expect(wechatHtml).toContain("所属微信账号");
      expect(wechatHtml).toContain("同步联系人");
      expect(wechatHtml).toContain("会话白名单");
      expect(wechatHtml).toContain('<optgroup label="微信">');

      await mounted.state.syncContacts();
      expect(
        requested.find((item) => item.url.includes(`/accounts/${wechatAccount.id}/sync-metadata`)),
      ).toEqual({
        url: `/api/v1/accounts/${wechatAccount.id}/sync-metadata`,
        method: "POST",
      });

      mounted.state.form.account_id = mobileOfficeAccount.id;
      await flushMicrotasks();

      expect(mounted.state.selectedSourceMeta.label).toBe("移动办公");
      expect(mounted.state.selectedSourceMeta.syncActionLabel).toBe("同步群聊");
      const mobileHtml = mounted.renderHtml();
      expect(mobileHtml).toContain("所属移动办公账号");
      expect(mobileHtml).toContain("同步群聊");
      expect(mobileHtml).toContain("群聊白名单");
      expect(mobileHtml).toContain('<optgroup label="移动办公">');
      expect(mobileHtml).toContain("全部群聊");
      expect(mobileHtml).not.toMatch(/>\s*私聊\s*</);

      await mounted.state.syncContacts();
      const syncRequest = requested.find((item) =>
        item.url.includes("/accounts/2/sync-metadata"),
      );
      expect(syncRequest).toEqual({
        url: `/api/v1/accounts/${mobileOfficeAccount.id}/sync-metadata`,
        method: "POST",
      });
    } finally {
      mounted.unmount();
    }
  });

  it("previews archived originals and labels thumbnail-only Mobile Office images", async () => {
    const imageMessage = makeMessage({
      id: 10,
      msg_type: "image",
      content_text: "[图片]",
      content_json: { source: "mobile_office", content_type: "image/jpeg" },
      media: [
        {
          id: 501,
          kind: "image",
          variant: "original",
          status: "available",
          url: "/api/v1/channels/7/media/501",
          thumbnail_url: "/api/v1/channels/7/media/502",
        },
      ],
    });
    const thumbnailMessage = makeMessage({
      id: 11,
      msg_type: "image",
      content_text: "[图片]",
      content_json: { source: "mobile_office", content_type: "image/png" },
      media: [{
        id: 503,
        kind: "image",
        variant: "thumbnail",
        status: "available",
        url: "/api/v1/channels/7/media/503",
      }],
    });
    const untrustedMessage = makeMessage({
      ...imageMessage,
      id: 12,
      media: [{ id: 504, status: "available", url: "https://d.andfx.net/example" }],
    });
    const page: MessagePage = {
      messages: [imageMessage, thumbnailMessage, untrustedMessage],
      has_more: false,
      next_before_id: null,
      next_before_time: null,
    };
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse(page)));

    interface ReaderState {
      [key: string]: unknown;
      messages: Message[];
      lightboxItems: LightboxImageItem[];
      lightboxActiveKey: string | null;
      openLightbox: (key: string) => void;
      messageMedia: (message: Message) => ResolvedImageMedia[];
    }

    const mobileReader = await mountSetupComponent<ReaderState>(
      ChatReader,
      () => ({
        channelId: 7,
        conversation: sampleSource,
        timezone: "Asia/Shanghai",
        sourceType: "mobile_office",
      }),
    );
    try {
      await vi.waitFor(() => expect(mobileReader.state.messages).toHaveLength(3));
      await flushMicrotasks();
      const { lightboxItems, messageMedia } = mobileReader.state;
      expect(lightboxItems).toMatchObject([
        { src: "/api/v1/channels/7/media/501", isThumbnailFallback: false },
        { src: "/api/v1/channels/7/media/503", isThumbnailFallback: true, statusLabel: "仅缩略图" },
      ]);
      expect(messageMedia(imageMessage)[0].displayUrl).toBe("/api/v1/channels/7/media/502");
      expect(messageMedia(untrustedMessage)[0].displayUrl).toBeNull();
      mobileReader.state.openLightbox(lightboxItems[0].key);
      expect(mobileReader.state.lightboxActiveKey).toBe(lightboxItems[0].key);

      const thumbnailHtml = await renderSsr(() => h(ChatMediaCard, {
        items: messageMedia(thumbnailMessage),
        sourceType: "mobile_office",
        senderName: "测试人员",
        isSelf: false,
      }));
      expect(thumbnailHtml).toContain('src="/api/v1/channels/7/media/503"');
      expect(thumbnailHtml).toContain("仅缩略图");
      expect(thumbnailHtml).not.toContain("微信客户端");
    } finally {
      mobileReader.unmount();
    }

    const wechatReader = await mountSetupComponent<ReaderState>(
      ChatReader,
      () => ({
        channelId: 7,
        conversation: sampleSource,
        timezone: "Asia/Shanghai",
        sourceType: "wechat",
      }),
    );
    try {
      await vi.waitFor(() => expect(wechatReader.state.messages).toHaveLength(3));
      await flushMicrotasks();
      expect(wechatReader.state.lightboxItems).toHaveLength(2);
      expect(wechatReader.state.messageMedia(imageMessage)).toHaveLength(1);
    } finally {
      wechatReader.unmount();
    }
  });

  it("labels CDN-fetched originals as non-original on media cards and in the lightbox", async () => {
    const [resolved] = resolveMessageMedia(
      {
        id: 33,
        media: [
          {
            id: 601,
            kind: "image",
            variant: "original",
            status: "available",
            source: "cdn",
            mime_type: "image/png",
            size_bytes: 512,
            width: 2,
            height: 2,
            url: "/api/v1/channels/7/media/601",
          },
        ],
      },
      "mobile_office",
    );
    expect(resolved.isNonOriginal).toBe(true);

    const cardHtml = await renderSsr(() =>
      h(ChatMediaCard, {
        items: [resolved],
        sourceType: "mobile_office",
        senderName: "测试人员",
        isSelf: false,
      }),
    );
    expect(cardHtml).toContain("非原图");

    const teleports: Record<string, string> = {};
    vi.stubGlobal("document", { body: { style: {} }, activeElement: null });
    vi.stubGlobal("window", { addEventListener: vi.fn(), removeEventListener: vi.fn() });
    vi.stubGlobal("HTMLElement", class {});
    try {
      await renderSsr(
        () =>
          h(ImageLightbox, {
            open: true,
            items: [
              {
                key: resolved.key,
                mediaId: resolved.id,
                messageId: 33,
                src: resolved.previewUrl || "",
                senderName: "测试人员",
                createTime: "2026-12-06T10:00:00Z",
                status: resolved.status,
                statusLabel: resolved.info.label,
                statusTone: resolved.info.tone,
                isThumbnailFallback: resolved.isThumbnailFallback,
                isNonOriginal: resolved.isNonOriginal,
                recoveryHint: resolved.recoveryHint,
                errorSummary: resolved.errorSummary,
                mimeType: resolved.mimeType,
                sizeBytes: resolved.sizeBytes,
                width: resolved.width,
                height: resolved.height,
                caption: "",
              },
            ],
            activeKey: resolved.key,
            timezone: "Asia/Shanghai",
          }),
        { teleports },
      );
      expect(teleports.body || "").toContain("非原图");
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("keeps WeChat media cards and lightbox disabled when the source is unresolved", async () => {
    const imageMessage = makeMessage({
      id: 11,
      msg_type: "图片",
      content_text: "[图片]",
      media: [
        {
          id: 502,
          kind: "image",
          variant: "original",
          status: "available",
          url: "/api/v1/media/502",
        },
      ],
    });
    const page: MessagePage = {
      messages: [imageMessage],
      has_more: false,
      next_before_id: null,
      next_before_time: null,
    };
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse(page)));

    interface ReaderState {
      [key: string]: unknown;
      messages: Message[];
      lightboxItems: unknown[];
      messageMedia: (message: Message) => unknown[];
    }

    const reader = await mountSetupComponent<ReaderState>(ChatReader, () => ({
      channelId: 7,
      conversation: sampleSource,
      timezone: "Asia/Shanghai",
      sourceType: null,
    }));
    try {
      await vi.waitFor(() => expect(reader.state.messages).toHaveLength(1));
      await flushMicrotasks();
      expect(reader.state.lightboxItems).toHaveLength(0);
      expect(reader.state.messageMedia(reader.state.messages[0])).toHaveLength(0);
      expect(reader.renderHtml()).not.toContain("m3-media-card");
    } finally {
      reader.unmount();
    }
  });

  it("keeps the source and account immutable when editing an existing channel", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/api/v1/accounts") return jsonResponse([wechatAccount, mobileOfficeAccount]);
        if (url === "/api/v1/channels/7") {
          return jsonResponse(makeChannel({ account_id: mobileOfficeAccount.id }));
        }
        if (url === "/api/v1/channels/7/sources") return jsonResponse([sampleSource]);
        if (url.startsWith("/api/v1/conversations")) return jsonResponse([sampleSource]);
        return jsonResponse([]);
      }),
    );

    const mounted = await mountSetupComponent<{
      loading: boolean;
      form: { account_id: number };
      selectedSourceMeta: { label: string; syncActionLabel: string };
    }>(ChannelEditorView, () => ({}), "/channels/7/edit");

    try {
      await vi.waitFor(() => expect(mounted.state.loading).toBe(false));
      await flushMicrotasks();

      expect(mounted.state.form.account_id).toBe(mobileOfficeAccount.id);
      expect(mounted.state.selectedSourceMeta.label).toBe("移动办公");
      const html = mounted.renderHtml();
      expect(html).toMatch(/id="ch-account"[^>]*disabled/);
      expect(html).toContain("编辑现有通道时来源与账号不可更改");
      expect(html).toContain("同步群聊");
    } finally {
      mounted.unmount();
    }
  });

  function detailFetch(
    account: Account,
    requested: string[],
    channelAccountId = account.id,
  ): (input: RequestInfo | URL, init?: RequestInit) => Promise<Response> {
    const channel = makeChannel({ account_id: channelAccountId });
    return async (input, init) => {
      const url = String(input);
      requested.push(`${(init?.method || "GET").toUpperCase()} ${url}`);
      if (url === "/api/v1/accounts") return jsonResponse([account]);
      if (url === "/api/v1/channels/7") return jsonResponse(channel);
      if (url === "/api/v1/channels/7/sources") return jsonResponse([sampleSource]);
      if (url === "/api/v1/channels/7/runs?limit=50") return jsonResponse([]);
      if (url === "/api/v1/settings/snapshot-policy") {
        return jsonResponse({ allow_partial_snapshot: false });
      }
      if (url === "/api/v1/channels") return jsonResponse([channel]);
      if (url === "/api/v1/dashboard") return jsonResponse({ running_runs: 0 });
      if (url === "/api/v1/channels/7/media-backfill") return jsonResponse(null);
      if (url === "/api/v1/channels/7/media-warmup") {
        return jsonResponse({ pending_total: 0, groups: [], job: null } satisfies MediaWarmupPlan);
      }
      if (url.startsWith("/api/v1/channels/7/messages")) {
        return jsonResponse({
          messages: [],
          has_more: false,
          next_before_id: null,
          next_before_time: null,
        } satisfies MessagePage);
      }
      return jsonResponse([]);
    };
  }

  it("loads Mobile Office backfill controls without requesting client warmup", async () => {
    const requested: string[] = [];
    vi.stubGlobal("fetch", vi.fn(detailFetch(mobileOfficeAccount, requested)));

    const mounted = await mountSetupComponent<{
      loading: boolean;
      tab: "chats" | "runs" | "access";
      backfillSupported: boolean;
      warmupSupported: boolean;
      channelSource: string;
      channelSourceMeta: { label: string };
    }>(ChannelDetailView, () => ({}), "/channels/7");

    try {
      await vi.waitFor(() => expect(mounted.state.loading).toBe(false));
      await flushMicrotasks();

      expect(mounted.state.channelSource).toBe("mobile_office");
      expect(mounted.state.channelSourceMeta.label).toBe("移动办公");
      expect(mounted.state.backfillSupported).toBe(true);
      expect(mounted.state.warmupSupported).toBe(false);
      expect(requested.some((item) => item.includes("/media-backfill"))).toBe(true);
      expect(requested.some((item) => item.includes("/media-warmup"))).toBe(false);

      const html = mounted.renderHtml();
      expect(html).toContain('data-testid="channel-source-badge"');
      expect(html).toContain("移动办公");
      expect(html).toContain("图片回填");

      mounted.state.tab = "runs";
      await flushMicrotasks();
      const runsHtml = mounted.renderHtml();
      expect(runsHtml).toContain("最近运行（0）");
      expect(runsHtml).not.toContain("开始回填");
      expect(runsHtml).not.toContain("扫描本机");
    } finally {
      mounted.unmount();
    }
  });

  it("keeps the group label horizontal and truncates long conversation ids", async () => {
    const requested: string[] = [];
    vi.stubGlobal("fetch", vi.fn(detailFetch(mobileOfficeAccount, requested)));

    const mounted = await mountSetupComponent<{ loading: boolean }>(
      ChannelDetailView,
      () => ({}),
      "/channels/7",
    );

    try {
      await vi.waitFor(() => expect(mounted.state.loading).toBe(false));
      await flushMicrotasks();

      const html = mounted.renderHtml();
      // The label must never shrink or wrap; the conversation id gets the
      // truncating column instead (nested tooltip content is not part of the
      // harness' direct ssrRender output).
      expect(html).toContain('class="shrink-0 whitespace-nowrap">群聊</span>');
      expect(html).not.toContain('<span>群聊</span>');
    } finally {
      mounted.unmount();
    }
  });

  it("treats a failed accounts lookup as unresolved and never requests media operations", async () => {
    const requested: string[] = [];
    const fallbackFetch = detailFetch(wechatAccount, requested);
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/api/v1/accounts") {
          requested.push(`${(init?.method || "GET").toUpperCase()} ${url}`);
          return jsonResponse({ detail: "accounts unavailable" }, 503);
        }
        return fallbackFetch(input, init);
      }),
    );

    const mounted = await mountSetupComponent<{
      loading: boolean;
      tab: "chats" | "runs" | "access";
      backfillSupported: boolean;
      warmupSupported: boolean;
      channelSource: string | null;
      channelSourceMeta: { label: string } | null;
      channelSourceLabel: string;
      sourceUnresolved: boolean;
    }>(ChannelDetailView, () => ({}), "/channels/7");

    try {
      await vi.waitFor(() => expect(mounted.state.loading).toBe(false));
      await flushMicrotasks();

      expect(mounted.state.channelSource).toBeNull();
      expect(mounted.state.channelSourceMeta).toBeNull();
      expect(mounted.state.channelSourceLabel).toBe("来源未解析");
      expect(mounted.state.sourceUnresolved).toBe(true);
      expect(mounted.state.backfillSupported).toBe(false);
      expect(mounted.state.warmupSupported).toBe(false);
      expect(requested).toContain("GET /api/v1/accounts");
      expect(requested.some((item) => item.includes("/media-backfill"))).toBe(false);
      expect(requested.some((item) => item.includes("/media-warmup"))).toBe(false);

      const html = mounted.renderHtml();
      expect(html).toContain('data-testid="channel-source-badge"');
      expect(html).toContain("来源未解析");
      expect(html).not.toContain("图片回填");
      expect(html).not.toContain("微信 username");

      mounted.state.tab = "runs";
      await flushMicrotasks();
      const runsHtml = mounted.renderHtml();
      expect(runsHtml).toContain("最近运行（0）");
      expect(runsHtml).not.toContain("开始回填");
      expect(runsHtml).not.toContain("扫描本机");
      expect(runsHtml).not.toContain("微信查看器走查");
      expect(runsHtml).not.toContain("移动办公不可用");
    } finally {
      mounted.unmount();
    }
  });

  it("treats a channel account missing from /accounts as unresolved", async () => {
    const requested: string[] = [];
    // The channel points at wechatAccount.id, but only a different account is listed.
    vi.stubGlobal(
      "fetch",
      vi.fn(detailFetch(mobileOfficeAccount, requested, wechatAccount.id)),
    );

    const mounted = await mountSetupComponent<{
      loading: boolean;
      tab: "chats" | "runs" | "access";
      backfillSupported: boolean;
      warmupSupported: boolean;
      channelSource: string | null;
      sourceUnresolved: boolean;
    }>(ChannelDetailView, () => ({}), "/channels/7");

    try {
      await vi.waitFor(() => expect(mounted.state.loading).toBe(false));
      await flushMicrotasks();

      expect(mounted.state.channelSource).toBeNull();
      expect(mounted.state.sourceUnresolved).toBe(true);
      expect(mounted.state.backfillSupported).toBe(false);
      expect(mounted.state.warmupSupported).toBe(false);
      expect(requested.some((item) => item.includes("/media-backfill"))).toBe(false);
      expect(requested.some((item) => item.includes("/media-warmup"))).toBe(false);

      const html = mounted.renderHtml();
      expect(html).toContain("来源未解析");
      expect(html).not.toContain("图片回填");

      mounted.state.tab = "runs";
      await flushMicrotasks();
      const runsHtml = mounted.renderHtml();
      expect(runsHtml).toContain("最近运行（0）");
      expect(runsHtml).not.toContain("开始回填");
      expect(runsHtml).not.toContain("扫描本机");
    } finally {
      mounted.unmount();
    }
  });

  it("keeps WeChat channel backfill/warmup operations and requests unchanged", async () => {
    const requested: string[] = [];
    vi.stubGlobal("fetch", vi.fn(detailFetch(wechatAccount, requested)));

    const mounted = await mountSetupComponent<{
      loading: boolean;
      tab: "chats" | "runs" | "access";
      backfillSupported: boolean;
      warmupSupported: boolean;
      channelSource: string;
    }>(ChannelDetailView, () => ({}), "/channels/7");

    try {
      await vi.waitFor(() => expect(mounted.state.loading).toBe(false));
      await flushMicrotasks();

      expect(mounted.state.channelSource).toBe("wechat");
      expect(mounted.state.backfillSupported).toBe(true);
      expect(mounted.state.warmupSupported).toBe(true);
      expect(requested.some((item) => item.includes("/media-backfill"))).toBe(true);
      expect(requested.some((item) => item.includes("/media-warmup"))).toBe(true);

      const html = mounted.renderHtml();
      expect(html).toContain('data-testid="channel-source-badge"');
      expect(html).toContain("微信");
      expect(html).toContain("图片回填");

      mounted.state.tab = "runs";
      await flushMicrotasks();
      const runsHtml = mounted.renderHtml();
      expect(runsHtml).toContain("最近运行（0）");
      expect(runsHtml).not.toContain('data-testid="media-backfill-unsupported"');
      expect(runsHtml).not.toContain('data-testid="media-warmup-unsupported"');
    } finally {
      mounted.unmount();
    }
  });
});
