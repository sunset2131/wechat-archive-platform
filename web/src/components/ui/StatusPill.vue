<script setup lang="ts">
import { computed } from "vue";
import type { SemanticTone } from "../../api";

const props = withDefaults(
  defineProps<{
    tone?: SemanticTone;
    label: string;
    pulse?: boolean;
    dot?: boolean;
    size?: "xs" | "sm";
  }>(),
  {
    tone: "neutral",
    pulse: false,
    dot: true,
    size: "sm",
  },
);

const wrapperClass = computed(() => {
  const toneMap: Record<SemanticTone, string> = {
    success: "bg-success-container text-on-success-container",
    warning: "bg-warning-container text-on-warning-container",
    danger: "bg-error-container text-on-error-container",
    info: "bg-info-container text-on-info-container",
    neutral: "bg-surface-high text-on-surface-variant",
  };
  const sizeClass =
    props.size === "xs"
      ? "px-2 py-[3px] text-[11px] gap-1.5"
      : "px-2.5 py-1 text-[11.5px] gap-1.5";
  return `${toneMap[props.tone]} ${sizeClass}`;
});

const dotClass = computed(() => {
  const map: Record<SemanticTone, string> = {
    success: "bg-success",
    warning: "bg-warning",
    danger: "bg-error",
    info: "bg-info",
    neutral: "bg-on-surface-variant",
  };
  return map[props.tone];
});
</script>

<template>
  <span
    class="inline-flex shrink-0 items-center whitespace-nowrap rounded-full font-semibold leading-none tracking-[0.01em]"
    :class="wrapperClass"
  >
    <span v-if="dot" class="relative flex h-1.5 w-1.5 shrink-0">
      <span
        v-if="pulse"
        class="absolute inline-flex h-full w-full animate-ping rounded-full opacity-75"
        :class="dotClass"
      />
      <span class="relative inline-flex h-1.5 w-1.5 rounded-full" :class="dotClass" />
    </span>
    <span>{{ label }}</span>
  </span>
</template>
