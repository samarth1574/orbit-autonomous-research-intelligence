import { Navigate, Outlet, useLocation } from "react-router";

import { FullScreenLoader } from "@/components/states/states";
import { useAuth } from "@/lib/auth/context";

/** Protected routes: loading → spinner, signed out → sign-in (Clerk mode only; dev mode is always signed in). */
export function RequireAuth() {
  const auth = useAuth();
  const location = useLocation();
  if (auth.status === "loading") return <FullScreenLoader label="Checking your session" />;
  if (auth.status === "signed-out") {
    const redirect = `${location.pathname}${location.search}`;
    return <Navigate to={`/sign-in?redirect_url=${encodeURIComponent(redirect)}`} replace />;
  }
  return <Outlet />;
}
