<script setup lang="ts">
import type { Component } from "vue";

defineProps<{
  icon?: Component;
  title: string;
  description?: string;
}>();
</script>

<template>
  <div class="flex flex-col items-center justify-center px-6 py-14 text-center">
    <div
      v-if="icon"
      class="mb-3 flex h-11 w-11 items-center justify-center rounded-xl border border-line bg-subtle text-ink-3"
    >
      <component :is="icon" class="h-5 w-5" />
    </div>
    <h4 class="text-sm font-medium text-ink">{{ title }}</h4>
    <p v-if="description" class="mt-1 max-w-sm text-xs leading-relaxed text-ink-2">
      {{ description }}
    </p>
    <div v-if="$slots.action" class="mt-4">
      <slot name="action" />
    </div>
  </div>
</template>
