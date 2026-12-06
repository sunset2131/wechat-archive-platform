<script setup lang="ts">
import { AlertCircle, CheckCircle2, Info, TriangleAlert, X } from "lucide-vue-next";
import { useUi, type ToastKind } from "../../stores/ui";

const ui = useUi();

function iconOf(kind: ToastKind) {
  if (kind === "success") return CheckCircle2;
  if (kind === "error") return AlertCircle;
  if (kind === "warning") return TriangleAlert;
  return Info;
}

function accentOf(kind: ToastKind) {
  if (kind === "success") return "text-ok";
  if (kind === "error") return "text-danger";
  if (kind === "warning") return "text-warn";
  return "text-info";
}
</script>

<template>
  <div
    class="pointer-events-none fixed bottom-4 right-4 z-[90] flex w-full max-w-sm flex-col gap-2 px-4 sm:px-0"
    aria-live="polite"
  >
    <TransitionGroup name="toast">
      <div
        v-for="item in ui.toasts"
        :key="item.id"
        class="pointer-events-auto flex items-start gap-2.5 rounded-xl border border-line bg-elevated/95 p-3 shadow-popover backdrop-blur"
      >
        <component :is="iconOf(item.kind)" class="mt-0.5 h-4 w-4 shrink-0" :class="accentOf(item.kind)" />
        <div class="min-w-0 flex-1">
          <div class="text-xs font-medium text-ink">{{ item.title }}</div>
          <div v-if="item.detail" class="mt-0.5 break-words text-[11px] leading-relaxed text-ink-2">
            {{ item.detail }}
          </div>
        </div>
        <button
          type="button"
          class="rounded-md p-0.5 text-ink-3 transition-colors hover:bg-subtle hover:text-ink"
          aria-label="关闭通知"
          @click="ui.dismissToast(item.id)"
        >
          <X class="h-3.5 w-3.5" />
        </button>
      </div>
    </TransitionGroup>
  </div>
</template>
