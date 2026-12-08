import { extractApiErrorMessage } from "./api";
import type { Channel, ChannelSourceItem, Message, MessageFilterParams } from "./types";
import { formatAbsolute, localDateTimeToZonedIso, safeTimeZone } from "./time";

export const CONTENT_REGEX_MAX_LENGTH = 512;

export interface MessageBaseTypeOption {
  value: string;
  label: string;
}

export const MESSAGE_BASE_TYPE_OPTIONS: readonly MessageBaseTypeOption[] = [
  { value: "", label: "全部消息类型" },
  { value: "1", label: "文本 (1)" },
  { value: "3", label: "图片 (3)" },
  { value: "34", label: "语音 (34)" },
  { value: "43", label: "视频 (43)" },
  { value: "47", label: "表情 (47)" },
  { value: "49", label: "链接与文件类 (49)" },
  { value: "10000", label: "系统 (10000)" },
] as const;

export const CUSTOM_BASE_TYPE_SENTINEL = "__custom__";

export interface MessageFilterDraft {
  q: string;
  content_regex: string;
  sender_username: string;
  base_type: string;
  start_time: string;
  end_time: string;
}

export interface SenderSuggestion {
  username: string;
  displayName: string;
}

export type NormalizeMessageFiltersResult =
  | { ok: true; filters: MessageFilterParams }
  | { ok: false; error: string; field: keyof MessageFilterDraft };

const NON_NEGATIVE_INT_RE = /^\d+$/;

export function createEmptyFilterDraft(): MessageFilterDraft {
  return {
    q: "",
    content_regex: "",
    sender_username: "",
    base_type: "",
    start_time: "",
    end_time: "",
  };
}

export function cloneFilterDraft(draft: MessageFilterDraft): MessageFilterDraft {
  return {
    q: draft.q,
    content_regex: draft.content_regex ?? "",
    sender_username: draft.sender_username,
    base_type: draft.base_type,
    start_time: draft.start_time,
    end_time: draft.end_time,
  };
}

export function countCodePoints(value: string): number {
  return Array.from(value).length;
}

export function hasNulCharacter(value: string): boolean {
  return value.includes("\u0000");
}

export type ValidateFilterContentRegexResult =
  | { ok: true; value: string | undefined }
  | { ok: false; error: string };

/**
 * Validates ad-hoc content_regex client bounds only (NUL and max length).
 * Syntax validation is intentionally delegated to PostgreSQL (~*) on the backend
 * so valid PostgreSQL regex constructs (e.g. POSIX classes, \m/\M) are never rejected.
 */
export function validateFilterContentRegex(pattern: string): ValidateFilterContentRegexResult {
  if (hasNulCharacter(pattern)) {
    return { ok: false, error: "正则表达式包含无效空字符（NUL）" };
  }
  const length = countCodePoints(pattern);
  if (length > CONTENT_REGEX_MAX_LENGTH) {
    return {
      ok: false,
      error: `正则表达式最长支持 ${CONTENT_REGEX_MAX_LENGTH} 个字符（当前 ${length} 个）`,
    };
  }
  if (!pattern.trim()) {
    return { ok: true, value: undefined };
  }
  return { ok: true, value: pattern };
}

export type ValidateChannelContentRegexResult =
  | { ok: true; value: string | null }
  | { ok: false; error: string };

/**
 * Validates channel visibility rule bounds only (NUL, max length, non-empty when enabled).
 * PostgreSQL (~*) syntax verification is performed by the backend on save.
 */
export function validateChannelContentRegex(options: {
  enabled: boolean;
  pattern: string;
}): ValidateChannelContentRegexResult {
  const { enabled, pattern } = options;
  if (hasNulCharacter(pattern)) {
    return { ok: false, error: "正则表达式包含无效空字符（NUL）" };
  }
  const length = countCodePoints(pattern);
  if (length > CONTENT_REGEX_MAX_LENGTH) {
    return {
      ok: false,
      error: `正则表达式最长支持 ${CONTENT_REGEX_MAX_LENGTH} 个字符（当前 ${length} 个）`,
    };
  }
  if (!pattern.trim()) {
    if (enabled) {
      return { ok: false, error: "开启消息可见性规则时，正则表达式不能为空" };
    }
    return { ok: true, value: null };
  }
  return { ok: true, value: pattern };
}

