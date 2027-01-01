import { ApiError } from "@/lib/api/errors";
import { apiFor } from "@/lib/server/api";
import { errorFromThrown, errorResponse, isSameOrigin } from "@/lib/server/http";
import { writeToken } from "@/lib/server/session";

export async function POST(request: Request) {
  if (!isSameOrigin(request)) return errorResponse(403);

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return errorResponse(400);
  }
  const { email, password } = (body ?? {}) as { email?: unknown; password?: unknown };
  const fields: Record<string, string> = {};
  if (typeof email !== "string" || !email.trim()) fields.email = "Enter your email address.";
  if (typeof password !== "string" || !password) fields.password = "Enter your password.";
  if (Object.keys(fields).length > 0) return errorResponse(422, "Some details need fixing.", fields);

  try {
    const result = await apiFor(null).login({ email: (email as string).trim(), password: password as string });
    if (!result?.access_token) return errorResponse(502);
    await writeToken(result.access_token);
    // The token stays in the cookie. Only the officer's details go to the page.
    return Response.json({ officer: result.officer }, { headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    if (error instanceof ApiError && error.isUnauthorized) {
      return errorResponse(401, "That email and password do not match. Please try again.");
    }
    return errorFromThrown(error);
  }
}
