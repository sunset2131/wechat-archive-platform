<script setup lang="ts">
import { computed, onUnmounted, reactive, ref, watch } from "vue";
import { RouterLink, useRoute, useRouter } from "vue-router";
import {
  ArrowLeft,
  CalendarClock,
  Check,
  Globe2,
  RefreshCw,
  Save,
  Search,
  Server,
  Users,
} from "lucide-vue-next";
import { api } from "../api";
import type { Account, Channel, Conversation } from "../types";
import { useUi } from "../stores/ui";
import { useWorkspace } from "../stores/workspace";
import ChannelAccessPanel from "../components/ChannelAccessPanel.vue";
import CredentialVaultModal from "../components/CredentialVaultModal.vue";

const route = useRoute();
const router = useRouter();
const ui = useUi();
const workspace = useWorkspace();

const channelId = computed(() => (route.params.id ? Number(route.params.id) : null));
const accounts = ref<Account[]>([]);
const conversations = ref<Conversation[]>([]);
const selected = ref<Set<number>>(new Set());
const selectedItems = ref(new Map<number, Conversation>());

const query = ref("");
const kind = ref<"all" | "private" | "group" | "selected">("all");
const loading = ref(true);
const loaded = ref(false);
const listLoading = ref(false);
const listError = ref("");
const hasMore = ref(false);
let searchTimer: number | undefined;
let conversationToken = 0;
let loadToken = 0;
let offset = 0;
const pageSize = 200;

const saving = ref(false);
const syncing = ref(false);
const error = ref("");
const created = ref<Channel | null>(null);
const originalPort = ref<number | null>(null);
const dedicatedEnabled = ref(false);
const dedicatedPort = ref<number | string>("");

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
  share_main_port: true,
  conversation_ids: [] as number[],
});

const weekdayLabels = ["一", "二", "三", "四", "五", "六", "日"];
const intervalPresets = [5, 15, 30, 60];

const visibleConversations = computed(() => {
  if (kind.value === "selected") {
    const q = query.value.trim().toLowerCase();
    return Array.from(selectedItems.value.values()).filter((item) => {
      if (!q) return true;
      return `${item.display_name} ${item.username}`.toLowerCase().includes(q);
    });
  }
  return conversations.value;
});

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
  const item =
    conversations.value.find((entry) => entry.id === id) || selectedItems.value.get(id);
  const next = new Set(selected.value);
  if (next.has(id)) {
    next.delete(id);
    forget(id);
  } else {
    next.add(id);
    if (item) remember(item);
  }
  selected.value = next;
}

function toggleAllVisible() {
  if (listLoading.value || listError.value) return;
  const items = visibleConversations.value;
  const allSelected = items.length > 0 && items.every((item) => selected.value.has(item.id));
  const next = new Set(selected.value);
  items.forEach((item) => {
    if (allSelected) {
      next.delete(item.id);
      forget(item.id);
    } else {
      next.add(item.id);
      remember(item);
    }
  });
  selected.value = next;
}

function toggleWeekday(day: number) {
  form.weekdays = form.weekdays.includes(day)
    ? form.weekdays.filter((item) => item !== day)
    : [...form.weekdays, day].sort();
}

function setWeekdaysPreset(days: number[]) {
  form.weekdays = [...days];
}

