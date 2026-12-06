<script setup lang="ts">
import { onMounted, onUnmounted, reactive, ref } from "vue";
import {
  AlertTriangle,
  Bell,
  Check,
  Copy,
  Database,
  HardDrive,
  Info,
  KeyRound,
  Monitor,
  Moon,
  Palette,
  Plus,
  RefreshCw,
  Save,
  ShieldCheck,
  Sun,
  Trash2,
} from "lucide-vue-next";
import { api } from "../api";
import { buildReaderApiExamples } from "../access";
import type { ApiToken, NotificationSettings } from "../types";
import { copyText, selectElement } from "../clipboard";
import { clearElementInert, markElementInert, resolveTabTransitionName } from "../motion";
import { useSnapshotPolicy } from "../snapshotPolicy";
import { formatAbsolute } from "../time";
import { COLOR_SEED_OPTIONS, useUi, type ThemePreference } from "../stores/ui";
import AccountSecurityCard from "../components/AccountSecurityCard.vue";
import MessageFilterParamsDoc from "../components/MessageFilterParamsDoc.vue";
import CopyCodeBlock from "../components/ui/CopyCodeBlock.vue";
import StatusPill from "../components/ui/StatusPill.vue";
import MdSwitch from "../components/ui/MdSwitch.vue";

const ui = useUi();

const loading = ref(true);
const loaded = ref(false);
const loadError = ref("");
const saving = ref(false);
const SETTINGS_SECTIONS = [
  { id: "notifications", label: "邮件告警", icon: Bell },
  { id: "snapshot", label: "快照策略", icon: HardDrive },
  { id: "tokens", label: "API 令牌", icon: KeyRound },
  { id: "security", label: "账号安全", icon: ShieldCheck },
  { id: "docs", label: "只读接入说明", icon: Database },
  { id: "appearance", label: "外观与配色", icon: Palette },
] as const;
type SettingsSectionId = (typeof SETTINGS_SECTIONS)[number]["id"];

const activeSection = ref<SettingsSectionId>("notifications");
const sectionTransitionName = ref("m3-axis-y-forward");

function selectSection(next: SettingsSectionId) {
  if (next === activeSection.value) return;
  const fromIdx = SETTINGS_SECTIONS.findIndex((item) => item.id === activeSection.value);
  const toIdx = SETTINGS_SECTIONS.findIndex((item) => item.id === next);
  sectionTransitionName.value = resolveTabTransitionName(fromIdx, toIdx, "y");
  activeSection.value = next;
}
const {
  state: snapshotPolicy,
  load: loadSnapshotPolicy,
  toggle: toggleSnapshotPolicyState,
} = useSnapshotPolicy();

const settings = reactive<NotificationSettings & { smtp_password: string }>({
  enabled: false,
  smtp_host: "",
  smtp_port: 587,
  smtp_tls: true,
  smtp_username: "",
  has_password: false,
  from_address: "",
  recipients: "",
  failure_threshold: 3,
  cooldown_minutes: 60,
  notify_on: ["failed", "partial"],
  smtp_password: "",
});

const tokens = ref<ApiToken[]>([]);
const newTokenName = ref("");
const createdToken = ref("");
const createdTokenRef = ref<HTMLElement | null>(null);
const tokenCopied = ref(false);
const creating = ref(false);
let tokenCopiedTimer: number | undefined;

const pgSnippet = `SELECT create_time, sender_display_name, content_text
FROM channel_<id>.v_messages
ORDER BY create_time DESC
LIMIT 100;`;

const readerLang = ref<"powershell" | "curl">("powershell");
const readerExamples = buildReaderApiExamples(
  typeof window !== "undefined" ? window.location.origin : "http://127.0.0.1:8787",
);

const themeModeOptions: Array<{ id: ThemePreference; label: string; desc: string; icon: typeof Sun }> =
  [
    { id: "light", label: "浅色模式", desc: "明亮通透的日常阅读色调", icon: Sun },
    { id: "dark", label: "深色模式", desc: "柔和低眩光的暗色工作台", icon: Moon },
    { id: "system", label: "跟随系统", desc: "自动同步操作系统外观偏好", icon: Monitor },
  ];

