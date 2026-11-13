import { BookOpen, ExternalLink, Network, Quote } from "lucide-react";
import { useRef } from "react";
import { Link } from "react-router";

import { ErrorState, LoadingState, Notice } from "@/components/states/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, SheetContent } from "@/components/ui/dialog";
import { Mono } from "@/components/ui/misc";
import { useEvidenceItem, useReport } from "@/lib/api/queries";
import type { Citation } from "@/lib/api/schemas";
import { formatDate, formatDateTime, humanize, shortId } from "@/lib/format";
import { sourceKindInfo } from "@/lib/labels";
import { isRecord } from "@/lib/utils";

function locatorText(locator: Record<string, unknown> | null): string | null {
  if (!locator || !isRecord(locator)) return null;
  const parts: string[] = [];
  if (typeof locator.page === "number") parts.push(`page ${locator.page}`);
  if (typeof locator.section_path === "string") parts.push(locator.section_path);
  if (typeof locator.char_start === "number" && typeof locator.char_end === "number") {
    parts.push(`chars ${locator.char_start}–${locator.char_end}`);
  }
  if (typeof locator.url_fragment === "string") parts.push(`#${locator.url_fragment}`);
  return parts.length > 0 ? parts.join(" · ") : null;
}

function SafeExternalLink({ url, children }: { url: string; children: React.ReactNode }) {
  if (!/^https?:\/\//i.test(url)) return <span className="break-all">{url}</span>;
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center gap-1 break-all text-primary-ink underline-offset-4 hover:underline"
    >
      {children}
      <ExternalLink aria-hidden="true" className="size-3 shrink-0" />
      <span className="sr-only"> (opens in a new tab)</span>
    </a>
  );
}

/**
 * Evidence / source drawer. Opened from report citations, the Evidence Explorer
 * and claim detail; driven by `?evidence=<id>&citation=<label>` so it is linkable.
 */
export function EvidenceDrawer({
  taskId,
  evidenceId,
  citationLabel,
  onClose,
}: {
  taskId: string;
  evidenceId: string | null;
  citationLabel: string | null;
  onClose: () => void;
}) {
  const open = evidenceId !== null;
  const { item, isLoading, error, notFound } = useEvidenceItem(taskId, evidenceId);
  const report = useReport(taskId, open && citationLabel !== null);
  const citation: Citation | undefined = citationLabel
    ? report.data?.citations.find((candidate) => candidate.label === citationLabel)
    : undefined;
  const source = item?.source ?? citation?.source ?? null;
  const kind = source ? sourceKindInfo(source.kind) : null;
  // The drawer is driven by the URL, not by a Radix trigger, so Radix has no
  // trigger to refocus on close. Remember what had focus (the citation or
  // evidence button) and return focus there.
  const returnFocus = useRef<HTMLElement | null>(null);

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
    >
      <SheetContent
        side="right"
        title={citationLabel ? `Citation ${citationLabel}` : "Evidence"}
        description="Statement → citation → evidence → source"
        onOpenAutoFocus={() => {
          const active = document.activeElement;
          returnFocus.current = active instanceof HTMLElement && active !== document.body ? active : null;
        }}
        onCloseAutoFocus={(event) => {
          const target = returnFocus.current;
          returnFocus.current = null;
          if (target?.isConnected) {
            event.preventDefault();
            target.focus();
          }
        }}
      >
        <div className="space-y-5 px-5 py-5">
          {citation ? (
            <section aria-label="Citation" className="flex flex-wrap items-center gap-2">
              <Badge tone={citation.validation_status === "valid" ? "success" : "danger"} dot>
                {citation.validation_status === "valid" ? "Citation valid" : `Citation ${humanize(citation.validation_status).toLowerCase()}`}
              </Badge>
              {citation.section_key ?? citation.section_keys[0] ? (
                <Badge tone="neutral">Section: {humanize(citation.section_key ?? citation.section_keys[0])}</Badge>
              ) : null}
              {citation.claim_id ? (
                <Link
                  to={`/research/${taskId}/claims/${citation.claim_id}`}
                  className="text-[13px] font-medium text-primary-ink underline-offset-4 hover:underline"
                  onClick={onClose}
                >
                  View claim
                </Link>
              ) : null}
            </section>
          ) : null}

          {source ? (
            <section aria-labelledby="drawer-source" className="rounded-lg border border-border bg-surface-2 p-4">
              <div className="flex items-start gap-3">
                <BookOpen aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                <div className="min-w-0 flex-1 space-y-1.5">
                  <h3 id="drawer-source" className="text-sm leading-5 font-semibold text-foreground">
                    {source.title}
                  </h3>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {kind ? <Badge tone={kind.tone}>{kind.label}</Badge> : null}
                    {source.availability !== "available" ? <Badge tone="warning">{humanize(source.availability)}</Badge> : null}
                  </div>
                  {item?.source.publisher || item?.source.published_at ? (
                    <p className="text-[13px] text-muted-foreground">
                      {[item.source.publisher, item.source.published_at ? formatDate(item.source.published_at) : null].filter(Boolean).join(" · ")}
                    </p>
                  ) : null}
                  {source.url ? (
                    <p className="text-[13px]">
                      <SafeExternalLink url={source.url}>{source.url}</SafeExternalLink>
                    </p>
                  ) : null}
                </div>
              </div>
            </section>
          ) : null}

          {isLoading ? <LoadingState label="Loading evidence" rows={4} /> : null}
          {error ? <ErrorState error={error} title="Could not load evidence" compact /> : null}
          {notFound ? (
            <Notice tone="warning" title="Evidence not found">
              This evidence item is not in the task&apos;s evidence list.
            </Notice>
          ) : null}

          {item ? (
            <section aria-labelledby="drawer-evidence" className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h3 id="drawer-evidence" className="flex items-center gap-2 text-sm font-semibold">
                  <Quote aria-hidden="true" className="size-4 text-muted-foreground" /> Evidence
                </h3>
                <Badge tone="accent">{humanize(item.evidence_type)}</Badge>
              </div>
              <blockquote className="rounded-lg border-l-2 border-accent bg-surface-2 px-4 py-3 text-[14px] leading-6 whitespace-pre-wrap text-foreground">
                {item.content}
              </blockquote>
              <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-[13px]">
                {locatorText(item.locator) ? (
                  <>
                    <dt className="text-muted-foreground">Location</dt>
                    <dd>{locatorText(item.locator)}</dd>
                  </>
                ) : null}
                <dt className="text-muted-foreground">Retrieved</dt>
                <dd>{formatDateTime(item.retrieved_at)}</dd>
                <dt className="text-muted-foreground">Evidence ID</dt>
                <dd>
                  <Mono>{shortId(item.id)}</Mono>
                </dd>
                {item.step_id ? (
                  <>
                    <dt className="text-muted-foreground">Collected by step</dt>
                    <dd>
                      <Mono>{shortId(item.step_id)}</Mono>
                    </dd>
                  </>
                ) : null}
              </dl>
              <Button asChild variant="secondary" size="sm">
                <Link to={`/research/${taskId}/provenance?focus=${encodeURIComponent(`evidence:${item.id}`)}`} onClick={onClose}>
                  <Network /> Trace in provenance
                </Link>
              </Button>
            </section>
          ) : null}
        </div>
      </SheetContent>
    </Dialog>
  );
}
