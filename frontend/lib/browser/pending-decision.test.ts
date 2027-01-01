import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { parsePending, PENDING_MAX_AGE_MS, setPending, usePendingDecision } from "./pending-decision";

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

describe("when the browser will not store the decision", () => {
  const refuse = () => {
    throw new DOMException("The quota has been exceeded.", "QuotaExceededError");
  };
  const KEY = "alert-decision:42";

  it("remembers the new decision when only writing fails and reading still works", () => {
    const stored = { kind: "send", to: "hr@nimbara-systems.example", at: Date.now() };
    window.sessionStorage.setItem(KEY, JSON.stringify(stored));
    const { result } = renderHook(() => usePendingDecision(42));
    expect(result.current).toEqual(stored);

    const spy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(refuse);
    try {
      const repeat = { kind: "reject" as const, to: null, at: Date.now(), unconfirmed: true, message: "Saved." };
      act(() => setPending(42, repeat));
      expect(result.current).toEqual(repeat);
      // The older stored decision must not come back after a reload.
      expect(window.sessionStorage.getItem(KEY)).toBeNull();
    } finally {
      spy.mockRestore();
    }

    // Once storage works again it is used, and the copy kept for this visit is dropped.
    const next = { kind: "send" as const, to: null, at: Date.now() };
    act(() => setPending(42, next));
    expect(result.current).toEqual(next);
    expect(JSON.parse(window.sessionStorage.getItem(KEY) as string)).toEqual(next);
    act(() => setPending(42, null));
    expect(result.current).toBeNull();
  });

  it("forgets the decision when the stored copy cannot be removed", () => {
    const stored = { kind: "reject", to: null, at: Date.now(), unconfirmed: true };
    window.sessionStorage.setItem(KEY, JSON.stringify(stored));
    const { result } = renderHook(() => usePendingDecision(42));
    expect(result.current).toEqual(stored);

    const spy = vi.spyOn(Storage.prototype, "removeItem").mockImplementation(refuse);
    try {
      act(() => setPending(42, null));
      expect(result.current).toBeNull();
      expect(window.sessionStorage.getItem(KEY)).not.toBeNull();
    } finally {
      spy.mockRestore();
      setPending(42, null);
    }
  });
});
