import { GapPrioritizationPanel } from "@/components/research/panels";

import { useWorkspace } from "./context";

export function GapsTab() {
  const { task } = useWorkspace();
  return <GapPrioritizationPanel task={task} />;
}
