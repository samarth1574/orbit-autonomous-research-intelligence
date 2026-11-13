import { describe, expect, it, vi } from "vitest";
import { z } from "zod";

import { errorResponse, jsonResponse } from "@/test/fetch";

import { ApiClient, buildQueryString } from "./client";
import { ApiError, fieldIssues, parseRetryAfter } from "./errors";
import { filenameFromDisposition, OrbitApi } from "./orbit";

function makeClient(fetchImpl: (input: string, init: RequestInit) => Promise<Response>) {
  return new ApiClient({
    baseUrl: "http://api.test/",
    getAuthHeaders: () => Promise.resolve({ Authorization: "Bearer test-token" }),
    fetch: fetchImpl,
    createRequestId: () => "req-00000001",
  });
}

const okSchema = z.object({ ok: z.boolean() });

describe("ApiClient", () => {
  it("parses the error envelope into a typed ApiError", async () => {
    const client = makeClient(() =>
      Promise.resolve(
        errorResponse(422, "validation_error", "Request validation failed.", [{ field: "objective", issue: "too_short" }]),
      ),
    );
    const error = await client.request("/api/research", { schema: okSchema }).catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiError);
    if (!(error instanceof ApiError)) return;
    expect(error.status).toBe(422);
    expect(error.code).toBe("validation_error");
    expect(error.message).toBe("Request validation failed.");
    expect(error.requestId).toBe("req-test-1234");
    expect(fieldIssues(error)).toEqual({ objective: "too_short" });
  });

  it("exposes non-field issues and Retry-After for rate limits", async () => {
    const client = makeClient(() =>
      Promise.resolve(errorResponse(429, "rate_limited", "Slow down.", [{ issue: "concurrent_task_limit" }], { "Retry-After": "42" })),
    );
    const error = await client.request("/api/research", { schema: okSchema }).catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiError);
    if (!(error instanceof ApiError)) return;
    expect(error.issue).toBe("concurrent_task_limit");
    expect(error.hasIssue("concurrent_task_limit")).toBe(true);
    expect(error.retryAfterSeconds).toBe(42);
    expect(error.isTransient).toBe(true);
  });

  it("falls back to a safe message for non-envelope errors and keeps the X-Request-ID header", async () => {
    const client = makeClient(() =>
      Promise.resolve(new Response("<html>Bad gateway</html>", { status: 502, headers: { "X-Request-ID": "edge-abc-123" } })),
    );
    const error = await client.request("/api/health", { schema: okSchema, auth: false }).catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiError);
    if (!(error instanceof ApiError)) return;
    expect(error.code).toBe("http_error");
    expect(error.message).toBe("The ORBIT API is temporarily unavailable.");
    expect(error.message).not.toContain("html");
    expect(error.requestId).toBe("edge-abc-123");
  });

  it("maps network failures to network_error but rethrows aborts untouched", async () => {
    const network = makeClient(() => Promise.reject(new TypeError("Failed to fetch")));
    const error = await network.request("/api/health", { schema: okSchema }).catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiError);
    expect(error instanceof ApiError && error.code).toBe("network_error");

    const controller = new AbortController();
    controller.abort();
    const aborted = makeClient(() => Promise.reject(new DOMException("aborted", "AbortError")));
    const abortError = await aborted.request("/api/health", { schema: okSchema, signal: controller.signal }).catch((caught: unknown) => caught);
    expect(abortError).toBeInstanceOf(DOMException);
  });

  it("rejects responses that do not match the contract schema", async () => {
    const client = makeClient(() => Promise.resolve(jsonResponse({ ok: "yes" })));
    const error = await client.request("/api/x", { schema: okSchema }).catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiError);
    if (!(error instanceof ApiError)) return;
    expect(error.code).toBe("invalid_response");
    expect(error.details[0]?.field).toBe("ok");
  });

  it("injects auth + request-id headers, passes the AbortSignal and never puts tokens in the URL", async () => {
    const fetchImpl = vi.fn((_input: string, _init: RequestInit) => Promise.resolve(jsonResponse({ ok: true })));
    const client = makeClient(fetchImpl);
    const controller = new AbortController();
    await client.request("/api/research", { schema: okSchema, query: { status: "running", mode: ["quick", "deep"], q: "" }, signal: controller.signal });
    const [url, init] = fetchImpl.mock.calls[0] ?? [];
    expect(url).toBe("http://api.test/api/research?status=running&mode=quick&mode=deep");
    expect(url).not.toContain("test-token");
    const headers = new Headers(init?.headers);
    expect(headers.get("Authorization")).toBe("Bearer test-token");
    expect(headers.get("X-Request-ID")).toBe("req-00000001");
    expect(init?.signal).toBe(controller.signal);
    expect(init?.credentials).toBe("omit");
  });

  it("accepts documented non-2xx data responses (readiness 503)", async () => {
    const api = new OrbitApi(makeClient(() => Promise.resolve(jsonResponse({ status: "not_ready", checks: { database: "unavailable" } }, { status: 503 }))));
    await expect(api.getReadiness()).resolves.toEqual({ status: "not_ready", checks: { database: "unavailable" } });
  });
});

describe("helpers", () => {
  it("builds query strings without empty values", () => {
    expect(buildQueryString({ a: undefined, b: null, c: "", d: 0, e: false })).toBe("?d=0&e=false");
    expect(buildQueryString({})).toBe("");
  });

  it("parses Retry-After seconds and HTTP dates", () => {
    expect(parseRetryAfter("7")).toBe(7);
    expect(parseRetryAfter(new Date(10_000).toUTCString(), 0)).toBe(10);
    expect(parseRetryAfter("soon")).toBeNull();
  });

  it("sanitizes export filenames from Content-Disposition", () => {
    expect(filenameFromDisposition('attachment; filename="orbit-report-123.md"', "x.md")).toBe("orbit-report-123.md");
    expect(filenameFromDisposition('attachment; filename="../../etc/passwd"', "x.md")).toBe("_.._etc_passwd");
    expect(filenameFromDisposition(null, "fallback.json")).toBe("fallback.json");
  });
});
