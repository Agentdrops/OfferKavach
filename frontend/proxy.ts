import { NextResponse, type NextRequest } from "next/server";
import { isExpired } from "@/lib/session-token";

const COOKIE = process.env.SESSION_COOKIE_NAME || "placement_session";

/**
 * Sends signed-out visitors to the login page before any screen renders.
 * (Next.js 16 calls this file "proxy"; earlier versions called it "middleware".)
 * This is only a first check: the backend verifies the token on every request.
 */
export function proxy(request: NextRequest) {
  const token = request.cookies.get(COOKIE)?.value;
  if (token && !isExpired(token)) return NextResponse.next();

  const url = request.nextUrl.clone();
  const wanted = `${request.nextUrl.pathname}${request.nextUrl.search}`;
  url.pathname = "/login";
  url.search = "";
  if (wanted !== "/") url.searchParams.set("next", wanted);
  if (token) url.searchParams.set("expired", "1");
  return NextResponse.redirect(url);
}

export const config = {
  // Everything except the login page, our own /api routes (they answer 401
  // themselves), Next.js assets and files such as the sheet template.
  matcher: ["/((?!login|api/|_next/|.*\\.[a-zA-Z0-9]+$).*)"],
};
