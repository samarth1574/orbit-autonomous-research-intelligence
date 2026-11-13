import {
  BadgeCheck,
  BookOpen,
  Flag,
  ListTree,
  MessageSquareQuote,
  Network,
  Quote,
  ScrollText,
  Split,
  Tag,
  type LucideIcon,
} from "lucide-react";

import type { ProvenanceEdge, ProvenanceGraph, ProvenanceNode } from "@/lib/api/schemas";
import { humanize } from "@/lib/format";

export interface KindMeta {
  label: string;
  icon: LucideIcon;
  order: number;
}

const KINDS: Record<string, KindMeta> = {
  report_section: { label: "Report section", icon: ScrollText, order: 0 },
  claim: { label: "Claim", icon: MessageSquareQuote, order: 1 },
  citation: { label: "Citation", icon: Tag, order: 2 },
  evidence: { label: "Evidence", icon: Quote, order: 3 },
  source: { label: "Source", icon: BookOpen, order: 4 },
  plan_step: { label: "Plan step", icon: ListTree, order: 5 },
  step: { label: "Plan step", icon: ListTree, order: 5 },
  objective: { label: "Objective", icon: Flag, order: 6 },
  verification: { label: "Verification", icon: BadgeCheck, order: 7 },
  conflict: { label: "Conflict", icon: Split, order: 8 },
};

export function kindMeta(kind: string): KindMeta {
  return KINDS[kind] ?? { label: humanize(kind), icon: Network, order: 99 };
}

export interface Neighbor {
  node: ProvenanceNode;
  edge: ProvenanceEdge;
  outgoing: boolean;
}

export function buildAdjacency(graph: ProvenanceGraph): {
  nodes: Map<string, ProvenanceNode>;
  neighbors: (nodeId: string) => Neighbor[];
} {
  const nodes = new Map(graph.nodes.map((node) => [node.id, node]));
  const adjacency = new Map<string, Neighbor[]>();
  const add = (from: string, entry: Neighbor): void => {
    const list = adjacency.get(from);
    if (list) list.push(entry);
    else adjacency.set(from, [entry]);
  };
  for (const edge of graph.edges) {
    const from = nodes.get(edge.from);
    const to = nodes.get(edge.to);
    if (!from || !to) continue;
    add(from.id, { node: to, edge, outgoing: true });
    add(to.id, { node: from, edge, outgoing: false });
  }
  return { nodes, neighbors: (nodeId) => adjacency.get(nodeId) ?? [] };
}
