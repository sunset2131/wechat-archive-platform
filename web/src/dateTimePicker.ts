import { localDateTimeToZonedIso, safeTimeZone } from "./time";

export interface DateParts {
  year: number;
  month: number; // 1-12
  day: number; // 1-31
}

export interface TimeParts {
  hour: number; // 0-23
  minute: number; // 0-59
}

export interface DateTimeParts extends DateParts, TimeParts {
  second?: number;
}

export interface CalendarCell {
  key: string;
  year: number;
  month: number;
  day: number;
  inCurrentMonth: boolean;
  isToday: boolean;
  isSelected: boolean;
  isFocused: boolean;
  weekdayIndex: number; // 0 = Monday .. 6 = Sunday
}

export type DirectDateTimeParseResult =
  | { ok: true; empty: true; canonical: ""; parts: null }
  | { ok: true; empty: false; canonical: string; parts: DateTimeParts }
  | { ok: false; error: string };

export type DirectTimeParseResult =
  | { ok: true; empty: true; canonical: ""; parts: null }
  | { ok: true; empty: false; canonical: string; parts: TimeParts }
  | { ok: false; error: string };

export const WEEKDAY_SHORT_ZH = ["一", "二", "三", "四", "五", "六", "日"] as const;
export const WEEKDAY_FULL_ZH = [
  "星期一",
  "星期二",
  "星期三",
  "星期四",
  "星期五",
  "星期六",
  "星期日",
] as const;

export const DATETIME_QUICK_TIMES: readonly { label: string; hour: number; minute: number }[] = [
  { label: "00:00", hour: 0, minute: 0 },
  { label: "09:00", hour: 9, minute: 0 },
  { label: "12:00", hour: 12, minute: 0 },
  { label: "18:00", hour: 18, minute: 0 },
  { label: "23:59", hour: 23, minute: 59 },
] as const;

export const MINUTE_QUICK_STEPS = [0, 15, 30, 45] as const;

export const MIN_PICKER_YEAR = 1970;
export const MAX_PICKER_YEAR = 2099;

export function pad2(value: number): string {
  return String(Math.trunc(value)).padStart(2, "0");
}

export function pad4(value: number): string {
  return String(Math.trunc(value)).padStart(4, "0");
}

export function isLeapYear(year: number): boolean {
  return (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
}

export function daysInMonth(year: number, month: number): number {
  if (month < 1 || month > 12) return 0;
  if (month === 2) return isLeapYear(year) ? 29 : 28;
  if (month === 4 || month === 6 || month === 9 || month === 11) return 30;
  return 31;
}

export function isValidCalendarDate(year: number, month: number, day: number): boolean {
  if (!Number.isInteger(year) || !Number.isInteger(month) || !Number.isInteger(day)) return false;
  if (year < 1 || year > 9999) return false;
  if (month < 1 || month > 12) return false;
  const maxDay = daysInMonth(year, month);
  return day >= 1 && day <= maxDay;
}

export function compareDateParts(a: DateParts, b: DateParts): number {
  if (a.year !== b.year) return a.year - b.year;
  if (a.month !== b.month) return a.month - b.month;
  return a.day - b.day;
}

export function sameDateParts(a: DateParts | null | undefined, b: DateParts | null | undefined): boolean {
  if (!a || !b) return false;
  return a.year === b.year && a.month === b.month && a.day === b.day;
}

export function dateKey(parts: DateParts): string {
  return `${pad4(parts.year)}-${pad2(parts.month)}-${pad2(parts.day)}`;
}

/** Monday = 0 .. Sunday = 6 (pure Gregorian calculation in UTC, independent of device timezone). */
export function mondayWeekdayIndex(year: number, month: number, day: number): number {
  const jsDay = new Date(Date.UTC(year, month - 1, day)).getUTCDay(); // 0 = Sun .. 6 = Sat
  return (jsDay + 6) % 7;
}

export function formatDatePartsZh(parts: DateParts): string {
  const weekday = WEEKDAY_FULL_ZH[mondayWeekdayIndex(parts.year, parts.month, parts.day)];
  return `${parts.year}年${parts.month}月${parts.day}日 ${weekday}`;
}

export function formatDateShortZh(parts: DateParts): string {
  const weekdayShort = WEEKDAY_SHORT_ZH[mondayWeekdayIndex(parts.year, parts.month, parts.day)];
  return `${parts.year}年${parts.month}月${parts.day}日 周${weekdayShort}`;
}

export function formatDateTimeLocal(parts: DateTimeParts): string {
  const base = `${pad4(parts.year)}-${pad2(parts.month)}-${pad2(parts.day)}T${pad2(parts.hour)}:${pad2(parts.minute)}`;
  if (parts.second !== undefined && parts.second > 0) {
    return `${base}:${pad2(parts.second)}`;
  }
  return base;
}

export function formatDateTimeDisplay(value: string): string {
  const parsed = parseDirectDateTimeInput(value);
  if (!parsed.ok || parsed.empty) return value;
  const p = parsed.parts;
  const base = `${pad4(p.year)}-${pad2(p.month)}-${pad2(p.day)} ${pad2(p.hour)}:${pad2(p.minute)}`;
  return p.second !== undefined && p.second > 0 ? `${base}:${pad2(p.second)}` : base;
}

export function formatTimeValue(parts: TimeParts): string {
  return `${pad2(parts.hour)}:${pad2(parts.minute)}`;
}

const DIRECT_DATETIME_RE =
  /^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[T\s]+)(\d{1,2}):(\d{1,2})(?::(\d{1,2}))?$/;

