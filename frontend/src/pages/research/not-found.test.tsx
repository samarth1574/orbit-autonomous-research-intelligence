import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ApiError, isNotFoundError } from "@/lib/api/errors";
import { errorResponse, jsonResponse, sseFrame, sseResponse } from "@/test/fetch";
import { quality, taskDetail } from "@/test/fixtures";
import { createFakeApi, renderApp } from "@/test/render";

describe("isNotFoundError", () => {
  it.each([
    [new ApiError({ status: 404, code: "not_found", message: "Resource not found." }), true],
    [new ApiError({ status: 422, code: "validation_error", message: "x", details: [{ field: "path.task_id", issue: "uuid_parsing" }] }), true],
    [new ApiError({ status: 422, code: "validation_error", message: "x", details: [{ field: "query.limit", issue: "too_big" }] }), false],
    [new ApiError({ status: 422, code: "validation_error", message: "x" }), false],
    [new ApiError({ status: 500, code: "internal_error", message: "x" }), false],
    [new Error("boom"), false],
  ])("%#", (error, expected) => {
    expect(isNotFoundError(error)).toBe(expected);
  });
});

describe("Workspace not-found states", () => {
  it("shows the not-found state for an unknown task", async () => {
    const api = createFakeApi().on("GET", /^\/api\/research\/[^/]+$/, () => errorResponse(404, "not_found", "Resource not found."));
    renderApp("/research/00000000-0000-4000-8000-000000000000", api);
    expect(await screen.findByText("Research task not found")).toBeInTheDocument();
  });

  it("shows the same not-found state for a malformed task id (the API rejects the path with 422)", async () => {
    const api = createFakeApi().on("GET", /^\/api\/research\/not-a-uuid$/, () =>
      errorResponse(422, "validation_error", "The request failed validation.", [{ field: "path.task_id", issue: "uuid_parsing" }]),
    );
    renderApp("/research/not-a-uuid", api);
    expect(await screen.findByText("Research task not found")).toBeInTheDocument();
    expect(screen.queryByText("Could not load this research task")).not.toBeInTheDocument();
  });

  it("shows the claim not-found state for a malformed claim id", async () => {
    const task = taskDetail({ id: "task-c", title: "Claims task" });
    const api = createFakeApi()
      .on("GET", /^\/api\/research\/task-c$/, () => jsonResponse(task))
      .on("GET", /^\/api\/research\/task-c\/stream$/, () => sseResponse(sseFrame({ seq: 4, type: "task.completed", task_id: "task-c" })))
      .on("GET", /^\/api\/research\/task-c\/quality$/, () => jsonResponse(quality))
      .on("GET", /^\/api\/research\/task-c\/claims\/bogus$/, () =>
        errorResponse(422, "validation_error", "The request failed validation.", [{ field: "path.claim_id", issue: "uuid_parsing" }]),
      );
    renderApp("/research/task-c/claims/bogus", api);
    expect(await screen.findByText("Claim not found")).toBeInTheDocument();
  });
});
