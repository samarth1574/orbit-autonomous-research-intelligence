/**
 * Browser storage, deliberately narrow:
 * - localStorage holds UI preferences only (theme, sidebar).
 * - sessionStorage (this tab only, cleared when it closes) holds the selected
 *   *development* identity, so a reload neither switches workspaces nor undoes
 *   a dev sign-out. A dev id is not a secret: the API accepts `X-Dev-User` only
 *   with APP_ENV=development|test and DEV_AUTH_ENABLED=true.
 * Never tokens or user data: Clerk manages its own session storage.
 */
export function readPreference(key: string): string | null {
  try {
    return window.localStorage.getItem(`orbit.${key}`);
  } catch {
    return null;
  }
}

export function writePreference(key: string, value: string): void {
  try {
    window.localStorage.setItem(`orbit.${key}`, value);
  } catch {
    // Storage may be unavailable (private mode); preferences are best-effort.
  }
}

export function readSessionValue(key: string): string | null {
  try {
    return window.sessionStorage.getItem(`orbit.${key}`);
  } catch {
    return null;
  }
}

export function writeSessionValue(key: string, value: string): void {
  try {
    window.sessionStorage.setItem(`orbit.${key}`, value);
  } catch {
    // Best-effort: without storage the selection lasts until the next reload.
  }
}
