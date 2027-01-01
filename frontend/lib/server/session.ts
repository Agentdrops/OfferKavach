import { cookies } from "next/headers";
import { tokenExpiry } from "@/lib/session-token";
import { cookieSecure, SESSION_COOKIE } from "./config";

const DEFAULT_MAX_AGE = 60 * 60 * 8; // 8 hours
const LONGEST_MAX_AGE = 60 * 60 * 24 * 7;

export async function readToken(): Promise<string | null> {
  return (await cookies()).get(SESSION_COOKIE)?.value || null;
}

/** The token lives only in this cookie. httpOnly keeps it away from page scripts. */
export async function writeToken(token: string): Promise<void> {
  const exp = tokenExpiry(token);
  const untilExpiry = exp ? exp - Math.floor(Date.now() / 1000) : DEFAULT_MAX_AGE;
  (await cookies()).set(SESSION_COOKIE, token, {
    httpOnly: true,
    sameSite: "lax",
    secure: cookieSecure(),
    path: "/",
    maxAge: Math.max(60, Math.min(untilExpiry, LONGEST_MAX_AGE)),
  });
}

export async function clearToken(): Promise<void> {
  (await cookies()).set(SESSION_COOKIE, "", {
    httpOnly: true,
    sameSite: "lax",
    secure: cookieSecure(),
    path: "/",
    maxAge: 0,
  });
}
