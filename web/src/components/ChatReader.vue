<script setup lang="ts">
import {
  computed,
  nextTick,
  onUnmounted,
  ref,
  shallowRef,
  watch,
  type ComponentPublicInstance,
} from "vue";
import { useVirtualizer } from "@tanstack/vue-virtual";
import {
  AlertCircle,
  ArrowDown,
  Check,
  Copy,
  FileText,
  Film,
  Image as ImageIcon,
  Info,
  Link2,
  Loader2,
  MessageSquare,
  Mic,
  Quote,
  RefreshCw,
  Search,
  Smile,
  X,
} from "lucide-vue-next";
import { api } from "../api";
import type { Conversation, Message } from "../types";
import {
  buildChatRows,
  canRequestOlder,
  classifyMessage,
  computeRestoredScrollTop,
  filterLoadedMessages,
  isSystemMessage,
  mergeMessages,
  selectAnchorMessage,
  senderAvatarClass,
  type MessageVisualKind,
} from "../chat";
import { copyText } from "../clipboard";
import { formatAbsolute, formatClock } from "../time";
import { useUi } from "../stores/ui";
import {
  estimateMessageRowHeight,
  formatByteSize,
  resolveMessageMedia,
  type LightboxImageItem,
  type ResolvedImageMedia,
} from "../media";
import ChatMediaCard from "./ChatMediaCard.vue";
import ImageLightbox from "./ImageLightbox.vue";

const props = defineProps<{
  channelId: number;
  conversation: Conversation | null;
  timezone?: string;
}>();

interface MessagePage {
  messages: Message[];
  has_more: boolean;
  next_before_id: number | null;
  next_before_time: string | null;
}

interface ViewportAnchor {
  messageId: number;
  offsetFromViewportTop: number;
}

const PAGE_SIZE = 50;
const STATUS_BAR_HEIGHT = 44;
const LOAD_THRESHOLD_PX = 160;
const BOTTOM_FAB_THRESHOLD_PX = 260;

const ui = useUi();
const messages = shallowRef<Message[]>([]);
const initialLoading = ref(false);
const initialError = ref("");
const historyLoading = ref(false);
const historyError = ref("");
const hasMore = ref(false);
const nextBeforeId = ref<number | null>(null);
const nextBeforeTime = ref<string | null>(null);
const ready = ref(false);
const scroller = ref<HTMLElement | null>(null);
const viewportTop = ref(0);

const filterOpen = ref(false);
const filterQuery = ref("");
const showScrollBottom = ref(false);
const copiedId = ref<number | null>(null);
const expandedMetaId = ref<number | null>(null);
const lightboxOpen = ref(false);
const lightboxActiveKey = ref<string | null>(null);

let loadToken = 0;
let initialAbort: AbortController | null = null;
let historyAbort: AbortController | null = null;
let lastScrollTop = 0;
let copyResetTimer: number | undefined;
let restoringAnchor = false;
let userScrolledDuringRestore = false;

const isFiltering = computed(() => filterQuery.value.trim().length > 0);
const visibleMessages = computed(() =>
  isFiltering.value ? filterLoadedMessages(messages.value, filterQuery.value) : messages.value,
);
const listRows = computed(() =>
  buildChatRows(visibleMessages.value, props.timezone).filter((row) => row.kind !== "status"),
);

const resolvedMediaMap = computed(() => {
  const map = new Map<number, ResolvedImageMedia[]>();
  for (const msg of visibleMessages.value) {
    const resolved = resolveMessageMedia(msg);
    if (resolved.length > 0) map.set(msg.id, resolved);
  }
  return map;
});

const lightboxItems = computed<LightboxImageItem[]>(() => {
  const result: LightboxImageItem[] = [];
  for (const msg of visibleMessages.value) {
    const items = resolvedMediaMap.value.get(msg.id);
    if (!items?.length) continue;
    const senderName = msg.sender_display_name || msg.sender_username || "未知发送者";
    const classified = classifyMessage(msg);
    for (const item of items) {
      if (!item.previewUrl) continue;
      result.push({
        key: item.key,
        mediaId: item.id,
        messageId: msg.id,
        src: item.previewUrl,
        senderName,
        createTime: msg.create_time,
        status: item.status,
        statusLabel: item.info.label,
        statusTone: item.info.tone,
        isThumbnailFallback: item.isThumbnailFallback,
        recoveryHint: item.recoveryHint,
        errorSummary: item.errorSummary,
        mimeType: item.mimeType,
        sizeBytes: item.sizeBytes,
        width: item.width,
        height: item.height,
        caption: classified.body,
      });
    }
  }
  return result;
});

