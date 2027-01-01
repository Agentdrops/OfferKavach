import { errorResponse, isSameOrigin } from "@/lib/server/http";
import { clearToken } from "@/lib/server/session";

/** Signing out is a plain form post, so it works even before scripts load. */
export async function POST(request: Request) {
  if (!isSameOrigin(request)) return errorResponse(403);
  await clearToken();
  return new Response(null, { status: 303, headers: { Location: "/login?signed_out=1", "Cache-Control": "no-store" } });
}
