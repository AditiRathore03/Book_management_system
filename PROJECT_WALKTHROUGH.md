# Project Walkthrough — read this to understand everything

This is a plain-language, file-by-file tour of the project, plus the actual *flows*
(what happens, in what order, when you click something). It's written for you to read
alongside the code, not as a replacement for reading the code. `README.md` is the
graded submission document (setup instructions, design rationale, Part 7 answers) —
this file is your personal map of "what lives where and why."

---

## 1. The big picture

Three moving pieces:

```
┌─────────────┐        HTTP/JSON         ┌──────────────┐        SQL         ┌────────────┐
│  Frontend   │  ───────────────────▶   │   Backend     │  ─────────────▶   │  Database   │
│  (React,    │  ◀───────────────────   │   (FastAPI,   │  ◀─────────────   │  (SQLite or │
│  port 5173) │                          │   port 8000)  │                   │  Postgres)  │
└─────────────┘                          └──────────────┘                   └────────────┘
```

- **Frontend**: a React app running in your browser. It has no database access of its
  own — every piece of data it shows came from an HTTP request to the backend.
- **Backend**: a FastAPI (Python) server. This is where *all* the logic lives — auth,
  the reservation/concurrency handling, the recommendation scoring. It's the only thing
  that talks to the database.
- **Database**: either a SQLite file on disk (default, zero setup) or a Postgres server
  (only when you explicitly run it via Docker). See the Postgres clarification above —
  short version: SQLite unless you ran `docker compose up`.

Nothing in the frontend can bypass the backend. Every button click either does nothing
locally (like changing a filter dropdown, which just re-triggers a fetch) or fires an
HTTP request.

---

## 2. Backend, file by file

All under `backend/app/`.

### `config.py`
One `Settings` object, read once at startup from environment variables (or `.env` if
you have one, or hardcoded defaults if neither exists). This is where `DATABASE_URL`,
the JWT secret, token expiry times, and `RESERVATION_STRATEGY` (`atomic` vs `naive`)
come from. Every other file imports `settings` from here rather than reading
environment variables itself.

### `db.py`
Creates the actual database connection (`engine`) using whatever `DATABASE_URL` is in
`config.py`. Also sets some SQLite-only tuning (WAL mode, busy timeout) — these lines
are skipped entirely if you're on Postgres. Exposes `get_session()`, which every
endpoint uses to get a database session for the duration of one request.

### `models.py`
The five database tables, as Python classes:
- `User` — name, email, hashed password
- `Book` — title, author, genre, rating, `stock_count`
- `Review` — links a user to a book with a rating/comment. Has a `UNIQUE(user_id,
  book_id)` constraint baked into the table itself — this is *why* a user can't review
  the same book twice, enforced by the database, not just by application code.
- `Reservation` — records that a user reserved a book
- `RefreshToken` — tracks issued refresh tokens so they can be rotated/revoked

`Book.stock_count` also has a `CHECK (stock_count >= 0)` constraint — the database will
physically refuse to let stock go negative, no matter what code tries to write to it.

### `security.py`
Password hashing (argon2) and JWT creation/verification. Nothing in here talks to the
database — it's pure "given a password, hash it" / "given a user ID, make a signed
token" logic.

### `errors.py`
A family of exception classes (`OutOfStockError`, `DuplicateReviewError`,
`TokenExpiredError`, etc.), each with an HTTP status code and a short machine-readable
`code` string attached. When one of these is raised anywhere in the app, `main.py`
catches it and turns it into a JSON response like:
```json
{"error": {"code": "OUT_OF_STOCK", "message": "Book 5 is out of stock"}}
```
The frontend reads `error.code` (not the message text) to decide what to show you.

### `deps.py`
`get_current_user` — this runs before any "protected" endpoint. It reads the
`Authorization: Bearer <token>` header, verifies the JWT, and either returns the
matching `User` or raises `TokenExpiredError`/`TokenInvalidError`. Also has
`PageParams`, a tiny helper for `?page=&page_size=` query params.

### `seed.py`
Runs once, on startup, only if the `books` table is empty. Creates 80 books, 15 users
(password `password123` for all of them), and ~120 reviews — with one genre (Poetry)
deliberately left with zero reviews, on purpose, so the recommendation engine has a
real "never-reviewed genre" case to handle.

