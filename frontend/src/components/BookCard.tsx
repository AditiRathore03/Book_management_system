import type { Book } from "../api/types";

export type ReserveStatus = "idle" | "loading" | "success" | "error";

export interface ReserveState {
  status: ReserveStatus;
  code?: string;
  message?: string;
}

interface BookCardProps {
  book: Book;
  reserveState: ReserveState;
  onReserve: (bookId: number) => void;
}

export function BookCard({ book, reserveState, onReserve }: BookCardProps) {
  const soldOut = book.stock_count <= 0;
  const isLoading = reserveState.status === "loading";
  const alreadyReserved = reserveState.status === "success" || reserveState.code === "ALREADY_RESERVED";

  return (
    <li className="book-card">
      <h3>{book.title}</h3>
      <p className="book-meta">{book.author}</p>
      <p className="book-meta">
        {book.genre} · {book.rating !== null ? `${book.rating.toFixed(1)}★` : "No ratings yet"}
      </p>
      <p className="book-stock">{soldOut ? "Out of stock" : `${book.stock_count} in stock`}</p>

      <button type="button" disabled={soldOut || isLoading || alreadyReserved} onClick={() => onReserve(book.id)}>
        {isLoading ? "Reserving…" : alreadyReserved ? "Reserved" : soldOut ? "Sold out" : "Reserve"}
      </button>

      {reserveState.status === "error" && reserveState.code === "OUT_OF_STOCK" && (
        <p className="banner banner-warning">Sorry — this one just sold out. 0 copies left.</p>
      )}
      {reserveState.status === "error" && reserveState.code === "ALREADY_RESERVED" && (
        <p className="banner banner-warning">You've already reserved this book.</p>
      )}
      {reserveState.status === "error" && reserveState.code === "BOOK_NOT_FOUND" && (
        <p className="banner banner-error">This book no longer exists.</p>
      )}
      {reserveState.status === "error" &&
        !["OUT_OF_STOCK", "ALREADY_RESERVED", "BOOK_NOT_FOUND"].includes(reserveState.code ?? "") && (
          <p className="banner banner-error">{reserveState.message ?? "Couldn't reserve this book. Please try again."}</p>
        )}
      {reserveState.status === "success" && <p className="banner banner-success">Reserved!</p>}
    </li>
  );
}
