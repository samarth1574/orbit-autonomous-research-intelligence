import { useState } from "react";

import { Timeline } from "@/components/research/Timeline";
import { EmptyState } from "@/components/states/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { EVENT_CATEGORY_LABELS, eventMeta, type EventCategory } from "@/lib/api/events";
import { formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";

import { useWorkspace } from "./context";

export function TimelineTab() {
  const { events } = useWorkspace();
  const [category, setCategory] = useState<EventCategory | "all">("all");
  const [newestFirst, setNewestFirst] = useState(true);
  const counts = new Map<EventCategory, number>();
  for (const event of events.events) {
    const key = eventMeta(event.type).category;
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  const filtered = category === "all" ? events.events : events.events.filter((event) => eventMeta(event.type).category === category);
  const categories = [...counts.keys()];
  return (
    <Card>
      <CardHeader
        title="Research timeline"
        description={`${formatNumber(events.events.length)} persisted events${events.terminal ? " · stream complete" : ""}`}
        actions={
          <Button
            size="sm"
            variant="secondary"
            onClick={() => {
              setNewestFirst((value) => !value);
            }}
          >
            {newestFirst ? "Newest first" : "Oldest first"}
          </Button>
        }
      />
      <CardContent className="space-y-5">
        {categories.length > 0 ? (
          <div role="group" aria-label="Filter events by category" className="flex flex-wrap gap-1.5">
            {(["all", ...categories] as const).map((key) => (
              <button
                key={key}
                type="button"
                aria-pressed={category === key}
                onClick={() => {
                  setCategory(key);
                }}
                className={cn(
                  "rounded-full border px-2.5 py-1 text-xs font-medium transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                  category === key ? "border-primary/40 bg-primary/10 text-primary-ink" : "border-border text-muted-foreground hover:text-foreground",
                )}
              >
                {key === "all" ? "All" : EVENT_CATEGORY_LABELS[key]}
                <span className="ml-1.5 font-mono text-[10px] opacity-70">{key === "all" ? events.events.length : counts.get(key)}</span>
              </button>
            ))}
          </div>
        ) : null}
        {filtered.length === 0 ? (
          <EmptyState title="No events yet" description="The timeline fills as the worker records progress." />
        ) : (
          <Timeline events={filtered} newestFirst={newestFirst} />
        )}
      </CardContent>
    </Card>
  );
}
