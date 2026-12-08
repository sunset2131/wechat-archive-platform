import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import type { Channel } from "../types";
import {
  isFavoriteChannel,
  sortChannelsFavoritesFirst,
  useWorkspace,
} from "./workspace";

function makeChannel(id: number, name: string, overrides: Partial<Channel> = {}): Channel {
  return {
    id,
    name,
    slug: `ch-${id}`,
    description: "",
    account_id: 1,
    enabled: true,
    is_favorite: false,
    interval_minutes: 15,
    window_start: null,
    window_end: null,
    weekdays: [1, 2, 3, 4, 5, 6, 7],
    timezone: "Asia/Shanghai",
    next_run_at: null,
    last_run_at: null,
    last_status: "success",
    last_error: null,
    last_seen: 10,
    last_inserted: 2,
    consecutive_failures: 0,
    api_port: null,
    api_status: "stopped",
    api_error: null,
    share_main_port: true,
    whitelist_version: 1,
    source_count: 3,
    content_regex_enabled: false,
    content_regex: null,
    api_access: null,
    db_access: null,
    ...overrides,
  };
}

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe("workspace favorite pinning and concurrency safety", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.stubGlobal("document", { cookie: "wa_csrf=csrf-token-123" });
    vi.stubGlobal("window", {
      location: { pathname: "/channels" },
      dispatchEvent: vi.fn(),
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("pins favorites first while preserving same-group ordering and filtering sidebar to favorites only", () => {
    const list = [
      makeChannel(1, "Alpha", { is_favorite: false }),
      makeChannel(2, "Beta", { is_favorite: true }),
      makeChannel(3, "Gamma", { is_favorite: false }),
      makeChannel(4, "Delta", { is_favorite: true }),
    ];

    expect(sortChannelsFavoritesFirst(list).map((c) => c.id)).toEqual([2, 4, 1, 3]);
    expect(isFavoriteChannel(list[0])).toBe(false);
    expect(isFavoriteChannel(list[1])).toBe(true);
    expect(isFavoriteChannel({ is_favorite: undefined })).toBe(false);

    const store = useWorkspace();
    store.applyChannelsSnapshot(list);
    expect(store.orderedChannels.map((c) => c.id)).toEqual([2, 4, 1, 3]);
    expect(store.favoriteChannels.map((c) => c.id)).toEqual([2, 4]);

    // When no channel is favorited, sidebar favorites must be strictly empty.
    store.applyChannelsSnapshot([
      makeChannel(1, "Alpha", { is_favorite: false }),
      makeChannel(2, "Beta", { is_favorite: false }),
    ]);
    expect(store.favoriteChannels).toEqual([]);
  });

  it("sends PUT/DELETE without body with CSRF header and prevents duplicate rapid clicks", async () => {
    const putGate = deferred<Response>();
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockImplementationOnce(() => putGate.promise)
      .mockImplementationOnce(async () => jsonResponse({ is_favorite: false }));
    vi.stubGlobal("fetch", fetchMock);

    const store = useWorkspace();
    store.applyChannelsSnapshot([
      makeChannel(1, "Alpha", { is_favorite: false }),
      makeChannel(2, "Beta", { is_favorite: false }),
    ]);

    const firstClick = store.toggleFavorite(store.channels[1]);
    expect(store.isFavoritePending(2)).toBe(true);

    // Duplicate click while first request is in flight must be ignored cleanly.
    const duplicateClick = await store.toggleFavorite(store.channels[1]);
    expect(duplicateClick).toEqual({ isFavorite: false, skipped: true });
    expect(fetchMock).toHaveBeenCalledTimes(1);

    const [putUrl, putInit] = fetchMock.mock.calls[0];
    expect(putUrl).toBe("/api/v1/channels/2/favorite");
    expect(putInit?.method).toBe("PUT");
    expect(putInit?.body).toBeUndefined();
    expect(putInit?.credentials).toBe("include");
    expect((putInit?.headers as Headers).get("X-CSRF-Token")).toBe("csrf-token-123");

    putGate.resolve(jsonResponse({ is_favorite: true }));
    expect(await firstClick).toEqual({ isFavorite: true, skipped: false });
    expect(store.isFavoritePending(2)).toBe(false);
    expect(store.orderedChannels.map((c) => c.id)).toEqual([2, 1]);
    expect(store.favoriteChannels.map((c) => c.id)).toEqual([2]);

    // Now unfavorite via DELETE without body -> restores original order [1, 2].
    const deleteResult = await store.toggleFavorite(store.channels[1]);
    expect(deleteResult).toEqual({ isFavorite: false, skipped: false });
    const [delUrl, delInit] = fetchMock.mock.calls[1];
    expect(delUrl).toBe("/api/v1/channels/2/favorite");
    expect(delInit?.method).toBe("DELETE");
    expect(delInit?.body).toBeUndefined();
    expect((delInit?.headers as Headers).get("X-CSRF-Token")).toBe("csrf-token-123");
    expect(store.orderedChannels.map((c) => c.id)).toEqual([1, 2]);
    expect(store.favoriteChannels).toEqual([]);
  });

  it("preserves original favorite state and clears pending flag on HTTP failure", async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(jsonResponse({ detail: "服务暂不可用" }, 500));
    vi.stubGlobal("fetch", fetchMock);

    const store = useWorkspace();
    store.applyChannelsSnapshot([makeChannel(1, "Alpha", { is_favorite: false })]);

    await expect(store.toggleFavorite(store.channels[0])).rejects.toThrow("服务暂不可用");
    expect(store.isFavoritePending(1)).toBe(false);
    expect(store.channels[0].is_favorite).toBe(false);
    expect(store.favoriteChannels).toEqual([]);
  });

  it("does not allow stale GET /channels or GET /channels/{id} to overwrite a newer favorite toggle", async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(jsonResponse({ is_favorite: true }));
    vi.stubGlobal("fetch", fetchMock);

    const store = useWorkspace();
    store.applyChannelsSnapshot([
      makeChannel(1, "Alpha", { is_favorite: false }),
      makeChannel(2, "Beta", { is_favorite: false }),
    ]);

    // Simulate a list fetch and a detail fetch starting BEFORE user toggles favorite.
    const staleListSnapshot = store.captureFetchSnapshot();
    const staleDetailFavSeq = store._favoriteMutationSeq;

    // User favorites channel 2.
    await store.toggleFavorite(store.channels[1]);
    expect(store.favoriteChannels.map((c) => c.id)).toEqual([2]);

    // Stale list response arrives with is_favorite: false -> must NOT revert channel 2!
    store.applyChannelsSnapshot(
      [
        makeChannel(1, "Alpha", { is_favorite: false }),
        makeChannel(2, "Beta", { is_favorite: false }),
      ],
      staleListSnapshot,
    );
    expect(store.channels.find((c) => c.id === 2)?.is_favorite).toBe(true);
    expect(store.favoriteChannels.map((c) => c.id)).toEqual([2]);

    // Stale detail response arrives with is_favorite: false -> must NOT revert channel 2!
    const syncedDetail = store.syncChannelDetail(
      makeChannel(2, "Beta", { is_favorite: false }),
      staleDetailFavSeq,
    );
    expect(syncedDetail.is_favorite).toBe(true);

    // Fresh list fetch started AFTER toggle completes accepts authoritative server value.
    const freshSnapshot = store.captureFetchSnapshot();
    store.applyChannelsSnapshot(
      [
        makeChannel(1, "Alpha", { is_favorite: false }),
        makeChannel(2, "Beta", { is_favorite: false }),
      ],
      freshSnapshot,
    );
    expect(store.channels.find((c) => c.id === 2)?.is_favorite).toBe(false);
    expect(store.favoriteChannels).toEqual([]);
  });

  it("drops out-of-order list snapshots and ignores in-flight responses after logout reset", async () => {
    const store = useWorkspace();
    const first = store.captureFetchSnapshot();
    const second = store.captureFetchSnapshot();

    store.applyChannelsSnapshot([makeChannel(2, "Newer")], second);
    store.applyChannelsSnapshot([makeChannel(1, "Older")], first);
    expect(store.channels.map((c) => c.id)).toEqual([2]);

    const gate = deferred<Response>();
    vi.stubGlobal("fetch", vi.fn(() => gate.promise));
    const refreshPromise = store.refreshChannels();
    store.reset();
    gate.resolve(jsonResponse([makeChannel(99, "Leaked")]));
    await refreshPromise;

    expect(store.channels).toEqual([]);
    expect(store.loaded).toBe(false);
    store.applyChannelsSnapshot([makeChannel(3, "Previous session")], second);
    expect(store.channels).toEqual([]);
  });

  it("keeps the favorite across a fresh detail response followed by an old list response", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse({ is_favorite: true })));
    const store = useWorkspace();
    const before = makeChannel(1, "Alpha");
    store.applyChannelsSnapshot([before]);
    const staleList = store.captureFetchSnapshot();
    await store.toggleFavorite(before);
    store.syncChannelDetail({ ...before, is_favorite: true }, store._favoriteMutationSeq);
    store.applyChannelsSnapshot([before], staleList);
    expect(store.channels[0].is_favorite).toBe(true);
  });
});
