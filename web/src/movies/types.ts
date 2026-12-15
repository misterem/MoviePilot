// Mirrors contracts/openapi/catalog.json.
export interface MovieSummary {
  tmdb_id: number;
  title: string;
  year: number | null;
  poster_path: string | null;
  imdb_rating: number | null;
}

export interface MovieDetail extends MovieSummary {
  imdb_id: string | null;
  runtime: number | null;
  genres: string[];
  director: string | null;
  cast: string[];
  overview: string | null;
  tmdb_score: number | null;
  metacritic: number | null;
  /** ISO 639-1, e.g. "ja". */
  original_language: string | null;
  /** ISO 639-1, in TMDB's order, which has no main language. Empty when unknown. */
  spoken_languages: string[];
  /** IMDb's language names, the main one first, e.g. "Korean". Empty when unknown. */
  imdb_languages: string[];
}

export interface MoviePageResult {
  items: MovieSummary[];
  total: number;
}
