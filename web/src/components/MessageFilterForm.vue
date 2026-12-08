<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { AlertCircle, Check, ChevronDown, Clock, Regex, Users, X } from "lucide-vue-next";
import { senderAvatarClass } from "../chat";
import { validateDateTimeInZone } from "../dateTimePicker";
import {
  CONTENT_REGEX_MAX_LENGTH,
  CUSTOM_BASE_TYPE_SENTINEL,
  MESSAGE_BASE_TYPE_OPTIONS,
  countCodePoints,
  findSenderSuggestionIndex,
  isPresetBaseType,
  nextSenderSuggestionIndex,
  resolveSenderMenuKeyAction,
  updateDraftSenderUsername,
  validateFilterContentRegex,
  type MessageFilterDraft,
  type SenderMenuKeySource,
  type SenderSuggestion,
} from "../messageFilters";
import { registerTransientOverlay } from "../modal";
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

const regexValue = computed(() => props.modelValue.content_regex ?? "");
const regexLength = computed(() => countCodePoints(regexValue.value));
const regexOverLimit = computed(() => regexLength.value > CONTENT_REGEX_MAX_LENGTH);
const liveRegexError = computed(() => {
  const result = validateFilterContentRegex(regexValue.value);
  return result.ok ? "" : result.error;
});
const regexHintId = computed(() => `${props.idPrefix}-content-regex-hint`);
const regexInputRef = ref<HTMLInputElement | null>(null);

const effectiveValidationError = computed(
  () => props.validationError || liveRegexError.value || liveRangeError.value,
);

function clearRegexOnly() {
  if (props.disabled) return;
  updateField("content_regex", "");
  regexInputRef.value?.focus({ preventScroll: true });
}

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

const senderFieldRef = ref<HTMLElement | null>(null);
const senderInputRef = ref<HTMLInputElement | null>(null);
const senderMenuTriggerRef = ref<HTMLButtonElement | null>(null);
const senderListboxRef = ref<HTMLElement | null>(null);
const senderMenuOpen = ref(false);
const senderInputComposing = ref(false);
const activeSuggestionIndex = ref(-1);
let lastMenuOpener: "input" | "trigger" = "input";
let deferredCloseTimer: number | undefined;

const hasSenderSuggestions = computed(() => props.senderSuggestions.length > 0);
const trimmedSender = computed(() => props.modelValue.sender_username.trim());
const matchedSenderIndex = computed(() =>
  findSenderSuggestionIndex(props.senderSuggestions, props.modelValue.sender_username),
);
const senderListboxId = computed(() => `${props.idPrefix}-sender-listbox`);
const senderHintId = computed(() => `${props.idPrefix}-sender-hint`);
const activeOptionId = computed(() =>
  activeSuggestionIndex.value >= 0 && activeSuggestionIndex.value < props.senderSuggestions.length
    ? `${props.idPrefix}-sender-option-${activeSuggestionIndex.value}`
    : "",
);

function clearDeferredClose() {
  if (deferredCloseTimer !== undefined) {
    window.clearTimeout(deferredCloseTimer);
    deferredCloseTimer = undefined;
  }
}

function scrollActiveOptionIntoView() {
  if (activeSuggestionIndex.value < 0) return;
  senderListboxRef.value
    ?.querySelector<HTMLElement>(`[data-sender-option-index="${activeSuggestionIndex.value}"]`)
    ?.scrollIntoView?.({ block: "nearest" });
}

function openSenderMenu(opener: "input" | "trigger", focusListbox: boolean, initialIndex?: number) {
  if (props.disabled || !hasSenderSuggestions.value) return;
  clearDeferredClose();
  lastMenuOpener = opener;
  const total = props.senderSuggestions.length;
  activeSuggestionIndex.value =
    initialIndex !== undefined
      ? Math.max(0, Math.min(initialIndex, total - 1))
      : matchedSenderIndex.value >= 0
        ? matchedSenderIndex.value
        : 0;
  senderMenuOpen.value = true;
  void nextTick(() => {
    if (focusListbox) senderListboxRef.value?.focus({ preventScroll: true });
    scrollActiveOptionIntoView();
  });
}

function closeSenderMenu(options: { restoreFocus?: boolean; focusTarget?: "input" | "trigger" } = {}) {
  clearDeferredClose();
  if (senderMenuOpen.value && options.restoreFocus) {
    const target = options.focusTarget ?? lastMenuOpener;
    (target === "trigger" ? senderMenuTriggerRef.value : senderInputRef.value)?.focus({
      preventScroll: true,
    });
  }
  senderMenuOpen.value = false;
  activeSuggestionIndex.value = -1;
}

