/** Test-only fixtures shaped like docs/api-design.md responses. */
import type { TaskDetail, TaskSummary } from "@/lib/api/schemas";

export function taskSummary(overrides: Partial<TaskSummary> = {}): TaskSummary {
  return {
    id: "task-a",
    title: "AI and employment in India",
    objective: "Analyse the impact of AI on India's employment market over the next five years.",
    mode: "standard",
    status: "completed",
    phase: null,
    generation_mode: "live",
    stop_reason: "completion_criteria_met",
    counts: { sources: 4, evidence: 9, claims: 5, verified_claims: 3, conflicts: 1 },
    created_at: "2026-11-13T10:00:00Z",
    started_at: "2026-11-13T10:00:05Z",
    completed_at: "2026-11-13T10:08:00Z",
    ...overrides,
  };
}

export function taskDetail(overrides: Partial<TaskDetail> = {}): TaskDetail {
  return {
    ...taskSummary(),
    budgets: { max_tool_calls: 30, max_sources: 25, max_runtime_seconds: 600 },
    budget_usage: { tool_calls: 12, sources: 4 },
    options: { web: true, academic: true, documents: false },
    plan: {
      version: 1,
      title: "Plan",
      sub_questions: [{ id: "q1", text: "Which sectors are most exposed?" }],
      completion_criteria: [],
    },
    steps: [],
    gaps: [],
    last_event_seq: 4,
    error: null,
    termination: { code: "COMPLETION_CRITERIA_MET", stop_reason: "completion_criteria_met", limit: null, terminal: true },
    ...overrides,
  };
}

export const emptyPage = { items: [], next_cursor: null };

export const quality = {
  final: true,
  coverage: { sub_questions_total: 1, answered: 1, partial: 0, unanswered: 0, ratio: 1 },
  source_diversity: {},
  source_quality: {},
  verification: { verified: 3 },
  conflicts: { by_type: {}, by_resolution: {} },
  confidence: { overall: 0.7, components: {} },
  stopping: { reason: "completion_criteria_met", budget_usage: {}, limits: {} },
  generation_mode: "live",
};

export const analytics = {
  window: "30d",
  totals: { tasks_created: 0, tasks_completed: 0, sources_collected: 0, claims_verified: 0, conflicts_detected: 0 },
  activity: [],
  by_mode: {},
  sample_size: 0,
  low_sample: true,
};