function messageMedia(message: Message): ResolvedImageMedia[] {
  return resolvedMediaMap.value.get(message.id) || [];
}

function hasImagePresentation(message: Message): boolean {
  return messageMedia(message).length > 0 || classifyMessage(message).kind === "image";
}

function openLightbox(mediaKey: string) {
  if (!lightboxItems.value.some((item) => item.key === mediaKey)) return;
  lightboxActiveKey.value = mediaKey;
  lightboxOpen.value = true;
}

function closeLightbox() {
  lightboxOpen.value = false;
  lightboxActiveKey.value = null;
}

const virtualizer = useVirtualizer(
  computed(() => {
    const items = listRows.value;
    return {
      count: items.length,
      getScrollElement: () => scroller.value,
      estimateSize: (index: number) => {
        const row = items[index];
        if (!row || row.kind === "date") return 46;
        return estimateMessageRowHeight(row.message, row.grouped);
      },
      getItemKey: (index: number) => items[index]?.key ?? index,
      overscan: 10,
      scrollMargin: STATUS_BAR_HEIGHT,
      paddingStart: 12,
      paddingEnd: 20,
    };
  }),
);

const virtualRows = computed(() =>
  virtualizer.value.getVirtualItems().map((item) => ({
    ...item,
    key: String(item.key),
    row: listRows.value[item.index],
  })),
);
const totalSize = computed(() => virtualizer.value.getTotalSize());

const floatingDate = computed(() => {
  const dateRows = virtualRows.value.filter(
    (item) => item.row?.kind === "date" || item.row?.kind === "message",
  );
  const visibleRow = dateRows.find((item) => item.end > viewportTop.value + 8);
  const row = (visibleRow || dateRows[0])?.row;
  if (row?.kind === "date") return row.label;
  if (row?.kind === "message") return row.dayLabel || "";
  return "";
});

function conversationKey(channelId = props.channelId, conversationId = props.conversation?.id) {
  if (!conversationId) return "";
  return `${channelId}:${conversationId}`;
}

function applyPage(page: MessagePage) {
  hasMore.value = page.has_more;
  nextBeforeId.value = page.next_before_id;
  nextBeforeTime.value = page.next_before_time;
}

async function nextFrame() {
  await new Promise<void>((resolve) => {
    const timer = window.setTimeout(resolve, 40);
    window.requestAnimationFrame(() => {
      window.clearTimeout(timer);
      resolve();
    });
  });
}

function updateBottomIndicator() {
  const el = scroller.value;
  if (!el) {
    showScrollBottom.value = false;
    return;
  }
  const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
  showScrollBottom.value = distanceFromBottom > BOTTOM_FAB_THRESHOLD_PX;
}

async function scrollToLatest(token: number) {
  await nextTick();
  if (token !== loadToken) return;
  virtualizer.value.scrollToEnd({ behavior: "instant" });
  await nextTick();
  await nextFrame();
  if (token !== loadToken) return;
  // Re-pin to bottom after the last visible bubbles finish real height measurement.
  virtualizer.value.scrollToEnd({ behavior: "instant" });
  if (scroller.value) {
    scroller.value.scrollTop = scroller.value.scrollHeight;
  }
  const settledTop = scroller.value?.scrollTop ?? 0;
  viewportTop.value = settledTop;
  lastScrollTop = settledTop;
  updateBottomIndicator();
}

function jumpToLatest() {
  virtualizer.value.scrollToEnd({ behavior: "smooth" });
}

