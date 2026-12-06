<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, useId, watch, type CSSProperties } from "vue";
import { Clock, X } from "lucide-vue-next";
import {
  computePickerPopoverLayout,
  formatTimeValue,
  nowPartsInTimeZone,
  pad2,
  parseDirectTimeInput,
  type PickerPopoverLayout,
} from "../../dateTimePicker";
import {
  isBackdropClick,
  registerTransientOverlay,
  restoreModalFocus,
  trapModalTabKey,
} from "../../modal";
import { prefersReducedMotion } from "../../motion";
import M3TimePanel from "./M3TimePanel.vue";

const props = withDefaults(
  defineProps<{
    modelValue: string;
    id?: string;
    timezone?: string | null;
    label?: string;
    placeholder?: string;
    disabled?: boolean;
    invalid?: boolean;
    ariaDescribedby?: string;
  }>(),
  {
    id: undefined,
    timezone: undefined,
    label: "选择 24 小时制时间",
    placeholder: "HH:mm（留空不限）",
    disabled: false,
    invalid: false,
    ariaDescribedby: undefined,
  },
);

const emit = defineEmits<{
  "update:modelValue": [value: string];
}>();

const autoId = useId();
const fieldId = computed(() => props.id || `m3-time-field-${autoId}`);
const dialogTitleId = computed(() => `${fieldId.value}-picker-title`);

const fieldWrapRef = ref<HTMLElement | null>(null);
const inputRef = ref<HTMLInputElement | null>(null);
const triggerBtnRef = ref<HTMLButtonElement | null>(null);
const dialogRef = ref<HTMLDialogElement | null>(null);
const surfaceRef = ref<HTMLElement | null>(null);
const timePanelRef = ref<InstanceType<typeof M3TimePanel> | null>(null);

const inputText = ref(props.modelValue);
const isInputFocused = ref(false);

const pickerOpen = ref(false);
const contentRendered = ref(false);
const draftHour = ref(9);
const draftMinute = ref(0);

const layout = ref<PickerPopoverLayout>({
  mode: "centered",
  placement: "center",
  left: 12,
  top: 12,
});

let previousFocus: HTMLElement | null = null;
let closeCleanupTimer: number | undefined;
let listenersBound = false;

const parsedInput = computed(() => parseDirectTimeInput(inputText.value));
const inlineError = computed(() => (!parsedInput.value.ok ? parsedInput.value.error : ""));
const hasFieldError = computed(() => Boolean(props.invalid || inlineError.value));

const dialogStyle = computed<CSSProperties>(() => {
  if (layout.value.mode === "centered") {
    return {};
  }
  return {
    left: `${layout.value.left}px`,
    top: `${layout.value.top}px`,
    margin: "0",
  };
});

watch(
  () => props.modelValue,
  (nextValue) => {
    const currentParsed = parseDirectTimeInput(inputText.value);
    if (nextValue === "") {
      if (inputText.value !== "") inputText.value = "";
      return;
    }
    if (currentParsed.ok && !currentParsed.empty && currentParsed.canonical === nextValue) {
      if (!isInputFocused.value) {
        inputText.value = nextValue;
      }
      return;
    }
    if (!currentParsed.ok && inputText.value.trim() === nextValue) {
      return;
    }
    inputText.value = nextValue;
  },
);

watch(
  () => props.disabled,
  (isDisabled) => {
    if (isDisabled && pickerOpen.value) {
      closePicker({ restoreFocus: false });
    }
  },
);

function onDirectInput(event: Event) {
  const raw = (event.target as HTMLInputElement).value;
  inputText.value = raw;
  const parsed = parseDirectTimeInput(raw);
  if (parsed.ok) {
    emit("update:modelValue", parsed.empty ? "" : parsed.canonical);
  } else {
    emit("update:modelValue", raw.trim());
  }
}

function onInputBlur() {
  isInputFocused.value = false;
  const parsed = parseDirectTimeInput(inputText.value);
  if (parsed.ok) {
    inputText.value = parsed.empty ? "" : parsed.canonical;
  }
}

