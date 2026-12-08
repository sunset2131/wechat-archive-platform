import type { SemanticTone } from "./api";
import type { Channel, ChannelApiAccess, ChannelDbAccess } from "./types";

export const TOKEN_PLACEHOLDER = "<YOUR_CHANNEL_TOKEN>";
export const READER_TOKEN_PLACEHOLDER = "<YOUR_READER_TOKEN>";
export const DEDICATED_PORT_PATH = "/v1";
export const READER_API_PATH = "/api/v1/reader";

export interface MessageQueryParamDoc {
  name: string;
  type: string;
  description: string;
}

export const MESSAGE_QUERY_PARAMS: readonly MessageQueryParamDoc[] = [
  {
    name: "q",
    type: "string (≤200)",
    description: "正文关键词，按字面包含匹配且英文忽略大小写；% 与 _ 按普通字符处理。",
  },
  {
    name: "content_regex",
    type: "string (≤512)",
    description:
      "PostgreSQL 正则表达式（~*，大小写不敏感），仅匹配 content_text，拒绝 NUL 字符；与已启用通道规则及其他参数按 AND 取交集，不能扩大通道可见范围；URL 传参时请做 URL 编码。非法语法返回 422，匹配超时（2000ms）返回 504。",
  },
  {
    name: "sender_username",
    type: "string (≤255)",
    description: "发送者精确账号字段（如 wxid_xxx），请勿填写昵称或备注名。",
  },
  {
    name: "base_type",
    type: "integer",
    description: "消息基础类型码，例如 1 文本、3 图片、34 语音（以服务器实际返回为准）。",
  },
  {
    name: "start_time",
    type: "ISO 8601（含时区）",
    description: "起始时间（包含，>=），如 2026-12-01T00:00:00+08:00；与 end_time 同传时必须早于结束时间。",
  },
  {
    name: "end_time",
    type: "ISO 8601（含时区）",
    description: "结束时间（不含，<），必须带时区偏移；URL 传参时请编码 +08:00，避免 + 被解析为空格。",
  },
  {
    name: "limit",
    type: "integer (1–200)",
    description: "每页返回条数，推荐区间 1–200，默认 50。",
  },
  {
    name: "before_id / before_time",
    type: "复合游标",
    description: "向更早消息翻页时成对传入上一页返回的 next_before_id 与 next_before_time；修改或重设筛选条件时请去掉游标从第一页重新查询。",
  },
] as const;

export const MESSAGE_FILTER_RULES_SUMMARY =
  "所有筛选条件按 AND 组合；若通道已启用消息可见性规则，请求级 content_regex 仅在其允许范围内进一步取交集（非法正则返回 422，查询超时 2000ms 返回 504）。当 has_more 为 true 时，下一页请原样保留全部已有筛选参数，并成对传入 next_before_id 与经 URL 编码的 next_before_time。";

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
  filteredPowershell: string;
  filteredCurl: string;
  responseNote: string;
  paginationNote: string;
}

export interface ReaderApiExamples {
  apiBase: string;
  powershell: string;
  curl: string;
  paginationNote: string;
}

