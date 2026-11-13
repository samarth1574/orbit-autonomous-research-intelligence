import { describe, expect, it } from "vitest";

import { describeEvent, EMPTY_EVENT_LOG, mergeEvent } from "./events";
import type { ResearchEvent } from "./schemas";

const event = (seq: number, type = "evidence.added", payload: Record<string, unknown> = {}): ResearchEvent => ({
  seq,
  type,
  task_id: "t1",
  created_at: "2026-11-13T19:40:00Z",
  payload,
});

describe("event log merging", () => {
  it("deduplicates by seq, keeps order and marks terminal events", () => {
    let log = mergeEvent(EMPTY_EVENT_LOG, event(2), "2");
    log = mergeEvent(log, event(1), "2");
    log = mergeEvent(log, event(2), "2");
    log = mergeEvent(log, event(3, "task.completed"), "3");
    expect(log.events.map((item) => item.seq)).toEqual([1, 2, 3]);
    expect(log.lastEventId).toBe("3");
    expect(log.terminal).toBe(true);
  });

  it("summarises payloads using only safe fields", () => {
    expect(describeEvent(event(1, "tool.called", { tool: "web_search", status: "ok", duration_ms: 420, result_count: 8 }))).toBe(
      "web_search · ok · 420 ms · 8 results",
    );
    expect(describeEvent(event(2, "task.completed", { stop_reason: "no_new_evidence" }))).toBe("No new evidence");
  });
});