async function load() {
  loading.value = true;
  loadError.value = "";
  try {
    const [notification, tokenList] = await Promise.all([
      api<NotificationSettings>("/settings/notifications"),
      api<ApiToken[]>("/tokens"),
    ]);
    Object.assign(settings, notification, { smtp_password: "" });
    tokens.value = tokenList;
    loaded.value = true;
  } catch (e) {
    loadError.value = (e as Error).message;
    ui.error("加载系统设置失败", (e as Error).message);
    loaded.value = false;
  } finally {
    loading.value = false;
  }
}

function toggleNotifyOn(value: "failed" | "partial") {
  if (settings.notify_on.includes(value)) {
    settings.notify_on = settings.notify_on.filter((item) => item !== value);
  } else {
    settings.notify_on = [...settings.notify_on, value];
  }
}

async function saveSettings() {
  saving.value = true;
  try {
    const body = { ...settings, smtp_password: settings.smtp_password || null };
    const result = await api<NotificationSettings>("/settings/notifications", {
      method: "PUT",
      body: JSON.stringify(body),
    });
    Object.assign(settings, result, { smtp_password: "" });
    ui.success("邮件告警设置已保存");
  } catch (e) {
    ui.error("保存失败", (e as Error).message);
  } finally {
    saving.value = false;
  }
}

async function createToken() {
  const name = newTokenName.value.trim();
  if (!name) return;
  creating.value = true;
  try {
    const result = await api<ApiToken>("/tokens", {
      method: "POST",
      body: JSON.stringify({ name, scopes: ["read"] }),
    });
    createdToken.value = result.token || "";
    tokenCopied.value = false;
    newTokenName.value = "";
    tokens.value = await api<ApiToken[]>("/tokens");
    ui.success("已生成新 API 令牌", "请立即复制保存，关闭后不再展示明文");
  } catch (e) {
    ui.error("创建令牌失败", (e as Error).message);
  } finally {
    creating.value = false;
  }
}

async function copyCreatedToken() {
  const ok = await copyText(createdToken.value);
  if (ok) {
    window.clearTimeout(tokenCopiedTimer);
    tokenCopied.value = true;
    tokenCopiedTimer = window.setTimeout(() => {
      tokenCopied.value = false;
    }, 2400);
  } else {
    selectElement(createdTokenRef.value);
    ui.warning("剪贴板不可用", "令牌文本已自动选中，请按 Ctrl+C / ⌘C 复制。");
  }
}

async function revokeToken(token: ApiToken) {
  const accepted = await ui.confirm({
    title: `撤销 API 令牌「${token.name}」？`,
    description: "撤销后所有使用该 Bearer Token 的只读客户端将立即失去访问权限。",
    confirmText: "确认撤销",
    tone: "danger",
  });
  if (!accepted) return;
  try {
    await api(`/tokens/${token.id}`, { method: "DELETE" });
    tokens.value = await api<ApiToken[]>("/tokens");
    ui.success(`已撤销令牌「${token.name}」`);
  } catch (e) {
    ui.error("撤销失败", (e as Error).message);
  }
}

async function reloadSnapshotPolicy(showErrorToast = false) {
  const ok = await loadSnapshotPolicy();
  if (!ok && showErrorToast && snapshotPolicy.error) {
    ui.error("加载快照策略失败", snapshotPolicy.error);
  }
}

async function handleTogglePartialSnapshot() {
  const result = await toggleSnapshotPolicyState();
  if (result.ok) {
    ui.success(
      result.value ? "已开启接受部分拷贝快照" : "已关闭接受部分拷贝快照",
      result.value
        ? "后续仅出现部分拷贝快照时，不再单独将运行标记为「部分成功」。"
        : "后续出现部分拷贝快照时，将按默认严格规则判定运行状态。",
    );
  } else if (result.error) {
    ui.error("保存快照策略失败", result.error);
  }
}

