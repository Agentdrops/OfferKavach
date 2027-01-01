import {
  ALERT_STATES,
  OUTCOMES,
  STATUSES,
  type AlertState,
  type Outcome,
  type SignalType,
  type Status,
} from "@/lib/api/types";

export type IconName = "check" | "question" | "warning" | "unknown" | "clock" | "mail" | "cross" | "eye";

export interface StatusInfo {
  /** The words shown everywhere for this status. */
  label: string;
  /** One line on what it means. */
  meaning: string;
  /** What the officer should do. */
  action: string;
  /** Extra caution shown with the status. Only "No warning signs" has one. */
  note: string | null;
  icon: IconName;
  tone: "green" | "amber" | "red" | "grey";
  /** Most urgent first. */
  urgency: number;
}

export const NOT_A_GUARANTEE = "This is not a guarantee.";

export const STATUS_INFO: Record<Status, StatusInfo> = {
  prepare_backup: {
    label: "Prepare backup",
    meaning: "Strong warning signs from at least two separate sources.",
    action: "Ask HR to confirm joining dates and start lining up backup options for these students.",
    note: null,
    icon: "warning",
    tone: "red",
    urgency: 0,
  },
  ask_hr: {
    label: "Ask HR",
    meaning: "Some warning signs, but not enough to be sure.",
    action: "Ask the company's HR to confirm that joining dates still stand.",
    note: null,
    icon: "question",
    tone: "amber",
    urgency: 1,
  },
  not_enough_info: {
    label: "Not enough information",
    meaning: "We found too little recent news about this company to say either way.",
    action: "Treat this as unknown, not as safe. Check with HR if the joining date is close.",
    note: null,
    icon: "unknown",
    tone: "grey",
    urgency: 2,
  },
  no_warning_signs: {
    label: "No warning signs",
    meaning: "We looked and found no recent warning signs.",
    action: "Nothing to do for now. We keep watching.",
    note: NOT_A_GUARANTEE,
    icon: "check",
    tone: "green",
    urgency: 3,
  },
};

/** Statuses that count as "at risk". */
export const RISK_STATUSES: readonly Status[] = ["prepare_backup", "ask_hr"];

/** Display order: most urgent first. */
export const STATUS_ORDER: readonly Status[] = [...STATUSES].sort(
  (a, b) => STATUS_INFO[a].urgency - STATUS_INFO[b].urgency,
);

export function isStatus(value: unknown): value is Status {
  return typeof value === "string" && (STATUSES as readonly string[]).includes(value);
}

/** Unknown values fall back to "Not enough information" so a new backend value never shows as safe. */
export function statusInfo(status: string | null | undefined): StatusInfo {
  return isStatus(status) ? STATUS_INFO[status] : STATUS_INFO.not_enough_info;
}

export function statusLabel(status: string | null | undefined): string {
  return statusInfo(status).label;
}

export interface AlertStateInfo {
  label: string;
  description: string;
  icon: IconName;
  tone: "blue" | "amber" | "green" | "grey" | "red";
  /** True while the officer still has something to decide. */
  open: boolean;
}

export const ALERT_STATE_INFO: Record<AlertState, AlertStateInfo> = {
  awaiting_review: {
    label: "Needs your review",
    description: "Read the findings and decide whether to email the company.",
    icon: "eye",
    tone: "amber",
    open: true,
  },
  investigating: {
    label: "Checking",
    description: "We are still gathering information. This usually takes a few minutes.",
    icon: "clock",
    tone: "blue",
    open: false,
  },
  email_sent: {
    label: "Email sent",
    description: "You approved the email and it was sent to the company.",
    icon: "mail",
    tone: "green",
    open: false,
  },
  rejected: {
    label: "Email not sent",
    description: "You decided not to send the email.",
    icon: "cross",
    tone: "grey",
    open: false,
  },
  dismissed: {
    label: "Dismissed",
    description: "You closed this alert without acting on it.",
    icon: "cross",
    tone: "grey",
    open: false,
  },
  failed: {
    label: "Check failed",
    description: "The check did not finish. Open the company page and choose Check now to try again.",
    icon: "warning",
    tone: "red",
    open: false,
  },
};

export function isAlertState(value: unknown): value is AlertState {
  return typeof value === "string" && (ALERT_STATES as readonly string[]).includes(value);
}

export function alertStateInfo(state: string | null | undefined): AlertStateInfo {
  return isAlertState(state) ? ALERT_STATE_INFO[state] : ALERT_STATE_INFO.investigating;
}

export const SIGNAL_LABELS: Record<SignalType, string> = {
  layoffs: "Layoffs",
  offer_revoked: "Offers withdrawn",
  onboarding_delay: "Joining delayed",
  hiring_freeze: "Hiring freeze",
  shutdown: "Shutdown",
  careers_page_change: "Careers page changed",
  funding_trouble: "Funding trouble",
  company_statement: "Company statement",
  hiring_active: "Still hiring",
  other: "Other",
};

export function signalLabel(signal: string | null | undefined): string {
  return (signal && (SIGNAL_LABELS as Record<string, string>)[signal]) || SIGNAL_LABELS.other;
}

export const OUTCOME_LABELS: Record<Outcome, string> = {
  honoured: "Honoured",
  delayed: "Delayed",
  cancelled: "Cancelled",
};

export const OUTCOME_HELP: Record<Outcome, string> = {
  honoured: "Students joined as planned",
  delayed: "Joining was pushed back",
  cancelled: "The offer was withdrawn",
};

export function isOutcome(value: unknown): value is Outcome {
  return typeof value === "string" && (OUTCOMES as readonly string[]).includes(value);
}

export function outcomeLabel(outcome: string | null | undefined): string {
  return isOutcome(outcome) ? OUTCOME_LABELS[outcome] : "Not recorded yet";
}

/** "1 student", "12 students". */
export function studentCount(count: number): string {
  return `${count} ${count === 1 ? "student" : "students"}`;
}

/**
 * Link to the saved copy of an evidence page. The backend gives a full web
 * address, or its own path when it keeps copies on its disk; that path is
 * reached through this app so the officer's sign-in applies.
 */
export function savedCopyHref(url: string | null | undefined): string | null {
  const own = /^\/api\/v1\/evidence\/([A-Za-z0-9_-]{1,64})\/snapshot$/.exec(url ?? "");
  return own ? `/api/evidence/${own[1]}/snapshot` : safeHref(url);
}

/** Only http and https links are safe to render from evidence found on the web. */
export function safeHref(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.toString() : null;
  } catch {
    return null;
  }
}
