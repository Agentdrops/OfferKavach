import { describe, expect, it, vi } from "vitest";
import { ApiError, createApiClient, type FetchLike } from "./client";
import { fallbackMessage, parseErrorBody } from "./errors";
import type { LoginResponse } from "./types";

function reply(status: number, body?: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function setup(response: Response | (() => Promise<Response>), token: string | null = "jwt-123") {
  const fetchMock = vi.fn<FetchLike>(typeof response === "function" ? response : async () => response);
  const api = createApiClient({ baseUrl: "http://backend:8000/", token, fetch: fetchMock });
  const call = () => {
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    return { url, init, headers: init.headers as Record<string, string> };
  };
  return { api, fetchMock, call };
}

describe("api client requests", () => {
  it("logs in with a JSON body and no Authorization header", async () => {
    const officer = { id: 1, email: "a@b.example", name: "A", college_id: 2, college_name: "C" };
    const { api, call } = setup(reply(200, { access_token: "t", token_type: "bearer", officer }), null);

    const result = await api.login({ email: "a@b.example", password: "pw" });

    expect(result.access_token).toBe("t");
    expect(call().url).toBe("http://backend:8000/api/v1/auth/login");
    expect(call().init.method).toBe("POST");
    expect(call().headers.Authorization).toBeUndefined();
    expect(call().headers["Content-Type"]).toBe("application/json");
    expect(JSON.parse(call().init.body as string)).toEqual({ email: "a@b.example", password: "pw" });
  });

  it("sends the token as a Bearer header and never caches", async () => {
    const { api, call } = setup(reply(200, { counts: {}, students_at_risk: 0, open_alerts: 0, next_joining_date: null }));
    await api.dashboardSummary();
    expect(call().url).toBe("http://backend:8000/api/v1/dashboard/summary");
    expect(call().headers.Authorization).toBe("Bearer jwt-123");
    expect(call().init.cache).toBe("no-store");
  });

  it("unwraps the officer from GET /auth/me", async () => {
    const officer = { id: 1, email: "a@b.example", name: "A", college_id: 2, college_name: "C" };
    const { api } = setup(reply(200, { officer }));
    await expect(api.me()).resolves.toEqual(officer);
  });

  it("adds the status filter to GET /companies only when given", async () => {
    const filtered = setup(reply(200, []));
    await filtered.api.listCompanies({ status: "ask_hr" });
    expect(filtered.call().url).toBe("http://backend:8000/api/v1/companies?status=ask_hr");

    const all = setup(reply(200, []));
    await all.api.listCompanies();
    expect(all.call().url).toBe("http://backend:8000/api/v1/companies");
  });

  it("adds the state filter to GET /alerts", async () => {
    const { api, call } = setup(reply(200, []));
    await api.listAlerts({ state: "awaiting_review" });
    expect(call().url).toBe("http://backend:8000/api/v1/alerts?state=awaiting_review");
  });

  it("escapes ids in paths", async () => {
    const { api, call } = setup(reply(200, {}));
    await api.getCompany("a/b c");
    expect(call().url).toBe("http://backend:8000/api/v1/companies/a%2Fb%20c");
  });

  it("posts a decision with the edited email", async () => {
    const { api, call } = setup(reply(200, { id: 7, state: "awaiting_review" }));
    await api.decideAlert(7, { decision: "edit", email_to: "hr@x.example", email_subject: "S", email_body: "B" });
    expect(call().url).toBe("http://backend:8000/api/v1/alerts/7/decision");
    expect(call().init.method).toBe("POST");
    expect(JSON.parse(call().init.body as string)).toEqual({
      decision: "edit",
      email_to: "hr@x.example",
      email_subject: "S",
      email_body: "B",
    });
  });

  it("posts dismiss, outcome and investigate to the right paths", async () => {
    const dismiss = setup(reply(200, {}));
    await dismiss.api.dismissAlert(7, { note: "old news" });
    expect(dismiss.call().url).toBe("http://backend:8000/api/v1/alerts/7/dismiss");
    expect(JSON.parse(dismiss.call().init.body as string)).toEqual({ note: "old news" });

    const outcome = setup(reply(200, {}));
    await outcome.api.recordOutcome(55, { outcome: "cancelled", note: "n" });
    expect(outcome.call().url).toBe("http://backend:8000/api/v1/offers/55/outcome");
    expect(JSON.parse(outcome.call().init.body as string)).toEqual({ outcome: "cancelled", note: "n" });

    const investigate = setup(reply(202, { job: { type: "investigate" } }));
    await expect(investigate.api.investigateCompany(3)).resolves.toEqual({ job: { type: "investigate" } });
    expect(investigate.call().url).toBe("http://backend:8000/api/v1/companies/3/investigate");
    expect(investigate.call().init.method).toBe("POST");
    expect(investigate.call().init.body).toBeUndefined();
  });

  it("uploads the sheet as multipart under the field name 'file'", async () => {
    const { api, call } = setup(reply(200, { companies_created: 1, offers_created: 2, rows_skipped: 0, errors: [] }));
    const result = await api.uploadOffers(new Blob(["company,role"], { type: "text/csv" }), "offers.csv");

    expect(result.offers_created).toBe(2);
    expect(call().url).toBe("http://backend:8000/api/v1/offers/upload");
    const form = call().init.body as FormData;
    expect(form).toBeInstanceOf(FormData);
    expect((form.get("file") as File).name).toBe("offers.csv");
    // The multipart boundary must be set by fetch, not by us.
    expect(call().headers["Content-Type"]).toBeUndefined();
  });

  it("posts a password change and returns the fresh sign-in it answers with", async () => {
    const answer: LoginResponse = {
      access_token: "jwt-456",
      token_type: "bearer",
      officer: { id: "1", email: "officer@college.example", name: "Asha Rao", college_id: "9", college_name: "Example College" },
    };
    const { api } = setup(reply(200, answer));
    await expect(api.changePassword({ current_password: "old-password", new_password: "a-new-password" })).resolves.toEqual(answer);
  });

  it("posts a password change and accepts the empty 204 answer of an older backend", async () => {
    const { api, call } = setup(new Response(null, { status: 204 }));
    await expect(api.changePassword({ current_password: "old-password", new_password: "a-new-password" })).resolves.toBeNull();
    expect(call().url).toBe("http://backend:8000/api/v1/auth/password");
    expect(call().init.method).toBe("POST");
    expect(call().headers.Authorization).toBe("Bearer jwt-123");
    expect(JSON.parse(call().init.body as string)).toEqual({ current_password: "old-password", new_password: "a-new-password" });
  });

  it("reports a refused password change with its status and field", async () => {
    const wrong = setup(reply(401, { detail: "The current password is incorrect." }));
    await expect(wrong.api.changePassword({ current_password: "x", new_password: "a-new-password" })).rejects.toMatchObject({
      status: 401,
      message: "The current password is incorrect.",
    });
    const short = setup(reply(422, { detail: [{ loc: ["body", "new_password"], msg: "String should have at least 10 characters" }] }));
    await expect(short.api.changePassword({ current_password: "x", new_password: "short" })).rejects.toMatchObject({
      status: 422,
      fields: { new_password: "String should have at least 10 characters" },
    });
  });

  it("accepts an empty 202 body", async () => {
    const { api } = setup(reply(202));
    await expect(api.investigateCompany(3)).resolves.toBeNull();
  });
});

describe("api client errors", () => {
  it("turns a validation answer into field errors", async () => {
    const { api } = setup(
      reply(422, {
        detail: [
          { loc: ["body", "email_to"], msg: "value is not a valid email address", type: "value_error" },
          { loc: ["body", "email_subject"], msg: "Value error, subject cannot be empty", type: "value_error" },
        ],
      }),
    );
    const error = await api.decideAlert(1, { decision: "approve" }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    const apiError = error as ApiError;
    expect(apiError.status).toBe(422);
    expect(apiError.fields).toEqual({
      email_to: "Value is not a valid email address",
      email_subject: "Subject cannot be empty",
    });
    expect(apiError.message).toBe(fallbackMessage(422));
  });

  it("uses the backend's message when detail is text", async () => {
    const { api } = setup(reply(409, { detail: "A decision was already recorded." }));
    await expect(api.decideAlert(1, { decision: "reject" })).rejects.toMatchObject({
      status: 409,
      message: "A decision was already recorded.",
      fields: {},
    });
  });

  it("flags 401 and 404", async () => {
    const unauthorized = await setup(reply(401, { detail: "Not authenticated" })).api.me().catch((e: ApiError) => e);
    expect((unauthorized as ApiError).isUnauthorized).toBe(true);

    const missing = await setup(reply(404, { detail: "Not found" })).api.getAlert(9).catch((e: ApiError) => e);
    expect((missing as ApiError).isNotFound).toBe(true);
  });

  it("gives a plain message when the error body is not JSON", async () => {
    const { api } = setup(new Response("<html>Bad gateway</html>", { status: 502 }));
    await expect(api.listAlerts()).rejects.toMatchObject({ status: 502, message: fallbackMessage(502) });
  });

  it("reports an unreachable backend as status 0", async () => {
    const { api } = setup(async () => {
      throw new TypeError("fetch failed");
    });
    const error = (await api.listCompanies().catch((e: unknown) => e)) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error.isNetwork).toBe(true);
    expect(error.message).toBe(fallbackMessage(0));
  });

  it("raw() returns error statuses instead of throwing", async () => {
    const { api } = setup(reply(422, { detail: "nope" }));
    await expect(api.raw("POST", "/alerts/1/dismiss", {})).resolves.toEqual({ status: 422, body: { detail: "nope" } });
  });
});

describe("parseErrorBody", () => {
  it("reads { message, fields } and nested detail objects", () => {
    expect(parseErrorBody(400, { message: "Bad sheet", fields: { file: "Too big" } })).toMatchObject({
      message: "Bad sheet",
      fields: { file: "Too big" },
    });
    expect(parseErrorBody(400, { detail: { message: "Nope", fields: { note: "Too long" } } })).toMatchObject({
      message: "Nope",
      fields: { note: "Too long" },
    });
  });

  it("keeps validation messages that have no field as the main message", () => {
    const error = parseErrorBody(422, { detail: [{ loc: ["body"], msg: "body is required" }] });
    expect(error.fields).toEqual({});
    expect(error.message).toBe("Body is required");
  });

  it("falls back for unknown shapes", () => {
    expect(parseErrorBody(500, null).message).toBe(fallbackMessage(500));
    expect(parseErrorBody(418, "teapot").message).toBe(fallbackMessage(418));
  });
});
