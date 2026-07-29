from datetime import datetime, timedelta, timezone

import jwt

from app.config import settings


async def test_register_creates_user_and_returns_tokens(client):
    resp = await client.post(
        "/auth/register", json={"name": "Alice", "email": "alice@example.com", "password": "testpass123"}
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["user"]["email"] == "alice@example.com"
    assert data["access_token"]
    assert data["refresh_token"]


async def test_register_duplicate_email_returns_409(client):
    payload = {"name": "Alice", "email": "dup@example.com", "password": "testpass123"}
    assert (await client.post("/auth/register", json=payload)).status_code == 201

    resp = await client.post("/auth/register", json=payload)
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "EMAIL_TAKEN"


async def test_login_success(client):
    await client.post("/auth/register", json={"name": "Bob", "email": "bob@example.com", "password": "testpass123"})
    resp = await client.post("/auth/login", json={"email": "bob@example.com", "password": "testpass123"})
    assert resp.status_code == 200
    assert resp.json()["access_token"]


async def test_login_invalid_password(client):
    await client.post("/auth/register", json={"name": "Carl", "email": "carl@example.com", "password": "testpass123"})
    resp = await client.post("/auth/login", json={"email": "carl@example.com", "password": "wrongpass"})
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "INVALID_CREDENTIALS"


async def test_login_nonexistent_user(client):
    resp = await client.post("/auth/login", json={"email": "nobody@example.com", "password": "whatever123"})
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "INVALID_CREDENTIALS"


async def test_expired_access_token_is_rejected(client):
    reg = await client.post(
        "/auth/register", json={"name": "Dana", "email": "dana@example.com", "password": "testpass123"}
    )
    user_id = reg.json()["user"]["id"]

    # Minted directly rather than sleeping out a real 2-minute expiry.
    expired_payload = {
        "sub": str(user_id),
        "type": "access",
        "iat": datetime.now(timezone.utc) - timedelta(minutes=10),
        "exp": datetime.now(timezone.utc) - timedelta(minutes=5),
        "jti": "expired-test",
    }
    expired_token = jwt.encode(expired_payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)

    resp = await client.post(
        "/reviews", json={"book_id": 1, "rating": 5}, headers={"Authorization": f"Bearer {expired_token}"}
    )
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "TOKEN_EXPIRED"


async def test_invalid_token_rejected(client):
    resp = await client.post(
        "/reviews", json={"book_id": 1, "rating": 5}, headers={"Authorization": "Bearer garbage.token.here"}
    )
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "TOKEN_INVALID"


async def test_missing_token_rejected(client):
    resp = await client.post("/reviews", json={"book_id": 1, "rating": 5})
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "TOKEN_INVALID"


async def test_refresh_rotates_tokens(client):
    reg = await client.post("/auth/register", json={"name": "Eve", "email": "eve@example.com", "password": "testpass123"})
    refresh_token = reg.json()["refresh_token"]

    resp = await client.post("/auth/refresh", json={"refresh_token": refresh_token})
    assert resp.status_code == 200
    data = resp.json()
    assert data["access_token"]
    assert data["refresh_token"] != refresh_token


async def test_reused_refresh_token_rejected_and_revokes_whole_session(client):
    reg = await client.post(
        "/auth/register", json={"name": "Frank", "email": "frank@example.com", "password": "testpass123"}
    )
    refresh_token = reg.json()["refresh_token"]

    first = await client.post("/auth/refresh", json={"refresh_token": refresh_token})
    assert first.status_code == 200
    successor_token = first.json()["refresh_token"]

    reused = await client.post("/auth/refresh", json={"refresh_token": refresh_token})
    assert reused.status_code == 401
    assert reused.json()["error"]["code"] == "REFRESH_REUSED"

    # Reuse revokes every live token for the user, not just the one presented twice.
    successor_attempt = await client.post("/auth/refresh", json={"refresh_token": successor_token})
    assert successor_attempt.status_code == 401


async def test_refresh_with_garbage_token_rejected(client):
    resp = await client.post("/auth/refresh", json={"refresh_token": "not-a-real-token"})
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "TOKEN_INVALID"
