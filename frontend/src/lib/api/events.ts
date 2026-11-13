/** Research event log (merged from SSE into the Query cache) and display metadata. */
import { formatDuration, formatNumber, formatScore, humanize, shortId } from "@/lib/format";
import { stopReasonInfo, type Tone } from "@/lib/labels";
import { isRecord } from "@/lib/utils";

import { isTerminalEventType, type ResearchEvent } from "./schemas";

export interface EventLog {
  events: ResearchEvent[];
  /** Resume position for `Last-Event-ID`. Heartbeats never advance it. */
  lastEventId: string | null;
  /** True once a terminal event arrived: the stream is complete and need not reconnect. */
  terminal: boolean;
}

export const EMPTY_EVENT_LOG: EventLog = { events: [], lastEventId: null, terminal: false };

/** Adds one event, deduplicated by `seq` and kept in sequence order. */
export function mergeEvent(log: EventLog | undefined, event: ResearchEvent, lastEventId: string | null): EventLog {
  const base = log ?? EMPTY_EVENT_LOG;
  const resumeFrom = lastEventId ?? base.lastEventId;
  if (base.events.some((existing) => existing.seq === event.seq)) {
    return resumeFrom === base.lastEventId ? base : { ...base, lastEventId: resumeFrom };
  }
  const last = base.events.at(-1);
  const events =
    !last || last.seq < event.seq
      ? [...base.events, event]
      : [...base.events, event].sort((a, b) => a.seq - b.seq);
  return { events, lastEventId: resumeFrom, terminal: base.terminal || isTerminalEventType(event.type) };
}

export type EventCategory =
  | "lifecycle"
  | "plan"
  | "tools"
  | "evidence"
  | "claims"
  | "gaps"
  | "conflicts"
  | "verification"
  | "report";

interface EventMeta {
  label: string;
  category: EventCategory;
  tone: Tone;
}

const EVENT_META: Record<string, EventMeta> = {
  "task.created": { label: "Task created", category: "lifecycle", tone: "neutral" },
  "task.started": { label: "Research started", category: "lifecycle", tone: "primary" },
  "plan.created": { label: "Plan created", category: "plan", tone: "primary" },
  "plan.revised": { label: "Plan revised", category: "plan", tone: "accent" },
  "step.started": { label: "Step started", category: "tools", tone: "neutral" },
  "step.completed": { label: "Step completed", category: "tools", tone: "neutral" },
  "tool.called": { label: "Tool called", category: "tools", tone: "info" },
  "evidence.added": { label: "Evidence added", category: "evidence", tone: "accent" },
  "claim.extracted": { label: "Claim extracted", category: "claims", tone: "primary" },
  "gap.identified": { label: "Gap identified", category: "gaps", tone: "warning" },
  "followup.started": { label: "Follow-up started", category: "gaps", tone: "accent" },
  "conflict.detected": { label: "Conflict detected", category: "conflicts", tone: "warning" },
  "claim.verified": { label: "Claim verified", category: "verification", tone: "success" },
  "report.generated": { label: "Report generated", category: "report", tone: "primary" },
  "guardrail.failed": { label: "Guardrail failed", category: "report", tone: "danger" },
  "report.validated": { label: "Report validated", category: "report", tone: "primary" },
  "task.phase": { label: "Phase", category: "lifecycle", tone: "neutral" },
  "task.completed": { label: "Research completed", category: "lifecycle", tone: "success" },
  "task.failed": { label: "Research failed", category: "lifecycle", tone: "danger" },
  "task.cancelled": { label: "Research cancelled", category: "lifecycle", tone: "neutral" },
  "task.cancel_requested": { label: "Cancellation requested", category: "lifecycle", tone: "neutral" },
};

export const EVENT_CATEGORY_LABELS: Record<EventCategory, string> = {
  lifecycle: "Lifecycle",
  plan: "Plan",
  tools: "Tools",
  evidence: "Evidence",
  claims: "Claims",
  gaps: "Gaps",
  conflicts: "Conflicts",
  verification: "Verification",
  report: "Report",
};

export function eventMeta(type: string): EventMeta {
  return EVENT_META[type] ?? { label: humanize(type), category: "lifecycle", tone: "neutral" };
}

function text(payload: Record<string, unknown>, key: string): string | null {
  const value = payload[key];
  return typeof value === "string" && value.trim() ? value : null;
}

