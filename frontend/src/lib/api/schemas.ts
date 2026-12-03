/**
 * Zod schemas mirroring docs/api-design.md. Every response is validated before
 * it reaches the UI. Structural fields the contract fixes (ids, statuses,
 * modes, counts) are strict; open vocabularies the docs do not pin down
 * consistently (evidence types, importance levels, provenance kinds, metric
 * objects) are accepted as strings or records and labelled defensively.
 * See API_ASSUMPTIONS.md for every judgement call.
 */
import { z } from "zod";

const id = z.string().min(1);
const timestamp = z.string().min(1);
const nullableTimestamp = timestamp.nullable().default(null);
const nullableString = z.string().nullable().default(null);
const count = z.number().int().nonnegative();
const unknownRecord = z.record(z.string(), z.unknown());
const numberRecord = z.record(z.string(), z.number());
/** Citation labels are backend-assigned (`1`, `2`, …); accept numbers and normalise to strings. */
const citationLabel = z.union([z.string(), z.number()]).transform((value) => String(value));

export const researchModeSchema = z.enum(["quick", "standard", "deep"]);
export type ResearchMode = z.infer<typeof researchModeSchema>;

export const taskStatusSchema = z.enum(["queued", "running", "cancelling", "cancelled", "completed", "failed"]);
export type TaskStatus = z.infer<typeof taskStatusSchema>;

export const generationModeSchema = z.enum(["live", "deterministic"]);
export type GenerationMode = z.infer<typeof generationModeSchema>;

export function pageSchema<T extends z.ZodType>(item: T) {
  return z.object({ items: z.array(item), next_cursor: z.string().nullable().default(null) });
}
export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

/* ----------------------------------------------------------------- identity */

export const meSchema = z.object({
  user: z.object({
    id,
    display_name: nullableString,
    email: nullableString,
    avatar_url: nullableString,
  }),
  workspace: z.object({ id, name: z.string(), role: z.string() }),
  auth: z.object({ provider: z.enum(["clerk", "dev"]) }),
});
export type Me = z.infer<typeof meSchema>;

export const healthSchema = z.object({ status: z.string(), service: z.string(), version: z.string() });

/** `GET /api/system/status`: component states and counts only (no hosts, URLs or keys). */
export const systemStatusSchema = z.object({
  version: z.string(),
  environment: z.string(),
  auth_mode: z.enum(["clerk", "dev", "clerk+dev"]),
  workspace_id: id,
  database: z.enum(["ok", "unavailable"]),
  persistence: z.object({
    engine: z.string(),
    vector_extension: z.enum(["ok", "missing", "unavailable"]),
    checkpoints: z.enum(["ok", "missing", "unavailable"]),
  }),
  worker: z.object({
    status: z.enum(["online", "stale", "offline", "unavailable"]),
    workers: count,
    last_seen_seconds: z.number().nullable(),
    queued_jobs: count,
    running_jobs: count,
    oldest_queued_seconds: z.number().nullable(),
  }),
  research: z.object({
    generation_mode: generationModeSchema,
    llm_provider: z.string(),
    embedding_provider: z.string(),
    embedding_model: nullableString,
    embedding_dimensions: count,
    reranker: z.string(),
    web_search: z.enum(["configured", "not_configured"]),
    academic_search: z.boolean(),
  }),
  // Older APIs did not report OCR; treat that as unknown rather than failing the card.
  ocr: z
    .object({
      engine: z.enum(["tesseract", "none"]),
      status: z.enum(["ok", "unavailable", "disabled"]),
      version: nullableString,
      languages: z.string(),
    })
    .nullable()
    .default(null),
  guardrails: z.object({ validator_version: z.string(), prompt_version: z.string(), exports_require_validation: z.boolean() }),
});
export type SystemStatus = z.infer<typeof systemStatusSchema>;

/** `GET /api/research/modes`: the budgets this deployment enforces per mode. */
export const modeListSchema = z.object({
  items: z.array(z.object({ mode: researchModeSchema, budgets: z.record(z.string(), z.unknown()) })),
});
export type ModeList = z.infer<typeof modeListSchema>;
export type Health = z.infer<typeof healthSchema>;

