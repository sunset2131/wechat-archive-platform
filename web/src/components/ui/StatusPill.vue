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
    success: "border-ok/25 bg-ok/10 text-ok",
    warning: "border-warn/25 bg-warn/10 text-warn",
    danger: "border-danger/25 bg-danger/10 text-danger",
    info: "border-info/25 bg-info/10 text-info",
    neutral: "border-line bg-subtle text-ink-2",
  };
  const sizeClass =
    props.size === "xs" ? "px-1.5 py-0.5 text-[10px] gap-1" : "px-2 py-0.5 text-[11px] gap-1.5";
  return `${toneMap[props.tone]} ${sizeClass}`;
});

const dotClass = computed(() => {
  const map: Record<SemanticTone, string> = {
    success: "bg-ok",
    warning: "bg-warn",
    danger: "bg-danger",
    info: "bg-info",
    neutral: "bg-ink-3",
  };
  return map[props.tone];
});
</script>

<template>
  <span
    class="inline-flex shrink-0 items-center rounded-full border font-medium leading-none"
    :class="wrapperClass"
  >
    <span v-if="dot" class="relative flex h-1.5 w-1.5">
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
