import { describe, expect, it, vi } from "vitest";
import {
  LOG_LEVEL_OPTIONS,
  PARTIAL_SCAN_LIMIT,
  RUNS_WINDOW_LIMIT,
  decideRunLogRefresh,
  fetchFilteredRuns,
  formatLogsForCopy,
  formatScheduleWait,
  logLevelLabel,
  runCollectionBatch,
  runCollectionBatchLabel,
  runScheduleWait,
  type RunsApiRequester,
} from "./runs";
import type { Run, RunLog } from "./types";

function makeRun(overrides: Partial<Run> & { id: number }): Run {
  return {
    channel_id: 1,
    trigger_type: "schedule",
    status: "success",
    started_at: "2026-04-01T10:00:00Z",
    finished_at: "2026-04-01T10:00:05Z",
    created_at: "2026-04-01T10:00:00Z",
    duration_ms: 5000,
    conversations_total: 2,
    messages_seen: 10,
    messages_inserted: 2,
    messages_skipped: 8,
    messages_in_scope: 10,
    error: null,
    log_count: 2,
    ...overrides,
  };
}

describe("run log Chinese level labels and copy formatting", () => {
  it("keeps internal API filter keys while exposing Chinese UI labels", () => {
    expect(LOG_LEVEL_OPTIONS).toEqual([
      { id: "ALL", label: "全部" },
      { id: "INFO", label: "信息" },
      { id: "WARNING", label: "警告" },
      { id: "ERROR", label: "错误" },
    ]);
    expect(logLevelLabel("INFO")).toBe("信息");
    expect(logLevelLabel("WARNING")).toBe("警告");
    expect(logLevelLabel("ERROR")).toBe("错误");
    expect(logLevelLabel("DEBUG")).toBe("调试");
    expect(logLevelLabel("warn")).toBe("警告");
  });

  it("formats copied logs with Chinese level tags and indented JSON context", () => {
    const logs: RunLog[] = [
      { id: 1, ts: "2026-04-01T10:00:00Z", level: "INFO", message: "开始采集", context: {} },
      {
        id: 2,
        ts: "2026-04-01T10:00:01Z",
        level: "WARNING",
        message: "发现 WAL 未合并",
        context: { shard: "message_0.db" },
      },
      { id: 3, ts: "2026-04-01T10:00:02Z", level: "ERROR", message: "分片读取失败", context: {} },
    ];
    const copied = formatLogsForCopy(logs, (ts) => ts);
    expect(copied).toBe(
      [
        "2026-04-01T10:00:00Z [信息] 开始采集",
        '2026-04-01T10:00:01Z [警告] 发现 WAL 未合并\n{\n  "shard": "message_0.db"\n}',
        "2026-04-01T10:00:02Z [错误] 分片读取失败",
      ].join("\n"),
    );
  });
});

