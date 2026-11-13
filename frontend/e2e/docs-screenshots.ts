import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { deflateSync, inflateSync } from "node:zlib";

import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { z } from "zod";

import { API_URL, apiGet, FIXTURE_OBJECTIVE, provenanceNode, reportSchema, requireLiveStack, waitForTerminal } from "./helpers";

/**
 * Regenerates the README / docs screenshots (docs/screenshots/*.png) from the
 * real running app: deterministic mode, dev identity `dev-demo`, data produced
 * by real research runs over the synthetic fixture corpus plus two uploaded
 * documents. Run against an E2E stack:
 *
 *   scripts/e2e-stack.sh start && eval "$(scripts/e2e-stack.sh env)"
 *   cd frontend && pnpm screenshots
 *
 * Existing `dev-demo` tasks and documents are reused, so re-running only
 * refreshes the images. PNGs are re-compressed losslessly to keep them small.
 */
const USER = "dev-demo";
const OUT = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "docs", "screenshots");

const DOCUMENTS = [
  {
    title: "Kerala district hospital staffing review 2024",
    filename: "kerala-hospital-staffing-2024.md",
    content: `# Kerala district hospital staffing review 2024

District hospitals in Kerala added 1,200 health-data technician posts in 2024 after deploying AI radiology triage, according to the state health mission.

Radiologist headcount in Kerala district hospitals stayed flat between 2022 and 2024 while chest X-ray reporting times fell by 30 percent.

Hospital administrators expected demand for 5,000 more AI technicians in India by 2028, with training capacity the main constraint.
`,
  },
  {
    title: "Telemedicine workforce memo: Odisha 2024",
    filename: "odisha-telemedicine-workforce-2024.md",
    content: `# Telemedicine workforce memo: Odisha 2024

Telemedicine clinics in Odisha hired 640 AI-assisted triage nurses in 2024, according to the clinic network.

The network reported that AI triage reduced average waiting times for rural patients by 22 percent in 2024 without reducing nursing posts.
`,
  },
] as const;

const TASKS = [
  { objective: FIXTURE_OBJECTIVE, mode: "standard" },
  {
    objective: "Assess how AI quality inspection is changing manufacturing jobs in India since 2021, including adoption rates, retraining and net employment effects.",
    mode: "deep",
  },
  {
    objective: "How is AI changing healthcare staffing in Indian hospitals, including radiology triage and health-data technician roles in 2024?",
    mode: "standard",
  },
] as const;

const listSchema = z.object({ items: z.array(z.object({ id: z.string(), title: z.string().nullable().optional(), objective: z.string().optional(), status: z.string() })) });

const headers = { "X-Dev-User": USER };

async function ensureDocuments(request: APIRequestContext): Promise<void> {
  const existing = listSchema.parse(await apiGet(request, "/api/documents?limit=100", USER)).items.map((doc) => doc.title);
  for (const doc of DOCUMENTS) {
    if (existing.includes(doc.title)) continue;
    const response = await request.post(`${API_URL}/api/documents`, {
      headers,
      multipart: { file: { name: doc.filename, mimeType: "text/markdown", buffer: Buffer.from(doc.content) }, title: doc.title },
    });
    expect([202, 409]).toContain(response.status());
  }
  await expect
    .poll(async () => listSchema.parse(await apiGet(request, "/api/documents?limit=100", USER)).items.filter((d) => d.status === "ready").length, {
      timeout: 60_000,
    })
    .toBeGreaterThanOrEqual(DOCUMENTS.length);
}

async function ensureTask(request: APIRequestContext, objective: string, mode: string): Promise<string> {
  const found = listSchema
    .parse(await apiGet(request, "/api/research?limit=100", USER))
    .items.find((task) => task.objective === objective && task.status === "completed");
  if (found) return found.id;
  const response = await request.post(`${API_URL}/api/research`, {
    headers: { ...headers, "Idempotency-Key": crypto.randomUUID() },
    data: { objective, mode, sources: { web: true, academic: true, documents: true } },
  });
  expect(response.status()).toBe(202);
  const id = z.object({ task: z.object({ id: z.string() }) }).parse(await response.json()).task.id;
  expect(await waitForTerminal(request, id, USER)).toBe("completed");
  return id;
}

