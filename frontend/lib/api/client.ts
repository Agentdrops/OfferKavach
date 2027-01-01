import { ApiError, parseErrorBody } from "./errors";
import type {
  AlertDetail,
  AlertState,
  AlertSummary,
  CompanyDetail,
  CompanySummary,
  DashboardSummary,
  DecisionRequest,
  DismissRequest,
  Health,
  Id,
  InvestigateAccepted,
  LoginRequest,
  LoginResponse,
  MeResponse,
  OfferOut,
  Officer,
  OutcomeRequest,
  PasswordChangeRequest,
  Status,
  UploadResult,
} from "./types";

export const API_PREFIX = "/api/v1";

export type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

export interface ApiClientOptions {
  /** Backend origin, e.g. "http://localhost:8000". */
  baseUrl: string;
  /** JWT sent as a Bearer header. Leave out for login and health. */
  token?: string | null;
  /** Swapped for the in-memory backend in mock mode and for stubs in tests. */
  fetch?: FetchLike;
  /** Give up after this many milliseconds. */
  timeoutMs?: number;
}

export interface RawResponse {
  status: number;
  body: unknown;
}

export type ApiClient = ReturnType<typeof createApiClient>;

const segment = (id: Id) => encodeURIComponent(String(id));

export function createApiClient(options: ApiClientOptions) {
  const baseUrl = options.baseUrl.replace(/\/+$/, "");
  const doFetch: FetchLike = options.fetch ?? ((input, init) => fetch(input, init));
  const timeoutMs = options.timeoutMs ?? 20_000;

  /** Sends one request and returns the status with the parsed JSON body. Throws only when the backend cannot be reached. */
  async function raw(method: string, path: string, body?: unknown): Promise<RawResponse> {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (options.token) headers.Authorization = `Bearer ${options.token}`;

    let payload: BodyInit | undefined;
    if (body instanceof FormData) {
      payload = body; // fetch sets the multipart boundary itself
    } else if (body !== undefined) {
      headers["Content-Type"] = "application/json";
      payload = JSON.stringify(body);
    }

    let response: Response;
    try {
      response = await doFetch(`${baseUrl}${API_PREFIX}${path}`, {
        method,
        headers,
        body: payload,
        cache: "no-store",
        signal: AbortSignal.timeout(timeoutMs),
      });
    } catch {
      throw parseErrorBody(0, null);
    }

    const text = await response.text();
    let parsed: unknown = null;
    if (text) {
      try {
        parsed = JSON.parse(text);
      } catch {
        parsed = null;
      }
    }
    return { status: response.status, body: parsed };
  }

  async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
    const result = await raw(method, path, body);
    if (result.status < 200 || result.status >= 300) {
      throw parseErrorBody(result.status, result.body);
    }
    return result.body as T;
  }

  function query(params: Record<string, string | undefined>): string {
    const search = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value) search.set(key, value);
    }
    const text = search.toString();
    return text ? `?${text}` : "";
  }

  return {
    raw,

    login: (credentials: LoginRequest) => request<LoginResponse>("POST", "/auth/login", credentials),

    me: async (): Promise<Officer> => (await request<MeResponse>("GET", "/auth/me")).officer,

    /**
     * Answers like a sign-in, with a fresh token, because the change ends every earlier sign-in.
     * An older backend answers 204 with no body, read here as null: the token in use stays valid.
     * A wrong current password is a 401, like an expired sign-in.
     */
    changePassword: (body: PasswordChangeRequest) => request<LoginResponse | null>("POST", "/auth/password", body),

    uploadOffers: (file: Blob, filename: string) => {
      const form = new FormData();
      form.append("file", file, filename);
      return request<UploadResult>("POST", "/offers/upload", form);
    },

    dashboardSummary: () => request<DashboardSummary>("GET", "/dashboard/summary"),

    listCompanies: (filter: { status?: Status } = {}) =>
      request<CompanySummary[]>("GET", `/companies${query({ status: filter.status })}`),

    getCompany: (id: Id) => request<CompanyDetail>("GET", `/companies/${segment(id)}`),

    investigateCompany: (id: Id) =>
      request<InvestigateAccepted | null>("POST", `/companies/${segment(id)}/investigate`),

    listAlerts: (filter: { state?: AlertState } = {}) =>
      request<AlertSummary[]>("GET", `/alerts${query({ state: filter.state })}`),

    getAlert: (id: Id) => request<AlertDetail>("GET", `/alerts/${segment(id)}`),

    decideAlert: (id: Id, decision: DecisionRequest) =>
      request<AlertDetail>("POST", `/alerts/${segment(id)}/decision`, decision),

    dismissAlert: (id: Id, body: DismissRequest = {}) =>
      request<AlertDetail>("POST", `/alerts/${segment(id)}/dismiss`, body),

    recordOutcome: (offerId: Id, body: OutcomeRequest) =>
      request<OfferOut>("POST", `/offers/${segment(offerId)}/outcome`, body),

    health: () => request<Health>("GET", "/healthz"),
  };
}

export { ApiError };
