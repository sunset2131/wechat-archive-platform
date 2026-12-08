<script setup lang="ts">
import { computed } from "vue";
import {
  AlertTriangle,
  Images,
  Pause,
  Play,
  RefreshCw,
  RotateCw,
  X,
} from "lucide-vue-next";
import type { MediaBackfillJob } from "../types";
import {
  resolvedSourceLabel,
  resolvedSourceSupportsMediaTools,
  type ResolvedAccountSource,
} from "../source";
import {
  backfillCountBadges,
  backfillStatusLabel,
  backfillStatusTone,
  canPauseBackfill,
  canResumeBackfill,
  canStartBackfill,
  computeBackfillProgress,
  isBackfillActive,
  shouldOfferRetryBackfill,
} from "../media";
import { formatAbsolute } from "../time";
import StatusPill from "./ui/StatusPill.vue";
import WavyProgressBar from "./ui/WavyProgressBar.vue";

const props = withDefaults(
  defineProps<{
    channelName: string;
    job: MediaBackfillJob | null;
    loading?: boolean;
    busy?: boolean;
    error?: string;
    timezone?: string;
    compact?: boolean;
    closable?: boolean;
    showRefreshChat?: boolean;
    sourceType?: ResolvedAccountSource;
  }>(),
  {
    loading: false,
    busy: false,
    error: "",
    timezone: "Asia/Shanghai",
    compact: false,
    closable: false,
    showRefreshChat: false,
    sourceType: "wechat",
  },
);

const emit = defineEmits<{
  start: [retryFailed: boolean];
  pause: [];
  resume: [];
  refresh: [];
  refreshChat: [];
  close: [];
}>();

const statusLabelText = computed(() => backfillStatusLabel(props.job?.status));
const statusToneValue = computed(() => backfillStatusTone(props.job?.status));
const active = computed(() => isBackfillActive(props.job));
const progress = computed(() => computeBackfillProgress(props.job));
const badges = computed(() => backfillCountBadges(props.job?.status_counts));
const allowStart = computed(() => canStartBackfill(props.job));
const allowPause = computed(() => canPauseBackfill(props.job));
const allowResume = computed(() => canResumeBackfill(props.job));
const showRetryButton = computed(() => shouldOfferRetryBackfill(props.job));
const sourceUnresolved = computed(() => props.sourceType === null);
const mediaToolsSupported = computed(() => resolvedSourceSupportsMediaTools(props.sourceType));
const sourceLabel = computed(() => resolvedSourceLabel(props.sourceType));

const progressTone = computed(() => {
  if (props.job?.status === "failed") return "danger" as const;
  if (props.job?.status === "paused") return "warning" as const;
  if (props.job?.status === "completed") return "success" as const;
  return "primary" as const;
});

const updatedLabel = computed(() => {
  const ts =
    props.job?.finished_at ||
    props.job?.paused_at ||
    props.job?.updated_at ||
    props.job?.started_at ||
    props.job?.created_at;
  if (!ts) return "";
  return formatAbsolute(ts, { timeZone: props.timezone, seconds: true });
});

function badgeClass(tone: string) {
  if (tone === "success") return "bg-success-container text-on-success-container";
  if (tone === "warning") return "bg-warning-container text-on-warning-container";
  if (tone === "danger") return "bg-error-container text-on-error-container";
  if (tone === "info") return "bg-info-container text-on-info-container";
  return "bg-surface-high text-on-surface-variant";
}
</script>

