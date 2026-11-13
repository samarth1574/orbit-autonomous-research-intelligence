import {
  Ban,
  BookOpen,
  CircleCheck,
  Clock,
  MessageSquareQuote,
  Quote,
  RefreshCw,
  Split,
  Wifi,
  WifiOff,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation, useParams, useSearchParams } from "react-router";

import { EvidenceDrawer } from "@/components/research/EvidenceDrawer";
import { GenerationModeBadge, ModeBadge, TaskStatusBadge } from "@/components/research/badges";
import { EmptyState, ErrorState, Notice } from "@/components/states/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogClose, DialogContent, DialogTrigger } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/misc";
import { isNotFoundError } from "@/lib/api/errors";
import { useCancelTask, useTask } from "@/lib/api/queries";
import type { TaskDetail } from "@/lib/api/schemas";
import type { StreamState } from "@/lib/api/stream";
import { useResearchStream, useEventLog } from "@/lib/api/useResearchStream";
import { durationBetween, formatDateTime, formatDuration, formatNumber } from "@/lib/format";
import { isActiveStatus, stopReasonInfo } from "@/lib/labels";
import { cn } from "@/lib/utils";
import { NotFoundPage } from "@/pages/NotFoundPage";

import type { WorkspaceContextValue } from "./context";

/** Remounts the whole workspace per task id: no state, stream or cache entry can carry over. */
export function WorkspaceRoute() {
  const { taskId } = useParams();
  if (!taskId) return <NotFoundPage />;
  return <Workspace key={taskId} taskId={taskId} />;
}

function StreamIndicator({ state, onRetry }: { state: StreamState; onRetry: () => void }) {
  switch (state.phase) {
    case "connecting":
      return (
        <Badge tone="neutral" dot="pulse">
          Connecting
        </Badge>
      );
    case "open":
      return (
        <Badge tone="accent" dot="pulse">
          <Wifi aria-hidden="true" /> Live
        </Badge>
      );
    case "reconnecting":
      return (
        <Badge tone="warning" dot="pulse">
          <RefreshCw aria-hidden="true" />
          Reconnecting{state.retryInMs !== null ? ` in ${Math.max(1, Math.round(state.retryInMs / 1000))}s` : ""}
        </Badge>
      );
    case "ended":
      return (
        <Badge tone="neutral">
          <CircleCheck aria-hidden="true" /> Timeline complete
        </Badge>
      );
    case "error":
      return (
        <span className="inline-flex items-center gap-2">
          <Badge tone="danger" title={state.error?.message}>
            <WifiOff aria-hidden="true" /> Live updates paused
          </Badge>
          <Button size="sm" variant="ghost" onClick={onRetry}>
            <RefreshCw /> Reconnect
          </Button>
        </span>
      );
  }
}

