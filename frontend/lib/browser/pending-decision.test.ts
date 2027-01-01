import { describe, expect, it } from "vitest";
import { parsePending, PENDING_MAX_AGE_MS } from "./pending-decision";

const NOW = Date.parse("2027-01-01T06:00:00Z");
const old = NOW - PENDING_MAX_AGE_MS - 1;

describe("the remembered decision", () => {
  it("forgets a decision in progress after a while", () => {
    expect(parsePending(JSON.stringify({ kind: "send", to: "hr@nimbara-systems.example", at: NOW - 1000 }), NOW)).toEqual({
      kind: "send",
      to: "hr@nimbara-systems.example",
      at: NOW - 1000,
    });
    expect(parsePending(JSON.stringify({ kind: "reject", to: null, at: old }), NOW)).toBeNull();
  });

  it("keeps a step that still has to be repeated, however old", () => {
    expect(parsePending(JSON.stringify({ kind: "reject", to: null, at: old, unconfirmed: true, message: "Saved." }), NOW)).toEqual({
      kind: "reject",
      to: null,
      at: old,
      unconfirmed: true,
      message: "Saved.",
    });
    expect(parsePending(JSON.stringify({ kind: "dismiss", to: null, at: old, unconfirmed: true }), NOW)).toEqual({
      kind: "dismiss",
      to: null,
      at: old,
      unconfirmed: true,
    });
  });

  it("ignores anything it does not understand", () => {
    expect(parsePending(null, NOW)).toBeNull();
    expect(parsePending("not json", NOW)).toBeNull();
    expect(parsePending(JSON.stringify({ kind: "approve", at: NOW }), NOW)).toBeNull();
    expect(parsePending(JSON.stringify({ kind: "dismiss", to: null, at: NOW }), NOW)).toBeNull();
    expect(parsePending(JSON.stringify({ kind: "send", at: NOW, unconfirmed: "yes", message: 4 }), NOW)).toEqual({ kind: "send", to: null, at: NOW });
  });
});
