import { Network } from "lucide-react";
import { useSearchParams } from "react-router";

import { ProvenanceExplorer } from "@/components/research/ProvenanceExplorer";
import { Card, CardContent, CardHeader } from "@/components/ui/card";

import { useWorkspace } from "./context";

export function ProvenanceTab() {
  const { taskId, openEvidence } = useWorkspace();
  const [params] = useSearchParams();
  const focus = params.get("focus");
  return (
    <Card>
      <CardHeader
        title="Provenance Explorer"
        description="Follow any report statement back through citation, evidence, source and the plan step that collected it."
        icon={<Network />}
      />
      <CardContent>
        <ProvenanceExplorer taskId={taskId} focus={focus} onOpenEvidence={(id) => openEvidence(id)} />
      </CardContent>
    </Card>
  );
}
