"use client";

import { useSyncExternalStore } from "react";
import type { Id } from "@/lib/api/types";

/**
 * After the officer decides, the backend acts a little later, and until then
 * the alert still reads "awaiting review". This remembers, for this browser
 * tab, that a decision was already made, so a reload does not offer the
 * buttons again.
 */
export interface PendingDecision {
  kind: "send" | "reject";
  /** Address the email is going to, for the "sending" message. */
  to: string | null;
  /** When the decision was made, in milliseconds. */
  at: number;
}

/** After this long we stop assuming the decision is still being carried out. */
export const PENDING_MAX_AGE_MS = 15 * 60 * 1000;

const key = (alertId: Id) => `alert-decision:${alertId}`;
const listeners = new Set<() => void>();

function readRaw(alertId: Id): string | null {
  try {
    return window.sessionStorage.getItem(key(alertId));
  } catch {
    return null;
  }
}

export function parsePending(raw: string | null, now: number = Date.now()): PendingDecision | null {
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as Partial<PendingDecision>;
    if ((value.kind !== "send" && value.kind !== "reject") || typeof value.at !== "number") return null;
    if (now - value.at > PENDING_MAX_AGE_MS) return null;
    return { kind: value.kind, to: typeof value.to === "string" ? value.to : null, at: value.at };
  } catch {
    return null;
  }
}

export function setPending(alertId: Id, decision: PendingDecision | null): void {
  try {
    if (decision) window.sessionStorage.setItem(key(alertId), JSON.stringify(decision));
    else window.sessionStorage.removeItem(key(alertId));
  } catch {
    // Private browsing can block storage. The page still works for this visit.
  }
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The remembered decision for this alert, or null. Null while rendering on the server. */
export function usePendingDecision(alertId: Id): PendingDecision | null {
  const raw = useSyncExternalStore(
    subscribe,
    () => readRaw(alertId),
    () => null,
  );
  return parsePending(raw);
}
