/**
 * An in-memory stand-in for the backend, used when API_MOCK is set.
 * It answers the same paths and shapes as the real API, so the rest of the
 * dashboard cannot tell the difference. State lives in this process only and
 * resets when the server restarts.
 */
import { RISK_STATUSES, isAlertState, isOutcome, isStatus } from "@/lib/status";
import type {
  AlertDetail,
  AlertState,
  AlertSummary,
  CompanyDetail,
  CompanySummary,
  DashboardSummary,
  EvidenceOut,
  OfferOut,
  Status,
  UploadResult,
  UploadRowError,
} from "@/lib/api/types";
import { API_PREFIX, type FetchLike } from "@/lib/api/client";
import { MAX_UPLOAD_BYTES, MAX_UPLOAD_LABEL } from "@/lib/upload-limit";
import { buildFixtures, MOCK_OFFICER, type MockAlert, type MockCompany, type MockData } from "./fixtures";

/** The token a sign-in gets until the password is first changed. */
export const MOCK_TOKEN = "mock-session-token";
/** The password the sample backend starts with. It can be changed, and is this again after a restart. */
export const MOCK_PASSWORD = "demo";
const MIN_PASSWORD_LENGTH = 10;
// The backend takes at most this many characters in any password field.
const MAX_PASSWORD_LENGTH = 1024;
const PASSWORD_TOO_LONG = "Use 1,024 characters or fewer.";

// Counted the way the backend counts, so an emoji is one character.
const characters = (text: string) => [...text].length;
// How the real importer compares company and role names: case and extra spaces do not matter.
const tidy = (text: string) => text.trim().split(/\s+/).join(" ");
const sameText = (a: string, b: string) => tidy(a).toLowerCase() === tidy(b).toLowerCase();

export interface MockTimings {
  /** How long an approved email stays "sending" before it shows as sent. */
  sendMs: number;
  /** How long a rejection takes to show. */
  rejectMs: number;
  /** How long a "check now" takes. */
  investigateMs: number;
}

const DEFAULT_TIMINGS: MockTimings = { sendMs: 5000, rejectMs: 2500, investigateMs: 9000 };

interface Scheduled {
  alertId: number;
  state: AlertState;
  due: number;
}

export interface MockBackendOptions {
  empty?: boolean;
  now?: () => number;
  timings?: Partial<MockTimings>;
}

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const REQUIRED_COLUMNS = ["company", "role", "students", "joining_date"] as const;

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}
const detail = (status: number, message: string) => json(status, { detail: message });
const invalid = (fields: Record<string, string>) =>
  json(422, {
    detail: Object.entries(fields).map(([field, msg]) => ({ loc: ["body", field], msg, type: "value_error" })),
  });

