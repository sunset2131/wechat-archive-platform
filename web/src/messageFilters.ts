import type { MessageFilterParams } from "./types";
import { formatAbsolute, localDateTimeToZonedIso, safeTimeZone } from "./time";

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
    sender_username: "",
    base_type: "",
    start_time: "",
    end_time: "",
  };
}

export function cloneFilterDraft(draft: MessageFilterDraft): MessageFilterDraft {
  return {
    q: draft.q,
    sender_username: draft.sender_username,
    base_type: draft.base_type,
    start_time: draft.start_time,
    end_time: draft.end_time,
  };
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
      draft.sender_username.trim() ||
      draft.base_type.trim() ||
      draft.start_time.trim() ||
      draft.end_time.trim(),
  );
}

export function countActiveMessageFilters(filters: MessageFilterParams): number {
  let count = 0;
  if (filters.q !== undefined) count += 1;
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
