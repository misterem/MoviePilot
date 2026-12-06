// Mirrors contracts/openapi/recommender.json.
export interface Match {
  tmdb_id: number;
  match_pct: number;
}

export interface RecommendationList {
  items: Match[];
  rating_count: number;
  model_version: string | null;
  computed_at: string | null;
}

export interface ToRateList {
  items: { tmdb_id: number }[];
}

export const RECOMMENDER = "/api/recommender/recommendations";
