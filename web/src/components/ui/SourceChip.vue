<script setup lang="ts">
import { computed } from "vue";
import {
  resolvedSourceBadge,
  resolvedSourceLabel,
  type ResolvedAccountSource,
} from "../../source";

const props = defineProps<{ source: ResolvedAccountSource }>();

const label = computed(() => resolvedSourceBadge(props.source));
const fullLabel = computed(() => `来源：${resolvedSourceLabel(props.source)}`);
const tone = computed(() =>
  props.source === "mobile_office"
    ? "bg-tertiary-container text-on-tertiary-container"
    : props.source === "wechat"
      ? "bg-secondary-container text-on-secondary-container"
      : "bg-surface-high text-on-surface-variant",
);
</script>

<template>
  <span
    class="inline-flex h-[20px] shrink-0 items-center rounded-[8px] px-1.5 text-[10.5px] font-semibold leading-none"
    :class="tone"
    :title="fullLabel"
    :aria-label="fullLabel"
    data-testid="channel-source-chip"
  >
    {{ label }}
  </span>
</template>
