import { describe, expect, it } from "vitest";
import {
  buildCalendarGrid,
  buildYearRange,
  computePickerPopoverLayout,
  daysInMonth,
  formatDatePartsZh,
  formatDateTimeDisplay,
  formatDateTimeLocal,
  moveCalendarDate,
  nowPartsInTimeZone,
  parseDirectDateTimeInput,
  parseDirectTimeInput,
  shiftMonth,
  stepHour,
  stepMinute,
  validateDateTimeInZone,
} from "./dateTimePicker";

describe("M3 direct datetime and 24-hour time parsing", () => {
  it("normalizes valid direct datetime strings to minute-level canonical YYYY-MM-DDTHH:mm", () => {
    expect(parseDirectDateTimeInput("")).toEqual({
      ok: true,
      empty: true,
      canonical: "",
      parts: null,
    });
    expect(parseDirectDateTimeInput("   ")).toEqual({
      ok: true,
      empty: true,
      canonical: "",
      parts: null,
    });

    expect(parseDirectDateTimeInput("2026-12-06 09:30")).toEqual({
      ok: true,
      empty: false,
      canonical: "2026-12-06T09:30",
      parts: { year: 2026, month: 12, day: 6, hour: 9, minute: 30 },
    });

    expect(parseDirectDateTimeInput("2026/12/6 9：5")).toEqual({
      ok: true,
      empty: false,
      canonical: "2026-12-06T09:05",
      parts: { year: 2026, month: 12, day: 6, hour: 9, minute: 5 },
    });

    expect(parseDirectDateTimeInput("2024-02-29T23:59")).toEqual({
      ok: true,
      empty: false,
      canonical: "2024-02-29T23:59",
      parts: { year: 2024, month: 2, day: 29, hour: 23, minute: 59 },
    });

    expect(formatDateTimeDisplay("2026-12-06T09:30")).toBe("2026-12-06 09:30");
    expect(
      formatDateTimeLocal({ year: 2026, month: 1, day: 2, hour: 0, minute: 5 }),
    ).toBe("2026-01-02T00:05");
  });

  it("immediately rejects invalid calendar dates, out-of-range 24h times, and DST gaps", () => {
    expect(parseDirectDateTimeInput("2026-02-29 10:00").ok).toBe(false);
    expect(parseDirectDateTimeInput("2026-02-30 10:00").ok).toBe(false);
    expect(parseDirectDateTimeInput("2026-13-01 10:00").ok).toBe(false);
    expect(parseDirectDateTimeInput("2026-12-06 24:00").ok).toBe(false);
    expect(parseDirectDateTimeInput("2026-12-06 12:60").ok).toBe(false);
    expect(parseDirectDateTimeInput("2026-12-06").ok).toBe(false);
    expect(parseDirectDateTimeInput("not-a-date").ok).toBe(false);

    const shanghai = validateDateTimeInZone("2026-12-06 09:30", "Asia/Shanghai");
    expect(shanghai).toMatchObject({
      ok: true,
      empty: false,
      canonical: "2026-12-06T09:30",
      iso: "2026-12-06T09:30:00+08:00",
    });

    const nyWinter = validateDateTimeInZone("2026-12-06 09:30", "America/New_York");
    expect(nyWinter).toMatchObject({ ok: true, iso: "2026-12-06T09:30:00-05:00" });

    const nySummer = validateDateTimeInZone("2026-07-06 09:30", "America/New_York");
    expect(nySummer).toMatchObject({ ok: true, iso: "2026-07-06T09:30:00-04:00" });

    const nyDstGap = validateDateTimeInZone("2026-03-08 02:30", "America/New_York");
    expect(nyDstGap.ok).toBe(false);
    if (!nyDstGap.ok) {
      expect(nyDstGap.error).toContain("夏令时");
    }
  });

  it("parses standalone 24-hour schedule window times preserving empty semantics", () => {
    expect(parseDirectTimeInput("")).toEqual({ ok: true, empty: true, canonical: "", parts: null });
    expect(parseDirectTimeInput("00:00")).toEqual({
      ok: true,
      empty: false,
      canonical: "00:00",
      parts: { hour: 0, minute: 0 },
    });
    expect(parseDirectTimeInput("9：5")).toEqual({
      ok: true,
      empty: false,
      canonical: "09:05",
      parts: { hour: 9, minute: 5 },
    });
    expect(parseDirectTimeInput("23:59")).toEqual({
      ok: true,
      empty: false,
      canonical: "23:59",
      parts: { hour: 23, minute: 59 },
    });
    expect(parseDirectTimeInput("24:00").ok).toBe(false);
    expect(parseDirectTimeInput("12:60").ok).toBe(false);
    expect(parseDirectTimeInput("9").ok).toBe(false);
  });

  it("resolves current wall-clock parts strictly in the channel timezone across year boundaries", () => {
    const instant = Date.parse("2026-12-31T16:30:00Z");
    expect(nowPartsInTimeZone("Asia/Shanghai", instant)).toEqual({
      year: 2027,
      month: 1,
      day: 1,
      hour: 0,
      minute: 30,
    });
    expect(nowPartsInTimeZone("America/New_York", instant)).toEqual({
      year: 2026,
      month: 12,
      day: 31,
      hour: 11,
      minute: 30,
    });
    expect(nowPartsInTimeZone("UTC", instant)).toEqual({
      year: 2026,
      month: 12,
      day: 31,
      hour: 16,
      minute: 30,
    });
  });
});

