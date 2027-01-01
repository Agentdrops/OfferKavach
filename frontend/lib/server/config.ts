/** Server-side settings, read from the environment. Never import this from a client component. */

export const SESSION_COOKIE = process.env.SESSION_COOKIE_NAME || "placement_session";

export function apiBaseUrl(): string {
  return (process.env.API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");
}

/** "1" or "true" serves sample data. "empty" serves a college that has not uploaded a sheet yet. */
export function mockMode(): "off" | "sample" | "empty" {
  const value = (process.env.API_MOCK || "").trim().toLowerCase();
  if (value === "empty") return "empty";
  if (value === "1" || value === "true" || value === "yes") return "sample";
  return "off";
}

export const isMock = () => mockMode() !== "off";

/** Secure cookies in production, unless SESSION_COOKIE_SECURE=0 (for plain-http local containers). */
export function cookieSecure(): boolean {
  const override = process.env.SESSION_COOKIE_SECURE;
  if (override === "0" || override === "false") return false;
  if (override === "1" || override === "true") return true;
  return process.env.NODE_ENV === "production";
}
