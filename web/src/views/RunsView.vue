<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import {
  Activity,
  Check,
  Copy,
  RefreshCw,
  Search,
  Terminal,
  X,
} from "lucide-vue-next";
import { api, formatDuration, statusLabel, statusTone } from "../api";
import type { Channel, Run, RunLog, SnapshotPolicy } from "../types";
import { copyText } from "../clipboard";
import { formatAbsolute, runStartDisplay } from "../time";
import { useUi } from "../stores/ui";
import StatusPill from "../components/ui/StatusPill.vue";
import EmptyState from "../components/ui/EmptyState.vue";
import {
  visibleSnapshotPolicyError,
  visibleSnapshotPolicyStatus,
} from "../snapshotPolicy";

const ui = useUi();
const runs = ref<Run[]>([]);
const channels = ref<Channel[]>([]);
const allowPartialSnapshot = ref(false);
const loading = ref(true);
const channelFilter = ref("");
const statusFilter = ref("");
const autoRefresh = ref(false);

const activeRun = ref<Run | null>(null);
const logs = ref<RunLog[]>([]);
const logsLoading = ref(false);
const logLevelFilter = ref<"ALL" | "INFO" | "WARNING" | "ERROR">("ALL");
const logQuery = ref("");
const copiedLogs = ref(false);
const mobileDrawerOpen = ref(false);

let logToken = 0;
let pollTimer: number | undefined;
let runsLoadToken = 0;
let copiedLogsTimer: number | undefined;

const channelMap = computed(() => new Map(channels.value.map((item) => [item.id, item])));

const filteredLogs = computed(() => {
  const q = logQuery.value.trim().toLowerCase();
  return logs.value.flatMap((log) => {
    const message = visibleSnapshotPolicyError(log.message, allowPartialSnapshot.value);
    if (!message) return [];
    if (logLevelFilter.value !== "ALL" && log.level !== logLevelFilter.value) return [];
    if (q) {
      const ctx = log.context && Object.keys(log.context).length ? JSON.stringify(log.context) : "";
      if (!`${message} ${ctx}`.toLowerCase().includes(q)) return [];
    }
    return [{ ...log, message }];
  });
});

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
  return visibleSnapshotPolicyStatus(run.status, run.error, allowPartialSnapshot.value);
}

function logTime(log: RunLog) {
  return formatAbsolute(log.ts, {
    timeZone: channelTimeZone(activeRun.value?.channel_id || 0),
    seconds: true,
  });
}

function hasContext(log: RunLog) {
  return log.context && Object.keys(log.context).length > 0;
}

async function load(silent = false) {
  const token = ++runsLoadToken;
  if (!silent) loading.value = true;
  try {
    const params = new URLSearchParams({ limit: "100" });
    if (channelFilter.value) params.set("channel_id", channelFilter.value);
    if (statusFilter.value) params.set("status", statusFilter.value);
    const [runList, channelList, snapshotPolicy] = await Promise.all([
      api<Run[]>(`/runs?${params}`),
      api<Channel[]>("/channels"),
      api<SnapshotPolicy>("/settings/snapshot-policy").catch(() => null),
    ]);
    if (token !== runsLoadToken) return;
    runs.value = runList;
    channels.value = channelList;
    allowPartialSnapshot.value = snapshotPolicy?.allow_partial_snapshot ?? false;

    if (activeRun.value) {
      const updated = runList.find((item) => item.id === activeRun.value?.id);
      if (updated) {
        activeRun.value = updated;
      } else {
        activeRun.value = runList[0] || null;
        if (activeRun.value) void fetchLogs(activeRun.value);
      }
    } else if (runList.length) {
      activeRun.value = runList[0];
      void fetchLogs(runList[0]);
    }
  } catch (e) {
    if (token === runsLoadToken && !silent) ui.error("加载运行记录失败", (e as Error).message);
  } finally {
    if (token === runsLoadToken) loading.value = false;
  }
}

async function fetchLogs(run: Run) {
  const token = ++logToken;
  logs.value = [];
  logsLoading.value = true;
  try {
    const result = await api<RunLog[]>(`/runs/${run.id}/logs`);
    if (token !== logToken) return;
    logs.value = result;
  } catch (e) {
    if (token === logToken) ui.error("加载日志失败", (e as Error).message);
  } finally {
    if (token === logToken) logsLoading.value = false;
  }
}

