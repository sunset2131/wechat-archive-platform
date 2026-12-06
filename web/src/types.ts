export interface User { id: number; username: string }
export interface Account { id: number; wxid: string; display_name: string }
export interface Channel {
  id: number; name: string; slug: string; description: string; account_id: number;
  enabled: boolean; interval_minutes: number; window_start: string | null; window_end: string | null;
  weekdays: number[]; timezone: string; next_run_at: string | null; last_run_at: string | null;
  last_status: string | null; last_error: string | null; last_seen: number; last_inserted: number;
  consecutive_failures: number; api_port: number | null; api_status: string; api_error: string | null;
  share_main_port: boolean; whitelist_version: number; source_count: number;
  api_token?: string; db_role?: string; db_password?: string;
}
export interface Conversation {
  id: number; username: string; display_name: string; kind: string; is_group: boolean;
  last_message_at: string | null; last_message_preview: string; unread_count: number;
  archived_count?: number; conversation_id?: number; last_known_name?: string;
}
export interface Message {
  id: number; server_id: string | null; create_time: string; sender_username: string;
  sender_display_name: string; is_self: boolean; msg_type: string; content_text: string;
  content_json: Record<string, unknown>;
}
export interface Run {
  id: number; channel_id: number; trigger_type: string; status: string;
  started_at: string | null; finished_at: string | null; duration_ms: number | null;
  conversations_total: number; messages_seen: number; messages_inserted: number;
  messages_skipped: number; messages_in_scope: number; error: string | null; log_count: number;
}
export interface RunLog { id: number; ts: string; level: string; message: string; context: Record<string, unknown> }
export interface NotificationSettings {
  enabled: boolean; smtp_host: string; smtp_port: number; smtp_tls: boolean;
  smtp_username: string; has_password: boolean; from_address: string; recipients: string;
  failure_threshold: number; cooldown_minutes: number; notify_on: string[];
}
export interface ApiToken {
  id: number; name: string; scopes: string[]; channel_id: number | null;
  last_used_at: string | null; expires_at: string | null; created_at: string; token?: string;
}
