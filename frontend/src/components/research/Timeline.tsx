import {
  BadgeCheck,
  Flag,
  ListTree,
  MessageSquareQuote,
  Puzzle,
  Quote,
  ScrollText,
  Search,
  Split,
  type LucideIcon,
} from "lucide-react";

import { toneText } from "@/components/ui/variants";
import { describeEvent, eventMeta, type EventCategory } from "@/lib/api/events";
import type { ResearchEvent } from "@/lib/api/schemas";
import { formatTime } from "@/lib/format";
import { cn } from "@/lib/utils";

const CATEGORY_ICONS: Record<EventCategory, LucideIcon> = {
  lifecycle: Flag,
  plan: ListTree,
  tools: Search,
  evidence: Quote,
  claims: MessageSquareQuote,
  gaps: Puzzle,
  conflicts: Split,
  verification: BadgeCheck,
  report: ScrollText,
};

export function TimelineItem({ event, isLatest = false }: { event: ResearchEvent; isLatest?: boolean }) {
  const meta = eventMeta(event.type);
  const Icon = CATEGORY_ICONS[meta.category];
  const summary = describeEvent(event);
  return (
    <li className="relative flex gap-3 pb-4 last:pb-0">
      <span aria-hidden="true" className="absolute top-7 bottom-0 left-[13px] w-px bg-border group-last:hidden" />
      <span
        className={cn(
          "relative z-[1] flex size-7 shrink-0 items-center justify-center rounded-full border border-border bg-surface",
          toneText[meta.tone],
          isLatest && "border-primary/40 ring-4 ring-primary/10",
        )}
      >
        <Icon aria-hidden="true" className="size-3.5" />
      </span>
      <div className="min-w-0 flex-1 pt-0.5">
        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
          <p className="text-[13px] font-medium text-foreground">{meta.label}</p>
          <time dateTime={event.created_at} className="font-mono text-[11px] text-subtle-foreground tabular">
            {formatTime(event.created_at)}
          </time>
          <span className="font-mono text-[11px] text-subtle-foreground">#{event.seq}</span>
        </div>
        {summary ? <p className="mt-0.5 text-[13px] leading-5 break-words text-muted-foreground">{summary}</p> : null}
      </div>
    </li>
  );
}

/**
 * Research timeline built only from persisted events delivered over SSE.
 * `role="log"` lets screen readers announce new entries politely.
 */
export function Timeline({
  events,
  newestFirst = true,
  limit,
  label = "Research timeline",
}: {
  events: readonly ResearchEvent[];
  newestFirst?: boolean;
  limit?: number;
  label?: string;
}) {
  const ordered = newestFirst ? [...events].reverse() : [...events];
  const visible = limit ? ordered.slice(0, limit) : ordered;
  const latestSeq = events.at(-1)?.seq;
  return (
    <ol role="log" aria-label={label} aria-live="polite" aria-relevant="additions" className="[&>li:last-child>span:first-child]:hidden">
      {visible.map((event) => (
        <TimelineItem key={event.seq} event={event} isLatest={event.seq === latestSeq} />
      ))}
    </ol>
  );
}
