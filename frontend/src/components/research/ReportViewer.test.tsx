import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { errorResponse, jsonResponse, sseFrame, sseResponse } from "@/test/fetch";
import { quality, taskDetail } from "@/test/fixtures";
import { createFakeApi, renderApp } from "@/test/render";

const report = {
  id: "report-1",
  version: 1,
  title: "AI and employment in India",
  sections: [
    {
      key: "executive_summary",
      heading: "Executive Summary",
      markdown: "Automation exposure is highest in IT services [1]. Healthcare demand keeps rising [2].",
      citation_labels: ["1", "2"],
    },
  ],
  citations: [
    {
      label: "1",
      evidence_id: "ev-1",
      claim_id: "claim-1",
      section_key: "executive_summary",
      validation_status: "valid",
      source: { id: "src-1", kind: "web_page", title: "ILO Employment Outlook", url: "https://example.org/ilo", availability: "available" },
    },
    {
      label: 2,
      evidence_id: "ev-2",
      claim_id: null,
      section_key: "executive_summary",
      validation_status: "valid",
      source: { id: "src-2", kind: "academic_paper", title: "Health workforce study", url: null, availability: "available" },
    },
  ],
  citation_validated: true,
  guardrails: { passed: true, checks: [{ name: "citations_resolve", status: "passed", detail: null }] },
  reproducibility: { app_version: "abc123" },
  generation_mode: "deterministic",
  word_count: 1200,
  created_at: "2026-11-13T10:08:00Z",
};

const evidencePage = {
  items: [
    {
      id: "ev-1",
      evidence_type: "excerpt",
      content: "IT services face the highest share of automatable tasks.",
      locator: { page: 12 },
      retrieved_at: "2026-11-13T10:03:00Z",
      step_id: "step-1",
      source: { id: "src-1", kind: "web_page", title: "ILO Employment Outlook", url: "https://example.org/ilo", publisher: "ILO", published_at: "2026-01-15", availability: "available" },
    },
  ],
  next_cursor: null,
};

function api() {
  return createFakeApi()
    .on("GET", /^\/api\/research\/t1$/, () => jsonResponse(taskDetail({ id: "t1", generation_mode: "deterministic" })))
    .on("GET", /^\/api\/research\/t1\/stream$/, () => sseResponse(sseFrame({ seq: 4, type: "task.completed", task_id: "t1" })))
    .on("GET", /^\/api\/research\/t1\/report$/, () => jsonResponse(report))
    .on("GET", /^\/api\/research\/t1\/quality$/, () => jsonResponse(quality))
    .on("GET", /^\/api\/research\/t1\/evidence$/, () => jsonResponse(evidencePage));
}

