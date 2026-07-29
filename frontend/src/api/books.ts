import { apiFetch } from "./client";
import type { PaginatedBooks, PaginatedReviews, ReservationCreated } from "./types";

export interface BookFilters {
  genre?: string;
  minRating?: number;
  page?: number;
  pageSize?: number;
}

export async function fetchBooks(filters: BookFilters = {}): Promise<PaginatedBooks> {
  const params = new URLSearchParams();
  if (filters.genre) params.set("genre", filters.genre);
  if (filters.minRating) params.set("min_rating", String(filters.minRating));
  params.set("page", String(filters.page ?? 1));
  params.set("page_size", String(filters.pageSize ?? 12));

  return apiFetch<PaginatedBooks>(`/books?${params.toString()}`, { auth: false });
}

export async function reserveBook(bookId: number): Promise<ReservationCreated> {
  return apiFetch<ReservationCreated>(`/books/${bookId}/reserve`, { method: "POST" });
}

export async function fetchBookReviews(bookId: number, page = 1): Promise<PaginatedReviews> {
  return apiFetch<PaginatedReviews>(`/books/${bookId}/reviews?page=${page}`, { auth: false });
}
