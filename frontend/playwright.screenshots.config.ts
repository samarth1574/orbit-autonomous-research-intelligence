import { defineConfig, devices } from "@playwright/test";

/**
 * Regenerates docs/screenshots/*.png from a live E2E stack (see e2e/docs-screenshots.ts):
 *
 *   E2E_BASE_URL=… E2E_API_URL=… pnpm screenshots
 */
const baseURL = process.env.E2E_BASE_URL;

export default defineConfig({
  testDir: "./e2e",
  testMatch: "docs-screenshots.ts",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 5 * 60_000,
  expect: { timeout: 15_000 },
  reporter: [["list"]],
  outputDir: "test-results/screenshots",
  use: { ...(baseURL ? { baseURL } : {}), trace: "off" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
