import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  computeTooltipPosition,
  isKeyboardFocusTarget,
  shouldOpenTooltipOnPointer,
} from "./tooltip";

describe("M3 tooltip positioning and trigger helpers", () => {
  it("centers tooltip above anchor by default when space allows", () => {
    const pos = computeTooltipPosition(
      { left: 200, top: 120, right: 232, bottom: 152, width: 32, height: 32 },
      { width: 80, height: 26 },
      { width: 1280, height: 800 },
    );

    expect(pos).toEqual({
      left: 176,
      top: 88,
      placement: "top",
    });
  });

  it("flips to bottom when anchor is too close to the top viewport edge", () => {
    const pos = computeTooltipPosition(
      { left: 200, top: 14, right: 232, bottom: 46, width: 32, height: 32 },
      { width: 80, height: 26 },
      { width: 1280, height: 800 },
    );

    expect(pos).toEqual({
      left: 176,
      top: 52,
      placement: "bottom",
    });
  });

  it("flips to top when bottom placement would overflow the viewport bottom", () => {
    const pos = computeTooltipPosition(
      { left: 200, top: 750, right: 232, bottom: 782, width: 32, height: 32 },
      { width: 80, height: 26 },
      { width: 1280, height: 800 },
      { preferredPlacement: "bottom" },
    );

    expect(pos).toEqual({
      left: 176,
      top: 718,
      placement: "top",
    });
  });

  it("clamps horizontally within viewport margins near right and left edges", () => {
    const rightEdge = computeTooltipPosition(
      { left: 1240, top: 200, right: 1272, bottom: 232, width: 32, height: 32 },
      { width: 120, height: 26 },
      { width: 1280, height: 800 },
    );
    expect(rightEdge.left).toBe(1152);
    expect(rightEdge.placement).toBe("top");

    const leftEdge = computeTooltipPosition(
      { left: 4, top: 200, right: 36, bottom: 232, width: 32, height: 32 },
      { width: 120, height: 26 },
      { width: 1280, height: 800 },
    );
    expect(leftEdge.left).toBe(8);
  });

  it("prevents sticky touch hover tooltips while allowing mouse/pen pointers", () => {
    expect(shouldOpenTooltipOnPointer("touch", true)).toBe(false);
    expect(shouldOpenTooltipOnPointer("touch", false)).toBe(false);
    expect(shouldOpenTooltipOnPointer("mouse", true)).toBe(true);
    expect(shouldOpenTooltipOnPointer("pen", true)).toBe(true);
    expect(shouldOpenTooltipOnPointer(undefined, true)).toBe(true);
    expect(shouldOpenTooltipOnPointer(undefined, false)).toBe(false);
  });

  it("opens on keyboard focus-visible targets and ignores mouse-click or disabled targets", () => {
    const mkTarget = (opts: {
      focusVisible?: boolean;
      disabled?: boolean;
      ariaDisabled?: string | null;
      throws?: boolean;
    }) =>
      ({
        hasAttribute: (name: string) => name === "disabled" && Boolean(opts.disabled),
        getAttribute: (name: string) => (name === "aria-disabled" ? (opts.ariaDisabled ?? null) : null),
        matches: (selector: string) => {
          if (opts.throws) throw new Error("unsupported selector");
          return selector === ":focus-visible" && Boolean(opts.focusVisible);
        },
      }) as unknown as EventTarget;

    expect(isKeyboardFocusTarget(mkTarget({ focusVisible: true }))).toBe(true);
    expect(isKeyboardFocusTarget(mkTarget({ focusVisible: false }))).toBe(false);
    expect(isKeyboardFocusTarget(mkTarget({ focusVisible: true, disabled: true }))).toBe(false);
    expect(isKeyboardFocusTarget(mkTarget({ focusVisible: true, ariaDisabled: "true" }))).toBe(false);
    expect(isKeyboardFocusTarget(mkTarget({ throws: true }))).toBe(true);
    expect(isKeyboardFocusTarget(null)).toBe(false);
  });
});

describe("M3 hover/focus and channel directory tooltip invariants", () => {
  it("keeps ChatMediaCard aligned with M3 roles, fine-pointer hover, focus-visible, and reduced motion", () => {
    const source = readFileSync(new URL("./components/ChatMediaCard.vue", import.meta.url), "utf-8");

    expect(source).toContain("@media (hover: hover) and (pointer: fine)");
    expect(source).toContain("@media (prefers-reduced-motion: reduce)");
    expect(source).toContain(":focus-visible");
    expect(source).toContain("bg-primary-container");
    expect(source).toContain("text-on-primary-container");
    expect(source).toContain("bg-inverse-surface");
    expect(source).toContain("text-inverse-on-surface");
    expect(source).toContain("m3-media-state-layer");
    expect(source).not.toContain("group-hover/img:scale-[1.03]");
    expect(source).not.toContain("bg-scrim/");
  });

  it("replaces native title on channel directory icon buttons with MdTooltip while preserving aria-label and paused row", () => {
    const channelsView = readFileSync(new URL("./views/ChannelsView.vue", import.meta.url), "utf-8");
    const favoriteBtn = readFileSync(new URL("./components/ui/FavoriteButton.vue", import.meta.url), "utf-8");

    expect(channelsView).toContain("MdTooltip");
    expect(channelsView).toContain('aria-label="删除通道"');
    expect(channelsView).not.toContain('title="删除通道"');
    expect(channelsView).toContain("nextOf(channel).status !== 'paused'");

    expect(favoriteBtn).toContain("MdTooltip");
    expect(favoriteBtn).toContain(":aria-label=\"ariaLabel\"");
    expect(favoriteBtn).not.toContain(":title=");
  });
});
