import { describe, expect, it } from "vitest";
import {
  dayKey,
  formatAbsolute,
  formatClock,
  formatDateLabel,
  formatZoneOffset,
  localDateTimeToZonedIso,
  relativeHint,
  runStartDisplay,
  scheduleLast,
  scheduleNext,
  timeZoneDisplayLabel,
} from "./time";

describe("absolute time", () => {
  it("renders midnight as 00:00 with an explicit UTC offset", () => {
    const value = "2026-12-05T16:42:17Z";
    expect(formatAbsolute(value, { timeZone: "Asia/Shanghai" })).toBe(
      "2026-12-06 00:42 UTC+08:00",
    );
    expect(formatAbsolute(value, { timeZone: "Asia/Shanghai", seconds: true })).toBe(
      "2026-12-06 00:42:17 UTC+08:00",
    );
  });

  it("crosses year boundaries in the channel timezone", () => {
    const value = "2026-12-31T16:30:00Z";
    expect(formatAbsolute(value, { timeZone: "Asia/Shanghai", seconds: true })).toBe(
      "2027-01-01 00:30:00 UTC+08:00",
    );
    expect(formatDateLabel(value, "Asia/Shanghai")).toBe("2027年1月1日 星期五");
    expect(dayKey(value, "Asia/Shanghai")).toBe("2027-01-01");
  });

  it("keeps the same instant consistent across device timezones", () => {
    const value = "2026-12-06T10:42:17Z";
    expect(formatAbsolute(value, { timeZone: "UTC", seconds: true })).toBe(
      "2026-12-06 10:42:17 UTC+00:00",
    );
    expect(formatAbsolute(value, { timeZone: "America/New_York", seconds: true })).toBe(
      "2026-12-06 05:42:17 UTC-05:00",
    );
    expect(formatClock(value, "Asia/Shanghai", true)).toBe("18:42:17");
  });

  it("renders empty and invalid values as a dash", () => {
    expect(formatAbsolute(null, { timeZone: "Asia/Shanghai" })).toBe("—");
    expect(formatAbsolute("not-a-date", { timeZone: "Asia/Shanghai" })).toBe("—");
  });
});

describe("relative hints", () => {
  const now = new Date("2026-12-06T10:00:00Z").getTime();

  it("only appears inside the 60 minute window", () => {
    expect(relativeHint("2026-12-06T09:48:00Z", now, "UTC")).toBe("12 分钟前");
    expect(relativeHint("2026-12-06T10:08:00Z", now, "UTC")).toBe("8 分钟后");
    expect(relativeHint("2026-12-06T10:59:00Z", now, "UTC")).toBe("59 分钟后");
    expect(relativeHint("2026-12-06T10:59:50Z", now, "UTC")).toBe("59 分钟后");
    expect(relativeHint("2026-12-06T11:00:00Z", now, "UTC")).toBeNull();
    expect(relativeHint("2026-12-06T08:59:00Z", now, "UTC")).toBeNull();
  });

  it("handles just-now and imminent values", () => {
    expect(relativeHint("2026-12-06T09:59:40Z", now, "UTC")).toBe("刚刚");
    expect(relativeHint("2026-12-06T10:00:20Z", now, "UTC")).toBe("即将");
  });
});

