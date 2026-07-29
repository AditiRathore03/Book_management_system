import pytest
from sqlalchemy.exc import IntegrityError

from app.models import Review


async def test_create_review_success(client, make_book, auth_headers):
    book = await make_book(stock_count=5)
    headers, _ = await auth_headers()

    resp = await client.post("/reviews", json={"book_id": book.id, "rating": 5, "comment": "Great"}, headers=headers)
    assert resp.status_code == 201
    data = resp.json()
    assert data["rating"] == 5
    assert data["book_id"] == book.id


async def test_duplicate_review_rejected_via_http(client, make_book, auth_headers):
    book = await make_book()
    headers, _ = await auth_headers()

    first = await client.post("/reviews", json={"book_id": book.id, "rating": 4}, headers=headers)
    assert first.status_code == 201

    second = await client.post("/reviews", json={"book_id": book.id, "rating": 2}, headers=headers)
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "DUPLICATE_REVIEW"


async def test_different_users_can_review_same_book(client, make_book, auth_headers):
    book = await make_book()
    headers1, _ = await auth_headers(email="u1@example.com")
    headers2, _ = await auth_headers(email="u2@example.com")

    r1 = await client.post("/reviews", json={"book_id": book.id, "rating": 5}, headers=headers1)
    r2 = await client.post("/reviews", json={"book_id": book.id, "rating": 3}, headers=headers2)
    assert r1.status_code == 201
    assert r2.status_code == 201


async def test_review_recomputes_book_rating(client, make_book, auth_headers):
    book = await make_book()
    headers1, _ = await auth_headers(email="a@example.com")
    headers2, _ = await auth_headers(email="b@example.com")

    await client.post("/reviews", json={"book_id": book.id, "rating": 5}, headers=headers1)
    await client.post("/reviews", json={"book_id": book.id, "rating": 3}, headers=headers2)

    resp = await client.get(f"/books/{book.id}/reviews")
    assert resp.status_code == 200
    assert resp.json()["total"] == 2

    books_resp = await client.get("/books")
    updated = next(b for b in books_resp.json()["items"] if b["id"] == book.id)
    assert updated["rating"] == 4.0


async def test_review_for_nonexistent_book_returns_404(client, auth_headers):
    headers, _ = await auth_headers()
    resp = await client.post("/reviews", json={"book_id": 999999, "rating": 4}, headers=headers)
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "BOOK_NOT_FOUND"


async def test_review_requires_auth(client, make_book):
    book = await make_book()
    resp = await client.post("/reviews", json={"book_id": book.id, "rating": 4})
    assert resp.status_code == 401


async def test_review_rating_out_of_range_rejected(client, make_book, auth_headers):
    book = await make_book()
    headers, _ = await auth_headers()
    resp = await client.post("/reviews", json={"book_id": book.id, "rating": 6}, headers=headers)
    assert resp.status_code == 422


async def test_duplicate_review_constraint_enforced_at_db_level(session, make_book, make_user):
    """Proves UNIQUE(user_id, book_id) lives in the schema, not just in the route
    handler — bypasses the API entirely and inserts straight through the ORM."""
    book = await make_book()
    user = await make_user()

    session.add(Review(user_id=user.id, book_id=book.id, rating=5))
    await session.commit()

    session.add(Review(user_id=user.id, book_id=book.id, rating=3))
    with pytest.raises(IntegrityError):
        await session.commit()
    await session.rollback()
