// Mirrors contracts/openapi/users-ratings.json.
export interface Me {
  id: number;
  name: string;
  email: string;
}

export interface MyMoviesResult {
  ratings: { tmdb_id: number; stars: number; updated_at: string }[];
  watchlist: { tmdb_id: number; added_at: string }[];
  not_seen: { tmdb_id: number; answered_at: string }[];
}

/** The signed-in user's answers, newest first. */
export interface Answers {
  ratings: { tmdb_id: number; stars: number }[];
  watchlist: number[];
  notSeen: number[];
}

export const RATINGS_FOR_A_LIST = 10;
