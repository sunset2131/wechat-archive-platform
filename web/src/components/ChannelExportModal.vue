<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from "vue";
import { RouterLink } from "vue-router";
import {
  AlertCircle,
  AlertTriangle,
  Check,
  CheckCircle2,
  Download,
  Eye,
  FileArchive,
  FileSpreadsheet,
  Filter,
  Info,
  Loader2,
  Radio,
  RefreshCw,
  Regex,
  RotateCcw,
  Search,
  X,
} from "lucide-vue-next";
import { api, apiDownload, triggerBlobDownload } from "../api";
import {
  EXPORT_FORMAT_OPTIONS,
  EXPORT_MAX_CONVERSATIONS,
  buildChannelExportPayload,
  buildExportFallbackFilename,
  describePreviewSummary,
  formatExportErrorMessage,
  resolveSourceConversationId,
  serializeExportPayload,
} from "../exports";
import {
  cloneFilterDraft,
  countActiveMessageFilters,
  createEmptyFilterDraft,
  getActiveChannelContentRegex,
  hasActiveMessageFilters,
  serializeChannelVisibilityRule,
  type MessageFilterDraft,
} from "../messageFilters";
import { useIsDesktop } from "../modal";
import { useUi } from "../stores/ui";
import type {
  Channel,
  ChannelExportPreview,
  ChannelSourceItem,
  Conversation,
  ExportFormat,
  MessageFilterParams,
} from "../types";
import EmptyState from "./ui/EmptyState.vue";
import MdSwitch from "./ui/MdSwitch.vue";
import ModalDialog from "./ui/ModalDialog.vue";
import MessageFilterForm from "./MessageFilterForm.vue";

const props = defineProps<{
  open: boolean;
  channel: Channel | null;
  sources: ChannelSourceItem[];
  currentConversation: Conversation | null;
  inheritedFilterDraft: MessageFilterDraft;
  inheritedFilters: MessageFilterParams;
  timezone?: string;
}>();

const emit = defineEmits<{
  close: [];
}>();

const ui = useUi();
const isDesktop = useIsDesktop();

const selectedIds = ref<number[]>([]);
const sourceSearch = ref("");
const sourceKind = ref<"all" | "group" | "private">("all");
const filterDraft = ref<MessageFilterDraft>(createEmptyFilterDraft());
const inheritedSnapshot = ref<MessageFilterDraft>(createEmptyFilterDraft());
const inheritedFilterCount = ref(0);
const format = ref<ExportFormat>("csv");
const includeImages = ref(false);

const preview = ref<ChannelExportPreview | null>(null);
const previewPayloadKey = ref("");
const previewLoading = ref(false);
const previewError = ref("");
const previewDirty = ref(false);

const downloading = ref(false);
const downloadError = ref("");
const downloadNotice = ref("");
const downloadSuccessFilename = ref("");

let previewToken = 0;
let previewAbort: AbortController | null = null;
let downloadToken = 0;
let downloadAbort: AbortController | null = null;

const currentConversationId = computed<number | null>(() => {
  if (!props.currentConversation) return null;
  const id = resolveSourceConversationId(props.currentConversation);
  return props.sources.some((item) => resolveSourceConversationId(item) === id) ? id : null;
});

const selectedSet = computed(() => new Set(selectedIds.value));

const filteredSources = computed(() => {
  const q = sourceSearch.value.trim().toLowerCase();
  return props.sources.filter((item) => {
    if (sourceKind.value === "group" && !item.is_group) return false;
    if (sourceKind.value === "private" && item.is_group) return false;
    if (q && !`${item.display_name} ${item.username}`.toLowerCase().includes(q)) return false;
    return true;
  });
});

const builtPayload = computed(() =>
  buildChannelExportPayload({
    conversationIds: selectedIds.value,
    draft: filterDraft.value,
    timeZone: props.timezone,
    format: format.value,
    includeImages: includeImages.value,
  }),
);

const channelRuleSignature = computed(() => serializeChannelVisibilityRule(props.channel));

const currentPayloadKey = computed(() =>
  builtPayload.value.ok
    ? serializeExportPayload(builtPayload.value.payload)
    : `invalid:${builtPayload.value.error}`,
);

const currentPreviewKey = computed(() => `${channelRuleSignature.value}|${currentPayloadKey.value}`);