function onInputKeydown(event: KeyboardEvent) {
  if (props.disabled) return;
  if ((event.altKey && event.key === "ArrowDown") || event.key === "F4") {
    event.preventDefault();
    void openPicker(inputRef.value);
  }
}

function clearField() {
  if (props.disabled) return;
  inputText.value = "";
  emit("update:modelValue", "");
  if (pickerOpen.value) {
    closePicker({ restoreFocus: true });
  } else {
    inputRef.value?.focus();
  }
}

function clearCloseCleanupTimer() {
  if (closeCleanupTimer !== undefined) {
    window.clearTimeout(closeCleanupTimer);
    closeCleanupTimer = undefined;
  }
}

function measureViewport() {
  if (typeof window === "undefined") return { width: 1280, height: 800 };
  const vv = window.visualViewport;
  return {
    width: vv ? Math.round(vv.width) : window.innerWidth,
    height: vv ? Math.round(vv.height) : window.innerHeight,
  };
}

function updatePosition() {
  const anchorEl = fieldWrapRef.value || triggerBtnRef.value;
  const surfaceEl = surfaceRef.value;
  if (!anchorEl || !surfaceEl || !pickerOpen.value) return;
  const anchorRect = anchorEl.getBoundingClientRect();
  const rect = surfaceEl.getBoundingClientRect();
  const panelSize = {
    width: Math.ceil(rect.width || surfaceEl.offsetWidth || 336),
    height: Math.ceil(rect.height || surfaceEl.offsetHeight || 420),
  };
  layout.value = computePickerPopoverLayout(anchorRect, panelSize, measureViewport());
}

function bindPositionListeners() {
  if (listenersBound || typeof window === "undefined") return;
  listenersBound = true;
  window.addEventListener("resize", updatePosition, { passive: true });
  window.addEventListener("scroll", updatePosition, { capture: true, passive: true });
  window.visualViewport?.addEventListener("resize", updatePosition);
  window.visualViewport?.addEventListener("scroll", updatePosition);
}

function unbindPositionListeners() {
  if (!listenersBound || typeof window === "undefined") return;
  listenersBound = false;
  window.removeEventListener("resize", updatePosition);
  window.removeEventListener("scroll", updatePosition, true);
  window.visualViewport?.removeEventListener("resize", updatePosition);
  window.visualViewport?.removeEventListener("scroll", updatePosition);
}

function initDraft() {
  const parsed = parseDirectTimeInput(props.modelValue);
  if (parsed.ok && !parsed.empty) {
    draftHour.value = parsed.parts.hour;
    draftMinute.value = parsed.parts.minute;
    return;
  }
  const nowParts = nowPartsInTimeZone(props.timezone);
  draftHour.value = nowParts.hour;
  draftMinute.value = nowParts.minute;
}

async function openPicker(explicitReturnTarget?: HTMLElement | null) {
  if (props.disabled) return;
  const dialog = dialogRef.value;
  if (!dialog) return;

  if (pickerOpen.value) {
    closePicker({ restoreFocus: true });
    return;
  }

  clearCloseCleanupTimer();
  const active = document.activeElement;
  previousFocus =
    explicitReturnTarget ??
    (active instanceof HTMLElement && !dialog.contains(active) && active !== document.body
      ? active
      : triggerBtnRef.value);

  initDraft();
  contentRendered.value = true;
  pickerOpen.value = true;

  await nextTick();
  if (!pickerOpen.value || dialogRef.value !== dialog) return;

  if (!dialog.open) {
    if (typeof dialog.showModal === "function") {
      dialog.showModal();
    } else {
      dialog.setAttribute("open", "");
    }
  }

  bindPositionListeners();
  updatePosition();
  await nextTick();
  updatePosition();
  timePanelRef.value?.focusHour();
}

