/**
 * Clerk integration (VITE_AUTH_MODE=clerk). Loaded lazily so the dev build
 * never pulls Clerk in. The session token comes from Clerk's `getToken()` on
 * every request and is sent only as `Authorization: Bearer …`.
 */
import { ClerkProvider, SignIn, SignUp, useAuth as useClerkAuth, useClerk, useUser } from "@clerk/react";
import { useCallback, useMemo, type ReactNode } from "react";
import { useNavigate } from "react-router";

import { unauthenticatedError } from "@/lib/api/errors";

import { AuthContext, type AuthContextValue } from "./context";

const clerkAppearance = {
  variables: {
    colorPrimary: "#4f46e5",
    borderRadius: "0.625rem",
    fontFamily: "'Geist Variable', ui-sans-serif, system-ui, sans-serif",
  },
  elements: {
    card: { boxShadow: "none", border: "1px solid var(--border)" },
  },
};

function ClerkBridge({ children }: { children: ReactNode }) {
  const { isLoaded, isSignedIn, getToken, userId, signOut } = useClerkAuth();
  const { user } = useUser();
  const clerk = useClerk();

  const getAuthHeaders = useCallback(async () => {
    const token = await getToken();
    if (!token) throw unauthenticatedError();
    return { Authorization: `Bearer ${token}` };
  }, [getToken]);

  const value = useMemo<AuthContextValue>(() => {
    const status = !isLoaded ? "loading" : isSignedIn ? "signed-in" : "signed-out";
    return {
      mode: "clerk",
      status,
      identityKey: status === "signed-in" && userId ? `clerk:${userId}` : null,
      user:
        status === "signed-in" && user
          ? {
              id: user.id,
              displayName: user.fullName ?? user.username ?? user.primaryEmailAddress?.emailAddress ?? "Signed-in user",
              email: user.primaryEmailAddress?.emailAddress ?? null,
              imageUrl: user.imageUrl || null,
            }
          : null,
      getAuthHeaders,
      signOut: async () => {
        await signOut({ redirectUrl: "/sign-in" });
      },
      openProfile: () => {
        clerk.openUserProfile();
      },
      dev: null,
    };
  }, [clerk, getAuthHeaders, isLoaded, isSignedIn, signOut, user, userId]);

  return <AuthContext value={value}>{children}</AuthContext>;
}

export function ClerkAuthProvider({ publishableKey, children }: { publishableKey: string; children: ReactNode }) {
  const navigate = useNavigate();
  return (
    <ClerkProvider
      publishableKey={publishableKey}
      routerPush={(to) => navigate(to)}
      routerReplace={(to) => navigate(to, { replace: true })}
      signInUrl="/sign-in"
      signUpUrl="/sign-up"
      afterSignOutUrl="/sign-in"
      appearance={clerkAppearance}
    >
      <ClerkBridge>{children}</ClerkBridge>
    </ClerkProvider>
  );
}

export function ClerkSignIn() {
  return <SignIn routing="path" path="/sign-in" signUpUrl="/sign-up" fallbackRedirectUrl="/" />;
}

export function ClerkSignUp() {
  return <SignUp routing="path" path="/sign-up" signInUrl="/sign-in" fallbackRedirectUrl="/" />;
}
