import { CircleCheck, FileText, ShieldCheck, ShieldX, TriangleExclamationPoint } from "lucide-react";
import { useMemo } from "react";

import { EmptyState, ErrorState, LoadingState, Notice } from "@/components/states/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { isReportNotReady } from "@/lib/api/orbit";
import { useReport } from "@/lib/api/queries";
import type { Citation, CitationCounters, Report, TaskStatus, ValidationStatus } from "@/lib/api/schemas";
import { formatDateTime, formatNumber, humanize } from "@/lib/format";
import { guardrailStatusInfo, sourceKindInfo } from "@/lib/labels";
import { cn } from "@/lib/utils";

import { GenerationModeBadge } from "./badges";
import { ExportButtons } from "./ExportButtons";
import { SafeMarkdown } from "./Markdown";

function notReadyCopy(status: TaskStatus): { title: string; description: string } {
  switch (status) {
    case "queued":
    case "running":
      return { title: "Report in progress", description: "The report is synthesized after verification and citation validation. It appears here automatically." };
    case "cancelling":
    case "cancelled":
      return { title: "No report for cancelled research", description: "Cancelled tasks keep their evidence and events, but no report is generated." };
    case "failed":
      return { title: "No report", description: "The task ended before a report passed generation. The stop reason explains why." };
    case "completed":
      return { title: "Report not available", description: "The API reports that no report exists for this task yet." };
  }
}

