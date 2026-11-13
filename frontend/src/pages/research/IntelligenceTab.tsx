import {
  ConfidencePanel,
  ConflictSummaryPanel,
  CoveragePanel,
  GapPrioritizationPanel,
  PlanEvolutionPanel,
  ReproducibilityPanel,
  SourceDiversityPanel,
  SourceQualityPanel,
  StoppingPanel,
} from "@/components/research/panels";
import { ErrorState, LoadingState, Notice } from "@/components/states/states";
import { useQuality, useReport } from "@/lib/api/queries";

import { useWorkspace } from "./context";

export function IntelligenceTab() {
  const { taskId, task, events } = useWorkspace();
  const quality = useQuality(taskId);
  const report = useReport(taskId, task.status === "completed" || task.status === "failed");
  if (quality.isPending) return <LoadingState label="Loading research intelligence" rows={8} />;
  if (quality.isError) {
    return (
      <ErrorState
        error={quality.error}
        title="Could not load research quality"
        onRetry={() => {
          void quality.refetch();
        }}
      />
    );
  }
  const data = quality.data;
  return (
    <div className="space-y-5">
      {!data.final ? (
        <Notice tone="info" title="Provisional metrics">
          The task is still running. Values are computed from persisted partial state and will change.
        </Notice>
      ) : null}
      <div className="grid gap-5 xl:grid-cols-2">
        <CoveragePanel quality={data} task={task} />
        <ConfidencePanel quality={data} />
        <SourceQualityPanel quality={data} />
        <SourceDiversityPanel quality={data} />
        <ConflictSummaryPanel quality={data} />
        <GapPrioritizationPanel task={task} limit={6} />
        <StoppingPanel quality={data} task={task} />
        <PlanEvolutionPanel task={task} events={events} />
      </div>
      <ReproducibilityPanel report={report.data} task={task} />
    </div>
  );
}
