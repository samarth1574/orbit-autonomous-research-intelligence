const dateTimeFormat = new Intl.DateTimeFormat(undefined, {
  year: "numeric",
  month: "short",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});
const dateFormat = new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short", day: "numeric" });
const shortDateFormat = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", timeZone: "UTC" });
const timeFormat = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const numberFormat = new Intl.NumberFormat();
const compactFormat = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });
const relativeFormat = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });

function toDate(value: string | null | undefined): Date | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

export function formatDateTime(value: string | null | undefined, fallback = "—"): string {
  const date = toDate(value);
  return date ? dateTimeFormat.format(date) : fallback;
}

export function formatDate(value: string | null | undefined, fallback = "—"): string {
  const date = toDate(value);
  return date ? dateFormat.format(date) : fallback;
}

/** Formats a `YYYY-MM-DD` calendar date (UTC) as e.g. "Nov 13". */
export function formatShortDate(value: string): string {
  const date = toDate(value.length === 10 ? `${value}T00:00:00Z` : value);
  return date ? shortDateFormat.format(date) : value;
}

export function formatTime(value: string | null | undefined, fallback = "—"): string {
  const date = toDate(value);
  return date ? timeFormat.format(date) : fallback;
}

export function formatRelative(value: string | null | undefined, now: number = Date.now()): string {
  const date = toDate(value);
  if (!date) return "—";
  const seconds = Math.round((date.getTime() - now) / 1000);
  const abs = Math.abs(seconds);
  if (abs < 45) return "just now";
  if (abs < 3600) return relativeFormat.format(Math.round(seconds / 60), "minute");
  if (abs < 86_400) return relativeFormat.format(Math.round(seconds / 3600), "hour");
  if (abs < 86_400 * 30) return relativeFormat.format(Math.round(seconds / 86_400), "day");
  return formatDate(value);
}

export function formatDuration(totalSeconds: number | null | undefined): string {
  if (totalSeconds === null || totalSeconds === undefined || !Number.isFinite(totalSeconds)) return "—";
  const seconds = Math.max(0, Math.round(totalSeconds));
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  if (minutes < 60) return rest ? `${minutes}m ${rest}s` : `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  return `${hours}h ${minutes % 60}m`;
}

export function durationBetween(start: string | null | undefined, end: string | null | undefined): number | null {
  const a = toDate(start);
  const b = toDate(end);
  if (!a || !b) return null;
  return Math.max(0, (b.getTime() - a.getTime()) / 1000);
}

export function formatNumber(value: number | null | undefined, fallback = "—"): string {
  return value === null || value === undefined || !Number.isFinite(value) ? fallback : numberFormat.format(value);
}

export function formatCompact(value: number | null | undefined, fallback = "—"): string {
  return value === null || value === undefined || !Number.isFinite(value) ? fallback : compactFormat.format(value);
}

/** Formats a ratio in [0, 1] as a percentage. */
export function formatPercent(ratio: number | null | undefined, digits = 0, fallback = "—"): string {
  if (ratio === null || ratio === undefined || !Number.isFinite(ratio)) return fallback;
  return `${(ratio * 100).toFixed(digits)}%`;
}

export function formatScore(value: number | null | undefined, fallback = "—"): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return fallback;
  return value.toFixed(2);
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes)) return "—";
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(value < 10 ? 1 : 0)} ${units[unit] ?? "GB"}`;
}

const ACRONYMS = new Set(["mrr", "ndcg", "url", "urls", "id", "ids", "api", "llm", "kb", "e2e", "doi", "pdf", "docx", "ssrf"]);

/** `budget_exhausted:max_tool_calls` → `Budget exhausted: max tool calls`. */
export function humanize(value: string | null | undefined): string {
  if (!value) return "—";
  const text = value
    .replace(/[_.]+/g, " ")
    .replace(/:/g, ": ")
    .replace(/\s+/g, " ")
    .trim()
    .split(" ")
    .map((word) => (ACRONYMS.has(word.toLowerCase()) ? word.toUpperCase() : word))
    .join(" ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function shortId(id: string | null | undefined): string {
  if (!id) return "—";
  return id.length > 8 ? id.slice(0, 8) : id;
}

export function pluralize(count: number, singular: string, plural = `${singular}s`): string {
  return `${formatNumber(count)} ${count === 1 ? singular : plural}`;
}
