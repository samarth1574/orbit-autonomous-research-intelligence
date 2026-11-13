/**
 * Provenance Explorer: a layered column view over the provenance graph
 * (`GET /provenance`). Pick a report section, then follow its edges column by
 * column — citation → evidence → source → plan step → objective (and claims,
 * verifications, conflicts) — to answer "why is this statement here?".
 */
import { ChevronRight, MessageSquareQuote, Network, Quote } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";

import { EmptyState, ErrorState, LoadingState, Notice } from "@/components/states/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Mono } from "@/components/ui/misc";
import { useProvenance } from "@/lib/api/queries";
import type { ProvenanceGraph, ProvenanceNode } from "@/lib/api/schemas";
import { shortId } from "@/lib/format";
import { cn } from "@/lib/utils";

import { KeyValueList } from "./panels";
import { buildAdjacency, kindMeta } from "./provenance-graph";

function rootCandidates(graph: ProvenanceGraph, focus: string | null): ProvenanceNode[] {
  if (focus) {
    const [kind, ...rest] = focus.split(":");
    const refId = rest.join(":");
    const match = graph.nodes.filter((node) => node.kind === kind && (node.ref_id === refId || node.ref_key === refId || node.id === refId));
    if (match.length > 0) return match;
  }
  const sections = graph.nodes.filter((node) => node.kind === "report_section");
  if (sections.length > 0) return sections;
  const objectives = graph.nodes.filter((node) => node.kind === "objective");
  return objectives.length > 0 ? objectives : graph.nodes.slice(0, 50);
}

function NodeButton({
  node,
  edgeKind,
  selected,
  onSelect,
  degree,
}: {
  node: ProvenanceNode;
  edgeKind: string | null;
  selected: boolean;
  onSelect: () => void;
  degree: number;
}) {
  const meta = kindMeta(node.kind);
  const Icon = meta.icon;
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-current={selected ? "true" : undefined}
      className={cn(
        "group flex w-full items-start gap-2.5 rounded-md border px-3 py-2.5 text-left transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
        selected ? "border-primary/50 bg-primary/8" : "border-transparent hover:border-border hover:bg-surface-2",
      )}
    >
      <Icon aria-hidden="true" className={cn("mt-0.5 size-4 shrink-0", selected ? "text-primary-ink" : "text-muted-foreground")} />
      <span className="min-w-0 flex-1">
        <span className="line-clamp-3 text-[13px] leading-5 text-foreground">{node.label || meta.label}</span>
        <span className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-subtle-foreground">
          <span>{meta.label}</span>
          {edgeKind ? (
            <>
              <span aria-hidden="true">·</span>
              <span className="font-mono">{edgeKind}</span>
            </>
          ) : null}
          {degree > 0 ? (
            <>
              <span aria-hidden="true">·</span>
              <span>{degree} links</span>
            </>
          ) : null}
        </span>
      </span>
      <ChevronRight aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-subtle-foreground opacity-0 group-hover:opacity-100" />
    </button>
  );
}

