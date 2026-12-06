<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { Activity, AlertTriangle, RefreshCw } from "lucide-vue-next";
import { api, formatDuration, statusLabel, statusTone } from "../api";
import type { Channel, Run, RunLog } from "../types";
import { runStartDisplay } from "../time";
import { useUi } from "../stores/ui";
import StatusPill from "../components/ui/StatusPill.vue";
import RunBatchBadge from "../components/ui/RunBatchBadge.vue";
import RunScheduleWait from "../components/ui/RunScheduleWait.vue";
import EmptyState from "../components/ui/EmptyState.vue";
import MdSwitch from "../components/ui/MdSwitch.vue";
import ModalDialog from "../components/ui/ModalDialog.vue";
import RunLogViewer from "../components/ui/RunLogViewer.vue";
import { useIsDesktop } from "../modal";
import {
  decideRunLogRefresh,
  displayedRunStatus,
  fetchFilteredRuns,
  type InFlightRunLogState,
  type LoadedRunLogState,
} from "../runs";
import { visibleSnapshotPolicyError } from "../snapshotPolicy";

const ui = useUi();
const isDesktop = useIsDesktop();
const runs = ref<Run[]>([]);
const channels = ref<Channel[]>([]);
const allowPartialSnapshot = ref(false);
const loading = ref(true);
const loadError = ref("");
const channelFilter = ref("");
const statusFilter = ref("");
const autoRefresh = ref(false);

const activeRun = ref<Run | null>(null);
const logs = ref<RunLog[]>([]);
const logsLoading = ref(false);
const logsError = ref("");
const mobileDrawerOpen = ref(false);

let logToken = 0;
let pollTimer: number | undefined;
let runsLoadToken = 0;
let loadedLogState: LoadedRunLogState | null = null;
let inFlightLogState: InFlightRunLogState | null = null;
let unmounted = false;

const channelMap = computed(() => new Map(channels.value.map((item) => [item.id, item])));

function channelName(id: number) {
  return channelMap.value.get(id)?.name || `通道 #${id}`;
}

function channelTimeZone(id: number) {
  return channelMap.value.get(id)?.timezone || "Asia/Shanghai";
}

function runTime(run: Run) {
  return runStartDisplay(run, channelTimeZone(run.channel_id));
}

function runError(run: Run | null | undefined) {
  return visibleSnapshotPolicyError(run?.error, allowPartialSnapshot.value);
}

function displayedStatus(run: Run) {
  return displayedRunStatus(run, allowPartialSnapshot.value);
}

function clearPollTimer() {
  if (pollTimer !== undefined) {
    window.clearTimeout(pollTimer);
    pollTimer = undefined;
  }
}

function scheduleNextPoll() {
  clearPollTimer();
  if (!autoRefresh.value || unmounted) return;
  pollTimer = window.setTimeout(() => {
    pollTimer = undefined;
    if (!autoRefresh.value || unmounted) return;
    void load(true);
  }, 10_000);
}

function clearLogsAndInvalidate() {
  logToken += 1;
  inFlightLogState = null;
  loadedLogState = null;
  logs.value = [];
  logsError.value = "";
  logsLoading.value = false;
  mobileDrawerOpen.value = false;
}

async function load(silent = false) {
  if (!silent) {
    clearPollTimer();
  }
  const token = ++runsLoadToken;
  if (!silent) {
    loading.value = true;
    loadError.value = "";
  }
  try {
    const [filteredResult, channelList] = await Promise.all([
      fetchFilteredRuns({
        request: api,
        channelId: channelFilter.value,
        statusFilter: statusFilter.value,
        knownAllowPartialSnapshot: allowPartialSnapshot.value,
      }),
      api<Channel[]>("/channels"),
    ]);
    if (unmounted || token !== runsLoadToken) return;

    const runList = filteredResult.runs;
    runs.value = runList;
    channels.value = channelList;
    allowPartialSnapshot.value = filteredResult.allowPartialSnapshot;
    loadError.value = "";

    const previousActive = activeRun.value;
    const nextActive = previousActive
      ? runList.find((item) => item.id === previousActive.id) ?? runList[0] ?? null
      : runList[0] ?? null;

    activeRun.value = nextActive;

    const decision = decideRunLogRefresh({
      mode: silent ? "auto" : "manual",
      previousActiveRun: previousActive,
      nextActiveRun: nextActive,
      loadedState: loadedLogState,
      inFlightState: inFlightLogState,
      displayedLogCount: logs.value.length,
    });

    if (decision.kind === "clear") {
      clearLogsAndInvalidate();
    } else if (decision.kind === "fetch") {
      void fetchLogs(decision.run, {
        silent: decision.silent,
        preserveLogs: decision.preserveLogs,
      });
    }
  } catch (e) {
    if (!unmounted && token === runsLoadToken && !silent) {
      loadError.value = (e as Error).message;
      ui.error("加载运行记录失败", (e as Error).message);
    }
  } finally {
    if (!unmounted && token === runsLoadToken) {
      loading.value = false;
      scheduleNextPoll();
    }
  }
}

