import { toneFill } from "@/components/ui/variants";
import { isActiveStatus, taskStatusInfo } from "@/lib/labels";
import { cn } from "@/lib/utils";

export function TaskStatusDot({ status }: { status: string }) {
  const info = taskStatusInfo(status);
  return (
    <span className="relative inline-flex size-2 shrink-0" title={info.label}>
      <span className={cn("size-2 rounded-full", toneFill[info.tone], isActiveStatus(status) && "animate-pulse-soft")} />
      <span className="sr-only">{info.label}</span>
    </span>
  );
}
