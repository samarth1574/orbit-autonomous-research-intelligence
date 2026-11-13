import { describe, expect, it } from "vitest";

import { readConfig } from "./env";

describe("readConfig", () => {
  it("rejects a missing auth mode instead of guessing", () => {
    const result = readConfig({});
    expect(result.ok).toBe(false);
    expect(!result.ok && result.problems[0]?.variable).toBe("VITE_AUTH_MODE");
  });

  it("never infers dev mode from a missing Clerk key", () => {
    const result = readConfig({ VITE_AUTH_MODE: "clerk" });
    expect(result.ok).toBe(false);
    expect(!result.ok && result.problems.map((problem) => problem.variable)).toEqual(["VITE_CLERK_PUBLISHABLE_KEY"]);
  });

  it("rejects unknown modes and secret keys", () => {
    expect(readConfig({ VITE_AUTH_MODE: "none" }).ok).toBe(false);
    const secret = readConfig({ VITE_AUTH_MODE: "clerk", VITE_CLERK_PUBLISHABLE_KEY: "sk_test_abc" });
    expect(!secret.ok && secret.problems[0]?.message).toContain("SECRET");
  });

  it("accepts explicit clerk and dev configurations", () => {
    const clerk = readConfig({ VITE_AUTH_MODE: "clerk", VITE_CLERK_PUBLISHABLE_KEY: "pk_test_ZXhhbXBsZS5jbGVyay5hY2NvdW50cy5kZXYk" });
    expect(clerk.ok && clerk.config.authMode).toBe("clerk");
    const dev = readConfig({ VITE_AUTH_MODE: "dev", VITE_API_BASE_URL: "http://localhost:8000/", VITE_DEV_USERS: "dev-alice, dev-carol" });
    expect(dev.ok && dev.config).toMatchObject({ authMode: "dev", apiBaseUrl: "http://localhost:8000", devUsers: ["dev-alice", "dev-carol"] });
  });

  it("only offers dev identities the API accepts", () => {
    // Same pattern as backend/app/auth/dev.py: 3–64 chars, [a-z0-9] then [a-z0-9._-].
    const ok = readConfig({ VITE_AUTH_MODE: "dev", VITE_DEV_USERS: "dev.alice, ab3" });
    expect(ok.ok && ok.config.authMode === "dev" && ok.config.devUsers).toEqual(["dev.alice", "ab3"]);
    expect(readConfig({ VITE_AUTH_MODE: "dev", VITE_DEV_USERS: "ab" }).ok).toBe(false);
  });

  it("rejects API URLs with credentials", () => {
    const result = readConfig({ VITE_AUTH_MODE: "dev", VITE_API_BASE_URL: "https://user:password@api.example.com" });
    expect(result.ok).toBe(false);
  });
});
