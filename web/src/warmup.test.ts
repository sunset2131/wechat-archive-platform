import { describe, expect, it } from "vitest";
import type { MediaWarmupJob, MediaWarmupPlan } from "./types";
import {
  isWarmupActive,
  isWarmupWatching,
  walkCommand,
  warmupGroups,
  warmupMonthLabel,
  warmupProgress,
  warmupStatusLabel,
  warmupStatusTone,
  warmupSummaryLine,
} from "./warmup";

function job(overrides: Partial<MediaWarmupJob> = {}): MediaWarmupJob {
  return {
    id: 1,
    channel_id: 4,
    mode: "sweep",
    minutes: 15,
    status: "running",
    pending_total: 10,
    pending_remaining: 7,
    matched: 3,
    scanned: 100,
    decoded: 20,
    ...overrides,
  };
}

function plan(overrides: Partial<MediaWarmupPlan> = {}): MediaWarmupPlan {
  return {
    pending_total: 10,
    groups: [
      { conversation: "AI小组", username: "1@chatroom", month: "2026-11", count: 4 },
      { conversation: "AI小组", username: "1@chatroom", month: "2026-09", count: 6 },
    ],
    job: job(),
    ...overrides,
  };
}

describe("warmup status", () => {
  it("marks pending and running as active", () => {
    expect(isWarmupActive(job({ status: "pending" }))).toBe(true);
    expect(isWarmupActive(job({ status: "running" }))).toBe(true);
    expect(isWarmupActive(job({ status: "completed" }))).toBe(false);
    expect(isWarmupActive(null)).toBe(false);
  });

  it("maps status labels and tones", () => {
    expect(warmupStatusLabel("pending")).toBe("排队中");
    expect(warmupStatusLabel("completed")).toBe("已完成");
    expect(warmupStatusLabel(null)).toBe("未运行");
    expect(warmupStatusTone("running")).toBe("info");
    expect(warmupStatusTone("failed")).toBe("danger");
    expect(warmupStatusTone("cancelled")).toBe("warning");
  });
});

describe("warmup progress", () => {
  it("is indeterminate while queued", () => {
    expect(warmupProgress(job({ status: "pending", matched: 0 }))).toEqual({
      indeterminate: true,
      percent: 0,
    });
  });

  it("is indeterminate while running before the first hit", () => {
    expect(warmupProgress(job({ matched: 0 })).indeterminate).toBe(true);
  });

  it("reports a determinate percentage once images land", () => {
    expect(warmupProgress(job({ matched: 3, pending_total: 10 }))).toEqual({
      indeterminate: false,
      percent: 30,
    });
  });

  it("clamps and handles zero totals", () => {
    expect(warmupProgress(job({ matched: 20, pending_total: 10 })).percent).toBe(100);
    expect(warmupProgress(job({ pending_total: 0 }))).toEqual({ indeterminate: false, percent: 0 });
  });
});

describe("warmup groups", () => {
  it("merges duplicate month groups and sorts newest first", () => {
    const groups = warmupGroups(
      plan({
        groups: [
          { conversation: "AI小组", username: "1@chatroom", month: "2026-11", count: 2 },
          { conversation: "AI小组", username: "1@chatroom", month: "2026-11", count: 3 },
          { conversation: "AI小组", username: "1@chatroom", month: "2026-09", count: 1 },
        ],
      }),
    );
    expect(groups.map((group) => group.month)).toEqual(["2026-11", "2026-09"]);
    expect(groups[0].count).toBe(5);
  });

  it("formats month labels", () => {
    expect(warmupMonthLabel("2026-07")).toBe("2026 年 7 月");
    expect(warmupMonthLabel("bad")).toBe("bad");
  });
});

describe("warmup helpers", () => {
  it("builds the walk command", () => {
    expect(walkCommand("1@chatroom")).toContain("--conversation 1@chatroom");
    expect(walkCommand(null)).not.toContain("--conversation");
  });

  it("refuses to interpolate an unsafe conversation name", () => {
    expect(walkCommand("1@chatroom; rm -rf /")).not.toContain("--conversation");
    expect(walkCommand("a$(whoami)")).not.toContain("--conversation");
  });

  it("labels a re-armed watch job as recording", () => {
    const watching = job({ mode: "watch", status: "pending", started_at: "2026-12-08T03:00:00Z" });
    expect(isWarmupWatching(watching)).toBe(true);
    expect(warmupStatusLabel(watching.status)).toBe("排队中");
  });

  it("summarises jobs", () => {
    expect(warmupSummaryLine(null)).toBe("尚未运行");
    expect(warmupSummaryLine(job({ status: "running", matched: 2, pending_remaining: 8 }))).toContain(
      "已补回 2 张",
    );
    expect(warmupSummaryLine(job({ status: "completed", matched: 0 }))).toContain("没有新增");
    expect(warmupSummaryLine(job({ status: "failed", error: "boom" }))).toBe("boom");
  });
});
