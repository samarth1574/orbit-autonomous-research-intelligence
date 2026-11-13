import { ArrowLeft, BadgeCheck, CircleGauge, Network, Quote, Split } from "lucide-react";
import { Link, useParams } from "react-router";

import { GenerationModeBadge, VerificationBadge } from "@/components/research/badges";
import { ConfidenceComponents } from "@/components/research/panels";
import { RingGauge } from "@/components/charts/charts";
import { EmptyState, ErrorState, LoadingState, Notice } from "@/components/states/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { isApiError } from "@/lib/api/errors";
import { useClaim } from "@/lib/api/queries";
import { formatDateTime, formatScore, humanize } from "@/lib/format";
import { conflictTypeInfo, importanceInfo, relationInfo, resolutionInfo, verificationInfo } from "@/lib/labels";

import { useWorkspace } from "./context";

export function ClaimDetailTab() {
  const { claimId } = useParams();
  const { taskId } = useWorkspace();
  if (!claimId) return null;
  return <ClaimDetail key={claimId} taskId={taskId} claimId={claimId} />;
}

function ClaimDetail({ taskId, claimId }: { taskId: string; claimId: string }) {
  const { openEvidence } = useWorkspace();
  const claim = useClaim(taskId, claimId);
  const back = (
    <Button asChild variant="ghost" size="sm">
      <Link to={`/research/${taskId}/claims`}>
        <ArrowLeft /> All claims
      </Link>
    </Button>
  );
  if (claim.isPending) return <LoadingState label="Loading claim" rows={6} />;
  if (claim.isError) {
    if (isApiError(claim.error) && claim.error.status === 404) {
      return (
        <Card>
          <EmptyState title="Claim not found" description="It is not part of this research task." action={back} />
        </Card>
      );
    }
    return (
      <ErrorState
        error={claim.error}
        title="Could not load the claim"
        onRetry={() => {
          void claim.refetch();
        }}
      />
    );
  }
  const data = claim.data;
  const allDeterministic = data.verifications.length > 0 && data.verifications.every((entry) => entry.generation_mode === "deterministic");
  return (
    <div className="space-y-5">
      {back}
      <Card>
        <div className="space-y-4 px-5 py-5 sm:px-6">
          <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Claim</p>
          <blockquote className="text-lg leading-7 font-medium tracking-tight text-balance">{data.text}</blockquote>
          <div className="flex flex-wrap items-center gap-2">
            <VerificationBadge status={data.verification_status} />
            <Badge tone={importanceInfo(data.importance).tone}>{importanceInfo(data.importance).label}</Badge>
            <Badge tone="outline" title={data.claim_type === "derived" ? "An inference across ≥ 2 evidence items; never shown as a quotation." : "Stated by a source, with a verbatim span."}>
              {humanize(data.claim_type)} claim
            </Badge>
            {data.citation_labels.map((label) => (
              <Badge key={label} tone="primary">
                Cited as [{label}]
              </Badge>
            ))}
          </div>
          {data.report_section_keys.length > 0 ? (
            <p className="text-[13px] text-muted-foreground">
              Stated in the report under{" "}
              {data.report_section_keys.map((key, index) => (
                <span key={key}>
                  {index > 0 ? ", " : null}
                  <Link className="font-medium text-foreground underline-offset-2 hover:underline" to={`/research/${taskId}/report#section-${key}`}>
                    {humanize(key)}
                  </Link>
                </span>
              ))}
              , with its verification status rendered by the backend.
            </p>
          ) : (
            <p className="text-[13px] text-muted-foreground">Not stated in the report narrative.</p>
          )}
          <p className="text-[13px] text-muted-foreground">{verificationInfo(data.verification_status).description}</p>
          <div className="flex flex-wrap gap-2">
            <Button asChild variant="secondary" size="sm">
              <Link to={`/research/${taskId}/provenance?focus=${encodeURIComponent(`claim:${data.id}`)}`}>
                <Network /> Trace provenance
              </Link>
            </Button>
          </div>
        </div>
      </Card>

      {allDeterministic ? (
        <Notice tone="warning" title="Deterministic verification">
          These checks ran with the deterministic provider. They are not counted as AI-verified anywhere in ORBIT.
        </Notice>
      ) : null}

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
        <Card>
          <CardHeader title="Linked evidence" description="Relation, strength and rationale for each evidence item." icon={<Quote />} />
          <CardContent>
            {data.evidence.length === 0 ? (
              <p className="text-[13px] text-muted-foreground">No evidence is linked to this claim.</p>
            ) : (
              <ul className="space-y-3">
                {data.evidence.map((link) => {
                  const relation = relationInfo(link.relation);
                  return (
                    <li key={link.evidence.id} className="rounded-lg border border-border p-4">
                      <div className="mb-2 flex flex-wrap items-center gap-1.5">
                        <Badge tone={relation.tone} dot>
                          {relation.label}
                        </Badge>
                        {link.strength !== null ? <span className="text-xs text-muted-foreground tabular">strength {formatScore(link.strength)}</span> : null}
                      </div>
                      <p className="line-clamp-4 text-[13px] leading-5">{link.evidence.content}</p>
                      {link.rationale ? <p className="mt-2 text-xs text-muted-foreground">{link.rationale}</p> : null}
                      <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                        <span className="min-w-0 truncate text-xs text-muted-foreground">{link.evidence.source.title}</span>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => {
                            openEvidence(link.evidence.id);
                          }}
                        >
                          Open evidence
                        </Button>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </CardContent>
        </Card>

        <div className="space-y-5">
          <Card>
            <CardHeader title="Confidence decomposition" icon={<CircleGauge />} headingLevel={3} />
            <CardContent>
              {data.confidence ? (
                <div className="space-y-5">
                  <RingGauge label="Overall confidence" value={data.confidence.overall} size={96} />
                  <ConfidenceComponents components={data.confidence.components} />
                </div>
              ) : (
                <p className="text-[13px] text-muted-foreground">Confidence is computed after verification.</p>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader title="Verification history" icon={<BadgeCheck />} headingLevel={3} />
            <CardContent>
              {data.verifications.length === 0 ? (
                <p className="text-[13px] text-muted-foreground">Not evaluated yet (or outside the verification budget).</p>
              ) : (
                <ol className="space-y-3">
                  {data.verifications.map((entry, index) => (
                    <li key={`${entry.created_at ?? ""}-${index}`} className="space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <VerificationBadge status={entry.status} />
                        <Badge tone="outline">{entry.method === "deterministic" ? "Deterministic check" : humanize(entry.method)}</Badge>
                        <GenerationModeBadge mode={entry.generation_mode} />
                      </div>
                      {entry.rationale ? <p className="text-[13px] leading-5 text-muted-foreground">{entry.rationale}</p> : null}
                      <p className="text-[11px] text-subtle-foreground">{formatDateTime(entry.created_at)}</p>
                    </li>
                  ))}
                </ol>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader title="Conflicts" icon={<Split />} headingLevel={3} />
            <CardContent>
              {data.conflicts.length === 0 ? (
                <p className="text-[13px] text-muted-foreground">No conflicts involve this claim.</p>
              ) : (
                <ul className="space-y-3">
                  {data.conflicts.map((conflict) => (
                    <li key={conflict.id} className="space-y-1">
                      <div className="flex flex-wrap gap-1.5">
                        <Badge tone={conflictTypeInfo(conflict.conflict_type).tone}>{conflictTypeInfo(conflict.conflict_type).label}</Badge>
                        <Badge tone={resolutionInfo(conflict.resolution).tone}>{resolutionInfo(conflict.resolution).label}</Badge>
                      </div>
                      {conflict.summary ? <p className="text-[13px] leading-5 text-muted-foreground">{conflict.summary}</p> : null}
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