function ReportBody({ report, taskId, onCitationSelect }: { report: Report; taskId: string; onCitationSelect: (citation: Citation) => void }) {
  const byLabel = useMemo(() => new Map(report.citations.map((citation) => [citation.label, citation])), [report.citations]);
  const handlers = useMemo(
    () => ({
      labels: new Set(byLabel.keys()),
      brokenLabels: new Set(report.citations.filter((c) => c.validation_status !== "valid").map((c) => c.label)),
      onSelect: (label: string) => {
        const citation = byLabel.get(label);
        if (citation) onCitationSelect(citation);
      },
    }),
    [byLabel, onCitationSelect, report.citations],
  );
  const failedChecks = report.guardrails.checks.filter((check) => guardrailStatusInfo(check.status).tone === "danger");
  const rejected = report.status === "rejected" || !report.guardrails.passed;
  const validation = validationInfo(report.guardrails.status, rejected);
  const counters = report.guardrails.metadata.citations;
  const warnings = report.guardrails.warnings;

  return (
    <div className="space-y-5">
      <Card>
        <div className="flex flex-col gap-4 px-5 py-5 md:flex-row md:items-start md:justify-between">
          <div className="min-w-0 space-y-2">
            <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Research report · v{report.version}</p>
            <h2 className="text-xl font-semibold tracking-tight text-balance">{report.title}</h2>
            <div className="flex flex-wrap items-center gap-2">
              <GenerationModeBadge mode={report.generation_mode} showLive />
              {report.citation_validated ? (
                <Badge tone="success">
                  <CircleCheck aria-hidden="true" /> Citations validated
                </Badge>
              ) : (
                <Badge tone="danger">
                  <TriangleExclamationPoint aria-hidden="true" /> Citations not validated
                </Badge>
              )}
              <Badge tone={validation.tone}>
                {validation.tone === "danger" ? <ShieldX aria-hidden="true" /> : <ShieldCheck aria-hidden="true" />} {validation.label}
              </Badge>
              <span className="text-xs text-muted-foreground">
                {formatNumber(report.word_count)} words · {formatNumber(report.citations.length)} citations · {formatDateTime(report.created_at)}
              </span>
            </div>
          </div>
          <ExportButtons
            taskId={taskId}
            disabled={rejected}
            disabledReason="Exports are disabled: this report did not pass validation, and the API refuses to export it."
          />
        </div>
      </Card>

      {report.generation_mode === "deterministic" ? (
        <Notice tone="warning" title="Deterministic demo — not real research">
          This report was produced by the deterministic provider and fixture tools. It demonstrates the pipeline and is reproducible, but its content is not a real research finding.
        </Notice>
      ) : null}
      {rejected ? (
        <Notice tone="danger" title="Blocked by validation">
          Kept for inspection only; it cannot be exported. Failed checks: {failedChecks.map((check) => humanize(check.name)).join(", ") || "see the guardrail list"}.
        </Notice>
      ) : warnings.length > 0 ? (
        <Notice tone="warning" title="Validated with warnings">
          {warnings.map((warning) => `${humanize(warning.check)}: ${warning.detail}`).join(" · ")}
        </Notice>
      ) : null}
      {counters ? <CitationIntegrity counters={counters} repaired={report.guardrails.repaired} /> : null}

      <div className="grid gap-5 lg:grid-cols-[220px_minmax(0,1fr)]">
        <nav aria-label="Report sections" className="hidden lg:block">
          <ol className="sticky top-20 space-y-0.5 border-l border-border text-[13px]">
            {report.sections.map((section) => (
              <li key={section.key}>
                <a
                  href={`#section-${section.key}`}
                  className="-ml-px block border-l border-transparent py-1 pl-3 text-muted-foreground hover:border-border-strong hover:text-foreground"
                >
                  {section.heading}
                </a>
              </li>
            ))}
            <li>
              <a href="#citation-registry" className="-ml-px block border-l border-transparent py-1 pl-3 text-muted-foreground hover:text-foreground">
                Citation registry
              </a>
            </li>
          </ol>
        </nav>

        <article className="min-w-0 rounded-lg border border-border bg-surface px-5 py-6 shadow-card sm:px-8">
          {report.sections.map((section) => (
            <section key={section.key} id={`section-${section.key}`} aria-labelledby={`heading-${section.key}`} className="scroll-mt-24 [&+section]:mt-9">
              <h2 id={`heading-${section.key}`} className="mb-3 text-lg font-semibold tracking-tight">
                {section.heading}
              </h2>
              <SafeMarkdown markdown={section.markdown} citations={handlers} />
            </section>
          ))}

          <section id="citation-registry" aria-labelledby="citation-registry-heading" className="mt-10 scroll-mt-24 border-t border-border pt-6">
            <h2 id="citation-registry-heading" className="mb-1 text-lg font-semibold tracking-tight">
              Citation registry
            </h2>
            <p className="mb-4 text-[13px] text-muted-foreground">Backend-minted citations. Each resolves citation → evidence → source.</p>
            {report.citations.length === 0 ? (
              <p className="text-[13px] text-muted-foreground">This report has no citations.</p>
            ) : (
              <ol className="space-y-1">
                {report.citations.map((citation) => {
                  const kind = sourceKindInfo(citation.source.kind);
                  const valid = citation.validation_status === "valid";
                  return (
                    <li key={citation.label}>
                      <button
                        type="button"
                        onClick={() => {
                          onCitationSelect(citation);
                        }}
                        className="flex w-full items-start gap-3 rounded-md px-2 py-2 text-left hover:bg-surface-2 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                      >
                        <span
                          className={cn(
                            "mt-0.5 inline-flex min-w-7 justify-center rounded-[5px] border px-1 font-mono text-[11px] font-semibold",
                            valid ? "border-primary/30 bg-primary/8 text-primary-ink" : "border-danger/40 bg-danger/10 text-danger-ink",
                          )}
                        >
                          {citation.label}
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="block text-[13px] font-medium text-foreground">{citation.source.title}</span>
                          <span className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                            <span>{kind.label}</span>
                            <span aria-hidden="true">·</span>
                            <span>{humanize(citation.section_key ?? citation.section_keys[0] ?? "report")}</span>
                            {!valid ? <Badge tone="danger">{humanize(citation.validation_status)}</Badge> : null}
                          </span>
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ol>
            )}
          </section>
        </article>
      </div>

      {report.guardrails.checks.length > 0 ? (
        <Card>
          <CardHeader
            title="Guardrail checks"
            description="Backend validation run after synthesis. A failed critical check blocks the report and its exports; a warning is reported but does not block."
            icon={<ShieldCheck />}
          />
          <CardContent>
            <ul className="divide-y divide-border">
              {report.guardrails.checks.map((check) => {
                const info = guardrailStatusInfo(check.status);
                return (
                  <li key={check.name} className="flex flex-col gap-1 py-2 sm:flex-row sm:items-center sm:justify-between">
                    <span className="flex min-w-0 flex-wrap items-center gap-2 text-[13px] text-foreground">
                      {humanize(check.name)}
                      {check.stage ? <span className="text-xs text-muted-foreground">{humanize(check.stage)}</span> : null}
                      {check.severity === "warning" ? <Badge tone="neutral">Warning-level</Badge> : null}
                    </span>
                    <span className="flex items-center gap-2">
                      {check.detail ? <span className="text-xs text-muted-foreground">{check.detail}</span> : null}
                      <Badge tone={info.tone} dot>
                        {info.label}
                      </Badge>
                    </span>
                  </li>
                );
              })}
            </ul>
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}

function validationInfo(status: ValidationStatus | null, rejected: boolean): { label: string; tone: "success" | "warning" | "danger" } {
  if (rejected || status === "BLOCKED") return { label: "Validation: blocked", tone: "danger" };
  if (status === "WARNING") return { label: "Validation: warnings", tone: "warning" };
  return { label: status === "VALID" ? "Validation: valid" : "Guardrails passed", tone: "success" };
}

function CitationIntegrity({ counters, repaired }: { counters: CitationCounters; repaired: boolean }) {
  const items: { label: string; value: number; bad: boolean }[] = [
    { label: "Citations", value: counters.total, bad: counters.total === 0 },
    { label: "Valid", value: counters.valid, bad: false },
    { label: "Invalid", value: counters.invalid, bad: counters.invalid > 0 },
    { label: "Orphan", value: counters.orphan, bad: counters.orphan > 0 },
    { label: "Unsupported", value: counters.unsupported, bad: counters.unsupported > 0 },
  ];
  return (
    <section aria-label="Citation integrity" className="rounded-lg border border-border bg-surface px-4 py-3 shadow-card">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-[13px] font-semibold">Citation integrity</h3>
        <p className="text-xs text-muted-foreground">
          Re-checked citation → evidence → source → task → workspace after synthesis{repaired ? " · passed after one repair" : ""}.
        </p>
      </div>
      <dl className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-5">
        {items.map((item) => (
          <div key={item.label} className="rounded-md bg-surface-2 px-3 py-2">
            <dt className="text-xs text-muted-foreground">{item.label}</dt>
            <dd className={cn("text-base font-semibold tabular", item.bad ? "text-danger-ink" : "text-foreground")}>{formatNumber(item.value)}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

export function ReportViewer({
  taskId,
  status,
  onCitationSelect,
}: {
  taskId: string;
  status: TaskStatus;
  onCitationSelect: (citation: Citation) => void;
}) {
  const report = useReport(taskId);
  if (report.isPending) return <LoadingState label="Loading report" rows={8} />;
  if (report.isError) {
    if (isReportNotReady(report.error)) {
      const copy = notReadyCopy(status);
      return (
        <Card>
          <EmptyState icon={<FileText />} title={copy.title} description={copy.description} />
        </Card>
      );
    }
    return (
      <ErrorState
        error={report.error}
        title="Could not load the report"
        onRetry={() => {
          void report.refetch();
        }}
      />
    );
  }
  return <ReportBody report={report.data} taskId={taskId} onCitationSelect={onCitationSelect} />;
}
