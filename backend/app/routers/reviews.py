from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..deps import get_current_user
from ..errors import BookNotFoundError, DuplicateReviewError
from ..models import Book, Review, User
from ..schemas import ReviewCreateRequest, ReviewPublic

router = APIRouter(tags=["reviews"])


@router.post("/reviews", response_model=ReviewPublic, status_code=201)
async def create_review(
    payload: ReviewCreateRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ReviewPublic:
    # This checks the book exists (an unrelated 404 case), not whether the user has
    # already reviewed it — that constraint is enforced below purely via the DB's
    # UNIQUE(user_id, book_id), with no pre-check SELECT, so there's no read-then-write
    # gap for two concurrent requests to both slip through.
    book = await session.get(Book, payload.book_id)
    if book is None:
        raise BookNotFoundError(f"Book {payload.book_id} not found")

    review = Review(
        user_id=current_user.id,
        book_id=payload.book_id,
        rating=payload.rating,
        comment=payload.comment,
    )
    session.add(review)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise DuplicateReviewError("You have already reviewed this book")

    avg_rating = (
        await session.execute(select(func.avg(Review.rating)).where(Review.book_id == payload.book_id))
    ).scalar_one()
    book.rating = round(float(avg_rating), 2)

    await session.commit()
    await session.refresh(review)
    return ReviewPublic.model_validate(review)
