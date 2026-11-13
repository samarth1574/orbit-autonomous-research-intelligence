/**
 * Fetch-based SSE client for `GET /api/research/{task_id}/stream`.
 *
 * `EventSource` cannot send an `Authorization` header, so this client streams
 * the response body itself. It resumes with `Last-Event-ID`, reconnects with
 * exponential backoff (honouring the server's `retry:` hint and `Retry-After`),
 * ignores heartbeats, treats `task.completed` / `task.failed` /
 * `task.cancelled` as the end of the stream and stops immediately on abort.
 */
import { ApiError, isAbortError, isApiError, networkError } from "./errors";
import { isTerminalEventType, researchEventSchema, type ResearchEvent } from "./schemas";
import { SseParser } from "./sse";

export type StreamPhase = "connecting" | "open" | "reconnecting" | "ended" | "error";

export interface StreamState {
  phase: StreamPhase;
  /** Consecutive failed attempts (0 while healthy). */
  attempt: number;
  error: ApiError | null;
  /** Delay before the next reconnect, when `phase === "reconnecting"`. */
  retryInMs: number | null;
}

export type StreamOutcome =
  | { kind: "terminal"; event: ResearchEvent }
  | { kind: "aborted" }
  | { kind: "failed"; error: ApiError };

export interface OpenStreamInit {
  lastEventId: string | null;
  signal: AbortSignal;
}

export interface EventStreamOptions {
  /** Opens one HTTP connection (auth headers are resolved per attempt, so refreshed tokens are used). */
  open: (init: OpenStreamInit) => Promise<Response>;
  signal: AbortSignal;
  lastEventId?: string | null;
  onEvent: (event: ResearchEvent, lastEventId: string | null) => void;
  onState?: (state: StreamState) => void;
  onHeartbeat?: () => void;
  /** Base reconnect delay until the server sends a `retry:` hint (api-design: 3000 ms). */
  initialRetryMs?: number;
  maxRetryMs?: number;
  /** Consecutive failures before giving up (the UI then offers a manual retry). */
  maxAttempts?: number;
  /** Reconnect when nothing (not even a heartbeat) arrives for this long. Heartbeats come every 15 s. */
  idleTimeoutMs?: number;
  sleep?: (milliseconds: number, signal: AbortSignal) => Promise<void>;
  random?: () => number;
}

export function abortableSleep(milliseconds: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) {
      resolve();
      return;
    }
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, milliseconds);
    function onAbort(): void {
      clearTimeout(timer);
      resolve();
    }
    signal.addEventListener("abort", onAbort, { once: true });
  });
}

export function backoffDelay(
  failures: number,
  baseMs: number,
  maxMs: number,
  random: () => number,
  retryAfterSeconds: number | null,
): number {
  const exponential = Math.min(maxMs, baseMs * 2 ** Math.max(0, failures - 1));
  const jittered = Math.round(exponential * (0.8 + random() * 0.4));
  const floor = retryAfterSeconds !== null ? retryAfterSeconds * 1000 : 0;
  return Math.max(floor, Math.min(maxMs, jittered));
}

function toApiError(error: unknown): ApiError {
  if (isApiError(error)) return error;
  return networkError();
}

export async function runEventStream(options: EventStreamOptions): Promise<StreamOutcome> {
  const {
    open,
    signal,
    onEvent,
    onState,
    onHeartbeat,
    maxRetryMs = 30_000,
    maxAttempts = 8,
    idleTimeoutMs = 45_000,
    sleep = abortableSleep,
    random = Math.random,
  } = options;
  let retryMs = options.initialRetryMs ?? 3000;
  let lastEventId = options.lastEventId ?? null;
  let lastSeq = lastEventId !== null && /^\d+$/.test(lastEventId) ? Number(lastEventId) : -1;
  let failures = 0;
  let connectedOnce = false;

  // Read through a function: the signal changes across awaits, which control-flow narrowing cannot see.
  const isAborted = (): boolean => signal.aborted;
  const report = (phase: StreamPhase, error: ApiError | null = null, retryInMs: number | null = null): void => {
    onState?.({ phase, attempt: failures, error, retryInMs });
  };

  while (!isAborted()) {
    report(connectedOnce ? "reconnecting" : "connecting");
    const attempt = new AbortController();
    const abortAttempt = (): void => {
      attempt.abort();
    };
    signal.addEventListener("abort", abortAttempt, { once: true });
    let idleTimer: ReturnType<typeof setTimeout> | undefined;
    const armIdleTimer = (): void => {
      clearTimeout(idleTimer);
      idleTimer = setTimeout(() => {
        attempt.abort();
      }, idleTimeoutMs);
    };

    // Holder object: assignments inside parser callbacks must stay visible to the loop.
    const outcome: { terminal: ResearchEvent | null } = { terminal: null };
    const terminalEvent = (): ResearchEvent | null => outcome.terminal;
    let receivedData = false;
    let failure: ApiError | null = null;

    try {
      const response = await open({ lastEventId, signal: attempt.signal });
      if (!response.body) {
        throw new ApiError({ status: response.status, code: "invalid_response", message: "The event stream had no body." });
      }
      connectedOnce = true;
      report("open");
      armIdleTimer();

      const parser = new SseParser(
        {
          onRetry: (milliseconds) => {
            retryMs = Math.min(maxRetryMs, Math.max(250, milliseconds));
          },
          onComment: () => onHeartbeat?.(),
          onMessage: (message) => {
            if (outcome.terminal) return;
            if (message.event === "heartbeat") {
              onHeartbeat?.();
              return;
            }
            let json: unknown;
            try {
              json = JSON.parse(message.data);
            } catch {
              return; // Malformed frame: skip it rather than break the stream.
            }
            const parsed = researchEventSchema.safeParse(json);
            if (!parsed.success) return;
            const event = parsed.data;
            const resumeId = message.lastEventId ?? String(event.seq);
            if (event.seq <= lastSeq) {
              lastEventId = resumeId;
              return; // Already delivered (replay overlap).
            }
            lastSeq = event.seq;
            lastEventId = resumeId;
            onEvent(event, lastEventId);
            if (isTerminalEventType(event.type)) outcome.terminal = event;
          },
        },
        lastEventId,
      );

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      try {
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          armIdleTimer();
          receivedData = true;
          parser.feed(decoder.decode(value, { stream: true }));
          if (terminalEvent()) break;
        }
      } finally {
        parser.end();
        reader.cancel().catch(() => undefined);
      }
    } catch (error) {
      if (isAborted()) break;
      // An idle timeout aborts only this attempt: reconnect like a dropped connection.
      failure = attempt.signal.aborted && isAbortError(error) ? null : toApiError(error);
    } finally {
      clearTimeout(idleTimer);
      signal.removeEventListener("abort", abortAttempt);
    }

    const terminal = terminalEvent();
    if (terminal) {
      report("ended");
      return { kind: "terminal", event: terminal };
    }
    if (isAborted()) break;

    if (failure && !failure.isTransient) {
      report("error", failure);
      return { kind: "failed", error: failure };
    }
    if (receivedData) failures = 0;
    failures += 1;
    if (failures > maxAttempts) {
      const error =
        failure ??
        new ApiError({ status: 0, code: "stream_unavailable", message: "Live updates stopped after repeated reconnect attempts." });
      report("error", error);
      return { kind: "failed", error };
    }
    const delay = backoffDelay(failures, retryMs, maxRetryMs, random, failure?.retryAfterSeconds ?? null);
    report("reconnecting", failure, delay);
    await sleep(delay, signal);
  }
  return { kind: "aborted" };
}
