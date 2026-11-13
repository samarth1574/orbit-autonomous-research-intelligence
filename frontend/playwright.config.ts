import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end specs run against a live ORBIT stack (API + worker + web app)
 * in development auth mode with the deterministic provider. The repository's
 * `scripts/e2e-stack.sh` starts one and prints the variables the specs read
 * (E2E_BASE_URL, E2E_API_URL, E2E_WORKER_PID_FILE):
 *
 *   ../scripts/e2e-stack.sh run               # start, run this suite, stop
 *
 * Without E2E_BASE_URL / E2E_API_URL every spec is skipped (reported as skipped).
 * Browsers are not bundled: install Chromium once with `pnpm exec playwright install chromium`.
 * `e2e/docs-screenshots.ts` is not part of this suite (see playwright.screenshots.config.ts).
 */
const baseURL = process.env.E2E_BASE_URL;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  timeout: 6 * 60_000,
  expect: { timeout: 15_000 },
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    ...(baseURL ? { baseURL } : {}),
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    acceptDownloads: true,
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
