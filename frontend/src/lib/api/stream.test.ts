import { describe, expect, it, vi } from "vitest";

import { controllableSse, errorResponse, sseFrame, sseResponse } from "@/test/fetch";

import type { ResearchEvent } from "./schemas";
import { backoffDelay, runEventStream, type OpenStreamInit, type StreamState } from "./stream";

const frame = (seq: number, type = "evidence.added") => sseFrame({ seq, type, task_id: "t1" });
const noSleep = vi.fn(() => Promise.resolve());

describe("runEventStream", () => {
  it("resumes with Last-Event-ID after a dropped connection, skips replayed duplicates and stops at the terminal event", async () => {
    const opens: (string | null)[] = [];
    const responses = [
      () => sseResponse(`retry: 3000\n\n${frame(1, "task.started")}${frame(2)}event: heartbeat\ndata: {"ts":1}\n\n: keep-alive\n\n`),
      () => sseResponse(`${frame(2)}${frame(3)}${frame(4, "task.completed")}`),
    ];
    const events: ResearchEvent[] = [];
    const ids: (string | null)[] = [];
    const heartbeat = vi.fn();
    const outcome = await runEventStream({
      open: (init: OpenStreamInit) => {
        opens.push(init.lastEventId);
        const next = responses.shift();
        return Promise.resolve(next ? next() : errorResponse(500, "internal_error", "unexpected"));
      },
      signal: new AbortController().signal,
      onEvent: (event, lastEventId) => {
        events.push(event);
        ids.push(lastEventId);
      },
      onHeartbeat: heartbeat,
      sleep: noSleep,
      random: () => 0.5,
    });

    expect(opens).toEqual([null, "2"]); // the heartbeat (no id) did not advance the resume position
    expect(events.map((event) => event.seq)).toEqual([1, 2, 3, 4]);
    expect(ids).toEqual(["1", "2", "3", "4"]);
    expect(heartbeat).toHaveBeenCalledTimes(2);
    expect(outcome.kind).toBe("terminal");
    expect(outcome.kind === "terminal" && outcome.event.type).toBe("task.completed");
  });

  it("starts from a provided Last-Event-ID", async () => {
    const opens: (string | null)[] = [];
    await runEventStream({
      open: (init) => {
        opens.push(init.lastEventId);
        return Promise.resolve(sseResponse(frame(10, "task.failed")));
      },
      signal: new AbortController().signal,
      lastEventId: "9",
      onEvent: () => undefined,
      sleep: noSleep,
    });
    expect(opens).toEqual(["9"]);
  });

  it("treats terminal events as the end of the stream even if the connection stays open", async () => {
    const open = vi.fn((init: OpenStreamInit) => {
      const stream = controllableSse(init.signal);
      stream.push(frame(1, "task.cancelled"));
      return Promise.resolve(stream.response); // never closed by the "server"
    });
    const outcome = await runEventStream({ open, signal: new AbortController().signal, onEvent: () => undefined, sleep: noSleep });
    expect(outcome.kind).toBe("terminal");
    expect(open).toHaveBeenCalledTimes(1);
  });

  it("does not retry fatal errors (404) and reports the error state", async () => {
    const states: StreamState[] = [];
    const open = vi.fn(() => Promise.reject(new Error("unused")));
    open.mockImplementation(async () => {
      const { errorFromResponse } = await import("./errors");
      throw await errorFromResponse(errorResponse(404, "not_found", "Not found."));
    });
    const outcome = await runEventStream({
      open,
      signal: new AbortController().signal,
      onEvent: () => undefined,
      onState: (state) => states.push(state),
      sleep: noSleep,
    });
    expect(outcome.kind).toBe("failed");
    expect(open).toHaveBeenCalledTimes(1);
    expect(states.at(-1)?.phase).toBe("error");
  });

  it("retries transient failures with exponential backoff, then gives up", async () => {
    const delays: number[] = [];
    const open = vi.fn(async () => {
      const { errorFromResponse } = await import("./errors");
      throw await errorFromResponse(errorResponse(503, "service_unavailable", "Down."));
    });
    const outcome = await runEventStream({
      open,
      signal: new AbortController().signal,
      onEvent: () => undefined,
      maxAttempts: 3,
      random: () => 0.5,
      sleep: (ms) => {
        delays.push(ms);
        return Promise.resolve();
      },
    });
    expect(outcome.kind).toBe("failed");
    expect(open).toHaveBeenCalledTimes(4);
    expect(delays).toEqual([3000, 6000, 12000]);
  });

  it("aborts immediately when the signal fires (task switch / unmount)", async () => {
    const controller = new AbortController();
    const open = vi.fn((init: OpenStreamInit) => {
      const stream = controllableSse(init.signal);
      stream.push(frame(1));
      return Promise.resolve(stream.response);
    });
    const seen: number[] = [];
    const promise = runEventStream({
      open,
      signal: controller.signal,
      onEvent: (event) => {
        seen.push(event.seq);
        controller.abort();
      },
      sleep: noSleep,
    });
    await expect(promise).resolves.toEqual({ kind: "aborted" });
    expect(seen).toEqual([1]);
    expect(open).toHaveBeenCalledTimes(1);
  });

  it("skips malformed frames without breaking the stream", async () => {
    const events: number[] = [];
    await runEventStream({
      open: () => Promise.resolve(sseResponse(`id: 1\nevent: x\ndata: {not json\n\n${frame(2, "task.completed")}`)),
      signal: new AbortController().signal,
      onEvent: (event) => events.push(event.seq),
      sleep: noSleep,
    });
    expect(events).toEqual([2]);
  });
});

describe("backoffDelay", () => {
  it("caps exponential growth and honours Retry-After", () => {
    expect(backoffDelay(1, 3000, 30_000, () => 0.5, null)).toBe(3000);
    expect(backoffDelay(10, 3000, 30_000, () => 0.5, null)).toBe(30_000);
    expect(backoffDelay(1, 3000, 30_000, () => 0.5, 20)).toBe(20_000);
  });
});
