import { FlaskConical } from "lucide-react";
import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, useSearchParams } from "react-router";

import { LogoMark } from "@/components/brand/Logo";
import { Spinner } from "@/components/states/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Avatar } from "@/components/ui/misc";
import { useAuth } from "@/lib/auth/context";
import { safeRedirectPath } from "@/lib/auth/redirect";

const ClerkSignIn = lazy(() => import("@/lib/auth/clerk").then((module) => ({ default: module.ClerkSignIn })));
const ClerkSignUp = lazy(() => import("@/lib/auth/clerk").then((module) => ({ default: module.ClerkSignUp })));

const PILLARS = [
  { title: "Plan → investigate → verify", body: "A bounded research graph with explicit budgets, never an open-ended agent loop." },
  { title: "Every statement is traceable", body: "Report section → citation → evidence → source → the step that collected it." },
  { title: "Honest about uncertainty", body: "Conflicts are classified, claims carry decomposed confidence, gaps are prioritized." },
];

function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <main className="grid min-h-dvh bg-background lg:grid-cols-[1.05fr_1fr]">
      <section className="bg-grid relative hidden flex-col justify-between overflow-hidden border-r border-border bg-surface-2 p-10 lg:flex">
        <div className="flex items-center gap-3">
          <LogoMark />
          <span className="text-[15px] font-semibold tracking-[0.14em]">ORBIT</span>
        </div>
        <div className="max-w-md space-y-8">
          <h1 className="text-3xl leading-tight font-semibold tracking-tight text-balance">
            Autonomous deep research you can audit.
          </h1>
          <ul className="space-y-5">
            {PILLARS.map((pillar) => (
              <li key={pillar.title} className="border-l-2 border-primary/50 pl-4">
                <p className="text-sm font-semibold">{pillar.title}</p>
                <p className="mt-1 text-[13px] leading-5 text-muted-foreground">{pillar.body}</p>
              </li>
            ))}
          </ul>
        </div>
        <p className="text-xs text-muted-foreground">Evidence-grounded reports with validated citations.</p>
      </section>
      <section className="flex items-center justify-center px-4 py-10">
        <Suspense fallback={<Spinner label="Loading sign-in" />}>{children}</Suspense>
      </section>
    </main>
  );
}

/** Dev mode: there are no accounts, so signing in means choosing one of the configured identities. */
function DevSignIn() {
  const auth = useAuth();
  if (!auth.dev) return null;
  const { users, switchUser } = auth.dev;
  return (
    <div className="w-full max-w-sm space-y-6">
      <div className="space-y-3">
        <LogoMark className="lg:hidden" />
        <Badge tone="warning">
          <FlaskConical aria-hidden="true" />
          <span>Development identity</span>
        </Badge>
        <h1 className="text-xl font-semibold tracking-tight">Sign in to ORBIT</h1>
        <p className="text-[13px] leading-5 text-muted-foreground">
          Development mode has no real accounts. Choose an identity: requests carry <code className="font-mono text-[12px]">X-Dev-User</code>,
          which the API honours only with <code className="font-mono text-[12px]">APP_ENV=development</code> or{" "}
          <code className="font-mono text-[12px]">test</code> and <code className="font-mono text-[12px]">DEV_AUTH_ENABLED=true</code>. Each
          identity has its own workspace.
        </p>
      </div>
      <ul className="space-y-2" aria-label="Development identities">
        {users.map((user) => (
          <li key={user}>
            <Button
              variant="secondary"
              className="h-auto w-full justify-start py-2.5"
              onClick={() => {
                switchUser(user);
              }}
            >
              <Avatar name={user} />
              <span className="flex flex-col items-start leading-tight">
                <span className="text-[11px] font-normal text-muted-foreground">Continue as</span>
                <span className="font-mono text-[13px]">{user}</span>
              </span>
            </Button>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function SignInPage() {
  const auth = useAuth();
  const [params] = useSearchParams();
  if (auth.mode === "dev") {
    if (auth.status === "signed-in") return <Navigate to={safeRedirectPath(params.get("redirect_url"))} replace />;
    return (
      <AuthLayout>
        <DevSignIn />
      </AuthLayout>
    );
  }
  if (auth.status === "signed-in") return <Navigate to="/" replace />;
  return (
    <AuthLayout>
      <ClerkSignIn />
    </AuthLayout>
  );
}

export function SignUpPage() {
  const auth = useAuth();
  if (auth.mode === "dev") return <Navigate to={auth.status === "signed-in" ? "/" : "/sign-in"} replace />;
  if (auth.status === "signed-in") return <Navigate to="/" replace />;
  return (
    <AuthLayout>
      <ClerkSignUp />
    </AuthLayout>
  );
}
