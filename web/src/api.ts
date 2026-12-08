export type SemanticTone = "success" | "warning" | "danger" | "info" | "neutral";

export type ApiError = Error & { status?: number; detail?: unknown };

export interface ApiDownloadResult {
  blob: Blob;
  filename: string;
  contentType: string;
}

export function readCookie(name: string): string {
  if (typeof document === "undefined") return "";
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : "";
}

export function extractApiErrorDetail(payload: unknown, fallback: string): string {
  if (typeof payload === "string" && payload.trim()) return payload.trim();
  if (payload && typeof payload === "object") {
    const record = payload as Record<string, unknown>;
    const detail = record.detail;
    if (typeof detail === "string" && detail.trim()) return detail.trim();
    if (Array.isArray(detail) && detail.length > 0) {
      const parts = detail
        .map((entry) => {
          if (typeof entry === "string") return entry.trim();
          if (entry && typeof entry === "object") {
            const item = entry as Record<string, unknown>;
            const msg = typeof item.msg === "string" ? item.msg.trim() : "";
            const loc = Array.isArray(item.loc)
              ? item.loc
                  .filter((part) => typeof part === "string" || typeof part === "number")
                  .slice(-1)[0]
              : undefined;
            if (msg && loc !== undefined) return `${loc}: ${msg}`;
            if (msg) return msg;
          }
          return "";
        })
        .filter(Boolean);
      if (parts.length > 0) return parts.join("；");
    }
    if (detail && typeof detail === "object") {
      const nested = detail as Record<string, unknown>;
      if (typeof nested.message === "string" && nested.message.trim()) return nested.message.trim();
      if (typeof nested.detail === "string" && nested.detail.trim()) return nested.detail.trim();
    }
    if (typeof record.message === "string" && record.message.trim()) return record.message.trim();
  }
  return fallback;
}

const GENERIC_HTTP_STATUS_TEXT_RE =
  /^(?:HTTP\s+\d{3}|Unprocessable\s+(?:Entity|Content)|Gateway\s+Time-?out|Bad\s+Request|Conflict|Internal\s+Server\s+Error)$/i;

export function isGenericHttpStatusMessage(message: string, status?: number): boolean {
  const trimmed = message.trim();
  if (!trimmed) return true;
  if (status !== undefined && trimmed.toUpperCase() === `HTTP ${status}`) return true;
  return GENERIC_HTTP_STATUS_TEXT_RE.test(trimmed);
}

export function extractApiErrorMessage(error: unknown): {
  status: number | undefined;
  rawMessage: string;
  hasSpecificMessage: boolean;
} {
  const apiError = error as ApiError | undefined;
  const status = typeof apiError?.status === "number" ? apiError.status : undefined;
  const rawMessage =
    typeof apiError?.message === "string" && apiError.message.trim()
      ? apiError.message.trim()
      : "";
  const hasSpecificMessage = Boolean(rawMessage && !isGenericHttpStatusMessage(rawMessage, status));
  return { status, rawMessage, hasSpecificMessage };
}