async function loadConversations(reset = true) {
  if (kind.value === "selected") {
    window.clearTimeout(searchTimer);
    listLoading.value = false;
    if (conversations.value.length) loaded.value = true;
    return;
  }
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
    if (reset && !query.value.trim() && kind.value === "all") {
      selectedItems.value.forEach((item, id) => map.set(id, item));
    }
    list.forEach((item) => map.set(item.id, item));
    conversations.value = Array.from(map.values());
    hasMore.value = list.length >= pageSize;
    offset = reset ? list.length : offset + list.length;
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
  const token = ++loadToken;
  loading.value = true;
  loaded.value = false;
  error.value = "";
  try {
    const accountList = await api<Account[]>("/accounts");
    if (token !== loadToken) return;
    accounts.value = accountList;
    if (!form.account_id && accountList.length) form.account_id = accountList[0].id;
    if (channelId.value) {
      const [channel, sources] = await Promise.all([
        api<Channel>(`/channels/${channelId.value}`),
        api<Array<Conversation & { conversation_id: number }>>(
          `/channels/${channelId.value}/sources`,
        ),
      ]);
      if (token !== loadToken) return;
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
      originalPort.value = channel.api_port;
      dedicatedEnabled.value = channel.api_port != null;
      dedicatedPort.value = channel.api_port ?? "";
      selected.value = new Set(sources.map((item) => item.conversation_id));
      const map = new Map<number, Conversation>();
      sources.forEach((item) => map.set(item.id, item));
      selectedItems.value = map;
    }
    await loadConversations(true);
    if (token === loadToken) loaded.value = !listError.value;
  } catch (e) {
    if (token === loadToken) error.value = (e as Error).message;
  } finally {
    if (token === loadToken) loading.value = false;
  }
}

function scheduleSearch() {
  window.clearTimeout(searchTimer);
  if (kind.value === "selected") {
    conversationToken += 1;
    listLoading.value = false;
    if (conversations.value.length) loaded.value = true;
    return;
  }
  conversationToken += 1;
  loaded.value = false;
  listLoading.value = true;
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
watch(channelId, () => {
  window.clearTimeout(searchTimer);
  loadToken += 1;
  conversationToken += 1;
  Object.assign(form, {
    name: "",
    account_id: 0,
    description: "",
    interval_minutes: 15,
    window_start: "",
    window_end: "",
    weekdays: [1, 2, 3, 4, 5, 6, 7],
    timezone: "Asia/Shanghai",
    enabled: false,
    share_main_port: true,
    conversation_ids: [],
  });
  selected.value = new Set();
  selectedItems.value = new Map();
  conversations.value = [];
  originalPort.value = null;
  dedicatedEnabled.value = false;
  dedicatedPort.value = "";
  query.value = "";
  kind.value = "all";
  error.value = "";
  listError.value = "";
  listLoading.value = false;
  loaded.value = false;
  created.value = null;
  offset = 0;
  hasMore.value = false;
  void load();
}, { immediate: true });

onUnmounted(() => {
  window.clearTimeout(searchTimer);
  loadToken += 1;
  conversationToken += 1;
});

async function syncContacts() {
  if (!form.account_id) {
    error.value = "请先选择微信账号";
    return;
  }
  syncing.value = true;
  error.value = "";
  try {
    const res = await api<{ contacts: number; conversations: number }>(
      `/accounts/${form.account_id}/sync-metadata`,
      { method: "POST" },
    );
    ui.success("联系人与会话同步完成", `已同步 ${res.conversations} 个会话、${res.contacts} 位联系人`);
    if (kind.value === "selected") kind.value = "all";
    await loadConversations(true);
  } catch (e) {
    ui.error("同步联系人失败", (e as Error).message);
  } finally {
    syncing.value = false;
  }
}

async function save() {
  error.value = "";
  if (!form.name.trim() || !form.account_id) {
    error.value = "请填写通道名称并选择微信账号";
    return;
  }
  if (!loaded.value || listLoading.value || listError.value) {
    error.value = "会话列表尚未加载完成，暂不能保存";
    return;
  }
  if (form.interval_minutes < 1) {
    error.value = "抓取频率至少为 1 分钟";
    return;
  }
  if ((form.window_start && !form.window_end) || (!form.window_start && form.window_end)) {
    error.value = "每日时间段的开始与结束必须同时填写或同时留空";
    return;
  }
  if (!form.share_main_port && !dedicatedEnabled.value) {
    error.value = "请至少启用「主端口共享」或「独立端口」中的一种接入方式";
    return;
  }
  const port = dedicatedPort.value === "" ? null : Number(dedicatedPort.value);
  if (dedicatedEnabled.value && port !== null && (!Number.isInteger(port) || port < 1 || port > 65535)) {
    error.value = "独立端口必须是 1–65535 的整数";
    return;
  }
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: form.timezone });
  } catch {
    error.value = "时区格式无效，例如 Asia/Shanghai";
    return;
  }

  saving.value = true;
  const body: Record<string, unknown> = {
    ...form,
    window_start: form.window_start || null,
    window_end: form.window_end || null,
    conversation_ids: Array.from(selected.value),
  };
  if (dedicatedEnabled.value) {
    if (port !== null) body.api_port = port;
    else if (!channelId.value || originalPort.value === null) body.api_auto_port = true;
  } else if (channelId.value && originalPort.value !== null) {
    body.api_port = null;
  }

  try {
    if (channelId.value) {
      const { account_id: _omit, ...update } = body;
      void _omit;
      await api(`/channels/${channelId.value}`, {
        method: "PUT",
        body: JSON.stringify(update),
      });
      ui.success("通道配置已保存");
      void workspace.refreshChannels();
      await router.push(`/channels/${channelId.value}`);
    } else {
      const result = await api<Channel>("/channels", {
        method: "POST",
        body: JSON.stringify(body),
      });
      void workspace.refreshChannels();
      created.value = result;
    }
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    saving.value = false;
  }
}

