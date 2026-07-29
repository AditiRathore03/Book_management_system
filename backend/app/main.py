from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import settings
from .db import engine
from .errors import AppError
from .models import Base
from .routers import auth as auth_router
from .routers import books as books_router
from .routers import recommendations as recommendations_router
from .routers import reviews as reviews_router
from .seed import seed_if_empty


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await seed_if_empty()
    yield


app = FastAPI(title="Book Review API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(AppError)
async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"error": {"code": exc.code, "message": exc.message}})


app.include_router(auth_router.router)
app.include_router(books_router.router)
app.include_router(reviews_router.router)
app.include_router(recommendations_router.router)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}
