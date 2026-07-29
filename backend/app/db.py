from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from .config import settings

engine = create_async_engine(settings.database_url, echo=False)

# Create the main async database engine

# Apply SQLite-specific settings
# Enable foreign key constraints
# Improve concurrent read/write performance
# Wait before failing if database is locked

# Factory for creating database sessions

# Provide a database session for each request

if settings.is_sqlite:
    # SQLite defaults to enforcing foreign keys off and serializes writers by default;
    # WAL lets readers proceed while a writer holds the lock, closer to real concurrent load.
    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        # Under concurrent load a writer waits for the lock instead of failing instantly
        # with "database is locked" — SQLite's default busy_timeout is 0.
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def get_session():
    async with AsyncSessionLocal() as session:
        yield session