export const readinessSchema = z.object({
  status: z.enum(["ready", "not_ready"]),
  checks: z.record(z.string(), z.string()),
});
export type Readiness = z.infer<typeof readinessSchema>;

/* -------------------------------------------------------------------- tasks */

export const taskCountsSchema = z.object({
  sources: count,
  evidence: count,
  claims: count,
  verified_claims: count,
  conflicts: count,
});
export type TaskCounts = z.infer<typeof taskCountsSchema>;

export const taskSummarySchema = z.object({
  id,
  title: nullableString,
  objective: z.string(),
  mode: researchModeSchema,
  status: taskStatusSchema,
  /** Graph phase while running (planning … finalizing); null otherwise. */
  phase: nullableString,
  generation_mode: generationModeSchema,
  stop_reason: nullableString,
  counts: taskCountsSchema,
  created_at: timestamp,
  started_at: nullableTimestamp,
  completed_at: nullableTimestamp,
});
export type TaskSummary = z.infer<typeof taskSummarySchema>;
export const taskPageSchema = pageSchema(taskSummarySchema);

const subQuestionSchema = z
  .union([z.string(), z.object({ id: z.string().nullish(), text: z.string() })])
  .transform((value) => (typeof value === "string" ? { id: null, text: value } : { id: value.id ?? null, text: value.text }));

const completionCriterionSchema = z
  .union([z.string(), z.record(z.string(), z.unknown())])
  .transform((value) => {
    if (typeof value === "string") return { sub_question_id: null, criterion: value };
    const pick = (key: string): string | null => {
      const candidate = value[key];
      return typeof candidate === "string" && candidate ? candidate : null;
    };
    return {
      sub_question_id: pick("sub_question_id"),
      criterion: pick("criterion") ?? pick("text") ?? pick("description") ?? "",
    };
  });

export const planSchema = z.object({
  version: z.number().int(),
  title: nullableString,
  sub_questions: z.array(subQuestionSchema).default([]),
  completion_criteria: z.array(completionCriterionSchema).default([]),
});
export type Plan = z.infer<typeof planSchema>;

export const stepSchema = z.object({
  id,
  plan_version: z.number().int(),
  ordinal: z.number().int(),
  kind: z.string(),
  question: z.string(),
  tool: nullableString,
  status: z.string(),
  started_at: nullableTimestamp,
  completed_at: nullableTimestamp,
});
export type Step = z.infer<typeof stepSchema>;

export const gapSchema = z.object({
  id,
  description: z.string(),
  priority: z.number(),
  status: z.string(),
  followup_step_id: nullableString,
});
export type Gap = z.infer<typeof gapSchema>;

export const taskOptionsSchema = z.object({
  web: z.boolean().optional(),
  academic: z.boolean().optional(),
  documents: z.boolean().optional(),
  document_ids: z.array(id).optional(),
});

export const taskDetailSchema = taskSummarySchema.extend({
  budgets: unknownRecord.default({}),
  budget_usage: unknownRecord.default({}),
  options: taskOptionsSchema.default({}),
  plan: planSchema.nullable().default(null),
  steps: z.array(stepSchema).default([]),
  gaps: z.array(gapSchema).default([]),
  last_event_seq: z.number().int().nonnegative().default(0),
  error: z.object({ code: z.string(), message: z.string() }).nullable().default(null),
  /** Stable termination code (e.g. TOOL_LIMIT) derived from the stop reason by the API. */
  termination: z
    .object({ code: z.string(), stop_reason: z.string(), limit: nullableString, terminal: z.boolean() })
    .nullable()
    .default(null),
});
export type TaskDetail = z.infer<typeof taskDetailSchema>;

export const createTaskRequestSchema = z.object({
  objective: z.string(),
  mode: researchModeSchema,
  sources: z.object({ web: z.boolean(), academic: z.boolean(), documents: z.boolean() }),
  document_ids: z.array(id).optional(),
});
export type CreateTaskRequest = z.infer<typeof createTaskRequestSchema>;

export const createTaskResponseSchema = z.object({
  task: taskSummarySchema,
  links: z.object({ self: z.string(), stream: z.string(), report: z.string() }).partial().default({}),
});
export type CreateTaskResponse = z.infer<typeof createTaskResponseSchema>;

/* ----------------------------------------------------------------- evidence */

