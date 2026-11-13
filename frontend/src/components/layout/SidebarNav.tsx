import { Link, useLocation } from "react-router";

import { TaskStatusDot } from "@/components/research/TaskStatusDot";
import { Tooltip } from "@/components/ui/tooltip";
import { useRecentTasks } from "@/lib/api/queries";
import { cn } from "@/lib/utils";

import { isNavItemActive, NAV_SECTIONS, SETTINGS_ITEM, type NavItem } from "./nav-items";

function NavEntry({ item, collapsed, onNavigate }: { item: NavItem; collapsed: boolean; onNavigate?: (() => void) | undefined }) {
  const { pathname } = useLocation();
  const active = isNavItemActive(item, pathname);
  const Icon = item.icon;
  const link = (
    <Link
      to={item.to}
      onClick={onNavigate}
      aria-current={active ? "page" : undefined}
      aria-label={collapsed ? item.label : undefined}
      className={cn(
        "group flex h-9 items-center gap-3 rounded-md px-2.5 text-[13px] font-medium transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
        active ? "bg-primary/10 text-primary-ink" : "text-muted-foreground hover:bg-surface-2 hover:text-foreground",
        collapsed && "justify-center px-0",
      )}
    >
      <Icon aria-hidden="true" className={cn("size-4 shrink-0", active ? "text-primary-ink" : "text-subtle-foreground group-hover:text-foreground")} />
      {!collapsed ? <span className="truncate">{item.label}</span> : null}
    </Link>
  );
  return collapsed ? (
    <Tooltip content={item.label} side="right">
      {link}
    </Tooltip>
  ) : (
    link
  );
}

function RecentResearch({ onNavigate }: { onNavigate?: (() => void) | undefined }) {
  const recent = useRecentTasks(5);
  const { pathname } = useLocation();
  if (!recent.data || recent.data.items.length === 0) return null;
  return (
    <div>
      <p className="px-2.5 pb-1.5 text-[11px] font-medium tracking-wide text-subtle-foreground uppercase">Recent</p>
      <ul className="space-y-0.5">
        {recent.data.items.map((task) => {
          const to = `/research/${task.id}`;
          const active = pathname.startsWith(to);
          return (
            <li key={task.id}>
              <Link
                to={to}
                onClick={onNavigate}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-[13px] transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                  active ? "bg-surface-2 text-foreground" : "text-muted-foreground hover:bg-surface-2 hover:text-foreground",
                )}
              >
                <TaskStatusDot status={task.status} />
                <span className="truncate">{task.title ?? task.objective}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export function SidebarNav({ collapsed = false, onNavigate }: { collapsed?: boolean; onNavigate?: () => void }) {
  return (
    <nav aria-label="Primary" className="flex min-h-0 flex-1 flex-col gap-5">
      {NAV_SECTIONS.map((section) => (
        <div key={section.title}>
          {!collapsed ? (
            <p className="px-2.5 pb-1.5 text-[11px] font-medium tracking-wide text-subtle-foreground uppercase">{section.title}</p>
          ) : (
            <div aria-hidden="true" className="mx-3 mb-2 h-px bg-border" />
          )}
          <ul className="space-y-0.5">
            {section.items.map((item) => (
              <li key={item.to}>
                <NavEntry item={item} collapsed={collapsed} onNavigate={onNavigate} />
              </li>
            ))}
          </ul>
        </div>
      ))}
      {!collapsed ? <RecentResearch onNavigate={onNavigate} /> : null}
      <div className="mt-auto">
        <NavEntry item={SETTINGS_ITEM} collapsed={collapsed} onNavigate={onNavigate} />
      </div>
    </nav>
  );
}