async function fetchLogs(
  run: Run | null,
  options: { silent?: boolean; preserveLogs?: boolean } = {},
) {
  if (!run) {
    clearLogsAndInvalidate();
    return;
  }
  const silent = options.silent ?? false;
  const preserveLogs = options.preserveLogs ?? false;
  const token = ++logToken;
  inFlightLogState = {
    runId: run.id,
    logCount: run.log_count,
    status: run.status,
  };

  if (!preserveLogs) {
    loadedLogState = null;
    logs.value = [];
    logsError.value = "";
    logsLoading.value = true;
  } else {
    if (!silent) {
      logsError.value = "";
    }
    logsLoading.value = false;
  }

  try {
    const result = await api<RunLog[]>(`/runs/${run.id}/logs`);
    if (unmounted || token !== logToken || activeRun.value?.id !== run.id) return;
    logs.value = result;
    logsError.value = "";
    loadedLogState = {
      runId: run.id,
      logCount: run.log_count,
      status: run.status,
      fetchedCount: result.length,
      hasError: false,
    };
  } catch (e) {
    if (unmounted || token !== logToken || activeRun.value?.id !== run.id) return;
    const message = (e as Error).message;
    logsError.value = message;
    if (!preserveLogs) {
      logs.value = [];
    }
    loadedLogState = {
      runId: run.id,
      logCount: loadedLogState?.runId === run.id ? loadedLogState.logCount : run.log_count,
      status: loadedLogState?.runId === run.id ? loadedLogState.status : run.status,
      fetchedCount: logs.value.length,
      hasError: true,
    };
    if (!silent) {
      ui.error("加载日志失败", message);
    }
  } finally {
    if (token === logToken) {
      inFlightLogState = null;
      logsLoading.value = false;
    }
  }
}

function selectRun(run: Run) {
  const isSameRun = activeRun.value?.id === run.id;
  activeRun.value = run;
  if (!isDesktop.value) {
    mobileDrawerOpen.value = true;
  }
  const preserveLogs =
    isSameRun &&
    loadedLogState?.runId === run.id &&
    (logs.value.length > 0 || !loadedLogState.hasError);
  void fetchLogs(run, { silent: false, preserveLogs });
}

function retryLogs() {
  if (!activeRun.value) return;
  const preserveLogs = loadedLogState?.runId === activeRun.value.id && logs.value.length > 0;
  void fetchLogs(activeRun.value, { silent: false, preserveLogs });
}

watch([channelFilter, statusFilter], () => {
  void load(false);
});

watch(autoRefresh, (enabled) => {
  if (enabled) {
    scheduleNextPoll();
  } else {
    clearPollTimer();
  }
});

watch(isDesktop, (desktop) => {
  if (desktop) {
    mobileDrawerOpen.value = false;
  }
});

onMounted(() => {
  void load(false);
});
onUnmounted(() => {
  unmounted = true;
  clearPollTimer();
  runsLoadToken += 1;
  logToken += 1;
});
</script>

