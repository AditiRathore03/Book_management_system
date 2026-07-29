import asyncio
from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..errors import AlreadyReservedError, BookNotFoundError, OutOfStockError
from ..models import Book, Reservation

# Deliberately racy: read stock, decide in Python, then write, with a yield point in
# between. This exists ONLY so the load test can demonstrate overselling — see
# RESERVATION_STRATEGY in config.py. Never used outside that demo.
_NAIVE_RACE_WINDOW_SECONDS = 0.05


@dataclass
class ReservationResult:
    reservation: Reservation
    remaining_stock: int


async def reserve_book(session: AsyncSession, *, user_id: int, book_id: int) -> ReservationResult:
    if settings.reservation_strategy == "naive":
        return await _reserve_naive(session, user_id=user_id, book_id=book_id)
    return await _reserve_atomic(session, user_id=user_id, book_id=book_id)


async def _book_exists(session: AsyncSession, book_id: int) -> bool:
    result = await session.execute(select(Book.id).where(Book.id == book_id))
    return result.scalar_one_or_none() is not None


async def _reserve_atomic(session: AsyncSession, *, user_id: int, book_id: int) -> ReservationResult:
    # Single atomic conditional UPDATE: the WHERE clause is re-evaluated against the
    # latest committed row, so there is no read-then-write gap to race. A request that
    # blocks on this row (waiting for a concurrent writer to commit) re-checks
    # `stock_count > 0` against the value left behind, not one it read earlier.
    result = await session.execute(
        text("UPDATE books SET stock_count = stock_count - 1 WHERE id = :book_id AND stock_count > 0"),
        {"book_id": book_id},
    )

    if result.rowcount != 1:
        if not await _book_exists(session, book_id):
            raise BookNotFoundError(f"Book {book_id} not found")
        raise OutOfStockError(f"Book {book_id} is out of stock")

    reservation = Reservation(user_id=user_id, book_id=book_id, status="confirmed")
    session.add(reservation)
    try:
        await session.commit()
    except IntegrityError:
        # UNIQUE(user_id, book_id) fired: this user already has a reservation for this
        # book. Roll back so the stock decrement above is undone too -- a rejected
        # reservation must never leave stock permanently lowered.
        await session.rollback()
        raise AlreadyReservedError(f"You have already reserved book {book_id}")
    await session.refresh(reservation)

    # A single-column select bypasses the ORM identity map, so this reflects the row
    # we just committed rather than a possibly-stale cached Book instance.
    remaining = (await session.execute(select(Book.stock_count).where(Book.id == book_id))).scalar_one()

    return ReservationResult(reservation=reservation, remaining_stock=remaining)


async def _reserve_naive(session: AsyncSession, *, user_id: int, book_id: int) -> ReservationResult:
    book = (await session.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
    if book is None:
        raise BookNotFoundError(f"Book {book_id} not found")

    current_stock = book.stock_count
    await asyncio.sleep(_NAIVE_RACE_WINDOW_SECONDS)

    if current_stock <= 0:
        raise OutOfStockError(f"Book {book_id} is out of stock")

    await session.execute(
        text("UPDATE books SET stock_count = :new_stock WHERE id = :book_id"),
        {"new_stock": current_stock - 1, "book_id": book_id},
    )
    reservation = Reservation(user_id=user_id, book_id=book_id, status="confirmed")
    session.add(reservation)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise AlreadyReservedError(f"You have already reserved book {book_id}")
    await session.refresh(reservation)

    return ReservationResult(reservation=reservation, remaining_stock=current_stock - 1)
