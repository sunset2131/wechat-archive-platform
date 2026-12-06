<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { RouterLink, useRoute } from "vue-router";
import { Pause, Play, RefreshCw } from "lucide-vue-next";
import { api, relativeTime, statusClass, statusLabel } from "../api";
import type { Channel, Conversation, Run } from "../types";
import ChatPanel from "../components/ChatPanel.vue";

const route = useRoute();
const channelId = computed(() => Number(route.params.id));
const channel = ref<Channel | null>(null);
const sources = ref<Array<Conversation & { conversation_id: number; archived_count: number }>>([]);
const runs = ref<Run[]>([]);
const selected = ref<Conversation | null>(null);
const tab = ref<"chats" | "runs">("chats");
const loading = ref(true);
const error = ref("");
const rotating = ref(false);
let detailToken = 0;

const selectedConversation = computed(() => selected.value);

async function load() {
  const token = ++detailToken;
  const id = channelId.value;
  loading.value = true;
  error.value = "";
  try {
    const [detail, sourceList, runList] = await Promise.all([
      api<Channel>(`/channels/${id}`),
      api<Array<Conversation & { conversation_id: number; archived_count: number }>>(`/channels/${id}/sources`),
      api<Run[]>(`/channels/${id}/runs?limit=50`),
    ]);
    if (token !== detailToken || channelId.value !== id) return;
    channel.value = detail;
    sources.value = sourceList;
    runs.value = runList;
    if (!selected.value && sourceList.length) selected.value = sourceList[0];
  } catch (e) {
    if (token === detailToken && channelId.value === id) error.value = (e as Error).message;
  } finally {
    if (token === detailToken) loading.value = false;
  }
}

async function toggle() {
  if (!channel.value) return;
  await api(`/channels/${channel.value.id}/${channel.value.enabled ? "pause" : "resume"}`, { method: "POST" });
  await load();
}

async function rotateToken() {
  if (!channel.value) return;
  const token = await api<{ api_token: string }>(
    `/channels/${channel.value.id}/rotate-token`, { method: "POST" }
  );
  await navigator.clipboard.writeText(token.api_token);
  prompt("新的通道 API Token（已复制，只显示一次）：", token.api_token);
}

async function rotateDb() {
  if (!channel.value) return;
  const result = await api<{ db_role: string; db_password: string }>(
    `/channels/${channel.value.id}/rotate-db-password`, { method: "POST" }
  );
  await navigator.clipboard.writeText(`${result.db_role} / ${result.db_password}`);
  prompt("新的数据库只读账号（已复制，只显示一次）：", `${result.db_role} / ${result.db_password}`);
}

async function runNow() {
  if (!channel.value) return;
  try { await api(`/channels/${channel.value.id}/run`, { method: "POST" }); await load(); }
  catch (e) { error.value = (e as Error).message; }
}

watch(channelId, () => {
  detailToken += 1;
  channel.value = null;
  sources.value = [];
  runs.value = [];
  selected.value = null;
  error.value = "";
  load();
});
onMounted(load);
</script>

