<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { AlertCircle, Clock } from "lucide-vue-next";
import { validateDateTimeInZone } from "../dateTimePicker";
import {
  CUSTOM_BASE_TYPE_SENTINEL,
  MESSAGE_BASE_TYPE_OPTIONS,
  isPresetBaseType,
  type MessageFilterDraft,
  type SenderSuggestion,
} from "../messageFilters";
import { safeTimeZone, timeZoneDisplayLabel } from "../time";
import M3DateTimeField from "./ui/M3DateTimeField.vue";

const props = withDefaults(
  defineProps<{
    modelValue: MessageFilterDraft;
    timezone?: string | null;
    senderSuggestions?: SenderSuggestion[];
    disabled?: boolean;
    validationError?: string;
    compact?: boolean;
    idPrefix?: string;
  }>(),
  {
    timezone: undefined,
    senderSuggestions: () => [],
    disabled: false,
    validationError: "",
    compact: false,
    idPrefix: "msg-filter",
  },
);

const emit = defineEmits<{
  "update:modelValue": [value: MessageFilterDraft];
}>();

const customBaseTypeMode = ref(
  Boolean(props.modelValue.base_type && !isPresetBaseType(props.modelValue.base_type)),
);

watch(
  () => props.modelValue.base_type,
  (val) => {
    if (val && !isPresetBaseType(val)) {
      customBaseTypeMode.value = true;
    } else if (!val && !customBaseTypeMode.value) {
      customBaseTypeMode.value = false;
    }
  },
);

const resolvedTimeZone = computed(() => safeTimeZone(props.timezone));
const zoneDisplay = computed(() => timeZoneDisplayLabel(resolvedTimeZone.value));

const selectBaseTypeValue = computed(() => {
  if (customBaseTypeMode.value) return CUSTOM_BASE_TYPE_SENTINEL;
  return isPresetBaseType(props.modelValue.base_type)
    ? props.modelValue.base_type
    : CUSTOM_BASE_TYPE_SENTINEL;
});

const startPreview = computed(() => {
  if (!props.modelValue.start_time.trim()) return null;
  return validateDateTimeInZone(props.modelValue.start_time, resolvedTimeZone.value);
});

const endPreview = computed(() => {
  if (!props.modelValue.end_time.trim()) return null;
  return validateDateTimeInZone(props.modelValue.end_time, resolvedTimeZone.value);
});

const liveRangeError = computed(() => {
  const s = startPreview.value;
  const e = endPreview.value;
  if (!s || !e || !s.ok || !e.ok || s.empty || e.empty) return "";
  const startMs = Date.parse(s.iso);
  const endMs = Date.parse(e.iso);
  if (!Number.isNaN(startMs) && !Number.isNaN(endMs) && startMs >= endMs) {
    return "结束时间必须晚于开始时间（开始时间含边界，结束时间不含边界）";
  }
  return "";
});

const effectiveValidationError = computed(() => props.validationError || liveRangeError.value);

function updateField<K extends keyof MessageFilterDraft>(key: K, value: MessageFilterDraft[K]) {
  emit("update:modelValue", {
    ...props.modelValue,
    [key]: value,
  });
}

function onSelectBaseType(event: Event) {
  const value = (event.target as HTMLSelectElement).value;
  if (value === CUSTOM_BASE_TYPE_SENTINEL) {
    customBaseTypeMode.value = true;
    if (isPresetBaseType(props.modelValue.base_type)) {
      updateField("base_type", "");
    }
  } else {
    customBaseTypeMode.value = false;
    updateField("base_type", value);
  }
}

const senderDatalistId = computed(() => `${props.idPrefix}-sender-suggestions`);
</script>

