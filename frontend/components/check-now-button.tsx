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
  const [phase, setPhase] = useState<"idle" | "sending" | "started">("idle");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (phase !== "started") return;
    const timer = setInterval(() => router.refresh(), refreshMs);
    const stop = setTimeout(() => clearInterval(timer), refreshForMs);
    return () => {
      clearInterval(timer);
      clearTimeout(stop);
    };
  }, [phase, refreshMs, refreshForMs, router]);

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

  const checking = alreadyChecking || phase === "started";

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
