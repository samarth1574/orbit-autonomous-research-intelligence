/// <reference types="vitest/config" />
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath, URL } from "node:url";
import { defineConfig, loadEnv, type Plugin } from "vite";

/**
 * Decodes the Clerk Frontend API host from a publishable key
 * (`pk_test_<base64(host$)>`). Returns null when the key is absent or malformed.
 */
function clerkFrontendApiHost(publishableKey: string | undefined): string | null {
  const match = /^pk_(?:test|live)_([A-Za-z0-9+/=_-]+)$/.exec(publishableKey ?? "");
  const encoded = match?.[1];
  if (!encoded) return null;
  const decoded = Buffer.from(encoded, "base64").toString("utf8").replace(/\$$/, "");
  return /^[a-z0-9.-]+$/i.test(decoded) ? decoded : null;
}

function originOf(value: string | undefined, fallback: string): string {
  try {
    return new URL(value ?? fallback).origin;
  } catch {
    return new URL(fallback).origin;
  }
}

/**
 * Injects a Content-Security-Policy meta tag into production builds
 * (docs/security-model.md §7.11). Dev builds skip it because Vite's HMR
 * client needs inline scripts. Hosting should also send the policy as a header
 * (meta tags cannot express `frame-ancestors`).
 */
function contentSecurityPolicy(env: Record<string, string>): Plugin {
  const apiOrigin = originOf(env.VITE_API_BASE_URL, "http://localhost:8000");
  const clerkHost = env.VITE_AUTH_MODE === "clerk" ? clerkFrontendApiHost(env.VITE_CLERK_PUBLISHABLE_KEY) : null;
  const clerk = clerkHost ? `https://${clerkHost}` : "";
  const turnstile = clerkHost ? "https://challenges.cloudflare.com" : "";
  const directives = [
    "default-src 'self'",
    `script-src 'self' ${clerk} ${turnstile}`,
    // Radix (scroll lock) and Clerk inject <style> elements at runtime.
    "style-src 'self' 'unsafe-inline'",
    `img-src 'self' data: blob: ${clerkHost ? "https://img.clerk.com" : ""}`,
    "font-src 'self'",
    `connect-src 'self' ${apiOrigin} ${clerk}`,
    `frame-src ${turnstile || "'none'"}`,
    "worker-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
  ].map((directive) => directive.replace(/\s+/g, " ").trim());
  return {
    name: "orbit-csp",
    apply: "build",
    transformIndexHtml() {
      return [
        {
          tag: "meta",
          attrs: { "http-equiv": "Content-Security-Policy", content: directives.join("; ") },
          injectTo: "head-prepend",
        },
      ];
    },
  };
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "VITE_");
  return {
    plugins: [react(), tailwindcss(), contentSecurityPolicy(env)],
    resolve: {
      alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
    },
    server: { port: 5173, strictPort: true },
    preview: { port: 4173, strictPort: true },
    build: {
      sourcemap: false,
      target: "es2023",
      rolldownOptions: {
        output: {
          // Stable vendor chunks: better long-term caching than one large bundle.
          codeSplitting: {
            groups: [
              { name: "react", test: /node_modules[\\/](?:\.pnpm[\\/][^\\/]+[\\/]node_modules[\\/])?(?:react|react-dom|scheduler)[\\/]/, priority: 30 },
              { name: "router", test: /node_modules[\\/].*react-router/, priority: 25 },
              { name: "data", test: /node_modules[\\/].*(?:@tanstack|zod|react-hook-form|@hookform)/, priority: 20 },
              { name: "ui", test: /node_modules[\\/].*(?:@radix-ui|radix-ui|@floating-ui|react-remove-scroll|lucide-react|tailwind-merge)/, priority: 15 },
            ],
          },
        },
      },
    },
    test: {
      environment: "jsdom",
      setupFiles: ["./src/test/setup.ts"],
      include: ["src/**/*.test.{ts,tsx}"],
      css: false,
      restoreMocks: true,
      unstubGlobals: true,
      unstubEnvs: true,
    },
  };
});
