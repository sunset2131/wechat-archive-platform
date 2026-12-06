import { describe, expect, it, vi } from "vitest";
import {
  SNAPSHOT_POLICY_ENDPOINT,
  fetchSnapshotPolicy,
  saveSnapshotPolicy,
  useSnapshotPolicy,
  visibleSnapshotPolicyError,
  visibleSnapshotPolicyStatus,
  type SnapshotPolicyRequester,
} from "./snapshotPolicy";
import type { SnapshotPolicy } from "./types";

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe("snapshotPolicy API helpers", () => {
  it("fetches GET /settings/snapshot-policy and normalizes the boolean flag", async () => {
    const request = vi.fn(async () => ({ allow_partial_snapshot: true })) as unknown as SnapshotPolicyRequester;
    const policy = await fetchSnapshotPolicy(request);
    expect(policy).toEqual({ allow_partial_snapshot: true });
    expect(request).toHaveBeenCalledWith(SNAPSHOT_POLICY_ENDPOINT);
  });

  it("sends PUT /settings/snapshot-policy with JSON payload and returns the saved policy", async () => {
    const request = vi.fn(async () => ({ allow_partial_snapshot: true })) as unknown as SnapshotPolicyRequester;
    const policy = await saveSnapshotPolicy(true, request);
    expect(policy).toEqual({ allow_partial_snapshot: true });
    expect(request).toHaveBeenCalledWith(SNAPSHOT_POLICY_ENDPOINT, {
      method: "PUT",
      body: JSON.stringify({ allow_partial_snapshot: true }),
    });
  });
});

describe("accepted snapshot error presentation", () => {
  it("hides the old configuration hint and the concise copy-snapshot message when accepted", () => {
    expect(
      visibleSnapshotPolicyError(
        "snapshot quality is partial; set ARCHIVE_ALLOW_PARTIAL_SNAPSHOT=1 to accept",
        true,
      ),
    ).toBeNull();
    expect(visibleSnapshotPolicyError("copy snapshot has limited consistency", true)).toBeNull();
    expect(
      visibleSnapshotPolicyError("snapshot quality is partial; explicitly accepted", true),
    ).toBeNull();
  });

  it("continues to show the hint when partial snapshots are not accepted", () => {
    const error = "snapshot quality is partial; set ARCHIVE_ALLOW_PARTIAL_SNAPSHOT=1 to accept";
    expect(visibleSnapshotPolicyError(error, false)).toBe(error);
    expect(visibleSnapshotPolicyError("copy snapshot has limited consistency", false)).toBe(
      "copy snapshot has limited consistency",
    );
  });

  it("hides the current Chinese copy-snapshot warning when accepted", () => {
    expect(visibleSnapshotPolicyError("复制快照的一致性范围有限", true)).toBeNull();
    expect(
      visibleSnapshotPolicyError("复制快照的一致性范围有限；消息分片缺失", true),
    ).toBe("消息分片缺失");
  });

  it("shows accepted snapshot-only partial runs as successful", () => {
    expect(
      visibleSnapshotPolicyStatus("partial", "复制快照的一致性范围有限", true),
    ).toBe("success");
    expect(visibleSnapshotPolicyStatus("partial", "消息分片缺失", true)).toBe("partial");
    expect(
      visibleSnapshotPolicyStatus("partial", "复制快照的一致性范围有限", false),
    ).toBe("partial");
  });

  it("removes only the accepted snapshot issue from combined errors", () => {
    expect(
      visibleSnapshotPolicyError(
        "copy snapshot has limited consistency; contact database missing",
        true,
      ),
    ).toBe("contact database missing");
    expect(
      visibleSnapshotPolicyError(
        "message shard unreadable; snapshot quality is partial; set ARCHIVE_ALLOW_PARTIAL_SNAPSHOT=1 to accept",
        true,
      ),
    ).toBe("message shard unreadable");
    expect(
      visibleSnapshotPolicyError(
        "snapshot quality is partial; set ARCHIVE_ALLOW_PARTIAL_SNAPSHOT=1 to accept; WAL read failed",
        true,
      ),
    ).toBe("WAL read failed");
    expect(
      visibleSnapshotPolicyStatus(
        "partial",
        "snapshot quality is partial; set ARCHIVE_ALLOW_PARTIAL_SNAPSHOT=1 to accept; WAL read failed",
        true,
      ),
    ).toBe("partial");
  });
});