function captureViewportAnchor(): ViewportAnchor | null {
  const scrollEl = scroller.value;
  if (!scrollEl) return null;
  const currentTop = scrollEl.scrollTop;
  const scrollerRect = scrollEl.getBoundingClientRect();

  // Prefer actual mounted DOM message elements sorted by list index so real
  // rendered geometry is preserved without estimate drift.
  const mounted = Array.from(scrollEl.querySelectorAll<HTMLElement>("[data-message-id]")).sort(
    (a, b) => Number(a.dataset.index ?? 0) - Number(b.dataset.index ?? 0),
  );
  const domCandidates = mounted
    .map((el) => {
      const messageId = Number(el.dataset.messageId);
      if (!Number.isFinite(messageId)) return null;
      const rect = el.getBoundingClientRect();
      return {
        messageId,
        start: currentTop + (rect.top - scrollerRect.top),
        end: currentTop + (rect.bottom - scrollerRect.top),
      };
    })
    .filter((entry): entry is NonNullable<typeof entry> => entry !== null);

  const fromDom = selectAnchorMessage(domCandidates, currentTop);
  if (fromDom) return fromDom;

  // Fallback to virtual item measurements when DOM elements aren't mounted yet.
  const virtualCandidates = virtualRows.value
    .map((item) =>
      item.row?.kind === "message"
        ? { messageId: item.row.message.id, start: item.start, end: item.end }
        : null,
    )
    .filter((entry): entry is NonNullable<typeof entry> => entry !== null);

  const fromVirtual = selectAnchorMessage(virtualCandidates, currentTop);
  if (fromVirtual) return fromVirtual;

  const firstMsgIndex = listRows.value.findIndex((row) => row.kind === "message");
  if (firstMsgIndex >= 0) {
    const row = listRows.value[firstMsgIndex];
    if (row.kind === "message") {
      virtualizer.value.getTotalSize();
      const measurement = virtualizer.value.measurementsCache[firstMsgIndex];
      return {
        messageId: row.message.id,
        offsetFromViewportTop: (measurement?.start ?? STATUS_BAR_HEIGHT) - currentTop,
      };
    }
  }
  return null;
}

function alignToMountedAnchor(scrollEl: HTMLElement, anchor: ViewportAnchor) {
  const anchorEl = scrollEl.querySelector<HTMLElement>(`[data-message-id="${anchor.messageId}"]`);
  if (!anchorEl) return;
  const actualOffset = anchorEl.getBoundingClientRect().top - scrollEl.getBoundingClientRect().top;
  const drift = actualOffset - anchor.offsetFromViewportTop;
  if (Math.abs(drift) > 0.5) {
    const corrected = Math.max(0, scrollEl.scrollTop + drift);
    scrollEl.scrollTop = corrected;
    virtualizer.value.scrollToOffset(corrected, { behavior: "instant" });
  }
}

async function restoreViewportAnchor(anchor: ViewportAnchor, token: number, key: string) {
  const scrollEl = scroller.value;
  if (!scrollEl) return;
  const newIndex = listRows.value.findIndex(
    (row) => row.kind === "message" && row.message.id === anchor.messageId,
  );
  if (newIndex < 0) return;

  restoringAnchor = true;
  userScrolledDuringRestore = false;
  try {
    // Wait for Vue to commit the new container height (totalSize) to the DOM first
    // so setting scrollTop is never clamped by the previous shorter scrollHeight.
    await nextTick();
    if (token !== loadToken || conversationKey() !== key || !scroller.value) return;

    virtualizer.value.getTotalSize();
    const measurement = virtualizer.value.measurementsCache[newIndex];
    const targetScrollTop = computeRestoredScrollTop(
      measurement?.start ?? STATUS_BAR_HEIGHT,
      anchor.offsetFromViewportTop,
    );

    scrollEl.scrollTop = targetScrollTop;
    virtualizer.value.scrollToOffset(targetScrollTop, { behavior: "instant" });

    // Let Vue mount the virtual items around the anchor and measure them, then
    // fine-tune to exact pixel alignment using the real DOM bounding rect.
    await nextTick();
    if (token !== loadToken || conversationKey() !== key || !scroller.value) return;
    if (!userScrolledDuringRestore) {
      alignToMountedAnchor(scrollEl, anchor);
    }

    await nextFrame();
    if (token !== loadToken || conversationKey() !== key || !scroller.value) return;
    if (!userScrolledDuringRestore) {
      alignToMountedAnchor(scrollEl, anchor);
    }

    virtualizer.value.cancelScroll();
    const settledTop = scrollEl.scrollTop;
    lastScrollTop = settledTop;
    viewportTop.value = settledTop;
    updateBottomIndicator();
  } finally {
    restoringAnchor = false;
  }
}

