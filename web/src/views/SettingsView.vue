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
  Plus,
  RefreshCw,
  Save,
  Trash2,
} from "lucide-vue-next";
import { api } from "../api";
import type { ApiToken, NotificationSettings } from "../types";
import { copyText, selectElement } from "../clipboard";
import { useSnapshotPolicy } from "../snapshotPolicy";
import { formatAbsolute } from "../time";
import { useUi } from "../stores/ui";
import CopyCodeBlock from "../components/ui/CopyCodeBlock.vue";
import StatusPill from "../components/ui/StatusPill.vue";

const ui = useUi();

const loading = ref(true);
const loaded = ref(false);
const saving = ref(false);
const activeSection = ref<"notifications" | "snapshot" | "tokens" | "docs">("notifications");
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

const readerSnippet = `# 读取授权通道列表
curl -sS -H "Authorization: Bearer <API_TOKEN>" \\
  "${typeof window !== "undefined" ? window.location.origin : "http://127.0.0.1:8787"}/api/v1/reader/channels"`;

async function load() {
  loading.value = true;
  try {
    const [notification, tokenList] = await Promise.all([
      api<NotificationSettings>("/settings/notifications"),
      api<ApiToken[]>("/tokens"),
    ]);
    Object.assign(settings, notification, { smtp_password: "" });
    tokens.value = tokenList;
    loaded.value = true;
  } catch (e) {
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
    ui.success("已生成新 API 令牌", "请立即复制保存，页面关闭后不再展示明文");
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
  <div class="mx-auto max-w-6xl px-4 py-6 lg:px-8">
    <div class="mb-6">
      <h1 class="text-xl font-semibold tracking-tight text-ink">系统设置</h1>
      <p class="mt-1 text-xs text-ink-2">管理失败告警通道、采集快照策略、全局只读 API 令牌以及数据库读取说明</p>
    </div>

    <div v-if="loading" class="flex justify-center py-24">
      <span class="h-5 w-5 animate-spin rounded-full border-2 border-line-strong border-t-accent" />
    </div>

    <div v-else class="grid items-start gap-6 lg:grid-cols-[210px_minmax(0,1fr)]">
      <!-- Left Sub-Navigation -->
      <nav class="flex gap-1.5 overflow-x-auto lg:flex-col">
        <button
          v-for="item in [
            { id: 'notifications', label: '邮件告警', icon: Bell },
            { id: 'snapshot', label: '快照策略', icon: HardDrive },
            { id: 'tokens', label: 'API 令牌', icon: KeyRound },
            { id: 'docs', label: '只读接入说明', icon: Database },
          ] as const"
          :key="item.id"
          type="button"
          class="flex shrink-0 items-center gap-2.5 rounded-xl px-3 py-2 text-xs font-medium transition-colors"
          :class="
            activeSection === item.id
              ? 'bg-accent/10 text-accent'
              : 'text-ink-2 hover:bg-subtle hover:text-ink'
          "
          @click="activeSection = item.id"
        >
          <component :is="item.icon" class="h-4 w-4" />
          <span>{{ item.label }}</span>
        </button>
      </nav>

      <!-- Right Panel Content -->
      <div class="space-y-5">
        <!-- Section: Notifications -->
        <section v-if="activeSection === 'notifications'" class="wa-panel p-5">
          <div class="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-4">
            <div>
              <h2 class="text-sm font-semibold text-ink">SMTP 异常通知</h2>
              <p class="mt-0.5 text-xs text-ink-2">连续失败或部分成功达到阈值时发送邮件提醒</p>
            </div>
            <label class="flex cursor-pointer items-center gap-2 text-xs font-medium text-ink">
              <span>{{ settings.enabled ? "已启用" : "未启用" }}</span>
              <button
                type="button"
                role="switch"
                :aria-checked="settings.enabled"
                class="wa-switch"
                :class="settings.enabled ? 'bg-accent' : 'bg-muted'"
                @click="settings.enabled = !settings.enabled"
              >
                <span
                  class="inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform"
                  :class="settings.enabled ? 'translate-x-4' : 'translate-x-0.5'"
                />
              </button>
            </label>
          </div>

          <div class="mt-4 grid gap-4 sm:grid-cols-2">
            <div class="space-y-1.5">
              <label class="block text-xs font-medium text-ink-2">SMTP 主机</label>
              <input v-model="settings.smtp_host" class="wa-input-sm" placeholder="smtp.example.com" />
            </div>

            <div class="space-y-1.5">
              <label class="block text-xs font-medium text-ink-2">端口</label>
              <input v-model.number="settings.smtp_port" type="number" class="wa-input-sm tabular font-mono" />
            </div>

            <div class="space-y-1.5">
              <label class="block text-xs font-medium text-ink-2">用户名</label>
              <input v-model="settings.smtp_username" class="wa-input-sm" />
            </div>

            <div class="space-y-1.5">
              <label class="block text-xs font-medium text-ink-2">密码（留空保持不变）</label>
              <input
                v-model="settings.smtp_password"
                type="password"
                class="wa-input-sm"
                :placeholder="settings.has_password ? '已安全加密保存' : '未配置'"
              />
            </div>

            <div class="space-y-1.5">
              <label class="block text-xs font-medium text-ink-2">发件人地址</label>
              <input v-model="settings.from_address" class="wa-input-sm" placeholder="archive@example.com" />
            </div>

            <div class="space-y-1.5">
              <label class="block text-xs font-medium text-ink-2">收件人（逗号分隔）</label>
              <input v-model="settings.recipients" class="wa-input-sm" placeholder="ops@example.com" />
            </div>

            <div class="space-y-1.5">
              <label class="block text-xs font-medium text-ink-2">连续失败阈值</label>
              <input v-model.number="settings.failure_threshold" type="number" min="1" class="wa-input-sm tabular font-mono" />
            </div>

            <div class="space-y-1.5">
              <label class="block text-xs font-medium text-ink-2">冷却间隔（分钟）</label>
              <input v-model.number="settings.cooldown_minutes" type="number" min="1" class="wa-input-sm tabular font-mono" />
            </div>
          </div>

          <div class="mt-4 flex flex-wrap items-center gap-3 border-t border-line pt-4 text-xs">
            <label class="inline-flex cursor-pointer items-center gap-2 text-ink-2">
              <input v-model="settings.smtp_tls" type="checkbox" class="h-3.5 w-3.5 accent-[rgb(var(--c-accent))]" />
              启用 SMTP TLS
            </label>

            <button
              type="button"
              class="rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors"
              :class="
                settings.notify_on.includes('failed')
                  ? 'border-danger/30 bg-danger/10 text-danger'
                  : 'border-line bg-canvas text-ink-3'
              "
              @click="toggleNotifyOn('failed')"
            >
              失败时告警
            </button>

            <button
              type="button"
              class="rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors"
              :class="
                settings.notify_on.includes('partial')
                  ? 'border-warn/30 bg-warn/10 text-warn'
                  : 'border-line bg-canvas text-ink-3'
              "
              @click="toggleNotifyOn('partial')"
            >
              部分成功时告警
            </button>
          </div>

          <div class="mt-5 flex justify-end">
            <button
              type="button"
              class="wa-btn-primary"
              :disabled="saving || !loaded"
              @click="saveSettings"
            >
              <Save class="h-3.5 w-3.5" />
              {{ saving ? "保存中..." : "保存通知配置" }}
            </button>
          </div>
        </section>

        <!-- Section: Snapshot Policy -->
        <section v-else-if="activeSection === 'snapshot'" class="wa-panel p-5">
          <div class="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-4">
            <div>
              <div class="flex flex-wrap items-center gap-2">
                <h2 class="text-sm font-semibold text-ink">采集快照策略</h2>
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
              <p class="mt-0.5 text-xs text-ink-2">
                控制数据库拷贝快照出现部分拷贝状态时的处理策略，切换后立即保存并应用于后续采集运行
              </p>
            </div>
            <button
              type="button"
              class="wa-btn shrink-0"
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
            class="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-danger/30 bg-danger/10 px-3.5 py-2.5 text-xs text-danger"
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
              class="wa-btn-danger shrink-0 px-2.5 py-1 text-[11px]"
              :disabled="snapshotPolicy.loading"
              @click="reloadSnapshotPolicy(true)"
            >
              重试
            </button>
          </div>

          <div
            v-if="snapshotPolicy.loading && !snapshotPolicy.loaded"
            class="mt-4 flex items-center justify-center gap-2.5 rounded-xl border border-line bg-canvas/60 py-10 text-xs text-ink-2"
          >
            <span class="h-4 w-4 animate-spin rounded-full border-2 border-line-strong border-t-accent" />
            <span>正在加载快照策略...</span>
          </div>

          <div
            v-else-if="snapshotPolicy.loaded"
            class="mt-4 flex flex-wrap items-center justify-between gap-4 rounded-xl border border-line bg-canvas/60 p-4"
          >
            <div class="min-w-0 flex-1">
              <div class="text-xs font-semibold text-ink">接受部分拷贝快照</div>
              <p class="mt-1 text-xs leading-relaxed text-ink-2">
                开启后，当采集阶段出现部分拷贝快照（partial copy snapshot）时，不再仅因此原因将该次运行标记为「部分成功」。
              </p>
            </div>
            <label
              class="flex shrink-0 items-center gap-2.5 text-xs font-medium text-ink"
              :class="snapshotPolicy.loading || snapshotPolicy.saving ? 'cursor-not-allowed opacity-70' : 'cursor-pointer'"
            >
              <span class="inline-flex items-center gap-1.5 text-ink-2">
                <span
                  v-if="snapshotPolicy.saving"
                  class="h-3 w-3 animate-spin rounded-full border-2 border-line-strong border-t-accent"
                />
                <span>
                  {{
                    snapshotPolicy.saving
                      ? "保存中..."
                      : snapshotPolicy.allowPartialSnapshot
                        ? "已开启"
                        : "未开启"
                  }}
                </span>
              </span>
              <button
                type="button"
                role="switch"
                :aria-checked="snapshotPolicy.allowPartialSnapshot"
                :aria-busy="snapshotPolicy.saving"
                aria-label="接受部分拷贝快照"
                class="wa-switch disabled:cursor-not-allowed disabled:opacity-50"
                :class="snapshotPolicy.allowPartialSnapshot ? 'bg-accent' : 'bg-muted'"
                :disabled="snapshotPolicy.loading || snapshotPolicy.saving || !snapshotPolicy.loaded"
                @click="handleTogglePartialSnapshot"
              >
                <span
                  class="inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform"
                  :class="snapshotPolicy.allowPartialSnapshot ? 'translate-x-4' : 'translate-x-0.5'"
                />
              </button>
            </label>
          </div>

          <div class="mt-4 flex items-start gap-2.5 rounded-xl border border-line bg-subtle/60 px-3.5 py-3 text-xs text-ink-2">
            <Info class="mt-0.5 h-4 w-4 shrink-0 text-accent" />
            <div class="space-y-1 leading-relaxed">
              <div class="font-medium text-ink">影响范围说明</div>
              <p>
                此开关仅影响数据库拷贝快照状态判定，不会单独因部分拷贝快照将运行标记为「部分成功」；它不会覆盖或忽略
                WAL 覆盖校验错误、分片缺失等其他完整性异常，相关问题仍会正常上报并影响运行状态。
              </p>
            </div>
          </div>
        </section>

        <!-- Section: API Tokens -->
        <section v-else-if="activeSection === 'tokens'" class="wa-panel p-5">
          <div class="border-b border-line pb-4">
            <h2 class="text-sm font-semibold text-ink">管理级只读 API 令牌</h2>
            <p class="mt-0.5 text-xs text-ink-2">
              用于访问 <code class="font-mono">/api/v1/reader/*</code> 汇总只读接口（单通道访问请使用通道专属 Token）
            </p>
          </div>

          <form class="mt-4 flex gap-2" @submit.prevent="createToken">
            <input
              v-model="newTokenName"
              class="wa-input-sm flex-1"
              placeholder="输入令牌名称，例如：本地知识库同步脚本"
            />
            <button
              type="submit"
              class="wa-btn-primary shrink-0"
              :disabled="creating || !newTokenName.trim()"
            >
              <Plus class="h-3.5 w-3.5" />
              创建令牌
            </button>
          </form>

          <!-- One-time Reveal Box -->
          <div
            v-if="createdToken"
            class="mt-4 rounded-xl border border-accent/30 bg-accent/10 p-3.5"
          >
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-xs font-semibold text-ink">新令牌（仅显示一次）</span>
              <div class="flex items-center gap-1.5">
                <button type="button" class="wa-btn-primary px-2.5 py-1 text-[11px]" @click="copyCreatedToken">
                  <Check v-if="tokenCopied" class="h-3.5 w-3.5" />
                  <Copy v-else class="h-3.5 w-3.5" />
                  {{ tokenCopied ? "已复制" : "复制令牌" }}
                </button>
                <button type="button" class="wa-btn px-2.5 py-1 text-[11px]" @click="createdToken = ''">
                  我已保存
                </button>
              </div>
            </div>
            <pre
              ref="createdTokenRef"
              class="mt-2 select-all break-all whitespace-pre-wrap rounded-lg border border-accent/20 bg-surface px-3 py-2 font-mono text-xs text-ink"
            >{{ createdToken }}</pre>
          </div>

          <!-- Token List -->
          <div class="mt-4 divide-y divide-line rounded-xl border border-line">
            <div
              v-for="token in tokens"
              :key="token.id"
              class="flex items-center justify-between gap-3 px-4 py-3"
            >
              <div class="min-w-0">
                <div class="flex items-center gap-2">
                  <span class="truncate text-xs font-semibold text-ink">{{ token.name }}</span>
                  <span
                    v-for="scope in token.scopes"
                    :key="scope"
                    class="rounded bg-subtle px-1.5 py-0.5 font-mono text-[10px] text-ink-2"
                  >
                    {{ scope }}
                  </span>
                </div>
                <div class="mt-0.5 text-[11px] text-ink-3">
                  创建于 {{ formatAbsolute(token.created_at) }} · 最近使用
                  {{ token.last_used_at ? formatAbsolute(token.last_used_at) : "从未" }}
                </div>
              </div>
              <button
                type="button"
                class="wa-btn-ghost px-2 py-1 text-danger hover:bg-danger/10 hover:text-danger"
                title="撤销令牌"
                @click="revokeToken(token)"
              >
                <Trash2 class="h-3.5 w-3.5" />
              </button>
            </div>
            <div v-if="!tokens.length" class="py-10 text-center text-xs text-ink-3">
              尚未创建任何管理级 API 令牌
            </div>
          </div>
        </section>

        <!-- Section: Read-only Docs -->
        <section v-else class="wa-panel space-y-4 p-5">
          <div class="border-b border-line pb-4">
            <h2 class="text-sm font-semibold text-ink">PostgreSQL 与 Reader API 只读接入</h2>
            <p class="mt-0.5 text-xs text-ink-2">
              每个通道拥有独立 PostgreSQL 只读角色与隔离 Schema，仅暴露白名单视图，不包含原始 XML、媒体密钥及管理凭据。
            </p>
          </div>

          <CopyCodeBlock label="PostgreSQL 通道只读视图查询" :text="pgSnippet" />
          <CopyCodeBlock label="Reader API（Bearer Token）" :text="readerSnippet" />

          <p class="text-[11px] text-ink-3">
            提示：如需针对单个通道提供受控接入，请前往对应通道的「API 接入」页面获取专属地址与轮换凭据；实例级只读角色可使用仓库内
            <code class="font-mono">sql/readonly_role.sql</code> 初始化。
          </p>
        </section>
      </div>
    </div>
  </div>
</template>
