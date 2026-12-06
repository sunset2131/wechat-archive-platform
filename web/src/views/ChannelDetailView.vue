<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { RouterLink, useRoute } from "vue-router";
import {
  Activity,
  AlertTriangle,
  Cable,
  ChevronDown,
  Clock,
  Images,
  KeyRound,
  MessageSquareText,
  PanelLeft,
  PanelRight,
  Pause,
  Pencil,
  Play,
  RefreshCw,
  Search,
  ShieldCheck,
  Terminal,
  X,
} from "lucide-vue-next";
import { api, formatDuration, statusLabel, statusTone } from "../api";
import type { Channel, Conversation, MediaBackfillJob, Run, RunLog, SnapshotPolicy } from "../types";
import { accessNeedsAttention, resolveMainEndpoint } from "../access";
import { senderAvatarClass } from "../chat";
import {
  backfillStatusLabel,
  computeBackfillProgress,
  isBackfillActive,
} from "../media";
import { formatAbsolute, runStartDisplay, scheduleLast, scheduleNext } from "../time";
import { useNow } from "../useNow";
import { useUi } from "../stores/ui";
import { useWorkspace } from "../stores/workspace";
import {
  visibleSnapshotPolicyError,
  visibleSnapshotPolicyStatus,
} from "../snapshotPolicy";
import ChatReader from "../components/ChatReader.vue";
import ChannelAccessPanel from "../components/ChannelAccessPanel.vue";
import ChannelMediaBackfillCard from "../components/ChannelMediaBackfillCard.vue";
import CredentialVaultModal from "../components/CredentialVaultModal.vue";
import StatusPill from "../components/ui/StatusPill.vue";
import CopyCodeBlock from "../components/ui/CopyCodeBlock.vue";
import EmptyState from "../components/ui/EmptyState.vue";

type ChannelSourceItem = Conversation & { conversation_id: number; archived_count: number };

const route = useRoute();
const ui = useUi();
const workspace = useWorkspace();
const now = useNow();

const channelId = computed(() => Number(route.params.id));
const channel = ref<Channel | null>(null);
const allowPartialSnapshot = ref(false);
const sources = ref<ChannelSourceItem[]>([]);
const runs = ref<Run[]>([]);
const selected = ref<ChannelSourceItem | null>(null);
const tab = ref<"chats" | "runs" | "access">("chats");
const loading = ref(true);
const error = ref("");

// Chat sidebar controls
const sourceQuery = ref("");
const sourceKind = ref<"all" | "group" | "private">("all");
const sourceSort = ref<"count" | "name">("count");
const mobileSourcesOpen = ref(false);
const inspectorOpen = ref(false);

// Run log viewer inside Runs tab
const activeRun = ref<Run | null>(null);
const runLogs = ref<RunLog[]>([]);
const runLogsLoading = ref(false);
const runLogsError = ref("");
let runLogToken = 0;

// Per-channel historical media backfill state
const chatReaderRef = ref<InstanceType<typeof ChatReader> | null>(null);
const backfillJob = ref<MediaBackfillJob | null>(null);
const backfillLoading = ref(false);
const backfillBusy = ref(false);
const backfillError = ref("");
const backfillDrawerOpen = ref(false);
let backfillToken = 0;
let backfillPollTimer: number | undefined;
const BACKFILL_POLL_MS = 2500;

// Actions & rotation dropdown
const actionBusy = ref(false);
const rotatingToken = ref(false);
const rotatingDb = ref(false);
const rotating = computed(() => rotatingToken.value || rotatingDb.value);
const rotateMenuOpen = ref(false);
const rotateMenuRef = ref<HTMLElement | null>(null);

let detailToken = 0;

const credential = ref<{
  channel: Channel;
  open: boolean;
  title: string;
  token: string;
  dbRole: string;
  dbPassword: string;
  dbSchema: string;
} | null>(null);

const timeZone = computed(() => channel.value?.timezone || "Asia/Shanghai");
const lastRun = computed(() =>
  channel.value ? scheduleLast(channel.value.last_run_at, channel.value.timezone, now.value) : null,
);
const nextRun = computed(() =>
  channel.value
    ? scheduleNext(channel.value.next_run_at, {
        enabled: channel.value.enabled,
        timeZone: channel.value.timezone,
        now: now.value,
      })
    : null,
);
const accessWarning = computed(() => (channel.value ? accessNeedsAttention(channel.value) : false));
const mainEndpoint = computed(() =>
  channel.value
    ? resolveMainEndpoint(
        channel.value.api_access,
        typeof window !== "undefined" ? window.location.origin : "",
      )
    : null,
);
const backfillActive = computed(() => isBackfillActive(backfillJob.value));
const backfillProgress = computed(() => computeBackfillProgress(backfillJob.value));
const showToolbarBackfillStrip = computed(() => backfillDrawerOpen.value);
const visibleChannelError = computed(() =>
  visibleSnapshotPolicyError(channel.value?.last_error, allowPartialSnapshot.value),
);
const visibleRunLogs = computed(() =>
  runLogs.value.flatMap((log) => {
    const message = visibleSnapshotPolicyError(log.message, allowPartialSnapshot.value);
    return message ? [{ ...log, message }] : [];
  }),
);