const DIRECT_TIME_RE = /^(\d{1,2}):(\d{1,2})$/;

function normalizeUserSeparators(raw: string): string {
  return raw
    .trim()
    .replace(/：/g, ":")
    .replace(/／/g, "/")
    .replace(/－/g, "-")
    .replace(/\s+/g, " ");
}

/**
 * Parse direct keyboard input or canonical `YYYY-MM-DDTHH:mm[:ss]` values.
 * Empty string is valid (`empty: true`). Invalid calendar dates or out-of-range
 * 24-hour times return an immediate Chinese error message.
 */
export function parseDirectDateTimeInput(raw: string): DirectDateTimeParseResult {
  const normalized = normalizeUserSeparators(raw);
  if (!normalized) {
    return { ok: true, empty: true, canonical: "", parts: null };
  }

  const match = DIRECT_DATETIME_RE.exec(normalized);
  if (!match) {
    return {
      ok: false,
      error: "日期时间格式无效，请输入如 2026-12-06 09:30",
    };
  }

  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const hour = Number(match[4]);
  const minute = Number(match[5]);
  const second = match[6] !== undefined ? Number(match[6]) : undefined;

  if (month < 1 || month > 12) {
    return { ok: false, error: "月份需在 01–12 之间" };
  }
  const maxDay = daysInMonth(year, month);
  if (day < 1 || day > maxDay) {
    return { ok: false, error: `日期不存在，${year}年${month}月仅 1–${maxDay} 日` };
  }
  if (hour < 0 || hour > 23 || minute < 0 || minute > 59) {
    return { ok: false, error: "时间需采用 24 小时制（00:00–23:59）" };
  }
  if (second !== undefined && (second < 0 || second > 59)) {
    return { ok: false, error: "秒数需在 00–59 之间" };
  }

  const parts: DateTimeParts = { year, month, day, hour, minute, ...(second !== undefined ? { second } : {}) };
  const canonical =
    second !== undefined && second > 0
      ? `${pad4(year)}-${pad2(month)}-${pad2(day)}T${pad2(hour)}:${pad2(minute)}:${pad2(second)}`
      : `${pad4(year)}-${pad2(month)}-${pad2(day)}T${pad2(hour)}:${pad2(minute)}`;

  return { ok: true, empty: false, canonical, parts };
}

/**
 * Validate a datetime value including explicit channel-timezone / DST checks.
 */
export function validateDateTimeInZone(
  raw: string,
  timeZone?: string | null,
):
  | { ok: true; empty: true; canonical: ""; iso: null; parts: null }
  | { ok: true; empty: false; canonical: string; iso: string; parts: DateTimeParts }
  | { ok: false; error: string } {
  const parsed = parseDirectDateTimeInput(raw);
  if (!parsed.ok) return parsed;
  if (parsed.empty) {
    return { ok: true, empty: true, canonical: "", iso: null, parts: null };
  }
  const zoned = localDateTimeToZonedIso(parsed.canonical, timeZone);
  if (!zoned.ok) {
    return { ok: false, error: zoned.error };
  }
  return {
    ok: true,
    empty: false,
    canonical: parsed.canonical,
    iso: zoned.iso,
    parts: parsed.parts,
  };
}

