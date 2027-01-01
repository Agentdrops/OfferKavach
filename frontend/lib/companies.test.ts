import { describe, expect, it } from "vitest";
import type { CompanySummary } from "@/lib/api/types";
import { isSortKey, sortCompanies, SORTS } from "./companies";

const company = (id: number, name: string, extra: Partial<CompanySummary> = {}): CompanySummary => ({
  id,
  name,
  domain: null,
  status: "no_warning_signs",
  status_reason: null,
  status_updated_at: null,
  students_total: 0,
  next_joining_date: null,
  open_alerts: 0,
  ...extra,
});

describe("isSortKey", () => {
  it("accepts every sort the dashboard offers", () => {
    for (const key of Object.keys(SORTS)) expect(isSortKey(key)).toBe(true);
  });

  it("refuses names that every object inherits", () => {
    for (const name of ["__proto__", "constructor", "toString", "hasOwnProperty", "valueOf"]) {
      expect(isSortKey(name)).toBe(false);
    }
  });

  it("refuses unknown and non-text values", () => {
    for (const value of ["", "newest", "URGENT", undefined, null, 3, ["name"]]) expect(isSortKey(value)).toBe(false);
  });
});

describe("sortCompanies", () => {
  const list = [
    company(1, "Beta", { students_total: 5, open_alerts: 1, status: "ask_hr" }),
    company(2, "alpha", { students_total: 9, status: "prepare_backup" }),
    company(3, "Gamma", { students_total: 2, open_alerts: 3 }),
  ];

  it("sorts by every key without changing the list it was given", () => {
    const before = list.map((c) => c.id);
    expect(sortCompanies(list, "name").map((c) => c.name)).toEqual(["alpha", "Beta", "Gamma"]);
    expect(sortCompanies(list, "students").map((c) => c.id)).toEqual([2, 1, 3]);
    expect(sortCompanies(list, "alerts").map((c) => c.id)).toEqual([3, 1, 2]);
    for (const key of Object.keys(SORTS)) {
      if (isSortKey(key)) expect(sortCompanies(list, key)).toHaveLength(3);
    }
    expect(list.map((c) => c.id)).toEqual(before);
  });

  it("falls back to the default order for a sort taken from the address bar that is not on the list", () => {
    // What the dashboard page does with ?sort=__proto__
    const asked: unknown = "__proto__";
    const sort = isSortKey(asked) ? asked : "urgent";
    expect(() => sortCompanies(list, sort)).not.toThrow();
    expect(sort).toBe("urgent");
  });
});
