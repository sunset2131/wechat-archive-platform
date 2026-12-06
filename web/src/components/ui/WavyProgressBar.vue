<script setup lang="ts">
import { computed } from "vue";
import type { SemanticTone } from "../../api";

const props = withDefaults(
  defineProps<{
    percent?: number;
    indeterminate?: boolean;
    wavy?: boolean;
    tone?: SemanticTone | "primary";
    ariaLabel?: string;
  }>(),
  {
    percent: 0,
    indeterminate: false,
    wavy: false,
    tone: "primary",
    ariaLabel: "进度",
  },
);

const clamped = computed(() => Math.min(100, Math.max(0, Math.round(props.percent))));

const strokeClass = computed(() => {
  if (props.tone === "success") return "text-success";
  if (props.tone === "warning") return "text-warning";
  if (props.tone === "danger") return "text-error";
  if (props.tone === "info") return "text-info";
  if (props.tone === "neutral") return "text-on-surface-variant";
  return "text-primary";
});

const fillClass = computed(() => {
  if (props.tone === "success") return "bg-success";
  if (props.tone === "warning") return "bg-warning";
  if (props.tone === "danger") return "bg-error";
  if (props.tone === "info") return "bg-info";
  if (props.tone === "neutral") return "bg-on-surface-variant";
  return "bg-primary";
});

const trackClass = computed(() => {
  if (props.tone === "success") return "bg-success-container/75";
  if (props.tone === "warning") return "bg-warning-container/75";
  if (props.tone === "danger") return "bg-error-container/75";
  if (props.tone === "info") return "bg-info-container/75";
  return "bg-secondary-container/80";
});

// Seamless repeating sine wave SVG path (period = 28px, viewBox height = 10)
const wavePath =
  "M 0 5 Q 7 0.8 14 5 T 28 5 T 42 5 T 56 5 T 70 5 T 84 5 T 98 5 T 112 5 T 126 5 T 140 5 T 154 5 T 168 5 T 182 5 T 196 5 T 210 5 T 224 5 T 238 5 T 252 5 T 266 5 T 280 5 T 294 5 T 308 5 T 322 5 T 336 5 T 350 5 T 364 5 T 378 5 T 392 5 T 406 5 T 420 5 T 434 5 T 448 5 T 462 5 T 476 5 T 490 5 T 504 5 T 518 5 T 532 5 T 546 5 T 560 5 T 574 5 T 588 5 T 602 5 T 616 5 T 630 5 T 644 5 T 658 5 T 672 5 T 686 5 T 700 5 T 714 5 T 728 5 T 742 5 T 756 5 T 770 5 T 784 5 T 798 5 T 812 5 T 826 5 T 840 5 T 854 5 T 868 5 T 882 5 T 896 5 T 910 5 T 924 5 T 938 5 T 952 5 T 966 5 T 980 5 T 994 5 T 1008 5 T 1022 5 T 1036 5 T 1050 5 T 1064 5 T 1078 5 T 1092 5 T 1106 5 T 1120 5";
</script>

<template>
  <div
    class="relative flex h-3 w-full items-center"
    role="progressbar"
    :aria-valuenow="indeterminate ? undefined : clamped"
    aria-valuemin="0"
    aria-valuemax="100"
    :aria-label="ariaLabel"
  >
    <!-- Indeterminate Expressive Bar -->
    <template v-if="indeterminate">
      <div class="relative h-1.5 w-full overflow-hidden rounded-full" :class="trackClass">
        <div
          class="m3-indeterminate-animate h-full w-1/3 rounded-full"
          :class="fillClass"
        />
      </div>
    </template>

    <!-- Active Wavy Progress (M3 Expressive I/O 2026) -->
    <template v-else-if="wavy && clamped > 0 && clamped < 100">
      <div class="flex w-full items-center gap-1.5">
        <div
          class="relative h-3 shrink-0 overflow-hidden transition-[width] duration-300"
          :style="{ width: `${clamped}%` }"
        >
          <svg
            class="m3-wave-animate h-3 w-[1120px] max-w-none"
            :class="strokeClass"
            viewBox="0 0 1120 10"
            fill="none"
            preserveAspectRatio="none"
            aria-hidden="true"
          >
            <path
              :d="wavePath"
              stroke="currentColor"
              stroke-width="3.2"
              stroke-linecap="round"
            />
          </svg>
        </div>
        <div class="relative h-1.5 min-w-0 flex-1 overflow-hidden rounded-full" :class="trackClass">
          <span
            class="absolute right-0.5 top-1/2 h-1 w-1 -translate-y-1/2 rounded-full"
            :class="fillClass"
          />
        </div>
      </div>
    </template>

    <!-- Standard Linear M3 Bar with Stop Indicator -->
    <template v-else>
      <div class="relative h-1.5 w-full overflow-hidden rounded-full" :class="trackClass">
        <div
          class="h-full rounded-full transition-all duration-300"
          :class="fillClass"
          :style="{ width: `${clamped}%` }"
        />
        <span
          v-if="clamped < 100"
          class="absolute right-0.5 top-1/2 h-1 w-1 -translate-y-1/2 rounded-full"
          :class="fillClass"
        />
      </div>
    </template>
  </div>
</template>
