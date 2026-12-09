<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { RouterLink } from "vue-router";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  CalendarCheck,
  Clock,
  Globe2,
  MessageSquareText,
  Pause,
  Plus,
  Radio,
  RefreshCw,
  Server,
  Star,
  Zap,
} from "lucide-vue-next";
import { api, statusLabel, statusTone } from "../api";
import type { Channel, SnapshotPolicy } from "../types";
import { accessNeedsAttention } from "../access";
import { channelSourceFor } from "../source";
import {
  visibleSnapshotPolicyError,
  visibleSnapshotPolicyStatus,
} from "../snapshotPolicy";
import { scheduleLast, scheduleNext } from "../time";
import { useNow } from "../useNow";
import { useUi } from "../stores/ui";
import { isFavoriteChannel, useWorkspace } from "../stores/workspace";
import StatusPill from "../components/ui/StatusPill.vue";
import EmptyState from "../components/ui/EmptyState.vue";
import FavoriteButton from "../components/ui/FavoriteButton.vue";
import WavyProgressBar from "../components/ui/WavyProgressBar.vue";
import SourceChip from "../components/ui/SourceChip.vue";

const ui = useUi();
const workspace = useWorkspace();
const now = useNow();

function sourceFor(channel: Channel) {
  return channelSourceFor(workspace.accounts, channel);
}

const stats = ref({
  channels: 0,
  enabled_channels: 0,
  messages: 0,
  running_runs: 0,
  recent_failures: 0,
});
const channels = computed(() => workspace.orderedChannels);
const favoriteCount = computed(() => workspace.favoriteChannels.length);
const allowPartialSnapshot = ref(false);
const loading = ref(true);
const loadError = ref("");
const busyId = ref<number | null>(null);
let loadToken = 0;

function lastOf(channel: Channel) {
  return scheduleLast(channel.last_run_at, channel.timezone, now.value);
}

function nextOf(channel: Channel) {
  return scheduleNext(channel.next_run_at, {
    enabled: channel.enabled,
    timeZone: channel.timezone,
    now: now.value,
  });
}

function displayedStatus(channel: Channel) {
  return visibleSnapshotPolicyStatus(
    channel.last_status || "unknown",
    channel.last_error,
    allowPartialSnapshot.value,
  );
}

function visibleError(channel: Channel) {
  return visibleSnapshotPolicyError(channel.last_error, allowPartialSnapshot.value);
}

async function load() {
  const token = ++loadToken;
  const snapshot = workspace.captureFetchSnapshot();
  loading.value = true;
  loadError.value = "";
  try {
    const [dashboard, list, policy] = await Promise.all([
      api<typeof stats.value>("/dashboard"),
      api<Channel[]>("/channels"),
      api<SnapshotPolicy>("/settings/snapshot-policy").catch(() => null),
      workspace.refreshAccounts().catch(() => []),
    ]);
    workspace.applyChannelsSnapshot(list, snapshot);
    if (token !== loadToken) return;
    stats.value = dashboard;
    allowPartialSnapshot.value = policy?.allow_partial_snapshot ?? false;
    workspace.runningRuns = dashboard.running_runs;
  } catch (e) {
    if (token !== loadToken) return;
    loadError.value = (e as Error).message;
    ui.error("加载总览失败", (e as Error).message);
  } finally {
    if (token === loadToken) loading.value = false;
  }
}

async function toggleFavorite(channel: Channel) {
  try {
    const result = await workspace.toggleFavorite(channel);
    if (result.skipped) return;
    ui.success(result.isFavorite ? `已收藏置顶「${channel.name}」` : `已取消收藏「${channel.name}」`);
  } catch (e) {
    ui.error("更新收藏状态失败", (e as Error).message);
  }
}

async function triggerRun(channel: Channel) {
  busyId.value = channel.id;
  try {
    await api(`/channels/${channel.id}/run`, { method: "POST" });
    ui.success(`已排队抓取「${channel.name}」`);
    await load();
  } catch (e) {
    ui.error("触发抓取失败", (e as Error).message);
  } finally {
    busyId.value = null;
  }
}

async function toggleChannel(channel: Channel) {
  busyId.value = channel.id;
  try {
    await api(`/channels/${channel.id}/${channel.enabled ? "pause" : "resume"}`, {
      method: "POST",
    });
    ui.success(channel.enabled ? `已暂停「${channel.name}」` : `已启用「${channel.name}」`);
    await load();
  } catch (e) {
    ui.error("更新通道状态失败", (e as Error).message);
  } finally {
    busyId.value = null;
  }
}

