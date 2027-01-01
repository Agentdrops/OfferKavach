/**
 * Dates are shown the way a placement office writes them: 14 Jun 2027.
 * Times are shown in one fixed zone so the server and the browser agree.
 */

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"] as const;

export const DEFAULT_TIME_ZONE = "Asia/Kolkata";

const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;

interface Ymd {
  year: number;
  month: number; // 1 to 12
  day: number;
}

function isRealDate({ year, month, day }: Ymd): boolean {
  const check = new Date(Date.UTC(year, month - 1, day));
  return check.getUTCFullYear() === year && check.getUTCMonth() === month - 1 && check.getUTCDate() === day;
}

function zoneParts(instant: Date, timeZone: string): Ymd & { hour: number; minute: number } {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone,
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "numeric",
    minute: "numeric",
    hourCycle: "h23",
  }).formatToParts(instant);
  const get = (type: Intl.DateTimeFormatPartTypes) => Number(parts.find((part) => part.type === type)?.value ?? "0");
  return { year: get("year"), month: get("month"), day: get("day"), hour: get("hour"), minute: get("minute") };
}

/** Calendar day of a date string. Date-only values are never shifted by time zone. */
function toYmd(value: string | Date | null | undefined, timeZone: string): Ymd | null {
  if (value === null || value === undefined || value === "") return null;
  if (typeof value === "string") {
    const match = DATE_ONLY.exec(value.trim());
    if (match) {
      const ymd = { year: Number(match[1]), month: Number(match[2]), day: Number(match[3]) };
      return isRealDate(ymd) ? ymd : null;
    }
  }
  const instant = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(instant.getTime())) return null;
  return zoneParts(instant, timeZone);
}

function renderYmd({ year, month, day }: Ymd): string {
  return `${day} ${MONTHS[month - 1]} ${year}`;
}

/** "2027-06-14" or "2027-06-14T10:00:00Z" becomes "14 Jun 2027". Missing or bad input gives the fallback. */
export function formatDate(
  value: string | Date | null | undefined,
  options: { fallback?: string; timeZone?: string } = {},
): string {
  const ymd = toYmd(value, options.timeZone ?? DEFAULT_TIME_ZONE);
  return ymd ? renderYmd(ymd) : (options.fallback ?? "Not set");
}

/** "2027-01-01T04:00:00Z" becomes "1 Jan 2027, 9:30 am" (India time by default). */
export function formatDateTime(
  value: string | Date | null | undefined,
  options: { fallback?: string; timeZone?: string } = {},
): string {
  const fallback = options.fallback ?? "Not set";
  if (value === null || value === undefined || value === "") return fallback;
  if (typeof value === "string" && DATE_ONLY.test(value.trim())) return formatDate(value, options);
  const instant = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(instant.getTime())) return fallback;
  const parts = zoneParts(instant, options.timeZone ?? DEFAULT_TIME_ZONE);
  const hour12 = parts.hour % 12 === 0 ? 12 : parts.hour % 12;
  const minute = String(parts.minute).padStart(2, "0");
  return `${renderYmd(parts)}, ${hour12}:${minute} ${parts.hour < 12 ? "am" : "pm"}`;
}

/** Whole calendar days from today to the date. Negative when the date has passed. */
export function daysUntil(
  value: string | Date | null | undefined,
  now: Date = new Date(),
  timeZone: string = DEFAULT_TIME_ZONE,
): number | null {
  const target = toYmd(value, timeZone);
  if (!target) return null;
  const today = zoneParts(now, timeZone);
  const ms = Date.UTC(target.year, target.month - 1, target.day) - Date.UTC(today.year, today.month - 1, today.day);
  return Math.round(ms / 86_400_000);
}

/** "today", "tomorrow", "in 12 days", "3 days ago". Null when there is no date. */
export function relativeDays(
  value: string | Date | null | undefined,
  now: Date = new Date(),
  timeZone: string = DEFAULT_TIME_ZONE,
): string | null {
  const days = daysUntil(value, now, timeZone);
  if (days === null) return null;
  if (days === 0) return "today";
  if (days === 1) return "tomorrow";
  if (days === -1) return "yesterday";
  return days > 0 ? `in ${days} days` : `${-days} days ago`;
}

/** Value for a `<time dateTime>` attribute, or undefined when the input is not a date. */
export function machineDate(value: string | null | undefined): string | undefined {
  if (!value) return undefined;
  const trimmed = value.trim();
  if (DATE_ONLY.test(trimmed)) return toYmd(trimmed, DEFAULT_TIME_ZONE) ? trimmed : undefined;
  const instant = new Date(trimmed);
  return Number.isNaN(instant.getTime()) ? undefined : instant.toISOString();
}

/** Sort key for dates where "no date" sorts last. */
export function dateSortKey(value: string | null | undefined): number {
  const ymd = toYmd(value, DEFAULT_TIME_ZONE);
  return ymd ? Date.UTC(ymd.year, ymd.month - 1, ymd.day) : Number.POSITIVE_INFINITY;
}
