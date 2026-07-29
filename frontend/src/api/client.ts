import { API_BASE_URL, getAccessToken, getAccessTokenExpiresAt, refreshOnce, triggerAuthFailure } from "./session";

export class ApiError extends Error {
  code: string;
  status: number;

  constructor(code: string, message: string, status: number) {
    super(message);
    this.code = code;
    this.status = status;
  }
}

interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "DELETE";
  body?: unknown;
  /** Whether to attach the Authorization header. Defaults to true. */
  auth?: boolean;
}

interface ErrorBody {
  code: string;
  message: string;
}

async function parseErrorBody(resp: Response): Promise<ErrorBody> {
  const data = await resp.json().catch(() => null);
  if (data?.error?.code) {
    return { code: data.error.code, message: data.error.message ?? "Request failed." };
  }
  // FastAPI's default validation-error shape (422s that never reach our AppError handler).
  if (Array.isArray(data?.detail)) {
    const message = data.detail.map((d: { msg?: string }) => d.msg).filter(Boolean).join("; ");
    return { code: "VALIDATION_ERROR", message: message || "Please check your input." };
  }
  return { code: "UNKNOWN_ERROR", message: "Something went wrong. Please try again." };
}

export async function apiFetch<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, auth = true } = options;

  // Pre-flight check: if we already know client-side the token is past its expiry
  // (proactive timer hasn't fired yet, laptop was asleep, or the demo's "force
  // expire" button was used), refresh before sending instead of making a doomed
  // request and waiting for a 401.
  if (auth) {
    const expiresAt = getAccessTokenExpiresAt();
    if (expiresAt !== null && Date.now() >= expiresAt) {
      await refreshOnce();
    }
  }

  const doFetch = (): Promise<Response> => {
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (auth) {
      const token = getAccessToken();
      if (token) headers.Authorization = `Bearer ${token}`;
    }
    return fetch(`${API_BASE_URL}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  };

  let resp = await doFetch();

  if (resp.status === 401 && auth) {
    const { code } = await parseErrorBody(resp.clone());
    if (code === "TOKEN_EXPIRED") {
      const refreshed = await refreshOnce();
      if (refreshed) {
        resp = await doFetch();
      } else {
        triggerAuthFailure();
      }
    } else {
      // TOKEN_INVALID, missing token, etc. -- refreshing won't help.
      triggerAuthFailure();
    }
  }

  if (!resp.ok) {
    const { code, message } = await parseErrorBody(resp);
    throw new ApiError(code, message, resp.status);
  }

  if (resp.status === 204) return undefined as T;
  return (await resp.json()) as T;
}
