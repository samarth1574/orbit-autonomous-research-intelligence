import { createContext, use, useMemo, type ReactNode } from "react";

import type { AppConfig } from "@/config/env";
import { useAuth } from "@/lib/auth/context";

import { ApiClient } from "./client";
import { OrbitApi } from "./orbit";

export interface ApiContextValue {
  api: OrbitApi;
  config: AppConfig;
}

const ApiContext = createContext<ApiContextValue | null>(null);

/** Builds the single API client for the signed-in identity. */
export function ApiProvider({ config, children }: { config: AppConfig; children: ReactNode }) {
  const { getAuthHeaders } = useAuth();
  const value = useMemo<ApiContextValue>(
    () => ({ api: new OrbitApi(new ApiClient({ baseUrl: config.apiBaseUrl, getAuthHeaders })), config }),
    [config, getAuthHeaders],
  );
  return <ApiContext value={value}>{children}</ApiContext>;
}

/** For tests and stories: provide a prebuilt API. */
export function ApiContextProvider({ value, children }: { value: ApiContextValue; children: ReactNode }) {
  return <ApiContext value={value}>{children}</ApiContext>;
}

export function useApiContext(): ApiContextValue {
  const value = use(ApiContext);
  if (!value) throw new Error("useApi must be used inside <ApiProvider>.");
  return value;
}

export function useApi(): OrbitApi {
  return useApiContext().api;
}

export function useAppConfig(): AppConfig {
  return useApiContext().config;
}
