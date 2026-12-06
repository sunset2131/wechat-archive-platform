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
  backfillCountBadges,
  backfillStatusLabel,
  backfillStatusTone,
  canPauseBackfill,
  canResumeBackfill,
  canStartBackfill,
  computeBackfillProgress,
  hasRetriableBackfillItems,
  isBackfillActive,
} from "../media";
import { formatAbsolute } from "../time";
import StatusPill from "./ui/StatusPill.vue";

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
  }>(),
  {
    loading: false,
    busy: false,
    error: "",
    timezone: "Asia/Shanghai",
    compact: false,
    closable: false,
    showRefreshChat: false,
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
const showRetryButton = computed(
  () => allowStart.value && hasRetriableBackfillItems(props.job),
);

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
  if (tone === "success") return "border-ok/25 bg-ok/10 text-ok";
  if (tone === "warning") return "border-warn/25 bg-warn/10 text-warn";
  if (tone === "danger") return "border-danger/25 bg-danger/10 text-danger";
  if (tone === "info") return "border-info/25 bg-info/10 text-info";
  return "border-line bg-subtle text-ink-2";
}
</script>

<template>
  <section
    class="rounded-xl border border-line bg-canvas/85 text-xs"
    :class="compact ? 'px-3.5 py-2.5' : 'p-4'"
    aria-label="通道历史图片回填控制"
  >
    <!-- Header & Primary Controls -->
    <div class="flex flex-wrap items-center justify-between gap-2.5">
      <div class="flex min-w-0 flex-wrap items-center gap-2">
        <div
          class="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-accent/25 bg-accent/10 text-accent"
        >
          <Images class="h-3.5 w-3.5" />
        </div>
        <div class="min-w-0">
          <div class="flex flex-wrap items-center gap-2">
            <h3 class="text-xs font-semibold text-ink">历史图片回填</h3>
            <StatusPill
              :tone="statusToneValue"
              :label="statusLabelText"
              :pulse="active"
              size="xs"
            />
            <span class="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink-3">
              按当前通道白名单串行执行
            </span>
          </div>
          <p v-if="!compact" class="mt-0.5 text-[11px] text-ink-3">
            仅扫描通道「{{ channelName }}」白名单内已归档的图片消息；服务重启后可从检查点续跑，全局同时最多运行一个回填任务。
          </p>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-1.5">
        <button
          v-if="allowStart"
          type="button"
          class="wa-btn-primary px-2.5 py-1"
          :disabled="busy || loading"
          @click="emit('start', false)"
        >
          <Play class="h-3.5 w-3.5" />
          {{ job ? "重新回填" : "开始回填" }}
        </button>

        <button
          v-if="showRetryButton"
          type="button"
          class="wa-btn px-2.5 py-1"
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
          class="wa-btn px-2.5 py-1"
          :disabled="busy"
          @click="emit('pause')"
        >
          <Pause class="h-3.5 w-3.5" />
          暂停
        </button>

        <button
          v-if="allowResume"
          type="button"
          class="wa-btn-primary px-2.5 py-1"
          :disabled="busy"
          @click="emit('resume')"
        >
          <Play class="h-3.5 w-3.5" />
          继续回填
        </button>

        <button
          v-if="showRefreshChat && job && progress.processed > 0"
          type="button"
          class="wa-btn px-2.5 py-1"
          title="重新加载当前会话以显示新回填的图片"
          @click="emit('refreshChat')"
        >
          <RefreshCw class="h-3.5 w-3.5" />
          刷新会话图片
        </button>

        <button
          type="button"
          class="wa-btn-ghost px-2 py-1"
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
          class="wa-btn-ghost px-1.5 py-1"
          aria-label="收起回填面板"
          title="收起"
          @click="emit('close')"
        >
          <X class="h-3.5 w-3.5" />
        </button>
      </div>
    </div>

    <!-- Error Banner (API / 409 conflict / job error) -->
    <div
      v-if="error || job?.error"
      class="mt-2.5 flex items-start gap-2 rounded-lg border border-danger/25 bg-danger/10 px-2.5 py-1.5 text-[11px] text-danger"
      role="alert"
    >
      <AlertTriangle class="mt-0.5 h-3.5 w-3.5 shrink-0" />
      <span class="min-w-0 break-words">{{ error || job?.error }}</span>
    </div>

    <!-- Progress Bar & Checkpoint Info -->
    <div v-if="job" class="mt-2.5 space-y-2">
      <div class="flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <div class="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-ink-2">
          <span class="tabular font-medium text-ink">
            进度：{{ progress.processed.toLocaleString() }}
            <template v-if="progress.total > 0">
              / {{ progress.total.toLocaleString() }} 条（{{ progress.percent }}%）
            </template>
            <template v-else-if="active">（正在统计白名单图片消息...）</template>
            <template v-else> 条</template>
          </span>
          <span v-if="job.checkpoint_message_id" class="tabular font-mono text-[10.5px] text-ink-3">
            检查点 #{{ job.checkpoint_message_id }}
          </span>
        </div>
        <span v-if="updatedLabel" class="tabular text-[10.5px] text-ink-3">
          更新于 {{ updatedLabel }}
        </span>
      </div>

      <!-- Progress Track -->
      <div
        class="h-1.5 w-full overflow-hidden rounded-full bg-subtle"
        role="progressbar"
        :aria-valuenow="progress.indeterminate ? undefined : progress.percent"
        aria-valuemin="0"
        aria-valuemax="100"
        aria-label="历史图片回填进度"
      >
        <div
          v-if="progress.indeterminate"
          class="h-full w-1/3 animate-pulse rounded-full bg-info"
        />
        <div
          v-else
          class="h-full rounded-full transition-all duration-300"
          :class="
            job.status === 'failed'
              ? 'bg-danger'
              : job.status === 'paused'
                ? 'bg-warn'
                : job.status === 'completed'
                  ? 'bg-ok'
                  : 'bg-accent'
          "
          :style="{ width: `${progress.percent}%` }"
        />
      </div>

      <!-- Per-status Breakdown Chips -->
      <div v-if="badges.length" class="flex flex-wrap items-center gap-1.5 pt-0.5">
        <span
          v-for="badge in badges"
          :key="badge.status"
          class="inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[10.5px] font-medium"
          :class="badgeClass(badge.tone)"
        >
          <span>{{ badge.label }}</span>
          <span class="tabular font-mono">{{ badge.count.toLocaleString() }}</span>
        </span>
      </div>
    </div>

    <!-- Idle Description when Compact & No Job -->
    <p v-else-if="compact" class="mt-2 text-[11px] text-ink-3">
      尚未为本通道运行过历史图片回填。点击「开始回填」将仅扫描当前白名单内已归档的图片消息，可随时暂停并在服务重启后从检查点继续。
    </p>
  </section>
</template>
