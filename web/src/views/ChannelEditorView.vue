<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { Check, Copy, Search } from "lucide-vue-next";
import { api } from "../api";
import type { Account, Channel, Conversation } from "../types";

const route = useRoute();
const router = useRouter();
const channelId = computed(() => (route.params.id ? Number(route.params.id) : null));
const accounts = ref<Account[]>([]);
const conversations = ref<Conversation[]>([]);
const selected = ref<Set<number>>(new Set());
const selectedItems = ref(new Map<number, Conversation>());
const query = ref("");
const kind = ref("all");
const loading = ref(true);
const loaded = ref(false);
const listLoading = ref(false);
const listError = ref("");
const hasMore = ref(false);
let searchTimer: number | undefined;
let conversationToken = 0;
let offset = 0;
const pageSize = 200;
const saving = ref(false);
const syncing = ref(false);
const error = ref("");
const created = ref<Channel | null>(null);

const form = reactive({
  name: "",
  account_id: 0,
  description: "",
  interval_minutes: 15,
  window_start: "",
  window_end: "",
  weekdays: [1, 2, 3, 4, 5, 6, 7] as number[],
  timezone: "Asia/Shanghai",
  enabled: false,
  share_main_port: false,
  conversation_ids: [] as number[],
});

const weekdayLabels = ["一", "二", "三", "四", "五", "六", "日"];

const filtered = computed(() => conversations.value);

function remember(item: Conversation) {
  const map = new Map(selectedItems.value);
  map.set(item.id, item);
  selectedItems.value = map;
}

function forget(id: number) {
  const map = new Map(selectedItems.value);
  map.delete(id);
  selectedItems.value = map;
}

function toggleConversation(id: number) {
  const item = conversations.value.find((entry) => entry.id === id);
  const next = new Set(selected.value);
  if (next.has(id)) { next.delete(id); forget(id); }
  else { next.add(id); if (item) remember(item); }
  selected.value = next;
}

function toggleAll() {
  if (listLoading.value || listError.value) return;
  const items = filtered.value;
  const allSelected = items.length > 0 && items.every((item) => selected.value.has(item.id));
  const next = new Set(selected.value);
  items.forEach((item) => {
    if (allSelected) { next.delete(item.id); forget(item.id); }
    else { next.add(item.id); remember(item); }
  });
  selected.value = next;
}

function toggleWeekday(day: number) {
  form.weekdays = form.weekdays.includes(day)
    ? form.weekdays.filter((item) => item !== day)
    : [...form.weekdays, day].sort();
}

async function loadConversations(reset = true) {
  const token = ++conversationToken;
  const accountId = form.account_id;
  const params = new URLSearchParams({ limit: String(pageSize) });
  if (accountId) params.set("account_id", String(accountId));
  if (query.value.trim()) params.set("q", query.value.trim());
  if (kind.value !== "all") params.set("kind", kind.value);
  params.set("offset", String(reset ? 0 : offset));
  listLoading.value = true;
  listError.value = "";
  try {
    const list = await api<Conversation[]>(`/conversations?${params}`);
    if (token !== conversationToken || form.account_id !== accountId) return;
    loaded.value = true;
    const map = new Map<number, Conversation>();
    if (!reset) conversations.value.forEach((item) => map.set(item.id, item));
    selectedItems.value.forEach((item, id) => map.set(id, item));
    list.forEach((item) => map.set(item.id, item));
    conversations.value = Array.from(map.values());
    hasMore.value = list.length >= pageSize;
    if (reset) offset = list.length;
    else offset += list.length;
  } catch (e) {
    if (token === conversationToken && form.account_id === accountId) {
      listError.value = (e as Error).message;
      loaded.value = false;
    }
  } finally {
    if (token === conversationToken) listLoading.value = false;
  }
}

async function load() {
  loading.value = true;
  loaded.value = false;
  error.value = "";
  try {
    const accountList = await api<Account[]>("/accounts");
    accounts.value = accountList;
    if (!form.account_id && accountList.length) form.account_id = accountList[0].id;
    if (channelId.value) {
      const [channel, sources] = await Promise.all([
        api<Channel>(`/channels/${channelId.value}`),
        api<Array<Conversation & { conversation_id: number }>>(`/channels/${channelId.value}/sources`),
      ]);
      form.name = channel.name;
      form.account_id = channel.account_id;
      form.description = channel.description;
      form.interval_minutes = channel.interval_minutes;
      form.window_start = channel.window_start?.slice(0, 5) || "";
      form.window_end = channel.window_end?.slice(0, 5) || "";
      form.weekdays = channel.weekdays?.length ? [...channel.weekdays] : [1, 2, 3, 4, 5, 6, 7];
      form.timezone = channel.timezone;
      form.enabled = channel.enabled;
      form.share_main_port = channel.share_main_port;
      selected.value = new Set(sources.map((item) => item.conversation_id));
      const map = new Map<number, Conversation>();
      sources.forEach((item) => map.set(item.id, item));
      selectedItems.value = map;
    }
    await loadConversations(true);
    loaded.value = !listError.value;
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    loading.value = false;
  }
}

