from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..deps import PageParams, get_current_user
from ..errors import BookNotFoundError
from ..models import Book, Review, User
from ..schemas import BookPublic, PaginatedBooks, PaginatedReviews, ReservationCreatedResponse, ReviewPublic
from ..services.reservations import reserve_book

router = APIRouter(tags=["books"])


@router.get("/books", response_model=PaginatedBooks)
async def list_books(
    genre: str | None = Query(default=None),
    author: str | None = Query(default=None),
    min_rating: float | None = Query(default=None, ge=1, le=5),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> PaginatedBooks:
    conditions = []
    if genre:
        conditions.append(func.lower(Book.genre) == genre.lower())
    if author:
        conditions.append(func.lower(Book.author).like(f"%{author.lower()}%"))
    if min_rating is not None:
        conditions.append(Book.rating.is_not(None))
        conditions.append(Book.rating >= min_rating)

    base_query = select(Book)
    count_query = select(func.count()).select_from(Book)
    for condition in conditions:
        base_query = base_query.where(condition)
        count_query = count_query.where(condition)

    total = (await session.execute(count_query)).scalar_one()

    params = PageParams(page=page, page_size=page_size)
    result = await session.execute(base_query.order_by(Book.id).offset(params.offset).limit(params.page_size))
    books = result.scalars().all()

    pages = max((total + params.page_size - 1) // params.page_size, 1)
    return PaginatedBooks(
        items=[BookPublic.model_validate(book) for book in books],
        total=total,
        page=params.page,
        page_size=params.page_size,
        pages=pages,
    )


@router.post("/books/{book_id}/reserve", response_model=ReservationCreatedResponse, status_code=201)
async def reserve(
    book_id: int,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ReservationCreatedResponse:
    result = await reserve_book(session, user_id=current_user.id, book_id=book_id)
    return ReservationCreatedResponse(
        id=result.reservation.id,
        book_id=result.reservation.book_id,
        status=result.reservation.status,
        created_at=result.reservation.created_at,
        remaining_stock=result.remaining_stock,
    )


@router.get("/books/{book_id}/reviews", response_model=PaginatedReviews)
async def list_book_reviews(
    book_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> PaginatedReviews:
    book = await session.get(Book, book_id)
    if book is None:
        raise BookNotFoundError(f"Book {book_id} not found")

    params = PageParams(page=page, page_size=page_size)
    total = (
        await session.execute(select(func.count()).select_from(Review).where(Review.book_id == book_id))
    ).scalar_one()
    result = await session.execute(
        select(Review)
        .where(Review.book_id == book_id)
        .order_by(Review.created_at.desc())
        .offset(params.offset)
        .limit(params.page_size)
    )
    reviews = result.scalars().all()

    pages = max((total + params.page_size - 1) // params.page_size, 1)
    return PaginatedReviews(
        items=[ReviewPublic.model_validate(review) for review in reviews],
        total=total,
        page=params.page,
        page_size=params.page_size,
        pages=pages,
    )
