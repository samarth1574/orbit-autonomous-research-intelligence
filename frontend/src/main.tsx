import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "./styles/globals.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider } from "react-router";

import { RootProviders } from "@/app/providers";
import { buildRoutes } from "@/app/routes";
import { readConfig } from "@/config/env";
import { applyTheme, readThemePreference, ThemeProvider } from "@/lib/theme";
import { ConfigErrorScreen } from "@/pages/ConfigErrorScreen";

applyTheme(readThemePreference());

const rootElement = document.getElementById("root");
if (!rootElement) throw new Error("Missing #root element");

const result = readConfig(import.meta.env);

createRoot(rootElement).render(
  <StrictMode>
    <ThemeProvider>
      {result.ok ? (
        <RouterProvider router={createBrowserRouter(buildRoutes(<RootProviders config={result.config} />))} />
      ) : (
        <ConfigErrorScreen problems={result.problems} />
      )}
    </ThemeProvider>
  </StrictMode>,
);