function scheduleDeferredClose() {
  clearDeferredClose();
  deferredCloseTimer = window.setTimeout(() => {
    deferredCloseTimer = undefined;
    if (!senderMenuOpen.value) return;
    if (document.activeElement && senderListboxRef.value?.contains(document.activeElement)) return;
    closeSenderMenu({ restoreFocus: false });
  }, 0);
}

function toggleSenderMenu() {
  if (senderMenuOpen.value) {
    closeSenderMenu({ restoreFocus: true, focusTarget: "trigger" });
  } else {
    openSenderMenu("trigger", true);
  }
}

function selectSenderSuggestion(username: string) {
  emit("update:modelValue", updateDraftSenderUsername(props.modelValue, username));
  closeSenderMenu({ restoreFocus: true, focusTarget: "input" });
}

function clearSenderOnly() {
  if (props.disabled) return;
  emit("update:modelValue", updateDraftSenderUsername(props.modelValue, ""));
  if (senderMenuOpen.value) {
    closeSenderMenu({ restoreFocus: true, focusTarget: "input" });
  } else {
    senderInputRef.value?.focus({ preventScroll: true });
  }
}

function onSenderInputFocus() {
  if (senderMenuOpen.value) lastMenuOpener = "input";
}

function onSenderInput(event: Event) {
  const value = (event.target as HTMLInputElement).value;
  emit("update:modelValue", updateDraftSenderUsername(props.modelValue, value));
  if (senderMenuOpen.value) {
    activeSuggestionIndex.value = findSenderSuggestionIndex(props.senderSuggestions, value);
  }
}

function handleSenderKeydown(source: SenderMenuKeySource, event: KeyboardEvent) {
  const action = resolveSenderMenuKeyAction({
    source,
    event,
    composing: source === "input" && senderInputComposing.value,
    disabled: props.disabled,
    open: senderMenuOpen.value,
    total: props.senderSuggestions.length,
    activeIndex: activeSuggestionIndex.value,
    matchedIndex: matchedSenderIndex.value,
  });
  if (action.type === "noop") return;
  if (action.type === "open") {
    event.preventDefault();
    openSenderMenu(action.opener, action.focusListbox, action.initialIndex);
    return;
  }
  if (action.type === "move") {
    event.preventDefault();
    const next = nextSenderSuggestionIndex(
      activeSuggestionIndex.value,
      props.senderSuggestions.length,
      action.key,
    );
    if (next !== null) {
      activeSuggestionIndex.value = next;
      void nextTick(scrollActiveOptionIntoView);
    }
    return;
  }
  if (action.type === "select") {
    event.preventDefault();
    const chosen = props.senderSuggestions[action.index];
    if (chosen) selectSenderSuggestion(chosen.username);
    return;
  }
  if (action.defer) {
    scheduleDeferredClose();
    return;
  }
  if (action.restoreFocus) event.preventDefault();
  if (action.stopPropagation) event.stopPropagation();
  closeSenderMenu({ restoreFocus: action.restoreFocus, focusTarget: action.focusTarget });
}

function onSenderFieldFocusOut(event: FocusEvent) {
  if (!senderMenuOpen.value) return;
  const nextTarget = event.relatedTarget as Node | null;
  if (nextTarget && senderFieldRef.value?.contains(nextTarget)) return;
  scheduleDeferredClose();
}

function senderOptionClass(item: SenderSuggestion, index: number): string {
  const selected = item.username === trimmedSender.value;
  const active = index === activeSuggestionIndex.value;
  if (selected) {
    return active
      ? "bg-secondary-container text-on-secondary-container ring-2 ring-primary/45"
      : "bg-secondary-container/80 text-on-secondary-container";
  }
  return active
    ? "bg-on-surface/[0.09] text-on-surface ring-1 ring-primary/35"
    : "text-on-surface hover:bg-on-surface/[0.06]";
}

function onDocumentPointerDown(event: Event) {
  const target = event.target as Node | null;
  if (senderMenuOpen.value && target && senderFieldRef.value && !senderFieldRef.value.contains(target)) {
    closeSenderMenu({ restoreFocus: false });
  }
}

watch(
  [() => props.disabled, () => props.senderSuggestions] as const,
  ([isDisabled, nextList]) => {
    if (!senderMenuOpen.value) return;
    if (isDisabled || !nextList.length) {
      const focusInside = Boolean(
        document.activeElement && senderListboxRef.value?.contains(document.activeElement),
      );
      closeSenderMenu({ restoreFocus: !isDisabled && focusInside, focusTarget: "input" });
    } else if (activeSuggestionIndex.value >= nextList.length) {
      activeSuggestionIndex.value = nextList.length - 1;
    }
  },
);

const unregisterOverlay = registerTransientOverlay((opts) => {
  if (senderMenuOpen.value) closeSenderMenu({ restoreFocus: opts?.restoreFocus ?? false });
});

