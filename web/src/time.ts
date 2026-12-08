/**
 * Time formatting shared by every management screen.
 *
 * Absolute time is the primary value.  Relative hints are only added inside
 * a 60 minute window, and every value is rendered in the channel timezone so
 * two administrators on different devices see the same clock.
 */

export const DEFAULT_TIME_ZONE = "Asia/Shanghai";
export const DEFAULT_OFFSET = "UTC+08:00";
export const RELATIVE_WINDOW_MS = 60 * 60 * 1000;

const safeZones = new Map<string, string>();
const formatters = new Map<string, Intl.DateTimeFormat>();

function formatter(kind: string, locale: string, timeZone: string, options: Intl.DateTimeFormatOptions) {
  const key = `${timeZone}:${kind}`;
  let result = formatters.get(key);
  if (!result) {
    result = new Intl.DateTimeFormat(locale, { ...options, timeZone });
    formatters.set(key, result);
  }
  return result;
}

export function safeTimeZone(timeZone?: string | null): string {
  if (!timeZone) return DEFAULT_TIME_ZONE;
  const cached = safeZones.get(timeZone);
  if (cached) return cached;
  try {
    new Intl.DateTimeFormat("en-US", { timeZone }).format(0);
    safeZones.set(timeZone, timeZone);
  } catch {
    safeZones.set(timeZone, DEFAULT_TIME_ZONE);
    return DEFAULT_TIME_ZONE;
  }
  return timeZone;
}

function zoneLabel(date: Date, timeZone: string): string {
  const part = formatter("offset", "en-US", timeZone, {
    timeZoneName: "longOffset",
  })
    .formatToParts(date)
    .find((entry) => entry.type === "timeZoneName")?.value;
  if (!part) return timeZone;
  if (part === "GMT" || part === "UTC") return "UTC+00:00";
  const offset = part.replace(/^GMT/, "UTC");
  return /^UTC[+-]\d{2}:\d{2}$/.test(offset) ? offset : `${offset} ${timeZone}`;
}

function dateParts(date: Date, timeZone: string, seconds: boolean) {
  return formatter(seconds ? "seconds" : "minutes", "en-CA", timeZone, {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    ...(seconds ? { second: "2-digit" } : {}),
    hourCycle: "h23",
  }).formatToParts(date);
}

function part(parts: Intl.DateTimeFormatPart[], type: Intl.DateTimeFormatPartTypes): string {
  return parts.find((entry) => entry.type === type)?.value ?? "";
}

