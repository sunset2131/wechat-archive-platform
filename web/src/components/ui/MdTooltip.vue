<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, useId, watch } from "vue";
import {
  computeTooltipPosition,
  isHoverPointerEnvironment,
  isKeyboardFocusTarget,
  shouldOpenTooltipOnPointer,
  type TooltipPlacement,
} from "../../tooltip";

const props = withDefaults(
  defineProps<{
    text: string;
    placement?: TooltipPlacement;
    disabled?: boolean;
    delayMs?: number;
    anchorClass?: string;
  }>(),
  {
    placement: "top",
    disabled: false,
    delayMs: 160,
    anchorClass: "shrink-0",
  },
);

const tooltipId = `md-tooltip-${useId()}`;
const anchorRef = ref<HTMLElement | null>(null);
const tooltipRef = ref<HTMLElement | null>(null);

const visible = ref(false);
const positioned = ref(false);
const coords = ref({ left: 0, top: 0 });
const actualPlacement = ref<TooltipPlacement>(props.placement);

let openTimer: number | undefined;
let hoverActive = false;
let focusActive = false;
let listenersBound = false;

const hasText = computed(() => props.text.trim().length > 0);
const canShow = computed(() => !props.disabled && hasText.value);
const describedBy = computed(() => (visible.value && hasText.value ? tooltipId : undefined));

const tooltipStyle = computed(() => ({
  left: `${coords.value.left}px`,
  top: `${coords.value.top}px`,
  visibility: positioned.value ? ("visible" as const) : ("hidden" as const),
}));

function clearOpenTimer() {
  if (openTimer !== undefined) {
    window.clearTimeout(openTimer);
    openTimer = undefined;
  }
}

function updatePosition() {
  const anchorEl = anchorRef.value;
  const tooltipEl = tooltipRef.value;
  if (!anchorEl || !tooltipEl) return;

  const anchorRect = anchorEl.getBoundingClientRect();
  if (anchorRect.width === 0 && anchorRect.height === 0) return;

  const pos = computeTooltipPosition(
    anchorRect,
    { width: tooltipEl.offsetWidth, height: tooltipEl.offsetHeight },
    { width: window.innerWidth, height: window.innerHeight },
    { preferredPlacement: props.placement },
  );
  coords.value = { left: pos.left, top: pos.top };
  actualPlacement.value = pos.placement;
}

function onWindowKeydown(event: KeyboardEvent) {
  if (event.key === "Escape" && visible.value) {
    hideImmediate();
  }
}

function bindGlobalListeners() {
  if (listenersBound || typeof window === "undefined") return;
  listenersBound = true;
  window.addEventListener("scroll", hideImmediate, { capture: true, passive: true });
  window.addEventListener("resize", updatePosition, { passive: true });
  window.addEventListener("blur", hideImmediate);
  window.addEventListener("keydown", onWindowKeydown);
}

function unbindGlobalListeners() {
  if (!listenersBound || typeof window === "undefined") return;
  listenersBound = false;
  window.removeEventListener("scroll", hideImmediate, true);
  window.removeEventListener("resize", updatePosition);
  window.removeEventListener("blur", hideImmediate);
  window.removeEventListener("keydown", onWindowKeydown);
}

async function showTooltip() {
  if (!canShow.value) return;
  clearOpenTimer();
  const wasVisible = visible.value;
  if (!wasVisible) {
    positioned.value = false;
    visible.value = true;
  }
  bindGlobalListeners();
  await nextTick();
  if (!visible.value) return;
  updatePosition();
  positioned.value = true;
}

function hideImmediate() {
  clearOpenTimer();
  hoverActive = false;
  focusActive = false;
  visible.value = false;
  positioned.value = false;
  unbindGlobalListeners();
}

function onPointerEnter(event: PointerEvent) {
  if (!canShow.value) return;
  if (!shouldOpenTooltipOnPointer(event.pointerType, isHoverPointerEnvironment())) return;
  hoverActive = true;
  if (visible.value) {
    updatePosition();
    return;
  }
  clearOpenTimer();
  if (props.delayMs <= 0) {
    void showTooltip();
    return;
  }
  openTimer = window.setTimeout(() => {
    openTimer = undefined;
    if (hoverActive && canShow.value) {
      void showTooltip();
    }
  }, props.delayMs);
}

function onPointerLeave() {
  clearOpenTimer();
  hoverActive = false;
  if (!focusActive) {
    visible.value = false;
    positioned.value = false;
    unbindGlobalListeners();
  }
}

function onPointerDown() {
  hideImmediate();
}

function onFocusIn(event: FocusEvent) {
  if (!canShow.value) return;
  if (!isKeyboardFocusTarget(event.target)) return;
  focusActive = true;
  void showTooltip();
}

function onFocusOut(event: FocusEvent) {
  const nextTarget = event.relatedTarget as Node | null;
  if (nextTarget && anchorRef.value?.contains(nextTarget)) return;
  focusActive = false;
  if (!hoverActive) {
    visible.value = false;
    positioned.value = false;
    unbindGlobalListeners();
  }
}

watch(canShow, (allowed) => {
  if (!allowed) hideImmediate();
});

watch(
  () => [props.text, props.placement] as const,
  async () => {
    if (!visible.value || !canShow.value) return;
    await nextTick();
    if (visible.value) updatePosition();
  },
);

onUnmounted(() => {
  hideImmediate();
});
</script>

<template>
  <span
    ref="anchorRef"
    class="inline-flex"
    :class="anchorClass"
    @pointerenter="onPointerEnter"
    @pointerleave="onPointerLeave"
    @pointerdown="onPointerDown"
    @focusin="onFocusIn"
    @focusout="onFocusOut"
  >
    <slot :tooltip-id="tooltipId" :described-by="describedBy" :open="visible" />

    <Teleport to="body">
      <Transition name="m3-tooltip">
        <div
          v-if="visible && hasText"
          :id="tooltipId"
          ref="tooltipRef"
          role="tooltip"
          :data-placement="actualPlacement"
          class="m3-tooltip pointer-events-none fixed z-[110] max-w-[240px] select-none rounded-[6px] bg-inverse-surface px-2.5 py-1 text-[11.5px] font-medium leading-[1.35] tracking-[0.01em] text-inverse-on-surface shadow-m3-2 ring-1 ring-inverse-on-surface/10"
          :style="tooltipStyle"
        >
          {{ text }}
        </div>
      </Transition>
    </Teleport>
  </span>
</template>

<style>
.m3-tooltip-enter-active {
  transition:
    opacity 140ms var(--md-motion-effects),
    transform 160ms var(--md-motion-standard);
}

.m3-tooltip-leave-active {
  transition:
    opacity 100ms var(--md-motion-effects),
    transform 100ms var(--md-motion-standard);
}

.m3-tooltip-enter-from[data-placement="top"],
.m3-tooltip-leave-to[data-placement="top"] {
  opacity: 0;
  transform: translateY(3px) scale(0.96);
}

.m3-tooltip-enter-from[data-placement="bottom"],
.m3-tooltip-leave-to[data-placement="bottom"] {
  opacity: 0;
  transform: translateY(-3px) scale(0.96);
}

@media (prefers-reduced-motion: reduce) {
  .m3-tooltip-enter-active,
  .m3-tooltip-leave-active {
    transition: none !important;
  }

  .m3-tooltip-enter-from[data-placement="top"],
  .m3-tooltip-leave-to[data-placement="top"],
  .m3-tooltip-enter-from[data-placement="bottom"],
  .m3-tooltip-leave-to[data-placement="bottom"] {
    transform: none !important;
  }
}
</style>
