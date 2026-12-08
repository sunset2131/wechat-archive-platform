<script setup lang="ts">
import { computed, onUnmounted, reactive, ref, watch } from "vue";
import { RouterLink, useRoute, useRouter } from "vue-router";
import {
  AlertTriangle,
  ArrowLeft,
  CalendarClock,
  Check,
  Globe2,
  Info,
  MessageCircle,
  RefreshCw,
  Regex,
  Save,
  Search,
  Server,
  Smartphone,
  Users,
  X,
} from "lucide-vue-next";
import { api } from "../api";
import { parseDirectTimeInput } from "../dateTimePicker";
import {
  CONTENT_REGEX_MAX_LENGTH,
  countCodePoints,
  formatChannelSaveError,
  hasNulCharacter,
  validateChannelContentRegex,
} from "../messageFilters";
import { closeAllTransientOverlays } from "../modal";
import { clearElementInert, markElementInert } from "../motion";
import type { Account, Channel, Conversation } from "../types";
import {
  accountOptionLabel,
  accountSourceMeta,
  groupAccountsBySource,
  metadataSyncDetail,
  type MetadataSyncResult,
} from "../source";
import { useUi } from "../stores/ui";
import { useWorkspace } from "../stores/workspace";
import ChannelAccessPanel from "../components/ChannelAccessPanel.vue";
import CredentialVaultModal from "../components/CredentialVaultModal.vue";
import M3TimeField from "../components/ui/M3TimeField.vue";
import MdSwitch from "../components/ui/MdSwitch.vue";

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
const loadFailed = ref(false);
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
const regexError = ref("");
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
  content_regex_enabled: false,
  content_regex: "",
  conversation_ids: [] as number[],
});

const regexLength = computed(() => countCodePoints(form.content_regex));
const selectedAccount = computed(
  () => accounts.value.find((item) => item.id === form.account_id) ?? null,
);
const selectedSourceMeta = computed(() => accountSourceMeta(selectedAccount.value?.source_type));
const accountSourceGroups = computed(() => groupAccountsBySource(accounts.value));
const sourceIsMobileOffice = computed(() => selectedSourceMeta.value.id === "mobile_office");
const sourceKindOptions = computed(() =>
  sourceIsMobileOffice.value
    ? ([
        { id: "all", label: "全部群聊" },
        { id: "selected", label: `已选(${selected.value.size})` },
      ] as const)
    : ([
        { id: "all", label: "全部" },
        { id: "group", label: "群聊" },
        { id: "private", label: "私聊" },
        { id: "selected", label: `已选(${selected.value.size})` },
      ] as const),
);
const sourceSearchPlaceholder = computed(() =>
  sourceIsMobileOffice.value
    ? "搜索群名称或群 ID..."
    : "搜索备注、昵称或 wxid...",
);
const sourceWhitelistTitle = computed(() =>
  sourceIsMobileOffice.value ? "群聊白名单" : "会话白名单",
);
const sourceWhitelistEmpty = computed(() => {
  if (kind.value === "selected") {
    return sourceIsMobileOffice.value
      ? "尚未勾选任何白名单群聊"
      : "尚未勾选任何白名单会话";
  }
  return sourceIsMobileOffice.value
    ? "没有匹配的群聊，点击上方「同步群聊」从本机移动办公客户端刷新。"
    : "没有匹配的会话，点击上方「同步联系人」从本机微信库刷新。";
});
const sourceLoadMoreLabel = computed(() =>
  sourceIsMobileOffice.value ? "加载更多群聊" : "加载更多会话",
);
const channelPageDescription = computed(() =>
  sourceIsMobileOffice.value
    ? "配置采集白名单群聊、定时执行计划与只读 API 接入方式"
    : "配置采集白名单会话、定时执行计划与只读 API 接入方式",
);
const regexOverLimit = computed(() => regexLength.value > CONTENT_REGEX_MAX_LENGTH);
const regexHasNul = computed(() => hasNulCharacter(form.content_regex));
const regexHasContent = computed(() => form.content_regex.trim().length > 0);
const liveRegexBoundError = computed(() => {
  if (regexHasNul.value) return "正则表达式包含无效空字符（NUL）";
  if (regexOverLimit.value) {
    return `正则表达式最长支持 ${CONTENT_REGEX_MAX_LENGTH} 个字符（当前 ${regexLength.value} 个）`;
  }
  return "";
});
const effectiveRegexError = computed(() => regexError.value || liveRegexBoundError.value);
const channelRegexStatus = computed(() => {
  if (form.content_regex_enabled) {
    return regexHasContent.value
      ? { label: "已启用 · 仅读取时过滤", tone: "active" as const }
      : { label: "已开启 · 待填写规则", tone: "pending" as const };
  }
  if (regexHasContent.value) {
    return { label: "已保存 · 当前未生效", tone: "saved" as const };
  }
  return { label: "未启用 · 显示全部消息", tone: "off" as const };
});

