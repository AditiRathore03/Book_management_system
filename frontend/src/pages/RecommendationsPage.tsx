import { useEffect, useState } from "react";

import { fetchRecommendations } from "../api/recommendations";
import { ApiError } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import type { RecommendationsResponse } from "../api/types";

export function RecommendationsPage() {
  const { user } = useAuth();
  const [data, setData] = useState<RecommendationsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    setLoading(true);
    setError(null);

    fetchRecommendations(user.id, 10)
      .then((result) => {
        if (!cancelled) setData(result);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : "Couldn't load recommendations.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [user]);

  return (
    <div className="recommendations-page">
      <h1>Recommended for you</h1>

      {loading && <p className="page-loading">Loading recommendations…</p>}
      {error && <p className="banner banner-error">{error}</p>}

      {data && data.items.length === 0 && <p>No recommendations yet — check back once the catalog grows.</p>}

      {data && data.items.length > 0 && (
        <ul className="recommendation-list">
          {data.items.map((item) => (
            <li key={item.book.id} className="recommendation-card">
              <div className="recommendation-main">
                <h3>{item.book.title}</h3>
                <p className="book-meta">
                  {item.book.author} · {item.book.genre} ·{" "}
                  {item.book.rating !== null ? `${item.book.rating.toFixed(1)}★` : "No ratings yet"}
                </p>
                <p className="book-stock">
                  {item.book.stock_count > 0 ? `${item.book.stock_count} in stock` : "Out of stock"}
                </p>
              </div>
              <details className="recommendation-reasons">
                <summary>Why this book? (score {item.score.toFixed(2)})</summary>
                <ul>
                  <li>Personal affinity: {item.reasons.affinity.toFixed(2)}</li>
                  <li>Book quality prior: {item.reasons.quality_prior.toFixed(2)}</li>
                  <li>Genre prior: {item.reasons.genre_prior.toFixed(2)}</li>
                  <li>Exploration bonus: +{item.reasons.exploration.toFixed(2)}</li>
                  <li>Stockout penalty: −{item.reasons.stockout_penalty.toFixed(2)}</li>
                </ul>
              </details>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
