<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { AlertTriangle, Database, Globe2, Info, Regex, Server, Terminal } from "lucide-vue-next";
import type { Channel } from "../types";
import { getActiveChannelContentRegex } from "../messageFilters";
import {
  accessScopeLabel,
  buildApiExamples,
  buildPostgresExample,
  dedicatedStateLabel,
  dedicatedStateTone,
  resolveDedicatedEndpoint,
  resolveMainEndpoint,
  type AccessMode,
} from "../access";
import StatusPill from "./ui/StatusPill.vue";
import CopyCodeBlock from "./ui/CopyCodeBlock.vue";
import MessageFilterParamsDoc from "./MessageFilterParamsDoc.vue";

const props = defineProps<{ channel: Channel }>();

const access = computed(() => props.channel.api_access);
const origin = typeof window !== "undefined" ? window.location.origin : "";
const mainEndpoint = computed(() => resolveMainEndpoint(access.value, origin));
const dedicatedEndpoint = computed(() => resolveDedicatedEndpoint(access.value));

const selectedMode = ref<AccessMode>("main");
const selectedLang = ref<"powershell" | "curl" | "psql">("powershell");

watch(
  [mainEndpoint, dedicatedEndpoint],
  ([main, dedicated]) => {
    if (selectedMode.value === "main" && !main && dedicated) {
      selectedMode.value = "dedicated";
    } else if (selectedMode.value === "dedicated" && !dedicated && main) {
      selectedMode.value = "main";
    }
  },
  { immediate: true },
);

const activeEndpoint = computed(() =>
  selectedMode.value === "dedicated" ? dedicatedEndpoint.value : mainEndpoint.value,
);
const activeExamples = computed(() =>
  activeEndpoint.value ? buildApiExamples(activeEndpoint.value) : null,
);
const dbExample = computed(() => buildPostgresExample(props.channel.db_access));
const activeChannelRule = computed(() => getActiveChannelContentRegex(props.channel));
</script>

