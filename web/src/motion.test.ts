import { describe, expect, it } from "vitest";
import {
  resolveAxisDirection,
  resolveMonthTransitionName,
  resolveRouteViewKey,
  resolveTabTransitionName,
} from "./motion";

describe("M3 motion choreography helpers", () => {
  it("keeps same-page param/query routes on one stable viewKey without remounting", () => {
    expect(
      resolveRouteViewKey({
        path: "/channels/1",
        matchedPath: "/channels/:id",
        viewKey: "channel-detail",
      }),
    ).toBe("channel-detail");
    expect(
      resolveRouteViewKey({
        path: "/channels/42",
        matchedPath: "/channels/:id",
        viewKey: "channel-detail",
      }),
    ).toBe("channel-detail");
    expect(
      resolveRouteViewKey({
        path: "/channels/new",
        matchedPath: "/channels/new",
        viewKey: "channel-editor",
      }),
    ).toBe("channel-editor");
    expect(
      resolveRouteViewKey({
        path: "/channels/7/edit",
        matchedPath: "/channels/:id/edit",
        viewKey: "channel-editor",
      }),
    ).toBe("channel-editor");
    expect(
      resolveRouteViewKey({
        path: "/runs",
        matchedPath: "/runs",
        viewKey: "runs",
      }),
    ).toBe("runs");
    expect(resolveRouteViewKey({ path: "/fallback" })).toBe("/fallback");
  });

  it("computes directional shared-axis X and Y transitions for tabs and settings", () => {
    expect(resolveAxisDirection(0, 2)).toBe("forward");
    expect(resolveAxisDirection(2, 0)).toBe("backward");
    expect(resolveAxisDirection(1, 1)).toBe("none");

    expect(resolveTabTransitionName(0, 1, "x")).toBe("m3-axis-x-forward");
    expect(resolveTabTransitionName(2, 0, "x")).toBe("m3-axis-x-backward");
    expect(resolveTabTransitionName(1, 1, "x")).toBe("m3-fade-through");

    expect(resolveTabTransitionName(0, 3, "y")).toBe("m3-axis-y-forward");
    expect(resolveTabTransitionName(4, 1, "y")).toBe("m3-axis-y-backward");
  });

  it("computes directional calendar month transitions including cross-year boundaries", () => {
    expect(resolveMonthTransitionName(2026, 11, 2026, 12)).toBe("m3-cal-next");
    expect(resolveMonthTransitionName(2026, 12, 2027, 1)).toBe("m3-cal-next");
    expect(resolveMonthTransitionName(2027, 1, 2026, 12)).toBe("m3-cal-prev");
    expect(resolveMonthTransitionName(2026, 12, 2026, 12)).toBe("m3-fade-through");
  });
});
