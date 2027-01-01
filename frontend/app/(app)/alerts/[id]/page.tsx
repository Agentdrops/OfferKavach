import type { Metadata } from "next";
import Link from "next/link";
import { AlertDecision } from "@/components/alert-decision";
import { AlertStateBadge, StatusBadge } from "@/components/badges";
import { EvidenceList } from "@/components/evidence-list";
import { DateText, ErrorPanel, ExternalLink, PageHeader, Section } from "@/components/ui";
import { load } from "@/lib/server/api";
import { safeHref, statusInfo, studentCount } from "@/lib/status";

export const metadata: Metadata = { title: "Review alert" };

export default async function AlertPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const result = await load((api) => api.getAlert(id));
  const back = { href: "/alerts", label: "Back to alerts" };

  if (!result.ok) {
    return (
      <>
        <PageHeader title="Alert" back={back} />
        <ErrorPanel message={result.message} retryHref={`/alerts/${encodeURIComponent(id)}`} />
      </>
    );
  }

  const alert = result.data;
  const evidence = alert.evidence ?? [];
  const forRisk = evidence.filter((item) => item.supports_risk);
  const against = evidence.filter((item) => !item.supports_risk);
  const counter = alert.counter_arguments ?? [];
  const leads = alert.backup_leads ?? [];
  const checking = alert.state === "investigating";

  return (
    <div className="max-w-4xl">
      <PageHeader title={`Alert: ${alert.company_name}`} back={back} intro={alert.summary ?? undefined} />

      <dl className="card grid gap-x-6 gap-y-3 p-4 sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <dt className="mb-1 text-sm font-semibold text-slate-700">Where this stands</dt>
          <dd>
            <AlertStateBadge state={alert.state} />
          </dd>
        </div>
        <div>
          <dt className="mb-1 text-sm font-semibold text-slate-700">Suggested status</dt>
          <dd>{alert.proposed_status ? <StatusBadge status={alert.proposed_status} /> : <span className="text-slate-700">Not decided yet</span>}</dd>
        </div>
        <div>
          <dt className="mb-1 text-sm font-semibold text-slate-700">Students affected</dt>
          <dd className="font-semibold">{studentCount(alert.students_affected)}</dd>
        </div>
        <div>
          <dt className="mb-1 text-sm font-semibold text-slate-700">Raised</dt>
          <dd className="font-semibold">
            <DateText value={alert.created_at} withTime />
          </dd>
        </div>
        <div className="sm:col-span-2 lg:col-span-4">
          <Link href={`/companies/${encodeURIComponent(String(alert.company_id))}`} className="link text-sm">
            See everything about {alert.company_name}
          </Link>
        </div>
      </dl>

      <Section id="what-changed" title="What changed">
        <p className="card p-4 break-words text-slate-900">
          {alert.what_changed || (checking ? "We are still working this out." : "No description was recorded.")}
        </p>
        {alert.proposed_status ? (
          <p className="mt-2 text-sm text-slate-700">
            <span className="font-semibold text-slate-900">{statusInfo(alert.proposed_status).label}: </span>
            {statusInfo(alert.proposed_status).meaning} The status is set by fixed rules from the evidence below.
          </p>
        ) : null}
      </Section>

      <Section id="evidence-for" title="Evidence that points to risk" intro={`${forRisk.length} ${forRisk.length === 1 ? "item" : "items"}`}>
        <EvidenceList items={forRisk} emptyText={checking ? "Still gathering evidence." : "No evidence of risk was recorded for this alert."} />
      </Section>

      <Section id="evidence-against" title="Evidence that points the other way" intro={`${against.length} ${against.length === 1 ? "item" : "items"}`}>
        <EvidenceList items={against} emptyText={checking ? "Still gathering evidence." : "We found nothing that points the other way."} />
      </Section>

      <Section id="false-alarm" title="Why this could be a false alarm">
        {counter.length === 0 ? (
          <p className="rounded-lg border border-dashed border-slate-300 bg-white p-4 text-slate-700">
            {checking ? "Still checking." : "We looked for reasons to doubt this and did not find any. That does not make it certain."}
          </p>
        ) : (
          <ul className="card list-disc space-y-2 p-4 pl-9 text-slate-900">
            {counter.map((reason, index) => (
              <li key={index} className="break-words">
                {reason}
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section id="decision" title={alert.state === "awaiting_review" ? "Your decision: email to the company" : "Decision"}>
        <div className="card p-4 sm:p-5">
          <AlertDecision key={String(alert.id)} alert={alert} />
        </div>
      </Section>

      <Section id="backup" title="Backup options" intro="Similar companies that appear to be hiring. Check each one yourself before telling students.">
        {leads.length === 0 ? (
          <p className="rounded-lg border border-dashed border-slate-300 bg-white p-4 text-slate-700">
            {checking ? "Still looking." : "No backup options were found for this alert."}
          </p>
        ) : (
          <ul className="grid gap-3 sm:grid-cols-2">
            {leads.map((lead, index) => {
              const url = safeHref(lead.url);
              return (
                <li key={`${lead.company_name}-${index}`} className="card p-4">
                  <h3 className="font-semibold break-words text-slate-900">{lead.company_name}</h3>
                  {lead.role ? <p className="text-slate-800">{lead.role}</p> : null}
                  {lead.note ? <p className="mt-1 text-sm break-words text-slate-700">{lead.note}</p> : null}
                  <p className="mt-2 text-sm">
                    {url ? <ExternalLink href={url}>See the opening</ExternalLink> : <span className="text-slate-600">No link available</span>}
                  </p>
                </li>
              );
            })}
          </ul>
        )}
      </Section>
    </div>
  );
}
