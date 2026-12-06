<script setup lang="ts">
import { computed } from "vue";
import type { Run } from "../../types";
import { runScheduleWait } from "../../runs";

const props = defineProps<{
  run: Pick<Run, "trigger_type" | "started_at" | "created_at" | "scheduled_for">;
}>();

// One derived wait per row; callers only merge their own typography classes.
const wait = computed(() => runScheduleWait(props.run));
</script>

<template>
  <span v-if="wait" class="tabular" :title="wait.title">调度等待 {{ wait.label }}</span>
</template>
