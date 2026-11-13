import { Plus, RotateCcwClock, Search, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { PageHeader } from "@/components/layout/PageHeader";
import { TaskRow } from "@/components/research/TaskRow";
import { EmptyState, ErrorState, LoadingState } from "@/components/states/states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Label, NativeSelect } from "@/components/ui/form";
import type { HistoryFilters } from "@/lib/api/orbit";
import { useTaskHistory } from "@/lib/api/queries";
import { researchModeSchema, taskStatusSchema } from "@/lib/api/schemas";
import { formatNumber } from "@/lib/format";
import { taskStatusInfo } from "@/lib/labels";
import { MODES } from "@/lib/modes";
import { dateBoundary } from "@/lib/dates";
import { useDebouncedValue } from "@/lib/useDebouncedValue";

export function HistoryPage() {
  const [params, setParams] = useSearchParams();
  const [search, setSearch] = useState(params.get("q") ?? "");
  const debouncedSearch = useDebouncedValue(search.trim(), 300);

  const statusParam = taskStatusSchema.safeParse(params.get("status"));
  const modeParam = researchModeSchema.safeParse(params.get("mode"));
  const from = params.get("from");
  const to = params.get("to");

  const update = (key: string, value: string | null): void => {
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        if (value) next.set(key, value);
        else next.delete(key);
        return next;
      },
      { replace: true },
    );
  };

  useEffect(() => {
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        if (debouncedSearch) next.set("q", debouncedSearch);
        else next.delete("q");
        return next;
      },
      { replace: true },
    );
  }, [debouncedSearch, setParams]);

  const filters: HistoryFilters = {
    q: params.get("q") ?? undefined,
    status: statusParam.success ? statusParam.data : undefined,
    mode: modeParam.success ? modeParam.data : undefined,
    createdAfter: dateBoundary(from, false),
    createdBefore: dateBoundary(to, true),
    limit: 20,
  };
  const history = useTaskHistory(filters);
  const items = history.data?.pages.flatMap((page) => page.items) ?? [];
  const filtered = [filters.q, filters.status, filters.mode, filters.createdAfter, filters.createdBefore].some(Boolean);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="History"
        title="Research history"
        description="Every task in your workspace. Reopen one to inspect its plan, evidence, claims and report."
        actions={
          <Button asChild>
            <Link to="/research/new">
              <Plus /> New research
            </Link>
          </Button>
        }
      />

      <Card className="p-4">
        <form
          role="search"
          aria-label="Filter research history"
          className="grid gap-3 sm:grid-cols-2 sm:items-end xl:grid-cols-[minmax(0,1fr)_160px_150px_150px_150px_auto]"
          onSubmit={(event) => {
            event.preventDefault();
          }}
        >
          <div className="space-y-1.5 sm:col-span-2 xl:col-span-1">
            <Label htmlFor="history-search">Search objectives</Label>
            <div className="relative">
              <Search aria-hidden="true" className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-subtle-foreground" />
              <Input
                id="history-search"
                type="search"
                maxLength={200}
                value={search}
                placeholder="e.g. employment, heat pumps"
                className="pl-9"
                onChange={(event) => {
                  setSearch(event.target.value);
                }}
              />
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="history-status">Status</Label>
            <NativeSelect
              id="history-status"
              value={statusParam.success ? statusParam.data : ""}
              onChange={(event) => {
                update("status", event.target.value || null);
              }}
            >
              <option value="">Any status</option>
              {taskStatusSchema.options.map((status) => (
                <option key={status} value={status}>
                  {taskStatusInfo(status).label}
                </option>
              ))}
            </NativeSelect>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="history-mode">Mode</Label>
            <NativeSelect
              id="history-mode"
              value={modeParam.success ? modeParam.data : ""}
              onChange={(event) => {
                update("mode", event.target.value || null);
              }}
            >
              <option value="">Any mode</option>
              {MODES.map((mode) => (
                <option key={mode.mode} value={mode.mode}>
                  {mode.label}
                </option>
              ))}
            </NativeSelect>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="history-from">Created from</Label>
            <Input
              id="history-from"
              type="date"
              value={from ?? ""}
              max={to ?? undefined}
              onChange={(event) => {
                update("from", event.target.value || null);
              }}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="history-to">Created to</Label>
            <Input
              id="history-to"
              type="date"
              value={to ?? ""}
              min={from ?? undefined}
              onChange={(event) => {
                update("to", event.target.value || null);
              }}
            />
          </div>
          <Button
            variant="ghost"
            className="justify-self-start"
            disabled={!filtered && !search}
            onClick={() => {
              setSearch("");
              setParams(new URLSearchParams(), { replace: true });
            }}
          >
            <X /> Clear
          </Button>
        </form>
      </Card>

      <Card>
        {history.isPending ? <LoadingState label="Loading history" className="px-5 py-5" rows={6} /> : null}
        {history.isError ? (
          <div className="p-5">
            <ErrorState
              error={history.error}
              title="Could not load history"
              onRetry={() => {
                void history.refetch();
              }}
            />
          </div>
        ) : null}
        {history.isSuccess && items.length === 0 ? (
          filtered ? (
            <EmptyState icon={<Search />} title="No research matches these filters" description="Try a broader search or clear the filters." />
          ) : (
            <EmptyState
              icon={<RotateCcwClock />}
              title="No research yet"
              action={
                <Button asChild>
                  <Link to="/research/new">Start research</Link>
                </Button>
              }
            />
          )
        ) : null}
        <ul className="divide-y divide-border" aria-busy={history.isFetching}>
          {items.map((task) => (
            <li key={task.id}>
              <TaskRow task={task} />
            </li>
          ))}
        </ul>
        {items.length > 0 ? (
          <div className="flex items-center justify-between gap-3 border-t border-border px-5 py-3">
            <p className="text-xs text-muted-foreground">
              Showing {formatNumber(items.length)} task{items.length === 1 ? "" : "s"}
            </p>
            {history.hasNextPage ? (
              <Button
                variant="secondary"
                size="sm"
                disabled={history.isFetchingNextPage}
                onClick={() => {
                  void history.fetchNextPage();
                }}
              >
                {history.isFetchingNextPage ? "Loading…" : "Load more"}
              </Button>
            ) : (
              <p className="text-xs text-subtle-foreground">End of history</p>
            )}
          </div>
        ) : null}
      </Card>
    </div>
  );
}
