import type { AnalyticsWindow } from "@/lib/api/schemas";
import { cn } from "@/lib/utils";


import { ANALYTICS_WINDOWS as WINDOWS } from "@/lib/analytics";

export function WindowSwitcher({ value, onChange }: { value: AnalyticsWindow; onChange: (value: AnalyticsWindow) => void }) {
  return (
    <div role="radiogroup" aria-label="Time window" className="inline-flex rounded-md border border-border bg-surface p-0.5 shadow-card">
      {WINDOWS.map((option) => (
        <button
          key={option.value}
          type="button"
          role="radio"
          aria-checked={value === option.value}
          onClick={() => {
            onChange(option.value);
          }}
          className={cn(
            "rounded-[5px] px-2.5 py-1 text-xs font-medium transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
            value === option.value ? "bg-surface-3 text-foreground" : "text-muted-foreground hover:text-foreground",
          )}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
