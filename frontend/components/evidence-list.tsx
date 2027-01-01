import { DateText, ExternalLink } from "@/components/ui";
import { Icon } from "@/components/icons";
import type { EvidenceOut } from "@/lib/api/types";
import { safeHref, savedCopyHref, signalLabel } from "@/lib/status";

/** Each item shows where it came from, when, what it says, and links to the page and our saved copy. */
export function EvidenceList({
  items,
  showDirection = false,
  emptyText,
}: {
  items: EvidenceOut[];
  /** Label each item as pointing towards or away from risk. Used where both kinds share one list. */
  showDirection?: boolean;
  emptyText: string;
}) {
  if (items.length === 0) {
    return <p className="rounded-lg border border-dashed border-slate-300 bg-white p-4 text-slate-700">{emptyText}</p>;
  }
  return (
    <ul className="space-y-3">
      {items.map((item) => {
        const source = safeHref(item.url);
        const saved = savedCopyHref(item.snapshot_url);
        return (
          <li key={String(item.id)} className="card p-4">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
              <span className="rounded-md bg-slate-100 px-2 py-0.5 font-semibold text-slate-800">
                {signalLabel(item.signal_type)}
              </span>
              {showDirection ? (
                <span className="inline-flex items-center gap-1 font-medium text-slate-800">
                  <Icon name={item.supports_risk ? "warning" : "check"} className="size-4" />
                  {item.supports_risk ? "Points to risk" : "Points away from risk"}
                </span>
              ) : null}
            </div>
            <h3 className="mt-2 font-semibold break-words text-slate-900">{item.title}</h3>
            <p className="mt-0.5 text-sm text-slate-700">
              <span className="font-medium text-slate-900">{item.source_name}</span>
              {" · "}
              {item.published_at ? (
                <>
                  Published <DateText value={item.published_at} />
                </>
              ) : (
                <>
                  Publication date unknown, saved <DateText value={item.captured_at} />
                </>
              )}
            </p>
            {item.snippet ? (
              <blockquote className="mt-2 border-l-4 border-slate-300 pl-3 break-words text-slate-800">{item.snippet}</blockquote>
            ) : null}
            <p className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-sm">
              {source ? <ExternalLink href={source}>Open the source</ExternalLink> : <span className="text-slate-600">No source link</span>}
              {saved ? (
                <ExternalLink href={saved}>Open our saved copy</ExternalLink>
              ) : (
                <span className="text-slate-600">No saved copy</span>
              )}
            </p>
          </li>
        );
      })}
    </ul>
  );
}
