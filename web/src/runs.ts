import type { Run, RunLog, SnapshotPolicy } from "./types";
import { visibleSnapshotPolicyStatus } from "./snapshotPolicy";

export const RUNS_WINDOW_LIMIT = 100;
export const PARTIAL_SCAN_LIMIT = 200;

export type RunsApiRequester = <T>(path: string, options?: RequestInit) => Promise<T>;

export type LogLevelFilter = "ALL" | "INFO" | "WARNING" | "ERROR";

export const LOG_LEVEL_OPTIONS: ReadonlyArray<{ id: LogLevelFilter; label: string }> = [
  { id: "ALL", label: "全部" },
  { id: "INFO", label: "信息" },
  { id: "WARNING", label: "警告" },
  { id: "ERROR", label: "错误" },
];

export function logLevelLabel(level: string | null | undefined): string {
  const normalized = (level || "").trim().toUpperCase();
  if (normalized === "ALL") return "全部";
  if (normalized === "ERROR" || normalized === "CRITICAL" || normalized === "FATAL") return "错误";
  if (normalized === "WARNING" || normalized === "WARN") return "警告";
  if (normalized === "DEBUG") return "调试";
  if (normalized === "INFO" || !normalized) return "信息";
  return normalized;
}

export function formatLogsForCopy(
  logs: RunLog[],
  formatTime: (ts: string) => string,
): string {
  return logs
    .map((log) => {
      const base = `${formatTime(log.ts)} [${logLevelLabel(log.level)}] ${log.message}`;
      return log.context && Object.keys(log.context).length > 0
        ? `${base}\n${JSON.stringify(log.context, null, 2)}`
        : base;
    })
    .join("\n");
}

export function displayedRunStatus(run: Pick<Run, "status" | "error">, allowPartialSnapshot: boolean): string {
  return visibleSnapshotPolicyStatus(run.status, run.error, allowPartialSnapshot);
}

export function isActiveRunStatus(status: string | null | undefined): boolean {
  return status === "running" || status === "pending";
}

export function buildRunsQueryPath(options: {
  channelId?: string;
  status?: string;
  limit: number;
}): string {
  const params = new URLSearchParams({ limit: String(options.limit) });
  if (options.channelId) params.set("channel_id", options.channelId);
  if (options.status) params.set("status", options.status);
  return `/runs?${params}`;
}

export function filterRunsByDisplayedStatus(
  runs: Run[],
  statusFilter: string,
  allowPartialSnapshot: boolean,
  limit = RUNS_WINDOW_LIMIT,
): Run[] {
  const deduped = new Map<number, Run>();
  for (const run of runs) {
    if (!deduped.has(run.id)) {
      deduped.set(run.id, run);
    }
  }
  const sorted = Array.from(deduped.values()).sort((a, b) => b.id - a.id);
  const matched = statusFilter
    ? sorted.filter((run) => displayedRunStatus(run, allowPartialSnapshot) === statusFilter)
    : sorted;
  return matched.slice(0, limit);
}

export interface FetchFilteredRunsOptions {
  request: RunsApiRequester;
  channelId?: string;
  statusFilter?: string;
  knownAllowPartialSnapshot: boolean;
  policyPromise?: Promise<SnapshotPolicy | null>;
  windowLimit?: number;
  partialScanLimit?: number;
}

export interface FetchFilteredRunsResult {
  runs: Run[];
  allowPartialSnapshot: boolean;
  policy: SnapshotPolicy | null;
}

/**
 * Fetches runs within the backend's finite `/runs` window (`limit <= 200`) while
 * keeping filter results strictly aligned with `visibleSnapshotPolicyStatus`:
 * - `""`, `failed`, `running`, `pending`: single server-filtered query (`limit=100`),
 *   preserving full visible history depth.
 * - `partial`: queries raw `status=partial` (up to `limit=200` when snapshot policy is
 *   enabled), filters out snapshot-only rows that display as `success`, keeps real/mixed
 *   errors, and retains up to `limit=100`.
 * - `success`: queries `status=success` (`limit=100`) and, when snapshot policy is
 *   enabled, also queries `status=partial` (`limit=200`), merges & deduplicates by `id`
 *   descending, filters to `displayedStatus === "success"`, and retains up to `limit=100`.
 */
