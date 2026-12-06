<script setup lang="ts">
import { ref, watch } from "vue";
import { ChevronDown, ChevronUp, Clock } from "lucide-vue-next";
import {
  DATETIME_QUICK_TIMES,
  MINUTE_QUICK_STEPS,
  pad2,
  stepHour,
  stepMinute,
} from "../../dateTimePicker";

const props = withDefaults(
  defineProps<{
    hour: number;
    minute: number;
    compact?: boolean;
    showNow?: boolean;
    showHourGrid?: boolean;
    idPrefix?: string;
  }>(),
  {
    compact: false,
    showNow: false,
    showHourGrid: false,
    idPrefix: "m3-time",
  },
);

const emit = defineEmits<{
  "update:hour": [value: number];
  "update:minute": [value: number];
  "pick-now": [];
  confirm: [];
}>();

const hourInputRef = ref<HTMLInputElement | null>(null);
const minuteInputRef = ref<HTMLInputElement | null>(null);
const hourText = ref(pad2(props.hour));
const minuteText = ref(pad2(props.minute));
const hourFocused = ref(false);
const minuteFocused = ref(false);
const localError = ref("");

const HOURS_24 = Array.from({ length: 24 }, (_, i) => i);

watch(
  () => props.hour,
  (val) => {
    if (!hourFocused.value || hourText.value !== String(val)) {
      hourText.value = pad2(val);
    }
  },
);

watch(
  () => props.minute,
  (val) => {
    if (!minuteFocused.value || minuteText.value !== String(val)) {
      minuteText.value = pad2(val);
    }
  },
);

function selectOnFocus(event: FocusEvent, kind: "hour" | "minute") {
  if (kind === "hour") hourFocused.value = true;
  else minuteFocused.value = true;
  const input = event.target as HTMLInputElement | null;
  if (input) {
    window.requestAnimationFrame(() => input.select());
  }
}

function onHourInput(event: Event) {
  const input = event.target as HTMLInputElement;
  const digits = input.value.replace(/\D/g, "").slice(0, 2);
  hourText.value = digits;
  if (input.value !== digits) input.value = digits;
  if (!digits) {
    localError.value = "";
    return;
  }
  const num = Number(digits);
  if (num >= 0 && num <= 23) {
    localError.value = "";
    emit("update:hour", num);
    if (digits.length === 2) {
      minuteInputRef.value?.focus();
    }
  } else {
    localError.value = "小时需在 00–23 之间";
  }
}

function onHourBlur() {
  hourFocused.value = false;
  const digits = hourText.value.replace(/\D/g, "");
  if (digits) {
    const num = Number(digits);
    if (num >= 0 && num <= 23) {
      emit("update:hour", num);
      hourText.value = pad2(num);
    } else {
      hourText.value = pad2(props.hour);
    }
  } else {
    hourText.value = pad2(props.hour);
  }
  localError.value = "";
}

function onMinuteInput(event: Event) {
  const input = event.target as HTMLInputElement;
  const digits = input.value.replace(/\D/g, "").slice(0, 2);
  minuteText.value = digits;
  if (input.value !== digits) input.value = digits;
  if (!digits) {
    localError.value = "";
    return;
  }
  const num = Number(digits);
  if (num >= 0 && num <= 59) {
    localError.value = "";
    emit("update:minute", num);
  } else {
    localError.value = "分钟需在 00–59 之间";
  }
}

function onMinuteBlur() {
  minuteFocused.value = false;
  const digits = minuteText.value.replace(/\D/g, "");
  if (digits) {
    const num = Number(digits);
    if (num >= 0 && num <= 59) {
      emit("update:minute", num);
      minuteText.value = pad2(num);
    } else {
      minuteText.value = pad2(props.minute);
    }
  } else {
    minuteText.value = pad2(props.minute);
  }
  localError.value = "";
}

function adjustHour(delta: number) {
  localError.value = "";
  const next = stepHour(props.hour, delta);
  hourText.value = pad2(next);
  emit("update:hour", next);
}

function adjustMinute(delta: number) {
  localError.value = "";
  const next = stepMinute(props.minute, delta);
  minuteText.value = pad2(next);
  emit("update:minute", next);
}

