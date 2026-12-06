import { defineStore } from "pinia";
import { api } from "../api";
import type { User } from "../types";

export const useAuth = defineStore("auth", {
  state: () => ({
    user: null as User | null,
    ready: false,
  }),
  actions: {
    async login(username: string, password: string) {
      await api("/auth/login", {
        method: "POST",
        body: JSON.stringify({ username, password }),
      });
      await this.me();
    },
    async me() {
      try {
        const data = await api<{ user: User }>("/auth/me");
        this.user = data.user;
      } catch {
        this.user = null;
      } finally {
        this.ready = true;
      }
    },
    async logout() {
      await api("/auth/logout", { method: "POST" });
      this.user = null;
    },
  },
});
