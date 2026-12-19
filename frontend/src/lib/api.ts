export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    /** The server's structured detail, e.g. { errors: { field: message } }. */
    public data: Record<string, unknown> | null = null,
  ) {
    super(message);
  }
}

const listeners = new Set<(message: string) => void>();
/**
 * Called with the server's message when a request comes back 401: the teacher's login
 * expired, or the student's session ended ("This session has ended.").
 */
export function onUnauthorized(fn: (message: string) => void) {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

function messageFor(status: number, detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && "message" in detail) return String((detail as { message: string }).message);
  if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg).replace(/^Value error, /, "");
  if (status >= 500) return "The server ran into a problem. Try again in a moment.";
  return "That didn't work. Try again.";
}

export const OFFLINE = "Can't reach the server. Check your connection and try again.";
export const UNEXPECTED = "The server sent something unexpected. Try again.";

/** The error for a response that wasn't ok, in the server's words. A 401 also tells the listeners. */
export function responseError(path: string, status: number, text: string, fallback?: string): ApiError {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- parsed JSON of any shape
  let data: any = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    // Not JSON: a proxy's error page. The status is all there is to go on.
  }
  // FastAPI wraps errors in `detail`; the lesson routes answer with {message, errors, verification} at the top.
  const detail = data?.detail ?? (data && typeof data.message === "string" ? data : undefined);
  const message = detail === undefined && fallback ? fallback : messageFor(status, detail);
  const error = new ApiError(status, message, detail && typeof detail === "object" && !Array.isArray(detail) ? detail : null);
  // A wrong password is a form error, not a lost session.
  if (status === 401 && path !== "/api/teacher/login") listeners.forEach((fn) => fn(error.message));
  return error;
}

export async function api<T>(path: string, init: { method?: string; body?: unknown } = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method: init.method ?? (init.body === undefined ? "GET" : "POST"),
      headers: init.body === undefined ? undefined : { "Content-Type": "application/json" },
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      credentials: "same-origin",
    });
  } catch {
    throw new ApiError(0, OFFLINE);
  }
  const text = await response.text();
  if (!response.ok) throw responseError(path, response.status, text);
  try {
    return (text ? JSON.parse(text) : null) as T;
  } catch {
    throw new ApiError(response.status, UNEXPECTED);
  }
}