describe("fetchFilteredRuns snapshot-policy alignment", () => {
  const sampleRuns: Run[] = [
    makeRun({ id: 105, channel_id: 1, status: "success", error: null }),
    makeRun({
      id: 104,
      channel_id: 1,
      status: "partial",
      error: "复制快照的一致性范围有限",
    }),
    makeRun({
      id: 103,
      channel_id: 1,
      status: "partial",
      error: "复制快照的一致性范围有限；消息分片缺失",
    }),
    makeRun({
      id: 102,
      channel_id: 1,
      status: "partial",
      error: "snapshot quality is partial; set ARCHIVE_ALLOW_PARTIAL_SNAPSHOT=1 to accept; WAL read error",
    }),
    makeRun({
      id: 101,
      channel_id: 1,
      status: "failed",
      error: "数据库密钥无效",
    }),
    makeRun({
      id: 100,
      channel_id: 2,
      status: "partial",
      error: "copy snapshot has limited consistency",
    }),
  ];

  function createMockApi(allowPartialSnapshot: boolean, allRuns: Run[] = sampleRuns) {
    return vi.fn(async (path: string) => {
      if (path === "/settings/snapshot-policy") {
        return { allow_partial_snapshot: allowPartialSnapshot };
      }
      const url = new URL(`http://localhost${path}`);
      const channelId = url.searchParams.get("channel_id");
      const status = url.searchParams.get("status");
      const limit = Number(url.searchParams.get("limit") || "50");
      return allRuns
        .filter((run) => (!channelId || String(run.channel_id) === channelId))
        .filter((run) => (!status || run.status === status))
        .sort((a, b) => b.id - a.id)
        .slice(0, Math.min(limit, PARTIAL_SCAN_LIMIT));
    });
  }

  it("includes snapshot-only partial runs in 'success' and excludes them from 'partial' when policy is enabled", async () => {
    const request = createMockApi(true);

    const successResult = await fetchFilteredRuns({
      request: request as unknown as RunsApiRequester,
      channelId: "1",
      statusFilter: "success",
      knownAllowPartialSnapshot: true,
    });
    expect(successResult.runs.map((r) => r.id)).toEqual([105, 104]);
    expect(request).toHaveBeenCalledWith(`/runs?limit=${RUNS_WINDOW_LIMIT}&channel_id=1&status=success`);
    expect(request).toHaveBeenCalledWith(`/runs?limit=${PARTIAL_SCAN_LIMIT}&channel_id=1&status=partial`);

    const partialResult = await fetchFilteredRuns({
      request: request as unknown as RunsApiRequester,
      channelId: "1",
      statusFilter: "partial",
      knownAllowPartialSnapshot: true,
    });
    // Mixed missing-shard & WAL errors MUST stay in partial
    expect(partialResult.runs.map((r) => r.id)).toEqual([103, 102]);
  });

  it("keeps snapshot-only partial runs in 'partial' and out of 'success' when policy is disabled", async () => {
    const request = createMockApi(false);

    const successResult = await fetchFilteredRuns({
      request: request as unknown as RunsApiRequester,
      statusFilter: "success",
      knownAllowPartialSnapshot: false,
    });
    expect(successResult.runs.map((r) => r.id)).toEqual([105]);
    expect(request).not.toHaveBeenCalledWith(expect.stringContaining("status=partial"));

    const partialResult = await fetchFilteredRuns({
      request: request as unknown as RunsApiRequester,
      statusFilter: "partial",
      knownAllowPartialSnapshot: false,
    });
    expect(partialResult.runs.map((r) => r.id)).toEqual([104, 103, 102, 100]);
  });

  it("preserves full server-filtered history window for 'failed' and other unaffected statuses", async () => {
    const manyRuns: Run[] = [
      ...Array.from({ length: 150 }, (_, i) => makeRun({ id: 500 - i, status: "success" })),
      makeRun({ id: 10, status: "failed", error: "old failure" }),
    ];
    const request = createMockApi(true, manyRuns);

    const failedResult = await fetchFilteredRuns({
      request: request as unknown as RunsApiRequester,
      statusFilter: "failed",
      knownAllowPartialSnapshot: true,
    });
    expect(failedResult.runs.map((r) => r.id)).toEqual([10]);
    expect(request).toHaveBeenCalledWith(`/runs?limit=${RUNS_WINDOW_LIMIT}&status=failed`);
  });

  it("fetches partial runs when policy turns on during a 'success' filter refresh", async () => {
    const request = createMockApi(true);
    const result = await fetchFilteredRuns({
      request: request as unknown as RunsApiRequester,
      statusFilter: "success",
      knownAllowPartialSnapshot: false,
    });
    expect(result.allowPartialSnapshot).toBe(true);
    expect(result.runs.map((r) => r.id)).toEqual([105, 104, 100]);
  });

  it("retains the last known policy when /settings/snapshot-policy transiently fails", async () => {
    const request = vi.fn(async (path: string) => {
      if (path === "/settings/snapshot-policy") throw new Error("network");
      if (path.includes("status=partial")) return [sampleRuns[1], sampleRuns[2]];
      return [sampleRuns[0]];
    });
    const result = await fetchFilteredRuns({
      request: request as unknown as RunsApiRequester,
      statusFilter: "success",
      knownAllowPartialSnapshot: true,
    });
    expect(result.allowPartialSnapshot).toBe(true);
    expect(result.runs.map((r) => r.id)).toEqual([105, 104]);
  });
});