function scheduleSearch() {
  conversationToken += 1;
  loaded.value = false;
  listLoading.value = true;
  window.clearTimeout(searchTimer);
  searchTimer = window.setTimeout(async () => {
    await loadConversations(true);
  }, 250);
}

function onAccountChange() {
  if (channelId.value) return;
  selected.value = new Set();
  selectedItems.value = new Map();
  conversations.value = [];
  offset = 0;
  hasMore.value = false;
  scheduleSearch();
}

watch(query, scheduleSearch);
watch(kind, scheduleSearch);

async function syncContacts() {
  if (!form.account_id) { error.value = "请先选择微信账号"; return; }
  syncing.value = true;
  error.value = "";
  try {
    await api(`/accounts/${form.account_id}/sync-metadata`, { method: "POST" });
    await loadConversations(true);
  } catch (e) { error.value = (e as Error).message; }
  finally { syncing.value = false; }
}

async function save() {
  error.value = "";
  if (!form.name.trim() || !form.account_id) { error.value = "请填写通道名称并选择账号"; return; }
  if (!loaded.value || listLoading.value || listError.value) { error.value = "会话列表尚未加载成功，暂不能保存"; return; }
  if (form.interval_minutes < 1) { error.value = "抓取频率至少为 1 分钟"; return; }
  if ((form.window_start && !form.window_end) || (!form.window_start && form.window_end)) {
    error.value = "时间段开始和结束必须同时填写或同时留空"; return;
  }
  try { new Intl.DateTimeFormat("en-US", { timeZone: form.timezone }); }
  catch { error.value = "时区格式无效，例如 Asia/Shanghai"; return; }
  saving.value = true;
  const body = {
    ...form,
    window_start: form.window_start || null,
    window_end: form.window_end || null,
    conversation_ids: Array.from(selected.value),
  };
  try {
    if (channelId.value) {
      const { account_id, ...update } = body;
      await api(`/channels/${channelId.value}`, { method: "PUT", body: JSON.stringify(update) });
      await router.push(`/channels/${channelId.value}`);
    } else {
      const result = await api<Channel>("/channels", { method: "POST", body: JSON.stringify(body) });
      created.value = result;
    }
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    saving.value = false;
  }
}

async function copy(text: string) {
  await navigator.clipboard.writeText(text);
}

onMounted(load);
</script>

