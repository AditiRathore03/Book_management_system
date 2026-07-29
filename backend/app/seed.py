import random

from sqlalchemy import func, select

from .db import AsyncSessionLocal
from .models import Book, Review, User
from .security import hash_password

GENRES = [
    "Fiction", "Non-Fiction", "Sci-Fi", "Fantasy", "Mystery",
    "Romance", "Biography", "History", "Horror", "Poetry",
]

# "Poetry" is deliberately left out of every review below — it exists in the catalog
# but has zero reviews, exercising recommendation edge case #3.
UNREVIEWED_GENRE = "Poetry"

AUTHORS = [
    "Elena Vasquez", "Marcus Webb", "Priya Nair", "Tomas Rivera", "Ingrid Solberg",
    "Chidi Okafor", "Anya Petrova", "Samuel Ortiz", "Fatima Al-Sayed", "Liam Carter",
    "Noor Haddad", "Kenji Watanabe", "Isabela Duarte", "Owen Fitzgerald", "Mei Lin",
    "Dorian Voss", "Aaliyah Brooks", "Sven Lindqvist", "Camille Dupont", "Ravi Chandran",
]

TITLE_ADJECTIVES = [
    "Silent", "Broken", "Hidden", "Last", "Endless", "Forgotten", "Crimson", "Distant",
    "Quiet", "Golden", "Shattered", "Wandering", "Midnight", "Ancient", "Restless", "Sacred",
]

TITLE_NOUNS = [
    "River", "Garden", "Kingdom", "Mirror", "Harbor", "Orchard", "Signal", "Compass",
    "Archive", "Lantern", "Horizon", "Chapter", "Echo", "Cipher", "Meridian", "Threshold",
]

SEED_USERS = [
    ("Ava Thompson", "ava.thompson@example.com"),
    ("Ben Ng", "ben.ng@example.com"),
    ("Carla Ruiz", "carla.ruiz@example.com"),
    ("David Kim", "david.kim@example.com"),
    ("Emma Larsson", "emma.larsson@example.com"),
    ("Farid Amiri", "farid.amiri@example.com"),
    ("Grace Osei", "grace.osei@example.com"),
    ("Hassan Malik", "hassan.malik@example.com"),
    ("Ines Costa", "ines.costa@example.com"),
    ("Jonas Berg", "jonas.berg@example.com"),
    ("Keiko Sato", "keiko.sato@example.com"),
    ("Leo Moretti", "leo.moretti@example.com"),
    ("Mira Kapoor", "mira.kapoor@example.com"),
    ("Nate Robinson", "nate.robinson@example.com"),
    ("Olga Ivanova", "olga.ivanova@example.com"),
]

# All seeded users share this password so a reviewer can log in as any of them.
SEED_PASSWORD = "password123"

BOOK_COUNT = 80
REVIEW_TARGET = 120
SEED_RNG_VALUE = 42


async def seed_if_empty() -> None:
    async with AsyncSessionLocal() as session:
        existing = (await session.execute(select(func.count()).select_from(Book))).scalar_one()
        if existing > 0:
            return

        rng = random.Random(SEED_RNG_VALUE)

        books: list[Book] = []
        seen_titles: set[str] = set()
        while len(books) < BOOK_COUNT:
            title = f"The {rng.choice(TITLE_ADJECTIVES)} {rng.choice(TITLE_NOUNS)}"
            if title in seen_titles:
                continue
            seen_titles.add(title)
            books.append(
                Book(
                    title=title,
                    author=rng.choice(AUTHORS),
                    genre=rng.choice(GENRES),
                    rating=None,
                    stock_count=rng.randint(0, 15),
                )
            )
        session.add_all(books)
        await session.flush()

        users = [
            User(name=name, email=email, password_hash=hash_password(SEED_PASSWORD))
            for name, email in SEED_USERS
        ]
        session.add_all(users)
        await session.flush()

        reviewable_books = [b for b in books if b.genre != UNREVIEWED_GENRE]

        pairs_used: set[tuple[int, int]] = set()
        reviews_added = 0
        attempts = 0
        max_attempts = REVIEW_TARGET * 20
        while reviews_added < REVIEW_TARGET and attempts < max_attempts:
            attempts += 1
            user = rng.choice(users)
            book = rng.choice(reviewable_books)
            key = (user.id, book.id)
            if key in pairs_used:
                continue
            pairs_used.add(key)
            session.add(
                Review(
                    user_id=user.id,
                    book_id=book.id,
                    rating=rng.randint(1, 5),
                    comment=None,
                )
            )
            reviews_added += 1

        await session.flush()

        averages = dict(
            (await session.execute(select(Review.book_id, func.avg(Review.rating)).group_by(Review.book_id))).all()
        )
        for book in books:
            if book.id in averages:
                book.rating = round(float(averages[book.id]), 2)

        await session.commit()

# Sample data for generating books

# Default users inserted into the database

# Common password for all seeded users

# Number of books and reviews to generate

# Seed the database with sample data if it's empty

# Skip seeding if data already exists

# Generate sample books

# Create sample users with hashed passwords

# Generate sample reviews

# Update average rating for each book

# Save all generated data to the database