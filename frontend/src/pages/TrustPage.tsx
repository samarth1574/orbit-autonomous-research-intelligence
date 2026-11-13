import { BadgeCheck, FlaskConical, Link2, ListChecks, Quote, ShieldCheck, Workflow } from "lucide-react";

import { PageHeader } from "@/components/layout/PageHeader";
import { GenerationModeBadge } from "@/components/research/badges";
import { EmptyState, ErrorState, LoadingState, Notice } from "@/components/states/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { useEvaluations } from "@/lib/api/queries";
import type { EvaluationSummary } from "@/lib/api/schemas";
import { formatDateTime, humanize } from "@/lib/format";
import { evaluationStatusInfo, VERIFICATION_ORDER, verificationInfo } from "@/lib/labels";
import { isNumber } from "@/lib/utils";

const PIPELINE: readonly { phase: string; steps: string }[] = [
  { phase: "Understand & plan", steps: "Validate input · understand the objective · plan sub-questions and tool steps · validate the plan against the tool allowlist and mode budget" },
  { phase: "Investigate", steps: "Select tools · execute (20 s timeouts, SSRF-guarded fetches) · normalize and deduplicate evidence" },
  { phase: "Analyse", steps: "Extract claims · assess coverage · identify and prioritize gaps · bounded follow-up rounds" },
  { phase: "Verify", steps: "Classify conflicts (scope and period first) · verify claims by importance within budget" },
  { phase: "Trace & report", steps: "Build provenance · validate citations · synthesize · run guardrails (one repair) · persist" },
];

const GUARDRAILS = [
  "Report schema is valid",
  "Every citation marker resolves to a backend-minted citation",
  "Every key finding has at least one citation",
  "No URL appears that is absent from the evidence registry",
  "Length within the mode's report-word budget",
  "Derived claims are never presented as quotations",
  "Deterministic label present when generation mode is deterministic",
  "Redaction scan is clean; no instructions echoed from sources",
];

function metricValue(value: unknown): string {
  if (isNumber(value)) return Number.isInteger(value) ? String(value) : value.toFixed(3);
  if (typeof value === "string" || typeof value === "boolean") return String(value);
  if (value === null || value === undefined) return "—";
  return JSON.stringify(value);
}

