import type { TaskDetail } from "@/lib/api/schemas";
import { durationBetween, formatDuration, formatNumber, humanize } from "@/lib/format";
import { BUDGET_LABELS, USAGE_KEY_FOR_BUDGET } from "@/lib/modes";
import { isNumber } from "@/lib/utils";

export interface BudgetRow {
  key: string;
  label: string;
  used: number | null;
  limit: number;
  format: (value: number) => string;
}

/** Pairs each budget limit with its usage counter (only limits the API reports). */
export function budgetRows(limits: Record<string, unknown>, usage: Record<string, unknown>, task: TaskDetail): BudgetRow[] {
  const rows: BudgetRow[] = [];
  for (const [key, limit] of Object.entries(limits)) {
    if (!isNumber(limit)) continue;
    const usageKey = USAGE_KEY_FOR_BUDGET[key] ?? key.replace(/^max_/, "");
    let used: number | null = isNumber(usage[usageKey]) ? usage[usageKey] : null;
    if (key === "max_runtime_seconds" && used === null) {
      used = durationBetween(task.started_at, task.completed_at ?? (task.started_at ? new Date().toISOString() : null));
    }
    rows.push({
      key,
      label: BUDGET_LABELS[key] ?? humanize(key),
      used,
      limit,
      format: key === "max_runtime_seconds" ? (value) => formatDuration(value) : (value) => formatNumber(value),
    });
  }
  return rows;
}
