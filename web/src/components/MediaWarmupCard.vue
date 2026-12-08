<script setup lang="ts">
import { computed, ref } from "vue";
import {
  AlertTriangle,
  CloudDownload,
  FolderSearch,
  RefreshCw,
  Square,
  Timer,
  Waypoints,
} from "lucide-vue-next";
import type { MediaWarmupPlan } from "../types";
import {
  resolvedSourceLabel,
  resolvedSourceSupportsMediaTools,
  type ResolvedAccountSource,
} from "../source";
import {
  isWarmupActive,
  isWarmupStopping,
  isWarmupWatching,
  walkCommand,
  warmupGroups,
  warmupMonthLabel,
  warmupProgress,
  warmupStatusLabel,
  warmupStatusTone,
  warmupSummaryLine,
} from "../warmup";
import { formatAbsolute } from "../time";
import CopyCodeBlock from "./ui/CopyCodeBlock.vue";
import MdTooltip from "./ui/MdTooltip.vue";
import StatusPill from "./ui/StatusPill.vue";
import WavyProgressBar from "./ui/WavyProgressBar.vue";

const props = withDefaults(
  defineProps<{
    channelName: string;
    plan: MediaWarmupPlan | null;
    loading?: boolean;
    busy?: boolean;
    error?: string;
    walkConversation?: string | null;
    timezone?: string;
    sourceType?: ResolvedAccountSource;
  }>(),
  {
    loading: false,
    busy: false,
    error: "",
    walkConversation: null,
    timezone: "Asia/Shanghai",
    sourceType: "wechat",
  },
);

const emit = defineEmits<{
  start: [mode: "sweep" | "watch", minutes: number];
  stop: [];
  refresh: [];
}>();

const job = computed(() => props.plan?.job ?? null);
const active = computed(() => isWarmupActive(job.value));
const pending = computed(() => props.plan?.pending_total ?? 0);
const groups = computed(() => warmupGroups(props.plan));
const progress = computed(() => warmupProgress(job.value));
const minutes = ref(15);
const command = computed(() => walkCommand(props.walkConversation));
const sourceUnresolved = computed(() => props.sourceType === null);
const mediaToolsSupported = computed(() => resolvedSourceSupportsMediaTools(props.sourceType));
const sourceLabel = computed(() => resolvedSourceLabel(props.sourceType));

const progressTone = computed(() => {
  if (job.value?.status === "failed") return "danger" as const;
  if (job.value?.status === "cancelled") return "warning" as const;
  if (job.value?.status === "completed") {
    return job.value.matched > 0 ? ("success" as const) : ("neutral" as const);
  }
  return "primary" as const;
});

const stopping = computed(() => isWarmupStopping(job.value));
const watching = computed(() => isWarmupWatching(job.value));
const statusTone = computed(() => {
  if (stopping.value) return "warning" as const;
  if (watching.value) return "info" as const;
  return warmupStatusTone(job.value?.status);
});
const statusLabel = computed(() => {
  if (stopping.value) return "停止中";
  if (watching.value) return "记录中";
  return warmupStatusLabel(job.value?.status);
});
const summary = computed(() => warmupSummaryLine(job.value));
const showProgress = computed(
  () => active.value || (job.value?.matched ?? 0) > 0,
);
const updatedLabel = computed(() => {
  const ts = job.value?.finished_at || job.value?.started_at || job.value?.created_at;
  if (!ts) return "";
  return formatAbsolute(ts, { timeZone: props.timezone, seconds: false });
});
</script>

