<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { RouterLink } from "vue-router";
import {
  AlertTriangle,
  CalendarCheck,
  Clock,
  Globe2,
  MessageSquareText,
  Pause,
  Pencil,
  Plus,
  Radio,
  RefreshCw,
  Regex,
  Search,
  Server,
  Star,
  Trash2,
  X,
  Zap,
} from "lucide-vue-next";
import { api, statusLabel, statusTone } from "../api";
import type { Channel, SnapshotPolicy } from "../types";
import { accessNeedsAttention } from "../access";
import { getActiveChannelContentRegex } from "../messageFilters";
import { channelSourceFor } from "../source";
import { scheduleLast, scheduleNext } from "../time";
import { useNow } from "../useNow";
import { useUi } from "../stores/ui";
import { isFavoriteChannel, useWorkspace } from "../stores/workspace";
import { visibleSnapshotPolicyError, visibleSnapshotPolicyStatus } from "../snapshotPolicy";
import StatusPill from "../components/ui/StatusPill.vue";
import EmptyState from "../components/ui/EmptyState.vue";
import FavoriteButton from "../components/ui/FavoriteButton.vue";
import MdTooltip from "../components/ui/MdTooltip.vue";
import SourceChip from "../components/ui/SourceChip.vue";

const ui = useUi();
const workspace = useWorkspace();
const now = useNow();

const channels = computed(() => workspace.orderedChannels);

function sourceFor(channel: Channel) {
  return channelSourceFor(workspace.accounts, channel);
}
const favoriteCount = computed(() => workspace.favoriteChannels.length);
const allowPartialSnapshot = ref(false);
const loading = ref(true);
const loadError = ref("");
const busyId = ref<number | null>(null);
const query = ref("");
const filter = ref<"all" | "enabled" | "paused" | "attention">("all");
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

function visibleChannelError(channel: Channel) {
  return visibleSnapshotPolicyError(channel.last_error, allowPartialSnapshot.value);
}

function visibleChannelStatus(channel: Channel) {
  return visibleSnapshotPolicyStatus(
    channel.last_status || "unknown",
    channel.last_error,
    allowPartialSnapshot.value,
  );
}

function needsAttention(channel: Channel) {
  const status = visibleChannelStatus(channel);
  return status === "failed" || status === "partial" || accessNeedsAttention(channel);
}

const counts = computed(() => ({
  all: channels.value.length,
  enabled: channels.value.filter((item) => item.enabled).length,
  paused: channels.value.filter((item) => !item.enabled).length,
  attention: channels.value.filter(needsAttention).length,
}));

const filtered = computed(() =>
  channels.value.filter((item) => {
    if (filter.value === "enabled" && !item.enabled) return false;
    if (filter.value === "paused" && item.enabled) return false;
    if (filter.value === "attention" && !needsAttention(item)) return false;
    if (query.value.trim()) {
      const q = query.value.trim().toLowerCase();
      if (!`${item.name} ${item.slug} ${item.description}`.toLowerCase().includes(q)) {
        return false;
      }
    }
    return true;
  }),
);

