import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { jsonResponse } from "@/test/fetch";
import { createFakeApi, renderApp } from "@/test/render";

const summary = {
  suites: [
    {
      suite: "retrieval-v2",
      latest: {
        status: "passed",
        generation_mode: "deterministic",
        metrics: {
          metrics: [
            { name: "hit_rate@5", config: "reranked", score: 0.8667, numerator: 52, denominator: 60, threshold: { min: 0.81, gate: "mandatory" }, status: "PASS" },
            { name: "foreign_chunks_returned", config: "hybrid", score: 0, numerator: 0, denominator: 335, threshold: { max: 0, gate: "mandatory" }, status: "PASS" },
          ],
          counts: { total: 67 },
        },
        thresholds: {},
        dataset_version: "retrieval-v2",
        code_version: "0.1.0",
        completed_at: "2026-11-13T18:00:00Z",
      },
    },
  ],
  live: { status: "skipped", reason: "No live model provider is configured (deterministic mode)." },
};

describe("Trust & Quality evaluations", () => {
  it("shows each measured metric with its counts and threshold", async () => {
    renderApp("/trust", createFakeApi().on("GET", /^\/api\/evaluations\/summary$/, () => jsonResponse(summary)));
    const row = (await screen.findByText(/reranked · Hit rate@5/i)).closest("tr");
    if (row === null) throw new Error("metric row not found");
    const cells = within(row).getAllByRole("cell");
    expect(cells[0]?.textContent).toBe("0.867 (52/60)");
    expect(cells[1]?.textContent).toBe("≥ 0.810");
    expect(screen.getByText(/hybrid · Foreign chunks returned/i)).toBeInTheDocument();
    expect(screen.getByText("≤ 0")).toBeInTheDocument();
  });
});
