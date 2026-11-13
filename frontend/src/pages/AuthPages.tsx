import { lazy, Suspense, type ReactNode } from "react";
import { Navigate } from "react-router";

import { LogoMark } from "@/components/brand/Logo";
import { Spinner } from "@/components/states/states";
import { useAuth } from "@/lib/auth/context";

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

export function SignInPage() {
  const auth = useAuth();
  if (auth.mode === "dev" || auth.status === "signed-in") return <Navigate to="/" replace />;
  return (
    <AuthLayout>
      <ClerkSignIn />
    </AuthLayout>
  );
}

export function SignUpPage() {
  const auth = useAuth();
  if (auth.mode === "dev" || auth.status === "signed-in") return <Navigate to="/" replace />;
  return (
    <AuthLayout>
      <ClerkSignUp />
    </AuthLayout>
  );
}
