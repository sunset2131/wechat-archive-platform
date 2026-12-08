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
import { RouterLink } from "vue-router";
import { useVirtualizer } from "@tanstack/vue-virtual";
import {
  AlertCircle,
  ArrowDown,
  Check,
  Copy,
  Download,
  Filter,
  Info,
  Loader2,
  MessageSquare,
  RefreshCw,
  Regex,
  X,
} from "lucide-vue-next";
import { api } from "../api";
import type {
  Conversation,
  Message,
  MessageFilterParams,
  MessagePage,
} from "../types";
import {
  buildChatRows,
  canRequestOlder,
  classifyMessage,
  computeRestoredScrollTop,
  isSystemMessage,
  mergeMessages,
  selectAnchorMessage,
  senderAvatarClass,
} from "../chat";
import { classifyMobileOfficeMessage } from "../mobileOffice";
import { isMobileOfficeSource, type ResolvedAccountSource } from "../source";
import {
  accumulateScopedSenderSuggestions,
  buildMessagesQueryParams,
  cloneFilterDraft,
  countActiveMessageFilters,
  createEmptyFilterDraft,
  describeMessageFilters,
  formatMessageQueryError,
  getActiveChannelContentRegex,
  hasActiveMessageFilters,
  hasDraftFilterValues,
  normalizeMessageFilters,
  serializeChannelVisibilityRule,
  serializeMessageFilters,
  type MessageFilterDraft,
  type SenderSuggestion,
} from "../messageFilters";
import { copyText } from "../clipboard";
import { closeAllTransientOverlays } from "../modal";
import { clearElementInert, markElementInert } from "../motion";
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
import ChatMessageBody from "./ChatMessageBody.vue";
import ImageLightbox from "./ImageLightbox.vue";
import MessageFilterForm from "./MessageFilterForm.vue";

const props = defineProps<{
  channelId: number;
  conversation: Conversation | null;
  timezone?: string;
  channelContentRegexEnabled?: boolean;
  channelContentRegex?: string | null;
  channelVisibilityVersion?: number | null;
  sourceType?: ResolvedAccountSource;
}>();

const sourceUnresolved = computed(() => props.sourceType === null);
const mediaPresentationEnabled = computed(
  () => !sourceUnresolved.value && !isMobileOfficeSource(props.sourceType),
);
const mobileOfficeSource = computed(() => isMobileOfficeSource(props.sourceType));

function classifyForSource(message: Message) {
  return mobileOfficeSource.value
    ? classifyMobileOfficeMessage(message)
    : classifyMessage(message);
}

const emit = defineEmits<{
  "filters-change": [payload: { draft: MessageFilterDraft; filters: MessageFilterParams }];
  "open-export": [];
}>();

interface ViewportAnchor {
  messageId: number;
  offsetFromViewportTop: number;
}

const PAGE_SIZE = 50;
const STATUS_BAR_HEIGHT = 48;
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
const filterDraft = ref<MessageFilterDraft>(createEmptyFilterDraft());
const appliedDraft = ref<MessageFilterDraft>(createEmptyFilterDraft());
const appliedFilters = ref<MessageFilterParams>({});
const filterValidationError = ref("");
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

const hasActiveFilters = computed(() => hasActiveMessageFilters(appliedFilters.value));
const activeFilterCount = computed(() => countActiveMessageFilters(appliedFilters.value));
const activeFilterBadges = computed(() =>
  describeMessageFilters(appliedFilters.value, props.timezone),
);
const activeChannelRule = computed(() =>
  getActiveChannelContentRegex({
    content_regex_enabled: props.channelContentRegexEnabled,
    content_regex: props.channelContentRegex,
  }),
);
const channelRuleSignature = computed(() =>
  serializeChannelVisibilityRule({
    content_regex_enabled: props.channelContentRegexEnabled,
    content_regex: props.channelContentRegex,
    visibility_version: props.channelVisibilityVersion ?? undefined,
  }),
);
const appliedFilterSignature = computed(() => serializeMessageFilters(appliedFilters.value));
const appliedQuerySignature = computed(
  () => `${channelRuleSignature.value}|${appliedFilterSignature.value}`,
);
const hasDraftOrAppliedFilters = computed(
  () => hasActiveFilters.value || hasDraftFilterValues(filterDraft.value),
);

const senderSuggestions = shallowRef<SenderSuggestion[]>([]);
let senderSuggestionsScopeKey = "";

const visibleMessages = computed(() => messages.value);
const listRows = computed(() =>
  buildChatRows(visibleMessages.value, props.timezone).filter((row) => row.kind !== "status"),
);

