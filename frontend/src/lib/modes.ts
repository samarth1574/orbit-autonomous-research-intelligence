import type { ResearchMode } from "@/lib/api/schemas";

/**
 * Documented default budgets per mode (docs/research-engine.md §5.1).
 *
 * These are the fallback when `GET /api/research/modes` is unavailable. When
 * it answers, the UI shows the server's numbers (see `withServerBudgets`), and
 * a running task always shows its own server-side `budgets` snapshot.
 */
export interface ModeBudget {
  max_plan_steps: number;
  max_plan_revisions: number;
  max_tool_calls: number;
  max_model_calls: number;
  max_followups: number;
  max_followup_queries_per_round: number;
  max_sources: number;
  max_evidence: number;
  max_claims_verified: number;
  max_runtime_seconds: number;
  max_report_words: number;
}

export interface ModeInfo {
  mode: ResearchMode;
  label: string;
  tagline: string;
  description: string;
  conflictInvestigation: string;
  completionThreshold: number;
  budget: ModeBudget;
}

export const MODES: readonly ModeInfo[] = [
  {
    mode: "quick",
    label: "Quick",
    tagline: "Fast orientation",
    description: "A compact plan with one follow-up round. Good for scoping a question before a deeper run.",
    conflictInvestigation: "Detect only",
    completionThreshold: 0.6,
    budget: {
      max_plan_steps: 4,
      max_plan_revisions: 0,
      max_tool_calls: 12,
      max_model_calls: 30,
      max_followups: 1,
      max_followup_queries_per_round: 3,
      max_sources: 10,
      max_evidence: 40,
      max_claims_verified: 10,
      max_runtime_seconds: 180,
      max_report_words: 1500,
    },
  },
  {
    mode: "standard",
    label: "Standard",
    tagline: "Balanced coverage",
    description: "Balanced source diversity, two follow-up rounds and standard verification of important claims.",
    conflictInvestigation: "Detect + classify",
    completionThreshold: 0.7,
    budget: {
      max_plan_steps: 6,
      max_plan_revisions: 1,
      max_tool_calls: 30,
      max_model_calls: 70,
      max_followups: 2,
      max_followup_queries_per_round: 4,
      max_sources: 25,
      max_evidence: 120,
      max_claims_verified: 25,
      max_runtime_seconds: 600,
      max_report_words: 3500,
    },
  },
  {
    mode: "deep",
    label: "Deep",
    tagline: "Exhaustive investigation",
    description: "More iterations, wider source diversity, follow-up on unresolved conflicts and stronger verification.",
    conflictInvestigation: "Detect + classify + follow-up",
    completionThreshold: 0.7,
    budget: {
      max_plan_steps: 10,
      max_plan_revisions: 2,
      max_tool_calls: 60,
      max_model_calls: 140,
      max_followups: 4,
      max_followup_queries_per_round: 6,
      max_sources: 50,
      max_evidence: 250,
      max_claims_verified: 60,
      max_runtime_seconds: 1500,
      max_report_words: 7000,
    },
  },
];

function isBudgetKey(budget: ModeBudget, key: string): key is keyof ModeBudget {
  return Object.hasOwn(budget, key);
}

/**
 * Overlays the budgets the server reports onto the documented mode table.
 * Only finite numbers for known keys are taken; anything else keeps the default.
 */
export function withServerBudgets(
  modes: readonly ModeInfo[],
  server: readonly { mode: ResearchMode; budgets: Record<string, unknown> }[] | undefined,
): readonly ModeInfo[] {
  if (!server) return modes;
  return modes.map((info) => {
    const reported = server.find((entry) => entry.mode === info.mode)?.budgets;
    if (!reported) return info;
    const budget: ModeBudget = { ...info.budget };
    for (const [key, value] of Object.entries(reported)) {
      if (isBudgetKey(budget, key) && typeof value === "number" && Number.isFinite(value)) budget[key] = value;
    }
    const threshold = reported.completion_threshold;
    return {
      ...info,
      budget,
      completionThreshold: typeof threshold === "number" && Number.isFinite(threshold) ? threshold : info.completionThreshold,
    };
  });
}

export function modeInfo(mode: ResearchMode): ModeInfo {
  const info = MODES.find((candidate) => candidate.mode === mode);
  if (!info) throw new Error(`Unknown research mode: ${mode}`);
  return info;
}

/** Labels for budget keys, used for both the documented table and live snapshots. */
export const BUDGET_LABELS: Record<string, string> = {
  max_plan_steps: "Plan steps",
  max_plan_revisions: "Plan revisions",
  max_tool_calls: "Tool calls",
  max_model_calls: "Model calls",
  max_followups: "Follow-up rounds",
  max_followup_queries_per_round: "Queries per follow-up",
  max_sources: "Sources",
  max_evidence: "Evidence items",
  max_claims_verified: "Claims verified",
  max_runtime_seconds: "Runtime",
  max_report_words: "Report words",
};

/** Maps a budget limit key to the matching `budget_usage` key. */
export const USAGE_KEY_FOR_BUDGET: Record<string, string> = {
  max_plan_revisions: "plan_revisions",
  max_tool_calls: "tool_calls",
  max_model_calls: "model_calls",
  max_followups: "followup_rounds",
  max_sources: "sources",
  max_evidence: "evidence",
  max_claims_verified: "claims_verified",
  max_runtime_seconds: "runtime_seconds",
};

/** Objective limits. The API accepts 10–4000 chars, the engine ≤ 2000; the stricter bound wins. */
export const OBJECTIVE_MIN_LENGTH = 10;
export const OBJECTIVE_MAX_LENGTH = 2000;
export const MAX_DOCUMENT_IDS = 50;
export const GAP_PRIORITY_THRESHOLD = 0.35;
