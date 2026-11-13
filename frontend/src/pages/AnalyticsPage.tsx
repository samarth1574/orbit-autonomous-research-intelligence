import { BadgeCheck, BookOpen, ChartColumn, CircleCheck, Plus, Split } from "lucide-react";
import { useState } from "react";

import { BarList } from "@/components/charts/charts";
import { PageHeader } from "@/components/layout/PageHeader";
import { ActivityChart } from "@/components/research/ActivityChart";
import { StatTile } from "@/components/research/StatTile";
import { WindowSwitcher } from "@/components/research/WindowSwitcher";
import { windowLabel } from "@/lib/analytics";
import { EmptyState, ErrorState, LoadingState, Notice } from "@/components/states/states";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { useAnalytics } from "@/lib/api/queries";
import type { AnalyticsWindow } from "@/lib/api/schemas";
import { formatPercent, pluralize } from "@/lib/format";
import { MODES } from "@/lib/modes";

export function AnalyticsPage() {
  const [range, setRange] = useState<AnalyticsWindow>("30d");
  const analytics = useAnalytics(range);
  const data = analytics.data;
  const completionRate = data && data.totals.tasks_created > 0 ? data.totals.tasks_completed / data.totals.tasks_created : null;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Insight"
        title="Analytics"
        description="Historical metrics computed by the API from your workspace's rows only. Nothing here is estimated or synthesized."
        actions={<WindowSwitcher value={range} onChange={setRange} />}
      />
      {analytics.isPending ? <LoadingState label="Loading analytics" rows={6} /> : null}
      {analytics.isError ? (
        <ErrorState
          error={analytics.error}
          title="Could not load analytics"
          onRetry={() => {
            void analytics.refetch();
          }}
        />
      ) : null}
      {data ? (
        <>
          {data.sample_size === 0 ? (
            <Card>
              <EmptyState
                icon={<ChartColumn />}
                title={`No research in the last ${windowLabel(range)}`}
                description="Analytics appear once tasks exist in this window. ORBIT never fills charts with placeholder values."
              />
            </Card>
          ) : (
            <>
              {data.low_sample ? (
                <Notice tone="info" title="Low sample size">
                  Based on {pluralize(data.sample_size, "task")}. Rates and trends are shown, but they are not statistically meaningful yet.
                </Notice>
              ) : null}
              <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
                <StatTile label="Tasks created" value={data.totals.tasks_created} icon={Plus} caption={`Last ${windowLabel(range)}`} />
                <StatTile label="Tasks completed" value={data.totals.tasks_completed} icon={CircleCheck} caption={completionRate !== null ? `${formatPercent(completionRate)} of created` : undefined} />
                <StatTile label="Sources collected" value={data.totals.sources_collected} icon={BookOpen} />
                <StatTile label="Claims verified" value={data.totals.claims_verified} icon={BadgeCheck} />
                <StatTile label="Conflicts detected" value={data.totals.conflicts_detected} icon={Split} />
              </div>
              <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1.8fr)_minmax(0,1fr)]">
                <Card>
                  <CardHeader title="Daily activity" description="Tasks created and completed per day, as reported by the API." />
                  <CardContent>
                    {data.activity.length === 0 ? <p className="text-[13px] text-muted-foreground">No daily activity reported.</p> : <ActivityChart overview={data} height={240} />}
                  </CardContent>
                </Card>
                <Card>
                  <CardHeader title="Tasks by mode" />
                  <CardContent>
                    {Object.keys(data.by_mode).length === 0 ? (
                      <p className="text-[13px] text-muted-foreground">No mode breakdown reported.</p>
                    ) : (
                      <BarList
                        title="Tasks by mode"
                        items={Object.entries(data.by_mode).map(([mode, value]) => ({
                          key: mode,
                          label: MODES.find((candidate) => candidate.mode === mode)?.label ?? mode,
                          value,
                        }))}
                        barClass="bg-series-1"
                      />
                    )}
                  </CardContent>
                </Card>
              </div>
            </>
          )}
        </>
      ) : null}
    </div>
  );
}
