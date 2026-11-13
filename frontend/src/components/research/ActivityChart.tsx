import { ColumnChart, type ChartSeries } from "@/components/charts/charts";
import type { AnalyticsOverview } from "@/lib/api/schemas";
import { formatDate, formatShortDate } from "@/lib/format";

const SERIES: readonly ChartSeries[] = [
  { key: "tasks_created", label: "Tasks created", fillClass: "fill-series-1", swatchClass: "bg-series-1" },
  { key: "tasks_completed", label: "Tasks completed", fillClass: "fill-series-2", swatchClass: "bg-series-2" },
];

/** Daily activity exactly as returned by the analytics endpoint (no gap filling or smoothing). */
export function ActivityChart({ overview, height }: { overview: AnalyticsOverview; height?: number }) {
  return (
    <ColumnChart
      title="Research activity per day"
      series={SERIES}
      {...(height ? { height } : {})}
      data={overview.activity.map((day) => ({
        label: formatShortDate(day.date),
        fullLabel: formatDate(`${day.date.slice(0, 10)}T12:00:00Z`),
        values: { tasks_created: day.tasks_created, tasks_completed: day.tasks_completed },
      }))}
    />
  );
}