export function createMockBackend(options: MockBackendOptions = {}) {
  const now = options.now ?? (() => Date.now());
  const timings = { ...DEFAULT_TIMINGS, ...options.timings };
  const data: MockData = options.empty
    ? { officer: MOCK_OFFICER, companies: [], offers: [], evidence: [], alerts: [] }
    : buildFixtures(new Date(now()));
  let scheduled: Scheduled[] = [];
  let nextId = 20_000;
  // Changing the password ends every earlier sign-in, as the real backend does.
  let password = MOCK_PASSWORD;
  let passwordChanges = 0;
  const token = () => (passwordChanges === 0 ? MOCK_TOKEN : `${MOCK_TOKEN}-${passwordChanges + 1}`);
  const signedIn = () => ({ access_token: token(), token_type: "bearer", officer: data.officer });
  const iso = () => new Date(now()).toISOString();
  const today = () => iso().slice(0, 10);

  // ---------- derived values ----------

  const offersOf = (companyId: number) => data.offers.filter((o) => o.company_id === companyId);
  const alertsOf = (companyId: number) => data.alerts.filter((a) => a.company_id === companyId);

  function nextJoining(offers: OfferOut[]): string | null {
    const upcoming = offers
      .filter((o) => o.joining_date && !o.outcome && o.joining_date >= today())
      .map((o) => o.joining_date as string)
      .sort();
    return upcoming[0] ?? null;
  }

  function companySummary(c: MockCompany): CompanySummary {
    const offers = offersOf(c.id);
    return {
      id: c.id,
      name: c.name,
      domain: c.domain,
      status: c.status,
      status_reason: c.status_reason,
      status_updated_at: c.status_updated_at,
      students_total: offers.reduce((sum, o) => sum + o.student_count, 0),
      next_joining_date: nextJoining(offers),
      open_alerts: alertsOf(c.id).filter((a) => a.state === "awaiting_review").length,
    };
  }

  function alertSummary(a: MockAlert): AlertSummary {
    return {
      id: a.id,
      company_id: a.company_id,
      company_name: data.companies.find((c) => c.id === a.company_id)?.name ?? "Unknown company",
      state: a.state,
      proposed_status: a.proposed_status,
      summary: a.summary,
      students_affected: a.students_affected,
      created_at: a.created_at,
      updated_at: a.updated_at,
    };
  }

  const evidenceOut = (ids?: number[]) => (e: MockData["evidence"][number]): EvidenceOut | null => {
    if (ids && !ids.includes(Number(e.id))) return null;
    return {
      id: e.id,
      signal_type: e.signal_type,
      title: e.title,
      url: e.url,
      source_name: e.source_name,
      snippet: e.snippet,
      published_at: e.published_at,
      captured_at: e.captured_at,
      supports_risk: e.supports_risk,
      snapshot_url: e.snapshot_url,
    };
  };

  function alertDetail(a: MockAlert): AlertDetail {
    return {
      ...alertSummary(a),
      what_changed: a.what_changed,
      counter_arguments: a.counter_arguments,
      evidence: data.evidence.map(evidenceOut(a.evidence_ids)).filter((e): e is EvidenceOut => e !== null),
      email_to: a.email_to,
      email_subject: a.email_subject,
      email_body: a.email_body,
      backup_leads: a.backup_leads,
      decision_pending: scheduled.some((s) => s.alertId === a.id),
      error: null,
    };
  }

  function companyDetail(c: MockCompany): CompanyDetail {
    return {
      ...companySummary(c),
      careers_url: c.careers_url,
      offers: offersOf(c.id).sort((a, b) => (a.joining_date ?? "").localeCompare(b.joining_date ?? "")),
      evidence: data.evidence
        .filter((e) => e.company_id === c.id)
        .map(evidenceOut())
        .filter((e): e is EvidenceOut => e !== null)
        .sort((a, b) => b.captured_at.localeCompare(a.captured_at)),
      alerts: alertsOf(c.id)
        .map(alertSummary)
        .sort((a, b) => b.created_at.localeCompare(a.created_at)),
    };
  }

  function summary(): DashboardSummary {
    const counts: Record<Status, number> = { no_warning_signs: 0, ask_hr: 0, prepare_backup: 0, not_enough_info: 0 };
    let atRisk = 0;
    for (const c of data.companies) {
      counts[c.status] += 1;
      if (RISK_STATUSES.includes(c.status)) {
        atRisk += offersOf(c.id)
          .filter((o) => !o.outcome)
          .reduce((sum, o) => sum + o.student_count, 0);
      }
    }
    return {
      counts,
      students_at_risk: atRisk,
      open_alerts: data.alerts.filter((a) => a.state === "awaiting_review").length,
      next_joining_date: nextJoining(data.offers),
    };
  }

  // ---------- things that finish a little later ----------

  function settle() {
    const due = scheduled.filter((s) => s.due <= now());
    scheduled = scheduled.filter((s) => s.due > now());
    for (const item of due) {
      const alert = data.alerts.find((a) => a.id === item.alertId);
      if (!alert) continue;
      alert.state = item.state;
      alert.updated_at = iso();
    }
  }

  const isPending = (alertId: number) => scheduled.some((s) => s.alertId === alertId);

  // ---------- handlers ----------

  const closed = (alert: MockAlert) => detail(409, `This alert is ${alert.state.replace(/_/g, " ")} and can no longer be changed.`);

  function decide(alert: MockAlert, body: Record<string, unknown>): Response {
    const decision = body.decision;
    if (decision !== "approve" && decision !== "edit" && decision !== "reject") {
      return invalid({ decision: "Choose approve, edit or reject." });
    }
    if (alert.state !== "awaiting_review") return closed(alert);
    const sendsEmail = decision !== "reject";
    const text = (key: string, current: string | null) =>
      typeof body[key] === "string" ? (body[key] as string).trim() : (current ?? "");
    const to = text("email_to", alert.email_to);
    const subject = text("email_subject", alert.email_subject);
    const emailBody = text("email_body", alert.email_body);
    if (sendsEmail) {
      const errors: Record<string, string> = {};
      if (!to) errors.email_to = "Enter the email address of the company's HR contact.";
      else if (!EMAIL.test(to)) errors.email_to = "This does not look like an email address.";
      if (!subject) errors.email_subject = "The subject cannot be empty.";
      if (!emailBody) errors.email_body = "The message cannot be empty.";
      if (Object.keys(errors).length > 0) return invalid(errors);
    }

    // A decision is already being carried out. As on the real backend, the same decision may be
    // made again and changes nothing; a different one is refused.
    const recorded = scheduled.find((s) => s.alertId === alert.id);
    if (recorded) {
      const same =
        recorded.state === "rejected"
          ? !sendsEmail
          : sendsEmail && to === alert.email_to && subject === alert.email_subject && emailBody === alert.email_body;
      if (!same) {
        return detail(409, "A different decision on this alert has already been recorded and may be under way. Reload the page to see it.");
      }
      return json(200, alertDetail(alert));
    }

    if (!sendsEmail) {
      scheduled.push({ alertId: alert.id, state: "rejected", due: now() + timings.rejectMs });
      return json(200, alertDetail(alert));
    }
    alert.email_to = to;
    alert.email_subject = subject;
    alert.email_body = emailBody;
    alert.updated_at = iso();
    scheduled.push({ alertId: alert.id, state: "email_sent", due: now() + timings.sendMs });
    return json(200, alertDetail(alert));
  }

  function dismiss(alert: MockAlert, body: Record<string, unknown>): Response {
    if (typeof body.note === "string" && body.note.length > 500) {
      return invalid({ note: "Keep the note under 500 characters." });
    }
    // Dismissing a dismissed alert is allowed and changes nothing, as on the real backend.
    if (alert.state === "dismissed") return json(200, alertDetail(alert));
    if (alert.state !== "awaiting_review") return closed(alert);
    if (isPending(alert.id)) return detail(409, "A decision on this alert is already being processed.");
    alert.state = "dismissed";
    alert.dismiss_note = typeof body.note === "string" ? body.note : null;
    alert.updated_at = iso();
    return json(200, alertDetail(alert));
  }

  function investigate(c: MockCompany): Response {
    const running = alertsOf(c.id).find((a) => a.state === "investigating");
    const jobBody = { job: { type: "investigate", idempotency_key: `investigate:${c.id}:${today()}` } };
    if (running) return json(202, jobBody);

    nextId += 1;
    const known = data.evidence.filter((e) => e.company_id === c.id);
    const risk = known.filter((e) => e.supports_risk);
    const students = offersOf(c.id)
      .filter((o) => !o.outcome)
      .reduce((sum, o) => sum + o.student_count, 0);
    data.alerts.push({
      id: nextId,
      company_id: c.id,
      state: "investigating",
      proposed_status: null,
      summary: null,
      students_affected: students,
      created_at: iso(),
      updated_at: iso(),
      what_changed: null,
      counter_arguments: [],
      evidence_ids: [],
      email_to: null,
      email_subject: null,
      email_body: null,
      backup_leads: [],
    });
    const created = data.alerts[data.alerts.length - 1] as MockAlert;
    // Fill in the findings now; they only show once the check "finishes".
    created.proposed_status = c.status;
    created.summary =
      risk.length > 0
        ? `Fresh check found ${risk.length} ${risk.length === 1 ? "source" : "sources"} reporting risk.`
        : "Fresh check found no new warning signs.";
    created.what_changed = "You asked for a fresh check. Nothing new has been published since the last one.";
    created.counter_arguments = risk.length > 0 ? ["No new reports have appeared since the last check."] : [];
    created.evidence_ids = known.map((e) => Number(e.id));
    created.email_to = c.domain ? `hr@${c.domain}` : null;
    created.email_subject = `Request to confirm joining dates for ${data.officer.college_name} students`;
    created.email_body = `Dear HR Team,\n\n${students} of our students hold offers from ${c.name}. Could you please confirm that the offers stand and that the joining dates are unchanged?\n\nThank you,\n${data.officer.name}\nPlacement Officer, ${data.officer.college_name}`;
    scheduled.push({ alertId: created.id, state: "awaiting_review", due: now() + timings.investigateMs });
    return json(202, jobBody);
  }

  function recordOutcome(offer: OfferOut, body: Record<string, unknown>): Response {
    if (!isOutcome(body.outcome)) return invalid({ outcome: "Choose honoured, delayed or cancelled." });
    if (typeof body.note === "string" && body.note.length > 500) {
      return invalid({ note: "Keep the note under 500 characters." });
    }
    offer.outcome = body.outcome;
    offer.outcome_note = typeof body.note === "string" && body.note.trim() ? body.note.trim() : null;
    offer.outcome_recorded_at = iso();
    return json(200, offer);
  }

  async function upload(form: FormData | null): Promise<Response> {
    const file = form?.get("file");
    if (!file || typeof file === "string") return invalid({ file: "Choose a .csv or .xlsx file." });
    const name = file.name.toLowerCase();
    if (!name.endsWith(".csv") && !name.endsWith(".xlsx")) {
      return invalid({ file: "Only .csv and .xlsx files are accepted." });
    }
    if (file.size > MAX_UPLOAD_BYTES) return detail(413, `The file is larger than ${MAX_UPLOAD_LABEL}.`);
    if (name.endsWith(".xlsx")) {
      // Sample mode cannot read Excel files, so it answers with a fixed result.
      return json(200, addRows([{ row: 2, company: "Harborlight Softworks", role: "Associate Software Engineer", students: 8, joining: addDays(80), domain: "harborlight-softworks.example", careers: null }], []));
    }
    const rows = parseCsv(await file.text());
    const header = (rows[0] ?? []).map((h) => h.trim().toLowerCase());
    const missing = REQUIRED_COLUMNS.filter((col) => !header.includes(col));
    if (rows.length === 0 || missing.length > 0) {
      return invalid({
        file:
          rows.length === 0
            ? "The file is empty."
            : `The sheet is missing ${missing.length === 1 ? "the column" : "these columns"}: ${missing.join(", ")}.`,
      });
    }
    const col = (row: string[], key: string) => (row[header.indexOf(key)] ?? "").trim();
    const good: ParsedRow[] = [];
    const errors: UploadRowError[] = [];
    // The first row of each offer in this sheet. A later row for the same offer is skipped.
    const seen = new Map<string, number>();
    rows.slice(1).forEach((row, index) => {
      const rowNumber = index + 2; // row 1 is the header
      if (row.every((cell) => cell.trim() === "")) return;
      const company = tidy(col(row, "company"));
      const role = tidy(col(row, "role"));
      const students = Number(col(row, "students"));
      const joining = parseSheetDate(col(row, "joining_date"));
      if (!company) return errors.push({ row: rowNumber, message: "Company name is missing." });
      if (!role) return errors.push({ row: rowNumber, message: "Role is missing." });
      if (!Number.isInteger(students) || students <= 0) {
        return errors.push({ row: rowNumber, message: `Students must be a whole number above zero, found "${col(row, "students")}".` });
      }
      if (!joining) {
        return errors.push({ row: rowNumber, message: `Joining date "${col(row, "joining_date")}" is not a date. Use 2027-06-14 or 14/06/2027.` });
      }
      const key = JSON.stringify([company.toLowerCase(), role.toLowerCase(), joining]);
      const firstRow = seen.get(key);
      if (firstRow !== undefined) {
        return errors.push({ row: rowNumber, message: `This is the same offer as row ${firstRow}. Keep only one of them.` });
      }
      seen.set(key, rowNumber);
      good.push({
        row: rowNumber,
        company,
        role,
        students,
        joining,
        domain: header.includes("domain") ? col(row, "domain") || null : null,
        careers: header.includes("careers_url") ? col(row, "careers_url") || null : null,
      });
    });
    return json(200, addRows(good, errors));
  }

  interface ParsedRow {
    row: number;
    company: string;
    role: string;
    students: number;
    joining: string;
    domain: string | null;
    careers: string | null;
  }

  function addDays(days: number): string {
    return new Date(now() + days * 86_400_000).toISOString().slice(0, 10);
  }

  function addRows(rows: ParsedRow[], errors: UploadRowError[]): UploadResult {
    let companiesCreated = 0;
    let offersCreated = 0;
    let offersUpdated = 0;
    const year = new Date(now()).getUTCFullYear();
    for (const row of rows) {
      let company = data.companies.find((c) => sameText(c.name, row.company));
      if (!company) {
        nextId += 1;
        company = {
          id: nextId,
          name: row.company,
          domain: row.domain,
          careers_url: row.careers,
          status: "not_enough_info",
          status_reason: "Just added. The first check has not finished yet.",
          status_updated_at: iso(),
        };
        data.companies.push(company);
        companiesCreated += 1;
      }
      const existing = offersOf(company.id).find((o) => sameText(o.role, row.role) && o.joining_date === row.joining);
      if (existing && existing.student_count !== row.students) {
        // The same offer with a new number of students: keep the offer, change the count.
        existing.student_count = row.students;
        offersUpdated += 1;
        continue;
      }
      if (existing) {
        errors.push({ row: row.row, message: `${row.company}, ${row.role} with this joining date is already on your list.` });
        continue;
      }
      nextId += 1;
      data.offers.push({
        id: nextId,
        company_id: company.id,
        role: row.role,
        student_count: row.students,
        joining_date: row.joining,
        season: `${year - 1}-${String(year).slice(2)}`,
        outcome: null,
        outcome_note: null,
        outcome_recorded_at: null,
      });
      offersCreated += 1;
    }
    errors.sort((a, b) => a.row - b.row);
    return {
      companies_created: companiesCreated,
      offers_created: offersCreated,
      offers_updated: offersUpdated,
      rows_skipped: errors.length,
      errors,
    };
  }

  // ---------- routing ----------

  async function handle(method: string, path: string, search: URLSearchParams, headers: Headers, body: unknown): Promise<Response> {
    settle();

    if (method === "GET" && path === "/healthz") return json(200, { status: "ok" });

    if (method === "POST" && path === "/auth/login") {
      const b = (body ?? {}) as Record<string, unknown>;
      const errors: Record<string, string> = {};
      if (typeof b.email !== "string" || !b.email.trim()) errors.email = "Enter your email address.";
      else if (!EMAIL.test(b.email.trim())) errors.email = "This does not look like an email address.";
      if (typeof b.password !== "string" || !b.password) errors.password = "Enter your password.";
      else if (characters(b.password) > MAX_PASSWORD_LENGTH) errors.password = PASSWORD_TOO_LONG;
      if (Object.keys(errors).length > 0) return invalid(errors);
      if (b.password !== password) return detail(401, "Incorrect email or password.");
      return json(200, signedIn());
    }

    if (headers.get("authorization") !== `Bearer ${token()}`) return detail(401, "Not signed in.");

    if (method === "GET" && path === "/auth/me") return json(200, { officer: data.officer });
    if (method === "POST" && path === "/auth/password") {
      const b = (body && typeof body === "object" && !(body instanceof FormData) ? body : {}) as Record<string, unknown>;
      const current = b.current_password;
      const next = b.new_password;
      const errors: Record<string, string> = {};
      if (typeof current !== "string" || !current) errors.current_password = "Enter your current password.";
      else if (characters(current) > MAX_PASSWORD_LENGTH) errors.current_password = PASSWORD_TOO_LONG;
      if (typeof next !== "string" || !next) errors.new_password = "Enter a new password.";
      else if (characters(next) < MIN_PASSWORD_LENGTH) errors.new_password = `Use at least ${MIN_PASSWORD_LENGTH} characters.`;
      else if (characters(next) > MAX_PASSWORD_LENGTH) errors.new_password = PASSWORD_TOO_LONG;
      if (Object.keys(errors).length > 0) return invalid(errors);
      // Same order as the backend: the current password is checked before the two are compared.
      if (current !== password) return detail(401, "The current password is incorrect.");
      if (next === current) return invalid({ new_password: "Choose a password that is different from your current one." });
      // The new password is kept in memory, so it lasts until the server restarts.
      // The answer has the same shape as a sign-in and carries a fresh token. The old token stops working.
      password = next as string;
      passwordChanges += 1;
      return json(200, signedIn());
    }
    if (method === "GET" && path === "/dashboard/summary") return json(200, summary());

    if (method === "GET" && path === "/companies") {
      const status = search.get("status");
      if (status && !isStatus(status)) return invalid({ status: "Unknown status." });
      return json(200, data.companies.filter((c) => !status || c.status === status).map(companySummary));
    }
    if (method === "GET" && path === "/alerts") {
      const state = search.get("state");
      if (state && !isAlertState(state)) return invalid({ state: "Unknown state." });
      return json(
        200,
        data.alerts
          .filter((a) => !state || a.state === state)
          .map(alertSummary)
          .sort((a, b) => b.created_at.localeCompare(a.created_at)),
      );
    }
    if (method === "POST" && path === "/offers/upload") {
      return upload(body instanceof FormData ? body : null);
    }

    const match = /^\/(companies|alerts|offers)\/([^/]+)(?:\/([a-z]+))?$/.exec(path);
    if (match) {
      const [, kind, rawId, action] = match;
      const id = Number(rawId);
      const b = (body && typeof body === "object" && !(body instanceof FormData) ? body : {}) as Record<string, unknown>;
      if (kind === "companies") {
        const c = data.companies.find((item) => item.id === id);
        if (!c) return detail(404, "Company not found.");
        if (method === "GET" && !action) return json(200, companyDetail(c));
        if (method === "POST" && action === "investigate") return investigate(c);
      }
      if (kind === "alerts") {
        const a = data.alerts.find((item) => item.id === id);
        if (!a) return detail(404, "Alert not found.");
        if (method === "GET" && !action) return json(200, alertDetail(a));
        if (method === "POST" && action === "decision") return decide(a, b);
        if (method === "POST" && action === "dismiss") return dismiss(a, b);
      }
      if (kind === "offers") {
        const o = data.offers.find((item) => item.id === id);
        if (!o) return detail(404, "Offer not found.");
        if (method === "POST" && action === "outcome") return recordOutcome(o, b);
      }
    }
    return detail(404, "Not found.");
  }

  /** Drop-in replacement for `fetch` against the backend. */
  const mockFetch: FetchLike = async (input, init) => {
    const url = new URL(input, "http://mock.invalid");
    const path = url.pathname.startsWith(API_PREFIX) ? url.pathname.slice(API_PREFIX.length) : url.pathname;
    const headers = new Headers(init?.headers);
    let body: unknown = undefined;
    if (init?.body instanceof FormData) body = init.body;
    else if (typeof init?.body === "string" && init.body) {
      try {
        body = JSON.parse(init.body);
      } catch {
        return detail(400, "The request body is not valid JSON.");
      }
    }
    return handle((init?.method ?? "GET").toUpperCase(), path, url.searchParams, headers, body);
  };

  return { fetch: mockFetch, data };
}

