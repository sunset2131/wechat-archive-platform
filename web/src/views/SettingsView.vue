<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { Bell, Copy, Database, KeyRound, Plus, Trash2 } from "lucide-vue-next";
import { api } from "../api";
import type { ApiToken, NotificationSettings } from "../types";

const error = ref("");
const saved = ref("");
const loading = ref(true);
const loaded = ref(false);
const settings = reactive<NotificationSettings & { smtp_password: string }>({
  enabled: false, smtp_host: "", smtp_port: 587, smtp_tls: true, smtp_username: "",
  has_password: false, from_address: "", recipients: "", failure_threshold: 3,
  cooldown_minutes: 60, notify_on: ["failed", "partial"], smtp_password: "",
});
const tokens = ref<ApiToken[]>([]);
const newTokenName = ref("");
const createdToken = ref("");
const creating = ref(false);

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
  } catch (e) { error.value = (e as Error).message; loaded.value = false; }
  finally { loading.value = false; }
}

async function saveSettings() {
  error.value = ""; saved.value = "";
  try {
    const body = { ...settings, smtp_password: settings.smtp_password || null };
    const result = await api<NotificationSettings>("/settings/notifications", {
      method: "PUT",
      body: JSON.stringify(body),
    });
    Object.assign(settings, result, { smtp_password: "" });
    saved.value = "通知设置已保存";
  } catch (e) { error.value = (e as Error).message; }
}

async function createToken() {
  if (!newTokenName.value.trim()) return;
  creating.value = true;
  try {
    const result = await api<ApiToken>("/tokens", {
      method: "POST",
      body: JSON.stringify({ name: newTokenName.value, scopes: ["read"] }),
    });
    createdToken.value = result.token || "";
    newTokenName.value = "";
    tokens.value = await api<ApiToken[]>("/tokens");
  } catch (e) { error.value = (e as Error).message; }
  finally { creating.value = false; }
}

async function revoke(id: number) {
  if (!confirm("撤销这个 API 令牌？")) return;
  await api(`/tokens/${id}`, { method: "DELETE" });
  tokens.value = await api<ApiToken[]>("/tokens");
}

async function copy(value: string) { await navigator.clipboard.writeText(value); }

onMounted(load);
</script>