export function serializeChannelVisibilityRule(
  channel:
    | {
        content_regex_enabled?: boolean | null;
        content_regex?: string | null;
        visibility_version?: number | null;
      }
    | null
    | undefined,
): string {
  return JSON.stringify({
    content_regex_enabled: Boolean(channel?.content_regex_enabled),
    content_regex: typeof channel?.content_regex === "string" ? channel.content_regex : null,
    visibility_version:
      typeof channel?.visibility_version === "number" && Number.isFinite(channel.visibility_version)
        ? channel.visibility_version
        : null,
  });
}

export function getActiveChannelContentRegex(
  channel: Pick<Channel, "content_regex_enabled" | "content_regex"> | null | undefined,
): string | null {
  if (!channel?.content_regex_enabled) return null;
  if (typeof channel.content_regex !== "string" || !channel.content_regex.trim()) return null;
  return channel.content_regex;
}

export function hasSavedInactiveChannelContentRegex(
  channel: Pick<Channel, "content_regex_enabled" | "content_regex"> | null | undefined,
): boolean {
  if (channel?.content_regex_enabled) return false;
  return typeof channel?.content_regex === "string" && channel.content_regex.trim().length > 0;
}

export function formatMessageQueryError(
  error: unknown,
  action: "load" | "older" = "load",
): string {
  const { status, rawMessage, hasSpecificMessage } = extractApiErrorMessage(error);
  if (status === 422) {
    return hasSpecificMessage
      ? `筛选参数或正则校验未通过（422）：${rawMessage}`
      : "筛选参数或正则表达式语法无效（422），请检查 PostgreSQL 正则语法与筛选条件后重试。";
  }
  if (status === 504) {
    return hasSpecificMessage
      ? `正则筛选查询超时（504）：${rawMessage}`
      : "正则筛选查询超时（504），请简化正则表达式或缩小筛选范围后重试。";
  }
  if (rawMessage === "UNAUTHORIZED" || status === 401) {
    return "管理员登录已过期，请重新登录后重试。";
  }
  if (rawMessage) return rawMessage;
  return action === "older" ? "加载更早消息失败，请稍后重试。" : "加载归档消息失败，请稍后重试。";
}

export function formatChannelSaveError(error: unknown): {
  message: string;
  isRegexRelated: boolean;
} {
  const { status, rawMessage, hasSpecificMessage } = extractApiErrorMessage(error);
  const regexHintRe = /(content_regex|正则|regex|表达式|可见性规则|invalid regular expression)/i;
  if (status === 422) {
    return {
      message: hasSpecificMessage
        ? `配置校验未通过（422）：${rawMessage}`
        : "通道配置或正则表达式语法校验未通过（422），请检查规则内容后重试。",
      isRegexRelated: !hasSpecificMessage || regexHintRe.test(rawMessage),
    };
  }
  if (status === 504) {
    return {
      message: hasSpecificMessage
        ? `正则校验超时（504）：${rawMessage}`
        : "PostgreSQL 正则语法校验超时（504），请简化表达式后重试。",
      isRegexRelated: true,
    };
  }
  if (rawMessage === "UNAUTHORIZED" || status === 401) {
    return { message: "管理员登录已过期，请重新登录后保存。", isRegexRelated: false };
  }
  return {
    message: rawMessage || "保存通道配置失败，请稍后重试。",
    isRegexRelated: false,
  };
}

export function updateDraftSenderUsername(
  draft: MessageFilterDraft,
  senderUsername: string,
): MessageFilterDraft {
  return {
    ...draft,
    sender_username: senderUsername,
  };
}

export function mergeSenderSuggestions(
  existing: readonly SenderSuggestion[],
  incomingMessages: readonly Pick<Message, "sender_username" | "sender_display_name">[],
): SenderSuggestion[] {
  const byUsername = new Map<string, string>();
  for (const item of existing) {
    const username = (item.username || "").trim();
    if (!username) continue;
    const displayName = (item.displayName || "").trim();
    const prev = byUsername.get(username);
    if (prev === undefined || (displayName && (!prev || (prev === username && displayName !== username)))) {
      byUsername.set(username, displayName);
    }
  }
  for (const msg of incomingMessages) {
    const username = (msg.sender_username || "").trim();
    if (!username) continue;
    const displayName = (msg.sender_display_name || "").trim();
    const prev = byUsername.get(username);
    if (prev === undefined || (displayName && (!prev || (prev === username && displayName !== username)))) {
      byUsername.set(username, displayName);
    }
  }
  return Array.from(byUsername.entries())
    .map(([username, displayName]) => ({ username, displayName }))
    .sort((a, b) => {
      const nameOrder = (a.displayName || a.username).localeCompare(
        b.displayName || b.username,
        "zh-CN",
      );
      return nameOrder !== 0 ? nameOrder : a.username.localeCompare(b.username);
    });
}

