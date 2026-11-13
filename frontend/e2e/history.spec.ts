import { expect, test } from "@playwright/test";

import { createResearch, requireLiveStack } from "./helpers";

test.describe("History", () => {
  requireLiveStack();

  test("find a task by search and reopen it", async ({ page }) => {
    const marker = `histmark${Date.now()}`;
    const taskId = await createResearch(page, `Survey municipal heat-pump subsidy programmes in the EU (${marker}).`);

    await page.goto("/history");
    await page.getByLabel("Search objectives").fill(marker);
    await expect(page).toHaveURL(new RegExp(`q=${marker}`));
    // Scoped to the page body: the sidebar's "Recent" list links the same task.
    const result = page.getByRole("main").getByRole("link", { name: new RegExp(marker) });
    await expect(result).toHaveCount(1);

    await page.getByLabel("Mode", { exact: true }).selectOption("quick");
    await expect(result).toBeVisible();

    await result.click();
    await expect(page).toHaveURL(new RegExp(`/research/${taskId}$`));
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByText(marker).first()).toBeVisible();
  });
});
