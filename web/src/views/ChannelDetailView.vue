<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { RouterLink, useRoute } from "vue-router";
import {
  Activity,
  AlertTriangle,
  Cable,
  CalendarCheck,
  ChevronDown,
  Clock,
  Download,
  Images,
  KeyRound,
  MessageCircle,
  MessageSquareText,
  PanelLeft,
  PanelRight,
  Pause,
  Pencil,
  RefreshCw,
  Regex,
  Search,
  ShieldCheck,
  Smartphone,
  X,
  Zap,
} from "lucide-vue-next";
import { api, formatDuration, statusLabel, statusTone } from "../api";
import type {
  Account,
  Channel,
  ChannelSourceItem,
  MediaBackfillJob,
  MediaWarmupJob,
  MediaWarmupPlan,
  MessageFilterParams,
  Run,
  RunLog,
  SnapshotPolicy,
} from "../types";
import { accessNeedsAttention, resolveMainEndpoint } from "../access";
import { senderAvatarClass } from "../chat";
import {
  cloneFilterDraft,
  createEmptyFilterDraft,
  filterChannelSources,
  getActiveChannelContentRegex,
  hasSavedInactiveChannelContentRegex,
  type MessageFilterDraft,
} from "../messageFilters";
import {
  backfillStatusLabel,
  computeBackfillProgress,
  isBackfillActive,
} from "../media";
import { isWarmupActive } from "../warmup";
import {
  resolvedSourceLabel,
  resolvedSourceMeta,
  resolvedSourceSupportsMediaTools,
  resolveAccountSource,
} from "../source";
import { runStartDisplay, scheduleLast, scheduleNext } from "../time";
import { useNow } from "../useNow";
import { useUi } from "../stores/ui";
import { isFavoriteChannel, useWorkspace } from "../stores/workspace";
import {
  visibleSnapshotPolicyError,
  visibleSnapshotPolicyStatus,
} from "../snapshotPolicy";
import { closeAllTransientOverlays, nextTablistIndex, useIsDesktop } from "../modal";
import { clearElementInert, markElementInert, resolveTabTransitionName } from "../motion";
import type { LoadedRunLogState } from "../runs";
import ChatReader from "../components/ChatReader.vue";
import ChannelAccessPanel from "../components/ChannelAccessPanel.vue";
import ChannelExportModal from "../components/ChannelExportModal.vue";
import ChannelMediaBackfillCard from "../components/ChannelMediaBackfillCard.vue";
import MediaWarmupCard from "../components/MediaWarmupCard.vue";
import CredentialVaultModal from "../components/CredentialVaultModal.vue";
import StatusPill from "../components/ui/StatusPill.vue";
import RunBatchBadge from "../components/ui/RunBatchBadge.vue";
import RunScheduleWait from "../components/ui/RunScheduleWait.vue";
import CopyCodeBlock from "../components/ui/CopyCodeBlock.vue";
import MdTooltip from "../components/ui/MdTooltip.vue";
import EmptyState from "../components/ui/EmptyState.vue";
import FavoriteButton from "../components/ui/FavoriteButton.vue";
import ModalDialog from "../components/ui/ModalDialog.vue";
import RunLogViewer from "../components/ui/RunLogViewer.vue";

const CHANNEL_TABS = [
  { id: "chats", label: "归档阅读" },
  { id: "runs", label: "运行记录" },
  { id: "access", label: "API 接入" },
] as const;
type ChannelTabId = (typeof CHANNEL_TABS)[number]["id"];

const route = useRoute();
const ui = useUi();
const workspace = useWorkspace();
const now = useNow();
const isDesktop = useIsDesktop();

const channelId = computed(() => Number(route.params.id));
const channel = ref<Channel | null>(null);
const accounts = ref<Account[]>([]);
const allowPartialSnapshot = ref(false);
const sources = ref<ChannelSourceItem[]>([]);
const runs = ref<Run[]>([]);
const selected = ref<ChannelSourceItem | null>(null);
const tab = ref<ChannelTabId>("chats");
const tabTransitionName = ref("m3-axis-x-forward");
const tabButtonRefs = ref<Partial<Record<ChannelTabId, HTMLButtonElement | null>>>({});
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
const mobileRunLogsOpen = ref(false);
let runLogToken = 0;
let loadedRunLogState: LoadedRunLogState | null = null;
let unmounted = false;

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

// Per-channel client-assisted image warm-up state
const warmupPlan = ref<MediaWarmupPlan | null>(null);
const warmupLoading = ref(false);
const warmupBusy = ref(false);
const warmupError = ref("");
let warmupToken = 0;
let warmupPollTimer: number | undefined;
const WARMUP_POLL_MS = 2500;
const walkConversation = computed(() => {
  const groups = warmupPlan.value?.groups ?? [];
  if (!groups.length) return null;
  return [...groups].sort((a, b) => b.count - a.count)[0].username;
});

// Scoped export & inherited reader filter state
const exportModalOpen = ref(false);
const activeReaderFilterDraft = ref<MessageFilterDraft>(createEmptyFilterDraft());
const activeReaderFilters = ref<MessageFilterParams>({});

// Actions & rotation dropdown
const actionBusy = ref(false);
const rotatingToken = ref(false);
const rotatingDb = ref(false);
const rotating = computed(() => rotatingToken.value || rotatingDb.value);
const rotateMenuOpen = ref(false);
const rotateMenuRef = ref<HTMLElement | null>(null);
const rotateMenuBtnRef = ref<HTMLButtonElement | null>(null);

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
const channelAccount = computed(
  () => accounts.value.find((item) => item.id === channel.value?.account_id) ?? null,
);
const channelSource = computed(() => resolveAccountSource(channelAccount.value));
const channelSourceMeta = computed(() => resolvedSourceMeta(channelSource.value));
const channelSourceLabel = computed(() => resolvedSourceLabel(channelSource.value));
const sourceUnresolved = computed(() => channelSource.value === null);
const mediaToolsSupported = computed(() =>
  resolvedSourceSupportsMediaTools(channelSource.value),
);
const mobileOfficeChannel = computed(() => channelSource.value === "mobile_office");
const sourceListLabel = computed(() =>
  mobileOfficeChannel.value ? "群聊列表" : "会话列表",
);
const sourceWhitelistLabel = computed(() =>
  mobileOfficeChannel.value ? "白名单群聊" : "白名单会话",
);
const sourceSearchPlaceholder = computed(() => {
  if (mobileOfficeChannel.value) return "按群名称或群 ID 搜索...";
  if (sourceUnresolved.value) return "按会话名称或 ID 搜索...";
  return "按会话名称或微信 username 搜索...";
});
const sourceSearchAriaLabel = computed(() => {
  if (mobileOfficeChannel.value) return "按群名称或群 ID 搜索白名单群聊";
  if (sourceUnresolved.value) return "按会话名称或 ID 搜索白名单会话";
  return "按会话名称或微信 username 搜索白名单会话";
});
const sourceEmptyText = computed(() =>
  mobileOfficeChannel.value
    ? "白名单为空，请先编辑通道添加群聊"
    : "白名单为空，请先编辑通道添加会话",
);
const sourceNoMatchText = computed(() =>
  mobileOfficeChannel.value ? "没有匹配的群聊" : "没有匹配的会话",
);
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
const activeChannelRegex = computed(() => getActiveChannelContentRegex(channel.value));
const savedInactiveChannelRegex = computed(() =>
  hasSavedInactiveChannelContentRegex(channel.value),
);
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
const isChannelFavorite = computed(() => {
  if (!channel.value) return false;
  const fromStore = workspace.channels.find((item) => item.id === channel.value?.id);
  return fromStore ? isFavoriteChannel(fromStore) : isFavoriteChannel(channel.value);
});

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

