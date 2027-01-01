/**
 * Sample data for mock mode. Every company, publication and web address here
 * is invented. Nothing refers to a real organisation.
 */
import type {
  AlertState,
  BackupLead,
  EvidenceOut,
  Officer,
  OfferOut,
  Outcome,
  SignalType,
  Status,
} from "@/lib/api/types";

export interface MockCompany {
  id: number;
  name: string;
  domain: string | null;
  careers_url: string | null;
  status: Status;
  status_reason: string | null;
  status_updated_at: string | null;
}

export interface MockEvidence extends EvidenceOut {
  company_id: number;
}

export interface MockAlert {
  id: number;
  company_id: number;
  state: AlertState;
  proposed_status: Status | null;
  summary: string | null;
  students_affected: number;
  created_at: string;
  updated_at: string;
  what_changed: string | null;
  counter_arguments: string[];
  evidence_ids: number[];
  email_to: string | null;
  email_subject: string | null;
  email_body: string | null;
  backup_leads: BackupLead[];
  dismiss_note?: string | null;
}

export interface MockData {
  officer: Officer;
  companies: MockCompany[];
  offers: OfferOut[];
  evidence: MockEvidence[];
  alerts: MockAlert[];
}

export const MOCK_OFFICER: Officer = {
  id: 1,
  email: "officer@northfield-college.example",
  name: "Meera Iyer",
  college_id: 1,
  college_name: "Northfield College of Engineering",
};

const DAY = 86_400_000;