function visibleRunError(run: Run | null | undefined) {
  return visibleSnapshotPolicyError(run?.error, allowPartialSnapshot.value);
}

function displayedRunStatus(run: Run) {
  return visibleSnapshotPolicyStatus(run.status, run.error, allowPartialSnapshot.value);
}

function displayedChannelStatus(value: Channel) {
  return visibleSnapshotPolicyStatus(
    value.last_status || "unknown",
    value.last_error,
    allowPartialSnapshot.value,
  );
}

const filteredSources = computed(() => {
  const q = sourceQuery.value.trim().toLowerCase();
  const list = sources.value.filter((item) => {
    if (sourceKind.value === "group" && !item.is_group) return false;
    if (sourceKind.value === "private" && item.is_group) return false;
    if (q && !`${item.display_name} ${item.username}`.toLowerCase().includes(q)) return false;
    return true;
  });
  return [...list].sort((a, b) => {
    if (sourceSort.value === "count") {
      const diff = (b.archived_count || 0) - (a.archived_count || 0);
      if (diff !== 0) return diff;
    }
    return (a.display_name || a.username).localeCompare(b.display_name || b.username, "zh-CN");
  });
});

function runTime(run: Run) {
  return runStartDisplay(run, timeZone.value);
}

function logTime(log: RunLog) {
  return formatAbsolute(log.ts, { timeZone: timeZone.value, seconds: true });
}

function stopBackfillPolling() {
  if (backfillPollTimer !== undefined) {
    window.clearTimeout(backfillPollTimer);
    backfillPollTimer = undefined;
  }
}

function scheduleBackfillPoll(id: number, token: number) {
  stopBackfillPolling();
  if (!isBackfillActive(backfillJob.value)) return;
  backfillPollTimer = window.setTimeout(() => {
    if (token !== backfillToken || channelId.value !== id) return;
    void loadBackfill({ silent: true, autoExpand: true });
  }, BACKFILL_POLL_MS);
}

async function loadBackfill(options: { silent?: boolean; autoExpand?: boolean } = {}) {
  const id = channelId.value;
  if (!id) return;
  const token = ++backfillToken;
  if (!options.silent) backfillLoading.value = true;
  const wasActive = isBackfillActive(backfillJob.value);
  try {
    const job = await api<MediaBackfillJob | null>(`/channels/${id}/media-backfill`);
    if (token !== backfillToken || channelId.value !== id) return;
    backfillJob.value = job;
    backfillError.value = "";
    if (options.autoExpand && job && (isBackfillActive(job) || job.status === "paused")) {
      backfillDrawerOpen.value = true;
    }
    if (wasActive && job && !isBackfillActive(job)) {
      if (job.status === "completed") {
        ui.success("历史图片回填已完成", "点击「刷新会话图片」即可查看新归档的图片。");
      } else if (job.status === "failed") {
        ui.error("历史图片回填中断", job.error || "请检查状态后重试。");
      }
    }
    scheduleBackfillPoll(id, token);
  } catch (e) {
    if (token !== backfillToken || channelId.value !== id) return;
    const err = e as Error & { status?: number };
    if (err.status === 404) {
      backfillJob.value = null;
      backfillError.value = "";
    } else if (!options.silent) {
      backfillError.value = err.message;
    }
    stopBackfillPolling();
  } finally {
    if (token === backfillToken) backfillLoading.value = false;
  }
}

async function startBackfill(retryFailed = false) {
  const target = channel.value;
  if (!target || backfillBusy.value) return;
  backfillBusy.value = true;
  backfillError.value = "";
  try {
    const job = await api<MediaBackfillJob>(`/channels/${target.id}/media-backfill/start`, {
      method: "POST",
      body: JSON.stringify({ retry_failed: retryFailed }),
    });
    if (channelId.value !== target.id) return;
    backfillJob.value = job;
    backfillDrawerOpen.value = true;
    ui.success(
      retryFailed ? "已启动未就绪图片重试" : "已启动历史图片回填",
      `通道「${target.name}」正在后台按白名单扫描历史图片。`,
    );
    scheduleBackfillPoll(target.id, ++backfillToken);
  } catch (e) {
    const message = (e as Error).message;
    backfillError.value = message;
    ui.error("无法启动历史图片回填", message);
  } finally {
    backfillBusy.value = false;
  }
}

async function pauseBackfill() {
  const target = channel.value;
  if (!target || backfillBusy.value) return;
  backfillBusy.value = true;
  backfillError.value = "";
  try {
    const job = await api<MediaBackfillJob>(`/channels/${target.id}/media-backfill/pause`, {
      method: "POST",
    });
    if (channelId.value !== target.id) return;
    backfillJob.value = job;
    stopBackfillPolling();
    ui.success("已暂停历史图片回填", "进度检查点已保存，可随时恢复。");
  } catch (e) {
    const message = (e as Error).message;
    backfillError.value = message;
    ui.error("暂停回填失败", message);
  } finally {
    backfillBusy.value = false;
  }
}