export function accumulateScopedSenderSuggestions(options: {
  currentScopeKey: string;
  requestScopeKey: string;
  existing: readonly SenderSuggestion[];
  incomingMessages: readonly Pick<Message, "sender_username" | "sender_display_name">[];
  stale?: boolean;
}): SenderSuggestion[] {
  if (
    options.stale ||
    !options.requestScopeKey ||
    options.requestScopeKey !== options.currentScopeKey
  ) {
    return [...options.existing];
  }
  if (!options.incomingMessages.length) {
    return [...options.existing];
  }
  return mergeSenderSuggestions(options.existing, options.incomingMessages);
}

export function findSenderSuggestionIndex(
  suggestions: readonly SenderSuggestion[],
  username: string,
): number {
  const trimmed = username.trim();
  if (!trimmed) return -1;
  return suggestions.findIndex((item) => item.username === trimmed);
}

export function nextSenderSuggestionIndex(
  currentIndex: number,
  total: number,
  key: string,
): number | null {
  if (total <= 0) return null;
  if (key === "ArrowDown") {
    return currentIndex < 0 ? 0 : (currentIndex + 1) % total;
  }
  if (key === "ArrowUp") {
    return currentIndex < 0 ? total - 1 : (currentIndex - 1 + total) % total;
  }
  if (key === "Home") return 0;
  if (key === "End") return total - 1;
  return null;
}

export function isImeComposingKeyEvent(
  event: Pick<KeyboardEvent, "isComposing" | "key"> & { keyCode?: number },
  composing = false,
): boolean {
  return Boolean(composing || event.isComposing || event.key === "Process" || event.keyCode === 229);
}

export type SenderMenuKeySource = "input" | "trigger" | "listbox";

export type SenderMenuKeyAction =
  | { type: "noop" }
  | { type: "open"; opener: "input" | "trigger"; focusListbox: boolean; initialIndex?: number }
  | { type: "move"; key: string }
  | { type: "select"; index: number }
  | { type: "close"; restoreFocus: boolean; focusTarget?: "input" | "trigger"; stopPropagation?: boolean; defer?: boolean };

export function resolveSenderMenuKeyAction(options: {
  source: SenderMenuKeySource;
  event: Pick<KeyboardEvent, "key" | "altKey" | "isComposing"> & { keyCode?: number };
  composing?: boolean;
  disabled?: boolean;
  open: boolean;
  total: number;
  activeIndex: number;
  matchedIndex: number;
}): SenderMenuKeyAction {
  const { source, event, composing = false, disabled = false, open, total, activeIndex, matchedIndex } = options;
  if (disabled || total <= 0 || isImeComposingKeyEvent(event, composing)) return { type: "noop" };

  const arrowUpStart = matchedIndex >= 0 ? matchedIndex : total - 1;
  const hasActive = activeIndex >= 0 && activeIndex < total;

  if (source === "input") {
    if ((event.altKey && event.key === "ArrowDown") || event.key === "F4") {
      return { type: "open", opener: "input", focusListbox: false };
    }
    if (event.altKey && event.key === "ArrowUp" && open) {
      return { type: "close", restoreFocus: true, focusTarget: "input" };
    }
    if (event.key === "ArrowDown") {
      return open ? { type: "move", key: "ArrowDown" } : { type: "open", opener: "input", focusListbox: false };
    }
    if (event.key === "ArrowUp") {
      return open
        ? { type: "move", key: "ArrowUp" }
        : { type: "open", opener: "input", focusListbox: false, initialIndex: arrowUpStart };
    }
    if (event.key === "Enter" && open && hasActive) return { type: "select", index: activeIndex };
    if (event.key === "Escape" && open) {
      return { type: "close", restoreFocus: true, focusTarget: "input", stopPropagation: true };
    }
    if (event.key === "Tab" && open) return { type: "close", restoreFocus: false };
    return { type: "noop" };
  }

  if (source === "trigger") {
    if (event.key === "ArrowDown") return { type: "open", opener: "trigger", focusListbox: true };
    if (event.key === "ArrowUp") {
      return { type: "open", opener: "trigger", focusListbox: true, initialIndex: arrowUpStart };
    }
    if (event.key === "Escape" && open) {
      return { type: "close", restoreFocus: true, focusTarget: "trigger", stopPropagation: true };
    }
    return { type: "noop" };
  }

  if (!open) return { type: "noop" };
  if (event.key === "ArrowDown" || event.key === "ArrowUp" || event.key === "Home" || event.key === "End") {
    return { type: "move", key: event.key };
  }
  if ((event.key === "Enter" || event.key === " ") && hasActive) return { type: "select", index: activeIndex };
  if (event.key === "Escape") return { type: "close", restoreFocus: true, stopPropagation: true };
  if (event.key === "Tab") return { type: "close", restoreFocus: false, defer: true };
  return { type: "noop" };
}