describe("decideRunLogRefresh unified manual/auto refresh decisions", () => {
  const runningRun = makeRun({ id: 10, status: "running", log_count: 2 });
  const runningMoreLogs = makeRun({ id: 10, status: "running", log_count: 4 });
  const finishedRun = makeRun({ id: 10, status: "success", log_count: 5 });
  const otherRun = makeRun({ id: 9, status: "success", log_count: 1 });

  it("clears and invalidates when active run is lost", () => {
    expect(
      decideRunLogRefresh({
        mode: "auto",
        previousActiveRun: runningRun,
        nextActiveRun: null,
        loadedState: { runId: 10, logCount: 2, status: "running", fetchedCount: 2, hasError: false },
        displayedLogCount: 2,
      }),
    ).toEqual({ kind: "clear" });
  });

  it("reloads logs for the same run on manual refresh while preserving already-displayed logs", () => {
    expect(
      decideRunLogRefresh({
        mode: "manual",
        previousActiveRun: runningRun,
        nextActiveRun: runningMoreLogs,
        loadedState: { runId: 10, logCount: 2, status: "running", fetchedCount: 2, hasError: false },
        displayedLogCount: 2,
      }),
    ).toEqual({
      kind: "fetch",
      run: runningMoreLogs,
      silent: false,
      preserveLogs: true,
    });
  });

  it("fetches final logs silently when a running run transitions to terminal status", () => {
    expect(
      decideRunLogRefresh({
        mode: "auto",
        previousActiveRun: runningRun,
        nextActiveRun: finishedRun,
        loadedState: { runId: 10, logCount: 2, status: "running", fetchedCount: 2, hasError: false },
        displayedLogCount: 2,
      }),
    ).toEqual({
      kind: "fetch",
      run: finishedRun,
      silent: true,
      preserveLogs: true,
    });
  });

  it("skips redundant log fetches on auto refresh for unchanged terminal runs", () => {
    expect(
      decideRunLogRefresh({
        mode: "auto",
        previousActiveRun: finishedRun,
        nextActiveRun: finishedRun,
        loadedState: { runId: 10, logCount: 5, status: "success", fetchedCount: 5, hasError: false },
        displayedLogCount: 5,
      }),
    ).toEqual({ kind: "skip" });
  });

  it("retries silently on auto refresh if the previous log fetch failed", () => {
    expect(
      decideRunLogRefresh({
        mode: "auto",
        previousActiveRun: finishedRun,
        nextActiveRun: finishedRun,
        loadedState: { runId: 10, logCount: 5, status: "success", fetchedCount: 2, hasError: true },
        displayedLogCount: 2,
      }),
    ).toEqual({
      kind: "fetch",
      run: finishedRun,
      silent: true,
      preserveLogs: true,
    });
  });

  it("replaces logs cleanly when active selection switches to a different run", () => {
    expect(
      decideRunLogRefresh({
        mode: "auto",
        previousActiveRun: runningRun,
        nextActiveRun: otherRun,
        loadedState: { runId: 10, logCount: 2, status: "running", fetchedCount: 2, hasError: false },
        displayedLogCount: 2,
      }),
    ).toEqual({
      kind: "fetch",
      run: otherRun,
      silent: true,
      preserveLogs: false,
    });
  });

  it("supersedes an in-flight log fetch when newer status or log_count arrives", () => {
    expect(
      decideRunLogRefresh({
        mode: "auto",
        previousActiveRun: runningRun,
        nextActiveRun: finishedRun,
        loadedState: { runId: 10, logCount: 2, status: "running", fetchedCount: 2, hasError: false },
        inFlightState: { runId: 10, logCount: 2, status: "running" },
        displayedLogCount: 2,
      }),
    ).toEqual({
      kind: "fetch",
      run: finishedRun,
      silent: true,
      preserveLogs: true,
    });
  });
});

describe("same-account merged collection metadata", () => {
  it("keeps legacy and single-channel runs unchanged", () => {
    expect(runCollectionBatch({})).toBeNull();
    expect(
      runCollectionBatch({ collection_batch_id: null, collection_batch_size: null }),
    ).toBeNull();
    expect(runCollectionBatch({ collection_batch_id: "   " })).toBeNull();
    expect(runCollectionBatch({ collection_batch_id: "batch-7" })).toEqual({
      id: "batch-7",
      size: null,
    });
    expect(
      runCollectionBatch({ collection_batch_id: "batch-7", collection_batch_size: 1 }),
    ).toEqual({ id: "batch-7", size: null });
  });

  it("accepts only whole batch sizes of two or more merged channels", () => {
    expect(
      runCollectionBatch({ collection_batch_id: "batch-7", collection_batch_size: 2 }),
    ).toEqual({ id: "batch-7", size: 2 });
    expect(
      runCollectionBatch({ collection_batch_id: "batch-7", collection_batch_size: 3 }),
    ).toEqual({ id: "batch-7", size: 3 });
    for (const size of [0, 1, 2.5, -2, Number.NaN, Number.POSITIVE_INFINITY]) {
      expect(
        runCollectionBatch({ collection_batch_id: "batch-7", collection_batch_size: size })?.size,
      ).toBeNull();
    }
  });

  it("labels the merged chip with the channel count only for a valid batch size", () => {
    expect(runCollectionBatchLabel(2)).toBe("同账号合并 · 2 个通道");
    expect(runCollectionBatchLabel(3)).toBe("同账号合并 · 3 个通道");
    for (const size of [null, undefined, 0, 1, 2.5, Number.NaN]) {
      expect(runCollectionBatchLabel(size)).toBe("同账号合并");
    }
  });
});