<template>
  <div class="flex h-full min-h-0 flex-col overflow-hidden bg-surface">
    <!-- Top M3 Filter Toolbar -->
    <div
      class="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-outline-variant/50 bg-surface-low px-4 py-3 lg:px-6"
    >
      <div class="flex flex-wrap items-center gap-2.5">
        <select v-model="channelFilter" class="md-select min-w-[140px]" aria-label="按通道筛选">
          <option value="">全部通道</option>
          <option v-for="channel in channels" :key="channel.id" :value="String(channel.id)">
            {{ channel.name }}
          </option>
        </select>

        <div class="md-connected-group overflow-x-auto">
          <button
            v-for="opt in [
              { id: '', label: '全部' },
              { id: 'success', label: '成功' },
              { id: 'partial', label: '部分成功' },
              { id: 'failed', label: '失败' },
              { id: 'running', label: '运行中' },
              { id: 'pending', label: '等待中' },
            ]"
            :key="opt.id"
            type="button"
            class="md-connected-item py-1 text-[12px]"
            :class="statusFilter === opt.id ? 'md-connected-item-active' : ''"
            @click="statusFilter = opt.id"
          >
            {{ opt.label }}
          </button>
        </div>
      </div>

      <div class="flex items-center gap-3">
        <label class="flex cursor-pointer items-center gap-2 text-[12.5px] font-medium text-on-surface-variant">
          <MdSwitch v-model="autoRefresh" size="sm" aria-label="开启 10 秒自动刷新" />
          <span>10s 自动刷新</span>
        </label>

        <button
          type="button"
          class="md-btn-subtle md-btn-sm"
          :disabled="loading"
          @click="load(false)"
        >
          <RefreshCw class="h-3.5 w-3.5" :class="loading ? 'animate-spin' : ''" />
          刷新
        </button>
      </div>
    </div>

    <!-- Error Banner -->
    <div
      v-if="loadError"
      role="alert"
      class="flex shrink-0 items-center justify-between gap-3 border-b border-error/20 bg-error-container px-4 py-2.5 text-[12.5px] font-medium text-on-error-container lg:px-6"
    >
      <div class="flex items-center gap-2">
        <AlertTriangle class="h-4 w-4 shrink-0" />
        <span>加载运行记录失败：{{ loadError }}</span>
      </div>
      <button type="button" class="md-btn-danger-filled md-btn-sm" @click="load(false)">
        重试
      </button>
    </div>

    <!-- Split Workspace -->
    <div class="flex min-h-0 flex-1 overflow-hidden">
      <!-- Left: Run Timeline List -->
      <div
        class="flex min-h-0 w-full flex-col border-r border-outline-variant/50 bg-surface-low lg:w-[440px] lg:shrink-0"
      >
        <div v-if="loading && !runs.length" class="space-y-2.5 p-3.5">
          <div
            v-for="n in 5"
            :key="n"
            class="h-24 animate-pulse rounded-[18px] bg-surface-container"
          />
        </div>

        <EmptyState
          v-else-if="!runs.length && !loadError"
          :icon="Activity"
          title="没有匹配的运行记录"
          description="调整上方通道或状态筛选，或在通道工作台手动触发一次抓取。"
        >
          <template v-if="channelFilter || statusFilter" #action>
            <button
              type="button"
              class="md-btn-tonal md-btn-sm"
              @click="
                channelFilter = '';
                statusFilter = '';
              "
            >
              重置筛选
            </button>
          </template>
        </EmptyState>

        <div v-else class="flex-1 space-y-1.5 overflow-y-auto p-3 scroll-thin">
          <button
            v-for="run in runs"
            :key="run.id"
            type="button"
            class="flex w-full flex-col gap-1.5 rounded-[18px] px-4 py-3 text-left transition-all duration-150"
            :class="
              activeRun?.id === run.id
                ? 'bg-secondary-container text-on-secondary-container shadow-m3-1'
                : 'bg-surface-lowest/75 text-on-surface hover:bg-surface-lowest'
            "
            @click="selectRun(run)"
          >
            <div class="flex items-center justify-between gap-2">
              <div class="flex min-w-0 items-center gap-2">
                <span class="tabular shrink-0 font-mono text-[12px] font-bold opacity-80">
                  #{{ run.id }}
                </span>
                <span class="truncate text-[13px] font-semibold">
                  {{ channelName(run.channel_id) }}
                </span>
              </div>
              <StatusPill
                :tone="statusTone(displayedStatus(run))"
                :label="statusLabel(displayedStatus(run))"
                :pulse="run.status === 'running'"
                size="xs"
              />
            </div>

            <div class="flex items-center justify-between gap-2 text-[12px] opacity-85">
              <span class="tabular truncate">{{ runTime(run).primary }}</span>
              <span class="tabular shrink-0 font-mono text-[11.5px] opacity-80">
                {{ formatDuration(run.duration_ms) }}
              </span>
            </div>

            <div v-if="runTime(run).secondary" class="tabular text-[11px] opacity-70">
              {{ runTime(run).secondary }}
            </div>

            <div class="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 text-[11.5px]">
              <div class="flex flex-wrap items-center gap-1.5">
                <span class="rounded-full bg-surface-container px-2 py-0.5 text-[10.5px] font-medium text-on-surface-variant">
                  {{ run.trigger_type === "manual" ? "手动触发" : "定时排程" }}
                </span>
                <RunBatchBadge :run="run" />
                <RunScheduleWait :run="run" class="text-[10.5px] font-medium opacity-75" />
              </div>
              <span class="tabular font-mono">
                扫描 {{ run.messages_seen.toLocaleString() }} ·
                <span class="font-bold text-primary">+{{ run.messages_inserted.toLocaleString() }}</span>
              </span>
            </div>

            <div v-if="runError(run)" class="truncate text-[11.5px] font-medium text-error">
              {{ runError(run) }}
            </div>
          </button>
        </div>
      </div>

      <!-- Right: Log Inspector (Desktop) -->
      <div class="hidden min-w-0 flex-1 overflow-hidden lg:flex lg:flex-col">
        <RunLogViewer
          :run="activeRun"
          :channel-name="activeRun ? channelName(activeRun.channel_id) : ''"
          :time-zone="activeRun ? channelTimeZone(activeRun.channel_id) : 'Asia/Shanghai'"
          :logs="logs"
          :loading="logsLoading"
          :error="logsError"
          :allow-partial-snapshot="allowPartialSnapshot"
          @retry="retryLogs"
        />
      </div>
    </div>

    <!-- Mobile Full-Screen Log Modal Sheet -->
    <ModalDialog
      :open="!isDesktop && mobileDrawerOpen && !!activeRun"
      variant="fullscreen"
      aria-label="运行日志详情"
      @close="mobileDrawerOpen = false"
    >
      <div v-if="activeRun" class="flex h-full min-h-0 w-full flex-col overflow-hidden">
        <RunLogViewer
          :run="activeRun"
          :channel-name="channelName(activeRun.channel_id)"
          :time-zone="channelTimeZone(activeRun.channel_id)"
          :logs="logs"
          :loading="logsLoading"
          :error="logsError"
          :allow-partial-snapshot="allowPartialSnapshot"
          show-close
          @retry="retryLogs"
          @close="mobileDrawerOpen = false"
        />
      </div>
    </ModalDialog>
  </div>
</template>