export function buildFixtures(now: Date = new Date()): MockData {
  const at = (daysFromNow: number, hour = 6) => {
    const d = new Date(now.getTime() + daysFromNow * DAY);
    d.setUTCHours(hour, 15, 0, 0);
    // Never produce a time in the future for "ago" values on the same day.
    return (daysFromNow <= 0 && d.getTime() > now.getTime() ? new Date(now.getTime() - 60_000) : d).toISOString();
  };
  const day = (daysFromNow: number) => new Date(now.getTime() + daysFromNow * DAY).toISOString().slice(0, 10);
  const season = `${now.getUTCFullYear() - 1}-${String(now.getUTCFullYear()).slice(2)}`;

  const companies: MockCompany[] = [];
  const offers: OfferOut[] = [];
  const evidence: MockEvidence[] = [];
  const alerts: MockAlert[] = [];

  let offerId = 500;
  let evidenceId = 100;

  const company = (
    id: number,
    name: string,
    slug: string,
    status: Status,
    reason: string,
    updatedDaysAgo: number,
  ): MockCompany => {
    const row: MockCompany = {
      id,
      name,
      domain: `${slug}.example`,
      careers_url: `https://${slug}.example/careers`,
      status,
      status_reason: reason,
      status_updated_at: at(-updatedDaysAgo),
    };
    companies.push(row);
    return row;
  };

  const offer = (
    companyId: number,
    role: string,
    students: number,
    joiningInDays: number,
    outcome: Outcome | null = null,
    note: string | null = null,
  ) => {
    offerId += 1;
    offers.push({
      id: offerId,
      company_id: companyId,
      role,
      student_count: students,
      joining_date: day(joiningInDays),
      season,
      outcome,
      outcome_note: note,
      outcome_recorded_at: outcome ? at(Math.min(joiningInDays + 3, -1)) : null,
    });
  };

  const proof = (
    companyId: number,
    signal: SignalType,
    supportsRisk: boolean,
    source: { name: string; host: string },
    path: string,
    title: string,
    snippet: string,
    publishedDaysAgo: number | null,
  ): number => {
    evidenceId += 1;
    evidence.push({
      id: evidenceId,
      company_id: companyId,
      signal_type: signal,
      title,
      url: `https://${source.host}/${path}`,
      source_name: source.name,
      snippet,
      published_at: publishedDaysAgo === null ? null : at(-publishedDaysAgo, 3),
      captured_at: at(-Math.max((publishedDaysAgo ?? 2) - 1, 0), 5),
      supports_risk: supportsRisk,
      snapshot_url: `https://saved-copies.example/evidence/${evidenceId}.html`,
    });
    return evidenceId;
  };

  // Invented publications.
  const ledger = { name: "Startup Ledger India", host: "startupledger.example" };
  const dispatch = { name: "Bengaluru Tech Dispatch", host: "techdispatch.example" };
  const wire = { name: "Campus Hiring Wire", host: "campushiringwire.example" };
  const forum = { name: "FresherTalk forum", host: "freshertalk.example" };
  const courier = { name: "The Pune Business Courier", host: "punecourier.example" };

  // 1. Prepare backup, alert waiting for review.
  const nimbara = company(1, "Nimbara Systems", "nimbara-systems", "prepare_backup", "", 1);
  offer(1, "Software Engineer", 18, 45);
  offer(1, "QA Engineer", 6, 75);
  const n1 = proof(1, "layoffs", true, ledger, "nimbara-systems-cuts-300-roles",
    "Nimbara Systems cuts about 300 roles in second round this year",
    "The company confirmed it is reducing its engineering headcount by roughly 12 per cent, citing slower enterprise deals.", 4);
  const n2 = proof(1, "onboarding_delay", true, forum, "threads/nimbara-joining-pushed",
    "Nimbara campus joiners told start date moved by a quarter",
    "Several 2026 graduates posted the same email from the company's HR saying their joining date has moved from January to April.", 2);
  const n3 = proof(1, "company_statement", false, { name: "Nimbara Systems newsroom", host: "nimbara-systems.example" },
    "newsroom/our-commitment-to-campus-hires",
    "Our commitment to campus hires",
    "\"All campus offers made this season stand. Some start dates may be staggered,\" the company said in a short statement.", 3);
  nimbara.status_reason = `2 separate sources report risk, 1 of them strong (evidence ${n1}, ${n2})`;
  alerts.push({
    id: 9001,
    company_id: 1,
    state: "awaiting_review",
    proposed_status: "prepare_backup",
    summary: "Layoffs reported and earlier joiners say their start dates were pushed back by three months.",
    students_affected: 24,
    created_at: at(-1, 4),
    updated_at: at(-1, 4),
    what_changed:
      "A news report says Nimbara Systems is cutting about 300 engineering roles. Separately, last year's campus joiners say HR moved their start date from January to April.",
    counter_arguments: [
      "The company has said publicly that all campus offers stand, and only start dates may be staggered.",
      "The layoffs are described as affecting experienced engineers. The report does not mention fresh graduates.",
      "The forum posts are from last year's batch and could not be checked against an official notice.",
    ],
    evidence_ids: [n1, n2, n3],
    email_to: "campus.hiring@nimbara-systems.example",
    email_subject: "Request to confirm joining dates for Northfield College students",
    email_body: [
      "Dear Campus Hiring Team,",
      "",
      "Greetings from the placement office at Northfield College of Engineering.",
      "",
      "24 of our students hold offers from Nimbara Systems this season (18 Software Engineer, 6 QA Engineer). We have seen recent reports about changes at the company, and our students have asked us whether their joining dates are affected.",
      "",
      "Could you please confirm:",
      "1. Whether the offers stand as issued.",
      "2. The joining date for each role.",
      "3. Whom our students should contact with questions.",
      "",
      "A short written confirmation would help us reassure the students and their families.",
      "",
      "Thank you for your time.",
      "",
      "Meera Iyer",
      "Placement Officer, Northfield College of Engineering",
    ].join("\n"),
    backup_leads: [
      { company_name: "Indravati Payments", role: "Graduate Engineer Trainee", url: "https://indravati-payments.example/careers", note: "Already visits your campus. Listed 40 fresher openings this month." },
      { company_name: "Harborlight Softworks", role: "Associate Software Engineer", url: "https://harborlight-softworks.example/careers/freshers", note: "Hiring 2027 graduates off campus until the end of next month." },
      { company_name: "Vayuna Logistics Tech", role: "QA Analyst", url: null, note: "Similar QA roles. No public link, contact their campus team." },
    ],
  });

  // 2. Prepare backup, email already sent.
  const quillmont = company(2, "Quillmont Software", "quillmont", "prepare_backup", "", 6);
  offer(2, "Associate Developer", 12, 30);
  const q1 = proof(2, "offer_revoked", true, wire, "quillmont-withdraws-offers-two-colleges",
    "Quillmont Software withdraws offers at two colleges",
    "Placement officers at two engineering colleges said the company withdrew offers made in August, citing a project that did not start.", 8);
  const q2 = proof(2, "hiring_freeze", true, dispatch, "quillmont-pauses-hiring",
    "Quillmont pauses all hiring until next financial year",
    "An internal note seen by this publication says new hiring is paused until April.", 7);
  quillmont.status_reason = `2 separate sources report risk, both strong (evidence ${q1}, ${q2})`;
  alerts.push({
    id: 9002,
    company_id: 2,
    state: "email_sent",
    proposed_status: "prepare_backup",
    summary: "Offers withdrawn at two other colleges and a hiring pause reported.",
    students_affected: 12,
    created_at: at(-7),
    updated_at: at(-6),
    what_changed: "Two colleges report that Quillmont Software withdrew campus offers. A second report says all hiring is paused until April.",
    counter_arguments: ["Neither report names your college. The withdrawn offers may be limited to one project team."],
    evidence_ids: [q1, q2],
    email_to: "hr@quillmont.example",
    email_subject: "Request to confirm joining dates for Northfield College students",
    email_body: "Dear HR Team,\n\n12 of our students hold Associate Developer offers from Quillmont Software. Could you please confirm that the offers stand and that the joining date is unchanged?\n\nThank you,\nMeera Iyer\nPlacement Officer, Northfield College of Engineering",
    backup_leads: [
      { company_name: "Harborlight Softworks", role: "Associate Software Engineer", url: "https://harborlight-softworks.example/careers/freshers", note: "Hiring 2027 graduates off campus." },
    ],
  });

  // 3. Ask HR, alert waiting for review, no HR address known.
  const tessera = company(3, "Tessera Ridge Analytics", "tessera-ridge", "ask_hr", "", 2);
  offer(3, "Data Analyst", 9, 60);
  const t1 = proof(3, "funding_trouble", true, ledger, "tessera-ridge-funding-round-stalls",
    "Tessera Ridge Analytics funding round stalls",
    "Talks with the lead investor have ended without a deal, two people familiar with the matter said. The company has about eight months of cash.", 5);
  const t2 = proof(3, "hiring_active", false, { name: "Tessera Ridge careers page", host: "tessera-ridge.example" }, "careers",
    "Open roles at Tessera Ridge Analytics",
    "The careers page still lists 11 open roles, including two for fresh graduates, last updated this week.", 1);
  tessera.status_reason = `1 source reports risk, none strong (evidence ${t1})`;
  alerts.push({
    id: 9003,
    company_id: 3,
    state: "awaiting_review",
    proposed_status: "ask_hr",
    summary: "A funding round is reported to have stalled. No sign yet that offers are affected.",
    students_affected: 9,
    created_at: at(-2),
    updated_at: at(-2),
    what_changed: "One news report says the company's funding talks ended without a deal and it has about eight months of cash left.",
    counter_arguments: [
      "Only one publication has reported this, and it relies on unnamed sources.",
      "The company's careers page still lists open roles, including roles for fresh graduates.",
    ],
    evidence_ids: [t1, t2],
    email_to: null,
    email_subject: "Checking on joining dates for Northfield College students",
    email_body: "Dear Hiring Team,\n\n9 of our students hold Data Analyst offers from Tessera Ridge Analytics. Could you please confirm that the joining date is unchanged?\n\nThank you,\nMeera Iyer\nPlacement Officer, Northfield College of Engineering",
    backup_leads: [
      { company_name: "Mirakel Health Tech", role: "Junior Data Analyst", url: "https://mirakel-health.example/jobs", note: "Small intake, similar skills." },
    ],
  });

  // 4. Ask HR, check still running.
  const orbify = company(4, "Orbify Cloudworks", "orbify", "ask_hr", "", 0);
  offer(4, "Cloud Support Engineer", 14, 90);
  const o1 = proof(4, "careers_page_change", true, { name: "Orbify careers page", host: "orbify.example" }, "careers",
    "Graduate roles removed from Orbify careers page",
    "The \"Graduate programme\" section that listed 30 roles last week is no longer on the page.", 0);
  orbify.status_reason = `1 source reports risk, none strong (evidence ${o1})`;
  alerts.push({
    id: 9004,
    company_id: 4,
    state: "investigating",
    proposed_status: null,
    summary: null,
    students_affected: 14,
    created_at: at(0, 2),
    updated_at: at(0, 2),
    what_changed: "The graduate programme section was removed from the company's careers page.",
    counter_arguments: [],
    evidence_ids: [o1],
    email_to: null,
    email_subject: null,
    email_body: null,
    backup_leads: [],
  });

  // 5. Ask HR, officer chose not to send.
  const saffron = company(5, "Saffronbyte Technologies", "saffronbyte", "ask_hr", "", 12);
  offer(5, "Trainee Engineer", 5, 120);
  const s1 = proof(5, "hiring_freeze", true, courier, "saffronbyte-slows-hiring",
    "Saffronbyte slows hiring after losing key client",
    "The Pune firm has paused lateral hiring for two quarters, a spokesperson confirmed.", 14);
  saffron.status_reason = `1 source reports risk (evidence ${s1})`;
  alerts.push({
    id: 9005,
    company_id: 5,
    state: "rejected",
    proposed_status: "ask_hr",
    summary: "Lateral hiring paused for two quarters.",
    students_affected: 5,
    created_at: at(-13),
    updated_at: at(-12),
    what_changed: "A local business paper reports a pause on hiring experienced staff.",
    counter_arguments: ["The pause is for experienced hires. Campus hiring is not mentioned."],
    evidence_ids: [s1],
    email_to: "people@saffronbyte.example",
    email_subject: "Checking on joining dates for Northfield College students",
    email_body: "Dear People Team,\n\nCould you please confirm the joining date for our 5 students?\n\nThank you,\nMeera Iyer",
    backup_leads: [],
  });

  // 6. No warning signs, with a dismissed alert.
  const pallavan = company(6, "Pallavan Robotics", "pallavan-robotics", "no_warning_signs", "", 20);
  offer(6, "Embedded Engineer", 7, 100);
  const p1 = proof(6, "hiring_active", false, wire, "pallavan-robotics-doubles-campus-intake",
    "Pallavan Robotics doubles campus intake", "The Chennai firm says it will hire 120 graduates this season, up from 60.", 25);
  const p2 = proof(6, "hiring_active", false, { name: "Pallavan Robotics careers page", host: "pallavan-robotics.example" }, "careers",
    "Careers at Pallavan Robotics", "38 open roles listed, 12 of them for fresh graduates.", 3);
  const p3 = proof(6, "other", false, dispatch, "pallavan-robotics-new-plant",
    "Pallavan Robotics opens second plant", "The new facility near Hosur will employ 400 people by next year.", 40);
  pallavan.status_reason = `No risk found in ${3} recent sources (evidence ${p1}, ${p2}, ${p3})`;
  alerts.push({
    id: 9006,
    company_id: 6,
    state: "dismissed",
    proposed_status: "ask_hr",
    summary: "A layoff report turned out to be about a different company with a similar name.",
    students_affected: 7,
    created_at: at(-22),
    updated_at: at(-21),
    what_changed: "A report about layoffs at \"Pallavan Retail\" was first matched to this company.",
    counter_arguments: ["The report is about Pallavan Retail, an unrelated business."],
    evidence_ids: [p1],
    email_to: null,
    email_subject: null,
    email_body: null,
    backup_leads: [],
    dismiss_note: "Different company.",
  });

  // 7 to 9. No warning signs.
  const indravati = company(7, "Indravati Payments", "indravati-payments", "no_warning_signs", "", 9);
  offer(7, "Graduate Engineer Trainee", 16, 52);
  offer(7, "Operations Analyst", 6, 52);
  const i1 = proof(7, "hiring_active", false, ledger, "indravati-payments-raises-series-c", "Indravati Payments raises new round", "The company plans to add 500 people over the next year.", 30);
  const i2 = proof(7, "hiring_active", false, { name: "Indravati Payments careers page", host: "indravati-payments.example" }, "careers", "Careers at Indravati Payments", "64 open roles, including a graduate programme.", 2);
  const i3 = proof(7, "company_statement", false, wire, "indravati-confirms-joining-dates", "Indravati confirms joining dates for campus hires", "All campus hires will join in the first week of the new quarter, the company told colleges.", 11);
  indravati.status_reason = `No risk found in 3 recent sources (evidence ${i1}, ${i2}, ${i3})`;

  const mirakel = company(8, "Mirakel Health Tech", "mirakel-health", "no_warning_signs", "", 15);
  offer(8, "Junior Data Analyst", 4, 38);
  const m1 = proof(8, "hiring_active", false, dispatch, "mirakel-health-expands-bengaluru", "Mirakel Health Tech expands Bengaluru office", "The firm has leased two more floors and is hiring across teams.", 18);
  const m2 = proof(8, "hiring_active", false, { name: "Mirakel careers page", host: "mirakel-health.example" }, "jobs", "Jobs at Mirakel", "19 open roles.", 4);
  const m3 = proof(8, "other", false, courier, "mirakel-wins-hospital-contract", "Mirakel wins contract with hospital chain", "A five-year deal covering 40 hospitals.", 33);
  mirakel.status_reason = `No risk found in 3 recent sources (evidence ${m1}, ${m2}, ${m3})`;

  const vayuna = company(9, "Vayuna Logistics Tech", "vayuna-logistics", "no_warning_signs", "", 30);
  offer(9, "QA Analyst", 10, -20, "honoured", "All 10 joined on the planned date.");
  const v1 = proof(9, "hiring_active", false, wire, "vayuna-onboards-campus-batch", "Vayuna onboards its largest campus batch", "More than 200 graduates joined the company this month.", 19);
  const v2 = proof(9, "hiring_active", false, { name: "Vayuna careers page", host: "vayuna-logistics.example" }, "careers", "Careers at Vayuna", "27 open roles.", 6);
  const v3 = proof(9, "other", false, ledger, "vayuna-turns-profitable", "Vayuna Logistics Tech reports first profitable quarter", "Revenue grew 40 per cent over last year.", 45);
  vayuna.status_reason = `No risk found in 3 recent sources (evidence ${v1}, ${v2}, ${v3})`;

  // 10 and 11. Not enough information.
  company(10, "Kestrelworks Design", "kestrelworks", "not_enough_info", "Only 1 recent source found. At least 3 are needed.", 10);
  offer(10, "UI Designer", 3, 66);
  proof(10, "other", false, { name: "Kestrelworks blog", host: "kestrelworks.example" }, "blog/studio-update", "Studio update", "A short note about a new office address.", 50);

  company(11, "Dhruvam Semiconductors", "dhruvam-semi", "not_enough_info", "No recent sources found.", 3);
  offer(11, "Design Verification Engineer", 6, 110);
  alerts.push({
    id: 9007,
    company_id: 11,
    state: "failed",
    proposed_status: null,
    summary: null,
    students_affected: 6,
    created_at: at(-3),
    updated_at: at(-3),
    what_changed: null,
    counter_arguments: [],
    evidence_ids: [],
    email_to: null,
    email_subject: null,
    email_body: null,
    backup_leads: [],
  });

  // 12. Ask HR, with a past offer that was delayed.
  const lumora = company(12, "Lumora EdTech", "lumora-edtech", "ask_hr", "", 18);
  offer(12, "Content Engineer", 8, 25);
  offer(12, "Support Associate", 3, -40, "delayed", "Joining moved by six weeks. HR confirmed by email.");
  const l1 = proof(12, "onboarding_delay", true, forum, "threads/lumora-joining-delay",
    "Lumora joining delayed again?", "Three posters say their joining letters have not arrived a month before the start date.", 19);
  lumora.status_reason = `1 source reports risk, 1 strong (evidence ${l1})`;

  return { officer: MOCK_OFFICER, companies, offers, evidence, alerts };
}
