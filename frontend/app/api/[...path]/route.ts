import { apiFor } from "@/lib/server/api";
import { errorFromBackend, errorFromThrown, errorResponse, isSameOrigin } from "@/lib/server/http";
import { clearToken, readToken, writeToken } from "@/lib/server/session";
import { MAX_UPLOAD_BYTES, MAX_UPLOAD_LABEL } from "@/lib/upload-limit";

/**
 * The browser talks only to these routes. Each request is checked against the
 * list below, then sent on to the backend with the token from the cookie.
 */
const ID = "[A-Za-z0-9_-]{1,64}";
const ALLOWED: Record<"GET" | "POST", RegExp[]> = {
  GET: [
    /^auth\/me$/,
    /^dashboard\/summary$/,
    /^companies$/,
    new RegExp(`^companies/${ID}$`),
    /^alerts$/,
    new RegExp(`^alerts/${ID}$`),
  ],
  POST: [
    /^auth\/password$/,
    /^offers\/upload$/,
    new RegExp(`^companies/${ID}/investigate$`),
    new RegExp(`^alerts/${ID}/decision$`),
    new RegExp(`^alerts/${ID}/dismiss$`),
    new RegExp(`^offers/${ID}/outcome$`),
  ],
};

const WRONG_CURRENT_PASSWORD = "That is not your current password. Check it and try again.";

type Context = { params: Promise<{ path: string[] }> };

async function forward(method: "GET" | "POST", request: Request, context: Context): Promise<Response> {
  const path = (await context.params).path.join("/");
  if (!ALLOWED[method].some((pattern) => pattern.test(path))) return errorResponse(404);
  if (method === "POST" && !isSameOrigin(request)) return errorResponse(403);

  const token = await readToken();
  if (!token) return errorResponse(401);

  let body: unknown;
  if (method === "POST") {
    const type = request.headers.get("content-type") ?? "";
    try {
      if (path === "offers/upload") {
        const file = (await request.formData()).get("file");
        if (!file || typeof file === "string") {
          return errorResponse(422, "Some details need fixing.", { file: "Choose a .csv or .xlsx file." });
        }
        if (file.size > MAX_UPLOAD_BYTES) {
          return errorResponse(413, "That file is too large.", { file: `The file must be ${MAX_UPLOAD_LABEL} or smaller.` });
        }
        const form = new FormData();
        form.append("file", file, file.name);
        body = form;
      } else if (type.includes("application/json")) {
        const text = await request.text();
        body = text ? JSON.parse(text) : {};
      }
    } catch {
      return errorResponse(400);
    }
  }

  try {
    const search = new URL(request.url).search;
    const api = apiFor(token);
    const result = await api.raw(method, `/${path}${search}`, body);
    if (result.status === 401) {
      // For a password change the backend also answers 401 when the current password is wrong.
      // Ask who is signed in to tell that apart from an expired sign-in, which must go to the login page.
      if (path === "auth/password") {
        const who = await api.raw("GET", "/auth/me");
        if (who.status === 200) return errorResponse(422, undefined, { current_password: WRONG_CURRENT_PASSWORD });
        // Only a 401 here means the sign-in has ended. Any other answer is a fault that may pass,
        // so the officer stays signed in and can try again.
        if (who.status !== 401) {
          return who.status >= 400 ? errorFromBackend(who.status, who.body) : errorResponse(502);
        }
      }
      await clearToken();
      return errorResponse(401);
    }
    if (result.status < 200 || result.status >= 300) return errorFromBackend(result.status, result.body);
    if (path === "auth/password" && result.status === 200) {
      // A password change ends every earlier sign-in, and the backend answers with a fresh token, as a
      // sign-in does. It goes into the cookie and never to the page. An older backend answers 204 and
      // sends no token; that falls through below and the cookie stays as it is.
      const fresh = (result.body as { access_token?: unknown } | null)?.access_token;
      if (typeof fresh === "string" && fresh) await writeToken(fresh);
      return new Response(null, { status: 204, headers: { "Cache-Control": "no-store" } });
    }
    // 204 and 205 must not carry a body.
    if (result.status === 204 || result.status === 205) {
      return new Response(null, { status: result.status, headers: { "Cache-Control": "no-store" } });
    }
    return Response.json(result.body ?? {}, { status: result.status, headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    return errorFromThrown(error);
  }
}

export const GET = (request: Request, context: Context) => forward("GET", request, context);
export const POST = (request: Request, context: Context) => forward("POST", request, context);
