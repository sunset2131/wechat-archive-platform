import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const PRODUCT_NAME = "微信与中移办公归档";

function read(relativePath: string): string {
  return readFileSync(new URL(relativePath, import.meta.url), "utf-8");
}

describe("dual-source product branding", () => {
  it("uses the product name in the document title, app shell, login, and command palette", () => {
    const index = read("../index.html");
    expect(index).toContain(`<title>${PRODUCT_NAME} · 本地聊天归档工作台</title>`);

    const shell = read("./layouts/AppShell.vue");
    expect(shell).toContain(`title="${PRODUCT_NAME} · 本地聊天归档工作台"`);
    expect(shell).toContain(`>${PRODUCT_NAME}</div>`);
    expect(shell).toContain(`aria-label="${PRODUCT_NAME}首页"`);
    expect(shell).not.toContain(">微信归档<");

    const login = read("./views/LoginView.vue");
    expect(login.match(new RegExp(`>${PRODUCT_NAME}</div>`, "g"))).toHaveLength(2);
    expect(login).not.toContain(">微信归档<");

    const palette = read("./components/ui/CommandPalette.vue");
    expect(palette).toContain(`${PRODUCT_NAME} · 快捷面板`);
    expect(palette).not.toContain("微信归档");
  });

  it("describes the dashboard overview as covering both archived sources", () => {
    const dashboard = read("./views/DashboardView.vue");
    expect(dashboard).toContain("实时掌握本地微信与中移办公采集通道排程");
    expect(dashboard).not.toContain("实时掌握本地微信采集通道排程");
  });
});
