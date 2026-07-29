# Implementation Plan — Book Review API + Mini Frontend

**Assignment:** 21cc Education take-home (advanced) · **Deadline:** 3 days from receipt
**Stack decisions (confirmed):** Postgres primary + SQLite fallback · Docker Desktop to be installed · Vite + React + TypeScript + plain CSS

---

## 0. Guiding principle

The rubric says concurrency is *the highest-weighted item* and that a well-reasoned partial
submission beats a rushed complete one. So the build order is deliberately **not** the order
of the parts in the brief. Part 1's reservation logic and its load test get built and
committed on **day 1**, while there is still slack to redo it.

Everything else is sequenced so that if time runs out, what gets dropped is the least-weighted
thing (see [§10 Cut list](#10-time-budget-and-cut-list)).

---

## 1. Repository layout

```
21cc-book-review-api/            # git init here — not currently a repo
├── backend/
│   ├── app/
│   │   ├── main.py              # app factory, lifespan (create_all + seed), CORS, error handlers
│   │   ├── config.py            # pydantic-settings: DATABASE_URL, JWT secret, TTLs, strategy flag
│   │   ├── db.py                # async engine + sessionmaker + get_session dependency
│   │   ├── models.py            # Book, User, Review, Reservation, RefreshToken
│   │   ├── schemas.py           # Pydantic v2 request/response models
│   │   ├── security.py          # argon2 hashing, JWT encode/decode, refresh-token minting
│   │   ├── errors.py            # structured error envelope + exception handlers
│   │   ├── deps.py              # get_current_user, pagination params
│   │   ├── seed.py              # deterministic catalog: ~80 books, ~15 users, ~120 reviews
│   │   ├── routers/             # auth.py, books.py, reviews.py, recommendations.py
│   │   └── services/
│   │       ├── reservations.py  # ← the core of Part 1
│   │       └── recommender.py   # ← the core of Part 2
│   ├── tests/                   # conftest.py + test_auth / test_reviews / test_reservations / test_recommendations
│   ├── loadtest/
│   │   ├── load_test.py         # asyncio + httpx, 50 concurrent → stock 10
│   │   └── results/             # committed output: naive_run.txt, atomic_run.txt
│   ├── Dockerfile
│   ├── requirements.txt
│   └── .env.example
├── frontend/                    # Vite + React + TS
├── docker-compose.yml           # postgres + api (for the load-test / video demo)
└── README.md                    # includes Part 2 write-up and all Part 7 answers
```

**Dependencies:** `fastapi`, `uvicorn[standard]`, `sqlalchemy[asyncio]>=2.0`, `asyncpg`,
`aiosqlite`, `greenlet`, `pydantic-settings`, `pyjwt`, `argon2-cffi`, `httpx`,
`pytest`, `pytest-asyncio`.

PyJWT over python-jose (maintained, simpler API). argon2-cffi over passlib (passlib's bcrypt
backend throws version-detection warnings on bcrypt 4.x and is effectively unmaintained).

**No Alembic.** `Base.metadata.create_all` on startup. This is a deliberate scope cut — the
constraints that matter (UNIQUE, CHECK) are declared on the models, so they exist in the real
schema either way. Called out in the README's tradeoffs section.

---

## 2. Data model

| Model | Fields | Constraints that carry weight |
|---|---|---|
| `User` | id, name, email, password_hash, created_at | `UNIQUE(email)` |
| `Book` | id, title, author, genre, rating, stock_count | `CHECK(stock_count >= 0)`, indexes on genre/author/rating |
| `Review` | id, user_id, book_id, rating, comment, created_at | **`UNIQUE(user_id, book_id)`** ← Part 1 requirement, `CHECK(rating BETWEEN 1 AND 5)` |
| `Reservation` | id, user_id, book_id, status, created_at | index on book_id |
| `RefreshToken` | id, user_id, token_hash, expires_at, revoked_at, replaced_by_id | `UNIQUE(token_hash)` |

Two constraints are doing real work and both are graded:

- **`UNIQUE(user_id, book_id)` on Review** — the brief explicitly says *enforce at the DB level,
  not just app logic*. The endpoint does **not** pre-check with a SELECT. It attempts the insert,
  catches `IntegrityError`, and maps it to `409 DUPLICATE_REVIEW`. A pre-check would reintroduce
  exactly the read-then-write race this assignment is testing for.
- **`CHECK(stock_count >= 0)` on Book** — a second line of defence. Even if the application logic
  had a bug, the database physically cannot record oversold stock; the transaction aborts. This is
  what makes the "stock never goes negative" test assert something structural rather than incidental.

`Book.rating` is a denormalised average of that book's reviews, recomputed **inside the same
transaction** as the review insert. Books with no reviews have `rating = NULL`. This keeps
`?min_rating=` filterable/indexable in SQL, and the NULL case ties directly into recommendation
case 3.

---

## 3. Part 1 — Concurrency (build first, protect this)

### The mechanism

A single atomic conditional UPDATE. No read-then-write gap exists, so there is no window to race:

```sql
UPDATE books
   SET stock_count = stock_count - 1
 WHERE id = :book_id AND stock_count > 0
RETURNING stock_count;
```

Zero rows returned → sold out → `409 OUT_OF_STOCK`. One row returned → insert the `Reservation`
in the **same transaction**, then commit. If the reservation insert fails, the rollback undoes the
decrement — the decrement and the reservation record are never allowed to disagree.

**Why this one, for the video (Part 6 item 2):**

Serialisation happens *inside the database*, on the row, for the duration of one statement.
Under Postgres READ COMMITTED, a concurrent UPDATE that hits a locked row waits for the holder to
commit and then **re-evaluates the `WHERE` clause against the newly committed row version**. That
recheck is precisely the property that makes it safe: the 11th request re-reads `stock_count = 0`
and matches nothing.

Alternatives considered and rejected — each is a talking point:

| Approach | Why not |
|---|---|
| `asyncio.Lock` / `threading.Lock` in the app | Works for one process only. Silently breaks with `--workers 4` or behind a load balancer. The classic wrong answer; **demonstrating this failure is part of the plan.** |
| `SELECT … FOR UPDATE` then check then update | Correct, but holds the row lock across a round trip instead of one statement, and SQLite silently ignores `FOR UPDATE` — so the fallback path would be unsafe. |
| Optimistic `version` column + retry loop | Correct, but adds retry code and wastes work under exactly the contention this test creates. Justifiable if reservations were part of a longer multi-step transaction. |
| Redis `DECR` as the arbiter | Faster, but introduces Redis↔DB divergence and needs a reconciliation job. Right answer at a scale this isn't. Reserved for the Part 7 Q1 answer. |

### The demo that sells it

Config flag `RESERVATION_STRATEGY=naive|atomic` (default `atomic`). The `naive` path deliberately
does `SELECT stock → check in Python → UPDATE`, with an `await` between read and write to widen
the window.

The load test runs against both:

- `naive` → far more than 10 succeed, stock goes negative (or the CHECK constraint fires and it
  500s) — **the bug, reproduced live**
- `atomic` → exactly 10 succeed, 40 clean 409s, final stock 0

Committed as `loadtest/results/naive_run.txt` and `atomic_run.txt`. Showing the failure and then
the fix is far more convincing in a 7-minute video than showing only the passing case.

### Load test script

`loadtest/load_test.py` — asyncio + httpx against a **real uvicorn process** (not in-process ASGI):

1. Reset the target book to `stock_count = 10`.
2. Register + log in 50 distinct users, collect 50 access tokens (setup, sequential-ish).
3. Hold all 50 coroutines on an `asyncio.Event` barrier, then release simultaneously —
   `asyncio.gather` of 50 `POST /books/{id}/reserve`.
4. Tally status codes, then verify from the DB: `stock_count == 0`, `COUNT(reservations) == 10`,
   no 5xx anywhere.
5. Print a summary table and **exit non-zero on failure** so it is a real check, not a print.

Run it twice for the video: once with `uvicorn --workers 1`, once with `--workers 4` against
Postgres. The 4-worker run is the one that matters — it proves the guarantee is the database's,
not the event loop's, and it is the live evidence backing Part 7 Q1.

---

## 4. Auth (Part 1 continued)

- **Access token:** JWT HS256, `exp = 2 minutes` per the brief. Claims: `sub`, `type: "access"`, `jti`, `iat`, `exp`.
- **Refresh token:** opaque `secrets.token_urlsafe(32)`, stored **hashed** (SHA-256) in
  `refresh_tokens`, 7-day expiry. Never a JWT — so it can be revoked.
- **Rotation:** `/auth/refresh` consumes the presented token, marks it revoked, issues a fresh
  pair, and links `replaced_by_id`. Presenting an **already-consumed** token means either a replay
  or a stolen token, so the entire token family is revoked and the response is `401 REFRESH_REUSED`.
  ~60 lines, and it's the difference between "I wired up refresh" and "I thought about refresh".

Error codes are machine-readable so the frontend can branch on them, not on message strings:
`OUT_OF_STOCK`, `BOOK_NOT_FOUND`, `DUPLICATE_REVIEW`, `EMAIL_TAKEN`, `INVALID_CREDENTIALS`,
`TOKEN_EXPIRED`, `TOKEN_INVALID`, `REFRESH_REUSED`.

`GET /books` supports `genre`, `author` (case-insensitive partial), `min_rating`, `page`,
`page_size` — all combinable, built up conditionally. Response is
`{items, total, page, page_size, pages}`.

---

## 5. Part 2 — Recommendations

The brief's real test is *"without special-casing them into an ugly if/else mess"*. So the design
is one scoring formula in which each edge case falls out of a term that degrades to a
well-defined prior instead of to a branch.

**Score for candidate book `b`, user `u`:**

```
score(u,b) =  w₁ · confidence(u) · affinity(u,b)
            + w₂ · quality_prior(b)
            + w₃ · genre_prior(b)
            + w₄ · exploration(u,b)
            − w₅ · stockout_penalty(b)
```

| Term | What it does | Which case it dissolves |
|---|---|---|
| `confidence(u) = n_u / (n_u + K)` | Shrinkage weight on personalisation | **Case 2 (cold start).** `n_u = 0` → the entire personalised term multiplies to zero on its own. No `if user.reviews == []`. |
| `affinity(u,b)` | Dot product of the user's taste vector (genre/author weights from reviews, centred as `rating − 3` so 1★ pushes *away*) against the book's feature vector | **Case 1.** Rich history produces a sharp taste vector and `confidence → 1`. |
| `quality_prior(b) = (C·m + Σratings) / (C + n_b)` | Bayesian shrinkage to the global mean `m` | A zero-review book scores *exactly* `m` — never NULL, never last, never a divide-by-zero. |
| `genre_prior(b)` | Same shrinkage, one level up, on the book's genre | **Case 3.** A genre nobody has reviewed inherits the global mean instead of being excluded or scoring 0. |
| `exploration(u,b)` | Small bonus inversely proportional to how much of that genre the user (and the corpus) has seen | **Case 3, the part shrinkage can't fix** — see below. |
| `stockout_penalty(b)` | Down-ranks `stock_count = 0` books without excluding them | Ties Part 2 back to Part 1. |

Books the user has already reviewed or reserved are filtered out of the candidate set — a filter
on the input, not a branch in the scoring.

The response returns a per-book breakdown (`{book, score, reasons: {affinity, quality, genre, exploration}}`)
so the mechanism is visible in the walkthrough rather than asserted.

### README answer: which case was hardest — **case 3**, and why

Cases 1 and 2 are the same problem at two ends of one axis. A single shrinkage weight interpolates
between them; there is nothing structurally different about a cold-start user.

Case 3 is different **in kind**. It is a cold-*segment* problem with a self-reinforcing loop:
no reviews → no signal → ranked low → never surfaced → never reviewed. Bayesian shrinkage alone
only gets the genre to the *global mean*, which makes it tied with mediocre books but never
preferred — so it still loses every tie-break to a book with three good reviews, and the loop
never breaks. Breaking it needs an explicit exploration term, and choosing `w₄` is a judgment
call made **with no data to validate against**: too high degrades recommendations for everyone,
too low leaves the genre invisible. On top of that, an unreviewed genre gives the affinity term
no anchor at all, so its zero is *structural* ("no basis for comparison") rather than *measured*
("compared and found unrelated") — the formula can't tell those apart, and that's a real
limitation worth stating rather than hiding.

Scoring runs in Python over aggregates pulled in 2–3 queries. The catalog is ~80 books, so this
is fine; the README will state the honest scaling limit (precompute genre/user vectors, or move
to a materialised view / vector store, past a few thousand books).

---

## 6. Part 4 — Tests

`pytest` + `pytest-asyncio` + `httpx.ASGITransport`. Single command, SQLite, no external services.

- **`test_auth.py`** — register; duplicate email → 409; login; wrong password → 401;
  **expired token rejected** (mint via the same signing helper with a negative `expires_delta`
  — never `sleep(120)` in a test suite); refresh rotates; **reused refresh token → 401**.
- **`test_reviews.py`** — review created; same user + same book → 409; plus a test that inserts
  the duplicate **directly through the ORM** and asserts `IntegrityError`, proving the constraint
  lives in the schema and not in the route handler.
- **`test_reservations.py`** — `asyncio.gather` of N concurrent reserves against stock = 5:
  successes == 5, `stock_count == 0`, never negative, `COUNT(reservations) == 5`; plus a test that
  a manual `UPDATE … SET stock_count = -1` is **rejected by the CHECK constraint**.
- **`test_recommendations.py`** — one test per Part 2 case; case 3 asserts a never-reviewed genre
  actually appears in the top N.

**An honest caveat that goes in the README rather than being papered over:** the in-process
ASGI concurrency test is a *regression guard*, not a proof. SQLite serialises writers, so a naive
implementation might scrape past it. The actual proof is the out-of-process load test against
uvicorn `--workers 4` + Postgres. Both are committed; the README says which is which and why.

---

## 7. Part 3 — Frontend

Vite + React + TypeScript, plain CSS. Three screens: Login/Register, Books, Recommendations.
The two graded behaviours are the stock-out error state and token expiry, so that's where the
effort goes.

**`src/api/client.ts` — single-flight refresh.** On a `401 TOKEN_EXPIRED`, the client calls
`/auth/refresh` **once** and queues every other in-flight 401 behind that same promise, then
replays them with the new token. Without this, a page with three parallel requests fires three
refreshes, and with rotation enabled two of them get `REFRESH_REUSED` and nuke the session — the
subtle bug this endpoint invites. Belt and braces: a proactive timer refreshes at `exp − 15s`.
If refresh itself fails, auth state clears and the UI degrades to the login screen with an
explanatory message, not a blank page.

**Stock-out state.** The client branches on `error.code`, never on message text. `OUT_OF_STOCK`
renders inline on that specific book's card — *"Sorry, this one just sold out — 0 copies left."* —
disables its Reserve button and updates the displayed stock, while other cards stay usable.
`BOOK_NOT_FOUND`, network failure, and 5xx each get distinct copy. Nothing renders "something
went wrong".

**Dev affordance for the video:** a small badge showing seconds until access-token expiry plus a
"force expire" button, so the Part 6 item 4 demo is a 10-second beat instead of two minutes of
dead air.

---

## 8. Part 5 — Docker

`backend/Dockerfile` — `python:3.11-slim`, non-root user, requirements layer cached ahead of
source copy, `EXPOSE 8000`, uvicorn CMD. **`DATABASE_URL` defaults to SQLite**, so the exact
command in the brief works standalone with no external services:

```bash
docker build -t book-api .
docker run -p 8000:8000 book-api
```

`docker-compose.yml` adds `postgres:16-alpine` with a healthcheck plus the API pointed at
`postgresql+asyncpg://…` — this is what the load test and video run against. Both paths run the
same code; only `DATABASE_URL` changes.

Both get **built and run locally to verify** once Docker Desktop is installed.

---

## 9. Part 7 — Written answers (outline)

**Q1 — What breaks across multiple instances behind a load balancer?**
The reservation logic itself doesn't break, and that's the point: serialisation lives in Postgres,
not in the process. The 4-worker load test is the evidence. What *would* break is anything holding
state in a process — an `asyncio.Lock`, an in-memory stock cache, per-instance idempotency or rate-limit
state. Adaptations, in order of when you'd need them: idempotency keys so an LB retry can't
double-reserve; connection-pool sizing (N instances × pool size must not exhaust
`max_connections`); then, if row-lock contention on hot books becomes the bottleneck, either Redis
`DECR`/Lua as the arbiter with async DB reconciliation (and its divergence failure modes), or a
queue-based model partitioned by book id so each book has a single writer.

**Q2 — Atomic `stock_count` + review in one operation?**
On Postgres it's one transaction — both statements between `BEGIN`/`COMMIT`, which the
request-scoped SQLAlchemy session already gives us. The details that matter: consistent lock
ordering across all code paths that touch both tables (otherwise deadlocks under load), the
existing UNIQUE and CHECK constraints doing enforcement rather than app-level pre-checks, and
isolation level — READ COMMITTED is sufficient for a conditional UPDATE, but if a future feature
had to *read* both tables and then decide, that read wouldn't be protected and it'd need
SERIALIZABLE with a retry loop on `40001`. Also worth naming: the SQLite fallback can't offer the
same guarantees at scale, which is a reason the fallback is for tests and demos only.

**Q3 — What I'm least confident about.** Answer honestly and specifically. Strongest candidate:
the exploration weight `w₄` in the recommender is **untuned** — there's no offline evaluation set,
so its value is reasoned rather than measured, and it directly trades recommendation quality for
catalog coverage. Second candidate: the in-process pytest concurrency test being weaker evidence
than it appears (see §6).

---

## 10. Four-phase execution plan

Realistic total is **~15 hours**, above the brief's 10–12 — planned for explicitly rather than
discovered on day 3. Phase 2 (concurrency) lands on day 1 on purpose: the highest-weighted item
gets built while there's still time to throw it away and redo it, not left until the end.

Each phase ends in a commit (explicitly graded: *"we're interested in your process"*) — commit
at every checkbox below, not just at phase boundaries.

### Phase 1 — Foundation, Data Model & Auth (~3.5h · day 1)

Everything downstream depends on this: the load test in Phase 2 needs working register/login to
get 50 tokens, so auth has to land before concurrency testing can run for real.

- [ ] `git init`, repo scaffold (`backend/`, `frontend/`, top-level README stub)
- [ ] Start the Docker Desktop install now (long pole, needs a reboot) — don't block on it finishing
- [ ] `requirements.txt`; `config.py` (pydantic-settings: `DATABASE_URL`, JWT secret, TTLs, `RESERVATION_STRATEGY`)
- [ ] `db.py` — async engine + sessionmaker + `get_session` dependency (§1)
- [ ] `models.py` — `User`, `Book`, `Review`, `Reservation`, `RefreshToken` + the constraints in §2 (`UNIQUE(user_id,book_id)`, `CHECK(stock_count>=0)`)
- [ ] `seed.py` — ~80 books, ~15 users, ~120 reviews, deterministic
- [ ] `security.py` — argon2 password hashing, JWT encode/decode
- [ ] `errors.py` — structured error envelope (`OUT_OF_STOCK`, `DUPLICATE_REVIEW`, `TOKEN_EXPIRED`, etc.) + exception handlers
- [ ] Auth router — `POST /auth/register`, `/auth/login`, `/auth/refresh` with rotation + reuse detection (§4)
- [ ] Commit: `scaffold + models + auth`

### Phase 2 — Concurrency Core & Remaining API (~5.5h · day 1–2)

The part that's actually graded highest. Build it, prove it, then build the rest of the API
around it.

- [ ] `services/reservations.py` — atomic conditional `UPDATE … WHERE stock_count > 0 RETURNING`, plus the deliberately-broken `naive` strategy behind the `RESERVATION_STRATEGY` flag (§3)
- [ ] `POST /books/{id}/reserve` endpoint
- [ ] `loadtest/load_test.py` — asyncio + httpx, barrier-released 50 concurrent reserves against stock=10, exits non-zero on failure (§3)
- [ ] Run against `naive` → commit `loadtest/results/naive_run.txt` (shows overselling — the bug, reproduced live)
- [ ] Run against `atomic`, both `--workers 1` and `--workers 4` + Postgres → commit `loadtest/results/atomic_run.txt`
- [ ] `GET /books` — pagination + combinable `genre`/`author`/`min_rating` filters
- [ ] `POST /reviews` — insert-then-catch-`IntegrityError` → 409, **no pre-check SELECT** (§2)
- [ ] `GET /books/{id}/reviews` — paginated
- [ ] `services/recommender.py` + `GET /users/{id}/recommendations` — shrinkage-based scoring, all 3 edge cases (§5)
- [ ] Commit: `atomic reservations + load test evidence`, then `books/reviews API`, then `recommendations`

### Phase 3 — Testing, Frontend & Docker (~4.5h · day 2–3)

- [ ] `pytest` suite: `test_auth.py`, `test_reviews.py`, `test_reservations.py`, `test_recommendations.py` (§6) — verify `pytest` alone passes, no extra setup
- [ ] Frontend scaffold — Vite + React + TS, plain CSS
- [ ] Screen 1 — Login/Register
- [ ] Screen 2 — Book listing + genre/rating filters + Reserve button + inline `OUT_OF_STOCK` error state per card (§7)
- [ ] Screen 3 — Recommendations page
- [ ] `src/api/client.ts` — single-flight silent refresh (queue concurrent 401s behind one refresh call) + proactive timer at `exp − 15s` + graceful degrade to login on refresh failure (§7)
- [ ] Dev affordance: expiry countdown badge + "force expire" button for the video demo
- [ ] `backend/Dockerfile` (SQLite default) + `docker-compose.yml` (Postgres) — build and run **both**, verify locally once Docker Desktop is installed (§8)
- [ ] Commit: `tests`, then `frontend`, then `docker`

### Phase 4 — Documentation, Written Answers & Video (~1.75h · day 3)

- [ ] README — setup/run instructions, Part 2 approach + explicit "case 3 was hardest" explanation (§5)
- [ ] README — Part 7 answers: Q1 multi-instance, Q2 atomic future feature, Q3 honest low-confidence item (§9)
- [ ] Record 7–10 min walkthrough (§ Part 6 in the brief): load test live → overselling mechanism explained → hardest recommendation case walked through → JWT refresh shown live after 2-min expiry
- [ ] Final pass — confirm commit history reads as incremental process, push, set GitHub repo access
- [ ] Submit

### Cut list — apply in this order if time runs short

1. Refresh-token *family revocation* → keep plain rotation (−30 min)
2. Recommendation "reasons" breakdown in the API response → drop, explain verbally in video instead (−20 min)
3. Frontend styling polish → functional and plain (−30 min)
4. `test_recommendations.py` → cover it in the video instead (−30 min)
5. Frontend pagination → fixed page size (−20 min)

**Never cut:** the atomic reservation, the load test and its committed output, the
`UNIQUE(user_id, book_id)` constraint, the concurrency test, the Part 7 answers, or the video.
The video is explicitly gating — *submissions without it won't be reviewed*.

---

## 11. Open items

- Docker Desktop install + reboot — start this before writing code, it's the long pole.
- Decide where the repo lives on GitHub (public vs invite) and whether backend and frontend share
  one repo. Plan assumes one repo, two top-level folders.
- Screen recording tool for Part 6 — confirm one works and captures audio *before* day 3.