async function resumeBackfill() {
  const target = channel.value;
  if (!target || backfillBusy.value) return;
  backfillBusy.value = true;
  backfillError.value = "";
  try {
    const job = await api<MediaBackfillJob>(`/channels/${target.id}/media-backfill/resume`, {
      method: "POST",
    });
    if (channelId.value !== target.id) return;
    backfillJob.value = job;
    ui.success("已恢复历史图片回填", "将从上次检查点继续处理剩余图片。");
    scheduleBackfillPoll(target.id, ++backfillToken);
  } catch (e) {
    const message = (e as Error).message;
    backfillError.value = message;
    ui.error("恢复回填失败", message);
  } finally {
    backfillBusy.value = false;
  }
}

function refreshCurrentChat() {
  chatReaderRef.value?.reload();
}

async function load() {
  const token = ++detailToken;
  const id = channelId.value;
  loading.value = true;
  error.value = "";
  try {
    const [detail, sourceList, runList, snapshotPolicy] = await Promise.all([
      api<Channel>(`/channels/${id}`),
      api<ChannelSourceItem[]>(`/channels/${id}/sources`),
      api<Run[]>(`/channels/${id}/runs?limit=50`),
      api<SnapshotPolicy>("/settings/snapshot-policy").catch(() => null),
    ]);
    if (token !== detailToken || channelId.value !== id) return;
    channel.value = detail;
    allowPartialSnapshot.value = snapshotPolicy?.allow_partial_snapshot ?? false;
    sources.value = sourceList;
    runs.value = runList;

    // Preserve currently selected conversation if still in whitelist
    if (selected.value) {
      const stillThere = sourceList.find((item) => item.id === selected.value?.id);
      selected.value = stillThere || sourceList[0] || null;
    } else if (sourceList.length) {
      selected.value = [...sourceList].sort((a, b) => (b.archived_count || 0) - (a.archived_count || 0))[0];
    }

    if (activeRun.value) {
      const refreshedRun = runList.find((item) => item.id === activeRun.value?.id);
      activeRun.value = refreshedRun || runList[0] || null;
    } else if (runList.length) {
      activeRun.value = runList[0];
    }
    void loadBackfill({ silent: true, autoExpand: true });
    void workspace.refreshChannels().catch(() => {});
  } catch (e) {
    if (token === detailToken && channelId.value === id) error.value = (e as Error).message;
  } finally {
    if (token === detailToken) loading.value = false;
  }
}

async function loadRunLogs(run: Run | null) {
  const token = ++runLogToken;
  runLogs.value = [];
  runLogsError.value = "";
  if (!run) {
    runLogsLoading.value = false;
    return;
  }
  runLogsLoading.value = true;
  try {
    const result = await api<RunLog[]>(`/runs/${run.id}/logs`);
    if (token !== runLogToken) return;
    runLogs.value = result;
  } catch (e) {
    if (token === runLogToken) runLogsError.value = (e as Error).message;
  } finally {
    if (token === runLogToken) runLogsLoading.value = false;
  }
}

watch(
  [tab, activeRun],
  ([currentTab, run]) => {
    if (currentTab === "runs" && run) {
      void loadRunLogs(run);
    }
  },
);

async function toggleEnabled() {
  if (!channel.value || actionBusy.value) return;
  actionBusy.value = true;
  try {
    const wasEnabled = channel.value.enabled;
    await api(`/channels/${channel.value.id}/${wasEnabled ? "pause" : "resume"}`, {
      method: "POST",
    });
    ui.success(wasEnabled ? "已暂停该通道排程" : "已启用该通道排程");
    await load();
  } catch (e) {
    ui.error("切换状态失败", (e as Error).message);
  } finally {
    actionBusy.value = false;
  }
}

async function runNow() {
  if (!channel.value || actionBusy.value) return;
  actionBusy.value = true;
  try {
    await api(`/channels/${channel.value.id}/run`, { method: "POST" });
    ui.success("已触发一次立即抓取");
    await load();
  } catch (e) {
    ui.error("触发抓取失败", (e as Error).message);
  } finally {
    actionBusy.value = false;
  }
}

async function rotateToken() {
  rotateMenuOpen.value = false;
  const target = channel.value;
  if (!target || rotating.value || credential.value) return;
  const accepted = await ui.confirm({
    title: "轮换通道 API Token？",
    description: "新 Token 生成后，当前正在使用的旧 Token 会立即失效，所有调用方需要同步更新。",
    confirmText: "确认轮换",
    tone: "danger",
  });
  if (!accepted) return;
  rotatingToken.value = true;
  try {
    const result = await api<{ api_token: string }>(`/channels/${target.id}/rotate-token`, {
      method: "POST",
    });
    credential.value = {
      channel: target,
      open: true,
      title: "通道 API Token 已轮换",
      token: result.api_token,
      dbRole: "",
      dbPassword: "",
      dbSchema: target.db_access?.schema_name || `channel_${target.id}`,
    };
  } catch (e) {
    ui.error("轮换 API Token 失败", (e as Error).message);
  } finally {
    rotatingToken.value = false;
  }
}

