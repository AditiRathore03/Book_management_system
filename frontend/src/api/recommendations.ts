import { apiFetch } from "./client";
import type { RecommendationsResponse } from "./types";

export async function fetchRecommendations(userId: number, limit = 10): Promise<RecommendationsResponse> {
  return apiFetch<RecommendationsResponse>(`/users/${userId}/recommendations?limit=${limit}`);
}