describe("M3 calendar grid, cross-month/cross-year navigation, and 24h stepping", () => {
  it("builds a stable 42-cell Monday-first calendar grid with cross-year leading/trailing cells", () => {
    expect(daysInMonth(2024, 2)).toBe(29);
    expect(daysInMonth(2026, 2)).toBe(28);
    expect(daysInMonth(2000, 2)).toBe(29);
    expect(daysInMonth(1900, 2)).toBe(28);

    // 2026-12-01 is Tuesday (weekdayIndex 1), so cell[0] is Monday 2026-11-30 and trailing cells cross into 2027-01.
    const decGrid = buildCalendarGrid({
      viewYear: 2026,
      viewMonth: 12,
      selectedDate: { year: 2026, month: 12, day: 6 },
      focusedDate: { year: 2026, month: 12, day: 6 },
      todayDate: { year: 2026, month: 12, day: 6 },
    });
    expect(decGrid).toHaveLength(42);
    expect(decGrid[0]).toMatchObject({
      key: "2026-11-30",
      inCurrentMonth: false,
      weekdayIndex: 0,
    });
    expect(decGrid[1]).toMatchObject({
      key: "2026-12-01",
      inCurrentMonth: true,
      weekdayIndex: 1,
    });
    const selectedCell = decGrid.find((c) => c.key === "2026-12-06");
    expect(selectedCell).toMatchObject({
      isSelected: true,
      isToday: true,
      isFocused: true,
      weekdayIndex: 6,
    });
    expect(decGrid[32]).toMatchObject({
      key: "2027-01-01",
      year: 2027,
      month: 1,
      day: 1,
      inCurrentMonth: false,
    });
    expect(formatDatePartsZh({ year: 2026, month: 12, day: 6 })).toBe("2026年12月6日 星期日");
  });

  it("handles cross-month, cross-year, week-edge, and leap-year keyboard navigation", () => {
    expect(shiftMonth(2026, 12, 1)).toEqual({ year: 2027, month: 1 });
    expect(shiftMonth(2026, 1, -1)).toEqual({ year: 2025, month: 12 });

    expect(moveCalendarDate({ year: 2026, month: 12, day: 31 }, "ArrowRight")).toEqual({
      year: 2027,
      month: 1,
      day: 1,
    });
    expect(moveCalendarDate({ year: 2026, month: 1, day: 1 }, "ArrowLeft")).toEqual({
      year: 2025,
      month: 12,
      day: 31,
    });
    expect(moveCalendarDate({ year: 2026, month: 12, day: 6 }, "ArrowUp")).toEqual({
      year: 2026,
      month: 11,
      day: 29,
    });
    expect(moveCalendarDate({ year: 2026, month: 12, day: 28 }, "ArrowDown")).toEqual({
      year: 2027,
      month: 1,
      day: 4,
    });

    // Home/End move to Monday / Sunday of the same week
    expect(moveCalendarDate({ year: 2026, month: 12, day: 3 }, "Home")).toEqual({
      year: 2026,
      month: 11,
      day: 30,
    });
    expect(moveCalendarDate({ year: 2026, month: 12, day: 3 }, "End")).toEqual({
      year: 2026,
      month: 12,
      day: 6,
    });

    // PageUp / PageDown clamp month-end dates accurately across leap and non-leap years
    expect(moveCalendarDate({ year: 2026, month: 1, day: 31 }, "PageDown")).toEqual({
      year: 2026,
      month: 2,
      day: 28,
    });
    expect(moveCalendarDate({ year: 2024, month: 1, day: 31 }, "PageDown")).toEqual({
      year: 2024,
      month: 2,
      day: 29,
    });
    expect(moveCalendarDate({ year: 2024, month: 2, day: 29 }, "PageDown", true)).toEqual({
      year: 2025,
      month: 2,
      day: 28,
    });
    expect(moveCalendarDate({ year: 2026, month: 12, day: 6 }, "Tab")).toBeNull();
  });

  it("wraps 24-hour hour and minute steppers cleanly and builds year ranges", () => {
    expect(stepHour(23, 1)).toBe(0);
    expect(stepHour(0, -1)).toBe(23);
    expect(stepMinute(59, 1)).toBe(0);
    expect(stepMinute(0, -1)).toBe(59);
    expect(stepMinute(55, 10)).toBe(5);

    const years = buildYearRange(2026);
    expect(years).toContain(2015);
    expect(years).toContain(2026);
    expect(years).toContain(2036);
  });

  it("anchors popover on desktop, flips above near bottom, clamps right edge, and centers on narrow screens", () => {
    const below = computePickerPopoverLayout(
      { left: 100, right: 360, top: 120, bottom: 160, width: 260, height: 40 },
      { width: 580, height: 420 },
      { width: 1280, height: 800 },
    );
    expect(below).toEqual({ mode: "anchored", placement: "bottom", left: 100, top: 168 });

    const flippedAbove = computePickerPopoverLayout(
      { left: 780, right: 1040, top: 680, bottom: 720, width: 260, height: 40 },
      { width: 580, height: 420 },
      { width: 1280, height: 800 },
    );
    expect(flippedAbove.mode).toBe("anchored");
    expect(flippedAbove.placement).toBe("top");
    expect(flippedAbove.top).toBe(252);
    expect(flippedAbove.left).toBe(460); // right-aligned to anchor.right = 1040 -> 1040 - 580 = 460

    const narrow = computePickerPopoverLayout(
      { left: 16, right: 350, top: 200, bottom: 240, width: 334, height: 40 },
      { width: 352, height: 500 },
      { width: 390, height: 844 },
    );
    expect(narrow.mode).toBe("centered");
    expect(narrow.placement).toBe("center");
  });
});
