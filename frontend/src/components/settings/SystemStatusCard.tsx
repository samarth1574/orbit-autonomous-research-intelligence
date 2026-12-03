import { Cpu } from "lucide-react";
import type { ReactNode } from "react";

import { ErrorState, LoadingState } from "@/components/states/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Mono } from "@/components/ui/misc";
import { useSystemStatus } from "@/lib/api/queries";
import type { SystemStatus } from "@/lib/api/schemas";
import { formatDuration, formatNumber, humanize } from "@/lib/format";
import type { Tone } from "@/lib/labels";

const STATE_TONE: Record<string, Tone> = {
  ok: "success",
  online: "success",
  configured: "success",
  stale: "warning",
  missing: "warning",
  not_configured: "neutral",
  offline: "danger",
  unavailable: "danger",
};

function State({ value }: { value: string }) {
  return (
    <Badge tone={STATE_TONE[value] ?? "neutral"} dot>
      {humanize(value)}
    </Badge>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1 py-2.5 sm:flex-row sm:items-center sm:justify-between">
      <dt className="text-[13px] text-muted-foreground">{label}</dt>
      <dd className="flex flex-wrap items-center gap-2 text-[13px] text-foreground">{children}</dd>
    </div>
  );
}

function workerDetail(worker: SystemStatus["worker"]): string {
  const seen = worker.last_seen_seconds === null ? "never seen" : `last seen ${formatDuration(Math.round(worker.last_seen_seconds))} ago`;
  const queue = `${formatNumber(worker.queued_jobs)} queued · ${formatNumber(worker.running_jobs)} running in this workspace`;
  return `${formatNumber(worker.workers)} active · ${seen} · ${queue}`;
}

/** Research engine, persistence and guardrail status from `GET /api/system/status`. */
export function SystemStatusCard() {
  const status = useSystemStatus();
  return (
    <Card>
      <CardHeader
        title="Research engine"
        description="Worker, persistence, models and guardrails as reported by the API. States and counts only — never hosts, URLs or keys."
        icon={<Cpu />}
      />
      <CardContent>
        {status.isPending ? (
          <LoadingState label="Checking the research engine" />
        ) : status.isError ? (
          <ErrorState title="System status unavailable" error={status.error} onRetry={() => void status.refetch()} />
        ) : (
          <dl className="divide-y divide-border">
            <Row label="Worker">
              <State value={status.data.worker.status} />
              <span className="text-xs text-muted-foreground">{workerDetail(status.data.worker)}</span>
            </Row>
            <Row label="Database">
              <State value={status.data.database} />
              <span className="text-xs text-muted-foreground">PostgreSQL · pgvector</span>
              <State value={status.data.persistence.vector_extension} />
            </Row>
            <Row label="Run checkpoints">
              <State value={status.data.persistence.checkpoints} />
            </Row>
            <Row label="Generation mode">
              <Badge tone={status.data.research.generation_mode === "live" ? "primary" : "warning"}>{humanize(status.data.research.generation_mode)}</Badge>
              <Mono>{status.data.research.llm_provider}</Mono>
            </Row>
            <Row label="Embeddings">
              <Mono>
                {status.data.research.embedding_provider}
                {status.data.research.embedding_model ? ` · ${status.data.research.embedding_model}` : ""} · {formatNumber(status.data.research.embedding_dimensions)}d
              </Mono>
            </Row>
            <Row label="Reranker">
              <Mono>{status.data.research.reranker}</Mono>
            </Row>
            <Row label="Web search">
              <State value={status.data.research.web_search} />
              <span className="text-xs text-muted-foreground">Academic search {status.data.research.academic_search ? "enabled" : "disabled"}</span>
            </Row>
            {status.data.ocr ? (
              <Row label="OCR (scans)">
                <State value={status.data.ocr.status} />
                <Mono>{status.data.ocr.version ?? status.data.ocr.engine}</Mono>
                <span className="text-xs text-muted-foreground">languages {status.data.ocr.languages}</span>
              </Row>
            ) : null}
            <Row label="Guardrails">
              <Mono>{status.data.guardrails.validator_version}</Mono>
              <Mono>{status.data.guardrails.prompt_version}</Mono>
              {status.data.guardrails.exports_require_validation ? <Badge tone="success">Exports require validation</Badge> : null}
            </Row>
            <Row label="Auth mode">
              <Badge tone={status.data.auth_mode === "clerk" ? "success" : "warning"}>{status.data.auth_mode === "dev" ? "Development identity" : humanize(status.data.auth_mode)}</Badge>
              <span className="text-xs text-muted-foreground">
                {humanize(status.data.environment)} · v{status.data.version}
              </span>
            </Row>
          </dl>
        )}
      </CardContent>
    </Card>
  );
}
