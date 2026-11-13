import { Split } from "lucide-react";
import { Link } from "react-router";

import { ConflictSummaryPanel } from "@/components/research/panels";
import { EmptyState, ErrorState, LoadingState } from "@/components/states/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { useConflicts, useQuality } from "@/lib/api/queries";
import { humanize, shortId } from "@/lib/format";
import { conflictTypeInfo, resolutionInfo } from "@/lib/labels";

import { useWorkspace } from "./context";

export function ConflictsTab() {
  const { taskId } = useWorkspace();
  const conflicts = useConflicts(taskId);
  const quality = useQuality(taskId);
  return (
    <div className="space-y-5">
      {quality.data ? <ConflictSummaryPanel quality={quality.data} /> : null}
      <Card>
        <CardHeader title="Detected conflicts" description="Each conflict lists the claims involved and the position each asserts." icon={<Split />} />
        <CardContent>
          {conflicts.isPending ? <LoadingState label="Loading conflicts" rows={4} /> : null}
          {conflicts.isError ? (
            <ErrorState
              error={conflicts.error}
              title="Could not load conflicts"
              onRetry={() => {
                void conflicts.refetch();
              }}
            />
          ) : null}
          {conflicts.data?.length === 0 ? <EmptyState icon={<Split />} title="No conflicts detected" /> : null}
          <ul className="space-y-3">
            {conflicts.data?.map((conflict) => {
              const type = conflictTypeInfo(conflict.conflict_type);
              const resolution = resolutionInfo(conflict.resolution);
              const claimIds = conflict.members.length > 0 ? conflict.members.map((member) => member.claim_id) : conflict.claim_ids;
              return (
                <li key={conflict.id} className="rounded-lg border border-border p-4">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Badge tone={type.tone} title={type.description}>
                      {type.label}
                    </Badge>
                    <Badge tone={resolution.tone} dot>
                      {resolution.label}
                    </Badge>
                    {conflict.severity ? <Badge tone="outline">{humanize(conflict.severity)} severity</Badge> : null}
                  </div>
                  {conflict.summary ? <p className="mt-2 text-[13px] leading-5">{conflict.summary}</p> : null}
                  {conflict.members.length > 0 ? (
                    <ul className="mt-3 space-y-1.5">
                      {conflict.members.map((member) => (
                        <li key={member.claim_id} className="flex flex-wrap items-baseline gap-2 text-[13px]">
                          <Link to={`/research/${taskId}/claims/${member.claim_id}`} className="font-mono text-[12px] text-primary-ink hover:underline">
                            claim {shortId(member.claim_id)}
                          </Link>
                          {member.position ? <span className="text-muted-foreground">asserts “{member.position}”</span> : null}
                        </li>
                      ))}
                    </ul>
                  ) : claimIds.length > 0 ? (
                    <p className="mt-3 flex flex-wrap gap-2 text-[13px]">
                      {claimIds.map((claimId) => (
                        <Link key={claimId} to={`/research/${taskId}/claims/${claimId}`} className="font-mono text-[12px] text-primary-ink hover:underline">
                          claim {shortId(claimId)}
                        </Link>
                      ))}
                    </p>
                  ) : null}
                </li>
              );
            })}
          </ul>
        </CardContent>
      </Card>
    </div>
  );
}
