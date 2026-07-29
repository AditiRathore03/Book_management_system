async def test_cold_start_user_gets_recommendations_without_crashing(client, make_book, auth_headers):
    for i in range(5):
        await make_book(title=f"Book {i}", genre="Fiction", author=f"Author {i}")

    headers, user_data = await auth_headers()
    resp = await client.get(f"/users/{user_data['user']['id']}/recommendations", headers=headers)

    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) > 0
    # No personal signal at all yet -- affinity must fall out to exactly zero on its
    # own (via confidence(u)=0), not via a branch checking "if no reviews".
    assert all(item["reasons"]["affinity"] == 0 for item in items)


async def test_rich_history_user_gets_signed_personalized_affinity(client, make_book, auth_headers):
    liked_author = "Beloved Author"

    liked_books = [
        await make_book(title=f"Liked {i}", author=liked_author, genre="Fiction") for i in range(3)
    ]
    other_book_same_author = await make_book(
        title="Unreviewed by liked author", author=liked_author, genre="Fiction"
    )
    disliked_book = await make_book(title="Disliked book", author="Meh Author", genre="Horror")
    another_horror_book = await make_book(title="Another horror book", author="Different Author", genre="Horror")

    headers, user_data = await auth_headers(email="richuser@example.com")
    user_id = user_data["user"]["id"]

    for book in liked_books:
        resp = await client.post("/reviews", json={"book_id": book.id, "rating": 5}, headers=headers)
        assert resp.status_code == 201
    resp = await client.post("/reviews", json={"book_id": disliked_book.id, "rating": 1}, headers=headers)
    assert resp.status_code == 201

    resp = await client.get(f"/users/{user_id}/recommendations?limit=50", headers=headers)
    assert resp.status_code == 200
    items = {item["book"]["id"]: item for item in resp.json()["items"]}

    # Same author the user rated 5 stars, but this particular book is unreviewed --
    # affinity should carry over as a positive nudge.
    assert items[other_book_same_author.id]["reasons"]["affinity"] > 0
    # A different book in the genre the user gave a 1-star review should be negative.
    assert items[another_horror_book.id]["reasons"]["affinity"] < 0
    # Already-reviewed books must never reappear as recommendations.
    assert liked_books[0].id not in items
    assert disliked_book.id not in items


async def test_never_reviewed_genre_gets_valid_score_and_exploration_bonus(client, make_book, auth_headers):
    reviewed_book = await make_book(title="Reviewed book", genre="Fiction")
    unreviewed_genre_book = await make_book(title="Poetry book", genre="Poetry")

    headers, user_data = await auth_headers()
    resp = await client.post("/reviews", json={"book_id": reviewed_book.id, "rating": 4}, headers=headers)
    assert resp.status_code == 201

    resp = await client.get(f"/users/{user_data['user']['id']}/recommendations?limit=50", headers=headers)
    assert resp.status_code == 200
    items = {item["book"]["id"]: item for item in resp.json()["items"]}

    assert unreviewed_genre_book.id in items
    reasons = items[unreviewed_genre_book.id]["reasons"]
    # Falls back to the global mean -- never NaN, never None, never a crash.
    assert reasons["genre_prior"] > 0
    assert reasons["quality_prior"] > 0
    # Gets a real nudge for being unexplored by both this user and the corpus.
    assert reasons["exploration"] > 0


async def test_out_of_stock_book_is_demoted_not_excluded(client, make_book, auth_headers):
    in_stock_book = await make_book(title="In stock", genre="Mystery", stock_count=5)
    out_of_stock_book = await make_book(title="Out of stock", genre="Mystery", stock_count=0)

    headers, user_data = await auth_headers()
    resp = await client.get(f"/users/{user_data['user']['id']}/recommendations?limit=50", headers=headers)
    assert resp.status_code == 200
    items = {item["book"]["id"]: item for item in resp.json()["items"]}

    assert out_of_stock_book.id in items
    assert items[out_of_stock_book.id]["reasons"]["stockout_penalty"] > 0
    assert items[out_of_stock_book.id]["score"] < items[in_stock_book.id]["score"]


async def test_recommendations_require_auth(client):
    resp = await client.get("/users/1/recommendations")
    assert resp.status_code == 401


async def test_recommendations_forbidden_for_other_users(client, auth_headers):
    headers, _ = await auth_headers(email="self@example.com")
    _, other_data = await auth_headers(email="other@example.com")

    resp = await client.get(f"/users/{other_data['user']['id']}/recommendations", headers=headers)
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "FORBIDDEN"
