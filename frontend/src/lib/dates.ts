/**
 * Format an ISO YYYY-MM-DD date string with weekday and short month (e.g. "Fri 18 Dec").
 */
export function formatDateWithWeekday(isoDate: string): string {
  if (!isoDate) return "";
  const parts = isoDate.slice(0, 10).split("-").map(Number);
  if (parts.length !== 3 || parts.some((n) => Number.isNaN(n))) return isoDate;
  const [year, month, day] = parts;
  const dt = new Date(Date.UTC(year, month - 1, day));
  const wd = dt.toLocaleDateString("en-US", { weekday: "short", timeZone: "UTC" });
  const mo = dt.toLocaleDateString("en-US", { month: "short", timeZone: "UTC" });
  return `${wd} ${day} ${mo}`;
}

/**
 * Format a stay range with weekdays and night count (e.g. "Fri 18 Dec to Sun 20 Dec, 2 nights").
 */
export function formatStayRange(checkIn: string, checkOut: string, nights: number): string {
  const n = `${nights} ${nights === 1 ? "night" : "nights"}`;
  return `${formatDateWithWeekday(checkIn)} to ${formatDateWithWeekday(checkOut)}, ${n}`;
}
