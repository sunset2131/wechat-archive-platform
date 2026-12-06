import { onMounted, onUnmounted, ref, type Ref } from "vue";

export const DESKTOP_BREAKPOINT_PX = 1024;
export const DESKTOP_MEDIA_QUERY = `(min-width: ${DESKTOP_BREAKPOINT_PX}px)`;

const FOCUSABLE_SELECTOR = [
  "a[href]",
  "area[href]",
  "button:not([disabled])",
  "input:not([disabled]):not([type='hidden'])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  "summary",
  "[tabindex]:not([tabindex='-1'])",
  "[contenteditable='true']",
].join(", ");

export function isDesktopViewport(): boolean {
  if (typeof window === "undefined") return true;
  if (typeof window.innerWidth === "number") {
    return window.innerWidth >= DESKTOP_BREAKPOINT_PX;
  }
  return window.matchMedia?.(DESKTOP_MEDIA_QUERY).matches ?? true;
}

export function useIsDesktop(): Ref<boolean> {
  const isDesktop = ref(isDesktopViewport());
  let mediaQuery: MediaQueryList | null = null;

  function sync() {
    isDesktop.value = isDesktopViewport();
  }

  onMounted(() => {
    sync();
    window.addEventListener("resize", sync);
    if (typeof window.matchMedia === "function") {
      mediaQuery = window.matchMedia(DESKTOP_MEDIA_QUERY);
      mediaQuery.addEventListener?.("change", sync);
    }
  });

  onUnmounted(() => {
    window.removeEventListener("resize", sync);
    mediaQuery?.removeEventListener?.("change", sync);
    mediaQuery = null;
  });

  return isDesktop;
}

export function isElementVisibleForFocus(el: HTMLElement): boolean {
  if (!el.isConnected) return false;
  if (el.hasAttribute("disabled")) return false;
  if (el.getAttribute("aria-hidden") === "true") return false;
  if (el.closest("[inert], [aria-hidden='true']")) return false;

  if (typeof window !== "undefined" && typeof window.getComputedStyle === "function") {
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden" || style.visibility === "collapse") {
      return false;
    }
  }

  if (typeof el.getClientRects === "function") {
    return el.getClientRects().length > 0;
  }

  return true;
}

export function getFocusableElements(container: HTMLElement): HTMLElement[] {
  const candidates = Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR));
  return candidates.filter((el) => {
    const enclosingDialog = el.closest("dialog");
    if (enclosingDialog && enclosingDialog !== container && !enclosingDialog.open) {
      return false;
    }
    return isElementVisibleForFocus(el);
  });
}

export function focusInitialModalElement(
  dialog: HTMLElement,
  initialFocusSelector?: string,
): HTMLElement {
  const selector = initialFocusSelector || "[data-modal-initial-focus]";
  const preferred = dialog.querySelector<HTMLElement>(selector);
  if (preferred && isElementVisibleForFocus(preferred)) {
    preferred.focus({ preventScroll: true });
    return preferred;
  }
  const focusable = getFocusableElements(dialog);
  if (focusable.length > 0) {
    focusable[0].focus({ preventScroll: true });
    return focusable[0];
  }
  dialog.focus({ preventScroll: true });
  return dialog;
}

export function trapModalTabKey(event: KeyboardEvent, dialog: HTMLElement): boolean {
  if (event.key !== "Tab") return false;
  const focusable = getFocusableElements(dialog);
  if (focusable.length === 0) {
    event.preventDefault();
    dialog.focus({ preventScroll: true });
    return true;
  }
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  const active = document.activeElement instanceof HTMLElement ? document.activeElement : null;

  if (event.shiftKey) {
    if (!active || active === first || active === dialog || !dialog.contains(active)) {
      event.preventDefault();
      last.focus();
      return true;
    }
    return false;
  }

  if (!active || active === last || !dialog.contains(active)) {
    event.preventDefault();
    first.focus();
    return true;
  }
  return false;
}

export function restoreModalFocus(
  previousFocus: HTMLElement | null,
  dialog: HTMLElement | null,
  fallback: HTMLElement | null = null,
): boolean {
  const active = document.activeElement;
  const focusLostOrInsideDialog =
    !active ||
    active === document.body ||
    active === document.documentElement ||
    (dialog !== null && dialog.contains(active));

  if (!focusLostOrInsideDialog) return false;

  for (const candidate of [previousFocus, fallback]) {
    if (candidate && isElementVisibleForFocus(candidate)) {
      candidate.focus();
      return true;
    }
  }
  return false;
}

export function isBackdropClick(event: MouseEvent, dialog: HTMLElement): boolean {
  if (event.target !== dialog) return false;
  if (event.detail === 0) return false;
  const rect = dialog.getBoundingClientRect();
  if (rect.width === 0 && rect.height === 0) return false;
  return (
    event.clientX < rect.left ||
    event.clientX > rect.right ||
    event.clientY < rect.top ||
    event.clientY > rect.bottom
  );
}

export function nextTablistIndex(
  currentIndex: number,
  total: number,
  key: string,
): number | null {
  if (total <= 0) return null;
  if (key === "ArrowRight") return (currentIndex + 1) % total;
  if (key === "ArrowLeft") return (currentIndex - 1 + total) % total;
  if (key === "Home") return 0;
  if (key === "End") return total - 1;
  return null;
}

type OverlayDismissHandler = (options?: { restoreFocus?: boolean }) => void;
const transientOverlays = new Set<OverlayDismissHandler>();

export function registerTransientOverlay(dismiss: OverlayDismissHandler): () => void {
  transientOverlays.add(dismiss);
  return () => {
    transientOverlays.delete(dismiss);
  };
}

export function closeAllTransientOverlays(options: { restoreFocus?: boolean } = {}): void {
  for (const dismiss of Array.from(transientOverlays)) {
    dismiss(options);
  }
}
