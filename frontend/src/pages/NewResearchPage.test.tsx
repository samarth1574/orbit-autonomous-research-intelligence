import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { errorResponse, jsonResponse } from "@/test/fetch";
import { taskDetail, taskSummary } from "@/test/fixtures";
import { createFakeApi, renderApp } from "@/test/render";

const OBJECTIVE = "Assess the evidence on heat-pump adoption costs in the UK since 2020.";

function setup(configure?: (api: ReturnType<typeof createFakeApi>) => void) {
  const api = createFakeApi()
    .on("POST", /^\/api\/research$/, () =>
      jsonResponse({ task: taskSummary({ id: "new-task", status: "queued" }), links: { self: "/api/research/new-task" } }, { status: 202 }),
    )
    .on("GET", /^\/api\/research\/new-task$/, () => jsonResponse(taskDetail({ id: "new-task", status: "queued", title: "Queued task" })))
    .on("GET", /^\/api\/research\/new-task\/stream$/, () => new Response(new ReadableStream(), { headers: { "Content-Type": "text/event-stream" } }))
    .on("GET", /^\/api\/research\/new-task\/quality$/, () => errorResponse(404, "not_found", "Not found."));
  configure?.(api);
  return renderApp("/research/new", api);
}

describe("New Research form", () => {
  it("validates the objective length before submitting", async () => {
    const user = userEvent.setup();
    const { api } = setup();
    const objective = await screen.findByLabelText("Research objective");

    await user.click(screen.getByRole("button", { name: /Start research/ }));
    expect(await screen.findByText("Describe the objective in at least 10 characters.")).toBeInTheDocument();

    await user.type(objective, "   short   ");
    await user.click(screen.getByRole("button", { name: /Start research/ }));
    expect(await screen.findByText("Describe the objective in at least 10 characters.")).toBeInTheDocument();

    await user.clear(objective);
    await user.click(objective);
    await user.paste("x".repeat(2001));
    await user.click(screen.getByRole("button", { name: /Start research/ }));
    expect(await screen.findByText("Keep the objective to 2,000 characters or fewer.")).toBeInTheDocument();
    expect(objective).toHaveAttribute("aria-invalid", "true");
    expect(api.requestsTo("POST", /^\/api\/research$/)).toHaveLength(0);
  });

  it("requires at least one source", async () => {
    const user = userEvent.setup();
    const { api } = setup();
    await user.type(await screen.findByLabelText("Research objective"), OBJECTIVE);
    for (const name of ["Web", "Academic", "Your documents"]) {
      await user.click(screen.getByRole("switch", { name }));
    }
    await user.click(screen.getByRole("button", { name: /Start research/ }));
    expect(await screen.findByText("Select at least one source.")).toBeInTheDocument();
    expect(api.requestsTo("POST", /^\/api\/research$/)).toHaveLength(0);
  });

  it("submits a valid request with an Idempotency-Key and opens the workspace", async () => {
    const user = userEvent.setup();
    const { api, router } = setup();
    await user.type(await screen.findByLabelText("Research objective"), OBJECTIVE);
    await user.click(screen.getByRole("radio", { name: /Deep/ }));
    await user.click(screen.getByRole("switch", { name: "Your documents" }));
    await user.click(screen.getByRole("button", { name: /Start research/ }));

    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/research/new-task");
    });
    const [post] = api.requestsTo("POST", /^\/api\/research$/);
    expect(post?.headers.get("Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
    expect(post?.headers.get("X-Dev-User")).toBe("dev-alice");
    expect(JSON.parse(typeof post?.body === "string" ? post.body : "{}")).toEqual({
      objective: OBJECTIVE,
      mode: "deep",
      sources: { web: true, academic: true, documents: false },
    });
  });

  it("maps server validation details onto fields and shows rate limits", async () => {
    const user = userEvent.setup();
    const { api } = setup();
    api.on("POST", /^\/api\/research$/, () =>
      errorResponse(422, "validation_error", "Request validation failed.", [{ field: "objective", issue: "too_short" }]),
    );
    await user.type(await screen.findByLabelText("Research objective"), OBJECTIVE);
    await user.click(screen.getByRole("button", { name: /Start research/ }));
    expect(await screen.findByText("Describe the objective in at least 10 characters.")).toBeInTheDocument();

    api.on("POST", /^\/api\/research$/, () =>
      errorResponse(429, "rate_limited", "Too many.", [{ issue: "concurrent_task_limit" }], { "Retry-After": "30" }),
    );
    await user.type(screen.getByLabelText("Research objective"), " (retry)");
    await user.click(screen.getByRole("button", { name: /Start research/ }));
    const notice = await screen.findByText("Rate limited");
    expect(within(notice.parentElement ?? document.body).getByText(/Three tasks are already active/)).toBeInTheDocument();
  });

  it("reuses the Idempotency-Key when the same submission is retried", async () => {
    const user = userEvent.setup();
    const { api } = setup();
    api.on("POST", /^\/api\/research$/, () => errorResponse(503, "service_unavailable", "Database unavailable."));
    await user.type(await screen.findByLabelText("Research objective"), OBJECTIVE);
    await user.click(screen.getByRole("button", { name: /Start research/ }));
    expect(await screen.findByText("Database unavailable.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Start research/ }));
    await waitFor(() => {
      expect(api.requestsTo("POST", /^\/api\/research$/)).toHaveLength(2);
    });
    const [first, second] = api.requestsTo("POST", /^\/api\/research$/);
    expect(first?.headers.get("Idempotency-Key")).toBe(second?.headers.get("Idempotency-Key"));
  });
});

describe("New Research mode budgets", () => {
  it("shows the budgets the server enforces when /api/research/modes answers", async () => {
    const { api } = setup((fake) =>
      fake.on("GET", /^\/api\/research\/modes$/, () =>
        jsonResponse({
        items: [
          { mode: "quick", budgets: { max_tool_calls: 7, max_sources: 5, completion_threshold: 0.5 } },
          { mode: "standard", budgets: { max_tool_calls: 30 } },
          { mode: "deep", budgets: { max_tool_calls: 60 } },
          ],
        }),
      ),
    );
    const quick = await screen.findByRole("radio", { name: /Quick/ });
    await waitFor(() => {
      expect(within(quick).getByText("Tool calls").nextSibling?.textContent).toBe("7");
    });
    expect(within(quick).getByText("Sources").nextSibling?.textContent).toBe("5");
    expect(screen.getByText("(enforced by this server)")).toBeInTheDocument();
    expect(api.requestsTo("GET", /^\/api\/research\/modes$/)).toHaveLength(1);
  });

  it("falls back to the documented defaults when the endpoint is unavailable", async () => {
    setup();
    const quick = await screen.findByRole("radio", { name: /Quick/ });
    expect(within(quick).getByText("Tool calls").nextSibling?.textContent).toBe("12");
    expect(await screen.findByText("(documented defaults)")).toBeInTheDocument();
  });
});
