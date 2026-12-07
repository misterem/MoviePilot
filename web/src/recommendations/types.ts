// Mirrors contracts/openapi/recommender.json.

/** How match % and the "For you" list are worked out; each has its own list. */
export type Method = "predicted" | "similarity";

export interface Match {
  tmdb_id: number;
  match_pct: number;
  method: Method;
}

export interface RecommendationList {
  items: Match[];
  method: Method;
  rating_count: number;
  model_version: string | null;
  computed_at: string | null;
}

export interface ToRateList {
  items: { tmdb_id: number }[];
}

export const RECOMMENDER = "/api/recommender/recommendations";
