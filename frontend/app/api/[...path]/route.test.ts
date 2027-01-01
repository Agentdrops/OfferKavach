// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createApiClient } from "@/lib/api/client";
import { createMockBackend, MOCK_TOKEN } from "@/lib/mock/backend";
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
