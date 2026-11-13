import { MessageSquareQuote } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { SegmentedBar } from "@/components/charts/charts";
import { VerificationBadge } from "@/components/research/badges";
import { EmptyState, ErrorState, LoadingState } from "@/components/states/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { NativeSelect } from "@/components/ui/form";
import { toneFill } from "@/components/ui/variants";
import { useClaims, useQuality } from "@/lib/api/queries";
import { formatNumber, formatPercent, humanize } from "@/lib/format";
import { importanceInfo, VERIFICATION_ORDER, verificationInfo } from "@/lib/labels";

import { useWorkspace } from "./context";

export function ClaimsTab() {
  const { taskId, task } = useWorkspace();
  const claims = useClaims(taskId);
  const quality = useQuality(taskId);
  const [status, setStatus] = useState("all");
  const [importance, setImportance] = useState("all");
  const items = claims.data?.pages.flatMap((page) => page.items) ?? [];
  const importances = [...new Set(items.map((claim) => claim.importance))];
  const filtered = items.filter(
    (claim) => (status === "all" || claim.verification_status === status) && (importance === "all" || claim.importance === importance),
  );
  const verification = quality.data?.verification ?? {};
  const statusKeys = [...VERIFICATION_ORDER, ...Object.keys(verification).filter((key) => !VERIFICATION_ORDER.includes(key))];

  return (
    <div className="space-y-5">
      <Card>
        <CardHeader
          title="Claims & verification"
          description="Counts alone never verify a claim: independence and source quality are required. Deterministic checks are never counted as AI-verified."
          icon={<MessageSquareQuote />}
        />
        <CardContent>
          {quality.data && Object.keys(verification).length > 0 ? (
            <SegmentedBar
              title="Verification outcomes"
              segments={statusKeys
                .filter((key) => key in verification)
                .map((key) => ({
                  key,
                  label: verificationInfo(key).label,
                  value: verification[key] ?? 0,
                  swatchClass: toneFill[verificationInfo(key).tone],
                }))}
            />
          ) : (
            <p className="text-[13px] text-muted-foreground">
              {formatNumber(task.counts.verified_claims)} of {formatNumber(task.counts.claims)} claims verified.
            </p>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader
          title="Extracted claims"
          headingLevel={3}
          actions={
            <div className="flex w-full gap-2 sm:w-auto">
              <NativeSelect
                aria-label="Filter by verification status"
                value={status}
                className="h-8 w-full text-[13px] sm:w-44"
                onChange={(event) => {
                  setStatus(event.target.value);
                }}
              >
                <option value="all">All statuses</option>
                {VERIFICATION_ORDER.map((value) => (
                  <option key={value} value={value}>
                    {verificationInfo(value).label}
                  </option>
                ))}
              </NativeSelect>
              <NativeSelect
                aria-label="Filter by importance"
                value={importance}
                className="h-8 w-full text-[13px] sm:w-36"
                onChange={(event) => {
                  setImportance(event.target.value);
                }}
              >
                <option value="all">Any importance</option>
                {importances.map((value) => (
                  <option key={value} value={value}>
                    {importanceInfo(value).label}
                  </option>
                ))}
              </NativeSelect>
            </div>
          }
        />
        <div>
          {claims.isPending ? <LoadingState label="Loading claims" className="px-5 py-4" rows={6} /> : null}
          {claims.isError ? (
            <div className="p-5">
              <ErrorState
                error={claims.error}
                title="Could not load claims"
                onRetry={() => {
                  void claims.refetch();
                }}
              />
            </div>
          ) : null}
          {claims.isSuccess && items.length === 0 ? (
            <EmptyState icon={<MessageSquareQuote />} title="No claims yet" description="Claims are extracted from new evidence after each research round." />
          ) : null}
          {items.length > 0 && filtered.length === 0 ? <EmptyState title="No claims match these filters" /> : null}
          <ul className="divide-y divide-border">
            {filtered.map((claim) => (
              <li key={claim.id}>
                <Link
                  to={`/research/${taskId}/claims/${claim.id}`}
                  className="flex flex-col gap-2 px-5 py-4 transition-colors hover:bg-surface-2/60 focus-visible:bg-surface-2 focus-visible:outline-none sm:flex-row sm:items-start sm:gap-6"
                >
                  <span className="min-w-0 flex-1 text-[14px] leading-6 text-foreground">{claim.text}</span>
                  <span className="flex shrink-0 flex-wrap items-center gap-1.5 sm:w-72 sm:justify-end">
                    <VerificationBadge status={claim.verification_status} />
                    <Badge tone={importanceInfo(claim.importance).tone}>{importanceInfo(claim.importance).label}</Badge>
                    <Badge tone="outline">{humanize(claim.claim_type)}</Badge>
                    {claim.confidence?.overall !== null && claim.confidence?.overall !== undefined ? (
                      <span className="text-xs text-muted-foreground tabular">conf. {formatPercent(claim.confidence.overall)}</span>
                    ) : null}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
          {claims.hasNextPage ? (
            <div className="flex justify-center border-t border-border p-4">
              <Button
                variant="secondary"
                disabled={claims.isFetchingNextPage}
                onClick={() => {
                  void claims.fetchNextPage();
                }}
              >
                {claims.isFetchingNextPage ? "Loading…" : "Load more claims"}
              </Button>
            </div>
          ) : null}
        </div>
      </Card>
    </div>
  );
}
