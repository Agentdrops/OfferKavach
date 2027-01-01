import { errorResponse } from "@/lib/server/http";
import { apiBaseUrl, isMock } from "@/lib/server/config";
import { readToken } from "@/lib/server/session";

/**
 * The saved copy of an evidence page, for backends that keep copies on their
 * own disk. It is always sent as plain text: the copy is text from someone
 * else's web page and must never run as a page of ours.
 */
export async function GET(_request: Request, context: { params: Promise<{ id: string }> }): Promise<Response> {
  const { id } = await context.params;
  if (!/^[A-Za-z0-9_-]{1,64}$/.test(id) || isMock()) return errorResponse(404);

  const token = await readToken();
  if (!token) return errorResponse(401);

  let upstream: Response;
  try {
    upstream = await fetch(`${apiBaseUrl()}/api/v1/evidence/${id}/snapshot`, {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
      signal: AbortSignal.timeout(20_000),
    });
  } catch {
    return errorResponse(502);
  }
  if (!upstream.ok) return errorResponse(upstream.status === 401 ? 401 : 404);

  return new Response(await upstream.text(), {
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "X-Content-Type-Options": "nosniff",
      "Cache-Control": "private, no-store",
    },
  });
}
