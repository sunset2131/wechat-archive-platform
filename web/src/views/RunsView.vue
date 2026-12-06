<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { ListChecks, RefreshCw } from "lucide-vue-next";
import { api, relativeTime, statusClass, statusLabel } from "../api";
import type { Channel, Run, RunLog } from "../types";

const runs = ref<Run[]>([]);
const channels = ref<Channel[]>([]);
const loading = ref(true);
const error = ref("");
const channelFilter = ref("");
const statusFilter = ref("");
const activeRun = ref<Run | null>(null);
const logs = ref<RunLog[]>([]);
const logsLoading = ref(false);
let logToken = 0;

const filtered = computed(() => runs.value.filter((run) => {
  if (channelFilter.value && run.channel_id !== Number(channelFilter.value)) return false;
  if (statusFilter.value && run.status !== statusFilter.value) return false;
  return true;
}));

function channelName(id: number) {
  return channels.value.find((item) => item.id === id)?.name || `#${id}`;
}

async function load() {
  loading.value = true;
  try {
    const params = new URLSearchParams({ limit: "100" });
    if (channelFilter.value) params.set("channel_id", channelFilter.value);
    if (statusFilter.value) params.set("status", statusFilter.value);
    [runs.value, channels.value] = await Promise.all([
      api<Run[]>(`/runs?${params}`),
      api<Channel[]>("/channels"),
    ]);
  } catch (e) { error.value = (e as Error).message; }
  finally { loading.value = false; }
}

async function openLogs(run: Run) {
  const token = ++logToken;
  activeRun.value = run;
  logs.value = [];
  logsLoading.value = true;
  try {
    const result = await api<RunLog[]>(`/runs/${run.id}/logs`);
    if (token !== logToken) return;
    logs.value = result;
  } catch (e) {
    if (token === logToken) error.value = (e as Error).message;
  } finally {
    if (token === logToken) logsLoading.value = false;
  }
}

function closeLogs() {
  logToken += 1;
  activeRun.value = null;
  logs.value = [];
  logsLoading.value = false;
}

watch([channelFilter, statusFilter], load);
onMounted(load);
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-end justify-between gap-3">
      <div><h2 class="text-lg font-semibold">运行记录</h2><p class="mt-1 text-sm text-base-content/55">查看每次抓取的状态、数量和错误</p></div>
      <button class="btn btn-ghost btn-sm" @click="load"><RefreshCw class="h-4 w-4" />刷新</button>
    </div>
    <div v-if="error" class="alert alert-error py-2 text-sm">{{ error }}</div>
    <div class="card border border-base-300 bg-base-100">
      <div class="card-body gap-4">
        <div class="flex flex-wrap gap-2">
          <select v-model="channelFilter" class="select select-bordered select-sm">
            <option value="">全部通道</option>
            <option v-for="channel in channels" :key="channel.id" :value="String(channel.id)">{{ channel.name }}</option>
          </select>
          <select v-model="statusFilter" class="select select-bordered select-sm">
            <option value="">全部状态</option>
            <option value="success">成功</option><option value="partial">部分成功</option><option value="failed">失败</option><option value="running">运行中</option>
          </select>
        </div>
        <div v-if="loading" class="flex justify-center py-16"><span class="loading loading-spinner text-primary" /></div>
        <div v-else-if="!filtered.length" class="py-16 text-center text-sm text-base-content/45"><ListChecks class="mx-auto mb-3 h-8 w-8 opacity-30" />没有运行记录</div>
        <div v-else class="overflow-x-auto">
          <table class="table">
            <thead><tr><th>#</th><th>通道</th><th>触发</th><th>状态</th><th>开始</th><th>扫描 / 新增</th><th>耗时</th><th></th></tr></thead>
            <tbody>
              <tr v-for="run in filtered" :key="run.id">
                <td class="text-xs text-base-content/40">{{ run.id }}</td>
                <td class="font-medium">{{ channelName(run.channel_id) }}</td>
                <td>{{ run.trigger_type === "manual" ? "手动" : "定时" }}</td>
                <td><span class="badge badge-sm" :class="statusClass(run.status)">{{ statusLabel(run.status) }}</span></td>
                <td class="text-sm text-base-content/55">{{ relativeTime(run.started_at) }}</td>
                <td class="text-sm">{{ run.messages_seen }} / <span class="text-primary">{{ run.messages_inserted }}</span></td>
                <td class="text-sm">{{ run.duration_ms ? `${(run.duration_ms / 1000).toFixed(1)}s` : "—" }}</td>
                <td class="text-right"><button class="btn btn-ghost btn-xs" @click="openLogs(run)">日志</button></td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <dialog class="modal" :class="{ 'modal-open': activeRun }">
      <div class="modal-box max-w-2xl">
        <h3 class="text-lg font-semibold">运行 #{{ activeRun?.id }} 日志</h3>
        <div class="mt-2 text-sm text-base-content/60">{{ channelName(activeRun?.channel_id || 0) }} · {{ statusLabel(activeRun?.status) }} · {{ activeRun?.error || "无错误" }}</div>
        <div v-if="logsLoading" class="flex justify-center py-10"><span class="loading loading-spinner" /></div>
        <div v-else class="mt-4 max-h-80 overflow-y-auto rounded-xl bg-base-200 p-3 font-mono text-xs scroll-thin">
          <div v-for="log in logs" :key="log.id" class="flex gap-2 border-b border-base-300/60 py-1.5 last:border-0">
            <span class="shrink-0 text-base-content/35">{{ new Date(log.ts).toLocaleTimeString("zh-CN", { hour12: false }) }}</span>
            <span class="shrink-0" :class="log.level === 'ERROR' ? 'text-error' : log.level === 'WARNING' ? 'text-warning' : 'text-info'">{{ log.level }}</span>
            <span class="break-all">{{ log.message }}</span>
          </div>
          <div v-if="!logs.length" class="py-6 text-center text-base-content/40">暂无日志</div>
        </div>
        <div class="modal-action"><button class="btn btn-sm" @click="closeLogs">关闭</button></div>
      </div>
    </dialog>
  </div>
</template>
