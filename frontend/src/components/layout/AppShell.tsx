import { Menu, PanelLeftClose, PanelLeftOpen, Plus } from "lucide-react";
import { useState } from "react";
import { Link, Outlet } from "react-router";

import { Logo } from "@/components/brand/Logo";
import { Button } from "@/components/ui/button";
import { Dialog, DialogTrigger, SheetContent } from "@/components/ui/dialog";
import { useAuth } from "@/lib/auth/context";
import { readPreference, writePreference } from "@/lib/storage";
import { cn } from "@/lib/utils";

import { DevIdentityBadge, ThemeMenu, UserMenu } from "./IdentityControls";
import { SidebarNav } from "./SidebarNav";

export function AppShell() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(() => readPreference("sidebar") === "collapsed");

  const toggleCollapsed = (): void => {
    const next = !collapsed;
    writePreference("sidebar", next ? "collapsed" : "expanded");
    setCollapsed(next);
  };

  return (
    <div className="min-h-dvh bg-background">
      <a
        href="#main"
        className="sr-only z-[60] rounded-md bg-primary px-3 py-2 text-sm font-medium text-primary-foreground focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      >
        Skip to content
      </a>

      {/* Desktop sidebar */}
      <aside
        aria-label="Sidebar"
        className={cn(
          "fixed inset-y-0 left-0 z-30 hidden flex-col border-r border-border bg-surface transition-[width] duration-200 lg:flex",
          collapsed ? "w-[68px]" : "w-64",
        )}
      >
        <div className={cn("flex h-14 items-center border-b border-border", collapsed ? "justify-center px-2" : "px-4")}>
          <Link to="/" aria-label="ORBIT dashboard" className="rounded-md focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">
            <Logo collapsed={collapsed} />
          </Link>
        </div>
        <div className="scrollbar-thin flex min-h-0 flex-1 flex-col overflow-y-auto px-2.5 py-4">
          <SidebarNav collapsed={collapsed} />
        </div>
        <div className={cn("border-t border-border p-2.5", collapsed && "flex justify-center")}>
          <Button
            variant="ghost"
            size={collapsed ? "icon-sm" : "sm"}
            className={cn(!collapsed && "w-full justify-start")}
            onClick={toggleCollapsed}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-expanded={!collapsed}
          >
            {collapsed ? <PanelLeftOpen /> : <PanelLeftClose />}
            {!collapsed ? "Collapse" : null}
          </Button>
        </div>
      </aside>

      <div className={cn("flex min-h-dvh flex-col transition-[padding] duration-200", collapsed ? "lg:pl-[68px]" : "lg:pl-64")}>
        <header className="sticky top-0 z-20 flex h-14 items-center gap-2 border-b border-border bg-background/85 px-4 backdrop-blur-md sm:px-6">
          {/* Mobile / tablet navigation drawer */}
          <Dialog open={mobileOpen} onOpenChange={setMobileOpen}>
            <DialogTrigger asChild>
              <Button variant="ghost" size="icon-sm" className="lg:hidden" aria-label="Open navigation" aria-expanded={mobileOpen}>
                <Menu />
              </Button>
            </DialogTrigger>
            <SheetContent side="left" title="Navigation" hideTitle className="lg:hidden">
              <div className="flex h-14 items-center border-b border-border px-4">
                <Logo />
              </div>
              <div className="flex min-h-[calc(100%-3.5rem)] flex-col px-2.5 py-4">
                <SidebarNav
                  onNavigate={() => {
                    setMobileOpen(false);
                  }}
                />
              </div>
            </SheetContent>
          </Dialog>
          <Link to="/" className="rounded-md lg:hidden" aria-label="ORBIT dashboard">
            <Logo collapsed />
          </Link>
          <div className="ml-auto flex items-center gap-2">
            <DevIdentityBadge className="hidden sm:inline-flex" />
            <Button asChild size="sm" className="hidden sm:inline-flex">
              <Link to="/research/new">
                <Plus /> New research
              </Link>
            </Button>
            <ThemeMenu />
            <UserMenu />
          </div>
        </header>
        <DevIdentityBanner />
        <main id="main" tabIndex={-1} className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-6 outline-none sm:px-6 lg:px-8 lg:py-8">
          <Outlet />
        </main>
      </div>
    </div>
  );
}

/** On small screens the badge moves into a slim banner so it stays visible. */
function DevIdentityBanner() {
  const auth = useAuth();
  if (!auth.dev) return null;
  return (
    <div className="flex justify-center border-b border-warning/30 bg-warning/10 px-4 py-1.5 sm:hidden">
      <DevIdentityBadge />
    </div>
  );
}