export const evidenceSourceSchema = z.object({
  id,
  kind: z.string(),
  title: z.string(),
  url: nullableString,
  publisher: nullableString,
  published_at: nullableString,
  availability: z.string().default("available"),
});
export type EvidenceSource = z.infer<typeof evidenceSourceSchema>;

export const evidenceItemSchema = z.object({
  id,
  evidence_type: z.string(),
  content: z.string(),
  locator: unknownRecord.nullable().default(null),
  retrieved_at: nullableTimestamp,
  step_id: nullableString,
  source: evidenceSourceSchema,
});
export type EvidenceItem = z.infer<typeof evidenceItemSchema>;
export const evidencePageSchema = pageSchema(evidenceItemSchema);

/* ------------------------------------------------------------------- claims */

/** Accepts `{overall, components}` or a flat `{overall, evidence_strength, …}` record. */
const nestedConfidenceSchema = z.object({
  overall: z.number().nullable(),
  components: z.record(z.string(), z.number().nullable()),
});
const flatConfidenceSchema = z.record(z.string(), z.number().nullable()).transform((flat) => {
  const components: Record<string, number | null> = {};
  let overall: number | null = null;
  for (const [key, value] of Object.entries(flat)) {
    if (key === "overall") overall = value;
    else components[key] = value;
  }
  return { overall, components };
});
export const confidenceSchema = z.union([nestedConfidenceSchema, flatConfidenceSchema]);
export type Confidence = z.infer<typeof confidenceSchema>;

export const claimSummarySchema = z.object({
  id,
  text: z.string(),
  claim_type: z.string(),
  importance: z.string(),
  verification_status: z.string(),
  confidence: confidenceSchema.nullable().default(null),
  citation_labels: z.array(citationLabel).default([]),
});
export type ClaimSummary = z.infer<typeof claimSummarySchema>;
export const claimPageSchema = pageSchema(claimSummarySchema);

export const claimDetailSchema = claimSummarySchema.extend({
  evidence: z
    .array(
      z.object({
        relation: z.string(),
        strength: z.number().nullable().default(null),
        rationale: nullableString,
        evidence: evidenceItemSchema,
      }),
    )
    .default([]),
  verifications: z
    .array(
      z.object({
        status: z.string(),
        method: z.string(),
        generation_mode: generationModeSchema,
        rationale: nullableString,
        created_at: nullableTimestamp,
      }),
    )
    .default([]),
  conflicts: z
    .array(z.object({ id, conflict_type: z.string(), resolution: z.string(), summary: nullableString }))
    .default([]),
  provenance_path: z.array(z.string()).default([]),
  /** Report sections that state this claim. */
  report_section_keys: z.array(z.string()).default([]),
});
export type ClaimDetail = z.infer<typeof claimDetailSchema>;

/* ---------------------------------------------------------------- conflicts */

export const conflictSchema = z.object({
  id,
  conflict_type: z.string(),
  resolution: z.string(),
  severity: nullableString,
  summary: nullableString,
  claim_ids: z.array(id).default([]),
  members: z
    .array(z.object({ claim_id: id, evidence_id: nullableString, position: nullableString }))
    .default([]),
  analysis: unknownRecord.nullable().default(null),
});
export type Conflict = z.infer<typeof conflictSchema>;

/** `/conflicts` is documented as `200` without saying "page": accept a bare array or `{items}`. */
export const conflictListSchema = z
  .union([z.array(conflictSchema), z.object({ items: z.array(conflictSchema) })])
  .transform((value) => (Array.isArray(value) ? value : value.items));

/* ------------------------------------------------------------------- report */

export const claimRefSchema = z.object({
  label: z.string(),
  claim_id: id,
  status: z.string(),
  line: z.number().int().nonnegative(),
  citations: z.array(citationLabel).default([]),
});
export type ClaimRef = z.infer<typeof claimRefSchema>;

export const reportSectionSchema = z.object({
  key: z.string(),
  heading: z.string(),
  markdown: z.string(),
  citation_labels: z.array(citationLabel).default([]),
  /** Claims this section states (backend-rendered `[C#]` references). */
  claim_refs: z.array(claimRefSchema).default([]),
});
export type ReportSection = z.infer<typeof reportSectionSchema>;