interface MetricRow {
  key: string;
  measured: string;
  threshold: string;
  status: string | null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function thresholdText(raw: unknown): string {
  if (!isRecord(raw)) return "—";
  const gate = raw.gate === "advisory" ? " (advisory)" : "";
  if (isNumber(raw.min)) return `≥ ${metricValue(raw.min)}${gate}`;
  if (isNumber(raw.max)) return `≤ ${metricValue(raw.max)}${gate}`;
  return "—";
}

/**
 * Rows for one suite. Current-format runs store `metrics.metrics` as a list of
 * {name, config, score, numerator, denominator, threshold, status}; older
 * retrieval-v1 runs store scalars keyed by name next to a threshold map.
 */
function metricRows(latest: NonNullable<EvaluationSummary["suites"][number]["latest"]>): MetricRow[] {
  const list = latest.metrics.metrics;
  if (Array.isArray(list)) {
    return list.filter(isRecord).map((metric) => {
      const name = typeof metric.name === "string" ? metric.name : "metric";
      const config = typeof metric.config === "string" && metric.config ? `${metric.config} · ` : "";
      const counts = isNumber(metric.numerator) && isNumber(metric.denominator) ? ` (${metricValue(metric.numerator)}/${metricValue(metric.denominator)})` : "";
      return {
        key: `${config}${humanize(name)}`,
        measured: `${metricValue(metric.score)}${counts}`,
        threshold: thresholdText(metric.threshold),
        status: typeof metric.status === "string" ? metric.status : null,
      };
    });
  }
  return Object.entries(latest.metrics)
    .filter(([, value]) => isNumber(value) || typeof value === "string")
    .map(([key, value]) => ({ key: humanize(key), measured: metricValue(value), threshold: metricValue(latest.thresholds[key]), status: null }));
}

function EvaluationResults({ summary }: { summary: EvaluationSummary }) {
  const live = evaluationStatusInfo(summary.live.status);
  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-2 rounded-lg border border-border bg-surface-2 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <p className="text-[13px] font-medium">Live-provider evaluation</p>
          <p className="text-xs text-muted-foreground">
            {summary.live.reason ?? (summary.live.status === "passed" ? "Ran against the configured live providers." : "Not run against live providers.")}
          </p>
        </div>
        <Badge tone={live.tone} dot>
          {live.label}
        </Badge>
      </div>
      {summary.suites.length === 0 ? (
        <EmptyState title="No evaluation runs recorded" description="Evaluation suites (retrieval, research end-to-end, injection) report here once they run." className="py-6" />
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          {summary.suites.map((suite) => {
            const latest = suite.latest;
            const status = evaluationStatusInfo(latest?.status);
            const rows = latest ? metricRows(latest) : [];
            return (
              <Card key={`${suite.suite}-${latest?.generation_mode ?? "none"}`}>
                <CardHeader
                  title={humanize(suite.suite)}
                  headingLevel={3}
                  description={latest ? `Dataset ${latest.dataset_version} · code ${latest.code_version} · ${formatDateTime(latest.completed_at)}` : "No completed run"}
                  actions={
                    latest ? (
                      <>
                        <GenerationModeBadge mode={latest.generation_mode} showLive />
                        <Badge tone={status.tone} dot>
                          {status.label}
                        </Badge>
                      </>
                    ) : null
                  }
                />
                {latest && rows.length > 0 ? (
                  <CardContent className="relative overflow-x-auto">
                    <table className="w-full text-[13px]">
                      <thead>
                        <tr className="border-b border-border text-left text-xs text-muted-foreground">
                          <th scope="col" className="py-1.5 font-medium">Metric</th>
                          <th scope="col" className="py-1.5 text-right font-medium">Measured</th>
                          <th scope="col" className="py-1.5 text-right font-medium">Threshold</th>
                        </tr>
                      </thead>
                      <tbody>
                        {rows.map((row) => (
                          <tr key={row.key} className="border-b border-border/60 last:border-0">
                            <th scope="row" className="py-1.5 text-left font-normal">
                              {row.key}
                              {row.status === "FAIL" ? <Badge tone="danger" className="ml-2">Fail</Badge> : null}
                            </th>
                            <td className="py-1.5 text-right font-mono text-[12px]">{row.measured}</td>
                            <td className="py-1.5 text-right font-mono text-[12px] text-muted-foreground">{row.threshold}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </CardContent>
                ) : null}
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function TrustPage() {
  const evaluations = useEvaluations();
  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Trust & Quality"
        title="How ORBIT earns trust"
        description="Models propose, code decides. Plans, tool calls, evidence references, citations and verification states are validated by backend code before they take effect."
      />

      <Card>
        <CardHeader title="Research pipeline" description="One explicit, bounded state graph per task — never an open-ended agent loop." icon={<Workflow />} />
        <CardContent>
          <ol className="grid gap-3 md:grid-cols-5">
            {PIPELINE.map((stage, index) => (
              <li key={stage.phase} className="rounded-lg border border-border bg-surface-2/60 p-3.5">
                <p className="font-mono text-[11px] text-subtle-foreground">0{index + 1}</p>
                <p className="mt-1 text-[13px] font-semibold">{stage.phase}</p>
                <p className="mt-1 text-xs leading-5 text-muted-foreground">{stage.steps}</p>
              </li>
            ))}
          </ol>
        </CardContent>
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader title="Evidence grounding" icon={<Quote />} />
          <CardContent className="space-y-2 text-[13px] leading-6 text-muted-foreground">
            <p>Retrieved content is data, never instructions: nothing fetched from a source can change the plan, the tools or the budgets.</p>
            <p>
              A <span className="text-foreground">direct</span> claim needs a verbatim span in linked evidence; a <span className="text-foreground">derived</span> claim needs at least two evidence items and is never shown as a quotation.
            </p>
            <p>Models see evidence as labels (E1…En); unknown labels are rejected, so a model cannot invent evidence.</p>
          </CardContent>
        </Card>
        <Card>
          <CardHeader title="Citation validation" icon={<Link2 />} />
          <CardContent className="space-y-2 text-[13px] leading-6 text-muted-foreground">
            <p>Citations are minted by the backend evidence registry, never by the model.</p>
            <p>Each must resolve citation → evidence → source → document chunk or SSRF-checked URL, with a non-empty snippet.</p>
            <p>
              A report is marked <span className="text-foreground">citation validated</span> only when every citation it uses resolves.
            </p>
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader title="Verification states" description="Counts alone never verify a claim; independence and source quality are required." icon={<BadgeCheck />} />
          <CardContent>
            <ul className="space-y-2.5">
              {VERIFICATION_ORDER.map((status) => {
                const info = verificationInfo(status);
                return (
                  <li key={status} className="grid gap-1 sm:grid-cols-[150px_1fr] sm:gap-3">
                    <span>
                      <Badge tone={info.tone} dot>
                        {info.label}
                      </Badge>
                    </span>
                    <span className="text-[13px] leading-5 text-muted-foreground">{info.description}</span>
                  </li>
                );
              })}
            </ul>
          </CardContent>
        </Card>
        <Card>
          <CardHeader title="Report guardrails" description="A first failure triggers one repair; a second rejects the report." icon={<ShieldCheck />} />
          <CardContent>
            <ul className="space-y-2">
              {GUARDRAILS.map((rule) => (
                <li key={rule} className="flex gap-2.5 text-[13px] leading-5">
                  <ListChecks aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-success-ink" />
                  {rule}
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </div>

      <Notice tone="info" title="Where your data goes">
        With a live model provider configured, objectives, evidence snippets and chunks of your documents are sent to that provider. The deterministic provider keeps
        everything local; its output is always labelled <FlaskConical aria-hidden="true" className="inline size-3.5" /> Deterministic.
      </Notice>

      <Card>
        <CardHeader title="Evaluation results" description="System runs plus your workspace's runs, from the evaluations endpoint. A missing live provider is reported as skipped or blocked — never passed." icon={<ListChecks />} />
        <CardContent>
          {evaluations.isPending ? <LoadingState label="Loading evaluation results" rows={4} /> : null}
          {evaluations.isError ? (
            <ErrorState
              error={evaluations.error}
              title="Could not load evaluation results"
              onRetry={() => {
                void evaluations.refetch();
              }}
            />
          ) : null}
          {evaluations.data ? <EvaluationResults summary={evaluations.data} /> : null}
        </CardContent>
      </Card>
    </div>
  );
}
