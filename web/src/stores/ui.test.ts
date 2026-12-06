import { readFileSync } from "node:fs";
import vm from "node:vm";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { COLOR_SEED_OPTIONS, DEFAULT_COLOR_SEED, useUi } from "./ui";

function createMemoryStorage(initial: Record<string, string> = {}) {
  const data = new Map<string, string>(Object.entries(initial));
  return {
    data,
    getItem: vi.fn((key: string) => (data.has(key) ? data.get(key)! : null)),
    setItem: vi.fn((key: string, value: string) => {
      data.set(key, String(value));
    }),
    removeItem: vi.fn((key: string) => {
      data.delete(key);
    }),
    clear: vi.fn(() => {
      data.clear();
    }),
  };
}

function createDocumentStub() {
  const dataset: Record<string, string> = {};
  const meta = { content: "" };
  const doc = {
    documentElement: { dataset },
    querySelector: vi.fn((selector: string) =>
      selector === 'meta[name="theme-color"]' ? meta : null,
    ),
  };
  return { doc, dataset, meta };
}

function loadIndexHtmlAndBootScript() {
  const html = readFileSync(new URL("../../index.html", import.meta.url), "utf-8");
  const match = html.match(/<script>([\s\S]*?)<\/script>/);
  expect(match).not.toBeNull();
  return { html, script: match![1] };
}

