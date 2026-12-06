<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { AlertTriangle, Database, Globe2, Server, Terminal } from "lucide-vue-next";
import type { Channel } from "../types";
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
</script>

<template>
  <div class="space-y-4">
    <div
      v-if="!access"
      class="rounded-xl border border-warn/30 bg-warn/10 px-3.5 py-2.5 text-xs text-warn"
    >
      无法读取接入拓扑信息，请刷新页面；后端需返回 <code class="font-mono">api_access</code> 字段。
    </div>

    <template v-else>
      <!-- Topology Cards -->
      <div class="grid gap-3.5 lg:grid-cols-2">
        <!-- Main Shared Port Card -->
        <div class="wa-panel p-4">
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-2">
              <Globe2 class="h-4 w-4 text-accent" />
              <h3 class="text-xs font-semibold text-ink">Web 主端口共享（推荐）</h3>
            </div>
            <StatusPill
              :tone="access.main_port_ready ? 'success' : 'neutral'"
              :label="access.main_port_ready ? '已就绪' : '未启用'"
              size="xs"
            />
          </div>

          <p class="mt-2 text-[11px] text-ink-2">
            与管理面板共用同一端口，通过 <code class="rounded bg-subtle px-1 font-mono">X-Channel-Token</code> 自动路由至本通道白名单。
          </p>

          <template v-if="mainEndpoint">
            <div class="mt-3 break-all rounded-lg border border-line bg-canvas px-2.5 py-2 font-mono text-[11.5px] text-ink">
              {{ mainEndpoint.apiBase }}
            </div>
            <p class="mt-2 text-[11px] text-ink-3">
              <template v-if="mainEndpoint.usingCurrentOrigin">
                当前基于浏览器访问地址生成；经反向代理或跨网段访问时，可由管理员配置
                <code class="font-mono">ARCHIVE_CHANNEL_PUBLIC_URL</code>。
              </template>
              <template v-else>已使用管理员配置的对外地址。</template>
            </p>
          </template>
          <p v-else class="mt-3 text-[11px] text-ink-3">
            此通道未在 Web 主端口开放只读 API，可在「编辑配置」中勾选启用。
          </p>
        </div>

        <!-- Dedicated Port Card -->
        <div class="wa-panel p-4">
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-2">
              <Server class="h-4 w-4 text-info" />
              <h3 class="text-xs font-semibold text-ink">独立只读端口</h3>
            </div>
            <StatusPill
              :tone="dedicatedStateTone(access.dedicated_state)"
              :label="dedicatedStateLabel(access.dedicated_state)"
              size="xs"
            />
          </div>

          <template v-if="access.dedicated_enabled">
            <div class="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-ink-2">
              <span class="tabular font-mono">端口 {{ access.dedicated_port }}</span>
              <span>·</span>
              <span class="font-mono">监听 {{ access.bind_host }}</span>
              <span>·</span>
              <span>{{ accessScopeLabel(access) }}</span>
            </div>
            <div
              v-if="access.dedicated_base_url"
              class="mt-3 break-all rounded-lg border border-line bg-canvas px-2.5 py-2 font-mono text-[11.5px] text-ink"
            >
              {{ access.dedicated_base_url }}/v1
            </div>

            <div class="mt-2 space-y-1 text-[11px]">
              <p v-if="access.dedicated_host_is_placeholder" class="text-warn">
                监听地址为通配地址，示例中的 <code class="font-mono">&lt;服务器地址&gt;</code> 请替换为实际可达主机名或 IP。
              </p>
              <p v-if="access.loopback_only" class="text-ink-3">
                当前仅绑定本机回环；跨设备访问请配置代理或修改 <code class="font-mono">ARCHIVE_CHANNEL_BIND_HOST</code> 后重启 Web。
              </p>
              <p v-if="access.dedicated_state === 'restart_required'" class="text-warn">
                端口配置已保存，独立监听在 Web 启动时绑定，重启服务后生效。
              </p>
              <p v-if="access.dedicated_state === 'listener_disabled'" class="text-warn">
                当前实例关闭了独立端口监听（<code class="font-mono">ARCHIVE_ENABLE_CHANNEL_PORTS=0</code>）。
              </p>
              <p v-if="access.dedicated_state === 'conflict'" class="text-danger">
                端口绑定失败：{{ access.error || "端口被其他进程占用" }}。
              </p>
              <p
                v-if="
                  access.restart_hint &&
                  access.dedicated_state !== 'restart_required' &&
                  access.dedicated_state !== 'conflict'
                "
                class="text-warn"
              >
                {{ access.restart_hint }}
              </p>
            </div>
          </template>
          <div v-else class="mt-2 text-[11px] text-ink-3">
            默认不分配独立端口，避免端口管理负担；仅在需要网络层隔离或防火墙按端口放行时在编辑页启用。
            <p v-if="access.restart_hint" class="mt-2 text-warn">{{ access.restart_hint }}</p>
          </div>
        </div>
      </div>

      <!-- Tabbed Integration Workbench -->
      <div class="wa-panel overflow-hidden">
        <div class="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-subtle/40 px-4 py-2.5">
          <div class="flex items-center gap-2">
            <Terminal class="h-4 w-4 text-accent" />
            <h3 class="text-xs font-semibold text-ink">调用示例与只读查询</h3>
            <span class="hidden font-mono text-[10.5px] text-ink-3 sm:inline">
              GET /health → /sources → /messages
            </span>
          </div>

          <div class="flex flex-wrap items-center gap-2">
            <!-- Endpoint Switcher when both are enabled -->
            <div
              v-if="mainEndpoint && dedicatedEndpoint && selectedLang !== 'psql'"
              class="inline-flex rounded-lg border border-line bg-surface p-0.5 text-[11px]"
            >
              <button
                type="button"
                class="rounded-md px-2 py-0.5 font-medium transition-colors"
                :class="selectedMode === 'main' ? 'bg-subtle text-ink' : 'text-ink-3 hover:text-ink-2'"
                @click="selectedMode = 'main'"
              >
                主端口
              </button>
              <button
                type="button"
                class="rounded-md px-2 py-0.5 font-medium transition-colors"
                :class="selectedMode === 'dedicated' ? 'bg-subtle text-ink' : 'text-ink-3 hover:text-ink-2'"
                @click="selectedMode = 'dedicated'"
              >
                独立端口
              </button>
            </div>

            <!-- Language Tabs -->
            <div class="inline-flex rounded-lg border border-line bg-surface p-0.5 text-[11px]">
              <button
                type="button"
                class="rounded-md px-2.5 py-0.5 font-medium transition-colors"
                :class="selectedLang === 'powershell' ? 'bg-accent text-accent-fg' : 'text-ink-2 hover:text-ink'"
                @click="selectedLang = 'powershell'"
              >
                PowerShell
              </button>
              <button
                type="button"
                class="rounded-md px-2.5 py-0.5 font-medium transition-colors"
                :class="selectedLang === 'curl' ? 'bg-accent text-accent-fg' : 'text-ink-2 hover:text-ink'"
                @click="selectedLang = 'curl'"
              >
                curl
              </button>
              <button
                type="button"
                class="rounded-md px-2.5 py-0.5 font-medium transition-colors"
                :class="selectedLang === 'psql' ? 'bg-accent text-accent-fg' : 'text-ink-2 hover:text-ink'"
                @click="selectedLang = 'psql'"
              >
                PostgreSQL
              </button>
            </div>
          </div>
        </div>

        <div class="space-y-3 p-4">
          <template v-if="selectedLang !== 'psql'">
            <template v-if="activeEndpoint && activeExamples">
              <div
                v-if="selectedMode === 'dedicated' && access.dedicated_state !== 'bound'"
                class="flex items-center gap-2 rounded-lg border border-warn/25 bg-warn/10 px-3 py-2 text-[11px] text-warn"
              >
                <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
                <span>独立端口尚未处于已绑定状态（{{ dedicatedStateLabel(access.dedicated_state) }}），绑定完成前请求将不可达。</span>
              </div>

              <CopyCodeBlock label="Base URL" :text="activeEndpoint.apiBase" />

              <CopyCodeBlock
                v-if="selectedLang === 'powershell'"
                :label="`PowerShell · ${selectedMode === 'dedicated' ? '独立端口 /v1' : '主端口共享'}`"
                :text="activeExamples.powershell"
              />
              <CopyCodeBlock
                v-else
                :label="`curl · ${selectedMode === 'dedicated' ? '独立端口 /v1' : '主端口共享'}`"
                :text="activeExamples.curl"
              />

              <div class="rounded-lg border border-info/20 bg-info/10 px-3 py-2 text-[11px] leading-relaxed text-info">
                {{ activeExamples.responseNote }} {{ activeExamples.paginationNote }}
              </div>
            </template>

            <div v-else class="py-6 text-center text-xs text-ink-3">
              当前通道未启用任何 HTTP 只读入口，请先在编辑页开启主端口共享或独立端口。
            </div>
          </template>

          <template v-else>
            <div class="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-ink-2">
              <span class="inline-flex items-center gap-1.5">
                <Database class="h-3.5 w-3.5 text-accent" />
                只读角色：<code class="font-mono text-ink">{{ channel.db_access?.role || "未创建" }}</code>
              </span>
              <span>Schema：<code class="font-mono text-ink">{{ channel.db_access?.schema_name || `channel_${channel.id}` }}</code></span>
              <span>视图：<code class="font-mono text-ink">v_messages / v_sources</code></span>
            </div>
            <CopyCodeBlock label="psql 只读查询（环境变量占位符）" :text="dbExample" wrap />
          </template>
        </div>
      </div>

      <div class="flex items-start gap-2 rounded-xl border border-line bg-subtle/50 px-3.5 py-2.5 text-[11px] text-ink-3">
        <AlertTriangle class="mt-0.5 h-3.5 w-3.5 shrink-0" />
        <span>
          示例仅包含占位符，绝不写入真实凭据。端口分配、Web 监听绑定与客户端网络可达是三个独立状态；独立端口变更后需重启 Web 进程生效。
        </span>
      </div>
    </template>
  </div>
</template>