/**
 * Parse 24-hour wall-clock time (`HH:mm` or `H:mm`). Empty string is valid (`empty: true`).
 */
export function parseDirectTimeInput(raw: string): DirectTimeParseResult {
  const normalized = normalizeUserSeparators(raw);
  if (!normalized) {
    return { ok: true, empty: true, canonical: "", parts: null };
  }
  const match = DIRECT_TIME_RE.exec(normalized);
  if (!match) {
    return { ok: false, error: "时间格式无效，请输入 24 小时制如 09:30" };
  }
  const hour = Number(match[1]);
  const minute = Number(match[2]);
  if (hour < 0 || hour > 23 || minute < 0 || minute > 59) {
    return { ok: false, error: "时间需在 00:00–23:59 之间" };
  }
  const parts: TimeParts = { hour, minute };
  return { ok: true, empty: false, canonical: formatTimeValue(parts), parts };
}

/**
 * Resolve current date and 24-hour clock parts in the specified IANA timezone,
 * never relying on the browser's local timezone.
 */
export function nowPartsInTimeZone(
  timeZone?: string | null,
  referenceDate: Date | number = Date.now(),
): DateTimeParts {
  const safe = safeTimeZone(timeZone);
  const date = referenceDate instanceof Date ? referenceDate : new Date(referenceDate);
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: safe,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);

  const get = (type: Intl.DateTimeFormatPartTypes) =>
    Number(parts.find((item) => item.type === type)?.value ?? "0");
  const rawHour = get("hour");

  return {
    year: get("year"),
    month: get("month"),
    day: get("day"),
    hour: rawHour === 24 ? 0 : rawHour,
    minute: get("minute"),
  };
}

export function shiftMonth(year: number, month: number, deltaMonths: number): { year: number; month: number } {
  const zeroBased = year * 12 + (month - 1) + deltaMonths;
  const nextYear = Math.floor(zeroBased / 12);
  const nextMonth = ((zeroBased % 12) + 12) % 12 + 1;
  return { year: nextYear, month: nextMonth };
}

export function shiftDateByDays(parts: DateParts, deltaDays: number): DateParts {
  const date = new Date(Date.UTC(parts.year, parts.month - 1, parts.day + deltaDays));
  return {
    year: date.getUTCFullYear(),
    month: date.getUTCMonth() + 1,
    day: date.getUTCDate(),
  };
}

export function shiftDateByMonths(parts: DateParts, deltaMonths: number): DateParts {
  const target = shiftMonth(parts.year, parts.month, deltaMonths);
  const clampedDay = Math.min(parts.day, daysInMonth(target.year, target.month));
  return {
    year: target.year,
    month: target.month,
    day: clampedDay,
  };
}

/**
 * Keyboard navigation for the M3 calendar grid (Monday-first weeks).
 * Returns the next focused DateParts, or null if the key is not a calendar nav key.
 */
export function moveCalendarDate(
  current: DateParts,
  key: string,
  shiftKey = false,
): DateParts | null {
  if (key === "ArrowLeft") return shiftDateByDays(current, -1);
  if (key === "ArrowRight") return shiftDateByDays(current, 1);
  if (key === "ArrowUp") return shiftDateByDays(current, -7);
  if (key === "ArrowDown") return shiftDateByDays(current, 7);
  if (key === "Home") {
    const weekday = mondayWeekdayIndex(current.year, current.month, current.day);
    return shiftDateByDays(current, -weekday);
  }
  if (key === "End") {
    const weekday = mondayWeekdayIndex(current.year, current.month, current.day);
    return shiftDateByDays(current, 6 - weekday);
  }
  if (key === "PageUp") {
    return shiftDateByMonths(current, shiftKey ? -12 : -1);
  }
  if (key === "PageDown") {
    return shiftDateByMonths(current, shiftKey ? 12 : 1);
  }
  return null;
}

/**
 * Build a fixed 6-row × 7-column (42-cell) Monday-first calendar grid so
 * month switching never shifts layout height.
 */