async function load() {
  const key = conversationKey();
  const conversationId = props.conversation?.id;
  const token = ++loadToken;
  initialAbort?.abort();
  initialAbort = null;
  historyAbort?.abort();
  historyAbort = null;
  historyLoading.value = false;
  historyError.value = "";
  initialError.value = "";
  ready.value = false;
  restoringAnchor = false;
  userScrolledDuringRestore = false;
  filterQuery.value = "";
  filterOpen.value = false;
  expandedMetaId.value = null;
  closeLightbox();
  showScrollBottom.value = false;
  lastScrollTop = 0;
  viewportTop.value = 0;

  if (!conversationId) {
    messages.value = [];
    hasMore.value = false;
    nextBeforeId.value = null;
    nextBeforeTime.value = null;
    initialLoading.value = false;
    return;
  }

  messages.value = [];
  hasMore.value = false;
  nextBeforeId.value = null;
  nextBeforeTime.value = null;
  initialLoading.value = true;
  const controller = new AbortController();
  initialAbort = controller;
  const params = new URLSearchParams({
    conversation_id: String(conversationId),
    limit: String(PAGE_SIZE),
  });
  try {
    const page = await api<MessagePage>(`/channels/${props.channelId}/messages?${params}`, {
      signal: controller.signal,
    });
    if (controller.signal.aborted || token !== loadToken || conversationKey() !== key) return;
    messages.value = mergeMessages([], page.messages);
    applyPage(page);
    initialLoading.value = false;
    await scrollToLatest(token);
    if (token !== loadToken || conversationKey() !== key) return;
    ready.value = true;
  } catch (e) {
    if (controller.signal.aborted || token !== loadToken) return;
    initialError.value = (e as Error).message;
  } finally {
    if (token === loadToken) initialLoading.value = false;
  }
}

async function loadOlder() {
  if (
    isFiltering.value ||
    restoringAnchor ||
    !props.conversation ||
    nextBeforeId.value === null ||
    nextBeforeTime.value === null ||
    !canRequestOlder({
      ready: ready.value,
      loadingMore: historyLoading.value,
      hasMore: hasMore.value,
      historyError: historyError.value,
      messageCount: messages.value.length,
    })
  ) {
    return;
  }
  const key = conversationKey();
  const conversationId = props.conversation.id;
  const token = loadToken;
  historyLoading.value = true;
  historyError.value = "";
  if (!scroller.value) {
    historyLoading.value = false;
    return;
  }
  const params = new URLSearchParams({
    conversation_id: String(conversationId),
    limit: String(PAGE_SIZE),
    before_id: String(nextBeforeId.value),
    before_time: nextBeforeTime.value,
  });
  const controller = new AbortController();
  historyAbort = controller;
  try {
    const page = await api<MessagePage>(`/channels/${props.channelId}/messages?${params}`, {
      signal: controller.signal,
    });
    await nextFrame();
    if (
      controller.signal.aborted ||
      token !== loadToken ||
      conversationKey() !== key ||
      props.conversation?.id !== conversationId
    ) {
      return;
    }

    // Capture the user's current anchor message right before prepending so
    // even if they kept scrolling during a slow network request, their view
    // stays pinned on the exact same message after older history is inserted.
    const anchor = captureViewportAnchor();
    const prevCount = messages.value.length;
    const merged = mergeMessages(messages.value, page.messages);
    messages.value = merged;
    applyPage(page);

    if (anchor && merged.length > prevCount) {
      await restoreViewportAnchor(anchor, token, key);
    } else {
      await nextTick();
      updateBottomIndicator();
    }
  } catch (e) {
    if (controller.signal.aborted || token !== loadToken) return;
    if (conversationKey() !== key) return;
    historyError.value = (e as Error).message;
  } finally {
    if (token === loadToken) historyLoading.value = false;
  }
}

function retryOlder() {
  historyError.value = "";
  void loadOlder();
}

function loadAtTop() {
  if (scroller.value && scroller.value.scrollTop < LOAD_THRESHOLD_PX) void loadOlder();
}

function onScroll() {
  const top = scroller.value?.scrollTop ?? 0;
  viewportTop.value = top;
  if (restoringAnchor) {
    lastScrollTop = top;
    updateBottomIndicator();
    return;
  }
  const movedUp = top < lastScrollTop - 1;
  lastScrollTop = top;
  updateBottomIndicator();
  if (movedUp && top < LOAD_THRESHOLD_PX) void loadOlder();
}

