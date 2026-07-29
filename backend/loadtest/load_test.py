"""Concurrency load test for POST /books/{id}/reserve.

Resets a book's stock to --stock, registers --concurrency distinct users, then fires
all of their reservation requests at once (held behind an asyncio.Event barrier so they
release together) and checks that:

  - exactly --stock requests succeeded (201)
  - every other request failed cleanly with 409 OUT_OF_STOCK
  - nothing came back as a 5xx or other unexpected status
  - the book's stock_count in the DB is exactly 0 afterwards
  - the number of Reservation rows created for that book equals --stock

Run from the backend/ directory, against an already-running API:

    python -m loadtest.load_test --base-url http://127.0.0.1:8000 --book-id 1

Exits 0 if every check passes, 1 otherwise — so it can be scripted, not just eyeballed.
"""

import argparse
import asyncio
import sys
import time
from collections import Counter

import httpx
from sqlalchemy import delete, func, select

from app.db import AsyncSessionLocal
from app.models import Book, Reservation

DEFAULT_PASSWORD = "loadtestpass123"


async def reset_book_stock(book_id: int, stock: int) -> None:
    async with AsyncSessionLocal() as session:
        book = await session.get(Book, book_id)
        if book is None:
            raise SystemExit(f"Book {book_id} does not exist — seed the DB first.")
        await session.execute(delete(Reservation).where(Reservation.book_id == book_id))
        book.stock_count = stock
        await session.commit()


async def read_final_state(book_id: int) -> tuple[int, int]:
    async with AsyncSessionLocal() as session:
        book = await session.get(Book, book_id)
        count = (
            await session.execute(
                select(func.count()).select_from(Reservation).where(Reservation.book_id == book_id)
            )
        ).scalar_one()
        return book.stock_count, count


async def register_users(client: httpx.AsyncClient, base_url: str, count: int) -> list[str]:
    tokens = []
    suffix = int(time.time())
    for i in range(count):
        email = f"loadtest_{suffix}_{i}@example.com"
        resp = await client.post(
            f"{base_url}/auth/register",
            json={"name": f"Load Test {i}", "email": email, "password": DEFAULT_PASSWORD},
        )
        resp.raise_for_status()
        tokens.append(resp.json()["access_token"])
    return tokens


async def fire_reservation(
    client: httpx.AsyncClient, base_url: str, book_id: int, token: str, barrier: asyncio.Event
) -> int:
    await barrier.wait()
    resp = await client.post(f"{base_url}/books/{book_id}/reserve", headers={"Authorization": f"Bearer {token}"})
    return resp.status_code


async def run(base_url: str, book_id: int, stock: int, concurrency: int) -> bool:
    print(f"Resetting book {book_id}: stock_count={stock}, clearing existing reservations...")
    await reset_book_stock(book_id, stock)

    async with httpx.AsyncClient(timeout=30.0) as client:
        print(f"Registering {concurrency} distinct users...")
        tokens = await register_users(client, base_url, concurrency)

        barrier = asyncio.Event()
        tasks = [asyncio.create_task(fire_reservation(client, base_url, book_id, token, barrier)) for token in tokens]
        await asyncio.sleep(0.2)  # let every task reach the barrier before releasing them together

        print(f"Firing {concurrency} concurrent POST /books/{book_id}/reserve requests...")
        start = time.monotonic()
        barrier.set()
        statuses = await asyncio.gather(*tasks)
        elapsed = time.monotonic() - start

    tally = Counter(statuses)
    final_stock, reservation_count = await read_final_state(book_id)

    succeeded = tally.get(201, 0)
    out_of_stock = tally.get(409, 0)
    unexpected = {code: n for code, n in tally.items() if code not in (201, 409)}

    ok = (
        succeeded == stock
        and out_of_stock == concurrency - stock
        and not unexpected
        and final_stock == 0
        and reservation_count == stock
    )

    print("\n--- Results ---")
    print(f"Elapsed: {elapsed:.3f}s")
    print(f"Status code tally: {dict(tally)}")
    print(f"  201 Created (reserved):  {succeeded}  (expected {stock})")
    print(f"  409 Conflict (sold out): {out_of_stock}  (expected {concurrency - stock})")
    print(f"  unexpected:              {unexpected if unexpected else 'none'}")
    print(f"Final book.stock_count: {final_stock} (expected 0)")
    print(f"Reservation rows created for book {book_id}: {reservation_count} (expected {stock})")
    print(f"\n{'PASS' if ok else 'FAIL'}: "
          f"{'exactly ' + str(stock) + ' succeeded, rest failed cleanly, no overselling, no crashes' if ok else 'see mismatches above'}")

    return ok


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--book-id", type=int, default=1)
    parser.add_argument("--stock", type=int, default=10)
    parser.add_argument("--concurrency", type=int, default=50)
    args = parser.parse_args()

    ok = asyncio.run(run(args.base_url, args.book_id, args.stock, args.concurrency))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
