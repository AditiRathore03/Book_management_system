from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class UserPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: EmailStr


class TokenPairResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserPublic


class BookPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    author: str
    genre: str
    rating: float | None
    stock_count: int


class PaginatedBooks(BaseModel):
    items: list[BookPublic]
    total: int
    page: int
    page_size: int
    pages: int


class ReviewCreateRequest(BaseModel):
    book_id: int
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=2000)


class ReviewPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    book_id: int
    rating: int
    comment: str | None
    created_at: datetime


class PaginatedReviews(BaseModel):
    items: list[ReviewPublic]
    total: int
    page: int
    page_size: int
    pages: int


class ReservationCreatedResponse(BaseModel):
    id: int
    book_id: int
    status: str
    created_at: datetime
    remaining_stock: int


class RecommendationReasons(BaseModel):
    affinity: float
    quality_prior: float
    genre_prior: float
    exploration: float
    stockout_penalty: float


class RecommendationItem(BaseModel):
    book: BookPublic
    score: float
    reasons: RecommendationReasons


class RecommendationsResponse(BaseModel):
    items: list[RecommendationItem]
