import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end specs run against a live ORBIT stack (API + worker + web app)
 * in development auth mode: VITE_AUTH_MODE=dev on the web app and
 * APP_ENV=development + DEV_AUTH_ENABLED=true on the API.
 *
 *   E2E_BASE_URL=http://localhost:5173 pnpm e2e
 *
 * Browsers are not bundled: install Chromium once with `pnpm exec playwright install chromium`.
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
