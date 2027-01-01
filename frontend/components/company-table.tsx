import Link from "next/link";
import { StatusBadge } from "@/components/badges";
import { DateText } from "@/components/ui";
import type { CompanySummary } from "@/lib/api/types";
import { studentCount } from "@/lib/status";

function OpenAlerts({ company }: { company: CompanySummary }) {
  if (company.open_alerts <= 0) return <span className="text-slate-600">None</span>;
  return (
    <Link href={`/alerts?state=awaiting_review`} className="link">
      {company.open_alerts} to review
    </Link>
  );
}

/** A real table on wider screens, a list of cards on phones. Both show the same facts. */
export function CompanyTable({ companies }: { companies: CompanySummary[] }) {
  return (
    <>
      <div className="card hidden overflow-x-auto md:block">
        <table className="w-full text-left text-sm">
          <caption className="sr-only">Companies with offers to your students</caption>
          <thead className="border-b border-slate-200 bg-slate-50 text-slate-800">
            <tr>
              <th scope="col" className="px-4 py-3 font-semibold">Company</th>
              <th scope="col" className="px-4 py-3 font-semibold">Status</th>
              <th scope="col" className="px-4 py-3 text-right font-semibold">Students</th>
              <th scope="col" className="px-4 py-3 font-semibold">Next joining date</th>
              <th scope="col" className="px-4 py-3 font-semibold">Open alerts</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200">
            {companies.map((company) => (
              <tr key={String(company.id)} className="align-top hover:bg-slate-50">
                <th scope="row" className="px-4 py-3 font-normal">
                  <Link href={`/companies/${encodeURIComponent(String(company.id))}`} className="link text-base">
                    {company.name}
                  </Link>
                  {company.domain ? <span className="block text-slate-600">{company.domain}</span> : null}
                </th>
                <td className="px-4 py-3">
                  <StatusBadge status={company.status} />
                </td>
                <td className="px-4 py-3 text-right tabular-nums">{company.students_total}</td>
                <td className="px-4 py-3">
                  <DateText value={company.next_joining_date} relative fallback="None upcoming" />
                </td>
                <td className="px-4 py-3">
                  <OpenAlerts company={company} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <ul className="space-y-3 md:hidden">
        {companies.map((company) => (
          <li key={String(company.id)} className="card p-4">
            <h3 className="text-base font-semibold">
              <Link href={`/companies/${encodeURIComponent(String(company.id))}`} className="link break-words">
                {company.name}
              </Link>
            </h3>
            <div className="mt-2">
              <StatusBadge status={company.status} />
            </div>
            <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
              <dt className="text-slate-700">Students</dt>
              <dd className="font-medium">{studentCount(company.students_total)}</dd>
              <dt className="text-slate-700">Next joining</dt>
              <dd className="font-medium">
                <DateText value={company.next_joining_date} relative fallback="None upcoming" />
              </dd>
              <dt className="text-slate-700">Open alerts</dt>
              <dd className="font-medium">
                <OpenAlerts company={company} />
              </dd>
            </dl>
          </li>
        ))}
      </ul>
    </>
  );
}
