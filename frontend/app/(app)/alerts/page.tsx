import type { Metadata } from "next";
import Link from "next/link";
import { AutoRefresh } from "@/components/auto-refresh";
import { AlertStateBadge } from "@/components/badges";
import { DateText, EmptyState, ErrorPanel, PageHeader } from "@/components/ui";
import type { AlertState } from "@/lib/api/types";
import { load } from "@/lib/server/api";
import { ALERT_STATE_INFO, isAlertState, studentCount } from "@/lib/status";

export const metadata: Metadata = { title: "Alerts" };

const FILTERS: AlertState[] = ["awaiting_review", "investigating", "email_sent", "rejected", "dismissed", "failed"];

type Search = Promise<Record<string, string | string[] | undefined>>;
const first = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value);
const hrefFor = (state: AlertState | null) => (state ? `/alerts?state=${state}` : "/alerts");

export default async function AlertsPage({ searchParams }: { searchParams: Search }) {
  const stateParam = first((await searchParams).state);
  const state = isAlertState(stateParam) ? stateParam : null;
  const result = await load((api) => api.listAlerts(state ? { state } : {}));
  const alerts = result.ok ? result.data : [];

  return (
    <>
      {alerts.some((alert) => alert.state === "investigating") ? <AutoRefresh everyMs={8000} /> : null}
      <PageHeader
        title="Alerts"
        intro="Each alert is something we noticed about a company. Review it, then decide whether to email the company."
      />

      <nav aria-label="Filter alerts" className="mb-4">
        <ul className="flex flex-wrap gap-2">
          {[null, ...FILTERS].map((key) => {
            const active = key === state;
            return (
              <li key={key ?? "all"}>
                <Link
                  href={hrefFor(key)}
                  aria-current={active ? "true" : undefined}
                  className={`inline-flex min-h-11 items-center rounded-full border px-3 text-sm font-semibold ${
                    active ? "border-brand-700 bg-brand-700 text-white" : "border-slate-400 bg-white text-slate-800 hover:bg-slate-100"
                  }`}
                >
                  {key ? ALERT_STATE_INFO[key].label : "All"}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>

      {!result.ok ? (
        <ErrorPanel message={result.message} retryHref={hrefFor(state)} />
      ) : alerts.length === 0 ? (
        state ? (
          <EmptyState
            icon={ALERT_STATE_INFO[state].icon}
            title={state === "awaiting_review" ? "Nothing needs your review" : `No alerts are marked "${ALERT_STATE_INFO[state].label}"`}
            action={{ href: "/alerts", label: "Show all alerts" }}
          >
            {state === "awaiting_review" ? <p>You are up to date. We will show new alerts here as soon as we notice something.</p> : null}
          </EmptyState>
        ) : (
          <EmptyState icon="bell" title="No alerts yet" action={{ href: "/", label: "Go to the dashboard" }}>
            <p>
              We are watching the companies on your sheet. When something changes, an alert will appear here with the
              proof. If you have not uploaded a sheet yet, start there.
            </p>
          </EmptyState>
        )
      ) : (
        <ul className="space-y-3">
          {alerts.map((alert) => {
            const href = `/alerts/${encodeURIComponent(String(alert.id))}`;
            return (
              <li key={String(alert.id)} className="card p-4">
                <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
                  <h2 className="min-w-0 text-base font-semibold break-words text-slate-900">{alert.company_name}</h2>
                  <AlertStateBadge state={alert.state} />
                </div>
                <p className="mt-1 break-words text-slate-800">
                  {alert.summary || (alert.state === "investigating" ? "We are still checking. Findings will appear shortly." : "No summary available.")}
                </p>
                <p className="mt-2 text-sm text-slate-700">
                  {studentCount(alert.students_affected)} affected · Raised <DateText value={alert.created_at} />
                </p>
                <Link href={href} className={`btn mt-3 ${alert.state === "awaiting_review" ? "btn-primary" : "btn-secondary"}`}>
                  {alert.state === "awaiting_review" ? "Review" : "Open"}
                  <span className="sr-only"> alert for {alert.company_name}</span>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}