async function rotateDb() {
  rotateMenuOpen.value = false;
  const target = channel.value;
  if (!target || rotating.value || credential.value) return;
  const accepted = await ui.confirm({
    title: "轮换 PostgreSQL 只读密码？",
    description: "轮换后旧数据库密码将立即失效，若为旧版通道还可能分配新的隔离角色名。",
    confirmText: "确认轮换",
    tone: "danger",
  });
  if (!accepted) return;
  rotatingDb.value = true;
  try {
    const result = await api<{ db_role: string; db_password: string }>(
      `/channels/${target.id}/rotate-db-password`,
      { method: "POST" },
    );
    credential.value = {
      channel: {
        ...target,
        db_access: target.db_access ? { ...target.db_access, role: result.db_role } : null,
      },
      open: true,
      title: "PostgreSQL 只读密码已轮换",
      token: "",
      dbRole: result.db_role,
      dbPassword: result.db_password,
      dbSchema: target.db_access?.schema_name || `channel_${target.id}`,
    };
  } catch (e) {
    ui.error("轮换数据库密码失败", (e as Error).message);
  } finally {
    rotatingDb.value = false;
  }
}

async function closeCredential() {
  credential.value = null;
  await load();
}

function selectSource(item: ChannelSourceItem) {
  selected.value = item;
  mobileSourcesOpen.value = false;
}

function onDocClick(event: MouseEvent) {
  if (
    rotateMenuOpen.value &&
    rotateMenuRef.value &&
    !rotateMenuRef.value.contains(event.target as Node)
  ) {
    rotateMenuOpen.value = false;
  }
}

watch(channelId, () => {
  detailToken += 1;
  runLogToken += 1;
  backfillToken += 1;
  stopBackfillPolling();
  channel.value = null;
  sources.value = [];
  runs.value = [];
  selected.value = null;
  activeRun.value = null;
  runLogs.value = [];
  runLogsError.value = "";
  backfillJob.value = null;
  backfillError.value = "";
  backfillDrawerOpen.value = false;
  error.value = "";
  void load();
});

onMounted(() => {
  document.addEventListener("click", onDocClick);
  void load();
});

onUnmounted(() => {
  document.removeEventListener("click", onDocClick);
  stopBackfillPolling();
  runLogToken += 1;
  backfillToken += 1;
});
</script>