/** Small CSV reader: handles quoted cells, doubled quotes and both line endings. */
export function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  const source = text.replace(/^\uFEFF/, "");
  for (let i = 0; i < source.length; i += 1) {
    const ch = source[i] as string;
    if (quoted) {
      if (ch === '"' && source[i + 1] === '"') {
        cell += '"';
        i += 1;
      } else if (ch === '"') quoted = false;
      else cell += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === ",") {
      row.push(cell);
      cell = "";
    } else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && source[i + 1] === "\n") i += 1;
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
    } else cell += ch;
  }
  if (cell !== "" || row.length > 0) {
    row.push(cell);
    rows.push(row);
  }
  return rows;
}

/** Accepts 2027-06-14 and 14/06/2027. Returns an ISO date or null. */
export function parseSheetDate(value: string): string | null {
  const iso = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  const indian = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(value);
  const parts = iso
    ? [Number(iso[1]), Number(iso[2]), Number(iso[3])]
    : indian
      ? [Number(indian[3]), Number(indian[2]), Number(indian[1])]
      : null;
  if (!parts) return null;
  const [year, month, day] = parts as [number, number, number];
  const check = new Date(Date.UTC(year, month - 1, day));
  if (check.getUTCFullYear() !== year || check.getUTCMonth() !== month - 1 || check.getUTCDate() !== day) return null;
  return `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

// One shared instance per server process, kept on globalThis so that pages and
// route handlers (which are bundled separately) see the same data.
const GLOBAL_KEY = Symbol.for("placement-dashboard.mock-backend");
type Holder = { [GLOBAL_KEY]?: ReturnType<typeof createMockBackend> };

export function getMockBackend(empty: boolean) {
  const holder = globalThis as Holder;
  holder[GLOBAL_KEY] ??= createMockBackend({ empty });
  return holder[GLOBAL_KEY];
}
