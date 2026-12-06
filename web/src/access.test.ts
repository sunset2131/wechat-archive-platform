import { describe, expect, it } from "vitest";
import type { ChannelApiAccess, ChannelDbAccess } from "./types";
import {
  buildApiExamples,
  buildPostgresExample,
  dedicatedStateLabel,
  resolveDedicatedEndpoint,
  resolveMainEndpoint,
  TOKEN_PLACEHOLDER,
} from "./access";

function access(overrides: Partial<ChannelApiAccess> = {}): ChannelApiAccess {
  return {
    share_main_port: true,
    main_port_ready: true,
    main_port_path: "/api/channel/v1",
    main_port_base: null,
    main_port_uses_current_origin: true,
    dedicated_enabled: false,
    dedicated_port: null,
    dedicated_state: "disabled",
    dedicated_base_url: null,
    dedicated_host_is_placeholder: false,
    bind_host: "127.0.0.1",
    loopback_only: false,
    restart_required: false,
    restart_hint: null,
    error: null,
    ...overrides,
  };
}

describe("channel endpoints", () => {
  it("uses the panel origin unless an administrator configured a public URL", () => {
    const fromOrigin = resolveMainEndpoint(access(), "http://192.168.1.20:8787");
    expect(fromOrigin).toMatchObject({
      base: "http://192.168.1.20:8787",
      apiBase: "http://192.168.1.20:8787/api/channel/v1",
      usingCurrentOrigin: true,
    });

    const configured = resolveMainEndpoint(
      access({
        main_port_base: "https://archive.example.test/",
        main_port_uses_current_origin: false,
      }),
      "http://127.0.0.1:8787",
    );
    expect(configured).toMatchObject({
      base: "https://archive.example.test",
      apiBase: "https://archive.example.test/api/channel/v1",
      usingCurrentOrigin: false,
    });
  });

  it("returns no main endpoint when sharing is disabled", () => {
    expect(resolveMainEndpoint(access({ share_main_port: false }), "http://host")).toBeNull();
  });

  it("builds dedicated endpoints without guessing the host", () => {
    const loopback = resolveDedicatedEndpoint(
      access({
        dedicated_enabled: true,
        dedicated_port: 8801,
        dedicated_state: "bound",
        dedicated_base_url: "http://127.0.0.1:8801",
        loopback_only: true,
      }),
    );
    expect(loopback).toMatchObject({
      apiBase: "http://127.0.0.1:8801/v1",
      usingCurrentOrigin: false,
    });

    const placeholder = resolveDedicatedEndpoint(
      access({
        dedicated_enabled: true,
        dedicated_port: 8802,
        dedicated_state: "restart_required",
        dedicated_base_url: "http://<服务器地址>:8802",
        dedicated_host_is_placeholder: true,
      }),
    );
    expect(placeholder?.apiBase).toBe("http://<服务器地址>:8802/v1");
    expect(placeholder?.hostIsPlaceholder).toBe(true);
  });
});

describe("copyable examples", () => {
  it("never embeds a real token and references the environment variable", () => {
    const endpoint = resolveMainEndpoint(
      access({ main_port_base: "https://archive.example.test" }),
      "",
    );
    expect(endpoint).not.toBeNull();
    const examples = buildApiExamples(endpoint!);
    expect(examples.powershell).toContain("$env:WECHAT_ARCHIVE_CHANNEL_TOKEN");
    expect(examples.powershell).toContain(TOKEN_PLACEHOLDER);
    expect(examples.curl).toContain(TOKEN_PLACEHOLDER);
    expect(examples.powershell).not.toMatch(/wac_[0-9a-f]{16,}/);
    expect(examples.powershell).toContain("/health");
    expect(examples.powershell).toContain("/sources");
    expect(examples.powershell).toContain("/messages");
    expect(examples.powershell).toContain("before_id");
    expect(examples.powershell).toContain("EscapeDataString");
  });

  it("adapts the sources response shape for the dedicated port", () => {
    const dedicated = buildApiExamples({
      mode: "dedicated",
      base: "http://127.0.0.1:8801",
      apiBase: "http://127.0.0.1:8801/v1",
      usingCurrentOrigin: false,
      hostIsPlaceholder: false,
    });
    expect(dedicated.powershell).toContain("$response.sources[0].conversation_id");
    expect(dedicated.responseNote).toContain("sources 属性");

    const main = buildApiExamples({
      mode: "main",
      base: "https://archive.example.test",
      apiBase: "https://archive.example.test/api/channel/v1",
      usingCurrentOrigin: false,
      hostIsPlaceholder: false,
    });
    expect(main.powershell).toContain("$sources[0].conversation_id");
    expect(main.responseNote).toContain("数组");
  });

  it("labels binding states without pretending they are reachable", () => {
    expect(dedicatedStateLabel("bound")).toBe("已绑定");
    expect(dedicatedStateLabel("restart_required")).toBe("需重启 Web 后绑定");
    expect(dedicatedStateLabel("conflict")).toBe("端口冲突");
    expect(dedicatedStateLabel("listener_disabled")).toContain("未开启");
  });

  it("uses placeholders for the PostgreSQL read-only example", () => {
    const db: ChannelDbAccess = {
      role: "wa_test_channel_12",
      schema_name: "channel_12",
      views: ["v_messages", "v_sources"],
    };
    const example = buildPostgresExample(db);
    expect(example).toContain("channel_12.v_messages");
    expect(example).toContain("wa_test_channel_12");
    expect(example).toContain("ARCHIVE_READONLY_DATABASE_URL");
    expect(example).not.toMatch(/password\s*=/i);
  });
});
