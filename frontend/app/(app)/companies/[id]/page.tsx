import type { Metadata } from "next";
import Link from "next/link";
import { AutoRefresh } from "@/components/auto-refresh";
import { AlertStateBadge, OutcomeBadge, toneClasses } from "@/components/badges";
import { CheckNowButton } from "@/components/check-now-button";
import { EvidenceList } from "@/components/evidence-list";
import { Icon } from "@/components/icons";
import { OutcomeForm } from "@/components/outcome-form";
import { DateText, EmptyState, ErrorPanel, ExternalLink, Notice, PageHeader, Section } from "@/components/ui";
import { load } from "@/lib/server/api";
import { safeHref, statusInfo, studentCount } from "@/lib/status";

export const metadata: Metadata = { title: "Company" };

export default async function CompanyPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const result = await load((api) => api.getCompany(id));
  const back = { href: "/", label: "Back to dashboard" };

  if (!result.ok) {
    return (
      <>
        <PageHeader title="Company" back={back} />
        <ErrorPanel message={result.message} retryHref={`/companies/${encodeURIComponent(id)}`} />
      </>
    );
  }

  const company = result.data;
  const info = statusInfo(company.status);
  const careers = safeHref(company.careers_url);
  const website = company.domain ? safeHref(`https://${company.domain}`) : null;
  const offers = company.offers ?? [];
  const evidence = company.evidence ?? [];
  const alerts = company.alerts ?? [];
  const toReview = alerts.filter((alert) => alert.state === "awaiting_review");
  const checking = alerts.some((alert) => alert.state === "investigating");

  return (
    <>
      {checking ? <AutoRefresh /> : null}
      <PageHeader
        title={company.name}
        back={back}
        intro={
          website || careers ? (
            <span className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
              {website ? <ExternalLink href={website}>{company.domain}</ExternalLink> : null}
              {careers ? <ExternalLink href={careers}>Careers page</ExternalLink> : null}
            </span>
          ) : undefined
        }
      />

      {toReview.length > 0 ? (
        <div className="mb-4">
          <Notice tone="warning" title={toReview.length === 1 ? "1 alert needs your review" : `${toReview.length} alerts need your review`}>
            <Link href={`/alerts/${encodeURIComponent(String(toReview[0]?.id))}`} className="link">
              Review {toReview.length === 1 ? "it" : "the newest one"} now
            </Link>
          </Notice>
        </div>
      ) : null}

      <section aria-labelledby="status-title" className={`rounded-xl border p-4 sm:p-5 ${toneClasses(info.tone)}`}>
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 max-w-2xl">
            <p className="text-sm font-semibold">Current status</p>
            <h2 id="status-title" className="mt-0.5 flex items-center gap-2 text-2xl font-bold">
              <Icon name={info.icon} className="size-7" />
              {info.label}
            </h2>
            <p className="mt-2">{info.meaning}</p>
            {info.note ? <p className="mt-1 font-semibold">{info.note}</p> : null}
            <p className="mt-2">
              <span className="font-semibold">What to do: </span>
              {info.action}
            </p>
            <dl className="mt-3 space-y-1 text-sm">
              <div>
                <dt className="inline font-semibold">Why: </dt>
                <dd className="inline break-words">{company.status_reason || "No reason was recorded."}</dd>
              </div>
              <div>
                <dt className="inline font-semibold">Status last changed: </dt>
                <dd className="inline">
                  <DateText value={company.status_updated_at} fallback="Not yet checked" />
                </dd>
              </div>
            </dl>
          </div>
          <div className="rounded-lg bg-white/70 p-3 text-slate-900">
            <CheckNowButton companyId={company.id} alreadyChecking={checking} />
          </div>
        </div>
      </section>

      <Section id="offers" title="Offers" intro={`${studentCount(company.students_total)} in total. Record what finally happened once the joining date has passed.`}>
        {offers.length === 0 ? (
          <EmptyState icon="file" title="No offers on record" action={{ href: "/upload", label: "Upload a sheet" }}>
            <p>Upload a sheet that includes this company to add its offers.</p>
          </EmptyState>
        ) : (
          <ul className="space-y-3">
            {offers.map((offer) => (
              <li key={String(offer.id)} className="card p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <h3 className="font-semibold break-words text-slate-900">{offer.role}</h3>
                    <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-sm">
                      <dt className="text-slate-700">Students</dt>
                      <dd className="font-medium">{offer.student_count}</dd>
                      <dt className="text-slate-700">Joining date</dt>
                      <dd className="font-medium">
                        <DateText value={offer.joining_date} relative={!offer.outcome} />
                      </dd>
                      {offer.season ? (
                        <>
                          <dt className="text-slate-700">Season</dt>
                          <dd className="font-medium">{offer.season}</dd>
                        </>
                      ) : null}
                    </dl>
                  </div>
                  <div className="text-sm">
                    <p className="mb-1 font-semibold text-slate-900">Final outcome</p>
                    <OutcomeBadge outcome={offer.outcome} />
                    {offer.outcome_recorded_at ? (
                      <p className="mt-1 text-slate-700">
                        Recorded <DateText value={offer.outcome_recorded_at} />
                      </p>
                    ) : null}
                  </div>
                </div>
                {offer.outcome_note ? (
                  <p className="mt-2 border-l-4 border-slate-300 pl-3 text-sm break-words text-slate-800">
                    <span className="font-semibold">Note: </span>
                    {offer.outcome_note}
                  </p>
                ) : null}
                <div className="mt-3">
                  <OutcomeForm key={`${offer.outcome}-${offer.outcome_recorded_at}`} offer={offer} />
                </div>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section id="evidence" title="What we found" intro="Every item links to where it was published and to the copy we saved at the time.">
        <EvidenceList
          items={evidence}
          showDirection
          emptyText="Nothing found yet. Choose Check now to look for recent news about this company."
        />
      </Section>

      <Section id="alerts" title="Alert history">
        {alerts.length === 0 ? (
          <p className="rounded-lg border border-dashed border-slate-300 bg-white p-4 text-slate-700">
            No alerts so far for this company.
          </p>
        ) : (
          <ul className="space-y-3">
            {alerts.map((alert) => (
              <li key={String(alert.id)} className="card flex flex-wrap items-start justify-between gap-3 p-4">
                <div className="min-w-0">
                  <p className="text-sm text-slate-700">
                    <DateText value={alert.created_at} />
                    {" · "}
                    {studentCount(alert.students_affected)} affected
                  </p>
                  <p className="mt-1 break-words text-slate-900">{alert.summary || "No summary yet."}</p>
                  <Link href={`/alerts/${encodeURIComponent(String(alert.id))}`} className="link mt-1 inline-flex min-h-8 items-center text-sm">
                    {alert.state === "awaiting_review" ? "Review this alert" : "Open this alert"}
                  </Link>
                </div>
                <AlertStateBadge state={alert.state} />
              </li>
            ))}
          </ul>
        )}
      </Section>
    </>
  );
}
