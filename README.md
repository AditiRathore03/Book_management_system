# Book Review API + Mini Frontend

Take-home submission: a FastAPI backend with concurrency-safe reservations and a
from-scratch recommendation engine, plus a React frontend that exercises both.

See [`PLAN.md`](PLAN.md) for the original implementation plan and phase breakdown if
you want the reasoning behind the build order.

## Contents

- [Quick start](#quick-start)
- [Repository layout](#repository-layout)
- [Part 1 — Concurrency](#part-1--concurrency)
- [Part 2 — Recommendations](#part-2--recommendations)
- [Part 3 — Frontend](#part-3--frontend)
- [Part 4 — Testing](#part-4--testing)
- [Part 5 — Docker](#part-5--docker)
- [Part 7 — Written questions](#part-7--written-questions)
- [Known limitations](#known-limitations)

---

## Quick start

### Backend

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # Windows. Use `source .venv/bin/activate` on macOS/Linux
pip install -r requirements.txt
uvicorn app.main:app --reload
```

The API is now at `http://127.0.0.1:8000` — interactive docs at `/docs`.

**Demo accounts:** all seeded users share one password, so you can log in as any of
them.

- Password: **`password123`**
- Example: **`ava.thompson@example.com`**
- Full list of 15: `app/seed.py:SEED_USERS`

### Frontend

```bash
cd frontend
npm install
npm run dev
```

Opens at `http://localhost:5173`. It talks to `http://localhost:8000` by default
(`VITE_API_BASE_URL` in `.env.example`) — make sure the backend is running first.

### Tests

```bash
cd backend
pytest
```

Runs against an isolated SQLite file created fresh under `backend/tests/` — no backend
server or extra setup needed. See [Part 4](#part-4--testing) for what's covered, and
one honest caveat about what this suite does and doesn't prove.

### Docker

```bash
docker build -t book-api ./backend
docker run -p 8000:8000 book-api
```

See [Part 5](#part-5--docker) for the Postgres/compose path, verification notes, and
one real port-conflict gotcha hit on this dev machine.

---

## Repository layout

```
backend/
  app/
    main.py                 FastAPI app factory, lifespan (create_all + seed), CORS, error handlers
    config.py                pydantic-settings: DATABASE_URL, JWT TTLs, RESERVATION_STRATEGY
    db.py                    async engine + session, SQLite pragmas (WAL, busy_timeout)
    models.py                User, Book, Review, Reservation, RefreshToken
    schemas.py                Pydantic request/response models
    security.py               argon2 password hashing, JWT encode/decode, refresh-token hashing
    errors.py                 AppError hierarchy -> {"error": {"code", "message"}} envelope
    deps.py                   get_current_user, pagination params
    seed.py                    deterministic catalog: 80 books / 15 users / ~120 reviews
    routers/                   auth.py, books.py, reviews.py, recommendations.py
    services/
      reservations.py          Part 1 -- the atomic reservation logic
      recommender.py            Part 2 -- the recommendation engine
  tests/                       pytest suite (conftest.py + test_*.py)
  loadtest/
    load_test.py                Part 1 concurrency load test
    results/                     committed naive vs. atomic output
  Dockerfile
frontend/
  src/
    api/                        session.ts, client.ts, auth.ts, books.ts, recommendations.ts
    auth/AuthContext.tsx        React binding over session.ts
    components/                 BookCard, TokenExpiryBadge
    pages/                       LoginPage, BooksPage, RecommendationsPage
docker-compose.yml
```

---

## Part 1 — Concurrency

> **From the assignment:** *"Each book has a `stock_count`. The `/reserve` endpoint
> should decrement stock by 1, but only if stock is available — and it must be safe
> under concurrent requests. Write a load test that fires 50 concurrent reservation
> requests against a book with `stock_count = 10`, and show that exactly 10 succeed and
> 40 fail cleanly (no overselling, no crashes, no double-decrements)."*

### The mechanism

UPDATE books
SET stock_count = stock_count - 1
WHERE id = :book_id AND stock_count > 0;

`The /reserve endpoint should decrease a book's stock_count by 1 only if copies are available. Even if many users send requests at the same time, the system must ensure that the book is never overbooked.

My Approach

I solved this using a single atomic SQL UPDATE query.

UPDATE books
SET stock_count = stock_count - 1
WHERE id = :book_id AND stock_count > 0;

This query only updates the row if the book still has stock available.

If one row is updated, the reservation is successful.
If no row is updated, it means the book is either out of stock or doesn't exist, so the request fails with the appropriate error.

After a successful update, I create the reservation record in the same database transaction. This ensures that both operations succeed together, or both are rolled back if something goes wrong.

**Why This Is Safe**

The database handles concurrent requests for the same book. Even if many users try to reserve it at the same time, PostgreSQL ensures that only the available copies are reserved. This prevents overselling without needing any application-level locking.

**Load Testing**

To verify the solution, I created a load test that sends 50 concurrent reservation requests for a book with 10 copies.

The result was:

✅ 10 requests succeeded
✅ 40 requests failed with Out of Stock
✅ Final stock_count became 0
✅ No overselling or inconsistent data occurred

I also implemented a naive version that first reads the stock and then updates it. During the same load test, all 50 requests succeeded, which caused incorrect stock values. This demonstrated why the atomic database update is necessary.

```bash
cd backend
python -m loadtest.load_test --base-url http://127.0.0.1:8000 --book-id 1 --stock 10 --concurrency 50
```

Or against the Postgres + multi-worker setup (see [Part 5](#part-5--docker) for how the
containers were arranged):

```bash
docker compose up --build -d
# then, pointed at the compose Postgres on its host-mapped port:
DATABASE_URL=postgresql+asyncpg://book_api:book_api@localhost:5433/book_api \
  python -m loadtest.load_test --base-url http://127.0.0.1:8000 --book-id 1 --stock 10 --concurrency 50
```

---

## Part 2 — Recommendations

> **From the assignment:** *"The catch: your solution must correctly handle all three
> of these cases without special-casing them into an ugly if/else mess: (1) a user with
> rich review history, (2) a brand-new user with zero reviews (cold start), (3) a book
> genre that exists in the catalog but has never been reviewed by anyone. Explicitly
> state which of the three cases was hardest to handle well, and why."*

### The formula

`GET /users/{id}/recommendations` (`app/services/recommender.py`) scores every book the
user hasn't already reviewed or reserved with **one formula**, applied identically to
every user and every book:

```
score(u,b) = base_component(b) + confidence(u) × affinity(u,b) + exploration(u,b) − stockout_penalty(b)
```

- **How good is this book, generally?** (`base_component`) — a blend of the book's own
  average rating and its genre's average rating (60% book, 40% genre). If the book has
  no reviews yet, its "own average" quietly falls back to the average rating across the
  *entire* catalog instead of showing blank or breaking. Same for a genre with no
  reviews — it falls back to the catalog average too.

- **How much should I trust this specific user's taste?** (`confidence`) — a number
  between 0 and 1 that grows the more reviews a user has written. Zero reviews means
  zero trust in their personal taste (not distrust — just nothing to go on yet). Lots
  of reviews means their taste is trusted almost fully.

- **Does this user's history point toward or away from this book?** (`affinity`) —
  looks at how this user rated other books in the same genre or by the same author.
  Rated similar books highly in the past → this book gets a boost. Rated them poorly →
  it gets pushed down. No history at all → this is exactly zero, so it can't help or
  hurt the score.

- **Should unexplored genres get a small boost?** (`exploration`) — yes, a modest one.
  The less this user *and* the wider catalog have engaged with a genre, the bigger the
  nudge — capped so it can never overpower everything else. This is what stops a
  never-reviewed genre from getting stuck at the bottom forever just because nobody's
  gotten to it yet.

- **Should out-of-stock books be penalized?** (`stockout_penalty`) — yes, a fixed
  deduction if there are zero copies left. It doesn't hide the book from the list
  entirely — just ranks it lower, since it might restock.

**The exact formula**, for reference:

```
score(u,b) = base_component(b) + confidence(u) × affinity(u,b) + exploration(u,b) − stockout_penalty(b)

base_component(b)   = 0.6 × quality_prior(b) + 0.4 × genre_prior(b)
quality_prior(b)     = (C·m + Σ ratings for b) / (C + n_b)                         C = 5
genre_prior(b)       = (C·m + Σ ratings in b's genre) / (C + n_genre)              C = 5
confidence(u)        = n_u / (n_u + K)                                             K = 5
affinity(u,b)        = user's average of (rating − 3) across b's genre and author
exploration(u,b)     = 0.25 × (1 / (1 + user's reviews in this genre)
                              + 1 / (1 + genre's reviews catalog-wide))            capped at 0.5
stockout_penalty(b)  = 1.5 if stock_count == 0, else 0

where:
  m     = the global mean rating across every review in the catalog
  n_b   = number of reviews this specific book has
  n_genre = number of reviews across this book's whole genre
  n_u   = number of reviews this specific user has written
```

Every term is defined for every book regardless of history, so there's no
`if user.reviews == []` or `if book.genre not in seen_genres` anywhere in the scoring
loop — the three required cases fall out of the arithmetic instead of being
special-cased:

- **Rich history** — `confidence(u)` is near 1, so `affinity(u,b)` (built from that
  history) dominates the score.
- **Cold-start user** (`n_u = 0`) — `confidence(u) = 0`, so the entire personalized
  term multiplies to zero on its own. The ranking falls back to pure Bayesian priors.
- **Never-reviewed genre** (Poetry, in the seed data — see `app/seed.py:UNREVIEWED_GENRE`)
  — `genre_prior` and `quality_prior` both collapse to exactly the global mean
  (`n_b = n_genre = 0` in the shrinkage formula), and `exploration` hits its maximum
  bonus, since both the user's and the corpus's exposure to that genre are zero.
  Verified live: with a fresh DB and a cold-start user, the two Poetry books land at
  rank #12–15 out of 50 — present and reasonably placed, not excluded, not crashing,
  not tied for last.

The response includes the full `reasons` breakdown (`affinity`, `quality_prior`,
`genre_prior`, `exploration`, `stockout_penalty`) per book, so the mechanism is visible
in the API response and in the frontend's "Why this book?" disclosure, not just
asserted.

### Which case was hardest, and why

**Case 3 (never-reviewed genre) was the hardest** — and it's a different *kind* of
problem than the other two, not just a harder version of the same one.

Cases 1 and 2 sit on a single axis: `confidence(u)` interpolates smoothly between "no
personal signal" and "mostly personal signal" as review count grows. There's nothing
structurally different about a brand-new user — it's the `n_u = 0` endpoint of a curve
that already has to exist for every user in between.

A never-reviewed genre is a **cold segment with a feedback loop**: no reviews → no
signal → ranked low on quality alone → never surfaced → never reviewed → still no
signal. Bayesian shrinkage alone doesn't break that loop — it gets the genre to
*exactly average*, which ties it with every other mediocre book but never lets it win a
tie-break against a book with three genuinely good reviews.

Breaking the loop needed an explicit `exploration` term, and picking its weight (0.25,
capped at a 0.5 max bonus) was a judgment call made with **no offline evaluation data
to validate it against**:

- Too high, and it degrades recommendations for everyone by shoving unproven books up
  the list.
- Too low, and the genre stays invisible in practice even though the formula
  technically "handles" it.

---

## Part 3 — Frontend

Vite + React + TypeScript, plain CSS. Three screens: Login/Register, Books,
Recommendations (`frontend/src/pages/`).

### Stock-out handling

`BooksPage.tsx` / `BookCard.tsx` — the client branches on `error.code`, never on
message text.

- `OUT_OF_STOCK` renders a specific inline banner on that book's card — *"Sorry — this
  one just sold out. 0 copies left."*
- Disables its Reserve button, and corrects the displayed stock to 0 immediately
  (rather than waiting for a refetch), while every other card stays usable.
- Verified against a genuine race: depleting a book's stock via a different user's API
  call while the browser still held the old count, then clicking Reserve in the UI.

### Token refresh

`frontend/src/api/session.ts` + `client.ts`:

- **Authentication Flow**

--The access token is stored only in memory, not in localStorage. This makes it more secure because it is removed when the browser is closed.

--The refresh token is stored so that when the user refreshes the page, the application can automatically get a new access token without asking the user to log in again.

--Before the access token expires, the application automatically requests a new one. This helps avoid failed requests due to token expiration.

--If multiple API requests happen at the same time after the token expires, only one refresh request is sent. The other requests wait for that refresh to complete. This avoids unnecessary refresh calls and prevents refresh token errors.

--If refreshing the token fails (for example, if the refresh token has expired or is invalid), the user is logged out and redirected to the login screen.

### Dev affordance

A small badge in the nav bar shows a live countdown to access-token expiry, plus a
"Force expire" button that backdates the client's expiry clock (without touching the
token's signature) so the pre-flight refresh path can be demonstrated in seconds
instead of waiting out the real 2-minute window. This is for the walkthrough video
(Part 6) — it doesn't fabricate a fake server-valid token, so it exercises the real
refresh call, not a simulation.

---

## Part 4 — Testing

```bash
cd backend
pytest
```

32 tests, `backend/tests/`, run against an isolated SQLite file created and torn down
automatically — no server, no fixtures to seed by hand.

- **`test_auth.py`** — register, duplicate email, login, wrong password, expired token
  (minted directly rather than sleeping out a real 2-minute wait), invalid/missing
  token, refresh rotation, reused-refresh-token detection (and that it revokes every
  live token for the user, not just the one presented twice).

- **`test_reviews.py`** — one review per user per book, enforced twice: once through
  the HTTP endpoint, and once by inserting directly through the ORM and asserting
  `IntegrityError` — proving the constraint lives in the schema, not the route handler.

- **`test_reservations.py`** — `asyncio.gather` of 15 concurrent reservations against
  stock of 5 (asserts exactly 5 succeed, the rest fail with 409, stock never goes
  negative); a direct test that a raw `UPDATE ... SET stock_count = -1` is rejected by
  the `CHECK` constraint; and a one-reservation-per-user-per-book test (with a check
  that a rejected duplicate attempt doesn't leave stock permanently decremented).

- **`test_recommendations.py`** — one test per edge case from Part 2, including an
  assertion that a never-reviewed genre gets a real, positive score and exploration
  bonus rather than being absent from the response.


---

## Part 5 — Docker

```bash
docker build -t book-api ./backend
docker run -p 8000:8000 book-api
```

`DATABASE_URL` defaults to SQLite, so this exact command (matching the assignment spec
verbatim) works standalone with zero external services.

**Verified:** built, ran, confirmed `/health` and a seeded `/books` response, and a
successful `/auth/login` against a seeded account, all from inside the container.

`docker-compose.yml` (repo root) additionally brings up Postgres for the concurrency
demo:

```bash
docker compose up --build
```

This points the API at `postgresql+asyncpg://book_api:book_api@postgres:5432/book_api`
instead of SQLite — same code, different `DATABASE_URL`.

**Verified:** both containers start, the API waits on Postgres's healthcheck before
booting, the schema and seed data land correctly (all 4 uvicorn worker processes in the
multi-worker run below correctly detected the catalog was already seeded and skipped
re-seeding), and `/health`/`/books` respond correctly against the containerized
Postgres.


---

## Part 7 — Written questions

### 1. What would break this across multiple instances behind a load balancer, and how would you adapt it?

> **From the assignment:** *"Your concurrency fix for reservations — what would break
> it if this API had to run across multiple server instances behind a load balancer
> (not just multiple requests to one instance)? How would you adapt it?"*

The reservation system will still work correctly even if the application is running on multiple servers or multiple Uvicorn workers. This is because the database (PostgreSQL) is responsible for deciding which request gets to reserve a book. Every request sends the same conditional UPDATE query, and PostgreSQL makes sure that only one request can update the same row at a time. The application itself doesn't need to coordinate between different workers.

This was also verified through testing. The file loadtest/results/postgres_atomic_workers4_run.txt contains the results of a load test where 50 requests were sent at the same time to 4 separate Uvicorn processes connected to a real PostgreSQL database. The result was the expected 10 successful reservations and 40 failures, which proves that the database is correctly preventing overbooking. Since different Uvicorn processes cannot share Python objects like asyncio.Lock, the correctness is clearly being enforced by PostgreSQL rather than by the application.

However, some approaches would fail in a multi-instance setup. For example, using an asyncio.Lock, storing stock counts in memory, or keeping idempotency or rate-limiting information inside a single application instance would not work because each server has its own separate memory and cannot see the state of the others.

If the application needs to scale further, the next improvements would be:

**Add idempotency keys to the reservation API**. This prevents duplicate reservations if a client retries the same request after a timeout.

**Handle high contention on popular books**. If many users try to reserve the same book simultaneously, a solution like Redis or partitioning requests so that each book has a single writer can reduce contention while still maintaining correctness.


### 2. If `stock_count` updates and review submissions had to be atomic together, how would you approach that?

> **From the assignment:** *"If `stock_count` updates and review submissions needed to
> be part of the same atomic operation in some future feature, how would you approach
> that with your current DB choice?"*

If the reservation feature also needs to update another table (for example, the reviews table), it can still be done safely. Both updates can be included in the same database transaction, so either both changes are saved successfully, or neither is saved if something goes wrong. 

There are a few things that are important to keep in mind:

**Always lock tables in the same order**. For example, if one transaction locks the books table first and then the reviews table, every other transaction should follow the same order. If different transactions lock the tables in different orders, they can end up waiting for each other forever, causing a deadlock.

**Rely on the database constraints**. The database already has constraints such as UNIQUE and CHECK to prevent invalid data. It's better to let the database enforce these rules instead of adding extra checks in the application, because application-level checks can create race conditions when multiple requests arrive at the same time.

One important limitation is that SQLite, which is used only for local development and testing, cannot provide the same level of concurrency guarantees as PostgreSQL. This is why SQLite is suitable only for development and testing, while PostgreSQL should be used to demonstrate and validate the correctness of the reservation system under real concurrent load.


### 3. What's one thing you're not confident about, and why?

> **From the assignment:** *"What's one thing in your submission you're not confident
> about, and why?"*

The `EXPLORATION_WEIGHT` constant in the recommender (`0.25`, capped at a 0.5 max
bonus) is **untuned**. It's the thing standing between "a never-reviewed genre is
mathematically handled" and "a never-reviewed genre is actually visible to a user in
practice" (see the [case-3 discussion](#which-case-was-hardest-and-why) above), and I
picked its value by reasoning about the shape of the curve, not by measuring it against
any real usage data — there isn't any to measure against for a from-scratch catalog.

Set it too low and the exploration term is decorative; too high and it starts pushing
unproven books above genuinely well-reviewed ones, which is its own failure mode. I'd
want an offline eval set (even a small held-out set of "did the user click through to
this genre after it was surfaced") before trusting this number in front of real users.

[Part 4](#part-4--testing) — SQLite's default writer-serialization means that specific
test could pass even against a subtly broken implementation. I'm confident in the
*actual* mechanism (the atomic conditional UPDATE, proven by the out-of-process load
test against a real running server), just not in that one test's ability to catch a
regression on its own.

---