function onWheel(event: WheelEvent) {
  if (restoringAnchor) {
    userScrolledDuringRestore = true;
  }
  virtualizer.value.cancelScroll();
  if (event.deltaY < 0) loadAtTop();
}

function onTouchStart() {
  if (restoringAnchor) {
    userScrolledDuringRestore = true;
  }
  virtualizer.value.cancelScroll();
}

function measureRow(element: Element | ComponentPublicInstance | null) {
  if (element instanceof Element) virtualizer.value.measureElement(element);
}

async function copyMessage(message: Message) {
  const ok = await copyText(message.content_text);
  if (ok) {
    copiedId.value = message.id;
    window.clearTimeout(copyResetTimer);
    copyResetTimer = window.setTimeout(() => {
      if (copiedId.value === message.id) copiedId.value = null;
    }, 1800);
  } else {
    ui.warning("剪贴板不可用", "当前浏览器限制了自动复制，请直接划选消息文本。");
  }
}

function toggleMeta(id: number) {
  expandedMetaId.value = expandedMetaId.value === id ? null : id;
}

function kindIcon(kind: MessageVisualKind) {
  if (kind === "image") return ImageIcon;
  if (kind === "voice") return Mic;
  if (kind === "video") return Film;
  if (kind === "file") return FileText;
  if (kind === "link") return Link2;
  if (kind === "quote") return Quote;
  if (kind === "sticker") return Smile;
  return null;
}

watch(isFiltering, async () => {
  await nextTick();
  const top = scroller.value?.scrollTop ?? 0;
  lastScrollTop = top;
  viewportTop.value = top;
  updateBottomIndicator();
});

watch(
  () => [props.channelId, props.conversation?.id] as const,
  load,
  { immediate: true },
);

onUnmounted(() => {
  loadToken += 1;
  window.clearTimeout(copyResetTimer);
  initialAbort?.abort();
  historyAbort?.abort();
});

defineExpose({ reload: load });
</script>