function num(payload: Record<string, unknown>, key: string): number | null {
  const value = payload[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function countOf(payload: Record<string, unknown>, key: string): number | null {
  const value = payload[key];
  if (Array.isArray(value)) return value.length;
  return num(payload, key);
}

const join = (parts: (string | null | false | undefined)[]): string => parts.filter(Boolean).join(" · ");

/** One-line, payload-derived summary. Payloads carry IDs, counts and safe text only. */
export function describeEvent(event: ResearchEvent): string {
  const p = event.payload;
  switch (event.type) {
    case "task.created":
      return join([text(p, "mode") && `${humanize(text(p, "mode"))} mode`, text(p, "generation_mode") && `${humanize(text(p, "generation_mode"))} generation`]);
    case "task.started":
      return join([num(p, "worker_attempt") !== null && `Worker attempt ${num(p, "worker_attempt") ?? ""}`]);
    case "plan.created":
      return join([
        num(p, "plan_version") !== null && `v${num(p, "plan_version") ?? ""}`,
        text(p, "title"),
        countOf(p, "sub_question_count") !== null && `${formatNumber(countOf(p, "sub_question_count"))} sub-questions`,
        countOf(p, "step_count") !== null && `${formatNumber(countOf(p, "step_count"))} steps`,
      ]);
    case "plan.revised":
      return join([
        num(p, "plan_version") !== null && `v${num(p, "plan_version") ?? ""}`,
        text(p, "reason"),
        countOf(p, "added_steps") !== null && `+${formatNumber(countOf(p, "added_steps"))} steps`,
        countOf(p, "removed_steps") !== null && `−${formatNumber(countOf(p, "removed_steps"))} steps`,
      ]);
    case "step.started":
    case "step.completed":
      return join([
        text(p, "kind") && humanize(text(p, "kind")),
        text(p, "tool"),
        event.type === "step.completed" && text(p, "status"),
        num(p, "result_count") !== null && `${formatNumber(num(p, "result_count"))} results`,
      ]);
    case "tool.called": {
      const duration = num(p, "duration_ms");
      return join([
        text(p, "tool"),
        text(p, "status"),
        duration !== null && (duration < 1000 ? `${Math.round(duration)} ms` : formatDuration(duration / 1000)),
        num(p, "result_count") !== null && `${formatNumber(num(p, "result_count"))} results`,
      ]);
    }
    case "evidence.added":
      return join([
        text(p, "evidence_type") && humanize(text(p, "evidence_type")),
        num(p, "new_count") !== null && `${formatNumber(num(p, "new_count"))} new`,
        text(p, "source_id") && `source ${shortId(text(p, "source_id"))}`,
      ]);
    case "claim.extracted":
      return join([text(p, "importance") && humanize(text(p, "importance")), text(p, "claim_type") && `${text(p, "claim_type") ?? ""} claim`]);
    case "gap.identified":
      return join([text(p, "description"), num(p, "priority") !== null && `priority ${formatScore(num(p, "priority"))}`]);
    case "followup.started":
      return join([num(p, "followup_index") !== null && `Follow-up #${num(p, "followup_index") ?? ""}`, text(p, "gap_id") && `gap ${shortId(text(p, "gap_id"))}`]);
    case "conflict.detected":
      return join([
        text(p, "conflict_type") && `${humanize(text(p, "conflict_type"))} conflict`,
        countOf(p, "claim_ids") !== null && `${formatNumber(countOf(p, "claim_ids"))} claims`,
      ]);
    case "claim.verified":
      return join([text(p, "status") && humanize(text(p, "status")), text(p, "method") && `via ${text(p, "method") ?? ""}`]);
    case "report.generated":
      return join([
        num(p, "version") !== null && `v${num(p, "version") ?? ""}`,
        num(p, "word_count") !== null && `${formatNumber(num(p, "word_count"))} words`,
        typeof p.citation_validated === "boolean" && (p.citation_validated ? "citations validated" : "citations not validated"),
      ]);
    case "guardrail.failed":
      return join([text(p, "check"), text(p, "severity"), text(p, "message")]);
    case "task.phase":
      return text(p, "phase") ? humanize(text(p, "phase")) : "";
    case "report.validated": {
      const citations = isRecord(p.citations) ? p.citations : {};
      return join([
        text(p, "status"),
        num(citations, "valid") !== null &&
          num(citations, "total") !== null &&
          `${formatNumber(num(citations, "valid"))}/${formatNumber(num(citations, "total"))} citations valid`,
        p.repaired === true && "after one repair",
      ]);
    }
    case "task.completed": {
      const counts = isRecord(p.counts) ? p.counts : {};
      return join([
        text(p, "stop_reason") && stopReasonInfo(text(p, "stop_reason")).label,
        num(counts, "evidence") !== null && `${formatNumber(num(counts, "evidence"))} evidence`,
        num(counts, "claims") !== null && `${formatNumber(num(counts, "claims"))} claims`,
      ]);
    }
    case "task.failed":
      return join([text(p, "error_code") && humanize(text(p, "error_code")), text(p, "message")]);
    case "task.cancelled":
      return join([text(p, "stop_reason") && stopReasonInfo(text(p, "stop_reason")).label]);
    default:
      return "";
  }
}