<template>
  <div class="space-y-4">
    <div
      v-if="!access"
      class="flex items-center gap-2.5 rounded-[18px] bg-warning-container px-4 py-3 text-[12.5px] font-medium text-on-warning-container"
    >
      <AlertTriangle class="h-4 w-4 shrink-0" />
      <span>
        无法读取接入拓扑信息，请刷新页面；后端需返回 <code class="font-mono">api_access</code> 字段。
      </span>
    </div>

    <template v-else>
      <!-- Active Channel Visibility Rule Callout -->
      <div
        v-if="activeChannelRule"
        data-testid="access-channel-rule-banner"
        class="flex items-start gap-3 rounded-[20px] border border-primary/15 bg-primary-container/50 px-4 py-3.5 text-[12.5px] text-on-primary-container"
      >
        <Regex class="mt-0.5 h-4 w-4 shrink-0 text-primary" />
        <div class="min-w-0 space-y-1">
          <div class="flex flex-wrap items-center gap-2">
            <span class="font-semibold">当前通道已启用消息可见性规则</span>
            <code class="max-w-full break-all rounded-full bg-surface-lowest/90 px-2.5 py-0.5 font-mono text-[11.5px] font-medium text-on-surface shadow-m3-1">
              {{ activeChannelRule }}
            </code>
          </div>
          <p class="text-[12px] leading-relaxed opacity-90">
            主端口共享 API、独立端口 API、Reader API、媒体读取与 PostgreSQL 只读视图（<code class="font-mono">v_messages</code> / <code class="font-mono">v_message_media</code>）均自动应用该规则；请求级 <code class="font-mono">content_regex</code> 仅在允许范围内继续按 AND 取交集。
          </p>
        </div>
      </div>

      <!-- Topology Cards -->
      <div class="grid gap-4 lg:grid-cols-2">
        <!-- Main Shared Port Card -->
        <div class="md-card p-5">
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-2.5">
              <div class="flex h-9 w-9 items-center justify-center rounded-[12px] bg-primary-container text-on-primary-container">
                <Globe2 class="h-4 w-4" />
              </div>
              <h3 class="md-title-sm text-on-surface">Web 主端口共享（推荐）</h3>
            </div>
            <StatusPill
              :tone="access.main_port_ready ? 'success' : 'neutral'"
              :label="access.main_port_ready ? '已就绪' : '未启用'"
              size="xs"
            />
          </div>

          <p class="mt-3 text-[12.5px] leading-relaxed text-on-surface-variant">
            与管理面板共用同一端口，通过
            <code class="rounded bg-surface-container px-1.5 py-0.5 font-mono text-[11.5px] text-on-surface">
              X-Channel-Token
            </code>
            自动路由至本通道白名单。
          </p>

          <template v-if="mainEndpoint">
            <div class="mt-3.5 break-all rounded-[14px] bg-surface-container px-3.5 py-2.5 font-mono text-[12px] font-medium text-on-surface">
              {{ mainEndpoint.apiBase }}
            </div>
            <p class="mt-2.5 text-[11.5px] leading-relaxed text-on-surface-variant">
              <template v-if="mainEndpoint.usingCurrentOrigin">
                当前基于浏览器访问地址生成；经反向代理或跨网段访问时，可由管理员配置
                <code class="font-mono">ARCHIVE_CHANNEL_PUBLIC_URL</code>。
              </template>
              <template v-else>已使用管理员配置的对外地址。</template>
            </p>
          </template>
          <p v-else class="mt-3.5 rounded-[14px] bg-surface-low px-3.5 py-2.5 text-[12px] text-on-surface-variant">
            此通道未在 Web 主端口开放只读 API，可在「编辑配置」中开启共享开关。
          </p>
        </div>

        <!-- Dedicated Port Card -->
        <div class="md-card p-5">
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-2.5">
              <div class="flex h-9 w-9 items-center justify-center rounded-[12px] bg-tertiary-container text-on-tertiary-container">
                <Server class="h-4 w-4" />
              </div>
              <h3 class="md-title-sm text-on-surface">独立只读端口</h3>
            </div>
            <StatusPill
              :tone="dedicatedStateTone(access.dedicated_state)"
              :label="dedicatedStateLabel(access.dedicated_state)"
              size="xs"
            />
          </div>

          <template v-if="access.dedicated_enabled">
            <div class="mt-3 flex flex-wrap items-center gap-2 text-[11.5px]">
              <span class="tabular rounded-full bg-surface-container px-2.5 py-0.5 font-mono font-semibold text-on-surface">
                端口 {{ access.dedicated_port }}
              </span>
              <span class="rounded-full bg-surface-container px-2.5 py-0.5 font-mono text-on-surface-variant">
                监听 {{ access.bind_host }}
              </span>
              <span class="rounded-full bg-surface-container px-2.5 py-0.5 text-on-surface-variant">
                {{ accessScopeLabel(access) }}
              </span>
            </div>

            <div
              v-if="access.dedicated_base_url"
              class="mt-3 break-all rounded-[14px] bg-surface-container px-3.5 py-2.5 font-mono text-[12px] font-medium text-on-surface"
            >
              {{ access.dedicated_base_url }}/v1
            </div>

            <div class="mt-3 space-y-2 text-[12px]">
              <p
                v-if="access.dedicated_host_is_placeholder"
                class="rounded-[12px] bg-warning-container px-3 py-2 font-medium text-on-warning-container"
              >
                监听地址为通配地址，示例中的
                <code class="font-mono">&lt;服务器地址&gt;</code> 请替换为实际可达主机名或 IP。
              </p>
              <p v-if="access.loopback_only" class="text-on-surface-variant">
                当前仅绑定本机回环；跨设备访问请配置代理或修改
                <code class="font-mono">ARCHIVE_CHANNEL_BIND_HOST</code> 后重启 Web。
              </p>
              <p
                v-if="access.dedicated_state === 'restart_required'"
                class="rounded-[12px] bg-warning-container px-3 py-2 font-medium text-on-warning-container"
              >
                端口配置已保存，独立监听在 Web 启动时绑定，重启服务后生效。
              </p>
              <p
                v-if="access.dedicated_state === 'listener_disabled'"
                class="rounded-[12px] bg-warning-container px-3 py-2 font-medium text-on-warning-container"
              >
                当前实例关闭了独立端口监听（<code class="font-mono">ARCHIVE_ENABLE_CHANNEL_PORTS=0</code>）。
              </p>
              <p
                v-if="access.dedicated_state === 'conflict'"
                class="rounded-[12px] bg-error-container px-3 py-2 font-medium text-on-error-container"
              >
                端口绑定失败：{{ access.error || "端口被其他进程占用" }}。
              </p>
              <p
                v-if="
                  access.restart_hint &&
                  access.dedicated_state !== 'restart_required' &&
                  access.dedicated_state !== 'conflict'
                "
                class="rounded-[12px] bg-warning-container px-3 py-2 font-medium text-on-warning-container"
              >
                {{ access.restart_hint }}
              </p>
            </div>
          </template>

          <div v-else class="mt-3 space-y-2 text-[12.5px] leading-relaxed text-on-surface-variant">
            <p>
              默认不分配独立端口，减少端口维护成本；仅在需要网络层隔离或防火墙按端口放行时在编辑页按需开启。
            </p>
            <p
              v-if="access.restart_hint"
              class="rounded-[12px] bg-warning-container px-3 py-2 text-[12px] font-medium text-on-warning-container"
            >
              {{ access.restart_hint }}
            </p>
          </div>
        </div>
      </div>

      <!-- Integrated Code Workbench -->
      <div class="md-card overflow-hidden">
        <div class="flex flex-wrap items-center justify-between gap-3 border-b border-outline-variant/50 bg-surface-low/80 px-5 py-3.5">
          <div class="flex items-center gap-2.5">
            <Terminal class="h-4 w-4 text-primary" />
            <h3 class="md-title-sm text-on-surface">调用示例与只读查询</h3>
            <span class="hidden font-mono text-[11px] text-on-surface-variant sm:inline">
              GET /health → /sources → /messages
            </span>
          </div>

          <div class="flex flex-wrap items-center gap-2">
            <!-- Endpoint Switcher when both are enabled -->
            <div
              v-if="mainEndpoint && dedicatedEndpoint && selectedLang !== 'psql'"
              class="md-connected-group"
            >
              <button
                type="button"
                class="md-connected-item py-1 text-[11.5px]"
                :class="selectedMode === 'main' ? 'md-connected-item-tonal' : ''"
                @click="selectedMode = 'main'"
              >
                主端口
              </button>
              <button
                type="button"
                class="md-connected-item py-1 text-[11.5px]"
                :class="selectedMode === 'dedicated' ? 'md-connected-item-tonal' : ''"
                @click="selectedMode = 'dedicated'"
              >
                独立端口
              </button>
            </div>

            <!-- Language Switcher -->
            <div class="md-connected-group">
              <button
                type="button"
                class="md-connected-item py-1 text-[11.5px]"
                :class="selectedLang === 'powershell' ? 'md-connected-item-active' : ''"
                @click="selectedLang = 'powershell'"
              >
                PowerShell
              </button>
              <button
                type="button"
                class="md-connected-item py-1 text-[11.5px]"
                :class="selectedLang === 'curl' ? 'md-connected-item-active' : ''"
                @click="selectedLang = 'curl'"
              >
                curl
              </button>
              <button
                type="button"
                class="md-connected-item py-1 text-[11.5px]"
                :class="selectedLang === 'psql' ? 'md-connected-item-active' : ''"
                @click="selectedLang = 'psql'"
              >
                PostgreSQL
              </button>
            </div>
          </div>
        </div>

        <div class="space-y-3.5 p-5">
          <template v-if="selectedLang !== 'psql'">
            <template v-if="activeEndpoint && activeExamples">
              <div
                v-if="selectedMode === 'dedicated' && access.dedicated_state !== 'bound'"
                class="flex items-center gap-2.5 rounded-[14px] bg-warning-container px-3.5 py-2.5 text-[12px] font-medium text-on-warning-container"
              >
                <AlertTriangle class="h-4 w-4 shrink-0" />
                <span>
                  独立端口尚未处于已绑定状态（{{ dedicatedStateLabel(access.dedicated_state) }}），绑定完成前请求将不可达。
                </span>
              </div>

              <CopyCodeBlock label="Base URL" :text="activeEndpoint.apiBase" />

              <CopyCodeBlock
                v-if="selectedLang === 'powershell'"
                :label="`PowerShell · 基础调用（${selectedMode === 'dedicated' ? '独立端口 /v1' : '主端口共享'}）`"
                :text="activeExamples.powershell"
              />
              <CopyCodeBlock
                v-else
                :label="`curl · 基础调用（${selectedMode === 'dedicated' ? '独立端口 /v1' : '主端口共享'}）`"
                :text="activeExamples.curl"
              />

              <CopyCodeBlock
                v-if="selectedLang === 'powershell'"
                :label="`PowerShell · 条件筛选与翻页（${selectedMode === 'dedicated' ? '独立端口 /v1' : '主端口共享'}）`"
                :text="activeExamples.filteredPowershell"
              />
              <CopyCodeBlock
                v-else
                :label="`curl · 条件筛选与翻页（${selectedMode === 'dedicated' ? '独立端口 /v1' : '主端口共享'}）`"
                :text="activeExamples.filteredCurl"
              />

              <MessageFilterParamsDoc />

              <div class="flex items-start gap-2.5 rounded-[14px] bg-info-container px-4 py-3 text-[12px] leading-relaxed text-on-info-container">
                <Info class="mt-0.5 h-4 w-4 shrink-0" />
                <span>{{ activeExamples.responseNote }} {{ activeExamples.paginationNote }}</span>
              </div>
            </template>

            <div v-else class="py-8 text-center text-[13px] text-on-surface-variant">
              当前通道未启用任何 HTTP 只读入口，请先在编辑页开启主端口共享或独立端口。
            </div>
          </template>

          <template v-else>
            <div class="flex flex-wrap items-center gap-3 text-[12px] text-on-surface-variant">
              <span class="inline-flex items-center gap-1.5 rounded-full bg-surface-container px-3 py-1">
                <Database class="h-3.5 w-3.5 text-primary" />
                只读角色：<code class="font-mono font-semibold text-on-surface">{{ channel.db_access?.role || "未创建" }}</code>
              </span>
              <span class="rounded-full bg-surface-container px-3 py-1">
                Schema：<code class="font-mono font-semibold text-on-surface">{{ channel.db_access?.schema_name || `channel_${channel.id}` }}</code>
              </span>
              <span class="rounded-full bg-surface-container px-3 py-1">
                视图：<code class="font-mono font-semibold text-on-surface">
                  {{ channel.db_access?.views?.join(" / ") || "v_messages / v_sources" }}
                </code>
              </span>
            </div>
            <CopyCodeBlock label="psql 只读查询（环境变量占位符）" :text="dbExample" wrap />
          </template>
        </div>
      </div>

      <div class="flex items-start gap-2.5 rounded-[18px] bg-surface-container px-4 py-3 text-[12px] leading-relaxed text-on-surface-variant">
        <Info class="mt-0.5 h-4 w-4 shrink-0 text-primary" />
        <span>
          示例仅包含占位符，绝不嵌入真实凭据。端口分配、Web 监听绑定与客户端网络可达是三个独立状态；独立端口变更后需重启 Web 进程生效。
        </span>
      </div>
    </template>
  </div>
</template>