onMounted(() => document.addEventListener("pointerdown", onDocumentPointerDown));
onBeforeUnmount(() => {
  clearDeferredClose();
  unregisterOverlay();
  document.removeEventListener("pointerdown", onDocumentPointerDown);
});
</script>

<template>
  <div :class="compact ? 'space-y-3' : 'space-y-3.5'">
    <!-- Row 1: Keyword, Sender Username, Message Base Type -->
    <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      <div class="min-w-0 space-y-1">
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

      <div class="min-w-0 space-y-1">
        <label
          :for="`${idPrefix}-sender`"
          class="block text-[11.5px] font-semibold text-on-surface-variant"
        >
          发送者用户名（精确匹配）
        </label>
        <div
          ref="senderFieldRef"
          class="relative min-w-0"
          @focusout="onSenderFieldFocusOut"
        >
          <div
            class="flex min-w-0 items-center gap-1 rounded-[12px] border bg-surface-lowest pl-3 pr-1.5 transition-all duration-150"
            :class="[
              disabled
                ? 'cursor-not-allowed border-outline/40 bg-surface-container/60 opacity-60'
                : senderMenuOpen
                  ? 'border-primary ring-2 ring-primary/20'
                  : 'border-outline/60 hover:border-on-surface/50 focus-within:border-primary focus-within:ring-2 focus-within:ring-primary/20',
            ]"
          >
            <input
              :id="`${idPrefix}-sender`"
              ref="senderInputRef"
              type="text"
              autocomplete="off"
              spellcheck="false"
              class="min-w-0 flex-1 bg-transparent py-2 font-mono text-[13px] text-on-surface placeholder:font-sans placeholder:text-on-surface-variant/60 outline-none disabled:cursor-not-allowed"
              :value="modelValue.sender_username"
              :disabled="disabled"
              :role="hasSenderSuggestions ? 'combobox' : undefined"
              :aria-expanded="hasSenderSuggestions ? senderMenuOpen : undefined"
              :aria-controls="hasSenderSuggestions && senderMenuOpen ? senderListboxId : undefined"
              :aria-autocomplete="hasSenderSuggestions ? 'list' : undefined"
              :aria-activedescendant="senderMenuOpen && activeOptionId ? activeOptionId : undefined"
              :aria-describedby="hasSenderSuggestions ? senderHintId : undefined"
              placeholder="填写稳定用户名，如 wxid_..."
              @focus="onSenderInputFocus"
              @compositionstart="senderInputComposing = true"
              @compositionend="senderInputComposing = false"
              @input="onSenderInput"
              @keydown="handleSenderKeydown('input', $event)"
            />
            <button
              v-if="modelValue.sender_username && !disabled"
              type="button"
              class="md-icon-btn h-6 w-6"
              aria-label="清除发送者条件"
              title="清除发送者条件"
              @click="clearSenderOnly"
            >
              <X class="h-3.5 w-3.5" />
            </button>
            <button
              v-if="hasSenderSuggestions"
              ref="senderMenuTriggerRef"
              type="button"
              class="inline-flex h-7 shrink-0 items-center gap-1 rounded-[8px] px-2 text-[11.5px] font-semibold transition-colors outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:pointer-events-none disabled:opacity-40"
              :class="
                senderMenuOpen
                  ? 'bg-secondary-container text-on-secondary-container'
                  : 'bg-surface-container text-on-surface-variant hover:bg-surface-high hover:text-on-surface'
              "
              :disabled="disabled"
              aria-haspopup="listbox"
              :aria-expanded="senderMenuOpen"
              :aria-controls="senderMenuOpen ? senderListboxId : undefined"
              :aria-label="`选择已加载发送者候选（${senderSuggestions.length} 位）`"
              title="从当前会话已加载消息的发送者中选择"
              @click="toggleSenderMenu"
              @keydown="handleSenderKeydown('trigger', $event)"
            >
              <Users class="h-3.5 w-3.5 shrink-0" />
              <span class="tabular font-mono text-[11px]">{{ senderSuggestions.length }}</span>
              <ChevronDown
                class="h-3.5 w-3.5 shrink-0 transition-transform duration-150"
                :class="senderMenuOpen ? 'rotate-180' : ''"
              />
            </button>
          </div>

          <Transition name="m3-dialog">
            <div
              v-if="hasSenderSuggestions && senderMenuOpen"
              :id="senderListboxId"
              ref="senderListboxRef"
              role="listbox"
              tabindex="-1"
              aria-label="当前会话已加载的发送者候选"
              :aria-activedescendant="activeOptionId || undefined"
              class="absolute left-0 right-0 top-full z-30 mt-1.5 max-h-[min(15rem,45vh)] max-w-full space-y-0.5 overflow-y-auto overflow-x-hidden rounded-[20px] border border-outline-variant/65 bg-surface-high p-1.5 text-on-surface shadow-m3-3 outline-none scroll-thin"
              @keydown="handleSenderKeydown('listbox', $event)"
            >
              <button
                v-for="(item, idx) in senderSuggestions"
                :id="`${idPrefix}-sender-option-${idx}`"
                :key="item.username"
                type="button"
                role="option"
                tabindex="-1"
                :aria-selected="item.username === trimmedSender"
                :data-sender-option-index="idx"
                class="flex w-full min-w-0 items-center gap-2.5 rounded-[14px] px-2.5 py-2 text-left transition-colors outline-none"
                :class="senderOptionClass(item, idx)"
                @mouseenter="activeSuggestionIndex = idx"
                @mousedown.prevent
                @click="selectSenderSuggestion(item.username)"
              >
                <span
                  class="flex h-7 w-7 shrink-0 items-center justify-center rounded-[10px] text-[11.5px] font-bold"
                  :class="
                    item.username === trimmedSender
                      ? 'bg-primary text-on-primary'
                      : senderAvatarClass(item.username || item.displayName)
                  "
                >
                  {{ (item.displayName || item.username).slice(0, 1) }}
                </span>
                <span class="min-w-0 flex-1">
                  <span class="block truncate text-[12.5px] font-semibold leading-tight">
                    {{ item.displayName && item.displayName !== item.username ? item.displayName : item.username }}
                  </span>
                  <span
                    v-if="item.displayName && item.displayName !== item.username"
                    class="block truncate font-mono text-[11px] opacity-75"
                  >
                    {{ item.username }}
                  </span>
                </span>
                <Check
                  v-if="item.username === trimmedSender"
                  class="h-4 w-4 shrink-0 text-primary"
                />
              </button>
            </div>
          </Transition>
        </div>
        <p
          v-if="hasSenderSuggestions"
          :id="senderHintId"
          class="break-words text-[11px] leading-snug text-on-surface-variant/85"
        >
          候选仅来自当前会话已加载消息，支持手动输入完整 username 精确匹配。
        </p>
      </div>

      <div class="min-w-0 space-y-1 sm:col-span-2 lg:col-span-1">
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

    <!-- Row 1.5: Temporary PostgreSQL Regex Filter -->
    <div class="min-w-0 space-y-1">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <label
          :for="`${idPrefix}-content-regex`"
          class="inline-flex items-center gap-1.5 text-[11.5px] font-semibold text-on-surface-variant"
        >
          <Regex class="h-3.5 w-3.5 text-primary" />
          临时正则筛选（PostgreSQL <code class="font-mono">~*</code>，忽略大小写）
        </label>
        <span
          class="tabular font-mono text-[10.5px]"
          :class="regexOverLimit ? 'font-bold text-error' : 'text-on-surface-variant/85'"
        >
          {{ regexLength }} / {{ CONTENT_REGEX_MAX_LENGTH }}
        </span>
      </div>
      <div
        class="flex min-w-0 items-center gap-1 rounded-[12px] border bg-surface-lowest pl-3 pr-1.5 transition-all duration-150"
        :class="[
          disabled
            ? 'cursor-not-allowed border-outline/40 bg-surface-container/60 opacity-60'
            : liveRegexError
              ? 'border-error ring-2 ring-error/20'
              : 'border-outline/60 hover:border-on-surface/50 focus-within:border-primary focus-within:ring-2 focus-within:ring-primary/20',
        ]"
      >
        <input
          :id="`${idPrefix}-content-regex`"
          ref="regexInputRef"
          type="text"
          autocomplete="off"
          spellcheck="false"
          class="min-w-0 flex-1 bg-transparent py-2 font-mono text-[13px] text-on-surface placeholder:font-sans placeholder:text-on-surface-variant/60 outline-none disabled:cursor-not-allowed"
          :value="regexValue"
          :disabled="disabled"
          :aria-invalid="liveRegexError ? 'true' : undefined"
          :aria-describedby="regexHintId"
          placeholder="留空不限，例如：(告警|故障).*P[01] 或 [[:digit:]]{4}"
          @input="updateField('content_regex', ($event.target as HTMLInputElement).value)"
        />
        <button
          v-if="regexValue && !disabled"
          type="button"
          class="md-icon-btn h-6 w-6"
          aria-label="清除正则筛选条件"
          title="清除正则筛选条件"
          @click="clearRegexOnly"
        >
          <X class="h-3.5 w-3.5" />
        </button>
      </div>
      <p :id="regexHintId" class="break-words text-[11px] leading-snug text-on-surface-variant/85">
        仅匹配 <code class="font-mono">content_text</code>，与其他条件及已启用通道规则按 AND 取交集（只会进一步缩小结果范围）；语法由 PostgreSQL 后端校验，拒绝 NUL 字符。
      </p>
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