const DEFAULT_READER_ORIGIN = "http://127.0.0.1:8787";
const POWERSHELL_CURSOR_LINES = [
  "$cursor = $page.next_before_time",
  "if ($cursor -is [datetime] -or $cursor -is [datetimeoffset]) {",
  '  $cursor = ([datetimeoffset]$cursor).ToString("o", [Globalization.CultureInfo]::InvariantCulture)',
  "}",
  "$cursorTime = [uri]::EscapeDataString($cursor)",
];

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
    ...POWERSHELL_CURSOR_LINES.map((line) => `    ${line}`),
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

  const filteredPowershell = [
    `$base = ${powershellBase}`,
    `# 首次调用前设置 $env:WECHAT_ARCHIVE_CHANNEL_TOKEN = '${TOKEN_PLACEHOLDER}'`,
    '$headers = @{ "X-Channel-Token" = $env:WECHAT_ARCHIVE_CHANNEL_TOKEN }',
    `${sourceVariable} = Invoke-RestMethod "$base/sources" -Headers $headers`,
    `if (${sourceList}) {`,
    `  $conversationId = ${sourceList}[0].conversation_id`,
    "  # 多条件按 AND 组合（与已启用通道规则取交集）；EscapeDataString 会对中文、正则元字符、%/_ 与 +08:00 做 URL 编码",
    "  $filters = [ordered]@{",
    '    conversation_id = "$conversationId"',
    '    q               = "对账_100%"',
    '    content_regex   = "(告警|对账).*[0-9]+"',
    '    sender_username = "wxid_example"',
    '    base_type       = "1"',
    '    start_time      = "2026-12-01T00:00:00+08:00"',
    '    end_time        = "2026-12-07T00:00:00+08:00"',
    '    limit           = "50"',
    "  }",
    '  $query = ($filters.GetEnumerator() | ForEach-Object { "$($_.Key)=$([uri]::EscapeDataString($_.Value))" }) -join "&"',
    '  $page = Invoke-RestMethod "$base/messages?$query" -Headers $headers',
    "  $page.messages",
    "  if ($page.has_more) {",
    "    # 翻更早一页时原样保留全部筛选参数，并成对追加 before_id / before_time；修改筛选需去掉游标重查第 1 页",
    ...POWERSHELL_CURSOR_LINES.map((line) => `    ${line}`),
    '    Invoke-RestMethod "$base/messages?$query&before_id=$($page.next_before_id)&before_time=$cursorTime" -Headers $headers',
    "  }",
    "} else { Write-Output '此通道没有可读取的会话' }",
  ].join("\n");

  const filteredCurl = [
    `# 首次调用前设置 export WECHAT_ARCHIVE_CHANNEL_TOKEN='${TOKEN_PLACEHOLDER}'`,
    `BASE=${curlBase}`,
    "# --data-urlencode 会自动编码中文、正则元字符、%/_ 与 +08:00；多条件与已启用通道规则按 AND 取交集，sender_username 须填精确账号",
    'curl -sSG -H "X-Channel-Token: $WECHAT_ARCHIVE_CHANNEL_TOKEN" "$BASE/messages" \\',
    '  --data-urlencode "conversation_id=<CONVERSATION_ID>" \\',
    '  --data-urlencode "q=对账_100%" \\',
    '  --data-urlencode "content_regex=(告警|对账).*[0-9]+" \\',
    '  --data-urlencode "sender_username=wxid_example" \\',
    '  --data-urlencode "base_type=1" \\',
    '  --data-urlencode "start_time=2026-12-01T00:00:00+08:00" \\',
    '  --data-urlencode "end_time=2026-12-07T00:00:00+08:00" \\',
    '  --data-urlencode "limit=50"',
    "# has_more 为 true 时，下一页原样保留全部已有筛选条件，并成对追加 before_id / before_time（重设筛选请去掉游标）",
    'curl -sSG -H "X-Channel-Token: $WECHAT_ARCHIVE_CHANNEL_TOKEN" "$BASE/messages" \\',
    '  --data-urlencode "conversation_id=<CONVERSATION_ID>" \\',
    '  --data-urlencode "q=对账_100%" \\',
    '  --data-urlencode "content_regex=(告警|对账).*[0-9]+" \\',
    '  --data-urlencode "sender_username=wxid_example" \\',
    '  --data-urlencode "base_type=1" \\',
    '  --data-urlencode "start_time=2026-12-01T00:00:00+08:00" \\',
    '  --data-urlencode "end_time=2026-12-07T00:00:00+08:00" \\',
    '  --data-urlencode "limit=50" \\',
    '  --data-urlencode "before_id=<NEXT_BEFORE_ID>" \\',
    '  --data-urlencode "before_time=<NEXT_BEFORE_TIME>"',
  ].join("\n");

  return {
    powershell,
    curl,
    filteredPowershell,
    filteredCurl,
    responseNote: dedicated
      ? "独立端口返回对象：会话列表位于 sources 属性中。"
      : "主端口返回会话数组：会话列表直接是 sources 响应的数组。",
    paginationNote:
      "分页使用 (create_time, id) 复合游标向更早消息翻页（limit 推荐 1–200，默认 50）；before_time 与起止时间必须做 URL 编码以保留 +08:00，翻页时原样保留已有筛选参数，修改筛选条件请从第一页重新查询。",
  };
}

/**
 * Build copyable Reader API examples authenticated by a global management Bearer token.
 * Reader endpoints never embed real tokens and do not return media download URLs.
 */