<template>
  <div class="space-y-5">
    <div v-if="error" class="alert alert-error py-2 text-sm">{{ error }}</div>
    <div v-if="loading" class="flex justify-center py-24"><span class="loading loading-spinner text-primary" /></div>
    <template v-else-if="channel">
      <div class="flex flex-wrap items-start justify-between gap-4">
        <div class="flex items-start gap-3">
          <div class="flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/10 text-lg font-semibold text-primary">{{ channel.name.slice(0, 1) }}</div>
          <div>
            <div class="flex flex-wrap items-center gap-2">
              <h2 class="text-lg font-semibold">{{ channel.name }}</h2>
              <span class="badge badge-sm" :class="statusClass(channel.last_status)">{{ statusLabel(channel.last_status) }}</span>
              <span v-if="!channel.enabled" class="badge badge-ghost badge-sm">已暂停</span>
            </div>
            <div class="mt-1 text-sm text-base-content/50">{{ channel.description || "未填写描述" }}</div>
            <div class="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-base-content/50">
              <span>上次：{{ relativeTime(channel.last_run_at) }}</span>
              <span>下次：{{ relativeTime(channel.next_run_at) }}</span>
              <span>端口：{{ channel.api_port || "共享主端口" }}</span>
              <span>白名单：{{ channel.source_count }} 个会话</span>
            </div>
          </div>
        </div>
        <div class="flex flex-wrap gap-2">
          <button class="btn btn-sm" @click="runNow"><Play class="h-4 w-4" />立即抓取</button>
          <button class="btn btn-sm" @click="toggle">
            <Pause v-if="channel.enabled" class="h-4 w-4" /><Play v-else class="h-4 w-4" />
            {{ channel.enabled ? "暂停" : "启用" }}
          </button>
          <RouterLink :to="`/channels/${channel.id}/edit`" class="btn btn-primary btn-sm">编辑</RouterLink>
          <button class="btn btn-ghost btn-sm" :disabled="rotating" @click="rotateToken">轮换 API Token</button>
          <button class="btn btn-ghost btn-sm" :disabled="rotating" @click="rotateDb">轮换 PG 密码</button>
        </div>
      </div>

      <div v-if="channel.last_error" class="alert alert-warning py-2 text-sm"><span class="line-clamp-2">{{ channel.last_error }}</span></div>

      <div role="tablist" class="tabs tabs-boxed w-fit">
        <button role="tab" class="tab" :class="tab === 'chats' ? 'tab-active' : ''" @click="tab = 'chats'">会话</button>
        <button role="tab" class="tab" :class="tab === 'runs' ? 'tab-active' : ''" @click="tab = 'runs'">运行记录</button>
      </div>

      <div v-if="tab === 'chats'" class="grid gap-4 lg:grid-cols-[280px_minmax(0,1fr)]">
        <div class="card h-fit border border-base-300 bg-base-100">
          <div class="card-body gap-0 p-2">
            <button
              v-for="item in sources"
              :key="item.conversation_id"
              class="flex items-center gap-3 rounded-xl px-3 py-2.5 text-left transition"
              :class="selected?.id === item.id ? 'bg-primary/10' : 'hover:bg-base-200'"
              @click="selected = item"
            >
              <div class="flex h-9 w-9 items-center justify-center rounded-lg bg-base-200 text-xs font-semibold">{{ (item.display_name || "?").slice(0, 1) }}</div>
              <div class="min-w-0 flex-1">
                <div class="truncate text-sm font-medium">{{ item.display_name }}</div>
                <div class="truncate text-[11px] text-base-content/40">{{ item.is_group ? "群聊" : "私聊" }} · {{ item.archived_count }} 条</div>
              </div>
            </button>
            <div v-if="!sources.length" class="py-12 text-center text-sm text-base-content/45">白名单为空</div>
          </div>
        </div>
        <ChatPanel :channel-id="channel.id" :conversation="selectedConversation" />
      </div>

      <div v-else class="card border border-base-300 bg-base-100">
        <div class="card-body p-0">
          <div class="flex items-center justify-between px-4 py-3"><h3 class="text-sm font-semibold">最近运行</h3><button class="btn btn-ghost btn-xs" @click="load"><RefreshCw class="h-3.5 w-3.5" />刷新</button></div>
          <div class="overflow-x-auto">
            <table class="table table-sm">
              <thead><tr><th>#</th><th>触发</th><th>状态</th><th>开始</th><th>耗时</th><th>扫描</th><th>新增</th><th>错误</th></tr></thead>
              <tbody>
                <tr v-for="run in runs" :key="run.id">
                  <td>{{ run.id }}</td><td>{{ run.trigger_type === "manual" ? "手动" : "定时" }}</td>
                  <td><span class="badge badge-sm" :class="statusClass(run.status)">{{ statusLabel(run.status) }}</span></td>
                  <td class="text-xs text-base-content/50">{{ relativeTime(run.started_at) }}</td>
                  <td>{{ run.duration_ms ? `${(run.duration_ms / 1000).toFixed(1)}s` : "—" }}</td>
                  <td>{{ run.messages_seen }}</td><td>{{ run.messages_inserted }}</td>
                  <td class="max-w-48 truncate text-xs text-error/70">{{ run.error || "—" }}</td>
                </tr>
              </tbody>
            </table>
            <div v-if="!runs.length" class="py-12 text-center text-sm text-base-content/45">还没有运行记录</div>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>
