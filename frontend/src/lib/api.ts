/** Small fetch wrapper. The session lives in an httpOnly cookie; every request sends it automatically. */
export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

// Plain names for the fields the server checks, so a check reads "Full name: …" not "name: …".
const FIELD: Record<string, string> = {
  name: "Full name", employee_id: "Employee ID", email: "Email", phone: "Phone", password: "Password",
  new_password: "New password", current_password: "Current password", department: "Department", designation: "Designation",
  title: "Title", due_date: "Due date", start_date: "Start date", end_date: "End date", estimate_hours: "Estimated hours",
  identifier: "Employee ID, email or phone", reason: "Reason", url: "Link", notes: "Notes",
};

type Issue = { loc?: unknown[]; msg?: string; type?: string; ctx?: Record<string, unknown> };
function plain(i: Issue): string {
  const key = Array.isArray(i.loc) ? String(i.loc[i.loc.length - 1]) : "";
  const label = FIELD[key] || key.replace(/_/g, " ");
  const n = i.ctx?.min_length ?? i.ctx?.max_length;
  const msg =
    i.type === "missing" ? "please fill this in" :
    i.type === "string_too_short" ? (n === 1 ? "please fill this in" : `enter at least ${n} characters`) :
    i.type === "string_too_long" ? `use at most ${n} characters` :
    i.type === "value_error" && /email/i.test(String(i.msg)) ? "that isn't a valid email address" :
    String(i.msg || "").replace(/^Value error, /, "");
  return label ? `${label}: ${msg}` : msg;
}

function messageFrom(body: unknown, status: number): string {
  const d = (body as { detail?: unknown })?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d) && d.length) return (d as Issue[]).slice(0, 3).map(plain).join(" · ");
  if (status === 0) return "Can't reach the server. Is the backend running?";
  if (status >= 500) return "Something went wrong on the server. Look at the CommitmentOS API window for the error, then try again.";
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
  let body: unknown = null, unreadable = false;
  try { body = text ? JSON.parse(text) : null; } catch { unreadable = true; } // e.g. a proxy's plain-text error page
  if (!res.ok) {
    if (res.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event("cos:signed-out"));
    throw new ApiError(res.status, messageFrom(body, res.status));
  }
  if (unreadable) throw new ApiError(res.status, "The server sent an answer the page couldn't read. Please try again.");
  return body as T;
}

export const get = <T,>(path: string) => api<T>(path);
export const post = <T,>(path: string, body?: unknown) => api<T>(path, { method: "POST", body: body ?? {} });
export const patch = <T,>(path: string, body: unknown) => api<T>(path, { method: "PATCH", body });
export const put = <T,>(path: string, body: unknown) => api<T>(path, { method: "PUT", body });