function onHourKeydown(event: KeyboardEvent) {
  if (event.key === "ArrowUp") {
    event.preventDefault();
    adjustHour(event.shiftKey ? 2 : 1);
  } else if (event.key === "ArrowDown") {
    event.preventDefault();
    adjustHour(event.shiftKey ? -2 : -1);
  } else if (event.key === "ArrowRight") {
    const input = event.target as HTMLInputElement;
    if (input.selectionStart === input.value.length) {
      event.preventDefault();
      minuteInputRef.value?.focus();
    }
  } else if (event.key === "Enter") {
    event.preventDefault();
    if (event.ctrlKey || event.metaKey) {
      emit("confirm");
    } else {
      minuteInputRef.value?.focus();
    }
  }
}

function onMinuteKeydown(event: KeyboardEvent) {
  if (event.key === "ArrowUp") {
    event.preventDefault();
    adjustMinute(event.shiftKey ? 5 : 1);
  } else if (event.key === "ArrowDown") {
    event.preventDefault();
    adjustMinute(event.shiftKey ? -5 : -1);
  } else if (event.key === "ArrowLeft") {
    const input = event.target as HTMLInputElement;
    if (input.selectionStart === 0) {
      event.preventDefault();
      hourInputRef.value?.focus();
    }
  } else if (event.key === "Enter") {
    event.preventDefault();
    onMinuteBlur();
    emit("confirm");
  }
}

function selectHour(h: number) {
  localError.value = "";
  hourText.value = pad2(h);
  emit("update:hour", h);
}

function selectMinute(m: number) {
  localError.value = "";
  minuteText.value = pad2(m);
  emit("update:minute", m);
}

function applyPreset(hour: number, minute: number) {
  localError.value = "";
  hourText.value = pad2(hour);
  minuteText.value = pad2(minute);
  emit("update:hour", hour);
  emit("update:minute", minute);
}

function focusHour() {
  hourInputRef.value?.focus();
}

defineExpose({
  focusHour,
});
</script>

