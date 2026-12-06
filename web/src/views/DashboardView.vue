<script setup lang="ts">
import { onMounted, ref } from "vue";
import { RouterLink } from "vue-router";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Clock,
  MessageSquareText,
  Pause,
  Play,
  Plus,
  Radio,
  RefreshCw,
} from "lucide-vue-next";
import { api, statusLabel, statusTone } from "../api";
import type { Channel } from "../types";
import { scheduleLast, scheduleNext } from "../time";
import { useNow } from "../useNow";
import { useUi } from "../stores/ui";
import { useWorkspace } from "../stores/workspace";
import StatusPill from "../components/ui/StatusPill.vue";
import EmptyState from "../components/ui/EmptyState.vue";

const ui = useUi();
const workspace = useWorkspace();
const now = useNow();

const stats = ref({
  channels: 0,
  enabled_channels: 0,
  messages: 0,
  running_runs: 0,
  recent_failures: 0,
});
const channels = ref<Channel[]>([]);
const loading = ref(true);
const busyId = ref<number | null>(null);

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

async function load() {
  loading.value = true;
  try {
    const [dashboard, list] = await Promise.all([
      api<typeof stats.value>("/dashboard"),
      api<Channel[]>("/channels"),
    ]);
    stats.value = dashboard;
    channels.value = list;
    workspace.channels = list;
    workspace.runningRuns = dashboard.running_runs;
    workspace.loaded = true;
  } catch (e) {
    ui.error("加载总览失败", (e as Error).message);
  } finally {
    loading.value = false;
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
    await api(`/channels/${channel.id}/${channel.enabled ? "pause" : "resume"}`, { method: "POST" });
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
  <div class="mx-auto max-w-6xl space-y-6 px-4 py-6 lg:px-8">
    <!-- Page Header -->
    <div class="flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight text-ink">归档总览</h1>
        <p class="mt-1 text-xs text-ink-2">
          监控各通道定时采集进度、消息增量与近期运行健康度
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

    <!-- KPI Strip -->
    <section class="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      <div class="wa-panel flex flex-col justify-between p-4">
        <div class="flex items-center justify-between text-xs text-ink-2">
          <span>启用通道</span>
          <Radio class="h-4 w-4 text-accent" />
        </div>
        <div class="mt-3 flex items-baseline gap-1.5">
          <span class="tabular text-2xl font-semibold tracking-tight text-ink">{{ stats.enabled_channels }}</span>
          <span class="tabular text-xs text-ink-3">/ {{ stats.channels }} 全部</span>
        </div>
      </div>

      <div class="wa-panel flex flex-col justify-between p-4">
        <div class="flex items-center justify-between text-xs text-ink-2">
          <span>已归档消息</span>
          <MessageSquareText class="h-4 w-4 text-info" />
        </div>
        <div class="mt-3 flex items-baseline gap-1.5">
          <span class="tabular text-2xl font-semibold tracking-tight text-ink">
            {{ stats.messages.toLocaleString() }}
          </span>
          <span class="text-xs text-ink-3">条记录</span>
        </div>
      </div>

      <div class="wa-panel flex flex-col justify-between p-4">
        <div class="flex items-center justify-between text-xs text-ink-2">
          <span>正在执行</span>
          <Activity class="h-4 w-4 text-ok" />
        </div>
        <div class="mt-3 flex items-baseline gap-2">
          <span class="tabular text-2xl font-semibold tracking-tight text-ink">{{ stats.running_runs }}</span>
          <StatusPill
            v-if="stats.running_runs > 0"
            tone="info"
            label="采集中"
            pulse
            size="xs"
          />
          <span v-else class="text-xs text-ink-3">当前空闲</span>
        </div>
      </div>

      <div class="wa-panel flex flex-col justify-between p-4">
        <div class="flex items-center justify-between text-xs text-ink-2">
          <span>异常 / 部分成功</span>
          <AlertTriangle
            class="h-4 w-4"
            :class="stats.recent_failures > 0 ? 'text-warn' : 'text-ink-3'"
          />
        </div>
        <div class="mt-3 flex items-baseline justify-between">
          <span
            class="tabular text-2xl font-semibold tracking-tight"
            :class="stats.recent_failures > 0 ? 'text-warn' : 'text-ink'"
          >
            {{ stats.recent_failures }}
          </span>
          <RouterLink
            to="/runs"
            class="text-[11px] font-medium text-accent hover:underline"
          >
            排查日志
          </RouterLink>
        </div>
      </div>
    </section>

    <!-- Channel Health Matrix -->
    <section class="wa-panel overflow-hidden">
      <div class="flex items-center justify-between border-b border-line px-5 py-3.5">
        <div class="flex items-center gap-2">
          <h2 class="text-sm font-semibold text-ink">通道运行态势</h2>
          <span class="rounded-full bg-subtle px-2 py-0.5 font-mono text-[11px] text-ink-2">
            {{ channels.length }}
          </span>
        </div>
        <RouterLink to="/channels" class="wa-btn-ghost text-xs">
          全部通道
          <ArrowRight class="h-3.5 w-3.5" />
        </RouterLink>
      </div>

      <div v-if="loading && !channels.length" class="flex justify-center py-16">
        <span class="h-5 w-5 animate-spin rounded-full border-2 border-line-strong border-t-accent" />
      </div>

      <EmptyState
        v-else-if="!channels.length"
        :icon="Radio"
        title="尚未建立抓取通道"
        description="创建一个通道并选择需要归档的私聊或群聊白名单，即可开始定时采集与阅读。"
      >
        <template #action>
          <RouterLink to="/channels/new" class="wa-btn-primary">
            <Plus class="h-3.5 w-3.5" />
            创建首个通道
          </RouterLink>
        </template>
      </EmptyState>

      <div v-else class="overflow-x-auto">
        <table class="w-full border-collapse text-left text-xs">
          <thead>
            <tr class="border-b border-line bg-subtle/50 text-[11px] font-medium text-ink-3">
              <th class="px-5 py-2.5">通道</th>
              <th class="px-4 py-2.5">最近结果</th>
              <th class="px-4 py-2.5">上次运行</th>
              <th class="px-4 py-2.5">下次排程</th>
              <th class="px-4 py-2.5 text-right">最近新增</th>
              <th class="px-5 py-2.5 text-right">快捷操作</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-line">
            <tr
              v-for="channel in channels"
              :key="channel.id"
              class="group transition-colors hover:bg-subtle/40"
            >
              <td class="px-5 py-3.5">
                <RouterLink :to="`/channels/${channel.id}`" class="flex items-center gap-3">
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
                      <span class="truncate font-medium text-ink group-hover:text-accent">
                        {{ channel.name }}
                      </span>
                      <span
                        v-if="!channel.enabled"
                        class="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink-3"
                      >
                        已暂停
                      </span>
                    </div>
                    <div class="mt-0.5 flex items-center gap-2 text-[11px] text-ink-3">
                      <span class="tabular">{{ channel.source_count }} 个会话</span>
                      <span>·</span>
                      <span>{{ channel.api_port ? `端口 ${channel.api_port}` : "共享主端口" }}</span>
                    </div>
                  </div>
                </RouterLink>
              </td>

              <td class="px-4 py-3.5">
                <StatusPill
                  :tone="statusTone(channel.last_status)"
                  :label="statusLabel(channel.last_status)"
                  :pulse="channel.last_status === 'running'"
                />
              </td>

              <td class="px-4 py-3.5">
                <div class="tabular text-ink">{{ lastOf(channel).absolute }}</div>
                <div v-if="lastOf(channel).relative" class="mt-0.5 text-[11px] text-ink-3">
                  {{ lastOf(channel).relative }}
                </div>
              </td>

              <td class="px-4 py-3.5">
                <div class="tabular text-ink">{{ nextOf(channel).absolute }}</div>
                <div v-if="nextOf(channel).label" class="mt-0.5">
                  <span
                    class="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-medium"
                    :class="
                      nextOf(channel).status === 'due'
                        ? 'bg-warn/10 text-warn'
                        : 'bg-subtle text-ink-3'
                    "
                  >
                    <Clock class="h-2.5 w-2.5" />
                    {{ nextOf(channel).label }}
                  </span>
                </div>
                <div v-else-if="nextOf(channel).relative" class="mt-0.5 text-[11px] text-ink-3">
                  {{ nextOf(channel).relative }}
                </div>
              </td>

              <td class="px-4 py-3.5 text-right">
                <span
                  class="tabular font-mono text-xs font-medium"
                  :class="channel.last_inserted > 0 ? 'text-accent' : 'text-ink-3'"
                >
                  {{ channel.last_inserted > 0 ? `+${channel.last_inserted.toLocaleString()}` : "0" }}
                </span>
              </td>

              <td class="px-5 py-3.5 text-right">
                <div class="inline-flex items-center gap-1">
                  <button
                    type="button"
                    class="wa-btn-ghost px-2 py-1"
                    title="立即触发抓取"
                    :disabled="busyId === channel.id"
                    @click="triggerRun(channel)"
                  >
                    <Play class="h-3.5 w-3.5" />
                    立抓
                  </button>
                  <button
                    type="button"
                    class="wa-btn-ghost px-2 py-1"
                    :title="channel.enabled ? '暂停排程' : '启用排程'"
                    :disabled="busyId === channel.id"
                    @click="toggleChannel(channel)"
                  >
                    <Pause v-if="channel.enabled" class="h-3.5 w-3.5" />
                    <Play v-else class="h-3.5 w-3.5" />
                  </button>
                  <RouterLink :to="`/channels/${channel.id}`" class="wa-btn px-2.5 py-1">
                    打开
                  </RouterLink>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>
