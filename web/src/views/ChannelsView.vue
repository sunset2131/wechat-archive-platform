<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { RouterLink } from "vue-router";
import {
  AlertTriangle,
  Clock,
  Globe2,
  MessageSquareText,
  Pause,
  Pencil,
  Play,
  Plus,
  Radio,
  RefreshCw,
  Search,
  Server,
  Trash2,
} from "lucide-vue-next";
import { api, statusLabel, statusTone } from "../api";
import type { Channel, SnapshotPolicy } from "../types";
import { accessNeedsAttention } from "../access";
import { scheduleLast, scheduleNext } from "../time";
import { useNow } from "../useNow";
import { useUi } from "../stores/ui";
import { useWorkspace } from "../stores/workspace";
import { visibleSnapshotPolicyError, visibleSnapshotPolicyStatus } from "../snapshotPolicy";
import StatusPill from "../components/ui/StatusPill.vue";
import EmptyState from "../components/ui/EmptyState.vue";

const ui = useUi();
const workspace = useWorkspace();
const now = useNow();

const channels = ref<Channel[]>([]);
const allowPartialSnapshot = ref(false);
const loading = ref(true);
const busyId = ref<number | null>(null);
const query = ref("");
const filter = ref<"all" | "enabled" | "paused" | "attention">("all");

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

function needsAttention(channel: Channel) {
  const status = visibleChannelStatus(channel);
  return (
    status === "failed" ||
    status === "partial" ||
    accessNeedsAttention(channel)
  );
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
  loading.value = true;
  try {
    const [channelList, snapshotPolicy] = await Promise.all([
      api<Channel[]>("/channels"),
      api<SnapshotPolicy>("/settings/snapshot-policy").catch(() => null),
    ]);
    channels.value = channelList;
    allowPartialSnapshot.value = snapshotPolicy?.allow_partial_snapshot ?? false;
    workspace.channels = channels.value;
    workspace.loaded = true;
  } catch (e) {
    ui.error("加载通道列表失败", (e as Error).message);
  } finally {
    loading.value = false;
  }
}

