<script setup lang="ts">
import { Check, Loader2, Minus } from "lucide-vue-next";

const props = withDefaults(
  defineProps<{
    modelValue: boolean;
    disabled?: boolean;
    busy?: boolean;
    ariaLabel?: string;
    size?: "sm" | "md";
  }>(),
  {
    disabled: false,
    busy: false,
    ariaLabel: undefined,
    size: "md",
  },
);

const emit = defineEmits<{
  "update:modelValue": [value: boolean];
  toggle: [nextValue: boolean];
}>();

function handleClick() {
  if (props.disabled || props.busy) return;
  const next = !props.modelValue;
  emit("update:modelValue", next);
  emit("toggle", next);
}
</script>

<template>
  <button
    type="button"
    role="switch"
    :aria-checked="modelValue"
    :aria-busy="busy || undefined"
    :aria-label="ariaLabel"
    :disabled="disabled || busy"
    class="group relative inline-flex shrink-0 cursor-pointer items-center rounded-full border-2 outline-none transition-all duration-200 focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 focus-visible:ring-offset-surface disabled:cursor-not-allowed disabled:opacity-45"
    :class="[
      size === 'sm' ? 'h-6 w-11' : 'h-7 w-[50px]',
      modelValue
        ? 'border-primary bg-primary'
        : 'border-outline bg-surface-highest hover:border-on-surface-variant',
    ]"
    @click="handleClick"
  >
    <span
      class="pointer-events-none inline-flex items-center justify-center rounded-full transition-all duration-200"
      :style="{ transitionTimingFunction: 'var(--md-motion-spatial)' }"
      :class="[
        size === 'sm'
          ? modelValue
            ? 'h-[18px] w-[18px] translate-x-[21px] bg-on-primary text-primary shadow-m3-1'
            : 'h-[14px] w-[14px] translate-x-[3px] bg-outline text-surface-lowest group-hover:bg-on-surface-variant'
          : modelValue
            ? 'h-[22px] w-[22px] translate-x-[23px] bg-on-primary text-primary shadow-m3-1'
            : 'h-[16px] w-[16px] translate-x-[4px] bg-outline text-surface-lowest group-hover:bg-on-surface-variant',
      ]"
    >
      <Loader2 v-if="busy" class="h-3 w-3 animate-spin" />
      <Check v-else-if="modelValue" class="h-3 w-3 stroke-[2.8]" />
      <Minus v-else class="h-2.5 w-2.5 stroke-[2.5] opacity-80" />
    </span>
  </button>
</template>
