import { skipToken, useQuery, useQueryClient, type QueryClient, type QueryKey } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";

import { useApi } from "./context";
import { EMPTY_EVENT_LOG, mergeEvent, type EventLog } from "./events";
import { queryKeys } from "./keys";
import type { ResearchEvent, TaskDetail, TaskStatus } from "./schemas";
import { runEventStream, type StreamState } from "./stream";

type Resource = "detail" | "report" | "quality" | "claims" | "claim" | "evidence" | "conflicts" | "provenance" | "lists" | "analytics";

const ALL_TASK_RESOURCES: readonly Resource[] = [
  "detail",
  "report",
  "quality",
  "claims",
  "claim",
  "evidence",
  "conflicts",
  "provenance",
  "lists",
  "analytics",
];

/** Which cached resources an event makes stale. */
const EVENT_RESOURCES: Record<string, readonly Resource[]> = {
  "task.started": ["detail", "lists"],
  "plan.created": ["detail"],
  "plan.revised": ["detail"],
  "step.started": ["detail"],
  "step.completed": ["detail"],
  "tool.called": ["detail"],
  "evidence.added": ["detail", "evidence", "quality"],
  "claim.extracted": ["detail", "claims", "quality"],
  "gap.identified": ["detail", "quality"],
  "followup.started": ["detail"],
  "conflict.detected": ["detail", "conflicts", "quality", "claim"],
  "claim.verified": ["detail", "claims", "claim", "quality"],
  "report.generated": ["report", "quality", "provenance"],
  "guardrail.failed": ["report"],
  "task.completed": ALL_TASK_RESOURCES,
  "task.failed": ALL_TASK_RESOURCES,
  "task.cancelled": ALL_TASK_RESOURCES,
};

const STATUS_FROM_EVENT: Record<string, TaskStatus> = {
  "task.started": "running",
  "task.completed": "completed",
  "task.failed": "failed",
  "task.cancelled": "cancelled",
};

function resourceKey(taskId: string, resource: Resource): QueryKey {
  switch (resource) {
    case "detail":
      return queryKeys.taskDetail(taskId);
    case "report":
      return queryKeys.report(taskId);
    case "quality":
      return queryKeys.quality(taskId);
    case "claims":
      return queryKeys.claims(taskId);
    case "claim":
      return queryKeys.claimAll(taskId);
    case "evidence":
      return queryKeys.evidence(taskId);
    case "conflicts":
      return queryKeys.conflicts(taskId);
    case "provenance":
      return queryKeys.provenanceAll(taskId);
    case "lists":
      return queryKeys.taskLists();
    case "analytics":
      return queryKeys.analyticsAll();
  }
}

/** Batches invalidations so a burst of events causes one refetch per resource. */
function createInvalidationScheduler(queryClient: QueryClient, taskId: string, delayMs = 400) {
  const pending = new Set<Resource>();
  let timer: ReturnType<typeof setTimeout> | null = null;
  const flush = (): void => {
    timer = null;
    for (const resource of pending) void queryClient.invalidateQueries({ queryKey: resourceKey(taskId, resource) });
    pending.clear();
  };
  return {
    add(resources: readonly Resource[]): void {
      for (const resource of resources) pending.add(resource);
      timer ??= setTimeout(flush, delayMs);
    },
    cancel(): void {
      if (timer) clearTimeout(timer);
      timer = null;
      pending.clear();
    },
  };
}

function patchTaskStatus(queryClient: QueryClient, taskId: string, event: ResearchEvent): void {
  const status = STATUS_FROM_EVENT[event.type];
  if (!status) return;
  const stopReason = typeof event.payload.stop_reason === "string" ? event.payload.stop_reason : null;
  queryClient.setQueryData<TaskDetail>(queryKeys.taskDetail(taskId), (old) =>
    old ? { ...old, status, stop_reason: stopReason ?? old.stop_reason } : old,
  );
}

/** The task's event log as merged into the Query cache by {@link useResearchStream}. */
export function useEventLog(taskId: string): EventLog {
  const query = useQuery<EventLog>({
    queryKey: queryKeys.events(taskId),
    queryFn: skipToken,
    staleTime: Number.POSITIVE_INFINITY,
    gcTime: 30 * 60_000,
  });
  return query.data ?? EMPTY_EVENT_LOG;
}

const IDLE_STATE: StreamState = { phase: "connecting", attempt: 0, error: null, retryInMs: null };

export interface ResearchStreamResult {
  state: StreamState;
  retry: () => void;
}

/**
 * Subscribes to a task's SSE stream while the component is mounted, merging
 * events into the Query cache (`["research","task",id,"events"]`) and
 * invalidating affected resources. Resumes from the cached `Last-Event-ID`,
 * aborts on unmount or task switch, and does not reconnect after a terminal event.
 *
 * `knownSeq` is the task's `last_event_seq` at load time: replayed events up to
 * it are already reflected in REST data and do not trigger refetches.
 */
export function useResearchStream(taskId: string, options: { enabled: boolean; knownSeq: number }): ResearchStreamResult {
  const api = useApi();
  const queryClient = useQueryClient();
  const [state, setState] = useState<StreamState>(IDLE_STATE);
  const [attemptNonce, setAttemptNonce] = useState(0);
  const knownSeq = useRef(options.knownSeq);
  const log = useEventLog(taskId);
  const { enabled } = options;

  useEffect(() => {
    knownSeq.current = options.knownSeq;
  }, [options.knownSeq]);

  useEffect(() => {
    if (!enabled) return;
    const cached = queryClient.getQueryData<EventLog>(queryKeys.events(taskId));
    if (cached?.terminal) return;
    const controller = new AbortController();
    const scheduler = createInvalidationScheduler(queryClient, taskId);

    void runEventStream({
      open: (init) => api.openTaskStream(taskId, init),
      signal: controller.signal,
      lastEventId: cached?.lastEventId ?? null,
      onEvent: (event, lastEventId) => {
        if (event.task_id && event.task_id !== taskId) return;
        queryClient.setQueryData<EventLog>(queryKeys.events(taskId), (old) => mergeEvent(old, event, lastEventId));
        if (event.seq > knownSeq.current) {
          patchTaskStatus(queryClient, taskId, event);
          scheduler.add(EVENT_RESOURCES[event.type] ?? ["detail"]);
        }
      },
      onState: (next) => {
        if (!controller.signal.aborted) setState(next);
      },
    });

    return () => {
      controller.abort();
      scheduler.cancel();
    };
  }, [api, queryClient, taskId, enabled, attemptNonce]);

  const retry = useCallback(() => {
    setState(IDLE_STATE);
    setAttemptNonce((value) => value + 1);
  }, []);

  const effective: StreamState = log.terminal ? { phase: "ended", attempt: 0, error: null, retryInMs: null } : state;
  return { state: effective, retry };
}
