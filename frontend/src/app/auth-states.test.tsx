import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it } from "vitest";

import { readConfig } from "@/config/env";
import { AuthContext, type AuthContextValue } from "@/lib/auth/context";
import { ConfigErrorScreen } from "@/pages/ConfigErrorScreen";
import { createFakeApi, renderApp } from "@/test/render";

import { RequireAuth } from "./RequireAuth";

describe("Configuration error screen", () => {
  it("is shown for clerk mode without a publishable key (no dev fallback)", () => {
    const result = readConfig({ VITE_AUTH_MODE: "clerk", VITE_CLERK_PUBLISHABLE_KEY: "" });
    expect(result.ok).toBe(false);
    if (result.ok) return;
    render(<ConfigErrorScreen problems={result.problems} />);
    expect(screen.getByRole("heading", { name: "Configuration error" })).toBeInTheDocument();
    const alert = screen.getByRole("alert");
    expect(within(alert).getByText("VITE_CLERK_PUBLISHABLE_KEY")).toBeInTheDocument();
    expect(screen.getByText(/never falls back to the development identity/)).toBeInTheDocument();
    expect(screen.queryByText("Development identity")).not.toBeInTheDocument();
  });

  it("is shown when the auth mode is missing", () => {
    const result = readConfig({ VITE_API_BASE_URL: "http://localhost:8000" });
    expect(result.ok).toBe(false);
    if (result.ok) return;
    render(<ConfigErrorScreen problems={result.problems} />);
    expect(within(screen.getByRole("alert")).getByText("VITE_AUTH_MODE")).toBeInTheDocument();
  });
});

describe("Development identity", () => {
  it("shows a visible badge and sends X-Dev-User on every API call", async () => {
    const { api } = renderApp("/");
    expect((await screen.findAllByText("Development identity")).length).toBeGreaterThan(0);
    await waitFor(() => {
      expect(api.requests.length).toBeGreaterThan(0);
    });
    for (const request of api.requests) {
      expect(request.headers.get("X-Dev-User")).toBe("dev-alice");
      expect(request.headers.get("Authorization")).toBeNull();
      expect(request.url.search).not.toContain("dev-alice");
    }
  });

  it("switching identity discards the cache and re-requests as the new user", async () => {
    const user = userEvent.setup();
    const api = createFakeApi();
    renderApp("/history", api);
    await screen.findByRole("heading", { name: "Research history" });
    await user.click(screen.getByRole("button", { name: "Account menu" }));
    await user.click(await screen.findByRole("menuitemradio", { name: "dev-bob" }));
    await waitFor(() => {
      expect(api.requests.some((request) => request.headers.get("X-Dev-User") === "dev-bob")).toBe(true);
    });
    expect((await screen.findAllByText("· dev-bob")).length).toBeGreaterThan(0);
  });
});

function authValue(overrides: Partial<AuthContextValue>): AuthContextValue {
  return {
    mode: "clerk",
    status: "signed-in",
    identityKey: "clerk:user_1",
    user: null,
    getAuthHeaders: () => Promise.resolve({ Authorization: "Bearer t" }),
    signOut: null,
    openProfile: null,
    dev: null,
    ...overrides,
  };
}

function renderGuard(value: AuthContextValue) {
  const router = createMemoryRouter(
    [
      { path: "/sign-in", element: <p>Sign-in page</p> },
      { element: <RequireAuth />, children: [{ path: "/history", element: <p>Protected history</p> }] },
    ],
    { initialEntries: ["/history?status=running"] },
  );
  render(
    <AuthContext value={value}>
      <RouterProvider router={router} />
    </AuthContext>,
  );
  return router;
}

describe("Protected routes (Clerk mode)", () => {
  it("shows a loading state while the session loads", () => {
    renderGuard(authValue({ status: "loading", identityKey: null }));
    expect(screen.getByText("Checking your session")).toBeInTheDocument();
  });

  it("redirects signed-out users to sign-in, keeping only the path in the redirect", () => {
    const router = renderGuard(authValue({ status: "signed-out", identityKey: null }));
    expect(screen.getByText("Sign-in page")).toBeInTheDocument();
    expect(router.state.location.search).toBe(`?redirect_url=${encodeURIComponent("/history?status=running")}`);
  });

  it("renders protected content when signed in", () => {
    renderGuard(authValue({}));
    expect(screen.getByText("Protected history")).toBeInTheDocument();
  });
});
