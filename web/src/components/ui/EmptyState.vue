<script setup lang="ts">
import type { Component } from "vue";

defineProps<{
  icon?: Component;
  title: string;
  description?: string;
}>();
</script>

<template>
  <div class="flex flex-col items-center justify-center px-6 py-16 text-center">
    <div
      v-if="icon"
      class="mb-4 flex h-14 w-14 items-center justify-center rounded-[20px] bg-secondary-container/70 text-on-secondary-container"
    >
      <component :is="icon" class="h-6 w-6" />
    </div>
    <h4 class="md-title-md text-on-surface">{{ title }}</h4>
    <p v-if="description" class="md-body-sm mt-1.5 max-w-md text-on-surface-variant">
      {{ description }}
    </p>
    <div v-if="$slots.action" class="mt-5 flex flex-wrap items-center justify-center gap-2">
      <slot name="action" />
    </div>
  </div>
</template>
