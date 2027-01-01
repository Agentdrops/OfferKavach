import type { CompanySummary } from "@/lib/api/types";
import { dateSortKey } from "@/lib/format/date";
import { statusInfo } from "@/lib/status";

export const SORTS = {
  urgent: "Most urgent first",
  joining: "Joining date, soonest first",
  students: "Students, most first",
  alerts: "Open alerts, most first",
  name: "Company name, A to Z",
} as const;
export type SortKey = keyof typeof SORTS;

export function isSortKey(value: unknown): value is SortKey {
  // Not `in`: that also accepts inherited names such as "__proto__" and "toString".
  return typeof value === "string" && Object.hasOwn(SORTS, value);
}

const byName = (a: CompanySummary, b: CompanySummary) => a.name.localeCompare(b.name, "en", { sensitivity: "base" });
const byJoining = (a: CompanySummary, b: CompanySummary) =>
  dateSortKey(a.next_joining_date) - dateSortKey(b.next_joining_date);

/** Returns a sorted copy. Ties fall back to joining date, then name, so the order is stable. */
export function sortCompanies(companies: readonly CompanySummary[], sort: SortKey): CompanySummary[] {
  const compare: Record<SortKey, (a: CompanySummary, b: CompanySummary) => number> = {
    urgent: (a, b) => statusInfo(a.status).urgency - statusInfo(b.status).urgency || b.open_alerts - a.open_alerts,
    joining: byJoining,
    students: (a, b) => b.students_total - a.students_total,
    alerts: (a, b) => b.open_alerts - a.open_alerts,
    name: byName,
  };
  return [...companies].sort((a, b) => compare[sort](a, b) || byJoining(a, b) || byName(a, b));
}