export const citationSchema = z.object({
  label: citationLabel,
  evidence_id: id,
  claim_id: nullableString,
  section_key: nullableString,
  section_keys: z.array(z.string()).default([]),
  validation_status: z.string(),
  source: z.object({
    id,
    kind: z.string(),
    title: z.string(),
    url: nullableString,
    availability: z.string().default("available"),
  }),
});
export type Citation = z.infer<typeof citationSchema>;

export const validationStatusSchema = z.enum(["VALID", "WARNING", "BLOCKED"]);
export type ValidationStatus = z.infer<typeof validationStatusSchema>;

const guardrailFindingSchema = z.object({
  check: z.string(),
  stage: z.string(),
  detail: z.string(),
  items: z.array(z.unknown()).default([]),
});

const citationCountersSchema = z.object({
  total: count,
  valid: count,
  invalid: count,
  orphan: count,
  unsupported: count,
  unresolved_markers: count.default(0),
  malformed_markers: count.default(0),
  source_unavailable: count.default(0),
});
export type CitationCounters = z.infer<typeof citationCountersSchema>;

/** Output of the backend validation pipeline (validator v2; older reports only have passed/checks). */
export const guardrailsSchema = z.object({
  passed: z.boolean(),
  status: validationStatusSchema.nullable().default(null),
  checks: z
    .array(
      z.object({
        name: z.string(),
        status: z.string(),
        detail: nullableString,
        stage: nullableString,
        severity: z.enum(["critical", "warning"]).nullable().default(null),
        executed: z.boolean().default(true),
        count: z.number().int().nullable().default(null),
      }),
    )
    .default([]),
  violations: z.array(guardrailFindingSchema).default([]),
  warnings: z.array(guardrailFindingSchema).default([]),
  reasons: z.array(z.string()).default([]),
  repaired: z.boolean().default(false),
  metadata: z
    .object({
      attempt: z.number().int().optional(),
      citations: citationCountersSchema.optional(),
      checks: z.object({ total: count, passed: count, failed: count, skipped: count }).optional(),
    })
    .default({}),
});
export type Guardrails = z.infer<typeof guardrailsSchema>;

export const reportSchema = z.object({
  id,
  version: z.number().int(),
  /** research-engine §6: `validated` or `rejected` (optional in api-design.md). */
  status: z.string().nullable().default(null),
  title: z.string(),
  sections: z.array(reportSectionSchema),
  citations: z.array(citationSchema).default([]),
  citation_validated: z.boolean(),
  guardrails: guardrailsSchema.default({ passed: false, status: null, checks: [], violations: [], warnings: [], reasons: [], repaired: false, metadata: {} }),
  reproducibility: unknownRecord.default({}),
  generation_mode: generationModeSchema,
  word_count: count,
  created_at: timestamp,
});
export type Report = z.infer<typeof reportSchema>;

/* ------------------------------------------------------------------ quality */

export const qualitySchema = z.object({
  final: z.boolean(),
  coverage: z.object({
    sub_questions_total: count,
    answered: count,
    partial: count,
    unanswered: count,
    ratio: z.number().nullable(),
    /** Optional per-sub-question breakdown (`{q1: 0.8}` or `{q1: {score: 0.8, …}}`). */
    per_question: z.record(z.string(), z.unknown()).nullable().default(null),
  }),
  source_diversity: unknownRecord.default({}),
  source_quality: unknownRecord.default({}),
  verification: numberRecord.default({}),
  conflicts: z
    .object({ by_type: numberRecord.default({}), by_resolution: numberRecord.default({}) })
    .default({ by_type: {}, by_resolution: {} }),
  confidence: z
    .object({ overall: z.number().nullable(), components: z.record(z.string(), z.number().nullable()).default({}) })
    .default({ overall: null, components: {} }),
  stopping: z
    .object({ reason: nullableString, budget_usage: unknownRecord.default({}), limits: unknownRecord.default({}) })
    .default({ reason: null, budget_usage: {}, limits: {} }),
  generation_mode: generationModeSchema,
});
export type Quality = z.infer<typeof qualitySchema>;

/* --------------------------------------------------------------- provenance */

