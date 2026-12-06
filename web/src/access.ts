import type { SemanticTone } from "./api";
import type { Channel, ChannelApiAccess, ChannelDbAccess } from "./types";

export const TOKEN_PLACEHOLDER = "<YOUR_CHANNEL_TOKEN>";
export const DEDICATED_PORT_PATH = "/v1";

export type AccessMode = "main" | "dedicated";

export interface ResolvedEndpoint {
  mode: AccessMode;
  base: string;
  apiBase: string;
  usingCurrentOrigin: boolean;
  hostIsPlaceholder: boolean;
}

export function trimBase(value: string): string {
  return value.replace(/\/+$/, "");
}

export function resolveMainEndpoint(
  access: ChannelApiAccess | null,
  currentOrigin: string,
): ResolvedEndpoint | null {
  if (!access?.share_main_port) return null;
  const configured = access.main_port_base ? trimBase(access.main_port_base) : "";
  const base = configured || trimBase(currentOrigin);
  if (!base) return null;
  return {
    mode: "main",
    base,
    apiBase: `${base}${access.main_port_path || "/api/channel/v1"}`,
    usingCurrentOrigin: !configured,
    hostIsPlaceholder: false,
  };
}

export function resolveDedicatedEndpoint(
  access: ChannelApiAccess | null,
): ResolvedEndpoint | null {
  if (!access?.dedicated_enabled || !access.dedicated_base_url) return null;
  const base = trimBase(access.dedicated_base_url);
  return {
    mode: "dedicated",
    base,
    apiBase: `${base}${DEDICATED_PORT_PATH}`,
    usingCurrentOrigin: false,
    hostIsPlaceholder: access.dedicated_host_is_placeholder,
  };
}

export function dedicatedStateLabel(state: string): string {
  return (
    ({
      bound: "已绑定",
      unbound: "尚未绑定",
      restart_required: "需重启 Web 后绑定",
      conflict: "端口冲突",
      disabled: "未启用",
      listener_disabled: "实例未开启独立端口监听",
      shared: "共享主端口",
    } as Record<string, string>)[state] || state
  );
}

export function dedicatedStateTone(state: string): SemanticTone {
  if (state === "bound") return "success";
  if (state === "conflict") return "danger";
  if (state === "restart_required" || state === "unbound" || state === "listener_disabled") {
    return "warning";
  }
  if (state === "shared") return "info";
  return "neutral";
}

export function accessScopeLabel(access: ChannelApiAccess | null): string {
  if (!access) return "未知";
  if (access.loopback_only) return "仅限服务器本机监听";
  if (access.dedicated_host_is_placeholder) return "全部网卡（地址由部署决定）";
  return `绑定 ${access.bind_host}`;
}

export interface ApiExamples {
  powershell: string;
  curl: string;
  responseNote: string;
  paginationNote: string;
}

/**
 * Build copyable examples. They never contain a real token: the operator sets
 * the token as an environment variable, then pastes the credential separately.
 */
export function buildApiExamples(endpoint: ResolvedEndpoint): ApiExamples {
  const base = endpoint.apiBase;
  const dedicated = endpoint.mode === "dedicated";
  const sourceVariable = dedicated ? "$response" : "$sources";
  const sourceList = dedicated ? "$response.sources" : "$sources";
  const powershellBase = `'${base.replaceAll("'", "''")}'`;
  const curlBase = `'${base.replaceAll("'", `'"'"'`)}'`;

  const powershell = [
    `$base = ${powershellBase}`,
    `# 首次调用前设置 $env:WECHAT_ARCHIVE_CHANNEL_TOKEN = '${TOKEN_PLACEHOLDER}'`,
    '$headers = @{ "X-Channel-Token" = $env:WECHAT_ARCHIVE_CHANNEL_TOKEN }',
    'Invoke-RestMethod "$base/health" -Headers $headers',
    `${sourceVariable} = Invoke-RestMethod "$base/sources" -Headers $headers`,
    `if (${sourceList}) {`,
    `  $conversationId = ${sourceList}[0].conversation_id`,
    '  $page = Invoke-RestMethod "$base/messages?conversation_id=$conversationId&limit=50" -Headers $headers',
    "  $page.messages",
    "  if ($page.has_more) {",
    "    $cursorTime = [uri]::EscapeDataString($page.next_before_time)",
    '    Invoke-RestMethod "$base/messages?conversation_id=$conversationId&limit=50&before_id=$($page.next_before_id)&before_time=$cursorTime" -Headers $headers',
    "  }",
    "} else { Write-Output '此通道没有可读取的会话' }",
  ].join("\n");

  const curl = [
    `# 首次调用前设置 export WECHAT_ARCHIVE_CHANNEL_TOKEN='${TOKEN_PLACEHOLDER}'`,
    `BASE=${curlBase}`,
    'curl -sS -H "X-Channel-Token: $WECHAT_ARCHIVE_CHANNEL_TOKEN" "$BASE/health"',
    'curl -sS -H "X-Channel-Token: $WECHAT_ARCHIVE_CHANNEL_TOKEN" "$BASE/sources"',
    "# 用上一步返回的 conversation_id 替换 <CONVERSATION_ID>",
    'curl -sS -H "X-Channel-Token: $WECHAT_ARCHIVE_CHANNEL_TOKEN" \\\n  "$BASE/messages?conversation_id=<CONVERSATION_ID>&limit=50"',
    "# has_more 为 true 时，用上一页返回的 next_before_id 和 next_before_time 填写游标",
    'curl -sSG -H "X-Channel-Token: $WECHAT_ARCHIVE_CHANNEL_TOKEN" "$BASE/messages" \\\n  --data-urlencode "conversation_id=<CONVERSATION_ID>" --data-urlencode "limit=50" \\\n  --data-urlencode "before_id=<NEXT_BEFORE_ID>" --data-urlencode "before_time=<NEXT_BEFORE_TIME>"',
  ].join("\n");

  return {
    powershell,
    curl,
    responseNote: dedicated
      ? "独立端口返回对象：会话列表位于 sources 属性中。"
      : "主端口返回会话数组：会话列表直接是 sources 响应的数组。",
    paginationNote:
      "分页使用 (create_time, id) 复合游标；before_time 必须做 URL 编码，保留 +08:00 等时区偏移。",
  };
}

export function buildPostgresExample(dbAccess: ChannelDbAccess | null): string {
  const schema = dbAccess?.schema_name || "channel_<id>";
  const role = dbAccess?.role || "<readonly-role>";
  return [
    'psql "$env:ARCHIVE_READONLY_DATABASE_URL" -c "',
    "  SELECT create_time, sender_display_name, content_text",
    `  FROM ${schema}.v_messages`,
    '  ORDER BY create_time DESC LIMIT 50"',
    "",
    `# 只读角色：${role}`,
    `# 视图：${schema}.${dbAccess?.views?.join(` / ${schema}.`) || "v_messages"}`,
    "# 连接串、主机和数据库由管理员提供；密码使用环境变量，不写入面板或脚本。",
  ].join("\n");
}

export function accessNeedsAttention(channel: Channel): boolean {
  const access = channel.api_access;
  if (!access) return false;
  if (
    access.restart_required ||
    access.restart_hint ||
    access.dedicated_state === "conflict" ||
    access.dedicated_state === "listener_disabled"
  ) {
    return true;
  }
  return !access.share_main_port && !access.dedicated_enabled;
}
