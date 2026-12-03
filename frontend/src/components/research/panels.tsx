/**
 * Research intelligence panels (brief Part 12.4). Every value shown comes from
 * the task, quality or report endpoints; panels render "not available" states
 * instead of inventing numbers when the backend has not produced a metric.
 */
import {
  CircleGauge,
  FingerprintPattern,
  GitBranch,
  Layers,
  Puzzle,
  ShieldCheck,
  Split,
  Square,
  Target,
  type LucideIcon,
} from "lucide-react";
import type { ReactNode } from "react";

import { BarList, Meter, RingGauge, SegmentedBar } from "@/components/charts/charts";
import { EmptyState } from "@/components/states/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { toneFill } from "@/components/ui/variants";
import type { EventLog } from "@/lib/api/events";
import type { Gap, Quality, Report, TaskDetail } from "@/lib/api/schemas";
import { formatNumber, formatScore, humanize, shortId } from "@/lib/format";
import {
  CONFIDENCE_COMPONENTS,
  conflictTypeInfo,
  resolutionInfo,
  stopReasonInfo,
  type Tone,
} from "@/lib/labels";
import { budgetRows, type BudgetRow } from "@/lib/budgets";
import { GAP_PRIORITY_THRESHOLD, modeInfo } from "@/lib/modes";
import { isNumber, isRecord } from "@/lib/utils";

export function Panel({
  title,
  description,
  icon: Icon,
  provisional = false,
  children,
  actions,
  className,
}: {
  title: string;
  description?: string;
  icon: LucideIcon;
  provisional?: boolean;
  children: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <Card className={className}>
      <CardHeader
        title={title}
        description={description}
        icon={<Icon />}
        actions={
          <>
            {provisional ? (
              <Badge tone="info" dot="pulse" title="The task is still running; values come from persisted partial state.">
                Provisional
              </Badge>
            ) : null}
            {actions}
          </>
        }
      />
      <CardContent>{children}</CardContent>
    </Card>
  );
}

const RATIO_HINT = /(ratio|score|share|index|quality|diversity|coverage|independence|rate|fraction|mean|avg|average)/i;

function isRatio(key: string, value: number): boolean {
  if (value < 0 || value > 1) return false;
  return !Number.isInteger(value) || RATIO_HINT.test(key);
}

