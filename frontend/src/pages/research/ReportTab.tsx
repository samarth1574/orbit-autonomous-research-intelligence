import { ReportViewer } from "@/components/research/ReportViewer";

import { useWorkspace } from "./context";

export function ReportTab() {
  const { taskId, task, openEvidence } = useWorkspace();
  return (
    <ReportViewer
      taskId={taskId}
      status={task.status}
      onCitationSelect={(citation) => {
        openEvidence(citation.evidence_id, citation.label);
      }}
    />
  );
}

export default ReportTab;
