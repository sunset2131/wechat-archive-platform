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
  if (kind === "success") return "text-inverse-primary";
  if (kind === "error") return "text-error-container dark:text-error";
  if (kind === "warning") return "text-warning-container dark:text-warning";
  return "text-info-container dark:text-info";
}
</script>

<template>
  <div
    class="pointer-events-none fixed bottom-20 left-1/2 z-[90] flex w-full max-w-md -translate-x-1/2 flex-col gap-2.5 px-4 lg:bottom-6 lg:left-auto lg:right-6 lg:translate-x-0 lg:px-0"
    aria-live="polite"
    role="region"
    aria-label="系统通知"
  >
    <TransitionGroup name="m3-snackbar">
      <div
        v-for="item in ui.toasts"
        :key="item.id"
        class="pointer-events-auto flex items-start gap-3 rounded-[16px] bg-inverse-surface px-4 py-3 text-inverse-on-surface shadow-m3-3"
      >
        <component
          :is="iconOf(item.kind)"
          class="mt-0.5 h-4 w-4 shrink-0"
          :class="accentOf(item.kind)"
        />
        <div class="min-w-0 flex-1">
          <div class="text-[13px] font-semibold leading-snug">{{ item.title }}</div>
          <div
            v-if="item.detail"
            class="mt-0.5 break-words text-[12px] leading-relaxed opacity-85"
          >
            {{ item.detail }}
          </div>
        </div>
        <button
          type="button"
          class="-mr-1 -mt-0.5 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full opacity-75 transition-all hover:bg-inverse-on-surface/15 hover:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inverse-primary"
          aria-label="关闭通知"
          @click="ui.dismissToast(item.id)"
        >
          <X class="h-3.5 w-3.5" />
        </button>
      </div>
    </TransitionGroup>
  </div>
</template>
