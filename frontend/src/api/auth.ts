import { apiFetch } from "./client";
import { setSession } from "./session";
import type { TokenPairResponse } from "./types";

export async function loginUser(email: string, password: string): Promise<void> {
  const data = await apiFetch<TokenPairResponse>("/auth/login", {
    method: "POST",
    body: { email, password },
    auth: false,
  });
  setSession(data);
}

export async function registerUser(name: string, email: string, password: string): Promise<void> {
  const data = await apiFetch<TokenPairResponse>("/auth/register", {
    method: "POST",
    body: { name, email, password },
    auth: false,
  });
  setSession(data);
}