describe("schedule states", () => {
  const now = new Date("2026-12-06T10:00:00Z").getTime();

  it("distinguishes paused, unscheduled, due and scheduled", () => {
    expect(
      scheduleNext("2026-12-06T10:15:00Z", {
        enabled: false,
        timeZone: "Asia/Shanghai",
        now,
      }),
    ).toMatchObject({ status: "paused", label: "已暂停" });
    expect(
      scheduleNext(null, { enabled: true, timeZone: "Asia/Shanghai", now }),
    ).toMatchObject({ status: "unscheduled", label: "未排程" });
    expect(
      scheduleNext("2026-12-06T09:55:00Z", {
        enabled: true,
        timeZone: "Asia/Shanghai",
        now,
      }),
    ).toMatchObject({ status: "due", label: "已到期" });
    expect(
      scheduleNext("2026-12-06T10:30:00Z", {
        enabled: true,
        timeZone: "Asia/Shanghai",
        now,
      }),
    ).toMatchObject({ status: "scheduled", relative: "30 分钟后" });
  });

  it("keeps absolute values for last-run displays", () => {
    expect(scheduleLast(null, "Asia/Shanghai", now).absolute).toBe("—");
    expect(scheduleLast("2026-12-06T09:49:00Z", "Asia/Shanghai", now)).toEqual({
      absolute: "2026-12-06 17:49",
      relative: "11 分钟前",
    });
  });

  it("hides the +08:00 suffix for Beijing time but keeps other offsets", () => {
    expect(
      scheduleNext("2026-12-06T10:30:00Z", {
        enabled: true,
        timeZone: "Asia/Shanghai",
        now,
      }).absolute,
    ).toBe("2026-12-06 18:30");
    expect(
      scheduleNext("2026-12-06T10:30:00Z", {
        enabled: true,
        timeZone: "America/New_York",
        now,
      }).absolute,
    ).toBe("2026-12-06 05:30 UTC-05:00");
    expect(
      scheduleNext("2026-12-06T10:30:00Z", {
        enabled: true,
        timeZone: "UTC",
        now,
      }).absolute,
    ).toBe("2026-12-06 10:30 UTC+00:00");
    expect(scheduleLast("2026-12-06T09:00:00Z", "Asia/Shanghai", now).absolute).toBe(
      "2026-12-06 17:00",
    );
    expect(scheduleLast("2026-12-06T09:00:00Z", "Asia/Tokyo", now).absolute).toBe(
      "2026-12-06 18:00 UTC+09:00",
    );
  });

  it("labels queued runs and their queue time separately", () => {
    const waiting = runStartDisplay(
      {
        status: "pending",
        started_at: null,
        created_at: "2026-12-06T09:59:00Z",
      },
      "Asia/Shanghai",
    );
    expect(waiting.primary).toBe("等待执行");
    expect(waiting.waiting).toBe(true);
    expect(waiting.secondary).toContain("排队时间");
    expect(waiting.secondary).toContain("UTC+08:00");
  });
});

describe("explicit timezone datetime-local conversion", () => {
  it("converts wall-clock values in the target IANA timezone without browser-timezone drift", () => {
    expect(localDateTimeToZonedIso("2026-12-06T09:30", "Asia/Shanghai")).toEqual({
      ok: true,
      iso: "2026-12-06T09:30:00+08:00",
      offset: "+08:00",
      timeZone: "Asia/Shanghai",
    });
    expect(localDateTimeToZonedIso("2026-12-06T09:30:15", "UTC")).toEqual({
      ok: true,
      iso: "2026-12-06T09:30:15+00:00",
      offset: "+00:00",
      timeZone: "UTC",
    });
    expect(localDateTimeToZonedIso("2026-07-06T09:30", "America/New_York")).toEqual({
      ok: true,
      iso: "2026-07-06T09:30:00-04:00",
      offset: "-04:00",
      timeZone: "America/New_York",
    });
    expect(localDateTimeToZonedIso("2026-12-06T09:30", "America/New_York")).toEqual({
      ok: true,
      iso: "2026-12-06T09:30:00-05:00",
      offset: "-05:00",
      timeZone: "America/New_York",
    });
  });

  it("rejects invalid calendar dates and nonexistent DST spring-forward times", () => {
    expect(localDateTimeToZonedIso("2026-02-30T10:00", "Asia/Shanghai").ok).toBe(false);
    expect(localDateTimeToZonedIso("2026-03-08T02:30", "America/New_York").ok).toBe(false);
    expect(formatZoneOffset("2026-12-06T00:00:00Z", "Asia/Shanghai")).toBe("+08:00");
    expect(timeZoneDisplayLabel("Asia/Shanghai", new Date("2026-12-06T00:00:00Z"))).toBe(
      "Asia/Shanghai (UTC+08:00)",
    );
  });
});
