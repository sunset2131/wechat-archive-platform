<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from "vue";
import {
  focusInitialModalElement,
  isBackdropClick,
  restoreModalFocus,
  trapModalTabKey,
} from "../../modal";

const props = withDefaults(
  defineProps<{
    open: boolean;
    variant?: "center" | "fullscreen" | "sheet-left";
    ariaLabel?: string;
    ariaLabelledby?: string;
    ariaDescribedby?: string;
    dialogClass?: string;
    closeOnBackdrop?: boolean;
    closeOnEscape?: boolean;
    initialFocusSelector?: string;
    returnFocusTo?: HTMLElement | null;
  }>(),
  {
    variant: "center",
    ariaLabel: undefined,
    ariaLabelledby: undefined,
    ariaDescribedby: undefined,
    dialogClass: "",
    closeOnBackdrop: true,
    closeOnEscape: true,
    initialFocusSelector: undefined,
    returnFocusTo: null,
  },
);

const emit = defineEmits<{
  close: [];
}>();

const dialogRef = ref<HTMLDialogElement | null>(null);
let previousFocus: HTMLElement | null = null;
let isDialogOpen = false;

const variantClasses = computed(() => {
  if (props.variant === "fullscreen") {
    return "fixed inset-0 m-0 h-[100dvh] max-h-none w-screen max-w-none overflow-hidden border-0 bg-surface p-0 text-on-surface backdrop:bg-scrim/45";
  }
  if (props.variant === "sheet-left") {
    return "fixed inset-y-0 left-0 right-auto m-0 h-[100dvh] max-h-none w-80 max-w-[85vw] overflow-hidden rounded-r-[28px] border-0 bg-surface-low p-0 text-on-surface shadow-m3-4 backdrop:bg-scrim/45 backdrop:backdrop-blur-[1px]";
  }
  return "m-auto max-h-[calc(100dvh-2rem)] w-[min(420px,calc(100vw-2rem))] overflow-visible border-0 bg-transparent p-0 text-on-surface backdrop:bg-scrim/50 backdrop:backdrop-blur-[2px]";
});

function capturePreviousFocus(element: HTMLDialogElement) {
  const active = document.activeElement;
  if (active instanceof HTMLElement && !element.contains(active) && active !== document.body) {
    previousFocus = active;
  } else {
    previousFocus = null;
  }
}

async function openDialog(element: HTMLDialogElement) {
  if (!isDialogOpen) {
    capturePreviousFocus(element);
  }
  if (!element.open) {
    if (typeof element.showModal === "function") {
      element.showModal();
    } else {
      element.setAttribute("open", "");
    }
  }
  isDialogOpen = true;
  const focused = focusInitialModalElement(element, props.initialFocusSelector);
  if (focused === element) {
    await nextTick();
    if (props.open && dialogRef.value === element && element.open) {
      focusInitialModalElement(element, props.initialFocusSelector);
    }
  }
}

function closeDialog(element: HTMLDialogElement | null, shouldRestoreFocus = true) {
  const hadOpen = isDialogOpen || Boolean(element?.open);
  isDialogOpen = false;
  if (element?.open) {
    if (typeof element.close === "function") {
      element.close();
    } else {
      element.removeAttribute("open");
    }
  }
  const target = previousFocus;
  previousFocus = null;
  if (hadOpen && shouldRestoreFocus) {
    restoreModalFocus(target, element, props.returnFocusTo);
  }
}

function requestClose() {
  emit("close");
}

function onCancel(event: Event) {
  event.preventDefault();
  if (props.closeOnEscape) {
    requestClose();
  }
}

function onKeydown(event: KeyboardEvent) {
  const element = dialogRef.value;
  if (!element || !props.open) return;
  if (event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    if (props.closeOnEscape) {
      requestClose();
    }
    return;
  }
  if (event.key === "Tab") {
    trapModalTabKey(event, element);
  }
}

function onClick(event: MouseEvent) {
  const element = dialogRef.value;
  if (!element || !props.open || !props.closeOnBackdrop) return;
  if (isBackdropClick(event, element)) {
    requestClose();
  }
}

function focusInitial() {
  const element = dialogRef.value;
  if (element && props.open && element.open) {
    focusInitialModalElement(element, props.initialFocusSelector);
  }
}

watch(
  [() => props.open, dialogRef],
  ([open, element]) => {
    if (!element) return;
    if (open) {
      void openDialog(element);
    } else {
      closeDialog(element, true);
    }
  },
  { flush: "post", immediate: true },
);

onUnmounted(() => {
  closeDialog(dialogRef.value, true);
});

defineExpose({
  dialogRef,
  focusInitial,
});
</script>

<template>
  <dialog
    ref="dialogRef"
    tabindex="-1"
    class="m3-modal-dialog outline-none"
    :class="[variantClasses, dialogClass]"
    :data-variant="variant"
    :aria-label="ariaLabel"
    :aria-labelledby="ariaLabelledby"
    :aria-describedby="ariaDescribedby"
    @cancel="onCancel"
    @keydown="onKeydown"
    @click="onClick"
  >
    <slot v-if="open" />
  </dialog>
</template>