const freshPreview = computed(() =>
  preview.value && previewPayloadKey.value === currentPreviewKey.value ? preview.value : null,
);

const previewSummary = computed(() =>
  freshPreview.value
    ? describePreviewSummary(freshPreview.value, format.value, includeImages.value)
    : null,
);

const canPreview = computed(
  () => props.sources.length > 0 && builtPayload.value.ok && !previewLoading.value && !downloading.value,
);

const canDownload = computed(() => {
  if (props.sources.length === 0 || !builtPayload.value.ok || downloading.value) return false;
  if (freshPreview.value?.over_limit) return false;
  if (freshPreview.value && freshPreview.value.message_count === 0) return false;
  return true;
});

const hasInheritedFilters = computed(() => inheritedFilterCount.value > 0);
const activeChannelRule = computed(() => getActiveChannelContentRegex(props.channel));
const draftDiffersFromInherited = computed(
  () =>
    hasInheritedFilters.value &&
    JSON.stringify(filterDraft.value) !== JSON.stringify(inheritedSnapshot.value),
);

function abortInFlightRequests() {
  previewToken += 1;
  previewAbort?.abort();
  previewAbort = null;
  previewLoading.value = false;

  downloadToken += 1;
  downloadAbort?.abort();
  downloadAbort = null;
  downloading.value = false;
}

function initializeFromContext() {
  abortInFlightRequests();
  sourceSearch.value = "";
  sourceKind.value = "all";
  format.value = "csv";
  includeImages.value = false;

  if (currentConversationId.value !== null) {
    selectedIds.value = [currentConversationId.value];
  } else if (props.sources.length > 0) {
    selectedIds.value = [resolveSourceConversationId(props.sources[0])];
  } else {
    selectedIds.value = [];
  }

  if (hasActiveMessageFilters(props.inheritedFilters)) {
    const copied = cloneFilterDraft(props.inheritedFilterDraft);
    filterDraft.value = copied;
    inheritedSnapshot.value = cloneFilterDraft(copied);
    inheritedFilterCount.value = countActiveMessageFilters(props.inheritedFilters);
  } else {
    filterDraft.value = createEmptyFilterDraft();
    inheritedSnapshot.value = createEmptyFilterDraft();
    inheritedFilterCount.value = 0;
  }

  preview.value = null;
  previewPayloadKey.value = "";
  previewError.value = "";
  previewDirty.value = false;
  downloadError.value = "";
  downloadNotice.value = "";
  downloadSuccessFilename.value = "";
}

function invalidatePreviewAndDownload(reason: "payload" | "rule") {
  const hadInFlightPreview = Boolean(previewLoading.value || previewAbort);
  previewToken += 1;
  if (previewAbort) {
    previewAbort.abort();
    previewAbort = null;
  }
  previewLoading.value = false;

  if (preview.value !== null || (reason === "rule" && hadInFlightPreview)) {
    preview.value = null;
    previewPayloadKey.value = "";
    previewDirty.value = true;
  } else if (previewPayloadKey.value) {
    previewPayloadKey.value = "";
  }
  previewError.value = "";

  const hadInFlightDownload = Boolean(downloading.value || downloadAbort);
  downloadToken += 1;
  if (downloadAbort) {
    downloadAbort.abort();
    downloadAbort = null;
  }
  downloading.value = false;
  if (hadInFlightDownload) {
    downloadNotice.value =
      reason === "rule"
        ? "通道可见性规则已变更，已取消先前的下载请求，请重新确认后导出。"
        : "筛选条件或导出选项已变更，已取消先前的下载请求，请重新确认后导出。";
  } else {
    downloadNotice.value = "";
  }
  downloadError.value = "";
  downloadSuccessFilename.value = "";
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      initializeFromContext();
    } else {
      abortInFlightRequests();
    }
  },
  { immediate: true },
);

watch(
  [() => props.channel?.id, channelRuleSignature] as const,
  ([nextChannelId], prev) => {
    const channelChanged = !prev || prev[0] !== nextChannelId;
    if (channelChanged) {
      if (props.open) {
        initializeFromContext();
      } else {
        abortInFlightRequests();
      }
      return;
    }
    if (props.open) {
      invalidatePreviewAndDownload("rule");
    } else {
      abortInFlightRequests();
      preview.value = null;
      previewPayloadKey.value = "";
    }
  },
);

