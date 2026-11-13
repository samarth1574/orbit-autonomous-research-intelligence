/**
 * Runtime configuration, read once from Vite's public `VITE_*` variables.
 *
 * Rules (docs/security-model.md, brief Part 5):
 * - The auth mode must be stated explicitly. A missing or unknown mode, or
 *   `clerk` without a publishable key, is a configuration error. Development
 *   identity is never inferred from a missing Clerk key.
 * - Only public values are accepted; a Clerk *secret* key is rejected loudly.
 */

export type AuthMode = "clerk" | "dev";

interface BaseConfig {
  apiBaseUrl: string;
  maxUploadMb: number;
  maxUploadBytes: number;
}

export interface ClerkConfig extends BaseConfig {
  authMode: "clerk";
  clerkPublishableKey: string;
}

export interface DevConfig extends BaseConfig {
  authMode: "dev";
  devUsers: readonly string[];
}

export type AppConfig = ClerkConfig | DevConfig;

export interface ConfigProblem {
  variable: string;
  message: string;
}

export type ConfigResult = { ok: true; config: AppConfig } | { ok: false; problems: ConfigProblem[] };

export interface RawEnv {
  VITE_AUTH_MODE?: string | undefined;
  VITE_CLERK_PUBLISHABLE_KEY?: string | undefined;
  VITE_API_BASE_URL?: string | undefined;
  VITE_DEV_USERS?: string | undefined;
  VITE_MAX_UPLOAD_MB?: string | undefined;
}

export const DEFAULT_API_BASE_URL = "http://localhost:8000";
export const DEFAULT_DEV_USERS: readonly string[] = ["dev-alice", "dev-bob"];
export const DEFAULT_MAX_UPLOAD_MB = 25;
/** Same rule as the API (`backend/app/auth/dev.py`), so the UI never offers an identity the API rejects. */
const DEV_USER_PATTERN = /^[a-z0-9][a-z0-9._-]{2,63}$/;
const PUBLISHABLE_KEY_PATTERN = /^pk_(test|live)_[A-Za-z0-9+/=_-]+$/;

function parseApiBaseUrl(raw: string | undefined, problems: ConfigProblem[]): string {
  const value = raw?.trim() ? raw.trim() : DEFAULT_API_BASE_URL;
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    problems.push({ variable: "VITE_API_BASE_URL", message: "is not a valid absolute URL." });
    return DEFAULT_API_BASE_URL;
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    problems.push({ variable: "VITE_API_BASE_URL", message: "must use http or https." });
  }
  if (url.username || url.password) {
    problems.push({ variable: "VITE_API_BASE_URL", message: "must not contain credentials." });
  }
  if (url.search || url.hash) {
    problems.push({ variable: "VITE_API_BASE_URL", message: "must not contain a query string or fragment." });
  }
  return `${url.origin}${url.pathname}`.replace(/\/+$/, "");
}

function parseMaxUpload(raw: string | undefined, problems: ConfigProblem[]): number {
  if (!raw?.trim()) return DEFAULT_MAX_UPLOAD_MB;
  const value = Number(raw);
  if (!Number.isFinite(value) || value <= 0 || value > 1024) {
    problems.push({ variable: "VITE_MAX_UPLOAD_MB", message: "must be a positive number of megabytes (≤ 1024)." });
    return DEFAULT_MAX_UPLOAD_MB;
  }
  return value;
}

function parseDevUsers(raw: string | undefined, problems: ConfigProblem[]): readonly string[] {
  if (!raw?.trim()) return DEFAULT_DEV_USERS;
  const users = raw
    .split(",")
    .map((user) => user.trim())
    .filter(Boolean);
  const invalid = users.filter((user) => !DEV_USER_PATTERN.test(user));
  if (users.length === 0 || invalid.length > 0) {
    problems.push({
      variable: "VITE_DEV_USERS",
      message: "must be a comma-separated list of lowercase ids (letters, digits, '-' or '_', 2–64 chars).",
    });
    return DEFAULT_DEV_USERS;
  }
  return [...new Set(users)];
}

export function readConfig(env: RawEnv): ConfigResult {
  const problems: ConfigProblem[] = [];
  const apiBaseUrl = parseApiBaseUrl(env.VITE_API_BASE_URL, problems);
  const maxUploadMb = parseMaxUpload(env.VITE_MAX_UPLOAD_MB, problems);
  const base: BaseConfig = { apiBaseUrl, maxUploadMb, maxUploadBytes: Math.floor(maxUploadMb * 1024 * 1024) };
  const mode = env.VITE_AUTH_MODE?.trim();

  if (!mode) {
    problems.push({
      variable: "VITE_AUTH_MODE",
      message: 'is not set. Set it to "clerk" (with VITE_CLERK_PUBLISHABLE_KEY) or "dev" for the development identity.',
    });
    return { ok: false, problems };
  }

  if (mode === "clerk") {
    const key = env.VITE_CLERK_PUBLISHABLE_KEY?.trim() ?? "";
    if (key.startsWith("sk_")) {
      problems.push({
        variable: "VITE_CLERK_PUBLISHABLE_KEY",
        message: "contains a Clerk SECRET key. Remove it immediately and rotate it; only the publishable key (pk_…) belongs in the browser.",
      });
    } else if (!key) {
      problems.push({
        variable: "VITE_CLERK_PUBLISHABLE_KEY",
        message: "is required when VITE_AUTH_MODE=clerk. ORBIT does not fall back to the development identity.",
      });
    } else if (!PUBLISHABLE_KEY_PATTERN.test(key)) {
      problems.push({ variable: "VITE_CLERK_PUBLISHABLE_KEY", message: "does not look like a Clerk publishable key (pk_test_… or pk_live_…)." });
    }
    if (problems.length > 0) return { ok: false, problems };
    return { ok: true, config: { ...base, authMode: "clerk", clerkPublishableKey: key } };
  }

  if (mode === "dev") {
    const devUsers = parseDevUsers(env.VITE_DEV_USERS, problems);
    if (problems.length > 0) return { ok: false, problems };
    return { ok: true, config: { ...base, authMode: "dev", devUsers } };
  }

  problems.push({ variable: "VITE_AUTH_MODE", message: `has an unsupported value. Use "clerk" or "dev".` });
  return { ok: false, problems };
}
