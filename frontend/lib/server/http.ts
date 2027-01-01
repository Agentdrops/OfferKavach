import type { ErrorBody } from "@/lib/api/types";
import { ApiError, fallbackMessage, parseErrorBody } from "@/lib/api/errors";

export function errorResponse(status: number, message?: string, fields?: Record<string, string>): Response {
  const body: ErrorBody = { message: message || fallbackMessage(status) };
  if (fields && Object.keys(fields).length > 0) body.fields = fields;
  return Response.json(body, { status: status === 0 ? 502 : status, headers: { "Cache-Control": "no-store" } });
}

export function errorFromBackend(status: number, body: unknown): Response {
  const error = parseErrorBody(status, body);
  return errorResponse(status, error.message, error.fields);
}

export function errorFromThrown(error: unknown): Response {
  if (error instanceof ApiError) return errorResponse(error.status, error.message, error.fields);
  console.error("Unexpected error in an API route", error);
  return errorResponse(500);
}

/**
 * Refuses requests that a different website made the browser send.
 * Browsers attach an Origin header to such requests; it must match our host.
 */
export function isSameOrigin(request: Request): boolean {
  const origin = request.headers.get("origin");
  if (!origin) return request.headers.get("sec-fetch-site") !== "cross-site";
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  try {
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}