function parse(value: string | Date | null | undefined): Date | null {
  if (!value) return null;
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

export interface AbsoluteOptions {
  timeZone?: string | null;
  seconds?: boolean;
  withZone?: boolean;
  /** Beijing time is the default deployment zone; hide its +08:00 suffix. */
  hideDefaultOffset?: boolean;
}

/** `2026-12-06 10:42` (default) or `2026-12-06 10:42:17`. */
export function formatAbsolute(
  value: string | Date | null | undefined,
  options: AbsoluteOptions = {},
): string {
  const date = parse(value);
  if (!date) return "—";
  const timeZone = safeTimeZone(options.timeZone);
  const parts = dateParts(date, timeZone, options.seconds === true);
  const text = `${part(parts, "year")}-${part(parts, "month")}-${part(parts, "day")} ${part(
    parts,
    "hour",
  )}:${part(parts, "minute")}${options.seconds ? `:${part(parts, "second")}` : ""}`;
  if (options.withZone === false) return text;
  const zone = zoneLabel(date, timeZone);
  if (options.hideDefaultOffset && zone === DEFAULT_OFFSET) return text;
  return `${text} ${zone}`;
}

export function formatClock(
  value: string | Date | null | undefined,
  timeZone?: string | null,
  seconds = false,
): string {
  const date = parse(value);
  if (!date) return "—";
  const parts = dateParts(date, safeTimeZone(timeZone), seconds);
  return `${part(parts, "hour")}:${part(parts, "minute")}${
    seconds ? `:${part(parts, "second")}` : ""
  }`;
}

/** Calendar day label used by the chat timeline, e.g. `2026年12月6日 星期日`. */
export function formatDateLabel(
  value: string | Date | null | undefined,
  timeZone?: string | null,
): string {
  const date = parse(value);
  if (!date) return "—";
  const safe = safeTimeZone(timeZone);
  const parts = dateParts(date, safe, false);
  const weekday = formatter("weekday", "zh-CN", safe, {
    weekday: "long",
  }).format(date);
  return `${Number(part(parts, "year"))}年${Number(part(parts, "month"))}月${Number(
    part(parts, "day"),
  )}日 ${weekday}`;
}

/** Stable day key (`YYYY-MM-DD` in the channel timezone) used for grouping. */
export function dayKey(
  value: string | Date | null | undefined,
  timeZone?: string | null,
): string {
  const date = parse(value);
  if (!date) return "";
  const parts = dateParts(date, safeTimeZone(timeZone), false);
  return `${part(parts, "year")}-${part(parts, "month")}-${part(parts, "day")}`;
}

/** Relative hint limited to ±60 minutes; `null` means "show absolute only". */
export function relativeHint(
  value: string | Date | null | undefined,
  now: number = Date.now(),
  timeZone?: string | null,
): string | null {
  void timeZone;
  const date = parse(value);
  if (!date) return null;
  const diff = date.getTime() - now;
  if (Math.abs(diff) > RELATIVE_WINDOW_MS) return null;
  const minutes = Math.floor(Math.abs(diff) / 60_000);
  if (minutes >= 60) return null;
  if (diff >= 0) {
    return diff < 60_000 ? "即将" : `${minutes} 分钟后`;
  }
  return diff > -60_000 ? "刚刚" : `${minutes} 分钟前`;
}

export interface ScheduleInput {
  enabled: boolean;
  timeZone?: string | null;
  now?: number;
}

export interface ScheduleDisplay {
  absolute: string;
  relative: string | null;
  status: "paused" | "unscheduled" | "due" | "scheduled";
  label: string | null;
}

export function scheduleNext(
  nextRunAt: string | null | undefined,
  { enabled, timeZone, now = Date.now() }: ScheduleInput,
): ScheduleDisplay {
  if (!enabled) {
    return { absolute: "—", relative: null, status: "paused", label: "已暂停" };
  }
  if (!nextRunAt) {
    return { absolute: "—", relative: null, status: "unscheduled", label: "未排程" };
  }
  const absolute = formatAbsolute(nextRunAt, { timeZone, hideDefaultOffset: true });
  const target = parse(nextRunAt);
  if (target && target.getTime() <= now) {
    return { absolute, relative: null, status: "due", label: "已到期" };
  }
  return {
    absolute,
    relative: relativeHint(nextRunAt, now, timeZone),
    status: "scheduled",
    label: null,
  };
}

export function scheduleLast(
  lastRunAt: string | null | undefined,
  timeZone?: string | null,
  now: number = Date.now(),
): { absolute: string; relative: string | null } {
  return {
    absolute: formatAbsolute(lastRunAt, { timeZone, hideDefaultOffset: true }),
    relative: relativeHint(lastRunAt, now, timeZone),
  };
}

export function runStartDisplay(
  run: {
    status: string;
    started_at: string | null;
    created_at?: string | null;
  },
  timeZone?: string | null,
): { primary: string; secondary: string | null; waiting: boolean } {
  if (run.status === "pending") {
    return {
      primary: "等待执行",
      secondary: run.created_at
        ? `排队时间 ${formatAbsolute(run.created_at, { timeZone, seconds: true })}`
        : null,
      waiting: true,
    };
  }
  return {
    primary: formatAbsolute(run.started_at, { timeZone, seconds: true }),
    secondary: null,
    waiting: false,
  };
}

function zonedWallClockAsUtcMs(instantMs: number, timeZone: string): number {
  const parts = dateParts(new Date(instantMs), timeZone, true);
  const year = Number(part(parts, "year"));
  const month = Number(part(parts, "month"));
  const day = Number(part(parts, "day"));
  const rawHour = Number(part(parts, "hour"));
  const hour = rawHour === 24 ? 0 : rawHour;
  const minute = Number(part(parts, "minute"));
  const second = Number(part(parts, "second"));
  return Date.UTC(year, month - 1, day, hour, minute, second);
}

function formatOffsetMs(offsetMs: number): string {
  const sign = offsetMs >= 0 ? "+" : "-";
  const totalMinutes = Math.round(Math.abs(offsetMs) / 60_000);
  const hours = String(Math.floor(totalMinutes / 60)).padStart(2, "0");
  const minutes = String(totalMinutes % 60).padStart(2, "0");
  return `${sign}${hours}:${minutes}`;
}

/** Numeric ISO 8601 offset for `value` in `timeZone`, e.g. `+08:00`, `+00:00`, `-05:00`. */
export function formatZoneOffset(
  value: string | Date | number = Date.now(),
  timeZone?: string | null,
): string {
  const rawMs =
    typeof value === "number"
      ? value
      : value instanceof Date
        ? value.getTime()
        : parse(value)?.getTime() ?? Date.now();
  const wholeSecMs = Math.floor(rawMs / 1000) * 1000;
  const safe = safeTimeZone(timeZone);
  const offsetMs = zonedWallClockAsUtcMs(wholeSecMs, safe) - wholeSecMs;
  return formatOffsetMs(offsetMs);
}

/** Human-readable conversion timezone label shown beside date inputs, e.g. `Asia/Shanghai (UTC+08:00)`. */
export function timeZoneDisplayLabel(
  timeZone?: string | null,
  referenceDate: Date | number = Date.now(),
): string {
  const safe = safeTimeZone(timeZone);
  const offset = formatZoneOffset(referenceDate, safe);
  return `${safe} (UTC${offset})`;
}

export type ZonedIsoResult =
  | { ok: true; iso: string; offset: string; timeZone: string }
  | { ok: false; error: string };

const LOCAL_DATETIME_RE = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/;

/**
 * Convert a `datetime-local` wall-clock value (`YYYY-MM-DDTHH:mm[:ss]`) into an
 * explicit offset ISO 8601 string in `timeZone`, never relying on browser local timezone.
 */
export function localDateTimeToZonedIso(
  localValue: string,
  timeZone?: string | null,
): ZonedIsoResult {
  const trimmed = localValue.trim();
  const match = LOCAL_DATETIME_RE.exec(trimmed);
  if (!match) {
    return { ok: false, error: "时间格式无效，请重新选择日期与时间" };
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const hour = Number(match[4]);
  const minute = Number(match[5]);
  const second = Number(match[6] || "0");

  if (month < 1 || month > 12 || day < 1 || day > 31 || hour > 23 || minute > 59 || second > 59) {
    return { ok: false, error: "时间数值超出有效范围" };
  }
  const wallUtcMs = Date.UTC(year, month - 1, day, hour, minute, second);
  const checkDate = new Date(wallUtcMs);
  if (
    checkDate.getUTCFullYear() !== year ||
    checkDate.getUTCMonth() + 1 !== month ||
    checkDate.getUTCDate() !== day
  ) {
    return { ok: false, error: "日期不存在，请检查月份与天数" };
  }

  const safe = safeTimeZone(timeZone);
  const offset1 = zonedWallClockAsUtcMs(wallUtcMs, safe) - wallUtcMs;
  const candidate1 = wallUtcMs - offset1;
  const offset2 = zonedWallClockAsUtcMs(candidate1, safe) - candidate1;
  const candidate2 = wallUtcMs - offset2;

  let resolvedInstant = candidate2;
  let resolvedOffset = offset2;
  if (zonedWallClockAsUtcMs(resolvedInstant, safe) !== wallUtcMs) {
    if (zonedWallClockAsUtcMs(candidate1, safe) === wallUtcMs) {
      resolvedInstant = candidate1;
      resolvedOffset = offset1;
    } else {
      return {
        ok: false,
        error: `该时间在时区 ${safe} 的夏令时切换间隙中不存在，请调整时间`,
      };
    }
  }

  const offset = formatOffsetMs(resolvedOffset);
  const iso = `${match[1]}-${match[2]}-${match[3]}T${match[4]}:${match[5]}:${String(second).padStart(2, "0")}${offset}`;
  return { ok: true, iso, offset, timeZone: safe };
}
