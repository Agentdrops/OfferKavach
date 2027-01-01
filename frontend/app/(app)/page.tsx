import type { Metadata } from "next";
import Link from "next/link";
import { toneClasses } from "@/components/badges";
import { CompanyTable } from "@/components/company-table";
import { Icon, type IconKey } from "@/components/icons";
import { DateText, EmptyState, ErrorPanel, PageHeader, Section } from "@/components/ui";
import type { Status } from "@/lib/api/types";
import { relativeDays } from "@/lib/format/date";
import { isSortKey, sortCompanies, SORTS, type SortKey } from "@/lib/companies";
import { load } from "@/lib/server/api";
import { isStatus, NOT_A_GUARANTEE, STATUS_INFO, STATUS_ORDER } from "@/lib/status";

export const metadata: Metadata = { title: "Dashboard" };

type Search = Promise<Record<string, string | string[] | undefined>>;
const first = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value);

function dashboardHref(status: Status | null, sort: SortKey): string {
  const params = new URLSearchParams();
  if (status) params.set("status", status);
  if (sort !== "urgent") params.set("sort", sort);
  const query = params.toString();
  return `/${query ? `?${query}` : ""}#companies`;
}

function Tile({
  icon,
  label,
  children,
  hint,
  href,
  linkLabel,
}: {
  icon: IconKey;
  label: string;
  children: React.ReactNode;
  hint?: React.ReactNode;
  href?: string;
  linkLabel?: string;
}) {
  return (
    <div className="card flex flex-col p-4">
      <p className="flex items-center gap-2 text-sm font-semibold text-slate-700">
        <Icon name={icon} className="size-4" />
        {label}
      </p>
      <p className="mt-1 text-2xl font-bold tracking-tight text-slate-900">{children}</p>
      {hint ? <p className="mt-0.5 text-sm text-slate-700">{hint}</p> : null}
      {href && linkLabel ? (
        <Link href={href} className="link mt-auto inline-flex min-h-8 items-end pt-2 text-sm">
          {linkLabel}
        </Link>
      ) : null}
    </div>
  );
}

