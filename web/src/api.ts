export function readCookie(name: string): string {
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : "";
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const method = (options.method || "GET").toUpperCase();
  const headers = new Headers(options.headers || {});
  if (options.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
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
    } catch { /* ignore */ }
    throw new Error(detail);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export function formatTime(value: string | null | undefined): string {
  if (!value) return "—";
  return new Date(value).toLocaleString("zh-CN", { hour12: false });
}

export function relativeTime(value: string | null | undefined): string {
  if (!value) return "—";
  const diff = new Date(value).getTime() - Date.now();
  const abs = Math.abs(diff);
  if (abs < 60_000) return diff >= 0 ? "即将" : "刚刚";
  if (abs < 3_600_000) return `${Math.round(abs / 60_000)} 分钟${diff >= 0 ? "后" : "前"}`;
  if (abs < 86_400_000) return `${Math.round(abs / 3_600_000)} 小时${diff >= 0 ? "后" : "前"}`;
  return formatTime(value);
}

export function statusLabel(status: string | null | undefined): string {
  return ({ success: "成功", partial: "部分成功", failed: "失败", running: "运行中", pending: "等待中", cancelled: "已取消" } as Record<string, string>)[status || ""] || "未运行";
}

export function statusClass(status: string | null | undefined): string {
  if (status === "success") return "badge-success";
  if (status === "partial") return "badge-warning";
  if (status === "failed") return "badge-error";
  if (status === "running") return "badge-info";
  return "badge-ghost";
}