watch(currentPayloadKey, () => {
  if (!props.open) return;
  invalidatePreviewAndDownload("payload");
});

function toggleSource(source: ChannelSourceItem) {
  const id = resolveSourceConversationId(source);
  if (selectedSet.value.has(id)) {
    selectedIds.value = selectedIds.value.filter((item) => item !== id);
    return;
  }
  if (selectedIds.value.length >= EXPORT_MAX_CONVERSATIONS) {
    ui.warning("已达到单次会话上限", `单次导出最多可选择 ${EXPORT_MAX_CONVERSATIONS} 个会话。`);
    return;
  }
  selectedIds.value = [...selectedIds.value, id];
}

function selectOnlyCurrent() {
  if (currentConversationId.value !== null) {
    selectedIds.value = [currentConversationId.value];
  }
}

function selectVisibleSources() {
  const next = new Set(selectedIds.value);
  let truncated = false;
  for (const item of filteredSources.value) {
    const id = resolveSourceConversationId(item);
    if (next.has(id)) continue;
    if (next.size >= EXPORT_MAX_CONVERSATIONS) {
      truncated = true;
      break;
    }
    next.add(id);
  }
  selectedIds.value = Array.from(next);
  if (truncated) {
    ui.warning("已达单次上限", `单次最多选择 ${EXPORT_MAX_CONVERSATIONS} 个会话，已自动选取前 ${EXPORT_MAX_CONVERSATIONS} 个。`);
  }
}

function clearSelection() {
  selectedIds.value = [];
}

function restoreInheritedFilters() {
  filterDraft.value = cloneFilterDraft(inheritedSnapshot.value);
}

function clearAllFilters() {
  filterDraft.value = createEmptyFilterDraft();
}