<template>
  <div :class="compact ? 'space-y-3' : 'space-y-3.5'">
    <!-- Row 1: Keyword, Sender Username, Message Base Type -->
    <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      <div class="space-y-1">
        <label
          :for="`${idPrefix}-q`"
          class="block text-[11.5px] font-semibold text-on-surface-variant"
        >
          正文关键词（字面包含）
        </label>
        <input
          :id="`${idPrefix}-q`"
          type="text"
          class="md-input-sm"
          :value="modelValue.q"
          :disabled="disabled"
          placeholder="留空不限，按原文子串匹配"
          @input="updateField('q', ($event.target as HTMLInputElement).value)"
        />
      </div>

      <div class="space-y-1">
        <label
          :for="`${idPrefix}-sender`"
          class="block text-[11.5px] font-semibold text-on-surface-variant"
        >
          发送者用户名（精确匹配）
        </label>
        <input
          :id="`${idPrefix}-sender`"
          type="text"
          class="md-input-sm font-mono"
          :value="modelValue.sender_username"
          :disabled="disabled"
          :list="senderSuggestions.length ? senderDatalistId : undefined"
          placeholder="填写稳定用户名，如 wxid_..."
          @input="updateField('sender_username', ($event.target as HTMLInputElement).value)"
        />
        <datalist v-if="senderSuggestions.length" :id="senderDatalistId">
          <option
            v-for="item in senderSuggestions"
            :key="item.username"
            :value="item.username"
          >
            {{ item.displayName && item.displayName !== item.username ? `${item.displayName} (${item.username})` : item.username }}
          </option>
        </datalist>
      </div>

      <div class="space-y-1 sm:col-span-2 lg:col-span-1">
        <label
          :for="`${idPrefix}-type`"
          class="block text-[11.5px] font-semibold text-on-surface-variant"
        >
          消息类型（base_type）
        </label>
        <div class="flex items-center gap-2">
          <select
            :id="`${idPrefix}-type`"
            class="md-select min-w-0 flex-1"
            :value="selectBaseTypeValue"
            :disabled="disabled"
            @change="onSelectBaseType"
          >
            <option
              v-for="opt in MESSAGE_BASE_TYPE_OPTIONS"
              :key="opt.value"
              :value="opt.value"
            >
              {{ opt.label }}
            </option>
            <option :value="CUSTOM_BASE_TYPE_SENTINEL">自定义类型码...</option>
          </select>
          <input
            v-if="customBaseTypeMode"
            :id="`${idPrefix}-type-custom`"
            type="text"
            inputmode="numeric"
            class="md-input-sm w-28 shrink-0 font-mono"
            :value="modelValue.base_type"
            :disabled="disabled"
            aria-label="自定义消息类型码"
            placeholder="非负整数"
            @input="updateField('base_type', ($event.target as HTMLInputElement).value)"
          />
        </div>
      </div>
    </div>

    <!-- Row 2: Explicit Timezone Time Range -->
    <div class="rounded-[16px] border border-outline-variant/55 bg-surface-container/60 p-3">
      <div class="mb-2 flex flex-wrap items-center justify-between gap-2 text-[11.5px]">
        <span class="inline-flex items-center gap-1.5 font-semibold text-on-surface">
          <Clock class="h-3.5 w-3.5 text-primary" />
          时间范围
        </span>
        <span
          class="rounded-full bg-surface-lowest px-2.5 py-0.5 font-mono text-[11px] font-medium text-on-surface-variant shadow-m3-1"
        >
          换算时区：{{ zoneDisplay }}
        </span>
      </div>

      <div class="grid gap-3 sm:grid-cols-2">
        <div class="space-y-1">
          <label
            :for="`${idPrefix}-start`"
            class="block text-[11.5px] font-medium text-on-surface-variant"
          >
            开始时间（含边界 &ge;）
          </label>
          <M3DateTimeField
            :id="`${idPrefix}-start`"
            :model-value="modelValue.start_time"
            :timezone="resolvedTimeZone"
            label="开始时间（含边界 ≥）"
            placeholder="YYYY-MM-DD HH:mm"
            :disabled="disabled"
            :invalid="Boolean((startPreview && !startPreview.ok) || liveRangeError)"
            :aria-describedby="startPreview ? `${idPrefix}-start-hint` : undefined"
            @update:model-value="updateField('start_time', $event)"
          />
          <div
            v-if="startPreview"
            :id="`${idPrefix}-start-hint`"
            :role="startPreview.ok ? undefined : 'alert'"
            class="truncate font-mono text-[10.5px]"
            :class="startPreview.ok ? 'text-on-surface-variant' : 'text-error'"
          >
            {{ startPreview.ok ? `ISO: ${startPreview.iso}` : startPreview.error }}
          </div>
        </div>

        <div class="space-y-1">
          <label
            :for="`${idPrefix}-end`"
            class="block text-[11.5px] font-medium text-on-surface-variant"
          >
            结束时间（不含边界 &lt;）
          </label>
          <M3DateTimeField
            :id="`${idPrefix}-end`"
            :model-value="modelValue.end_time"
            :timezone="resolvedTimeZone"
            label="结束时间（不含边界 <）"
            placeholder="YYYY-MM-DD HH:mm"
            :disabled="disabled"
            :invalid="Boolean((endPreview && !endPreview.ok) || liveRangeError)"
            :aria-describedby="endPreview ? `${idPrefix}-end-hint` : undefined"
            @update:model-value="updateField('end_time', $event)"
          />
          <div
            v-if="endPreview"
            :id="`${idPrefix}-end-hint`"
            :role="endPreview.ok ? undefined : 'alert'"
            class="truncate font-mono text-[10.5px]"
            :class="endPreview.ok ? 'text-on-surface-variant' : 'text-error'"
          >
            {{ endPreview.ok ? `ISO: ${endPreview.iso}` : endPreview.error }}
          </div>
        </div>
      </div>

      <p class="mt-2 text-[11px] text-on-surface-variant/85">
        以上日期时间固定按通道时区 <span class="font-mono font-semibold text-on-surface">{{ resolvedTimeZone }}</span> 换算为带明确时区偏移的 ISO 8601 时间戳，不会随本机浏览器时区悄悄偏移；可直接输入或使用选择器，留空项自动省略。
      </p>
    </div>

    <!-- Validation Error -->
    <div
      v-if="effectiveValidationError"
      role="alert"
      class="flex items-start gap-2 rounded-[14px] bg-error-container px-3.5 py-2 text-[12px] font-medium text-on-error-container"
    >
      <AlertCircle class="mt-0.5 h-4 w-4 shrink-0" />
      <span>{{ effectiveValidationError }}</span>
    </div>
  </div>
</template>
