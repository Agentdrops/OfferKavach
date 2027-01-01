import { describe, expect, it } from "vitest";
import { ALERT_STATES, SIGNAL_TYPES, STATUSES } from "@/lib/api/types";
import { sortCompanies } from "@/lib/companies";
import type { CompanySummary } from "@/lib/api/types";
import { isExpired, safeNextPath, tokenExpiry } from "@/lib/session-token";
import {
  ALERT_STATE_INFO,
  alertStateInfo,
  NOT_A_GUARANTEE,
  outcomeLabel,
  safeHref,
  savedCopyHref,
  SIGNAL_LABELS,
  signalLabel,
  STATUS_INFO,
  STATUS_ORDER,
  statusInfo,
  statusLabel,
  studentCount,
} from "./status";

describe("status presentation", () => {
  it("uses the four agreed labels", () => {
    expect(statusLabel("no_warning_signs")).toBe("No warning signs");
    expect(statusLabel("ask_hr")).toBe("Ask HR");
    expect(statusLabel("prepare_backup")).toBe("Prepare backup");
    expect(statusLabel("not_enough_info")).toBe("Not enough information");
  });

  it("gives every status its own icon, so colour is never the only signal", () => {
    const icons = STATUSES.map((status) => STATUS_INFO[status].icon);
    expect(new Set(icons).size).toBe(STATUSES.length);
    for (const status of STATUSES) {
      expect(STATUS_INFO[status].label).not.toBe("");
      expect(STATUS_INFO[status].meaning).not.toBe("");
    }
  });

  it("says 'not a guarantee' on green and only on green", () => {
    expect(STATUS_INFO.no_warning_signs.note).toBe(NOT_A_GUARANTEE);
    expect(STATUS_INFO.ask_hr.note).toBeNull();
    expect(STATUS_INFO.prepare_backup.note).toBeNull();
    expect(STATUS_INFO.not_enough_info.note).toBeNull();
  });

  it("orders statuses from most to least urgent", () => {
    expect(STATUS_ORDER).toEqual(["prepare_backup", "ask_hr", "not_enough_info", "no_warning_signs"]);
  });

  it("never shows an unknown status as safe", () => {
    expect(statusInfo("something_new").label).toBe("Not enough information");
    expect(statusInfo(null).label).toBe("Not enough information");
  });
});

describe("other labels", () => {
  it("covers every alert state and signal type from the contract", () => {
    for (const state of ALERT_STATES) expect(ALERT_STATE_INFO[state].label).not.toBe("");
    for (const signal of SIGNAL_TYPES) expect(SIGNAL_LABELS[signal]).not.toBe("");
  });

  it("marks only 'awaiting review' as needing the officer", () => {
    expect(ALERT_STATES.filter((state) => ALERT_STATE_INFO[state].open)).toEqual(["awaiting_review"]);
    expect(alertStateInfo("awaiting_review").label).toBe("Needs your review");
    expect(alertStateInfo("mystery").label).toBe("Checking");
  });

  it("avoids internal words in what the officer reads", () => {
    const words = [
      ...Object.values(STATUS_INFO).flatMap((info) => [info.label, info.meaning, info.action]),
      ...Object.values(ALERT_STATE_INFO).flatMap((info) => [info.label, info.description]),
      ...Object.values(SIGNAL_LABELS),
    ].join(" ");
    expect(words).not.toMatch(/\b(agent|thread|job|queue|webhook|worker)\b/i);
  });

  it("labels signals, outcomes and student counts", () => {
    expect(signalLabel("offer_revoked")).toBe("Offers withdrawn");
    expect(signalLabel("brand_new_signal")).toBe("Other");
    expect(outcomeLabel("honoured")).toBe("Honoured");
    expect(outcomeLabel(null)).toBe("Not recorded yet");
    expect(studentCount(1)).toBe("1 student");
    expect(studentCount(24)).toBe("24 students");
  });

  it("only links to http and https addresses", () => {
    expect(safeHref("https://news.example/a?b=1")).toBe("https://news.example/a?b=1");
    expect(safeHref("http://news.example/")).toBe("http://news.example/");
    expect(safeHref("javascript:alert(1)")).toBeNull();
    expect(safeHref("data:text/html,hi")).toBeNull();
    expect(safeHref("/relative/path")).toBeNull();
    expect(safeHref(null)).toBeNull();
  });

  it("routes the backend's own saved-copy path through this app and nothing else", () => {
    expect(savedCopyHref("/api/v1/evidence/ab12/snapshot")).toBe("/api/evidence/ab12/snapshot");
    expect(savedCopyHref("https://copies.example/a.html")).toBe("https://copies.example/a.html");
    expect(savedCopyHref("/api/v1/evidence/../auth/me")).toBeNull();
    expect(savedCopyHref("file:///data/a.md")).toBeNull();
    expect(savedCopyHref(null)).toBeNull();
  });
});