<template>
  <section
    class="rounded-[20px] border border-outline-variant/55 bg-surface-container text-[12.5px]"
    :class="compact ? 'px-4 py-3' : 'p-4 sm:p-5'"
    aria-label="通道历史图片回填控制"
  >
    <div
      v-if="sourceUnresolved"
      data-testid="media-backfill-unresolved"
      class="flex items-start gap-3"
      role="note"
    >
      <div
        class="flex h-9 w-9 shrink-0 items-center justify-center rounded-[12px] bg-warning-container text-on-warning-container"
      >
        <AlertTriangle class="h-4 w-4" />
      </div>
      <div class="min-w-0">
        <div class="flex flex-wrap items-center gap-2">
          <h3 class="md-title-sm text-on-surface">历史图片回填</h3>
          <StatusPill tone="warning" label="来源未解析" size="xs" />
        </div>
        <p class="mt-0.5 text-[12px] leading-relaxed text-on-surface-variant">
          无法解析该通道的账号来源，已停用历史图片回填。请确认账号列表可用且通道关联账号仍然存在。
        </p>
      </div>
    </div>

    <div
      v-else-if="!mediaToolsSupported"
      data-testid="media-backfill-unsupported"
      class="flex items-start gap-3"
      role="note"
    >
      <div
        class="flex h-9 w-9 shrink-0 items-center justify-center rounded-[12px] bg-surface-lowest text-on-surface-variant"
      >
        <Images class="h-4 w-4" />
      </div>
      <div class="min-w-0">
        <div class="flex flex-wrap items-center gap-2">
          <h3 class="md-title-sm text-on-surface">历史图片回填</h3>
          <StatusPill tone="neutral" label="移动办公不可用" size="xs" />
        </div>
        <p class="mt-0.5 text-[12px] leading-relaxed text-on-surface-variant">
          {{ sourceLabel }}来源仅归档文本和消息类型占位，不提供本机历史图片回填；相关后台接口会拒绝媒体任务。
        </p>
      </div>
    </div>

    <template v-else>
    <!-- Header & Primary Controls -->
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div class="flex min-w-0 flex-wrap items-center gap-3">
        <div
          class="flex h-9 w-9 shrink-0 items-center justify-center rounded-[12px] bg-primary-container text-on-primary-container"
        >
          <Images class="h-4 w-4" />
        </div>
        <div class="min-w-0">
          <div class="flex flex-wrap items-center gap-2">
            <h3 class="md-title-sm text-on-surface">历史图片回填</h3>
            <StatusPill
              :tone="statusToneValue"
              :label="statusLabelText"
              :pulse="active"
              size="xs"
            />
            <span class="rounded-full bg-surface-lowest px-2.5 py-0.5 text-[10.5px] font-medium text-on-surface-variant">
              按白名单串行执行
            </span>
          </div>
          <p v-if="!compact" class="mt-0.5 text-[12px] text-on-surface-variant">
            仅扫描通道「{{ channelName }}」白名单内已归档的图片消息；服务重启后可从检查点续跑，全局同时最多运行一个回填任务。
          </p>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-1.5">
        <button
          v-if="allowStart"
          type="button"
          class="md-btn-filled md-btn-sm"
          :disabled="busy || loading"
          @click="emit('start', false)"
        >
          <Play class="h-3.5 w-3.5" />
          {{ job ? "重新回填" : "开始回填" }}
        </button>

        <button
          v-if="showRetryButton"
          type="button"
          class="md-btn-tonal md-btn-sm"
          :disabled="busy || loading"
          title="重新处理失败、未下载或缺少依赖的历史图片"
          @click="emit('start', true)"
        >
          <RotateCw class="h-3.5 w-3.5" />
          重试未就绪项
        </button>

        <button
          v-if="allowPause"
          type="button"
          class="md-btn-tonal md-btn-sm"
          :disabled="busy"
          @click="emit('pause')"
        >
          <Pause class="h-3.5 w-3.5" />
          暂停
        </button>

        <button
          v-if="allowResume"
          type="button"
          class="md-btn-filled md-btn-sm"
          :disabled="busy"
          @click="emit('resume')"
        >
          <Play class="h-3.5 w-3.5" />
          继续回填
        </button>

        <button
          v-if="showRefreshChat && job && progress.processed > 0"
          type="button"
          class="md-btn-subtle md-btn-sm"
          title="重新加载当前会话以显示新回填的图片"
          @click="emit('refreshChat')"
        >
          <RefreshCw class="h-3.5 w-3.5" />
          刷新会话图片
        </button>

        <button
          type="button"
          class="md-icon-btn h-8 w-8"
          :disabled="loading"
          aria-label="刷新回填进度"
          title="刷新回填进度"
          @click="emit('refresh')"
        >
          <RefreshCw class="h-3.5 w-3.5" :class="loading ? 'animate-spin' : ''" />
        </button>

        <button
          v-if="closable"
          type="button"
          class="md-icon-btn h-8 w-8"
          aria-label="收起回填面板"
          title="收起"
          @click="emit('close')"
        >
          <X class="h-4 w-4" />
        </button>
      </div>
    </div>

    <!-- Error Banner -->
    <div
      v-if="error || job?.error"
      class="mt-3 flex items-start gap-2 rounded-[14px] bg-error-container px-3.5 py-2 text-[12px] font-medium text-on-error-container"
      role="alert"
    >
      <AlertTriangle class="mt-0.5 h-4 w-4 shrink-0" />
      <span class="min-w-0 break-words">{{ error || job?.error }}</span>
    </div>

    <!-- Progress Bar & Checkpoint Info -->
    <div v-if="job" class="mt-3.5 space-y-2.5">
      <div class="flex flex-wrap items-center justify-between gap-2 text-[12px]">
        <div class="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-on-surface-variant">
          <span class="tabular font-semibold text-on-surface">
            进度：{{ progress.processed.toLocaleString() }}
            <template v-if="progress.total > 0">
              / {{ progress.total.toLocaleString() }} 条（{{ progress.percent }}%）
            </template>
            <template v-else-if="active">（正在统计白名单图片消息...）</template>
            <template v-else> 条</template>
          </span>
          <span
            v-if="job.checkpoint_message_id"
            class="tabular rounded-full bg-surface-lowest px-2 py-0.5 font-mono text-[10.5px] text-on-surface-variant"
          >
            检查点 #{{ job.checkpoint_message_id }}
          </span>
        </div>
        <span v-if="updatedLabel" class="tabular text-[11px] text-on-surface-variant">
          更新于 {{ updatedLabel }}
        </span>
      </div>

      <!-- M3 Expressive Wavy Progress Indicator -->
      <WavyProgressBar
        :percent="progress.percent"
        :indeterminate="progress.indeterminate"
        :wavy="active"
        :tone="progressTone"
        aria-label="历史图片回填进度"
      />

      <!-- Per-status Breakdown Chips -->
      <div v-if="badges.length" class="flex flex-wrap items-center gap-1.5 pt-0.5">
        <span
          v-for="badge in badges"
          :key="badge.status"
          class="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold"
          :class="badgeClass(badge.tone)"
        >
          <span>{{ badge.label }}</span>
          <span class="tabular font-mono">{{ badge.count.toLocaleString() }}</span>
        </span>
      </div>
    </div>

    <!-- Idle Description when Compact & No Job -->
    <p v-else-if="compact" class="mt-2.5 text-[12px] leading-relaxed text-on-surface-variant">
      尚未为本通道运行过历史图片回填。点击「开始回填」将仅扫描当前白名单内已归档的图片消息，可随时暂停并在服务重启后从检查点继续。
    </p>
    </template>
  </section>
</template>
