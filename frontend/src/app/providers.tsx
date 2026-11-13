import { QueryClientProvider, type QueryClient } from "@tanstack/react-query";
import { lazy, Suspense, useEffect, useState, type ReactNode } from "react";
import { Outlet } from "react-router";

import { FullScreenLoader } from "@/components/states/states";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { AppConfig } from "@/config/env";
import { ApiProvider } from "@/lib/api/context";
import { useAuth } from "@/lib/auth/context";
import { DevAuthProvider } from "@/lib/auth/dev";

import { createQueryClient } from "./query-client";

const ClerkAuthProvider = lazy(() => import("@/lib/auth/clerk").then((module) => ({ default: module.ClerkAuthProvider })));

/**
 * One QueryClient per identity. Mounted with `key={identityKey}`, so switching
 * the dev identity (or Clerk user) discards every cached response at once:
 * workspace data can never leak between identities.
 */
export function QueryScope({ children, client }: { children: ReactNode; client?: QueryClient }) {
  const [queryClient] = useState(() => client ?? createQueryClient());
  useEffect(
    () => () => {
      queryClient.cancelQueries().catch(() => undefined);
      queryClient.clear();
    },
    [queryClient],
  );
  return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
}

function ScopedProviders({ config, children }: { config: AppConfig; children: ReactNode }) {
  const auth = useAuth();
  return (
    <ApiProvider config={config}>
      <QueryScope key={auth.identityKey ?? "anonymous"}>
        <TooltipProvider delayDuration={250}>{children}</TooltipProvider>
      </QueryScope>
    </ApiProvider>
  );
}

/** Root route element: auth provider (needs the router for Clerk navigation) + API + cache. */
export function RootProviders({ config }: { config: AppConfig }) {
  const content = (
    <ScopedProviders config={config}>
      <Outlet />
    </ScopedProviders>
  );
  if (config.authMode === "clerk") {
    return (
      <Suspense fallback={<FullScreenLoader label="Loading sign-in" />}>
        <ClerkAuthProvider publishableKey={config.clerkPublishableKey}>{content}</ClerkAuthProvider>
      </Suspense>
    );
  }
  return <DevAuthProvider users={config.devUsers}>{content}</DevAuthProvider>;
}
