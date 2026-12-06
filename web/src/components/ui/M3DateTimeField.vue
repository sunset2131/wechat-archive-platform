<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, useId, watch, type CSSProperties } from "vue";
import {
  AlertCircle,
  CalendarClock,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  X,
} from "lucide-vue-next";
import {
  WEEKDAY_SHORT_ZH,
  buildCalendarGrid,
  buildYearRange,
  dateKey,
  daysInMonth,
  formatDatePartsZh,
  formatDateShortZh,
  formatDateTimeDisplay,
  formatDateTimeLocal,
  moveCalendarDate,
  nowPartsInTimeZone,
  pad2,
  parseDirectDateTimeInput,
  sameDateParts,
  shiftMonth,
  computePickerPopoverLayout,
  type CalendarCell,
  type DateParts,
  type PickerPopoverLayout,
} from "../../dateTimePicker";
import {
  isBackdropClick,
  registerTransientOverlay,
  restoreModalFocus,
  trapModalTabKey,
} from "../../modal";
import {
  prefersReducedMotion,
  resolveMonthTransitionName,
} from "../../motion";
import { localDateTimeToZonedIso, safeTimeZone, timeZoneDisplayLabel } from "../../time";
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
    label: "选择日期与时间",
    placeholder: "YYYY-MM-DD HH:mm",
    disabled: false,
    invalid: false,
    ariaDescribedby: undefined,
  },
);

const emit = defineEmits<{
  "update:modelValue": [value: string];
}>();

const autoId = useId();
const fieldId = computed(() => props.id || `m3-dt-${autoId}`);
const dialogTitleId = computed(() => `${fieldId.value}-picker-title`);
const resolvedTimeZone = computed(() => safeTimeZone(props.timezone));
const zoneDisplay = computed(() => timeZoneDisplayLabel(resolvedTimeZone.value));

const fieldWrapRef = ref<HTMLElement | null>(null);
const inputRef = ref<HTMLInputElement | null>(null);
const triggerBtnRef = ref<HTMLButtonElement | null>(null);
const dialogRef = ref<HTMLDialogElement | null>(null);
const surfaceRef = ref<HTMLElement | null>(null);
const monthToggleBtnRef = ref<HTMLButtonElement | null>(null);
const calendarViewportRef = ref<HTMLElement | null>(null);
const yearGridRef = ref<HTMLElement | null>(null);

const inputText = ref(formatDateTimeDisplay(props.modelValue));
const isInputFocused = ref(false);

const pickerOpen = ref(false);
const contentRendered = ref(false);
const yearPickerOpen = ref(false);
const monthTransitionName = ref<"m3-cal-next" | "m3-cal-prev" | "m3-fade-through">("m3-fade-through");

const initialNow = nowPartsInTimeZone(props.timezone);
const todayDate = ref<DateParts>({
  year: initialNow.year,
  month: initialNow.month,
  day: initialNow.day,
});
const viewYear = ref(initialNow.year);
const viewMonth = ref(initialNow.month);
const draftDate = ref<DateParts>({
  year: initialNow.year,
  month: initialNow.month,
  day: initialNow.day,
});
const focusedDate = ref<DateParts>({
  year: initialNow.year,
  month: initialNow.month,
  day: initialNow.day,
});
const draftHour = ref(initialNow.hour);
const draftMinute = ref(initialNow.minute);

const layout = ref<PickerPopoverLayout>({
  mode: "centered",
  placement: "center",
  left: 12,
  top: 12,
});

let previousFocus: HTMLElement | null = null;
let pendingFocusDateKey: string | null = null;
let closeCleanupTimer: number | undefined;
let listenersBound = false;

const parsedInput = computed(() => parseDirectDateTimeInput(inputText.value));

const inlineError = computed(() => {
  if (!inputText.value.trim()) return "";
  if (!parsedInput.value.ok) return parsedInput.value.error;
  if (parsedInput.value.empty) return "";
  const zoned = localDateTimeToZonedIso(parsedInput.value.canonical, resolvedTimeZone.value);
  return zoned.ok ? "" : zoned.error;
});

