import { describe, expect, it } from "vitest";
import { createSSRApp, h } from "vue";
import { renderToString } from "@vue/server-renderer";
import SourceChip from "./components/ui/SourceChip.vue";
import { channelSourceFor, resolvedSourceBadge } from "./source";

describe("channel source badge", () => {
  it("maps a channel account to its source and falls back to WeChat", () => {
    const accounts = [
      { id: 1, source_type: "wechat" },
      { id: 2, source_type: "mobile_office" },
      { id: 3 },
    ];

    expect(channelSourceFor(accounts, { account_id: 1 })).toBe("wechat");
    expect(channelSourceFor(accounts, { account_id: 2 })).toBe("mobile_office");
    expect(channelSourceFor(accounts, { account_id: 3 })).toBe("wechat");
    expect(channelSourceFor(accounts, { account_id: 99 })).toBeNull();
    expect(channelSourceFor(accounts, null)).toBeNull();
  });

  it("uses compact labels for the two sources", () => {
    expect(resolvedSourceBadge("wechat")).toBe("微信");
    expect(resolvedSourceBadge("mobile_office")).toBe("中移");
    expect(resolvedSourceBadge(null)).toBe("来源未解析");
  });

  it("renders an M3 tonal chip with an accessible full label", async () => {
    const html = await renderToString(
      createSSRApp({ render: () => h(SourceChip, { source: "mobile_office" }) }),
    );

    expect(html).toContain("中移");
    expect(html).toContain("bg-tertiary-container");
    expect(html).toContain("来源：移动办公");
    expect(html).toContain('data-testid="channel-source-chip"');
  });
});
