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
    class="m-auto w-full bg-transparent p-4 backdrop:bg-scrim/55 backdrop:backdrop-blur-[2px]"
    :class="wide ? 'max-w-4xl' : 'max-w-2xl'"
    :aria-label="title || '一次性凭据保险箱'"
    @cancel.prevent
  >
    <div
      class="flex max-h-[90vh] flex-col overflow-hidden rounded-[28px] bg-surface-high text-on-surface shadow-m3-4"
    >
      <!-- Header -->
      <div class="flex items-start gap-3.5 border-b border-outline-variant/60 bg-surface-low px-6 py-5">
        <div
          class="flex h-11 w-11 shrink-0 items-center justify-center rounded-[16px] bg-primary-container text-on-primary-container"
        >
          <KeyRound class="h-5 w-5" />
        </div>
        <div class="min-w-0">
          <h3 class="md-headline-sm text-on-surface">{{ title || "一次性凭据保险箱" }}</h3>
          <p class="md-body-sm mt-1 text-on-surface-variant">
            明文凭据仅在此刻展示一次，关闭后无法再次找回。请先复制并妥善保存。
          </p>
        </div>
      </div>

      <!-- Scrollable Body -->
      <div class="flex-1 space-y-4 overflow-y-auto bg-surface p-6 scroll-thin">
        <!-- API Token Block -->
        <div
          v-if="token"
          class="rounded-[20px] bg-primary-container/65 p-4 text-on-primary-container"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span class="md-title-sm">通道 API Token</span>
            <button
              type="button"
              class="md-btn-filled md-btn-sm"
              @click="copy('token', token, tokenEl)"
            >
              <Check v-if="copied === 'token'" class="h-3.5 w-3.5" />
              <Copy v-else class="h-3.5 w-3.5" />
              {{ copied === "token" ? "已复制" : "复制 Token" }}
            </button>
          </div>
          <pre
            ref="tokenEl"
            class="mt-3 select-all whitespace-pre-wrap break-all rounded-[14px] bg-surface-lowest px-4 py-3 font-mono text-[12.5px] font-medium text-on-surface shadow-m3-1"
          >{{ token }}</pre>
          <div
            v-if="failed === 'token'"
            class="mt-2.5 rounded-[12px] bg-warning-container px-3 py-1.5 text-[11.5px] font-medium text-on-warning-container"
          >
            剪贴板受限，Token 已自动选中，请按 Ctrl+C / ⌘C 手动复制。
          </div>
          <p class="mt-2.5 text-[12px] opacity-85">
            请求头：<code class="font-mono font-semibold">X-Channel-Token</code>（主端口共享与独立端口通用）。
          </p>
        </div>

        <!-- PostgreSQL Read-only Role Block -->
        <div
          v-if="dbRole || dbPassword"
          class="rounded-[20px] bg-surface-container p-4"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <span class="md-title-sm text-on-surface">PostgreSQL 只读凭据</span>
            <div class="flex items-center gap-1.5">
              <button
                type="button"
                class="md-btn-tonal md-btn-sm"
                @click="copy('role', dbRole || '', roleEl)"
              >
                <Check v-if="copied === 'role'" class="h-3.5 w-3.5 text-success" />
                <Copy v-else class="h-3.5 w-3.5" />
                {{ copied === "role" ? "已复制角色" : "复制角色名" }}
              </button>
              <button
                type="button"
                class="md-btn-tonal md-btn-sm"
                @click="copy('db', dbPassword || '', passwordEl)"
              >
                <Check v-if="copied === 'db'" class="h-3.5 w-3.5 text-success" />
                <Copy v-else class="h-3.5 w-3.5" />
                {{ copied === "db" ? "已复制密码" : "复制密码" }}
              </button>
            </div>
          </div>

          <div class="mt-3 grid gap-3 sm:grid-cols-2">
            <div class="rounded-[14px] bg-surface-lowest px-3.5 py-2.5">
              <div class="md-label-sm text-on-surface-variant">角色名</div>
              <pre
                ref="roleEl"
                class="mt-1 select-all whitespace-pre-wrap break-all font-mono text-[12.5px] font-semibold text-on-surface"
              >{{ dbRole || "—" }}</pre>
            </div>
            <div class="rounded-[14px] bg-surface-lowest px-3.5 py-2.5">
              <div class="md-label-sm text-on-surface-variant">密码</div>
              <pre
                ref="passwordEl"
                class="mt-1 select-all whitespace-pre-wrap break-all font-mono text-[12.5px] font-semibold text-on-surface"
              >{{ dbPassword || "—" }}</pre>
            </div>
          </div>

          <div
            v-if="failed === 'db' || failed === 'role'"
            class="mt-2.5 rounded-[12px] bg-warning-container px-3 py-1.5 text-[11.5px] font-medium text-on-warning-container"
          >
            剪贴板受限，文本已自动选中，请按 Ctrl+C / ⌘C 复制。
          </div>
          <p class="mt-2.5 text-[12px] text-on-surface-variant">
            授权视图：<code class="font-mono text-on-surface">{{ schema }}.v_messages</code> /
            <code class="font-mono text-on-surface">{{ schema }}.v_sources</code>
          </p>
        </div>

        <div
          class="flex items-start gap-2.5 rounded-[16px] bg-warning-container px-4 py-3 text-[12px] font-medium text-on-warning-container"
        >
          <ShieldAlert class="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            若为轮换操作，旧凭据已立即失效。关闭本窗口后，可随时在通道「API 接入」页查看地址与占位符调用示例。
          </span>
        </div>

        <div v-if="$slots.default" class="border-t border-outline-variant/50 pt-4">
          <slot />
        </div>
      </div>

      <!-- Footer -->
      <div class="flex items-center justify-end border-t border-outline-variant/60 bg-surface-low px-6 py-4">
        <button type="button" class="md-btn-filled" @click="close">
          我已妥善保存，关闭窗口
        </button>
      </div>
    </div>
  </dialog>
</template>
