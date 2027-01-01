"use client";

import type { ErrorBody } from "@/lib/api/types";

/** A failed call from the page to this dashboard's own /api routes. */
export class RequestError extends Error {
  readonly status: number;
  readonly fields: Record<string, string>;

  constructor(status: number, message: string, fields: Record<string, string> = {}) {
    super(message);
    this.name = "RequestError";
    this.status = status;
    this.fields = fields;
  }
}

const OFFLINE = "We could not reach the service. Check your connection and try again.";
const GENERIC = "Something went wrong. Please try again.";

interface SendOptions {
  /** Set to false on the login form, where a 401 means a wrong password. */
  redirectOnSignedOut?: boolean;
}

/** Calls one of our /api routes. The sign-in cookie is sent by the browser; no token is handled here. */
export async function send<T>(
  method: "GET" | "POST",
  path: string,
  body?: unknown,
  options: SendOptions = {},
): Promise<T> {
  const init: RequestInit = { method, credentials: "same-origin", cache: "no-store" };
  if (body instanceof FormData) {
    init.body = body;
  } else if (body !== undefined) {
    init.headers = { "Content-Type": "application/json" };
    init.body = JSON.stringify(body);
  }

  let response: Response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new RequestError(0, OFFLINE);
  }

  let parsed: unknown = null;
  try {
    parsed = await response.json();
  } catch {
    parsed = null;
  }

  if (response.ok) return parsed as T;

  if (response.status === 401 && options.redirectOnSignedOut !== false) {
    const next = `${window.location.pathname}${window.location.search}`;
    // A full page load on purpose: the sign-in cookie is gone, so every screen must start again.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.assign(`/login?expired=1&next=${encodeURIComponent(next)}`);
  }
  const error = (parsed ?? {}) as Partial<ErrorBody>;
  throw new RequestError(
    response.status,
    typeof error.message === "string" && error.message ? error.message : GENERIC,
    error.fields && typeof error.fields === "object" ? error.fields : {},
  );
}

export function errorMessage(error: unknown): string {
  return error instanceof RequestError ? error.message : GENERIC;
}

export function errorFields(error: unknown): Record<string, string> {
  return error instanceof RequestError ? error.fields : {};
}
