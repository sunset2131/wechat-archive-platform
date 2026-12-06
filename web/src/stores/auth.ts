import { defineStore } from "pinia";
import { api } from "../api";
import type { User } from "../types";

export const AUTH_PASSWORD_ENDPOINT = "/auth/password";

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
    clearSession() {
      this.user = null;
      this.ready = true;
    },
    async logout() {
      await api("/auth/logout", { method: "POST" });
      this.clearSession();
    },
    async changePassword(currentPassword: string, newPassword: string) {
      const result = await api<{ ok: boolean }>(AUTH_PASSWORD_ENDPOINT, {
        method: "PUT",
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      });
      if (!result?.ok) {
        throw new Error("修改密码未确认成功，请重试");
      }
      this.clearSession();
      return result;
    },
  },
});
