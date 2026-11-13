import { ArrowRight, BadgeCheck, BookOpen, CircleCheck, Plus, Split, Telescope } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { PageHeader } from "@/components/layout/PageHeader";
import { ActivityChart } from "@/components/research/ActivityChart";
import { StatTile } from "@/components/research/StatTile";
import { TaskRow } from "@/components/research/TaskRow";
import { WindowSwitcher } from "@/components/research/WindowSwitcher";
import { windowLabel } from "@/lib/analytics";
import { EmptyState, ErrorState, LoadingState, Notice } from "@/components/states/states";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { useAnalytics, useRecentTasks } from "@/lib/api/queries";
import type { AnalyticsWindow } from "@/lib/api/schemas";
import { useAuth } from "@/lib/auth/context";
import { pluralize } from "@/lib/format";
import { isActiveStatus } from "@/lib/labels";

export function DashboardPage() {
  const auth = useAuth();
  const [range, setRange] = useState<AnalyticsWindow>("30d");
  const analytics = useAnalytics(range);
  const recent = useRecentTasks(8);
  const totals = analytics.data?.totals;
  const caption = `Last ${windowLabel(range)}`;
  const active = recent.data?.items.filter((task) => isActiveStatus(task.status)) ?? [];
  const firstName = auth.user?.displayName.split(/\s+/)[0];

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Command center"
        title={firstName && auth.mode === "clerk" ? `Welcome back, ${firstName}` : "Research overview"}
        description="Live research, verified evidence and activity across your workspace."
        actions={
          <>
            <WindowSwitcher value={range} onChange={setRange} />
            <Button asChild>
              <Link to="/research/new">
                <Plus /> New research
              </Link>
            </Button>
          </>
        }
      />

      {analytics.isError ? (
        <ErrorState
          error={analytics.error}
          title="Could not load workspace metrics"
          onRetry={() => {
            void analytics.refetch();
          }}
        />
      ) : (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <StatTile label="Tasks completed" value={totals?.tasks_completed} icon={CircleCheck} caption={caption} loading={analytics.isPending} />
          <StatTile label="Sources collected" value={totals?.sources_collected} icon={BookOpen} caption={caption} loading={analytics.isPending} />
          <StatTile label="Claims verified" value={totals?.claims_verified} icon={BadgeCheck} caption={caption} loading={analytics.isPending} />
          <StatTile label="Conflicts detected" value={totals?.conflicts_detected} icon={Split} caption={caption} loading={analytics.isPending} />
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <Card>
          <CardHeader
            title="Research activity"
            description={analytics.data ? `${pluralize(analytics.data.sample_size, "task")} in the last ${windowLabel(range)}` : "Tasks created and completed per day"}
            actions={
              <Button asChild variant="ghost" size="sm">
                <Link to="/analytics">
                  Analytics <ArrowRight />
                </Link>
              </Button>
            }
          />
          <div className="px-5 py-4">
            {analytics.isPending ? <LoadingState label="Loading activity" rows={5} /> : null}
            {analytics.data?.sample_size === 0 ? (
              <EmptyState icon={<Telescope />} title="No research in this window" description="Activity appears here once tasks are created." />
            ) : null}
            {analytics.data && analytics.data.sample_size > 0 ? (
              <div className="space-y-4">
                {analytics.data.low_sample ? (
                  <Notice tone="info" title="Low sample">
                    Only {pluralize(analytics.data.sample_size, "task")} in this window — treat trends as anecdotal.
                  </Notice>
                ) : null}
                <ActivityChart overview={analytics.data} />
              </div>
            ) : null}
          </div>
        </Card>

        <Card>
          <CardHeader title="Active research" description="Queued, running or cancelling" />
          <div className="divide-y divide-border">
            {recent.isPending ? <LoadingState label="Loading active research" className="px-5 py-4" /> : null}
            {recent.data && active.length === 0 ? (
              <EmptyState title="Nothing running" description="Start a research task to watch the live timeline." className="py-8" />
            ) : null}
            {active.map((task) => (
              <TaskRow key={task.id} task={task} />
            ))}
          </div>
        </Card>
      </div>

      <Card>
        <CardHeader
          title="Recent research"
          actions={
            <Button asChild variant="ghost" size="sm">
              <Link to="/history">
                All history <ArrowRight />
              </Link>
            </Button>
          }
        />
        {recent.isPending ? <LoadingState label="Loading recent research" className="px-5 py-4" /> : null}
        {recent.isError ? (
          <div className="p-5">
            <ErrorState
              error={recent.error}
              title="Could not load recent research"
              onRetry={() => {
                void recent.refetch();
              }}
            />
          </div>
        ) : null}
        {recent.data?.items.length === 0 ? (
          <EmptyState
            icon={<Telescope />}
            title="No research yet"
            description="Describe an objective and ORBIT plans, investigates, verifies and reports — with every statement traceable."
            action={
              <Button asChild>
                <Link to="/research/new">
                  <Plus /> Start your first research
                </Link>
              </Button>
            }
          />
        ) : null}
        <div className="divide-y divide-border">
          {recent.data?.items.map((task) => (
            <TaskRow key={task.id} task={task} />
          ))}
        </div>
      </Card>
    </div>
  );
}
