from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


# Base class for all database tables
class Base(DeclarativeBase):
    pass


# Returns the current UTC time
def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# Stores registered user information
class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    # One user can have multiple reviews
    reviews: Mapped[list["Review"]] = relationship(back_populates="user", cascade="all, delete-orphan")

    # One user can have multiple reservations
    reservations: Mapped[list["Reservation"]] = relationship(back_populates="user", cascade="all, delete-orphan")

    # One user can have multiple refresh tokens
    refresh_tokens: Mapped[list["RefreshToken"]] = relationship(back_populates="user", cascade="all, delete-orphan")


# Stores all books available in the library
class Book(Base):
    __tablename__ = "books"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    author: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    genre: Mapped[str] = mapped_column(String(100), nullable=False, index=True)

    # Average rating of the book
    rating: Mapped[float | None] = mapped_column(nullable=True, index=True)

    # Number of available copies
    stock_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        # Prevent stock from becoming negative
        CheckConstraint("stock_count >= 0", name="ck_books_stock_nonnegative"),
    )

    # One book can have multiple reviews
    reviews: Mapped[list["Review"]] = relationship(back_populates="book", cascade="all, delete-orphan")

    # One book can have multiple reservations
    reservations: Mapped[list["Reservation"]] = relationship(back_populates="book", cascade="all, delete-orphan")


# Stores user reviews for books
class Review(Base):
    __tablename__ = "reviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), nullable=False, index=True)
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    __table_args__ = (
        # One user can review a book only once
        UniqueConstraint("user_id", "book_id", name="uq_review_user_book"),

        # Rating must be between 1 and 5
        CheckConstraint("rating >= 1 AND rating <= 5", name="ck_review_rating_range"),
    )

    user: Mapped["User"] = relationship(back_populates="reviews")
    book: Mapped["Book"] = relationship(back_populates="reviews")


# Stores book reservation records
class Reservation(Base):
    __tablename__ = "reservations"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="confirmed")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    __table_args__ = (
        # One reservation per user per book -- enforced here (not just app logic) for
        # the same reason as the review constraint: no read-then-write gap for two
        # concurrent requests from the same user to both slip through.
        UniqueConstraint("user_id", "book_id", name="uq_reservation_user_book"),
    )

    user: Mapped["User"] = relationship(back_populates="reservations")
    book: Mapped["Book"] = relationship(back_populates="reservations")


# Stores hashed refresh tokens for authentication
class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)

    # User who owns this refresh token
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)

    # Store only the hash for better security
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)

    # Refresh token expiry time
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # Time when the token was revoked (if any)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Points to the new refresh token after rotation
    replaced_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("refresh_tokens.id", ondelete="SET NULL"), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    user: Mapped["User"] = relationship(back_populates="refresh_tokens")


# Index to speed up review lookups by book and creation time
Index("ix_reviews_book_id_created_at", Review.book_id, Review.created_at)