export type ChannelSourceKindFilter = "all" | "group" | "private";
export type ChannelSourceSortMode = "count" | "name";

export function filterChannelSources<
  T extends Pick<ChannelSourceItem, "display_name" | "username" | "is_group" | "archived_count">,
>(
  sources: readonly T[],
  options: {
    query?: string;
    kind?: ChannelSourceKindFilter;
    sort?: ChannelSourceSortMode;
  } = {},
): T[] {
  const q = (options.query || "").trim().toLowerCase();
  const kind = options.kind ?? "all";
  const sort = options.sort ?? "count";
  const list = sources.filter((item) => {
    if (kind === "group" && !item.is_group) return false;
    if (kind === "private" && item.is_group) return false;
    if (q && !`${item.display_name || ""} ${item.username || ""}`.toLowerCase().includes(q)) {
      return false;
    }
    return true;
  });
  return [...list].sort((a, b) => {
    if (sort === "count") {
      const diff = (b.archived_count || 0) - (a.archived_count || 0);
      if (diff !== 0) return diff;
    }
    return (a.display_name || a.username).localeCompare(b.display_name || b.username, "zh-CN");
  });
}

export function isPresetBaseType(value: string): boolean {
  return MESSAGE_BASE_TYPE_OPTIONS.some((item) => item.value === value);
}

export function baseTypeLabel(baseType: number): string {
  const match = MESSAGE_BASE_TYPE_OPTIONS.find((item) => item.value === String(baseType));
  return match ? match.label : `类型码 ${baseType}`;
}

export function hasDraftFilterValues(draft: MessageFilterDraft): boolean {
  return Boolean(
    draft.q.trim() ||
      draft.content_regex.trim() ||
      draft.sender_username.trim() ||
      draft.base_type.trim() ||
      draft.start_time.trim() ||
      draft.end_time.trim(),
  );
}

export function countActiveMessageFilters(filters: MessageFilterParams): number {
  let count = 0;
  if (filters.q !== undefined) count += 1;
  if (filters.content_regex !== undefined) count += 1;
  if (filters.sender_username !== undefined) count += 1;
  if (filters.base_type !== undefined) count += 1;
  if (filters.start_time !== undefined) count += 1;
  if (filters.end_time !== undefined) count += 1;
  return count;
}

export function hasActiveMessageFilters(filters: MessageFilterParams): boolean {
  return countActiveMessageFilters(filters) > 0;
}

