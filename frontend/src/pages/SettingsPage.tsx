import { Activity, FingerprintPattern, Palette, Server, SlidersHorizontal, UserRound } from "lucide-react";

import { PageHeader } from "@/components/layout/PageHeader";
import { SystemStatusCard } from "@/components/settings/SystemStatusCard";
import { ErrorState, LoadingState } from "@/components/states/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Avatar, CopyButton, Mono } from "@/components/ui/misc";
import { useAppConfig } from "@/lib/api/context";
import { useHealth, useMe, useModes, useReadiness } from "@/lib/api/queries";
import { useAuth } from "@/lib/auth/context";
import { formatDuration, formatNumber, humanize } from "@/lib/format";
import { MODES, withServerBudgets } from "@/lib/modes";
import { useTheme, type ThemePreference } from "@/lib/theme";
import { cn } from "@/lib/utils";

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-1 py-2.5 sm:grid-cols-[180px_1fr] sm:gap-4">
      <dt className="text-[13px] text-muted-foreground">{label}</dt>
      <dd className="min-w-0 text-[13px] text-foreground">{children}</dd>
    </div>
  );
}

function ProfileCard() {
  const auth = useAuth();
  const me = useMe();
  return (
    <Card>
      <CardHeader title="Profile & workspace" description="Provisioned by the API on first sign-in; the workspace is derived from your verified identity." icon={<UserRound />} />
      <CardContent>
        {me.isPending ? <LoadingState label="Loading profile" /> : null}
        {me.isError ? (
          <ErrorState
            error={me.error}
            title="Could not load your profile"
            onRetry={() => {
              void me.refetch();
            }}
          />
        ) : null}
        {me.data ? (
          <div className="space-y-4">
            <div className="flex items-center gap-3">
              <Avatar
                name={me.data.user.display_name ?? auth.user?.displayName ?? "User"}
                imageUrl={me.data.user.avatar_url ?? auth.user?.imageUrl ?? null}
                className="size-11"
              />
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold">{me.data.user.display_name ?? auth.user?.displayName ?? "Unnamed user"}</p>
                <p className="truncate text-[13px] text-muted-foreground">{me.data.user.email ?? "No email on record"}</p>
              </div>
            </div>
            <dl className="divide-y divide-border">
              <Row label="User ID">
                <span className="inline-flex items-center gap-1">
                  <Mono>{me.data.user.id}</Mono>
                  <CopyButton value={me.data.user.id} label="user ID" />
                </span>
              </Row>
              <Row label="Workspace">{me.data.workspace.name}</Row>
              <Row label="Workspace ID">
                <Mono>{me.data.workspace.id}</Mono>
              </Row>
              <Row label="Role">{humanize(me.data.workspace.role)}</Row>
            </dl>
            {auth.openProfile ? (
              <Button variant="secondary" size="sm" onClick={() => auth.openProfile?.()}>
                Manage account in Clerk
              </Button>
            ) : null}
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

function AuthCard() {
  const auth = useAuth();
  const me = useMe();
  return (
    <Card>
      <CardHeader title="Authentication" description="Tokens are handled by the auth layer in memory; they are never shown, stored by ORBIT or placed in URLs." icon={<FingerprintPattern />} />
      <CardContent>
        <dl className="divide-y divide-border">
          <Row label="Frontend auth mode">
            {auth.mode === "dev" ? <Badge tone="warning">Development identity</Badge> : <Badge tone="success">Clerk</Badge>}
          </Row>
          <Row label="Provider seen by API">{me.data ? <Badge tone="neutral">{me.data.auth.provider}</Badge> : "—"}</Row>
          <Row label="Session">
            {auth.mode === "dev"
              ? `Requests send X-Dev-User: ${auth.dev?.current ?? ""}. Honoured only when the API runs with APP_ENV=development/test and DEV_AUTH_ENABLED=true.`
              : "Clerk session; each request sends a fresh short-lived bearer token from getToken()."}
          </Row>
          {auth.dev ? (
            <Row label="Available identities">
              <span className="flex flex-wrap gap-1.5">
                {auth.dev.users.map((user) => (
                  <button
                    key={user}
                    type="button"
                    onClick={() => {
                      auth.dev?.switchUser(user);
                    }}
                    aria-pressed={auth.dev?.current === user}
                    className={cn(
                      "rounded-full border px-2.5 py-0.5 font-mono text-[12px] focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                      auth.dev?.current === user ? "border-warning/50 bg-warning/15 text-warning-ink" : "border-border text-muted-foreground hover:text-foreground",
                    )}
                  >
                    {user}
                  </button>
                ))}
              </span>
            </Row>
          ) : null}
        </dl>
      </CardContent>
    </Card>
  );
}

function ResearchConfigCard() {
  const config = useAppConfig();
  const served = useModes();
  const modes = withServerBudgets(MODES, served.data?.items);
  const description = served.data
    ? "Budgets enforced by this server (GET /api/research/modes). Each task snapshots its own at creation."
    : "Documented mode defaults (the server's mode table is unavailable). Each task snapshots its own budgets at creation.";
  return (
    <Card>
      <CardHeader title="Research configuration" description={description} icon={<SlidersHorizontal />} />
      <CardContent className="space-y-4">
        <div className="relative overflow-x-auto">
          <table className="w-full min-w-[420px] text-[13px]">
            <thead>
              <tr className="border-b border-border text-left text-xs text-muted-foreground">
                <th scope="col" className="py-2 font-medium">Mode</th>
                <th scope="col" className="py-2 text-right font-medium">Tool calls</th>
                <th scope="col" className="py-2 text-right font-medium">Sources</th>
                <th scope="col" className="py-2 text-right font-medium">Follow-ups</th>
                <th scope="col" className="py-2 text-right font-medium">Runtime</th>
              </tr>
            </thead>
            <tbody>
              {modes.map((mode) => (
                <tr key={mode.mode} className="border-b border-border/60 last:border-0">
                  <th scope="row" className="py-1.5 text-left font-medium">{mode.label}</th>
                  <td className="py-1.5 text-right tabular">{formatNumber(mode.budget.max_tool_calls)}</td>
                  <td className="py-1.5 text-right tabular">{formatNumber(mode.budget.max_sources)}</td>
                  <td className="py-1.5 text-right tabular">{formatNumber(mode.budget.max_followups)}</td>
                  <td className="py-1.5 text-right tabular">{formatDuration(mode.budget.max_runtime_seconds)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <dl className="divide-y divide-border">
          <Row label="API base URL">
            <Mono>{config.apiBaseUrl}</Mono>
          </Row>
          <Row label="Upload limit (client check)">{formatNumber(config.maxUploadMb)} MB</Row>
        </dl>
      </CardContent>
    </Card>
  );
}

const THEMES: readonly ThemePreference[] = ["light", "dark", "system"];

function AppearanceCard() {
  const { preference, setPreference } = useTheme();
  return (
    <Card>
      <CardHeader title="Appearance" icon={<Palette />} />
      <CardContent>
        <div role="radiogroup" aria-label="Theme" className="inline-flex rounded-md border border-border p-0.5">
          {THEMES.map((theme) => (
            <button
              key={theme}
              type="button"
              role="radio"
              aria-checked={preference === theme}
              onClick={() => {
                setPreference(theme);
              }}
              className={cn(
                "rounded-[5px] px-3 py-1.5 text-[13px] font-medium capitalize focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                preference === theme ? "bg-surface-3 text-foreground" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {theme}
            </button>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}

function HealthCard() {
  const health = useHealth();
  const ready = useReadiness();
  return (
    <Card>
      <CardHeader
        title="System health"
        description="Public liveness and readiness. These endpoints never return hosts, URLs or credentials."
        icon={<Server />}
        actions={
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              void health.refetch();
              void ready.refetch();
            }}
          >
            <Activity /> Refresh
          </Button>
        }
      />
      <CardContent>
        <dl className="divide-y divide-border">
          <Row label="API liveness">
            {health.isPending ? "Checking…" : health.isError ? <Badge tone="danger">Unreachable</Badge> : (
              <span className="flex flex-wrap items-center gap-2">
                <Badge tone="success" dot>
                  {humanize(health.data.status)}
                </Badge>
                <Mono>
                  {health.data.service} v{health.data.version}
                </Mono>
              </span>
            )}
          </Row>
          <Row label="Readiness">
            {ready.isPending ? "Checking…" : ready.isError ? <Badge tone="danger">Unreachable</Badge> : (
              <span className="flex flex-wrap items-center gap-2">
                <Badge tone={ready.data.status === "ready" ? "success" : "danger"} dot>
                  {ready.data.status === "ready" ? "Ready" : "Not ready"}
                </Badge>
                {Object.entries(ready.data.checks).map(([name, status]) => (
                  <Badge key={name} tone={status === "ok" ? "neutral" : "danger"}>
                    {humanize(name)}: {status}
                  </Badge>
                ))}
              </span>
            )}
          </Row>
        </dl>
      </CardContent>
    </Card>
  );
}

export function SettingsPage() {
  return (
    <div className="space-y-6">
      <PageHeader eyebrow="Settings" title="Settings" description="Profile, workspace, authentication, research configuration and safe system health." />
      <div className="grid gap-6 xl:grid-cols-2">
        <ProfileCard />
        <AuthCard />
        <ResearchConfigCard />
        <div className="space-y-6">
          <HealthCard />
          <AppearanceCard />
        </div>
        <SystemStatusCard />
      </div>
    </div>
  );
}
