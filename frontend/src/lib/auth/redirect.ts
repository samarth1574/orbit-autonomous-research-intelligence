/**
 * The path to return to after sign-in. Only same-origin app paths are followed
 * (no open redirects: absolute URLs, `//host` and slash-backslash paths fall back to the
 * dashboard), and never the sign-in page itself.
 */
export function safeRedirectPath(value: string | null): string {
  if (!value?.startsWith("/") || value.startsWith("//") || value.startsWith("/\\")) return "/";
  if (value === "/sign-in" || value.startsWith("/sign-in/") || value.startsWith("/sign-in?")) return "/";
  return value;
}
