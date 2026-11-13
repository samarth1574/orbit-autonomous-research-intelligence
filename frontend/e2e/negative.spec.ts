import { expect, test } from "@playwright/test";
import { z } from "zod";

import { API_URL, apiCreateTask, expectDevIdentity, openAs, requireLiveStack, switchIdentity, USERS, waitForTerminal } from "./helpers";

const errorEnvelope = z.object({
  error: z.object({ code: z.string(), message: z.string(), request_id: z.string().nullable() }).strict(),
});
const UNKNOWN_TASK = "00000000-0000-4000-8000-000000000000";

function withoutRequestId(body: unknown) {
  const { error } = errorEnvelope.parse(body);
  return { code: error.code, message: error.message };
}

test.describe("Negative paths", () => {
  requireLiveStack();

  test("missing or invalid authentication is rejected with one constant 401", async ({ request }) => {
    const health = await request.get(`${API_URL}/api/health`);
    expect(health.status()).toBe(200); // liveness stays public

    const attempts: Record<string, string>[] = [
      {},
      { "X-Dev-User": "Not A Valid Id!" },
      { "X-Dev-User": "" },
      { Authorization: "Bearer not-a-real-token" },
      { Authorization: "Basic ZGV2LWFsaWNlOng=" },
    ];
    const bodies: unknown[] = [];
    for (const headers of attempts) {
      const response = await request.get(`${API_URL}/api/research`, { headers });
      expect(response.status(), JSON.stringify(Object.keys(headers))).toBe(401);
      bodies.push(withoutRequestId(await response.json()));
    }
    for (const body of bodies) expect(body).toEqual({ code: "unauthenticated", message: "Authentication is required." });

    // Private endpoints of an existing-looking id leak nothing without auth either.
    const report = await request.get(`${API_URL}/api/research/${UNKNOWN_TASK}/report`);
    expect(report.status()).toBe(401);
  });

  test("API unavailable: error states with request context, no crash, recovery on retry", async ({ page }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    await page.goto("/");
    await expectDevIdentity(page);

    await page.route(`${API_URL}/**`, (route) => route.abort("connectionrefused"));
    await page.reload();
    // The shell keeps working; data regions show error states instead of blank or fake data.
    await expect(page.getByRole("heading", { name: "Research overview", level: 1 })).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Primary" })).toBeVisible();
    await expect(page.getByRole("alert").first()).toBeVisible({ timeout: 30_000 });
    await expect(page.getByRole("alert").first()).toContainText(/reach|network|connect/i);

    await page.goto(`/research/${UNKNOWN_TASK}`);
    const failure = page.getByRole("alert").filter({ hasText: "Could not load this research task" });
    await expect(failure).toBeVisible({ timeout: 30_000 });

    await page.unroute(`${API_URL}/**`);
    await failure.getByRole("button", { name: "Retry" }).click();
    await expect(page.getByText("Research task not found")).toBeVisible();
    expect(pageErrors).toEqual([]);
  });

  test("unknown and malformed task ids show the not-found state", async ({ page }) => {
    await page.goto(`/research/${UNKNOWN_TASK}`);
    await expect(page.getByText("Research task not found")).toBeVisible();
    await expect(page.getByText("ORBIT never confirms which.")).toBeVisible();

    await page.goto("/research/not-a-task-id/report");
    await expect(page.getByText("Research task not found")).toBeVisible();
    await expect(page.getByText("Could not load this research task")).toHaveCount(0);

    await page.goto("/no-such-page");
    await expect(page.getByText("Page not found")).toBeVisible();
  });

  test("cross-workspace: dev-bob opening dev-alice's task sees not-found and none of her data", async ({ page, request }) => {
    const marker = `isolation${Date.now()}`;
    const objective = `Survey municipal heat-pump subsidy programmes in the EU (${marker}).`;
    const taskId = await apiCreateTask(request, USERS.alice, objective);
    expect(await waitForTerminal(request, taskId, USERS.alice)).toBe("completed");

    // Alice sees her task; switching identity on the same URL drops it immediately.
    await openAs(page, USERS.alice, `/research/${taskId}`);
    await expect(page.getByText(objective).first()).toBeVisible();
    await switchIdentity(page, USERS.bob);
    await expect(page.getByText("Research task not found")).toBeVisible();
    await expect(page.getByText(marker)).toHaveCount(0);

    // Bob opening her URLs directly (reload / address bar) — task, report, evidence, claims.
    for (const path of ["", "/report", "/evidence", "/claims", "/provenance"]) {
      await page.goto(`/research/${taskId}${path}`);
      await expectDevIdentity(page, USERS.bob);
      await expect(page.getByText("Research task not found")).toBeVisible();
      await expect(page.getByText(marker)).toHaveCount(0);
    }
    await page.goto(`/history?q=${marker}`);
    await expect(page.getByRole("heading", { name: "Research history", level: 1 })).toBeVisible();
    await expect(page.getByRole("main").getByRole("link", { name: new RegExp(marker) })).toHaveCount(0);
    await expect(page.locator("body")).not.toContainText(marker);

    // The API answers Bob exactly as for an id that does not exist.
    for (const suffix of ["", "/report", "/evidence", "/export/json", "/export/markdown"]) {
      const foreign = await request.get(`${API_URL}/api/research/${taskId}${suffix}`, { headers: { "X-Dev-User": USERS.bob } });
      const unknown = await request.get(`${API_URL}/api/research/${UNKNOWN_TASK}${suffix}`, { headers: { "X-Dev-User": USERS.bob } });
      expect(foreign.status(), suffix).toBe(404);
      expect(unknown.status(), suffix).toBe(404);
      expect(withoutRequestId(await foreign.json())).toEqual(withoutRequestId(await unknown.json()));
    }
  });
});
