import { defineStore } from "pinia";

export type ThemePreference = "light" | "dark" | "system";
export type ResolvedTheme = "light" | "dark";
export type ColorSeed = "jade" | "cobalt" | "terracotta";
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

export const DEFAULT_COLOR_SEED: ColorSeed = "cobalt";

export const COLOR_SEED_OPTIONS: Array<{
  id: ColorSeed;
  label: string;
  description: string;
  swatch: string;
  containerSwatch: string;
}> = [
  {
    id: "jade",
    label: "翡翠青",
    description: "温和通透的矿物玉石绿",
    swatch: "#0D6B54",
    containerSwatch: "#B8F0DA",
  },
  {
    id: "cobalt",
    label: "晴空靛",
    description: "沉静理性的工业蓝靛调（默认）",
    swatch: "#2B5BA8",
    containerSwatch: "#D6E3FF",
  },
  {
    id: "terracotta",
    label: "陶土暖",
    description: "柔润可读的暖陶纸本调",
    swatch: "#904B33",
    containerSwatch: "#FFDBCF",
  },
];

const THEME_KEY = "wa-theme";
const SEED_KEY = "wa-seed";
const RAIL_KEY = "wa-rail-expanded";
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

function readSeed(): ColorSeed {
  try {
    const raw = localStorage.getItem(SEED_KEY);
    if (raw === "jade" || raw === "cobalt" || raw === "terracotta") return raw;
  } catch {
    /* ignore storage failures */
  }
  return DEFAULT_COLOR_SEED;
}

function readRailExpanded(): boolean {
  try {
    return localStorage.getItem(RAIL_KEY) === "1";
  } catch {
    return false;
  }
}

function resolveTheme(pref: ThemePreference): ResolvedTheme {
  if (pref === "light" || pref === "dark") return pref;
  if (typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches) {
    return "dark";
  }
  return "light";
}

function syncThemeMeta(resolved: ResolvedTheme, seed: ColorSeed) {
  if (typeof document === "undefined") return;
  const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
  if (!meta) return;
  const surfaceMap: Record<ColorSeed, Record<ResolvedTheme, string>> = {
    jade: { light: "#F5FAF7", dark: "#0F1512" },
    cobalt: { light: "#F8F9FF", dark: "#111318" },
    terracotta: { light: "#FFF8F6", dark: "#1A110E" },
  };
  meta.content = surfaceMap[seed][resolved];
}

export const useUi = defineStore("ui", {
  state: () => ({
    themePreference: "system" as ThemePreference,
    resolvedTheme: "light" as ResolvedTheme,
    colorSeed: DEFAULT_COLOR_SEED as ColorSeed,
    railExpanded: false,
    toasts: [] as ToastItem[],
    activeConfirm: null as ActiveConfirm | null,
    commandOpen: false,
  }),
  actions: {
    initTheme() {
      const pref = readPreference();
      const seed = readSeed();
      this.railExpanded = readRailExpanded();
      this.applyColorSeed(seed);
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
        syncThemeMeta(resolved, this.colorSeed);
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
    applyColorSeed(seed: ColorSeed) {
      this.colorSeed = seed;
      if (typeof document !== "undefined") {
        document.documentElement.dataset.seed = seed;
        syncThemeMeta(this.resolvedTheme, seed);
      }
    },
    setColorSeed(seed: ColorSeed) {
      try {
        localStorage.setItem(SEED_KEY, seed);
      } catch {
        /* ignore */
      }
      this.applyColorSeed(seed);
    },
    toggleRail() {
      this.railExpanded = !this.railExpanded;
      try {
        localStorage.setItem(RAIL_KEY, this.railExpanded ? "1" : "0");
      } catch {
        /* ignore */
      }
    },
    notify(kind: ToastKind, title: string, detail?: string, durationMs = 3800) {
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
      return this.notify("error", title, detail, 5400);
    },
    warning(title: string, detail?: string) {
      return this.notify("warning", title, detail, 4600);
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