const weekdayLabels = ["一", "二", "三", "四", "五", "六", "日"];
const intervalPresets = [5, 15, 30, 60];
const timezonePresets = ["Asia/Shanghai", "UTC", "Asia/Tokyo", "America/New_York"];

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

function clearWindow() {
  form.window_start = "";
  form.window_end = "";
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
  loadFailed.value = false;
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
      form.content_regex_enabled = Boolean(channel.content_regex_enabled);
      form.content_regex = channel.content_regex ?? "";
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
    if (token === loadToken) {
      error.value = (e as Error).message;
      loadFailed.value = true;
    }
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
  if (sourceIsMobileOffice.value && (kind.value === "private" || kind.value === "group")) {
    kind.value = "all";
  }
  selected.value = new Set();
  selectedItems.value = new Map();
  conversations.value = [];
  offset = 0;
  hasMore.value = false;
  scheduleSearch();
}

watch(query, scheduleSearch);
watch(kind, scheduleSearch);
watch(
  [() => form.content_regex_enabled, () => form.content_regex],
  () => {
    if (regexError.value) regexError.value = "";
  },
);
watch(
  channelId,
  () => {
    closeAllTransientOverlays({ restoreFocus: false });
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
      content_regex_enabled: false,
      content_regex: "",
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
    regexError.value = "";
    listError.value = "";
    listLoading.value = false;
    loaded.value = false;
    loadFailed.value = false;
    created.value = null;
    offset = 0;
    hasMore.value = false;
    void load();
  },
  { immediate: true },
);

onUnmounted(() => {
  window.clearTimeout(searchTimer);
  loadToken += 1;
  conversationToken += 1;
});

async function syncContacts() {
  if (!form.account_id) {
    error.value = `请先选择${selectedSourceMeta.value.accountLabel}`;
    return;
  }
  syncing.value = true;
  error.value = "";
  try {
    const res = await api<MetadataSyncResult>(
      `/accounts/${form.account_id}/sync-metadata`,
      { method: "POST" },
    );
    ui.success(
      selectedSourceMeta.value.syncSuccessTitle,
      metadataSyncDetail(selectedSourceMeta.value.id, res),
    );
    if (kind.value === "selected") kind.value = "all";
    await loadConversations(true);
  } catch (e) {
    ui.error(selectedSourceMeta.value.syncFailureTitle, (e as Error).message);
  } finally {
    syncing.value = false;
  }
}

