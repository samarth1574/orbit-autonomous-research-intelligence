import { useOutletContext } from "react-router";

import type { EventLog } from "@/lib/api/events";
import type { TaskDetail } from "@/lib/api/schemas";
import type { ResearchStreamResult } from "@/lib/api/useResearchStream";

export interface WorkspaceContextValue {
  taskId: string;
  task: TaskDetail;
  events: EventLog;
  stream: ResearchStreamResult;
  openEvidence: (evidenceId: string, citationLabel?: string) => void;
}

export function useWorkspace(): WorkspaceContextValue {
  return useOutletContext<WorkspaceContextValue>();
}
