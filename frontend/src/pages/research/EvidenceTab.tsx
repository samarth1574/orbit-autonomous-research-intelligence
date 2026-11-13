import { Quote, Search } from "lucide-react";
import { useDeferredValue, useState } from "react";

import { EmptyState, ErrorState, LoadingState } from "@/components/states/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input, NativeSelect } from "@/components/ui/form";
import { useEvidence } from "@/lib/api/queries";
import { formatDate, formatNumber, humanize } from "@/lib/format";
import { sourceKindInfo } from "@/lib/labels";

import { useWorkspace } from "./context";

export function EvidenceTab() {
  const { taskId, task, openEvidence } = useWorkspace();
  const evidence = useEvidence(taskId);
  const [search, setSearch] = useState("");
  const [type, setType] = useState("all");
  const [kind, setKind] = useState("all");
  const query = useDeferredValue(search.trim().toLowerCase());
  const items = evidence.data?.pages.flatMap((page) => page.items) ?? [];
  const types = [...new Set(items.map((item) => item.evidence_type))];
  const kinds = [...new Set(items.map((item) => item.source.kind))];
  const filtered = items.filter(
    (item) =>
      (type === "all" || item.evidence_type === type) &&
      (kind === "all" || item.source.kind === kind) &&
      (!query || item.content.toLowerCase().includes(query) || item.source.title.toLowerCase().includes(query)),
  );

  return (
    <Card>
      <CardHeader
        title="Evidence Explorer"
        description={`${formatNumber(task.counts.evidence)} normalized evidence items from ${formatNumber(task.counts.sources)} sources`}
        icon={<Quote />}
      />
      <CardContent className="space-y-4">
        <div className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_180px_180px]">
          <label className="relative">
            <span className="sr-only">Search loaded evidence</span>
            <Search aria-hidden="true" className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-subtle-foreground" />
            <Input
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
              }}
              placeholder="Search text or source"
              className="pl-9"
            />
          </label>
          <NativeSelect
            aria-label="Evidence type"
            value={type}
            onChange={(event) => {
              setType(event.target.value);
            }}
          >
            <option value="all">All types</option>
            {types.map((value) => (
              <option key={value} value={value}>
                {humanize(value)}
              </option>
            ))}
          </NativeSelect>
          <NativeSelect
            aria-label="Source kind"
            value={kind}
            onChange={(event) => {
              setKind(event.target.value);
            }}
          >
            <option value="all">All source kinds</option>
            {kinds.map((value) => (
              <option key={value} value={value}>
                {sourceKindInfo(value).label}
              </option>
            ))}
          </NativeSelect>
        </div>

        {evidence.isPending ? <LoadingState label="Loading evidence" rows={6} /> : null}
        {evidence.isError ? (
          <ErrorState
            error={evidence.error}
            title="Could not load evidence"
            onRetry={() => {
              void evidence.refetch();
            }}
          />
        ) : null}
        {evidence.isSuccess && items.length === 0 ? (
          <EmptyState icon={<Quote />} title="No evidence yet" description="Evidence is added after tool calls are normalized and deduplicated." />
        ) : null}
        {items.length > 0 && filtered.length === 0 ? <EmptyState title="No matches" description="Adjust the search or filters." /> : null}

        <ul className="grid grid-cols-1 gap-3 lg:grid-cols-2">
          {filtered.map((item) => {
            const sourceKind = sourceKindInfo(item.source.kind);
            return (
              <li key={item.id}>
                <button
                  type="button"
                  onClick={() => {
                    openEvidence(item.id);
                  }}
                  className="flex h-full w-full flex-col gap-3 rounded-lg border border-border bg-surface px-4 py-3.5 text-left transition-colors hover:border-border-strong hover:bg-surface-2/60 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                >
                  <span className="line-clamp-4 text-[13px] leading-5 text-foreground">{item.content}</span>
                  <span className="mt-auto flex flex-wrap items-center gap-1.5">
                    <Badge tone="accent">{humanize(item.evidence_type)}</Badge>
                    <Badge tone={sourceKind.tone}>{sourceKind.label}</Badge>
                    <span className="min-w-0 truncate text-xs text-muted-foreground">
                      {item.source.title}
                      {item.source.published_at ? ` · ${formatDate(item.source.published_at)}` : ""}
                    </span>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
        {evidence.hasNextPage ? (
          <div className="flex justify-center">
            <Button
              variant="secondary"
              disabled={evidence.isFetchingNextPage}
              onClick={() => {
                void evidence.fetchNextPage();
              }}
            >
              {evidence.isFetchingNextPage ? "Loading…" : "Load more evidence"}
            </Button>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
