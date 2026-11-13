import { zodResolver } from "@hookform/resolvers/zod";
import { BookOpen, Check, FileText, Gauge, Globe, GraduationCap, Rocket, Telescope, Zap } from "lucide-react";
import { RadioGroup } from "radix-ui";
import { useId, useRef, useState } from "react";
import { Controller, useForm, useWatch } from "react-hook-form";
import { Link, useNavigate } from "react-router";

import { PageHeader } from "@/components/layout/PageHeader";
import { ErrorState, Notice } from "@/components/states/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { FieldError, Label, Switch, Textarea } from "@/components/ui/form";
import { fieldIssues, isApiError } from "@/lib/api/errors";
import { useCreateTask, useModes, useReadyDocuments } from "@/lib/api/queries";
import { formatDuration, formatNumber } from "@/lib/format";
import {
  issueMessage,
  NEW_RESEARCH_DEFAULTS,
  newResearchSchema,
  toCreateTaskRequest,
  type NewResearchInput,
  type NewResearchValues,
} from "@/lib/forms/research";
import { BUDGET_LABELS, MAX_DOCUMENT_IDS, MODES as DOCUMENTED_MODES, OBJECTIVE_MAX_LENGTH, withServerBudgets, type ModeBudget } from "@/lib/modes";
import { cn } from "@/lib/utils";

const MODE_ICONS = { quick: Zap, standard: Gauge, deep: Telescope } as const;

const EXAMPLES = [
  "Analyse the impact of artificial intelligence on India's employment market over the next five years. Compare opportunities and risks across IT, manufacturing, healthcare and education.",
  "Assess the evidence on four-day work weeks: productivity, wellbeing and retention outcomes from published trials since 2019.",
];

const BUDGET_ROWS: readonly (keyof ModeBudget)[] = [
  "max_plan_steps",
  "max_plan_revisions",
  "max_tool_calls",
  "max_model_calls",
  "max_followups",
  "max_followup_queries_per_round",
  "max_sources",
  "max_evidence",
  "max_claims_verified",
  "max_runtime_seconds",
  "max_report_words",
];

function formatBudget(key: keyof ModeBudget, value: number): string {
  return key === "max_runtime_seconds" ? formatDuration(value) : formatNumber(value);
}

const SOURCE_OPTIONS = [
  { key: "web", label: "Web", description: "Web search and SSRF-guarded page extraction.", icon: Globe },
  { key: "academic", label: "Academic", description: "Semantic Scholar and arXiv.", icon: GraduationCap },
  { key: "documents", label: "Your documents", description: "Hybrid retrieval over documents in this workspace.", icon: BookOpen },
] as const;

const RATE_LIMIT_COPY: Record<string, string> = {
  task_rate: "This workspace reached its limit of new research tasks per hour.",
  concurrent_task_limit: "Three tasks are already active in this workspace. Wait for one to finish or cancel it.",
  request_rate: "Too many requests. Slow down for a moment.",
};

function newIdempotencyKey(): string {
  return globalThis.crypto.randomUUID();
}

