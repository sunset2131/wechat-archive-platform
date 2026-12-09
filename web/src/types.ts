export interface User { id: number; username: string }
/** Archive source kind of an account. Legacy responses without a value mean "wechat". */
export type AccountSourceType = "wechat" | "mobile_office";
export interface Account {
  id: number;
  wxid: string;
  display_name: string;
  source_type?: AccountSourceType;
}
export interface ChannelApiAccess {
  share_main_port: boolean;
  main_port_ready: boolean;
  main_port_path: string;
  main_port_base: string | null;
  main_port_uses_current_origin: boolean;
  dedicated_enabled: boolean;
  dedicated_port: number | null;
  dedicated_state: string;
  dedicated_base_url: string | null;
  dedicated_host_is_placeholder: boolean;
  bind_host: string;
  loopback_only: boolean;
  restart_required: boolean;
  restart_hint: string | null;
  error: string | null;
}
export interface ChannelDbAccess {
  role: string | null;
  schema_name: string;
  views: string[];
}
export interface Channel {
  id: number; name: string; slug: string; description: string; account_id: number;
  enabled: boolean; is_favorite?: boolean; interval_minutes: number; window_start: string | null; window_end: string | null;
  weekdays: number[]; timezone: string; next_run_at: string | null; last_run_at: string | null;
  last_status: string | null; last_error: string | null; last_seen: number; last_inserted: number;
  consecutive_failures: number; api_port: number | null; api_status: string; api_error: string | null;
  share_main_port: boolean; whitelist_version: number; visibility_version?: number; source_count: number;
  content_regex_enabled?: boolean; content_regex?: string | null;
  api_access: ChannelApiAccess | null; db_access: ChannelDbAccess | null;
  api_token?: string; db_role?: string; db_password?: string;
}
export interface Conversation {
  id: number; username: string; display_name: string; kind: string; is_group: boolean;
  last_message_at: string | null; last_message_preview: string; unread_count: number;
  archived_count?: number; conversation_id?: number; last_known_name?: string;
}
export type ChannelSourceItem = Conversation & {
  conversation_id: number;
  archived_count: number;
};
export type MediaStatus =
  | "available"
  | "thumbnail_only"
  | "not_downloaded"
  | "needs_image_key"
  | "needs_ffmpeg"
  | "decode_failed"
  | "unsupported_format"
  | "too_large";

/** `cdn` marks archived bytes fetched from the vendor CDN instead of the original. */
export type MediaSource = "local" | "cdn";

export interface MessageMedia {
  id: number;
  kind?: string;
  variant?: "original" | "thumbnail" | string;
  status: MediaStatus | string;
  source?: MediaSource | string | null;
  mime_type?: string | null;
  size_bytes?: number | null;
  width?: number | null;
  height?: number | null;
  sha256?: string | null;
  url?: string | null;
  thumbnail_url?: string | null;
  error_summary?: string | null;
  recovery_hint?: string | null;
}

export interface Message {
  id: number; server_id: string | null; create_time: string; sender_username: string;
  sender_display_name: string; is_self: boolean; msg_type: string; content_text: string;
  content_json: Record<string, unknown>;
  media?: MessageMedia[];
}

export interface MessagePage {
  messages: Message[];
  has_more: boolean;
  next_before_id: number | null;
  next_before_time: string | null;
}

export interface MessageFilterParams {
  q?: string;
  content_regex?: string;
  sender_username?: string;
  base_type?: number;
  start_time?: string;
  end_time?: string;
}

export type ExportFormat = "csv" | "json" | "html";

export interface ChannelExportPayload extends MessageFilterParams {
  conversation_ids: number[];
  format: ExportFormat;
  include_images: boolean;
}

export interface ChannelExportPreview {
  message_count: number;
  row_limit: number;
  over_limit: boolean;
}

export type MediaBackfillStatus =
  | "pending"
  | "running"
  | "paused"
  | "completed"
  | "failed"
  | "cancelled";

export interface MediaBackfillJob {
  id: number;
  channel_id: number;
  status: MediaBackfillStatus | string;
  total_messages: number;
  processed_messages: number;
  checkpoint_message_id: number | null;
  status_counts?: Record<string, number>;
  error?: string | null;
  started_at?: string | null;
  paused_at?: string | null;
  finished_at?: string | null;
  updated_at?: string | null;
  created_at?: string | null;
}
export type MediaWarmupMode = "sweep" | "watch";
export type MediaWarmupStatus = "pending" | "running" | "completed" | "failed" | "cancelled";

export interface MediaWarmupJob {
  id: number;
  channel_id: number;
  mode: MediaWarmupMode | string;
  minutes: number;
  status: MediaWarmupStatus | string;
  pending_total: number;
  pending_remaining: number;
  matched: number;
  scanned: number;
  decoded: number;
  stop_requested?: boolean;
  error?: string | null;
  started_at?: string | null;
  next_pass_at?: string | null;
  finished_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface MediaWarmupGroup {
  conversation: string;
  username: string;
  month: string;
  count: number;
}

export interface MediaWarmupPlan {
  pending_total: number;
  groups: MediaWarmupGroup[];
  job: MediaWarmupJob | null;
}

export interface Run {
  id: number; channel_id: number; trigger_type: string; status: string;
  collection_batch_id?: string | null; collection_batch_size?: number | null;
  scheduled_for?: string | null;
  started_at: string | null; finished_at: string | null; created_at: string; duration_ms: number | null;
  conversations_total: number; messages_seen: number; messages_inserted: number;
  messages_skipped: number; messages_in_scope: number; error: string | null; log_count: number;
}
export interface RunLog { id: number; ts: string; level: string; message: string; context: Record<string, unknown> }
export interface NotificationSettings {
  enabled: boolean; smtp_host: string; smtp_port: number; smtp_tls: boolean;
  smtp_username: string; has_password: boolean; from_address: string; recipients: string;
  failure_threshold: number; cooldown_minutes: number; notify_on: string[];
}
export interface SnapshotPolicy {
  allow_partial_snapshot: boolean;
}
export interface ApiToken {
  id: number; name: string; scopes: string[]; channel_id: number | null;
  last_used_at: string | null; expires_at: string | null; created_at: string; token?: string;
}
