import asyncio

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.models import Book, Reservation


async def test_concurrent_reservations_never_oversell(client, make_book, auth_headers, session):
    """In-process regression guard, NOT the proof of correctness — SQLite serializes
    writers by default, so even a naive implementation could scrape past this test.
    The real evidence is the out-of-process load test in loadtest/ against a real
    uvicorn process (and, eventually, Postgres with multiple workers) — see
    loadtest/results/ and README Part 7 Q1."""
    stock = 5
    concurrency = 15
    book = await make_book(stock_count=stock)

    headers_list = [(await auth_headers(email=f"racer{i}@example.com"))[0] for i in range(concurrency)]

    responses = await asyncio.gather(
        *[client.post(f"/books/{book.id}/reserve", headers=headers) for headers in headers_list]
    )
    statuses = [r.status_code for r in responses]

    assert statuses.count(201) == stock
    assert statuses.count(409) == concurrency - stock
    assert all(status in (201, 409) for status in statuses)

    reservation_rows = (
        await session.execute(select(Reservation).where(Reservation.book_id == book.id))
    ).scalars().all()
    assert len(reservation_rows) == stock

    refreshed_book = await session.get(Book, book.id)
    await session.refresh(refreshed_book)
    assert refreshed_book.stock_count == 0
    assert refreshed_book.stock_count >= 0


async def test_reserve_out_of_stock_returns_409(client, make_book, auth_headers):
    book = await make_book(stock_count=0)
    headers, _ = await auth_headers()

    resp = await client.post(f"/books/{book.id}/reserve", headers=headers)
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "OUT_OF_STOCK"


async def test_reserve_nonexistent_book_returns_404(client, auth_headers):
    headers, _ = await auth_headers()
    resp = await client.post("/books/999999/reserve", headers=headers)
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "BOOK_NOT_FOUND"


async def test_reserve_requires_auth(client, make_book):
    book = await make_book(stock_count=5)
    resp = await client.post(f"/books/{book.id}/reserve")
    assert resp.status_code == 401


async def test_reserving_same_book_twice_by_same_user_rejected(client, make_book, auth_headers, session):
    book = await make_book(stock_count=5)
    headers, _ = await auth_headers()

    first = await client.post(f"/books/{book.id}/reserve", headers=headers)
    assert first.status_code == 201

    second = await client.post(f"/books/{book.id}/reserve", headers=headers)
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "ALREADY_RESERVED"

    # The rejected second attempt must not have left stock permanently decremented --
    # its stock_count -1 has to be rolled back along with the failed reservation insert.
    refreshed_book = await session.get(Book, book.id)
    await session.refresh(refreshed_book)
    assert refreshed_book.stock_count == 4

    reservation_rows = (
        await session.execute(select(Reservation).where(Reservation.book_id == book.id))
    ).scalars().all()
    assert len(reservation_rows) == 1


async def test_different_users_can_each_reserve_the_same_book(client, make_book, auth_headers):
    book = await make_book(stock_count=5)
    headers1, _ = await auth_headers(email="reserver1@example.com")
    headers2, _ = await auth_headers(email="reserver2@example.com")

    r1 = await client.post(f"/books/{book.id}/reserve", headers=headers1)
    r2 = await client.post(f"/books/{book.id}/reserve", headers=headers2)
    assert r1.status_code == 201
    assert r2.status_code == 201


async def test_stock_check_constraint_prevents_negative_stock(session, make_book):
    """Belt-and-suspenders: even a raw SQL statement that bypasses reserve_book()
    entirely can't drive stock_count below zero — the schema itself refuses it."""
    book = await make_book(stock_count=1)

    with pytest.raises(IntegrityError):
        await session.execute(text("UPDATE books SET stock_count = -1 WHERE id = :id"), {"id": book.id})
    await session.rollback()
