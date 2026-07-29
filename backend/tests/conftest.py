import os
from pathlib import Path

# Must run before any `app.*` import — app.db builds its engine from app.config.settings
# at import time, so the test DB has to be in place before that module is first touched.
TEST_DB_PATH = Path(__file__).parent / "test_book_api.db"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["JWT_SECRET"] = "test-secret-not-for-prod"
os.environ["ACCESS_TOKEN_EXPIRE_MINUTES"] = "2"
os.environ["RESERVATION_STRATEGY"] = "atomic"

if TEST_DB_PATH.exists():
    TEST_DB_PATH.unlink()
for suffix in ("-wal", "-shm"):
    stray = Path(str(TEST_DB_PATH) + suffix)
    if stray.exists():
        stray.unlink()

import pytest_asyncio  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import delete  # noqa: E402

from app.db import AsyncSessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base, Book, RefreshToken, Reservation, Review, User  # noqa: E402
from app.security import hash_password  # noqa: E402


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _prepare_database():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()
    try:
        if TEST_DB_PATH.exists():
            TEST_DB_PATH.unlink()
    except PermissionError:
        # Windows can hold the file handle open briefly past dispose(); the next test
        # run's pre-flight cleanup (top of this file) removes it, so this is harmless.
        pass


@pytest_asyncio.fixture(autouse=True)
async def _clean_tables():
    yield
    # Child tables first so FK constraints never block the cleanup, regardless of dialect.
    async with AsyncSessionLocal() as cleanup_session:
        await cleanup_session.execute(delete(Reservation))
        await cleanup_session.execute(delete(Review))
        await cleanup_session.execute(delete(RefreshToken))
        await cleanup_session.execute(delete(Book))
        await cleanup_session.execute(delete(User))
        await cleanup_session.commit()


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest_asyncio.fixture
async def session():
    async with AsyncSessionLocal() as db_session:
        yield db_session


@pytest_asyncio.fixture
async def make_book(session):
    async def _make(**overrides):
        defaults = dict(title="Test Book", author="Test Author", genre="Fiction", rating=None, stock_count=10)
        defaults.update(overrides)
        book = Book(**defaults)
        session.add(book)
        await session.commit()
        await session.refresh(book)
        return book

    return _make


@pytest_asyncio.fixture
async def make_user(session):
    async def _make(email="user@example.com", password="testpass123", name="Test User"):
        user = User(name=name, email=email, password_hash=hash_password(password))
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return user

    return _make


@pytest_asyncio.fixture
async def auth_headers(client):
    async def _make(email="auth@example.com", password="testpass123", name="Auth User"):
        resp = await client.post("/auth/register", json={"name": name, "email": email, "password": password})
        assert resp.status_code == 201, resp.text
        body = resp.json()
        return {"Authorization": f"Bearer {body['access_token']}"}, body

    return _make
