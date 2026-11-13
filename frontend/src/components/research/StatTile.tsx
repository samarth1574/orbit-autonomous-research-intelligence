import type { LucideIcon } from "lucide-react";

import { Skeleton } from "@/components/ui/misc";
import { formatCompact, formatNumber } from "@/lib/format";

export function StatTile({
  label,
  value,
  icon: Icon,
  caption,
  loading = false,
}: {
  label: string;
  value: number | null | undefined;
  icon: LucideIcon;
  caption?: string;
  loading?: boolean;
}) {
  return (
    <div className="rounded-lg border border-border bg-surface px-4 py-4 shadow-card">
      <div className="flex items-center justify-between gap-2">
        <p className="text-[13px] text-muted-foreground">{label}</p>
        <Icon aria-hidden="true" className="size-4 text-subtle-foreground" />
      </div>
      {loading ? (
        <Skeleton className="mt-2 h-8 w-20" />
      ) : (
        <p className="mt-1.5 text-[28px] leading-9 font-semibold tracking-tight tabular" title={value === null || value === undefined ? undefined : formatNumber(value)}>
          {value === null || value === undefined ? "—" : value >= 10_000 ? formatCompact(value) : formatNumber(value)}
        </p>
      )}
      {caption ? <p className="mt-0.5 text-xs text-subtle-foreground">{caption}</p> : null}
    </div>
  );
}