export function parseContentDispositionFilename(header: string | null | undefined): string | null {
  if (!header) return null;

  // Prefer RFC 5987 / RFC 6266 filename* over legacy filename parameter.
  const extMatch = header.match(/filename\*\s*=\s*(?:"([^"]+)"|([^;\s]+))/i);
  if (extMatch) {
    const raw = (extMatch[1] || extMatch[2] || "").trim();
    const parts = raw.split("''");
    const encoded = parts.length >= 2 ? parts.slice(1).join("''") : raw;
    try {
      const decoded = decodeURIComponent(encoded);
      if (decoded.trim()) return decoded.trim();
    } catch {
      if (encoded.trim()) return encoded.trim();
    }
  }

  const quotedMatch = header.match(/filename\s*=\s*"((?:\\.|[^"\\])*)"/i);
  if (quotedMatch) {
    const unescaped = quotedMatch[1].replace(/\\(.)/g, "$1").trim();
    if (unescaped) return unescaped;
  }

  const bareMatch = header.match(/filename\s*=\s*([^;\s]+)/i);
  if (bareMatch) {
    const value = bareMatch[1].replace(/^['"]|['"]$/g, "").trim();
    if (value) return value;
  }

  return null;
}

export function sanitizeDownloadFilename(
  candidate: string | null | undefined,
  fallback = "export.bin",
): string {
  const safeFallback = fallback.replace(/[\\/:*?"<>|\u0000-\u001f\u007f]+/g, "_").trim() || "export.bin";
  if (!candidate) return safeFallback;
  const leaf = candidate.split(/[\\/]/).pop() || "";
  const cleaned = leaf
    .replace(/[\u0000-\u001f\u007f]/g, "")
    .replace(/[<>:"/\\|?*]+/g, "_")
    .replace(/^\.+/, "")
    .replace(/[. ]+$/, "")
    .trim();
  if (!cleaned || cleaned === "." || cleaned === "..") {
    return safeFallback;
  }
  return cleaned.slice(0, 180);
}

async function requestApi(path: string, options: RequestInit = {}): Promise<Response> {
  const method = (options.method || "GET").toUpperCase();
  const headers = new Headers(options.headers || {});
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (method !== "GET" && method !== "HEAD") {
    const csrf = readCookie("wa_csrf");
    if (csrf) headers.set("X-CSRF-Token", csrf);
  }
  const response = await fetch(`/api/v1${path}`, {
    ...options,
    method,
    headers,
    credentials: "include",
  });
  if (response.status === 401) {
    if (
      typeof window !== "undefined" &&
      !path.startsWith("/auth/login") &&
      window.location.pathname !== "/login"
    ) {
      window.dispatchEvent(new CustomEvent("archive:unauthorized"));
    }
    const error: ApiError = new Error("UNAUTHORIZED");
    error.status = 401;
    throw error;
  }
  if (!response.ok) {
    let detail = response.statusText || `HTTP ${response.status}`;
    let payload: unknown = undefined;
    try {
      payload = await response.json();
      detail = extractApiErrorDetail(payload, detail);
    } catch {
      /* ignore non-JSON error payloads */
    }
    const error: ApiError = new Error(detail);
    error.status = response.status;
    error.detail = payload;
    throw error;
  }
  return response;
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await requestApi(path, options);
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export async function apiDownload(
  path: string,
  options: RequestInit = {},
  fallbackFilename = "export.bin",
): Promise<ApiDownloadResult> {
  const response = await requestApi(path, options);
  const blob = await response.blob();
  const contentType = response.headers.get("Content-Type") || blob.type || "application/octet-stream";
  const serverName = parseContentDispositionFilename(response.headers.get("Content-Disposition"));
  const filename = sanitizeDownloadFilename(serverName, fallbackFilename);
  return { blob, filename, contentType };
}

export function triggerBlobDownload(
  blob: Blob,
  filename: string,
  revokeDelayMs = 1000,
): () => void {
  const url = URL.createObjectURL(blob);
  let revoked = false;
  let timer: number | undefined;
  const revoke = () => {
    if (revoked) return;
    revoked = true;
    if (timer !== undefined) {
      window.clearTimeout(timer);
      timer = undefined;
    }
    URL.revokeObjectURL(url);
  };

  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.rel = "noopener";
  link.style.display = "none";
  document.body.appendChild(link);
  try {
    link.click();
  } finally {
    link.remove();
    if (revokeDelayMs <= 0) {
      revoke();
    } else {
      timer = window.setTimeout(revoke, revokeDelayMs);
    }
  }
  return revoke;
}

export function statusLabel(status: string | null | undefined): string {
  return (
    ({
      success: "成功",
      partial: "部分成功",
      failed: "失败",
      running: "运行中",
      pending: "等待中",
      cancelled: "已取消",
    } as Record<string, string>)[status || ""] || "未运行"
  );
}

export function statusTone(status: string | null | undefined): SemanticTone {
  if (status === "success") return "success";
  if (status === "partial") return "warning";
  if (status === "failed") return "danger";
  if (status === "running" || status === "pending") return "info";
  return "neutral";
}

export function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${ms}ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)}s`;
  const mins = Math.floor(ms / 60_000);
  const secs = Math.round((ms % 60_000) / 1000);
  return `${mins}m ${secs}s`;
}