<template>
  <div class="flex h-full min-h-0 flex-col overflow-hidden bg-canvas">
    <div v-if="loading && !channel" class="flex flex-1 items-center justify-center">
      <span class="h-5 w-5 animate-spin rounded-full border-2 border-line-strong border-t-accent" />
    </div>

    <div v-else-if="error && !channel" class="flex flex-1 flex-col items-center justify-center gap-3 p-6">
      <AlertTriangle class="h-6 w-6 text-danger" />
      <p class="text-xs text-danger">{{ error }}</p>
      <button type="button" class="wa-btn" @click="load">重试</button>
    </div>

    <template v-else-if="channel">
      <!-- Compact Channel Studio Toolbar -->
      <div class="shrink-0 border-b border-line bg-surface px-4 py-2.5 lg:px-6">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <!-- Left: Identity + Mode Tabs -->
          <div class="flex min-w-0 flex-wrap items-center gap-3">
            <div class="flex min-w-0 items-center gap-2.5">
              <div
                class="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border text-xs font-semibold"
                :class="
                  channel.enabled
                    ? 'border-accent/25 bg-accent/10 text-accent'
                    : 'border-line bg-subtle text-ink-3'
                "
              >
                {{ channel.name.slice(0, 1) }}
              </div>
              <div class="min-w-0">
                <div class="flex items-center gap-2">
                  <h1 class="truncate text-sm font-semibold text-ink">{{ channel.name }}</h1>
                  <StatusPill
                    :tone="statusTone(displayedChannelStatus(channel))"
                    :label="statusLabel(displayedChannelStatus(channel))"
                    :pulse="displayedChannelStatus(channel) === 'running'"
                    size="xs"
                  />
                  <span
                    v-if="!channel.enabled"
                    class="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink-3"
                  >
                    已暂停
                  </span>
                </div>
              </div>
            </div>

            <div class="h-4 w-px bg-line hidden sm:block" />

            <!-- Mode Switcher -->
            <div class="inline-flex rounded-lg border border-line bg-canvas p-0.5 text-xs">
              <button
                type="button"
                class="inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition-colors"
                :class="tab === 'chats' ? 'bg-surface text-ink shadow-hairline' : 'text-ink-2 hover:text-ink'"
                @click="tab = 'chats'"
              >
                <MessageSquareText class="h-3.5 w-3.5" />
                归档阅读
                <span class="tabular font-mono text-[10px] text-ink-3">{{ sources.length }}</span>
              </button>
              <button
                type="button"
                class="inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition-colors"
                :class="tab === 'runs' ? 'bg-surface text-ink shadow-hairline' : 'text-ink-2 hover:text-ink'"
                @click="tab = 'runs'"
              >
                <Activity class="h-3.5 w-3.5" />
                运行记录
              </button>
              <button
                type="button"
                class="inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition-colors"
                :class="tab === 'access' ? 'bg-surface text-ink shadow-hairline' : 'text-ink-2 hover:text-ink'"
                @click="tab = 'access'"
              >
                <Cable class="h-3.5 w-3.5" />
                API 接入
                <span v-if="accessWarning" class="h-1.5 w-1.5 rounded-full bg-warn" />
              </button>
            </div>
          </div>

          <!-- Right: Actions -->
          <div class="flex flex-wrap items-center gap-1.5">
            <button
              v-if="tab === 'chats'"
              type="button"
              class="wa-btn px-2 py-1 lg:hidden"
              @click="mobileSourcesOpen = true"
            >
              <PanelLeft class="h-3.5 w-3.5" />
              会话
            </button>

            <button type="button" class="wa-btn" :disabled="actionBusy" @click="runNow">
              <Play class="h-3.5 w-3.5" />
              立即抓取
            </button>

            <button
              type="button"
              class="wa-btn"
              :class="backfillDrawerOpen || backfillActive ? 'border-accent/40 bg-accent/10 text-accent' : ''"
              :aria-expanded="showToolbarBackfillStrip"
              @click="backfillDrawerOpen = !backfillDrawerOpen"
            >
              <Images class="h-3.5 w-3.5" />
              <span>图片回填</span>
              <span
                v-if="backfillActive"
                class="tabular inline-flex items-center gap-1 rounded-full bg-info/15 px-1.5 py-0.5 font-mono text-[10px] text-info"
              >
                <span class="h-1.5 w-1.5 animate-pulse rounded-full bg-info" />
                {{ backfillProgress.total > 0 ? `${backfillProgress.percent}%` : backfillStatusLabel(backfillJob?.status) }}
              </span>
              <span
                v-else-if="backfillJob?.status === 'paused'"
                class="rounded-full bg-warn/15 px-1.5 py-0.5 text-[10px] text-warn"
              >
                已暂停
              </span>
            </button>

            <button type="button" class="wa-btn" :disabled="actionBusy" @click="toggleEnabled">
              <Pause v-if="channel.enabled" class="h-3.5 w-3.5" />
              <Play v-else class="h-3.5 w-3.5" />
              {{ channel.enabled ? "暂停" : "启用" }}
            </button>

            <RouterLink :to="`/channels/${channel.id}/edit`" class="wa-btn">
              <Pencil class="h-3.5 w-3.5" />
              编辑
            </RouterLink>

            <!-- Rotate Credentials Dropdown -->
            <div ref="rotateMenuRef" class="relative">
              <button
                type="button"
                class="wa-btn"
                :disabled="rotating"
                @click="rotateMenuOpen = !rotateMenuOpen"
              >
                <KeyRound class="h-3.5 w-3.5" />
                <span class="hidden sm:inline">凭据</span>
                <ChevronDown class="h-3 w-3 text-ink-3" />
              </button>
              <Transition name="fade">
                <div
                  v-if="rotateMenuOpen"
                  class="absolute right-0 top-9 z-40 w-48 rounded-xl border border-line bg-elevated p-1.5 shadow-popover"
                >
                  <button
                    type="button"
                    class="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs text-ink hover:bg-subtle"
                    :disabled="rotating"
                    @click="rotateToken"
                  >
                    <KeyRound class="h-3.5 w-3.5 text-accent" />
                    轮换 API Token
                  </button>
                  <button
                    type="button"
                    class="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs text-ink hover:bg-subtle"
                    :disabled="rotating"
                    @click="rotateDb"
                  >
                    <ShieldCheck class="h-3.5 w-3.5 text-info" />
                    轮换 PG 只读密码
                  </button>
                </div>
              </Transition>
            </div>

            <button
              v-if="tab === 'chats'"
              type="button"
              class="wa-btn-ghost hidden px-2 py-1 xl:inline-flex"
              :class="inspectorOpen ? 'bg-subtle text-ink' : ''"
              title="切换右侧通道信息栏"
              @click="inspectorOpen = !inspectorOpen"
            >
              <PanelRight class="h-4 w-4" />
            </button>
          </div>
        </div>

        <!-- Inline Alert Strips -->
        <div
          v-if="visibleChannelError"
          class="mt-2 flex items-center gap-2 rounded-lg border border-danger/25 bg-danger/10 px-3 py-1.5 text-[11px] text-danger"
        >
          <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
          <span class="truncate">{{ visibleChannelError }}</span>
        </div>

        <div
          v-if="accessWarning && tab !== 'access'"
          class="mt-2 flex items-center justify-between gap-2 rounded-lg border border-warn/25 bg-warn/10 px-3 py-1.5 text-[11px] text-warn"
        >
          <div class="flex items-center gap-2 min-w-0">
            <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
            <span class="truncate">
              只读 API 接入状态需要确认（{{ channel.api_access?.restart_hint || channel.api_access?.error || "请检查端口或共享开关" }}）。
            </span>
          </div>
          <button type="button" class="shrink-0 font-medium underline" @click="tab = 'access'">
            查看详情
          </button>
        </div>

        <!-- Expandable Per-Channel Media Backfill Control Strip -->
        <div v-if="showToolbarBackfillStrip && tab !== 'runs'" class="mt-2.5">
          <ChannelMediaBackfillCard
            :channel-name="channel.name"
            :job="backfillJob"
            :loading="backfillLoading"
            :busy="backfillBusy"
            :error="backfillError"
            :timezone="timeZone"
            compact
            closable
            :show-refresh-chat="tab === 'chats' && !!selected"
            @start="startBackfill"
            @pause="pauseBackfill"
            @resume="resumeBackfill"
            @refresh="loadBackfill()"
            @refresh-chat="refreshCurrentChat"
            @close="backfillDrawerOpen = false"
          />
        </div>
      </div>

      <!-- TAB 1: THREE-PANE ARCHIVE READER -->
      <div v-if="tab === 'chats'" class="relative flex min-h-0 flex-1 overflow-hidden">
        <!-- Desktop Whitelist Sidebar -->
        <aside class="hidden w-[280px] shrink-0 flex-col border-r border-line bg-surface lg:flex">
          <div class="space-y-2 border-b border-line p-3">
            <div class="relative">
              <Search class="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-3" />
              <input
                v-model="sourceQuery"
                class="wa-input-sm pl-8"
                placeholder="筛选白名单会话..."
              />
            </div>
            <div class="flex items-center justify-between gap-1.5">
              <div class="inline-flex rounded-md border border-line bg-canvas p-0.5 text-[10.5px]">
                <button
                  v-for="opt in [
                    { id: 'all', label: '全部' },
                    { id: 'group', label: '群聊' },
                    { id: 'private', label: '私聊' },
                  ] as const"
                  :key="opt.id"
                  type="button"
                  class="rounded px-2 py-0.5 font-medium transition-colors"
                  :class="sourceKind === opt.id ? 'bg-surface text-ink shadow-hairline' : 'text-ink-3 hover:text-ink-2'"
                  @click="sourceKind = opt.id"
                >
                  {{ opt.label }}
                </button>
              </div>
              <button
                type="button"
                class="text-[10.5px] text-ink-3 hover:text-ink"
                @click="sourceSort = sourceSort === 'count' ? 'name' : 'count'"
              >
                {{ sourceSort === "count" ? "按消息数" : "按名称" }}
              </button>
            </div>
          </div>

          <div class="flex-1 space-y-0.5 overflow-y-auto p-2 scroll-thin">
            <button
              v-for="item in filteredSources"
              :key="item.conversation_id"
              type="button"
              class="flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-left transition-colors"
              :class="
                selected?.id === item.id
                  ? 'bg-accent/10 text-ink'
                  : 'text-ink-2 hover:bg-subtle hover:text-ink'
              "
              @click="selectSource(item)"
            >
              <div
                class="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-xs font-semibold"
                :class="
                  selected?.id === item.id
                    ? 'bg-accent text-accent-fg'
                    : senderAvatarClass(item.username || item.display_name)
                "
              >
                {{ (item.display_name || "?").slice(0, 1) }}
              </div>
              <div class="min-w-0 flex-1">
                <div class="flex items-center justify-between gap-1.5">
                  <span class="truncate text-xs font-medium text-ink">
                    {{ item.display_name || item.username }}
                  </span>
                  <span class="tabular shrink-0 font-mono text-[10px] text-ink-3">
                    {{ (item.archived_count || 0).toLocaleString() }}
                  </span>
                </div>
                <div class="mt-0.5 flex items-center gap-1.5 text-[10.5px] text-ink-3">
                  <span>{{ item.is_group ? "群聊" : "私聊" }}</span>
                  <span class="truncate opacity-70">{{ item.username }}</span>
                </div>
              </div>
            </button>

            <div
              v-if="!filteredSources.length"
              class="px-3 py-12 text-center text-xs text-ink-3"
            >
              {{ sources.length ? "无匹配会话" : "白名单为空，请编辑通道添加会话" }}
            </div>
          </div>
        </aside>

        <!-- Mobile Sources Drawer -->
        <Transition name="fade">
          <div
            v-if="mobileSourcesOpen"
            class="fixed inset-0 z-50 flex lg:hidden"
            @click.self="mobileSourcesOpen = false"
          >
            <div class="fixed inset-0 bg-black/45" @click="mobileSourcesOpen = false" />
            <aside class="relative z-10 flex h-full w-72 flex-col border-r border-line bg-surface">
              <div class="flex items-center justify-between border-b border-line px-4 py-3">
                <span class="text-xs font-semibold text-ink">白名单会话（{{ sources.length }}）</span>
                <button
                  type="button"
                  class="rounded-md p-1 text-ink-3 hover:bg-subtle hover:text-ink"
                  @click="mobileSourcesOpen = false"
                >
                  <X class="h-4 w-4" />
                </button>
              </div>
              <div class="border-b border-line p-3">
                <input v-model="sourceQuery" class="wa-input-sm" placeholder="筛选会话..." />
              </div>
              <div class="flex-1 space-y-0.5 overflow-y-auto p-2 scroll-thin">
                <button
                  v-for="item in filteredSources"
                  :key="item.conversation_id"
                  type="button"
                  class="flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-left"
                  :class="selected?.id === item.id ? 'bg-accent/10 text-ink' : 'hover:bg-subtle'"
                  @click="selectSource(item)"
                >
                  <div class="min-w-0 flex-1">
                    <div class="truncate text-xs font-medium text-ink">{{ item.display_name }}</div>
                    <div class="text-[10.5px] text-ink-3">
                      {{ item.is_group ? "群聊" : "私聊" }} · {{ item.archived_count }} 条
                    </div>
                  </div>
                </button>
              </div>
            </aside>
          </div>
        </Transition>

        <!-- Center Chat Reader Canvas -->
        <div class="min-w-0 flex-1 overflow-hidden">
          <ChatReader
            ref="chatReaderRef"
            :channel-id="channel.id"
            :conversation="selected"
            :timezone="channel.timezone"
          />
        </div>

        <!-- Right Collapsible Channel Inspector (XL) -->
        <aside
          v-if="inspectorOpen"
          class="hidden w-[300px] shrink-0 flex-col gap-4 overflow-y-auto border-l border-line bg-surface p-4 scroll-thin xl:flex"
        >
          <div class="flex items-center justify-between">
            <span class="text-xs font-semibold text-ink">通道概览</span>
            <button
              type="button"
              class="rounded-md p-1 text-ink-3 hover:bg-subtle hover:text-ink"
              @click="inspectorOpen = false"
            >
              <X class="h-3.5 w-3.5" />
            </button>
          </div>

          <p class="text-xs leading-relaxed text-ink-2">
            {{ channel.description || "未填写通道描述" }}
          </p>

          <div class="space-y-2.5 rounded-xl border border-line bg-canvas/80 p-3 text-xs">
            <div>
              <div class="text-[10.5px] text-ink-3">上次运行</div>
              <div class="tabular mt-0.5 font-medium text-ink">{{ lastRun?.absolute }}</div>
              <div v-if="lastRun?.relative" class="text-[10.5px] text-ink-3">{{ lastRun.relative }}</div>
            </div>
            <div class="border-t border-line pt-2.5">
              <div class="text-[10.5px] text-ink-3">下次排程</div>
              <div class="tabular mt-0.5 font-medium text-ink">{{ nextRun?.absolute }}</div>
              <div v-if="nextRun?.label" class="mt-0.5 text-[10.5px] font-medium" :class="nextRun.status === 'due' ? 'text-warn' : 'text-ink-3'">
                <Clock class="mr-0.5 inline h-3 w-3" />{{ nextRun.label }}
              </div>
              <div v-else-if="nextRun?.relative" class="text-[10.5px] text-ink-3">{{ nextRun.relative }}</div>
            </div>
            <div class="grid grid-cols-2 gap-2 border-t border-line pt-2.5 text-[11px]">
              <div>
                <div class="text-ink-3">周期</div>
                <div class="tabular font-medium text-ink">每 {{ channel.interval_minutes }} 分钟</div>
              </div>
              <div>
                <div class="text-ink-3">时区</div>
                <div class="truncate font-mono text-[10.5px] text-ink">{{ timeZone }}</div>
              </div>
            </div>
          </div>

          <div v-if="mainEndpoint" class="space-y-2">
            <div class="text-[11px] font-medium text-ink-2">共享主端口入口</div>
            <CopyCodeBlock label="Base URL" :text="mainEndpoint.apiBase" wrap />
          </div>

          <button type="button" class="wa-btn w-full" @click="tab = 'access'">
            <Cable class="h-3.5 w-3.5" />
            打开完整 API 接入指南
          </button>
        </aside>
      </div>

      <!-- TAB 2: CHANNEL RUNS & SPLIT LOG TERMINAL -->
      <div v-else-if="tab === 'runs'" class="flex min-h-0 flex-1 flex-col overflow-hidden">
        <div class="shrink-0 border-b border-line bg-surface px-4 py-3 lg:px-6">
          <ChannelMediaBackfillCard
            :channel-name="channel.name"
            :job="backfillJob"
            :loading="backfillLoading"
            :busy="backfillBusy"
            :error="backfillError"
            :timezone="timeZone"
            @start="startBackfill"
            @pause="pauseBackfill"
            @resume="resumeBackfill"
            @refresh="loadBackfill()"
          />
        </div>

        <div class="flex min-h-0 flex-1 flex-col overflow-hidden lg:flex-row">
        <div class="flex min-h-0 flex-col border-b border-line bg-surface lg:w-[420px] lg:shrink-0 lg:border-b-0 lg:border-r">
          <div class="flex items-center justify-between border-b border-line px-4 py-2.5">
            <span class="text-xs font-semibold text-ink">最近运行（{{ runs.length }}）</span>
            <button type="button" class="wa-btn-ghost px-2 py-1" @click="load">
              <RefreshCw class="h-3.5 w-3.5" />
              刷新
            </button>
          </div>

          <div class="flex-1 divide-y divide-line overflow-y-auto scroll-thin">
            <button
              v-for="run in runs"
              :key="run.id"
              type="button"
              class="flex w-full flex-col gap-1.5 px-4 py-3 text-left transition-colors"
              :class="activeRun?.id === run.id ? 'bg-accent/10' : 'hover:bg-subtle/60'"
              @click="activeRun = run"
            >
              <div class="flex items-center justify-between gap-2">
                <div class="flex items-center gap-2">
                  <span class="tabular font-mono text-xs font-semibold text-ink">#{{ run.id }}</span>
                  <StatusPill
                    :tone="statusTone(displayedRunStatus(run))"
                    :label="statusLabel(displayedRunStatus(run))"
                    :pulse="run.status === 'running'"
                    size="xs"
                  />
                  <span class="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink-3">
                    {{ run.trigger_type === "manual" ? "手动" : "定时" }}
                  </span>
                </div>
                <span class="tabular font-mono text-[11px] text-ink-3">{{ formatDuration(run.duration_ms) }}</span>
              </div>
              <div class="flex items-center justify-between gap-2 text-[11px] text-ink-2">
                <span class="tabular truncate">{{ runTime(run).primary }}</span>
                <span class="tabular shrink-0 font-mono">
                  扫描 {{ run.messages_seen }} ·
                  <span class="text-accent">+{{ run.messages_inserted }}</span>
                </span>
              </div>
              <div v-if="runTime(run).secondary" class="tabular text-[10.5px] text-ink-3">
                {{ runTime(run).secondary }}
              </div>
              <div v-if="visibleRunError(run)" class="truncate text-[11px] text-danger">
                {{ visibleRunError(run) }}
              </div>
            </button>

            <EmptyState
              v-if="!runs.length"
              :icon="Activity"
              title="暂无运行记录"
              description="点击右上角「立即抓取」或启用通道定时排程后，运行历史会显示在此处。"
            />
          </div>
        </div>

        <div class="flex min-h-0 flex-1 flex-col overflow-hidden bg-canvas">
          <template v-if="activeRun">
            <div class="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-surface px-5 py-3">
              <div class="flex items-center gap-2.5">
                <Terminal class="h-4 w-4 text-accent" />
                <span class="font-mono text-xs font-semibold text-ink">运行 #{{ activeRun.id }} 日志</span>
                <StatusPill
                  :tone="statusTone(displayedRunStatus(activeRun))"
                  :label="statusLabel(displayedRunStatus(activeRun))"
                  size="xs"
                />
              </div>
              <span class="font-mono text-[11px] text-ink-3">时区 {{ timeZone }}</span>
            </div>

            <div
              v-if="visibleRunError(activeRun)"
              class="border-b border-danger/25 bg-danger/10 px-5 py-2 text-xs text-danger"
            >
              {{ visibleRunError(activeRun) }}
            </div>

            <div class="flex-1 overflow-y-auto p-4 font-mono text-[11.5px] scroll-thin">
              <div v-if="runLogsLoading" class="flex justify-center py-12">
                <span class="h-5 w-5 animate-spin rounded-full border-2 border-line-strong border-t-accent" />
              </div>
              <div v-else-if="runLogsError" class="flex flex-col items-center gap-3 py-12 text-center font-sans">
                <p class="text-xs text-danger">读取运行日志失败：{{ runLogsError }}</p>
                <button type="button" class="wa-btn" @click="loadRunLogs(activeRun)">
                  <RefreshCw class="h-3.5 w-3.5" />
                  重试
                </button>
              </div>
              <div v-else-if="!visibleRunLogs.length" class="py-12 text-center font-sans text-xs text-ink-3">
                本次运行暂无详细日志条目
              </div>
              <div v-else class="space-y-1 rounded-xl border border-line bg-surface p-3">
                <div
                  v-for="log in visibleRunLogs"
                  :key="log.id"
                  class="flex gap-3 border-b border-line/60 py-1.5 last:border-0"
                >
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
              </div>
            </div>
          </template>
          <div v-else class="flex flex-1 items-center justify-center text-xs text-ink-3">
            选择左侧任意一次运行查看执行日志
          </div>
        </div>
        </div>
      </div>

      <!-- TAB 3: API & DATABASE ACCESS GUIDE -->
      <div v-else class="flex-1 overflow-y-auto px-4 py-6 scroll-thin lg:px-8">
        <div class="mx-auto max-w-5xl space-y-4">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2 text-xs text-ink-2">
              <ShieldCheck class="h-4 w-4 text-ok" />
              <span>端点地址与绑定状态实时同步；示例仅使用占位符，不包含真实明文凭据。</span>
            </div>
            <div class="flex items-center gap-2">
              <button type="button" class="wa-btn" :disabled="rotating" @click="rotateToken">
                <KeyRound class="h-3.5 w-3.5" />
                轮换 API Token
              </button>
              <button type="button" class="wa-btn" :disabled="rotating" @click="rotateDb">
                <ShieldCheck class="h-3.5 w-3.5" />
                轮换 PG 密码
              </button>
            </div>
          </div>
          <ChannelAccessPanel :channel="channel" />
        </div>
      </div>
    </template>

    <!-- One-time Credential Vault -->
    <CredentialVaultModal
      :open="!!credential?.open"
      :title="credential?.title"
      :token="credential?.token || ''"
      :db-role="credential?.dbRole || ''"
      :db-password="credential?.dbPassword || ''"
      :db-schema="credential?.dbSchema || ''"
      :channel-id="credential?.channel.id || null"
      wide
      @close="closeCredential"
    >
      <ChannelAccessPanel v-if="credential" :channel="credential.channel" />
    </CredentialVaultModal>
  </div>
</template>