<template>
  <div class="flex flex-col gap-3">
    <!-- Section Title -->
    <div class="flex items-center justify-between gap-2">
      <span class="inline-flex items-center gap-1.5 text-[12px] font-semibold text-on-surface-variant">
        <Clock class="h-3.5 w-3.5 text-primary" />
        <span>24 小时制时间</span>
      </span>
      <button
        v-if="showNow"
        type="button"
        class="rounded-full bg-secondary-container/75 px-2.5 py-0.5 text-[11px] font-semibold text-on-secondary-container transition-colors hover:bg-secondary-container focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
        @click="emit('pick-now')"
      >
        此刻
      </button>
    </div>

    <!-- M3 Expressive 24h Time Input Tiles -->
    <div class="flex items-center justify-center gap-2">
      <!-- Hour Tile -->
      <div class="flex flex-col items-center gap-1">
        <button
          type="button"
          class="md-icon-btn h-7 w-12 rounded-full"
          aria-label="增加 1 小时"
          @click="adjustHour(1)"
        >
          <ChevronUp class="h-4 w-4" />
        </button>
        <input
          :id="`${idPrefix}-hour`"
          ref="hourInputRef"
          type="text"
          inputmode="numeric"
          autocomplete="off"
          maxlength="2"
          :value="hourText"
          aria-label="小时（00 至 23）"
          class="tabular h-14 w-[72px] rounded-[16px] border-2 text-center font-mono text-[28px] font-bold leading-none outline-none transition-colors duration-150"
          :class="
            hourFocused
              ? 'border-primary bg-primary-container text-on-primary-container shadow-m3-1'
              : 'border-transparent bg-surface-highest text-on-surface hover:border-outline-variant'
          "
          @focus="selectOnFocus($event, 'hour')"
          @input="onHourInput"
          @blur="onHourBlur"
          @keydown="onHourKeydown"
        />
        <button
          type="button"
          class="md-icon-btn h-7 w-12 rounded-full"
          aria-label="减少 1 小时"
          @click="adjustHour(-1)"
        >
          <ChevronDown class="h-4 w-4" />
        </button>
        <span class="text-[11px] font-medium text-on-surface-variant">时 (00–23)</span>
      </div>

      <span
        aria-hidden="true"
        class="-mt-5 select-none font-mono text-[26px] font-bold leading-none text-on-surface-variant"
      >
        :
      </span>

      <!-- Minute Tile -->
      <div class="flex flex-col items-center gap-1">
        <button
          type="button"
          class="md-icon-btn h-7 w-12 rounded-full"
          aria-label="增加 1 分钟"
          @click="adjustMinute(1)"
        >
          <ChevronUp class="h-4 w-4" />
        </button>
        <input
          :id="`${idPrefix}-minute`"
          ref="minuteInputRef"
          type="text"
          inputmode="numeric"
          autocomplete="off"
          maxlength="2"
          :value="minuteText"
          aria-label="分钟（00 至 59）"
          class="tabular h-14 w-[72px] rounded-[16px] border-2 text-center font-mono text-[28px] font-bold leading-none outline-none transition-colors duration-150"
          :class="
            minuteFocused
              ? 'border-primary bg-primary-container text-on-primary-container shadow-m3-1'
              : 'border-transparent bg-surface-highest text-on-surface hover:border-outline-variant'
          "
          @focus="selectOnFocus($event, 'minute')"
          @input="onMinuteInput"
          @blur="onMinuteBlur"
          @keydown="onMinuteKeydown"
        />
        <button
          type="button"
          class="md-icon-btn h-7 w-12 rounded-full"
          aria-label="减少 1 分钟"
          @click="adjustMinute(-1)"
        >
          <ChevronDown class="h-4 w-4" />
        </button>
        <span class="text-[11px] font-medium text-on-surface-variant">分 (00–59)</span>
      </div>
    </div>

    <p
      v-if="localError"
      role="alert"
      class="rounded-[10px] bg-error-container px-2.5 py-1 text-center text-[11px] font-medium text-on-error-container"
    >
      {{ localError }}
    </p>

    <!-- Quick Quarter-Hour Minutes -->
    <div class="space-y-1.5">
      <div class="text-[11px] font-medium text-on-surface-variant">快捷分钟</div>
      <div class="grid grid-cols-4 gap-1.5">
        <button
          v-for="m in MINUTE_QUICK_STEPS"
          :key="m"
          type="button"
          class="tabular rounded-full py-1 font-mono text-[11.5px] font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          :class="
            minute === m
              ? 'bg-primary text-on-primary shadow-m3-1'
              : 'bg-surface-container text-on-surface-variant hover:bg-surface-highest hover:text-on-surface'
          "
          @click="selectMinute(m)"
        >
          :{{ pad2(m) }}
        </button>
      </div>
    </div>

    <!-- Optional Full 24h Hour Grid (used by standalone M3TimeField) -->
    <div v-if="showHourGrid" class="space-y-1.5">
      <div class="text-[11px] font-medium text-on-surface-variant">快速选小时</div>
      <div class="grid grid-cols-6 gap-1">
        <button
          v-for="h in HOURS_24"
          :key="h"
          type="button"
          class="tabular rounded-[10px] py-1 font-mono text-[11.5px] font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          :class="
            hour === h
              ? 'bg-primary-container text-on-primary-container ring-1 ring-primary'
              : 'bg-surface-low text-on-surface-variant hover:bg-surface-highest hover:text-on-surface'
          "
          @click="selectHour(h)"
        >
          {{ pad2(h) }}
        </button>
      </div>
    </div>

    <!-- Quick Time-of-Day Presets -->
    <div class="space-y-1.5">
      <div class="text-[11px] font-medium text-on-surface-variant">常用时刻</div>
      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="preset in DATETIME_QUICK_TIMES"
          :key="preset.label"
          type="button"
          class="tabular rounded-full px-2.5 py-1 font-mono text-[11px] font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          :class="
            hour === preset.hour && minute === preset.minute
              ? 'bg-secondary-container text-on-secondary-container ring-1 ring-primary/40'
              : 'bg-surface-container text-on-surface-variant hover:bg-surface-highest hover:text-on-surface'
          "
          @click="applyPreset(preset.hour, preset.minute)"
        >
          {{ preset.label }}
        </button>
      </div>
    </div>
  </div>
</template>