async function save() {
  error.value = "";
  regexError.value = "";
  if (!form.name.trim() || !form.account_id) {
    error.value = `请填写通道名称并选择${selectedSourceMeta.value.accountLabel}`;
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
  const parsedWinStart = parseDirectTimeInput(form.window_start);
  if (!parsedWinStart.ok) {
    error.value = `允许时段开始无效：${parsedWinStart.error}`;
    return;
  }
  const parsedWinEnd = parseDirectTimeInput(form.window_end);
  if (!parsedWinEnd.ok) {
    error.value = `允许时段结束无效：${parsedWinEnd.error}`;
    return;
  }
  const normalizedWinStart = parsedWinStart.canonical;
  const normalizedWinEnd = parsedWinEnd.canonical;
  if ((normalizedWinStart && !normalizedWinEnd) || (!normalizedWinStart && normalizedWinEnd)) {
    error.value = "每日时间段的开始与结束必须同时填写或同时留空";
    return;
  }
  const regexValidation = validateChannelContentRegex({
    enabled: form.content_regex_enabled,
    pattern: form.content_regex,
  });
  if (!regexValidation.ok) {
    regexError.value = regexValidation.error;
    error.value = regexValidation.error;
    return;
  }
  if (!form.share_main_port && !dedicatedEnabled.value) {
    error.value = "请至少启用「主端口共享」或「独立端口」中的一种接入方式";
    return;
  }
  const port = dedicatedPort.value === "" ? null : Number(dedicatedPort.value);
  if (
    dedicatedEnabled.value &&
    port !== null &&
    (!Number.isInteger(port) || port < 1 || port > 65535)
  ) {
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
    window_start: normalizedWinStart || null,
    window_end: normalizedWinEnd || null,
    content_regex_enabled: form.content_regex_enabled,
    content_regex: regexValidation.value,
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
    const formatted = formatChannelSaveError(e);
    error.value = formatted.message;
    if (formatted.isRegexRelated) {
      regexError.value = formatted.message;
    }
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
  <div class="mx-auto max-w-6xl px-4 py-6 pb-24 lg:px-8 lg:pb-8">
    <!-- Top Header Bar -->
    <div class="mb-6 flex flex-wrap items-center justify-between gap-4">
      <div class="flex items-center gap-3">
        <RouterLink
          :to="channelId ? `/channels/${channelId}` : '/channels'"
          class="md-icon-btn bg-surface-container"
          aria-label="返回"
          title="返回"
        >
          <ArrowLeft class="h-5 w-5" />
        </RouterLink>
        <div>
          <h1 class="md-headline-md text-on-surface">
            {{ channelId ? "编辑通道配置" : "新建归档通道" }}
          </h1>
          <p class="md-body-sm mt-0.5 text-on-surface-variant">
            {{ channelPageDescription }}
          </p>
        </div>
      </div>

      <button
        type="button"
        class="md-btn-filled hidden sm:inline-flex"
        :disabled="saving || loading || !loaded"
        @click="save"
      >
        <span
          v-if="saving"
          class="h-4 w-4 animate-spin rounded-full border-2 border-on-primary/30 border-t-on-primary"
        />
        <Save v-else class="h-4 w-4" />
        {{ channelId ? "保存修改" : "创建通道并生成凭据" }}
      </button>
    </div>

    <!-- Error Alert -->
    <div
      v-if="error"
      role="alert"
      class="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-[18px] bg-error-container px-4 py-3 text-[13px] font-medium text-on-error-container"
    >
      <div class="flex items-center gap-2.5">
        <AlertTriangle class="h-4 w-4 shrink-0" />
        <span>{{ error }}</span>
      </div>
      <button v-if="loadFailed" type="button" class="md-btn-danger-filled md-btn-sm" @click="load">
        <RefreshCw class="h-3.5 w-3.5" />
        重新加载
      </button>
    </div>

    <!-- Loading Skeleton -->
    <div v-if="loading" class="grid gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(340px,440px)]">
      <div class="space-y-5">
        <div class="h-44 animate-pulse rounded-[24px] bg-surface-container" />
        <div class="h-64 animate-pulse rounded-[24px] bg-surface-container" />
        <div class="h-48 animate-pulse rounded-[24px] bg-surface-container" />
      </div>
      <div class="h-[520px] animate-pulse rounded-[24px] bg-surface-container" />
    </div>

    <!-- Dual-Pane Studio Layout -->
    <div
      v-else-if="!loadFailed"
      class="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(350px,440px)]"
    >
      <!-- Left Column: Form Sections -->
      <div class="space-y-5">
        <!-- Section 1: Basic Identity -->
        <section class="md-card p-5 sm:p-6">
          <h2 class="md-title-md text-on-surface">基本身份</h2>
          <p class="md-body-sm mt-0.5 text-on-surface-variant">命名此归档通道并关联本机{{ selectedSourceMeta.label }}账号</p>

          <div class="mt-5 grid gap-4 sm:grid-cols-2">
            <div class="space-y-1.5">
              <label for="ch-name" class="md-label-md block text-on-surface-variant">通道名称</label>
              <input
                id="ch-name"
                v-model="form.name"
                class="md-input-sm"
                placeholder="例如：产品研发群聊归档"
              />
            </div>

            <div class="space-y-1.5">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <label for="ch-account" class="md-label-md block text-on-surface-variant">
                  所属{{ selectedSourceMeta.accountLabel }}
                </label>
                <span
                  data-testid="account-source-badge"
                  class="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10.5px] font-semibold"
                  :class="
                    sourceIsMobileOffice
                      ? 'bg-tertiary-container text-on-tertiary-container'
                      : 'bg-surface-high text-on-surface-variant'
                  "
                  :aria-label="`账号来源：${selectedSourceMeta.label}`"
                >
                  <Smartphone v-if="sourceIsMobileOffice" class="h-3 w-3 shrink-0" />
                  <MessageCircle v-else class="h-3 w-3 shrink-0" />
                  <span>{{ selectedSourceMeta.label }}</span>
                </span>
              </div>
              <select
                id="ch-account"
                v-model.number="form.account_id"
                class="md-select w-full"
                :disabled="!!channelId"
                aria-describedby="ch-account-source"
                @change="onAccountChange"
              >
                <option v-if="!accounts.length" :value="0">未发现已初始化账号</option>
                <optgroup
                  v-for="group in accountSourceGroups"
                  :key="group.source"
                  :label="group.meta.label"
                >
                  <option v-for="account in group.accounts" :key="account.id" :value="account.id">
                    {{ accountOptionLabel(account) }}
                  </option>
                </optgroup>
              </select>
              <p id="ch-account-source" class="text-[11.5px] leading-relaxed text-on-surface-variant">
                {{ selectedSourceMeta.description }}<template v-if="channelId">；编辑现有通道时来源与账号不可更改</template>
              </p>
            </div>

            <div class="space-y-1.5 sm:col-span-2">
              <label for="ch-desc" class="md-label-md block text-on-surface-variant">用途描述（可选）</label>
              <input
                id="ch-desc"
                v-model="form.description"
                class="md-input-sm"
                placeholder="说明该通道的归档目的或下游读取用途"
              />
            </div>
          </div>
        </section>

        <!-- Section 2: Schedule -->
        <section class="md-card p-5 sm:p-6">
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="flex items-center gap-2.5">
              <div class="flex h-9 w-9 items-center justify-center rounded-[12px] bg-primary-container text-on-primary-container">
                <CalendarClock class="h-4 w-4" />
              </div>
              <div>
                <h2 class="md-title-md text-on-surface">抓取排程</h2>
                <p class="md-body-sm text-on-surface-variant">
                  {{ form.enabled ? "保存后将按周期自动执行增量采集" : "暂不自动采集，仅支持手动立即抓取" }}
                </p>
              </div>
            </div>
            <MdSwitch v-model="form.enabled" aria-label="启用定时采集" />
          </div>

          <div class="mt-5 grid gap-4 sm:grid-cols-2">
            <div class="space-y-2">
              <label for="ch-interval" class="md-label-md block text-on-surface-variant">
                采集频率（分钟）
              </label>
              <div class="flex flex-wrap items-center gap-2">
                <input
                  id="ch-interval"
                  v-model.number="form.interval_minutes"
                  type="number"
                  min="1"
                  class="md-input-sm tabular w-24 font-mono"
                />
                <div class="flex flex-wrap gap-1.5">
                  <button
                    v-for="preset in intervalPresets"
                    :key="preset"
                    type="button"
                    class="md-chip px-2.5 py-1 font-mono text-[11.5px]"
                    :class="form.interval_minutes === preset ? 'md-chip-selected' : ''"
                    @click="form.interval_minutes = preset"
                  >
                    {{ preset }}m
                  </button>
                </div>
              </div>
            </div>

            <div class="space-y-2">
              <label for="ch-tz" class="md-label-md block text-on-surface-variant">通道时区</label>
              <input
                id="ch-tz"
                v-model="form.timezone"
                class="md-input-sm font-mono"
                placeholder="Asia/Shanghai"
              />
              <div class="flex flex-wrap gap-1">
                <button
                  v-for="tz in timezonePresets"
                  :key="tz"
                  type="button"
                  class="rounded-full px-2 py-0.5 font-mono text-[10.5px] font-medium transition-colors"
                  :class="
                    form.timezone === tz
                      ? 'bg-secondary-container text-on-secondary-container'
                      : 'bg-surface-container text-on-surface-variant hover:text-on-surface'
                  "
                  @click="form.timezone = tz"
                >
                  {{ tz }}
                </button>
              </div>
            </div>

            <div class="space-y-1.5">
              <div class="flex items-center justify-between">
                <label for="ch-win-start" class="md-label-md text-on-surface-variant">
                  允许时段开始（留空表示全天）
                </label>
                <button
                  v-if="form.window_start || form.window_end"
                  type="button"
                  class="text-[11px] font-semibold text-primary hover:underline"
                  @click="clearWindow"
                >
                  设为全天
                </button>
              </div>
              <M3TimeField
                id="ch-win-start"
                v-model="form.window_start"
                :timezone="form.timezone"
                label="允许时段开始"
                placeholder="HH:mm（留空全天）"
              />
            </div>

            <div class="space-y-1.5">
              <label for="ch-win-end" class="md-label-md block text-on-surface-variant">允许时段结束</label>
              <M3TimeField
                id="ch-win-end"
                v-model="form.window_end"
                :timezone="form.timezone"
                label="允许时段结束"
                placeholder="HH:mm（支持跨日，如 06:00）"
              />
            </div>
          </div>

          <div class="mt-5 space-y-2.5 border-t border-outline-variant/45 pt-4">
            <div class="flex items-center justify-between text-[12px]">
              <span class="md-label-md text-on-surface-variant">运行星期</span>
              <div class="flex items-center gap-2">
                <button
                  type="button"
                  class="text-[12px] font-semibold text-primary hover:underline"
                  @click="setWeekdaysPreset([1, 2, 3, 4, 5])"
                >
                  仅工作日
                </button>
                <span class="text-outline-variant">·</span>
                <button
                  type="button"
                  class="text-[12px] font-semibold text-primary hover:underline"
                  @click="setWeekdaysPreset([1, 2, 3, 4, 5, 6, 7])"
                >
                  每天
                </button>
              </div>
            </div>
            <div class="flex flex-wrap gap-2">
              <button
                v-for="(label, idx) in weekdayLabels"
                :key="idx"
                type="button"
                class="md-chip"
                :class="form.weekdays.includes(idx + 1) ? 'md-chip-selected' : ''"
                @click="toggleWeekday(idx + 1)"
              >
                <Check v-if="form.weekdays.includes(idx + 1)" class="h-3.5 w-3.5" />
                周{{ label }}
              </button>
            </div>
          </div>
        </section>

        <!-- Section 3: Message Visibility Regex Rule -->
        <section class="md-card space-y-4 p-5 sm:p-6">
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="flex min-w-0 items-center gap-2.5">
              <div class="flex h-9 w-9 shrink-0 items-center justify-center rounded-[12px] bg-secondary-container text-on-secondary-container">
                <Regex class="h-4 w-4" />
              </div>
              <div class="min-w-0">
                <div class="flex flex-wrap items-center gap-2">
                  <h2 class="md-title-md text-on-surface">消息可见性规则（可选）</h2>
                  <span
                    class="rounded-full px-2.5 py-0.5 text-[11px] font-semibold"
                    :class="
                      channelRegexStatus.tone === 'active'
                        ? 'bg-primary-container text-on-primary-container'
                        : channelRegexStatus.tone === 'pending'
                          ? 'bg-warning-container text-on-warning-container'
                          : channelRegexStatus.tone === 'saved'
                            ? 'bg-secondary-container text-on-secondary-container'
                            : 'bg-surface-container text-on-surface-variant'
                    "
                  >
                    {{ channelRegexStatus.label }}
                  </span>
                </div>
                <p class="md-body-sm mt-0.5 text-on-surface-variant">
                  仅在读取时按 PostgreSQL 正则（<code class="font-mono">~*</code>）过滤 <code class="font-mono">content_text</code>；全白名单消息仍照常完整归档入库
                </p>
              </div>
            </div>
            <MdSwitch
              v-model="form.content_regex_enabled"
              aria-label="启用通道消息可见性规则"
            />
          </div>

          <div class="space-y-1.5">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <label for="ch-content-regex" class="md-label-md text-on-surface-variant">
                PostgreSQL 正则表达式（大小写不敏感，最多 {{ CONTENT_REGEX_MAX_LENGTH }} 字符）
              </label>
              <div class="flex items-center gap-2">
                <button
                  v-if="form.content_regex"
                  type="button"
                  class="text-[11.5px] font-semibold text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                  @click="form.content_regex = ''"
                >
                  清空规则
                </button>
                <span
                  class="tabular font-mono text-[11px]"
                  :class="regexOverLimit ? 'font-bold text-error' : 'text-on-surface-variant'"
                >
                  {{ regexLength }} / {{ CONTENT_REGEX_MAX_LENGTH }}
                </span>
              </div>
            </div>

            <textarea
              id="ch-content-regex"
              v-model="form.content_regex"
              rows="2"
              autocomplete="off"
              spellcheck="false"
              class="md-input-sm min-h-[68px] resize-y font-mono text-[13px] leading-relaxed transition-[border-color,box-shadow] duration-150"
              :class="effectiveRegexError ? '!border-error focus:!border-error focus:!ring-error/20' : ''"
              :aria-invalid="effectiveRegexError ? 'true' : undefined"
              :aria-describedby="effectiveRegexError ? 'ch-content-regex-error ch-content-regex-hint' : 'ch-content-regex-hint'"
              placeholder="例如：(告警|故障|ERROR).*P[01] 或 [[:digit:]]{4}-工单，留空表示不限制"
            />

            <p id="ch-content-regex-hint" class="text-[11.5px] leading-relaxed text-on-surface-variant">
              语法由 PostgreSQL 后端在保存时验证（支持 <code class="font-mono">[[:digit:]]</code> 等 PostgreSQL 语法），拒绝 NUL 字符。开启时规则必须非空；关闭时可保留规则文本供后续随时启用。
            </p>
          </div>

          <!-- Inline Validation / Server Error -->
          <div
            v-if="effectiveRegexError"
            id="ch-content-regex-error"
            role="alert"
            class="flex items-start gap-2 rounded-[14px] bg-error-container px-3.5 py-2.5 text-[12px] font-medium text-on-error-container"
          >
            <AlertTriangle class="mt-0.5 h-4 w-4 shrink-0" />
            <span>{{ effectiveRegexError }}</span>
          </div>

          <!-- Dynamic Visibility Scope Notice -->
          <div
            v-else-if="form.content_regex_enabled && regexHasContent"
            class="flex items-start gap-2.5 rounded-[16px] bg-primary-container/55 px-3.5 py-2.5 text-[12px] leading-relaxed text-on-primary-container"
          >
            <Info class="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              <strong>规则生效说明：</strong>保存后，网页阅读、管理 API、主端口/独立端口通道 API、Reader API、范围导出、媒体读取与 PostgreSQL 通道只读视图都将仅展示匹配该正则的消息；白名单内未匹配消息依然正常采集归档，关闭上方开关即可立即恢复查看全部历史消息。
            </span>
          </div>

          <div
            v-else-if="form.content_regex_enabled && !regexHasContent"
            class="flex items-start gap-2.5 rounded-[16px] bg-warning-container/80 px-3.5 py-2.5 text-[12px] leading-relaxed text-on-warning-container"
          >
            <AlertTriangle class="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              已打开可见性规则开关，请在上方填写非空正则表达式后再保存；若暂不限制可见消息，请先关闭开关。
            </span>
          </div>

          <div
            v-else-if="regexHasContent"
            class="flex items-start gap-2.5 rounded-[16px] bg-surface-low px-3.5 py-2.5 text-[12px] leading-relaxed text-on-surface-variant"
          >
            <Info class="mt-0.5 h-4 w-4 shrink-0 text-primary" />
            <span>
              规则文本已填写但开关处于关闭状态：保存后会保留此规则供稍后启用，但不会过滤网页、API、导出、媒体或只读视图中的任何归档消息。
            </span>
          </div>

          <div
            v-else
            class="flex items-start gap-2.5 rounded-[16px] bg-surface-low px-3.5 py-2.5 text-[12px] leading-relaxed text-on-surface-variant"
          >
            <Info class="mt-0.5 h-4 w-4 shrink-0 text-primary" />
            <span>
              默认关闭，所有白名单会话的归档消息均完整可见；需要按格式只暴露告警、工单等子集时，可填写正则并打开开关。
            </span>
          </div>
        </section>

        <!-- Section 4: Read-only Access Topology -->
        <section class="md-card space-y-3.5 p-5 sm:p-6">
          <div>
            <h2 class="md-title-md text-on-surface">只读 API 接入方式</h2>
            <p class="md-body-sm mt-0.5 text-on-surface-variant">至少保留一种接入方式</p>
          </div>

          <!-- Main Port Share -->
          <div class="flex items-start justify-between gap-4 rounded-[18px] bg-surface-low p-4">
            <div class="flex items-start gap-3">
              <div class="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-[12px] bg-primary-container text-on-primary-container">
                <Globe2 class="h-4 w-4" />
              </div>
              <div>
                <div class="md-title-sm text-on-surface">在 Web 主端口共享只读 API（推荐）</div>
                <p class="mt-1 text-[12px] leading-relaxed text-on-surface-variant">
                  与管理面板共用端口（<code class="font-mono">/api/channel/v1</code>），凭本通道独立 Token 隔离数据，即建即用无需重启 Web。
                </p>
              </div>
            </div>
            <MdSwitch v-model="form.share_main_port" aria-label="启用 Web 主端口共享" />
          </div>

          <!-- Dedicated Port -->
          <div class="rounded-[18px] bg-surface-low p-4">
            <div class="flex items-start justify-between gap-4">
              <div class="flex items-start gap-3">
                <div class="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-[12px] bg-tertiary-container text-on-tertiary-container">
                  <Server class="h-4 w-4" />
                </div>
                <div>
                  <div class="md-title-sm text-on-surface">启用独立监听端口（按需）</div>
                  <p class="mt-1 text-[12px] leading-relaxed text-on-surface-variant">
                    适合需要防火墙按端口隔离的场景。独立端口在 Web 启动时绑定，变更后需重启 Web。
                  </p>
                </div>
              </div>
              <MdSwitch v-model="dedicatedEnabled" aria-label="启用独立监听端口" />
            </div>

            <Transition name="m3-panel-reveal" @before-leave="markElementInert" @enter="clearElementInert">
              <div
                v-if="dedicatedEnabled"
                class="mt-3.5 flex flex-wrap items-center gap-3 border-t border-outline-variant/50 pt-3.5"
              >
                <label for="ch-port" class="md-label-md text-on-surface-variant">监听端口号</label>
                <input
                  id="ch-port"
                  v-model="dedicatedPort"
                  type="number"
                  min="1"
                  max="65535"
                  class="md-input-sm tabular w-44 font-mono"
                  :placeholder="channelId && originalPort ? `留空保持 ${originalPort}` : '留空自动分配'"
                />
                <span v-if="channelId && originalPort" class="text-[12px] text-on-surface-variant">
                  当前端口 {{ originalPort }}
                </span>
              </div>
            </Transition>
          </div>
        </section>
      </div>

      <!-- Right Column: Sticky Whitelist Picker -->
      <section class="md-card flex flex-col overflow-hidden lg:sticky lg:top-6 lg:max-h-[calc(100vh-8rem)]">
        <div class="space-y-3 border-b border-outline-variant/50 bg-surface-low/65 p-4">
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-2">
              <Users class="h-4 w-4 text-primary" />
              <h2 class="md-title-sm text-on-surface">{{ sourceWhitelistTitle }}</h2>
              <span class="tabular rounded-full bg-primary-container px-2.5 py-0.5 font-mono text-[11px] font-bold text-on-primary-container">
                已选 {{ selected.size }}
              </span>
            </div>
            <button
              type="button"
              data-testid="sync-metadata-button"
              class="md-btn-tonal md-btn-sm"
              :disabled="syncing || !form.account_id"
              :aria-label="`${selectedSourceMeta.syncActionLabel}（${selectedSourceMeta.label}）`"
              @click="syncContacts"
            >
              <RefreshCw class="h-3.5 w-3.5" :class="syncing ? 'animate-spin' : ''" />
              {{ selectedSourceMeta.syncActionLabel }}
            </button>
          </div>

          <div class="relative">
            <Search class="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-on-surface-variant" />
            <input
              v-model="query"
              class="md-search-pill py-1.5 pl-10 pr-8"
              :placeholder="sourceSearchPlaceholder"
            />
            <button
              v-if="query"
              type="button"
              class="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-full p-1 text-on-surface-variant hover:bg-on-surface/10"
              aria-label="清空搜索"
              @click="query = ''"
            >
              <X class="h-3.5 w-3.5" />
            </button>
          </div>

          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="md-connected-group">
              <button
                v-for="opt in sourceKindOptions"
                :key="opt.id"
                type="button"
                class="md-connected-item px-2.5 py-1 text-[11.5px]"
                :class="kind === opt.id ? 'md-connected-item-active' : ''"
                @click="kind = opt.id"
              >
                {{ opt.label }}
              </button>
            </div>

            <button
              type="button"
              class="text-[12px] font-semibold text-primary hover:underline disabled:opacity-40"
              :disabled="listLoading || !!listError"
              @click="toggleAllVisible"
            >
              全选/反选当前
            </button>
          </div>
        </div>

        <div class="max-h-[420px] flex-1 divide-y divide-outline-variant/40 overflow-y-auto scroll-thin lg:max-h-none">
          <button
            v-for="item in visibleConversations"
            :key="item.id"
            type="button"
            class="flex w-full items-center gap-3 px-4 py-3 text-left transition-colors hover:bg-surface-low"
            :class="selected.has(item.id) ? 'bg-primary-container/30' : ''"
            :disabled="listLoading || !!listError"
            @click="toggleConversation(item.id)"
          >
            <span
              class="flex h-5 w-5 shrink-0 items-center justify-center rounded-[6px] border-2 transition-all duration-150"
              :class="
                selected.has(item.id)
                  ? 'border-primary bg-primary text-on-primary'
                  : 'border-outline bg-surface-lowest'
              "
            >
              <Check v-if="selected.has(item.id)" class="h-3.5 w-3.5 stroke-[2.8]" />
            </span>

            <div class="min-w-0 flex-1">
              <div class="truncate text-[13px] font-semibold text-on-surface">
                {{ item.display_name || item.username }}
              </div>
              <div class="truncate font-mono text-[11px] text-on-surface-variant">
                {{ item.username }}
              </div>
            </div>

            <span
              class="shrink-0 rounded-full px-2 py-0.5 text-[10.5px] font-semibold"
              :class="
                item.is_group
                  ? 'bg-tertiary-container/75 text-on-tertiary-container'
                  : 'bg-surface-container text-on-surface-variant'
              "
            >
              {{ item.is_group ? "群聊" : "私聊" }}
            </span>
          </button>

          <div v-if="listLoading" class="flex flex-col items-center justify-center gap-2 py-10">
            <span class="h-5 w-5 animate-spin rounded-full border-2 border-outline-variant border-t-primary" />
            <span class="text-[12px] text-on-surface-variant">正在加载会话列表...</span>
          </div>

          <div v-else-if="listError" class="flex flex-col items-center gap-3 px-4 py-10 text-center">
            <div class="text-[12.5px] font-medium text-error">会话加载失败：{{ listError }}</div>
            <button type="button" class="md-btn-tonal md-btn-sm" @click="loadConversations(true)">
              <RefreshCw class="h-3.5 w-3.5" />
              重试加载
            </button>
          </div>

          <div
            v-else-if="!visibleConversations.length"
            class="px-5 py-12 text-center text-[12.5px] leading-relaxed text-on-surface-variant"
          >
            {{ sourceWhitelistEmpty }}
          </div>
        </div>

        <div
          v-if="hasMore && !listLoading && kind !== 'selected'"
          class="border-t border-outline-variant/50 bg-surface-low/65 p-2.5"
        >
          <button
            type="button"
            class="md-btn-tonal md-btn-sm w-full justify-center"
            @click="loadConversations(false)"
          >
            {{ sourceLoadMoreLabel }}
          </button>
        </div>
      </section>
    </div>

    <!-- Mobile Sticky Save Bar -->
    <div
      v-if="!loading && !loadFailed"
      class="fixed inset-x-0 bottom-[68px] z-30 border-t border-outline-variant/60 bg-surface-low/95 px-4 py-3 backdrop-blur sm:hidden"
    >
      <button
        type="button"
        class="md-btn-filled w-full"
        :disabled="saving || loading || !loaded"
        @click="save"
      >
        <span
          v-if="saving"
          class="h-4 w-4 animate-spin rounded-full border-2 border-on-primary/30 border-t-on-primary"
        />
        <Save v-else class="h-4 w-4" />
        {{ channelId ? "保存修改" : "创建通道并生成凭据" }}
      </button>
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
