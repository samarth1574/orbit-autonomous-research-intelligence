import { readFileSync } from "node:fs";

import { expect, test, type APIRequestContext, type Download, type Locator, type Page } from "@playwright/test";
import { z } from "zod";

/**
 * Shared helpers for the end-to-end specs. They run against a live stack in
 * development auth mode with the deterministic provider; `scripts/e2e-stack.sh`
 * starts one and prints the variables below.
 */
export const API_URL = (process.env.E2E_API_URL ?? "").replace(/\/+$/, "");

/** Every spec needs a live stack; without it the suite is skipped (reported as skipped), not failed. */
export function requireLiveStack(): void {
  test.skip(
    !process.env.E2E_BASE_URL || !API_URL,
    "Set E2E_BASE_URL and E2E_API_URL (printed by scripts/e2e-stack.sh start) to run the end-to-end specs.",
  );
}

/** Development identities offered by the E2E build (E2E_DEV_USERS in scripts/e2e-stack.sh). */
export const USERS = { alice: "dev-alice", bob: "dev-bob", carol: "dev-carol" } as const;

/** The deterministic fixture corpus covers this objective (it is the New Research page's first example). */
export const FIXTURE_OBJECTIVE =
  "Analyse the impact of artificial intelligence on India's employment market over the next five years. Compare opportunities and risks across IT, manufacturing, healthcare and education.";

// --- API (used to cross-check what the UI shows; never to fake UI results) ---------

export const taskSchema = z.object({
  id: z.string(),
  objective: z.string(),
  status: z.string(),
  mode: z.string(),
  generation_mode: z.string(),
  counts: z.object({
    sources: z.number(),
    evidence: z.number(),
    claims: z.number(),
    verified_claims: z.number(),
    conflicts: z.number(),
  }),
});

export const reportSchema = z.object({
  id: z.string(),
  version: z.number(),
  title: z.string(),
  status: z.string(),
  citation_validated: z.boolean(),
  sections: z.array(z.object({ key: z.string(), heading: z.string(), markdown: z.string() })),
  citations: z.array(
    z.object({
      label: z.union([z.number(), z.string()]),
      evidence_id: z.string(),
      validation_status: z.string(),
      source: z.object({ title: z.string() }).nullable(),
    }),
  ),
});

export type ApiReport = z.infer<typeof reportSchema>;

export async function apiGet(request: APIRequestContext, path: string, user: string): Promise<unknown> {
  const response = await request.get(`${API_URL}${path}`, { headers: { "X-Dev-User": user } });
  expect(response.status(), `GET ${path} as ${user}`).toBe(200);
  const body: unknown = await response.json();
  return body;
}

export async function apiTask(request: APIRequestContext, taskId: string, user: string) {
  return taskSchema.parse(await apiGet(request, `/api/research/${taskId}`, user));
}

/** Polls the API until the task reaches a terminal status. */
export async function waitForTerminal(request: APIRequestContext, taskId: string, user: string, timeoutMs = 120_000) {
  let status = "";
  await expect
    .poll(
      async () => {
        status = (await apiTask(request, taskId, user)).status;
        return ["completed", "failed", "cancelled"].includes(status);
      },
      { timeout: timeoutMs, intervals: [250, 500, 1000] },
    )
    .toBe(true);
  return status;
}

/** Creates a task through the API (for specs whose subject is not the New Research form). */
export async function apiCreateTask(
  request: APIRequestContext,
  user: string,
  objective: string,
  mode: "quick" | "standard" | "deep" = "quick",
  sources = { web: true, academic: true, documents: true },
): Promise<string> {
  const response = await request.post(`${API_URL}/api/research`, {
    headers: { "X-Dev-User": user, "Idempotency-Key": crypto.randomUUID() },
    data: { objective, mode, sources },
  });
  expect(response.status(), "POST /api/research").toBe(202);
  const body: unknown = await response.json();
  return z.object({ task: z.object({ id: z.string() }) }).parse(body).task.id;
}

// --- UI ------------------------------------------------------------------------------

/** The dev identity badge (in the header from `sm` up, in a banner below it). */
export function identityBadge(page: Page, user: string) {
  return page.getByText(`· ${user}`, { exact: true }).filter({ visible: true }).first();
}

export async function expectDevIdentity(page: Page, user: string = USERS.alice): Promise<void> {
  await expect(page.getByText("Development identity").filter({ visible: true }).first()).toBeVisible();
  await expect(identityBadge(page, user)).toBeVisible();
}

/** Switches the development identity through the account menu (the choice is kept for this tab). */
export async function switchIdentity(page: Page, user: string): Promise<void> {
  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("menuitemradio", { name: user }).click();
  await expect(identityBadge(page, user)).toBeVisible();
}

/** Opens the app as a given development identity. */
export async function openAs(page: Page, user: string, path = "/"): Promise<void> {
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Account menu" })).toBeVisible();
  if (!(await identityBadge(page, user).isVisible())) await switchIdentity(page, user);
  if (path !== "/") await page.goto(path);
}

export interface NewResearchOptions {
  mode?: "Quick" | "Standard" | "Deep";
  web?: boolean;
  academic?: boolean;
  documents?: boolean;
  /** Titles of ready documents to pin. */
  pinDocuments?: string[];
}

