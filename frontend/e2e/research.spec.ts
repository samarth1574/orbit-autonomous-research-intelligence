import { expect, test } from "@playwright/test";

import { createResearch, expectDevIdentity, requireLiveStack } from "./helpers";

test.describe("Research lifecycle", () => {
  requireLiveStack();

  test("create research → watch the live timeline → open the report → export", async ({ page }) => {
    await page.goto("/");
    await expectDevIdentity(page);

    const objective = `E2E ${Date.now()}: compare evidence on heat-pump adoption costs in the UK and Germany since 2020.`;
    const taskId = await createResearch(page, objective);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

    // The timeline is fed by the SSE stream (persisted events).
    const timeline = page.getByRole("log", { name: "Latest research events" });
    await expect(timeline.getByText("Research started")).toBeVisible({ timeout: 60_000 });

    // Quick mode runs to completion within its 3-minute runtime budget.
    await expect(page.getByText("Research completed").first()).toBeVisible({ timeout: 5 * 60_000 });
    await expect(page.getByText("Completed", { exact: true }).first()).toBeVisible();

    await page.getByRole("link", { name: "Report", exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/research/${taskId}/report$`));
    await expect(page.getByText(/Research report · v\d+/)).toBeVisible();

    const firstCitation = page.getByRole("button", { name: /^Citation \d+.*open evidence/ }).first();
    if (await firstCitation.isVisible()) {
      await firstCitation.click();
      await expect(page.getByRole("dialog", { name: /Citation \d+/ })).toBeVisible();
      await page.keyboard.press("Escape");
    }

    const markdown = page.waitForEvent("download");
    await page.getByRole("button", { name: "Markdown" }).click();
    expect((await markdown).suggestedFilename()).toMatch(/^orbit-report-.+\.md$/);

    const json = page.waitForEvent("download");
    await page.getByRole("button", { name: "JSON" }).click();
    expect((await json).suggestedFilename()).toMatch(/^orbit-report-.+\.json$/);
  });
});