function CancelButton({ task }: { task: TaskDetail }) {
  const cancel = useCancelTask(task.id);
  const [open, setOpen] = useState(false);
  if (task.status !== "queued" && task.status !== "running") return null;
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="danger-outline" size="sm">
          <Ban /> Cancel
        </Button>
      </DialogTrigger>
      <DialogContent
        title="Cancel this research?"
        description="The worker stops at the next node boundary. Evidence and events collected so far are kept, but no report is generated. This cannot be undone."
      >
        {cancel.isError ? <ErrorState error={cancel.error} title="Could not cancel" compact className="mb-4" /> : null}
        <div className="flex justify-end gap-2">
          <DialogClose asChild>
            <Button variant="secondary">Keep running</Button>
          </DialogClose>
          <Button
            variant="danger"
            disabled={cancel.isPending}
            onClick={() => {
              cancel.mutate(undefined, {
                onSuccess: () => {
                  setOpen(false);
                },
              });
            }}
          >
            {cancel.isPending ? "Cancelling…" : "Cancel research"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function Count({ icon, label, value }: { icon: ReactNode; label: string; value: number }) {
  return (
    <div className="flex items-center gap-2.5 px-4 py-3 [&_svg]:size-4 [&_svg]:text-subtle-foreground">
      {icon}
      <div>
        <p className="text-lg leading-6 font-semibold tracking-tight tabular">{formatNumber(value)}</p>
        <p className="text-xs text-muted-foreground">{label}</p>
      </div>
    </div>
  );
}

function WorkspaceHeader({ task, stream }: { task: TaskDetail; stream: WorkspaceContextValue["stream"] }) {
  const [expanded, setExpanded] = useState(false);
  const elapsed = durationBetween(task.started_at, task.completed_at);
  const stop = task.stop_reason ? stopReasonInfo(task.stop_reason) : null;
  const longObjective = task.objective.length > 260;
  return (
    <Card className="overflow-hidden">
      <div className="space-y-4 px-5 pt-5 pb-4 sm:px-6">
        <nav aria-label="Breadcrumb" className="text-xs text-muted-foreground">
          <Link to="/history" className="hover:text-foreground">
            History
          </Link>
          <span aria-hidden="true" className="mx-1.5">
            /
          </span>
          <span className="font-mono">{task.id.slice(0, 8)}</span>
        </nav>
        <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div className="min-w-0 space-y-2">
            <h1 className="text-xl font-semibold tracking-tight text-balance sm:text-2xl">{task.title ?? "Research task"}</h1>
            <div>
              <p className={cn("max-w-3xl text-sm leading-6 text-muted-foreground", !expanded && longObjective && "line-clamp-2")}>
                <span className="sr-only">Objective: </span>
                {task.objective}
              </p>
              {longObjective ? (
                <button
                  type="button"
                  className="mt-1 text-xs font-medium text-primary-ink hover:underline"
                  aria-expanded={expanded}
                  onClick={() => {
                    setExpanded((value) => !value);
                  }}
                >
                  {expanded ? "Show less" : "Show full objective"}
                </button>
              ) : null}
            </div>
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <TaskStatusBadge status={task.status} phase={task.phase} />
              <ModeBadge mode={task.mode} />
              <GenerationModeBadge mode={task.generation_mode} showLive />
              <StreamIndicator state={stream.state} onRetry={stream.retry} />
            </div>
          </div>
          <div className="flex shrink-0 flex-wrap items-center gap-2">
            <CancelButton task={task} />
            {task.status === "completed" ? (
              <Button asChild size="sm">
                <Link to={`/research/${task.id}/report`}>Open report</Link>
              </Button>
            ) : null}
          </div>
        </div>
        <dl className="flex flex-wrap gap-x-6 gap-y-1 text-xs text-muted-foreground">
          <div className="flex gap-1.5">
            <dt>Created</dt>
            <dd className="text-foreground">{formatDateTime(task.created_at)}</dd>
          </div>
          {task.started_at ? (
            <div className="flex gap-1.5">
              <dt>Started</dt>
              <dd className="text-foreground">{formatDateTime(task.started_at)}</dd>
            </div>
          ) : null}
          {elapsed !== null ? (
            <div className="flex items-center gap-1.5">
              <Clock aria-hidden="true" className="size-3" />
              <dt className="sr-only">Duration</dt>
              <dd className="text-foreground">{formatDuration(elapsed)}</dd>
            </div>
          ) : null}
          {stop ? (
            <div className="flex gap-1.5">
              <dt>Stop reason</dt>
              <dd className="text-foreground" title={stop.description}>
                {stop.label}
              </dd>
            </div>
          ) : null}
        </dl>
      </div>
      {task.generation_mode === "deterministic" ? (
        <div className="border-t border-warning/30 bg-warning/8 px-5 py-2 text-xs text-warning-ink sm:px-6">
          Deterministic demo — not real research. Plans, evidence and claims come from the deterministic provider and fixture tools.
        </div>
      ) : null}
      {task.error ? (
        <div className="border-t border-border px-5 py-3 sm:px-6">
          <Notice tone="danger" title={`Failed: ${task.error.code}`}>
            {task.error.message}
          </Notice>
        </div>
      ) : null}
      <div className="grid grid-cols-2 divide-x divide-y divide-border border-t border-border sm:grid-cols-5 sm:divide-y-0">
        <Count icon={<BookOpen />} label="Sources" value={task.counts.sources} />
        <Count icon={<Quote />} label="Evidence" value={task.counts.evidence} />
        <Count icon={<MessageSquareQuote />} label="Claims" value={task.counts.claims} />
        <Count icon={<CircleCheck />} label="Verified" value={task.counts.verified_claims} />
        <div className="col-span-2 sm:col-span-1">
          <Count icon={<Split />} label="Conflicts" value={task.counts.conflicts} />
        </div>
      </div>
    </Card>
  );
}

const TABS: readonly { to: string; label: string; count?: (task: TaskDetail) => number }[] = [
  { to: "", label: "Overview" },
  { to: "timeline", label: "Timeline" },
  { to: "plan", label: "Plan" },
  { to: "evidence", label: "Evidence", count: (task) => task.counts.evidence },
  { to: "claims", label: "Claims", count: (task) => task.counts.claims },
  { to: "conflicts", label: "Conflicts", count: (task) => task.counts.conflicts },
  { to: "gaps", label: "Gaps", count: (task) => task.gaps.length },
  { to: "intelligence", label: "Intelligence" },
  { to: "provenance", label: "Provenance" },
  { to: "report", label: "Report" },
];

function WorkspaceTabs({ task }: { task: TaskDetail }) {
  const { pathname } = useLocation();
  const nav = useRef<HTMLElement>(null);
  useEffect(() => {
    // On narrow screens keep the active tab visible in the scrollable strip. Only the
    // strip scrolls: `scrollIntoView` would also scroll the page vertically whenever the
    // strip sits below the fold (e.g. on phones), hiding the task header on load.
    const strip = nav.current;
    const active = strip?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!strip || !active) return;
    const bounds = strip.getBoundingClientRect();
    const tab = active.getBoundingClientRect();
    const gutter = 16;
    if (tab.left < bounds.left) strip.scrollLeft += tab.left - bounds.left - gutter;
    else if (tab.right > bounds.right) strip.scrollLeft += tab.right - bounds.right + gutter;
  }, [pathname]);
  return (
    <nav ref={nav} aria-label="Research workspace" className="scrollbar-thin -mx-4 overflow-x-auto px-4 sm:mx-0 sm:px-0">
      <ul className="flex min-w-max gap-1 border-b border-border">
        {TABS.map((tab) => (
          <li key={tab.label}>
            <NavLink
              to={tab.to ? `/research/${task.id}/${tab.to}` : `/research/${task.id}`}
              end={tab.to === ""}
              className={({ isActive }) =>
                cn(
                  "relative -mb-px inline-flex h-10 items-center gap-1.5 border-b-2 px-3 text-[13px] font-medium transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                  isActive ? "border-primary text-foreground" : "border-transparent text-muted-foreground hover:text-foreground",
                )
              }
            >
              {tab.label}
              {tab.count ? (
                <span className="rounded-full bg-surface-3 px-1.5 py-px font-mono text-[10px] text-muted-foreground tabular">{tab.count(task)}</span>
              ) : null}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}

function Workspace({ taskId }: { taskId: string }) {
  const task = useTask(taskId);
  const events = useEventLog(taskId);
  const stream = useResearchStream(taskId, { enabled: task.isSuccess, knownSeq: task.data?.last_event_seq ?? 0 });
  const [params, setParams] = useSearchParams();
  const evidenceId = params.get("evidence");
  const citationLabel = params.get("citation");

  const openEvidence = useCallback(
    (id: string, label?: string) => {
      setParams((current) => {
        const next = new URLSearchParams(current);
        next.set("evidence", id);
        if (label) next.set("citation", label);
        else next.delete("citation");
        return next;
      });
    },
    [setParams],
  );
  const closeEvidence = useCallback(() => {
    setParams((current) => {
      const next = new URLSearchParams(current);
      next.delete("evidence");
      next.delete("citation");
      return next;
    });
  }, [setParams]);

  if (task.isPending) {
    return (
      <div className="space-y-4" role="status" aria-busy="true">
        <span className="sr-only">Loading research task…</span>
        <Skeleton className="h-48 w-full rounded-lg" />
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-64 w-full rounded-lg" />
      </div>
    );
  }
  if (task.isError) {
    if (isNotFoundError(task.error)) {
      return (
        <Card className="mx-auto max-w-lg">
          <EmptyState
            title="Research task not found"
            description="It does not exist, or it belongs to another workspace. ORBIT never confirms which."
            action={
              <Button asChild variant="secondary">
                <Link to="/history">Back to history</Link>
              </Button>
            }
          />
        </Card>
      );
    }
    return (
      <ErrorState
        error={task.error}
        title="Could not load this research task"
        onRetry={() => {
          void task.refetch();
        }}
      />
    );
  }

  const context: WorkspaceContextValue = { taskId, task: task.data, events, stream, openEvidence };
  return (
    <div className="space-y-5">
      <WorkspaceHeader task={task.data} stream={stream} />
      {isActiveStatus(task.data.status) && stream.state.phase === "error" ? (
        <Notice tone="warning" title="Live updates paused">
          {stream.state.error?.message ?? "The event stream is unavailable."} Data still refreshes every 15 seconds.
        </Notice>
      ) : null}
      <WorkspaceTabs task={task.data} />
      <Outlet context={context} />
      <EvidenceDrawer taskId={taskId} evidenceId={evidenceId} citationLabel={citationLabel} onClose={closeEvidence} />
    </div>
  );
}
