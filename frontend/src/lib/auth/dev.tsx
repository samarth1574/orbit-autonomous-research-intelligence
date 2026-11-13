import { useCallback, useMemo, useState, type ReactNode } from "react";

import { AuthContext, type AuthContextValue } from "./context";

export const DEV_USER_HEADER = "X-Dev-User";

/**
 * Explicit development identity (VITE_AUTH_MODE=dev). Every request sends
 * `X-Dev-User: <id>`; the backend honours it only when APP_ENV is development
 * or test AND DEV_AUTH_ENABLED=true. The selection lives in memory only.
 */
export function DevAuthProvider({ users, children }: { users: readonly string[]; children: ReactNode }) {
  const [current, setCurrent] = useState<string>(users[0] ?? "dev-alice");

  const getAuthHeaders = useCallback(() => Promise.resolve({ [DEV_USER_HEADER]: current }), [current]);

  const switchUser = useCallback(
    (userId: string) => {
      if (users.includes(userId)) setCurrent(userId);
    },
    [users],
  );

  const value = useMemo<AuthContextValue>(
    () => ({
      mode: "dev",
      status: "signed-in",
      identityKey: `dev:${current}`,
      user: { id: current, displayName: current, email: null, imageUrl: null },
      getAuthHeaders,
      signOut: null,
      openProfile: null,
      dev: { users, current, switchUser },
    }),
    [current, getAuthHeaders, switchUser, users],
  );

  return <AuthContext value={value}>{children}</AuthContext>;
}
