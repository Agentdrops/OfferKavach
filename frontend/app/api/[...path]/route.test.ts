// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createApiClient } from "@/lib/api/client";
import { createMockBackend, MOCK_PASSWORD, MOCK_TOKEN } from "@/lib/mock/backend";
import { MAX_UPLOAD_BYTES } from "@/lib/upload-limit";
import { POST } from "./route";

const state = vi.hoisted(() => ({
  token: null as string | null,
  cleared: 0,
  written: [] as string[],
  backendCalls: [] as string[],
  fetch: null as null | ((input: string, init?: RequestInit) => Promise<Response>),
}));

vi.mock("@/lib/server/session", () => ({
  readToken: async () => state.token,
  clearToken: async () => {
    state.cleared += 1;
  },
  writeToken: async (token: string) => {
    state.written.push(token);
  },
}));
vi.mock("@/lib/server/api", () => ({
  apiFor: (token: string | null) =>
    createApiClient({
      baseUrl: "http://backend",
      token,
      fetch: async (input, init) => {
        state.backendCalls.push(`${init?.method ?? "GET"} ${new URL(input).pathname}`);
        return state.fetch!(input, init);
      },
    }),
}));

beforeEach(() => {
  state.token = MOCK_TOKEN;
  state.cleared = 0;
  state.written = [];
  state.backendCalls = [];
  state.fetch = createMockBackend({ empty: true }).fetch;
});

const HEADER = "company,role,students,joining_date\nEcho Co,Analyst,3,2027-07-01\n";

function uploadOf(bytes: number): Promise<Response> {
  const form = new FormData();
  form.append("file", new File([HEADER + " ".repeat(bytes - HEADER.length)], "offers.csv", { type: "text/csv" }));
  const request = new Request("http://localhost/api/offers/upload", { method: "POST", body: form });
  return POST(request, { params: Promise.resolve({ path: ["offers", "upload"] }) });
}

describe("sheet upload through the pass-through route", () => {
  it("refuses a file over 5 MB without sending it on", async () => {
    const response = await uploadOf(MAX_UPLOAD_BYTES + 1);
    expect(response.status).toBe(413);
    expect(await response.json()).toEqual({
      message: "That file is too large.",
      fields: { file: "The file must be 5 MB or smaller." },
    });
    expect(state.backendCalls).toEqual([]);
  });

  it("sends on a file of exactly 5 MB, the most the backend takes", async () => {
    expect(MAX_UPLOAD_BYTES).toBe(5 * 1024 * 1024);
    const response = await uploadOf(MAX_UPLOAD_BYTES);
    expect(response.status).toBe(200);
    expect(await response.json()).toMatchObject({ offers_created: 1, offers_updated: 0 });
    expect(state.backendCalls).toEqual(["POST /api/v1/offers/upload"]);
  });
});

function passwordChange(body: unknown, headers: Record<string, string> = {}): Promise<Response> {
  const request = new Request("http://localhost/api/auth/password", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...headers },
    body: JSON.stringify(body),
  });
  return POST(request, { params: Promise.resolve({ path: ["auth", "password"] }) });
}

