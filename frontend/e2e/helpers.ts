import { expect, test, type Page } from "@playwright/test";

/** Every spec needs a live stack; without E2E_BASE_URL the suite is skipped, not failed. */
export function requireLiveStack(): void {
  test.skip(!process.env.E2E_BASE_URL, "Set E2E_BASE_URL to run end-to-end specs against a live ORBIT stack.");
}

export async function expectDevIdentity(page: Page): Promise<void> {
  await expect(page.getByText("Development identity").first()).toBeVisible();
}

/** Creates a Quick research task through the UI and returns its id. */
export async function createResearch(page: Page, objective: string): Promise<string> {
  await page.goto("/research/new");
  await page.getByLabel("Research objective").fill(objective);
  await page.getByRole("radio", { name: /Quick/ }).click();
  await page.getByRole("button", { name: /Start research/ }).click();
  await page.waitForURL(/\/research\/[0-9a-f-]{36}$/);
  const id = /\/research\/([0-9a-f-]{36})$/.exec(page.url())?.[1];
  if (!id) throw new Error(`Unexpected workspace URL: ${page.url()}`);
  return id;
}
