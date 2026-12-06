<script setup lang="ts">
import { onMounted, ref } from "vue";
import { RouterLink } from "vue-router";
import { ArrowUpRight, Database, MessageSquare, Radio, TriangleAlert } from "lucide-vue-next";
import { api, relativeTime, statusClass, statusLabel } from "../api";
import type { Channel } from "../types";

const stats = ref({ channels: 0, enabled_channels: 0, messages: 0, running_runs: 0, recent_failures: 0 });
const channels = ref<Channel[]>([]);
const loading = ref(true);

async function load() {
  loading.value = true;
  try {
    const [dashboard, list] = await Promise.all([
      api<typeof stats.value>("/dashboard"),
      api<Channel[]>("/channels"),
    ]);
    stats.value = dashboard;
    channels.value = list;
  } finally {
    loading.value = false;
  }
}

onMounted(load);
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-wrap items-end justify-between gap-3">
      <div>
        <h2 class="text-lg font-semibold">概览</h2>
        <p class="mt-1 text-sm text-base-content/55">查看通道状态和最近归档情况</p>
      </div>
      <RouterLink to="/channels/new" class="btn btn-primary btn-sm">新建通道</RouterLink>
    </div>

    <div class="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <div class="card border border-base-300 bg-base-100">
        <div class="card-body flex-row items-center gap-4 py-5">
          <div class="flex h-11 w-11 items-center justify-center rounded-xl bg-primary/10 text-primary"><Radio class="h-5 w-5" /></div>
          <div><div class="text-2xl font-semibold">{{ stats.enabled_channels }}<span class="text-sm text-base-content/40"> / {{ stats.channels }}</span></div><div class="text-xs text-base-content/50">启用通道 / 全部</div></div>
        </div>
      </div>
      <div class="card border border-base-300 bg-base-100">
        <div class="card-body flex-row items-center gap-4 py-5">
          <div class="flex h-11 w-11 items-center justify-center rounded-xl bg-info/10 text-info"><MessageSquare class="h-5 w-5" /></div>
          <div><div class="text-2xl font-semibold">{{ stats.messages.toLocaleString() }}</div><div class="text-xs text-base-content/50">已归档消息</div></div>
        </div>
      </div>
      <div class="card border border-base-300 bg-base-100">
        <div class="card-body flex-row items-center gap-4 py-5">
          <div class="flex h-11 w-11 items-center justify-center rounded-xl bg-warning/10 text-warning"><Database class="h-5 w-5" /></div>
          <div><div class="text-2xl font-semibold">{{ stats.running_runs }}</div><div class="text-xs text-base-content/50">正在运行</div></div>
        </div>
      </div>
      <div class="card border border-base-300 bg-base-100">
        <div class="card-body flex-row items-center gap-4 py-5">
          <div class="flex h-11 w-11 items-center justify-center rounded-xl bg-error/10 text-error"><TriangleAlert class="h-5 w-5" /></div>
          <div><div class="text-2xl font-semibold">{{ stats.recent_failures }}</div><div class="text-xs text-base-content/50">失败 / 部分成功</div></div>
        </div>
      </div>
    </div>

    <div class="card border border-base-300 bg-base-100">
      <div class="card-body p-0">
        <div class="flex items-center justify-between px-5 py-4">
          <h3 class="font-medium">通道状态</h3>
          <RouterLink to="/channels" class="btn btn-ghost btn-xs">全部 <ArrowUpRight class="h-3.5 w-3.5" /></RouterLink>
        </div>
        <div v-if="loading" class="flex justify-center py-12"><span class="loading loading-spinner text-primary" /></div>
        <div v-else-if="!channels.length" class="px-5 pb-10 pt-2 text-center text-sm text-base-content/50">还没有通道，先创建一个抓取通道</div>
        <div v-else class="overflow-x-auto">
          <table class="table">
            <thead><tr><th>通道</th><th>状态</th><th>上次运行</th><th>下次运行</th><th>最近新增</th><th></th></tr></thead>
            <tbody>
              <tr v-for="channel in channels" :key="channel.id" class="hover">
                <td><div class="font-medium">{{ channel.name }}</div><div class="text-xs text-base-content/40">{{ channel.source_count }} 个会话 · 端口 {{ channel.api_port || "共享" }}</div></td>
                <td><span class="badge badge-sm" :class="statusClass(channel.last_status)">{{ statusLabel(channel.last_status) }}</span></td>
                <td class="text-sm text-base-content/60">{{ relativeTime(channel.last_run_at) }}</td>
                <td class="text-sm text-base-content/60">{{ relativeTime(channel.next_run_at) }}</td>
                <td class="text-sm">{{ channel.last_inserted }}</td>
                <td class="text-right"><RouterLink :to="`/channels/${channel.id}`" class="btn btn-ghost btn-xs">查看</RouterLink></td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>