function selectRun(run: Run) {
  activeRun.value = run;
  logLevelFilter.value = "ALL";
  logQuery.value = "";
  mobileDrawerOpen.value = true;
  void fetchLogs(run);
}

async function copyAllLogs() {
  if (!filteredLogs.value.length) return;
  const text = filteredLogs.value
    .map((log) => `${logTime(log)} [${log.level}] ${log.message}`)
    .join("\n");
  const ok = await copyText(text);
  if (ok) {
    window.clearTimeout(copiedLogsTimer);
    copiedLogs.value = true;
    copiedLogsTimer = window.setTimeout(() => {
      copiedLogs.value = false;
    }, 2000);
  } else {
    ui.warning("剪贴板不可用", "请直接划选日志文本进行复制。");
  }
}

watch([channelFilter, statusFilter], () => load(false));

watch(autoRefresh, (enabled) => {
  window.clearInterval(pollTimer);
  if (enabled) {
    pollTimer = window.setInterval(() => {
      void load(true);
      if (activeRun.value && (activeRun.value.status === "running" || activeRun.value.status === "pending")) {
        void fetchLogs(activeRun.value);
      }
    }, 10_000);
  }
});

onMounted(() => load(false));
onUnmounted(() => {
  window.clearInterval(pollTimer);
  runsLoadToken += 1;
  window.clearTimeout(copiedLogsTimer);
});
</script>