export default async function DashboardPage({ searchParams }: { searchParams: Search }) {
  const params = await searchParams;
  const statusParam = first(params.status);
  const status = isStatus(statusParam) ? statusParam : null;
  const sortParam = first(params.sort);
  const sort: SortKey = isSortKey(sortParam) ? sortParam : "urgent";

  const [summaryResult, companiesResult] = await Promise.all([
    load((api) => api.dashboardSummary()),
    load((api) => api.listCompanies(status ? { status } : {})),
  ]);

  if (!summaryResult.ok) {
    return (
      <>
        <PageHeader title="Dashboard" />
        <ErrorPanel message={summaryResult.message} retryHref="/" />
      </>
    );
  }

  const summary = summaryResult.data;
  const count = (key: Status) => summary.counts?.[key] ?? 0;
  const total = STATUS_ORDER.reduce((sum, key) => sum + count(key), 0);

  // First visit: nothing uploaded yet. Lead straight to the upload.
  if (total === 0) {
    return (
      <>
        <PageHeader title="Welcome" intro="Let's start by adding the offers your students hold." />
        <EmptyState icon="upload" title="Upload your offer sheet" action={{ href: "/upload", label: "Upload your sheet" }}>
          <p>
            Once we know which companies have made offers, we watch the news and their careers pages, and warn you here
            if joining dates look at risk.
          </p>
          <p className="mt-2">
            The sheet needs only four columns: company, role, number of students and joining date. No student names.
          </p>
        </EmptyState>
      </>
    );
  }

  const companies = companiesResult.ok ? sortCompanies(companiesResult.data, sort) : [];

  return (
    <>
      <PageHeader
        title="Dashboard"
        intro="Companies that have made offers to your students, and whether their joining dates look at risk."
        actions={
          <Link href="/upload" className="btn btn-secondary">
            <Icon name="upload" className="size-4" />
            Upload sheet
          </Link>
        }
      />

      <section aria-label="Summary" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Tile
          icon="users"
          label="Students at risk"
          hint={`With offers from companies marked "${STATUS_INFO.ask_hr.label}" or "${STATUS_INFO.prepare_backup.label}"`}
        >
          {summary.students_at_risk}
        </Tile>
        <Tile
          icon="bell"
          label="Alerts needing your review"
          href={summary.open_alerts > 0 ? "/alerts?state=awaiting_review" : "/alerts"}
          linkLabel={summary.open_alerts > 0 ? "Review alerts" : "See all alerts"}
        >
          {summary.open_alerts}
        </Tile>
        <Tile
          icon="calendar"
          label="Next joining date"
          hint={summary.next_joining_date ? (relativeDays(summary.next_joining_date) ?? undefined) : "No upcoming joining dates"}
        >
          <DateText value={summary.next_joining_date} fallback="None" />
        </Tile>
        <Tile icon="building" label="Companies watched">
          {total}
        </Tile>
      </section>

      <Section id="by-status" title="Companies by status">
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {STATUS_ORDER.map((key) => {
            const info = STATUS_INFO[key];
            return (
              <li key={key}>
                <Link
                  href={dashboardHref(key, sort)}
                  className={`flex h-full flex-col rounded-xl border p-4 hover:brightness-95 ${toneClasses(info.tone)}`}
                >
                  <span className="flex items-center gap-2 font-semibold">
                    <Icon name={info.icon} />
                    {info.label}
                  </span>
                  <span className="mt-1 text-3xl font-bold tabular-nums">{count(key)}</span>
                  <span className="mt-1 text-sm">{info.meaning}</span>
                  {info.note ? <span className="mt-1 text-sm font-semibold">{info.note}</span> : null}
                </Link>
              </li>
            );
          })}
        </ul>
      </Section>

      <Section id="companies" title="Companies">
        <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
          <nav aria-label="Filter companies by status">
            <ul className="flex flex-wrap gap-2">
              {[null, ...STATUS_ORDER].map((key) => {
                const active = key === status;
                return (
                  <li key={key ?? "all"}>
                    <Link
                      href={dashboardHref(key, sort)}
                      aria-current={active ? "true" : undefined}
                      className={`inline-flex min-h-11 items-center gap-1.5 rounded-full border px-3 text-sm font-semibold ${
                        active
                          ? "border-brand-700 bg-brand-700 text-white"
                          : "border-slate-400 bg-white text-slate-800 hover:bg-slate-100"
                      }`}
                    >
                      {key ? <Icon name={STATUS_INFO[key].icon} className="size-4" /> : null}
                      {key ? STATUS_INFO[key].label : "All"}
                      <span className="tabular-nums">({key ? count(key) : total})</span>
                    </Link>
                  </li>
                );
              })}
            </ul>
          </nav>
          <form method="get" action="/" className="flex items-end gap-2">
            {status ? <input type="hidden" name="status" value={status} /> : null}
            <div>
              <label htmlFor="sort" className="mb-1 block text-sm font-semibold text-slate-900">
                Sort by
              </label>
              <select id="sort" name="sort" defaultValue={sort} className="input min-h-11 py-1.5 text-sm">
                {Object.entries(SORTS).map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </select>
            </div>
            <button type="submit" className="btn btn-secondary">
              Sort
            </button>
          </form>
        </div>

        {!companiesResult.ok ? (
          <ErrorPanel message={companiesResult.message} retryHref={dashboardHref(status, sort)} />
        ) : companies.length === 0 ? (
          <EmptyState
            icon={status ? STATUS_INFO[status].icon : "building"}
            title={status ? `No companies are marked "${STATUS_INFO[status].label}"` : "No companies yet"}
            action={status ? { href: dashboardHref(null, sort), label: "Show all companies" } : { href: "/upload", label: "Upload your sheet" }}
          />
        ) : (
          <>
            <p className="mb-2 text-sm text-slate-700" aria-live="polite">
              Showing {companies.length} {companies.length === 1 ? "company" : "companies"}
              {status ? ` marked "${STATUS_INFO[status].label}"` : ""}, sorted by {SORTS[sort].toLowerCase()}.
            </p>
            <CompanyTable companies={companies} />
            <p className="mt-3 text-sm text-slate-700">
              &ldquo;{STATUS_INFO.no_warning_signs.label}&rdquo; means we looked and found nothing worrying.{" "}
              {NOT_A_GUARANTEE}
            </p>
          </>
        )}
      </Section>
    </>
  );
}
