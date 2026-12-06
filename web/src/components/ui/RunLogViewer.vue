<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from "vue";
import {
  AlertTriangle,
  Check,
  Copy,
  Layers,
  RefreshCw,
  Search,
  Terminal,
  X,
} from "lucide-vue-next";
import { formatDuration, statusLabel, statusTone } from "../../api";
import type { Run, RunLog } from "../../types";
import { copyText } from "../../clipboard";
import {
  visibleSnapshotPolicyError,
  visibleSnapshotPolicyStatus,
} from "../../snapshotPolicy";
import { formatAbsolute, runStartDisplay } from "../../time";
import { useUi } from "../../stores/ui";
import {
  LOG_LEVEL_OPTIONS,
  formatLogsForCopy,
  logLevelLabel,
  runCollectionBatch,
  runScheduleWait,
  type LogLevelFilter,
} from "../../runs";
import RunBatchBadge from "./RunBatchBadge.vue";
import StatusPill from "./StatusPill.vue";

const props = withDefaults(
  defineProps<{
    run: Run | null;
    channelName: string;
    timeZone: string;
    logs: RunLog[];
    loading?: boolean;
    error?: string;
    allowPartialSnapshot?: boolean;
    showClose?: boolean;
  }>(),
  {
    loading: false,
    error: "",
    allowPartialSnapshot: false,
    showClose: false,
  },
);

const emit = defineEmits<{
  retry: [];
  close: [];
}>();

const ui = useUi();
const levelFilter = ref<LogLevelFilter>("ALL");
const searchQuery = ref("");
const copied = ref(false);
let copiedTimer: number | undefined;

watch(
  () => props.run?.id,
  () => {
    levelFilter.value = "ALL";
    searchQuery.value = "";
  },
);

const visibleError = computed(() =>
  visibleSnapshotPolicyError(props.run?.error, props.allowPartialSnapshot),
);

const displayStatus = computed(() =>
  props.run
    ? visibleSnapshotPolicyStatus(props.run.status, props.run.error, props.allowPartialSnapshot)
    : "unknown",
);

const startInfo = computed(() =>
  props.run ? runStartDisplay(props.run, props.timeZone) : null,
);

const collectionBatch = computed(() => (props.run ? runCollectionBatch(props.run) : null));

// A batch id is only written for merged runs spanning two or more channels;
// those runs receive the double-counting caveat.
const sharedCollection = computed(() => !!collectionBatch.value);

const sharedCollectionSize = computed(() => {
  const size = collectionBatch.value?.size;
  return size === null || size === undefined ? "同账号的多个通道" : `本批次共 ${size} 个通道`;
});

const scheduleWait = computed(() => (props.run ? runScheduleWait(props.run) : null));

const normalizedLogs = computed(() =>
  props.logs.flatMap((log) => {
    const message = visibleSnapshotPolicyError(log.message, props.allowPartialSnapshot);
    return message ? [{ ...log, message }] : [];
  }),
);

const levelCounts = computed(() => {
  let info = 0;
  let warn = 0;
  let err = 0;
  for (const log of normalizedLogs.value) {
    if (log.level === "ERROR") err += 1;
    else if (log.level === "WARNING") warn += 1;
    else info += 1;
  }
  return { ALL: normalizedLogs.value.length, INFO: info, WARNING: warn, ERROR: err };
});

const filteredLogs = computed(() => {
  const q = searchQuery.value.trim().toLowerCase();
  return normalizedLogs.value.filter((log) => {
    if (levelFilter.value !== "ALL" && log.level !== levelFilter.value) return false;
    if (q) {
      const ctx = log.context && Object.keys(log.context).length ? JSON.stringify(log.context) : "";
      if (!`${log.message} ${ctx}`.toLowerCase().includes(q)) return false;
    }
    return true;
  });
});

function formatLogTime(ts: string) {
  return formatAbsolute(ts, { timeZone: props.timeZone, seconds: true });
}

function hasContext(log: RunLog) {
  return log.context && Object.keys(log.context).length > 0;
}

function levelBadgeClass(level: string) {
  if (level === "ERROR") return "bg-error-container text-on-error-container";
  if (level === "WARNING") return "bg-warning-container text-on-warning-container";
  return "bg-info-container text-on-info-container";
}

async function copyAllLogs() {
  if (!filteredLogs.value.length) return;
  const text = formatLogsForCopy(filteredLogs.value, formatLogTime);
  const ok = await copyText(text);
  if (ok) {
    window.clearTimeout(copiedTimer);
    copied.value = true;
    copiedTimer = window.setTimeout(() => {
      copied.value = false;
    }, 2200);
  } else {
    ui.warning("剪贴板不可用", "当前浏览器环境受限，请直接划选日志文本进行复制。");
  }
}

