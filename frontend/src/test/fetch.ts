/**
 * Test-only request mocking: a programmable `fetch` replacement. The shipped
 * app never contains mock data; tests install this with `vi.stubGlobal`.
 */
export interface RecordedRequest {
  method: string;
  url: URL;
  headers: Headers;
  signal: AbortSignal | null;
  body: BodyInit | null | undefined;
}

export type Handler = (request: RecordedRequest) => Response | Promise<Response>;

interface Route {
  method: string;
  pattern: RegExp;
  handler: Handler;
}

export function jsonResponse(body: unknown, init: ResponseInit = {}): Response {
  const headers = new Headers(init.headers);
  headers.set("Content-Type", "application/json");
  return new Response(JSON.stringify(body), { status: 200, ...init, headers });
}

export function errorResponse(status: number, code: string, message: string, details?: unknown[], headers: Record<string, string> = {}): Response {
  return jsonResponse(
    { error: { code, message, request_id: "req-test-1234", ...(details ? { details } : {}) } },
    { status, headers },
  );
}

const encoder = new TextEncoder();

/** A text/event-stream response whose body the test pushes to and closes. */
export function controllableSse(signal?: AbortSignal | null): {
  response: Response;
  push: (text: string) => void;
  close: () => void;
} {
  let controller: ReadableStreamDefaultController<Uint8Array> | null = null;
  let closed = false;
  const stream = new ReadableStream<Uint8Array>({
    start(c) {
      controller = c;
    },
    cancel() {
      closed = true;
    },
  });
  signal?.addEventListener("abort", () => {
    if (closed) return;
    closed = true;
    controller?.error(new DOMException("The operation was aborted.", "AbortError"));
  });
  return {
    response: new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } }),
    push: (text) => {
      if (!closed) controller?.enqueue(encoder.encode(text));
    },
    close: () => {
      if (closed) return;
      closed = true;
      controller?.close();
    },
  };
}

/** A finished SSE response containing the given frames. */
export function sseResponse(text: string): Response {
  return new Response(encoder.encode(text), { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

export function sseFrame(event: { seq: number; type: string; task_id: string; payload?: Record<string, unknown> }): string {
  const data = { seq: event.seq, task_id: event.task_id, type: event.type, created_at: "2026-11-13T19:40:00Z", payload: event.payload ?? {} };
  return `id: ${event.seq}\nevent: ${event.type}\ndata: ${JSON.stringify(data)}\n\n`;
}

export class FakeApi {
  readonly requests: RecordedRequest[] = [];
  private readonly routes: Route[] = [];

  on(method: string, pattern: RegExp, handler: Handler): this {
    this.routes.push({ method, pattern, handler });
    return this;
  }

  readonly fetch = async (input: string | URL | Request, init?: RequestInit): Promise<Response> => {
    const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url);
    const request: RecordedRequest = {
      method: (init?.method ?? "GET").toUpperCase(),
      url,
      headers: new Headers(init?.headers),
      signal: init?.signal ?? null,
      body: init?.body,
    };
    this.requests.push(request);
    if (request.signal?.aborted) throw new DOMException("The operation was aborted.", "AbortError");
    const route = [...this.routes].reverse().find((candidate) => candidate.method === request.method && candidate.pattern.test(url.pathname));
    if (!route) {
      return errorResponse(404, "not_found", `No test handler for ${request.method} ${url.pathname}`);
    }
    return route.handler(request);
  };

  requestsTo(method: string, pattern: RegExp): RecordedRequest[] {
    return this.requests.filter((request) => request.method === method && pattern.test(request.url.pathname));
  }
}

/** A promise you resolve later; rejects with AbortError if the signal aborts first. */
export function deferredResponse(signal: AbortSignal | null): { promise: Promise<Response>; resolve: (response: Response) => void } {
  let resolve: (response: Response) => void = () => undefined;
  const promise = new Promise<Response>((res, rej) => {
    resolve = res;
    signal?.addEventListener("abort", () => {
      rej(new DOMException("The operation was aborted.", "AbortError"));
    });
  });
  return { promise, resolve };
}
