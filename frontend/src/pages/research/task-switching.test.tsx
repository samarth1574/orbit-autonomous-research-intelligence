import { act, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { deferredResponse, jsonResponse, sseFrame, sseResponse, type RecordedRequest } from "@/test/fetch";
import { quality, taskDetail } from "@/test/fixtures";
import { createFakeApi, renderApp } from "@/test/render";

const TASK_A = taskDetail({ id: "task-a", title: "Task A title", objective: "Objective for task A about solar adoption." });
const TASK_B = taskDetail({ id: "task-b", title: "Task B title", objective: "Objective for task B about battery recycling." });

describe("Research workspace task switching", () => {
  it("aborts the previous task's requests and never shows its data for the next task", async () => {
    const pendingA: { request: RecordedRequest; resolve: (response: Response) => void }[] = [];
    const api = createFakeApi()
      .on("GET", /^\/api\/research\/task-a$/, (request) => {
        const deferred = deferredResponse(request.signal);
        pendingA.push({ request, resolve: deferred.resolve });
        return deferred.promise;
      })
      .on("GET", /^\/api\/research\/task-b$/, () => jsonResponse(TASK_B))
      .on("GET", /^\/api\/research\/task-b\/stream$/, () => sseResponse(sseFrame({ seq: 4, type: "task.completed", task_id: "task-b" })))
      .on("GET", /^\/api\/research\/task-b\/quality$/, () => jsonResponse(quality));

    const { router } = renderApp("/research/task-a", api);
    await waitFor(() => {
      expect(pendingA).toHaveLength(1);
    });
    expect(screen.getByText("Loading research task…")).toBeInTheDocument();

    await act(async () => {
      await router.navigate("/research/task-b");
    });

    expect(await screen.findByRole("heading", { level: 1, name: "Task B title" })).toBeInTheDocument();
    const requestA = pendingA[0];
    expect(requestA?.request.signal?.aborted).toBe(true);

    // A late response for task A must not leak into task B's view.
    await act(async () => {
      requestA?.resolve(jsonResponse(TASK_A));
      await Promise.resolve();
    });
    expect(screen.queryByText("Task A title")).not.toBeInTheDocument();
    expect(screen.queryByText(TASK_A.objective)).not.toBeInTheDocument();
    expect(screen.getByText(TASK_B.objective)).toBeInTheDocument();
  });

  it("closes the previous task's event stream when switching", async () => {
    const streamSignals: AbortSignal[] = [];
    const api = createFakeApi()
      .on("GET", /^\/api\/research\/task-a$/, () => jsonResponse({ ...TASK_A, status: "running", completed_at: null }))
      .on("GET", /^\/api\/research\/task-a\/stream$/, (request) => {
        if (request.signal) streamSignals.push(request.signal);
        return deferredResponse(request.signal).promise;
      })
      .on("GET", /^\/api\/research\/task-a\/quality$/, () => jsonResponse(quality))
      .on("GET", /^\/api\/research\/task-b$/, () => jsonResponse(TASK_B))
      .on("GET", /^\/api\/research\/task-b\/stream$/, () => sseResponse(sseFrame({ seq: 4, type: "task.completed", task_id: "task-b" })))
      .on("GET", /^\/api\/research\/task-b\/quality$/, () => jsonResponse(quality));

    const { router } = renderApp("/research/task-a", api);
    expect(await screen.findByRole("heading", { level: 1, name: "Task A title" })).toBeInTheDocument();
    await waitFor(() => {
      expect(streamSignals.length).toBeGreaterThan(0);
    });

    await act(async () => {
      await router.navigate("/research/task-b");
    });
    expect(await screen.findByRole("heading", { level: 1, name: "Task B title" })).toBeInTheDocument();
    expect(streamSignals.every((signal) => signal.aborted)).toBe(true);
    expect(screen.queryByText("Task A title")).not.toBeInTheDocument();
  });
});
