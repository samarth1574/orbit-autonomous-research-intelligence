import { render } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { vi } from "vitest";

import { RootProviders } from "@/app/providers";
import { buildRoutes } from "@/app/routes";
import type { DevConfig } from "@/config/env";
import { ThemeProvider } from "@/lib/theme";

import { FakeApi, jsonResponse } from "./fetch";
import { analytics, emptyPage } from "./fixtures";

export const TEST_CONFIG: DevConfig = {
  authMode: "dev",
  apiBaseUrl: "http://api.test",
  devUsers: ["dev-alice", "dev-bob"],
  maxUploadMb: 25,
  maxUploadBytes: 25 * 1024 * 1024,
};

/** A FakeApi with harmless defaults for the shell (sidebar list, dashboard analytics). */
export function createFakeApi(): FakeApi {
  const api = new FakeApi();
  api.on("GET", /^\/api\/research$/, () => jsonResponse(emptyPage));
  api.on("GET", /^\/api\/analytics\/overview$/, () => jsonResponse(analytics));
  api.on("GET", /^\/api\/documents$/, () => jsonResponse(emptyPage));
  return api;
}

/** Renders the real route tree and provider stack (dev auth) against a stubbed `fetch`. */
export function renderApp(path: string, api: FakeApi = createFakeApi(), config: DevConfig = TEST_CONFIG) {
  vi.stubGlobal("fetch", api.fetch);
  const router = createMemoryRouter(buildRoutes(<RootProviders config={config} />), { initialEntries: [path] });
  const view = render(
    <ThemeProvider>
      <RouterProvider router={router} />
    </ThemeProvider>,
  );
  return { ...view, router, api };
}