export function NewResearchPage() {
  const navigate = useNavigate();
  const create = useCreateTask();
  const documents = useReadyDocuments();
  const served = useModes();
  const modes = withServerBudgets(DOCUMENTED_MODES, served.data?.items);
  const budgetSource = served.data ? "enforced by this server" : "documented defaults";
  const objectiveId = useId();
  const hintId = `${objectiveId}-hint`;
  const errorId = `${objectiveId}-error`;
  // Same submission (same body) → same Idempotency-Key, so a retry cannot create a duplicate task.
  const submission = useRef<{ body: string; key: string } | null>(null);
  const [submitError, setSubmitError] = useState<unknown>(null);

  const form = useForm<NewResearchInput, unknown, NewResearchValues>({
    resolver: zodResolver(newResearchSchema),
    defaultValues: NEW_RESEARCH_DEFAULTS,
    mode: "onTouched",
  });
  const { register, control, handleSubmit, formState, setError, setValue } = form;
  const objective = useWatch({ control, name: "objective" });
  const documentsEnabled = useWatch({ control, name: "sources.documents" });
  const selectedDocuments = useWatch({ control, name: "document_ids" });
  const length = objective.trim().length;

  const submitValues = (values: NewResearchValues): void => {
    setSubmitError(null);
    const body = toCreateTaskRequest(values);
    const serialized = JSON.stringify(body);
    if (submission.current?.body !== serialized) submission.current = { body: serialized, key: newIdempotencyKey() };
    create.mutate(
      { body, idempotencyKey: submission.current.key },
      {
        onSuccess: (result) => {
          submission.current = null;
          void navigate(`/research/${result.task.id}`);
        },
        onError: (error) => {
          if (isApiError(error) && error.status === 422) {
            const issues = fieldIssues(error);
            let mapped = false;
            for (const [field, issue] of Object.entries(issues)) {
              if (field === "objective" || field === "document_ids" || field === "sources" || field === "mode") {
                setError(field, { type: "server", message: issueMessage(field, issue) });
                mapped = true;
              }
            }
            if (mapped) return;
          }
          setSubmitError(error);
        },
      },
    );
  };

  const rateLimit = isApiError(submitError) && submitError.status === 429 ? submitError : null;

  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader
        eyebrow="New research"
        title="What should ORBIT investigate?"
        description="ORBIT plans sub-questions, gathers and verifies evidence within a fixed budget, and writes a report where every statement links back to its sources."
      />
      <form onSubmit={(event) => void handleSubmit(submitValues)(event)} noValidate className="space-y-6" aria-label="New research">
        <Card>
          <CardHeader title="Objective" description="A specific question with scope (time, geography, sectors) produces a sharper plan." icon={<FileText />} />
          <CardContent className="space-y-3">
            <Label htmlFor={objectiveId} className="sr-only">
              Research objective
            </Label>
            <Textarea
              id={objectiveId}
              rows={6}
              placeholder="e.g. Compare the evidence on heat-pump adoption costs in the UK and Germany since 2020…"
              aria-invalid={formState.errors.objective ? true : undefined}
              aria-describedby={`${hintId}${formState.errors.objective ? ` ${errorId}` : ""}`}
              {...register("objective")}
            />
            <div className="flex flex-wrap items-start justify-between gap-2">
              <FieldError id={errorId}>{formState.errors.objective?.message}</FieldError>
              <p id={hintId} className={cn("ml-auto text-xs tabular", length > OBJECTIVE_MAX_LENGTH ? "text-danger-ink" : "text-subtle-foreground")}>
                {formatNumber(length)} / {formatNumber(OBJECTIVE_MAX_LENGTH)} characters
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs text-muted-foreground">Try:</span>
              {EXAMPLES.map((example, index) => (
                <button
                  key={example}
                  type="button"
                  className="rounded-full border border-border bg-surface-2 px-2.5 py-1 text-xs text-muted-foreground hover:border-border-strong hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                  onClick={() => {
                    setValue("objective", example, { shouldValidate: true, shouldDirty: true });
                  }}
                >
                  Example {index + 1}
                </button>
              ))}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader
            title="Research mode"
            description="Each mode maps to hard server-side budgets. The request cannot raise them; deployments may configure lower limits."
            icon={<Rocket />}
          />
          <CardContent className="space-y-5">
            <Controller
              control={control}
              name="mode"
              render={({ field }) => (
                <RadioGroup.Root
                  aria-label="Research mode"
                  value={field.value}
                  onValueChange={(value) => {
                    const match = modes.find((mode) => mode.mode === value);
                    if (match) field.onChange(match.mode);
                  }}
                  className="grid gap-3 md:grid-cols-3"
                >
                  {modes.map((mode) => {
                    const Icon = MODE_ICONS[mode.mode];
                    const checked = field.value === mode.mode;
                    return (
                      <RadioGroup.Item
                        key={mode.mode}
                        value={mode.mode}
                        aria-label={`${mode.label}: ${mode.tagline}`}
                        className={cn(
                          "relative flex h-full flex-col rounded-lg border p-4 text-left transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background focus-visible:outline-none",
                          checked ? "border-primary bg-primary/6 shadow-card" : "border-border bg-surface hover:border-border-strong",
                        )}
                      >
                        <span className="flex items-center justify-between">
                          <span className="flex items-center gap-2">
                            <span className={cn("flex size-8 items-center justify-center rounded-md border", checked ? "border-primary/30 bg-primary/10 text-primary-ink" : "border-border bg-surface-2 text-muted-foreground")}>
                              <Icon aria-hidden="true" className="size-4" />
                            </span>
                            <span>
                              <span className="block text-sm font-semibold">{mode.label}</span>
                              <span className="block text-xs text-muted-foreground">{mode.tagline}</span>
                            </span>
                          </span>
                          <span className={cn("flex size-5 items-center justify-center rounded-full border", checked ? "border-primary bg-primary text-primary-foreground" : "border-border-strong")}>
                            {checked ? <Check aria-hidden="true" className="size-3" /> : null}
                          </span>
                        </span>
                        <span className="mt-3 block text-[13px] leading-5 text-muted-foreground">{mode.description}</span>
                        <span className="mt-4 grid grid-cols-2 gap-x-3 gap-y-1.5 border-t border-border pt-3 text-xs">
                          {(["max_tool_calls", "max_followups", "max_sources", "max_claims_verified", "max_runtime_seconds", "max_report_words"] as const).map((key) => (
                            <span key={key} className="flex items-baseline justify-between gap-2">
                              <span className="text-muted-foreground">{BUDGET_LABELS[key]}</span>
                              <span className="font-medium text-foreground tabular">{formatBudget(key, mode.budget[key])}</span>
                            </span>
                          ))}
                        </span>
                        <span className="mt-3 text-xs text-muted-foreground">
                          Conflicts: <span className="text-foreground">{mode.conflictInvestigation}</span>
                        </span>
                      </RadioGroup.Item>
                    );
                  })}
                </RadioGroup.Root>
              )}
            />
            <details className="group rounded-lg border border-border bg-surface-2/60">
              <summary className="cursor-pointer list-none px-4 py-2.5 text-[13px] font-medium text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">
                Compare every budget <span className="text-muted-foreground">({budgetSource})</span>
              </summary>
              <div className="relative overflow-x-auto px-4 pb-4">
                <table className="w-full min-w-[480px] text-[13px]">
                  <caption className="sr-only">Mode budgets</caption>
                  <thead>
                    <tr className="border-b border-border text-left text-xs text-muted-foreground">
                      <th scope="col" className="py-2 font-medium">Limit</th>
                      {modes.map((mode) => (
                        <th key={mode.mode} scope="col" className="py-2 text-right font-medium">
                          {mode.label}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {BUDGET_ROWS.map((key) => (
                      <tr key={key} className="border-b border-border/60 last:border-0">
                        <th scope="row" className="py-1.5 text-left font-normal text-muted-foreground">
                          {BUDGET_LABELS[key]}
                        </th>
                        {modes.map((mode) => (
                          <td key={mode.mode} className="py-1.5 text-right tabular">
                            {formatBudget(key, mode.budget[key])}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          </CardContent>
        </Card>

        <Card>
          <CardHeader title="Sources" description="Tools are restricted to the sources you allow. At least one is required." icon={<Globe />} />
          <CardContent className="space-y-4">
            <div className="grid gap-3 md:grid-cols-3">
              {SOURCE_OPTIONS.map((option) => {
                const switchId = `${objectiveId}-source-${option.key}`;
                return (
                  <Controller
                    key={option.key}
                    control={control}
                    name={`sources.${option.key}`}
                    render={({ field }) => (
                      <div className="flex items-start gap-3 rounded-lg border border-border bg-surface px-4 py-3">
                        <option.icon aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                        <div className="min-w-0 flex-1">
                          <Label htmlFor={switchId}>{option.label}</Label>
                          <p className="mt-0.5 text-xs text-muted-foreground">{option.description}</p>
                        </div>
                        <Switch
                          id={switchId}
                          checked={field.value}
                          onCheckedChange={(checked) => {
                            field.onChange(checked);
                            void form.trigger("sources");
                          }}
                        />
                      </div>
                    )}
                  />
                );
              })}
            </div>
            <FieldError id={`${objectiveId}-sources-error`}>{formState.errors.sources?.message ?? formState.errors.sources?.root?.message}</FieldError>

            {documentsEnabled ? (
              <fieldset className="rounded-lg border border-border bg-surface-2/60 px-4 py-3">
                <legend className="px-1 text-[13px] font-medium">Limit to specific documents (optional)</legend>
                <p className="mb-3 text-xs text-muted-foreground">
                  Leave empty to search every ready document in the workspace. Up to {MAX_DOCUMENT_IDS}.
                </p>
                {documents.isPending ? <p className="text-xs text-muted-foreground">Loading documents…</p> : null}
                {documents.isError ? <ErrorState error={documents.error} title="Could not load documents" compact /> : null}
                {documents.data?.items.length === 0 ? (
                  <p className="text-xs text-muted-foreground">
                    No ready documents yet.{" "}
                    <Link to="/sources" className="font-medium text-primary-ink underline-offset-4 hover:underline">
                      Upload documents
                    </Link>
                  </p>
                ) : null}
                <Controller
                  control={control}
                  name="document_ids"
                  render={({ field }) => (
                    <ul className="grid max-h-56 gap-1.5 overflow-y-auto sm:grid-cols-2">
                      {documents.data?.items.map((doc) => {
                        const checked = field.value.includes(doc.id);
                        const checkboxId = `${objectiveId}-doc-${doc.id}`;
                        return (
                          <li key={doc.id}>
                            <label
                              htmlFor={checkboxId}
                              className={cn(
                                "flex cursor-pointer items-center gap-2.5 rounded-md border px-3 py-2 text-[13px]",
                                checked ? "border-primary/40 bg-primary/6" : "border-border bg-surface hover:border-border-strong",
                              )}
                            >
                              <input
                                id={checkboxId}
                                type="checkbox"
                                className="size-4 accent-[var(--color-primary)]"
                                checked={checked}
                                onChange={(event) => {
                                  field.onChange(event.target.checked ? [...field.value, doc.id] : field.value.filter((value) => value !== doc.id));
                                }}
                              />
                              <span className="truncate">{doc.title}</span>
                            </label>
                          </li>
                        );
                      })}
                    </ul>
                  )}
                />
                {selectedDocuments.length > 0 ? (
                  <p className="mt-2 text-xs text-muted-foreground">{formatNumber(selectedDocuments.length)} selected</p>
                ) : null}
                <FieldError id={`${objectiveId}-docs-error`}>{formState.errors.document_ids?.message}</FieldError>
              </fieldset>
            ) : null}
          </CardContent>
        </Card>

        {rateLimit ? (
          <Notice tone="warning" title="Rate limited">
            {RATE_LIMIT_COPY[rateLimit.issue ?? ""] ?? rateLimit.message}
            {rateLimit.retryAfterSeconds !== null ? ` Try again in ${formatDuration(rateLimit.retryAfterSeconds)}.` : ""}
          </Notice>
        ) : submitError ? (
          <ErrorState error={submitError} title="Could not start research" />
        ) : null}

        <div className="flex flex-col-reverse gap-3 sm:flex-row sm:items-center sm:justify-end">
          <p className="text-xs text-muted-foreground sm:mr-auto">
            Your objective{documentsEnabled ? " and document excerpts" : ""} may be sent to the configured model provider.
          </p>
          <Button type="submit" size="lg" disabled={create.isPending}>
            <Rocket /> {create.isPending ? "Starting…" : "Start research"}
          </Button>
        </div>
      </form>
    </div>
  );
}
