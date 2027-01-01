import { describe, expect, it } from "vitest";
import { dateSortKey, daysUntil, formatDate, formatDateTime, machineDate, relativeDays } from "./date";

describe("formatDate", () => {
  it("shows a date as day, short month, year", () => {
    expect(formatDate("2027-06-14")).toBe("14 Jun 2027");
    expect(formatDate("2027-01-01")).toBe("1 Jan 2027");
    expect(formatDate("2026-12-31")).toBe("31 Dec 2026");
  });

  it("uses Sep, not Sept", () => {
    expect(formatDate("2027-09-05")).toBe("5 Sep 2027");
  });

  it("does not shift date-only values across time zones", () => {
    expect(formatDate("2027-06-14", { timeZone: "America/Los_Angeles" })).toBe("14 Jun 2027");
    expect(formatDate("2027-06-14", { timeZone: "Pacific/Auckland" })).toBe("14 Jun 2027");
  });

  it("shows timestamps on the India calendar day by default", () => {
    // 20:00 UTC is 01:30 the next day in India.
    expect(formatDate("2027-06-14T20:00:00Z")).toBe("15 Jun 2027");
    expect(formatDate("2027-06-14T20:00:00Z", { timeZone: "UTC" })).toBe("14 Jun 2027");
    expect(formatDate(new Date("2027-06-14T10:00:00Z"))).toBe("14 Jun 2027");
  });

  it("gives the fallback for missing or impossible dates", () => {
    expect(formatDate(null)).toBe("Not set");
    expect(formatDate(undefined)).toBe("Not set");
    expect(formatDate("")).toBe("Not set");
    expect(formatDate("not a date")).toBe("Not set");
    expect(formatDate("2027-02-31")).toBe("Not set");
    expect(formatDate(null, { fallback: "None" })).toBe("None");
  });
});

describe("formatDateTime", () => {
  it("adds the time in India time", () => {
    expect(formatDateTime("2027-01-01T04:00:00Z")).toBe("1 Jan 2027, 9:30 am");
    expect(formatDateTime("2027-01-01T07:05:00Z")).toBe("1 Jan 2027, 12:35 pm");
    expect(formatDateTime("2027-01-01T18:30:00Z")).toBe("2 Jan 2027, 12:00 am");
  });

  it("shows only the date for date-only values, and the fallback for bad ones", () => {
    expect(formatDateTime("2027-06-14")).toBe("14 Jun 2027");
    expect(formatDateTime("nope")).toBe("Not set");
    expect(formatDateTime(null, { fallback: "Never" })).toBe("Never");
  });
});

describe("daysUntil and relativeDays", () => {
  const now = new Date("2027-01-01T06:00:00Z"); // 11:30 am on 1 Jan in India

  it("counts whole calendar days", () => {
    expect(daysUntil("2027-01-01", now)).toBe(0);
    expect(daysUntil("2027-01-02", now)).toBe(1);
    expect(daysUntil("2027-01-13", now)).toBe(12);
    expect(daysUntil("2026-12-29", now)).toBe(-3);
    expect(daysUntil(null, now)).toBeNull();
  });

  it("uses the India calendar day for 'today'", () => {
    // 19:00 UTC on 31 Dec is already 1 Jan in India.
    expect(daysUntil("2027-01-01", new Date("2026-12-31T19:00:00Z"))).toBe(0);
  });

  it("describes the gap in words", () => {
    expect(relativeDays("2027-01-01", now)).toBe("today");
    expect(relativeDays("2027-01-02", now)).toBe("tomorrow");
    expect(relativeDays("2026-12-31", now)).toBe("yesterday");
    expect(relativeDays("2027-01-13", now)).toBe("in 12 days");
    expect(relativeDays("2026-12-29", now)).toBe("3 days ago");
    expect(relativeDays("", now)).toBeNull();
  });
});

describe("machineDate and dateSortKey", () => {
  it("gives a value for <time dateTime>", () => {
    expect(machineDate("2027-06-14")).toBe("2027-06-14");
    expect(machineDate("2027-06-14T10:00:00Z")).toBe("2027-06-14T10:00:00.000Z");
    expect(machineDate("2027-13-40")).toBeUndefined();
    expect(machineDate(null)).toBeUndefined();
  });

  it("sorts missing dates last", () => {
    const dates = ["2027-03-01", null, "2027-01-15"];
    expect([...dates].sort((a, b) => dateSortKey(a) - dateSortKey(b))).toEqual(["2027-01-15", "2027-03-01", null]);
  });
});
