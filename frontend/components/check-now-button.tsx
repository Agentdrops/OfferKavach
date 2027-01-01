"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Icon, Spinner } from "@/components/icons";
import type { Id } from "@/lib/api/types";
import { errorMessage, send } from "@/lib/browser/request";

/** Asks for a fresh check of one company, then keeps the page up to date while it runs. */
export function CheckNowButton({
  companyId,
  alreadyChecking,
  refreshMs = 5000,
  refreshForMs = 120_000,
}: {
  companyId: Id;
  alreadyChecking: boolean;
  refreshMs?: number;
  refreshForMs?: number;
}) {
  const router = useRouter();
  // "started": the request was accepted, but the page has not shown the check yet.
  // "running": the refreshed page has shown the check in progress.
  const [phase, setPhase] = useState<"idle" | "sending" | "started" | "running">("idle");
  const [error, setError] = useState<string | null>(null);

  // Follow what the refreshed page reports, so the button frees up when the check is done.
  if (phase === "started" && alreadyChecking) setPhase("running");
  else if (phase === "running" && !alreadyChecking) setPhase("idle");

  const waiting = phase === "started" || phase === "running";
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(() => router.refresh(), refreshMs);
    // If the page never shows the check (it finished between two refreshes), stop waiting.
    const stop = setTimeout(() => setPhase("idle"), refreshForMs);
    return () => {
      clearInterval(timer);
      clearTimeout(stop);
    };
  }, [waiting, refreshMs, refreshForMs, router]);

  async function start() {
    setPhase("sending");
    setError(null);
    try {
      await send("POST", `/api/companies/${encodeURIComponent(String(companyId))}/investigate`);
      setPhase("started");
      router.refresh();
    } catch (caught) {
      setError(errorMessage(caught));
      setPhase("idle");
    }
  }

  const checking = alreadyChecking || waiting;

  return (
    <div>
      <button type="button" onClick={start} disabled={phase === "sending" || checking} className="btn btn-secondary">
        {phase === "sending" || checking ? <Spinner className="size-4" /> : <Icon name="refresh" className="size-4" />}
        {checking ? "Checking now…" : phase === "sending" ? "Starting…" : "Check now"}
      </button>
      <p role="status" className="mt-1 text-sm text-slate-700">
        {checking ? "A fresh check is running. It usually takes a few minutes. New findings will appear on this page." : ""}
      </p>
      {error ? (
        <p role="alert" className="mt-1 text-sm font-medium text-red-800">
          {error}
        </p>
      ) : null}
    </div>
  );
}
