import { useCallback, useMemo, useState, type ReactNode } from "react";

import { unauthenticatedError } from "@/lib/api/errors";
import { readSessionValue, writeSessionValue } from "@/lib/storage";

import { AuthContext, type AuthContextValue } from "./context";

export const DEV_USER_HEADER = "X-Dev-User";
/** sessionStorage key (tab-scoped) for the selected development identity. */
export const DEV_IDENTITY_KEY = "dev-identity";
const SIGNED_OUT = "-";

/** A fresh tab starts as the first configured identity; a reload keeps the tab's choice (or its sign-out). */
function initialIdentity(users: readonly string[]): string | null {
  const stored = readSessionValue(DEV_IDENTITY_KEY);
  if (stored === SIGNED_OUT) return null;
  if (stored && users.includes(stored)) return stored;
  return users[0] ?? null;
}

/**
 * Explicit development identity (VITE_AUTH_MODE=dev). Every request sends
 * `X-Dev-User: <id>`; the backend honours it only when APP_ENV is development
 * or test AND DEV_AUTH_ENABLED=true. There are no real accounts: "signing in"
 * selects an identity and "signing out" clears it for this tab.
 */
export function DevAuthProvider({ users, children }: { users: readonly string[]; children: ReactNode }) {
  const [current, setCurrent] = useState<string | null>(() => initialIdentity(users));

  const select = useCallback(
    (userId: string | null) => {
      if (userId !== null && !users.includes(userId)) return;
      writeSessionValue(DEV_IDENTITY_KEY, userId ?? SIGNED_OUT);
      setCurrent(userId);
    },
    [users],
  );

  const getAuthHeaders = useCallback(
    () => (current ? Promise.resolve({ [DEV_USER_HEADER]: current }) : Promise.reject(unauthenticatedError())),
    [current],
  );

  // Protected routes then redirect to /sign-in?redirect_url=<current page>.
  const signOut = useCallback(() => {
    select(null);
    return Promise.resolve();
  }, [select]);

  const value = useMemo<AuthContextValue>(
    () => ({
      mode: "dev",
      status: current ? "signed-in" : "signed-out",
      identityKey: current ? `dev:${current}` : null,
      user: current ? { id: current, displayName: current, email: null, imageUrl: null } : null,
      getAuthHeaders,
      signOut,
      openProfile: null,
      dev: { users, current, switchUser: select },
    }),
    [current, getAuthHeaders, select, signOut, users],
  );

  return <AuthContext value={value}>{children}</AuthContext>;
}