export async function fetchFilteredRuns(
  options: FetchFilteredRunsOptions,
): Promise<FetchFilteredRunsResult> {
  const {
    request,
    channelId = "",
    statusFilter = "",
    knownAllowPartialSnapshot,
    windowLimit = RUNS_WINDOW_LIMIT,
    partialScanLimit = PARTIAL_SCAN_LIMIT,
  } = options;

  const policyReq =
    options.policyPromise ??
    request<SnapshotPolicy>("/settings/snapshot-policy").catch(() => null);

  if (!statusFilter) {
    const [rawRuns, policy] = await Promise.all([
      request<Run[]>(buildRunsQueryPath({ channelId, limit: windowLimit })),
      policyReq,
    ]);
    const allowPartialSnapshot = policy ? policy.allow_partial_snapshot : knownAllowPartialSnapshot;
    return {
      runs: filterRunsByDisplayedStatus(rawRuns, "", allowPartialSnapshot, windowLimit),
      allowPartialSnapshot,
      policy,
    };
  }

  if (statusFilter !== "success" && statusFilter !== "partial") {
    const [rawRuns, policy] = await Promise.all([
      request<Run[]>(buildRunsQueryPath({ channelId, status: statusFilter, limit: windowLimit })),
      policyReq,
    ]);
    const allowPartialSnapshot = policy ? policy.allow_partial_snapshot : knownAllowPartialSnapshot;
    return {
      runs: filterRunsByDisplayedStatus(rawRuns, statusFilter, allowPartialSnapshot, windowLimit),
      allowPartialSnapshot,
      policy,
    };
  }

  if (statusFilter === "partial") {
    const initialLimit = knownAllowPartialSnapshot ? partialScanLimit : windowLimit;
    const [initialPartialRuns, policy] = await Promise.all([
      request<Run[]>(buildRunsQueryPath({ channelId, status: "partial", limit: initialLimit })),
      policyReq,
    ]);
    const allowPartialSnapshot = policy ? policy.allow_partial_snapshot : knownAllowPartialSnapshot;
    let partialRuns = initialPartialRuns;
    if (
      allowPartialSnapshot &&
      initialLimit < partialScanLimit &&
      initialPartialRuns.length >= initialLimit
    ) {
      partialRuns = await request<Run[]>(
        buildRunsQueryPath({ channelId, status: "partial", limit: partialScanLimit }),
      );
    }
    return {
      runs: filterRunsByDisplayedStatus(partialRuns, "partial", allowPartialSnapshot, windowLimit),
      allowPartialSnapshot,
      policy,
    };
  }

  // statusFilter === "success"
  if (knownAllowPartialSnapshot) {
    const [successRuns, partialRuns, policy] = await Promise.all([
      request<Run[]>(buildRunsQueryPath({ channelId, status: "success", limit: windowLimit })),
      request<Run[]>(buildRunsQueryPath({ channelId, status: "partial", limit: partialScanLimit })),
      policyReq,
    ]);
    const allowPartialSnapshot = policy ? policy.allow_partial_snapshot : knownAllowPartialSnapshot;
    const combined = allowPartialSnapshot ? [...successRuns, ...partialRuns] : successRuns;
    return {
      runs: filterRunsByDisplayedStatus(combined, "success", allowPartialSnapshot, windowLimit),
      allowPartialSnapshot,
      policy,
    };
  }

  const [successRuns, policy] = await Promise.all([
    request<Run[]>(buildRunsQueryPath({ channelId, status: "success", limit: windowLimit })),
    policyReq,
  ]);
  const allowPartialSnapshot = policy ? policy.allow_partial_snapshot : knownAllowPartialSnapshot;
  let combined = successRuns;
  if (allowPartialSnapshot) {
    const partialRuns = await request<Run[]>(
      buildRunsQueryPath({ channelId, status: "partial", limit: partialScanLimit }),
    );
    combined = [...successRuns, ...partialRuns];
  }
  return {
    runs: filterRunsByDisplayedStatus(combined, "success", allowPartialSnapshot, windowLimit),
    allowPartialSnapshot,
    policy,
  };
}

export interface LoadedRunLogState {
  runId: number;
  logCount: number;
  status: string;
  fetchedCount: number;
  hasError: boolean;
}

export interface InFlightRunLogState {
  runId: number;
  logCount: number;
  status: string;
}

export type RunLogRefreshDecision =
  | { kind: "clear" }
  | { kind: "skip" }
  | { kind: "fetch"; run: Run; silent: boolean; preserveLogs: boolean };

export function decideRunLogRefresh(params: {
  mode: "manual" | "auto";
  previousActiveRun: Run | null;
  nextActiveRun: Run | null;
  loadedState: LoadedRunLogState | null;
  inFlightState?: InFlightRunLogState | null;
  displayedLogCount: number;
}): RunLogRefreshDecision {
  const {
    mode,
    previousActiveRun,
    nextActiveRun,
    loadedState,
    inFlightState = null,
    displayedLogCount,
  } = params;

  if (!nextActiveRun) {
    return { kind: "clear" };
  }

  const isSameActive = previousActiveRun?.id === nextActiveRun.id;
  const hasLoadedThisRun = loadedState?.runId === nextActiveRun.id;

  if (!isSameActive) {
    return {
      kind: "fetch",
      run: nextActiveRun,
      silent: mode === "auto",
      preserveLogs: false,
    };
  }

  if (mode === "manual") {
    return {
      kind: "fetch",
      run: nextActiveRun,
      silent: false,
      preserveLogs: hasLoadedThisRun && (displayedLogCount > 0 || !loadedState.hasError),
    };
  }

  // If an identical request for this run is already in flight with the same status & log_count,
  // let it finish instead of cancelling and re-requesting.
  if (
    inFlightState &&
    inFlightState.runId === nextActiveRun.id &&
    inFlightState.status === nextActiveRun.status &&
    inFlightState.logCount === nextActiveRun.log_count
  ) {
    return { kind: "skip" };
  }

  const shouldRefetch =
    isActiveRunStatus(nextActiveRun.status) ||
    !hasLoadedThisRun ||
    loadedState.hasError ||
    nextActiveRun.status !== loadedState.status ||
    nextActiveRun.status !== previousActiveRun?.status ||
    nextActiveRun.log_count !== loadedState.logCount ||
    nextActiveRun.log_count !== previousActiveRun?.log_count ||
    displayedLogCount < nextActiveRun.log_count;

  if (!shouldRefetch) {
    return { kind: "skip" };
  }

  return {
    kind: "fetch",
    run: nextActiveRun,
    silent: true,
    preserveLogs: hasLoadedThisRun,
  };
}
