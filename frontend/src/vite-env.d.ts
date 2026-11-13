/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** `clerk` or `dev`. Anything else renders the configuration-error screen. */
  readonly VITE_AUTH_MODE?: string;
  /** Clerk publishable key (public by design). Required when VITE_AUTH_MODE=clerk. */
  readonly VITE_CLERK_PUBLISHABLE_KEY?: string;
  /** ORBIT API origin, e.g. http://localhost:8000. */
  readonly VITE_API_BASE_URL?: string;
  /** Comma-separated development identities offered by the dev user switcher. */
  readonly VITE_DEV_USERS?: string;
  /** Client-side upload size check; must match the backend MAX_UPLOAD_MB. */
  readonly VITE_MAX_UPLOAD_MB?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