const hasFieldError = computed(() => Boolean(props.invalid || inlineError.value));

const calendarCells = computed<CalendarCell[]>(() =>
  buildCalendarGrid({
    viewYear: viewYear.value,
    viewMonth: viewMonth.value,
    selectedDate: draftDate.value,
    focusedDate: focusedDate.value,
    todayDate: todayDate.value,
  }),
);

const yearOptions = computed(() => buildYearRange(viewYear.value));
const monthOptions = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12] as const;

const draftCanonical = computed(() =>
  formatDateTimeLocal({
    year: draftDate.value.year,
    month: draftDate.value.month,
    day: draftDate.value.day,
    hour: draftHour.value,
    minute: draftMinute.value,
  }),
);

const draftZonedResult = computed(() =>
  localDateTimeToZonedIso(draftCanonical.value, resolvedTimeZone.value),
);

const draftSummaryLabel = computed(
  () => `${formatDateShortZh(draftDate.value)} · ${pad2(draftHour.value)}:${pad2(draftMinute.value)}`,
);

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
    const currentParsed = parseDirectDateTimeInput(inputText.value);
    if (nextValue === "") {
      if (inputText.value !== "") inputText.value = "";
      return;
    }
    if (currentParsed.ok && !currentParsed.empty && currentParsed.canonical === nextValue) {
      if (!isInputFocused.value) {
        inputText.value = formatDateTimeDisplay(nextValue);
      }
      return;
    }
    if (!currentParsed.ok && inputText.value.trim() === nextValue) {
      return;
    }
    inputText.value = formatDateTimeDisplay(nextValue);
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
  const parsed = parseDirectDateTimeInput(raw);
  if (parsed.ok) {
    emit("update:modelValue", parsed.empty ? "" : parsed.canonical);
  } else {
    emit("update:modelValue", raw.trim());
  }
}

