import { defineStore } from "pinia";
import { api } from "../api";
import type { Account, Channel } from "../types";

export const useWorkspace = defineStore("workspace", {
  state: () => ({
    channels: [] as Channel[],
    accounts: [] as Account[],
    runningRuns: 0,
    loaded: false,
    loading: false,
  }),
  actions: {
    async refreshChannels() {
      this.loading = true;
      try {
        const [channels, dashboard] = await Promise.all([
          api<Channel[]>("/channels"),
          api<{ running_runs: number }>("/dashboard").catch(() => ({ running_runs: 0 })),
        ]);
        this.channels = channels;
        this.runningRuns = dashboard.running_runs || 0;
        this.loaded = true;
      } finally {
        this.loading = false;
      }
    },
    async ensureChannels() {
      if (!this.loaded && !this.loading) {
        await this.refreshChannels().catch(() => {});
      }
    },
    async refreshAccounts() {
      this.accounts = await api<Account[]>("/accounts");
      return this.accounts;
    },
    reset() {
      this.channels = [];
      this.accounts = [];
      this.runningRuns = 0;
      this.loaded = false;
    },
  },
});
