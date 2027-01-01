import { notFound, redirect } from "next/navigation";
import { ApiError, createApiClient, type ApiClient } from "@/lib/api/client";
import { fallbackMessage } from "@/lib/api/errors";
import { getMockBackend } from "@/lib/mock/backend";
import { apiBaseUrl, mockMode } from "./config";
import { readToken } from "./session";

/** Client for the backend, or for the in-memory sample backend in mock mode. */
export function apiFor(token: string | null): ApiClient {
  const mode = mockMode();
  return createApiClient({
    baseUrl: apiBaseUrl(),
    token,
    fetch: mode === "off" ? undefined : getMockBackend(mode === "empty").fetch,
  });
}

/** Client that sends the signed-in officer's token from the cookie. */
export async function serverApi(): Promise<ApiClient> {
  return apiFor(await readToken());
}

export type Loaded<T> = { ok: true; data: T } | { ok: false; status: number; message: string };

/**
 * Runs a read for a page. An expired sign-in goes to the login page, a missing
 * record shows the not-found page, and anything else comes back as a message
 * the page can show in place.
 */
export async function load<T>(read: (api: ApiClient) => Promise<T>): Promise<Loaded<T>> {
  const api = await serverApi();
  try {
    return { ok: true, data: await read(api) };
  } catch (error) {
    if (error instanceof ApiError) {
      if (error.isUnauthorized) redirect("/login?expired=1");
      if (error.isNotFound) notFound();
      return { ok: false, status: error.status, message: error.message };
    }
    console.error("Unexpected error while loading a page", error);
    return { ok: false, status: 500, message: fallbackMessage(500) };
  }
}
