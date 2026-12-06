<script setup lang="ts">
import { onUnmounted, ref } from "vue";
import { Check, Copy, MousePointerClick, TriangleAlert } from "lucide-vue-next";
import { copyText, selectElement } from "../../clipboard";

const props = defineProps<{
  text: string;
  label?: string;
  wrap?: boolean;
}>();

const codeRef = ref<HTMLElement | null>(null);
const state = ref<"idle" | "copied" | "failed">("idle");
let timer: number | undefined;

function resetSoon() {
  window.clearTimeout(timer);
  timer = window.setTimeout(() => {
    state.value = "idle";
  }, 2600);
}

async function copy() {
  const ok = await copyText(props.text);
  if (ok) {
    state.value = "copied";
  } else {
    state.value = "failed";
    selectElement(codeRef.value);
  }
  resetSoon();
}

function selectAll() {
  if (selectElement(codeRef.value)) {
    state.value = "failed";
    resetSoon();
  }
}

onUnmounted(() => window.clearTimeout(timer));
</script>

<template>
  <div class="overflow-hidden rounded-[18px] border border-outline-variant/60 bg-surface-container">
    <div class="flex items-center justify-between gap-2 border-b border-outline-variant/50 bg-surface-low/80 px-3.5 py-2">
      <span class="truncate font-mono text-[11.5px] font-semibold text-on-surface-variant">
        {{ label || "代码片段" }}
      </span>
      <div class="flex shrink-0 items-center gap-1">
        <button
          type="button"
          class="md-btn-text md-btn-sm text-on-surface-variant hover:text-on-surface"
          @click="selectAll"
        >
          <MousePointerClick class="h-3.5 w-3.5" />
          全选
        </button>
        <button
          type="button"
          class="md-btn-tonal md-btn-sm"
          @click="copy"
        >
          <Check v-if="state === 'copied'" class="h-3.5 w-3.5 text-success" />
          <TriangleAlert v-else-if="state === 'failed'" class="h-3.5 w-3.5 text-warning" />
          <Copy v-else class="h-3.5 w-3.5" />
          {{ state === "copied" ? "已复制" : state === "failed" ? "请按 Ctrl+C" : "复制" }}
        </button>
      </div>
    </div>
    <pre
      ref="codeRef"
      class="select-text overflow-x-auto bg-surface-lowest/70 px-4 py-3 font-mono text-[12px] leading-relaxed text-on-surface scroll-thin"
      :class="wrap ? 'whitespace-pre-wrap break-all' : ''"
    >{{ text }}</pre>
    <div
      v-if="state === 'failed'"
      class="flex items-center gap-2 border-t border-warning/20 bg-warning-container px-3.5 py-2 text-[11.5px] font-medium text-on-warning-container"
    >
      <TriangleAlert class="h-3.5 w-3.5 shrink-0" />
      <span>当前环境限制剪贴板访问，文本已自动选中，请直接按 Ctrl+C / ⌘C 复制。</span>
    </div>
  </div>
</template>