describe("ui store M3 theming & dialogs", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it("exposes curated Material 3 color seed presets with cobalt as default", () => {
    expect(DEFAULT_COLOR_SEED).toBe("cobalt");
    expect(COLOR_SEED_OPTIONS.map((item) => item.id)).toEqual([
      "jade",
      "cobalt",
      "terracotta",
    ]);

    const cobalt = COLOR_SEED_OPTIONS.find((item) => item.id === "cobalt");
    const jade = COLOR_SEED_OPTIONS.find((item) => item.id === "jade");
    expect(cobalt?.description).toContain("默认");
    expect(jade?.description).not.toContain("默认");
  });

  it("cycles theme preference cleanly across light, dark, and system", () => {
    const ui = useUi();
    ui.setTheme("light");
    expect(ui.themePreference).toBe("light");
    expect(ui.resolvedTheme).toBe("light");

    ui.cycleTheme();
    expect(ui.themePreference).toBe("dark");
    expect(ui.resolvedTheme).toBe("dark");

    ui.cycleTheme();
    expect(ui.themePreference).toBe("system");

    ui.cycleTheme();
    expect(ui.themePreference).toBe("light");
  });

  it("defaults to cobalt, persists explicit setColorSeed calls, and toggles rail expansion", () => {
    const storage = createMemoryStorage();
    const { doc, dataset, meta } = createDocumentStub();
    vi.stubGlobal("localStorage", storage);
    vi.stubGlobal("document", doc);

    const ui = useUi();
    expect(ui.colorSeed).toBe("cobalt");

    ui.setColorSeed("jade");
    expect(ui.colorSeed).toBe("jade");
    expect(storage.data.get("wa-seed")).toBe("jade");
    expect(dataset.seed).toBe("jade");
    expect(meta.content).toBe("#F5FAF7");

    ui.setColorSeed("cobalt");
    expect(ui.colorSeed).toBe("cobalt");
    expect(storage.data.get("wa-seed")).toBe("cobalt");
    expect(dataset.seed).toBe("cobalt");
    expect(meta.content).toBe("#F8F9FF");

    ui.setColorSeed("terracotta");
    expect(ui.colorSeed).toBe("terracotta");
    expect(storage.data.get("wa-seed")).toBe("terracotta");
    expect(dataset.seed).toBe("terracotta");
    expect(meta.content).toBe("#FFF8F6");

    expect(ui.railExpanded).toBe(false);
    ui.toggleRail();
    expect(ui.railExpanded).toBe(true);
    ui.toggleRail();
    expect(ui.railExpanded).toBe(false);
  });

  it("falls back to cobalt on initTheme when wa-seed is missing without persisting default", () => {
    const storage = createMemoryStorage();
    const { doc, dataset, meta } = createDocumentStub();
    vi.stubGlobal("localStorage", storage);
    vi.stubGlobal("document", doc);

    const ui = useUi();
    ui.initTheme();

    expect(ui.colorSeed).toBe("cobalt");
    expect(dataset.seed).toBe("cobalt");
    expect(dataset.theme).toBe("light");
    expect(meta.content).toBe("#F8F9FF");
    expect(storage.data.has("wa-seed")).toBe(false);
    expect(storage.setItem).not.toHaveBeenCalledWith("wa-seed", expect.anything());
  });

  it("falls back to cobalt on initTheme when wa-seed is invalid or storage access fails", () => {
    const invalidStorage = createMemoryStorage({ "wa-seed": "invalid-seed", "wa-theme": "dark" });
    const firstDom = createDocumentStub();
    vi.stubGlobal("localStorage", invalidStorage);
    vi.stubGlobal("document", firstDom.doc);

    const ui = useUi();
    ui.initTheme();

    expect(ui.colorSeed).toBe("cobalt");
    expect(firstDom.dataset.seed).toBe("cobalt");
    expect(firstDom.dataset.theme).toBe("dark");
    expect(firstDom.meta.content).toBe("#111318");
    expect(invalidStorage.data.get("wa-seed")).toBe("invalid-seed");
    expect(invalidStorage.setItem).not.toHaveBeenCalledWith("wa-seed", expect.anything());

    setActivePinia(createPinia());
    const throwingStorage = {
      getItem: vi.fn(() => {
        throw new Error("SecurityError: storage denied");
      }),
      setItem: vi.fn(() => {
        throw new Error("SecurityError: storage denied");
      }),
    };
    const secondDom = createDocumentStub();
    vi.stubGlobal("localStorage", throwingStorage);
    vi.stubGlobal("document", secondDom.doc);

    const deniedUi = useUi();
    expect(() => deniedUi.initTheme()).not.toThrow();
    expect(deniedUi.colorSeed).toBe("cobalt");
    expect(secondDom.dataset.seed).toBe("cobalt");
    expect(secondDom.dataset.theme).toBe("light");
    expect(secondDom.meta.content).toBe("#F8F9FF");
  });

  it("preserves stored valid wa-seed values (including jade) over cobalt default on initTheme", () => {
    for (const [storedSeed, expectedLightMeta] of [
      ["jade", "#F5FAF7"],
      ["cobalt", "#F8F9FF"],
      ["terracotta", "#FFF8F6"],
    ] as const) {
      setActivePinia(createPinia());
      const storage = createMemoryStorage({ "wa-seed": storedSeed, "wa-theme": "light" });
      const { doc, dataset, meta } = createDocumentStub();
      vi.stubGlobal("localStorage", storage);
      vi.stubGlobal("document", doc);

      const ui = useUi();
      ui.initTheme();

      expect(ui.colorSeed).toBe(storedSeed);
      expect(dataset.seed).toBe(storedSeed);
      expect(meta.content).toBe(expectedLightMeta);
      expect(storage.data.get("wa-seed")).toBe(storedSeed);
      expect(storage.setItem).not.toHaveBeenCalledWith("wa-seed", expect.anything());
    }
  });

  it("keeps index.html initial metadata and boot script fallbacks aligned with cobalt default", () => {
    const { html, script } = loadIndexHtmlAndBootScript();
    expect(html).toContain('<html lang="zh-CN" data-theme="light" data-seed="cobalt">');
    expect(html).toContain('<meta name="theme-color" content="#F8F9FF" />');

    const runBoot = (storageImpl: { getItem: (key: string) => string | null; setItem?: ReturnType<typeof vi.fn> }) => {
      const dataset: Record<string, string> = {};
      vm.runInNewContext(script, {
        localStorage: storageImpl,
        window: {},
        document: { documentElement: { dataset } },
      });
      return dataset;
    };

    const emptyStorage = createMemoryStorage();
    expect(runBoot(emptyStorage)).toEqual({ theme: "light", seed: "cobalt" });
    expect(emptyStorage.setItem).not.toHaveBeenCalled();

    const invalidStorage = createMemoryStorage({ "wa-seed": "unknown" });
    expect(runBoot(invalidStorage)).toEqual({ theme: "light", seed: "cobalt" });

    const deniedStorage = {
      getItem: () => {
        throw new Error("denied");
      },
    };
    expect(runBoot(deniedStorage)).toEqual({ theme: "light", seed: "cobalt" });

    const jadeStorage = createMemoryStorage({ "wa-seed": "jade", "wa-theme": "dark" });
    expect(runBoot(jadeStorage)).toEqual({ theme: "dark", seed: "jade" });

    const terracottaStorage = createMemoryStorage({ "wa-seed": "terracotta" });
    expect(runBoot(terracottaStorage)).toEqual({ theme: "light", seed: "terracotta" });
  });

  it("resolves confirm promises and cancels previous pending confirm", async () => {
    const ui = useUi();
    const first = ui.confirm({ title: "First?" });
    expect(ui.activeConfirm?.title).toBe("First?");

    const second = ui.confirm({ title: "Second?", tone: "danger" });
    expect(await first).toBe(false);
    expect(ui.activeConfirm?.title).toBe("Second?");

    ui.resolveConfirm(true);
    expect(await second).toBe(true);
    expect(ui.activeConfirm).toBeNull();
  });

  it("creates and dismisses toast snackbars", () => {
    vi.useFakeTimers();
    const ui = useUi();
    const id = ui.notify("success", "已保存", "详情说明", 0);
    expect(ui.toasts).toHaveLength(1);
    expect(ui.toasts[0]).toMatchObject({ id, kind: "success", title: "已保存" });

    ui.dismissToast(id);
    expect(ui.toasts).toHaveLength(0);
    vi.useRealTimers();
  });
});
