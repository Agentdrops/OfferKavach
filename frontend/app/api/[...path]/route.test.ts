// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createApiClient } from "@/lib/api/client";
import { createMockBackend, MOCK_PASSWORD, MOCK_TOKEN } from "@/lib/mock/backend";
import { MAX_UPLOAD_BYTES } from "@/lib/upload-limit";
import { POST } from "./route";

const state = vi.hoisted(() => ({
  token: null as string | null,
  cleared: 0,
  backendCalls: [] as string[],
  fetch: null as null | ((input: string, init?: RequestInit) => Promise<Response>),
}));

vi.mock("@/lib/server/session", () => ({
  readToken: async () => state.token,
  clearToken: async () => {
    state.cleared += 1;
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
  it("passes on the 204 answer with no body", async () => {
    const response = await passwordChange({ current_password: MOCK_PASSWORD, new_password: "a-longer-password" });
    expect(response.status).toBe(204);
    expect(await response.text()).toBe("");
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(state.backendCalls).toEqual(["POST /api/v1/auth/password"]);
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
