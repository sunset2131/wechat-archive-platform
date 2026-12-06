export type TooltipPlacement = "top" | "bottom";

export interface TooltipRect {
  left: number;
  top: number;
  right: number;
  bottom: number;
  width: number;
  height: number;
}

export interface TooltipSize {
  width: number;
  height: number;
}

export interface TooltipViewport {
  width: number;
  height: number;
}

export interface TooltipPositionOptions {
  preferredPlacement?: TooltipPlacement;
  offset?: number;
  margin?: number;
}

export interface TooltipPosition {
  left: number;
  top: number;
  placement: TooltipPlacement;
}

export const DEFAULT_TOOLTIP_OFFSET_PX = 6;
export const DEFAULT_TOOLTIP_MARGIN_PX = 8;

export function computeTooltipPosition(
  anchor: TooltipRect,
  tooltip: TooltipSize,
  viewport: TooltipViewport,
  options: TooltipPositionOptions = {},
): TooltipPosition {
  const preferred = options.preferredPlacement ?? "top";
  const offset = options.offset ?? DEFAULT_TOOLTIP_OFFSET_PX;
  const margin = options.margin ?? DEFAULT_TOOLTIP_MARGIN_PX;

  const topCandidate = anchor.top - tooltip.height - offset;
  const bottomCandidate = anchor.bottom + offset;

  const fitsTop = topCandidate >= margin;
  const fitsBottom = bottomCandidate + tooltip.height <= viewport.height - margin;

  let placement: TooltipPlacement = preferred;
  if (preferred === "top" && !fitsTop) {
    const spaceAbove = anchor.top - margin;
    const spaceBelow = viewport.height - anchor.bottom - margin;
    if (fitsBottom || spaceBelow > spaceAbove) {
      placement = "bottom";
    }
  } else if (preferred === "bottom" && !fitsBottom) {
    const spaceAbove = anchor.top - margin;
    const spaceBelow = viewport.height - anchor.bottom - margin;
    if (fitsTop || spaceAbove > spaceBelow) {
      placement = "top";
    }
  }

  const rawTop = placement === "top" ? topCandidate : bottomCandidate;
  const maxTop = Math.max(margin, viewport.height - tooltip.height - margin);
  const clampedTop = Math.min(Math.max(rawTop, margin), maxTop);

  const centeredLeft = anchor.left + (anchor.width - tooltip.width) / 2;
  const maxLeft = Math.max(margin, viewport.width - tooltip.width - margin);
  const clampedLeft = Math.min(Math.max(centeredLeft, margin), maxLeft);

  return {
    left: Math.round(clampedLeft),
    top: Math.round(clampedTop),
    placement,
  };
}

export function shouldOpenTooltipOnPointer(
  pointerType: string | undefined,
  hoverCapable: boolean,
): boolean {
  if (pointerType === "touch") return false;
  if (pointerType === "mouse" || pointerType === "pen") return true;
  return hoverCapable;
}

export function isHoverPointerEnvironment(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return true;
  }
  return window.matchMedia("(hover: hover) and (pointer: fine)").matches;
}

export function isKeyboardFocusTarget(target: EventTarget | null): boolean {
  if (!target || typeof (target as Element).matches !== "function") {
    return false;
  }
  const el = target as Element;
  if (el.hasAttribute("disabled") || el.getAttribute("aria-disabled") === "true") {
    return false;
  }
  try {
    return el.matches(":focus-visible");
  } catch {
    return true;
  }
}
