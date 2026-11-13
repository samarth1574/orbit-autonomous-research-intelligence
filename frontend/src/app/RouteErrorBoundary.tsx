import { useRouteError } from "react-router";

import { ErrorState } from "@/components/states/states";

/** Last-resort boundary: shows a safe message (never a stack trace). */
export function RouteErrorBoundary() {
  const error = useRouteError();
  return (
    <main className="mx-auto max-w-xl px-4 py-16">
      <ErrorState
        error={error}
        title="This view crashed"
        onRetry={() => {
          window.location.reload();
        }}
      />
    </main>
  );
}
