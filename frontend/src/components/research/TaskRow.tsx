import { ChevronRight } from "lucide-react";
import { Link } from "react-router";

import type { TaskSummary } from "@/lib/api/schemas";
import { formatNumber, formatRelative } from "@/lib/format";
import { stopReasonInfo } from "@/lib/labels";

import { GenerationModeBadge, ModeBadge, TaskStatusBadge } from "./badges";

export function TaskRow({ task }: { task: TaskSummary }) {
  const title = task.title ?? task.objective;
  return (
    <Link
      to={`/research/${task.id}`}
      className="group flex items-start gap-4 px-5 py-4 transition-colors hover:bg-surface-2/70 focus-visible:bg-surface-2 focus-visible:outline-none"
    >
      <div className="min-w-0 flex-1 space-y-1.5">
        <p className="truncate text-sm font-medium text-foreground">{title}</p>
        {task.title ? <p className="line-clamp-1 text-[13px] text-muted-foreground">{task.objective}</p> : null}
        <div className="flex flex-wrap items-center gap-1.5">
          <TaskStatusBadge status={task.status} phase={task.phase} />
          <ModeBadge mode={task.mode} />
          <GenerationModeBadge mode={task.generation_mode} />
          {task.stop_reason && task.status !== "running" ? (
            <span className="text-xs text-muted-foreground">{stopReasonInfo(task.stop_reason).label}</span>
          ) : null}
        </div>
      </div>
      <div className="hidden shrink-0 text-right sm:block">
        <p className="text-xs text-muted-foreground">{formatRelative(task.created_at)}</p>
        <p className="mt-1 text-xs text-subtle-foreground tabular">
          {formatNumber(task.counts.sources)} sources · {formatNumber(task.counts.verified_claims)}/{formatNumber(task.counts.claims)} verified
        </p>
      </div>
      <ChevronRight aria-hidden="true" className="mt-1 size-4 shrink-0 text-subtle-foreground transition-transform group-hover:translate-x-0.5" />
    </Link>
  );
}