describe("provable scheduling wait", () => {
  it("uses scheduled_for for timed runs", () => {
    const wait = runScheduleWait({
      trigger_type: "schedule",
      created_at: "2026-12-06T09:59:50Z",
      scheduled_for: "2026-12-06T09:59:55Z",
      started_at: "2026-12-06T10:00:07Z",
    });
    expect(wait).toMatchObject({
      ms: 12_000,
      source: "scheduled",
      label: "12.0s",
    });
    expect(wait?.title).toContain("计划到期");
  });

  it("uses created_at for manual runs", () => {
    const wait = runScheduleWait({
      trigger_type: "manual",
      created_at: "2026-12-06T10:00:00Z",
      scheduled_for: "2026-12-06T09:00:00Z",
      started_at: "2026-12-06T10:00:02Z",
    });
    expect(wait).toMatchObject({
      ms: 2_000,
      source: "manual",
      label: "2.0s",
    });
    expect(wait?.title).toContain("手动运行");
  });

  it("hides waits that are unknown, invalid or negative", () => {
    const base = {
      trigger_type: "schedule",
      created_at: "2026-12-06T10:00:00Z",
      started_at: "2026-12-06T10:00:05Z",
    };
    // Legacy scheduled rows have no scheduled_for.
    expect(runScheduleWait({ ...base, scheduled_for: null })).toBeNull();
    expect(runScheduleWait({ ...base, scheduled_for: "not-a-date" })).toBeNull();
    // Pending runs have not started yet.
    expect(runScheduleWait({ ...base, scheduled_for: base.created_at, started_at: null })).toBeNull();
    // Clock skew must never render a negative queue time.
    expect(
      runScheduleWait({
        ...base,
        scheduled_for: "2026-12-06T10:00:09Z",
      }),
    ).toBeNull();
    expect(
      runScheduleWait({
        trigger_type: "manual",
        created_at: "2026-12-06T10:00:09Z",
        started_at: "2026-12-06T10:00:05Z",
      }),
    ).toBeNull();
    expect(
      runScheduleWait({
        trigger_type: "manual",
        created_at: "invalid",
        started_at: "2026-12-06T10:00:05Z",
      }),
    ).toBeNull();
  });

  it("shows a real zero wait as 0 seconds", () => {
    const at = "2026-12-06T10:00:00Z";
    expect(
      runScheduleWait({
        trigger_type: "schedule",
        created_at: at,
        scheduled_for: at,
        started_at: at,
      }),
    ).toMatchObject({ ms: 0, label: "0 秒" });
    expect(
      runScheduleWait({ trigger_type: "manual", created_at: at, started_at: at }),
    ).toMatchObject({ ms: 0, label: "0 秒" });
  });

  it("keeps non-zero sub-second waits approximate", () => {
    const wait = runScheduleWait({
      trigger_type: "schedule",
      created_at: "2026-12-06T09:59:50Z",
      scheduled_for: "2026-12-06T09:59:59.500Z",
      started_at: "2026-12-06T10:00:00Z",
    });
    expect(wait).toMatchObject({ ms: 500, label: "<1s" });
  });

  it("ignores trigger types without a supported baseline", () => {
    for (const trigger_type of ["scheduled", "import", "", "MANUAL"]) {
      expect(
        runScheduleWait({
          trigger_type,
          created_at: "2026-12-06T10:00:00Z",
          scheduled_for: "2026-12-06T10:00:00Z",
          started_at: "2026-12-06T10:00:05Z",
        }),
      ).toBeNull();
    }
  });

  it("formats sub-second waits without fake precision", () => {
    expect(formatScheduleWait(0)).toBe("0 秒");
    expect(formatScheduleWait(1)).toBe("<1s");
    expect(formatScheduleWait(999)).toBe("<1s");
    expect(formatScheduleWait(1_200)).toBe("1.2s");
    expect(formatScheduleWait(65_000)).toBe("1m 5s");
    expect(formatScheduleWait(-1)).toBe("—");
    expect(formatScheduleWait(Number.NaN)).toBe("—");
  });
});