export function ProvenanceColumns({
  graph,
  focus,
  taskId,
  onOpenEvidence,
}: {
  graph: ProvenanceGraph;
  focus: string | null;
  taskId: string;
  onOpenEvidence: (evidenceId: string) => void;
}) {
  const { nodes, neighbors } = useMemo(() => buildAdjacency(graph), [graph]);
  const roots = useMemo(() => rootCandidates(graph, focus), [graph, focus]);
  const [path, setPath] = useState<string[]>(() => (focus && roots.length === 1 && roots[0] ? [roots[0].id] : []));

  const columns: { title: string; items: { node: ProvenanceNode; edgeKind: string | null }[] }[] = [
    { title: focus ? "Focus" : "Report sections", items: roots.map((node) => ({ node, edgeKind: null })) },
  ];
  path.forEach((nodeId, index) => {
    const visited = new Set(path.slice(0, index + 1));
    const next = neighbors(nodeId)
      .filter((entry) => !visited.has(entry.node.id))
      .sort((a, b) => kindMeta(a.node.kind).order - kindMeta(b.node.kind).order || a.node.label.localeCompare(b.node.label));
    const unique = new Map<string, { node: ProvenanceNode; edgeKind: string | null }>();
    for (const entry of next) if (!unique.has(entry.node.id)) unique.set(entry.node.id, { node: entry.node, edgeKind: entry.edge.kind });
    if (unique.size > 0) {
      const current = nodes.get(nodeId);
      columns.push({ title: `Linked to ${current ? kindMeta(current.kind).label.toLowerCase() : "node"}`, items: [...unique.values()] });
    }
  });

  const scroller = useRef<HTMLDivElement>(null);
  const depth = path.length;
  useEffect(() => {
    // Keep the newest column in view as the trail grows.
    const element = scroller.current;
    if (!element || depth === 0 || typeof element.scrollTo !== "function") return;
    const reduce = typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    element.scrollTo({ left: element.scrollWidth, behavior: reduce ? "auto" : "smooth" });
  }, [depth]);

  const selectedId = path.at(-1);
  const selected = selectedId ? nodes.get(selectedId) : undefined;

  const select = (columnIndex: number, nodeId: string): void => {
    setPath((current) => [...current.slice(0, columnIndex), nodeId]);
  };

  return (
    <div className="space-y-4">
      {path.length > 0 ? (
        <nav aria-label="Provenance trail" className="flex flex-wrap items-center gap-1 text-[13px]">
          {path.map((nodeId, index) => {
            const node = nodes.get(nodeId);
            if (!node) return null;
            return (
              <span key={nodeId} className="inline-flex items-center gap-1">
                {index > 0 ? <ChevronRight aria-hidden="true" className="size-3.5 text-subtle-foreground" /> : null}
                <button
                  type="button"
                  className="rounded px-1.5 py-0.5 text-muted-foreground hover:bg-surface-2 hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                  onClick={() => {
                    setPath((current) => current.slice(0, index + 1));
                  }}
                >
                  {kindMeta(node.kind).label}
                </button>
              </span>
            );
          })}
        </nav>
      ) : null}

      <div ref={scroller} className="scrollbar-thin -mx-1 flex snap-x gap-3 overflow-x-auto px-1 pb-2">
        {columns.map((column, columnIndex) => (
          <section
            key={`${columnIndex}-${column.title}`}
            aria-label={column.title}
            className="flex max-h-[520px] w-[280px] shrink-0 snap-start flex-col rounded-lg border border-border bg-surface shadow-card"
          >
            <header className="flex items-center justify-between border-b border-border px-3 py-2">
              <h3 className="text-xs font-semibold text-muted-foreground">{column.title}</h3>
              <span className="font-mono text-[11px] text-subtle-foreground">{column.items.length}</span>
            </header>
            <ul className="min-h-0 flex-1 space-y-0.5 overflow-y-auto p-1.5">
              {column.items.map(({ node, edgeKind }) => (
                <li key={node.id}>
                  <NodeButton
                    node={node}
                    edgeKind={edgeKind}
                    selected={path[columnIndex] === node.id}
                    degree={neighbors(node.id).length}
                    onSelect={() => {
                      select(columnIndex, node.id);
                    }}
                  />
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>

      {selected ? (
        <Card className="px-5 py-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
            <div className="min-w-0 space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone="primary">{kindMeta(selected.kind).label}</Badge>
                {selected.ref_id ? <Mono>ref {shortId(selected.ref_id)}</Mono> : null}
                {selected.ref_key ? <Mono>{selected.ref_key}</Mono> : null}
              </div>
              <p className="text-sm leading-6 text-foreground">{selected.label}</p>
            </div>
            <div className="flex shrink-0 flex-wrap gap-2">
              {selected.kind === "evidence" && selected.ref_id ? (
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => {
                    if (selected.ref_id) onOpenEvidence(selected.ref_id);
                  }}
                >
                  <Quote /> Open evidence
                </Button>
              ) : null}
              {selected.kind === "claim" && selected.ref_id ? (
                <Button size="sm" variant="secondary" asChild>
                  <Link to={`/research/${taskId}/claims/${selected.ref_id}`}>
                    <MessageSquareQuote /> Claim detail
                  </Link>
                </Button>
              ) : null}
            </div>
          </div>
          {selected.attributes && Object.keys(selected.attributes).length > 0 ? (
            <div className="mt-3 border-t border-border pt-2">
              <KeyValueList data={selected.attributes} />
            </div>
          ) : null}
        </Card>
      ) : (
        <p className="text-[13px] text-muted-foreground">Select a node to follow its provenance.</p>
      )}
    </div>
  );
}

export function ProvenanceExplorer({
  taskId,
  focus,
  onOpenEvidence,
}: {
  taskId: string;
  focus: string | null;
  onOpenEvidence: (evidenceId: string) => void;
}) {
  const query = useProvenance(taskId, focus, focus ? 6 : 3);
  if (query.isPending) return <LoadingState label="Loading provenance graph" rows={6} />;
  if (query.isError) {
    return (
      <ErrorState
        error={query.error}
        title="Could not load provenance"
        onRetry={() => {
          void query.refetch();
        }}
      />
    );
  }
  const graph = query.data;
  if (graph.nodes.length === 0) {
    return (
      <Card>
        <EmptyState
          icon={<Network />}
          title="No provenance yet"
          description="The provenance graph is built from persisted rows after verification, before citations are validated."
        />
      </Card>
    );
  }
  return (
    <div className="space-y-4">
      {graph.truncated ? (
        <Notice tone="info" title="Graph truncated">
          The API returns at most 500 nodes per request. Focus on a claim or evidence item to see its complete neighbourhood.
        </Notice>
      ) : null}
      <ProvenanceColumns key={focus ?? "root"} graph={graph} focus={focus} taskId={taskId} onOpenEvidence={onOpenEvidence} />
    </div>
  );
}