function closePicker(options: { restoreFocus?: boolean } = {}) {
  const shouldRestore = options.restoreFocus ?? true;
  const dialog = dialogRef.value;
  const wasOpen = pickerOpen.value || Boolean(dialog?.open);

  pickerOpen.value = false;
  unbindPositionListeners();

  if (dialog?.open) {
    if (typeof dialog.close === "function") {
      dialog.close();
    } else {
      dialog.removeAttribute("open");
    }
  }

  const returnTarget = previousFocus;
  previousFocus = null;

  if (wasOpen && shouldRestore) {
    restoreModalFocus(returnTarget, dialog, triggerBtnRef.value || inputRef.value);
  }

  clearCloseCleanupTimer();
  if (prefersReducedMotion()) {
    contentRendered.value = false;
  } else {
    closeCleanupTimer = window.setTimeout(() => {
      closeCleanupTimer = undefined;
      if (!pickerOpen.value) {
        contentRendered.value = false;
      }
    }, 180);
  }
}

function confirmSelection() {
  const formatted = formatTimeValue({ hour: draftHour.value, minute: draftMinute.value });
  inputText.value = formatted;
  emit("update:modelValue", formatted);
  closePicker({ restoreFocus: true });
}

function onDialogCancel(event: Event) {
  event.preventDefault();
  event.stopPropagation();
  closePicker({ restoreFocus: true });
}

function onDialogKeydown(event: KeyboardEvent) {
  const dialog = dialogRef.value;
  if (!dialog || !pickerOpen.value) return;

  if (event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    closePicker({ restoreFocus: true });
    return;
  }

  if (event.key === "Tab") {
    trapModalTabKey(event, dialog);
    event.stopPropagation();
    return;
  }

  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
    event.preventDefault();
    event.stopPropagation();
    confirmSelection();
  }
}

function onDialogClick(event: MouseEvent) {
  const dialog = dialogRef.value;
  if (!dialog || !pickerOpen.value) return;
  if (isBackdropClick(event, dialog)) {
    event.stopPropagation();
    closePicker({ restoreFocus: true });
  }
}

const unregisterOverlay = registerTransientOverlay((opts) => {
  if (pickerOpen.value) {
    closePicker({ restoreFocus: opts?.restoreFocus ?? false });
  }
});

onBeforeUnmount(() => {
  unregisterOverlay();
  closePicker({ restoreFocus: false });
  clearCloseCleanupTimer();
});

defineExpose({
  open: () => openPicker(),
  close: (restoreFocus = false) => closePicker({ restoreFocus }),
});
</script>

