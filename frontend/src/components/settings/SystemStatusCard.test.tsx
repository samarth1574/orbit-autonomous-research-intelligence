import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { errorResponse, jsonResponse } from "@/test/fetch";
import { createFakeApi, renderApp } from "@/test/render";

const status = {
  version: "0.1.0",
  environment: "development",
  auth_mode: "dev",
  workspace_id: "8d1f2b8e-0c1a-4b9a-9e47-2f5d6c7a8b90",
  database: "ok",
  persistence: { engine: "postgresql", vector_extension: "ok", checkpoints: "ok" },
  worker: { status: "online", workers: 1, last_seen_seconds: 4.2, queued_jobs: 0, running_jobs: 1, oldest_queued_seconds: null },
  research: {
    generation_mode: "deterministic",
    llm_provider: "deterministic",
    embedding_provider: "local",
    embedding_model: "BAAI/bge-small-en-v1.5",
    embedding_dimensions: 384,
    reranker: "cross_encoder",
    web_search: "not_configured",
    academic_search: true,
  },
  guardrails: { validator_version: "orbit-guardrails-v2", prompt_version: "orbit-roles-v2", exports_require_validation: true },
  ocr: { engine: "tesseract", status: "ok", version: "tesseract 5.5.5", languages: "eng" },
};

describe("System status card", () => {
  it("shows the worker, persistence, models and guardrails the API reports", async () => {
    renderApp("/settings", createFakeApi().on("GET", /^\/api\/system\/status$/, () => jsonResponse(status)));
    expect(await screen.findByText("Online")).toBeInTheDocument();
    expect(screen.getByText(/1 active · last seen 4s ago/)).toBeInTheDocument();
    expect(screen.getByText("orbit-guardrails-v2")).toBeInTheDocument();
    expect(screen.getByText("Exports require validation")).toBeInTheDocument();
    expect(screen.getByText(/BAAI\/bge-small-en-v1.5/)).toBeInTheDocument();
    expect(screen.getByText("OCR (scans)")).toBeInTheDocument();
    expect(screen.getByText("tesseract 5.5.5")).toBeInTheDocument();
    expect(screen.getByText("languages eng")).toBeInTheDocument();
  });

  it("flags a missing OCR engine and hides the row for APIs that do not report it", async () => {
    const missing = { ...status, ocr: { engine: "tesseract", status: "unavailable", version: null, languages: "eng" } };
    const { unmount } = renderApp("/settings", createFakeApi().on("GET", /^\/api\/system\/status$/, () => jsonResponse(missing)));
    expect(await screen.findByText("OCR (scans)")).toBeInTheDocument();
    expect(screen.getByText("Unavailable")).toBeInTheDocument();
    unmount();
    const { ocr: _ocr, ...legacy } = status;
    renderApp("/settings", createFakeApi().on("GET", /^\/api\/system\/status$/, () => jsonResponse(legacy)));
    expect(await screen.findByText("Online")).toBeInTheDocument();
    expect(screen.queryByText("OCR (scans)")).not.toBeInTheDocument();
  });

  it("shows an error state when the status endpoint fails", async () => {
    renderApp("/settings", createFakeApi().on("GET", /^\/api\/system\/status$/, () => errorResponse(503, "service_unavailable", "Unavailable.")));
    expect(await screen.findByText("System status unavailable")).toBeInTheDocument();
  });
});