### `schemas.py`
Pydantic models — the shape of every request body and response body. `RegisterRequest`,
`BookPublic`, `RecommendationItem`, etc. These are what FastAPI uses to validate
incoming JSON and to auto-generate the `/docs` page.

### `services/reservations.py` — the concurrency-critical file
`reserve_book()` is called by the `/books/{id}/reserve` endpoint. It does one atomic
SQL statement:
```sql
UPDATE books SET stock_count = stock_count - 1
WHERE id = :book_id AND stock_count > 0
```
If that affects 0 rows, the book was already out of stock — clean failure, no
reservation created. If it affects 1 row, a `Reservation` row is inserted in the *same*
database transaction. There's a second function in here too, `_reserve_naive`, which is
a **deliberately broken** version (read stock, wait a moment, then write) — it only
exists so the load test can demonstrate what overselling looks like when you get this
wrong. It's switched on with `RESERVATION_STRATEGY=naive` and is never used by default.

### `services/recommender.py` — the scoring engine
`recommend_books()` computes a score for every book a user hasn't already reviewed or
reserved, combining: how well-rated the book/genre is (shrunk toward the average so one
lucky 5-star review doesn't dominate), how much this specific user's taste history
points toward or away from that book's genre/author, a small bonus for genres nobody's
explored yet, and a penalty for out-of-stock books. Returns the top N, sorted.

### `routers/` — the actual HTTP endpoints
- `auth.py` → `/auth/register`, `/auth/login`, `/auth/refresh`
- `books.py` → `/books` (list+filter), `/books/{id}/reserve`, `/books/{id}/reviews`
- `reviews.py` → `/reviews` (create)
- `recommendations.py` → `/users/{id}/recommendations`

Each router file is thin on purpose — it parses the request, calls into `services/` (for
the two complex ones) or does a straightforward query (for the simple ones), and shapes
the response using `schemas.py`.

### `main.py`
Wires everything together: creates the FastAPI app, registers all four routers, sets up
CORS (so the browser is allowed to call this from a different port), and registers the
error handler that turns `AppError` exceptions into the `{"error": {...}}` JSON shape.
On startup, it creates the database tables and runs the seed script.

### `tests/` and `loadtest/`
`tests/` is the pytest suite — 30 automated tests, runs against a throwaway SQLite file,
nothing to do with whatever database you're using day-to-day. `loadtest/load_test.py`
is a standalone script (not part of the test suite) that fires 50 simultaneous
reservation requests at a real running server to prove the concurrency handling works
under actual load, not just in a unit test.

---

## 3. Frontend, file by file

All under `frontend/src/`.

### `api/types.ts`
Just TypeScript interfaces mirroring the backend's `schemas.py` — `Book`,
`RecommendationItem`, etc. No logic, just shapes, so the rest of the frontend gets
autocomplete and type-checking against what the API actually returns.

### `api/session.ts` — where your login state actually lives
Holds the access token and refresh token in memory (not `localStorage`, for the access
token — only the refresh token is persisted, so a page reload can silently restore your
session without ever putting the more sensitive access token in browser storage).
Handles the token refresh call itself, and a "proactive" timer that refreshes the token
~15 seconds before it would expire, so under normal use you never actually see a
failure.

### `api/client.ts`
One function, `apiFetch()`, that every other API call goes through. It attaches your
auth token to requests, and if a request comes back with an expired token, it
automatically calls the refresh logic in `session.ts` and retries — this is the "silent
refresh" you don't see happening.

### `api/auth.ts`, `api/books.ts`, `api/recommendations.ts`
Thin wrappers — `loginUser()`, `fetchBooks()`, `reserveBook()`, `fetchRecommendations()`
— each just calls `apiFetch()` with the right URL and typed response.

### `auth/AuthContext.tsx`
The React-specific glue around `session.ts`. Exposes `useAuth()`, which any component
can call to get `{ user, isAuthenticated, login, logout, ... }`. This is what
`RequireAuth` (in `App.tsx`) checks to decide whether to show you a page or bounce you
to `/login`.

### `components/BookCard.tsx`
One book's card in the grid — title, author, genre, stock, the Reserve button, and
whatever error/success message resulted from the last time you clicked Reserve on it.

### `components/TokenExpiryBadge.tsx`
The small badge in the nav bar showing seconds until your token expires, plus the
"Force expire" dev button (backdates the token's clock so you can test/demo the refresh
flow without waiting the real 2 minutes).

### `pages/LoginPage.tsx`, `pages/BooksPage.tsx`, `pages/RecommendationsPage.tsx`
The three actual screens. `BooksPage` owns the genre/rating filter state and the
paginated fetch; `RecommendationsPage` fetches once per logged-in user and renders the
score breakdown.

### `App.tsx`
The routing table — which URL path shows which page, and the `RequireAuth` wrapper that
gates `/books` and `/recommendations` behind being logged in.

---

## 4. Concrete request flows

### Flow: logging in
1. You submit the login form → `LoginPage.tsx` calls `login(email, password)` from
   `AuthContext`.
2. That calls `loginUser()` in `api/auth.ts`, which POSTs to `/auth/login`.
3. Backend's `routers/auth.py` looks up the user by email, checks the password hash
   with `security.py`, and if it matches, mints an access token (JWT, 2-minute expiry)
   and a refresh token (random string, 7-day expiry, stored hashed in the DB).
4. Response comes back with both tokens + your user info. `session.ts` stores them
   (access token in memory, refresh token in `localStorage`) and starts the proactive
   refresh timer.
5. `AuthContext` notices the state changed, `RequireAuth` sees you're now authenticated,
   and you land on `/books`.

### Flow: clicking Reserve (the concurrency-critical one)
1. `BooksPage.tsx` calls `reserveBook(bookId)`.
2. That's a POST to `/books/{id}/reserve` with your access token attached.
3. Backend's `deps.py` verifies your token first — if it's expired, this fails before
   touching the database at all (and the frontend's `client.ts` catches that and
   silently retries after a refresh, so you usually never see it).
4. `routers/books.py` calls `reserve_book()` in `services/reservations.py`, which runs
   the one atomic `UPDATE` described above.
5. Success → a `Reservation` row is created, response includes the new `remaining_stock`
   → `BooksPage.tsx` updates that book's card immediately without re-fetching the whole
   list.
6. Failure (someone else got there first) → `409 OUT_OF_STOCK` → the card shows the
   specific "just sold out" message and disables its own button, without affecting any
   other book on the page.

### Flow: viewing recommendations
1. `RecommendationsPage.tsx` calls `fetchRecommendations(userId)` on mount.
2. Backend's `routers/recommendations.py` checks you're asking for *your own*
   recommendations (not someone else's — `403` otherwise), then calls
   `recommend_books()` in `services/recommender.py`.
3. That function pulls your review history, every book's aggregate rating, and
   genre-level aggregates, computes a score per candidate book, sorts, and returns the
   top N with a breakdown of *why* each one scored what it did.
4. The page renders the list; expanding "Why this book?" shows that breakdown.

### Flow: your token expiring while you're using the app
1. `session.ts`'s proactive timer normally refreshes ~15 seconds early, so this is
   invisible in practice.
2. If it somehow doesn't (laptop was asleep, you hit "Force expire" for a demo), the
   *next* API call's pre-flight check in `client.ts` notices the clock says "expired"
   and refreshes before even sending the request.
3. If the server also rejects the request as expired (belt-and-suspenders fallback),
   `client.ts` catches that specific `401 TOKEN_EXPIRED` response, refreshes, and
   retries the original request once.
4. Only if the refresh call *itself* fails (refresh token also expired/invalid) does the
   app give up, clear your session, and send you back to `/login`.

---

## 5. Where things actually run, and how to check

| What | Command | Port |
|---|---|---|
| Backend, local (SQLite) | `cd backend && uvicorn app.main:app --reload` | 8000 |
| Backend, Docker (SQLite) | `docker run -p 8000:8000 book-api` | 8000 |
| Backend + Postgres, Docker | `docker compose up --build` | API on 8000, Postgres on 5433 |
| Frontend | `cd frontend && npm run dev` | 5173 |

To check what's currently serving port 8000: `docker ps` (if you see containers, Docker
is serving it) — if that's empty, it's whatever local `uvicorn` process you started
manually, using SQLite.
