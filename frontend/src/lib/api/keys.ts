import type { DocumentFilters, HistoryFilters } from "./orbit";
import type { AnalyticsWindow } from "./schemas";

/**
 * Query keys. Everything about one research task lives under
 * `["research", "task", taskId, …]`, so data can never be shared between
 * tasks and one call invalidates or cancels a whole task.
 * Each identity gets its own QueryClient (see QueryScope), so keys need no user component.
 */
export const queryKeys = {
  me: () => ["me"] as const,
  health: () => ["system", "health"] as const,
  readiness: () => ["system", "ready"] as const,
  modes: () => ["system", "modes"] as const,
  systemStatus: () => ["system", "status"] as const,
  taskLists: () => ["research", "list"] as const,
  taskList: (filters: HistoryFilters) => ["research", "list", filters] as const,
  task: (taskId: string) => ["research", "task", taskId] as const,
  taskDetail: (taskId: string) => ["research", "task", taskId, "detail"] as const,
  report: (taskId: string) => ["research", "task", taskId, "report"] as const,
  quality: (taskId: string) => ["research", "task", taskId, "quality"] as const,
  provenance: (taskId: string, focus: string | null, depth: number) =>
    ["research", "task", taskId, "provenance", { focus, depth }] as const,
  provenanceAll: (taskId: string) => ["research", "task", taskId, "provenance"] as const,
  claims: (taskId: string) => ["research", "task", taskId, "claims"] as const,
  claim: (taskId: string, claimId: string) => ["research", "task", taskId, "claim", claimId] as const,
  claimAll: (taskId: string) => ["research", "task", taskId, "claim"] as const,
  evidence: (taskId: string) => ["research", "task", taskId, "evidence"] as const,
  conflicts: (taskId: string) => ["research", "task", taskId, "conflicts"] as const,
  events: (taskId: string) => ["research", "task", taskId, "events"] as const,
  documents: () => ["documents"] as const,
  documentList: (filters: DocumentFilters) => ["documents", "list", filters] as const,
  analytics: (window: AnalyticsWindow) => ["analytics", window] as const,
  analyticsAll: () => ["analytics"] as const,
  evaluations: () => ["evaluations"] as const,
};
