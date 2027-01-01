/**
 * Types for the backend HTTP API (base path /api/v1).
 * These mirror the "HTTP API" section of the v1 design spec and the enums in
 * backend/offerkavach/contracts/domain.py. Change them only when the contract changes.
 */

export const STATUSES = [
  "no_warning_signs",
  "ask_hr",
  "prepare_backup",
  "not_enough_info",
] as const;
export type Status = (typeof STATUSES)[number];

export const OUTCOMES = ["honoured", "delayed", "cancelled"] as const;
export type Outcome = (typeof OUTCOMES)[number];

export const ALERT_STATES = [
  "investigating",
  "awaiting_review",
  "email_sent",
  "rejected",
  "dismissed",
  "failed",
] as const;
export type AlertState = (typeof ALERT_STATES)[number];

export const SIGNAL_TYPES = [
  "layoffs",
  "offer_revoked",
  "onboarding_delay",
  "hiring_freeze",
  "shutdown",
  "careers_page_change",
  "funding_trouble",
  "company_statement",
  "hiring_active",
  "other",
] as const;
export type SignalType = (typeof SIGNAL_TYPES)[number];

export const DECISIONS = ["approve", "edit", "reject"] as const;
export type Decision = (typeof DECISIONS)[number];

/** The spec does not fix the id type, so both integers and UUID strings work. */
export type Id = number | string;

/** ISO 8601 date and time, e.g. "2027-01-01T09:30:00Z". */
export type IsoDateTime = string;
/** ISO 8601 calendar date, e.g. "2027-06-14". */
export type IsoDate = string;

export interface Officer {
  id: Id;
  email: string;
  name: string;
  college_id: Id;
  college_name: string;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  officer: Officer;
}

/** `POST /auth/password`. The new password must have at least 10 characters and differ from the current one. */
export interface PasswordChangeRequest {
  current_password: string;
  new_password: string;
}

/** `GET /auth/me` returns the officer wrapped in an `officer` key. */
export interface MeResponse {
  officer: Officer;
}

export interface UploadRowError {
  row: number;
  message: string;
}

export interface UploadResult {
  companies_created: number;
  offers_created: number;
  /**
   * Offers already on the list whose student count changed. Older backends changed the counts
   * without sending this, so a missing value means "not known", not zero.
   */
  offers_updated?: number;
  rows_skipped: number;
  errors: UploadRowError[];
}

export interface DashboardSummary {
  counts: Record<Status, number>;
  students_at_risk: number;
  open_alerts: number;
  next_joining_date: IsoDate | null;
}

export interface CompanySummary {
  id: Id;
  name: string;
  domain: string | null;
  status: Status;
  status_reason: string | null;
  status_updated_at: IsoDateTime | null;
  students_total: number;
  next_joining_date: IsoDate | null;
  open_alerts: number;
}

export interface OfferOut {
  id: Id;
  company_id: Id;
  role: string;
  student_count: number;
  joining_date: IsoDate | null;
  season: string | null;
  outcome: Outcome | null;
  outcome_note: string | null;
  outcome_recorded_at: IsoDateTime | null;
}

export interface EvidenceOut {
  id: Id;
  signal_type: SignalType;
  title: string;
  url: string;
  source_name: string;
  snippet: string;
  published_at: IsoDateTime | null;
  captured_at: IsoDateTime;
  supports_risk: boolean;
  snapshot_url: string | null;
}

export interface AlertSummary {
  id: Id;
  company_id: Id;
  company_name: string;
  state: AlertState;
  proposed_status: Status | null;
  summary: string | null;
  students_affected: number;
  created_at: IsoDateTime;
  updated_at: IsoDateTime;
}

export interface BackupLead {
  company_name: string;
  role: string | null;
  url: string | null;
  note: string | null;
}

export interface AlertDetail extends AlertSummary {
  what_changed: string | null;
  counter_arguments: string[];
  evidence: EvidenceOut[];
  email_to: string | null;
  email_subject: string | null;
  email_body: string | null;
  backup_leads: BackupLead[];
  /**
   * True from the officer's decision until it has been carried out. It stays true when the
   * decision request answered 503: the decision is saved, and only the same one can be made again.
   */
  decision_pending: boolean;
  /** Why the last check or send did not go through, if it did not. */
  error: string | null;
}

export interface CompanyDetail extends CompanySummary {
  careers_url: string | null;
  offers: OfferOut[];
  evidence: EvidenceOut[];
  alerts: AlertSummary[];
}

export interface DecisionRequest {
  decision: Decision;
  email_to?: string;
  email_subject?: string;
  email_body?: string;
}

export interface DismissRequest {
  note?: string;
}

export interface OutcomeRequest {
  outcome: Outcome;
  note?: string;
}

/**
 * `POST /companies/{id}/investigate` answers 202 with the accepted job.
 * The spec does not list its fields, so nothing here is relied on.
 */
export interface InvestigateAccepted {
  job?: unknown;
  [key: string]: unknown;
}

export interface Health {
  status: string;
}

/** Error body this dashboard's own /api routes send to the browser. */
export interface ErrorBody {
  message: string;
  fields?: Record<string, string>;
}