export const provenanceNodeSchema = z.object({
  id: z.string(),
  kind: z.string(),
  ref_id: nullableString,
  ref_key: nullableString,
  label: z.string(),
  attributes: unknownRecord.nullable().default(null),
});
export type ProvenanceNode = z.infer<typeof provenanceNodeSchema>;

export const provenanceEdgeSchema = z.object({ id: z.string(), from: z.string(), to: z.string(), kind: z.string() });
export type ProvenanceEdge = z.infer<typeof provenanceEdgeSchema>;

export const provenanceGraphSchema = z.object({
  nodes: z.array(provenanceNodeSchema),
  edges: z.array(provenanceEdgeSchema),
  truncated: z.boolean().default(false),
});
export type ProvenanceGraph = z.infer<typeof provenanceGraphSchema>;

/* ---------------------------------------------------------------- documents */

export const documentStatusSchema = z.enum(["pending", "processing", "ready", "failed"]);
export type DocumentStatus = z.infer<typeof documentStatusSchema>;

export const ocrSummarySchema = z.object({
  engine: z.string(),
  pages: z.array(z.number().int()),
  mean_confidence: z.number().nullable(),
  low_confidence_pages: z.array(z.number().int()),
});
export type OcrSummary = z.infer<typeof ocrSummarySchema>;

export const documentSchema = z.object({
  id,
  title: z.string(),
  original_filename: z.string(),
  media_type: z.string(),
  size_bytes: count,
  status: documentStatusSchema,
  error_code: nullableString,
  page_count: z.number().int().nullable().default(null),
  chunk_count: z.number().int().nullable().default(null),
  source_id: nullableString,
  created_at: timestamp,
  updated_at: nullableTimestamp,
  ocr: ocrSummarySchema.nullable().default(null),
});
export type OrbitDocument = z.infer<typeof documentSchema>;
export const documentPageSchema = pageSchema(documentSchema);
export const uploadDocumentResponseSchema = z.object({ document: documentSchema });

/* ---------------------------------------------------- analytics, evaluation */

export const analyticsWindowSchema = z.enum(["7d", "30d", "90d"]);
export type AnalyticsWindow = z.infer<typeof analyticsWindowSchema>;

export const analyticsOverviewSchema = z.object({
  window: z.string(),
  totals: z.object({
    tasks_created: count,
    tasks_completed: count,
    sources_collected: count,
    claims_verified: count,
    conflicts_detected: count,
  }),
  activity: z.array(z.object({ date: z.string(), tasks_created: count, tasks_completed: count })).default([]),
  /** Assumed `{quick: n, standard: n, deep: n}`; an object per mode is reduced to its `tasks_created`. */
  by_mode: z
    .record(z.string(), z.union([count, z.looseObject({ tasks_created: count.optional() })]))
    .default({})
    .transform((value) => {
      const result: Record<string, number> = {};
      for (const [mode, entry] of Object.entries(value)) {
        result[mode] = typeof entry === "number" ? entry : (entry.tasks_created ?? 0);
      }
      return result;
    }),
  sample_size: count,
  low_sample: z.boolean(),
});
export type AnalyticsOverview = z.infer<typeof analyticsOverviewSchema>;

export const evaluationSummarySchema = z.object({
  suites: z.array(
    z.object({
      suite: z.string(),
      latest: z
        .object({
          status: z.string(),
          generation_mode: generationModeSchema,
          metrics: unknownRecord.default({}),
          thresholds: unknownRecord.default({}),
          dataset_version: z.string(),
          code_version: z.string(),
          completed_at: nullableTimestamp,
        })
        .nullable()
        .default(null),
    }),
  ),
  live: z.object({ status: z.enum(["passed", "failed", "skipped", "blocked"]), reason: nullableString }),
});
export type EvaluationSummary = z.infer<typeof evaluationSummarySchema>;

/* ------------------------------------------------------------------- events */

export const researchEventSchema = z.object({
  seq: z.number().int().nonnegative(),
  task_id: z.string(),
  type: z.string().min(1),
  created_at: timestamp,
  payload: unknownRecord.default({}),
});
export type ResearchEvent = z.infer<typeof researchEventSchema>;

export const TERMINAL_EVENT_TYPES: readonly string[] = ["task.completed", "task.failed", "task.cancelled"];
export const isTerminalEventType = (type: string): boolean => TERMINAL_EVENT_TYPES.includes(type);
