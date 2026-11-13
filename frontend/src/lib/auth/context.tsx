import { createContext, use } from "react";

import type { AuthMode } from "@/config/env";

export type AuthStatus = "loading" | "signed-in" | "signed-out";

export interface AuthUser {
  id: string | null;
  displayName: string;
  email: string | null;
  imageUrl: string | null;
}

export interface DevIdentityControls {
  users: readonly string[];
  /** Null after a dev sign-out. */
  current: string | null;
  /** Selects (signs in as) a configured identity. */
  switchUser: (userId: string) => void;
}

export interface AuthContextValue {
  mode: AuthMode;
  status: AuthStatus;
  /** Changes whenever the effective identity changes; scopes the query cache. */
  identityKey: string | null;
  user: AuthUser | null;
  /** Headers for one API request. Never logged, never put in URLs or storage. */
  getAuthHeaders: () => Promise<Record<string, string>>;
  signOut: (() => Promise<void>) | null;
  openProfile: (() => void) | null;
  dev: DevIdentityControls | null;
}

export const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const value = use(AuthContext);
  if (!value) throw new Error("useAuth must be used inside an auth provider.");
  return value;
}
