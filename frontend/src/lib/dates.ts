const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

/** Local calendar date → ISO instant (start or end of that day in the user's time zone). */
export function dateBoundary(date: string | null, end: boolean): string | undefined {
  if (!date || !DATE_PATTERN.test(date)) return undefined;
  const instant = new Date(`${date}T${end ? "23:59:59.999" : "00:00:00"}`);
  return Number.isNaN(instant.getTime()) ? undefined : instant.toISOString();
}