onUnmounted(() => window.clearTimeout(copiedTimer));
</script>

<template>
  <section class="flex h-full min-h-0 flex-col overflow-hidden bg-surface">
    <template v-if="run">
      <!-- Run Header -->
      <div class="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-outline-variant/60 bg-surface-low px-4 py-3.5 lg:px-6">
        <div class="min-w-0 flex-1">
          <div class="flex flex-wrap items-center gap-2">
            <div class="flex h-8 w-8 shrink-0 items-center justify-center rounded-[12px] bg-primary-container text-on-primary-container">
              <Terminal class="h-4 w-4" />
            </div>
            <h2 class="md-title-md truncate text-on-surface">
              运行 #{{ run.id }} · {{ channelName }}
            </h2>
            <StatusPill
              :tone="statusTone(displayStatus)"
              :label="statusLabel(displayStatus)"
              :pulse="run.status === 'running'"
              size="xs"
            />
            <RunBatchBadge :run="run" />
          </div>
          <div class="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-on-surface-variant">
            <span class="tabular">开始：{{ startInfo?.primary }}</span>
            <span v-if="startInfo?.secondary" class="tabular">{{ startInfo.secondary }}</span>
            <span class="tabular">耗时：{{ formatDuration(run.duration_ms) }}</span>
            <span
              v-if="scheduleWait"
              class="tabular"
              :title="scheduleWait.title"
            >
              调度等待：{{ scheduleWait.label }}
            </span>
            <span class="tabular font-mono">
              扫描 {{ run.messages_seen.toLocaleString() }} · 新增 +{{ run.messages_inserted.toLocaleString() }}
            </span>
            <span class="font-mono text-[11px]">{{ timeZone }}</span>
          </div>
        </div>

        <div class="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            class="md-btn-tonal md-btn-sm"
            :disabled="!filteredLogs.length"
            @click="copyAllLogs"
          >
            <Check v-if="copied" class="h-3.5 w-3.5 text-success" />
            <Copy v-else class="h-3.5 w-3.5" />
            {{ copied ? "已复制" : "复制日志" }}
          </button>
          <button
            v-if="showClose"
            type="button"
            data-modal-initial-focus
            class="md-icon-btn"
            aria-label="关闭日志面板"
            @click="emit('close')"
          >
            <X class="h-5 w-5" />
          </button>
        </div>
      </div>

      <!-- Run Error Callout -->
      <div
        v-if="visibleError"
        role="alert"
        class="flex shrink-0 items-start gap-2.5 border-b border-error/20 bg-error-container px-4 py-2.5 text-[12.5px] font-medium text-on-error-container lg:px-6"
      >
        <AlertTriangle class="mt-0.5 h-4 w-4 shrink-0" />
        <span class="min-w-0 break-words">运行异常：{{ visibleError }}</span>
      </div>

      <!-- Same-account merged collection context (never exposes sibling channels) -->
      <div
        v-if="sharedCollection"
        role="note"
        aria-label="同账号合并采集说明"
        class="flex shrink-0 items-start gap-2.5 border-b border-outline-variant/50 bg-info-container/55 px-4 py-2.5 text-[12px] leading-relaxed text-on-info-container lg:px-6"
      >
        <Layers class="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <div class="min-w-0">
          <span class="font-semibold">共享本次账号采集</span>
          <span class="opacity-90"> · {{ sharedCollectionSize }}</span>
          <p class="mt-0.5 opacity-90">
            同一会话的新增量可能计入多个通道，不能把各通道新增数相加作为全库增量。
          </p>
        </div>
      </div>

      <!-- Filter Strip -->
      <div class="flex shrink-0 flex-wrap items-center justify-between gap-2.5 border-b border-outline-variant/50 bg-surface-low/50 px-4 py-2.5 lg:px-6">
        <div class="md-connected-group overflow-x-auto">
          <button
            v-for="opt in LOG_LEVEL_OPTIONS"
            :key="opt.id"
            type="button"
            class="md-connected-item text-[12px]"
            :class="levelFilter === opt.id ? 'md-connected-item-active' : ''"
            @click="levelFilter = opt.id"
          >
            <span>{{ opt.label }}</span>
            <span class="tabular font-mono text-[10.5px] opacity-80">{{ levelCounts[opt.id] }}</span>
          </button>
        </div>

        <div class="relative w-full sm:w-60">
          <Search class="pointer-events-none absolute left-3.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-on-surface-variant" />
          <input
            v-model="searchQuery"
            class="md-search-pill py-1.5 pl-9 pr-8 text-[12.5px]"
            placeholder="筛选日志关键词或上下文..."
          />
          <button
            v-if="searchQuery"
            type="button"
            class="absolute right-2 top-1/2 -translate-y-1/2 rounded-full p-1 text-on-surface-variant hover:bg-on-surface/10"
            aria-label="清空日志搜索"
            @click="searchQuery = ''"
          >
            <X class="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      <!-- Non-destructive Log Refresh Error Strip (keeps displayed logs visible) -->
      <div
        v-if="error && normalizedLogs.length > 0"
        role="alert"
        class="flex shrink-0 items-center justify-between gap-3 border-b border-error/20 bg-error-container px-4 py-2 text-[12px] font-medium text-on-error-container lg:px-6"
      >
        <div class="flex min-w-0 items-center gap-2">
          <AlertTriangle class="h-4 w-4 shrink-0" />
          <span class="truncate">刷新日志失败：{{ error }}</span>
        </div>
        <button type="button" class="md-btn-danger-filled md-btn-sm shrink-0" @click="emit('retry')">
          <RefreshCw class="h-3.5 w-3.5" />
          重试
        </button>
      </div>

      <!-- Log Stream -->
      <div class="flex-1 overflow-y-auto p-4 font-mono text-[12px] scroll-thin lg:p-5">
        <div v-if="loading && !normalizedLogs.length" class="flex flex-col items-center justify-center gap-3 py-16 font-sans">
          <span class="h-6 w-6 animate-spin rounded-full border-2 border-outline-variant border-t-primary" />
          <span class="text-[13px] text-on-surface-variant">正在读取结构化日志...</span>
        </div>

        <div
          v-else-if="error && !normalizedLogs.length"
          class="flex flex-col items-center justify-center gap-3 py-16 text-center font-sans"
        >
          <div class="flex h-12 w-12 items-center justify-center rounded-[16px] bg-error-container text-on-error-container">
            <AlertTriangle class="h-5 w-5" />
          </div>
          <div class="text-[13px] font-medium text-error">读取日志失败：{{ error }}</div>
          <button type="button" class="md-btn-tonal md-btn-sm" @click="emit('retry')">
            <RefreshCw class="h-3.5 w-3.5" />
            重试
          </button>
        </div>

        <div
          v-else-if="!filteredLogs.length"
          class="flex flex-col items-center justify-center gap-2 py-16 text-center font-sans text-[13px] text-on-surface-variant"
        >
          <span>{{ normalizedLogs.length ? "当前筛选条件下无日志条目" : "本次运行未产生详细日志" }}</span>
          <button
            v-if="normalizedLogs.length && (levelFilter !== 'ALL' || searchQuery)"
            type="button"
            class="md-btn-text md-btn-sm"
            @click="
              levelFilter = 'ALL';
              searchQuery = '';
            "
          >
            重置筛选条件
          </button>
        </div>

        <div v-else class="overflow-hidden rounded-[20px] border border-outline-variant/55 bg-surface-lowest">
          <div
            v-for="log in filteredLogs"
            :key="log.id"
            class="border-b border-outline-variant/40 px-4 py-2.5 transition-colors last:border-0 hover:bg-surface-low/60"
          >
            <div class="flex flex-col gap-1.5 sm:flex-row sm:items-start sm:gap-3">
              <div class="flex shrink-0 items-center gap-2">
                <span class="tabular whitespace-nowrap text-[11px] text-on-surface-variant">
                  {{ formatLogTime(log.ts) }}
                </span>
                <span
                  class="inline-flex min-w-[46px] shrink-0 items-center justify-center rounded-full px-2 py-0.5 font-sans text-[10.5px] font-bold"
                  :class="levelBadgeClass(log.level)"
                >
                  {{ logLevelLabel(log.level) }}
                </span>
              </div>
              <span class="min-w-0 flex-1 break-words leading-relaxed text-on-surface">
                {{ log.message }}
              </span>
            </div>
            <pre
              v-if="hasContext(log)"
              class="mt-2 overflow-x-auto rounded-[12px] bg-surface-container px-3 py-2 text-[11px] leading-relaxed text-on-surface-variant scroll-thin sm:ml-[214px]"
            >{{ JSON.stringify(log.context, null, 2) }}</pre>
          </div>
        </div>
      </div>
    </template>

    <div
      v-else
      class="flex flex-1 flex-col items-center justify-center gap-3 p-6 text-center text-on-surface-variant"
    >
      <div class="flex h-14 w-14 items-center justify-center rounded-[20px] bg-surface-container text-on-surface-variant">
        <Terminal class="h-6 w-6" />
      </div>
      <div class="md-title-sm text-on-surface">选择一次运行查看结构化日志</div>
      <p class="md-body-sm max-w-xs text-on-surface-variant">
        支持按日志级别筛选、关键词检索及 JSON 上下文检视。
      </p>
    </div>
  </section>
</template>
