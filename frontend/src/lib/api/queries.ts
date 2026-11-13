/**
 * TanStack Query hooks, one per resource. Query functions always forward the
 * AbortSignal, so unmounting a view (e.g. switching research tasks) cancels its
 * in-flight requests. Task-scoped keys include the task id; previous data is
 * never used as a placeholder for another task.
 */
import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type InfiniteData,
} from "@tanstack/react-query";
import { useEffect } from "react";

import { isActiveStatus } from "@/lib/labels";

import { useApi } from "./context";
import { ApiError } from "./errors";
import { queryKeys } from "./keys";
import type { DocumentFilters, ExportFormat, HistoryFilters } from "./orbit";
import type {
  AnalyticsWindow,
  CreateTaskRequest,
  EvidenceItem,
  OrbitDocument,
  Page,
  TaskDetail,
} from "./schemas";

const ACTIVE_TASK_POLL_MS = 15_000;
/** First page of a cursor-paginated list (typed so the page param is `string | null`). */
const noCursor = (): string | null => null;
const DOCUMENT_POLL_MS = 3_000;

/* ----------------------------------------------------------------- system */

export function useMe() {
  const api = useApi();
  return useQuery({ queryKey: queryKeys.me(), queryFn: ({ signal }) => api.getMe(signal), staleTime: 60_000 });
}

export function useHealth() {
  const api = useApi();
  return useQuery({ queryKey: queryKeys.health(), queryFn: ({ signal }) => api.getHealth(signal), staleTime: 30_000 });
}

export function useReadiness() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.readiness(),
    queryFn: ({ signal }) => api.getReadiness(signal),
    staleTime: 30_000,
  });
}

export function useSystemStatus() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.systemStatus(),
    queryFn: ({ signal }) => api.getSystemStatus(signal),
    staleTime: 15_000,
    refetchInterval: 30_000, // polling replaces retries: an outage shows at once
    retry: false,
  });
}

/** Budgets the server enforces per mode; the UI falls back to documented defaults. */
export function useModes() {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.modes(),
    queryFn: ({ signal }) => api.getModes(signal),
    staleTime: 5 * 60_000,
    retry: false,
  });
}

/* --------------------------------------------------------------- research */

export function useTaskHistory(filters: HistoryFilters) {
  const api = useApi();
  return useInfiniteQuery({
    queryKey: queryKeys.taskList(filters),
    queryFn: ({ signal, pageParam }) => api.listTasks(filters, pageParam, signal),
    initialPageParam: noCursor(),
    getNextPageParam: (lastPage) => lastPage.next_cursor,
    // History filters are not task-scoped: keeping the previous list while a new filter loads is safe.
    placeholderData: keepPreviousData,
  });
}

export function useRecentTasks(limit = 6) {
  const api = useApi();
  const filters: HistoryFilters = { limit };
  return useQuery({
    queryKey: queryKeys.taskList(filters),
    queryFn: ({ signal }) => api.listTasks(filters, null, signal),
    refetchInterval: (query) =>
      query.state.data?.items.some((task) => isActiveStatus(task.status)) ? ACTIVE_TASK_POLL_MS : false,
  });
}

export function useTask(taskId: string) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.taskDetail(taskId),
    queryFn: ({ signal }) => api.getTask(taskId, signal),
    // Safety net only: live updates arrive over SSE and invalidate this query.
    refetchInterval: (query) => (isActiveStatus(query.state.data?.status) ? ACTIVE_TASK_POLL_MS : false),
  });
}

export function useReport(taskId: string, enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.report(taskId),
    queryFn: ({ signal }) => api.getReport(taskId, signal),
    enabled,
  });
}

export function useQuality(taskId: string) {
  const api = useApi();
  return useQuery({ queryKey: queryKeys.quality(taskId), queryFn: ({ signal }) => api.getQuality(taskId, signal) });
}

export function useProvenance(taskId: string, focus: string | null, depth: number) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.provenance(taskId, focus, depth),
    queryFn: ({ signal }) => api.getProvenance(taskId, { focus, depth }, signal),
  });
}

export function useClaim(taskId: string, claimId: string) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.claim(taskId, claimId),
    queryFn: ({ signal }) => api.getClaim(taskId, claimId, signal),
  });
}

export const LIST_PAGE_SIZE = 100;

export function useClaims(taskId: string) {
  const api = useApi();
  return useInfiniteQuery({
    queryKey: queryKeys.claims(taskId),
    queryFn: ({ signal, pageParam }) => api.listClaims(taskId, pageParam, LIST_PAGE_SIZE, signal),
    initialPageParam: noCursor(),
    getNextPageParam: (lastPage) => lastPage.next_cursor,
  });
}

export function useEvidence(taskId: string, enabled = true) {
  const api = useApi();
  return useInfiniteQuery({
    queryKey: queryKeys.evidence(taskId),
    queryFn: ({ signal, pageParam }) => api.listEvidence(taskId, pageParam, LIST_PAGE_SIZE, signal),
    initialPageParam: noCursor(),
    getNextPageParam: (lastPage) => lastPage.next_cursor,
    enabled,
  });
}

