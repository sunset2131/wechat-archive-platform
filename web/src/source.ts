import type { Account, AccountSourceType, Channel } from "./types";

/**
 * The archive source contract is intentionally forgiving: legacy backends do
 * not send `source_type`, and a future source must degrade to the WeChat UI
 * rather than break account/channel rendering.
 */
export const ACCOUNT_SOURCE_ORDER = ["wechat", "mobile_office"] as const;
export const DEFAULT_ACCOUNT_SOURCE: AccountSourceType = "wechat";

export interface AccountSourceMeta {
  id: AccountSourceType;
  /** Short, user-facing source name, e.g. 微信. */
  label: string;
  /** Compact badge label used in dense channel lists, e.g. 微信 / 中移. */
  badgeLabel: string;
  /** Account label used inside form copy, e.g. 微信账号. */
  accountLabel: string;
  /** One-line explanation of where metadata comes from. */
  description: string;
  /** Source-aware label for POST /accounts/{id}/sync-metadata. */
  syncActionLabel: string;
  syncSuccessTitle: string;
  syncFailureTitle: string;
  /** Mobile Office archives text only; image backfill and warm-up do not apply. */
  supportsMediaTools: boolean;
}

const SOURCE_META: Record<AccountSourceType, AccountSourceMeta> = {
  wechat: {
    id: "wechat",
    label: "微信",
    badgeLabel: "微信",
    accountLabel: "微信账号",
    description: "本机微信客户端账号，来源由所选账号决定",
    syncActionLabel: "同步联系人",
    syncSuccessTitle: "联系人与会话同步完成",
    syncFailureTitle: "同步联系人失败",
    supportsMediaTools: true,
  },
  mobile_office: {
    id: "mobile_office",
    label: "移动办公",
    badgeLabel: "中移",
    accountLabel: "移动办公账号",
    description: "本机移动办公客户端账号，来源由所选账号决定",
    syncActionLabel: "同步群聊",
    syncSuccessTitle: "群聊同步完成",
    syncFailureTitle: "同步群聊失败",
    supportsMediaTools: false,
  },
};

export function normalizeAccountSource(value: unknown): AccountSourceType {
  return value === "mobile_office" ? "mobile_office" : "wechat";
}

/**
 * A channel source starts unresolved until its account row is available.
 * Missing accounts (list request failure or a stale account_id) must not fall
 * back to WeChat behavior; null means "unknown, do not offer source actions".
 */
export type ResolvedAccountSource = AccountSourceType | null;

export function resolveAccountSource(
  account: Pick<Account, "source_type"> | null | undefined,
): ResolvedAccountSource {
  return account ? normalizeAccountSource(account.source_type) : null;
}

export function resolvedSourceMeta(value: ResolvedAccountSource): AccountSourceMeta | null {
  return value === null ? null : accountSourceMeta(value);
}

export function resolvedSourceLabel(value: ResolvedAccountSource): string {
  return value === null ? "来源未解析" : accountSourceMeta(value).label;
}

export function resolvedSourceSupportsMediaTools(value: ResolvedAccountSource): boolean {
  return value !== null && sourceSupportsMediaTools(value);
}

export function accountSourceMeta(value: unknown): AccountSourceMeta {
  return SOURCE_META[normalizeAccountSource(value)];
}

export function accountSourceLabel(value: unknown): string {
  return accountSourceMeta(value).label;
}

export function isMobileOfficeSource(value: unknown): boolean {
  return normalizeAccountSource(value) === "mobile_office";
}

export function sourceSupportsMediaTools(value: unknown): boolean {
  // `null` is the explicit "account/source unresolved" sentinel. Legacy
  // undefined/unknown values still degrade to the WeChat UI contract.
  if (value === null) return false;
  return accountSourceMeta(value).supportsMediaTools;
}

export function accountOptionLabel(
  account: Pick<Account, "id" | "display_name" | "wxid"> | null | undefined,
): string {
  if (!account) return "";
  return account.display_name?.trim() || account.wxid?.trim() || `#${account.id}`;
}