/** Lossless PNG re-compression: re-deflate the image data at the maximum level. */
function recompressPng(path: string): void {
  const input = readFileSync(path);
  const chunks: { type: string; data: Buffer }[] = [];
  for (let offset = 8; offset < input.length; ) {
    const length = input.readUInt32BE(offset);
    const type = input.toString("latin1", offset + 4, offset + 8);
    chunks.push({ type, data: input.subarray(offset + 8, offset + 8 + length) });
    offset += 12 + length;
  }
  const raw = inflateSync(Buffer.concat(chunks.filter((c) => c.type === "IDAT").map((c) => c.data)));
  const idat = deflateSync(raw, { level: 9, memLevel: 9 });
  const crcTable = Array.from({ length: 256 }, (_, n) => {
    let c = n;
    for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    return c >>> 0;
  });
  const crc = (buffer: Buffer): number => {
    let c = 0xffffffff;
    for (const byte of buffer) c = (crcTable[(c ^ byte) & 0xff] ?? 0) ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
  };
  const encode = (type: string, data: Buffer): Buffer => {
    const head = Buffer.alloc(8);
    head.writeUInt32BE(data.length, 0);
    head.write(type, 4, "latin1");
    const tail = Buffer.alloc(4);
    tail.writeUInt32BE(crc(Buffer.concat([head.subarray(4), data])), 0);
    return Buffer.concat([head, data, tail]);
  };
  const parts: Buffer[] = [input.subarray(0, 8)];
  let wroteData = false;
  for (const chunk of chunks) {
    if (chunk.type === "IDAT") {
      if (!wroteData) parts.push(encode("IDAT", idat));
      wroteData = true;
    } else if (chunk.type === "IHDR" || chunk.type === "PLTE" || chunk.type === "IEND") {
      parts.push(encode(chunk.type, chunk.data)); // drop ancillary chunks (metadata)
    }
  }
  const output = Buffer.concat(parts);
  if (output.length < input.length) writeFileSync(path, output);
}

async function shoot(page: Page, name: string): Promise<void> {
  await page.waitForLoadState("networkidle");
  await page.evaluate(() => document.fonts.ready);
  const path = join(OUT, `${name}.png`);
  await page.screenshot({ path, animations: "disabled", caret: "hide" });
  recompressPng(path);
}

test.describe("Documentation screenshots", () => {
  requireLiveStack();
  test.use({ viewport: { width: 1440, height: 900 }, colorScheme: "light", deviceScaleFactor: 1 });

  test("capture", async ({ page, request }) => {
    test.setTimeout(5 * 60_000);
    await ensureDocuments(request);
    const [standard] = await Promise.all(TASKS.map((task) => ensureTask(request, task.objective, task.mode)));
    if (!standard) throw new Error("no standard task");
    const report = reportSchema.parse(await apiGet(request, `/api/research/${standard}/report`, USER));
    const citation = report.citations[0];
    if (!citation) throw new Error("report has no citations");

    await page.addInitScript((user) => {
      sessionStorage.setItem("orbit.dev-identity", user);
    }, USER);

    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Research overview" })).toBeVisible();
    await expect(page.getByText(`· ${USER}`).first()).toBeVisible();
    await shoot(page, "dashboard");

    await page.goto("/research/new");
    await page.getByRole("button", { name: "Example 1" }).click();
    await page.getByRole("radio", { name: /^Standard:/ }).click();
    await page.getByLabel("Research objective").blur();
    await shoot(page, "new-research");

    await page.goto(`/research/${standard}/timeline`);
    await expect(page.getByText(/persisted events · stream complete/)).toBeVisible();
    await shoot(page, "workspace-timeline");

    await page.goto(`/research/${standard}/report?evidence=${citation.evidence_id}&citation=${String(citation.label)}`);
    const drawer = page.getByRole("dialog", { name: `Citation ${String(citation.label)}` });
    await expect(drawer.getByText("Citation valid")).toBeVisible();
    await expect(drawer.locator("blockquote")).toBeVisible();
    await shoot(page, "report-citation-drawer");
    await page.keyboard.press("Escape");

    await page.goto(`/research/${standard}/intelligence`);
    await expect(page.getByRole("heading", { name: "Research coverage" })).toBeVisible();
    await shoot(page, "intelligence");

    await page.goto(`/research/${standard}/provenance`);
    await page.getByRole("region", { name: "Report sections" }).getByRole("button", { name: /^Key Findings/ }).click();
    await provenanceNode(page.getByRole("region", { name: "Linked to report section" }), "Claim").first().click();
    await provenanceNode(page.getByRole("region", { name: "Linked to claim" }), "Evidence").first().click();
    await expect(page.getByRole("button", { name: "Open evidence" })).toBeVisible();
    await shoot(page, "provenance-explorer");

    await page.goto(`/research/${standard}/evidence`);
    await expect(page.getByRole("heading", { name: "Evidence Explorer" })).toBeVisible();
    await shoot(page, "evidence-explorer");

    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto(`/research/${standard}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await shoot(page, "mobile-workspace");
  });
});
