import { describe, expect, it } from "vitest";
import { createApiClient, type ApiError } from "@/lib/api/client";
import { STATUSES } from "@/lib/api/types";
import { MAX_UPLOAD_BYTES } from "@/lib/upload-limit";
import { createMockBackend, MOCK_PASSWORD, MOCK_TOKEN, parseCsv, parseSheetDate } from "./backend";

function setup(options: { empty?: boolean } = {}) {
  let clock = Date.parse("2027-01-01T06:00:00Z");
  const backend = createMockBackend({ ...options, now: () => clock, timings: { sendMs: 5000, rejectMs: 2000, investigateMs: 8000 } });
  const api = createApiClient({ baseUrl: "http://mock", token: MOCK_TOKEN, fetch: backend.fetch });
  return { api, backend, advance: (ms: number) => (clock += ms) };
}

const csv = (text: string) => new Blob([text], { type: "text/csv" });

describe("sample data", () => {
  it("has about a dozen companies across all four statuses", async () => {
    const { api } = setup();
    const companies = await api.listCompanies();
    expect(companies.length).toBeGreaterThanOrEqual(12);
    for (const status of STATUSES) expect(companies.some((c) => c.status === status)).toBe(true);
    const summary = await api.dashboardSummary();
    expect(Object.values(summary.counts).reduce((a, b) => a + b, 0)).toBe(companies.length);
    expect(summary.open_alerts).toBe((await api.listAlerts({ state: "awaiting_review" })).length);
    expect(summary.next_joining_date).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it("uses only made-up web addresses", async () => {
    const { backend } = setup();
    const hosts = [
      ...backend.data.companies.map((c) => c.domain ?? ""),
      ...backend.data.evidence.flatMap((e) => [new URL(e.url).host, new URL(e.snapshot_url ?? e.url).host]),
      ...backend.data.alerts.flatMap((a) => (a.email_to ? [a.email_to.split("@")[1] ?? ""] : [])),
    ];
    expect(hosts.length).toBeGreaterThan(20);
    for (const host of hosts) expect(host).toMatch(/\.example$/);
  });

  it("gives evidence a source, a link and a saved copy", async () => {
    const { api } = setup();
    const alert = await api.getAlert(9001);
    expect(alert.evidence.some((e) => e.supports_risk)).toBe(true);
    expect(alert.evidence.some((e) => !e.supports_risk)).toBe(true);
    for (const item of alert.evidence) {
      expect(item.source_name).not.toBe("");
      expect(item.url).toMatch(/^https:\/\//);
      expect(item.snapshot_url).toMatch(/^https:\/\//);
    }
    expect(alert.backup_leads.length).toBeGreaterThan(0);
    expect(alert.counter_arguments.length).toBeGreaterThan(0);
  });

  it("filters companies and alerts", async () => {
    const { api } = setup();
    expect((await api.listCompanies({ status: "prepare_backup" })).every((c) => c.status === "prepare_backup")).toBe(true);
    expect((await api.listAlerts({ state: "email_sent" })).every((a) => a.state === "email_sent")).toBe(true);
  });
});

describe("signing in", () => {
  it("accepts the demo password and refuses others", async () => {
    const { backend } = setup();
    const anonymous = createApiClient({ baseUrl: "http://mock", fetch: backend.fetch });
    const ok = await anonymous.login({ email: "someone@college.example", password: MOCK_PASSWORD });
    expect(ok.access_token).toBe(MOCK_TOKEN);
    expect(ok.officer.college_name).not.toBe("");
    await expect(anonymous.login({ email: "someone@college.example", password: "wrong" })).rejects.toMatchObject({ status: 401 });
    await expect(anonymous.login({ email: "", password: "" })).rejects.toMatchObject({
      status: 422,
      fields: { email: expect.any(String), password: expect.any(String) },
    });
  });

  it("refuses requests without the token", async () => {
    const { backend } = setup();
    const anonymous = createApiClient({ baseUrl: "http://mock", fetch: backend.fetch });
    await expect(anonymous.listCompanies()).rejects.toMatchObject({ status: 401 });
  });
});

describe("changing the password", () => {
  const signIn = (backend: ReturnType<typeof setup>["backend"], password: string) =>
    createApiClient({ baseUrl: "http://mock", fetch: backend.fetch }).login({ email: "someone@college.example", password });

  it("really changes the password: the new one signs in and the old one does not", async () => {
    const { api, backend } = setup();
    await api.changePassword({ current_password: MOCK_PASSWORD, new_password: "a-longer-password" });
    await expect(signIn(backend, "a-longer-password")).resolves.toMatchObject({ officer: { email: expect.any(String) } });
    await expect(signIn(backend, MOCK_PASSWORD)).rejects.toMatchObject({ status: 401 });
  });

  it("answers like a sign-in with a fresh token, and ends the earlier sign-in", async () => {
    const { api, backend } = setup();
    const before = await signIn(backend, MOCK_PASSWORD);
    const answer = await api.changePassword({ current_password: MOCK_PASSWORD, new_password: "a-longer-password" });
    expect(answer).toEqual({ ...before, access_token: expect.any(String) });
    expect(answer?.access_token).not.toBe(MOCK_TOKEN);

    // The token from before the change no longer works. The fresh one does.
    await expect(api.me()).rejects.toMatchObject({ status: 401 });
    const fresh = createApiClient({ baseUrl: "http://mock", token: answer?.access_token, fetch: backend.fetch });
    await expect(fresh.me()).resolves.toMatchObject({ email: before.officer.email });
    expect((await signIn(backend, "a-longer-password")).access_token).toBe(answer?.access_token);
  });

  it("keeps a changed password apart from other sample backends", async () => {
    const first = setup();
    await first.api.changePassword({ current_password: MOCK_PASSWORD, new_password: "a-longer-password" });
    await expect(signIn(setup().backend, MOCK_PASSWORD)).resolves.toMatchObject({ access_token: MOCK_TOKEN });
  });

  it("answers 401 when the current password is wrong", async () => {
    const { api } = setup();
    const error = (await api.changePassword({ current_password: "not-demo", new_password: "a-longer-password" }).catch((e: unknown) => e)) as ApiError;
    expect(error.status).toBe(401);
    expect(error.fields).toEqual({});
  });

  it("answers 422 on the new password when it is too short or missing", async () => {
    const { api } = setup();
    await expect(api.changePassword({ current_password: MOCK_PASSWORD, new_password: "123456789" })).rejects.toMatchObject({
      status: 422,
      fields: { new_password: "Use at least 10 characters." },
    });
    await expect(api.changePassword({ current_password: "", new_password: "" })).rejects.toMatchObject({
      status: 422,
      fields: { current_password: expect.any(String), new_password: expect.any(String) },
    });
    await expect(api.changePassword({ current_password: MOCK_PASSWORD, new_password: "1234567890" })).resolves.toMatchObject({
      access_token: expect.any(String),
    });
  });

  it("checks the current password before it compares the two, as the backend does", async () => {
    const { api, backend } = setup();
    // Not the current password, so this is a 401 even though both values are the same.
    const wrong = (await api.changePassword({ current_password: "same-password", new_password: "same-password" }).catch((e: unknown) => e)) as ApiError;
    expect(wrong.status).toBe(401);
    expect(wrong.fields).toEqual({});

    // Once it is the current password, sending it again as the new one is a 422 on that field.
    const changed = await api.changePassword({ current_password: MOCK_PASSWORD, new_password: "same-password" });
    const signedIn = createApiClient({ baseUrl: "http://mock", token: changed?.access_token, fetch: backend.fetch });
    await expect(signedIn.changePassword({ current_password: "same-password", new_password: "same-password" })).rejects.toMatchObject({
      status: 422,
      fields: { new_password: expect.stringContaining("different") },
    });
    await expect(signIn(backend, "same-password")).resolves.toBeTruthy();
  });

  it("takes at most 1,024 characters in each password, as the backend does", async () => {
    const { api, backend } = setup();
    const longest = "p".repeat(1024);
    await expect(api.changePassword({ current_password: MOCK_PASSWORD, new_password: `${longest}p` })).rejects.toMatchObject({
      status: 422,
      fields: { new_password: "Use 1,024 characters or fewer." },
    });
    await expect(api.changePassword({ current_password: `${longest}p`, new_password: "a-longer-password" })).rejects.toMatchObject({
      status: 422,
      fields: { current_password: "Use 1,024 characters or fewer." },
    });
    await expect(signIn(backend, `${longest}p`)).rejects.toMatchObject({ status: 422, fields: { password: "Use 1,024 characters or fewer." } });
    // Nothing above changed the password. Exactly 1,024 characters is accepted, and an emoji counts as one.
    await expect(signIn(backend, MOCK_PASSWORD)).resolves.toBeTruthy();
    const emoji = "🙂".repeat(1024);
    await expect(api.changePassword({ current_password: MOCK_PASSWORD, new_password: emoji })).resolves.toBeTruthy();
    await expect(signIn(backend, emoji)).resolves.toBeTruthy();
  });

  it("is refused without a sign-in", async () => {
    const { backend } = setup();
    const anonymous = createApiClient({ baseUrl: "http://mock", fetch: backend.fetch });
    await expect(anonymous.changePassword({ current_password: MOCK_PASSWORD, new_password: "a-longer-password" })).rejects.toMatchObject({ status: 401 });
  });
});

describe("decisions", () => {
  it("keeps an approved alert waiting, then reports the email as sent", async () => {
    const { api, advance } = setup();
    const after = await api.decideAlert(9001, { decision: "approve" });
    expect(after.state).toBe("awaiting_review");

    advance(1000);
    expect((await api.getAlert(9001)).state).toBe("awaiting_review");
    // The same decision again is accepted and changes nothing.
    expect(await api.decideAlert(9001, { decision: "approve" })).toMatchObject({ state: "awaiting_review", decision_pending: true });

    advance(4000);
    expect((await api.getAlert(9001)).state).toBe("email_sent");
    expect((await api.getCompany(1)).open_alerts).toBe(0);
  });

  it("saves edits to the email", async () => {
    const { api, advance } = setup();
    await api.decideAlert(9001, { decision: "edit", email_to: "new@nimbara-systems.example", email_subject: "New subject", email_body: "New body" });
    advance(6000);
    expect(await api.getAlert(9001)).toMatchObject({
      state: "email_sent",
      email_to: "new@nimbara-systems.example",
      email_subject: "New subject",
      email_body: "New body",
    });
  });

  it("returns field errors when the email cannot be sent as written", async () => {
    const { api } = setup();
    // Alert 9003 has no HR address in its draft.
    const missing = (await api.decideAlert(9003, { decision: "approve" }).catch((e: unknown) => e)) as ApiError;
    expect(missing.status).toBe(422);
    expect(missing.fields.email_to).toBeTruthy();

    const bad = (await api
      .decideAlert(9003, { decision: "edit", email_to: "not-an-address", email_subject: " ", email_body: "" })
      .catch((e: unknown) => e)) as ApiError;
    expect(Object.keys(bad.fields).sort()).toEqual(["email_body", "email_subject", "email_to"]);
    expect((await api.getAlert(9003)).state).toBe("awaiting_review");
  });

  it("rejects without sending", async () => {
    const { api, advance } = setup();
    expect((await api.decideAlert(9003, { decision: "reject" })).state).toBe("awaiting_review");
    advance(2500);
    expect((await api.getAlert(9003)).state).toBe("rejected");
  });

  it("dismisses at once, and dismissing again is accepted and changes nothing", async () => {
    const { api, advance } = setup();
    const first = await api.dismissAlert(9001, { note: "Old news" });
    expect(first.state).toBe("dismissed");
    advance(60_000);
    const again = await api.dismissAlert(9001, { note: "Another note" });
    expect(again).toMatchObject({ state: "dismissed", updated_at: first.updated_at });
    expect((await api.dashboardSummary()).open_alerts).toBe(1);
  });

  it("accepts the same edited email again while it is being sent, and sends it once", async () => {
    const { api, advance } = setup();
    const edit = { decision: "edit", email_to: "new@nimbara-systems.example", email_subject: "New subject", email_body: "New body" } as const;
    await api.decideAlert(9001, edit);
    advance(1000);
    expect((await api.decideAlert(9001, edit)).decision_pending).toBe(true);
    // Approving the saved text is the same email, so it also counts as the same decision.
    expect((await api.decideAlert(9001, { decision: "approve" })).decision_pending).toBe(true);
    // The repeats did not restart the wait.
    advance(4000);
    expect(await api.getAlert(9001)).toMatchObject({ state: "email_sent", email_body: "New body", decision_pending: false });
  });

  it("refuses a different decision, or a dismissal, while one is being carried out", async () => {
    const { api, advance } = setup();
    await api.decideAlert(9001, { decision: "approve" });
    const other = (await api.decideAlert(9001, { decision: "reject" }).catch((e: unknown) => e)) as ApiError;
    expect(other.status).toBe(409);
    expect(other.message).toMatch(/different decision/);
    await expect(api.decideAlert(9001, { decision: "edit", email_body: "Other text" })).rejects.toMatchObject({ status: 409 });
    await expect(api.dismissAlert(9001)).rejects.toMatchObject({ status: 409 });
    advance(5000);
    expect((await api.getAlert(9001)).state).toBe("email_sent");

    await api.decideAlert(9003, { decision: "reject" });
    expect((await api.decideAlert(9003, { decision: "reject" })).decision_pending).toBe(true);
    await expect(
      api.decideAlert(9003, { decision: "edit", email_to: "hr@somewhere.example", email_subject: "Send this", email_body: "After all" }),
    ).rejects.toMatchObject({ status: 409 });
    await expect(api.dismissAlert(9003)).rejects.toMatchObject({ status: 409 });
  });

  it("refuses a decision or a dismissal on an alert that is already closed", async () => {
    const { api, advance } = setup();
    await api.decideAlert(9001, { decision: "approve" });
    advance(5000);
    const late = (await api.decideAlert(9001, { decision: "approve" }).catch((e: unknown) => e)) as ApiError;
    expect(late.status).toBe(409);
    expect(late.message).toBe("This alert is email sent and can no longer be changed.");
    await expect(api.dismissAlert(9001)).rejects.toMatchObject({ status: 409 });
    await api.dismissAlert(9003);
    await expect(api.decideAlert(9003, { decision: "reject" })).rejects.toMatchObject({ status: 409 });
  });

  it("answers 404 for an alert that does not exist", async () => {
    const { api } = setup();
    await expect(api.getAlert(123456)).rejects.toMatchObject({ status: 404 });
  });
});

describe("outcomes and fresh checks", () => {
  it("records an outcome with a note", async () => {
    const { api } = setup();
    const company = await api.getCompany(1);
    const offer = company.offers[0]!;
    const saved = await api.recordOutcome(offer.id, { outcome: "delayed", note: "Moved to April" });
    expect(saved).toMatchObject({ outcome: "delayed", outcome_note: "Moved to April" });
    expect(saved.outcome_recorded_at).toBeTruthy();
    expect((await api.getCompany(1)).offers.find((o) => o.id === offer.id)?.outcome).toBe("delayed");
    await expect(api.recordOutcome(offer.id, { outcome: "maybe" as never })).rejects.toMatchObject({
      status: 422,
      fields: { outcome: expect.any(String) },
    });
  });

  it("starts a check that later needs review", async () => {
    const { api, advance } = setup();
    await api.investigateCompany(10);
    const during = (await api.getCompany(10)).alerts;
    expect(during.map((a) => a.state)).toEqual(["investigating"]);
    await api.investigateCompany(10); // asking twice does not start a second check
    expect((await api.getCompany(10)).alerts).toHaveLength(1);

    advance(9000);
    const alertId = during[0]!.id;
    const done = await api.getAlert(alertId);
    expect(done.state).toBe("awaiting_review");
    expect(done.email_subject).toBeTruthy();
  });
});

describe("upload", () => {
  it("starts empty when asked, then fills from a sheet", async () => {
    const { api } = setup({ empty: true });
    expect(await api.listCompanies()).toEqual([]);
    expect((await api.dashboardSummary()).next_joining_date).toBeNull();

    const result = await api.uploadOffers(
      csv(
        [
          "Company,Role,Students,Joining_Date,Student Name",
          '"Harborlight Softworks, Ltd",Engineer,8,14/06/2027,ignored',
          "Harborlight Softworks, Ltd,Tester,x,2027-06-14,ignored",
          "Delta Co,Analyst,0,2027-06-14,ignored",
          ",Analyst,3,2027-06-14,ignored",
          "Echo Co,Analyst,3,31/02/2027,ignored",
          "Echo Co,Analyst,3,2027-07-01,ignored",
        ].join("\r\n"),
      ),
      "offers.csv",
    );

    expect(result).toMatchObject({ companies_created: 2, offers_created: 2, rows_skipped: 4 });
    expect(result.errors.map((e) => e.row)).toEqual([3, 4, 5, 6]);
    const companies = await api.listCompanies();
    expect(companies.map((c) => c.name).sort()).toEqual(["Echo Co", "Harborlight Softworks, Ltd"]);
    expect(companies.every((c) => c.status === "not_enough_info")).toBe(true);
    expect(companies.find((c) => c.name === "Echo Co")?.next_joining_date).toBe("2027-07-01");
  });

  it("explains which columns are missing and refuses other file types", async () => {
    const { api } = setup();
    const missing = (await api.uploadOffers(csv("company,role\nA,B"), "offers.csv").catch((e: unknown) => e)) as ApiError;
    expect(missing.status).toBe(422);
    expect(missing.fields.file).toContain("students");
    expect(missing.fields.file).toContain("joining_date");

    const wrongType = (await api.uploadOffers(csv("x"), "offers.pdf").catch((e: unknown) => e)) as ApiError;
    expect(wrongType.fields.file).toBeTruthy();
  });

  it("does not add the same offer twice", async () => {
    const { api } = setup({ empty: true });
    const sheet = "company,role,students,joining_date\nEcho Co,Analyst,3,2027-07-01";
    await api.uploadOffers(csv(sheet), "offers.csv");
    const again = await api.uploadOffers(csv(sheet), "offers.csv");
    expect(again).toMatchObject({ companies_created: 0, offers_created: 0, offers_updated: 0, rows_skipped: 1 });
  });

  it("skips a later row for the same offer in one sheet, as the real importer does", async () => {
    const { api } = setup({ empty: true });
    const header = "company,role,students,joining_date\n";
    const result = await api.uploadOffers(
      csv(`${header}Echo Co,Analyst,3,2027-07-01\necho  co, ANALYST ,5,01/07/2027\nEcho Co,Analyst,3,2027-08-01`),
      "offers.csv",
    );
    // Row 3 is row 2 again with another count. It is skipped: it does not count as an update.
    expect(result).toEqual({
      companies_created: 1,
      offers_created: 2,
      offers_updated: 0,
      rows_skipped: 1,
      errors: [{ row: 3, message: "This is the same offer as row 2. Keep only one of them." }],
    });
    const company = (await api.listCompanies())[0]!;
    expect((await api.getCompany(company.id)).offers.map((o) => [o.joining_date, o.student_count])).toEqual([
      ["2027-07-01", 3],
      ["2027-08-01", 3],
    ]);
  });

  it("does not let a row with its own mistake hide a later good row for the same offer", async () => {
    const { api } = setup({ empty: true });
    const header = "company,role,students,joining_date\n";
    const result = await api.uploadOffers(csv(`${header}Echo Co,Analyst,x,2027-07-01\nEcho Co,Analyst,4,2027-07-01`), "offers.csv");
    expect(result).toMatchObject({ offers_created: 1, rows_skipped: 1 });
    expect(result.errors.map((e) => e.row)).toEqual([2]);
  });

  it("changes the number of students on an offer that is already on the list", async () => {
    const { api } = setup({ empty: true });
    const header = "company,role,students,joining_date\n";
    const first = await api.uploadOffers(csv(`${header}Echo Co,Analyst,3,2027-07-01`), "offers.csv");
    expect(first).toMatchObject({ companies_created: 1, offers_created: 1, offers_updated: 0 });

    const again = await api.uploadOffers(csv(`${header}echo co,ANALYST,5,2027-07-01\nEcho Co,Tester,2,2027-07-01`), "offers.csv");
    expect(again).toEqual({ companies_created: 0, offers_created: 1, offers_updated: 1, rows_skipped: 0, errors: [] });

    const company = (await api.listCompanies())[0]!;
    expect(company.students_total).toBe(7);
    expect((await api.getCompany(company.id)).offers.map((o) => [o.role, o.student_count])).toEqual([
      ["Analyst", 5],
      ["Tester", 2],
    ]);
  });

  it("refuses a sheet larger than 5 MB, as the backend does", async () => {
    const { api } = setup({ empty: true });
    const header = "company,role,students,joining_date\nEcho Co,Analyst,3,2027-07-01\n";
    const tooBig = (await api
      .uploadOffers(csv(header + " ".repeat(MAX_UPLOAD_BYTES + 1 - header.length)), "offers.csv")
      .catch((e: unknown) => e)) as ApiError;
    expect(tooBig).toMatchObject({ status: 413, message: "The file is larger than 5 MB." });
    expect(await api.listCompanies()).toEqual([]);

    const justFits = await api.uploadOffers(csv(header + " ".repeat(MAX_UPLOAD_BYTES - header.length)), "offers.csv");
    expect(justFits.offers_created).toBe(1);
  });
});

describe("sheet helpers", () => {
  it("reads quoted cells and both line endings", () => {
    expect(parseCsv('a,b\r\n"x, y","say ""hi"""\nlast,')).toEqual([
      ["a", "b"],
      ["x, y", 'say "hi"'],
      ["last", ""],
    ]);
    expect(parseCsv("")).toEqual([]);
  });

  it("reads ISO and DD/MM/YYYY dates", () => {
    expect(parseSheetDate("2027-06-14")).toBe("2027-06-14");
    expect(parseSheetDate("14/06/2027")).toBe("2027-06-14");
    expect(parseSheetDate("1/7/2027")).toBe("2027-07-01");
    expect(parseSheetDate("31/02/2027")).toBeNull();
    expect(parseSheetDate("June 14")).toBeNull();
  });
});
