import { z } from "zod";

/** One entry of `error.details`; validation details name a field and an issue, never the submitted value. */
export interface ApiErrorDetail {
  field?: string | undefined;
  issue?: string | undefined;
  [key: string]: unknown;
}

export interface ApiErrorInit {
  status: number;
  code: string;
  message: string;
  requestId?: string | null;
  details?: readonly ApiErrorDetail[];
  retryAfterSeconds?: number | null;
}

/**
 * Typed form of the API error envelope
 * `{"error": {"code", "message", "request_id", "details?"}}` (docs/api-design.md §1).
 * Client-side failures use synthetic codes: `network_error`, `invalid_response`, `http_error`.
 */
export class ApiError extends Error {
  override readonly name = "ApiError";
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;
  readonly details: readonly ApiErrorDetail[];
  readonly retryAfterSeconds: number | null;

  constructor(init: ApiErrorInit) {
    super(init.message);
    this.status = init.status;
    this.code = init.code;
    this.requestId = init.requestId ?? null;
    this.details = init.details ?? [];
    this.retryAfterSeconds = init.retryAfterSeconds ?? null;
  }

  /** The first non-field reason, e.g. `report_not_ready` or `concurrent_task_limit`. */
  get issue(): string | null {
    return this.details.find((detail) => typeof detail.issue === "string")?.issue ?? null;
  }

  hasIssue(issue: string): boolean {
    return this.details.some((detail) => detail.issue === issue);
  }

  /** Transient failures worth retrying automatically. */
  get isTransient(): boolean {
    return this.status === 0 || this.status === 408 || this.status === 429 || (this.status >= 500 && this.status !== 501);
  }
}

export function isApiError(value: unknown): value is ApiError {
  return value instanceof ApiError;
}

/**
 * "This resource does not exist" for the URL the user opened: a 404, or a 422
 * that only rejects a path parameter (a malformed id such as `/research/abc`
 * can never name an existing resource).
 */
export function isNotFoundError(value: unknown): boolean {
  if (!isApiError(value)) return false;
  if (value.status === 404) return true;
  return (
    value.status === 422 &&
    value.details.length > 0 &&
    value.details.every((detail) => typeof detail.field === "string" && detail.field.startsWith("path."))
  );
}

export function isAbortError(value: unknown): boolean {
  return (
    (value instanceof DOMException && value.name === "AbortError") ||
    (value instanceof Error && value.name === "AbortError")
  );
}

const errorDetailSchema = z.looseObject({
  field: z.string().optional(),
  issue: z.string().optional(),
});

export const errorEnvelopeSchema = z.object({
  error: z.object({
    code: z.string().min(1),
    message: z.string(),
    request_id: z.string().nullish(),
    details: z.array(errorDetailSchema).nullish(),
  }),
});

const FALLBACK_MESSAGES: Record<number, string> = {
  400: "The request was not accepted.",
  401: "Your session is missing or has expired. Sign in again.",
  404: "Not found.",
  409: "The request conflicts with the current state.",
  413: "The upload or request is too large.",
  415: "This file type is not supported.",
  422: "Some fields are invalid.",
  429: "Too many requests. Please wait and try again.",
  500: "Something went wrong on the server.",
  502: "The ORBIT API is temporarily unavailable.",
  503: "The ORBIT API is temporarily unavailable.",
  504: "The ORBIT API did not respond in time.",
};

export function parseRetryAfter(value: string | null, now: number = Date.now()): number | null {
  if (!value) return null;
  const trimmed = value.trim();
  if (/^\d+$/.test(trimmed)) return Number(trimmed);
  const date = Date.parse(trimmed);
  if (Number.isNaN(date)) return null;
  return Math.max(0, Math.ceil((date - now) / 1000));
}

/** Builds an ApiError from a non-2xx response, preferring the documented envelope. */
export async function errorFromResponse(response: Response): Promise<ApiError> {
  const headerRequestId = response.headers.get("X-Request-ID");
  const retryAfterSeconds = parseRetryAfter(response.headers.get("Retry-After"));
  let body: unknown;
  try {
    const text = await response.text();
    body = text ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  const parsed = errorEnvelopeSchema.safeParse(body);
  if (parsed.success) {
    const { code, message, request_id, details } = parsed.data.error;
    return new ApiError({
      status: response.status,
      code,
      message: message || (FALLBACK_MESSAGES[response.status] ?? "Request failed."),
      requestId: request_id ?? headerRequestId,
      details: details ?? [],
      retryAfterSeconds,
    });
  }
  return new ApiError({
    status: response.status,
    code: "http_error",
    message: FALLBACK_MESSAGES[response.status] ?? `Request failed (HTTP ${response.status}).`,
    requestId: headerRequestId,
    retryAfterSeconds,
  });
}

export function networkError(): ApiError {
  return new ApiError({
    status: 0,
    code: "network_error",
    message: "Could not reach the ORBIT API. Check your connection and that the API is running.",
  });
}

export function unauthenticatedError(): ApiError {
  return new ApiError({ status: 401, code: "unauthenticated", message: FALLBACK_MESSAGES[401] ?? "Sign in again." });
}

/** Maps 422 field details onto form fields: `{ objective: "too_short" }`. */
export function fieldIssues(error: ApiError): Record<string, string> {
  const result: Record<string, string> = {};
  for (const detail of error.details) {
    if (detail.field && detail.issue && !(detail.field in result)) result[detail.field] = detail.issue;
  }
  return result;
}
