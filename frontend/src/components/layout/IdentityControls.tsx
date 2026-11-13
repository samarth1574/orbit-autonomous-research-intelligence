import { FlaskConical, LogOut, Monitor, Moon, Settings, Sun, UserRound } from "lucide-react";
import { Link } from "react-router";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/menu";
import { Avatar } from "@/components/ui/misc";
import { Tooltip } from "@/components/ui/tooltip";
import { useAuth } from "@/lib/auth/context";
import { useTheme, type ThemePreference } from "@/lib/theme";

/** Always visible in dev auth mode so nobody mistakes it for a real session. */
export function DevIdentityBadge({ className }: { className?: string }) {
  const auth = useAuth();
  if (!auth.dev?.current) return null;
  return (
    <Tooltip content="Requests carry X-Dev-User. The API honours it only with APP_ENV=development/test and DEV_AUTH_ENABLED=true.">
      <Badge tone="warning" className={className} tabIndex={0}>
        <FlaskConical aria-hidden="true" />
        <span>Development identity</span>
        <span className="font-mono">· {auth.dev.current}</span>
      </Badge>
    </Tooltip>
  );
}

const THEME_OPTIONS: readonly { value: ThemePreference; label: string; icon: typeof Sun }[] = [
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
  { value: "system", label: "System", icon: Monitor },
];

export function ThemeMenu() {
  const { preference, resolved, setPreference } = useTheme();
  const Icon = resolved === "dark" ? Moon : Sun;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon-sm" aria-label="Theme">
          <Icon />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="min-w-40">
        <DropdownMenuLabel>Theme</DropdownMenuLabel>
        <DropdownMenuRadioGroup
          value={preference}
          onValueChange={(value) => {
            const option = THEME_OPTIONS.find((candidate) => candidate.value === value);
            if (option) setPreference(option.value);
          }}
        >
          {THEME_OPTIONS.map((option) => (
            <DropdownMenuRadioItem key={option.value} value={option.value}>
              <option.icon aria-hidden="true" />
              {option.label}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export function UserMenu() {
  const auth = useAuth();
  const name = auth.user?.displayName ?? "Account";
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label="Account menu"
          className="rounded-full focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background focus-visible:outline-none"
        >
          <Avatar name={name} imageUrl={auth.user?.imageUrl ?? null} />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-64">
        <div className="px-2 py-2">
          <p className="truncate text-[13px] font-semibold text-foreground">{name}</p>
          <p className="truncate text-xs text-muted-foreground">
            {auth.user?.email ?? (auth.mode === "dev" ? "Development identity (no real account)" : "")}
          </p>
        </div>
        {auth.dev ? (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuLabel>Switch development identity</DropdownMenuLabel>
            <DropdownMenuRadioGroup
              value={auth.dev.current ?? ""}
              onValueChange={(value) => {
                auth.dev?.switchUser(value);
              }}
            >
              {auth.dev.users.map((user) => (
                <DropdownMenuRadioItem key={user} value={user}>
                  <span className="font-mono text-[12px]">{user}</span>
                </DropdownMenuRadioItem>
              ))}
            </DropdownMenuRadioGroup>
            <p className="px-2 pt-1 pb-1.5 text-[11px] leading-4 text-muted-foreground">
              Each identity has its own workspace — switch to demo isolation.
            </p>
          </>
        ) : null}
        <DropdownMenuSeparator />
        {auth.openProfile ? (
          <DropdownMenuItem onSelect={() => auth.openProfile?.()}>
            <UserRound /> Manage account
          </DropdownMenuItem>
        ) : null}
        <DropdownMenuItem asChild>
          <Link to="/settings">
            <Settings /> Settings
          </Link>
        </DropdownMenuItem>
        {auth.signOut ? (
          <DropdownMenuItem
            onSelect={() => {
              void auth.signOut?.();
            }}
          >
            <LogOut /> Sign out
          </DropdownMenuItem>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
