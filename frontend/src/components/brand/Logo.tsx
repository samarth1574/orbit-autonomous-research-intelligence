import { cn } from "@/lib/utils";

/** ORBIT mark: a core with an inclined orbit and a satellite. */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" aria-hidden="true" className={cn("size-8", className)} fill="none">
      <rect width="32" height="32" rx="8" className="fill-primary" />
      <circle cx="16" cy="16" r="4.6" className="fill-primary-foreground" opacity="0.95" />
      <ellipse cx="16" cy="16" rx="11" ry="5.2" transform="rotate(-28 16 16)" className="stroke-primary-foreground" strokeOpacity="0.7" strokeWidth="1.5" />
      <circle cx="25.3" cy="11.3" r="2.1" fill="#5eead4" />
    </svg>
  );
}

export function Logo({ collapsed = false }: { collapsed?: boolean }) {
  return (
    <span className="flex items-center gap-2.5">
      <LogoMark />
      {!collapsed ? (
        <span className="flex flex-col leading-none">
          <span className="text-[15px] font-semibold tracking-[0.14em] text-foreground">ORBIT</span>
          <span className="mt-1 text-[10px] font-medium tracking-wide text-muted-foreground uppercase">Research command</span>
        </span>
      ) : null}
    </span>
  );
}