export function buildCalendarGrid(options: {
  viewYear: number;
  viewMonth: number;
  selectedDate: DateParts | null;
  focusedDate: DateParts | null;
  todayDate: DateParts;
}): CalendarCell[] {
  const { viewYear, viewMonth, selectedDate, focusedDate, todayDate } = options;
  const firstWeekday = mondayWeekdayIndex(viewYear, viewMonth, 1);
  const start = shiftDateByDays({ year: viewYear, month: viewMonth, day: 1 }, -firstWeekday);
  const cells: CalendarCell[] = [];

  for (let i = 0; i < 42; i += 1) {
    const date = shiftDateByDays(start, i);
    cells.push({
      key: dateKey(date),
      year: date.year,
      month: date.month,
      day: date.day,
      inCurrentMonth: date.year === viewYear && date.month === viewMonth,
      isToday: sameDateParts(date, todayDate),
      isSelected: sameDateParts(date, selectedDate),
      isFocused: sameDateParts(date, focusedDate),
      weekdayIndex: i % 7,
    });
  }

  return cells;
}

export function buildYearRange(centerYear: number, minYear = 2015, maxYear = 2036): number[] {
  const start = Math.max(MIN_PICKER_YEAR, Math.min(minYear, centerYear - 6));
  const end = Math.min(MAX_PICKER_YEAR, Math.max(maxYear, centerYear + 6));
  const years: number[] = [];
  for (let y = start; y <= end; y += 1) {
    years.push(y);
  }
  return years;
}

export function stepHour(hour: number, delta: number): number {
  return ((hour + delta) % 24 + 24) % 24;
}

export function stepMinute(minute: number, delta: number): number {
  return ((minute + delta) % 60 + 60) % 60;
}

export interface RectLike {
  left: number;
  right: number;
  top: number;
  bottom: number;
  width: number;
  height: number;
}

export interface SizeLike {
  width: number;
  height: number;
}

export interface PickerPopoverLayout {
  mode: "anchored" | "centered";
  placement: "bottom" | "top" | "center";
  left: number;
  top: number;
}

export const PICKER_CENTER_BREAKPOINT_PX = 640;

/**
 * Compute anchored popover position inside the viewport with flip & clamping,
 * falling back to centered modal mode on narrow/short viewports or off-screen triggers.
 */
export function computePickerPopoverLayout(
  anchorRect: RectLike,
  panelSize: SizeLike,
  viewport: SizeLike,
  options: { margin?: number; gap?: number } = {},
): PickerPopoverLayout {
  const margin = options.margin ?? 12;
  const gap = options.gap ?? 8;

  const isNarrow = viewport.width < PICKER_CENTER_BREAKPOINT_PX;
  const panelTooLargeForAnchored =
    panelSize.width + margin * 2 > viewport.width ||
    panelSize.height + margin * 2 > viewport.height;
  const triggerInvisible =
    (anchorRect.width === 0 && anchorRect.height === 0) ||
    anchorRect.bottom < 0 ||
    anchorRect.top > viewport.height ||
    anchorRect.right < 0 ||
    anchorRect.left > viewport.width;

  if (isNarrow || panelTooLargeForAnchored || triggerInvisible) {
    const left = Math.max(margin, Math.round((viewport.width - panelSize.width) / 2));
    const top = Math.max(margin, Math.round((viewport.height - panelSize.height) / 2));
    return { mode: "centered", placement: "center", left, top };
  }

  const spaceBelow = viewport.height - anchorRect.bottom - margin;
  const spaceAbove = anchorRect.top - margin;

  let placement: "bottom" | "top" = "bottom";
  let top = anchorRect.bottom + gap;

  if (spaceBelow >= panelSize.height + gap) {
    placement = "bottom";
    top = anchorRect.bottom + gap;
  } else if (spaceAbove >= panelSize.height + gap) {
    placement = "top";
    top = anchorRect.top - panelSize.height - gap;
  } else if (spaceAbove > spaceBelow) {
    placement = "top";
    top = Math.max(margin, anchorRect.top - panelSize.height - gap);
  } else {
    placement = "bottom";
    top = Math.min(viewport.height - panelSize.height - margin, anchorRect.bottom + gap);
  }

  top = Math.max(margin, Math.min(top, viewport.height - panelSize.height - margin));

  let left = anchorRect.left;
  if (left + panelSize.width > viewport.width - margin) {
    left = anchorRect.right - panelSize.width;
  }
  left = Math.max(margin, Math.min(left, viewport.width - panelSize.width - margin));

  return {
    mode: "anchored",
    placement,
    left: Math.round(left),
    top: Math.round(top),
  };
}