onMounted(load);
</script>

<template>
  <div class="mx-auto max-w-6xl space-y-6 px-4 py-6 lg:px-8 lg:py-7">
    <!-- Hero Header -->
    <div class="flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 class="md-headline-md text-on-surface">归档总览</h1>
        <p class="md-body-sm mt-1 text-on-surface-variant">
          实时掌握本地微信与中移办公采集通道排程、消息归档增量与运行健康态势
        </p>
      </div>
      <div class="flex items-center gap-2">
        <button type="button" class="md-btn-subtle" :disabled="loading" @click="load">
          <RefreshCw class="h-4 w-4" :class="loading ? 'animate-spin' : ''" />
          刷新数据
        </button>
        <RouterLink to="/channels/new" class="md-btn-filled">
          <Plus class="h-4 w-4" />
          新建通道
        </RouterLink>
      </div>
    </div>

    <!-- Error Banner with Retry -->
    <div
      v-if="loadError"
      role="alert"
      class="flex flex-wrap items-center justify-between gap-3 rounded-[20px] bg-error-container px-5 py-3.5 text-[13px] font-medium text-on-error-container"
    >
      <div class="flex items-center gap-2.5">
        <AlertTriangle class="h-4 w-4 shrink-0" />
        <span>加载总览数据失败：{{ loadError }}</span>
      </div>
      <button type="button" class="md-btn-danger-filled md-btn-sm" @click="load">
        <RefreshCw class="h-3.5 w-3.5" />
        重试
      </button>
    </div>

    <!-- M3 Expressive Bento KPI Grid -->
    <section class="grid gap-3.5 sm:grid-cols-2 xl:grid-cols-4" aria-label="核心运行指标">
      <!-- KPI 1: Channels -->
      <RouterLink
        to="/channels"
        class="group relative flex flex-col justify-between overflow-hidden rounded-[24px] bg-primary-container/65 p-5 text-on-primary-container transition-all duration-200 hover:-translate-y-0.5 hover:shadow-m3-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
      >
        <div class="flex items-center justify-between">
          <span class="md-label-md opacity-85">启用通道</span>
          <span class="flex h-10 w-10 items-center justify-center rounded-[14px] bg-primary text-on-primary">
            <Radio class="h-5 w-5" />
          </span>
        </div>
        <div class="mt-4 flex items-baseline gap-2">
          <span class="md-display-sm tabular">{{ stats.enabled_channels }}</span>
          <span class="tabular text-[12.5px] font-medium opacity-75">
            / {{ stats.channels }} 全部
          </span>
        </div>
      </RouterLink>

      <!-- KPI 2: Messages -->
      <div class="flex flex-col justify-between rounded-[24px] bg-tertiary-container/65 p-5 text-on-tertiary-container">
        <div class="flex items-center justify-between">
          <span class="md-label-md opacity-85">已归档消息</span>
          <span class="flex h-10 w-10 items-center justify-center rounded-[14px] bg-tertiary text-on-tertiary">
            <MessageSquareText class="h-5 w-5" />
          </span>
        </div>
        <div class="mt-4 flex items-baseline gap-2">
          <span class="md-display-sm tabular">{{ stats.messages.toLocaleString() }}</span>
          <span class="text-[12.5px] font-medium opacity-75">条记录</span>
        </div>
      </div>

      <!-- KPI 3: Live Worker -->
      <RouterLink
        to="/runs"
        class="group flex flex-col justify-between rounded-[24px] p-5 transition-all duration-200 hover:-translate-y-0.5 hover:shadow-m3-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
        :class="
          stats.running_runs > 0
            ? 'bg-info-container text-on-info-container'
            : 'bg-surface-container text-on-surface'
        "
      >
        <div class="flex items-center justify-between">
          <span class="md-label-md opacity-85">后台采集任务</span>
          <span
            class="flex h-10 w-10 items-center justify-center rounded-[14px]"
            :class="
              stats.running_runs > 0
                ? 'bg-info text-on-info'
                : 'bg-surface-lowest text-primary'
            "
          >
            <Activity class="h-5 w-5" />
          </span>
        </div>
        <div class="mt-4 space-y-2">
          <div class="flex items-baseline gap-2.5">
            <span class="md-display-sm tabular">{{ stats.running_runs }}</span>
            <StatusPill
              v-if="stats.running_runs > 0"
              tone="info"
              label="采集中"
              pulse
              size="xs"
            />
            <span v-else class="text-[12.5px] font-medium text-on-surface-variant">当前空闲</span>
          </div>
          <WavyProgressBar
            v-if="stats.running_runs > 0"
            indeterminate
            tone="info"
            aria-label="后台正在采集"
          />
        </div>
      </RouterLink>

      <!-- KPI 4: Recent Failures -->
      <RouterLink
        to="/runs"
        class="group flex flex-col justify-between rounded-[24px] p-5 transition-all duration-200 hover:-translate-y-0.5 hover:shadow-m3-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
        :class="
          stats.recent_failures > 0
            ? 'bg-warning-container text-on-warning-container'
            : 'bg-surface-container text-on-surface'
        "
      >
        <div class="flex items-center justify-between">
          <span class="md-label-md opacity-85">异常 / 部分成功</span>
          <span
            class="flex h-10 w-10 items-center justify-center rounded-[14px]"
            :class="
              stats.recent_failures > 0
                ? 'bg-warning text-on-warning'
                : 'bg-surface-lowest text-on-surface-variant'
            "
          >
            <AlertTriangle class="h-5 w-5" />
          </span>
        </div>
        <div class="mt-4 flex items-baseline justify-between gap-2">
          <span class="md-display-sm tabular">{{ stats.recent_failures }}</span>
          <span class="inline-flex items-center gap-1 text-[12px] font-semibold opacity-90 group-hover:underline">
            排查日志
            <ArrowRight class="h-3.5 w-3.5" />
          </span>
        </div>
      </RouterLink>
    </section>

    <!-- Channel Health Overview Surface -->
    <section class="md-card overflow-hidden">
      <div class="flex flex-wrap items-center justify-between gap-3 border-b border-outline-variant/50 px-5 py-4">
        <div class="flex items-center gap-2.5">
          <h2 class="md-title-lg text-on-surface">通道运行态势</h2>
          <span class="tabular rounded-full bg-secondary-container px-2.5 py-0.5 font-mono text-[11.5px] font-bold text-on-secondary-container">
            {{ channels.length }}
          </span>
          <span
            v-if="favoriteCount > 0"
            class="tabular inline-flex items-center gap-1 rounded-full bg-warning-container/80 px-2.5 py-0.5 text-[11px] font-semibold text-on-warning-container"
          >
            <Star class="h-3 w-3 fill-current text-warning" />
            已收藏 {{ favoriteCount }}
          </span>
        </div>
        <RouterLink to="/channels" class="md-btn-text md-btn-sm">
          管理全部通道
          <ArrowRight class="h-3.5 w-3.5" />
        </RouterLink>
      </div>

      <!-- Loading Skeleton -->
      <div v-if="loading && !channels.length" class="space-y-3 p-5">
        <div
          v-for="n in 3"
          :key="n"
          class="h-16 animate-pulse rounded-[16px] bg-surface-container"
        />
      </div>

      <!-- Empty State -->
      <EmptyState
        v-else-if="!channels.length && !loadError"
        :icon="Radio"
        title="尚未建立抓取通道"
        description="创建一个通道并勾选需要归档的私聊或群聊白名单，即可开始定时采集与阅读。"
      >
        <template #action>
          <RouterLink to="/channels/new" class="md-btn-filled">
            <Plus class="h-4 w-4" />
            创建首个通道
          </RouterLink>
        </template>
      </EmptyState>

      <template v-else-if="channels.length">
        <!-- Desktop Table View -->
        <div class="hidden overflow-x-auto md:block">
          <table class="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr class="border-b border-outline-variant/45 bg-surface-low/80 text-[11.5px] font-semibold text-on-surface-variant">
                <th class="whitespace-nowrap px-5 py-3">通道</th>
                <th class="whitespace-nowrap px-4 py-3">最近结果</th>
                <th class="whitespace-nowrap px-4 py-3">上次运行</th>
                <th class="whitespace-nowrap px-4 py-3">下次排程</th>
                <th class="whitespace-nowrap px-4 py-3 text-right">最近新增</th>
                <th class="whitespace-nowrap px-5 py-3 text-right">快捷操作</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-outline-variant/40">
              <tr
                v-for="channel in channels"
                :key="channel.id"
                class="group transition-colors hover:bg-surface-low/75"
              >
                <td class="px-5 py-3.5">
                  <div class="flex items-center gap-2">
                    <FavoriteButton
                      :active="isFavoriteChannel(channel)"
                      :busy="workspace.isFavoritePending(channel.id)"
                      :channel-name="channel.name"
                      @toggle="toggleFavorite(channel)"
                    />
                    <RouterLink :to="`/channels/${channel.id}`" class="flex min-w-0 items-center gap-3.5">
                      <div
                        class="flex h-10 w-10 shrink-0 items-center justify-center rounded-[14px] text-[14px] font-bold transition-transform duration-200 group-hover:scale-105"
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
                          <span class="truncate font-semibold text-on-surface group-hover:text-primary">
                            {{ channel.name }}
                          </span>
                          <SourceChip v-if="sourceFor(channel)" :source="sourceFor(channel)" />
                          <span
                            v-if="isFavoriteChannel(channel)"
                            class="rounded-full bg-warning-container/85 px-2 py-0.5 text-[10.5px] font-semibold text-on-warning-container"
                          >
                            已置顶
                          </span>
                          <span
                            v-if="!channel.enabled"
                            class="rounded-full bg-surface-high px-2 py-0.5 text-[10.5px] font-semibold text-on-surface-variant"
                          >
                            已暂停
                          </span>
                          <span
                            v-if="accessNeedsAttention(channel)"
                            class="inline-flex items-center gap-1 rounded-full bg-warning-container px-2 py-0.5 text-[10.5px] font-semibold text-on-warning-container"
                          >
                            <AlertTriangle class="h-3 w-3" />
                            接入待确认
                          </span>
                        </div>
                        <div class="mt-0.5 flex items-center gap-2 text-[11.5px] text-on-surface-variant">
                          <span class="tabular">{{ channel.source_count }} 个会话</span>
                          <span>·</span>
                          <span class="inline-flex items-center gap-1">
                            <Server v-if="channel.api_port" class="h-3 w-3 text-tertiary" />
                            <Globe2 v-else class="h-3 w-3 text-primary" />
                            {{ channel.api_port ? `端口 ${channel.api_port}` : "共享主端口" }}
                          </span>
                        </div>
                      </div>
                    </RouterLink>
                  </div>
                </td>

                <td class="px-4 py-3.5">
                  <StatusPill
                    :tone="statusTone(displayedStatus(channel))"
                    :label="statusLabel(displayedStatus(channel))"
                    :pulse="displayedStatus(channel) === 'running'"
                  />
                </td>

                <td class="px-4 py-3.5">
                  <div class="tabular font-medium text-on-surface">{{ lastOf(channel).absolute }}</div>
                  <div v-if="lastOf(channel).relative" class="mt-0.5 text-[11.5px] text-on-surface-variant">
                    {{ lastOf(channel).relative }}
                  </div>
                </td>

                <td class="px-4 py-3.5">
                  <div class="tabular font-medium text-on-surface">{{ nextOf(channel).absolute }}</div>
                  <div v-if="nextOf(channel).label" class="mt-1">
                    <span
                      class="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10.5px] font-semibold"
                      :class="
                        nextOf(channel).status === 'due'
                          ? 'bg-warning-container text-on-warning-container'
                          : 'bg-surface-high text-on-surface-variant'
                      "
                    >
                      <Clock class="h-3 w-3" />
                      {{ nextOf(channel).label }}
                    </span>
                  </div>
                  <div v-else-if="nextOf(channel).relative" class="mt-0.5 text-[11.5px] text-on-surface-variant">
                    {{ nextOf(channel).relative }}
                  </div>
                </td>

                <td class="whitespace-nowrap px-4 py-3.5 text-right">
                  <span
                    class="tabular font-mono text-[13px] font-bold"
                    :class="channel.last_inserted > 0 ? 'text-primary' : 'text-on-surface-variant'"
                  >
                    {{ channel.last_inserted > 0 ? `+${channel.last_inserted.toLocaleString()}` : "0" }}
                  </span>
                </td>

                <td class="whitespace-nowrap px-5 py-3.5 text-right">
                  <div class="inline-flex items-center gap-1">
                    <button
                      type="button"
                      class="md-btn-text md-btn-sm"
                      title="立即触发抓取"
                      :disabled="busyId === channel.id"
                      @click="triggerRun(channel)"
                    >
                      <Zap class="h-3.5 w-3.5" />
                      立抓
                    </button>
                    <button
                      type="button"
                      class="md-icon-btn h-8 w-8"
                      :title="channel.enabled ? '暂停排程' : '启用排程'"
                      :aria-label="channel.enabled ? '暂停排程' : '启用排程'"
                      :disabled="busyId === channel.id"
                      @click="toggleChannel(channel)"
                    >
                      <Pause v-if="channel.enabled" class="h-4 w-4" />
                      <CalendarCheck v-else class="h-4 w-4" />
                    </button>
                    <RouterLink :to="`/channels/${channel.id}`" class="md-btn-tonal md-btn-sm">
                      工作台
                    </RouterLink>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <!-- Mobile Adaptive Card List -->
        <div class="divide-y divide-outline-variant/45 md:hidden">
          <div v-for="channel in channels" :key="channel.id" class="space-y-3 p-4">
            <div class="flex items-start justify-between gap-3">
              <RouterLink :to="`/channels/${channel.id}`" class="flex min-w-0 items-center gap-3">
                <div
                  class="flex h-10 w-10 shrink-0 items-center justify-center rounded-[14px] text-[14px] font-bold"
                  :class="
                    channel.enabled
                      ? 'bg-primary-container text-on-primary-container'
                      : 'bg-surface-high text-on-surface-variant'
                  "
                >
                  {{ channel.name.slice(0, 1) }}
                </div>
                <div class="min-w-0">
                  <div class="flex items-center gap-1.5">
                    <span class="min-w-0 truncate text-[14px] font-semibold text-on-surface">
                      {{ channel.name }}
                    </span>
                    <SourceChip v-if="sourceFor(channel)" :source="sourceFor(channel)" />
                    <span
                      v-if="isFavoriteChannel(channel)"
                      class="shrink-0 rounded-full bg-warning-container/85 px-1.5 py-0.5 text-[10px] font-semibold text-on-warning-container"
                    >
                      已置顶
                    </span>
                  </div>
                  <div class="text-[11.5px] text-on-surface-variant">
                    {{ channel.source_count }} 个会话 ·
                    {{ channel.api_port ? `端口 ${channel.api_port}` : "共享主端口" }}
                  </div>
                </div>
              </RouterLink>
              <div class="flex shrink-0 items-center gap-1.5">
                <FavoriteButton
                  :active="isFavoriteChannel(channel)"
                  :busy="workspace.isFavoritePending(channel.id)"
                  :channel-name="channel.name"
                  @toggle="toggleFavorite(channel)"
                />
                <StatusPill
                  :tone="statusTone(displayedStatus(channel))"
                  :label="statusLabel(displayedStatus(channel))"
                  :pulse="displayedStatus(channel) === 'running'"
                  size="xs"
                />
              </div>
            </div>

            <div class="grid grid-cols-2 gap-2.5 rounded-[14px] bg-surface-container px-3 py-2.5 text-[11.5px]">
              <div>
                <div class="text-on-surface-variant">上次运行</div>
                <div class="tabular mt-0.5 font-semibold text-on-surface">
                  {{ lastOf(channel).absolute }}
                </div>
                <div v-if="lastOf(channel).relative" class="text-[10.5px] text-on-surface-variant">
                  {{ lastOf(channel).relative }} · +{{ channel.last_inserted }}
                </div>
              </div>
              <div>
                <div class="text-on-surface-variant">下次排程</div>
                <div class="tabular mt-0.5 font-semibold text-on-surface">
                  {{ nextOf(channel).absolute }}
                </div>
                <div
                  v-if="nextOf(channel).label || nextOf(channel).relative"
                  class="text-[10.5px]"
                  :class="nextOf(channel).status === 'due' ? 'font-semibold text-warning' : 'text-on-surface-variant'"
                >
                  {{ nextOf(channel).label || nextOf(channel).relative }}
                </div>
              </div>
            </div>

            <div
              v-if="visibleError(channel)"
              class="truncate rounded-[12px] bg-error-container px-3 py-1.5 text-[11.5px] font-medium text-on-error-container"
            >
              {{ visibleError(channel) }}
            </div>

            <div class="flex items-center justify-between gap-2">
              <div class="flex items-center gap-1.5">
                <button
                  type="button"
                  class="md-btn-subtle md-btn-sm"
                  :disabled="busyId === channel.id"
                  @click="triggerRun(channel)"
                >
                  <Zap class="h-3.5 w-3.5" />
                  立即抓取
                </button>
                <button
                  type="button"
                  class="md-btn-text md-btn-sm"
                  :disabled="busyId === channel.id"
                  @click="toggleChannel(channel)"
                >
                  <Pause v-if="channel.enabled" class="h-3.5 w-3.5" />
                  <CalendarCheck v-else class="h-3.5 w-3.5" />
                  {{ channel.enabled ? "暂停" : "启用" }}
                </button>
              </div>
              <RouterLink :to="`/channels/${channel.id}`" class="md-btn-tonal md-btn-sm">
                进入工作台
              </RouterLink>
            </div>
          </div>
        </div>
      </template>
    </section>
  </div>
</template>
