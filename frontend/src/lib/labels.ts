import { humanize } from "@/lib/format";

export type Tone = "neutral" | "primary" | "accent" | "success" | "warning" | "danger" | "info";

export interface LabelInfo {
  label: string;
  tone: Tone;
  description?: string;
}

function lookup(table: Record<string, LabelInfo>, value: string | null | undefined, fallbackTone: Tone = "neutral"): LabelInfo {
  if (!value) return { label: "—", tone: "neutral" };
  return table[value] ?? { label: humanize(value), tone: fallbackTone };
}

const TASK_STATUS: Record<string, LabelInfo> = {
  queued: { label: "Queued", tone: "neutral", description: "Waiting for a worker to claim the job." },
  running: { label: "Running", tone: "primary", description: "The research graph is executing." },
  cancelling: { label: "Cancelling", tone: "warning", description: "Stopping at the next node boundary; partial state is kept." },
  cancelled: { label: "Cancelled", tone: "neutral", description: "Stopped on request. Evidence and events are kept; no report is generated." },
  completed: { label: "Completed", tone: "success", description: "Finished with a report that passed guardrails." },
  failed: { label: "Failed", tone: "danger", description: "Ended with an error. See the stop reason for details." },
};
export const taskStatusInfo = (status: string | null | undefined): LabelInfo => lookup(TASK_STATUS, status);
export const ACTIVE_STATUSES: readonly string[] = ["queued", "running", "cancelling"];
export const TERMINAL_STATUSES: readonly string[] = ["completed", "failed", "cancelled"];
export const isActiveStatus = (status: string | null | undefined): boolean => !!status && ACTIVE_STATUSES.includes(status);

const STOP_REASONS: Record<string, LabelInfo> = {
  completion_criteria_met: {
    label: "Completion criteria met",
    tone: "success",
    description: "Every sub-question reached the coverage threshold and no gap remained above the priority threshold.",
  },
  "budget_exhausted:max_tool_calls": { label: "Tool-call budget exhausted", tone: "warning", description: "The mode's tool-call limit was reached." },
  "budget_exhausted:max_followups": { label: "Follow-up budget exhausted", tone: "warning", description: "All follow-up rounds for this mode were used." },
  "budget_exhausted:max_sources": { label: "Source budget exhausted", tone: "warning", description: "The maximum number of sources was collected." },
  "budget_exhausted:max_evidence": { label: "Evidence budget exhausted", tone: "warning", description: "The maximum number of evidence items was collected." },
  "budget_exhausted:max_model_calls": { label: "Model-call budget exhausted", tone: "warning", description: "The model-call limit was reached." },
  runtime_exceeded: { label: "Runtime limit reached", tone: "warning", description: "80% of the runtime budget was used; the remaining time went to wrap-up." },
  no_new_evidence: { label: "No new evidence", tone: "info", description: "The last round added no new evidence, or every candidate query was a duplicate." },
  cancelled: { label: "Cancelled", tone: "neutral", description: "Cancelled on request." },
  provider_unavailable: { label: "Provider unavailable", tone: "danger", description: "A model provider failed after retries. Nothing was marked verified because of it." },
  guardrail_failed: { label: "Guardrails failed", tone: "danger", description: "The report failed guardrail validation twice and was rejected." },
  plan_invalid: { label: "Plan invalid", tone: "danger", description: "The planner could not produce a valid plan within the revision budget." },
  input_rejected: { label: "Input rejected", tone: "danger", description: "The objective failed validation." },
  worker_lost: { label: "Worker lost", tone: "danger", description: "The worker stopped mid-run; in-flight resume is not supported yet." },
  internal_error: { label: "Internal error", tone: "danger", description: "An unexpected error occurred. The request ID helps correlate server logs." },
};
export const stopReasonInfo = (reason: string | null | undefined): LabelInfo => lookup(STOP_REASONS, reason, "info");

const VERIFICATION: Record<string, LabelInfo> = {
  verified: { label: "Verified", tone: "success", description: "≥ 2 independent supporting sources, or one primary source for a direct claim, and no credible refutation." },
  partially_supported: { label: "Partially supported", tone: "info", description: "Support covers part of the claim, or only one medium-quality source." },
  contradicted: { label: "Contradicted", tone: "danger", description: "Credible refutation of at least comparable quality, or an unresolved genuine conflict." },
  insufficient_evidence: { label: "Insufficient evidence", tone: "warning", description: "No supporting item after evaluation." },
  unable_to_verify: { label: "Unable to verify", tone: "warning", description: "The verifier was unavailable or failed." },
  unverified: { label: "Unverified", tone: "neutral", description: "Not evaluated within the verification budget." },
};
export const verificationInfo = (status: string | null | undefined): LabelInfo => lookup(VERIFICATION, status);
export const VERIFICATION_ORDER: readonly string[] = [
  "verified",
  "partially_supported",
  "contradicted",
  "insufficient_evidence",
  "unable_to_verify",
  "unverified",
];

