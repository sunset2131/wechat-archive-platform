import { describe, expect, it } from "vitest";
import {
  DESKTOP_BREAKPOINT_PX,
  isBackdropClick,
  nextTablistIndex,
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
});
