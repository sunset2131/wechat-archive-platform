import { describe, expect, it } from "vitest";
import type { ChannelApiAccess, ChannelDbAccess } from "./types";
import {
  buildApiExamples,
  buildPostgresExample,
  buildReaderApiExamples,
  dedicatedStateLabel,
  MESSAGE_FILTER_RULES_SUMMARY,
  MESSAGE_QUERY_PARAMS,
  READER_TOKEN_PLACEHOLDER,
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

  it("provides filtered examples with ISO timezone encoding, literal characters, and filter-preserving cursors for both ports", () => {
    const main = buildApiExamples({
      mode: "main",
      base: "https://archive.example.test",
      apiBase: "https://archive.example.test/api/channel/v1",
      usingCurrentOrigin: false,
      hostIsPlaceholder: false,
    });
    const dedicated = buildApiExamples({
      mode: "dedicated",
      base: "http://127.0.0.1:8801",
      apiBase: "http://127.0.0.1:8801/v1",
      usingCurrentOrigin: false,
      hostIsPlaceholder: false,
    });

    for (const [examples, expectedBase, expectedSourceExpr] of [
      [main, "https://archive.example.test/api/channel/v1", "$sources[0].conversation_id"],
      [dedicated, "http://127.0.0.1:8801/v1", "$response.sources[0].conversation_id"],
    ] as const) {
      expect(examples.filteredPowershell).toContain(expectedBase);
      expect(examples.filteredPowershell).toContain(expectedSourceExpr);
      expect(examples.filteredPowershell).toContain(TOKEN_PLACEHOLDER);
      expect(examples.filteredPowershell).toContain("$env:WECHAT_ARCHIVE_CHANNEL_TOKEN");
      expect(examples.filteredPowershell).not.toMatch(/wac_[0-9a-f]{16,}/);
      expect(examples.filteredPowershell).toContain("对账_100%");
      expect(examples.filteredPowershell).toContain("content_regex");
      expect(examples.filteredPowershell).toContain("(告警|对账).*[0-9]+");
      expect(examples.filteredPowershell).toContain("sender_username");
      expect(examples.filteredPowershell).toContain("base_type");
      expect(examples.filteredPowershell).toContain("2026-12-01T00:00:00+08:00");
      expect(examples.filteredPowershell).toContain("2026-12-07T00:00:00+08:00");
      expect(examples.filteredPowershell).toContain("[uri]::EscapeDataString");
      expect(examples.filteredPowershell).toContain(
        "$base/messages?$query&before_id=$($page.next_before_id)&before_time=$cursorTime",
      );

      expect(examples.filteredCurl).toContain(expectedBase);
      expect(examples.filteredCurl).toContain(TOKEN_PLACEHOLDER);
      expect(examples.filteredCurl).toContain("$WECHAT_ARCHIVE_CHANNEL_TOKEN");
      expect(examples.filteredCurl).toContain("curl -sSG");
      expect(examples.filteredCurl).toContain('--data-urlencode "q=对账_100%"');
      expect(examples.filteredCurl).toContain('--data-urlencode "content_regex=(告警|对账).*[0-9]+"');
      expect(examples.filteredCurl).toContain('--data-urlencode "start_time=2026-12-01T00:00:00+08:00"');
      expect(examples.filteredCurl).toContain('--data-urlencode "end_time=2026-12-07T00:00:00+08:00"');
      expect(examples.filteredCurl).toContain('--data-urlencode "before_id=<NEXT_BEFORE_ID>"');
      expect(examples.filteredCurl).toContain('--data-urlencode "before_time=<NEXT_BEFORE_TIME>"');
      // Next page curl block retains all filter parameters alongside the cursor pair
      const curlNextPage = examples.filteredCurl.split("has_more")[1] ?? "";
      expect(curlNextPage).toContain('--data-urlencode "q=对账_100%"');
      expect(curlNextPage).toContain('--data-urlencode "content_regex=(告警|对账).*[0-9]+"');
      expect(curlNextPage).toContain('--data-urlencode "sender_username=wxid_example"');
      expect(curlNextPage).toContain('--data-urlencode "base_type=1"');
      expect(curlNextPage).toContain('--data-urlencode "start_time=2026-12-01T00:00:00+08:00"');
      expect(curlNextPage).toContain('--data-urlencode "end_time=2026-12-07T00:00:00+08:00"');
    }
  });

  it("builds Reader API examples with Bearer placeholder, channel_id, filters, and cursor pagination", () => {
    const reader = buildReaderApiExamples("https://panel.example.test/");
    expect(reader.apiBase).toBe("https://panel.example.test/api/v1/reader");
    expect(reader.paginationNote).toContain("不返回媒体下载 URL");
    expect(reader.paginationNote).toContain("1–200");

    expect(reader.powershell).toContain("https://panel.example.test/api/v1/reader");
    expect(reader.powershell).toContain(READER_TOKEN_PLACEHOLDER);
    expect(reader.powershell).toContain("$env:WECHAT_ARCHIVE_READER_TOKEN");
    expect(reader.powershell).toContain("Authorization = \"Bearer $($env:WECHAT_ARCHIVE_READER_TOKEN)\"");
    expect(reader.powershell).not.toContain("X-Channel-Token");
    expect(reader.powershell).toContain("/channels");
    expect(reader.powershell).toContain("/sources?channel_id=$channelId");
    expect(reader.powershell).toContain('channel_id      = "$channelId"');
    expect(reader.powershell).toContain('content_regex   = "(告警|对账).*[0-9]+"');
    expect(reader.powershell).toContain("2026-12-01T00:00:00+08:00");
    expect(reader.powershell).toContain("[uri]::EscapeDataString");
    expect(reader.powershell).toContain(
      "$base/messages?$query&before_id=$($page.next_before_id)&before_time=$cursorTime",
    );

    expect(reader.curl).toContain(READER_TOKEN_PLACEHOLDER);
    expect(reader.curl).toContain("Authorization: Bearer $WECHAT_ARCHIVE_READER_TOKEN");
    expect(reader.curl).not.toContain("X-Channel-Token");
    expect(reader.curl).toContain('"$BASE/channels"');
    expect(reader.curl).toContain('"$BASE/sources"');
    expect(reader.curl).toContain('"$BASE/messages"');
    expect(reader.curl).toContain('--data-urlencode "channel_id=<CHANNEL_ID>"');
    expect(reader.curl).toContain('--data-urlencode "q=对账_100%"');
    expect(reader.curl).toContain('--data-urlencode "content_regex=(告警|对账).*[0-9]+"');
    expect(reader.curl).toContain('--data-urlencode "start_time=2026-12-01T00:00:00+08:00"');
    const curlNextPage = reader.curl.split("has_more")[1] ?? "";
    expect(curlNextPage).toContain('--data-urlencode "channel_id=<CHANNEL_ID>"');
    expect(curlNextPage).toContain('--data-urlencode "q=对账_100%"');
    expect(curlNextPage).toContain('--data-urlencode "content_regex=(告警|对账).*[0-9]+"');
    expect(curlNextPage).toContain('--data-urlencode "before_id=<NEXT_BEFORE_ID>"');
    expect(curlNextPage).toContain('--data-urlencode "before_time=<NEXT_BEFORE_TIME>"');
  });

  it("documents all shared message filter and pagination parameters", () => {
    const names = MESSAGE_QUERY_PARAMS.map((item) => item.name);
    expect(names).toEqual([
      "q",
      "content_regex",
      "sender_username",
      "base_type",
      "start_time",
      "end_time",
      "limit",
      "before_id / before_time",
    ]);
    const regexDoc = MESSAGE_QUERY_PARAMS.find((item) => item.name === "content_regex");
    expect(regexDoc?.description).toContain("422");
    expect(regexDoc?.description).toContain("504");
    expect(regexDoc?.description).toContain("URL 编码");
    expect(MESSAGE_FILTER_RULES_SUMMARY).toContain("AND");
    expect(MESSAGE_FILTER_RULES_SUMMARY).toContain("content_regex");
    expect(MESSAGE_FILTER_RULES_SUMMARY).toContain("422");
    expect(MESSAGE_FILTER_RULES_SUMMARY).toContain("504");
    expect(MESSAGE_FILTER_RULES_SUMMARY).toContain("next_before_id");
    expect(MESSAGE_FILTER_RULES_SUMMARY).toContain("next_before_time");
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
    expect(example).toContain("statement_timeout");
    expect(example).not.toMatch(/password\s*=/i);
  });
});
