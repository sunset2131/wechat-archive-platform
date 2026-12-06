/**
 * Pure M3 motion choreography helpers for page navigation, tab panels, and calendar months.
 */

export type AxisDirection = "forward" | "backward" | "none";

export interface RouteMotionTarget {
  path: string;
  matchedPath?: string;
  viewKey?: unknown;
  navOrder?: unknown;
}

/**
 * Stable view key for `<RouterView>` transitions.
 * Same-page param/query changes (e.g. `/channels/1` -> `/channels/2` or `?q=...`)
 * keep the same key so Vue updates the view in place instead of remounting it.
 */
export function resolveRouteViewKey(route: RouteMotionTarget): string {
  if (typeof route.viewKey === "string" && route.viewKey.trim()) {
    return route.viewKey.trim();
  }
  if (route.matchedPath) {
    return route.matchedPath;
  }
  return route.path;
}

export function resolveAxisDirection(fromIndex: number, toIndex: number): AxisDirection {
  if (!Number.isFinite(fromIndex) || !Number.isFinite(toIndex) || fromIndex === toIndex) {
    return "none";
  }
  return toIndex > fromIndex ? "forward" : "backward";
}

export function resolveTabTransitionName(
  fromIndex: number,
  toIndex: number,
  axis: "x" | "y" = "x",
): string {
  const dir = resolveAxisDirection(fromIndex, toIndex);
  if (axis === "y") {
    if (dir === "forward") return "m3-axis-y-forward";
    if (dir === "backward") return "m3-axis-y-backward";
    return "m3-fade-through";
  }
  if (dir === "forward") return "m3-axis-x-forward";
  if (dir === "backward") return "m3-axis-x-backward";
  return "m3-fade-through";
}

export function resolveMonthTransitionName(
  fromYear: number,
  fromMonth: number,
  toYear: number,
  toMonth: number,
): "m3-cal-next" | "m3-cal-prev" | "m3-fade-through" {
  const fromKey = fromYear * 12 + fromMonth;
  const toKey = toYear * 12 + toMonth;
  if (toKey > fromKey) return "m3-cal-next";
  if (toKey < fromKey) return "m3-cal-prev";
  return "m3-fade-through";
}

/**
 * Mark a leaving panel element `inert` immediately so keyboard/pointer focus
 * cannot linger on controls inside a departing tab or collapsible panel.
 */
export function markElementInert(el: Element | null | undefined): void {
  if (el instanceof HTMLElement) {
    el.setAttribute("inert", "");
    el.inert = true;
  }
}

export function clearElementInert(el: Element | null | undefined): void {
  if (el instanceof HTMLElement) {
    el.removeAttribute("inert");
    el.inert = false;
  }
}

export function prefersReducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false;
  }
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}