onMounted(() => {
  void load();
  void reloadSnapshotPolicy(false);
});
onUnmounted(() => window.clearTimeout(tokenCopiedTimer));
</script>

<template>
  <div class="mx-auto max-w-6xl px-4 py-6 lg:px-8 lg:py-7">
    <div class="mb-6">
      <h1 class="md-headline-md text-on-surface">系统设置</h1>
      <p class="md-body-sm mt-1 text-on-surface-variant">
        管理失败告警通道、采集快照策略、全局只读 API 令牌、账号安全、数据库读取说明与界面外观
      </p>
    </div>

    <!-- Top Error Banner for core settings -->
    <div
      v-if="loadError"
      role="alert"
      class="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-[20px] bg-error-container px-5 py-3.5 text-[13px] font-medium text-on-error-container"
    >
      <div class="flex items-center gap-2.5">
        <AlertTriangle class="h-4 w-4 shrink-0" />
        <span>加载系统配置失败：{{ loadError }}</span>
      </div>
      <button type="button" class="md-btn-danger-filled md-btn-sm" @click="load">
        <RefreshCw class="h-3.5 w-3.5" />
        重试
      </button>
    </div>

    <div v-if="loading" class="grid gap-6 lg:grid-cols-[224px_minmax(0,1fr)]">
      <div class="h-56 animate-pulse rounded-[24px] bg-surface-container" />
      <div class="h-96 animate-pulse rounded-[24px] bg-surface-container" />
    </div>

    <div v-else class="grid items-start gap-6 lg:grid-cols-[224px_minmax(0,1fr)]">
      <!-- Left M3 Navigation List / Horizontal Scroll Pills on Mobile -->
      <nav
        class="flex gap-1.5 overflow-x-auto pb-1 lg:flex-col lg:pb-0"
        aria-label="设置分类"
      >
        <button
          v-for="item in SETTINGS_SECTIONS"
          :key="item.id"
          type="button"
          class="flex shrink-0 items-center gap-3 rounded-full px-4 py-2.5 text-[13px] font-semibold transition-all duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          :class="
            activeSection === item.id
              ? 'bg-secondary-container text-on-secondary-container shadow-m3-1'
              : 'text-on-surface-variant hover:bg-on-surface/[0.06] hover:text-on-surface'
          "
          :aria-current="activeSection === item.id ? 'page' : undefined"
          @click="selectSection(item.id)"
        >
          <component :is="item.icon" class="h-4 w-4 shrink-0" />
          <span>{{ item.label }}</span>
        </button>
      </nav>

      <!-- Right Content Surface -->
      <div class="space-y-5">
        <Transition
          :name="sectionTransitionName"
          mode="out-in"
          @before-leave="markElementInert"
          @enter="clearElementInert"
        >
        <!-- Section 1: Notifications -->
        <section v-if="activeSection === 'notifications'" key="notifications" class="md-card p-5 sm:p-6">
          <div class="flex flex-wrap items-center justify-between gap-4 border-b border-outline-variant/50 pb-5">
            <div>
              <h2 class="md-title-lg text-on-surface">SMTP 异常通知</h2>
              <p class="md-body-sm mt-1 text-on-surface-variant">
                连续失败或部分成功达到阈值时发送邮件提醒（邮件仅包含状态与错误摘要，不含聊天正文）
              </p>
            </div>
            <div class="flex items-center gap-2.5">
              <span class="md-label-md text-on-surface-variant">
                {{ settings.enabled ? "已启用" : "未启用" }}
              </span>
              <MdSwitch v-model="settings.enabled" aria-label="启用 SMTP 异常通知" />
            </div>
          </div>

          <div class="mt-5 grid gap-4 sm:grid-cols-2">
            <div class="space-y-1.5">
              <label for="smtp-host" class="md-label-md block text-on-surface-variant">SMTP 主机</label>
              <input id="smtp-host" v-model="settings.smtp_host" class="md-input-sm" placeholder="smtp.example.com" />
            </div>

            <div class="space-y-1.5">
              <label for="smtp-port" class="md-label-md block text-on-surface-variant">端口</label>
              <input id="smtp-port" v-model.number="settings.smtp_port" type="number" class="md-input-sm tabular font-mono" />
            </div>

            <div class="space-y-1.5">
              <label for="smtp-user" class="md-label-md block text-on-surface-variant">用户名</label>
              <input id="smtp-user" v-model="settings.smtp_username" class="md-input-sm" />
            </div>

            <div class="space-y-1.5">
              <label for="smtp-pass" class="md-label-md block text-on-surface-variant">密码（留空保持不变）</label>
              <input
                id="smtp-pass"
                v-model="settings.smtp_password"
                type="password"
                class="md-input-sm"
                :placeholder="settings.has_password ? '已安全加密保存' : '未配置'"
              />
            </div>

            <div class="space-y-1.5">
              <label for="smtp-from" class="md-label-md block text-on-surface-variant">发件人地址</label>
              <input id="smtp-from" v-model="settings.from_address" class="md-input-sm" placeholder="archive@example.com" />
            </div>

            <div class="space-y-1.5">
              <label for="smtp-rcpt" class="md-label-md block text-on-surface-variant">收件人（逗号分隔）</label>
              <input id="smtp-rcpt" v-model="settings.recipients" class="md-input-sm" placeholder="ops@example.com" />
            </div>

            <div class="space-y-1.5">
              <label for="smtp-thresh" class="md-label-md block text-on-surface-variant">连续失败阈值</label>
              <input id="smtp-thresh" v-model.number="settings.failure_threshold" type="number" min="1" class="md-input-sm tabular font-mono" />
            </div>

            <div class="space-y-1.5">
              <label for="smtp-cool" class="md-label-md block text-on-surface-variant">冷却间隔（分钟）</label>
              <input id="smtp-cool" v-model.number="settings.cooldown_minutes" type="number" min="1" class="md-input-sm tabular font-mono" />
            </div>
          </div>

          <div class="mt-5 flex flex-wrap items-center justify-between gap-4 rounded-[18px] bg-surface-low px-4 py-3.5">
            <div class="flex items-center gap-3">
              <MdSwitch v-model="settings.smtp_tls" size="sm" aria-label="启用 SMTP TLS" />
              <span class="text-[13px] font-medium text-on-surface">启用 SMTP TLS 加密传输</span>
            </div>

            <div class="flex flex-wrap items-center gap-2">
              <button
                type="button"
                class="md-chip"
                :class="
                  settings.notify_on.includes('failed')
                    ? 'rounded-full border-transparent bg-error-container text-on-error-container'
                    : ''
                "
                @click="toggleNotifyOn('failed')"
              >
                <Check v-if="settings.notify_on.includes('failed')" class="h-3.5 w-3.5" />
                失败时告警
              </button>

              <button
                type="button"
                class="md-chip"
                :class="
                  settings.notify_on.includes('partial')
                    ? 'rounded-full border-transparent bg-warning-container text-on-warning-container'
                    : ''
                "
                @click="toggleNotifyOn('partial')"
              >
                <Check v-if="settings.notify_on.includes('partial')" class="h-3.5 w-3.5" />
                部分成功时告警
              </button>
            </div>
          </div>

          <div class="mt-6 flex justify-end">
            <button
              type="button"
              class="md-btn-filled"
              :disabled="saving || !loaded"
              @click="saveSettings"
            >
              <Save class="h-4 w-4" />
              {{ saving ? "保存中..." : "保存通知配置" }}
            </button>
          </div>
        </section>

        <!-- Section 2: Snapshot Policy -->
        <section v-else-if="activeSection === 'snapshot'" key="snapshot" class="md-card p-5 sm:p-6">
          <div class="flex flex-wrap items-center justify-between gap-3 border-b border-outline-variant/50 pb-5">
            <div>
              <div class="flex flex-wrap items-center gap-2.5">
                <h2 class="md-title-lg text-on-surface">采集快照策略</h2>
                <StatusPill
                  v-if="snapshotPolicy.loading && !snapshotPolicy.loaded"
                  tone="info"
                  label="加载中"
                  :pulse="true"
                  size="xs"
                />
                <StatusPill
                  v-else-if="snapshotPolicy.saving"
                  tone="info"
                  label="保存中"
                  :pulse="true"
                  size="xs"
                />
                <StatusPill
                  v-else-if="snapshotPolicy.loaded"
                  :tone="snapshotPolicy.allowPartialSnapshot ? 'warning' : 'success'"
                  :label="snapshotPolicy.allowPartialSnapshot ? '允许部分快照' : '严格校验'"
                  size="xs"
                />
                <StatusPill v-else-if="snapshotPolicy.error" tone="danger" label="加载失败" size="xs" />
              </div>
              <p class="md-body-sm mt-1 text-on-surface-variant">
                控制数据库拷贝快照出现部分拷贝状态时的处理策略，切换后立即保存并应用于后续采集运行
              </p>
            </div>
            <button
              type="button"
              class="md-btn-subtle md-btn-sm shrink-0"
              :disabled="snapshotPolicy.loading || snapshotPolicy.saving"
              @click="reloadSnapshotPolicy(true)"
            >
              <RefreshCw class="h-3.5 w-3.5" :class="snapshotPolicy.loading ? 'animate-spin' : ''" />
              刷新
            </button>
          </div>

          <div
            v-if="snapshotPolicy.error"
            role="alert"
            class="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-[16px] bg-error-container px-4 py-3 text-[12.5px] font-medium text-on-error-container"
          >
            <div class="flex min-w-0 items-center gap-2">
              <AlertTriangle class="h-4 w-4 shrink-0" />
              <span class="break-all">
                {{ snapshotPolicy.loaded ? "操作失败：" : "加载快照策略失败：" }}{{ snapshotPolicy.error }}
              </span>
            </div>
            <button
              v-if="!snapshotPolicy.loaded"
              type="button"
              class="md-btn-danger-filled md-btn-sm shrink-0"
              :disabled="snapshotPolicy.loading"
              @click="reloadSnapshotPolicy(true)"
            >
              重试
            </button>
          </div>

          <div
            v-if="snapshotPolicy.loading && !snapshotPolicy.loaded"
            class="mt-5 flex items-center justify-center gap-3 rounded-[18px] bg-surface-low py-12 text-[13px] text-on-surface-variant"
          >
            <span class="h-5 w-5 animate-spin rounded-full border-2 border-outline-variant border-t-primary" />
            <span>正在加载快照策略...</span>
          </div>

          <div
            v-else-if="snapshotPolicy.loaded"
            class="mt-5 flex flex-wrap items-center justify-between gap-4 rounded-[20px] bg-surface-low p-5"
          >
            <div class="min-w-0 flex-1">
              <div class="md-title-sm text-on-surface">接受部分拷贝快照</div>
              <p class="mt-1 text-[12.5px] leading-relaxed text-on-surface-variant">
                开启后，当采集阶段出现部分拷贝快照（partial copy snapshot）时，不再仅因此原因将该次运行标记为「部分成功」。
              </p>
            </div>
            <div class="flex shrink-0 items-center gap-3">
              <span class="text-[12.5px] font-semibold text-on-surface-variant">
                {{
                  snapshotPolicy.saving
                    ? "保存中..."
                    : snapshotPolicy.allowPartialSnapshot
                      ? "已开启"
                      : "未开启"
                }}
              </span>
              <MdSwitch
                :model-value="snapshotPolicy.allowPartialSnapshot"
                :busy="snapshotPolicy.saving"
                :disabled="snapshotPolicy.loading || snapshotPolicy.saving || !snapshotPolicy.loaded"
                aria-label="接受部分拷贝快照"
                @toggle="handleTogglePartialSnapshot"
              />
            </div>
          </div>

          <div class="mt-4 flex items-start gap-3 rounded-[18px] bg-info-container/70 px-4 py-3.5 text-[12.5px] text-on-info-container">
            <Info class="mt-0.5 h-4 w-4 shrink-0" />
            <div class="space-y-1 leading-relaxed">
              <div class="font-bold">影响范围说明</div>
              <p class="opacity-90">
                此开关仅影响数据库拷贝快照状态判定，不会单独因部分拷贝快照将运行标记为「部分成功」；它不会覆盖或忽略
                WAL 覆盖校验错误、分片缺失等其他完整性异常，相关问题仍会正常上报并影响运行状态。
              </p>
            </div>
          </div>
        </section>

        <!-- Section 3: API Tokens -->
        <section v-else-if="activeSection === 'tokens'" key="tokens" class="md-card p-5 sm:p-6">
          <div class="border-b border-outline-variant/50 pb-5">
            <h2 class="md-title-lg text-on-surface">管理级只读 API 令牌</h2>
            <p class="md-body-sm mt-1 text-on-surface-variant">
              用于访问
              <code class="rounded bg-surface-container px-1.5 py-0.5 font-mono text-[11.5px]">/api/v1/reader/*</code>
              汇总只读接口（单通道访问请使用通道专属 Token）
            </p>
          </div>

          <form class="mt-5 flex flex-col gap-2.5 sm:flex-row" @submit.prevent="createToken">
            <input
              v-model="newTokenName"
              class="md-input-sm flex-1"
              placeholder="输入令牌名称，例如：本地知识库同步脚本"
            />
            <button
              type="submit"
              class="md-btn-filled shrink-0"
              :disabled="creating || !newTokenName.trim()"
            >
              <Plus class="h-4 w-4" />
              创建令牌
            </button>
          </form>

          <!-- One-time Reveal Box -->
          <div
            v-if="createdToken"
            class="mt-4 rounded-[20px] bg-primary-container/70 p-4 text-on-primary-container"
          >
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="md-title-sm">新令牌（明文仅展示一次）</span>
              <div class="flex items-center gap-1.5">
                <button type="button" class="md-btn-filled md-btn-sm" @click="copyCreatedToken">
                  <Check v-if="tokenCopied" class="h-3.5 w-3.5" />
                  <Copy v-else class="h-3.5 w-3.5" />
                  {{ tokenCopied ? "已复制" : "复制令牌" }}
                </button>
                <button type="button" class="md-btn-subtle md-btn-sm" @click="createdToken = ''">
                  我已保存
                </button>
              </div>
            </div>
            <pre
              ref="createdTokenRef"
              class="mt-3 select-all whitespace-pre-wrap break-all rounded-[14px] bg-surface-lowest px-4 py-3 font-mono text-[12.5px] font-medium text-on-surface shadow-m3-1"
            >{{ createdToken }}</pre>
          </div>

          <!-- Token List -->
          <div class="mt-5 divide-y divide-outline-variant/45 overflow-hidden rounded-[20px] border border-outline-variant/55">
            <div
              v-for="token in tokens"
              :key="token.id"
              class="flex items-center justify-between gap-3 bg-surface-lowest px-4 py-3.5 transition-colors hover:bg-surface-low/65"
            >
              <div class="min-w-0">
                <div class="flex flex-wrap items-center gap-2">
                  <span class="truncate text-[13.5px] font-semibold text-on-surface">{{ token.name }}</span>
                  <span
                    v-for="scope in token.scopes"
                    :key="scope"
                    class="rounded-full bg-secondary-container px-2 py-0.5 font-mono text-[10.5px] font-semibold text-on-secondary-container"
                  >
                    {{ scope }}
                  </span>
                </div>
                <div class="mt-1 text-[11.5px] text-on-surface-variant">
                  创建于 {{ formatAbsolute(token.created_at) }} · 最近使用
                  {{ token.last_used_at ? formatAbsolute(token.last_used_at) : "从未" }}
                </div>
              </div>
              <button
                type="button"
                class="md-icon-btn h-9 w-9 text-error hover:bg-error-container hover:text-on-error-container"
                title="撤销令牌"
                aria-label="撤销令牌"
                @click="revokeToken(token)"
              >
                <Trash2 class="h-4 w-4" />
              </button>
            </div>
            <div v-if="!tokens.length" class="bg-surface-low/50 py-12 text-center text-[13px] text-on-surface-variant">
              尚未创建任何管理级 API 令牌
            </div>
          </div>
        </section>

        <!-- Section 4: Account Security -->
        <AccountSecurityCard v-else-if="activeSection === 'security'" key="security" />

        <!-- Section 5: Read-only Docs -->
        <section v-else-if="activeSection === 'docs'" key="docs" class="md-card space-y-6 p-5 sm:p-6">
          <div class="border-b border-outline-variant/50 pb-5">
            <h2 class="md-title-lg text-on-surface">PostgreSQL 与 Reader API 只读接入</h2>
            <p class="md-body-sm mt-1 text-on-surface-variant">
              提供两类独立只读入口：基于 SQL 视图的 PostgreSQL 只读角色，以及基于全局 Bearer 令牌的 HTTP Reader API。
            </p>
          </div>

          <!-- Reader API (HTTP Bearer) -->
          <div class="space-y-3.5">
            <div class="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div class="flex flex-wrap items-center gap-2">
                  <h3 class="md-title-sm text-on-surface">Reader API（全局只读 Bearer 认证）</h3>
                  <span class="font-mono text-[11px] text-on-surface-variant">
                    GET /channels → /sources?channel_id → /messages
                  </span>
                </div>
                <p class="mt-1 text-[12.5px] leading-relaxed text-on-surface-variant">
                  使用在「API 令牌」页签创建的全局管理级只读令牌（<code class="font-mono text-on-surface">Authorization: Bearer</code>），与通道专属
                  <code class="font-mono text-on-surface">X-Channel-Token</code> 相互独立。仅只读访问已归档白名单会话，消息查询额外需要
                  <code class="font-mono text-on-surface">channel_id</code>，且<strong>不返回媒体下载 URL</strong>（如需下载媒体请使用通道专属 API）。
                </p>
              </div>

              <div class="md-connected-group shrink-0">
                <button
                  type="button"
                  class="md-connected-item py-1 text-[11.5px]"
                  :class="readerLang === 'powershell' ? 'md-connected-item-active' : ''"
                  @click="readerLang = 'powershell'"
                >
                  PowerShell
                </button>
                <button
                  type="button"
                  class="md-connected-item py-1 text-[11.5px]"
                  :class="readerLang === 'curl' ? 'md-connected-item-active' : ''"
                  @click="readerLang = 'curl'"
                >
                  curl
                </button>
              </div>
            </div>

            <CopyCodeBlock label="Reader API Base URL" :text="readerExamples.apiBase" />

            <CopyCodeBlock
              v-if="readerLang === 'powershell'"
              label="PowerShell · Reader API 查询、筛选与翻页（Bearer Token 占位符）"
              :text="readerExamples.powershell"
            />
            <CopyCodeBlock
              v-else
              label="curl · Reader API 查询、筛选与翻页（Bearer Token 占位符）"
              :text="readerExamples.curl"
            />

            <MessageFilterParamsDoc require-channel-id />

            <div class="flex items-start gap-2.5 rounded-[14px] bg-info-container px-4 py-3 text-[12px] leading-relaxed text-on-info-container">
              <Info class="mt-0.5 h-4 w-4 shrink-0" />
              <span>{{ readerExamples.paginationNote }}</span>
            </div>
          </div>

          <!-- PostgreSQL Read-only Views -->
          <div class="space-y-3 border-t border-outline-variant/50 pt-5">
            <div>
              <h3 class="md-title-sm text-on-surface">PostgreSQL 通道只读视图</h3>
              <p class="mt-1 text-[12.5px] leading-relaxed text-on-surface-variant">
                每个通道拥有独立 PostgreSQL 只读角色与隔离 Schema，仅暴露白名单 SQL 视图（不包含原始 XML、媒体密钥及管理凭据），请直接使用标准 SQL 条件过滤。
              </p>
            </div>
            <CopyCodeBlock label="PostgreSQL 通道只读视图查询（SQL）" :text="pgSnippet" />
          </div>

          <div class="flex items-start gap-2.5 rounded-[16px] bg-surface-container px-4 py-3 text-[12px] leading-relaxed text-on-surface-variant">
            <Info class="mt-0.5 h-4 w-4 shrink-0 text-primary" />
            <span>
              提示：示例仅使用环境变量与占位符，绝不嵌入真实凭据。如需针对单个通道提供受控接入或媒体下载，请前往对应通道的「API 接入」页面获取专属地址与轮换凭据；实例级只读角色可使用仓库内
              <code class="font-mono text-on-surface">sql/readonly_role.sql</code> 初始化。
            </span>
          </div>
        </section>

        <!-- Section 5: M3 Appearance & Dynamic Color -->
        <section v-else key="appearance" class="md-card space-y-6 p-5 sm:p-6">
          <div class="border-b border-outline-variant/50 pb-5">
            <h2 class="md-title-lg text-on-surface">外观与 Material 3 动态配色</h2>
            <p class="md-body-sm mt-1 text-on-surface-variant">
              界面基于 Material Design 3 色彩角色与表面层级构建，偏好会自动保存在本机浏览器中
            </p>
          </div>

          <div class="space-y-3">
            <div class="md-label-md text-on-surface-variant">明暗模式</div>
            <div class="grid gap-3 sm:grid-cols-3">
              <button
                v-for="mode in themeModeOptions"
                :key="mode.id"
                type="button"
                class="flex flex-col items-start gap-2 rounded-[20px] border p-4 text-left transition-all duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                :class="
                  ui.themePreference === mode.id
                    ? 'border-primary bg-primary-container/50 text-on-primary-container shadow-m3-1'
                    : 'border-outline-variant/60 bg-surface-low text-on-surface hover:bg-surface-container'
                "
                @click="ui.setTheme(mode.id)"
              >
                <div class="flex w-full items-center justify-between">
                  <component :is="mode.icon" class="h-5 w-5" />
                  <Check v-if="ui.themePreference === mode.id" class="h-4 w-4 text-primary" />
                </div>
                <div>
                  <div class="text-[13.5px] font-bold">{{ mode.label }}</div>
                  <div class="mt-0.5 text-[11.5px] opacity-80">{{ mode.desc }}</div>
                </div>
              </button>
            </div>
          </div>

          <div class="space-y-3">
            <div class="md-label-md text-on-surface-variant">动态色彩种子</div>
            <div class="grid gap-3 sm:grid-cols-3">
              <button
                v-for="seed in COLOR_SEED_OPTIONS"
                :key="seed.id"
                type="button"
                class="flex items-center gap-3.5 rounded-[20px] border p-4 text-left transition-all duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                :class="
                  ui.colorSeed === seed.id
                    ? 'border-primary bg-secondary-container text-on-secondary-container shadow-m3-1'
                    : 'border-outline-variant/60 bg-surface-low text-on-surface hover:bg-surface-container'
                "
                @click="ui.setColorSeed(seed.id)"
              >
                <span
                  class="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-outline-variant/60"
                  :style="{ backgroundColor: seed.containerSwatch }"
                >
                  <span class="h-5 w-5 rounded-full" :style="{ backgroundColor: seed.swatch }" />
                </span>
                <div class="min-w-0 flex-1">
                  <div class="flex items-center justify-between gap-2">
                    <span class="text-[13.5px] font-bold">{{ seed.label }}</span>
                    <Check v-if="ui.colorSeed === seed.id" class="h-4 w-4 shrink-0 text-primary" />
                  </div>
                  <div class="mt-0.5 text-[11.5px] opacity-80">{{ seed.description }}</div>
                </div>
              </button>
            </div>
          </div>
        </section>
        </Transition>
      </div>
    </div>
  </div>
</template>
