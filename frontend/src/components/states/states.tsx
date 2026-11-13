import { CircleExclamationPoint, Info, LoaderCircle, RefreshCw, TriangleExclamationPoint, CircleCheck } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { CopyButton, Skeleton } from "@/components/ui/misc";
import { isApiError } from "@/lib/api/errors";
import { cn } from "@/lib/utils";

export function Spinner({ className, label }: { className?: string; label?: string }) {
  return (
    <span role="status" className="inline-flex items-center gap-2 text-sm text-muted-foreground">
      <LoaderCircle aria-hidden="true" className={cn("size-4 animate-spin motion-reduce:animate-none", className)} />
      <span className={label ? "" : "sr-only"}>{label ?? "Loading"}</span>
    </span>
  );
}

/** Skeleton block for a loading region; announces itself to assistive technology. */
export function LoadingState({ label = "Loading", rows = 3, className }: { label?: string; rows?: number; className?: string }) {
  return (
    <div role="status" aria-live="polite" aria-busy="true" className={cn("space-y-3", className)}>
      <span className="sr-only">{label}…</span>
      {Array.from({ length: rows }, (_, index) => (
        <Skeleton key={index} className={cn("h-4", index % 3 === 2 ? "w-2/3" : index % 3 === 1 ? "w-5/6" : "w-full")} />
      ))}
    </div>
  );
}

export function FullScreenLoader({ label }: { label: string }) {
  return (
    <div className="flex min-h-dvh items-center justify-center bg-background">
      <Spinner label={label} />
    </div>
  );
}

export function EmptyState({
  icon,
  title,
  description,
  action,
  className,
}: {
  icon?: ReactNode;
  title: string;
  description?: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col items-center justify-center px-6 py-10 text-center", className)}>
      {icon ? (
        <div className="mb-3 flex size-10 items-center justify-center rounded-full border border-border bg-surface-2 text-muted-foreground [&_svg]:size-5">
          {icon}
        </div>
      ) : null}
      <p className="text-sm font-semibold text-foreground">{title}</p>
      {description ? <div className="mt-1 max-w-md text-[13px] leading-5 text-muted-foreground">{description}</div> : null}
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}

/** Error panel that shows the API's safe message, code and request id (for log correlation). */
export function ErrorState({
  error,
  title = "Something went wrong",
  onRetry,
  className,
  compact = false,
}: {
  error: unknown;
  title?: string;
  onRetry?: () => void;
  className?: string;
  compact?: boolean;
}) {
  const message = isApiError(error)
    ? error.message
    : error instanceof Error
      ? "An unexpected error occurred in the app."
      : "An unexpected error occurred.";
  const requestId = isApiError(error) ? error.requestId : null;
  const code = isApiError(error) ? error.code : null;
  return (
    <div
      role="alert"
      className={cn(
        "rounded-lg border border-danger/25 bg-danger/5 text-left",
        compact ? "px-3 py-2.5" : "px-4 py-4",
        className,
      )}
    >
      <div className="flex items-start gap-3">
        <CircleExclamationPoint aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-danger-ink" />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold text-danger-ink">{title}</p>
          <p className="mt-0.5 text-[13px] leading-5 text-foreground/80">{message}</p>
          {code || requestId ? (
            <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] text-muted-foreground">
              {code ? <span>code: {code}</span> : null}
              {requestId ? (
                <span className="inline-flex items-center gap-1">
                  request: {requestId}
                  <CopyButton value={requestId} label="request ID" />
                </span>
              ) : null}
            </p>
          ) : null}
        </div>
        {onRetry ? (
          <Button size="sm" variant="secondary" onClick={onRetry}>
            <RefreshCw /> Retry
          </Button>
        ) : null}
      </div>
    </div>
  );
}

const NOTICE_STYLES = {
  info: { box: "border-info/25 bg-info/6", icon: Info, ink: "text-info-ink" },
  warning: { box: "border-warning/40 bg-warning/10", icon: TriangleExclamationPoint, ink: "text-warning-ink" },
  danger: { box: "border-danger/25 bg-danger/6", icon: CircleExclamationPoint, ink: "text-danger-ink" },
  success: { box: "border-success/25 bg-success/8", icon: CircleCheck, ink: "text-success-ink" },
} as const;

export function Notice({
  tone = "info",
  title,
  children,
  className,
  action,
}: {
  tone?: keyof typeof NOTICE_STYLES;
  title?: ReactNode;
  children?: ReactNode;
  className?: string;
  action?: ReactNode;
}) {
  const style = NOTICE_STYLES[tone];
  const Icon = style.icon;
  return (
    <div className={cn("flex items-start gap-3 rounded-lg border px-4 py-3", style.box, className)}>
      <Icon aria-hidden="true" className={cn("mt-0.5 size-4 shrink-0", style.ink)} />
      <div className="min-w-0 flex-1 text-[13px] leading-5">
        {title ? <p className={cn("font-semibold", style.ink)}>{title}</p> : null}
        {children ? <div className="text-foreground/80">{children}</div> : null}
      </div>
      {action ? <div className="shrink-0">{action}</div> : null}
    </div>
  );
}
