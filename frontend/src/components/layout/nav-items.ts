import { ChartColumn, LayoutDashboard, Library, Plus, RotateCcwClock, Settings, ShieldCheck, type LucideIcon } from "lucide-react";

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  /** Extra path prefixes that also mark this item active. */
  match?: readonly string[];
  exact?: boolean;
}

export interface NavSection {
  title: string;
  items: readonly NavItem[];
}

export const NAV_SECTIONS: readonly NavSection[] = [
  {
    title: "Research",
    items: [
      { to: "/", label: "Dashboard", icon: LayoutDashboard, exact: true },
      { to: "/research/new", label: "New research", icon: Plus, exact: true },
      { to: "/history", label: "History", icon: RotateCcwClock, match: ["/research/"] },
    ],
  },
  { title: "Knowledge", items: [{ to: "/sources", label: "Sources", icon: Library }] },
  {
    title: "Insight",
    items: [
      { to: "/analytics", label: "Analytics", icon: ChartColumn },
      { to: "/trust", label: "Trust & Quality", icon: ShieldCheck },
    ],
  },
];

export const SETTINGS_ITEM: NavItem = { to: "/settings", label: "Settings", icon: Settings };

export function isNavItemActive(item: NavItem, pathname: string): boolean {
  if (item.exact) return pathname === item.to;
  if (pathname === item.to || pathname.startsWith(`${item.to}/`)) return true;
  return (item.match ?? []).some((prefix) => pathname.startsWith(prefix) && pathname !== "/research/new");
}
