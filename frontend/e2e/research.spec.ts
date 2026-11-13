import { expect, test } from "@playwright/test";
import { z } from "zod";

import {
  apiGet,
  apiTask,
  downloadText,
  expectDevIdentity,
  FIXTURE_OBJECTIVE,
  headerStatus,
  provenanceNode,
  reportSchema,
  requireLiveStack,
  signalWorker,
  USERS,
} from "./helpers";

/**
 * The full deterministic journey as one user would walk it, from sign-in to
 * sign-out. Every screen is cross-checked against the API, so a passing run
 * means the UI showed the persisted research, not placeholder content.
 */
test.describe("Research journey", () => {
  requireLiveStack();

  test.afterEach(() => {
    signalWorker("SIGCONT"); // never leave the shared worker paused
  });

  test("sign in → research → live timeline → intelligence → report → exports → history → sign out", async ({ page, request }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    const marker = `journey${Date.now()}`;
    const objective = `${FIXTURE_OBJECTIVE} (${marker})`;
    let taskId = "";

    await test.step("open ORBIT and sign in with a development identity", async () => {
      await page.goto("/");
      await expectDevIdentity(page, USERS.alice);
      // Start from an explicit sign-in: sign out, then choose the identity on the sign-in page.
      await page.getByRole("button", { name: "Account menu" }).click();
      await page.getByRole("menuitem", { name: "Sign out" }).click();
      await expect(page).toHaveURL(/\/sign-in\?redirect_url=%2F$/);
      await expect(page.getByRole("heading", { name: "Sign in to ORBIT" })).toBeVisible();
      await page.getByRole("button", { name: /Continue as\s*dev-alice/ }).click();
      await expect(page).toHaveURL(/\/$/);
      await expectDevIdentity(page, USERS.alice);
    });

    await test.step("dashboard", async () => {
      await expect(page.getByRole("heading", { name: "Research overview", level: 1 })).toBeVisible();
      await expect(page.getByText("Tasks completed").first()).toBeVisible();
      await expect(page.getByRole("radiogroup", { name: "Time window" })).toBeVisible();
    });

    await test.step("new research: choose a mode and submit the objective", async () => {
      await page.getByRole("main").getByRole("link", { name: "New research" }).click();
      await expect(page.getByRole("heading", { name: "What should ORBIT investigate?" })).toBeVisible();
      await page.getByLabel("Research objective").fill(objective);
      const standard = page.getByRole("radio", { name: /^Standard:/ });
      await standard.click();
      await expect(standard).toHaveAttribute("aria-checked", "true");
      // Pause the worker so the live stream can be observed from the very first event.
      signalWorker("SIGSTOP");
      await page.getByRole("button", { name: /Start research/ }).click();
      await page.waitForURL(/\/research\/[0-9a-f-]{36}$/);
      taskId = /\/research\/([0-9a-f-]{36})$/.exec(page.url())?.[1] ?? "";
      expect(taskId).not.toBe("");
    });

    await test.step("live timeline streams the run", async () => {
      await expect(headerStatus(page, "Queued")).toBeVisible();
      await expect(page.getByText("Live", { exact: true })).toBeVisible();
      const timeline = page.getByRole("log", { name: "Latest research events" });
      await expect(timeline.getByText("Task created")).toBeVisible();
      await expect(timeline.getByText("Research started")).toHaveCount(0);
      signalWorker("SIGCONT");
      // Events arrive over SSE while the page stays open (no reload).
      await expect(timeline.getByText("Research completed")).toBeVisible({ timeout: 120_000 });
      await expect(headerStatus(page, "Completed")).toBeVisible();
      await expect(page.getByText("Timeline complete")).toBeVisible();
      await page.getByRole("link", { name: "Timeline", exact: true }).click();
      const full = page.getByRole("log", { name: "Research timeline" });
      await expect(full.getByText("Research started")).toBeVisible();
      await expect(full.getByText("Report generated")).toBeVisible();
      await expect(page.getByText(/\d+ persisted events · stream complete/)).toBeVisible();
    });

    const task = await apiTask(request, taskId, USERS.alice);
    expect(task.status).toBe("completed");
    expect(task.generation_mode).toBe("deterministic");
    expect(task.counts.evidence).toBeGreaterThan(0);
    const main = page.getByRole("main");

    await test.step("workspace header matches the persisted task", async () => {
      await expect(page.getByText("Deterministic demo — not real research.").first()).toBeVisible();
      for (const [label, value] of [
        ["Sources", task.counts.sources],
        ["Evidence", task.counts.evidence],
        ["Claims", task.counts.claims],
        ["Verified", task.counts.verified_claims],
        ["Conflicts", task.counts.conflicts],
      ] as const) {
        await expect(main.getByText(label, { exact: true }).first().locator("xpath=preceding-sibling::p[1]")).toHaveText(String(value));
      }
    });

    await test.step("plan", async () => {
      await page.getByRole("link", { name: "Plan", exact: true }).click();
      await expect(page.getByRole("region", { name: "Sub-questions" }).getByRole("listitem").first()).toBeVisible();
      const rows = main.getByRole("row").filter({ hasText: /Completed/ });
      await expect(rows.first()).toBeVisible();
    });

    await test.step("sources and evidence: filter, then open one item", async () => {
      await page.getByRole("link", { name: /^Evidence \d+$/ }).click();
      await expect(page.getByRole("heading", { name: "Evidence Explorer" })).toBeVisible();
      await expect(page.getByText(`${task.counts.evidence} normalized evidence items from ${task.counts.sources} sources`)).toBeVisible();
      const items = main.getByRole("listitem").getByRole("button");
      await expect(items).toHaveCount(task.counts.evidence);
      await page.getByLabel("Source kind").selectOption({ label: "Academic paper" });
      const academic = await items.count();
      expect(academic).toBeGreaterThan(0);
      expect(academic).toBeLessThan(task.counts.evidence);
      await page.getByLabel("Source kind").selectOption({ label: "All source kinds" });

      const first = items.first();
      await first.click();
      const drawer = page.getByRole("dialog", { name: "Evidence" });
      await expect(drawer).toBeVisible();
      await expect(page).toHaveURL(/[?&]evidence=[0-9a-f-]{36}/);
      await expect(drawer.getByRole("heading", { name: "Evidence", exact: true, level: 3 })).toBeVisible();
      await expect(drawer.getByRole("link", { name: /example\.(org|com)/ })).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(drawer).toBeHidden();
      await expect(first).toBeFocused(); // focus returns to the item that opened the drawer
    });

    await test.step("claims and verification", async () => {
      await page.getByRole("link", { name: /^Claims \d+$/ }).click();
      await expect(page.getByRole("heading", { name: "Claims & verification" })).toBeVisible();
      const claimLinks = main.getByRole("link", { name: /Verified|Partially supported|Contradicted|Unverified|Insufficient/ });
      await expect(claimLinks).toHaveCount(task.counts.claims);
      await page.getByLabel("Filter by verification status").selectOption({ label: "Verified" });
      await expect(claimLinks).toHaveCount(task.counts.verified_claims);
      await page.getByLabel("Filter by verification status").selectOption({ index: 0 });
    });

    await test.step("conflicts", async () => {
      await page.getByRole("link", { name: /^Conflicts \d+$/ }).click();
      await expect(page.getByRole("heading", { name: "Conflict intelligence" })).toBeVisible();
      await expect(page.getByRole("heading", { name: "Detected conflicts" })).toBeVisible();
      if (task.counts.conflicts > 0) {
        await expect(main.getByRole("link", { name: /^claim [0-9a-f]{8}$/ }).first()).toBeVisible();
      } else {
        await expect(page.getByText("No conflicts detected")).toBeVisible();
      }
    });

    await test.step("research intelligence", async () => {
      await page.getByRole("link", { name: "Intelligence", exact: true }).click();
      for (const heading of [
        "Research coverage",
        "Confidence decomposition",
        "Source quality",
        "Source diversity",
        "Conflict intelligence",
        "Gap prioritization",
        "Stopping intelligence",
      ]) {
        await expect(page.getByRole("heading", { name: heading })).toBeVisible();
      }
    });

    await test.step("provenance explorer: report section → claim → evidence, then the claim detail", async () => {
      await page.getByRole("link", { name: "Provenance", exact: true }).click();
      await expect(page.getByRole("heading", { name: "Provenance Explorer" })).toBeVisible();
      await page.getByRole("region", { name: "Report sections" }).getByRole("button", { name: /^Executive Summary Report section/ }).click();
      const linked = page.getByRole("region", { name: "Linked to report section" });
      await expect(linked).toBeVisible();
      await provenanceNode(linked, "Claim").first().click();
      const trail = page.getByRole("navigation", { name: "Provenance trail" });
      await expect(trail.getByRole("button", { name: "Claim" })).toBeVisible();
      const fromClaim = page.getByRole("region", { name: "Linked to claim" });
      await provenanceNode(fromClaim, "Evidence").first().click();
      await expect(page.getByRole("button", { name: "Open evidence" })).toBeVisible();
      await trail.getByRole("button", { name: "Claim" }).click();
      await page.getByRole("link", { name: "Claim detail" }).click();
      await expect(page).toHaveURL(new RegExp(`/research/${taskId}/claims/[0-9a-f-]{36}$`));
    });

    await test.step("claim detail", async () => {
      await expect(page.getByRole("link", { name: "All claims" })).toBeVisible();
      await expect(page.getByRole("heading", { name: "Linked evidence" })).toBeVisible();
      await expect(page.getByRole("heading", { name: "Verification history" })).toBeVisible();
      await expect(main.getByText("Deterministic check").first()).toBeVisible();
    });

    const report = reportSchema.parse(await apiGet(request, `/api/research/${taskId}/report`, USERS.alice));
    expect(report.citation_validated).toBe(true);
    expect(report.citations.length).toBeGreaterThan(0);

    await test.step("final report", async () => {
      await page.getByRole("link", { name: "Report", exact: true }).click();
      await expect(page).toHaveURL(new RegExp(`/research/${taskId}/report$`));
      await expect(page.getByText(`Research report · v${report.version}`)).toBeVisible();
      await expect(page.getByRole("heading", { name: report.title, level: 2 })).toBeVisible();
      const article = main.getByRole("article");
      for (const section of report.sections) {
        await expect(article.getByRole("region", { name: section.heading, exact: true })).toBeVisible();
      }
    });

    await test.step("citation navigation opens the evidence / source drawer", async () => {
      const citation = report.citations[0];
      if (!citation) throw new Error("report has no citations");
      const label = String(citation.label);
      const button = main.getByRole("button", { name: `Citation ${label}: open evidence` }).first();
      await button.click();
      const drawer = page.getByRole("dialog", { name: `Citation ${label}` });
      await expect(drawer).toBeVisible();
      await expect(page).toHaveURL(new RegExp(`citation=${label}`));
      await expect(page).toHaveURL(new RegExp(`evidence=${citation.evidence_id}`));
      await expect(drawer.getByText("Citation valid")).toBeVisible();
      if (citation.source) await expect(drawer.getByRole("heading", { name: citation.source.title })).toBeVisible();
      await expect(drawer.getByRole("link", { name: "Trace in provenance" })).toBeVisible();
      await drawer.getByRole("button", { name: "Close panel" }).click();
      await expect(drawer).toBeHidden();
    });

    await test.step("export Markdown: the download is the persisted report", async () => {
      const downloading = page.waitForEvent("download");
      await main.getByRole("group", { name: "Export report" }).getByRole("button", { name: "Markdown" }).click();
      const download = await downloading;
      expect(download.suggestedFilename()).toBe(`orbit-report-${taskId}.md`);
      const expected = `# ${report.title}\n\n` + report.sections.map((s) => `## ${s.heading}\n\n${s.markdown}`).join("\n\n");
      expect(await downloadText(download)).toBe(expected);
    });

    await test.step("export JSON: the download is the persisted report for this task", async () => {
      const downloading = page.waitForEvent("download");
      await main.getByRole("group", { name: "Export report" }).getByRole("button", { name: "JSON" }).click();
      const download = await downloading;
      expect(download.suggestedFilename()).toBe(`orbit-report-${taskId}.json`);
      const exported = z
        .object({
          schema_version: z.string(),
          generation_mode: z.string(),
          task: z.object({ id: z.string(), objective: z.string() }),
          report: z.unknown(),
          citations: z.array(z.unknown()),
          evidence: z.array(z.unknown()),
        })
        .parse(JSON.parse(await downloadText(download)));
      expect(exported.schema_version).toBe("orbit-export-v1");
      expect(exported.generation_mode).toBe("deterministic");
      expect(exported.task.id).toBe(taskId);
      expect(exported.task.objective).toBe(objective);
      expect(exported.report).toEqual(await apiGet(request, `/api/research/${taskId}/report`, USERS.alice));
      expect(exported.citations).toHaveLength(report.citations.length);
      expect(exported.evidence).toHaveLength(task.counts.evidence);
    });

    await test.step("history: search and reopen", async () => {
      await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "History" }).click();
      await expect(page.getByRole("heading", { name: "Research history", level: 1 })).toBeVisible();
      await page.getByLabel("Search objectives").fill(marker);
      await expect(page).toHaveURL(new RegExp(`q=${marker}`));
      const result = main.getByRole("link", { name: new RegExp(marker) });
      await expect(result).toHaveCount(1);
      await page.getByLabel("Mode", { exact: true }).selectOption("standard");
      await expect(result).toHaveCount(1);
      await page.getByLabel("Mode", { exact: true }).selectOption("quick");
      await expect(result).toHaveCount(0);
      await page.getByLabel("Mode", { exact: true }).selectOption("standard");
      await result.click();
      await expect(page).toHaveURL(new RegExp(`/research/${taskId}$`));
      await expect(headerStatus(page, "Completed")).toBeVisible();
    });

    await test.step("browser refresh and reopen keep the identity and the task", async () => {
      await page.reload();
      await expectDevIdentity(page, USERS.alice);
      await expect(headerStatus(page, "Completed")).toBeVisible();
      await expect(page.getByText(objective).first()).toBeVisible();
      // A linkable citation drawer opens straight from the URL.
      const citation = report.citations[0];
      if (!citation) throw new Error("report has no citations");
      await page.goto(`/research/${taskId}/report?evidence=${citation.evidence_id}&citation=${String(citation.label)}`);
      await expect(page.getByRole("dialog", { name: `Citation ${String(citation.label)}` })).toBeVisible();
      await page.keyboard.press("Escape");
    });

    await test.step("analytics", async () => {
      await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Analytics" }).click();
      await expect(page.getByRole("heading", { name: "Analytics", level: 1 })).toBeVisible();
      await expect(page.getByRole("heading", { name: "Daily activity" })).toBeVisible();
      await expect(page.getByRole("heading", { name: "Tasks by mode" })).toBeVisible();
    });

    await test.step("settings", async () => {
      await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Settings" }).click();
      await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
      await expect(page.getByRole("heading", { name: "Profile & workspace" })).toBeVisible();
      await expect(page.getByRole("button", { name: USERS.alice })).toHaveAttribute("aria-pressed", "true");
      await expect(page.getByRole("heading", { name: "System health" })).toBeVisible();
      await expect(main.getByText("Ready", { exact: true })).toBeVisible();
    });

    await test.step("sign out", async () => {
      await page.getByRole("button", { name: "Account menu" }).click();
      await page.getByRole("menuitem", { name: "Sign out" }).click();
      await expect(page.getByRole("heading", { name: "Sign in to ORBIT" })).toBeVisible();
      await expect(page.getByText("· dev-alice")).toHaveCount(0);
      // Signed out survives a reload, and protected routes redirect to sign-in.
      const apiCalls: string[] = [];
      page.on("request", (r) => {
        if (r.url().startsWith(process.env.E2E_API_URL ?? "-") && !r.url().includes("/api/health") && !r.url().includes("/api/ready")) {
          apiCalls.push(r.url());
        }
      });
      await page.goto(`/research/${taskId}/report`);
      await expect(page).toHaveURL(/\/sign-in\?redirect_url=/);
      await expect(page.getByRole("heading", { name: "Sign in to ORBIT" })).toBeVisible();
      expect(apiCalls).toEqual([]);
    });

    expect(pageErrors).toEqual([]);
  });
});
