/** Small fetch wrapper. The session lives in an httpOnly cookie; every request sends it automatically. */
export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

function messageFrom(body: unknown, status: number): string {
  const d = (body as { detail?: unknown })?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d) && d[0]?.msg) {
    const field = Array.isArray(d[0].loc) ? d[0].loc[d[0].loc.length - 1] : "";
    return `${field ? field.replace(/_/g, " ") + ": " : ""}${String(d[0].msg).replace(/^Value error, /, "")}`;
  }
  if (status === 0) return "Can't reach the server. Is the backend running?";
  return "Something went wrong. Please try again.";
}

export async function api<T>(path: string, init: { method?: string; body?: unknown } = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      method: init.method || "GET",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Requested-With": "CommitmentOS" },
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
    });
  } catch {
    throw new ApiError(0, messageFrom(null, 0));
  }
  const text = await res.text();
  const body = text ? JSON.parse(text) : null;
  if (!res.ok) {
    if (res.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event("cos:signed-out"));
    throw new ApiError(res.status, messageFrom(body, res.status));
  }
  return body as T;
}

export const get = <T,>(path: string) => api<T>(path);
export const post = <T,>(path: string, body?: unknown) => api<T>(path, { method: "POST", body: body ?? {} });
export const patch = <T,>(path: string, body: unknown) => api<T>(path, { method: "PATCH", body });
export const put = <T,>(path: string, body: unknown) => api<T>(path, { method: "PUT", body });
