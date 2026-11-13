/**
 * Typed endpoint functions for docs/api-design.md. Every function takes an
 * AbortSignal so TanStack Query (or the caller) can cancel in-flight requests.
 */
import { ApiClient, type QueryParams } from "./client";
import { ApiError } from "./errors";
import {
  analyticsOverviewSchema,
  claimDetailSchema,
  claimPageSchema,
  conflictListSchema,
  createTaskResponseSchema,
  documentPageSchema,
  documentSchema,
  evaluationSummarySchema,
  evidencePageSchema,
  healthSchema,
  meSchema,
  modeListSchema,
  systemStatusSchema,
  provenanceGraphSchema,
  qualitySchema,
  readinessSchema,
  reportSchema,
  taskDetailSchema,
  taskPageSchema,
  uploadDocumentResponseSchema,
  type AnalyticsWindow,
  type CreateTaskRequest,
  type DocumentStatus,
  type ResearchMode,
  type TaskStatus,
} from "./schemas";

type Signal = AbortSignal | undefined;

export interface HistoryFilters {
  q?: string | undefined;
  status?: TaskStatus | undefined;
  mode?: ResearchMode | undefined;
  createdAfter?: string | undefined;
  createdBefore?: string | undefined;
  limit?: number | undefined;
}

export interface DocumentFilters {
  q?: string | undefined;
  status?: DocumentStatus | undefined;
  limit?: number | undefined;
}

export type ExportFormat = "markdown" | "json";

export interface ExportedFile {
  blob: Blob;
  filename: string;
}

const segment = (value: string): string => encodeURIComponent(value);

/** Extracts a safe filename from `Content-Disposition`, never trusting path characters. */
export function filenameFromDisposition(header: string | null, fallback: string): string {
  if (!header) return fallback;
  const star = /filename\*\s*=\s*(?:UTF-8'')?([^;]+)/i.exec(header);
  const plain = /filename\s*=\s*"?([^";]+)"?/i.exec(header);
  let raw = star?.[1] ?? plain?.[1];
  if (!raw) return fallback;
  try {
    raw = decodeURIComponent(raw.trim().replace(/^"|"$/g, ""));
  } catch {
    return fallback;
  }
  const safe = raw.replace(/[^A-Za-z0-9._-]/g, "_").replace(/^\.+/, "");
  return safe.length > 0 && safe.length <= 200 ? safe : fallback;
}

export class OrbitApi {
  readonly client: ApiClient;

  constructor(client: ApiClient) {
    this.client = client;
  }

  /* ------------------------------------------------------------ identity */

  getMe(signal?: Signal) {
    return this.client.request("/api/auth/me", { schema: meSchema, signal });
  }

  getHealth(signal?: Signal) {
    return this.client.request("/api/health", { schema: healthSchema, signal, auth: false });
  }

  getSystemStatus(signal?: Signal) {
    return this.client.request("/api/system/status", { schema: systemStatusSchema, signal });
  }

  getReadiness(signal?: Signal) {
    return this.client.request("/api/ready", { schema: readinessSchema, signal, auth: false, acceptStatuses: [503] });
  }

  /* -------------------------------------------------------------- research */

  getModes(signal?: Signal) {
    return this.client.request("/api/research/modes", { schema: modeListSchema, signal });
  }

  listTasks(filters: HistoryFilters, cursor: string | null, signal?: Signal) {
    const query: QueryParams = {
      q: filters.q?.trim() ?? undefined,
      status: filters.status,
      mode: filters.mode,
      created_after: filters.createdAfter,
      created_before: filters.createdBefore,
      limit: filters.limit ?? 20,
      cursor,
    };
    return this.client.request("/api/research", { schema: taskPageSchema, query, signal });
  }

  createTask(body: CreateTaskRequest, idempotencyKey: string, signal?: Signal) {
    return this.client.request("/api/research", {
      method: "POST",
      json: body,
      headers: { "Idempotency-Key": idempotencyKey },
      schema: createTaskResponseSchema,
      signal,
    });
  }

  getTask(taskId: string, signal?: Signal) {
    return this.client.request(`/api/research/${segment(taskId)}`, { schema: taskDetailSchema, signal });
  }

  async cancelTask(taskId: string, signal?: Signal): Promise<void> {
    await this.client.send(`/api/research/${segment(taskId)}/cancel`, { method: "POST", signal });
  }

