<script setup lang="ts">
import { computed } from "vue";
import { Loader2, Star } from "lucide-vue-next";
import MdTooltip from "./MdTooltip.vue";

const props = withDefaults(
  defineProps<{
    active: boolean;
    channelName: string;
    busy?: boolean;
    disabled?: boolean;
    variant?: "icon" | "pill";
  }>(),
  {
    busy: false,
    disabled: false,
    variant: "icon",
  },
);

const emit = defineEmits<{
  toggle: [];
}>();

const ariaLabel = computed(() =>
  props.active ? `取消收藏通道 ${props.channelName}` : `收藏通道 ${props.channelName}`,
);

const tooltipText = computed(() =>
  props.busy
    ? "正在更新收藏状态..."
    : props.active
      ? "已收藏置顶，点击取消收藏"
      : "收藏并置顶此通道",
);

function onClick() {
  if (props.busy || props.disabled) return;
  emit("toggle");
}
</script>

<template>
  <MdTooltip
    v-slot="{ describedBy }"
    :text="tooltipText"
    :disabled="busy || disabled"
  >
    <button
      type="button"
      :aria-pressed="active ? 'true' : 'false'"
      :aria-busy="busy ? 'true' : undefined"
      :aria-label="ariaLabel"
      :aria-describedby="describedBy"
      :disabled="busy || disabled"
      :class="
        variant === 'pill'
          ? [
              'md-btn-sm',
              active
                ? 'md-btn-base bg-warning-container text-on-warning-container hover:brightness-[0.96] dark:hover:brightness-[1.12]'
                : 'md-btn-subtle',
            ]
          : [
              'md-icon-btn h-8 w-8',
              active
                ? 'bg-warning-container/85 text-warning hover:bg-warning-container hover:text-on-warning-container'
                : 'text-on-surface-variant hover:text-warning',
            ]
      "
      @click.stop.prevent="onClick"
    >
      <Loader2 v-if="busy" class="h-3.5 w-3.5 animate-spin" />
      <Star
        v-else
        class="h-3.5 w-3.5 transition-transform duration-150"
        :class="active ? 'fill-current scale-105' : ''"
      />
      <span v-if="variant === 'pill'">{{ active ? "已收藏" : "收藏" }}</span>
    </button>
  </MdTooltip>
</template>
