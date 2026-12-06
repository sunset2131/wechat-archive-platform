<script setup lang="ts">
import { computed } from "vue";
import { Filter } from "lucide-vue-next";
import { MESSAGE_FILTER_RULES_SUMMARY, MESSAGE_QUERY_PARAMS } from "../access";

const props = withDefaults(
  defineProps<{
    requireChannelId?: boolean;
  }>(),
  {
    requireChannelId: false,
  },
);

const requiredParams = computed(() =>
  props.requireChannelId
    ? [
        {
          name: "channel_id",
          type: "integer（必填）",
          description: "目标通道 ID（来自 GET /channels）；Reader API 额外要求显式指定通道。",
        },
        {
          name: "conversation_id",
          type: "integer（必填）",
          description: "白名单会话 ID（来自 GET /sources?channel_id=...）。",
        },
      ]
    : [
        {
          name: "conversation_id",
          type: "integer（必填）",
          description: "白名单会话 ID（来自 GET /sources）。",
        },
      ],
);

const allParams = computed(() => [...requiredParams.value, ...MESSAGE_QUERY_PARAMS]);
</script>

<template>
  <div class="overflow-hidden rounded-[18px] border border-outline-variant/55 bg-surface-low/65">
    <div class="flex flex-wrap items-center justify-between gap-2 border-b border-outline-variant/45 bg-surface-low px-4 py-2.5">
      <div class="flex items-center gap-2">
        <Filter class="h-3.5 w-3.5 text-primary" />
        <span class="text-[12.5px] font-semibold text-on-surface">
          GET /messages 筛选与翻页参数
        </span>
      </div>
      <span class="rounded-full bg-surface-container px-2.5 py-0.5 font-mono text-[10.5px] font-semibold text-on-surface-variant">
        多条件 AND · limit 1–200（默认 50）
      </span>
    </div>

    <div class="divide-y divide-outline-variant/40">
      <div
        v-for="item in allParams"
        :key="item.name"
        class="grid gap-1 px-4 py-2.5 text-[12px] sm:grid-cols-[170px_135px_minmax(0,1fr)] sm:items-baseline sm:gap-3"
      >
        <code class="font-mono font-semibold text-on-surface">{{ item.name }}</code>
        <span class="font-mono text-[11px] text-on-surface-variant">{{ item.type }}</span>
        <span class="leading-relaxed text-on-surface-variant">{{ item.description }}</span>
      </div>
    </div>

    <div class="border-t border-outline-variant/45 bg-surface-container/60 px-4 py-2.5 text-[11.5px] leading-relaxed text-on-surface-variant">
      {{ MESSAGE_FILTER_RULES_SUMMARY }}
    </div>
  </div>
</template>