/** Creates a research task through the New Research form and returns its id. */
export async function createResearch(page: Page, objective: string, options: NewResearchOptions = {}): Promise<string> {
  await page.goto("/research/new");
  await expect(page.getByRole("heading", { name: "What should ORBIT investigate?" })).toBeVisible();
  await page.getByLabel("Research objective").fill(objective);
  await page.getByRole("radio", { name: new RegExp(`^${options.mode ?? "Quick"}:`) }).click();
  for (const [label, wanted] of [
    ["Web", options.web],
    ["Academic", options.academic],
    ["Your documents", options.documents],
  ] as const) {
    if (wanted === undefined) continue;
    const toggle = page.getByRole("switch", { name: label, exact: true });
    if ((await toggle.getAttribute("aria-checked")) !== String(wanted)) await toggle.click();
  }
  for (const title of options.pinDocuments ?? []) {
    await page.getByRole("checkbox", { name: title }).check();
  }
  await page.getByRole("button", { name: /Start research/ }).click();
  await page.waitForURL(/\/research\/[0-9a-f-]{36}$/);
  const id = /\/research\/([0-9a-f-]{36})$/.exec(page.url())?.[1];
  if (!id) throw new Error(`Unexpected workspace URL: ${page.url()}`);
  return id;
}

/** The task status badge in the workspace header. */
export function headerStatus(page: Page, label: string) {
  return page.getByRole("main").getByText(label, { exact: true }).first();
}

/**
 * A Provenance Explorer node button of one kind. Its accessible name ends with
 * "<Kind> [edge kind] <n> links"; matching the kind there (not anywhere in the
 * label) keeps e.g. the "Evidence" report section from matching kind "Evidence".
 */
export function provenanceNode(region: Locator, kind: "Claim" | "Citation" | "Evidence" | "Source") {
  return region.getByRole("button", { name: new RegExp(` ${kind}( \\w+)? \\d+ links$`) });
}

/** Reads a finished download into a string. */
export async function downloadText(download: Download): Promise<string> {
  const path = await download.path();
  return readFileSync(path, "utf8");
}

/** Pauses (SIGSTOP) or resumes (SIGCONT) the E2E worker, to observe queued tasks and live streaming deterministically. */
export function signalWorker(signal: "SIGSTOP" | "SIGCONT"): void {
  const file = process.env.E2E_WORKER_PID_FILE;
  if (!file) throw new Error("E2E_WORKER_PID_FILE is not set (scripts/e2e-stack.sh sets it).");
  const pid = Number(readFileSync(file, "utf8").trim());
  if (!Number.isInteger(pid) || pid <= 0) throw new Error(`Invalid worker pid in ${file}`);
  process.kill(pid, signal);
}

/** Uploads a Markdown document through the Sources page and waits until it is ingested. */
export async function uploadDocument(page: Page, title: string, filename: string, content: string): Promise<void> {
  await page.goto("/sources");
  await expect(page.getByRole("heading", { name: "Sources", level: 1 })).toBeVisible();
  await page.locator('input[type="file"]').setInputFiles({ name: filename, mimeType: "text/markdown", buffer: Buffer.from(content) });
  await page.getByLabel("Title (optional)").fill(title);
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  await expect(page.getByText("Upload accepted")).toBeVisible();
  const row = page.getByRole("row", { name: new RegExp(title) });
  await expect(row.getByText(/^(Ready|Failed)$/)).toBeVisible({ timeout: 2 * 60_000 });
  await expect(row.getByText("Ready")).toBeVisible();
}

/**
 * Fails when the page scrolls horizontally, listing the widest offenders that are
 * not inside their own horizontal scroll container.
 */
export async function expectNoHorizontalOverflow(page: Page, context: string): Promise<void> {
  const result = await page.evaluate(() => {
    const root = document.documentElement;
    const width = root.clientWidth;
    const scrollsX = (element: Element): boolean => {
      const style = getComputedStyle(element);
      return ["auto", "scroll", "hidden", "clip"].includes(style.overflowX);
    };
    const offenders: string[] = [];
    for (const element of Array.from(document.body.querySelectorAll("*"))) {
      const rect = element.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0 || rect.right <= width + 1) continue;
      let parent = element.parentElement;
      let clipped = false;
      while (parent && parent !== document.body) {
        if (scrollsX(parent)) {
          clipped = true;
          break;
        }
        parent = parent.parentElement;
      }
      if (clipped) continue;
      const name = element.tagName.toLowerCase();
      const label = element.getAttribute("aria-label") ?? element.textContent.trim().slice(0, 40);
      offenders.push(`${name}${element.id ? `#${element.id}` : ""} right=${Math.round(rect.right)} "${label}"`);
      if (offenders.length >= 5) break;
    }
    return { scrollWidth: root.scrollWidth, width, offenders };
  });
  expect(result.offenders, `${context}: elements beyond the ${result.width}px viewport`).toEqual([]);
  expect(result.scrollWidth, `${context}: document scroll width`).toBeLessThanOrEqual(result.width);
}