export function normalizeMessageFilters(
  draft: MessageFilterDraft,
  timeZone?: string | null,
): NormalizeMessageFiltersResult {
  const filters: MessageFilterParams = {};
  const zone = safeTimeZone(timeZone);

  const q = draft.q.trim();
  if (q) {
    filters.q = q;
  }

  const regexValidation = validateFilterContentRegex(draft.content_regex ?? "");
  if (!regexValidation.ok) {
    return { ok: false, field: "content_regex", error: regexValidation.error };
  }
  if (regexValidation.value !== undefined) {
    filters.content_regex = regexValidation.value;
  }

  const sender = draft.sender_username.trim();
  if (sender) {
    filters.sender_username = sender;
  }

  const rawType = draft.base_type.trim();
  if (rawType) {
    if (!NON_NEGATIVE_INT_RE.test(rawType)) {
      return { ok: false, field: "base_type", error: "消息类型码必须为非负整数" };
    }
    const parsedType = Number(rawType);
    if (!Number.isSafeInteger(parsedType) || parsedType < 0 || parsedType > 2_147_483_647) {
      return { ok: false, field: "base_type", error: "消息类型码超出有效整数范围" };
    }
    filters.base_type = parsedType;
  }

  const rawStart = draft.start_time.trim();
  if (rawStart) {
    const resolved = localDateTimeToZonedIso(rawStart, zone);
    if (!resolved.ok) {
      return { ok: false, field: "start_time", error: `开始时间无效：${resolved.error}` };
    }
    filters.start_time = resolved.iso;
  }

  const rawEnd = draft.end_time.trim();
  if (rawEnd) {
    const resolved = localDateTimeToZonedIso(rawEnd, zone);
    if (!resolved.ok) {
      return { ok: false, field: "end_time", error: `结束时间无效：${resolved.error}` };
    }
    filters.end_time = resolved.iso;
  }

  if (filters.start_time && filters.end_time) {
    const startMs = Date.parse(filters.start_time);
    const endMs = Date.parse(filters.end_time);
    if (!Number.isNaN(startMs) && !Number.isNaN(endMs) && startMs >= endMs) {
      return {
        ok: false,
        field: "end_time",
        error: "结束时间必须晚于开始时间（开始时间含边界，结束时间不含边界）",
      };
    }
  }

  return { ok: true, filters };
}

export function buildMessagesQueryParams(options: {
  conversationId: number;
  limit: number;
  beforeId?: number | null;
  beforeTime?: string | null;
  filters?: MessageFilterParams;
}): URLSearchParams {
  const params = new URLSearchParams({
    conversation_id: String(options.conversationId),
    limit: String(options.limit),
  });
  if (
    options.beforeId !== null &&
    options.beforeId !== undefined &&
    options.beforeTime !== null &&
    options.beforeTime !== undefined
  ) {
    params.set("before_id", String(options.beforeId));
    params.set("before_time", options.beforeTime);
  }
  const filters = options.filters;
  if (filters) {
    if (filters.q !== undefined && filters.q !== "") {
      params.set("q", filters.q);
    }
    if (filters.content_regex !== undefined && filters.content_regex !== "") {
      params.set("content_regex", filters.content_regex);
    }
    if (filters.sender_username !== undefined && filters.sender_username !== "") {
      params.set("sender_username", filters.sender_username);
    }
    if (filters.base_type !== undefined) {
      params.set("base_type", String(filters.base_type));
    }
    if (filters.start_time !== undefined && filters.start_time !== "") {
      params.set("start_time", filters.start_time);
    }
    if (filters.end_time !== undefined && filters.end_time !== "") {
      params.set("end_time", filters.end_time);
    }
  }
  return params;
}

export function serializeMessageFilters(filters: MessageFilterParams): string {
  return JSON.stringify({
    q: filters.q ?? null,
    content_regex: filters.content_regex ?? null,
    sender_username: filters.sender_username ?? null,
    base_type: filters.base_type ?? null,
    start_time: filters.start_time ?? null,
    end_time: filters.end_time ?? null,
  });
}

export interface ActiveFilterBadge {
  key: keyof MessageFilterParams;
  label: string;
  value: string;
}

export function describeMessageFilters(
  filters: MessageFilterParams,
  timeZone?: string | null,
): ActiveFilterBadge[] {
  const badges: ActiveFilterBadge[] = [];
  if (filters.q !== undefined) {
    badges.push({ key: "q", label: "正文包含", value: filters.q });
  }
  if (filters.content_regex !== undefined) {
    badges.push({ key: "content_regex", label: "正则匹配", value: filters.content_regex });
  }
  if (filters.sender_username !== undefined) {
    badges.push({ key: "sender_username", label: "发送者", value: filters.sender_username });
  }
  if (filters.base_type !== undefined) {
    badges.push({ key: "base_type", label: "类型", value: baseTypeLabel(filters.base_type) });
  }
  if (filters.start_time !== undefined) {
    badges.push({
      key: "start_time",
      label: "开始(含)",
      value: formatAbsolute(filters.start_time, { timeZone }),
    });
  }
  if (filters.end_time !== undefined) {
    badges.push({
      key: "end_time",
      label: "结束(不含)",
      value: formatAbsolute(filters.end_time, { timeZone }),
    });
  }
  return badges;
}