<template>
  <div class="flex h-full min-h-0 flex-col overflow-hidden bg-canvas">
    <!-- Top Filter Toolbar -->
    <div class="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-line bg-surface px-4 py-2.5 lg:px-6">
      <div class="flex flex-wrap items-center gap-2">
        <select v-model="channelFilter" class="wa-select">
          <option value="">全部通道</option>
          <option v-for="channel in channels" :key="channel.id" :value="String(channel.id)">
            {{ channel.name }}
          </option>
        </select>

        <div class="inline-flex flex-wrap rounded-lg border border-line bg-canvas p-0.5 text-[11px]">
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
            class="rounded-md px-2.5 py-1 font-medium transition-colors"
            :class="statusFilter === opt.id ? 'bg-surface text-ink shadow-hairline' : 'text-ink-3 hover:text-ink-2'"
            @click="statusFilter = opt.id"
          >
            {{ opt.label }}
          </button>
        </div>
      </div>

      <div class="flex items-center gap-2">
        <label class="flex cursor-pointer items-center gap-2 text-xs text-ink-2">
          <button
            type="button"
            role="switch"
            :aria-checked="autoRefresh"
            class="wa-switch"
            :class="autoRefresh ? 'bg-accent' : 'bg-muted'"
            @click="autoRefresh = !autoRefresh"
          >
            <span
              class="inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform"
              :class="autoRefresh ? 'translate-x-4' : 'translate-x-0.5'"
            />
          </button>
          <span>10s 自动刷新</span>
        </label>

        <button type="button" class="wa-btn" :disabled="loading" @click="load(false)">
          <RefreshCw class="h-3.5 w-3.5" :class="loading ? 'animate-spin' : ''" />
          刷新
        </button>
      </div>
    </div>

    <!-- Split Workspace -->
    <div class="flex min-h-0 flex-1 overflow-hidden">
      <!-- Left: Run Timeline List -->
      <div class="flex min-h-0 w-full flex-col border-r border-line bg-surface lg:w-[440px] lg:shrink-0">
        <div v-if="loading && !runs.length" class="flex flex-1 items-center justify-center">
          <span class="h-5 w-5 animate-spin rounded-full border-2 border-line-strong border-t-accent" />
        </div>

        <EmptyState
          v-else-if="!runs.length"
          :icon="Activity"
          title="没有匹配的运行记录"
          description="调整上方通道或状态筛选，或在通道页面手动触发一次抓取。"
        />

        <div v-else class="flex-1 divide-y divide-line overflow-y-auto scroll-thin">
          <button
            v-for="run in runs"
            :key="run.id"
            type="button"
            class="flex w-full flex-col gap-1.5 px-4 py-3 text-left transition-colors"
            :class="
              activeRun?.id === run.id
                ? 'bg-accent/10'
                : 'hover:bg-subtle/60'
            "
            @click="selectRun(run)"
          >
            <div class="flex items-center justify-between gap-2">
              <div class="flex min-w-0 items-center gap-2">
                <span class="tabular shrink-0 font-mono text-xs font-semibold text-ink-2">#{{ run.id }}</span>
                <span class="truncate text-xs font-semibold text-ink">{{ channelName(run.channel_id) }}</span>
              </div>
              <StatusPill
              :tone="statusTone(displayedStatus(run))"
              :label="statusLabel(displayedStatus(run))"
                :pulse="run.status === 'running'"
                size="xs"
              />
            </div>

            <div class="flex items-center justify-between gap-2 text-[11px] text-ink-2">
              <span class="tabular truncate">{{ runTime(run).primary }}</span>
              <span class="tabular shrink-0 font-mono text-ink-3">
                {{ formatDuration(run.duration_ms) }}
              </span>
            </div>

            <div v-if="runTime(run).secondary" class="tabular text-[10.5px] text-ink-3">
              {{ runTime(run).secondary }}
            </div>

            <div class="flex items-center justify-between gap-2 text-[11px]">
              <span class="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink-3">
                {{ run.trigger_type === "manual" ? "手动触发" : "定时排程" }}
              </span>
              <span class="tabular font-mono text-ink-2">
                扫描 {{ run.messages_seen.toLocaleString() }} ·
                <span class="text-accent">+{{ run.messages_inserted.toLocaleString() }}</span>
              </span>
            </div>

            <div v-if="runError(run)" class="truncate text-[11px] text-danger">
              {{ runError(run) }}
            </div>
          </button>
        </div>
      </div>

      <!-- Right: Log Terminal Inspector (Desktop) -->
      <section class="hidden min-w-0 flex-1 flex-col overflow-hidden bg-canvas lg:flex">
        <template v-if="activeRun">
          <div class="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-surface px-5 py-3">
            <div class="min-w-0">
              <div class="flex items-center gap-2">
                <Terminal class="h-4 w-4 text-accent" />
                <h2 class="text-sm font-semibold text-ink">
                  运行 #{{ activeRun.id }} · {{ channelName(activeRun.channel_id) }}
                </h2>
                <StatusPill
                  :tone="statusTone(displayedStatus(activeRun))"
                  :label="statusLabel(displayedStatus(activeRun))"
                  size="xs"
                />
              </div>
              <div class="mt-0.5 flex flex-wrap items-center gap-2 text-[11px] text-ink-3">
                <span class="tabular">开始：{{ runTime(activeRun).primary }}</span>
                <span>·</span>
                <span class="tabular">耗时：{{ formatDuration(activeRun.duration_ms) }}</span>
                <span>·</span>
                <span class="font-mono">时区 {{ channelTimeZone(activeRun.channel_id) }}</span>
              </div>
            </div>

            <div class="flex items-center gap-2">
              <button
                type="button"
                class="wa-btn px-2.5 py-1 text-[11px]"
                :disabled="!filteredLogs.length"
                @click="copyAllLogs"
              >
                <Check v-if="copiedLogs" class="h-3.5 w-3.5 text-ok" />
                <Copy v-else class="h-3.5 w-3.5" />
                {{ copiedLogs ? "已复制" : "复制日志" }}
              </button>
            </div>
          </div>

          <div
            v-if="runError(activeRun)"
            class="border-b border-danger/25 bg-danger/10 px-5 py-2 text-xs text-danger"
          >
            错误信息：{{ runError(activeRun) }}
          </div>

          <!-- Log Filter Strip -->
          <div class="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-subtle/40 px-5 py-2">
            <div class="inline-flex rounded-lg border border-line bg-surface p-0.5 text-[11px]">
              <button
                v-for="lvl in ['ALL', 'INFO', 'WARNING', 'ERROR'] as const"
                :key="lvl"
                type="button"
                class="rounded-md px-2 py-0.5 font-mono font-medium transition-colors"
                :class="logLevelFilter === lvl ? 'bg-accent text-accent-fg' : 'text-ink-3 hover:text-ink'"
                @click="logLevelFilter = lvl"
              >
                {{ lvl }}
              </button>
            </div>

            <div class="relative w-56">
              <Search class="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-3" />
              <input
                v-model="logQuery"
                class="wa-input-sm pl-8"
                placeholder="筛选日志关键词..."
              />
            </div>
          </div>

          <!-- Log Output Stream -->
          <div class="flex-1 overflow-y-auto p-4 font-mono text-[11.5px] scroll-thin">
            <div v-if="logsLoading" class="flex justify-center py-16">
              <span class="h-5 w-5 animate-spin rounded-full border-2 border-line-strong border-t-accent" />
            </div>
            <div v-else-if="!filteredLogs.length" class="py-16 text-center font-sans text-xs text-ink-3">
              {{ logs.length ? "当前筛选条件下无日志条目" : "本次运行未产生详细日志" }}
            </div>
            <div v-else class="rounded-xl border border-line bg-surface p-3">
              <div
                v-for="log in filteredLogs"
                :key="log.id"
                class="border-b border-line/60 py-2 last:border-0"
              >
                <div class="flex gap-3">
                  <span class="tabular shrink-0 whitespace-nowrap text-ink-3">{{ logTime(log) }}</span>
                  <span
                    class="w-16 shrink-0 font-semibold"
                    :class="
                      log.level === 'ERROR'
                        ? 'text-danger'
                        : log.level === 'WARNING'
                          ? 'text-warn'
                          : 'text-info'
                    "
                  >
                    {{ log.level }}
                  </span>
                  <span class="min-w-0 break-all text-ink">{{ log.message }}</span>
                </div>
                <pre
                  v-if="hasContext(log)"
                  class="mt-1.5 ml-[196px] overflow-x-auto rounded-lg bg-subtle/80 px-2.5 py-1.5 text-[10.5px] text-ink-2"
                >{{ JSON.stringify(log.context, null, 2) }}</pre>
              </div>
            </div>
          </div>
        </template>

        <div v-else class="flex flex-1 items-center justify-center text-xs text-ink-3">
          从左侧选择一次运行以检视详细日志
        </div>
      </section>
    </div>

    <!-- Mobile Log Slide-Over -->
    <Transition name="fade">
      <div
        v-if="mobileDrawerOpen && activeRun"
        class="fixed inset-0 z-50 flex flex-col bg-surface lg:hidden"
      >
        <div class="flex items-center justify-between border-b border-line px-4 py-3">
          <div class="flex items-center gap-2">
            <Terminal class="h-4 w-4 text-accent" />
            <span class="font-mono text-xs font-semibold">运行 #{{ activeRun.id }} 日志</span>
          </div>
          <button
            type="button"
            class="rounded-lg p-1.5 text-ink-3 hover:bg-subtle hover:text-ink"
            @click="mobileDrawerOpen = false"
          >
            <X class="h-4 w-4" />
          </button>
        </div>
        <div class="flex-1 overflow-y-auto p-3 font-mono text-[11px] scroll-thin">
          <div v-if="logsLoading" class="flex justify-center py-12">
            <span class="h-5 w-5 animate-spin rounded-full border-2 border-line-strong border-t-accent" />
          </div>
          <div v-else-if="!logs.length" class="py-12 text-center font-sans text-xs text-ink-3">
            暂无日志
          </div>
          <div v-else class="space-y-2">
            <div v-for="log in logs" :key="log.id" class="rounded-lg border border-line bg-canvas p-2">
              <div class="flex items-center justify-between text-[10px]">
                <span class="text-ink-3">{{ logTime(log) }}</span>
                <span
                  class="font-semibold"
                  :class="log.level === 'ERROR' ? 'text-danger' : log.level === 'WARNING' ? 'text-warn' : 'text-info'"
                >
                  {{ log.level }}
                </span>
              </div>
              <div class="mt-1 break-all text-ink">{{ log.message }}</div>
            </div>
          </div>
        </div>
      </div>
    </Transition>
  </div>
</template>
