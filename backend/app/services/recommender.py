from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Book, Reservation, Review

# C: Bayesian shrinkage strength for book- and genre-level quality priors. A book/genre
# needs roughly this many reviews before its own average outweighs the global mean.
PRIOR_STRENGTH = 5.0

# K: reviews a user needs before their personal taste vector outweighs the catalog prior.
CONFIDENCE_K = 5.0

# Max additive bonus when a genre is unseen by both this user and the corpus.
EXPLORATION_WEIGHT = 0.25

# Additive demotion for an out-of-stock book — it can still be recommended, just ranked lower.
STOCKOUT_PENALTY = 1.5

# Weight of the book-level prior vs. the genre-level prior in the non-personalized base score.
BOOK_PRIOR_BLEND = 0.6

# Fallback global mean only if the catalog has zero reviews anywhere (never true once seeded).
DEFAULT_GLOBAL_MEAN = 3.0


@dataclass
class RecommendationReasons:
    affinity: float
    quality_prior: float
    genre_prior: float
    exploration: float
    stockout_penalty: float


@dataclass
class RecommendationItem:
    book: Book
    score: float
    reasons: RecommendationReasons


async def recommend_books(session: AsyncSession, *, user_id: int, limit: int = 10) -> list[RecommendationItem]:
    all_books = (await session.execute(select(Book))).scalars().all()

    global_mean = (await session.execute(select(func.avg(Review.rating)))).scalar_one()
    global_mean = float(global_mean) if global_mean is not None else DEFAULT_GLOBAL_MEAN

    # Per-book aggregates as (count, sum) rather than an average, so a zero-review book
    # contributes (0, 0) to the shrinkage formula below instead of needing a NULL branch.
    book_rows = (
        await session.execute(select(Review.book_id, func.count(Review.id), func.sum(Review.rating)).group_by(Review.book_id))
    ).all()
    book_count = {book_id: count for book_id, count, _ in book_rows}
    book_sum = {book_id: float(total or 0) for book_id, _, total in book_rows}

    genre_rows = (
        await session.execute(
            select(Book.genre, func.count(Review.id), func.sum(Review.rating))
            .select_from(Review)
            .join(Book, Book.id == Review.book_id)
            .group_by(Book.genre)
        )
    ).all()
    genre_count = {genre: count for genre, count, _ in genre_rows}
    genre_sum = {genre: float(total or 0) for genre, _, total in genre_rows}

    # The user's own history: a taste vector centered on 3 (so a 1-star review pushes
    # away from a genre/author, not just weakly toward it) plus per-genre counts for
    # the exploration term below.
    user_review_rows = (
        await session.execute(
            select(Review.book_id, Review.rating, Book.genre, Book.author)
            .join(Book, Book.id == Review.book_id)
            .where(Review.user_id == user_id)
        )
    ).all()

    genre_affinity: dict[str, float] = {}
    author_affinity: dict[str, float] = {}
    user_genre_count: dict[str, int] = {}
    reviewed_book_ids: set[int] = set()
    for book_id, rating, genre, author in user_review_rows:
        reviewed_book_ids.add(book_id)
        centered = rating - 3
        genre_affinity[genre] = genre_affinity.get(genre, 0.0) + centered
        author_affinity[author] = author_affinity.get(author, 0.0) + centered
        user_genre_count[genre] = user_genre_count.get(genre, 0) + 1

    n_u = len(user_review_rows)
    confidence = n_u / (n_u + CONFIDENCE_K)

    reserved_book_ids = set(
        (await session.execute(select(Reservation.book_id).where(Reservation.user_id == user_id))).scalars().all()
    )
    excluded = reviewed_book_ids | reserved_book_ids

    items: list[RecommendationItem] = []
    for book in all_books:
        if book.id in excluded:
            continue

        n_b = book_count.get(book.id, 0)
        quality_prior = (PRIOR_STRENGTH * global_mean + book_sum.get(book.id, 0.0)) / (PRIOR_STRENGTH + n_b)

        n_g = genre_count.get(book.genre, 0)
        genre_prior = (PRIOR_STRENGTH * global_mean + genre_sum.get(book.genre, 0.0)) / (PRIOR_STRENGTH + n_g)

        base_component = BOOK_PRIOR_BLEND * quality_prior + (1 - BOOK_PRIOR_BLEND) * genre_prior

        # Average centered rating this user has given this genre/author, so it doesn't
        # grow unbounded with review count. Confidence gates how much it's trusted.
        affinity = (genre_affinity.get(book.genre, 0.0) + author_affinity.get(book.author, 0.0)) / max(n_u, 1)

        u_genre_seen = user_genre_count.get(book.genre, 0)
        exploration = EXPLORATION_WEIGHT * (1.0 / (1 + u_genre_seen) + 1.0 / (1 + n_g))

        stockout = STOCKOUT_PENALTY if book.stock_count == 0 else 0.0

        score = base_component + confidence * affinity + exploration - stockout

        items.append(
            RecommendationItem(
                book=book,
                score=round(score, 4),
                reasons=RecommendationReasons(
                    affinity=round(affinity, 4),
                    quality_prior=round(quality_prior, 4),
                    genre_prior=round(genre_prior, 4),
                    exploration=round(exploration, 4),
                    stockout_penalty=round(stockout, 4),
                ),
            )
        )

    items.sort(key=lambda item: item.score, reverse=True)
    return items[:limit]
