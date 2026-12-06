<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { RouterLink } from "vue-router";
import { Pause, Play, Plus, RefreshCw, Search, Trash2 } from "lucide-vue-next";
import { api, relativeTime, statusClass, statusLabel } from "../api";
import type { Channel } from "../types";

const channels = ref<Channel[]>([]);
const loading = ref(true);
const error = ref("");
const query = ref("");
const filter = ref("all");

const filtered = computed(() =>
  channels.value.filter((item) => {
    if (filter.value === "enabled" && !item.enabled) return false;
    if (filter.value === "disabled" && item.enabled) return false;
    if (query.value && !`${item.name} ${item.slug}`.toLowerCase().includes(query.value.toLowerCase())) return false;
    return true;
  })
);

async function load() {
  loading.value = true;
  error.value = "";
  try { channels.value = await api<Channel[]>("/channels"); }
  catch (e) { error.value = (e as Error).message; }
  finally { loading.value = false; }
}

async function toggle(channel: Channel) {
  try {
    await api(`/channels/${channel.id}/${channel.enabled ? "pause" : "resume"}`, { method: "POST" });
    await load();
  } catch (e) { error.value = (e as Error).message; }
}

async function runNow(channel: Channel) {
  try {
    await api(`/channels/${channel.id}/run`, { method: "POST" });
    await load();
  } catch (e) { error.value = (e as Error).message; }
}

async function remove(channel: Channel) {
  if (!confirm(`删除通道「${channel.name}」？已归档消息会保留。`)) return;
  try {
    await api(`/channels/${channel.id}`, { method: "DELETE" });
    await load();
  } catch (e) { error.value = (e as Error).message; }
}

onMounted(load);
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-center gap-3">
      <div>
        <h2 class="text-lg font-semibold">通道</h2>
        <p class="mt-1 text-sm text-base-content/55">每个通道独立配置白名单、频率和读取端口</p>
      </div>
      <div class="flex-1" />
      <RouterLink to="/channels/new" class="btn btn-primary btn-sm"><Plus class="h-4 w-4" />新建通道</RouterLink>
    </div>

    <div v-if="error" class="alert alert-error py-2 text-sm">{{ error }}</div>

    <div class="card border border-base-300 bg-base-100">
      <div class="card-body gap-4">
        <div class="flex flex-wrap items-center gap-2">
          <label class="input input-bordered input-sm flex min-w-56 items-center gap-2">
            <Search class="h-4 w-4 opacity-40" />
            <input v-model="query" class="grow" placeholder="搜索名称或 slug" />
          </label>
          <div class="join">
            <button class="btn btn-sm join-item" :class="filter === 'all' ? 'btn-active' : ''" @click="filter = 'all'">全部</button>
            <button class="btn btn-sm join-item" :class="filter === 'enabled' ? 'btn-active' : ''" @click="filter = 'enabled'">启用</button>
            <button class="btn btn-sm join-item" :class="filter === 'disabled' ? 'btn-active' : ''" @click="filter = 'disabled'">暂停</button>
          </div>
          <div class="flex-1" />
          <button class="btn btn-ghost btn-sm" @click="load"><RefreshCw class="h-4 w-4" />刷新</button>
        </div>

        <div v-if="loading" class="flex justify-center py-16"><span class="loading loading-spinner text-primary" /></div>
        <div v-else-if="!filtered.length" class="rounded-xl border border-dashed border-base-300 py-16 text-center text-sm text-base-content/50">没有匹配的通道</div>
        <div v-else class="grid gap-3 xl:grid-cols-2">
          <div v-for="channel in filtered" :key="channel.id" class="rounded-2xl border border-base-300 p-4 transition hover:border-primary/30 hover:shadow-sm">
            <div class="flex items-start gap-3">
              <div class="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl" :class="channel.enabled ? 'bg-primary/10 text-primary' : 'bg-base-200 text-base-content/40'">
                <span class="text-sm font-semibold">{{ channel.name.slice(0, 1) }}</span>
              </div>
              <div class="min-w-0 flex-1">
                <div class="flex items-center gap-2">
                  <RouterLink :to="`/channels/${channel.id}`" class="truncate font-medium hover:text-primary">{{ channel.name }}</RouterLink>
                  <span class="badge badge-sm" :class="statusClass(channel.last_status)">{{ statusLabel(channel.last_status) }}</span>
                  <span v-if="!channel.enabled" class="badge badge-ghost badge-sm">已暂停</span>
                </div>
                <div class="mt-1 text-xs text-base-content/45">{{ channel.source_count }} 个会话 · 每 {{ channel.interval_minutes }} 分钟 · 端口 {{ channel.api_port || "共享主端口" }}</div>
                <div class="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-base-content/55">
                  <span>上次：{{ relativeTime(channel.last_run_at) }}</span>
                  <span>下次：{{ relativeTime(channel.next_run_at) }}</span>
                  <span>最近新增：{{ channel.last_inserted }}</span>
                </div>
                <div v-if="channel.last_error" class="mt-2 line-clamp-1 text-xs text-error/80">{{ channel.last_error }}</div>
              </div>
            </div>
            <div class="mt-3 flex items-center gap-1 border-t border-base-200 pt-3">
              <RouterLink :to="`/channels/${channel.id}`" class="btn btn-ghost btn-xs">查看消息</RouterLink>
              <RouterLink :to="`/channels/${channel.id}/edit`" class="btn btn-ghost btn-xs">编辑</RouterLink>
              <div class="flex-1" />
              <button class="btn btn-ghost btn-xs" @click="runNow(channel)"><Play class="h-3.5 w-3.5" />立抓</button>
              <button class="btn btn-ghost btn-xs" @click="toggle(channel)">
                <Pause v-if="channel.enabled" class="h-3.5 w-3.5" /><Play v-else class="h-3.5 w-3.5" />
                {{ channel.enabled ? "暂停" : "启用" }}
              </button>
              <button class="btn btn-ghost btn-xs text-error" @click="remove(channel)"><Trash2 class="h-3.5 w-3.5" /></button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
