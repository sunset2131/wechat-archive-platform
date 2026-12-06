import { defineStore } from "pinia";
import { api } from "../api";
import type { Account, Channel } from "../types";

export interface ChannelFetchSnapshot {
  listSeq: number;
  favSeq: number;
  generation: number;
}

interface FavoriteOverride {
  seq: number;
  isFavorite: boolean;
}

export function isFavoriteChannel(
  channel: Pick<Channel, "is_favorite"> | null | undefined,
): boolean {
  return Boolean(channel?.is_favorite);
}

/**
 * Pin favorite channels before non-favorites while strictly preserving
 * same-group relative ordering.
 */
export function sortChannelsFavoritesFirst<T extends Pick<Channel, "is_favorite">>(
  channels: readonly T[],
): T[] {
  return channels
    .map((item, index) => ({ item, index }))
    .sort((left, right) => {
      const favDiff = Number(isFavoriteChannel(right.item)) - Number(isFavoriteChannel(left.item));
      return favDiff !== 0 ? favDiff : left.index - right.index;
    })
    .map((entry) => entry.item);
}

export const useWorkspace = defineStore("workspace", {
  state: () => ({
    channels: [] as Channel[],
    accounts: [] as Account[],
    runningRuns: 0,
    loaded: false,
    loading: false,
    favoritePendingIds: {} as Record<number, boolean>,
    _sessionGeneration: 0,
    _listSeq: 0,
    _appliedListSeq: 0,
    _favoriteMutationSeq: 0,
    _favoriteOverrides: {} as Record<number, FavoriteOverride>,
  }),
  getters: {
    orderedChannels(state): Channel[] {
      return sortChannelsFavoritesFirst(state.channels);
    },
    favoriteChannels(): Channel[] {
      return this.orderedChannels.filter(isFavoriteChannel);
    },
    isFavoritePending:
      (state) =>
      (channelId: number): boolean =>
        Boolean(state.favoritePendingIds[channelId]),
  },
  actions: {
    captureFetchSnapshot(): ChannelFetchSnapshot {
      this._listSeq += 1;
      return {
        listSeq: this._listSeq,
        favSeq: this._favoriteMutationSeq,
        generation: this._sessionGeneration,
      };
    },
    _reconcileFavorite(channel: Channel, startFavSeq: number, existingMap?: Map<number, Channel>): Channel {
      const existing = existingMap
        ? existingMap.get(channel.id)
        : this.channels.find((item) => item.id === channel.id);

      if (this.favoritePendingIds[channel.id]) {
        const preserved = existing ? isFavoriteChannel(existing) : isFavoriteChannel(channel);
        return { ...channel, is_favorite: preserved };
      }

      const override = this._favoriteOverrides[channel.id];
      if (override) {
        if (override.seq > startFavSeq) {
          return { ...channel, is_favorite: override.isFavorite };
        }
        // Accept fresh server values while keeping the mutation watermark for older requests.
        override.isFavorite = isFavoriteChannel(channel);
      }

      return { ...channel, is_favorite: isFavoriteChannel(channel) };
    },
    applyChannelsSnapshot(list: Channel[], snapshot?: ChannelFetchSnapshot): Channel[] {
      if (snapshot && snapshot.generation !== this._sessionGeneration) {
        return this.channels;
      }
      const seq = snapshot?.listSeq ?? ++this._listSeq;
      const startFavSeq = snapshot?.favSeq ?? this._favoriteMutationSeq;
      if (seq < this._appliedListSeq) {
        return this.channels;
      }
      this._appliedListSeq = seq;
      const existingMap = new Map<number, Channel>(
        this.channels.map((item) => [item.id, item]),
      );
      this.channels = list.map((item) => this._reconcileFavorite(item, startFavSeq, existingMap));
      this.loaded = true;
      return this.channels;
    },
    syncChannelDetail(detail: Channel, startFavSeq?: number): Channel {
      const reconciled = this._reconcileFavorite(
        detail,
        startFavSeq ?? this._favoriteMutationSeq,
      );
      const index = this.channels.findIndex((item) => item.id === reconciled.id);
      if (index >= 0) {
        const next = [...this.channels];
        next[index] = reconciled;
        this.channels = next;
      }
      return reconciled;
    },
    async refreshChannels() {
      const generation = this._sessionGeneration;
      const snapshot = this.captureFetchSnapshot();
      this.loading = true;
      try {
        const [channels, dashboard] = await Promise.all([
          api<Channel[]>("/channels"),
          api<{ running_runs: number }>("/dashboard").catch(() => ({ running_runs: 0 })),
        ]);
        if (generation !== this._sessionGeneration) return;
        if (snapshot.listSeq >= this._appliedListSeq) {
          this.applyChannelsSnapshot(channels, snapshot);
          this.runningRuns = dashboard.running_runs || 0;
        }
      } finally {
        if (generation === this._sessionGeneration) {
          this.loading = false;
        }
      }
    },
    async ensureChannels() {
      if (!this.loaded && !this.loading) {
        await this.refreshChannels().catch(() => {});
      }
    },
    async toggleFavorite(
      channel: Pick<Channel, "id" | "is_favorite">,
    ): Promise<{ isFavorite: boolean; skipped: boolean }> {
      const id = channel.id;
      const generation = this._sessionGeneration;
      const existing = this.channels.find((item) => item.id === id);
      const current = existing ? isFavoriteChannel(existing) : isFavoriteChannel(channel);
      if (this.favoritePendingIds[id]) {
        return { isFavorite: current, skipped: true };
      }

      const target = !current;
      this.favoritePendingIds = { ...this.favoritePendingIds, [id]: true };
      this._favoriteMutationSeq += 1;
      try {
        const response = await api<{ is_favorite: boolean }>(`/channels/${id}/favorite`, {
          method: target ? "PUT" : "DELETE",
        });
        if (generation !== this._sessionGeneration) {
          return { isFavorite: current, skipped: true };
        }
        const confirmed = Boolean(response?.is_favorite);
        this._favoriteMutationSeq += 1;
        this._favoriteOverrides = {
          ...this._favoriteOverrides,
          [id]: { seq: this._favoriteMutationSeq, isFavorite: confirmed },
        };
        const index = this.channels.findIndex((item) => item.id === id);
        if (index >= 0) {
          const next = [...this.channels];
          next[index] = { ...next[index], is_favorite: confirmed };
          this.channels = next;
        }
        return { isFavorite: confirmed, skipped: false };
      } finally {
        if (generation === this._sessionGeneration) {
          const nextPending = { ...this.favoritePendingIds };
          delete nextPending[id];
          this.favoritePendingIds = nextPending;
        }
      }
    },
    async refreshAccounts() {
      this.accounts = await api<Account[]>("/accounts");
      return this.accounts;
    },
    reset() {
      this._sessionGeneration += 1;
      this.channels = [];
      this.accounts = [];
      this.runningRuns = 0;
      this.loaded = false;
      this.loading = false;
      this.favoritePendingIds = {};
      this._listSeq = 0;
      this._appliedListSeq = 0;
      this._favoriteMutationSeq = 0;
      this._favoriteOverrides = {};
    },
  },
});
