import { ArrowRight, FileText, ListTree, Radio } from "lucide-react";
import { Link } from "react-router";

import { BudgetMeters, GapList, Panel } from "@/components/research/panels";
import { budgetRows } from "@/lib/budgets";
import { Timeline } from "@/components/research/Timeline";
import { RingGauge } from "@/components/charts/charts";
import { EmptyState, ErrorState, LoadingState } from "@/components/states/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { useQuality } from "@/lib/api/queries";
import { formatNumber } from "@/lib/format";
import { stepStatusInfo } from "@/lib/labels";

import { useWorkspace } from "./context";

export function OverviewTab() {
  const { task, events, taskId } = useWorkspace();
  const quality = useQuality(taskId);
  const plan = task.plan;
  const completedSteps = task.steps.filter((step) => step.status === "completed").length;
  return (
    <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
      <div className="space-y-5">
        <Card>
          <CardHeader
            title="Live timeline"
            description="Persisted events, replayed on reconnect"
            icon={<Radio />}
            actions={
              <Button asChild variant="ghost" size="sm">
                <Link to={`/research/${taskId}/timeline`}>
                  Full timeline <ArrowRight />
                </Link>
              </Button>
            }
          />
          <CardContent>
            {events.events.length === 0 ? (
              <EmptyState title="Waiting for events" description="Events stream in as the worker plans, searches and verifies." className="py-6" />
            ) : (
              <Timeline events={events.events} limit={8} label="Latest research events" />
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader
            title={plan?.title ?? "Research plan"}
            description={plan ? `Plan v${plan.version} · ${formatNumber(completedSteps)} of ${formatNumber(task.steps.length)} steps completed` : "The planner has not produced a plan yet."}
            icon={<ListTree />}
            actions={
              <Button asChild variant="ghost" size="sm">
                <Link to={`/research/${taskId}/plan`}>
                  Plan <ArrowRight />
                </Link>
              </Button>
            }
          />
          <CardContent>
            {plan && plan.sub_questions.length > 0 ? (
              <ol className="space-y-2">
                {plan.sub_questions.map((question, index) => (
                  <li key={question.id ?? index} className="flex gap-3 text-[13px] leading-5">
                    <span className="mt-px font-mono text-[11px] text-subtle-foreground">{question.id ?? `q${index + 1}`}</span>
                    <span>{question.text}</span>
                  </li>
                ))}
              </ol>
            ) : (
              <p className="text-[13px] text-muted-foreground">Sub-questions appear once the plan is validated.</p>
            )}
            {task.steps.length > 0 ? (
              <div className="mt-4 flex flex-wrap gap-1.5" aria-label="Step statuses">
                {task.steps.map((step) => (
                  <Badge key={step.id} tone={stepStatusInfo(step.status).tone} title={`${step.question} — ${stepStatusInfo(step.status).label}`}>
                    {step.kind === "followup" ? "F" : "S"}
                    {step.ordinal}
                  </Badge>
                ))}
              </div>
            ) : null}
          </CardContent>
        </Card>
      </div>

      <div className="space-y-5">
        <Card>
          <CardHeader
            title="Quality snapshot"
            actions={
              <Button asChild variant="ghost" size="sm">
                <Link to={`/research/${taskId}/intelligence`}>
                  Intelligence <ArrowRight />
                </Link>
              </Button>
            }
          />
          <CardContent>
            {quality.isPending ? <LoadingState label="Loading quality" /> : null}
            {quality.isError ? <ErrorState error={quality.error} title="Quality unavailable" compact /> : null}
            {quality.data ? (
              <div className="grid grid-cols-2 gap-4">
                <RingGauge label="Coverage" value={quality.data.coverage.ratio} tone="accent" size={92} caption={quality.data.final ? "Final" : "Provisional"} />
                <RingGauge label="Confidence" value={quality.data.confidence.overall} tone="primary" size={92} caption={quality.data.final ? "Final" : "Provisional"} />
              </div>
            ) : null}
          </CardContent>
        </Card>

        <Panel title="Budget usage" description="Server-side limits snapshotted at creation" icon={ListTree}>
          <BudgetMeters rows={budgetRows(task.budgets, task.budget_usage, task)} />
        </Panel>

        <Card>
          <CardHeader title="Top research gaps" />
          <CardContent>
            <GapList gaps={task.gaps} limit={3} />
          </CardContent>
        </Card>

        {task.status === "completed" ? (
          <Card className="border-primary/30 bg-primary/5">
            <CardContent className="flex items-center justify-between gap-4 py-5">
              <div>
                <p className="text-sm font-semibold">The report is ready</p>
                <p className="text-[13px] text-muted-foreground">Every statement links to its evidence.</p>
              </div>
              <Button asChild>
                <Link to={`/research/${taskId}/report`}>
                  <FileText /> Open report
                </Link>
              </Button>
            </CardContent>
          </Card>
        ) : null}
      </div>
    </div>
  );
}