<template>
  <section class="md-card-filled overflow-hidden" aria-label="客户端图片补采">
    <div
      v-if="sourceUnresolved"
      data-testid="media-warmup-unresolved"
      class="flex items-start gap-3 p-4 sm:p-5"
      role="note"
    >
      <div
        class="flex h-10 w-10 shrink-0 items-center justify-center rounded-[14px] bg-warning-container text-on-warning-container"
      >
        <AlertTriangle class="h-5 w-5" />
      </div>
      <div class="min-w-0">
        <div class="flex flex-wrap items-center gap-2">
          <h3 class="md-title-sm text-on-surface">客户端图片补采</h3>
          <StatusPill tone="warning" label="来源未解析" size="xs" />
        </div>
        <p class="md-body-sm mt-0.5 text-on-surface-variant">
          无法解析该通道的账号来源，已停用客户端图片补采与微信查看器走查。请确认账号列表可用且通道关联账号仍然存在。
        </p>
      </div>
    </div>

    <div
      v-else-if="!mediaToolsSupported"
      data-testid="media-warmup-unsupported"
      class="flex items-start gap-3 p-4 sm:p-5"
      role="note"
    >
      <div
        class="flex h-10 w-10 shrink-0 items-center justify-center rounded-[14px] bg-surface-container text-on-surface-variant"
      >
        <CloudDownload class="h-5 w-5" />
      </div>
      <div class="min-w-0">
        <div class="flex flex-wrap items-center gap-2">
          <h3 class="md-title-sm text-on-surface">客户端图片补采</h3>
          <StatusPill tone="neutral" label="移动办公不可用" size="xs" />
        </div>
        <p class="md-body-sm mt-0.5 text-on-surface-variant">
          {{ sourceLabel }}来源仅归档文本和消息类型占位，不提供客户端图片补采或微信查看器走查。
        </p>
      </div>
    </div>

    <template v-else>
    <div class="p-4 sm:p-5">
      <div class="flex items-start justify-between gap-3">
        <div class="flex min-w-0 flex-1 items-center gap-3">
          <div
            class="flex h-10 w-10 shrink-0 items-center justify-center rounded-[14px] bg-primary-container text-on-primary-container"
          >
            <CloudDownload class="h-5 w-5" />
          </div>
          <div class="min-w-0">
            <div class="flex flex-wrap items-center gap-2">
              <h3 class="md-title-sm text-on-surface">客户端图片补采</h3>
              <StatusPill :tone="statusTone" :label="statusLabel" :pulse="active" size="xs" />
            </div>
            <p class="md-body-sm mt-0.5 text-on-surface-variant">
              先扫描本机已有文件，再让微信查看器把仍在服务端的图片取回
            </p>
          </div>
        </div>
        <MdTooltip text="刷新待补采清单">
          <button
            type="button"
            class="md-icon-btn"
            :disabled="loading"
            aria-label="刷新待补采清单"
            @click="emit('refresh')"
          >
            <RefreshCw class="h-4 w-4" :class="loading ? 'animate-spin' : ''" />
          </button>
        </MdTooltip>
      </div>

      <div class="mt-4 grid grid-cols-3 gap-1.5 sm:gap-2">
        <div class="rounded-[16px] bg-surface-lowest px-2.5 py-2.5 sm:px-3">
          <div class="md-label-sm text-on-surface-variant">待补采</div>
          <div class="md-headline-sm tabular mt-1 text-on-surface">
            {{ pending }}<span class="md-label-sm ml-1 font-medium text-on-surface-variant">张</span>
          </div>
        </div>
        <div class="rounded-[16px] bg-surface-lowest px-2.5 py-2.5 sm:px-3">
          <div class="md-label-sm text-on-surface-variant">已补回</div>
          <div class="md-headline-sm tabular mt-1 text-on-surface">
            {{ job?.matched ?? 0 }}<span class="md-label-sm ml-1 font-medium text-on-surface-variant">张</span>
          </div>
        </div>
        <div class="rounded-[16px] bg-surface-lowest px-2.5 py-2.5 sm:px-3">
          <div class="md-label-sm text-on-surface-variant">扫描文件</div>
          <div class="md-headline-sm tabular mt-1 text-on-surface">
            {{ job?.scanned ?? 0 }}
          </div>
        </div>
      </div>

      <div v-if="showProgress" class="mt-3">
        <WavyProgressBar
          :percent="progress.percent"
          :indeterminate="progress.indeterminate"
          :tone="progressTone"
          :aria-label="statusLabel"
        />
        <p class="md-body-sm mt-1.5 text-on-surface-variant" aria-live="polite">{{ summary }}</p>
      </div>
      <p
        v-else-if="job"
        class="md-body-sm mt-3 flex flex-wrap items-center gap-x-2 text-on-surface-variant"
      >
        <span aria-live="polite">{{ summary }}</span>
        <span v-if="updatedLabel" class="md-label-sm opacity-75">· {{ updatedLabel }}</span>
      </p>

      <div v-if="groups.length" class="mt-3 flex flex-wrap gap-1.5">
        <span
          v-for="group in groups"
          :key="`${group.username}:${group.month}`"
          class="md-chip md-chip-selected !cursor-default"
        >
          {{ warmupMonthLabel(group.month) }}
          <span class="tabular opacity-80">{{ group.count }}</span>
        </span>
      </div>

      <p
        v-if="error"
        class="md-body-sm mt-3 rounded-[12px] bg-error-container px-3 py-2 text-on-error-container"
      >
        {{ error }}
      </p>

      <div class="mt-4 flex flex-wrap items-center gap-2">
        <button
          type="button"
          class="md-btn-filled"
          :disabled="busy || active || !pending"
          @click="emit('start', 'sweep', minutes)"
        >
          <FolderSearch class="h-4 w-4" />
          扫描本机
        </button>
        <button
          type="button"
          class="md-btn-tonal"
          :disabled="busy || active || !pending"
          @click="emit('start', 'watch', minutes)"
        >
          <Timer class="h-4 w-4" />
          记录 {{ minutes }} 分钟
        </button>
        <div class="md-connected-group" role="group" aria-label="记录时长">
          <button
            v-for="value in [5, 15, 30]"
            :key="value"
            type="button"
            class="md-connected-item"
            :class="{ 'md-connected-item-active': minutes === value }"
            :aria-pressed="minutes === value"
            @click="minutes = value"
          >
            {{ value }}
          </button>
        </div>
        <button
          v-if="active"
          type="button"
          class="md-btn-outlined"
          :disabled="busy"
          @click="emit('stop')"
        >
          <Square class="h-3.5 w-3.5" />
          停止
        </button>
      </div>
    </div>

    <div class="border-t border-outline-variant/45 bg-surface-low px-4 py-4 sm:px-5">
      <div class="flex items-center gap-2">
        <Waypoints class="h-4 w-4 text-on-surface-variant" />
        <h4 class="md-title-sm text-on-surface">微信查看器走查</h4>
      </div>
      <p class="md-body-sm mt-1 text-on-surface-variant">
        在微信里打开该会话的任意一张图片，然后运行下面的命令。它只发送方向键，不点击任何按钮；查看器失焦即停。
      </p>
      <div class="mt-2">
        <CopyCodeBlock :text="command" label="PowerShell" />
      </div>
      <p class="md-label-sm mt-2 text-on-surface-variant/80">
        副作用：打开会话会把消息标为已读。
      </p>
    </div>
    </template>
  </section>
</template>