export function buildReaderApiExamples(origin: string): ReaderApiExamples {
  const baseOrigin = trimBase(origin.trim() || DEFAULT_READER_ORIGIN);
  const apiBase = `${baseOrigin}${READER_API_PATH}`;
  const powershellBase = `'${apiBase.replaceAll("'", "''")}'`;
  const curlBase = `'${apiBase.replaceAll("'", `'"'"'`)}'`;

  const powershell = [
    `$base = ${powershellBase}`,
    `# 首次调用前设置 $env:WECHAT_ARCHIVE_READER_TOKEN = '${READER_TOKEN_PLACEHOLDER}'`,
    '$headers = @{ Authorization = "Bearer $($env:WECHAT_ARCHIVE_READER_TOKEN)" }',
    '$channels = Invoke-RestMethod "$base/channels" -Headers $headers',
    "if ($channels) {",
    "  $channelId = $channels[0].id",
    '  $sources = Invoke-RestMethod "$base/sources?channel_id=$channelId" -Headers $headers',
    "  if ($sources) {",
    "    $conversationId = $sources[0].conversation_id",
    "    # Reader /messages 额外需要 channel_id；EscapeDataString 会编码中文、正则元字符与 +08:00（与通道规则取交集）",
    "    $filters = [ordered]@{",
    '      channel_id      = "$channelId"',
    '      conversation_id = "$conversationId"',
    '      q               = "对账_100%"',
    '      content_regex   = "(告警|对账).*[0-9]+"',
    '      sender_username = "wxid_example"',
    '      base_type       = "1"',
    '      start_time      = "2026-12-01T00:00:00+08:00"',
    '      end_time        = "2026-12-07T00:00:00+08:00"',
    '      limit           = "50"',
    "    }",
    '    $query = ($filters.GetEnumerator() | ForEach-Object { "$($_.Key)=$([uri]::EscapeDataString($_.Value))" }) -join "&"',
    '    $page = Invoke-RestMethod "$base/messages?$query" -Headers $headers',
    "    $page.messages",
    "    if ($page.has_more) {",
    "      # 翻更早一页时保留全部筛选参数，并成对追加 before_id / before_time；修改筛选请去掉游标重查第 1 页",
    ...POWERSHELL_CURSOR_LINES.map((line) => `      ${line}`),
    '      Invoke-RestMethod "$base/messages?$query&before_id=$($page.next_before_id)&before_time=$cursorTime" -Headers $headers',
    "    }",
    "  } else { Write-Output '此通道没有已归档白名单会话' }",
    "} else { Write-Output '当前令牌没有可访问的通道' }",
  ].join("\n");

  const curl = [
    `# 首次调用前设置 export WECHAT_ARCHIVE_READER_TOKEN='${READER_TOKEN_PLACEHOLDER}'`,
    `BASE=${curlBase}`,
    "# 1) 读取授权通道列表",
    'curl -sS -H "Authorization: Bearer $WECHAT_ARCHIVE_READER_TOKEN" "$BASE/channels"',
    "# 2) 读取指定通道的白名单会话列表（用上一步返回的 id 替换 <CHANNEL_ID>）",
    'curl -sSG -H "Authorization: Bearer $WECHAT_ARCHIVE_READER_TOKEN" "$BASE/sources" \\',
    '  --data-urlencode "channel_id=<CHANNEL_ID>"',
    "# 3) 按条件筛选消息（Reader 额外需要 channel_id；--data-urlencode 自动编码中文、正则元字符、%/_ 与 +08:00）",
    'curl -sSG -H "Authorization: Bearer $WECHAT_ARCHIVE_READER_TOKEN" "$BASE/messages" \\',
    '  --data-urlencode "channel_id=<CHANNEL_ID>" \\',
    '  --data-urlencode "conversation_id=<CONVERSATION_ID>" \\',
    '  --data-urlencode "q=对账_100%" \\',
    '  --data-urlencode "content_regex=(告警|对账).*[0-9]+" \\',
    '  --data-urlencode "sender_username=wxid_example" \\',
    '  --data-urlencode "base_type=1" \\',
    '  --data-urlencode "start_time=2026-12-01T00:00:00+08:00" \\',
    '  --data-urlencode "end_time=2026-12-07T00:00:00+08:00" \\',
    '  --data-urlencode "limit=50"',
    "# 4) has_more 为 true 时，下一页原样保留全部筛选条件并成对传入 before_id / before_time",
    'curl -sSG -H "Authorization: Bearer $WECHAT_ARCHIVE_READER_TOKEN" "$BASE/messages" \\',
    '  --data-urlencode "channel_id=<CHANNEL_ID>" \\',
    '  --data-urlencode "conversation_id=<CONVERSATION_ID>" \\',
    '  --data-urlencode "q=对账_100%" \\',
    '  --data-urlencode "content_regex=(告警|对账).*[0-9]+" \\',
    '  --data-urlencode "sender_username=wxid_example" \\',
    '  --data-urlencode "base_type=1" \\',
    '  --data-urlencode "start_time=2026-12-01T00:00:00+08:00" \\',
    '  --data-urlencode "end_time=2026-12-07T00:00:00+08:00" \\',
    '  --data-urlencode "limit=50" \\',
    '  --data-urlencode "before_id=<NEXT_BEFORE_ID>" \\',
    '  --data-urlencode "before_time=<NEXT_BEFORE_TIME>"',
  ].join("\n");

  return {
    apiBase,
    powershell,
    curl,
    paginationNote:
      "Reader API 仅只读访问已归档白名单会话，且不返回媒体下载 URL；分页向更早消息推进（limit 推荐 1–200，默认 50），修改筛选条件时需去掉游标从第一页重新查询。",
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
    "# 若通道启用了消息可见性规则，视图已自动应用该规则；直连执行正则查询时建议按需设置 statement_timeout（例如 2000ms）。",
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
