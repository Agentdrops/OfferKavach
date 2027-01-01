"use client";

import { useSyncExternalStore } from "react";
import type { Id } from "@/lib/api/types";

/**
 * After the officer decides, the backend acts a little later, and until then
 * the alert still reads "awaiting review". This remembers, for this browser
 * tab, that a decision was already made, so a reload does not offer the
 * buttons again.
 *
 * It also remembers a decision or a dismissal that the backend saved but could
 * not confirm as started, so the officer can repeat that same step, also after
 * a reload.
 */
export interface PendingDecision {
  kind: "send" | "reject" | "dismiss";
  /** Address the email is going to, for the "sending" message. */
  to: string | null;
  /** When the decision was made, in milliseconds. */
  at: number;
  /** True when the backend saved it but could not confirm that it was started. */
  unconfirmed?: boolean;
  /** What the backend said when it could not confirm it. */
  message?: string;
}

/** After this long we stop assuming the decision is still being carried out. */
export const PENDING_MAX_AGE_MS = 15 * 60 * 1000;

const key = (alertId: Id) => `alert-decision:${alertId}`;
const listeners = new Set<() => void>();
// Used when the browser refuses storage, so this visit still remembers. An entry here is newer
// than anything in storage, so it is read first. Null means "forgotten" when the stored copy
// could not be removed.
const fallback = new Map<string, string | null>();

function readRaw(alertId: Id): string | null {
  const name = key(alertId);
  if (fallback.has(name)) return fallback.get(name) ?? null;
  try {
    return window.sessionStorage.getItem(name);
  } catch {
    return null;
  }
}

export function parsePending(raw: string | null, now: number = Date.now()): PendingDecision | null {
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as Partial<PendingDecision>;
    if ((value.kind !== "send" && value.kind !== "reject" && value.kind !== "dismiss") || typeof value.at !== "number") return null;
    const unconfirmed = value.unconfirmed === true;
    // A dismissal is only remembered while it is unfinished.
    if (value.kind === "dismiss" && !unconfirmed) return null;
    // An unconfirmed step is kept until it goes through: forgetting it would leave the officer
    // with no way to repeat it.
    if (!unconfirmed && now - value.at > PENDING_MAX_AGE_MS) return null;
    const pending: PendingDecision = { kind: value.kind, to: typeof value.to === "string" ? value.to : null, at: value.at };
    if (unconfirmed) {
      pending.unconfirmed = true;
      if (typeof value.message === "string" && value.message) pending.message = value.message;
    }
    return pending;
  } catch {
    return null;
  }
}

export function setPending(alertId: Id, decision: PendingDecision | null): void {
  const name = key(alertId);
  const raw = decision ? JSON.stringify(decision) : null;
  try {
    if (raw) window.sessionStorage.setItem(name, raw);
    else window.sessionStorage.removeItem(name);
    fallback.delete(name);
  } catch {
    // Storage can be blocked (private browsing) or only refuse writes (it is full) while it
    // still answers reads. The page remembers for this visit, and that wins over what is stored.
    fallback.set(name, raw);
    if (raw) {
      try {
        // Do not let an older stored decision come back after a reload.
        window.sessionStorage.removeItem(name);
      } catch {
        // Nothing more can be done.
      }
    }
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