export function findEvidence(data: InfiniteData<Page<EvidenceItem>> | undefined, evidenceId: string): EvidenceItem | null {
  for (const page of data?.pages ?? []) {
    const match = page.items.find((item) => item.id === evidenceId);
    if (match) return match;
  }
  return null;
}

/**
 * Resolves one evidence item by id. The API has no `GET /evidence/{id}`, so this
 * pages through the task's evidence list (≤ 300 items by the hard cap) until found.
 */
export function useEvidenceItem(taskId: string, evidenceId: string | null) {
  // Only load the list while the drawer asks for an item.
  const query = useEvidence(taskId, evidenceId !== null);
  const item = evidenceId ? findEvidence(query.data, evidenceId) : null;
  const { hasNextPage, isFetchingNextPage, fetchNextPage, isError } = query;
  const shouldFetchMore = !!evidenceId && !item && hasNextPage && !isFetchingNextPage && !isError;
  useEffect(() => {
    if (shouldFetchMore) void fetchNextPage();
  }, [shouldFetchMore, fetchNextPage]);
  return {
    item,
    isLoading: !!evidenceId && !item && (query.isPending || hasNextPage || isFetchingNextPage),
    error: query.error,
    notFound: !!evidenceId && !item && query.isSuccess && !hasNextPage,
  };
}

export function useConflicts(taskId: string) {
  const api = useApi();
  return useQuery({ queryKey: queryKeys.conflicts(taskId), queryFn: ({ signal }) => api.listConflicts(taskId, signal) });
}

export function useCreateTask() {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ body, idempotencyKey }: { body: CreateTaskRequest; idempotencyKey: string }) =>
      api.createTask(body, idempotencyKey),
    onSuccess: async (result) => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.taskLists() });
      await queryClient.invalidateQueries({ queryKey: queryKeys.analyticsAll() });
      queryClient.removeQueries({ queryKey: queryKeys.task(result.task.id) });
    },
  });
}

export function useCancelTask(taskId: string) {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => api.cancelTask(taskId),
    onSuccess: async () => {
      queryClient.setQueryData<TaskDetail>(queryKeys.taskDetail(taskId), (old) =>
        old && (old.status === "running" || old.status === "queued")
          ? { ...old, status: old.status === "queued" ? "cancelled" : "cancelling" }
          : old,
      );
      await queryClient.invalidateQueries({ queryKey: queryKeys.taskDetail(taskId) });
      await queryClient.invalidateQueries({ queryKey: queryKeys.taskLists() });
    },
  });
}

export function useExportReport(taskId: string) {
  const api = useApi();
  return useMutation({ mutationFn: (format: ExportFormat) => api.exportReport(taskId, format) });
}

/* -------------------------------------------------------------- documents */

const hasPendingDocuments = (pages: readonly Page<OrbitDocument>[] | undefined): boolean =>
  !!pages?.some((page) => page.items.some((doc) => doc.status === "pending" || doc.status === "processing"));

export function useDocuments(filters: DocumentFilters) {
  const api = useApi();
  return useInfiniteQuery({
    queryKey: queryKeys.documentList(filters),
    queryFn: ({ signal, pageParam }) => api.listDocuments(filters, pageParam, signal),
    initialPageParam: noCursor(),
    getNextPageParam: (lastPage) => lastPage.next_cursor,
    placeholderData: keepPreviousData,
    refetchInterval: (query) => (hasPendingDocuments(query.state.data?.pages) ? DOCUMENT_POLL_MS : false),
  });
}

export function useReadyDocuments() {
  const api = useApi();
  const filters: DocumentFilters = { status: "ready", limit: 100 };
  return useQuery({
    queryKey: queryKeys.documentList(filters),
    queryFn: ({ signal }) => api.listDocuments(filters, null, signal),
  });
}

export function useUploadDocument() {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ file, title }: { file: File; title?: string }) => api.uploadDocument(file, title),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.documents() });
    },
  });
}

export function useDeleteDocument() {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (documentId: string) => api.deleteDocument(documentId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.documents() });
    },
  });
}

/* ---------------------------------------------------- analytics, evaluation */

export function useAnalytics(window: AnalyticsWindow) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.analytics(window),
    queryFn: ({ signal }) => api.getAnalytics(window, signal),
    placeholderData: keepPreviousData,
  });
}

export function useEvaluations() {
  const api = useApi();
  return useQuery({ queryKey: queryKeys.evaluations(), queryFn: ({ signal }) => api.getEvaluations(signal) });
}

/** Default retry policy: never retry client errors (4xx) or contract mismatches. */
export function shouldRetry(failureCount: number, error: unknown): boolean {
  if (error instanceof ApiError) {
    if (!error.isTransient) return false;
    if (error.status === 429) return false;
  }
  return failureCount < 2;
}