describe("useSnapshotPolicy state lifecycle", () => {
  it("tracks loading -> loaded state and handles load errors with retry recovery", async () => {
    const first = deferred<SnapshotPolicy>();
    const request = vi
      .fn()
      .mockImplementationOnce(() => first.promise)
      .mockImplementationOnce(async () => ({ allow_partial_snapshot: true }));

    const controller = useSnapshotPolicy(request as unknown as SnapshotPolicyRequester);
    expect(controller.state).toEqual({
      allowPartialSnapshot: false,
      loading: false,
      loaded: false,
      saving: false,
      error: "",
    });

    const loadPromise = controller.load();
    expect(controller.state.loading).toBe(true);
    expect(controller.state.loaded).toBe(false);

    // Toggle while loading is ignored
    const ignored = await controller.toggle();
    expect(ignored).toEqual({ ok: false, value: false });

    first.reject(new Error("后端暂不可用"));
    expect(await loadPromise).toBe(false);
    expect(controller.state).toEqual({
      allowPartialSnapshot: false,
      loading: false,
      loaded: false,
      saving: false,
      error: "后端暂不可用",
    });

    // Toggle before loaded is ignored
    expect(await controller.toggle()).toEqual({ ok: false, value: false });

    // Retry succeeds and clears previous error
    expect(await controller.load()).toBe(true);
    expect(controller.state).toEqual({
      allowPartialSnapshot: true,
      loading: false,
      loaded: true,
      saving: false,
      error: "",
    });
  });

  it("tracks saving state, prevents concurrent writes, and persists server response", async () => {
    const saveReq = deferred<SnapshotPolicy>();
    const request = vi
      .fn()
      .mockImplementationOnce(async () => ({ allow_partial_snapshot: false }))
      .mockImplementationOnce(() => saveReq.promise);

    const controller = useSnapshotPolicy(request as unknown as SnapshotPolicyRequester);
    await controller.load();
    expect(controller.state.allowPartialSnapshot).toBe(false);

    const togglePromise = controller.toggle();
    expect(controller.state.saving).toBe(true);
    expect(controller.state.error).toBe("");

    // Concurrent toggle and reload while saving are blocked
    expect(await controller.toggle()).toEqual({ ok: false, value: false });
    expect(await controller.load()).toBe(false);
    expect(request).toHaveBeenCalledTimes(2);

    saveReq.resolve({ allow_partial_snapshot: true });
    expect(await togglePromise).toEqual({ ok: true, value: true });
    expect(controller.state).toEqual({
      allowPartialSnapshot: true,
      loading: false,
      loaded: true,
      saving: false,
      error: "",
    });
    expect(request).toHaveBeenLastCalledWith("/settings/snapshot-policy", {
      method: "PUT",
      body: JSON.stringify({ allow_partial_snapshot: true }),
    });
  });

  it("keeps previous value and exposes error when saving fails", async () => {
    const request = vi
      .fn()
      .mockImplementationOnce(async () => ({ allow_partial_snapshot: true }))
      .mockImplementationOnce(async () => {
        throw new Error("保存被拒绝");
      });

    const controller = useSnapshotPolicy(request as unknown as SnapshotPolicyRequester);
    await controller.load();

    const result = await controller.toggle();
    expect(result).toEqual({ ok: false, value: true, error: "保存被拒绝" });
    expect(controller.state).toEqual({
      allowPartialSnapshot: true,
      loading: false,
      loaded: true,
      saving: false,
      error: "保存被拒绝",
    });
  });

  it("ignores stale out-of-order load responses", async () => {
    const first = deferred<SnapshotPolicy>();
    const second = deferred<SnapshotPolicy>();
    const request = vi
      .fn()
      .mockImplementationOnce(() => first.promise)
      .mockImplementationOnce(() => second.promise);

    const controller = useSnapshotPolicy(request as unknown as SnapshotPolicyRequester);
    const p1 = controller.load();
    const p2 = controller.load();

    second.resolve({ allow_partial_snapshot: true });
    expect(await p2).toBe(true);
    expect(controller.state.allowPartialSnapshot).toBe(true);
    expect(controller.state.loading).toBe(false);

    first.resolve({ allow_partial_snapshot: false });
    expect(await p1).toBe(false);
    expect(controller.state.allowPartialSnapshot).toBe(true);
  });
});
