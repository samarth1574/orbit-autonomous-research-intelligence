import { describe, expect, it } from "vitest";

import { claimPageSchema, conflictListSchema, provenanceGraphSchema, reportSchema, taskDetailSchema } from "./schemas";

/** Shapes as emitted by the in-progress backend models (backend/app/schemas/research.py). */
describe("contract compatibility", () => {
  it("accepts integer citation labels, nullable section keys and report status", () => {
    const report = reportSchema.parse({
      id: "r1",
      version: 1,
      status: "validated",
      title: "Report",
      sections: [{ key: "summary", heading: "Summary", markdown: "Text [1].", citation_labels: [1] }],
      citations: [
        {
          label: 1,
          evidence_id: "e1",
          claim_id: null,
          section_key: null,
          section_keys: ["summary"],
          validation_status: "valid",
          source: { id: "s1", kind: "web_page", title: "T", url: null, publisher: null, published_at: "2026-01-01", availability: "available", quality: null },
        },
      ],
      citation_validated: true,
      guardrails: { passed: true, checks: [{ name: "schema", status: "passed", detail: "" }] },
      reproducibility: {},
      generation_mode: "deterministic",
      word_count: 10,
      created_at: "2026-11-13T10:00:00Z",
    });
    expect(report.citations[0]?.label).toBe("1");
    expect(report.sections[0]?.citation_labels).toEqual(["1"]);
    expect(report.citations[0]?.section_keys).toEqual(["summary"]);
  });

  it("normalises flat claim confidence and tolerates extra fields", () => {
    const page = claimPageSchema.parse({
      items: [
        {
          id: "c1",
          text: "Claim",
          claim_type: "direct",
          importance: "central",
          verification_status: "verified",
          confidence: { overall: 0.7, evidence_strength: 0.8, consistency: 0.9 },
          sub_question_ids: ["q1"],
          evidence_count: 2,
        },
      ],
      next_cursor: null,
    });
    expect(page.items[0]?.confidence).toEqual({ overall: 0.7, components: { evidence_strength: 0.8, consistency: 0.9 } });
    expect(page.items[0]?.citation_labels).toEqual([]);
  });

  it("accepts conflict lists as {items} or arrays, and provenance edges with `from`", () => {
    const conflict = { id: "k1", conflict_type: "scope", resolution: "unresolved", severity: "low", summary: "s", analysis: {}, claim_ids: ["c1"] };
    expect(conflictListSchema.parse({ items: [conflict] })).toHaveLength(1);
    expect(conflictListSchema.parse([conflict])).toHaveLength(1);
    const graph = provenanceGraphSchema.parse({
      nodes: [{ id: "n1", kind: "objective", ref_id: null, ref_key: "", label: "Objective", attributes: {} }],
      edges: [{ id: "e1", from: "n1", to: "n1", kind: "planned" }],
      truncated: false,
    });
    expect(graph.edges[0]?.from).toBe("n1");
  });

  it("parses task detail with object completion criteria and extra step fields", () => {
    const task = taskDetailSchema.parse({
      id: "t1",
      title: null,
      objective: "Objective text",
      mode: "quick",
      status: "running",
      generation_mode: "live",
      stop_reason: null,
      counts: { sources: 0, evidence: 0, claims: 0, verified_claims: 0, conflicts: 0 },
      created_at: "2026-11-13T10:00:00Z",
      started_at: null,
      completed_at: null,
      budgets: { max_tool_calls: 12 },
      budget_usage: { tool_calls: 1, started_at: "2026-11-13T10:00:01Z" },
      options: { web: true, academic: false, documents: false, document_ids: [] },
      plan: { version: 1, title: "Plan", sub_questions: [{ id: "q1", text: "Q" }], completion_criteria: [{ sub_question_id: "q1", criterion: "C" }], required_source_categories: [] },
      steps: [{ id: "s1", step_key: "s1", plan_version: 1, ordinal: 1, kind: "planned", question: "Q", tool: "web_search", status: "pending", result_summary: null, sub_question_ids: ["q1"], started_at: null, completed_at: null }],
      gaps: [{ id: "g1", gap_type: "weak_support", sub_question_id: "q1", description: "D", priority: 0.4, status: "open" }],
      analysis: null,
      last_event_seq: 3,
      error: null,
    });
    expect(task.plan?.completion_criteria[0]).toEqual({ sub_question_id: "q1", criterion: "C" });
    expect(task.gaps[0]?.followup_step_id).toBeNull();
  });
});