const resolvedMediaMap = computed(() => {
  const map = new Map<number, ResolvedImageMedia[]>();
  // Mobile Office never exposes attachments: no media card, lightbox item, or
  // media metadata row may be derived from its archived type placeholders.
  // An unresolved channel source likewise disables every WeChat media action.
  if (!mediaPresentationEnabled.value) return map;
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
    const classified = classifyForSource(msg);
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
  if (!mediaPresentationEnabled.value) return false;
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

function toggleFilterPanel() {
  filterValidationError.value = "";
  if (filterOpen.value) {
    closeAllTransientOverlays({ restoreFocus: false });
  }
  filterOpen.value = !filterOpen.value;
}

function closeFilterPanel() {
  closeAllTransientOverlays({ restoreFocus: false });
  filterOpen.value = false;
}

function onFilterPanelBeforeLeave(el: Element) {
  closeAllTransientOverlays({ restoreFocus: false });
  markElementInert(el);
}

function closeOverlays() {
  closeLightbox();
  closeAllTransientOverlays({ restoreFocus: false });
}

function emitFiltersChange() {
  emit("filters-change", {
    draft: cloneFilterDraft(appliedDraft.value),
    filters: { ...appliedFilters.value },
  });
}

function updateFilterDraft(nextDraft: MessageFilterDraft) {
  filterDraft.value = nextDraft;
  if (filterValidationError.value) {
    filterValidationError.value = "";
  }
}

const virtualizer = useVirtualizer(
  computed(() => {
    const items = listRows.value;
    return {
      count: items.length,
      getScrollElement: () => scroller.value,
      estimateSize: (index: number) => {
        const row = items[index];
        if (!row || row.kind === "date") return 48;
        return estimateMessageRowHeight(row.message, row.grouped, {
          plainText: mobileOfficeSource.value,
        });
      },
      getItemKey: (index: number) => items[index]?.key ?? index,
      overscan: 10,
      scrollMargin: STATUS_BAR_HEIGHT,
      paddingStart: 12,
      paddingEnd: 24,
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

function senderScopeKey(
  channelId = props.channelId,
  conversationId = props.conversation?.id,
  ruleSignature = channelRuleSignature.value,
) {
  const base = conversationKey(channelId, conversationId);
  if (!base) return "";
  return `${base}|${ruleSignature}`;
}

function resetSenderSuggestionsForScope(nextScopeKey: string) {
  senderSuggestionsScopeKey = nextScopeKey;
  senderSuggestions.value = [];
}

function recordLoadedSenders(requestScopeKey: string, pageMessages: readonly Message[]) {
  const currentScope = senderScopeKey();
  if (!currentScope || currentScope !== senderSuggestionsScopeKey) return;
  senderSuggestions.value = accumulateScopedSenderSuggestions({
    currentScopeKey: senderSuggestionsScopeKey,
    requestScopeKey,
    existing: senderSuggestions.value,
    incomingMessages: pageMessages,
  });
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

async function scrollToLatest(token: number, querySignature = appliedQuerySignature.value) {
  await nextTick();
  if (token !== loadToken || appliedQuerySignature.value !== querySignature) return;
  virtualizer.value.scrollToEnd({ behavior: "instant" });
  await nextTick();
  await nextFrame();
  if (token !== loadToken || appliedQuerySignature.value !== querySignature) return;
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

async function restoreViewportAnchor(
  anchor: ViewportAnchor,
  token: number,
  key: string,
  querySignature: string,
) {
  const scrollEl = scroller.value;
  if (!scrollEl) return;
  const newIndex = listRows.value.findIndex(
    (row) => row.kind === "message" && row.message.id === anchor.messageId,
  );
  if (newIndex < 0) return;

  restoringAnchor = true;
  userScrolledDuringRestore = false;
  try {
    await nextTick();
    if (
      token !== loadToken ||
      conversationKey() !== key ||
      appliedQuerySignature.value !== querySignature ||
      !scroller.value
    ) {
      return;
    }

    virtualizer.value.getTotalSize();
    const measurement = virtualizer.value.measurementsCache[newIndex];
    const targetScrollTop = computeRestoredScrollTop(
      measurement?.start ?? STATUS_BAR_HEIGHT,
      anchor.offsetFromViewportTop,
    );

    scrollEl.scrollTop = targetScrollTop;
    virtualizer.value.scrollToOffset(targetScrollTop, { behavior: "instant" });

    await nextTick();
    if (
      token !== loadToken ||
      conversationKey() !== key ||
      appliedQuerySignature.value !== querySignature ||
      !scroller.value
    ) {
      return;
    }
    if (!userScrolledDuringRestore) {
      alignToMountedAnchor(scrollEl, anchor);
    }

    await nextFrame();
    if (
      token !== loadToken ||
      conversationKey() !== key ||
      appliedQuerySignature.value !== querySignature ||
      !scroller.value
    ) {
      return;
    }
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

function resetStreamState() {
  loadToken += 1;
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
  expandedMetaId.value = null;
  closeLightbox();
  showScrollBottom.value = false;
  lastScrollTop = 0;
  viewportTop.value = 0;
  messages.value = [];
  hasMore.value = false;
  nextBeforeId.value = null;
  nextBeforeTime.value = null;
  if (scroller.value) {
    scroller.value.scrollTop = 0;
  }
  virtualizer.value.cancelScroll();
  virtualizer.value.scrollToOffset(0, { behavior: "instant" });
  virtualizer.value.measure();
  return loadToken;
}

async function fetchInitialPage() {
  const key = conversationKey();
  const scopeKey = senderScopeKey();
  const conversationId = props.conversation?.id;
  const token = resetStreamState();
  const querySignature = appliedQuerySignature.value;

  if (!conversationId) {
    initialLoading.value = false;
    return;
  }

  initialLoading.value = true;
  const controller = new AbortController();
  initialAbort = controller;
  const params = buildMessagesQueryParams({
    conversationId,
    limit: PAGE_SIZE,
    filters: appliedFilters.value,
  });
  try {
    const page = await api<MessagePage>(`/channels/${props.channelId}/messages?${params}`, {
      signal: controller.signal,
    });
    if (
      controller.signal.aborted ||
      token !== loadToken ||
      conversationKey() !== key ||
      appliedQuerySignature.value !== querySignature
    ) {
      return;
    }
    messages.value = mergeMessages([], page.messages);
    recordLoadedSenders(scopeKey, page.messages);
    applyPage(page);
    initialLoading.value = false;
    await scrollToLatest(token, querySignature);
    if (
      token !== loadToken ||
      conversationKey() !== key ||
      appliedQuerySignature.value !== querySignature
    ) {
      return;
    }
    ready.value = true;
  } catch (e) {
    if (controller.signal.aborted || token !== loadToken) return;
    if (conversationKey() !== key || appliedQuerySignature.value !== querySignature) return;
    initialError.value = formatMessageQueryError(e, "load");
  } finally {
    if (token === loadToken) initialLoading.value = false;
  }
}

async function load() {
  await fetchInitialPage();
}

function resetFiltersAndLoad() {
  closeAllTransientOverlays({ restoreFocus: false });
  resetSenderSuggestionsForScope(senderScopeKey());
  filterDraft.value = createEmptyFilterDraft();
  appliedDraft.value = createEmptyFilterDraft();
  appliedFilters.value = {};
  filterValidationError.value = "";
  filterOpen.value = false;
  emitFiltersChange();
  void fetchInitialPage();
}

function reloadForChannelRuleChange() {
  closeAllTransientOverlays({ restoreFocus: false });
  resetSenderSuggestionsForScope(senderScopeKey());
  void fetchInitialPage();
}

function applyArchiveFilters() {
  const normalized = normalizeMessageFilters(filterDraft.value, props.timezone);
  if (!normalized.ok) {
    filterValidationError.value = normalized.error;
    return;
  }
  closeAllTransientOverlays({ restoreFocus: false });
  filterValidationError.value = "";
  appliedFilters.value = normalized.filters;
  appliedDraft.value = cloneFilterDraft(filterDraft.value);
  emitFiltersChange();
  void fetchInitialPage();
}

function clearArchiveFilters(closePanel = false) {
  const hadActive = hasActiveFilters.value;
  if (closePanel) {
    closeAllTransientOverlays({ restoreFocus: false });
  }
  filterDraft.value = createEmptyFilterDraft();
  appliedDraft.value = createEmptyFilterDraft();
  appliedFilters.value = {};
  filterValidationError.value = "";
  if (closePanel) filterOpen.value = false;
  emitFiltersChange();
  if (hadActive) {
    void fetchInitialPage();
  }
}

function removeFilterCriterion(key: keyof MessageFilterParams) {
  filterDraft.value = {
    ...filterDraft.value,
    [key]: "",
  };
  applyArchiveFilters();
}

function filterBySenderUsername(username: string) {
  const trimmed = username.trim();
  if (!trimmed) return;
  filterDraft.value = {
    ...filterDraft.value,
    sender_username: trimmed,
  };
  filterOpen.value = true;
  applyArchiveFilters();
}

async function loadOlder() {
  if (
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
  const scopeKey = senderScopeKey();
  const conversationId = props.conversation.id;
  const token = loadToken;
  const querySignature = appliedQuerySignature.value;
  historyLoading.value = true;
  historyError.value = "";
  if (!scroller.value) {
    historyLoading.value = false;
    return;
  }
  const params = buildMessagesQueryParams({
    conversationId,
    limit: PAGE_SIZE,
    beforeId: nextBeforeId.value,
    beforeTime: nextBeforeTime.value,
    filters: appliedFilters.value,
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
      props.conversation?.id !== conversationId ||
      appliedQuerySignature.value !== querySignature
    ) {
      return;
    }

    const anchor = captureViewportAnchor();
    const prevCount = messages.value.length;
    const merged = mergeMessages(messages.value, page.messages);
    messages.value = merged;
    recordLoadedSenders(scopeKey, page.messages);
    applyPage(page);

    if (anchor && merged.length > prevCount) {
      await restoreViewportAnchor(anchor, token, key, querySignature);
    } else {
      await nextTick();
      updateBottomIndicator();
    }
  } catch (e) {
    if (controller.signal.aborted || token !== loadToken) return;
    if (conversationKey() !== key || appliedQuerySignature.value !== querySignature) return;
    historyError.value = formatMessageQueryError(e, "older");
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

watch(
  [() => props.channelId, () => props.conversation?.id, channelRuleSignature] as const,
  ([nextChannelId, nextConversationId], prev) => {
    const scopeChanged = !prev || prev[0] !== nextChannelId || prev[1] !== nextConversationId;
    if (scopeChanged) {
      resetFiltersAndLoad();
      return;
    }
    reloadForChannelRuleChange();
  },
  { immediate: true },
);

onUnmounted(() => {
  loadToken += 1;
  window.clearTimeout(copyResetTimer);
  initialAbort?.abort();
  historyAbort?.abort();
});

defineExpose({
  reload: load,
  closeOverlays,
  getActiveFilterState: () => ({
    draft: cloneFilterDraft(appliedDraft.value),
    filters: { ...appliedFilters.value },
  }),
});
</script>

<template>
  <div class="relative flex h-full min-h-0 flex-col overflow-hidden bg-surface">
    <!-- Conversation Header -->
    <div class="flex shrink-0 items-center justify-between gap-3 border-b border-outline-variant/50 bg-surface-lowest px-4 py-3 sm:px-5">
      <div class="min-w-0">
        <div class="flex items-center gap-2">
          <h3 class="md-title-md truncate text-on-surface">
            {{ conversation?.display_name || "选择一个会话开始阅读" }}
          </h3>
          <span
            v-if="conversation"
            class="shrink-0 rounded-full px-2.5 py-0.5 text-[10.5px] font-semibold"
            :class="
              conversation.is_group
                ? 'bg-tertiary-container text-on-tertiary-container'
                : 'bg-secondary-container text-on-secondary-container'
            "
          >
            {{ conversation.is_group ? "群聊" : "私聊" }}
          </span>
        </div>
        <div v-if="conversation" class="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11.5px] text-on-surface-variant">
          <span class="max-w-[200px] truncate font-mono">{{ conversation.username }}</span>
          <span>·</span>
          <span class="tabular shrink-0">已载入 {{ messages.length.toLocaleString() }} 条</span>
          <span>·</span>
          <span class="shrink-0 font-mono text-[11px]">{{ timezone || "Asia/Shanghai" }}</span>
        </div>
      </div>

      <div v-if="conversation" class="flex shrink-0 items-center gap-1.5">
        <button
          type="button"
          class="md-btn-sm"
          :class="filterOpen || hasActiveFilters ? 'md-btn-tonal' : 'md-btn-subtle'"
          :aria-expanded="filterOpen"
          aria-controls="chat-archive-filter-panel"
          title="按正文、正则、发送者、类型与时间范围在服务端筛选归档消息"
          @click="toggleFilterPanel"
        >
          <Filter class="h-3.5 w-3.5" />
          <span>筛选归档</span>
          <span
            v-if="activeFilterCount > 0"
            class="tabular rounded-full bg-primary px-1.5 py-0.5 font-mono text-[10px] font-bold text-on-primary"
          >
            {{ activeFilterCount }}
          </span>
        </button>

        <button
          v-if="hasActiveFilters"
          type="button"
          class="md-btn-text md-btn-sm"
          title="清除当前服务端筛选条件"
          @click="clearArchiveFilters(false)"
        >
          <X class="h-3.5 w-3.5" />
          <span class="hidden sm:inline">清除</span>
        </button>

        <button
          type="button"
          class="md-icon-btn h-8 w-8"
          title="重新加载最新消息"
          aria-label="重新加载最新消息"
          :disabled="initialLoading"
          @click="load"
        >
          <RefreshCw class="h-4 w-4" :class="initialLoading ? 'animate-spin' : ''" />
        </button>
      </div>
    </div>

    <!-- Active Channel Visibility Rule Notice (coexists with ad-hoc filters) -->
    <div
      v-if="activeChannelRule"
      data-testid="channel-visibility-rule-banner"
      class="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-primary/15 bg-primary-container/50 px-4 py-2 text-[12px] text-on-primary-container sm:px-5"
    >
      <div class="flex min-w-0 flex-wrap items-center gap-1.5">
        <Regex class="h-3.5 w-3.5 shrink-0 text-primary" />
        <span class="shrink-0 font-semibold">已启用通道可见性规则：</span>
        <code
          class="max-w-full truncate rounded-full bg-surface-lowest/90 px-2.5 py-0.5 font-mono text-[11px] font-medium text-on-surface shadow-m3-1 sm:max-w-[340px]"
          :title="activeChannelRule"
        >
          {{ activeChannelRule }}
        </code>
        <span class="text-[11.5px] opacity-85">
          {{
            hasActiveFilters
              ? "与下方临时筛选取交集（AND），仅进一步缩小可见范围。"
              : "仅读取时过滤，全白名单消息照常归档；临时筛选将与其取交集。"
          }}
        </span>
      </div>
      <RouterLink
        :to="`/channels/${channelId}/edit`"
        class="shrink-0 text-[11.5px] font-bold text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
      >
        调整规则
      </RouterLink>
    </div>

    <!-- Collapsible Server-Side Archive Filter Panel -->
    <Transition
      name="m3-panel-reveal"
      @before-leave="onFilterPanelBeforeLeave"
      @enter="clearElementInert"
    >
      <form
        v-if="conversation && filterOpen"
        id="chat-archive-filter-panel"
        class="shrink-0 border-b border-outline-variant/55 bg-surface-low px-4 py-3.5 sm:px-5"
        @submit.prevent="applyArchiveFilters"
      >
        <MessageFilterForm
          :model-value="filterDraft"
          :timezone="timezone"
          :sender-suggestions="senderSuggestions"
          :disabled="initialLoading"
          :validation-error="filterValidationError"
          compact
          id-prefix="chat-archive-filter"
          @update:model-value="updateFilterDraft"
        />
        <div class="mt-3 flex flex-wrap items-center justify-between gap-2">
          <span class="text-[11.5px] text-on-surface-variant">
            服务端逐页返回全部匹配归档；切换条件将重置游标与滚动位置。
          </span>
          <div class="flex flex-wrap items-center gap-2">
            <button
              v-if="hasDraftOrAppliedFilters"
              type="button"
              class="md-btn-text md-btn-sm"
              :disabled="initialLoading"
              @click="clearArchiveFilters(false)"
            >
              清除筛选
            </button>
            <button
              type="button"
              class="md-btn-subtle md-btn-sm"
              @click="closeFilterPanel"
            >
              收起
            </button>
            <button
              type="submit"
              class="md-btn-filled md-btn-sm"
              :disabled="initialLoading"
            >
              <Filter class="h-3.5 w-3.5" />
              应用筛选
            </button>
          </div>
        </div>
      </form>
    </Transition>

    <!-- Active Server-Side Filter Summary Banner -->
    <Transition name="m3-panel-reveal" @before-leave="markElementInert" @enter="clearElementInert">
      <div
        v-if="conversation && hasActiveFilters"
        class="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-primary/15 bg-secondary-container/75 px-4 py-2 text-[12px] text-on-secondary-container sm:px-5"
      >
        <div class="flex min-w-0 flex-wrap items-center gap-1.5">
          <span class="font-semibold">已启用服务端归档筛选：</span>
          <span
            v-for="badge in activeFilterBadges"
            :key="badge.key"
            class="inline-flex items-center gap-1 rounded-full bg-surface-lowest/90 px-2.5 py-0.5 text-[11px] font-medium text-on-surface shadow-m3-1"
          >
            <span class="text-on-surface-variant">{{ badge.label }}:</span>
            <span class="max-w-[180px] truncate font-mono">{{ badge.value }}</span>
            <button
              type="button"
              class="ml-0.5 rounded-full p-0.5 text-on-surface-variant hover:bg-on-surface/10 hover:text-on-surface"
              :aria-label="`移除筛选条件 ${badge.label}`"
              @click="removeFilterCriterion(badge.key)"
            >
              <X class="h-3 w-3" />
            </button>
          </span>
          <span class="tabular text-[11.5px] opacity-80">
            （当前已载入 {{ messages.length.toLocaleString() }} 条{{ hasMore ? "，上滑可继续翻页" : "" }}）
          </span>
        </div>
        <div class="flex shrink-0 items-center gap-2">
          <button
            type="button"
            class="inline-flex items-center gap-1 rounded-full bg-surface-lowest/90 px-2.5 py-1 text-[11.5px] font-semibold text-primary transition-colors hover:bg-surface-lowest"
            @click="emit('open-export')"
          >
            <Download class="h-3 w-3" />
            导出此筛选范围
          </button>
          <button
            type="button"
            class="font-bold text-primary hover:underline"
            @click="clearArchiveFilters(true)"
          >
            清除全部
          </button>
        </div>
      </div>
    </Transition>

    <!-- Message Viewport Wrapper (anchors floating date pill & scroll FAB accurately below header) -->
    <div class="relative flex min-h-0 flex-1 flex-col overflow-hidden">
      <!-- Floating Date Pill -->
      <Transition name="m3-fade">
        <div
          v-if="floatingDate && messages.length && !initialLoading"
          class="pointer-events-none absolute left-1/2 top-2.5 z-10 -translate-x-1/2"
        >
          <div
            class="rounded-full bg-surface-high/95 px-3.5 py-1 text-[11.5px] font-semibold text-on-surface-variant shadow-m3-1 backdrop-blur"
          >
            {{ floatingDate }}
          </div>
        </div>
      </Transition>

      <!-- Virtual Scroll Message Area -->
      <div
        ref="scroller"
        class="m3-chat-canvas relative flex-1 overflow-x-hidden overflow-y-auto px-3.5 scroll-thin [overflow-anchor:none] sm:px-6"
        tabindex="0"
        aria-label="归档消息流"
        @scroll.passive="onScroll"
        @wheel.passive="onWheel"
        @touchstart.passive="onTouchStart"
        @keydown.up="loadAtTop"
        @keydown.page-up="loadAtTop"
        @keydown.home="loadAtTop"
      >
      <!-- Initial Loading -->
      <div v-if="initialLoading" class="flex h-full flex-col items-center justify-center gap-3">
        <span class="h-6 w-6 animate-spin rounded-full border-2 border-outline-variant border-t-primary" />
        <span class="text-[13px] text-on-surface-variant">正在加载归档消息...</span>
      </div>

      <!-- Initial Error -->
      <div
        v-else-if="initialError"
        class="flex h-full flex-col items-center justify-center gap-3 p-6 text-center"
      >
        <div class="flex h-12 w-12 items-center justify-center rounded-[16px] bg-error-container text-on-error-container">
          <AlertCircle class="h-6 w-6" />
        </div>
        <div class="text-[13.5px] font-semibold text-error">消息加载失败：{{ initialError }}</div>
        <div class="flex flex-wrap items-center justify-center gap-2">
          <button type="button" class="md-btn-tonal md-btn-sm" @click="load">
            <RefreshCw class="h-3.5 w-3.5" />
            重试
          </button>
          <button
            v-if="hasActiveFilters && !filterOpen"
            type="button"
            class="md-btn-subtle md-btn-sm"
            @click="filterOpen = true"
          >
            <Filter class="h-3.5 w-3.5" />
            修改筛选条件
          </button>
          <button
            v-if="hasActiveFilters"
            type="button"
            class="md-btn-text md-btn-sm"
            @click="clearArchiveFilters(false)"
          >
            清除筛选
          </button>
        </div>
      </div>

      <!-- No Conversation Selected -->
      <div
        v-else-if="!conversation"
        class="flex h-full flex-col items-center justify-center gap-3 p-6 text-center text-on-surface-variant"
      >
        <div class="flex h-14 w-14 items-center justify-center rounded-[20px] bg-surface-container">
          <MessageSquare class="h-6 w-6" />
        </div>
        <div class="md-title-sm text-on-surface">从白名单中选择会话</div>
        <p class="md-body-sm max-w-xs text-on-surface-variant">
          选择任意群聊或私聊会话即可按时间线浏览归档消息与图片。
        </p>
      </div>

      <!-- Empty Messages -->
      <div
        v-else-if="!visibleMessages.length"
        class="flex h-full flex-col items-center justify-center gap-3 p-6 text-center text-on-surface-variant"
      >
        <div class="flex h-14 w-14 items-center justify-center rounded-[20px] bg-surface-container">
          <MessageSquare class="h-6 w-6" />
        </div>
        <div class="md-title-sm text-on-surface">
          {{
            hasActiveFilters && activeChannelRule
              ? "当前通道规则与临时筛选下没有匹配的归档消息"
              : hasActiveFilters
                ? "当前筛选条件下没有匹配的归档消息"
                : activeChannelRule
                  ? "该会话暂无匹配通道可见性规则的归档消息"
                  : "该会话暂无归档消息"
          }}
        </div>
        <p v-if="hasActiveFilters" class="md-body-sm max-w-sm text-on-surface-variant">
          可放宽正文关键词、临时正则、发送者用户名、消息类型或时间范围后重试{{ activeChannelRule ? "（结果仍受当前已启用通道规则限制）" : "" }}。
        </p>
        <p v-else-if="activeChannelRule" class="md-body-sm max-w-sm text-on-surface-variant">
          所有白名单消息仍照常归档入库；如需查看未匹配该规则的历史消息，可在通道配置中调整或关闭可见性规则。
        </p>
        <div v-if="hasActiveFilters" class="flex flex-wrap items-center justify-center gap-2">
          <button
            type="button"
            class="md-btn-tonal md-btn-sm"
            @click="clearArchiveFilters(true)"
          >
            清除筛选
          </button>
          <button
            v-if="!filterOpen"
            type="button"
            class="md-btn-subtle md-btn-sm"
            @click="filterOpen = true"
          >
            调整筛选条件
          </button>
        </div>
      </div>

      <div v-else class="mx-auto max-w-3xl">
        <!-- Fixed-Height Top Status Header (48px = STATUS_BAR_HEIGHT) -->
        <div class="flex h-12 items-center justify-center gap-2 text-[12px] text-on-surface-variant">
          <template v-if="historyLoading">
            <Loader2 class="h-4 w-4 animate-spin text-primary" />
            <span>{{ hasActiveFilters ? "正在加载更早匹配消息..." : "正在加载更早归档..." }}</span>
          </template>
          <template v-else-if="historyError">
            <span class="font-medium text-error">加载更早消息失败：{{ historyError }}</span>
            <button type="button" class="md-btn-tonal md-btn-sm py-1" @click="retryOlder">
              重试
            </button>
          </template>
          <template v-else-if="!hasMore">
            <span class="rounded-full bg-surface-container px-3.5 py-1 text-[11px] font-medium text-on-surface-variant">
              {{ hasActiveFilters ? "已到达筛选范围内最早匹配消息" : "已到达最早归档消息" }}
            </span>
          </template>
          <template v-else>
            <button
              type="button"
              class="rounded-full bg-surface-lowest px-3.5 py-1 text-[11.5px] font-semibold text-primary shadow-m3-1 transition-all hover:bg-secondary-container hover:text-on-secondary-container"
              @click="loadOlder"
            >
              {{ hasActiveFilters ? "上滑或点击加载更早匹配消息" : "上滑或点击加载更早消息" }}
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
              <div class="flex items-center gap-3 py-4">
                <div class="h-px flex-1 bg-outline-variant/60" />
                <span class="rounded-full bg-surface-container px-3 py-0.5 text-[11px] font-semibold text-on-surface-variant">
                  {{ item.row.label }}
                </span>
                <div class="h-px flex-1 bg-outline-variant/60" />
              </div>
            </template>

            <!-- Message Row -->
            <template v-else-if="item.row?.kind === 'message'">
              <!-- System / Recalled Pill -->
              <div
                v-if="isSystemMessage(item.row.message)"
                class="flex justify-center py-2.5"
              >
                <div
                  class="max-w-[85%] rounded-full bg-surface-container px-3.5 py-1 text-center text-[11.5px] font-medium text-on-surface-variant"
                  :title="formatAbsolute(item.row.message.create_time, { timeZone: timezone, seconds: true })"
                >
                  {{ classifyForSource(item.row.message).body }}
                </div>
              </div>

              <!-- Standard / Rich M3 Chat Bubble -->
              <div
                v-else
                class="group flex items-start gap-2.5"
                :class="[
                  item.row.message.is_self ? 'flex-row-reverse' : '',
                  item.row.grouped ? 'pb-1.5' : 'pt-2.5 pb-1.5',
                ]"
              >
                <!-- Avatar or Indent -->
                <div class="w-9 shrink-0">
                  <div
                    v-if="!item.row.grouped"
                    class="flex h-9 w-9 items-center justify-center rounded-[14px] text-[13px] font-bold"
                    :class="
                      item.row.message.is_self
                        ? 'bg-primary text-on-primary'
                        : senderAvatarClass(item.row.message.sender_username || item.row.message.sender_display_name)
                    "
                  >
                    {{ (item.row.message.sender_display_name || item.row.message.sender_username || "?").slice(0, 1) }}
                  </div>
                </div>

                <!-- Bubble Column -->
                <div
                  class="flex min-w-0 max-w-[80%] flex-col sm:max-w-[76%]"
                  :class="item.row.message.is_self ? 'items-end' : 'items-start'"
                >
                  <div
                    v-if="!item.row.grouped"
                    class="mb-1 flex items-center gap-2 px-1 text-[11.5px] text-on-surface-variant"
                    :class="item.row.message.is_self ? 'flex-row-reverse' : ''"
                  >
                    <span class="max-w-[200px] truncate font-semibold text-on-surface">
                      {{ item.row.message.sender_display_name || item.row.message.sender_username }}
                    </span>
                    <span
                      class="tabular shrink-0 text-[11px]"
                      :title="formatAbsolute(item.row.message.create_time, { timeZone: timezone, seconds: true })"
                    >
                      {{ formatClock(item.row.message.create_time, timezone) }}
                    </span>
                  </div>

                  <div
                    class="flex min-w-0 max-w-full items-center gap-1.5"
                    :class="item.row.message.is_self ? 'flex-row-reverse' : ''"
                  >
                    <!-- M3 Tonal Bubble Surface -->
                    <div
                      class="relative min-w-0 max-w-full text-[14px] leading-[1.6] transition-shadow"
                      :class="[
                        hasImagePresentation(item.row.message) ? 'p-2' : 'px-4 py-2.5',
                        item.row.message.is_self
                          ? item.row.grouped
                            ? 'rounded-[20px] rounded-r-[8px] bg-primary-container text-on-primary-container'
                            : 'rounded-[22px] rounded-tr-[6px] bg-primary-container text-on-primary-container'
                          : item.row.grouped
                            ? 'rounded-[20px] rounded-l-[8px] border border-outline-variant/50 bg-surface-lowest text-on-surface shadow-m3-1'
                            : 'rounded-[22px] rounded-tl-[6px] border border-outline-variant/50 bg-surface-lowest text-on-surface shadow-m3-1',
                      ]"
                    >
                      <template v-if="hasImagePresentation(item.row.message)">
                        <ChatMediaCard
                          :items="messageMedia(item.row.message)"
                          :legacy-image="messageMedia(item.row.message).length === 0"
                          :sender-name="item.row.message.sender_display_name || item.row.message.sender_username || '未知发送者'"
                          :is-self="item.row.message.is_self"
                          :caption="classifyForSource(item.row.message).body"
                          @open-preview="openLightbox"
                        />
                      </template>
                      <template v-else>
                        <ChatMessageBody
                          :classified="classifyForSource(item.row.message)"
                          :is-self="item.row.message.is_self"
                          :source-type="mobileOfficeSource ? 'mobile_office' : 'wechat'"
                        />
                      </template>
                    </div>

                    <!-- Hover / Focus Utility Controls -->
                    <div
                      class="flex shrink-0 items-center gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100"
                    >
                      <button
                        type="button"
                        class="md-icon-btn h-7 w-7"
                        title="复制消息文本"
                        aria-label="复制消息文本"
                        @click="copyMessage(item.row.message)"
                      >
                        <Check v-if="copiedId === item.row.message.id" class="h-3.5 w-3.5 text-success" />
                        <Copy v-else class="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        class="md-icon-btn h-7 w-7"
                        :class="expandedMetaId === item.row.message.id ? 'bg-secondary-container text-on-secondary-container' : ''"
                        title="查看消息元数据"
                        aria-label="查看消息元数据"
                        @click="toggleMeta(item.row.message.id)"
                      >
                        <Info class="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>

                  <!-- Optional Inline Metadata Strip -->
                  <div
                    v-if="expandedMetaId === item.row.message.id"
                    class="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 rounded-[14px] border border-outline-variant/55 bg-surface-low px-3 py-2 font-mono text-[11px] text-on-surface-variant shadow-m3-1"
                  >
                    <span>时间: {{ formatAbsolute(item.row.message.create_time, { timeZone: timezone, seconds: true }) }}</span>
                    <span>类型: {{ item.row.message.msg_type }}</span>
                    <span>ID: #{{ item.row.message.id }}</span>
                    <span v-if="item.row.message.server_id">ServerID: {{ item.row.message.server_id }}</span>
                    <span class="inline-flex items-center gap-1.5">
                      发送者: {{ item.row.message.sender_username }}
                      <button
                        v-if="item.row.message.sender_username"
                        type="button"
                        class="rounded-full bg-secondary-container px-2 py-0.5 font-sans text-[10.5px] font-semibold text-on-secondary-container hover:brightness-95"
                        @click="filterBySenderUsername(item.row.message.sender_username)"
                      >
                        仅看此人
                      </button>
                    </span>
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

    <!-- M3 Expressive Scroll-to-Bottom Extended FAB -->
      <Transition name="m3-dialog">
        <button
          v-if="showScrollBottom && messages.length"
          type="button"
          class="absolute bottom-5 right-5 z-20 inline-flex items-center gap-2 rounded-[16px] bg-primary-container px-4 py-2.5 text-[12.5px] font-bold text-on-primary-container shadow-m3-3 transition-all duration-200 hover:-translate-y-0.5 hover:rounded-[20px] hover:shadow-m3-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary active:scale-95"
          @click="jumpToLatest"
        >
          <ArrowDown class="h-4 w-4" />
          <span>回到最新</span>
        </button>
      </Transition>
    </div>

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
