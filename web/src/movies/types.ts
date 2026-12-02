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
  rt_score: number | null;
  metacritic: number | null;
}

export interface MoviePageResult {
  items: MovieSummary[];
  total: number;
  page_size: number;
}
