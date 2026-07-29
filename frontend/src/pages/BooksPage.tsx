import { useEffect, useState } from "react";

import { fetchBooks, reserveBook } from "../api/books";
import { ApiError } from "../api/client";
import type { PaginatedBooks } from "../api/types";
import { BookCard, type ReserveState } from "../components/BookCard";

// Mirrors backend/app/seed.py's GENRES list -- kept in sync manually since the
// frontend has no direct line of sight into the Python seed data.
const GENRES = [
  "Fiction", "Non-Fiction", "Sci-Fi", "Fantasy", "Mystery",
  "Romance", "Biography", "History", "Horror", "Poetry",
];

export function BooksPage() {
  const [genre, setGenre] = useState("");
  const [minRating, setMinRating] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<PaginatedBooks | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reserveStates, setReserveStates] = useState<Record<number, ReserveState>>({});

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setLoadError(null);

    fetchBooks({ genre: genre || undefined, minRating: minRating ? Number(minRating) : undefined, page })
      .then((result) => {
        if (!cancelled) setData(result);
      })
      .catch((err: unknown) => {
        if (!cancelled) setLoadError(err instanceof ApiError ? err.message : "Couldn't load books.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [genre, minRating, page]);

  async function handleReserve(bookId: number) {
    setReserveStates((prev) => ({ ...prev, [bookId]: { status: "loading" } }));
    try {
      const result = await reserveBook(bookId);
      setReserveStates((prev) => ({ ...prev, [bookId]: { status: "success" } }));
      setData((prev) =>
        prev
          ? {
              ...prev,
              items: prev.items.map((b) => (b.id === bookId ? { ...b, stock_count: result.remaining_stock } : b)),
            }
          : prev
      );
    } catch (err) {
      if (err instanceof ApiError) {
        setReserveStates((prev) => ({ ...prev, [bookId]: { status: "error", code: err.code, message: err.message } }));
        if (err.code === "OUT_OF_STOCK") {
          // The card's stock was stale (another user beat us to it) -- correct it
          // immediately so the button disables instead of inviting another failed try.
          setData((prev) =>
            prev ? { ...prev, items: prev.items.map((b) => (b.id === bookId ? { ...b, stock_count: 0 } : b)) } : prev
          );
        }
      } else {
        setReserveStates((prev) => ({
          ...prev,
          [bookId]: { status: "error", message: "Network error. Please try again." },
        }));
      }
    }
  }

  return (
    <div className="books-page">
      <h1>Books</h1>

      <div className="filter-bar">
        <label>
          Genre
          <select
            value={genre}
            onChange={(e) => {
              setGenre(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All genres</option>
            {GENRES.map((g) => (
              <option key={g} value={g}>
                {g}
              </option>
            ))}
          </select>
        </label>
        <label>
          Min rating
          <select
            value={minRating}
            onChange={(e) => {
              setMinRating(e.target.value);
              setPage(1);
            }}
          >
            <option value="">Any</option>
            {[1, 2, 3, 4, 5].map((r) => (
              <option key={r} value={r}>
                {r}+
              </option>
            ))}
          </select>
        </label>
      </div>

      {loading && <p className="page-loading">Loading books…</p>}
      {loadError && <p className="banner banner-error">{loadError}</p>}

      {data && (
        <>
          {data.items.length === 0 ? (
            <p>No books match these filters.</p>
          ) : (
            <ul className="book-grid">
              {data.items.map((book) => (
                <BookCard
                  key={book.id}
                  book={book}
                  reserveState={reserveStates[book.id] ?? { status: "idle" }}
                  onReserve={handleReserve}
                />
              ))}
            </ul>
          )}

          <div className="pagination">
            <button type="button" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
              Previous
            </button>
            <span>
              Page {data.page} of {data.pages}
            </span>
            <button type="button" disabled={page >= data.pages} onClick={() => setPage((p) => p + 1)}>
              Next
            </button>
          </div>
        </>
      )}
    </div>
  );
}
