import type { AnalyticsWindow } from "@/lib/api/schemas";

export const ANALYTICS_WINDOWS: readonly { value: AnalyticsWindow; label: string }[] = [
  { value: "7d", label: "7 days" },
  { value: "30d", label: "30 days" },
  { value: "90d", label: "90 days" },
];

export function windowLabel(range: AnalyticsWindow): string {
  return ANALYTICS_WINDOWS.find((option) => option.value === range)?.label ?? range;
}
