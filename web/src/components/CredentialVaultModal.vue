<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from "vue";
import { Check, Copy, KeyRound, ShieldAlert } from "lucide-vue-next";
import { copyText, selectElement } from "../clipboard";

const props = defineProps<{
  open: boolean;
  title?: string;
  token?: string | null;
  dbRole?: string | null;
  dbPassword?: string | null;
  dbSchema?: string | null;
  channelId?: number | null;
  wide?: boolean;
}>();

const emit = defineEmits<{ close: [] }>();

const dialog = ref<HTMLDialogElement | null>(null);
const tokenEl = ref<HTMLElement | null>(null);
const roleEl = ref<HTMLElement | null>(null);
const passwordEl = ref<HTMLElement | null>(null);
const copied = ref<"token" | "db" | "role" | "">("");
const failed = ref<"token" | "db" | "role" | "">("");
let feedbackTimer: number | undefined;

const schema = computed(
  () => props.dbSchema || (props.channelId ? `channel_${props.channelId}` : "channel_<id>"),
);

async function copy(kind: "token" | "db" | "role", text: string, element: HTMLElement | null) {
  const ok = await copyText(text);
  if (ok) {
    copied.value = kind;
    failed.value = "";
  } else {
    failed.value = kind;
    copied.value = "";
    selectElement(element);
  }
  window.clearTimeout(feedbackTimer);
  feedbackTimer = window.setTimeout(() => {
    if (copied.value === kind) copied.value = "";
    if (failed.value === kind) failed.value = "";
  }, 3000);
}

function close() {
  window.clearTimeout(feedbackTimer);
  copied.value = "";
  failed.value = "";
  emit("close");
}

watch(
  [() => props.open, dialog],
  ([open, element]) => {
    if (!open) window.clearTimeout(feedbackTimer);
    if (!element) return;
    copied.value = "";
    failed.value = "";
    if (open && !element.open) element.showModal();
    if (!open && element.open) element.close();
  },
  { flush: "post" },
);

onUnmounted(() => window.clearTimeout(feedbackTimer));
</script>

<template>
  <dialog
    ref="dialog"
    class="m-auto w-full bg-transparent p-4 backdrop:bg-black/55 backdrop:backdrop-blur-[2px]"
    :class="wide ? 'max-w-4xl' : 'max-w-2xl'"
    :aria-label="title || '一次性凭据保险箱'"
    @cancel.prevent
  >
    <div class="flex max-h-[90vh] flex-col overflow-hidden rounded-2xl border border-line bg-elevated text-ink shadow-modal">
      <!-- Header -->
      <div class="flex items-start justify-between gap-3 border-b border-line bg-surface px-5 py-4">
        <div class="flex items-start gap-3">
          <div class="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-accent/25 bg-accent/10 text-accent">
            <KeyRound class="h-4 w-4" />
          </div>
          <div>
            <h3 class="text-sm font-semibold text-ink">{{ title || "一次性凭据保险箱" }}</h3>
            <p class="mt-0.5 text-xs text-ink-2">
              明文凭据仅在此刻展示一次，关闭后无法找回。请先复制并妥善保存。
            </p>
          </div>
        </div>
      </div>

      <!-- Scrollable Body -->
      <div class="flex-1 space-y-4 overflow-y-auto p-5 scroll-thin">
        <!-- API Token Block -->
        <div
          v-if="token"
          class="rounded-xl border border-accent/30 bg-accent/10 p-3.5"
        >
          <div class="flex items-center justify-between gap-2">
            <span class="text-xs font-semibold text-ink">通道 API Token</span>
            <button
              type="button"
              class="wa-btn-primary px-2.5 py-1 text-[11px]"
              @click="copy('token', token, tokenEl)"
            >
              <Check v-if="copied === 'token'" class="h-3.5 w-3.5" />
              <Copy v-else class="h-3.5 w-3.5" />
              {{ copied === "token" ? "已复制" : "复制 Token" }}
            </button>
          </div>
          <pre
            ref="tokenEl"
            class="mt-2 select-all break-all whitespace-pre-wrap rounded-lg border border-accent/20 bg-surface px-3 py-2 font-mono text-xs text-ink"
          >{{ token }}</pre>
          <div v-if="failed === 'token'" class="mt-2 text-[11px] text-warn">
            剪贴板受限，Token 已自动选中，请按 Ctrl+C / ⌘C 手动复制。
          </div>
          <p class="mt-2 text-[11px] text-ink-2">
            请求头：<code class="font-mono text-ink">X-Channel-Token</code>（主端口共享与独立端口通用）。
          </p>
        </div>

        <!-- PostgreSQL Read-only Role Block -->
        <div
          v-if="dbRole || dbPassword"
          class="rounded-xl border border-line bg-subtle/60 p-3.5"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span class="text-xs font-semibold text-ink">PostgreSQL 只读凭据</span>
            <div class="flex items-center gap-1.5">
              <button
                type="button"
                class="wa-btn px-2 py-1 text-[11px]"
                @click="copy('role', dbRole || '', roleEl)"
              >
                <Check v-if="copied === 'role'" class="h-3 w-3 text-ok" />
                <Copy v-else class="h-3 w-3" />
                {{ copied === "role" ? "已复制角色" : "复制角色名" }}
              </button>
              <button
                type="button"
                class="wa-btn px-2 py-1 text-[11px]"
                @click="copy('db', dbPassword || '', passwordEl)"
              >
                <Check v-if="copied === 'db'" class="h-3 w-3 text-ok" />
                <Copy v-else class="h-3 w-3" />
                {{ copied === "db" ? "已复制密码" : "复制密码" }}
              </button>
            </div>
          </div>

          <div class="mt-2.5 grid gap-2.5 sm:grid-cols-2">
            <div class="rounded-lg border border-line bg-surface px-3 py-2">
              <div class="text-[10px] uppercase tracking-wider text-ink-3">角色名</div>
              <pre ref="roleEl" class="mt-0.5 select-all break-all whitespace-pre-wrap font-mono text-xs text-ink">{{ dbRole || "—" }}</pre>
            </div>
            <div class="rounded-lg border border-line bg-surface px-3 py-2">
              <div class="text-[10px] uppercase tracking-wider text-ink-3">密码</div>
              <pre ref="passwordEl" class="mt-0.5 select-all break-all whitespace-pre-wrap font-mono text-xs text-ink">{{ dbPassword || "—" }}</pre>
            </div>
          </div>

          <div v-if="failed === 'db' || failed === 'role'" class="mt-2 text-[11px] text-warn">
            剪贴板受限，文本已选中，请按 Ctrl+C / ⌘C 复制。
          </div>
          <p class="mt-2 text-[11px] text-ink-3">
            授权视图：<code class="font-mono">{{ schema }}.v_messages</code> /
            <code class="font-mono">{{ schema }}.v_sources</code>
          </p>
        </div>

        <div class="flex items-start gap-2 rounded-xl border border-warn/25 bg-warn/10 px-3.5 py-2.5 text-[11px] text-warn">
          <ShieldAlert class="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>
            若为轮换操作，旧凭据已立即失效。关闭本窗口后，可随时在通道「API 接入」页查看地址和占位符调用示例。
          </span>
        </div>

        <div v-if="$slots.default" class="border-t border-line pt-4">
          <slot />
        </div>
      </div>

      <!-- Footer -->
      <div class="flex items-center justify-end border-t border-line bg-surface px-5 py-3">
        <button type="button" class="wa-btn-primary" @click="close">
          我已妥善保存，关闭窗口
        </button>
      </div>
    </div>
  </dialog>
</template>
