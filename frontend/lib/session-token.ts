/**
 * Reads the expiry time out of a JWT without checking its signature.
 * Only used to decide when to ask for a fresh sign-in; the backend is what
 * actually verifies the token on every request.
 */
export function tokenExpiry(token: string): number | null {
  const payload = token.split(".")[1];
  if (!payload) return null;
  try {
    const base64 = payload.replace(/-/g, "+").replace(/_/g, "/");
    const padded = base64 + "=".repeat((4 - (base64.length % 4)) % 4);
    const parsed: unknown = JSON.parse(atob(padded));
    if (typeof parsed === "object" && parsed !== null && "exp" in parsed) {
      const exp = (parsed as { exp: unknown }).exp;
      return typeof exp === "number" && Number.isFinite(exp) ? exp : null;
    }
    return null;
  } catch {
    return null;
  }
}

/** True when the token carries an expiry that has passed. Tokens without one count as live. */
export function isExpired(token: string, nowMs: number = Date.now()): boolean {
  const exp = tokenExpiry(token);
  return exp !== null && exp * 1000 <= nowMs;
}

// Browsers drop tabs and line breaks from a URL and read "\" as "/", so
// "/\t/evil.example" would be followed as "//evil.example", another site.
// eslint-disable-next-line no-control-regex
const UNSAFE_IN_PATH = /[\u0000-\u001f\u007f\\]/;
const HERE = "http://this-site.invalid";

/** Only allow redirects to paths on this site. */
export function safeNextPath(value: string | null | undefined): string {
  if (!value || !value.startsWith("/") || value.startsWith("//") || UNSAFE_IN_PATH.test(value)) return "/";
  // Read it the way a browser would, and make sure it still points at this site.
  let url: URL;
  try {
    url = new URL(value, HERE);
  } catch {
    return "/";
  }
  if (url.origin !== HERE) return "/";
  const path = url.pathname;
  if (path.startsWith("//") || path.startsWith("/login") || path.startsWith("/api/")) return "/";
  return value;
}