<template>
  <div class="w-full space-y-1">
    <div
      ref="fieldWrapRef"
      class="flex items-center gap-1 rounded-[12px] border bg-surface-lowest pl-3 pr-1.5 transition-all duration-150"
      :class="[
        disabled
          ? 'cursor-not-allowed border-outline/40 bg-surface-container/60 opacity-60'
          : hasFieldError
            ? 'border-error ring-1 ring-error/25 focus-within:border-error focus-within:ring-2 focus-within:ring-error/25'
            : pickerOpen
              ? 'border-primary ring-2 ring-primary/20'
              : 'border-outline/60 hover:border-on-surface/50 focus-within:border-primary focus-within:ring-2 focus-within:ring-primary/20',
      ]"
    >
      <input
        :id="fieldId"
        ref="inputRef"
        type="text"
        inputmode="numeric"
        autocomplete="off"
        spellcheck="false"
        class="tabular min-w-0 flex-1 bg-transparent py-2 font-mono text-[13px] text-on-surface placeholder:font-sans placeholder:text-on-surface-variant/60 outline-none disabled:cursor-not-allowed"
        :value="inputText"
        :placeholder="placeholder"
        :disabled="disabled"
        :aria-invalid="hasFieldError ? 'true' : undefined"
        :aria-describedby="ariaDescribedby"
        @focus="isInputFocused = true"
        @input="onDirectInput"
        @blur="onInputBlur"
        @keydown="onInputKeydown"
      />

      <button
        v-if="inputText && !disabled"
        type="button"
        class="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-on-surface-variant transition-colors hover:bg-on-surface/[0.08] hover:text-on-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
        aria-label="清空时间"
        title="清空"
        @click="clearField"
      >
        <X class="h-3.5 w-3.5" />
      </button>

      <button
        ref="triggerBtnRef"
        type="button"
        class="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
        :class="
          pickerOpen
            ? 'bg-primary-container text-on-primary-container'
            : 'text-on-surface-variant hover:bg-primary/[0.1] hover:text-primary'
        "
        :disabled="disabled"
        aria-haspopup="dialog"
        :aria-expanded="pickerOpen"
        :aria-label="`打开${label}选择器`"
        :title="`打开${label}选择器`"
        @click="openPicker(triggerBtnRef)"
      >
        <Clock class="h-4 w-4" />
      </button>
    </div>

    <div v-if="inlineError" role="alert" class="text-[11px] font-medium text-error">
      {{ inlineError }}
    </div>

    <dialog
      ref="dialogRef"
      tabindex="-1"
      class="m3-picker-dialog outline-none"
      :class="
        layout.mode === 'centered'
          ? 'm3-picker-dialog--centered m-auto max-h-[calc(100dvh-1.5rem)] w-[min(344px,calc(100vw-1.5rem))] overflow-visible border-0 bg-transparent p-0 text-on-surface backdrop:bg-scrim/45 backdrop:backdrop-blur-[1px]'
          : 'm3-picker-dialog--anchored fixed max-h-[calc(100dvh-1.5rem)] w-[min(344px,calc(100vw-1.5rem))] overflow-visible border-0 bg-transparent p-0 text-on-surface backdrop:bg-scrim/10'
      "
      :data-placement="layout.placement"
      :style="dialogStyle"
      :aria-labelledby="dialogTitleId"
      @cancel="onDialogCancel"
      @keydown="onDialogKeydown"
      @click="onDialogClick"
    >
      <div
        v-if="contentRendered"
        ref="surfaceRef"
        class="m3-picker-surface flex max-h-[calc(100dvh-1.5rem)] flex-col overflow-hidden rounded-[28px] border border-outline-variant/65 bg-surface-high text-on-surface shadow-m3-4"
      >
        <div class="flex shrink-0 items-center justify-between gap-2 border-b border-outline-variant/50 bg-surface-low/80 px-5 py-3.5">
          <div>
            <div :id="dialogTitleId" class="md-label-sm text-on-surface-variant">
              {{ label }}
            </div>
            <div class="tabular mt-0.5 font-mono text-[19px] font-bold text-on-surface">
              {{ pad2(draftHour) }}:{{ pad2(draftMinute) }}
            </div>
          </div>
          <span class="rounded-full bg-surface-container px-2.5 py-0.5 text-[10.5px] font-semibold text-on-surface-variant">
            24 小时制
          </span>
        </div>

        <div class="flex-1 overflow-y-auto p-4 scroll-thin">
          <M3TimePanel
            ref="timePanelRef"
            v-model:hour="draftHour"
            v-model:minute="draftMinute"
            :id-prefix="`${fieldId}-panel`"
            show-hour-grid
            @confirm="confirmSelection"
          />
        </div>

        <div class="flex shrink-0 items-center justify-between gap-2 border-t border-outline-variant/50 bg-surface-low/80 px-4 py-3">
          <button
            type="button"
            class="md-btn-text md-btn-sm text-on-surface-variant hover:text-error"
            @click="clearField"
          >
            清空
          </button>
          <div class="flex items-center gap-1.5">
            <button
              type="button"
              class="md-btn-text md-btn-sm"
              @click="closePicker({ restoreFocus: true })"
            >
              取消
            </button>
            <button
              type="button"
              class="md-btn-filled md-btn-sm"
              @click="confirmSelection"
            >
              确定
            </button>
          </div>
        </div>
      </div>
    </dialog>
  </div>
</template>
