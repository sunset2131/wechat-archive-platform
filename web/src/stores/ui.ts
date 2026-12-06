import { defineStore } from "pinia";

export type ThemePreference = "light" | "dark" | "system";
export type ResolvedTheme = "light" | "dark";
export type ToastKind = "success" | "error" | "warning" | "info";

export interface ToastItem {
  id: number;
  kind: ToastKind;
  title: string;
  detail?: string;
}

export interface ConfirmRequest {
  title: string;
  description?: string;
  confirmText?: string;
  cancelText?: string;
  tone?: "primary" | "danger";
}

interface ActiveConfirm extends ConfirmRequest {
  resolve: (accepted: boolean) => void;
}

const THEME_KEY = "wa-theme";
let toastCounter = 0;
let mediaBound = false;

function readPreference(): ThemePreference {
  try {
    const raw = localStorage.getItem(THEME_KEY);
    if (raw === "light" || raw === "dark" || raw === "system") return raw;
  } catch {
    /* ignore storage failures */
  }
  return "system";
}

function resolveTheme(pref: ThemePreference): ResolvedTheme {
  if (pref === "light" || pref === "dark") return pref;
  if (typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches) {
    return "dark";
  }
  return "light";
}

export const useUi = defineStore("ui", {
  state: () => ({
    themePreference: "system" as ThemePreference,
    resolvedTheme: "light" as ResolvedTheme,
    toasts: [] as ToastItem[],
    activeConfirm: null as ActiveConfirm | null,
    commandOpen: false,
  }),
  actions: {
    initTheme() {
      const pref = readPreference();
      this.setTheme(pref);
      if (!mediaBound && typeof window !== "undefined" && window.matchMedia) {
        mediaBound = true;
        window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
          if (this.themePreference === "system") {
            this.applyResolvedTheme("system");
          }
        });
      }
    },
    applyResolvedTheme(pref: ThemePreference) {
      const resolved = resolveTheme(pref);
      this.resolvedTheme = resolved;
      if (typeof document !== "undefined") {
        document.documentElement.dataset.theme = resolved;
      }
    },
    setTheme(pref: ThemePreference) {
      this.themePreference = pref;
      try {
        localStorage.setItem(THEME_KEY, pref);
      } catch {
        /* ignore */
      }
      this.applyResolvedTheme(pref);
    },
    cycleTheme() {
      const order: ThemePreference[] = ["light", "dark", "system"];
      const next = order[(order.indexOf(this.themePreference) + 1) % order.length];
      this.setTheme(next);
    },
    notify(kind: ToastKind, title: string, detail?: string, durationMs = 3600) {
      const id = ++toastCounter;
      this.toasts.push({ id, kind, title, detail });
      if (durationMs > 0 && typeof window !== "undefined") {
        window.setTimeout(() => this.dismissToast(id), durationMs);
      }
      return id;
    },
    success(title: string, detail?: string) {
      return this.notify("success", title, detail);
    },
    error(title: string, detail?: string) {
      return this.notify("error", title, detail, 5200);
    },
    warning(title: string, detail?: string) {
      return this.notify("warning", title, detail, 4400);
    },
    info(title: string, detail?: string) {
      return this.notify("info", title, detail);
    },
    dismissToast(id: number) {
      this.toasts = this.toasts.filter((item) => item.id !== id);
    },
    confirm(request: ConfirmRequest): Promise<boolean> {
      if (this.activeConfirm) {
        this.activeConfirm.resolve(false);
      }
      return new Promise<boolean>((resolve) => {
        this.activeConfirm = {
          confirmText: "确认",
          cancelText: "取消",
          tone: "primary",
          ...request,
          resolve,
        };
      });
    },
    resolveConfirm(accepted: boolean) {
      const current = this.activeConfirm;
      this.activeConfirm = null;
      current?.resolve(accepted);
    },
    openCommand() {
      this.commandOpen = true;
    },
    closeCommand() {
      this.commandOpen = false;
    },
    toggleCommand() {
      this.commandOpen = !this.commandOpen;
    },
  },
});