export interface AccountSourceGroup {
  source: AccountSourceType;
  meta: AccountSourceMeta;
  accounts: Account[];
}

/**
 * Preserve server order inside each source while keeping a stable 微信 →
 * 移动办公 group order for the native account <select>.
 */
export function groupAccountsBySource(accounts: readonly Account[]): AccountSourceGroup[] {
  const buckets = new Map<AccountSourceType, Account[]>();
  for (const source of ACCOUNT_SOURCE_ORDER) buckets.set(source, []);
  for (const account of accounts) {
    buckets.get(normalizeAccountSource(account.source_type))?.push(account);
  }
  return ACCOUNT_SOURCE_ORDER.map((source) => ({
    source,
    meta: SOURCE_META[source],
    accounts: buckets.get(source) ?? [],
  })).filter((group) => group.accounts.length > 0);
}

export interface MetadataSyncResult {
  /** WeChat-shaped response. */
  contacts?: number;
  conversations?: number;
  /** Mobile Office sync response (wechat_mobile_office_archive.services.mobile_office_accounts). */
  groups?: number;
  contacts_added_or_updated?: number;
  conversations_added_or_updated?: number;
  groups_with_local_messages?: number;
  /** Tolerate any future shorthand counts without inventing values. */
  added?: number;
  updated?: number;
  messages?: number;
}

function safeCount(value: unknown): number | null {
  if (value === null || value === undefined) return null;
  const numeric = Number(value);
  if (!Number.isFinite(numeric) || numeric < 0) return null;
  return Math.trunc(numeric);
}

function countText(value: unknown): number {
  return safeCount(value) ?? 0;
}

/**
 * WeChat keeps the existing `{contacts, conversations}` detail. Mobile Office
 * reports group/local-message counts (and added-or-updated rows) from the
 * source-specific sync endpoint; tolerate legacy or unknown fields rather than
 * inventing values.
 */
export function metadataSyncDetail(
  source: unknown,
  result: MetadataSyncResult | null | undefined,
): string {
  const payload = result ?? {};
  if (normalizeAccountSource(source) === "wechat") {
    return `已同步 ${countText(payload.conversations)} 个会话、${countText(payload.contacts)} 位联系人`;
  }

  const groups = safeCount(payload.groups) ?? safeCount(payload.conversations) ?? 0;
  const parts = [`已同步 ${groups} 个群聊`];
  const withLocalMessages = safeCount(payload.groups_with_local_messages);
  if (withLocalMessages !== null) {
    parts.push(`${withLocalMessages} 个已有本地消息`);
  }
  const contactsTouched = safeCount(payload.contacts_added_or_updated);
  const conversationsTouched = safeCount(payload.conversations_added_or_updated);
  if (contactsTouched !== null || conversationsTouched !== null) {
    parts.push(`${contactsTouched ?? 0} 位联系人、${conversationsTouched ?? 0} 个会话已写入`);
  } else {
    const added = safeCount(payload.added);
    const updated = safeCount(payload.updated);
    if (added !== null || updated !== null) {
      parts.push(`新增 ${added ?? 0}、更新 ${updated ?? 0}`);
    }
  }
  return parts.join("，");
}

export function resolvedSourceBadge(value: ResolvedAccountSource): string {
  return value === null ? "来源未解析" : accountSourceMeta(value).badgeLabel;
}

/** Sources are optional on the wire: a legacy account row still means WeChat. */
export type AccountSourceLookup = { id: number; source_type?: unknown };

export function channelSourceFor(
  accounts: readonly AccountSourceLookup[],
  channel: Pick<Channel, "account_id"> | null | undefined,
): ResolvedAccountSource {
  if (!channel) return null;
  const account = accounts.find((item) => item.id === channel.account_id);
  return account ? normalizeAccountSource(account.source_type) : null;
}
