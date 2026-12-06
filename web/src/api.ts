export type SemanticTone = "success" | "warning" | "danger" | "info" | "neutral";

export function readCookie(name: string): string {
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : "";
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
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
    if (!path.startsWith("/auth/login") && window.location.pathname !== "/login") {
      window.dispatchEvent(new CustomEvent("archive:unauthorized"));
    }
    const error = new Error("UNAUTHORIZED");
    (error as Error & { status?: number }).status = 401;
    throw error;
  }
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const data = await response.json();
      detail = data.detail || detail;
    } catch {
      /* ignore non-JSON error payloads */
    }
    const error = new Error(detail);
    (error as Error & { status?: number }).status = response.status;
    throw error;
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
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
