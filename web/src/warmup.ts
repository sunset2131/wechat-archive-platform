import type { SemanticTone } from "./api";
import type { MediaWarmupJob, MediaWarmupPlan } from "./types";

const ACTIVE: ReadonlySet<string> = new Set(["pending", "running"]);

export function isWarmupActive(job?: MediaWarmupJob | null): boolean {
  return !!job && ACTIVE.has(job.status);
}

export function isWarmupWatching(job?: MediaWarmupJob | null): boolean {
  return (
    !!job &&
    job.mode === "watch" &&
    job.status === "pending" &&
    !!job.started_at &&
    !job.stop_requested
  );
}

export function isWarmupStopping(job?: MediaWarmupJob | null): boolean {
  return !!job && job.status === "running" && job.stop_requested === true;
}

export function warmupStatusLabel(status?: string | null): string {
  switch (status) {
    case "pending":
      return "排队中";
    case "running":
      return "运行中";
    case "completed":
      return "已完成";
    case "failed":
      return "失败";
    case "cancelled":
      return "已停止";
    default:
      return "未运行";
  }
}

export function warmupStatusTone(status?: string | null): SemanticTone {
  switch (status) {
    case "running":
      return "info";
    case "completed":
      return "success";
    case "failed":
      return "danger";
    case "cancelled":
      return "warning";
    default:
      return "neutral";
  }
}

export function warmupProgress(job?: MediaWarmupJob | null): {
  indeterminate: boolean;
  percent: number;
} {
  if (!job) return { indeterminate: false, percent: 0 };
  if (job.status === "pending") return { indeterminate: true, percent: 0 };
  if (job.status === "running" && job.matched === 0) {
    return { indeterminate: true, percent: 0 };
  }
  if (!job.pending_total) return { indeterminate: false, percent: 0 };
  const percent = Math.round((job.matched / job.pending_total) * 100);
  return { indeterminate: false, percent: Math.min(100, Math.max(0, percent)) };
}

export interface WarmupMonthGroup {
  month: string;
  count: number;
  conversation: string;
  username: string;
}

export function warmupGroups(plan?: MediaWarmupPlan | null): WarmupMonthGroup[] {
  if (!plan) return [];
  const merged = new Map<string, WarmupMonthGroup>();
  for (const group of plan.groups) {
    const key = `${group.username}:${group.month}`;
    const existing = merged.get(key);
    if (existing) {
      existing.count += group.count;
    } else {
      merged.set(key, { ...group });
    }
  }
  return [...merged.values()].sort((a, b) => (a.month < b.month ? 1 : -1));
}

export function warmupMonthLabel(month: string): string {
  const [year, value] = month.split("-");
  if (!year || !value) return month;
  return `${year} 年 ${Number(value)} 月`;
}

const SAFE_CONVERSATION = /^[A-Za-z0-9_@.\-]+$/;

export function walkCommand(conversation?: string | null): string {
  const base = ".\\.venv311\\Scripts\\python.exe -m wechat_mobile_office_archive.media_warmup walk --apply";
  // The username comes from the local database; refuse to interpolate anything
  // that could break out of a shell argument.
  if (conversation && SAFE_CONVERSATION.test(conversation)) {
    return `${base} --conversation ${conversation}`;
  }
  return base;
}

export function warmupSummaryLine(job?: MediaWarmupJob | null): string {
  if (!job) return "尚未运行";
  if (isWarmupWatching(job)) {
    return `记录中 · 已补回 ${job.matched} 张`;
  }
  if (isWarmupStopping(job)) {
    return `正在停止 · 已补回 ${job.matched} 张`;
  }
  if (job.status === "running" || job.status === "pending") {
    return `已补回 ${job.matched} 张 · 剩余 ${job.pending_remaining} 张`;
  }
  if (job.status === "completed") {
    return job.matched > 0 ? `补回 ${job.matched} 张` : "本机没有新增可补回的图片";
  }
  if (job.status === "failed") return job.error || "执行失败";
  return `已停止 · 补回 ${job.matched} 张`;
}
