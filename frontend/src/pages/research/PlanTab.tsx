import { ListTree } from "lucide-react";

import { PlanEvolutionPanel } from "@/components/research/panels";
import { EmptyState } from "@/components/states/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import type { Step } from "@/lib/api/schemas";
import { durationBetween, formatDuration, humanize } from "@/lib/format";
import { stepStatusInfo } from "@/lib/labels";

import { useWorkspace } from "./context";

function StepTable({ steps }: { steps: readonly Step[] }) {
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full min-w-[640px] text-[13px]">
        <thead>
          <tr className="border-b border-border text-left text-xs text-muted-foreground">
            <th scope="col" className="py-2 pr-3 font-medium">#</th>
            <th scope="col" className="py-2 pr-3 font-medium">Question / query</th>
            <th scope="col" className="py-2 pr-3 font-medium">Tool</th>
            <th scope="col" className="py-2 pr-3 font-medium">Status</th>
            <th scope="col" className="py-2 text-right font-medium">Duration</th>
          </tr>
        </thead>
        <tbody>
          {steps.map((step) => {
            const status = stepStatusInfo(step.status);
            return (
              <tr key={step.id} id={`step-${step.id}`} className="border-b border-border/60 align-top last:border-0">
                <td className="py-2.5 pr-3 font-mono text-[11px] text-subtle-foreground">
                  {step.kind === "followup" ? "F" : "S"}
                  {step.ordinal}
                </td>
                <td className="py-2.5 pr-3">
                  <span className="block leading-5">{step.question}</span>
                  {step.kind === "followup" ? <Badge tone="accent" className="mt-1">Follow-up</Badge> : null}
                </td>
                <td className="py-2.5 pr-3 font-mono text-[12px] text-muted-foreground">{step.tool ?? "—"}</td>
                <td className="py-2.5 pr-3">
                  <Badge tone={status.tone} dot={step.status === "running" ? "pulse" : true}>
                    {status.label}
                  </Badge>
                </td>
                <td className="py-2.5 text-right text-muted-foreground tabular">{formatDuration(durationBetween(step.started_at, step.completed_at))}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function PlanTab() {
  const { task, events } = useWorkspace();
  const plan = task.plan;
  const versions = [...new Set(task.steps.map((step) => step.plan_version))].sort((a, b) => b - a);
  return (
    <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
      <div className="space-y-5">
        <Card>
          <CardHeader
            title={plan?.title ?? "Research plan"}
            description={plan ? `Current plan: version ${plan.version}` : undefined}
            icon={<ListTree />}
          />
          <CardContent>
            {!plan ? (
              <EmptyState title="No plan yet" description="The planner decomposes the objective into sub-questions and tool steps." />
            ) : (
              <div className="grid gap-6 md:grid-cols-2">
                <section aria-labelledby="sub-questions">
                  <h3 id="sub-questions" className="mb-2 text-xs font-semibold text-muted-foreground uppercase">
                    Sub-questions
                  </h3>
                  <ol className="space-y-2">
                    {plan.sub_questions.map((question, index) => (
                      <li key={question.id ?? index} className="flex gap-3 text-[13px] leading-5">
                        <span className="mt-px font-mono text-[11px] text-subtle-foreground">{question.id ?? `q${index + 1}`}</span>
                        <span>{question.text}</span>
                      </li>
                    ))}
                  </ol>
                </section>
                <section aria-labelledby="criteria">
                  <h3 id="criteria" className="mb-2 text-xs font-semibold text-muted-foreground uppercase">
                    Completion criteria
                  </h3>
                  {plan.completion_criteria.length === 0 ? (
                    <p className="text-[13px] text-muted-foreground">None recorded.</p>
                  ) : (
                    <ul className="space-y-2">
                      {plan.completion_criteria.map((criterion, index) => (
                        <li key={`${criterion.sub_question_id ?? "c"}-${index}`} className="flex gap-3 text-[13px] leading-5">
                          {criterion.sub_question_id ? (
                            <span className="mt-px font-mono text-[11px] text-subtle-foreground">{criterion.sub_question_id}</span>
                          ) : null}
                          <span>{criterion.criterion}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>
              </div>
            )}
          </CardContent>
        </Card>
        {versions.map((version) => (
          <Card key={version}>
            <CardHeader title={`Steps · plan v${version}`} description={version === plan?.version ? "Current version" : "Earlier version"} headingLevel={3} />
            <CardContent>
              <StepTable steps={task.steps.filter((step) => step.plan_version === version).sort((a, b) => a.ordinal - b.ordinal)} />
            </CardContent>
          </Card>
        ))}
      </div>
      <div className="space-y-5">
        <PlanEvolutionPanel task={task} events={events} />
        {Object.keys(task.options).length > 0 ? (
          <Card>
            <CardHeader title="Source options" headingLevel={3} />
            <CardContent className="flex flex-wrap gap-1.5">
              {(["web", "academic", "documents"] as const).map((key) => (
                <Badge key={key} tone={task.options[key] === false ? "neutral" : "success"}>
                  {humanize(key)}: {task.options[key] === false ? "off" : "on"}
                </Badge>
              ))}
              {task.options.document_ids?.length ? <Badge tone="info">{task.options.document_ids.length} documents pinned</Badge> : null}
            </CardContent>
          </Card>
        ) : null}
      </div>
    </div>
  );
}