describe("password change through the pass-through route", () => {
  it("keeps the fresh token in the cookie and answers 204 with no body", async () => {
    const backend = state.fetch!;
    const response = await passwordChange({ current_password: MOCK_PASSWORD, new_password: "a-longer-password" });
    expect(response.status).toBe(204);
    // The token must never reach the page.
    expect(await response.text()).toBe("");
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(state.backendCalls).toEqual(["POST /api/v1/auth/password"]);
    expect(state.cleared).toBe(0);

    // The cookie now holds the token the backend accepts. The one from before the change has ended.
    expect(state.written).toHaveLength(1);
    const api = (token: string) => createApiClient({ baseUrl: "http://backend", token, fetch: backend });
    await expect(api(state.written[0]!).me()).resolves.toBeTruthy();
    await expect(api(MOCK_TOKEN).me()).rejects.toMatchObject({ status: 401 });
  });

  it("passes on a 204 from a backend that sends no token, and leaves the cookie alone", async () => {
    state.fetch = async () => new Response(null, { status: 204 });
    const response = await passwordChange({ current_password: MOCK_PASSWORD, new_password: "a-longer-password" });
    expect(response.status).toBe(204);
    expect(await response.text()).toBe("");
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(state.written).toEqual([]);
    expect(state.cleared).toBe(0);
  });

  it("answers 204 without sending on the body when a 200 carries no token", async () => {
    state.fetch = async () => Response.json({ officer: { email: "officer@college.example" } });
    const response = await passwordChange({ current_password: MOCK_PASSWORD, new_password: "a-longer-password" });
    expect(response.status).toBe(204);
    expect(await response.text()).toBe("");
    expect(state.written).toEqual([]);
    expect(state.cleared).toBe(0);
  });

  it("reports a wrong current password on that field and keeps the officer signed in", async () => {
    const response = await passwordChange({ current_password: "not-demo", new_password: "a-longer-password" });
    expect(response.status).toBe(422);
    expect(await response.json()).toEqual({
      message: "Some details need fixing.",
      fields: { current_password: "That is not your current password. Check it and try again." },
    });
    expect(state.backendCalls).toEqual(["POST /api/v1/auth/password", "GET /api/v1/auth/me"]);
    expect(state.cleared).toBe(0);
  });

  it("signs the officer out when the 401 means the sign-in itself has expired", async () => {
    state.token = "an-expired-token";
    const response = await passwordChange({ current_password: MOCK_PASSWORD, new_password: "a-longer-password" });
    expect(response.status).toBe(401);
    expect((await response.json()).fields).toBeUndefined();
    expect(state.cleared).toBe(1);
    expect(state.backendCalls).toEqual(["POST /api/v1/auth/password", "GET /api/v1/auth/me"]);
  });

  it("keeps the officer signed in when the check of who is signed in fails for another reason", async () => {
    state.fetch = async (input) =>
      new URL(input).pathname.endsWith("/auth/me")
        ? Response.json({ detail: "The service is busy. Try again shortly." }, { status: 503 })
        : Response.json({ detail: "The current password is not correct" }, { status: 401 });
    const response = await passwordChange({ current_password: "not-demo", new_password: "a-longer-password" });
    expect(response.status).toBe(503);
    expect(await response.json()).toEqual({ message: "The service is busy. Try again shortly." });
    expect(state.backendCalls).toEqual(["POST /api/v1/auth/password", "GET /api/v1/auth/me"]);
    expect(state.cleared).toBe(0);
  });

  it("keeps the officer signed in when that check cannot reach the backend", async () => {
    state.fetch = async (input) => {
      if (new URL(input).pathname.endsWith("/auth/me")) throw new TypeError("fetch failed");
      return Response.json({ detail: "The current password is not correct" }, { status: 401 });
    };
    const response = await passwordChange({ current_password: "not-demo", new_password: "a-longer-password" });
    expect(response.status).toBe(502);
    expect(state.cleared).toBe(0);
  });

  it("passes on the backend's field errors", async () => {
    const response = await passwordChange({ current_password: MOCK_PASSWORD, new_password: "short" });
    expect(response.status).toBe(422);
    expect((await response.json()).fields).toEqual({ new_password: "Use at least 10 characters." });
  });

  it("refuses a request made by another website, and one with no sign-in", async () => {
    const foreign = await passwordChange(
      { current_password: MOCK_PASSWORD, new_password: "a-longer-password" },
      { Origin: "https://evil.example", Host: "localhost" },
    );
    expect(foreign.status).toBe(403);

    state.token = null;
    const signedOut = await passwordChange({ current_password: MOCK_PASSWORD, new_password: "a-longer-password" });
    expect(signedOut.status).toBe(401);
    expect(state.backendCalls).toEqual([]);
  });

  it("does not answer GET for the password path", async () => {
    const { GET } = await import("./route");
    const response = await GET(new Request("http://localhost/api/auth/password"), {
      params: Promise.resolve({ path: ["auth", "password"] }),
    });
    expect(response.status).toBe(404);
  });
});