function onInputBlur() {
  isInputFocused.value = false;
  const parsed = parseDirectDateTimeInput(inputText.value);
  if (parsed.ok && !parsed.empty) {
    inputText.value = formatDateTimeDisplay(parsed.canonical);
  } else if (parsed.ok && parsed.empty) {
    inputText.value = "";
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
    width: Math.ceil(rect.width || surfaceEl.offsetWidth || 560),
    height: Math.ceil(rect.height || surfaceEl.offsetHeight || 420),
  };
  const viewport = measureViewport();
  layout.value = computePickerPopoverLayout(anchorRect, panelSize, viewport);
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

function initDraftFromCurrentValue() {
  const nowParts = nowPartsInTimeZone(resolvedTimeZone.value);
  todayDate.value = { year: nowParts.year, month: nowParts.month, day: nowParts.day };

  const parsed = parseDirectDateTimeInput(props.modelValue);
  const seed = parsed.ok && !parsed.empty ? parsed.parts : nowParts;

  viewYear.value = seed.year;
  viewMonth.value = seed.month;
  draftDate.value = { year: seed.year, month: seed.month, day: seed.day };
  focusedDate.value = { year: seed.year, month: seed.month, day: seed.day };
  draftHour.value = seed.hour;
  draftMinute.value = seed.minute;
  yearPickerOpen.value = false;
  monthTransitionName.value = "m3-fade-through";
}

function focusCalendarDay(key: string): boolean {
  const container = calendarViewportRef.value || dialogRef.value;
  if (!container) return false;
  const target = container.querySelector<HTMLButtonElement>(`button[data-date-key="${key}"]`);
  if (target) {
    target.focus({ preventScroll: true });
    return true;
  }
  return false;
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

  initDraftFromCurrentValue();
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

  const key = dateKey(focusedDate.value);
  if (!focusCalendarDay(key)) {
    dialog.focus({ preventScroll: true });
  }
}

function closePicker(options: { restoreFocus?: boolean } = {}) {
  const shouldRestore = options.restoreFocus ?? true;
  const dialog = dialogRef.value;
  const wasOpen = pickerOpen.value || Boolean(dialog?.open);

  pickerOpen.value = false;
  yearPickerOpen.value = false;
  pendingFocusDateKey = null;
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

function setViewMonth(nextYear: number, nextMonth: number) {
  if (nextYear === viewYear.value && nextMonth === viewMonth.value) return;
  monthTransitionName.value = resolveMonthTransitionName(
    viewYear.value,
    viewMonth.value,
    nextYear,
    nextMonth,
  );
  viewYear.value = nextYear;
  viewMonth.value = nextMonth;
}

function stepViewMonth(deltaMonths: number) {
  const next = shiftMonth(viewYear.value, viewMonth.value, deltaMonths);
  setViewMonth(next.year, next.month);
  const clampedDay = Math.min(focusedDate.value.day, daysInMonth(next.year, next.month));
  focusedDate.value = { year: next.year, month: next.month, day: clampedDay };
}

function jumpToToday() {
  const nowParts = nowPartsInTimeZone(resolvedTimeZone.value);
  todayDate.value = { year: nowParts.year, month: nowParts.month, day: nowParts.day };
  const nextDate: DateParts = { year: nowParts.year, month: nowParts.month, day: nowParts.day };
  const monthChanged = nextDate.year !== viewYear.value || nextDate.month !== viewMonth.value;
  yearPickerOpen.value = false;
  setViewMonth(nextDate.year, nextDate.month);
  draftDate.value = nextDate;
  focusedDate.value = nextDate;
  if (monthChanged) {
    pendingFocusDateKey = dateKey(nextDate);
  } else {
    void nextTick(() => focusCalendarDay(dateKey(nextDate)));
  }
}

function pickNowInZone() {
  const nowParts = nowPartsInTimeZone(resolvedTimeZone.value);
  todayDate.value = { year: nowParts.year, month: nowParts.month, day: nowParts.day };
  const nextDate: DateParts = { year: nowParts.year, month: nowParts.month, day: nowParts.day };
  yearPickerOpen.value = false;
  setViewMonth(nextDate.year, nextDate.month);
  draftDate.value = nextDate;
  focusedDate.value = nextDate;
  draftHour.value = nowParts.hour;
  draftMinute.value = nowParts.minute;
}

function selectDayCell(cell: CalendarCell) {
  const nextDate: DateParts = { year: cell.year, month: cell.month, day: cell.day };
  draftDate.value = nextDate;
  focusedDate.value = nextDate;
  if (!cell.inCurrentMonth) {
    pendingFocusDateKey = cell.key;
    setViewMonth(cell.year, cell.month);
  }
}

function onCalendarKeydown(event: KeyboardEvent) {
  if (yearPickerOpen.value) return;
  if (event.key === "Enter" || event.key === " ") {
    const target = event.target as HTMLElement | null;
    if (target?.dataset.dateKey) {
      event.preventDefault();
      if (event.ctrlKey || event.metaKey) {
        draftDate.value = { ...focusedDate.value };
        confirmSelection();
        return;
      }
      draftDate.value = { ...focusedDate.value };
      return;
    }
  }

  const next = moveCalendarDate(focusedDate.value, event.key, event.shiftKey);
  if (!next) return;
  event.preventDefault();
  event.stopPropagation();

  const monthChanged = next.year !== viewYear.value || next.month !== viewMonth.value;
  focusedDate.value = next;
  const nextKey = dateKey(next);

  if (monthChanged) {
    pendingFocusDateKey = nextKey;
    setViewMonth(next.year, next.month);
  } else {
    pendingFocusDateKey = null;
    void nextTick(() => focusCalendarDay(nextKey));
  }
}

function onMonthEnter() {
  if (!pendingFocusDateKey) return;
  const key = pendingFocusDateKey;
  pendingFocusDateKey = null;
  void nextTick(() => focusCalendarDay(key));
}

async function toggleYearPicker() {
  yearPickerOpen.value = !yearPickerOpen.value;
  await nextTick();
  if (yearPickerOpen.value && yearGridRef.value) {
    const activeYearBtn = yearGridRef.value.querySelector<HTMLButtonElement>(
      `button[data-year="${viewYear.value}"]`,
    );
    activeYearBtn?.scrollIntoView({ block: "center" });
    activeYearBtn?.focus({ preventScroll: true });
  } else {
    monthToggleBtnRef.value?.focus({ preventScroll: true });
  }
}

function selectYear(year: number) {
  setViewMonth(year, viewMonth.value);
  const clampedDay = Math.min(focusedDate.value.day, daysInMonth(year, viewMonth.value));
  focusedDate.value = { year, month: viewMonth.value, day: clampedDay };
}

function selectMonthFromSelector(month: number) {
  setViewMonth(viewYear.value, month);
  const clampedDay = Math.min(focusedDate.value.day, daysInMonth(viewYear.value, month));
  focusedDate.value = { year: viewYear.value, month, day: clampedDay };
  yearPickerOpen.value = false;
  void nextTick(() => {
    focusCalendarDay(dateKey(focusedDate.value));
    updatePosition();
  });
}

function confirmSelection() {
  if (!draftZonedResult.value.ok) return;
  const canonical = draftCanonical.value;
  inputText.value = formatDateTimeDisplay(canonical);
  emit("update:modelValue", canonical);
  closePicker({ restoreFocus: true });
}

function onDialogCancel(event: Event) {
  event.preventDefault();
  event.stopPropagation();
  if (yearPickerOpen.value) {
    yearPickerOpen.value = false;
    void nextTick(() => monthToggleBtnRef.value?.focus({ preventScroll: true }));
    return;
  }
  closePicker({ restoreFocus: true });
}

function onDialogKeydown(event: KeyboardEvent) {
  const dialog = dialogRef.value;
  if (!dialog || !pickerOpen.value) return;

  if (event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    if (yearPickerOpen.value) {
      yearPickerOpen.value = false;
      void nextTick(() => monthToggleBtnRef.value?.focus({ preventScroll: true }));
      return;
    }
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
  <div class="w-full">
    <!-- M3 Outlined DateTime Input Field -->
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
        class="tabular min-w-0 flex-1 bg-transparent py-2 font-mono text-[12.5px] text-on-surface placeholder:font-sans placeholder:text-on-surface-variant/60 outline-none disabled:cursor-not-allowed"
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
        aria-label="清空日期时间"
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
        <CalendarClock class="h-4 w-4" />
      </button>
    </div>

    <!-- Top-Layer Native Dialog M3 Date & 24h Time Picker -->
    <dialog
      ref="dialogRef"
      tabindex="-1"
      class="m3-picker-dialog outline-none"
      :class="
        layout.mode === 'centered'
          ? 'm3-picker-dialog--centered m-auto max-h-[calc(100dvh-1.5rem)] w-[min(368px,calc(100vw-1.5rem))] sm:w-[min(588px,calc(100vw-1.5rem))] overflow-visible border-0 bg-transparent p-0 text-on-surface backdrop:bg-scrim/45 backdrop:backdrop-blur-[1px]'
          : 'm3-picker-dialog--anchored fixed max-h-[calc(100dvh-1.5rem)] w-[min(588px,calc(100vw-1.5rem))] overflow-visible border-0 bg-transparent p-0 text-on-surface backdrop:bg-scrim/10'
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
        <!-- M3 Picker Header -->
        <div class="flex shrink-0 flex-wrap items-start justify-between gap-2 border-b border-outline-variant/50 bg-surface-low/80 px-5 py-3.5">
          <div class="min-w-0">
            <div :id="dialogTitleId" class="md-label-sm text-on-surface-variant">
              {{ label }}
            </div>
            <div class="tabular mt-1 text-[17px] font-bold tracking-[-0.01em] text-on-surface">
              {{ draftSummaryLabel }}
            </div>
          </div>
          <span
            class="shrink-0 rounded-full bg-surface-container px-2.5 py-1 font-mono text-[10.5px] font-semibold text-on-surface-variant"
          >
            {{ zoneDisplay }}
          </span>
        </div>

        <!-- Body: Responsive Calendar + 24h Time Panel -->
        <div class="flex min-h-0 flex-1 flex-col overflow-y-auto scroll-thin sm:flex-row sm:overflow-visible">
          <!-- Left: M3 Calendar Grid / Year-Month Selector -->
          <div class="flex min-w-0 flex-1 flex-col p-4 sm:w-[324px] sm:flex-none">
            <!-- Month / Year Controls -->
            <div class="mb-2.5 flex items-center justify-between gap-1">
              <button
                ref="monthToggleBtnRef"
                type="button"
                class="inline-flex items-center gap-1 rounded-full px-3 py-1.5 text-[13.5px] font-bold text-on-surface transition-colors hover:bg-on-surface/[0.08] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                :class="yearPickerOpen ? 'bg-secondary-container text-on-secondary-container' : ''"
                :aria-expanded="yearPickerOpen"
                @click="toggleYearPicker"
              >
                <span class="tabular">{{ viewYear }}年{{ viewMonth }}月</span>
                <ChevronDown
                  class="h-4 w-4 transition-transform duration-150"
                  :class="yearPickerOpen ? 'rotate-180' : ''"
                />
              </button>

              <div class="flex items-center gap-0.5">
                <button
                  type="button"
                  class="rounded-full px-2.5 py-1 text-[11.5px] font-semibold text-primary transition-colors hover:bg-primary/[0.08] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                  @click="jumpToToday"
                >
                  今天
                </button>
                <button
                  type="button"
                  class="md-icon-btn h-8 w-8"
                  aria-label="上个月"
                  title="上个月 (PageUp)"
                  @click="stepViewMonth(-1)"
                >
                  <ChevronLeft class="h-4 w-4" />
                </button>
                <button
                  type="button"
                  class="md-icon-btn h-8 w-8"
                  aria-label="下个月"
                  title="下个月 (PageDown)"
                  @click="stepViewMonth(1)"
                >
                  <ChevronRight class="h-4 w-4" />
                </button>
              </div>
            </div>

            <!-- Calendar Content Swap: Day Grid <-> Year/Month Selector -->
            <Transition name="m3-picker-view" mode="out-in">
              <!-- Year & Month Selector -->
              <div
                v-if="yearPickerOpen"
                key="year-month-view"
                class="flex flex-col gap-3"
                aria-label="选择年份与月份"
              >
                <div>
                  <div class="mb-1.5 text-[11px] font-semibold text-on-surface-variant">选择年份</div>
                  <div
                    ref="yearGridRef"
                    class="grid max-h-[152px] grid-cols-3 gap-1.5 overflow-y-auto pr-1 scroll-thin"
                  >
                    <button
                      v-for="yr in yearOptions"
                      :key="yr"
                      type="button"
                      :data-year="yr"
                      class="tabular rounded-full py-1.5 font-mono text-[12.5px] font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                      :class="
                        yr === viewYear
                          ? 'bg-primary text-on-primary shadow-m3-1'
                          : 'text-on-surface hover:bg-on-surface/[0.08]'
                      "
                      @click="selectYear(yr)"
                    >
                      {{ yr }}
                    </button>
                  </div>
                </div>

                <div class="border-t border-outline-variant/45 pt-2.5">
                  <div class="mb-1.5 text-[11px] font-semibold text-on-surface-variant">选择月份</div>
                  <div class="grid grid-cols-4 gap-1.5">
                    <button
                      v-for="m in monthOptions"
                      :key="m"
                      type="button"
                      class="tabular rounded-full py-1.5 text-[12px] font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                      :class="
                        m === viewMonth
                          ? 'bg-secondary-container text-on-secondary-container ring-1 ring-primary/40'
                          : 'text-on-surface hover:bg-on-surface/[0.08]'
                      "
                      @click="selectMonthFromSelector(m)"
                    >
                      {{ m }}月
                    </button>
                  </div>
                </div>
              </div>

              <!-- Day Grid View -->
              <div
                v-else
                key="day-grid-view"
                ref="calendarViewportRef"
                class="overflow-hidden"
                @keydown="onCalendarKeydown"
              >
                <!-- Weekday Header -->
                <div class="mb-1 grid grid-cols-7 text-center" role="row">
                  <span
                    v-for="wd in WEEKDAY_SHORT_ZH"
                    :key="wd"
                    role="columnheader"
                    class="py-1 text-[11px] font-semibold text-on-surface-variant"
                  >
                    {{ wd }}
                  </span>
                </div>

                <!-- Animated 6x7 Month Grid -->
                <Transition :name="monthTransitionName" mode="out-in" @enter="onMonthEnter">
                  <div
                    :key="`${viewYear}-${viewMonth}`"
                    role="grid"
                    :aria-label="`${viewYear}年${viewMonth}月日历`"
                    class="grid grid-cols-7 gap-y-1"
                  >
                    <div
                      v-for="cell in calendarCells"
                      :key="cell.key"
                      role="gridcell"
                      :aria-selected="cell.isSelected ? 'true' : 'false'"
                      class="flex items-center justify-center"
                    >
                      <button
                        type="button"
                        :data-date-key="cell.key"
                        :tabindex="cell.isFocused ? 0 : -1"
                        :aria-label="formatDatePartsZh(cell)"
                        :aria-pressed="cell.isSelected"
                        :aria-current="cell.isToday ? 'date' : undefined"
                        class="tabular flex h-9 w-9 items-center justify-center rounded-full text-[12.5px] outline-none transition-colors duration-150 focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-1 focus-visible:ring-offset-surface-high"
                        :class="[
                          cell.isSelected
                            ? 'bg-primary font-bold text-on-primary shadow-m3-1'
                            : cell.isToday
                              ? 'border border-primary font-bold text-primary hover:bg-primary/[0.08]'
                              : cell.inCurrentMonth
                                ? 'font-medium text-on-surface hover:bg-on-surface/[0.08]'
                                : 'font-normal text-on-surface-variant/45 hover:bg-on-surface/[0.06] hover:text-on-surface-variant',
                          !cell.isSelected && sameDateParts(cell, focusedDate)
                            ? 'bg-secondary-container/55'
                            : '',
                        ]"
                        @click="selectDayCell(cell)"
                        @focus="focusedDate = { year: cell.year, month: cell.month, day: cell.day }"
                      >
                        {{ cell.day }}
                      </button>
                    </div>
                  </div>
                </Transition>
              </div>
            </Transition>
          </div>

          <!-- Right / Bottom: Shared M3 24-Hour Time Selector -->
          <div
            class="flex flex-1 flex-col justify-between border-t border-outline-variant/50 bg-surface-low/55 p-4 sm:border-l sm:border-t-0"
          >
            <M3TimePanel
              v-model:hour="draftHour"
              v-model:minute="draftMinute"
              :id-prefix="`${fieldId}-time`"
              compact
              show-now
              @pick-now="pickNowInZone"
              @confirm="confirmSelection"
            />

            <!-- Live Channel-Timezone ISO / DST Check -->
            <div class="mt-3 pt-2.5 border-t border-outline-variant/45">
              <div
                v-if="draftZonedResult.ok"
                class="truncate font-mono text-[10.5px] text-on-surface-variant"
                :title="draftZonedResult.iso"
              >
                ISO: {{ draftZonedResult.iso }}
              </div>
              <div
                v-else
                role="alert"
                class="flex items-start gap-1.5 rounded-[10px] bg-error-container px-2.5 py-1.5 text-[11px] font-medium text-on-error-container"
              >
                <AlertCircle class="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>{{ draftZonedResult.error }}</span>
              </div>
            </div>
          </div>
        </div>

        <!-- M3 Dialog Action Footer -->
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
              :disabled="!draftZonedResult.ok"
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
