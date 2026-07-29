import type { SessionUser, TokenPairResponse } from "./types";

const REFRESH_TOKEN_STORAGE_KEY = "book_api_refresh_token";
const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "http://localhost:8000";

// Access token lives in memory only (never localStorage) to limit XSS exposure; the
// refresh token persists so a page reload can silently restore the session.
let accessToken: string | null = null;
let refreshToken: string | null = null;
let accessTokenExpiresAt: number | null = null;
let currentUser: SessionUser | null = null;

let refreshTimer: ReturnType<typeof setTimeout> | null = null;
let inFlightRefresh: Promise<boolean> | null = null;
let authFailureHandler: (() => void) | null = null;

const listeners = new Set<() => void>();
const notify = () => listeners.forEach((listener) => listener());

export function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function getAccessToken(): string | null {
  return accessToken;
}

export function getUser(): SessionUser | null {
  return currentUser;
}

export function getAccessTokenExpiresAt(): number | null {
  return accessTokenExpiresAt;
}

export function onAuthFailure(handler: () => void): void {
  authFailureHandler = handler;
}

function scheduleProactiveRefresh(expiresInSeconds: number) {
  if (refreshTimer) clearTimeout(refreshTimer);
  const delayMs = Math.max((expiresInSeconds - 15) * 1000, 1000);
  refreshTimer = setTimeout(() => {
    void refreshOnce();
  }, delayMs);
}

export function setSession(pair: TokenPairResponse): void {
  accessToken = pair.access_token;
  refreshToken = pair.refresh_token;
  accessTokenExpiresAt = Date.now() + pair.expires_in * 1000;
  currentUser = pair.user;
  localStorage.setItem(REFRESH_TOKEN_STORAGE_KEY, pair.refresh_token);
  scheduleProactiveRefresh(pair.expires_in);
  notify();
}

export function clearSession(): void {
  accessToken = null;
  refreshToken = null;
  accessTokenExpiresAt = null;
  currentUser = null;
  if (refreshTimer) clearTimeout(refreshTimer);
  refreshTimer = null;
  localStorage.removeItem(REFRESH_TOKEN_STORAGE_KEY);
  notify();
}

/**
 * Demo affordance for the walkthrough video: backdates the locally-tracked expiry so
 * the NEXT request's pre-flight check (see client.ts's ensureFreshToken) proactively
 * refreshes before sending, exercising the real refresh path on demand instead of
 * waiting out the real 2-minute expiry.
 *
 * Deliberately does NOT corrupt the token string itself -- that would invalidate its
 * signature and make the backend reject it as TOKEN_INVALID rather than
 * TOKEN_EXPIRED, which the client only auto-refreshes on. Backdating the clock alone
 * still leaves a genuinely valid, unexpired token as the fallback if the pre-flight
 * check is ever bypassed.
 */
export function forceExpireAccessToken(): void {
  if (!accessToken) return;
  accessTokenExpiresAt = Date.now() - 1000;
  notify();
}

async function performRefresh(): Promise<boolean> {
  if (!refreshToken) return false;
  try {
    const resp = await fetch(`${API_BASE_URL}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
    if (!resp.ok) return false;
    setSession((await resp.json()) as TokenPairResponse);
    return true;
  } catch {
    return false;
  }
}

/**
 * Single-flight: several requests can hit 401 TOKEN_EXPIRED at once (e.g. the books
 * list and the nav bar both firing on load). They must all await the SAME refresh
 * call — with rotation enabled, a second concurrent call would find the first
 * refresh token already consumed and revoke the whole session (REFRESH_REUSED).
 */
export function refreshOnce(): Promise<boolean> {
  if (!inFlightRefresh) {
    inFlightRefresh = performRefresh().finally(() => {
      inFlightRefresh = null;
    });
  }
  return inFlightRefresh;
}

export async function bootstrapSession(): Promise<void> {
  const storedRefreshToken = localStorage.getItem(REFRESH_TOKEN_STORAGE_KEY);
  if (!storedRefreshToken) return;
  refreshToken = storedRefreshToken;
  const ok = await refreshOnce();
  if (!ok) clearSession();
}

export function triggerAuthFailure(): void {
  clearSession();
  authFailureHandler?.();
}

export { API_BASE_URL };
