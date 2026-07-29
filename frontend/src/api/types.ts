export interface SessionUser {
  id: number;
  name: string;
  email: string;
}

export interface TokenPairResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user: SessionUser;
}

export interface Book {
  id: number;
  title: string;
  author: string;
  genre: string;
  rating: number | null;
  stock_count: number;
}

export interface PaginatedBooks {
  items: Book[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface Review {
  id: number;
  user_id: number;
  book_id: number;
  rating: number;
  comment: string | null;
  created_at: string;
}

export interface PaginatedReviews {
  items: Review[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface ReservationCreated {
  id: number;
  book_id: number;
  status: string;
  created_at: string;
  remaining_stock: number;
}

export interface RecommendationReasons {
  affinity: number;
  quality_prior: number;
  genre_prior: number;
  exploration: number;
  stockout_penalty: number;
}

export interface RecommendationItem {
  book: Book;
  score: number;
  reasons: RecommendationReasons;
}

export interface RecommendationsResponse {
  items: RecommendationItem[];
}
