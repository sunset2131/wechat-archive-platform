<script setup lang="ts">
import { computed } from "vue";
import { Layers } from "lucide-vue-next";
import type { Run } from "../../types";
import { runCollectionBatch, runCollectionBatchLabel } from "../../runs";

const props = defineProps<{
  run: Pick<Run, "collection_batch_id" | "collection_batch_size">;
}>();

const batch = computed(() => runCollectionBatch(props.run));
const label = computed(() => runCollectionBatchLabel(batch.value?.size));
const hint = computed(() => {
  const size = batch.value?.size;
  return size && size > 1
    ? `同账号合并批次：本批次共 ${size} 个通道共享一次账号采集，同一会话的新增量可能计入多个通道。`
    : "同账号合并批次：同一微信账号的多个通道共享一次账号采集，同一会话的新增量可能计入多个通道。";
});
</script>

<template>
  <span
    v-if="batch"
    class="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full bg-tertiary-container/80 px-2 py-[3px] text-[10.5px] font-semibold leading-none tracking-[0.01em] text-on-tertiary-container"
    :title="hint"
  >
    <Layers class="h-3 w-3 shrink-0" aria-hidden="true" />
    <span>{{ label }}</span>
  </span>
</template>
