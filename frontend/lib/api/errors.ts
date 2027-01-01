/** An error answer from the backend, or a failure to reach it. */
export class ApiError extends Error {
  readonly status: number;
  /** Messages keyed by request field, e.g. `{ email_to: "Not a valid address" }`. */
  readonly fields: Record<string, string>;

  constructor(status: number, message: string, fields: Record<string, string> = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.fields = fields;
  }

  /** 0 means the backend could not be reached at all. */
  get isNetwork(): boolean {
    return this.status === 0;
  }
  get isUnauthorized(): boolean {
    return this.status === 401;
  }
  get isNotFound(): boolean {
    return this.status === 404;
  }
}

const FALLBACK_MESSAGES: Record<number, string> = {
  0: "We could not reach the service. Check your connection and try again.",
  400: "That request could not be processed.",
  401: "Your sign-in has expired. Please sign in again.",
  403: "You do not have access to this.",
  404: "We could not find that.",
  409: "This was already changed. Refresh the page to see the latest.",
  413: "That file is too large.",
  422: "Some details need fixing.",
  429: "Too many requests. Wait a moment and try again.",
};

export function fallbackMessage(status: number): string {
  return (
    FALLBACK_MESSAGES[status] ??
    (status >= 500
      ? "Something went wrong on our side. Please try again in a moment."
      : "Something went wrong. Please try again.")
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Reads the error shapes the backend may send:
 *   { "detail": "text" }
 *   { "detail": [{ "loc": ["body", "email_to"], "msg": "text" }] }   (validation)
 *   { "detail": { "message": "text", "fields": { ... } } }
 *   { "message": "text", "fields": { ... } }
 */
export function parseErrorBody(status: number, body: unknown): ApiError {
  let message = "";
  const fields: Record<string, string> = {};

  const readFields = (value: unknown) => {
    if (!isRecord(value)) return;
    for (const [key, text] of Object.entries(value)) {
      if (typeof text === "string" && text) fields[key] = text;
    }
  };

  if (isRecord(body)) {
    const detail = body.detail;
    if (typeof detail === "string") {
      message = detail;
    } else if (Array.isArray(detail)) {
      const general: string[] = [];
      for (const item of detail) {
        if (!isRecord(item) || typeof item.msg !== "string") continue;
        const loc = Array.isArray(item.loc) ? item.loc : [];
        const path = loc.filter(
          (part, index) => !(index === 0 && (part === "body" || part === "query" || part === "path")),
        );
        const field = path.length > 0 ? String(path[path.length - 1]) : "";
        const text = tidyValidationMessage(item.msg);
        if (field && !(field in fields)) fields[field] = text;
        else if (!field) general.push(text);
      }
      message = general.join(" ");
    } else if (isRecord(detail)) {
      if (typeof detail.message === "string") message = detail.message;
      readFields(detail.fields);
    }
    if (!message && typeof body.message === "string") message = body.message;
    readFields(body.fields);
  }

  return new ApiError(status, message || fallbackMessage(status), fields);
}

/** Validation messages arrive as e.g. "Value error, Enter a valid email". */
function tidyValidationMessage(text: string): string {
  const cleaned = text.replace(/^(value error|assertion failed),\s*/i, "").trim();
  if (!cleaned) return "This value is not valid.";
  return cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
}
