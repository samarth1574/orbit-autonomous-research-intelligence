import type { VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

import { badgeVariants, toneFill } from "./variants";

export type BadgeProps = ComponentProps<"span"> &
  VariantProps<typeof badgeVariants> & {
    /** Leading status dot; `pulse` animates it (disabled under reduced motion). */
    dot?: boolean | "pulse";
  };

export function Badge({ className, tone, dot, children, ...props }: BadgeProps) {
  const dotTone = tone && tone !== "outline" ? tone : "neutral";
  return (
    <span className={cn(badgeVariants({ tone }), className)} {...props}>
      {dot ? (
        <span
          aria-hidden="true"
          className={cn("size-1.5 shrink-0 rounded-full", toneFill[dotTone], dot === "pulse" && "animate-pulse-soft")}
        />
      ) : null}
      {children}
    </span>
  );
}
