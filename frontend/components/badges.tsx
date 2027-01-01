import { Icon } from "@/components/icons";
import { alertStateInfo, outcomeLabel, statusInfo, type AlertStateInfo, type StatusInfo } from "@/lib/status";

const TONES: Record<StatusInfo["tone"] | AlertStateInfo["tone"], string> = {
  green: "border-emerald-300 bg-emerald-50 text-emerald-900",
  amber: "border-amber-400 bg-amber-50 text-amber-950",
  red: "border-red-300 bg-red-50 text-red-900",
  grey: "border-slate-300 bg-slate-100 text-slate-800",
  blue: "border-sky-300 bg-sky-50 text-sky-900",
};

export const toneClasses = (tone: keyof typeof TONES) => TONES[tone];

const PILL = "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-sm font-semibold whitespace-nowrap";

/**
 * A status is always an icon plus its words, never colour alone.
 * "No warning signs" always carries the reminder that it is not a guarantee.
 */
export function StatusBadge({ status, className = "" }: { status: string | null | undefined; className?: string }) {
  const info = statusInfo(status);
  return (
    <span className={`inline-flex flex-col items-start gap-1 ${className}`}>
      <span className={`${PILL} ${TONES[info.tone]}`}>
        <Icon name={info.icon} className="size-4" />
        {info.label}
      </span>
      {info.note ? <span className="text-xs text-slate-600">{info.note}</span> : null}
    </span>
  );
}

export function AlertStateBadge({ state }: { state: string | null | undefined }) {
  const info = alertStateInfo(state);
  return (
    <span className={`${PILL} ${TONES[info.tone]}`}>
      <Icon name={info.icon} className="size-4" />
      {info.label}
    </span>
  );
}

export function OutcomeBadge({ outcome }: { outcome: string | null | undefined }) {
  const tone = outcome === "honoured" ? "green" : outcome === "delayed" ? "amber" : outcome === "cancelled" ? "red" : "grey";
  const icon = outcome === "honoured" ? "check" : outcome === "delayed" ? "clock" : outcome === "cancelled" ? "cross" : "unknown";
  return (
    <span className={`${PILL} ${TONES[tone]}`}>
      <Icon name={icon} className="size-4" />
      {outcomeLabel(outcome)}
    </span>
  );
}
