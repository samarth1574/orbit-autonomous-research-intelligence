import type { z } from "zod";

import { ApiError, errorFromResponse, isAbortError, networkError } from "./errors";

export type QueryPrimitive = string | number | boolean;
export type QueryValue = QueryPrimitive | null | undefined | readonly QueryPrimitive[];
export type QueryParams = Record<string, QueryValue>;

export type AuthHeadersProvider = () => Promise<Record<string, string>>;
export type FetchLike = (input: string, init: RequestInit) => Promise<Response>;

export interface ApiClientConfig {
  /** API origin (and optional path prefix) without a trailing slash. */
  baseUrl: string;
  /** Resolves the auth headers for one request (Clerk bearer token or the dev identity header). */
  getAuthHeaders: AuthHeadersProvider;
  fetch?: FetchLike;
  createRequestId?: () => string;
}

export interface SendOptions {
  method?: "GET" | "POST" | "DELETE";
  query?: QueryParams;
  json?: unknown;
  formData?: FormData;
  headers?: Record<string, string>;
  signal?: AbortSignal | undefined;
  /** Health/readiness are public; everything else carries auth headers. */
  auth?: boolean;
  /** Non-2xx statuses whose body is valid data (e.g. `503` from `/api/ready`). */
  acceptStatuses?: readonly number[];
}

export interface RequestOptions<S extends z.ZodType> extends SendOptions {
  schema: S;
}

function defaultRequestId(): string {
  return globalThis.crypto.randomUUID();
}

export function buildQueryString(query: QueryParams | undefined): string {
  if (!query) return "";
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) {
      for (const item of value) params.append(key, String(item));
    } else {
      params.append(key, String(value));
    }
  }
  const text = params.toString();
  return text ? `?${text}` : "";
}

/**
 * The single HTTP client for the ORBIT API. It injects auth headers, a request
 * ID, honours AbortSignals, parses the error envelope into {@link ApiError} and
 * validates every JSON response against its Zod schema.
 */
export class ApiClient {
  private readonly baseUrl: string;
  private readonly getAuthHeaders: AuthHeadersProvider;
  private readonly fetchImpl: FetchLike;
  private readonly createRequestId: () => string;

  constructor(config: ApiClientConfig) {
    this.baseUrl = config.baseUrl.replace(/\/+$/, "");
    this.getAuthHeaders = config.getAuthHeaders;
    // Resolve the global lazily so tests can stub `fetch` after construction.
    this.fetchImpl = config.fetch ?? ((input, init) => globalThis.fetch(input, init));
    this.createRequestId = config.createRequestId ?? defaultRequestId;
  }

  url(path: string, query?: QueryParams): string {
    const normalized = path.startsWith("/") ? path : `/${path}`;
    return `${this.baseUrl}${normalized}${buildQueryString(query)}`;
  }

  /** Sends a request and returns the raw response once it is known to be acceptable. */
  async send(path: string, options: SendOptions = {}): Promise<Response> {
    const headers = new Headers({ Accept: "application/json", "X-Request-ID": this.createRequestId() });
    if (options.auth !== false) {
      const authHeaders = await this.getAuthHeaders();
      for (const [name, value] of Object.entries(authHeaders)) headers.set(name, value);
    }
    for (const [name, value] of Object.entries(options.headers ?? {})) headers.set(name, value);

    let body: BodyInit | undefined;
    if (options.json !== undefined) {
      headers.set("Content-Type", "application/json");
      body = JSON.stringify(options.json);
    } else if (options.formData) {
      body = options.formData;
    }

    let response: Response;
    try {
      response = await this.fetchImpl(this.url(path, options.query), {
        method: options.method ?? "GET",
        headers,
        body: body ?? null,
        signal: options.signal ?? null,
        // Bearer tokens only: never send or accept cookies cross-origin.
        credentials: "omit",
        cache: "no-store",
      });
    } catch (error) {
      if (isAbortError(error) || options.signal?.aborted) throw error;
      throw networkError();
    }

    if (!response.ok && !(options.acceptStatuses ?? []).includes(response.status)) {
      throw await errorFromResponse(response);
    }
    return response;
  }

  async request<S extends z.ZodType>(path: string, options: RequestOptions<S>): Promise<z.output<S>> {
    const response = await this.send(path, options);
    let data: unknown;
    try {
      data = await response.json();
    } catch (error) {
      if (isAbortError(error) || options.signal?.aborted) throw error;
      throw new ApiError({
        status: response.status,
        code: "invalid_response",
        message: "The API returned a response that is not valid JSON.",
        requestId: response.headers.get("X-Request-ID"),
      });
    }
    const parsed = options.schema.safeParse(data);
    if (!parsed.success) {
      throw new ApiError({
        status: response.status,
        code: "invalid_response",
        message: "The API returned data in an unexpected shape.",
        requestId: response.headers.get("X-Request-ID"),
        details: parsed.error.issues.slice(0, 10).map((issue) => ({
          field: issue.path.map(String).join(".") || "(root)",
          issue: issue.code,
        })),
      });
    }
    return parsed.data;
  }

  /** For endpoints that answer `204 No Content`. */
  async requestNoContent(path: string, options: SendOptions = {}): Promise<void> {
    await this.send(path, options);
  }
}