/** Renders an open-ended metric object from the API without assuming its exact keys. */
export function MetricRecord({ data, emptyLabel }: { data: Record<string, unknown>; emptyLabel: string }) {
  const entries = Object.entries(data);
  if (entries.length === 0) return <EmptyState title={emptyLabel} description="The backend has not reported this metric for the task." className="py-6" />;
  const ratios = entries.filter((entry): entry is [string, number] => isNumber(entry[1]) && isRatio(entry[0], entry[1]));
  const stats = entries.filter((entry): entry is [string, number] => isNumber(entry[1]) && !isRatio(entry[0], entry[1]));
  const texts = entries.filter((entry): entry is [string, string] => typeof entry[1] === "string");
  const distributions = entries.filter(
    (entry): entry is [string, Record<string, unknown>] => isRecord(entry[1]) && Object.values(entry[1]).some(isNumber),
  );
  return (
    <div className="space-y-5">
      {stats.length > 0 ? (
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          {stats.map(([key, value]) => (
            <div key={key} className="rounded-md border border-border bg-surface-2 px-3 py-2">
              <dt className="truncate text-xs text-muted-foreground" title={humanize(key)}>
                {humanize(key)}
              </dt>
              <dd className="mt-0.5 text-lg font-semibold tracking-tight tabular">{formatNumber(value)}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      {ratios.length > 0 ? (
        <div className="space-y-3">
          {ratios.map(([key, value]) => (
            <Meter key={key} label={humanize(key)} value={value} tone="accent" />
          ))}
        </div>
      ) : null}
      {distributions.map(([key, value]) => (
        <div key={key}>
          <p className="mb-2 text-xs font-medium text-muted-foreground">{humanize(key)}</p>
          <BarList
            title={humanize(key)}
            barClass="bg-series-2"
            items={Object.entries(value)
              .filter((entry): entry is [string, number] => isNumber(entry[1]))
              .sort((a, b) => b[1] - a[1])
              .map(([label, count]) => ({ key: label, label: humanize(label), value: count }))}
            formatValue={(v) => (Number.isInteger(v) ? formatNumber(v) : formatScore(v))}
          />
        </div>
      ))}
      {texts.length > 0 ? (
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-[13px]">
          {texts.map(([key, value]) => (
            <div key={key} className="contents">
              <dt className="text-muted-foreground">{humanize(key)}</dt>
              <dd>{humanize(value)}</dd>
            </div>
          ))}
        </dl>
      ) : null}
    </div>
  );
}

/* ------------------------------------------------------------- coverage */

export function CoveragePanel({ quality, task }: { quality: Quality; task: TaskDetail }) {
  const { coverage } = quality;
  const threshold = modeInfo(task.mode).completionThreshold;
  return (
    <Panel
      title="Research coverage"
      description="How well the evidence answers each sub-question of the plan."
      icon={Target}
      provisional={!quality.final}
    >
      {coverage.sub_questions_total === 0 ? (
        <EmptyState title="No sub-questions yet" description="Coverage is measured once the plan exists." className="py-6" />
      ) : (
        <div className="flex flex-col items-center gap-6 sm:flex-row sm:items-start">
          <RingGauge label="Coverage" value={coverage.ratio} tone="accent" caption={`Completion threshold ${Math.round(threshold * 100)}%`} />
          <div className="w-full min-w-0 flex-1 space-y-3">
            <p className="text-[13px] text-muted-foreground">
              {formatNumber(coverage.answered)} of {formatNumber(coverage.sub_questions_total)} sub-questions answered.
            </p>
            <SegmentedBar
              title="Sub-question coverage"
              segments={[
                { key: "answered", label: "Answered", value: coverage.answered, swatchClass: "bg-success" },
                { key: "partial", label: "Partial", value: coverage.partial, swatchClass: "bg-warning" },
                { key: "unanswered", label: "Unanswered", value: coverage.unanswered, swatchClass: "bg-danger" },
              ]}
            />
            <PerQuestionCoverage perQuestion={coverage.per_question} task={task} threshold={threshold} />
          </div>
        </div>
      )}
    </Panel>
  );
}

function coverageScore(value: unknown): number | null {
  if (isNumber(value)) return value;
  if (isRecord(value)) {
    for (const key of ["score", "coverage", "ratio"]) {
      const candidate = value[key];
      if (isNumber(candidate)) return candidate;
    }
  }
  return null;
}

function PerQuestionCoverage({
  perQuestion,
  task,
  threshold,
}: {
  perQuestion: Record<string, unknown> | null;
  task: TaskDetail;
  threshold: number;
}) {
  const rows = Object.entries(perQuestion ?? {})
    .map(([key, value]) => ({ key, score: coverageScore(value) }))
    .filter((row): row is { key: string; score: number } => row.score !== null);
  if (rows.length === 0) return null;
  const textFor = (key: string): string => task.plan?.sub_questions.find((question) => question.id === key)?.text ?? key;
  return (
    <div className="space-y-3 border-t border-border pt-3">
      {rows.map((row) => (
        <Meter
          key={row.key}
          label={`${row.key} · ${textFor(row.key)}`}
          value={Math.min(1, Math.max(0, row.score))}
          tone={row.score >= threshold ? "success" : row.score >= 0.3 ? "warning" : "danger"}
          threshold={threshold}
        />
      ))}
    </div>
  );
}

export function SourceQualityPanel({ quality }: { quality: Quality }) {
  return (
    <Panel title="Source quality" description="Quality signals of the sources behind the evidence." icon={ShieldCheck} provisional={!quality.final}>
      <MetricRecord data={quality.source_quality} emptyLabel="No source-quality metrics yet" />
    </Panel>
  );
}

export function SourceDiversityPanel({ quality }: { quality: Quality }) {
  return (
    <Panel title="Source diversity" description="Spread across publishers, kinds and categories." icon={Layers} provisional={!quality.final}>
      <MetricRecord data={quality.source_diversity} emptyLabel="No source-diversity metrics yet" />
    </Panel>
  );
}

/* ----------------------------------------------------------- confidence */

export function ConfidenceComponents({ components }: { components: Record<string, number | null> }) {
  const entries = Object.entries(components);
  if (entries.length === 0) return <p className="text-[13px] text-muted-foreground">No confidence components reported.</p>;
  return (
    <div className="space-y-3">
      {entries.map(([key, value]) => {
        const meta = CONFIDENCE_COMPONENTS[key];
        return <Meter key={key} label={meta?.label ?? humanize(key)} value={value} tone="primary" description={meta?.description} />;
      })}
    </div>
  );
}

export function ConfidencePanel({ quality }: { quality: Quality }) {
  return (
    <Panel
      title="Confidence decomposition"
      description="Report-level confidence is the importance-weighted mean over central claims — always shown with its parts."
      icon={CircleGauge}
      provisional={!quality.final}
    >
      <div className="flex flex-col items-center gap-6 sm:flex-row sm:items-start">
        <RingGauge label="Overall confidence" value={quality.confidence.overall} tone="primary" />
        <div className="w-full min-w-0 flex-1">
          <ConfidenceComponents components={quality.confidence.components} />
        </div>
      </div>
    </Panel>
  );
}

/* ------------------------------------------------------------ conflicts */

export function ConflictSummaryPanel({ quality }: { quality: Quality }) {
  const byType = Object.entries(quality.conflicts.by_type).filter(([, value]) => value > 0);
  const byResolution = Object.entries(quality.conflicts.by_resolution);
  const total = byType.reduce((sum, [, value]) => sum + value, 0);
  return (
    <Panel
      title="Conflict intelligence"
      description="Conflicting findings are classified before they are resolved; scope or period differences are never treated as genuine contradictions."
      icon={Split}
      provisional={!quality.final}
    >
      {total === 0 ? (
        <EmptyState title="No conflicts detected" description="Claims sharing a sub-question and entity did not contradict each other." className="py-6" />
      ) : (
        <div className="grid gap-6 md:grid-cols-2">
          <div>
            <p className="mb-2 text-xs font-medium text-muted-foreground">By class</p>
            <BarList
              title="Conflicts by class"
              items={byType
                .sort((a, b) => b[1] - a[1])
                .map(([type, value]) => ({ key: type, label: conflictTypeInfo(type).label, value, hint: conflictTypeInfo(type).description }))}
            />
          </div>
          <div>
            <p className="mb-2 text-xs font-medium text-muted-foreground">By resolution</p>
            <SegmentedBar
              title="Conflicts by resolution"
              segments={byResolution.map(([resolution, value]) => {
                const tone: Tone = resolutionInfo(resolution).tone;
                return { key: resolution, label: resolutionInfo(resolution).label, value, swatchClass: toneFill[tone] };
              })}
            />
          </div>
        </div>
      )}
    </Panel>
  );
}

/* ----------------------------------------------------------------- gaps */

export function GapList({ gaps, limit }: { gaps: readonly Gap[]; limit?: number }) {
  const sorted = [...gaps].sort((a, b) => b.priority - a.priority);
  const visible = limit ? sorted.slice(0, limit) : sorted;
  if (visible.length === 0) {
    return <EmptyState icon={<Puzzle />} title="No research gaps" description="Gaps appear when coverage, support, diversity or recency fall short." className="py-6" />;
  }
  return (
    <ul className="space-y-4">
      {visible.map((gap) => (
        <li key={gap.id} className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={gap.status === "addressed" || gap.status === "resolved" ? "success" : gap.priority >= GAP_PRIORITY_THRESHOLD ? "warning" : "neutral"}>
              {humanize(gap.status)}
            </Badge>
            {gap.followup_step_id ? <Badge tone="accent">Follow-up step {shortId(gap.followup_step_id)}</Badge> : null}
          </div>
          <Meter
            label={gap.description}
            value={gap.priority}
            valueLabel={`priority ${formatScore(gap.priority)}`}
            tone={gap.priority >= GAP_PRIORITY_THRESHOLD ? "warning" : "neutral"}
            threshold={GAP_PRIORITY_THRESHOLD}
          />
        </li>
      ))}
    </ul>
  );
}

export function GapPrioritizationPanel({ task, limit }: { task: TaskDetail; limit?: number }) {
  return (
    <Panel
      title="Gap prioritization"
      description={`priority = importance × (1 − coverage) × feasibility. Gaps at or above θ = ${GAP_PRIORITY_THRESHOLD} keep research going.`}
      icon={Puzzle}
    >
      <GapList gaps={task.gaps} {...(limit ? { limit } : {})} />
    </Panel>
  );
}

/* ------------------------------------------------------------- stopping */

export function BudgetMeters({ rows }: { rows: readonly BudgetRow[] }) {
  if (rows.length === 0) return <p className="text-[13px] text-muted-foreground">No budget snapshot reported.</p>;
  return (
    <div className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
      {rows.map((row) => {
        const ratio = row.used === null ? null : row.used / row.limit;
        const tone: Tone = ratio === null ? "neutral" : ratio > 1 ? "danger" : ratio >= 0.8 ? "warning" : "accent";
        return (
          <Meter
            key={row.key}
            label={row.label}
            value={row.used}
            max={row.limit}
            tone={tone}
            valueLabel={row.used === null ? `— / ${row.format(row.limit)}` : `${row.format(row.used)} / ${row.format(row.limit)}`}
          />
        );
      })}
    </div>
  );
}

export function StoppingPanel({ quality, task }: { quality: Quality | undefined; task: TaskDetail }) {
  const reason = quality?.stopping.reason ?? task.stop_reason;
  const info = stopReasonInfo(reason);
  const limits = quality && Object.keys(quality.stopping.limits).length > 0 ? quality.stopping.limits : task.budgets;
  const usage = quality && Object.keys(quality.stopping.budget_usage).length > 0 ? quality.stopping.budget_usage : task.budget_usage;
  return (
    <Panel title="Stopping intelligence" description="Why research stopped, and how much of each budget it used." icon={Square}>
      <div className="space-y-5">
        {reason ? (
          <div className="rounded-lg border border-border bg-surface-2 px-4 py-3">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={info.tone} dot>
                {info.label}
              </Badge>
              {task.termination ? (
                <Badge tone="outline" title={task.termination.limit ? `Budget: ${task.termination.limit}` : "Termination code"}>
                  {task.termination.code}
                </Badge>
              ) : null}
              <span className="font-mono text-[11px] text-subtle-foreground">{reason}</span>
            </div>
            {info.description ? <p className="mt-1.5 text-[13px] text-muted-foreground">{info.description}</p> : null}
          </div>
        ) : (
          <p className="text-[13px] text-muted-foreground">
            No stop reason yet — the router evaluates cancellation, runtime, budgets, completion criteria and new evidence after each round.
          </p>
        )}
        <BudgetMeters rows={budgetRows(limits, usage, task)} />
        <ModelUsage usage={task.budget_usage} />
      </div>
    </Panel>
  );
}

/** Tokens, model wall time and estimated cost of a live run (absent in deterministic mode). */
export function ModelUsage({ usage }: { usage: Record<string, unknown> }) {
  const calls = isNumber(usage.model_calls) ? usage.model_calls : 0;
  if (calls === 0) return null;
  const input = isNumber(usage.input_tokens) ? usage.input_tokens : 0;
  const output = isNumber(usage.output_tokens) ? usage.output_tokens : 0;
  const latency = isNumber(usage.model_latency_ms) ? usage.model_latency_ms : null;
  const unpriced = isNumber(usage.model_unpriced_calls) && usage.model_unpriced_calls > 0;
  const micro = isNumber(usage.model_cost_micro_usd) ? usage.model_cost_micro_usd : 0;
  const cost = unpriced ? "unpriced model" : `$${(micro / 1_000_000).toFixed(4)}`;
  const items: [string, string][] = [
    ["Model calls", formatNumber(calls)],
    ["Tokens in / out", `${formatNumber(input)} / ${formatNumber(output)}`],
    ["Model time", latency === null ? "—" : `${(latency / 1000).toFixed(1)} s (${formatNumber(Math.round(latency / calls))} ms per call)`],
    ["Estimated cost", cost],
  ];
  return (
    <dl aria-label="Model usage" className="grid grid-cols-2 gap-3 rounded-lg border border-border bg-surface-2 px-4 py-3 sm:grid-cols-4">
      {items.map(([label, value]) => (
        <div key={label}>
          <dt className="text-[11px] font-medium uppercase tracking-wide text-subtle-foreground">{label}</dt>
          <dd className="mt-0.5 text-[13px] font-medium tabular">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/* ------------------------------------------------------- plan evolution */

export function PlanEvolutionPanel({ task, events }: { task: TaskDetail; events: EventLog }) {
  const revisions = events.events.filter((event) => event.type === "plan.created" || event.type === "plan.revised");
  const stepsByVersion = new Map<number, number>();
  for (const step of task.steps) stepsByVersion.set(step.plan_version, (stepsByVersion.get(step.plan_version) ?? 0) + 1);
  const budget = task.budgets.max_plan_revisions;
  return (
    <Panel
      title="Plan evolution"
      description={`Plan revisions${isNumber(budget) ? ` (budget: ${formatNumber(budget)})` : ""} triggered by gaps; each revision is recorded as an event.`}
      icon={GitBranch}
    >
      {revisions.length === 0 && !task.plan ? (
        <EmptyState title="No plan yet" description="The planner runs after objective understanding." className="py-6" />
      ) : (
        <ol className="space-y-3">
          {revisions.map((event) => {
            const version = isNumber(event.payload.plan_version) ? event.payload.plan_version : null;
            const reason = typeof event.payload.reason === "string" ? event.payload.reason : null;
            return (
              <li key={event.seq} className="flex items-start gap-3">
                <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full border border-border bg-surface-2 font-mono text-[11px] font-semibold">
                  v{version ?? "?"}
                </span>
                <div className="min-w-0">
                  <p className="text-[13px] font-medium">{event.type === "plan.created" ? "Initial plan" : "Revision"}</p>
                  <p className="text-[13px] text-muted-foreground">
                    {[
                      reason,
                      version !== null && stepsByVersion.has(version) ? `${formatNumber(stepsByVersion.get(version))} steps` : null,
                    ]
                      .filter(Boolean)
                      .join(" · ") || "—"}
                  </p>
                </div>
              </li>
            );
          })}
          {revisions.length === 0 && task.plan ? (
            <li className="text-[13px] text-muted-foreground">Current plan v{task.plan.version}; revision events are loading from the stream.</li>
          ) : null}
        </ol>
      )}
    </Panel>
  );
}

/* ------------------------------------------------------ reproducibility */

function renderValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) return value.map(renderValue).join(", ");
  return Object.entries(value)
    .map(([key, inner]) => `${key}: ${renderValue(inner)}`)
    .join(" · ");
}

export function KeyValueList({ data }: { data: Record<string, unknown> }) {
  return (
    <dl className="divide-y divide-border text-[13px]">
      {Object.entries(data).map(([key, value]) => (
        <div key={key} className="grid gap-1 py-2 sm:grid-cols-[minmax(0,12rem)_1fr] sm:gap-4">
          <dt className="text-muted-foreground">{humanize(key)}</dt>
          <dd className="min-w-0 font-mono text-[12px] break-words text-foreground">{renderValue(value)}</dd>
        </div>
      ))}
    </dl>
  );
}

export function ReproducibilityPanel({ report, task }: { report: Report | undefined; task: TaskDetail }) {
  const metadata = report?.reproducibility;
  return (
    <Panel
      title="Reproducibility"
      description="Mode, budgets, usage, providers and models per role, prompt and tool versions, generation mode and application version."
      icon={FingerprintPattern}
    >
      {metadata && Object.keys(metadata).length > 0 ? (
        <KeyValueList data={{ generation_mode: report.generation_mode, ...metadata }} />
      ) : (
        <div className="space-y-3">
          <p className="text-[13px] text-muted-foreground">
            Full reproducibility metadata is attached to the report. Until then, this is the task&apos;s budget snapshot.
          </p>
          <KeyValueList data={{ mode: task.mode, generation_mode: task.generation_mode, ...task.budgets }} />
        </div>
      )}
    </Panel>
  );
}