describe("sortCompanies", () => {
  const company = (over: Partial<CompanySummary>): CompanySummary => ({
    id: 1,
    name: "A",
    domain: null,
    status: "no_warning_signs",
    status_reason: null,
    status_updated_at: null,
    students_total: 0,
    next_joining_date: null,
    open_alerts: 0,
    ...over,
  });
  const list = [
    company({ id: 1, name: "Calm Co", status: "no_warning_signs", students_total: 30, next_joining_date: "2027-02-01" }),
    company({ id: 2, name: "Red Co", status: "prepare_backup", students_total: 5, next_joining_date: "2027-05-01" }),
    company({ id: 3, name: "Amber Co", status: "ask_hr", students_total: 9, next_joining_date: null, open_alerts: 2 }),
    company({ id: 4, name: "Blank Co", status: "not_enough_info", students_total: 9, next_joining_date: "2027-01-10" }),
  ];
  const names = (sort: Parameters<typeof sortCompanies>[1]) => sortCompanies(list, sort).map((c) => c.name);

  it("sorts by urgency, joining date, students, alerts and name", () => {
    expect(names("urgent")).toEqual(["Red Co", "Amber Co", "Blank Co", "Calm Co"]);
    expect(names("joining")).toEqual(["Blank Co", "Calm Co", "Red Co", "Amber Co"]);
    expect(names("students")).toEqual(["Calm Co", "Blank Co", "Amber Co", "Red Co"]);
    expect(names("alerts")[0]).toBe("Amber Co");
    expect(names("name")).toEqual(["Amber Co", "Blank Co", "Calm Co", "Red Co"]);
  });

  it("does not change the list it was given", () => {
    sortCompanies(list, "name");
    expect(list[0]?.name).toBe("Calm Co");
  });
});

describe("session helpers", () => {
  const jwt = (payload: object) => `x.${btoa(JSON.stringify(payload)).replace(/=+$/, "")}.y`;

  it("reads the expiry from a token", () => {
    expect(tokenExpiry(jwt({ exp: 1_800_000_000 }))).toBe(1_800_000_000);
    expect(tokenExpiry("not-a-jwt")).toBeNull();
    expect(tokenExpiry(jwt({ sub: "1" }))).toBeNull();
  });

  it("treats only tokens with a past expiry as expired", () => {
    const now = 1_800_000_000_000;
    expect(isExpired(jwt({ exp: 1_799_999_999 }), now)).toBe(true);
    expect(isExpired(jwt({ exp: 1_800_000_001 }), now)).toBe(false);
    expect(isExpired("opaque-token", now)).toBe(false);
  });

  it("only redirects to pages on this site after sign-in", () => {
    expect(safeNextPath("/alerts/12")).toBe("/alerts/12");
    expect(safeNextPath("/?status=ask_hr")).toBe("/?status=ask_hr");
    expect(safeNextPath("//evil.example")).toBe("/");
    expect(safeNextPath("https://evil.example")).toBe("/");
    expect(safeNextPath("/\\evil.example")).toBe("/");
    expect(safeNextPath("/login")).toBe("/");
    expect(safeNextPath("/api/auth/logout")).toBe("/");
    expect(safeNextPath(undefined)).toBe("/");
  });

  it("refuses paths a browser would read as another site", () => {
    // Browsers drop tabs and line breaks from a URL, so each of these becomes "//evil.example".
    for (const hidden of ["\t", "\n", "\r", "\r\n"]) {
      expect(safeNextPath(`/${hidden}/evil.example`)).toBe("/");
      expect(safeNextPath(`/${hidden}\\evil.example`)).toBe("/");
    }
    // Every other control character is refused as well, wherever it sits.
    for (let code = 0; code <= 0x1f; code += 1) {
      expect(safeNextPath(`/alerts${String.fromCharCode(code)}/12`)).toBe("/");
    }
    expect(safeNextPath("/alerts\u007f/12")).toBe("/");
    expect(safeNextPath("/alerts\\12")).toBe("/");
    // Dot segments that collapse into "//host", or into a page that must not be the target.
    expect(safeNextPath("/.//evil.example")).toBe("/");
    expect(safeNextPath("/alerts/..//evil.example")).toBe("/");
    expect(safeNextPath("/./login")).toBe("/");
    expect(safeNextPath("/%2e/api/auth/logout")).toBe("/");
    expect(safeNextPath(" /alerts")).toBe("/");
  });

  it("keeps ordinary paths exactly as they were asked for", () => {
    expect(safeNextPath("/companies/7?tab=offers#evidence")).toBe("/companies/7?tab=offers#evidence");
    expect(safeNextPath("/alerts?state=awaiting_review&q=a%20b")).toBe("/alerts?state=awaiting_review&q=a%20b");
    expect(safeNextPath("/account")).toBe("/account");
  });
});