<template>
  <div class="relative flex h-full min-h-0 flex-col overflow-hidden bg-canvas">
    <!-- Conversation Header -->
    <div class="flex shrink-0 items-center justify-between gap-3 border-b border-line bg-surface px-4 py-2.5">
      <div class="min-w-0">
        <div class="flex items-center gap-2">
          <h3 class="truncate text-sm font-semibold text-ink">
            {{ conversation?.display_name || "选择一个会话开始阅读" }}
          </h3>
          <span
            v-if="conversation"
            class="shrink-0 rounded-md border border-line bg-subtle px-1.5 py-0.5 text-[10px] font-medium text-ink-2"
          >
            {{ conversation.is_group ? "群聊" : "私聊" }}
          </span>
        </div>
        <div v-if="conversation" class="mt-0.5 flex items-center gap-2 text-[11px] text-ink-3">
          <span class="truncate font-mono">{{ conversation.username }}</span>
          <span>·</span>
          <span class="tabular shrink-0">已载入 {{ messages.length.toLocaleString() }} 条</span>
          <span>·</span>
          <span class="shrink-0">{{ timezone || "Asia/Shanghai" }}</span>
        </div>
      </div>

      <div v-if="conversation" class="flex shrink-0 items-center gap-1.5">
        <div v-if="filterOpen" class="relative flex items-center">
          <Search class="pointer-events-none absolute left-2.5 h-3.5 w-3.5 text-ink-3" />
          <input
            v-model="filterQuery"
            class="wa-input-sm w-44 pl-7 pr-7 sm:w-56"
            placeholder="筛选已加载消息或发送者..."
          />
          <button
            type="button"
            class="absolute right-1.5 rounded p-0.5 text-ink-3 hover:text-ink"
            aria-label="关闭筛选"
            @click="
              filterQuery = '';
              filterOpen = false;
            "
          >
            <X class="h-3.5 w-3.5" />
          </button>
        </div>
        <button
          v-else
          type="button"
          class="wa-btn-ghost px-2 py-1"
          title="在已加载消息中快速筛选"
          @click="filterOpen = true"
        >
          <Search class="h-3.5 w-3.5" />
          <span class="hidden sm:inline">页内筛选</span>
        </button>

        <button
          type="button"
          class="wa-btn-ghost px-2 py-1"
          title="重新加载最新消息"
          :disabled="initialLoading"
          @click="load"
        >
          <RefreshCw class="h-3.5 w-3.5" :class="initialLoading ? 'animate-spin' : ''" />
        </button>
      </div>
    </div>

    <!-- Active Local Filter Banner -->
    <div
      v-if="isFiltering"
      class="flex shrink-0 items-center justify-between border-b border-accent/20 bg-accent/10 px-4 py-1.5 text-[11px] text-accent"
    >
      <span>
        当前仅在已加载的 <strong class="tabular">{{ messages.length }}</strong> 条消息中筛选：命中
        <strong class="tabular">{{ visibleMessages.length }}</strong> 条（清空筛选可继续上滑加载更早历史）
      </span>
      <button type="button" class="font-medium underline" @click="filterQuery = ''">清空</button>
    </div>

    <!-- Floating Date Pill -->
    <Transition name="fade">
      <div
        v-if="floatingDate && messages.length && !initialLoading"
        class="pointer-events-none absolute left-1/2 top-14 z-10 -translate-x-1/2"
      >
        <div
          class="rounded-full border border-line bg-elevated/90 px-3 py-0.5 text-[11px] font-medium text-ink-2 shadow-hairline backdrop-blur"
        >
          {{ floatingDate }}
        </div>
      </div>
    </Transition>

    <!-- Virtual Scroll Area -->
    <div
      ref="scroller"
      class="archive-canvas-dots relative flex-1 overflow-y-auto px-4 scroll-thin [overflow-anchor:none] sm:px-6"
      tabindex="0"
      aria-label="归档消息流"
      @scroll.passive="onScroll"
      @wheel.passive="onWheel"
      @touchstart.passive="onTouchStart"
      @keydown.up="loadAtTop"
      @keydown.page-up="loadAtTop"
      @keydown.home="loadAtTop"
    >
      <div v-if="initialLoading" class="flex h-full flex-col items-center justify-center gap-2.5">
        <span class="h-5 w-5 animate-spin rounded-full border-2 border-line-strong border-t-accent" />
        <span class="text-xs text-ink-3">正在加载归档消息...</span>
      </div>

      <div
        v-else-if="initialError"
        class="flex h-full flex-col items-center justify-center gap-3 text-center"
      >
        <AlertCircle class="h-6 w-6 text-danger" />
        <div class="text-xs text-danger">消息加载失败：{{ initialError }}</div>
        <button type="button" class="wa-btn" @click="load">
          <RefreshCw class="h-3.5 w-3.5" />
          重试
        </button>
      </div>

      <div
        v-else-if="!conversation"
        class="flex h-full flex-col items-center justify-center gap-2 text-center text-ink-3"
      >
        <MessageSquare class="h-7 w-7 opacity-40" />
        <div class="text-xs">从左侧白名单选择一个会话查看归档记录</div>
      </div>

      <div
        v-else-if="!visibleMessages.length"
        class="flex h-full flex-col items-center justify-center gap-2 text-center text-ink-3"
      >
        <MessageSquare class="h-7 w-7 opacity-40" />
        <div class="text-xs">
          {{ isFiltering ? "当前已加载消息中没有匹配项" : "该会话暂无归档消息" }}
        </div>
      </div>

      <div v-else class="mx-auto max-w-3xl">
        <!-- Fixed-Height Top Status Header (kept outside virtualized keys so scroll anchoring targets real messages) -->
        <div class="flex h-11 items-center justify-center gap-2 text-[11px] text-ink-3">
          <template v-if="isFiltering">
            <span>仅显示页内筛选结果</span>
          </template>
          <template v-else-if="historyLoading">
            <Loader2 class="h-3.5 w-3.5 animate-spin text-accent" />
            <span>正在加载更早归档...</span>
          </template>
          <template v-else-if="historyError">
            <span class="text-danger">加载更早消息失败：{{ historyError }}</span>
            <button type="button" class="wa-btn px-2 py-0.5 text-[11px]" @click="retryOlder">
              重试
            </button>
          </template>
          <template v-else-if="!hasMore">
            <span class="rounded-full border border-line bg-surface px-3 py-0.5 text-[10px]">
              已到达最早归档消息
            </span>
          </template>
          <template v-else>
            <button
              type="button"
              class="rounded-full border border-line bg-surface px-3 py-0.5 text-[10px] text-ink-2 transition-colors hover:border-accent/40 hover:text-accent"
              @click="loadOlder"
            >
              上滑或点击加载更早消息
            </button>
          </template>
        </div>

        <!-- Virtualized Date & Message List -->
        <div :style="{ height: `${totalSize}px`, position: 'relative', width: '100%' }">
          <div
            v-for="item in virtualRows"
            :key="item.key"
            :ref="measureRow"
            :data-index="item.index"
            :data-message-id="item.row?.kind === 'message' ? item.row.message.id : undefined"
            :style="{
              position: 'absolute',
              top: '0',
              left: '0',
              width: '100%',
              transform: `translateY(${item.start - STATUS_BAR_HEIGHT}px)`,
            }"
          >
            <!-- Date Separator -->
            <template v-if="item.row?.kind === 'date'">
              <div class="flex items-center gap-3 py-3.5">
                <div class="h-px flex-1 bg-line" />
                <span class="rounded-full bg-subtle px-2.5 py-0.5 text-[10.5px] font-medium text-ink-3">
                  {{ item.row.label }}
                </span>
                <div class="h-px flex-1 bg-line" />
              </div>
            </template>

            <!-- Message Row -->
            <template v-else-if="item.row?.kind === 'message'">
              <!-- System / Recalled Pill -->
              <div
                v-if="isSystemMessage(item.row.message)"
                class="flex justify-center py-2"
              >
                <div
                  class="max-w-[85%] rounded-full border border-line bg-subtle/90 px-3 py-1 text-center text-[11px] text-ink-3"
                  :title="formatAbsolute(item.row.message.create_time, { timeZone: timezone, seconds: true })"
                >
                  {{ classifyMessage(item.row.message).body }}
                </div>
              </div>

              <!-- Standard / Rich Chat Bubble -->
              <div
                v-else
                class="group flex items-start gap-2.5"
                :class="[
                  item.row.message.is_self ? 'flex-row-reverse' : '',
                  item.row.grouped ? 'pb-1.5' : 'pt-2 pb-1.5',
                ]"
              >
                <!-- Avatar or Indent -->
                <div class="w-8 shrink-0">
                  <div
                    v-if="!item.row.grouped"
                    class="flex h-8 w-8 items-center justify-center rounded-lg text-xs font-semibold"
                    :class="
                      item.row.message.is_self
                        ? 'border border-accent/25 bg-accent/10 text-accent'
                        : senderAvatarClass(item.row.message.sender_username || item.row.message.sender_display_name)
                    "
                  >
                    {{ (item.row.message.sender_display_name || item.row.message.sender_username || "?").slice(0, 1) }}
                  </div>
                </div>

                <!-- Bubble Column -->
                <div
                  class="flex min-w-0 max-w-[78%] flex-col"
                  :class="item.row.message.is_self ? 'items-end' : 'items-start'"
                >
                  <div
                    v-if="!item.row.grouped"
                    class="mb-1 flex items-center gap-2 text-[11px] text-ink-3"
                    :class="item.row.message.is_self ? 'flex-row-reverse' : ''"
                  >
                    <span class="max-w-[200px] truncate font-medium text-ink-2">
                      {{ item.row.message.sender_display_name || item.row.message.sender_username }}
                    </span>
                    <span
                      class="tabular shrink-0 text-[10.5px]"
                      :title="formatAbsolute(item.row.message.create_time, { timeZone: timezone, seconds: true })"
                    >
                      {{ formatClock(item.row.message.create_time, timezone) }}
                    </span>
                  </div>

                  <div
                    class="flex items-center gap-1.5"
                    :class="item.row.message.is_self ? 'flex-row-reverse' : ''"
                  >
                    <!-- Bubble Surface -->
                    <div
                      class="relative rounded-2xl border text-[13.5px] leading-relaxed shadow-hairline"
                      :class="[
                        hasImagePresentation(item.row.message) ? 'p-2' : 'px-3.5 py-2',
                        item.row.message.is_self
                          ? 'rounded-tr-sm border-bubble-out-line bg-bubble-out text-bubble-out-ink'
                          : 'rounded-tl-sm border-line bg-bubble-in text-ink',
                      ]"
                    >
                      <template v-if="hasImagePresentation(item.row.message)">
                        <ChatMediaCard
                          :items="messageMedia(item.row.message)"
                          :legacy-image="messageMedia(item.row.message).length === 0"
                          :sender-name="item.row.message.sender_display_name || item.row.message.sender_username || '未知发送者'"
                          :is-self="item.row.message.is_self"
                          :caption="classifyMessage(item.row.message).body"
                          @open-preview="openLightbox"
                        />
                      </template>
                      <template v-else>
                        <div
                          v-if="classifyMessage(item.row.message).tag"
                          class="mb-1 inline-flex items-center gap-1 rounded-md border border-current/15 bg-current/5 px-1.5 py-0.5 text-[10px] font-medium opacity-80"
                        >
                          <component
                            :is="kindIcon(classifyMessage(item.row.message).kind)"
                            v-if="kindIcon(classifyMessage(item.row.message).kind)"
                            class="h-3 w-3"
                          />
                          <span>{{ classifyMessage(item.row.message).tag }}</span>
                        </div>
                        <div class="whitespace-pre-wrap break-words">
                          {{ classifyMessage(item.row.message).body || item.row.message.content_text }}
                        </div>
                      </template>
                    </div>

                    <!-- Hover Utility Controls -->
                    <div
                      class="flex shrink-0 items-center gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100"
                    >
                      <button
                        type="button"
                        class="rounded-md p-1 text-ink-3 transition-colors hover:bg-subtle hover:text-ink"
                        title="复制文本"
                        @click="copyMessage(item.row.message)"
                      >
                        <Check v-if="copiedId === item.row.message.id" class="h-3.5 w-3.5 text-ok" />
                        <Copy v-else class="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        class="rounded-md p-1 text-ink-3 transition-colors hover:bg-subtle hover:text-ink"
                        title="查看消息元数据"
                        @click="toggleMeta(item.row.message.id)"
                      >
                        <Info class="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>

                  <!-- Optional Inline Metadata Strip -->
                  <div
                    v-if="expandedMetaId === item.row.message.id"
                    class="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 rounded-lg border border-line bg-surface px-2.5 py-1.5 font-mono text-[10.5px] text-ink-2 shadow-hairline"
                  >
                    <span>时间: {{ formatAbsolute(item.row.message.create_time, { timeZone: timezone, seconds: true }) }}</span>
                    <span>类型: {{ item.row.message.msg_type }}</span>
                    <span>ID: #{{ item.row.message.id }}</span>
                    <span v-if="item.row.message.server_id">ServerID: {{ item.row.message.server_id }}</span>
                    <span>发送者: {{ item.row.message.sender_username }}</span>
                    <template v-for="media in messageMedia(item.row.message)" :key="media.key">
                      <span>媒体状态: {{ media.info.label }}</span>
                      <span v-if="media.mimeType">MIME: {{ media.mimeType }}</span>
                      <span v-if="media.sizeBytes">大小: {{ formatByteSize(media.sizeBytes) }}</span>
                      <span v-if="media.width && media.height">尺寸: {{ media.width }}×{{ media.height }}</span>
                      <span v-if="media.sha256">SHA256: {{ media.sha256.slice(0, 12) }}</span>
                    </template>
                  </div>
                </div>
              </div>
            </template>
          </div>
        </div>
      </div>
    </div>

    <!-- Scroll-to-Bottom Floating Action Button -->
    <Transition name="fade">
      <button
        v-if="showScrollBottom && messages.length"
        type="button"
        class="absolute bottom-5 right-5 z-20 inline-flex items-center gap-1.5 rounded-full border border-line bg-elevated px-3 py-1.5 text-xs font-medium text-ink shadow-popover transition-transform hover:-translate-y-0.5 hover:border-accent/40 hover:text-accent"
        @click="jumpToLatest"
      >
        <ArrowDown class="h-3.5 w-3.5" />
        <span>回到最新</span>
      </button>
    </Transition>
    <!-- Accessible Image Preview Lightbox -->
    <ImageLightbox
      :open="lightboxOpen"
      :items="lightboxItems"
      :active-key="lightboxActiveKey"
      :timezone="timezone"
      @close="closeLightbox"
      @select="(key) => (lightboxActiveKey = key)"
    />
  </div>
</template>