const filteredSources = computed(() =>
  filterChannelSources(sources.value, {
    query: sourceQuery.value,
    kind: sourceKind.value,
    sort: sourceSort.value,
  }),
);

function runTime(run: Run) {
  return runStartDisplay(run, timeZone.value);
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

function stopWarmupPolling() {
  if (warmupPollTimer !== undefined) {
    window.clearTimeout(warmupPollTimer);
    warmupPollTimer = undefined;
  }
}

function scheduleWarmupPoll(id: number, token: number) {
  stopWarmupPolling();
  if (!isWarmupActive(warmupPlan.value?.job)) return;
  warmupPollTimer = window.setTimeout(() => {
    if (token !== warmupToken || channelId.value !== id) return;
    void loadWarmup({ silent: true });
  }, WARMUP_POLL_MS);
}

async function loadWarmup(options: { silent?: boolean; groups?: boolean } = {}) {
  if (!mediaToolsSupported.value) {
    warmupLoading.value = false;
    warmupError.value = "";
    warmupPlan.value = null;
    stopWarmupPolling();
    return;
  }
  const id = channelId.value;
  if (!id) return;
  const token = ++warmupToken;
  if (!options.silent) warmupLoading.value = true;
  const wasActive = isWarmupActive(warmupPlan.value?.job);
  const withGroups = options.groups !== false;
  try {
    const query = withGroups ? "" : "?include_groups=false";
    const plan = await api<MediaWarmupPlan>(`/channels/${id}/media-warmup${query}`);
    if (token !== warmupToken || channelId.value !== id) return;
    warmupPlan.value = withGroups || !warmupPlan.value
      ? plan
      : { ...plan, groups: warmupPlan.value.groups };
    warmupError.value = "";
    const active = isWarmupActive(plan.job);
    if (wasActive && plan.job && !active) {
      if (plan.job.status === "completed") {
        ui.success(
          plan.job.matched > 0 ? `补回 ${plan.job.matched} 张图片` : "扫描完成",
          plan.job.matched > 0 ? "新图片已写入归档，可直接在会话中查看。" : "本机没有发现可补回的新图片。",
        );
      } else if (plan.job.status === "failed") {
        ui.error("客户端图片补采中断", plan.job.error || "请检查后重试。");
      }
    }
    scheduleWarmupPoll(id, token);
  } catch (e) {
    if (token !== warmupToken || channelId.value !== id) return;
    if (!options.silent) warmupError.value = (e as Error).message;
    stopWarmupPolling();
    if (options.silent && isWarmupActive(warmupPlan.value?.job)) {
      // A transient network error must not freeze the card while a job runs.
      warmupPollTimer = window.setTimeout(() => {
        if (token !== warmupToken || channelId.value !== id) return;
        void loadWarmup({ silent: true, groups: false });
      }, WARMUP_POLL_MS * 2);
    }
  } finally {
    if (token === warmupToken) warmupLoading.value = false;
  }
}

async function startWarmup(mode: "sweep" | "watch", minutes: number) {
  if (!mediaToolsSupported.value) return;
  const target = channel.value;
  if (!target || warmupBusy.value) return;
  warmupBusy.value = true;
  warmupError.value = "";
  try {
    const job = await api<MediaWarmupJob>(`/channels/${target.id}/media-warmup/start`, {
      method: "POST",
      body: JSON.stringify({ mode, minutes }),
    });
    if (channelId.value !== target.id) return;
    if (warmupPlan.value) warmupPlan.value = { ...warmupPlan.value, job };
    ui.success(
      mode === "watch" ? "已开始记录本机图片" : "已开始扫描本机图片",
      mode === "watch"
        ? `接下来 ${minutes} 分钟会在本机持续检测新落盘的图片。`
        : "后台会解码本机附件并按消息 MD5 认领。",
    );
    scheduleWarmupPoll(target.id, ++warmupToken);
  } catch (e) {
    const message = (e as Error).message;
    warmupError.value = message;
    ui.error("无法启动客户端图片补采", message);
  } finally {
    warmupBusy.value = false;
  }
}

async function stopWarmup() {
  if (!mediaToolsSupported.value) return;
  const target = channel.value;
  if (!target || warmupBusy.value) return;
  warmupBusy.value = true;
  try {
    const job = await api<MediaWarmupJob>(`/channels/${target.id}/media-warmup/stop`, {
      method: "POST",
    });
    if (channelId.value !== target.id) return;
    if (warmupPlan.value) warmupPlan.value = { ...warmupPlan.value, job };
    if (isWarmupActive(job)) {
      // The worker still owns the job and will flip it to cancelled shortly.
      scheduleWarmupPoll(target.id, ++warmupToken);
      ui.success("正在停止图片补采", "当前这一轮结束后停止，已入库的图片不会回滚。");
    } else {
      stopWarmupPolling();
      ui.success("已停止图片补采", "已完成的图片不会回滚。");
    }
  } catch (e) {
    const message = (e as Error).message;
    warmupError.value = message;
    ui.error("停止失败", message);
  } finally {
    warmupBusy.value = false;
  }
}

async function loadBackfill(options: { silent?: boolean; autoExpand?: boolean } = {}) {
  if (!mediaToolsSupported.value) {
    backfillLoading.value = false;
    backfillError.value = "";
    backfillJob.value = null;
    backfillDrawerOpen.value = false;
    stopBackfillPolling();
    return;
  }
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
    const isDesktop = typeof window === "undefined" || window.innerWidth >= 1024;
    if (options.autoExpand && isDesktop && job && (isBackfillActive(job) || job.status === "paused")) {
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
  if (!mediaToolsSupported.value) return;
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
  if (!mediaToolsSupported.value) return;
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
  if (!mediaToolsSupported.value) return;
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
  const startFavSeq = workspace._favoriteMutationSeq;
  loading.value = true;
  error.value = "";
  try {
    const [detail, sourceList, runList, snapshotPolicy, accountList] = await Promise.all([
      api<Channel>(`/channels/${id}`),
      api<ChannelSourceItem[]>(`/channels/${id}/sources`),
      api<Run[]>(`/channels/${id}/runs?limit=50`),
      api<SnapshotPolicy>("/settings/snapshot-policy").catch(() => null),
      api<Account[]>("/accounts").catch(() => [] as Account[]),
    ]);
    if (token !== detailToken || channelId.value !== id) return;
    accounts.value = accountList;
    channel.value = workspace.syncChannelDetail(detail, startFavSeq);
    if (snapshotPolicy) {
      allowPartialSnapshot.value = snapshotPolicy.allow_partial_snapshot;
    }
    sources.value = sourceList;
    runs.value = runList;

    if (selected.value) {
      const stillThere = sourceList.find((item) => item.id === selected.value?.id);
      selected.value = stillThere || sourceList[0] || null;
    } else if (sourceList.length) {
      selected.value = [...sourceList].sort(
        (a, b) => (b.archived_count || 0) - (a.archived_count || 0),
      )[0];
    }

    if (activeRun.value) {
      const refreshedRun = runList.find((item) => item.id === activeRun.value?.id);
      activeRun.value = refreshedRun || runList[0] || null;
    } else if (runList.length) {
      activeRun.value = runList[0];
    }
    if (!activeRun.value) {
      clearRunLogsAndInvalidate();
    }
    if (mediaToolsSupported.value) {
      void loadBackfill({ silent: true, autoExpand: true });
      void loadWarmup();
    } else {
      stopBackfillPolling();
      backfillJob.value = null;
      backfillError.value = "";
      backfillDrawerOpen.value = false;
      stopWarmupPolling();
      warmupPlan.value = null;
      warmupError.value = "";
    }
    void workspace.refreshChannels().catch(() => {});
  } catch (e) {
    if (token === detailToken && channelId.value === id) error.value = (e as Error).message;
  } finally {
    if (token === detailToken) loading.value = false;
  }
}

async function toggleChannelFavorite() {
  const target = channel.value;
  if (!target) return;
  try {
    const result = await workspace.toggleFavorite({
      id: target.id,
      is_favorite: isChannelFavorite.value,
    });
    if (result.skipped) return;
    if (channel.value && channel.value.id === target.id) {
      channel.value = { ...channel.value, is_favorite: result.isFavorite };
    }
    ui.success(
      result.isFavorite ? `已收藏置顶「${target.name}」` : `已取消收藏「${target.name}」`,
    );
  } catch (e) {
    ui.error("更新收藏状态失败", (e as Error).message);
  }
}

function onReaderFiltersChange(payload: {
  draft: MessageFilterDraft;
  filters: MessageFilterParams;
}) {
  activeReaderFilterDraft.value = cloneFilterDraft(payload.draft);
  activeReaderFilters.value = { ...payload.filters };
}

function openExportModal() {
  const current = chatReaderRef.value?.getActiveFilterState();
  if (current) {
    activeReaderFilterDraft.value = cloneFilterDraft(current.draft);
    activeReaderFilters.value = { ...current.filters };
  }
  exportModalOpen.value = true;
}

function clearRunLogsAndInvalidate() {
  runLogToken += 1;
  loadedRunLogState = null;
  runLogs.value = [];
  runLogsError.value = "";
  runLogsLoading.value = false;
  mobileRunLogsOpen.value = false;
}

async function loadRunLogs(run: Run | null, options: { preserveLogs?: boolean } = {}) {
  if (!run) {
    clearRunLogsAndInvalidate();
    return;
  }
  const preserveLogs = options.preserveLogs ?? false;
  const id = channelId.value;
  const token = ++runLogToken;

  if (!preserveLogs) {
    loadedRunLogState = null;
    runLogs.value = [];
    runLogsError.value = "";
    runLogsLoading.value = true;
  } else {
    runLogsError.value = "";
    runLogsLoading.value = false;
  }

  try {
    const result = await api<RunLog[]>(`/runs/${run.id}/logs`);
    if (
      unmounted ||
      token !== runLogToken ||
      channelId.value !== id ||
      activeRun.value?.id !== run.id
    ) {
      return;
    }
    runLogs.value = result;
    runLogsError.value = "";
    loadedRunLogState = {
      runId: run.id,
      logCount: run.log_count,
      status: run.status,
      fetchedCount: result.length,
      hasError: false,
    };
  } catch (e) {
    if (
      unmounted ||
      token !== runLogToken ||
      channelId.value !== id ||
      activeRun.value?.id !== run.id
    ) {
      return;
    }
    runLogsError.value = (e as Error).message;
    if (!preserveLogs) {
      runLogs.value = [];
    }
    loadedRunLogState = {
      runId: run.id,
      logCount: loadedRunLogState?.runId === run.id ? loadedRunLogState.logCount : run.log_count,
      status: loadedRunLogState?.runId === run.id ? loadedRunLogState.status : run.status,
      fetchedCount: runLogs.value.length,
      hasError: true,
    };
  } finally {
    if (token === runLogToken) runLogsLoading.value = false;
  }
}

function selectRun(run: Run) {
  const isSameRun = activeRun.value?.id === run.id;
  activeRun.value = run;
  if (!isDesktop.value) {
    mobileRunLogsOpen.value = true;
  }
  if (isSameRun && tab.value === "runs") {
    const preserveLogs =
      loadedRunLogState?.runId === run.id &&
      (runLogs.value.length > 0 || !loadedRunLogState.hasError);
    void loadRunLogs(run, { preserveLogs });
  }
}

function retryRunLogs() {
  if (!activeRun.value) return;
  const preserveLogs = loadedRunLogState?.runId === activeRun.value.id && runLogs.value.length > 0;
  void loadRunLogs(activeRun.value, { preserveLogs });
}

function openMobileSources() {
  if (!isDesktop.value) {
    mobileSourcesOpen.value = true;
  }
}

function setTabButtonRef(id: ChannelTabId, el: unknown) {
  tabButtonRefs.value[id] = el instanceof HTMLButtonElement ? el : null;
}

function selectTab(nextTab: ChannelTabId) {
  if (nextTab === tab.value) return;
  const fromIdx = CHANNEL_TABS.findIndex((item) => item.id === tab.value);
  const toIdx = CHANNEL_TABS.findIndex((item) => item.id === nextTab);
  tabTransitionName.value = resolveTabTransitionName(fromIdx, toIdx, "x");
  closeAllTransientOverlays({ restoreFocus: false });
  chatReaderRef.value?.closeOverlays();
  mobileSourcesOpen.value = false;
  mobileRunLogsOpen.value = false;
  rotateMenuOpen.value = false;
  tab.value = nextTab;
}

function onTabKeydown(event: KeyboardEvent, index: number) {
  const nextIdx = nextTablistIndex(index, CHANNEL_TABS.length, event.key);
  if (nextIdx === null) return;
  event.preventDefault();
  const nextTab = CHANNEL_TABS[nextIdx];
  selectTab(nextTab.id);
  tabButtonRefs.value[nextTab.id]?.focus();
}

watch([tab, activeRun], ([currentTab, run]) => {
  if (!run) {
    clearRunLogsAndInvalidate();
    return;
  }
  if (currentTab === "runs") {
    const preserveLogs =
      loadedRunLogState?.runId === run.id &&
      (runLogs.value.length > 0 || !loadedRunLogState.hasError);
    void loadRunLogs(run, { preserveLogs });
  } else {
    runLogToken += 1;
    runLogsLoading.value = false;
  }
});

watch(tab, (currentTab) => {
  closeAllTransientOverlays({ restoreFocus: false });
  if (currentTab !== "chats") mobileSourcesOpen.value = false;
  if (currentTab !== "runs") mobileRunLogsOpen.value = false;
});

watch(isDesktop, (desktop) => {
  if (desktop) {
    mobileSourcesOpen.value = false;
    mobileRunLogsOpen.value = false;
  }
});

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
  const fromMenu = rotateMenuOpen.value;
  rotateMenuOpen.value = false;
  if (fromMenu) {
    rotateMenuBtnRef.value?.focus();
  }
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
  const fromMenu = rotateMenuOpen.value;
  rotateMenuOpen.value = false;
  if (fromMenu) {
    rotateMenuBtnRef.value?.focus();
  }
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

function onDocKeydown(event: KeyboardEvent) {
  if (rotateMenuOpen.value && event.key === "Escape") {
    event.preventDefault();
    rotateMenuOpen.value = false;
    rotateMenuBtnRef.value?.focus();
  }
}

watch(channelId, () => {
  closeAllTransientOverlays({ restoreFocus: false });
  chatReaderRef.value?.closeOverlays();
  detailToken += 1;
  backfillToken += 1;
  stopBackfillPolling();
  channel.value = null;
  sources.value = [];
  runs.value = [];
  selected.value = null;
  activeRun.value = null;
  mobileSourcesOpen.value = false;
  clearRunLogsAndInvalidate();
  backfillJob.value = null;
  backfillError.value = "";
  backfillDrawerOpen.value = false;
  warmupToken += 1;
  stopWarmupPolling();
  warmupPlan.value = null;
  warmupError.value = "";
  exportModalOpen.value = false;
  activeReaderFilterDraft.value = createEmptyFilterDraft();
  activeReaderFilters.value = {};
  error.value = "";
  void load();
});

onMounted(() => {
  document.addEventListener("click", onDocClick);
  document.addEventListener("keydown", onDocKeydown);
  void load();
});

onUnmounted(() => {
  unmounted = true;
  document.removeEventListener("click", onDocClick);
  document.removeEventListener("keydown", onDocKeydown);
  stopBackfillPolling();
  stopWarmupPolling();
  warmupToken += 1;
  runLogToken += 1;
  backfillToken += 1;
});
</script>

<template>
  <div class="flex h-full min-h-0 flex-col overflow-hidden bg-surface">
    <!-- Loading Channel -->
    <div v-if="loading && !channel" class="flex flex-1 flex-col items-center justify-center gap-3">
      <span class="h-6 w-6 animate-spin rounded-full border-2 border-outline-variant border-t-primary" />
      <span class="text-[13px] text-on-surface-variant">正在加载通道工作台...</span>
    </div>

    <!-- Error Loading Channel -->
    <div v-else-if="error && !channel" class="flex flex-1 flex-col items-center justify-center gap-3 p-6 text-center">
      <div class="flex h-12 w-12 items-center justify-center rounded-[16px] bg-error-container text-on-error-container">
        <AlertTriangle class="h-6 w-6" />
      </div>
      <p class="text-[13.5px] font-semibold text-error">{{ error }}</p>
      <button type="button" class="md-btn-tonal md-btn-sm" @click="load">
        <RefreshCw class="h-3.5 w-3.5" />
        重试
      </button>
    </div>

    <template v-else-if="channel">
      <!-- M3 Channel Studio Toolbar -->
      <div class="shrink-0 border-b border-outline-variant/50 bg-surface-low px-4 py-3 lg:px-6">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <!-- Left: Channel Identity & Mode Connected Button Group -->
          <div class="flex min-w-0 flex-wrap items-center gap-3">
            <div class="flex min-w-0 items-center gap-2.5">
              <div
                class="flex h-9 w-9 shrink-0 items-center justify-center rounded-[12px] text-[14px] font-bold"
                :class="
                  channel.enabled
                    ? 'bg-primary-container text-on-primary-container'
                    : 'bg-surface-high text-on-surface-variant'
                "
              >
                {{ channel.name.slice(0, 1) }}
              </div>
              <div class="min-w-0">
                <div class="flex flex-wrap items-center gap-2">
                  <h1 class="md-title-md truncate text-on-surface">{{ channel.name }}</h1>
                  <StatusPill
                    :tone="statusTone(displayedChannelStatus(channel))"
                    :label="statusLabel(displayedChannelStatus(channel))"
                    :pulse="displayedChannelStatus(channel) === 'running'"
                    size="xs"
                  />
                  <span
                    data-testid="channel-source-badge"
                    class="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10.5px] font-semibold"
                    :class="
                      sourceUnresolved
                        ? 'bg-warning-container text-on-warning-container'
                        : channelSource === 'mobile_office'
                          ? 'bg-tertiary-container text-on-tertiary-container'
                          : 'bg-surface-high text-on-surface-variant'
                    "
                    :aria-label="`账号来源：${channelSourceLabel}`"
                    :title="`账号来源：${channelSourceLabel}`"
                  >
                    <AlertTriangle v-if="sourceUnresolved" class="h-3 w-3 shrink-0" />
                    <Smartphone v-else-if="channelSource === 'mobile_office'" class="h-3 w-3 shrink-0" />
                    <MessageCircle v-else class="h-3 w-3 shrink-0" />
                    <span>{{ channelSourceLabel }}</span>
                  </span>
                  <span
                    v-if="!channel.enabled"
                    class="rounded-full bg-surface-high px-2 py-0.5 text-[10.5px] font-semibold text-on-surface-variant"
                  >
                    已暂停
                  </span>
                  <span
                    v-if="activeChannelRegex"
                    class="inline-flex max-w-[200px] items-center gap-1 truncate rounded-full bg-primary-container px-2 py-0.5 text-[10.5px] font-semibold text-on-primary-container"
                    :title="`已启用通道可见性规则：${activeChannelRegex}`"
                  >
                    <Regex class="h-3 w-3 shrink-0" />
                    <span class="truncate">可见性规则生效中</span>
                  </span>
                </div>
              </div>
            </div>

            <!-- M3 Connected Button Group Mode Switcher -->
            <div
              class="md-connected-group"
              role="tablist"
              aria-orientation="horizontal"
              aria-label="通道工作台视图切换"
            >
              <button
                v-for="(item, idx) in CHANNEL_TABS"
                :id="`channel-tab-${item.id}`"
                :key="item.id"
                :ref="(el) => setTabButtonRef(item.id, el)"
                type="button"
                role="tab"
                :aria-selected="tab === item.id"
                :aria-controls="`channel-panel-${item.id}`"
                :tabindex="tab === item.id ? 0 : -1"
                class="md-connected-item"
                :class="tab === item.id ? 'md-connected-item-active' : ''"
                @click="selectTab(item.id)"
                @keydown="onTabKeydown($event, idx)"
              >
                <MessageSquareText v-if="item.id === 'chats'" class="h-3.5 w-3.5" />
                <Activity v-else-if="item.id === 'runs'" class="h-3.5 w-3.5" />
                <Cable v-else class="h-3.5 w-3.5" />
                <span>{{ item.label }}</span>
                <span
                  v-if="item.id === 'chats'"
                  class="tabular font-mono text-[10.5px] opacity-80"
                >
                  {{ sources.length }}
                </span>
                <span
                  v-else-if="item.id === 'access' && accessWarning"
                  class="h-2 w-2 rounded-full bg-warning"
                />
              </button>
            </div>
          </div>

          <!-- Right: Primary & Secondary Actions -->
          <div class="flex flex-wrap items-center gap-1.5">
            <button
              v-if="tab === 'chats'"
              type="button"
              class="md-btn-tonal md-btn-sm lg:hidden"
              @click="openMobileSources"
            >
              <PanelLeft class="h-3.5 w-3.5" />
              {{ sourceListLabel }}
            </button>

            <button
              type="button"
              class="md-btn-filled md-btn-sm"
              :disabled="actionBusy"
              @click="runNow"
            >
              <Zap class="h-3.5 w-3.5" />
              立即抓取
            </button>

            <FavoriteButton
              variant="pill"
              :active="isChannelFavorite"
              :busy="workspace.isFavoritePending(channel.id)"
              :channel-name="channel.name"
              @toggle="toggleChannelFavorite"
            />

            <button
              type="button"
              class="md-btn-sm"
              :class="exportModalOpen ? 'md-btn-tonal' : 'md-btn-subtle'"
              @click="openExportModal"
            >
              <Download class="h-3.5 w-3.5" />
              范围导出
            </button>

            <button
              v-if="mediaToolsSupported"
              type="button"
              class="md-btn-sm"
              :class="backfillDrawerOpen || backfillActive ? 'md-btn-tonal' : 'md-btn-subtle'"
              :aria-expanded="showToolbarBackfillStrip"
              @click="backfillDrawerOpen = !backfillDrawerOpen"
            >
              <Images class="h-3.5 w-3.5" />
              <span>图片回填</span>
              <span
                v-if="backfillActive"
                class="tabular inline-flex items-center gap-1 rounded-full bg-info-container px-1.5 py-0.5 font-mono text-[10px] font-bold text-on-info-container"
              >
                <span class="h-1.5 w-1.5 animate-pulse rounded-full bg-info" />
                {{
                  backfillProgress.total > 0
                    ? `${backfillProgress.percent}%`
                    : backfillStatusLabel(backfillJob?.status)
                }}
              </span>
              <span
                v-else-if="backfillJob?.status === 'paused'"
                class="rounded-full bg-warning-container px-1.5 py-0.5 text-[10px] font-bold text-on-warning-container"
              >
                已暂停
              </span>
            </button>

            <button
              type="button"
              class="md-btn-subtle md-btn-sm"
              :disabled="actionBusy"
              @click="toggleEnabled"
            >
              <Pause v-if="channel.enabled" class="h-3.5 w-3.5" />
              <CalendarCheck v-else class="h-3.5 w-3.5" />
              {{ channel.enabled ? "暂停" : "启用" }}
            </button>

            <RouterLink :to="`/channels/${channel.id}/edit`" class="md-btn-subtle md-btn-sm">
              <Pencil class="h-3.5 w-3.5" />
              编辑
            </RouterLink>

            <!-- Rotate Credentials M3 Menu -->
            <div ref="rotateMenuRef" class="relative">
              <button
                ref="rotateMenuBtnRef"
                type="button"
                class="md-btn-subtle md-btn-sm"
                :disabled="rotating"
                :aria-expanded="rotateMenuOpen"
                @click="rotateMenuOpen = !rotateMenuOpen"
              >
                <KeyRound class="h-3.5 w-3.5" />
                <span class="hidden sm:inline">凭据</span>
                <ChevronDown class="h-3.5 w-3.5 opacity-70" />
              </button>
              <Transition name="m3-dialog">
                <div
                  v-if="rotateMenuOpen"
                  class="absolute right-0 top-10 z-40 w-52 rounded-[20px] border border-outline-variant/60 bg-surface-high p-1.5 shadow-m3-3"
                >
                  <button
                    type="button"
                    class="flex w-full items-center gap-2.5 rounded-[14px] px-3 py-2 text-left text-[12.5px] font-medium text-on-surface transition-colors hover:bg-on-surface/[0.06]"
                    :disabled="rotating"
                    @click="rotateToken"
                  >
                    <KeyRound class="h-4 w-4 text-primary" />
                    轮换 API Token
                  </button>
                  <button
                    type="button"
                    class="flex w-full items-center gap-2.5 rounded-[14px] px-3 py-2 text-left text-[12.5px] font-medium text-on-surface transition-colors hover:bg-on-surface/[0.06]"
                    :disabled="rotating"
                    @click="rotateDb"
                  >
                    <ShieldCheck class="h-4 w-4 text-tertiary" />
                    轮换 PG 只读密码
                  </button>
                </div>
              </Transition>
            </div>

            <button
              v-if="tab === 'chats'"
              type="button"
              class="md-icon-btn hidden h-8 w-8 xl:inline-flex"
              :class="inspectorOpen ? 'bg-secondary-container text-on-secondary-container' : ''"
              title="切换右侧通道信息栏"
              aria-label="切换右侧通道信息栏"
              @click="inspectorOpen = !inspectorOpen"
            >
              <PanelRight class="h-4 w-4" />
            </button>
          </div>
        </div>

        <!-- Inline Alert Strips -->
        <div
          v-if="visibleChannelError"
          role="alert"
          class="mt-2.5 flex items-center gap-2 rounded-[14px] bg-error-container px-3.5 py-2 text-[12px] font-medium text-on-error-container"
        >
          <AlertTriangle class="h-4 w-4 shrink-0" />
          <span class="truncate">{{ visibleChannelError }}</span>
        </div>

        <div
          v-if="accessWarning && tab !== 'access'"
          class="mt-2.5 flex items-center justify-between gap-2 rounded-[14px] bg-warning-container px-3.5 py-2 text-[12px] font-medium text-on-warning-container"
        >
          <div class="flex min-w-0 items-center gap-2">
            <AlertTriangle class="h-4 w-4 shrink-0" />
            <span class="truncate">
              只读 API 接入状态需要确认（{{
                channel.api_access?.restart_hint || channel.api_access?.error || "请检查端口或共享开关"
              }}）。
            </span>
          </div>
          <button
            type="button"
            class="shrink-0 font-bold underline"
            @click="selectTab('access')"
          >
            查看详情
          </button>
        </div>

        <!-- Expandable Per-Channel Media Backfill Control Strip -->
        <Transition name="m3-panel-reveal" @before-leave="markElementInert" @enter="clearElementInert">
          <div v-if="mediaToolsSupported && showToolbarBackfillStrip && tab !== 'runs'" class="mt-3">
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
        </Transition>
      </div>

      <Transition
        :name="tabTransitionName"
        mode="out-in"
        @before-leave="markElementInert"
        @enter="clearElementInert"
      >
        <!-- TAB 1: THREE-PANE ARCHIVE READER -->
        <div
          v-if="tab === 'chats'"
          key="chats"
          id="channel-panel-chats"
          role="tabpanel"
          aria-labelledby="channel-tab-chats"
          class="relative flex min-h-0 flex-1 overflow-hidden"
        >
        <!-- Desktop Whitelist Sidebar -->
        <aside class="hidden w-[296px] shrink-0 flex-col border-r border-outline-variant/50 bg-surface-low lg:flex">
          <div class="space-y-2.5 border-b border-outline-variant/50 p-3.5">
            <div class="relative">
              <Search class="pointer-events-none absolute left-3.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-on-surface-variant" />
              <input
                v-model="sourceQuery"
                type="text"
                class="md-search-pill py-1.5 pl-9 pr-8 text-[12.5px]"
                :placeholder="sourceSearchPlaceholder"
                :aria-label="sourceSearchAriaLabel"
              />
              <button
                v-if="sourceQuery"
                type="button"
                class="absolute right-2 top-1/2 -translate-y-1/2 rounded-full p-1 text-on-surface-variant hover:bg-on-surface/10"
                aria-label="清空白名单搜索"
                @click="sourceQuery = ''"
              >
                <X class="h-3.5 w-3.5" />
              </button>
            </div>
            <div class="flex items-center justify-between gap-2">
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
              <button
                type="button"
                class="rounded-full px-2 py-1 text-[11px] font-semibold text-on-surface-variant transition-colors hover:bg-on-surface/[0.06] hover:text-on-surface"
                @click="sourceSort = sourceSort === 'count' ? 'name' : 'count'"
              >
                {{ sourceSort === "count" ? "按消息数" : "按名称" }}
              </button>
            </div>
          </div>

          <div class="flex-1 space-y-1 overflow-y-auto p-2.5 scroll-thin">
            <button
              v-for="item in filteredSources"
              :key="item.conversation_id"
              type="button"
              class="flex w-full items-center gap-3 rounded-[18px] px-3 py-2.5 text-left transition-all duration-150"
              :class="
                selected?.id === item.id
                  ? 'bg-secondary-container text-on-secondary-container shadow-m3-1'
                  : 'text-on-surface hover:bg-on-surface/[0.06]'
              "
              @click="selectSource(item)"
            >
              <div
                class="flex h-9 w-9 shrink-0 items-center justify-center rounded-[12px] text-[13px] font-bold"
                :class="
                  selected?.id === item.id
                    ? 'bg-primary text-on-primary'
                    : senderAvatarClass(item.username || item.display_name)
                "
              >
                {{ (item.display_name || item.username || "?").slice(0, 1) }}
              </div>
              <div class="min-w-0 flex-1">
                <div class="flex items-center justify-between gap-1.5">
                  <span class="truncate text-[13px] font-semibold">
                    {{ item.display_name || item.username }}
                  </span>
                  <span class="tabular shrink-0 font-mono text-[11px] opacity-75">
                    {{ (item.archived_count || 0).toLocaleString() }}
                  </span>
                </div>
                <div class="mt-0.5 flex items-center gap-1.5 text-[11px] opacity-75">
                  <span class="shrink-0 whitespace-nowrap">{{ item.is_group ? "群聊" : "私聊" }}</span>
                  <MdTooltip :text="item.username" anchor-class="min-w-0 flex-1">
                    <span class="block w-full truncate font-mono">{{ item.username }}</span>
                  </MdTooltip>
                </div>
              </div>
            </button>

            <div
              v-if="!filteredSources.length"
              class="px-4 py-12 text-center text-[12.5px] text-on-surface-variant"
            >
              {{ sources.length ? sourceNoMatchText : sourceEmptyText }}
            </div>
          </div>
        </aside>

        <!-- Center Chat Reader Canvas -->
        <div class="min-w-0 flex-1 overflow-hidden">
          <ChatReader
            ref="chatReaderRef"
            :channel-id="channel.id"
            :conversation="selected"
            :timezone="channel.timezone"
            :channel-content-regex-enabled="Boolean(channel.content_regex_enabled)"
            :channel-content-regex="channel.content_regex ?? null"
            :channel-visibility-version="channel.visibility_version ?? null"
            :source-type="channelSource"
            @filters-change="onReaderFiltersChange"
            @open-export="openExportModal"
          />
        </div>

        <!-- Right Collapsible M3 Inspector Side Sheet (XL) -->
        <Transition name="m3-side-sheet-right" @before-leave="markElementInert" @enter="clearElementInert">
          <aside
            v-if="inspectorOpen"
            class="hidden w-[316px] shrink-0 flex-col gap-4 overflow-y-auto border-l border-outline-variant/50 bg-surface-low p-5 scroll-thin xl:flex"
          >
            <div class="flex items-center justify-between">
              <span class="md-title-sm text-on-surface">通道概览</span>
              <button
                type="button"
                class="md-icon-btn h-8 w-8"
                aria-label="关闭通道概览"
                @click="inspectorOpen = false"
              >
                <X class="h-4 w-4" />
              </button>
            </div>

            <p class="text-[12.5px] leading-relaxed text-on-surface-variant">
              {{ channel.description || "未填写通道描述" }}
            </p>

            <div class="space-y-3 rounded-[18px] bg-surface-lowest p-4 text-[12.5px] shadow-m3-1">
              <div>
                <div class="text-[11px] font-medium text-on-surface-variant">上次运行</div>
                <div class="tabular mt-0.5 font-semibold text-on-surface">{{ lastRun?.absolute }}</div>
                <div v-if="lastRun?.relative" class="text-[11px] text-on-surface-variant">
                  {{ lastRun.relative }}
                </div>
              </div>
              <div class="border-t border-outline-variant/45 pt-3">
                <div class="text-[11px] font-medium text-on-surface-variant">下次排程</div>
                <div class="tabular mt-0.5 font-semibold text-on-surface">{{ nextRun?.absolute }}</div>
                <div
                  v-if="nextRun?.label"
                  class="mt-0.5 text-[11px] font-semibold"
                  :class="nextRun.status === 'due' ? 'text-warning' : 'text-on-surface-variant'"
                >
                  <Clock class="mr-1 inline h-3 w-3" />{{ nextRun.label }}
                </div>
                <div v-else-if="nextRun?.relative" class="text-[11px] text-on-surface-variant">
                  {{ nextRun.relative }}
                </div>
              </div>
              <div class="grid grid-cols-2 gap-3 border-t border-outline-variant/45 pt-3 text-[12px]">
                <div>
                  <div class="text-[11px] text-on-surface-variant">周期</div>
                  <div class="tabular mt-0.5 font-semibold text-on-surface">
                    每 {{ channel.interval_minutes }} 分钟
                  </div>
                </div>
                <div>
                  <div class="text-[11px] text-on-surface-variant">时区</div>
                  <div class="mt-0.5 truncate font-mono text-[11px] font-medium text-on-surface">
                    {{ timeZone }}
                  </div>
                </div>
              </div>
              <div class="border-t border-outline-variant/45 pt-3">
                <div class="flex items-center justify-between gap-2">
                  <span class="text-[11px] font-medium text-on-surface-variant">消息可见性规则</span>
                  <span
                    class="rounded-full px-2 py-0.5 text-[10.5px] font-semibold"
                    :class="
                      activeChannelRegex
                        ? 'bg-primary-container text-on-primary-container'
                        : savedInactiveChannelRegex
                          ? 'bg-secondary-container text-on-secondary-container'
                          : 'bg-surface-container text-on-surface-variant'
                    "
                  >
                    {{
                      activeChannelRegex
                        ? "已启用"
                        : savedInactiveChannelRegex
                          ? "已保存未启用"
                          : "未启用"
                    }}
                  </span>
                </div>
                <code
                  v-if="activeChannelRegex || savedInactiveChannelRegex"
                  class="mt-1.5 block break-all rounded-[10px] bg-surface-container px-2.5 py-1.5 font-mono text-[11px] text-on-surface"
                >
                  {{ channel.content_regex }}
                </code>
                <p class="mt-1 text-[11px] text-on-surface-variant">
                  {{
                    activeChannelRegex
                      ? "仅读取与导出时过滤，全白名单消息照常归档。"
                      : "当前展示全部白名单归档消息。"
                  }}
                </p>
              </div>
            </div>

            <div v-if="mainEndpoint" class="space-y-2">
              <div class="md-label-md text-on-surface-variant">共享主端口入口</div>
              <CopyCodeBlock label="Base URL" :text="mainEndpoint.apiBase" wrap />
            </div>

            <button type="button" class="md-btn-tonal w-full" @click="selectTab('access')">
              <Cable class="h-4 w-4" />
              打开完整 API 接入指南
            </button>
          </aside>
        </Transition>
      </div>

      <!-- TAB 2: CHANNEL RUNS & LOG INSPECTOR -->
      <div
        v-else-if="tab === 'runs'"
        key="runs"
        id="channel-panel-runs"
        role="tabpanel"
        aria-labelledby="channel-tab-runs"
        class="flex min-h-0 flex-1 flex-col overflow-hidden"
      >
        <div class="shrink-0 border-b border-outline-variant/50 bg-surface-low/65 px-4 py-3.5 lg:px-6">
          <ChannelMediaBackfillCard
            :channel-name="channel.name"
            :job="backfillJob"
            :loading="backfillLoading"
            :busy="backfillBusy"
            :error="backfillError"
            :timezone="timeZone"
            :source-type="channelSource"
            @start="startBackfill"
            @pause="pauseBackfill"
            @resume="resumeBackfill"
            @refresh="loadBackfill()"
          />
          <div class="mt-3">
            <MediaWarmupCard
              :channel-name="channel.name"
              :plan="warmupPlan"
              :loading="warmupLoading"
              :busy="warmupBusy"
              :error="warmupError"
              :walk-conversation="walkConversation"
              :timezone="timeZone"
              :source-type="channelSource"
              @start="startWarmup"
              @stop="stopWarmup"
              @refresh="loadWarmup()"
            />
          </div>
        </div>

        <div class="flex min-h-0 flex-1 overflow-hidden">
          <!-- Left: Run History List -->
          <div class="flex min-h-0 w-full flex-col border-r border-outline-variant/50 bg-surface-low lg:w-[420px] lg:shrink-0">
            <div class="flex items-center justify-between border-b border-outline-variant/50 px-4 py-3">
              <span class="md-title-sm text-on-surface">最近运行（{{ runs.length }}）</span>
              <button type="button" class="md-btn-text md-btn-sm" :disabled="loading" @click="load">
                <RefreshCw class="h-3.5 w-3.5" :class="loading ? 'animate-spin' : ''" />
                刷新
              </button>
            </div>

            <div class="flex-1 space-y-1 overflow-y-auto p-2.5 scroll-thin">
              <button
                v-for="run in runs"
                :key="run.id"
                type="button"
                class="flex w-full flex-col gap-1.5 rounded-[18px] px-3.5 py-3 text-left transition-all duration-150"
                :class="
                  activeRun?.id === run.id
                    ? 'bg-secondary-container text-on-secondary-container shadow-m3-1'
                    : 'bg-surface-lowest/70 text-on-surface hover:bg-surface-lowest'
                "
                @click="selectRun(run)"
              >
                <div class="flex items-center justify-between gap-2">
                  <div class="flex flex-wrap items-center gap-1.5">
                    <span class="tabular font-mono text-[12.5px] font-bold">#{{ run.id }}</span>
                    <StatusPill
                      :tone="statusTone(displayedRunStatus(run))"
                      :label="statusLabel(displayedRunStatus(run))"
                      :pulse="run.status === 'running'"
                      size="xs"
                    />
                    <span class="rounded-full bg-surface-container px-2 py-0.5 text-[10.5px] font-medium text-on-surface-variant">
                      {{ run.trigger_type === "manual" ? "手动" : "定时" }}
                    </span>
                    <RunBatchBadge :run="run" />
                  </div>
                  <span class="tabular shrink-0 font-mono text-[11.5px] opacity-75">
                    {{ formatDuration(run.duration_ms) }}
                  </span>
                </div>
                <div class="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 text-[12px] opacity-85">
                  <span class="tabular truncate">{{ runTime(run).primary }}</span>
                  <span class="tabular shrink-0 font-mono">
                    扫描 {{ run.messages_seen }} ·
                    <span class="font-bold text-primary">+{{ run.messages_inserted }}</span>
                  </span>
                </div>
                <div v-if="runTime(run).secondary" class="tabular text-[11px] opacity-70">
                  {{ runTime(run).secondary }}
                </div>
                <RunScheduleWait :run="run" class="text-[11px] opacity-70" />
                <div v-if="visibleRunError(run)" class="truncate text-[11.5px] font-medium text-error">
                  {{ visibleRunError(run) }}
                </div>
              </button>

              <EmptyState
                v-if="!runs.length"
                :icon="Activity"
                title="暂无运行记录"
                description="点击上方「立即抓取」或启用通道排程后，运行历史会显示在此处。"
              />
            </div>
          </div>

          <!-- Desktop Right: Shared Log Inspector -->
          <div class="hidden min-w-0 flex-1 overflow-hidden lg:flex lg:flex-col">
            <RunLogViewer
              :run="activeRun"
              :channel-name="channel.name"
              :time-zone="timeZone"
              :logs="runLogs"
              :loading="runLogsLoading"
              :error="runLogsError"
              :allow-partial-snapshot="allowPartialSnapshot"
              @retry="retryRunLogs"
            />
          </div>
        </div>
      </div>

      <!-- TAB 3: API & DATABASE ACCESS GUIDE -->
      <div
        v-else
        key="access"
        id="channel-panel-access"
        role="tabpanel"
        aria-labelledby="channel-tab-access"
        class="flex-1 overflow-y-auto px-4 py-6 scroll-thin lg:px-8"
      >
        <div class="mx-auto max-w-5xl space-y-5">
          <div class="flex flex-wrap items-center justify-between gap-3 rounded-[20px] bg-surface-container px-4 py-3.5">
            <div class="flex items-center gap-2.5 text-[12.5px] text-on-surface-variant">
              <ShieldCheck class="h-4 w-4 shrink-0 text-success" />
              <span>端点地址与绑定状态实时同步；示例仅使用占位符，绝不包含真实明文凭据。</span>
            </div>
            <div class="flex flex-wrap items-center gap-2">
              <button type="button" class="md-btn-tonal md-btn-sm" :disabled="rotating" @click="rotateToken">
                <KeyRound class="h-3.5 w-3.5" />
                轮换 API Token
              </button>
              <button type="button" class="md-btn-subtle md-btn-sm" :disabled="rotating" @click="rotateDb">
                <ShieldCheck class="h-3.5 w-3.5" />
                轮换 PG 密码
              </button>
            </div>
          </div>

          <ChannelAccessPanel :channel="channel" />
        </div>
      </div>
      </Transition>
    </template>

    <!-- Mobile Sources Modal Side Sheet (mounted outside tab Transition so switching tabs never traps an open dialog) -->
    <ModalDialog
      :open="Boolean(channel) && !isDesktop && tab === 'chats' && mobileSourcesOpen"
      variant="sheet-left"
      aria-label="白名单会话或群聊列表"
      @close="mobileSourcesOpen = false"
    >
      <aside class="flex h-full min-h-0 w-full flex-col bg-surface-low">
        <div class="flex items-center justify-between border-b border-outline-variant/50 px-5 py-4">
          <span class="md-title-sm text-on-surface">{{ sourceWhitelistLabel }}（{{ sources.length }}）</span>
          <button
            type="button"
            data-modal-initial-focus
            class="md-icon-btn h-8 w-8"
            aria-label="关闭白名单列表"
            @click="mobileSourcesOpen = false"
          >
            <X class="h-4 w-4" />
          </button>
        </div>
        <div class="space-y-2 border-b border-outline-variant/50 p-3.5">
          <div class="relative">
            <Search class="pointer-events-none absolute left-3.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-on-surface-variant" />
            <input
              v-model="sourceQuery"
              type="text"
              class="md-search-pill py-1.5 pl-9 pr-8 text-[13px]"
              :placeholder="sourceSearchPlaceholder"
              :aria-label="sourceSearchAriaLabel"
            />
            <button
              v-if="sourceQuery"
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 rounded-full p-1 text-on-surface-variant hover:bg-on-surface/10"
              aria-label="清空白名单搜索"
              @click="sourceQuery = ''"
            >
              <X class="h-3.5 w-3.5" />
            </button>
          </div>
          <div class="flex items-center justify-between gap-2">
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
            <button
              type="button"
              class="rounded-full px-2 py-1 text-[11px] font-semibold text-on-surface-variant transition-colors hover:bg-on-surface/[0.06] hover:text-on-surface"
              @click="sourceSort = sourceSort === 'count' ? 'name' : 'count'"
            >
              {{ sourceSort === "count" ? "按消息数" : "按名称" }}
            </button>
          </div>
        </div>
        <div class="flex-1 space-y-1 overflow-y-auto p-2.5 scroll-thin">
          <button
            v-for="item in filteredSources"
            :key="item.conversation_id"
            type="button"
            class="flex w-full items-center gap-3 rounded-[18px] px-3 py-2.5 text-left transition-all duration-150"
            :class="
              selected?.id === item.id
                ? 'bg-secondary-container text-on-secondary-container shadow-m3-1'
                : 'text-on-surface hover:bg-on-surface/[0.06]'
            "
            @click="selectSource(item)"
          >
            <div
              class="flex h-9 w-9 shrink-0 items-center justify-center rounded-[12px] text-[13px] font-bold"
              :class="
                selected?.id === item.id
                  ? 'bg-primary text-on-primary'
                  : senderAvatarClass(item.username || item.display_name)
              "
            >
              {{ (item.display_name || item.username || "?").slice(0, 1) }}
            </div>
            <div class="min-w-0 flex-1">
              <div class="flex items-center justify-between gap-1.5">
                <span class="truncate text-[13px] font-semibold">
                  {{ item.display_name || item.username }}
                </span>
                <span class="tabular shrink-0 font-mono text-[11px] opacity-75">
                  {{ (item.archived_count || 0).toLocaleString() }}
                </span>
              </div>
              <div class="mt-0.5 flex items-center gap-1.5 text-[11px] opacity-75">
                <span class="shrink-0 whitespace-nowrap">{{ item.is_group ? "群聊" : "私聊" }}</span>
                <MdTooltip :text="item.username" anchor-class="min-w-0 flex-1">
                  <span class="block w-full truncate font-mono">{{ item.username }}</span>
                </MdTooltip>
              </div>
            </div>
          </button>

          <div
            v-if="!filteredSources.length"
            class="px-4 py-12 text-center text-[12.5px] text-on-surface-variant"
          >
            {{ sources.length ? sourceNoMatchText : sourceEmptyText }}
          </div>
        </div>
      </aside>
    </ModalDialog>

    <!-- Mobile Full-Screen Log Modal Sheet (mounted outside tab Transition) -->
    <ModalDialog
      :open="Boolean(channel) && !isDesktop && tab === 'runs' && mobileRunLogsOpen && !!activeRun"
      variant="fullscreen"
      aria-label="运行日志详情"
      @close="mobileRunLogsOpen = false"
    >
      <div v-if="channel && activeRun" class="flex h-full min-h-0 w-full flex-col overflow-hidden">
        <RunLogViewer
          :run="activeRun"
          :channel-name="channel.name"
          :time-zone="timeZone"
          :logs="runLogs"
          :loading="runLogsLoading"
          :error="runLogsError"
          :allow-partial-snapshot="allowPartialSnapshot"
          show-close
          @retry="retryRunLogs"
          @close="mobileRunLogsOpen = false"
        />
      </div>
    </ModalDialog>

    <!-- Scoped Archive Export Modal -->
    <ChannelExportModal
      :open="exportModalOpen"
      :channel="channel"
      :sources="sources"
      :current-conversation="selected"
      :inherited-filter-draft="activeReaderFilterDraft"
      :inherited-filters="activeReaderFilters"
      :timezone="timeZone"
      @close="exportModalOpen = false"
    />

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
