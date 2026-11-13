import { lazy, Suspense, type ReactNode } from "react";
import type { RouteObject } from "react-router";

import { AppShell } from "@/components/layout/AppShell";
import { LoadingState } from "@/components/states/states";
import { AnalyticsPage } from "@/pages/AnalyticsPage";
import { SignInPage, SignUpPage } from "@/pages/AuthPages";
import { DashboardPage } from "@/pages/DashboardPage";
import { HistoryPage } from "@/pages/HistoryPage";
import { NewResearchPage } from "@/pages/NewResearchPage";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { ClaimDetailTab } from "@/pages/research/ClaimDetailTab";
import { ClaimsTab } from "@/pages/research/ClaimsTab";
import { ConflictsTab } from "@/pages/research/ConflictsTab";
import { EvidenceTab } from "@/pages/research/EvidenceTab";
import { GapsTab } from "@/pages/research/GapsTab";
import { IntelligenceTab } from "@/pages/research/IntelligenceTab";
import { OverviewTab } from "@/pages/research/OverviewTab";
import { PlanTab } from "@/pages/research/PlanTab";
import { ProvenanceTab } from "@/pages/research/ProvenanceTab";
import { TimelineTab } from "@/pages/research/TimelineTab";
import { WorkspaceRoute } from "@/pages/research/WorkspaceRoute";
import { SettingsPage } from "@/pages/SettingsPage";
import { SourcesPage } from "@/pages/SourcesPage";
import { TrustPage } from "@/pages/TrustPage";

import { RequireAuth } from "./RequireAuth";
import { RouteErrorBoundary } from "./RouteErrorBoundary";

// The report viewer (Markdown + sanitizer) is split into its own chunk.
const ReportTab = lazy(() => import("@/pages/research/ReportTab"));

export function buildRoutes(root: ReactNode): RouteObject[] {
  return [
    {
      element: root,
      errorElement: <RouteErrorBoundary />,
      children: [
        { path: "sign-in/*", element: <SignInPage /> },
        { path: "sign-up/*", element: <SignUpPage /> },
        {
          element: <RequireAuth />,
          children: [
            {
              element: <AppShell />,
              children: [
                { index: true, element: <DashboardPage /> },
                { path: "research/new", element: <NewResearchPage /> },
                {
                  path: "research/:taskId",
                  element: <WorkspaceRoute />,
                  children: [
                    { index: true, element: <OverviewTab /> },
                    { path: "timeline", element: <TimelineTab /> },
                    { path: "plan", element: <PlanTab /> },
                    { path: "evidence", element: <EvidenceTab /> },
                    { path: "claims", element: <ClaimsTab /> },
                    { path: "claims/:claimId", element: <ClaimDetailTab /> },
                    { path: "conflicts", element: <ConflictsTab /> },
                    { path: "gaps", element: <GapsTab /> },
                    { path: "intelligence", element: <IntelligenceTab /> },
                    { path: "provenance", element: <ProvenanceTab /> },
                    {
                      path: "report",
                      element: (
                        <Suspense fallback={<LoadingState label="Loading report viewer" rows={8} />}>
                          <ReportTab />
                        </Suspense>
                      ),
                    },
                  ],
                },
                { path: "history", element: <HistoryPage /> },
                { path: "sources", element: <SourcesPage /> },
                { path: "analytics", element: <AnalyticsPage /> },
                { path: "trust", element: <TrustPage /> },
                { path: "settings", element: <SettingsPage /> },
                { path: "*", element: <NotFoundPage /> },
              ],
            },
          ],
        },
      ],
    },
  ];
}