  getReport(taskId: string, signal?: Signal) {
    return this.client.request(`/api/research/${segment(taskId)}/report`, { schema: reportSchema, signal });
  }

  getQuality(taskId: string, signal?: Signal) {
    return this.client.request(`/api/research/${segment(taskId)}/quality`, { schema: qualitySchema, signal });
  }

  getProvenance(taskId: string, params: { focus?: string | null; depth?: number }, signal?: Signal) {
    return this.client.request(`/api/research/${segment(taskId)}/provenance`, {
      schema: provenanceGraphSchema,
      query: { focus: params.focus ?? undefined, depth: params.depth },
      signal,
    });
  }

  getClaim(taskId: string, claimId: string, signal?: Signal) {
    return this.client.request(`/api/research/${segment(taskId)}/claims/${segment(claimId)}`, {
      schema: claimDetailSchema,
      signal,
    });
  }

  listClaims(taskId: string, cursor: string | null, limit: number, signal?: Signal) {
    return this.client.request(`/api/research/${segment(taskId)}/claims`, {
      schema: claimPageSchema,
      query: { limit, cursor },
      signal,
    });
  }

  listEvidence(taskId: string, cursor: string | null, limit: number, signal?: Signal) {
    return this.client.request(`/api/research/${segment(taskId)}/evidence`, {
      schema: evidencePageSchema,
      query: { limit, cursor },
      signal,
    });
  }

  listConflicts(taskId: string, signal?: Signal) {
    return this.client.request(`/api/research/${segment(taskId)}/conflicts`, { schema: conflictListSchema, signal });
  }

  /** Downloads a persisted export; the browser never reconstructs it. */
  async exportReport(taskId: string, format: ExportFormat, signal?: Signal): Promise<ExportedFile> {
    const response = await this.client.send(`/api/research/${segment(taskId)}/export/${format}`, {
      signal,
      headers: { Accept: format === "markdown" ? "text/markdown" : "application/json" },
    });
    const blob = await response.blob();
    const extension = format === "markdown" ? "md" : "json";
    return {
      blob,
      filename: filenameFromDisposition(response.headers.get("Content-Disposition"), `orbit-report-${taskId}.${extension}`),
    };
  }

  /** Opens the SSE stream with auth headers and `Last-Event-ID` (never a token in the URL). */
  openTaskStream(taskId: string, init: { lastEventId: string | null; signal: AbortSignal }): Promise<Response> {
    const headers: Record<string, string> = { Accept: "text/event-stream", "Cache-Control": "no-cache" };
    if (init.lastEventId) headers["Last-Event-ID"] = init.lastEventId;
    return this.client.send(`/api/research/${segment(taskId)}/stream`, { headers, signal: init.signal });
  }

  /* ------------------------------------------------------------- documents */

  listDocuments(filters: DocumentFilters, cursor: string | null, signal?: Signal) {
    return this.client.request("/api/documents", {
      schema: documentPageSchema,
      query: { q: filters.q?.trim() ?? undefined, status: filters.status, limit: filters.limit ?? 20, cursor },
      signal,
    });
  }

  getDocument(documentId: string, signal?: Signal) {
    return this.client.request(`/api/documents/${segment(documentId)}`, { schema: documentSchema, signal });
  }

  uploadDocument(file: File, title: string | undefined, signal?: Signal) {
    const form = new FormData();
    form.append("file", file, file.name);
    if (title?.trim()) form.append("title", title.trim());
    return this.client.request("/api/documents", {
      method: "POST",
      formData: form,
      schema: uploadDocumentResponseSchema,
      signal,
    });
  }

  deleteDocument(documentId: string, signal?: Signal) {
    return this.client.requestNoContent(`/api/documents/${segment(documentId)}`, { method: "DELETE", signal });
  }

  /* -------------------------------------------------- analytics, evaluation */

  getAnalytics(window: AnalyticsWindow, signal?: Signal) {
    return this.client.request("/api/analytics/overview", {
      schema: analyticsOverviewSchema,
      query: { window },
      signal,
    });
  }

  getEvaluations(signal?: Signal) {
    return this.client.request("/api/evaluations/summary", { schema: evaluationSummarySchema, signal });
  }
}

export function isReportNotReady(error: unknown): boolean {
  return error instanceof ApiError && error.status === 409 && (error.hasIssue("report_not_ready") || error.code === "conflict");
}
