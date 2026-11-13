import type { ComponentProps, ReactNode } from "react";

import { cn } from "@/lib/utils";

export function Card({ className, ...props }: ComponentProps<"section">) {
  return <section className={cn("min-w-0 rounded-lg border border-border bg-surface shadow-card", className)} {...props} />;
}

export function CardHeader({
  className,
  title,
  description,
  icon,
  actions,
  titleId,
  headingLevel = 2,
}: {
  className?: string;
  title: ReactNode;
  description?: ReactNode;
  icon?: ReactNode;
  actions?: ReactNode;
  titleId?: string;
  headingLevel?: 2 | 3;
}) {
  const Heading = headingLevel === 2 ? "h2" : "h3";
  return (
    <header className={cn("flex flex-wrap items-start gap-3 border-b border-border px-5 py-4", className)}>
      {icon ? (
        <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md border border-border bg-surface-2 text-muted-foreground [&_svg]:size-4">
          {icon}
        </span>
      ) : null}
      <div className="min-w-[12rem] flex-1">
        <Heading id={titleId} className="text-sm font-semibold tracking-tight text-foreground">
          {title}
        </Heading>
        {description ? <p className="mt-0.5 text-[13px] leading-5 text-muted-foreground">{description}</p> : null}
      </div>
      {actions ? <div className="flex max-w-full flex-wrap items-center gap-2">{actions}</div> : null}
    </header>
  );
}

export function CardContent({ className, ...props }: ComponentProps<"div">) {
  return <div className={cn("px-5 py-4", className)} {...props} />;
}

export function CardFooter({ className, ...props }: ComponentProps<"div">) {
  return <div className={cn("flex items-center gap-2 border-t border-border px-5 py-3", className)} {...props} />;
}
