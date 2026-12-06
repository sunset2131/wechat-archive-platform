import { reactive } from "vue";
import { api } from "./api";
import type { SnapshotPolicy } from "./types";

export const SNAPSHOT_POLICY_ENDPOINT = "/settings/snapshot-policy";

export type SnapshotPolicyRequester = <T>(path: string, options?: RequestInit) => Promise<T>;

export interface SnapshotPolicyState {
  allowPartialSnapshot: boolean;
  loading: boolean;
  loaded: boolean;
  saving: boolean;
  error: string;
}

export interface SnapshotPolicyMutationResult {
  ok: boolean;
  value: boolean;
  error?: string;
}

export function visibleSnapshotPolicyError(
  error: string | null | undefined,
  allowPartialSnapshot: boolean,
): string | null {
  if (!error) return null;
  if (!allowPartialSnapshot) return error;

  const snapshotOnlyMessages = [
    /^snapshot quality is partial;\s*(?:set ARCHIVE_ALLOW_PARTIAL_SNAPSHOT=1 to accept|explicitly accepted)$/i,
    /^copy snapshot has limited consistency$/i,
    /^copy snapshot accepted by the current policy$/i,
    /^复制快照的一致性范围有限$/,
    /^已根据当前设置接受复制快照$/,
  ];
  const remaining = error
    .replace(
      /snapshot quality is partial;\s*(?:set ARCHIVE_ALLOW_PARTIAL_SNAPSHOT=1 to accept|explicitly accepted)/gi,
      "",
    )
    .split(/[;；]\s*/)
    .map((part) => part.trim())
    .filter((part) => part.length > 0 && !snapshotOnlyMessages.some((pattern) => pattern.test(part)))
    .join("；")
    .replace(/[;；\s]+$/, "")
    .trim();
  return remaining || null;
}

export function visibleSnapshotPolicyStatus(
  status: string,
  error: string | null | undefined,
  allowPartialSnapshot: boolean,
): string {
  if (
    status === "partial" &&
    error &&
    allowPartialSnapshot &&
    visibleSnapshotPolicyError(error, true) === null
  ) {
    return "success";
  }
  return status;
}

function errorMessage(err: unknown): string {
  if (err instanceof Error) return err.message || "请求失败";
  return String(err || "请求失败");
}

export async function fetchSnapshotPolicy(
  request: SnapshotPolicyRequester = api,
): Promise<SnapshotPolicy> {
  const data = await request<SnapshotPolicy>(SNAPSHOT_POLICY_ENDPOINT);
  return { allow_partial_snapshot: Boolean(data.allow_partial_snapshot) };
}

export async function saveSnapshotPolicy(
  allowPartialSnapshot: boolean,
  request: SnapshotPolicyRequester = api,
): Promise<SnapshotPolicy> {
  const payload: SnapshotPolicy = {
    allow_partial_snapshot: Boolean(allowPartialSnapshot),
  };
  const data = await request<SnapshotPolicy>(SNAPSHOT_POLICY_ENDPOINT, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
  return { allow_partial_snapshot: Boolean(data.allow_partial_snapshot) };
}

export function useSnapshotPolicy(request: SnapshotPolicyRequester = api) {
  const state = reactive<SnapshotPolicyState>({
    allowPartialSnapshot: false,
    loading: false,
    loaded: false,
    saving: false,
    error: "",
  });

  let loadToken = 0;

  async function load(): Promise<boolean> {
    if (state.saving) return false;
    const token = ++loadToken;
    state.loading = true;
    state.error = "";
    try {
      const policy = await fetchSnapshotPolicy(request);
      if (token !== loadToken) return false;
      state.allowPartialSnapshot = policy.allow_partial_snapshot;
      state.loaded = true;
      return true;
    } catch (err) {
      if (token !== loadToken) return false;
      state.error = errorMessage(err);
      return false;
    } finally {
      if (token === loadToken) {
        state.loading = false;
      }
    }
  }

  async function setAllowPartialSnapshot(
    nextValue: boolean,
  ): Promise<SnapshotPolicyMutationResult> {
    if (state.loading || state.saving || !state.loaded) {
      return { ok: false, value: state.allowPartialSnapshot };
    }
    const previous = state.allowPartialSnapshot;
    state.saving = true;
    state.error = "";
    try {
      const saved = await saveSnapshotPolicy(nextValue, request);
      state.allowPartialSnapshot = saved.allow_partial_snapshot;
      return { ok: true, value: state.allowPartialSnapshot };
    } catch (err) {
      state.allowPartialSnapshot = previous;
      const message = errorMessage(err);
      state.error = message;
      return { ok: false, value: previous, error: message };
    } finally {
      state.saving = false;
    }
  }

  function toggle(): Promise<SnapshotPolicyMutationResult> {
    return setAllowPartialSnapshot(!state.allowPartialSnapshot);
  }

  return {
    state,
    load,
    setAllowPartialSnapshot,
    toggle,
  };
}