<template>
  <div class="mx-auto max-w-5xl space-y-5">
    <div class="flex items-center justify-between gap-3">
      <div>
        <h2 class="text-lg font-semibold">{{ channelId ? "编辑通道" : "新建通道" }}</h2>
        <p class="mt-1 text-sm text-base-content/55">配置白名单、抓取频率和读取方式</p>
      </div>
      <button class="btn btn-primary btn-sm" :disabled="saving || loading || !loaded" @click="save">
        <span v-if="saving" class="loading loading-spinner loading-xs" />保存
      </button>
    </div>

    <div v-if="error" class="alert alert-error py-2 text-sm">{{ error }}</div>
    <div v-if="loading" class="flex justify-center py-20"><span class="loading loading-spinner text-primary" /></div>

    <template v-else>
      <div class="card border border-base-300 bg-base-100">
        <div class="card-body">
          <h3 class="text-sm font-semibold">基本信息</h3>
          <div class="grid gap-4 md:grid-cols-2">
            <label class="form-control"><span class="label-text mb-1 text-xs">名称</span><input v-model="form.name" class="input input-bordered input-sm" placeholder="例如：服务台信息抓取" /></label>
            <label class="form-control"><span class="label-text mb-1 text-xs">微信账号</span>
              <select v-model.number="form.account_id" class="select select-bordered select-sm" :disabled="!!channelId" @change="onAccountChange">
                <option v-for="account in accounts" :key="account.id" :value="account.id">{{ account.display_name || account.wxid }}</option>
              </select>
            </label>
            <label class="form-control md:col-span-2"><span class="label-text mb-1 text-xs">描述</span><input v-model="form.description" class="input input-bordered input-sm" placeholder="可选" /></label>
          </div>
        </div>
      </div>

      <div class="card border border-base-300 bg-base-100">
        <div class="card-body">
          <div class="flex flex-wrap items-center gap-2">
            <h3 class="text-sm font-semibold">白名单</h3>
            <span class="badge badge-ghost badge-sm">已选 {{ selected.size }}</span>
            <div class="flex-1" />
            <label class="input input-bordered input-xs flex w-48 items-center gap-2"><Search class="h-3.5 w-3.5 opacity-40" /><input v-model="query" class="grow" placeholder="搜索备注/昵称" /></label>
            <div class="join">
              <button class="btn btn-xs join-item" :class="kind === 'all' ? 'btn-active' : ''" @click="kind = 'all'">全部</button>
              <button class="btn btn-xs join-item" :class="kind === 'private' ? 'btn-active' : ''" @click="kind = 'private'">私聊</button>
              <button class="btn btn-xs join-item" :class="kind === 'group' ? 'btn-active' : ''" @click="kind = 'group'">群聊</button>
            </div>
            <button class="btn btn-ghost btn-xs" :disabled="listLoading || !!listError" @click="toggleAll">全选当前</button>
            <button class="btn btn-outline btn-xs" :disabled="syncing || !form.account_id" @click="syncContacts">
              <span v-if="syncing" class="loading loading-spinner loading-xs" />同步联系人
            </button>
          </div>
          <div class="mt-3 max-h-72 overflow-y-auto rounded-xl border border-base-300 scroll-thin">
            <button
              v-for="item in filtered"
              :key="item.id"
              class="flex w-full items-center gap-3 border-b border-base-200 px-3 py-2.5 text-left text-sm transition last:border-0 hover:bg-base-200/60"
              :disabled="listLoading || !!listError"
              @click="toggleConversation(item.id)"
            >
              <span class="flex h-5 w-5 items-center justify-center rounded border" :class="selected.has(item.id) ? 'border-primary bg-primary text-primary-content' : 'border-base-300'">
                <Check v-if="selected.has(item.id)" class="h-3.5 w-3.5" />
              </span>
              <span class="min-w-0 flex-1">
                <span class="block truncate font-medium">{{ item.display_name || item.username }}</span>
                <span class="block truncate text-xs text-base-content/40">{{ item.username }}</span>
              </span>
              <span class="badge badge-ghost badge-sm">{{ item.is_group ? "群聊" : "私聊" }}</span>
            </button>
            <div v-if="listLoading" class="flex justify-center py-6"><span class="loading loading-spinner loading-sm" /></div>
            <div v-else-if="listError" class="py-6 text-center text-xs text-error">会话加载失败：{{ listError }}</div>
            <div v-else-if="!filtered.length" class="py-8 text-center text-xs text-base-content/45">
              没有匹配的会话。点击右上角“同步联系人”从微信读取最新备注。
            </div>
            <button v-if="hasMore && !listLoading" class="btn btn-ghost btn-xs w-full" @click="loadConversations(false)">加载更多会话</button>
          </div>
        </div>
      </div>

      <div class="card border border-base-300 bg-base-100">
        <div class="card-body">
          <h3 class="text-sm font-semibold">抓取计划</h3>
          <div class="grid gap-4 md:grid-cols-2">
            <label class="form-control"><span class="label-text mb-1 text-xs">频率（分钟）</span><input v-model.number="form.interval_minutes" type="number" min="1" class="input input-bordered input-sm" /></label>
            <label class="form-control"><span class="label-text mb-1 text-xs">时区</span><input v-model="form.timezone" class="input input-bordered input-sm" /></label>
            <label class="form-control"><span class="label-text mb-1 text-xs">时间段开始</span><input v-model="form.window_start" type="time" class="input input-bordered input-sm" /></label>
            <label class="form-control"><span class="label-text mb-1 text-xs">时间段结束</span><input v-model="form.window_end" type="time" class="input input-bordered input-sm" /></label>
          </div>
          <div class="mt-2 flex flex-wrap gap-2">
            <button v-for="(label, index) in weekdayLabels" :key="index" class="btn btn-xs" :class="form.weekdays.includes(index + 1) ? 'btn-primary' : 'btn-ghost border-base-300'" @click="toggleWeekday(index + 1)">周{{ label }}</button>
          </div>
          <div class="mt-3 flex flex-wrap gap-5">
            <label class="flex cursor-pointer items-center gap-2 text-sm"><input v-model="form.enabled" type="checkbox" class="toggle toggle-primary toggle-sm" />启用通道</label>
            <label class="flex cursor-pointer items-center gap-2 text-sm"><input v-model="form.share_main_port" type="checkbox" class="toggle toggle-info toggle-sm" />在主端口共享只读 API</label>
          </div>
          <p class="mt-2 text-xs text-base-content/45">独立端口在保存后由 Web 进程启动时绑定；修改端口需要重启 Web。</p>
        </div>
      </div>
    </template>

    <dialog class="modal" :class="{ 'modal-open': created }">
      <div class="modal-box">
        <h3 class="text-lg font-semibold">通道已创建</h3>
        <p class="mt-1 text-sm text-base-content/55">以下凭据只显示一次，请立即保存。</p>
        <div v-if="created" class="mt-4 space-y-3">
          <div class="rounded-xl bg-base-200 p-3">
            <div class="text-xs text-base-content/50">通道 API Token</div>
            <div class="mt-1 flex items-center gap-2"><code class="min-w-0 flex-1 break-all text-xs">{{ created.api_token }}</code><button class="btn btn-ghost btn-xs" @click="copy(created.api_token || '')"><Copy class="h-3.5 w-3.5" /></button></div>
          </div>
          <div class="rounded-xl bg-base-200 p-3">
            <div class="text-xs text-base-content/50">PostgreSQL 只读账号</div>
            <div class="mt-1 break-all text-xs">{{ created.db_role }} / {{ created.db_password }}</div>
            <div class="mt-1 text-[11px] text-base-content/45">只读视图：channel_{{ created.id }}.v_messages</div>
          </div>
          <button class="btn btn-primary w-full" @click="router.push(`/channels/${created.id}`); created = null">进入通道</button>
        </div>
      </div>
    </dialog>
  </div>
</template>