describe("Report viewer", () => {
  it("opens the evidence/source drawer from an inline citation", async () => {
    const { router } = renderApp("/research/t1/report", api());
    const citation = await screen.findByRole("button", { name: "Citation 1: open evidence" });
    expect(screen.getAllByText(/Deterministic demo — not real research/).length).toBeGreaterThan(0);

    await userEvent.click(citation);

    const drawer = await screen.findByRole("dialog", { name: "Citation 1" });
    expect(router.state.location.search).toContain("evidence=ev-1");
    expect(router.state.location.search).toContain("citation=1");
    expect(within(drawer).getByRole("heading", { name: "ILO Employment Outlook" })).toBeInTheDocument();
    expect(await within(drawer).findByText("IT services face the highest share of automatable tasks.")).toBeInTheDocument();
    expect(within(drawer).getByText("Citation valid")).toBeInTheDocument();
    expect(within(drawer).getByText("page 12")).toBeInTheDocument();

    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(router.state.location.search).not.toContain("evidence=");
  });

  it("opens the drawer from the citation registry (numeric labels normalised)", async () => {
    renderApp("/research/t1/report", api());
    const registry = await screen.findByRole("region", { name: "Citation registry" });
    await userEvent.click(within(registry).getByRole("button", { name: /Health workforce study/ }));
    const drawer = await screen.findByRole("dialog", { name: "Citation 2" });
    expect(within(drawer).getByRole("heading", { name: "Health workforce study" })).toBeInTheDocument();
  });

  it("shows a status-aware empty state while the report is not ready (409)", async () => {
    const fake = api()
      .on("GET", /^\/api\/research\/t1$/, () => jsonResponse(taskDetail({ id: "t1", status: "running", completed_at: null, stop_reason: null })))
      .on("GET", /^\/api\/research\/t1\/report$/, () => errorResponse(409, "conflict", "Report not ready.", [{ issue: "report_not_ready" }]))
      .on("GET", /^\/api\/research\/t1\/stream$/, () => sseResponse(""));
    renderApp("/research/t1/report", fake);
    expect(await screen.findByText("Report in progress")).toBeInTheDocument();
  });

  it("calls the export endpoint with auth headers", async () => {
    const fake = api().on("GET", /^\/api\/research\/t1\/export\/markdown$/, () =>
      new Response("# Report", { headers: { "Content-Type": "text/markdown", "Content-Disposition": 'attachment; filename="orbit-report-t1.md"' } }),
    );
    Object.defineProperty(URL, "createObjectURL", { configurable: true, value: () => "blob:test" });
    Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: () => undefined });
    const downloads: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      downloads.push(this.download);
    });
    renderApp("/research/t1/report", fake);
    await userEvent.click(await screen.findByRole("button", { name: "Markdown" }));
    const exports = fake.requestsTo("GET", /\/export\/markdown$/);
    expect(exports).toHaveLength(1);
    expect(exports[0]?.headers.get("X-Dev-User")).toBe("dev-alice");
    await waitFor(() => {
      expect(downloads).toEqual(["orbit-report-t1.md"]);
    });
  });

  it("shows validation status and citation integrity counters", async () => {
    const validated = {
      ...report,
      guardrails: {
        passed: true,
        status: "VALID",
        checks: [{ name: "citations_resolve", status: "passed", detail: "2/2 resolve", stage: "citation_integrity", severity: "critical", executed: true }],
        violations: [],
        warnings: [],
        reasons: [],
        repaired: false,
        metadata: { citations: { total: 2, valid: 2, invalid: 0, orphan: 0, unsupported: 0 } },
      },
    };
    renderApp("/research/t1/report", api().on("GET", /^\/api\/research\/t1\/report$/, () => jsonResponse(validated)));
    expect(await screen.findByText("Validation: valid")).toBeInTheDocument();
    const integrity = screen.getByRole("region", { name: "Citation integrity" });
    expect(within(integrity).getByText("Orphan").nextSibling?.textContent).toBe("0");
    expect(within(integrity).getByText("Citations").nextSibling?.textContent).toBe("2");
    expect(screen.getByRole("button", { name: "Markdown" })).toBeEnabled();
  });

  it("disables exports and explains a blocked report", async () => {
    const blocked = {
      ...report,
      status: "rejected",
      citation_validated: false,
      guardrails: {
        passed: false,
        status: "BLOCKED",
        checks: [{ name: "citations_resolve", status: "failed", detail: "1/2 resolve", stage: "citation_integrity", severity: "critical", executed: true }],
        violations: [{ check: "citations_resolve", stage: "citation_integrity", detail: "1/2 resolve", items: [2] }],
        warnings: [],
        reasons: ["citations_resolve: 1/2 resolve"],
        repaired: false,
        metadata: { citations: { total: 2, valid: 1, invalid: 1, orphan: 0, unsupported: 0 } },
      },
    };
    const fake = api().on("GET", /^\/api\/research\/t1\/report$/, () => jsonResponse(blocked));
    renderApp("/research/t1/report", fake);
    expect(await screen.findByText("Validation: blocked")).toBeInTheDocument();
    expect(screen.getByText("Blocked by validation")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Markdown" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "JSON" })).toBeDisabled();
    expect(fake.requestsTo("GET", /\/export\//)).toHaveLength(0);
  });

  it("shows warnings without blocking exports", async () => {
    const warned = {
      ...report,
      guardrails: {
        passed: true,
        status: "WARNING",
        checks: [{ name: "no_overclaiming", status: "failed", detail: "1 finding uses assertive language", stage: "verification_alignment", severity: "warning", executed: true }],
        violations: [],
        warnings: [{ check: "no_overclaiming", stage: "verification_alignment", detail: "1 finding uses assertive language", items: ["C2"] }],
        reasons: [],
        repaired: true,
        metadata: { citations: { total: 2, valid: 2, invalid: 0, orphan: 0, unsupported: 0 } },
      },
    };
    renderApp("/research/t1/report", api().on("GET", /^\/api\/research\/t1\/report$/, () => jsonResponse(warned)));
    expect(await screen.findByText("Validation: warnings")).toBeInTheDocument();
    expect(screen.getByText("Validated with warnings")).toBeInTheDocument();
    expect(screen.getByText("Warning-level")).toBeInTheDocument();
    expect(screen.getByText(/passed after one repair/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "JSON" })).toBeEnabled();
  });
});
