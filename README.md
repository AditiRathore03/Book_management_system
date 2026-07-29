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

The API is now at `http://127.0.0.1:8000` (interactive docs at `/docs`). On first
startup it creates the schema and seeds the catalog automatically — no separate
migration or seed command needed. No `.env` file is required either: every setting in
`app/config.py` has a working default (SQLite, a dev JWT secret, 2-minute access
tokens). Copy `.env.example` to `.env` only if you want to override something.

**Demo accounts** (all seeded users share one password, so you can log in as any of
them): password `password123`, e.g. `ava.thompson@example.com`. See
`app/seed.py:SEED_USERS` for the full list of 15.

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

Runs against an isolated SQLite file created fresh under `backend/tests/`; no backend
server or extra setup needed. See [Part 4](#part-4--testing) for what's covered and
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

**The mechanism.** `POST /books/{id}/reserve` runs a single atomic conditional UPDATE:

```sql
UPDATE books
   SET stock_count = stock_count - 1
 WHERE id = :book_id AND stock_count > 0
```

(see `app/services/reservations.py:_reserve_atomic`). If it affects zero rows, the book
is either out of stock or doesn't exist, and the request fails cleanly (`409
OUT_OF_STOCK` / `404 BOOK_NOT_FOUND`) — no reservation row is written. If it affects one
row, the `Reservation` insert happens in the **same transaction**, so the decrement and
the reservation record can never disagree; if the insert somehow failed, the rollback
undoes the decrement too.

**Why this is safe, in plain terms:** there's no read-then-decide-then-write gap for a
second request to land in. The database itself serializes access to that row — a
concurrent request that has to wait for this one re-checks `stock_count > 0` against
whatever was actually committed, not against a value it read earlier. That's the whole
mechanism; no application-level locking, no retry loop.

**What was rejected, and why:**

| Approach | Why not |
|---|---|
| `asyncio.Lock` in the app | Only serializes within one process. Breaks silently with multiple workers or multiple instances — see [Part 7 Q1](#part-7--written-questions). |
| `SELECT ... FOR UPDATE` then check then update | Correct, but holds a row lock across a round trip instead of one statement, and SQLite silently ignores `FOR UPDATE` — unsafe on the SQLite fallback path used for dev/tests. |
| Optimistic `version` column + retry | Correct, but adds retry code and wastes work under exactly the kind of contention this endpoint is built to survive. |

**The demo.** `app/services/reservations.py` has a second, deliberately broken code
path (`_reserve_naive`, gated behind `RESERVATION_STRATEGY=naive`) that reads
`stock_count`, sleeps briefly, then writes — a textbook read-then-write race. The load
test (`backend/loadtest/load_test.py`) runs the same 50-concurrent-requests-against-
stock-of-10 scenario against both:

- **naive, single process, SQLite** — [`loadtest/results/naive_run.txt`](backend/loadtest/results/naive_run.txt): all 50 requests "succeeded", final `stock_count` corrupted to 8 (lost updates, not even a clean negative number)
- **atomic, single process, SQLite** — [`loadtest/results/atomic_run.txt`](backend/loadtest/results/atomic_run.txt): exactly 10 succeeded, 40 clean `409`s, final stock exactly 0, reproduced across 3 consecutive runs
- **naive, `uvicorn --workers 4`, real Postgres** — [`loadtest/results/postgres_naive_workers4_run.txt`](backend/loadtest/results/postgres_naive_workers4_run.txt): same bug, now across 4 real OS processes against a real database — all 50 "succeeded", stock corrupted to 9
- **atomic, `uvicorn --workers 4`, real Postgres** — [`loadtest/results/postgres_atomic_workers4_run.txt`](backend/loadtest/results/postgres_atomic_workers4_run.txt): exactly 10 succeeded, 40 clean `409`s, stock exactly 0 — **this is the run that actually proves the guarantee lives in the database, not in Python's single-threaded event loop**, since 4 independent processes can't share an `asyncio.Lock` or any other in-process state

Run it yourself against a plain `uvicorn` process:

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

It exits non-zero if anything looks wrong (wrong success count, any 5xx, stock/DB
mismatch), so it's a real check, not just a printout.

---

## Part 2 — Recommendations

**`GET /users/{id}/recommendations`** (`app/services/recommender.py`) scores every book
the user hasn't already reviewed or reserved with one formula:

```
score(u,b) = base_component(b) + confidence(u) * affinity(u,b) + exploration(u,b) - stockout_penalty(b)
```

| Term | What it is |
|---|---|
| `base_component(b)` | `0.6 * quality_prior(b) + 0.4 * genre_prior(b)` — both Bayesian-shrunk toward the catalog's global mean rating |
| `quality_prior(b)` | `(C·m + Σ ratings for b) / (C + n_b)`, C = 5. A zero-review book scores exactly the global mean `m` — no NULL, no divide-by-zero, no branch. |
| `genre_prior(b)` | Same shrinkage, one level up: `(C·m + Σ ratings in b's genre) / (C + n_genre)` |
| `confidence(u)` | `n_u / (n_u + K)`, K = 5 — how much to trust this user's personal signal over the catalog prior |
| `affinity(u,b)` | The user's own average centered rating (`rating - 3`) for `b`'s genre and author, so a 1-star review pushes away, not just "weakly toward" |
| `exploration(u,b)` | `0.25 * (1/(1+user's reviews in this genre) + 1/(1+genre's reviews catalog-wide))` — a real nudge, capped at 0.5, when a genre is unexplored by both |
| `stockout_penalty(b)` | 1.5 if `stock_count == 0`, else 0 — demotes, doesn't exclude |

Every term is defined for every book regardless of history, so there's no
`if user.reviews == []` or `if book.genre not in seen_genres` anywhere in the scoring
loop — the three required edge cases fall out of the arithmetic instead of being
special-cased:

- **Rich history** — `confidence(u)` is near 1, so `affinity(u,b)` (built from that
  history) dominates the score.
- **Cold-start user** (`n_u = 0`) — `confidence(u) = 0`, so the entire personalized
  term multiplies to zero on its own. The ranking falls back to pure Bayesian priors.
- **Never-reviewed genre** (Poetry, in the seed data — see `app/seed.py:UNREVIEWED_GENRE`) —
  `genre_prior` and `quality_prior` both collapse to exactly the global mean (`n_b = n_genre = 0`
  in the shrinkage formula), and `exploration` hits its maximum bonus, since both the
  user's and the corpus's exposure to that genre are zero. Verified live: with a fresh
  DB and a cold-start user, the two Poetry books land at rank #12–15 out of 50 — present
  and reasonably placed, not excluded, not crashing, not tied for last.

The response includes the full `reasons` breakdown (`affinity`, `quality_prior`,
`genre_prior`, `exploration`, `stockout_penalty`) per book, so the mechanism is visible
in the API response and in the frontend's "Why this book?" disclosure, not just
asserted.

### Which case was hardest, and why

**Case 3 (never-reviewed genre) was the hardest**, and it's a different *kind* of
problem than the other two, not just a harder version of the same one.

Cases 1 and 2 sit on a single axis: `confidence(u)` interpolates smoothly between "no
personal signal" and "mostly personal signal" as review count grows. There's nothing
structurally different about a brand-new user — it's the `n_u = 0` endpoint of a curve
that already has to exist for every user in between.

A never-reviewed genre is a **cold segment with a feedback loop**: no reviews → no
signal → ranked low on quality alone → never surfaced → never reviewed → still no
signal. Bayesian shrinkage alone doesn't break that loop — it gets the genre to
*exactly average*, which ties it with every other mediocre book but never lets it win
a tie-break against a book with three genuinely good reviews. Breaking the loop needed
an explicit `exploration` term, and picking its weight (0.25, capped at a 0.5 max bonus)
was a judgment call made with **no offline evaluation data to validate it against**:
too high and it degrades recommendations for everyone by shoving unproven books up the
list; too low and the genre stays invisible in practice even though the formula
technically "handles" it. There's also a subtler issue the formula can't distinguish:
an unreviewed genre gives `affinity` no anchor at all, so its zero is *structural*
("no basis for comparison") rather than *measured* ("compared and found unrelated") —
and the score has no way to tell those apart. That ambiguity, and the untuned weight
that papers over it, is the honest weak point — see also [Part 7 Q3](#part-7--written-questions).

---

## Part 3 — Frontend

Vite + React + TypeScript, plain CSS. Three screens: Login/Register, Books,
Recommendations (`frontend/src/pages/`).

**Stock-out handling** (`BooksPage.tsx` / `BookCard.tsx`): the client branches on
`error.code`, never on message text. `OUT_OF_STOCK` renders a specific inline banner on
that book's card — *"Sorry — this one just sold out. 0 copies left."* — disables its
Reserve button, and corrects the displayed stock to 0 immediately (rather than waiting
for a refetch), while every other card stays usable. Verified against a genuine race:
depleting a book's stock via a different user's API call while the browser still held
the old count, then clicking Reserve in the UI.

**Token refresh** (`frontend/src/api/session.ts` + `client.ts`):

- Access token lives in memory only (never `localStorage`); the refresh token
  persists so a reload can silently restore the session.
- A proactive timer refreshes at `expires_in - 15s`, so under normal use the token
  is renewed before it would ever fail a request.
- `apiFetch` also does a **pre-flight check**: if the client's own clock already
  thinks the token is past expiry, it refreshes *before* sending the request, rather
  than sending one that's doomed to 401. A reactive fallback still exists for the
  case where the server disagrees (401 `TOKEN_EXPIRED` mid-flight).
- Refresh is **single-flighted**: several requests hitting `TOKEN_EXPIRED`
  simultaneously all await the *same* refresh call. Without this, with refresh-token
  rotation enabled, a second concurrent refresh would find the first token already
  consumed and revoke the whole session (`REFRESH_REUSED`) — a real bug I hit and fixed
  during manual testing.
- If refresh genuinely fails, the session clears and the UI degrades to the login
  screen — verified directly (not just reasoned about) during development.

**Dev affordance:** a small badge in the nav bar shows a live countdown to access-token
expiry, plus a "Force expire" button that backdates the client's expiry clock (without
touching the token's signature) so the pre-flight refresh path can be demonstrated in
seconds instead of waiting out the real 2-minute window. This is for the walkthrough
video (Part 6) — it doesn't fabricate a fake server-valid token, so it exercises the
real refresh call, not a simulation.

---

## Part 4 — Testing

```bash
cd backend
pytest
```

30 tests, `backend/tests/`, run against an isolated SQLite file created and torn down
automatically — no server, no fixtures to seed by hand.

- **`test_auth.py`** — register, duplicate email, login, wrong password, expired token
  (minted directly rather than sleeping out a real 2-minute wait), invalid/missing
  token, refresh rotation, reused-refresh-token detection (and that it revokes every
  live token for the user, not just the one presented twice).
- **`test_reviews.py`** — one review per user per book, enforced twice: once through
  the HTTP endpoint, and once by inserting directly through the ORM and asserting
  `IntegrityError` — proving the constraint lives in the schema, not the route handler.
- **`test_reservations.py`** — `asyncio.gather` of 15 concurrent reservations against
  stock of 5: asserts exactly 5 succeed, the rest fail with 409, and stock never goes
  negative; plus a direct test that a raw `UPDATE ... SET stock_count = -1` is rejected
  by the `CHECK` constraint.
- **`test_recommendations.py`** — one test per edge case from Part 2, including an
  assertion that a never-reviewed genre gets a real, positive score and exploration
  bonus rather than being absent from the response.

**An honest caveat, not papered over:** the in-process concurrency test above is a
*regression guard*, not a proof of correctness. SQLite serializes writers by default,
so even a naive implementation might happen to pass it. The actual evidence that the
reservation logic is safe under real concurrency is the out-of-process load test in
[Part 1](#part-1--concurrency), run against a live uvicorn process — that one really
can (and does, on the `naive` path) fail.

---

## Part 5 — Docker

```bash
docker build -t book-api ./backend
docker run -p 8000:8000 book-api
```

`DATABASE_URL` defaults to SQLite, so this exact command (matching the assignment spec
verbatim) works standalone with zero external services — **verified**: built, ran,
confirmed `/health` and a seeded `/books` response, and a successful `/auth/login`
against a seeded account, all from inside the container.

`docker-compose.yml` (repo root) additionally brings up Postgres for the concurrency
demo:

```bash
docker compose up --build
```

This points the API at `postgresql+asyncpg://book_api:book_api@postgres:5432/book_api`
instead of SQLite — same code, different `DATABASE_URL`. **Verified**: both containers
start, the API waits on Postgres's healthcheck before booting, the schema and seed data
land correctly (all 4 uvicorn worker processes in the multi-worker run below correctly
detected the catalog was already seeded and skipped re-seeding), and `/health`/`/books`
respond correctly against the containerized Postgres.

This is also how the Postgres + `--workers 4` load test results in
[Part 1](#part-1--concurrency) were produced — a one-off container built from the same
image, overriding the command to add `--workers 4` and pointed at the compose stack's
`postgres` service over the internal Docker network.

**One real gotcha worth flagging:** this dev machine already runs a native Postgres
service on port 5432, which silently wins that port from Docker's forwarding and broke
host-side tools (this project's own load test) with a password-authentication error
that had nothing to do with the actual password. `docker-compose.yml` maps the
container's Postgres to host port **5433** instead of 5432 for exactly this reason —
container-to-container traffic (the API talking to `postgres:5432` over the internal
Docker network) is unaffected either way; only host-side connections need the
non-default port.

---

## Part 7 — Written questions

**1. What would break this across multiple instances behind a load balancer, and how would you adapt it?**

The reservation logic itself wouldn't break — that's the point of the design.
Serialization happens inside Postgres, on the row, not in the process, so it doesn't
matter how many uvicorn workers or machines are making the request; each one issues the
same conditional `UPDATE`, and the database arbitrates. This isn't just argued from
first principles — [`loadtest/results/postgres_atomic_workers4_run.txt`](backend/loadtest/results/postgres_atomic_workers4_run.txt)
is the same 50-concurrent-request test run against 4 separate `uvicorn` **processes**
(not asyncio tasks in one process) talking to a real Postgres container, with the
identical clean 10/40 split — 4 processes can't share an `asyncio.Lock` or any other
Python-level state, so whatever is enforcing correctness there has to be the database.
What *would* break is anything that (wrongly) assumed shared process memory: an
`asyncio.Lock`, an in-memory stock cache, or per-instance rate-limiting/idempotency
state that only one instance can see.

Adaptations, roughly in the order I'd reach for them:

- **Idempotency keys** on the reserve endpoint, so a load-balancer-level retry (e.g.
  after a timeout where the first request actually succeeded) can't double-reserve.
  This is the first gap that actually matters at multi-instance scale and doesn't
  exist today.
- **Connection-pool sizing**: N instances × per-instance pool size must stay under
  Postgres's `max_connections`, or instances start fighting each other for connections
  under load rather than for the row.
- If row-lock contention on a handful of hot books becomes the actual bottleneck (not
  a problem at this scale, but the honest next step): either a Redis `DECR`/Lua script
  as the single arbiter with async reconciliation back to Postgres (accepting the
  Redis↔DB divergence risk that introduces), or partitioning by book ID so each book
  has a single writer and the rest of the fleet never contends for it.

**2. If `stock_count` updates and review submissions had to be atomic together in a future feature, how would you approach that with the current DB choice?**

On Postgres, it's one transaction — both statements between the same
`session.begin()`/`commit()`, which the request-scoped SQLAlchemy session already
provides for free; nothing structural needs to change. The details that would actually
matter: consistent lock ordering across every code path that touches both tables (books
before reviews, always, or the reverse — just pick one and never mix them, or two
concurrent transactions can deadlock on cross-locking); leaning on the existing UNIQUE
and CHECK constraints for enforcement rather than adding new app-level pre-checks that
reintroduce a race; and isolation level — READ COMMITTED is enough for the conditional
`UPDATE` pattern used today, but if the new feature had to *read* both tables and then
decide what to write based on that read, that read wouldn't be protected under READ
COMMITTED and would need SERIALIZABLE plus a retry loop on serialization failures
(Postgres error `40001`). Worth flagging: the SQLite fallback (used for local dev and
the pytest suite) can't offer the same cross-table guarantees at real concurrency —
another reason it's explicitly a dev/test-only path, never the demo of correctness.

**3. What's one thing you're not confident about, and why?**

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

Second, smaller thing: the in-process pytest concurrency test is weaker evidence than
it might look at a glance, for the reason spelled out in [Part 4](#part-4--testing) —
SQLite's default writer-serialization means that specific test could pass even against
a subtly broken implementation. I'm confident in the *actual* mechanism (the atomic
conditional UPDATE, proven by the out-of-process load test against a real running
server), just not in that one test's ability to catch a regression on its own.

---

## Known limitations

- **No Alembic.** Schema is created via `Base.metadata.create_all` on startup. The
  constraints that matter for grading (UNIQUE, CHECK) are declared on the models, so
  they exist in the real schema either way — this is a deliberate scope cut for a
  from-scratch take-home, not an oversight, but a real project would want migrations.
- **The exploration weight in the recommender is untuned** — see
  [Part 7 Q3](#part-7--written-questions) for the full reasoning.
- **The seed script isn't itself race-safe across multiple simultaneous first-time
  startups.** `seed_if_empty()` checks "is the `books` table empty?" and seeds if so;
  if several fresh processes (e.g. `--workers 4` against a brand-new, never-seeded
  Postgres) all pass that check before any of them commits, they could all seed at
  once. Not a problem in practice — the multi-worker load test runs were against an
  already-seeded database, where every worker correctly saw existing data and skipped
  seeding — but it's a real gap if this were ever a production migration path rather
  than a one-time dev/demo convenience.