async function load() {
  const token = ++loadToken;
  const snapshot = workspace.captureFetchSnapshot();
  loading.value = true;
  loadError.value = "";
  try {
    const [channelList, snapshotPolicy] = await Promise.all([
      api<Channel[]>("/channels"),
      api<SnapshotPolicy>("/settings/snapshot-policy").catch(() => null),
      workspace.refreshAccounts().catch(() => []),
    ]);
    workspace.applyChannelsSnapshot(channelList, snapshot);
    if (token !== loadToken) return;
    allowPartialSnapshot.value = snapshotPolicy?.allow_partial_snapshot ?? false;
  } catch (e) {
    if (token !== loadToken) return;
    loadError.value = (e as Error).message;
    ui.error("加载通道列表失败", (e as Error).message);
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

async function toggle(channel: Channel) {
  busyId.value = channel.id;
  try {
    await api(`/channels/${channel.id}/${channel.enabled ? "pause" : "resume"}`, {
      method: "POST",
    });
    ui.success(channel.enabled ? `已暂停「${channel.name}」` : `已启用「${channel.name}」`);
    await load();
  } catch (e) {
    ui.error("切换状态失败", (e as Error).message);
  } finally {
    busyId.value = null;
  }
}

async function runNow(channel: Channel) {
  busyId.value = channel.id;
  try {
    await api(`/channels/${channel.id}/run`, { method: "POST" });
    ui.success(`已触发抓取「${channel.name}」`);
    await load();
  } catch (e) {
    ui.error("触发抓取失败", (e as Error).message);
  } finally {
    busyId.value = null;
  }
}

async function remove(channel: Channel) {
  const accepted = await ui.confirm({
    title: `删除通道「${channel.name}」？`,
    description:
      "该通道的定时排程、API Token 与独立只读视图将被移除，但已归档到数据库的历史消息记录仍会保留。",
    confirmText: "确认删除",
    tone: "danger",
  });
  if (!accepted) return;
  busyId.value = channel.id;
  try {
    await api(`/channels/${channel.id}`, { method: "DELETE" });
    ui.success(`已删除通道「${channel.name}」`);
    await load();
  } catch (e) {
    ui.error("删除通道失败", (e as Error).message);
  } finally {
    busyId.value = null;
  }
}

onMounted(load);
</script>

<template>
  <div class="mx-auto max-w-6xl space-y-5 px-4 py-6 lg:px-8 lg:py-7">
    <!-- Page Header -->
    <div class="flex flex-wrap items-end justify-between gap-4">
      <div>
        <div class="flex flex-wrap items-center gap-2.5">
          <h1 class="md-headline-md text-on-surface">通道目录</h1>
          <span
            v-if="favoriteCount > 0"
            class="tabular inline-flex items-center gap-1 rounded-full bg-warning-container/80 px-2.5 py-0.5 text-[11.5px] font-semibold text-on-warning-container"
          >
            <Star class="h-3.5 w-3.5 fill-current text-warning" />
            已收藏 {{ favoriteCount }}
          </span>
        </div>
        <p class="md-body-sm mt-1 text-on-surface-variant">
          每个通道独立管理白名单会话、抓取排程、只读 API 与 PostgreSQL 隔离视图
        </p>
      </div>
      <div class="flex items-center gap-2">
        <button type="button" class="md-btn-subtle" :disabled="loading" @click="load">
          <RefreshCw class="h-4 w-4" :class="loading ? 'animate-spin' : ''" />
          刷新
        </button>
        <RouterLink to="/channels/new" class="md-btn-filled">
          <Plus class="h-4 w-4" />
          新建通道
        </RouterLink>
      </div>
    </div>

    <!-- Search Pill & M3 Connected Filter Bar -->
    <div class="flex flex-wrap items-center gap-3">
      <div class="relative min-w-[240px] flex-1 sm:max-w-sm">
        <Search class="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-on-surface-variant" />
        <input
          v-model="query"
          class="md-search-pill pl-10 pr-9"
          placeholder="搜索通道名称、slug 或描述..."
        />
        <MdTooltip
          v-if="query"
          text="清空搜索"
          class="absolute right-2.5 top-1/2 -translate-y-1/2"
        >
          <button
            type="button"
            class="inline-flex rounded-full p-1 text-on-surface-variant outline-none transition-colors hover:bg-on-surface/[0.08] hover:text-on-surface focus-visible:ring-2 focus-visible:ring-primary"
            aria-label="清空搜索"
            @click="query = ''"
          >
            <X class="h-3.5 w-3.5" />
          </button>
        </MdTooltip>
      </div>

      <div class="md-connected-group overflow-x-auto">
        <button
          v-for="tab in [
            { id: 'all', label: '全部', count: counts.all },
            { id: 'enabled', label: '启用中', count: counts.enabled },
            { id: 'paused', label: '已暂停', count: counts.paused },
            { id: 'attention', label: '需关注', count: counts.attention },
          ] as const"
          :key="tab.id"
          type="button"
          class="md-connected-item"
          :class="filter === tab.id ? 'md-connected-item-active' : ''"
          @click="filter = tab.id"
        >
          <span>{{ tab.label }}</span>
          <span class="tabular font-mono text-[11px] opacity-80">{{ tab.count }}</span>
        </button>
      </div>
    </div>

    <!-- Load Error Banner -->
    <div
      v-if="loadError"
      role="alert"
      class="flex flex-wrap items-center justify-between gap-3 rounded-[20px] bg-error-container px-5 py-3.5 text-[13px] font-medium text-on-error-container"
    >
      <div class="flex items-center gap-2.5">
        <AlertTriangle class="h-4 w-4 shrink-0" />
        <span>加载通道列表失败：{{ loadError }}</span>
      </div>
      <button type="button" class="md-btn-danger-filled md-btn-sm" @click="load">
        <RefreshCw class="h-3.5 w-3.5" />
        重试
      </button>
    </div>

    <!-- Loading Skeleton Grid -->
    <div v-if="loading && !channels.length" class="grid gap-4 lg:grid-cols-2">
      <div
        v-for="n in 4"
        :key="n"
        class="h-60 animate-pulse rounded-[24px] bg-surface-container"
      />
    </div>

    <!-- Empty State -->
    <div v-else-if="!filtered.length && !loadError" class="md-card">
      <EmptyState
        :icon="Radio"
        :title="channels.length ? '没有符合筛选条件的通道' : '还没有任何归档通道'"
        :description="
          channels.length
            ? '试试清空搜索关键词或切换上方的状态筛选。'
            : '新建通道后即可绑定白名单会话并配置自动抓取频率。'
        "
      >
        <template #action>
          <button
            v-if="channels.length"
            type="button"
            class="md-btn-tonal"
            @click="
              query = '';
              filter = 'all';
            "
          >
            重置筛选
          </button>
          <RouterLink v-else to="/channels/new" class="md-btn-filled">
            <Plus class="h-4 w-4" />
            新建通道
          </RouterLink>
        </template>
      </EmptyState>
    </div>

    <!-- M3 Expressive Channel Cards Grid -->
    <div v-else class="grid gap-4 lg:grid-cols-2">
      <article
        v-for="channel in filtered"
        :key="channel.id"
        class="md-card flex flex-col justify-between overflow-hidden hover:border-outline/70 hover:shadow-m3-2"
        :class="isFavoriteChannel(channel) ? 'border-warning/45' : ''"
      >
        <div class="p-5">
          <!-- Card Header -->
          <div class="flex items-start justify-between gap-3">
            <div class="flex min-w-0 items-start gap-3.5">
              <div
                class="flex h-11 w-11 shrink-0 items-center justify-center rounded-[16px] text-[15px] font-bold"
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
                  <RouterLink
                    :to="`/channels/${channel.id}`"
                    class="md-title-md truncate text-on-surface transition-colors hover:text-primary"
                  >
                    {{ channel.name }}
                  </RouterLink>
                  <SourceChip v-if="sourceFor(channel)" :source="sourceFor(channel)" />
                  <span
                    v-if="isFavoriteChannel(channel)"
                    class="rounded-full bg-warning-container/85 px-2 py-0.5 text-[10.5px] font-semibold text-on-warning-container"
                  >
                    已置顶
                  </span>
                  <StatusPill
                    :tone="statusTone(visibleChannelStatus(channel))"
                    :label="statusLabel(visibleChannelStatus(channel))"
                    :pulse="visibleChannelStatus(channel) === 'running'"
                    size="xs"
                  />
                  <span
                    v-if="!channel.enabled"
                    class="rounded-full bg-surface-high px-2 py-0.5 text-[10.5px] font-semibold text-on-surface-variant"
                  >
                    已暂停
                  </span>
                </div>
                <p class="mt-1 truncate text-[12.5px] text-on-surface-variant">
                  {{ channel.description || `slug: ${channel.slug}` }}
                </p>
              </div>
            </div>

            <div class="flex shrink-0 items-center gap-1.5">
              <FavoriteButton
                :active="isFavoriteChannel(channel)"
                :busy="workspace.isFavoritePending(channel.id)"
                :channel-name="channel.name"
                @toggle="toggleFavorite(channel)"
              />
              <span
                class="tabular shrink-0 rounded-full bg-surface-container px-2.5 py-1 font-mono text-[11.5px] font-bold text-on-surface-variant"
              >
                每 {{ channel.interval_minutes }}m
              </span>
            </div>
          </div>

          <!-- Metadata Chips -->
          <div class="mt-4 flex flex-wrap items-center gap-2 text-[11.5px]">
            <span class="inline-flex items-center gap-1.5 rounded-full bg-surface-container px-2.5 py-1 font-medium text-on-surface">
              <MessageSquareText class="h-3.5 w-3.5 text-on-surface-variant" />
              <span class="tabular">{{ channel.source_count }} 个会话</span>
            </span>
            <span
              v-if="channel.share_main_port"
              class="inline-flex items-center gap-1.5 rounded-full bg-primary-container/60 px-2.5 py-1 font-medium text-on-primary-container"
            >
              <Globe2 class="h-3.5 w-3.5" />
              主端口共享
            </span>
            <span
              v-if="channel.api_port"
              class="inline-flex items-center gap-1.5 rounded-full bg-tertiary-container/75 px-2.5 py-1 font-mono font-semibold text-on-tertiary-container"
            >
              <Server class="h-3.5 w-3.5" />
              :{{ channel.api_port }}
            </span>
            <span
              v-if="getActiveChannelContentRegex(channel)"
              class="inline-flex max-w-[220px] items-center gap-1.5 truncate rounded-full bg-secondary-container px-2.5 py-1 font-medium text-on-secondary-container"
              :title="`已启用通道可见性规则：${getActiveChannelContentRegex(channel)}`"
            >
              <Regex class="h-3.5 w-3.5 shrink-0" />
              <span class="truncate">正则规则生效中</span>
            </span>
            <span
              v-if="accessNeedsAttention(channel)"
              class="inline-flex items-center gap-1.5 rounded-full bg-warning-container px-2.5 py-1 font-semibold text-on-warning-container"
            >
              <AlertTriangle class="h-3.5 w-3.5" />
              接入待确认
            </span>
          </div>

          <!-- Schedule Tonal Inset -->
          <div class="mt-4 grid grid-cols-2 gap-3 rounded-[16px] bg-surface-low px-3.5 py-3 text-[12px]">
            <div>
              <div class="text-[11px] font-medium text-on-surface-variant">上次运行</div>
              <div class="tabular mt-0.5 font-semibold text-on-surface">
                {{ lastOf(channel).absolute }}
              </div>
              <div v-if="lastOf(channel).relative" class="mt-0.5 text-[11px] text-on-surface-variant">
                {{ lastOf(channel).relative }} · 新增 {{ channel.last_inserted }}
              </div>
            </div>
            <div>
              <div class="text-[11px] font-medium text-on-surface-variant">下次排程</div>
              <div v-if="nextOf(channel).status !== 'paused'" class="tabular mt-0.5 font-semibold text-on-surface">
                {{ nextOf(channel).absolute }}
              </div>
              <div v-if="nextOf(channel).label" class="mt-0.5">
                <span
                  class="inline-flex items-center gap-1 text-[11px] font-semibold"
                  :class="nextOf(channel).status === 'due' ? 'text-warning' : 'text-on-surface-variant'"
                >
                  <Clock class="h-3 w-3" />
                  {{ nextOf(channel).label }}
                </span>
              </div>
              <div v-else-if="nextOf(channel).relative" class="mt-0.5 text-[11px] text-on-surface-variant">
                {{ nextOf(channel).relative }}
              </div>
            </div>
          </div>

          <!-- Inline Error Callout -->
          <div
            v-if="visibleChannelError(channel)"
            class="mt-3 flex items-center gap-2 rounded-[14px] bg-error-container px-3 py-2 text-[11.5px] font-medium text-on-error-container"
            :title="visibleChannelError(channel) || undefined"
          >
            <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
            <span class="truncate">{{ visibleChannelError(channel) }}</span>
          </div>
        </div>

        <!-- Card Action Footer -->
        <div class="flex flex-wrap items-center justify-between gap-2 border-t border-outline-variant/45 bg-surface-low/65 px-4 py-3">
          <div class="flex items-center gap-1.5">
            <RouterLink :to="`/channels/${channel.id}`" class="md-btn-tonal md-btn-sm">
              阅读归档
            </RouterLink>
            <RouterLink :to="`/channels/${channel.id}/edit`" class="md-btn-text md-btn-sm">
              <Pencil class="h-3.5 w-3.5" />
              配置
            </RouterLink>
          </div>
          <div class="flex items-center gap-1">
            <button
              type="button"
              class="md-btn-text md-btn-sm"
              :disabled="busyId === channel.id"
              @click="runNow(channel)"
            >
              <Zap class="h-3.5 w-3.5" />
              立抓
            </button>
            <button
              type="button"
              class="md-btn-text md-btn-sm"
              :disabled="busyId === channel.id"
              @click="toggle(channel)"
            >
              <Pause v-if="channel.enabled" class="h-3.5 w-3.5" />
              <CalendarCheck v-else class="h-3.5 w-3.5" />
              {{ channel.enabled ? "暂停" : "启用" }}
            </button>
            <MdTooltip text="删除通道" :disabled="busyId === channel.id">
              <button
                type="button"
                class="md-icon-btn h-8 w-8 text-error hover:bg-error-container hover:text-on-error-container"
                aria-label="删除通道"
                :disabled="busyId === channel.id"
                @click="remove(channel)"
              >
                <Trash2 class="h-4 w-4" />
              </button>
            </MdTooltip>
          </div>
        </div>
      </article>
    </div>
  </div>
</template>
