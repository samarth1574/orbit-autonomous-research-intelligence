/**
 * UI preferences only (theme, sidebar). Never tokens, identities or user data:
 * those stay in memory (Clerk manages its own session storage).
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
