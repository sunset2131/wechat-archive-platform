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
  <div class="overflow-hidden rounded-xl border border-line bg-subtle/70">
    <div class="flex items-center justify-between gap-2 border-b border-line px-3 py-1.5">
      <span class="font-mono text-[11px] font-medium text-ink-2">{{ label || "代码片段" }}</span>
      <div class="flex items-center gap-1">
        <button type="button" class="wa-btn-ghost px-2 py-1 text-[11px]" @click="selectAll">
          <MousePointerClick class="h-3 w-3" />
          全选
        </button>
        <button type="button" class="wa-btn-ghost px-2 py-1 text-[11px]" @click="copy">
          <Check v-if="state === 'copied'" class="h-3.5 w-3.5 text-ok" />
          <TriangleAlert v-else-if="state === 'failed'" class="h-3.5 w-3.5 text-warn" />
          <Copy v-else class="h-3.5 w-3.5" />
          {{ state === "copied" ? "已复制" : state === "failed" ? "请按 Ctrl+C" : "复制" }}
        </button>
      </div>
    </div>
    <pre
      ref="codeRef"
      class="select-text overflow-x-auto px-3.5 py-2.5 font-mono text-[11.5px] leading-relaxed text-ink scroll-thin"
      :class="wrap ? 'whitespace-pre-wrap break-all' : ''"
    >{{ text }}</pre>
    <div
      v-if="state === 'failed'"
      class="border-t border-warn/25 bg-warn/10 px-3 py-1.5 text-[11px] text-warn"
    >
      当前环境限制剪贴板访问，文本已自动选中，请直接按 Ctrl+C / ⌘C 复制。
    </div>
  </div>
</template>