<template>
  <div class="mx-auto max-w-5xl space-y-5">
    <div><h2 class="text-lg font-semibold">设置</h2><p class="mt-1 text-sm text-base-content/55">通知、API 令牌和读取说明</p></div>
    <div v-if="error" class="alert alert-error py-2 text-sm">{{ error }}</div>
    <div v-if="saved" class="alert alert-success py-2 text-sm">{{ saved }}</div>

    <div class="card border border-base-300 bg-base-100">
      <div class="card-body">
        <div class="mb-2 flex items-center gap-2 text-sm font-semibold"><Bell class="h-4 w-4 text-primary" />失败通知</div>
        <div class="grid gap-4 md:grid-cols-2">
          <label class="flex items-center gap-2 text-sm md:col-span-2"><input v-model="settings.enabled" type="checkbox" class="toggle toggle-primary toggle-sm" />启用邮件通知</label>
          <label class="form-control"><span class="label-text mb-1 text-xs">SMTP 主机</span><input v-model="settings.smtp_host" class="input input-bordered input-sm" placeholder="smtp.example.com" /></label>
          <label class="form-control"><span class="label-text mb-1 text-xs">端口</span><input v-model.number="settings.smtp_port" type="number" class="input input-bordered input-sm" /></label>
          <label class="form-control"><span class="label-text mb-1 text-xs">用户名</span><input v-model="settings.smtp_username" class="input input-bordered input-sm" /></label>
          <label class="form-control"><span class="label-text mb-1 text-xs">密码（留空保持不变）</span><input v-model="settings.smtp_password" type="password" class="input input-bordered input-sm" :placeholder="settings.has_password ? '已配置' : '未配置'" /></label>
          <label class="form-control"><span class="label-text mb-1 text-xs">发件人</span><input v-model="settings.from_address" class="input input-bordered input-sm" /></label>
          <label class="form-control"><span class="label-text mb-1 text-xs">收件人（逗号分隔）</span><input v-model="settings.recipients" class="input input-bordered input-sm" /></label>
          <label class="form-control"><span class="label-text mb-1 text-xs">连续失败阈值</span><input v-model.number="settings.failure_threshold" type="number" min="1" class="input input-bordered input-sm" /></label>
          <label class="form-control"><span class="label-text mb-1 text-xs">冷却（分钟）</span><input v-model.number="settings.cooldown_minutes" type="number" min="1" class="input input-bordered input-sm" /></label>
          <label class="flex items-center gap-2 text-sm"><input v-model="settings.smtp_tls" type="checkbox" class="checkbox checkbox-sm" />SMTP TLS</label>
          <label class="flex items-center gap-2 text-sm"><input v-model="settings.notify_on" type="checkbox" value="failed" class="checkbox checkbox-sm" />失败通知</label>
          <label class="flex items-center gap-2 text-sm"><input v-model="settings.notify_on" type="checkbox" value="partial" class="checkbox checkbox-sm" />部分成功通知</label>
        </div>
        <div class="mt-3 flex justify-end"><button class="btn btn-primary btn-sm" :disabled="loading || !loaded" @click="saveSettings">保存通知设置</button></div>
      </div>
    </div>

    <div class="card border border-base-300 bg-base-100">
      <div class="card-body">
        <div class="mb-2 flex items-center gap-2 text-sm font-semibold"><KeyRound class="h-4 w-4 text-primary" />API 令牌</div>
        <div class="flex gap-2"><input v-model="newTokenName" class="input input-bordered input-sm flex-1" placeholder="令牌名称，例如：报表服务" /><button class="btn btn-primary btn-sm" :disabled="creating || !newTokenName" @click="createToken"><Plus class="h-4 w-4" />创建</button></div>
        <div v-if="createdToken" class="alert mt-3 break-all bg-base-200 py-2 text-xs">
          <span class="font-medium">新令牌（只显示一次）：</span><code>{{ createdToken }}</code><button class="btn btn-ghost btn-xs" @click="copy(createdToken)"><Copy class="h-3.5 w-3.5" /></button><button class="btn btn-ghost btn-xs" @click="createdToken = ''">我已保存</button>
        </div>
        <div class="mt-3 divide-y divide-base-200">
          <div v-for="token in tokens" :key="token.id" class="flex items-center gap-3 py-2 text-sm">
            <div class="min-w-0 flex-1"><div class="truncate font-medium">{{ token.name }}</div><div class="text-xs text-base-content/40">{{ token.scopes.join(", ") }} · 最近使用 {{ token.last_used_at ? new Date(token.last_used_at).toLocaleString("zh-CN") : "从未" }}</div></div>
            <button class="btn btn-ghost btn-xs text-error" @click="revoke(token.id)"><Trash2 class="h-3.5 w-3.5" /></button>
          </div>
          <div v-if="!tokens.length" class="py-4 text-center text-xs text-base-content/40">还没有 API 令牌</div>
        </div>
      </div>
    </div>

    <div class="card border border-base-300 bg-base-100">
      <div class="card-body">
        <div class="mb-2 flex items-center gap-2 text-sm font-semibold"><Database class="h-4 w-4 text-primary" />数据库读取</div>
        <p class="text-sm leading-relaxed text-base-content/60">每个通道创建时会生成独立 PostgreSQL 只读账号和 schema，只暴露该通道白名单内的视图，不包含原始 XML、媒体密钥或 SMTP/令牌字段。</p>
        <div class="mt-3 rounded-xl bg-base-200 p-3 font-mono text-xs">SELECT * FROM channel_&lt;id&gt;.v_messages ORDER BY create_time DESC LIMIT 100;</div>
        <p class="mt-2 text-xs text-base-content/45">通道创建/轮换页面会显示一次数据库账号密码；实例级只读角色可用 sql/readonly_role.sql 创建。</p>
        <div class="mt-3 rounded-xl bg-base-200 p-3 font-mono text-xs">GET /api/v1/reader/channels<br />Authorization: Bearer &lt;API 令牌&gt;</div>
      </div>
    </div>
  </div>
</template>
