import { TriangleExclamationPoint } from "lucide-react";

import { LogoMark } from "@/components/brand/Logo";
import type { ConfigProblem } from "@/config/env";

/** Shown instead of the app when the auth/API configuration is missing or invalid. */
export function ConfigErrorScreen({ problems }: { problems: readonly ConfigProblem[] }) {
  return (
    <main className="bg-grid flex min-h-dvh items-center justify-center bg-background px-4 py-10">
      <div className="w-full max-w-xl rounded-xl border border-border bg-surface p-6 shadow-pop sm:p-8">
        <div className="flex items-center gap-3">
          <LogoMark />
          <div>
            <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">ORBIT</p>
            <h1 className="text-lg font-semibold tracking-tight">Configuration error</h1>
          </div>
        </div>
        <div role="alert" className="mt-6 rounded-lg border border-danger/25 bg-danger/5 p-4">
          <p className="flex items-center gap-2 text-sm font-semibold text-danger-ink">
            <TriangleExclamationPoint aria-hidden="true" className="size-4" />
            The app cannot start with the current environment.
          </p>
          <ul className="mt-3 space-y-2 text-[13px] leading-5">
            {problems.map((problem) => (
              <li key={`${problem.variable}-${problem.message}`}>
                <code className="rounded bg-surface-2 px-1.5 py-0.5 font-mono text-[12px]">{problem.variable}</code>{" "}
                <span className="text-foreground/85">{problem.message}</span>
              </li>
            ))}
          </ul>
        </div>
        <div className="mt-6 space-y-2 text-[13px] leading-6 text-muted-foreground">
          <p>
            Copy <code className="font-mono text-[12px]">frontend/.env.example</code> to{" "}
            <code className="font-mono text-[12px]">frontend/.env.local</code> and choose one auth mode:
          </p>
          <ul className="list-disc space-y-1 pl-5">
            <li>
              <code className="font-mono text-[12px]">VITE_AUTH_MODE=clerk</code> with{" "}
              <code className="font-mono text-[12px]">VITE_CLERK_PUBLISHABLE_KEY=pk_…</code>
            </li>
            <li>
              <code className="font-mono text-[12px]">VITE_AUTH_MODE=dev</code> for the explicit development identity (the API must run
              with <code className="font-mono text-[12px]">DEV_AUTH_ENABLED=true</code>).
            </li>
          </ul>
          <p>ORBIT never falls back to the development identity automatically. Restart the dev server after editing env files.</p>
        </div>
      </div>
    </main>
  );
}