async function closeCreated() {
  const channel = created.value;
  created.value = null;
  if (channel) await router.push(`/channels/${channel.id}`);
}

</script>

<template>
  <div class="mx-auto max-w-6xl px-4 py-6 lg:px-8">
    <!-- Top Sticky Bar -->
    <div class="mb-5 flex flex-wrap items-center justify-between gap-3">
      <div class="flex items-center gap-3">
        <RouterLink
          :to="channelId ? `/channels/${channelId}` : '/channels'"
          class="wa-btn px-2.5 py-1.5"
        >
          <ArrowLeft class="h-3.5 w-3.5" />
          返回
        </RouterLink>
        <div>
          <h1 class="text-lg font-semibold tracking-tight text-ink">
            {{ channelId ? "编辑通道配置" : "新建归档通道" }}
          </h1>
          <p class="text-xs text-ink-2">配置采集白名单、定时排程与只读接入方式</p>
        </div>
      </div>

      <button
        type="button"
        class="wa-btn-primary px-4 py-2"
        :disabled="saving || loading || !loaded"
        @click="save"
      >
        <span
          v-if="saving"
          class="h-3.5 w-3.5 animate-spin rounded-full border-2 border-accent-fg/30 border-t-accent-fg"
        />
        <Save v-else class="h-3.5 w-3.5" />
        {{ channelId ? "保存修改" : "创建通道并生成凭据" }}
      </button>
    </div>

    <div
      v-if="error"
      class="mb-4 rounded-xl border border-danger/25 bg-danger/10 px-4 py-2.5 text-xs text-danger"
    >
      {{ error }}
    </div>

    <div v-if="loading" class="flex justify-center py-24">
      <span class="h-5 w-5 animate-spin rounded-full border-2 border-line-strong border-t-accent" />
    </div>

    <!-- Dual-Pane Studio Layout -->
    <div v-else class="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(340px,440px)]">
      <!-- Left Column: Settings Cards -->
      <div class="space-y-5">
        <!-- Section 1: Basic Identity -->
        <section class="wa-panel p-5">
          <h2 class="text-xs font-semibold uppercase tracking-wider text-ink-3">基本身份</h2>
          <div class="mt-4 grid gap-4 sm:grid-cols-2">
            <div class="space-y-1.5">
              <label class="block text-xs font-medium text-ink-2">通道名称</label>
              <input
                v-model="form.name"
                class="wa-input-sm"
                placeholder="例如：AI 小组群聊归档"
              />
            </div>

            <div class="space-y-1.5">
              <label class="block text-xs font-medium text-ink-2">所属微信账号</label>
              <select
                v-model.number="form.account_id"
                class="wa-select w-full"
                :disabled="!!channelId"
                @change="onAccountChange"
              >
                <option v-for="account in accounts" :key="account.id" :value="account.id">
                  {{ account.display_name || account.wxid }}
                </option>
              </select>
            </div>

            <div class="space-y-1.5 sm:col-span-2">
              <label class="block text-xs font-medium text-ink-2">用途描述（可选）</label>
              <input
                v-model="form.description"
                class="wa-input-sm"
                placeholder="说明该通道的归档目的或下游消费方"
              />
            </div>
          </div>
        </section>

        <!-- Section 2: Schedule -->
        <section class="wa-panel p-5">
          <div class="flex items-center justify-between">
            <div class="flex items-center gap-2">
              <CalendarClock class="h-4 w-4 text-accent" />
              <h2 class="text-xs font-semibold uppercase tracking-wider text-ink-3">抓取排程</h2>
            </div>
            <label class="flex cursor-pointer items-center gap-2 text-xs font-medium text-ink">
              <span>{{ form.enabled ? "已启用定时采集" : "暂不自动采集" }}</span>
              <button
                type="button"
                role="switch"
                :aria-checked="form.enabled"
                class="wa-switch"
                :class="form.enabled ? 'bg-accent' : 'bg-muted'"
                @click="form.enabled = !form.enabled"
              >
                <span
                  class="inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform"
                  :class="form.enabled ? 'translate-x-4' : 'translate-x-0.5'"
                />
              </button>
            </label>
          </div>

          <div class="mt-4 grid gap-4 sm:grid-cols-2">
            <div class="space-y-1.5">
              <label class="block text-xs font-medium text-ink-2">采集频率（分钟）</label>
              <div class="flex items-center gap-2">
                <input
                  v-model.number="form.interval_minutes"
                  type="number"
                  min="1"
                  class="wa-input-sm tabular w-24 font-mono"
                />
                <div class="flex flex-wrap gap-1">
                  <button
                    v-for="preset in intervalPresets"
                    :key="preset"
                    type="button"
                    class="rounded-md border px-2 py-1 font-mono text-[11px] transition-colors"
                    :class="
                      form.interval_minutes === preset
                        ? 'border-accent bg-accent/10 text-accent'
                        : 'border-line bg-canvas text-ink-2 hover:border-line-strong'
                    "
                    @click="form.interval_minutes = preset"
                  >
                    {{ preset }}m
                  </button>
                </div>
              </div>
            </div>

            <div class="space-y-1.5">
              <label class="block text-xs font-medium text-ink-2">通道时区</label>
              <input v-model="form.timezone" class="wa-input-sm font-mono" placeholder="Asia/Shanghai" />
            </div>

            <div class="space-y-1.5">
              <label class="block text-xs font-medium text-ink-2">允许时段开始（留空表示全天）</label>
              <input v-model="form.window_start" type="time" class="wa-input-sm tabular" />
            </div>

            <div class="space-y-1.5">
              <label class="block text-xs font-medium text-ink-2">允许时段结束</label>
              <input v-model="form.window_end" type="time" class="wa-input-sm tabular" />
            </div>
          </div>

          <div class="mt-4 space-y-2">
            <div class="flex items-center justify-between text-xs">
              <span class="font-medium text-ink-2">运行星期</span>
              <div class="flex items-center gap-2 text-[11px]">
                <button
                  type="button"
                  class="text-accent hover:underline"
                  @click="setWeekdaysPreset([1, 2, 3, 4, 5])"
                >
                  仅工作日
                </button>
                <span class="text-ink-3">·</span>
                <button
                  type="button"
                  class="text-accent hover:underline"
                  @click="setWeekdaysPreset([1, 2, 3, 4, 5, 6, 7])"
                >
                  每天
                </button>
              </div>
            </div>
            <div class="flex flex-wrap gap-1.5">
              <button
                v-for="(label, idx) in weekdayLabels"
                :key="idx"
                type="button"
                class="rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors"
                :class="
                  form.weekdays.includes(idx + 1)
                    ? 'border-accent bg-accent text-accent-fg'
                    : 'border-line bg-canvas text-ink-2 hover:border-line-strong'
                "
                @click="toggleWeekday(idx + 1)"
              >
                周{{ label }}
              </button>
            </div>
          </div>
        </section>

        <!-- Section 3: Read-only Access Topology -->
        <section class="wa-panel space-y-3 p-5">
          <h2 class="text-xs font-semibold uppercase tracking-wider text-ink-3">只读 API 接入方式</h2>

          <!-- Main Port Share -->
          <div class="flex items-start justify-between gap-4 rounded-xl border border-line bg-canvas/70 p-3.5">
            <div class="flex items-start gap-2.5">
              <Globe2 class="mt-0.5 h-4 w-4 shrink-0 text-accent" />
              <div>
                <div class="text-xs font-semibold text-ink">在 Web 主端口共享只读 API（推荐）</div>
                <p class="mt-0.5 text-[11px] leading-relaxed text-ink-2">
                  与面板共用端口（<code class="font-mono">/api/channel/v1</code>），凭本通道独立 Token 隔离数据，即建即用无需重启 Web。
                </p>
              </div>
            </div>
            <button
              type="button"
              role="switch"
              :aria-checked="form.share_main_port"
              class="wa-switch mt-0.5"
              :class="form.share_main_port ? 'bg-accent' : 'bg-muted'"
              @click="form.share_main_port = !form.share_main_port"
            >
              <span
                class="inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform"
                :class="form.share_main_port ? 'translate-x-4' : 'translate-x-0.5'"
              />
            </button>
          </div>

          <!-- Dedicated Port -->
          <div class="rounded-xl border border-line bg-canvas/70 p-3.5">
            <div class="flex items-start justify-between gap-4">
              <div class="flex items-start gap-2.5">
                <Server class="mt-0.5 h-4 w-4 shrink-0 text-info" />
                <div>
                  <div class="text-xs font-semibold text-ink">启用独立监听端口（按需）</div>
                  <p class="mt-0.5 text-[11px] leading-relaxed text-ink-2">
                    适合需要防火墙按端口隔离的场景。独立端口在 Web 启动时绑定，变更后需重启 Web。
                  </p>
                </div>
              </div>
              <button
                type="button"
                role="switch"
                :aria-checked="dedicatedEnabled"
                class="wa-switch mt-0.5"
                :class="dedicatedEnabled ? 'bg-info' : 'bg-muted'"
                @click="dedicatedEnabled = !dedicatedEnabled"
              >
                <span
                  class="inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform"
                  :class="dedicatedEnabled ? 'translate-x-4' : 'translate-x-0.5'"
                />
              </button>
            </div>

            <div v-if="dedicatedEnabled" class="mt-3 flex flex-wrap items-center gap-2 border-t border-line pt-3">
              <label class="text-xs text-ink-2">监听端口号</label>
              <input
                v-model="dedicatedPort"
                type="number"
                min="1"
                max="65535"
                class="wa-input-sm tabular w-36 font-mono"
                :placeholder="channelId && originalPort ? `留空保持 ${originalPort}` : '留空自动分配'"
              />
              <span v-if="channelId && originalPort" class="text-[11px] text-ink-3">
                当前端口 {{ originalPort }}
              </span>
            </div>
          </div>
        </section>
      </div>

      <!-- Right Column: Sticky Whitelist Picker -->
      <section class="wa-panel flex flex-col overflow-hidden lg:sticky lg:top-6 lg:max-h-[calc(100vh-7.5rem)]">
        <div class="space-y-3 border-b border-line p-4">
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-2">
              <Users class="h-4 w-4 text-accent" />
              <h2 class="text-xs font-semibold uppercase tracking-wider text-ink-3">会话白名单</h2>
              <span class="tabular rounded-full bg-accent/10 px-2 py-0.5 font-mono text-[11px] font-semibold text-accent">
                已选 {{ selected.size }}
              </span>
            </div>
            <button
              type="button"
              class="wa-btn px-2.5 py-1 text-[11px]"
              :disabled="syncing || !form.account_id"
              @click="syncContacts"
            >
              <RefreshCw class="h-3 w-3" :class="syncing ? 'animate-spin' : ''" />
              同步联系人
            </button>
          </div>

          <div class="relative">
            <Search class="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-3" />
            <input
              v-model="query"
              class="wa-input-sm pl-8"
              placeholder="搜索备注、昵称或 wxid..."
            />
          </div>

          <div class="flex items-center justify-between gap-2">
            <div class="inline-flex rounded-lg border border-line bg-canvas p-0.5 text-[11px]">
              <button
                v-for="opt in [
                  { id: 'all', label: '全部' },
                  { id: 'group', label: '群聊' },
                  { id: 'private', label: '私聊' },
                  { id: 'selected', label: `已选(${selected.size})` },
                ] as const"
                :key="opt.id"
                type="button"
                class="rounded-md px-2 py-0.5 font-medium transition-colors"
                :class="kind === opt.id ? 'bg-surface text-ink shadow-hairline' : 'text-ink-3 hover:text-ink-2'"
                @click="kind = opt.id"
              >
                {{ opt.label }}
              </button>
            </div>

            <button
              type="button"
              class="text-[11px] font-medium text-accent hover:underline disabled:opacity-45"
              :disabled="listLoading || !!listError"
              @click="toggleAllVisible"
            >
              全选/反选当前
            </button>
          </div>
        </div>

        <div class="max-h-[420px] flex-1 divide-y divide-line overflow-y-auto scroll-thin lg:max-h-none">
          <button
            v-for="item in visibleConversations"
            :key="item.id"
            type="button"
            class="flex w-full items-center gap-3 px-4 py-2.5 text-left transition-colors hover:bg-subtle/60"
            :class="selected.has(item.id) ? 'bg-accent/5' : ''"
            :disabled="listLoading || !!listError"
            @click="toggleConversation(item.id)"
          >
            <span
              class="flex h-4 w-4 shrink-0 items-center justify-center rounded border transition-colors"
              :class="
                selected.has(item.id)
                  ? 'border-accent bg-accent text-accent-fg'
                  : 'border-line-strong bg-surface'
              "
            >
              <Check v-if="selected.has(item.id)" class="h-3 w-3" />
            </span>

            <div class="min-w-0 flex-1">
              <div class="truncate text-xs font-medium text-ink">
                {{ item.display_name || item.username }}
              </div>
              <div class="truncate font-mono text-[10.5px] text-ink-3">{{ item.username }}</div>
            </div>

            <span class="shrink-0 rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink-2">
              {{ item.is_group ? "群聊" : "私聊" }}
            </span>
          </button>

          <div v-if="listLoading" class="flex justify-center py-8">
            <span class="h-4 w-4 animate-spin rounded-full border-2 border-line-strong border-t-accent" />
          </div>
          <div v-else-if="listError" class="px-4 py-8 text-center text-xs text-danger">
            会话加载失败：{{ listError }}
          </div>
          <div v-else-if="!visibleConversations.length" class="px-4 py-10 text-center text-xs text-ink-3">
            {{
              kind === "selected"
                ? "尚未勾选任何会话"
                : "没有匹配的会话，点击上方「同步联系人」从本地微信库刷新。"
            }}
          </div>
        </div>

        <div
          v-if="hasMore && !listLoading && kind !== 'selected'"
          class="border-t border-line bg-subtle/40 p-2"
        >
          <button
            type="button"
            class="wa-btn-ghost w-full justify-center text-xs"
            @click="loadConversations(false)"
          >
            加载更多会话
          </button>
        </div>
      </section>
    </div>

    <!-- Created Credential Vault -->
    <CredentialVaultModal
      :open="!!created"
      :title="created ? `通道「${created.name}」已创建` : ''"
      :token="created?.api_token || ''"
      :db-role="created?.db_role || ''"
      :db-password="created?.db_password || ''"
      :db-schema="created?.db_access?.schema_name || ''"
      :channel-id="created?.id || null"
      wide
      @close="closeCreated"
    >
      <ChannelAccessPanel v-if="created" :channel="created" />
    </CredentialVaultModal>
  </div>
</template>