async function toggle(channel: Channel) {
  busyId.value = channel.id;
  try {
    await api(`/channels/${channel.id}/${channel.enabled ? "pause" : "resume"}`, { method: "POST" });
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
    description: "该通道的排程、API Token 与独立只读视图将被移除，但已归档到数据库的历史消息记录仍会保留。",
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
  <div class="mx-auto max-w-6xl space-y-5 px-4 py-6 lg:px-8">
    <!-- Page Header -->
    <div class="flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight text-ink">通道目录</h1>
        <p class="mt-1 text-xs text-ink-2">
          每个通道独立管理白名单会话、定时策略、只读 API 与 PostgreSQL 视图
        </p>
      </div>
      <div class="flex items-center gap-2">
        <button type="button" class="wa-btn" :disabled="loading" @click="load">
          <RefreshCw class="h-3.5 w-3.5" :class="loading ? 'animate-spin' : ''" />
          刷新
        </button>
        <RouterLink to="/channels/new" class="wa-btn-primary">
          <Plus class="h-3.5 w-3.5" />
          新建通道
        </RouterLink>
      </div>
    </div>

    <!-- Filter & Search Bar -->
    <div class="flex flex-wrap items-center gap-3">
      <div class="relative min-w-[220px] flex-1 sm:max-w-xs">
        <Search class="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-3" />
        <input
          v-model="query"
          class="wa-input-sm pl-8"
          placeholder="搜索通道名称、slug 或描述..."
        />
      </div>

      <div class="inline-flex rounded-lg border border-line bg-surface p-0.5 text-xs">
        <button
          v-for="tab in [
            { id: 'all', label: '全部', count: counts.all },
            { id: 'enabled', label: '启用中', count: counts.enabled },
            { id: 'paused', label: '已暂停', count: counts.paused },
            { id: 'attention', label: '需关注', count: counts.attention },
          ] as const"
          :key="tab.id"
          type="button"
          class="inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition-colors"
          :class="filter === tab.id ? 'bg-subtle text-ink' : 'text-ink-3 hover:text-ink-2'"
          @click="filter = tab.id"
        >
          <span>{{ tab.label }}</span>
          <span class="tabular font-mono text-[10px] opacity-70">{{ tab.count }}</span>
        </button>
      </div>
    </div>

    <!-- Channel Cards Grid -->
    <div v-if="loading && !channels.length" class="flex justify-center py-20">
      <span class="h-5 w-5 animate-spin rounded-full border-2 border-line-strong border-t-accent" />
    </div>

    <div v-else-if="!filtered.length" class="wa-panel">
      <EmptyState
        :icon="Radio"
        :title="channels.length ? '没有符合筛选条件的通道' : '还没有任何归档通道'"
        :description="
          channels.length
            ? '试试清空搜索词或切换上方状态标签。'
            : '新建通道后即可绑定白名单会话并配置自动抓取频率。'
        "
      >
        <template v-if="!channels.length" #action>
          <RouterLink to="/channels/new" class="wa-btn-primary">
            <Plus class="h-3.5 w-3.5" />
            新建通道
          </RouterLink>
        </template>
      </EmptyState>
    </div>

    <div v-else class="grid gap-4 lg:grid-cols-2">
      <article
        v-for="channel in filtered"
        :key="channel.id"
        class="wa-panel flex flex-col justify-between transition-colors hover:border-line-strong"
      >
        <div class="p-4">
          <div class="flex items-start justify-between gap-3">
            <div class="flex min-w-0 items-start gap-3">
              <div
                class="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border text-sm font-semibold"
                :class="
                  channel.enabled
                    ? 'border-accent/25 bg-accent/10 text-accent'
                    : 'border-line bg-subtle text-ink-3'
                "
              >
                {{ channel.name.slice(0, 1) }}
              </div>
              <div class="min-w-0">
                <div class="flex flex-wrap items-center gap-2">
                  <RouterLink
                    :to="`/channels/${channel.id}`"
                    class="truncate text-sm font-semibold text-ink transition-colors hover:text-accent"
                  >
                    {{ channel.name }}
                  </RouterLink>
                  <StatusPill
                    :tone="statusTone(visibleChannelStatus(channel))"
                    :label="statusLabel(visibleChannelStatus(channel))"
                    :pulse="visibleChannelStatus(channel) === 'running'"
                    size="xs"
                  />
                  <span
                    v-if="!channel.enabled"
                    class="rounded-full border border-line bg-subtle px-2 py-0.5 text-[10px] font-medium text-ink-3"
                  >
                    已暂停
                  </span>
                </div>
                <p class="mt-0.5 truncate text-xs text-ink-3">
                  {{ channel.description || `slug: ${channel.slug}` }}
                </p>
              </div>
            </div>

            <span
              class="tabular shrink-0 rounded-md bg-subtle px-2 py-0.5 font-mono text-[11px] font-medium text-ink-2"
            >
              每 {{ channel.interval_minutes }}m
            </span>
          </div>

          <!-- Access & Scope Pills -->
          <div class="mt-3.5 flex flex-wrap items-center gap-2 text-[11px] text-ink-2">
            <span class="inline-flex items-center gap-1 rounded-md border border-line bg-canvas px-2 py-0.5">
              <MessageSquareText class="h-3 w-3 text-ink-3" />
              <span class="tabular">{{ channel.source_count }} 个会话</span>
            </span>
            <span
              v-if="channel.share_main_port"
              class="inline-flex items-center gap-1 rounded-md border border-line bg-canvas px-2 py-0.5"
            >
              <Globe2 class="h-3 w-3 text-accent" />
              主端口共享
            </span>
            <span
              v-if="channel.api_port"
              class="inline-flex items-center gap-1 rounded-md border border-line bg-canvas px-2 py-0.5 font-mono"
            >
              <Server class="h-3 w-3 text-info" />
              :{{ channel.api_port }}
            </span>
            <span
              v-if="accessNeedsAttention(channel)"
              class="inline-flex items-center gap-1 rounded-md border border-warn/30 bg-warn/10 px-2 py-0.5 text-warn"
            >
              <AlertTriangle class="h-3 w-3" />
              接入待确认
            </span>
          </div>

          <!-- Schedule Readout -->
          <div class="mt-3.5 grid grid-cols-2 gap-3 rounded-lg border border-line bg-canvas/70 px-3 py-2.5 text-[11px]">
            <div>
              <div class="text-ink-3">上次运行</div>
              <div class="tabular mt-0.5 font-medium text-ink">{{ lastOf(channel).absolute }}</div>
              <div v-if="lastOf(channel).relative" class="mt-0.5 text-[10px] text-ink-3">
                {{ lastOf(channel).relative }} · 新增 {{ channel.last_inserted }}
              </div>
            </div>
            <div>
              <div class="text-ink-3">下次排程</div>
              <div class="tabular mt-0.5 font-medium text-ink">{{ nextOf(channel).absolute }}</div>
              <div v-if="nextOf(channel).label" class="mt-0.5">
                <span
                  class="inline-flex items-center gap-1 text-[10px] font-medium"
                  :class="nextOf(channel).status === 'due' ? 'text-warn' : 'text-ink-3'"
                >
                  <Clock class="h-2.5 w-2.5" />
                  {{ nextOf(channel).label }}
                </span>
              </div>
              <div v-else-if="nextOf(channel).relative" class="mt-0.5 text-[10px] text-ink-3">
                {{ nextOf(channel).relative }}
              </div>
            </div>
          </div>

          <div
            v-if="visibleChannelError(channel)"
            class="mt-3 truncate rounded-lg border border-danger/25 bg-danger/10 px-2.5 py-1.5 text-[11px] text-danger"
            :title="visibleChannelError(channel) || undefined"
          >
            {{ visibleChannelError(channel) }}
          </div>
        </div>

        <!-- Card Action Footer -->
        <div class="flex items-center justify-between gap-2 border-t border-line bg-subtle/40 px-4 py-2.5">
          <div class="flex items-center gap-1.5">
            <RouterLink :to="`/channels/${channel.id}`" class="wa-btn px-2.5 py-1">
              阅读归档
            </RouterLink>
            <RouterLink :to="`/channels/${channel.id}/edit`" class="wa-btn-ghost px-2 py-1">
              <Pencil class="h-3.5 w-3.5" />
              配置
            </RouterLink>
          </div>
          <div class="flex items-center gap-1">
            <button
              type="button"
              class="wa-btn-ghost px-2 py-1"
              :disabled="busyId === channel.id"
              @click="runNow(channel)"
            >
              <Play class="h-3.5 w-3.5" />
              立抓
            </button>
            <button
              type="button"
              class="wa-btn-ghost px-2 py-1"
              :disabled="busyId === channel.id"
              @click="toggle(channel)"
            >
              <Pause v-if="channel.enabled" class="h-3.5 w-3.5" />
              <Play v-else class="h-3.5 w-3.5" />
              {{ channel.enabled ? "暂停" : "启用" }}
            </button>
            <button
              type="button"
              class="wa-btn-ghost px-2 py-1 text-danger hover:bg-danger/10 hover:text-danger"
              title="删除通道"
              :disabled="busyId === channel.id"
              @click="remove(channel)"
            >
              <Trash2 class="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </article>
    </div>
  </div>
</template>