const CONFLICT_TYPES: Record<string, LabelInfo> = {
  lexical: { label: "Lexical", tone: "neutral", description: "Different wording, same meaning." },
  semantic: { label: "Semantic", tone: "info", description: "Different meaning about the same proposition." },
  numeric: { label: "Numeric", tone: "warning", description: "Values differ beyond tolerance; period, scope and method are checked first." },
  temporal: { label: "Temporal", tone: "info", description: "Different reporting periods or dates." },
  scope: { label: "Scope", tone: "info", description: "Different population, geography, sector or definition." },
  methodological: { label: "Methodological", tone: "warning", description: "Different methods or assumptions." },
  genuine: { label: "Genuine contradiction", tone: "danger", description: "Same scope, period and measure; incompatible findings." },
  genuine_contradiction: { label: "Genuine contradiction", tone: "danger", description: "Same scope, period and measure; incompatible findings." },
};
export const conflictTypeInfo = (type: string | null | undefined): LabelInfo => lookup(CONFLICT_TYPES, type);

const RESOLUTIONS: Record<string, LabelInfo> = {
  resolved: { label: "Resolved", tone: "success" },
  partially_resolved: { label: "Partially resolved", tone: "info" },
  unresolved: { label: "Unresolved", tone: "danger" },
  not_a_true_conflict: { label: "Not a true conflict", tone: "neutral" },
};
export const resolutionInfo = (value: string | null | undefined): LabelInfo => lookup(RESOLUTIONS, value);

const IMPORTANCE: Record<string, LabelInfo> = {
  central: { label: "Central", tone: "primary" },
  supporting: { label: "Supporting", tone: "info" },
  peripheral: { label: "Peripheral", tone: "neutral" },
  critical: { label: "Critical", tone: "primary" },
  high: { label: "High", tone: "primary" },
  medium: { label: "Medium", tone: "info" },
  low: { label: "Low", tone: "neutral" },
};
export const importanceInfo = (value: string | null | undefined): LabelInfo => lookup(IMPORTANCE, value);

const RELATIONS: Record<string, LabelInfo> = {
  supports: { label: "Supports", tone: "success" },
  refutes: { label: "Refutes", tone: "danger" },
  context: { label: "Context", tone: "neutral" },
};
export const relationInfo = (value: string | null | undefined): LabelInfo => lookup(RELATIONS, value);

const DOCUMENT_STATUS: Record<string, LabelInfo> = {
  pending: { label: "Pending", tone: "neutral", description: "Queued for ingestion." },
  processing: { label: "Processing", tone: "primary", description: "Extracting, chunking and embedding." },
  ready: { label: "Ready", tone: "success", description: "Searchable by research tasks." },
  failed: { label: "Failed", tone: "danger", description: "Ingestion failed with a safe error code." },
};
export const documentStatusInfo = (value: string | null | undefined): LabelInfo => lookup(DOCUMENT_STATUS, value);

const STEP_STATUS: Record<string, LabelInfo> = {
  pending: { label: "Pending", tone: "neutral" },
  running: { label: "Running", tone: "primary" },
  completed: { label: "Completed", tone: "success" },
  skipped: { label: "Skipped", tone: "warning" },
  failed: { label: "Failed", tone: "danger" },
  ok: { label: "OK", tone: "success" },
  error: { label: "Error", tone: "danger" },
  timeout: { label: "Timeout", tone: "warning" },
  blocked: { label: "Blocked", tone: "danger" },
};
export const stepStatusInfo = (value: string | null | undefined): LabelInfo => lookup(STEP_STATUS, value);

const GUARDRAIL_STATUS: Record<string, LabelInfo> = {
  passed: { label: "Passed", tone: "success" },
  pass: { label: "Passed", tone: "success" },
  ok: { label: "Passed", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  fail: { label: "Failed", tone: "danger" },
  warning: { label: "Warning", tone: "warning" },
  skipped: { label: "Skipped", tone: "neutral" },
};
export const guardrailStatusInfo = (value: string | null | undefined): LabelInfo => lookup(GUARDRAIL_STATUS, value);

const EVAL_STATUS: Record<string, LabelInfo> = {
  passed: { label: "Passed", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  skipped: { label: "Skipped", tone: "neutral" },
  blocked: { label: "Blocked", tone: "warning" },
  running: { label: "Running", tone: "primary" },
};
export const evaluationStatusInfo = (value: string | null | undefined): LabelInfo => lookup(EVAL_STATUS, value);

const SOURCE_KINDS: Record<string, LabelInfo> = {
  web_page: { label: "Web page", tone: "info" },
  academic_paper: { label: "Academic paper", tone: "accent" },
  document: { label: "Your document", tone: "primary" },
};
export const sourceKindInfo = (value: string | null | undefined): LabelInfo => lookup(SOURCE_KINDS, value);

export const CONFIDENCE_COMPONENTS: Record<string, { label: string; description: string }> = {
  evidence_strength: { label: "Evidence strength", description: "Quality-weighted support minus refutation." },
  source_quality: { label: "Source quality", description: "Mean quality of supporting sources." },
  source_independence: { label: "Source independence", description: "Distinct publishers among supporting sources." },
  consistency: { label: "Consistency", description: "1 − penalty from unresolved conflicts." },
  recency: { label: "Recency", description: "Fit to the objective's timeframe." },
  verification: { label: "Verification", description: "Mapped from the verification state." },
};