async function runPreview() {
  if (!props.channel || previewLoading.value || downloading.value) return;
  const built = builtPayload.value;
  if (!built.ok) {
    previewError.value = built.error;
    return;
  }

  const channelId = props.channel.id;
  const payload = built.payload;
  const payloadKey = serializeExportPayload(payload);
  const ruleSignature = channelRuleSignature.value;
  const previewKey = `${ruleSignature}|${payloadKey}`;
  const token = ++previewToken;
  previewAbort?.abort();
  const controller = new AbortController();
  previewAbort = controller;

  previewLoading.value = true;
  previewError.value = "";
  previewDirty.value = false;
  preview.value = null;
  previewPayloadKey.value = "";

  try {
    const result = await api<ChannelExportPreview>(`/channels/${channelId}/exports/preview`, {
      method: "POST",
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    if (
      controller.signal.aborted ||
      token !== previewToken ||
      !props.open ||
      props.channel?.id !== channelId ||
      channelRuleSignature.value !== ruleSignature ||
      currentPayloadKey.value !== payloadKey
    ) {
      return;
    }
    preview.value = result;
    previewPayloadKey.value = previewKey;
  } catch (e) {
    if (
      controller.signal.aborted ||
      token !== previewToken ||
      !props.open ||
      props.channel?.id !== channelId ||
      channelRuleSignature.value !== ruleSignature ||
      currentPayloadKey.value !== payloadKey
    ) {
      return;
    }
    previewError.value = formatExportErrorMessage(e, "preview");
  } finally {
    if (token === previewToken) {
      previewLoading.value = false;
      previewAbort = null;
    }
  }
}

async function runDownload() {
  if (!props.channel || downloading.value) return;
  const built = builtPayload.value;
  if (!built.ok) {
    downloadError.value = built.error;
    return;
  }
  if (freshPreview.value?.over_limit) {
    downloadError.value = "当前范围超出单次导出上限，请先缩小范围并重新预览。";
    return;
  }
  if (freshPreview.value && freshPreview.value.message_count === 0) {
    downloadError.value = "当前范围内没有可导出的归档消息，请调整筛选条件。";
    return;
  }

  const channel = props.channel;
  const payload = built.payload;
  const payloadKey = serializeExportPayload(payload);
  const ruleSignature = channelRuleSignature.value;
  const token = ++downloadToken;
  downloadAbort?.abort();
  const controller = new AbortController();
  downloadAbort = controller;

  downloading.value = true;
  downloadError.value = "";
  downloadNotice.value = "";
  downloadSuccessFilename.value = "";

  const fallbackFilename = buildExportFallbackFilename(
    channel,
    payload.format,
    payload.include_images,
  );

  try {
    const result = await apiDownload(
      `/channels/${channel.id}/exports/download`,
      {
        method: "POST",
        body: JSON.stringify(payload),
        signal: controller.signal,
      },
      fallbackFilename,
    );
    if (
      controller.signal.aborted ||
      token !== downloadToken ||
      !props.open ||
      props.channel?.id !== channel.id ||
      channelRuleSignature.value !== ruleSignature ||
      currentPayloadKey.value !== payloadKey
    ) {
      return;
    }
    triggerBlobDownload(result.blob, result.filename);
    downloadSuccessFilename.value = result.filename;
    ui.success("导出文件已生成", result.filename);
  } catch (e) {
    if (
      controller.signal.aborted ||
      token !== downloadToken ||
      !props.open ||
      props.channel?.id !== channel.id ||
      channelRuleSignature.value !== ruleSignature ||
      currentPayloadKey.value !== payloadKey
    ) {
      return;
    }
    const message = formatExportErrorMessage(e, "download");
    downloadError.value = message;
    ui.error("导出下载失败", message);
  } finally {
    if (token === downloadToken) {
      downloading.value = false;
      downloadAbort = null;
    }
  }
}

function requestClose() {
  abortInFlightRequests();
  emit("close");
}

onUnmounted(() => {
  abortInFlightRequests();
});
</script>

<template>
  <ModalDialog
    :open="open"
    :variant="isDesktop ? 'center' : 'fullscreen'"
    :dialog-class="
      isDesktop
        ? '!w-[min(860px,calc(100vw-2rem))] !max-h-[calc(100dvh-2rem)]'
        : ''
    "
    aria-labelledby="channel-export-modal-title"
    @close="requestClose"
  >
    <div
      class="flex min-h-0 flex-col overflow-hidden bg-surface-high text-on-surface"
      :class="isDesktop ? 'max-h-[calc(100dvh-2rem)] rounded-[28px] shadow-m3-4' : 'h-full'"
    >
      <!-- Header -->
      <div class="flex shrink-0 items-start justify-between gap-3 border-b border-outline-variant/60 bg-surface-low px-5 py-4 sm:px-6">
        <div class="flex min-w-0 items-start gap-3">
          <div class="flex h-10 w-10 shrink-0 items-center justify-center rounded-[14px] bg-primary-container text-on-primary-container">
            <Download class="h-5 w-5" />
          </div>
          <div class="min-w-0">
            <h2 id="channel-export-modal-title" class="md-title-lg truncate text-on-surface">
              范围导出归档
            </h2>
            <p class="mt-0.5 truncate text-[12px] text-on-surface-variant">
              {{ channel ? `通道「${channel.name}」 · 从当前白名单会话按条件导出 CSV / JSON / HTML 或原图 ZIP` : "导出已归档消息" }}
            </p>
          </div>
        </div>
        <button
          type="button"
          data-modal-initial-focus
          class="md-icon-btn h-8 w-8 shrink-0"
          aria-label="关闭范围导出窗口"
          @click="requestClose"
        >
          <X class="h-4 w-4" />
        </button>
      </div>

      <!-- Empty Whitelist State -->
      <div
        v-if="!sources.length"
        class="flex flex-1 items-center justify-center overflow-y-auto bg-surface p-6"
      >
        <EmptyState
          :icon="Radio"
          title="当前通道暂无白名单会话"
          description="范围导出仅支持从当前通道的白名单会话中选取，请先编辑通道添加白名单会话。"
        >
          <template #action>
            <RouterLink
              v-if="channel"
              :to="`/channels/${channel.id}/edit`"
              class="md-btn-filled"
              @click="requestClose"
            >
              前往配置白名单
            </RouterLink>
          </template>
        </EmptyState>
      </div>

      <!-- Main Scrollable Form Body -->
      <div
        v-else
        class="flex-1 space-y-5 overflow-y-auto bg-surface p-4 scroll-thin sm:p-6"
      >
        <!-- Step 1: Whitelist Conversations Picker -->
        <section class="rounded-[20px] border border-outline-variant/55 bg-surface-lowest p-4">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 class="md-title-sm text-on-surface">1. 选择白名单会话</h3>
              <p class="mt-0.5 text-[11.5px] text-on-surface-variant">
                至少选择 1 个，单次最多支持 {{ EXPORT_MAX_CONVERSATIONS }} 个白名单会话
              </p>
            </div>
            <span
              class="tabular rounded-full px-2.5 py-1 font-mono text-[11.5px] font-bold"
              :class="
                selectedIds.length === 0
                  ? 'bg-error-container text-on-error-container'
                  : selectedIds.length >= EXPORT_MAX_CONVERSATIONS
                    ? 'bg-warning-container text-on-warning-container'
                    : 'bg-secondary-container text-on-secondary-container'
              "
            >
              已选 {{ selectedIds.length }} / {{ EXPORT_MAX_CONVERSATIONS }}（共 {{ sources.length }}）
            </span>
          </div>

          <!-- Search + Quick Actions -->
          <div class="mt-3 flex flex-wrap items-center gap-2">
            <div class="relative min-w-[180px] flex-1">
              <Search class="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-on-surface-variant" />
              <input
                v-model="sourceSearch"
                type="text"
                class="md-search-pill py-1.5 pl-8 pr-8 text-[12.5px]"
                placeholder="筛选白名单会话名称或用户名..."
                aria-label="筛选可导出的白名单会话"
              />
              <button
                v-if="sourceSearch"
                type="button"
                class="absolute right-2 top-1/2 -translate-y-1/2 rounded-full p-1 text-on-surface-variant hover:bg-on-surface/10"
                aria-label="清空会话筛选"
                @click="sourceSearch = ''"
              >
                <X class="h-3.5 w-3.5" />
              </button>
            </div>

            <div class="md-connected-group p-0.5">
              <button
                v-for="opt in [
                  { id: 'all', label: '全部' },
                  { id: 'group', label: '群聊' },
                  { id: 'private', label: '私聊' },
                ] as const"
                :key="opt.id"
                type="button"
                class="md-connected-item px-2.5 py-1 text-[11px]"
                :class="sourceKind === opt.id ? 'md-connected-item-active' : ''"
                @click="sourceKind = opt.id"
              >
                {{ opt.label }}
              </button>
            </div>

            <div class="flex flex-wrap items-center gap-1">
              <button
                v-if="currentConversationId !== null"
                type="button"
                class="md-btn-subtle md-btn-sm"
                @click="selectOnlyCurrent"
              >
                仅当前会话
              </button>
              <button
                type="button"
                class="md-btn-subtle md-btn-sm"
                @click="selectVisibleSources"
              >
                全选{{ sources.length > EXPORT_MAX_CONVERSATIONS ? "（上限100）" : "" }}
              </button>
              <button
                type="button"
                class="md-btn-text md-btn-sm"
                :disabled="!selectedIds.length"
                @click="clearSelection"
              >
                清空
              </button>
            </div>
          </div>

          <!-- Multi-Select Checklist -->
          <div class="mt-3 max-h-52 space-y-1 overflow-y-auto rounded-[14px] bg-surface-low p-2 scroll-thin">
            <label
              v-for="item in filteredSources"
              :key="resolveSourceConversationId(item)"
              class="flex cursor-pointer items-center gap-3 rounded-[12px] px-3 py-2 transition-colors"
              :class="[
                selectedSet.has(resolveSourceConversationId(item))
                  ? 'bg-secondary-container/75 text-on-secondary-container'
                  : 'hover:bg-on-surface/[0.05] text-on-surface',
                !selectedSet.has(resolveSourceConversationId(item)) &&
                selectedIds.length >= EXPORT_MAX_CONVERSATIONS
                  ? 'cursor-not-allowed opacity-50'
                  : '',
              ]"
            >
              <input
                type="checkbox"
                class="h-4 w-4 shrink-0 rounded accent-primary"
                :checked="selectedSet.has(resolveSourceConversationId(item))"
                :disabled="
                  !selectedSet.has(resolveSourceConversationId(item)) &&
                  selectedIds.length >= EXPORT_MAX_CONVERSATIONS
                "
                @change="toggleSource(item)"
              />
              <div class="min-w-0 flex-1">
                <div class="flex flex-wrap items-center gap-1.5">
                  <span class="truncate text-[13px] font-semibold">
                    {{ item.display_name || item.username }}
                  </span>
                  <span
                    v-if="resolveSourceConversationId(item) === currentConversationId"
                    class="rounded-full bg-primary px-1.5 py-0.5 text-[10px] font-bold text-on-primary"
                  >
                    当前会话
                  </span>
                  <span class="rounded-full bg-surface-container px-1.5 py-0.5 text-[10px] font-medium text-on-surface-variant">
                    {{ item.is_group ? "群聊" : "私聊" }}
                  </span>
                </div>
                <div class="truncate font-mono text-[11px] text-on-surface-variant">
                  {{ item.username }}
                </div>
              </div>
              <span class="tabular shrink-0 font-mono text-[11.5px] font-semibold text-on-surface-variant">
                {{ (item.archived_count || 0).toLocaleString() }} 条
              </span>
            </label>

            <div
              v-if="!filteredSources.length"
              class="py-6 text-center text-[12px] text-on-surface-variant"
            >
              没有匹配的白名单会话
            </div>
          </div>

          <p
            v-if="selectedIds.length === 0"
            class="mt-2 text-[11.5px] font-medium text-error"
          >
            请至少选择 1 个白名单会话后再预览或下载。
          </p>
        </section>

        <!-- Step 2: Shared Message Filter Criteria -->
        <section class="rounded-[20px] border border-outline-variant/55 bg-surface-lowest p-4">
          <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 class="md-title-sm text-on-surface">2. 筛选条件（可选）</h3>
              <p class="mt-0.5 text-[11.5px] text-on-surface-variant">
                与归档阅读共用同一套服务端筛选规则，留空项默认导出所选会话全部消息
              </p>
            </div>
            <div class="flex flex-wrap items-center gap-1.5">
              <button
                v-if="draftDiffersFromInherited"
                type="button"
                class="md-btn-subtle md-btn-sm"
                @click="restoreInheritedFilters"
              >
                <RotateCcw class="h-3.5 w-3.5" />
                恢复继承当前筛选
              </button>
              <button
                type="button"
                class="md-btn-text md-btn-sm"
                @click="clearAllFilters"
              >
                清空筛选
              </button>
            </div>
          </div>

          <!-- Active Channel Visibility Rule Callout -->
          <div
            v-if="activeChannelRule"
            data-testid="export-channel-rule-banner"
            class="mb-3.5 flex items-start gap-2.5 rounded-[14px] border border-primary/15 bg-primary-container/50 px-3.5 py-2.5 text-[12px] text-on-primary-container"
          >
            <Regex class="mt-0.5 h-4 w-4 shrink-0 text-primary" />
            <div class="min-w-0 space-y-1">
              <div class="flex flex-wrap items-center gap-1.5">
                <span class="font-semibold">已启用通道可见性规则：</span>
                <code
                  class="max-w-full break-all rounded-full bg-surface-lowest/90 px-2.5 py-0.5 font-mono text-[11px] font-medium text-on-surface shadow-m3-1"
                >
                  {{ activeChannelRule }}
                </code>
              </div>
              <p class="text-[11.5px] leading-relaxed opacity-90">
                本次导出自动遵守此通道规则，下方临时正则与其他筛选条件会与其按 AND 取交集，只会进一步缩小导出范围。
              </p>
            </div>
          </div>

          <!-- Inherited Archive Filter Callout -->
          <div
            v-if="hasInheritedFilters"
            class="mb-3.5 flex flex-wrap items-center justify-between gap-2 rounded-[14px] bg-secondary-container/75 px-3.5 py-2 text-[12px] text-on-secondary-container"
          >
            <div class="flex items-center gap-2">
              <Filter class="h-3.5 w-3.5 shrink-0 text-primary" />
              <span>
                已自动继承当前归档阅读的 <strong>{{ inheritedFilterCount }}</strong> 项筛选条件，可按需微调或清空。
              </span>
            </div>
          </div>

          <MessageFilterForm
            v-model="filterDraft"
            :timezone="timezone"
            :validation-error="!builtPayload.ok && selectedIds.length > 0 ? builtPayload.error : ''"
            compact
            id-prefix="export-modal-filter"
          />
        </section>

        <!-- Step 3: Format & Original Images -->
        <section class="rounded-[20px] border border-outline-variant/55 bg-surface-lowest p-4">
          <h3 class="md-title-sm text-on-surface">3. 导出格式与原图选项</h3>

          <!-- Format Cards -->
          <div
            class="mt-3 grid gap-2.5 sm:grid-cols-3"
            role="radiogroup"
            aria-label="选择导出格式"
          >
            <button
              v-for="opt in EXPORT_FORMAT_OPTIONS"
              :key="opt.id"
              type="button"
              role="radio"
              :aria-checked="format === opt.id"
              class="flex flex-col items-start gap-1 rounded-[16px] border px-3.5 py-3 text-left transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
              :class="
                format === opt.id
                  ? 'border-primary bg-primary-container/65 text-on-primary-container shadow-m3-1'
                  : 'border-outline-variant/60 bg-surface-low text-on-surface hover:border-outline hover:bg-surface-container'
              "
              @click="format = opt.id"
            >
              <div class="flex w-full items-center justify-between gap-2">
                <span class="font-mono text-[13.5px] font-bold">{{ opt.label }}</span>
                <span
                  class="flex h-5 w-5 items-center justify-center rounded-full"
                  :class="
                    format === opt.id
                      ? 'bg-primary text-on-primary'
                      : 'border border-outline-variant'
                  "
                >
                  <Check v-if="format === opt.id" class="h-3 w-3 stroke-[3]" />
                </span>
              </div>
              <span class="text-[11.5px] opacity-80">{{ opt.hint }}</span>
            </button>
          </div>

          <!-- Include Original Images Switch -->
          <div class="mt-3.5 flex items-start justify-between gap-4 rounded-[16px] bg-surface-container/75 px-4 py-3.5">
            <div class="min-w-0 space-y-1">
              <div class="flex flex-wrap items-center gap-2">
                <FileArchive v-if="includeImages" class="h-4 w-4 text-primary" />
                <FileSpreadsheet v-else class="h-4 w-4 text-on-surface-variant" />
                <span class="text-[13px] font-semibold text-on-surface">
                  附带可用归档原图（打包为 ZIP）
                </span>
                <span
                  class="rounded-full px-2 py-0.5 font-mono text-[10.5px] font-semibold"
                  :class="
                    includeImages
                      ? 'bg-primary-container text-on-primary-container'
                      : 'bg-surface-lowest text-on-surface-variant'
                  "
                >
                  {{ includeImages ? `ZIP (${format.toUpperCase()} + 原图 + 清单)` : `单文件 ${format.toUpperCase()}` }}
                </span>
              </div>
              <p class="text-[11.5px] leading-relaxed text-on-surface-variant">
                默认关闭。开启后仅打包当前可用的归档原件；未就绪、仅缩略图或缺失的原图不会阻塞导出，将在压缩包清单（manifest）中记录明细。
              </p>
            </div>
            <MdSwitch
              v-model="includeImages"
              aria-label="附带可用归档原图（打包为 ZIP）"
            />
          </div>
        </section>

        <!-- Step 4: Live Preview & Download Feedback -->
        <section class="space-y-2.5" aria-live="polite">
          <!-- Preview Loading -->
          <div
            v-if="previewLoading"
            class="flex items-center gap-3 rounded-[16px] bg-surface-container px-4 py-3.5 text-[12.5px] text-on-surface"
          >
            <Loader2 class="h-4 w-4 shrink-0 animate-spin text-primary" />
            <span>正在统计当前范围内的归档消息数并校验单次导出上限...</span>
          </div>

          <!-- Preview Error -->
          <div
            v-else-if="previewError"
            role="alert"
            class="flex flex-wrap items-center justify-between gap-3 rounded-[16px] bg-error-container px-4 py-3 text-[12.5px] font-medium text-on-error-container"
          >
            <div class="flex min-w-0 items-start gap-2.5">
              <AlertCircle class="mt-0.5 h-4 w-4 shrink-0" />
              <span>{{ previewError }}</span>
            </div>
            <button
              type="button"
              class="md-btn-danger-filled md-btn-sm shrink-0"
              :disabled="!canPreview"
              @click="runPreview"
            >
              <RefreshCw class="h-3.5 w-3.5" />
              重试预览
            </button>
          </div>

          <!-- Fresh Preview Result -->
          <div
            v-else-if="previewSummary"
            class="flex items-start gap-3 rounded-[16px] px-4 py-3.5 text-[12.5px]"
            :class="
              previewSummary.state === 'over_limit'
                ? 'bg-warning-container text-on-warning-container'
                : previewSummary.state === 'empty'
                  ? 'bg-surface-container text-on-surface'
                  : 'bg-success-container/75 text-on-success-container'
            "
          >
            <AlertTriangle
              v-if="previewSummary.state === 'over_limit'"
              class="mt-0.5 h-4 w-4 shrink-0"
            />
            <Info
              v-else-if="previewSummary.state === 'empty'"
              class="mt-0.5 h-4 w-4 shrink-0 text-on-surface-variant"
            />
            <CheckCircle2 v-else class="mt-0.5 h-4 w-4 shrink-0" />
            <div class="min-w-0 space-y-0.5">
              <div class="font-bold">{{ previewSummary.headline }}</div>
              <p class="text-[12px] leading-relaxed opacity-90">{{ previewSummary.detail }}</p>
            </div>
          </div>

          <!-- Stale Preview Invalidated Notice -->
          <div
            v-else-if="previewDirty"
            class="flex items-center gap-2.5 rounded-[16px] bg-surface-container px-4 py-3 text-[12px] text-on-surface-variant"
          >
            <Info class="h-4 w-4 shrink-0 text-primary" />
            <span>导出范围、筛选条件或通道可见性规则已变更，旧预览结果已清除，请重新点击「预览范围」确认最新条数。</span>
          </div>

          <!-- Download Notice (e.g. cancelled due to filter change) -->
          <div
            v-if="downloadNotice"
            class="flex items-center gap-2.5 rounded-[16px] bg-warning-container/80 px-4 py-3 text-[12px] font-medium text-on-warning-container"
          >
            <Info class="h-4 w-4 shrink-0" />
            <span>{{ downloadNotice }}</span>
          </div>

          <!-- Download Error -->
          <div
            v-if="downloadError"
            role="alert"
            class="flex items-start gap-2.5 rounded-[16px] bg-error-container px-4 py-3 text-[12.5px] font-medium text-on-error-container"
          >
            <AlertCircle class="mt-0.5 h-4 w-4 shrink-0" />
            <span>{{ downloadError }}</span>
          </div>

          <!-- Download Success -->
          <div
            v-if="downloadSuccessFilename"
            class="flex items-center gap-2.5 rounded-[16px] bg-success-container/75 px-4 py-3 text-[12.5px] font-medium text-on-success-container"
          >
            <CheckCircle2 class="h-4 w-4 shrink-0" />
            <span class="truncate">已开始下载：<strong class="font-mono">{{ downloadSuccessFilename }}</strong></span>
          </div>
        </section>
      </div>

      <!-- Sticky Footer -->
      <div class="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-outline-variant/60 bg-surface-low px-5 py-3.5 sm:px-6">
        <div class="text-[11.5px] text-on-surface-variant">
          <template v-if="downloading">正在生成导出文件，请勿关闭页面...</template>
          <template v-else-if="sources.length">
            {{
              includeImages
                ? `输出：ZIP 压缩包（${format.toUpperCase()} + 原图 + 清单）`
                : `输出：${format.toUpperCase()} 附件`
            }}
          </template>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <button type="button" class="md-btn-subtle" @click="requestClose">
            关闭
          </button>
          <button
            v-if="sources.length"
            type="button"
            class="md-btn-tonal"
            :disabled="!canPreview"
            :aria-busy="previewLoading ? 'true' : undefined"
            @click="runPreview"
          >
            <Loader2 v-if="previewLoading" class="h-4 w-4 animate-spin" />
            <Eye v-else class="h-4 w-4" />
            预览范围
          </button>
          <button
            v-if="sources.length"
            type="button"
            class="md-btn-filled"
            :disabled="!canDownload"
            :aria-busy="downloading ? 'true' : undefined"
            @click="runDownload"
          >
            <Loader2 v-if="downloading" class="h-4 w-4 animate-spin" />
            <Download v-else class="h-4 w-4" />
            {{ downloading ? "正在导出..." : includeImages ? "下载 ZIP 压缩包" : `下载 ${format.toUpperCase()}` }}
          </button>
        </div>
      </div>
    </div>
  </ModalDialog>
</template>
