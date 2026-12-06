import { describe, expect, it, vi } from "vitest";
import {
  DESKTOP_BREAKPOINT_PX,
  closeAllTransientOverlays,
  isBackdropClick,
  nextTablistIndex,
  registerTransientOverlay,
} from "./modal";

describe("modal & tablist keyboard helpers", () => {
  it("computes horizontal tablist arrow, Home, and End navigation with wrap-around", () => {
    expect(nextTablistIndex(0, 3, "ArrowRight")).toBe(1);
    expect(nextTablistIndex(2, 3, "ArrowRight")).toBe(0);
    expect(nextTablistIndex(0, 3, "ArrowLeft")).toBe(2);
    expect(nextTablistIndex(1, 3, "ArrowLeft")).toBe(0);
    expect(nextTablistIndex(2, 3, "Home")).toBe(0);
    expect(nextTablistIndex(0, 3, "End")).toBe(2);
    expect(nextTablistIndex(1, 3, "Enter")).toBeNull();
    expect(nextTablistIndex(0, 0, "ArrowRight")).toBeNull();
  });

  it("distinguishes pointer backdrop clicks from inside clicks and keyboard clicks", () => {
    const dialog = {
      getBoundingClientRect: () => ({
        left: 0,
        right: 320,
        top: 0,
        bottom: 844,
        width: 320,
        height: 844,
      }),
    } as unknown as HTMLElement;

    expect(
      isBackdropClick(
        { target: dialog, detail: 1, clientX: 350, clientY: 200 } as unknown as MouseEvent,
        dialog,
      ),
    ).toBe(true);
    expect(
      isBackdropClick(
        { target: dialog, detail: 1, clientX: 120, clientY: 200 } as unknown as MouseEvent,
        dialog,
      ),
    ).toBe(false);
    expect(
      isBackdropClick(
        { target: dialog, detail: 0, clientX: 0, clientY: 0 } as unknown as MouseEvent,
        dialog,
      ),
    ).toBe(false);
    expect(
      isBackdropClick(
        { target: {} as HTMLElement, detail: 1, clientX: 350, clientY: 200 } as unknown as MouseEvent,
        dialog,
      ),
    ).toBe(false);
  });

  it("matches Tailwind lg desktop breakpoint", () => {
    expect(DESKTOP_BREAKPOINT_PX).toBe(1024);
  });

  it("dismisses registered transient overlays and respects unregistration", () => {
    const first = vi.fn();
    const second = vi.fn();
    const unregisterFirst = registerTransientOverlay(first);
    const unregisterSecond = registerTransientOverlay(second);

    closeAllTransientOverlays({ restoreFocus: false });
    expect(first).toHaveBeenCalledWith({ restoreFocus: false });
    expect(second).toHaveBeenCalledWith({ restoreFocus: false });

    unregisterFirst();
    first.mockClear();
    second.mockClear();

    closeAllTransientOverlays({ restoreFocus: true });
    expect(first).not.toHaveBeenCalled();
    expect(second).toHaveBeenCalledWith({ restoreFocus: true });

    unregisterSecond();
  });
});
